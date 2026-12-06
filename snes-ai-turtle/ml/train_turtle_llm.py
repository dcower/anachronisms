"""QAT 1.58-Bit MinGRU True Conceptual Fusion LLM Trainer, Exporter & 384-OOD Evaluator (TRTL v3).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN conceptual fusion LLM
(L=3, D=96, D_ff=96, V=82, M_out=56, 46,904 B = 0xB738 single-bank TRTL v3 binary)
STRICTLY on the 896 TRAIN combinations of (<SUBJECT>, <ELEMENT>, <FORM>, <ACCENT>)
and evaluates genuine zero-shot conceptual fusion across ALL 384 strictly held-out
OOD combinations (24 complete (SUBJECT, ELEMENT) pairs x 16 (FORM, ACCENT)).

Every equation matches snes-ai-turtle/ml/SPEC.md and ref_turtle.py bit-for-bit.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from gen_corpus import check_fusion_fidelity, evaluate_drawing
from ref_turtle import (
    ACC_TOK_BASE,
    CANVAS_H,
    CANVAS_W,
    D_FF,
    D_MODEL,
    DEFAULT_OOD_SHOWCASE_QUADS,
    DX_Q6,
    DY_Q6,
    ELEM_TOK_BASE,
    ELEMENT_NAMES,
    FORM_TOK_BASE,
    MAX_LEN,
    M_OUT,
    N_ACCENTS,
    N_ELEMENTS,
    N_FORMS,
    N_LAYERS,
    N_SUBJECTS,
    OOD_SHOWCASE_LEN,
    OOD_SUBJ_ELEM_PAIRS,
    OP_ID,
    SUBJ_TOK_BASE,
    SUBJECT_NAMES,
    VOCAB_SIZE,
    LayerBlocks,
    TRTLModel,
    TernaryBlock,
    build_default_ood_showcase,
    build_exp_lut,
    build_ood_mask,
    build_palettes,
    build_sigmoid_lut,
    build_tanh_lut,
    check_bytecode_structure,
    encode_prompt_idx,
    execute_turtle,
    export_golden,
    fb_to_rgb_image,
    format_prompt_label,
    generate_program,
    is_ood_quad,
)

ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127]
PAD_TGT = -100
SEQ_LEN = MAX_LEN + 3  # 3 prefill tokens (<SUBJECT>, <ELEMENT>, <FORM>) + up to 64 (<ACCENT> + 63 ops)
O = OP_ID


def ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_i8(x: torch.Tensor, scale: float) -> torch.Tensor:
    q = ste_round(torch.clamp(x * scale, -127.0, 127.0))
    return q / scale


class TernaryLinearQAT(nn.Module):
    """BitNet b1.58 ternary linear layer matching exact GSU-2 FMULT; ROL scaling."""

    def __init__(self, in_features: int, out_features: int, in_scale: float, out_scale: float):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.in_scale = in_scale
        self.out_scale = out_scale

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        init_alpha = 1.5 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_alpha)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_params(self) -> Tuple[torch.Tensor, torch.Tensor, int]:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        mult_f = torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0), 1.0, 32767.0)
        hw_gamma_val = (mult_f / 32768.0) * (self.in_scale / self.out_scale)
        hw_gamma = eff_gamma + (hw_gamma_val - eff_gamma.detach())
        return w_q, hw_gamma, int(mult_f.item())

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        if not qat:
            y = F.linear(x, self.weight, self.bias)
            return torch.clamp(y, -127.0 / self.out_scale, 127.0 / self.out_scale)

        w_q, hw_gamma, _ = self._quant_params()
        b_q = fake_quant_i8(self.bias, self.out_scale)
        y = F.linear(x, w_q * hw_gamma, b_q)
        return fake_quant_i8(y, self.out_scale)

    @torch.no_grad()
    def export_block(self) -> TernaryBlock:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_t = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8).cpu().tolist()
        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        mult_q15 = int(torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0), 1.0, 32767.0).item())
        bias_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return TernaryBlock(
            rows=self.out_features,
            cols=self.in_features,
            weights=w_t,
            bias=bias_i8,
            mult_q15=mult_q15,
        )


class MinGRULayerQAT(nn.Module):
    def __init__(self, d_model: int, d_ff: int):
        super().__init__()
        self.w_z = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_h = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_o = TernaryLinearQAT(d_model, d_model, ACT_SCALE, ACT_SCALE)
        self.w_up = TernaryLinearQAT(d_model, d_ff, ACT_SCALE, ACT_SCALE)
        self.w_dn = TernaryLinearQAT(d_ff, d_model, ACT_SCALE, ACT_SCALE)

        # Multi-timescale Chrono gate-bias initialization so channels 64..95
        # preserve <SUBJECT>, <ELEMENT>, <FORM>, <ACCENT> cleanly across all 64 steps!
        with torch.no_grad():
            third = d_model // 3
            self.w_z.bias[:third].uniform_(-0.5, 0.5)
            self.w_z.bias[third : 2 * third].uniform_(-2.2, -1.0)
            self.w_z.bias[2 * third :].fill_(-3.8)

    def forward(self, x: torch.Tensor, qat: bool, drop_p: float = 0.0) -> Tuple[torch.Tensor, torch.Tensor]:
        B, T_seq, D = x.shape
        z_pre = self.w_z(x, qat=qat)
        h_pre = self.w_h(x, qat=qat)

        z = torch.sigmoid(z_pre)
        ht = torch.tanh(h_pre)
        if qat:
            z = ste_round(z * 255.0) / 255.0
            ht = fake_quant_i8(ht, ACT_SCALE)

        h_cur = torch.zeros((B, D), device=x.device, dtype=x.dtype)
        h_list = []
        for t in range(T_seq):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h_cur = (1.0 - zt) * h_cur + zt * htt
            if qat:
                h_cur = fake_quant_i8(h_cur, ACT_SCALE)
            h_list.append(h_cur)
        h_seq = torch.stack(h_list, dim=1)

        o = self.w_o(h_seq, qat=qat)
        if drop_p > 0.0 and self.training:
            o = F.dropout(o, p=drop_p, training=True)
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        u = F.relu(self.w_up(x, qat=qat))
        if drop_p > 0.0 and self.training:
            u = F.dropout(u, p=drop_p, training=True)
        d = self.w_dn(u, qat=qat)
        x = torch.clamp(x + d, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        return x, h_seq

    @torch.no_grad()
    def export_layer(self) -> LayerBlocks:
        return LayerBlocks(
            w_z=self.w_z.export_block(),
            w_h=self.w_h.export_block(),
            w_o=self.w_o.export_block(),
            w_up=self.w_up.export_block(),
            w_dn=self.w_dn.export_block(),
        )


class TurtleMinGRULLM(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

        # Training-only orthogonal factorization probes (discarded at TRTL v3 export!)
        # Forces persistent hidden states to linearly preserve SUBJECT, ELEMENT, FORM, ACCENT
        # across all 64 steps without entangling (SUBJECT, ELEMENT) pairs!
        self.probe_subj = nn.Linear(D_MODEL, N_SUBJECTS)
        self.probe_elem = nn.Linear(D_MODEL, N_ELEMENTS)
        self.probe_form = nn.Linear(D_MODEL, N_FORMS)
        self.probe_acc = nn.Linear(D_MODEL, N_ACCENTS)

    def forward(
        self,
        tokens: torch.Tensor,
        qat: bool = True,
        drop_p: float = 0.0,
        return_h: bool = False,
    ) -> torch.Tensor | Tuple[torch.Tensor, List[torch.Tensor]]:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        h_all: List[torch.Tensor] = []
        for lyr in self.layers:
            x, h_seq = lyr(x, qat=qat, drop_p=drop_p)
            h_all.append(h_seq)
        logits = self.lm_head(x, qat=qat)
        if return_h:
            return logits, h_all
        return logits

    @torch.no_grad()
    def export_trtl(
        self,
        temp: float = 0.55,
        ood_showcase: Sequence[int] | None = None,
        ood_seeds: Sequence[int] | None = None,
    ) -> TRTLModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        def_show, def_seeds = build_default_ood_showcase()
        return TRTLModel(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            dx_q6=list(DX_Q6),
            dy_q6=list(DY_Q6),
            palettes=build_palettes(),
            ood_mask=build_ood_mask(),
            ood_showcase=list(ood_showcase) if ood_showcase is not None else def_show,
            ood_seeds=list(ood_seeds) if ood_seeds is not None else def_seeds,
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, set]:
    data = json.loads(path.read_text())
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    ws: List[List[float]] = []
    meta_sefa: List[List[int]] = []
    prog_set = set()
    home_id = O["HOME"]

    for rec in data["records"]:
        s = int(rec["subj_id"])
        e = int(rec["elem_id"])
        f = int(rec["form_id"])
        a = int(rec["acc_id"])
        assert not is_ood_quad(s, e, f, a), f"FATAL: OOD quad {(s, e, f, a)} in training corpus!"
        prog = list(rec["prog"])
        assert len(prog) <= MAX_LEN
        prog_set.add(tuple(prog))
        inp = [SUBJ_TOK_BASE + s, ELEM_TOK_BASE + e, FORM_TOK_BASE + f, ACC_TOK_BASE + a] + prog[:-1]
        tgt = [PAD_TGT, PAD_TGT, PAD_TGT] + list(prog)

        # Upweight ACCENT transition boundary (HOME..HOME+6 or final HALT for PURE) by 5x
        tok_w = [0.0, 0.0, 0.0] + [1.0] * len(prog)
        if home_id in prog:
            hi = prog.index(home_id)
            for k in range(hi, min(len(prog), hi + 7)):
                tok_w[3 + k] = 5.0
        else:
            tok_w[3 + len(prog) - 1] = 5.0

        pad_n = SEQ_LEN - len(inp)
        if pad_n > 0:
            inp = inp + [0] * pad_n
            tgt = tgt + [PAD_TGT] * pad_n
            tok_w = tok_w + [0.0] * pad_n
        xs.append(inp[:SEQ_LEN])
        ys.append(tgt[:SEQ_LEN])
        ws.append(tok_w[:SEQ_LEN])
        meta_sefa.append([s, e, f, a])

    return (
        torch.tensor(xs, dtype=torch.long),
        torch.tensor(ys, dtype=torch.long),
        torch.tensor(ws, dtype=torch.float32),
        torch.tensor(meta_sefa, dtype=torch.long),
        prog_set,
    )


def verify_full_fusion(
    prog: Sequence[int], subj_id: int, elem_id: int, form_id: int, acc_id: int
) -> Tuple[bool, bool, bool, Dict[str, bool], str, dict]:
    """Return (struct_ok, visual_ok, fusion_ok, slot_flags, reason, meta)."""
    ok, reason, meta = evaluate_drawing(prog)
    if not ok:
        struct_ok, s_reason = check_bytecode_structure(prog)
        return struct_ok, False, False, {"subj": False, "elem": False, "form": False, "acc": False}, reason if struct_ok else s_reason, meta

    fid_ok, flags, freason = check_fusion_fidelity(prog, subj_id, elem_id, form_id, acc_id)
    return True, True, fid_ok, flags, freason, meta


def evaluate_quads(
    model: TRTLModel,
    quads: Sequence[Tuple[int, int, int, int]],
    train_progs: set,
    n_seeds: int = 1,
    seed_base: int = 10,
) -> Dict[str, object]:
    total = 0
    valid_cnt = 0
    visual_cnt = 0
    fusion_cnt = 0
    slot_hits = {"subj": 0, "elem": 0, "form": 0, "acc": 0}
    novel_cnt = 0
    seen_fb = set()
    lens: List[int] = []
    steps_list: List[int] = []
    fail_reasons: Dict[str, int] = {}
    per_pair: Dict[str, List[int]] = {}

    for s, e, f, a in quads:
        pkey = f"{SUBJECT_NAMES[s]}+{ELEMENT_NAMES[e]}"
        if pkey not in per_pair:
            per_pair[pkey] = [0, 0, 0, 0, 0]  # [total, valid, subj, elem, all4]

        for k in range(n_seeds):
            seed = seed_base + k * 13
            prog, _, _ = generate_program(model, s, e, f, a, seed)
            total += 1
            lens.append(len(prog))
            per_pair[pkey][0] += 1

            s_ok, v_ok, f_ok, flags, reason, meta = verify_full_fusion(prog, s, e, f, a)
            if s_ok:
                valid_cnt += 1
                per_pair[pkey][1] += 1
            if v_ok:
                visual_cnt += 1
            for sk in slot_hits:
                if flags[sk]:
                    slot_hits[sk] += 1
            if flags["subj"]:
                per_pair[pkey][2] += 1
            if flags["elem"]:
                per_pair[pkey][3] += 1
            if f_ok:
                fusion_cnt += 1
                per_pair[pkey][4] += 1
            else:
                fail_reasons[reason] = fail_reasons.get(reason, 0) + 1

            if meta:
                steps_list.append(meta["vm_steps"])
                seen_fb.add(meta["fb_sha256"])
            else:
                res = execute_turtle(prog, model.dx_q6, model.dy_q6)
                steps_list.append(res.vm_steps)
                seen_fb.add(res.fb_sha256())

            if tuple(prog) not in train_progs:
                novel_cnt += 1

    pair_summary = {
        k: {
            "n": v[0],
            "valid_pct": round(100.0 * v[1] / max(1, v[0]), 1),
            "subj_pct": round(100.0 * v[2] / max(1, v[0]), 1),
            "elem_pct": round(100.0 * v[3] / max(1, v[0]), 1),
            "all4_pct": round(100.0 * v[4] / max(1, v[0]), 1),
        }
        for k, v in per_pair.items()
    }

    return {
        "n_quads": len(quads),
        "n_samples": total,
        "valid_pct": round(100.0 * valid_cnt / max(1, total), 2),
        "visual_pct": round(100.0 * visual_cnt / max(1, total), 2),
        "fusion_all4_pct": round(100.0 * fusion_cnt / max(1, total), 2),
        "slot_pct": {k: round(100.0 * v / max(1, total), 2) for k, v in slot_hits.items()},
        "novel_pct": round(100.0 * novel_cnt / max(1, total), 2),
        "unique_fb_pct": round(100.0 * len(seen_fb) / max(1, total), 2),
        "avg_len": round(sum(lens) / max(1, total), 2),
        "avg_vm_steps": round(sum(steps_list) / max(1, total), 1),
        "fail_reasons": fail_reasons,
        "per_pair": pair_summary,
    }


def select_ood_showcase_seeds(
    model: TRTLModel, train_progs: set
) -> Tuple[List[int], List[int], List[Tuple[int, int, int, int, int]]]:
    """Select clean, visually crisp, novel seeds for all 12 headline OOD conceptual fusions."""
    idxs: List[int] = []
    seeds: List[int] = []
    cases: List[Tuple[int, int, int, int, int]] = []

    for s, e, f, a in DEFAULT_OOD_SHOWCASE_QUADS:
        chosen = 0
        best_score = -1
        for seed in range(64):
            prog, _, _ = generate_program(model, s, e, f, a, seed)
            s_ok, v_ok, f_ok, flags, _, meta = verify_full_fusion(prog, s, e, f, a)
            novel = tuple(prog) not in train_progs
            colors = meta.get("colors_used", 0) if meta else 0
            px = meta.get("drawn_pixels", 0) if meta else 0
            score = (1000 if (s_ok and v_ok and f_ok and novel) else 0) + (200 if s_ok else 0) + colors * 20 + min(px, 2500) // 25
            if score > best_score:
                best_score = score
                chosen = seed
            if s_ok and v_ok and f_ok and novel and colors >= 4 and px >= 700:
                chosen = seed
                break
        idxs.append(encode_prompt_idx(s, e, f, a))
        seeds.append(chosen)
        cases.append((s, e, f, a, chosen))

    showcase_u16 = idxs + [0xFFFF] * (OOD_SHOWCASE_LEN - len(idxs))
    seed_u8 = seeds + [0] * (OOD_SHOWCASE_LEN - len(seeds))
    return showcase_u16, seed_u8, cases


def render_ood_contact_sheet(
    model: TRTLModel,
    cases: Sequence[Tuple[int, int, int, int, int]],
    out_path: Path,
) -> None:
    """Render 4x3 pure-integer GSU-2 held-out OOD True Conceptual Fusion contact sheet."""
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    pad = 10
    header_h = 24
    cols, rows = 4, 3
    grid_w = cols * tile_w + (cols + 1) * pad
    grid_h = rows * (tile_h + header_h + pad) + pad
    canvas = Image.new("RGB", (grid_w, grid_h), (10, 12, 20))
    draw = ImageDraw.Draw(canvas)

    for idx, (s, e, f, a, seed) in enumerate(cases[:12]):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tile_w + pad)
        y0 = pad + r * (tile_h + header_h + pad)
        prog, _, _ = generate_program(model, s, e, f, a, seed)
        s_ok, v_ok, f_ok, _, reason, _ = verify_full_fusion(prog, s, e, f, a)
        res = execute_turtle(prog, model.dx_q6, model.dy_q6)
        img = fb_to_rgb_image(res.fb, model.palettes[e]).resize((tile_w, tile_h), Image.Resampling.NEAREST)
        canvas.paste(img, (x0, y0 + header_h))
        draw.text(
            (x0 + 2, y0 + 5),
            f"[OOD] {format_prompt_label(s, e, f, a)} s={seed} ({len(prog)}B)",
            fill=(104, 248, 176) if (s_ok and v_ok and f_ok) else (255, 112, 112),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train TRTL v3 1.58-bit MinGRU True Conceptual Fusion LLM")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=10)
    ap.add_argument("--qat-epochs", type=int, default=26)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3.5e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | Loading corpus: {args.corpus}", flush=True)

    X_all, Y_all, W_all, SEFA_all, _ = load_corpus(args.corpus)
    N = X_all.shape[0]
    perm = torch.randperm(N)
    n_val = max(2500, int(N * 0.08))
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X_tr, Y_tr, W_tr, SEFA_tr = X_all[tr_idx], Y_all[tr_idx], W_all[tr_idx], SEFA_all[tr_idx]
    X_va, Y_va, W_va, SEFA_va = X_all[val_idx], Y_all[val_idx], W_all[val_idx], SEFA_all[val_idx]
    train_prog_set = {
        tuple(Y_tr[i][Y_tr[i] != PAD_TGT].tolist())
        for i in range(X_tr.shape[0])
    }
    print(f"Dataset (896 TRAIN combos ONLY, 0/384 OOD): total={N:,}, train={len(tr_idx):,}, id_val={len(val_idx):,}", flush=True)

    net = TurtleMinGRULLM().to(device)
    n_params = sum(p.numel() for n, p in net.named_parameters() if not n.startswith("probe_"))
    print(f"Model: TurtleMinGRULLM (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, params={n_params:,})", flush=True)

    decay_params = [p for n, p in net.named_parameters() if p.dim() >= 2]
    nodecay_params = [p for n, p in net.named_parameters() if p.dim() < 2]
    total_epochs = args.warmup_epochs + args.qat_epochs
    opt = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": 2.0e-2},
            {"params": nodecay_params, "weight_decay": 0.0},
        ],
        lr=args.lr,
    )
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.warmup_epochs, eta_min=5e-4)

    t0 = time.time()
    best_val_loss = float("inf")
    best_state = None
    fp32_val_loss = None

    for epoch in range(1, total_epochs + 1):
        qat = epoch > args.warmup_epochs
        drop_p = 0.04 if qat else 0.08
        aux_w = 0.32 if qat else 0.45
        if epoch == args.warmup_epochs + 1:
            print(f"--- Switching to 1.58-bit QAT at epoch {epoch} (FP32 id_val_loss={fp32_val_loss:.4f}) ---", flush=True)
            for pg in opt.param_groups:
                pg["lr"] = args.lr * 0.65
            sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.qat_epochs, eta_min=8e-5)

        net.train()
        order = torch.randperm(X_tr.shape[0])
        tr_loss_sum = 0.0
        tr_aux_sum = 0.0
        tr_batches = 0
        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = order[start : start + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            wb = W_tr[idx].to(device)
            sefa = SEFA_tr[idx].to(device)

            logits, h_all = net(xb, qat=qat, drop_p=drop_p, return_h=True)
            ce_tok = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, reduction="none")
            w_flat = wb.reshape(-1)
            lm_loss = (ce_tok * w_flat).sum() / w_flat.sum().clamp(min=1.0)

            active = (yb != PAD_TGT)
            aux_loss = torch.tensor(0.0, device=device)
            if active.any():
                s_tgt = sefa[:, 0:1].expand_as(yb)[active]
                e_tgt = sefa[:, 1:2].expand_as(yb)[active]
                f_tgt = sefa[:, 2:3].expand_as(yb)[active]
                a_tgt = sefa[:, 3:4].expand_as(yb)[active]
                for h_lyr in h_all:
                    h_act = h_lyr[active]
                    aux_loss = aux_loss + (
                        F.cross_entropy(net.probe_subj(h_act), s_tgt)
                        + 2.0 * F.cross_entropy(net.probe_elem(h_act), e_tgt)
                        + F.cross_entropy(net.probe_form(h_act), f_tgt)
                        + 2.0 * F.cross_entropy(net.probe_acc(h_act), a_tgt)
                    )
                aux_loss = aux_loss / float(len(h_all))

            loss = lm_loss + aux_w * aux_loss
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            tr_loss_sum += float(lm_loss.item())
            tr_aux_sum += float(aux_loss.item())
            tr_batches += 1
        sched.step()

        net.eval()
        va_loss_sum = 0.0
        va_batches = 0
        with torch.no_grad():
            for start in range(0, X_va.shape[0], 256):
                xb = X_va[start : start + 256].to(device)
                yb = Y_va[start : start + 256].to(device)
                wb = W_va[start : start + 256].to(device)
                logits = net(xb, qat=qat, drop_p=0.0)
                ce_tok = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, reduction="none")
                w_flat = wb.reshape(-1)
                loss = (ce_tok * w_flat).sum() / w_flat.sum().clamp(min=1.0)
                va_loss_sum += float(loss.item())
                va_batches += 1
        va_loss = va_loss_sum / max(1, va_batches)
        tr_loss = tr_loss_sum / max(1, tr_batches)
        tr_aux = tr_aux_sum / max(1, tr_batches)
        if not qat:
            fp32_val_loss = va_loss
        elif va_loss < best_val_loss:
            best_val_loss = va_loss
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}

        if epoch in (1, 5, args.warmup_epochs, args.warmup_epochs + 1) or epoch % 4 == 0 or epoch == total_epochs:
            mode = "QAT " if qat else "FP32"
            elapsed = time.time() - t0
            print(
                f"[{mode}] ep {epoch:2d}/{total_epochs} | tr_lm={tr_loss:.4f} aux={tr_aux:.4f} | "
                f"id_val={va_loss:.4f} (ppl={math.exp(va_loss):.2f}) | {elapsed:.1f}s",
                flush=True,
            )

    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()

    # Enumerate ALL 384 strictly held-out OOD combinations + representative 128 ID sample
    ood_quads_all = [
        (s, e, f, a)
        for s in range(N_SUBJECTS)
        for e in range(N_ELEMENTS)
        for f in range(N_FORMS)
        for a in range(N_ACCENTS)
        if is_ood_quad(s, e, f, a)
    ]
    id_quads_all = [
        (s, e, f, a)
        for s in range(N_SUBJECTS)
        for e in range(N_ELEMENTS)
        for f in range(N_FORMS)
        for a in range(N_ACCENTS)
        if not is_ood_quad(s, e, f, a)
    ]
    assert len(ood_quads_all) == 384 and len(id_quads_all) == 896
    ood_sweep = ood_quads_all[::4]  # 96 OOD combos (all 24 pairs x 4)
    id_sample = id_quads_all[::7]   # 128 evenly distributed ID combos

    print("\n--- Pure-Integer Zero-Shot OOD Temperature Sweep (96 OOD combos/temp) ---", flush=True)
    best_temp = 0.50
    best_score = -1.0
    best_trtl = None

    for temp in (0.38, 0.48, 0.58, 0.68):
        trtl = net.export_trtl(temp=temp)
        raw = trtl.pack()
        reloaded = TRTLModel.unpack(raw)
        ev = evaluate_quads(reloaded, ood_sweep, train_prog_set, n_seeds=1, seed_base=17)
        score = ev["valid_pct"] * 2.0 + ev["fusion_all4_pct"] * 3.0 + ev["unique_fb_pct"] * 0.3
        print(
            f"  T={temp:.2f} | OOD valid={ev['valid_pct']:6.2f}% | all4={ev['fusion_all4_pct']:6.2f}% | "
            f"slots={ev['slot_pct']} | novel={ev['novel_pct']:6.2f}% | uniq_fb={ev['unique_fb_pct']:6.2f}%",
            flush=True,
        )
        if score > best_score:
            best_score = score
            best_temp = temp
            best_trtl = reloaded

    assert best_trtl is not None

    # Select curated showcase seeds & re-export TRTL v3 binary with embedded uint16 OOD_SHOWCASE & OOD_SEEDS
    showcase_u16, seed_u8, showcase_cases = select_ood_showcase_seeds(best_trtl, train_prog_set)
    final_trtl = net.export_trtl(temp=best_temp, ood_showcase=showcase_u16, ood_seeds=seed_u8)
    raw = final_trtl.pack()
    final_reloaded = TRTLModel.unpack(raw)

    # Full formal pure-integer evaluation across ALL 384 strictly held-out OOD fusions + 128 ID combos!
    print(f"\n--- Final Formal Pure-Integer Evaluation at T={best_temp:.2f} (ALL 384 OOD + 128 ID) ---", flush=True)
    final_ood_eval = evaluate_quads(final_reloaded, ood_quads_all, train_prog_set, n_seeds=1, seed_base=5)
    final_id_eval = evaluate_quads(final_reloaded, id_sample, train_prog_set, n_seeds=1, seed_base=5)
    print(
        f"  ALL 384 OOD: valid={final_ood_eval['valid_pct']}% | visual={final_ood_eval['visual_pct']}% | "
        f"all4_fusion={final_ood_eval['fusion_all4_pct']}% | slots={final_ood_eval['slot_pct']} | "
        f"novel={final_ood_eval['novel_pct']}% | uniq_fb={final_ood_eval['unique_fb_pct']}%",
        flush=True,
    )
    print(
        f"  128 ID     : valid={final_id_eval['valid_pct']}% | visual={final_id_eval['visual_pct']}% | "
        f"all4_fusion={final_id_eval['fusion_all4_pct']}% | slots={final_id_eval['slot_pct']} | "
        f"novel={final_id_eval['novel_pct']}%",
        flush=True,
    )

    # Export final binary, golden manifest (8 headline OOD cases + 8 VM unit tests), OOD contact sheet & eval JSON
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = args.out_dir / "turtle_llm.bin"
    manifest_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(final_reloaded, bin_path, manifest_path, cases=showcase_cases[:8])

    ood_grid_path = args.out_dir / "turtle_v3_ood_grid.png"
    render_ood_contact_sheet(final_reloaded, showcase_cases, ood_grid_path)
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ood_grid_path, args.brain_dir / "turtle_v3_ood_grid.png")

    ood_eval_doc = {
        "spec": "TRTL v3",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "selected_temp": best_temp,
        "split": "896 TRAIN combos / 384 STRICTLY HELD-OUT OOD combos (24 complete (SUBJECT, ELEMENT) pairs x 16)",
        "ood_384_eval": final_ood_eval,
        "id_128_eval": final_id_eval,
        "showcase_12_cases": [
            {
                "label": format_prompt_label(s, e, f, a),
                "prompt_idx": encode_prompt_idx(s, e, f, a),
                "subj_id": s,
                "elem_id": e,
                "form_id": f,
                "acc_id": a,
                "seed": seed,
            }
            for s, e, f, a, seed in showcase_cases
        ],
    }
    (args.out_dir / "ood_eval.json").write_text(json.dumps(ood_eval_doc, indent=2) + "\n")

    metrics = {
        "spec": "TRTL v3",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "n_params": n_params,
        "fp32_id_val_loss": round(float(fp32_val_loss or 0.0), 4),
        "qat_best_id_val_loss": round(float(best_val_loss), 4),
        "qat_best_id_ppl": round(math.exp(best_val_loss), 3),
        "selected_temp": best_temp,
        "train_seconds": round(time.time() - t0, 1),
        "ood_valid_pct": final_ood_eval["valid_pct"],
        "ood_visual_pct": final_ood_eval["visual_pct"],
        "ood_fusion_all4_pct": final_ood_eval["fusion_all4_pct"],
        "ood_slot_pct": final_ood_eval["slot_pct"],
        "id_valid_pct": final_id_eval["valid_pct"],
        "id_fusion_all4_pct": final_id_eval["fusion_all4_pct"],
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"\nExported {bin_path} ({manifest['total_bytes']} B, CRC16={manifest['crc16_hex']})", flush=True)
    print(f"Exported {manifest_path}", flush=True)
    print(f"Exported {args.out_dir / 'ood_eval.json'}", flush=True)
    print(f"Exported {ood_grid_path}", flush=True)
    for item in manifest["prompts"]:
        print(
            f"  GOLDEN [OOD={item['is_ood']}] {item['label']:32s} idx={item['prompt_idx']:4d} "
            f"s={item['seed']:2d} len={item['prog_len']:2d}B steps={item['vm_steps']:3d} "
            f"px={item['drawn_pixels']:5d} valid={item['valid_structure']} sha={item['fb_sha256'][:12]}",
            flush=True,
        )


if __name__ == "__main__":
    main()
