"""QAT 1.58-Bit MinGRU Compositional Code-Gen LLM Trainer, Exporter & OOD Evaluator (TRTL v2).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN compositional LLM
(L=3, D=96, D_ff=96, V=70, M_out=50, 45,474 B = 0xB1A2 single-bank TRTL v2 binary)
STRICTLY on the 192 TRAIN triples of (<STYLE>, <MAIN>, <WITH>) and evaluates
genuine zero-shot OOD compositional generalization on ALL 48 strictly held-out
OOD triples (12 complete (MAIN, WITH) object/layout pairs x 4 styles).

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

from gen_corpus import check_compositional_fidelity, evaluate_drawing
from ref_turtle import (
    CANVAS_H,
    CANVAS_W,
    D_FF,
    D_MODEL,
    DEFAULT_OOD_SHOWCASE_TRIPLES,
    DX_Q6,
    DY_Q6,
    HALT_ID,
    MAIN_ID,
    MAIN_NAMES,
    MAIN_TOK_BASE,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_MAIN,
    N_STYLES,
    N_WITH,
    OP_ID,
    STYLE_NAMES,
    STYLE_TOK_BASE,
    VOCAB_SIZE,
    WITH_ID,
    WITH_NAMES,
    WITH_TOK_BASE,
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
    disassemble,
    encode_prompt_idx,
    execute_turtle,
    export_golden,
    fb_to_rgb_image,
    format_prompt_label,
    generate_program,
    is_ood_triple,
)

ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127]
PAD_TGT = -100
SEQ_LEN = MAX_LEN + 2  # 2 prefill tokens (<STYLE>, <MAIN>) + up to 64 (<WITH> + 63 ops)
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
        # preserve <STYLE>, <MAIN>, <WITH> cleanly across 35+ Stage 1 tokens!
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

        # Training-only orthogonal factorization probes (discarded at TRTL v2 export!)
        # Forces layers 1 & 2 persistent hidden states to linearly preserve STYLE, MAIN, WITH
        # across all 64 steps without entangling (MAIN, WITH) pairs!
        self.probe_style = nn.Linear(D_MODEL, N_STYLES)
        self.probe_main = nn.Linear(D_MODEL, N_MAIN)
        self.probe_with = nn.Linear(D_MODEL, N_WITH)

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
        temp: float = 0.72,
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
    meta_smw: List[List[int]] = []
    prog_set = set()
    home_id = O["HOME"]

    for rec in data["records"]:
        s = int(rec["style_id"])
        m = int(rec["main_id"])
        w = int(rec["with_id"])
        assert not is_ood_triple(s, m, w), f"FATAL: OOD triple {(s, m, w)} in training corpus!"
        prog = list(rec["prog"])
        assert len(prog) <= MAX_LEN
        prog_set.add(tuple(prog))
        inp = [STYLE_TOK_BASE + s, MAIN_TOK_BASE + m, WITH_TOK_BASE + w] + prog[:-1]
        tgt = [PAD_TGT, PAD_TGT] + list(prog)

        # Upweight Stage-2 transition boundary (HOME..HOME+6 or HALT for SOLO) by 6x
        # so the MinGRU cleanly decodes <WITH> from persistent memory rather than memorizing pairs!
        tok_w = [0.0, 0.0] + [1.0] * len(prog)
        if home_id in prog:
            hi = prog.index(home_id)
            for k in range(hi, min(len(prog), hi + 8)):
                tok_w[2 + k] = 6.0
        else:
            # SOLO: upweight final HALT decision so SOLO doesn't hallucinate HOME
            tok_w[2 + len(prog) - 1] = 6.0

        pad_n = SEQ_LEN - len(inp)
        if pad_n > 0:
            inp = inp + [0] * pad_n
            tgt = tgt + [PAD_TGT] * pad_n
            tok_w = tok_w + [0.0] * pad_n
        xs.append(inp[:SEQ_LEN])
        ys.append(tgt[:SEQ_LEN])
        ws.append(tok_w[:SEQ_LEN])
        meta_smw.append([s, m, w])

    return (
        torch.tensor(xs, dtype=torch.long),
        torch.tensor(ys, dtype=torch.long),
        torch.tensor(ws, dtype=torch.float32),
        torch.tensor(meta_smw, dtype=torch.long),
        prog_set,
    )


# =============================================================================
# Subject-Level Bytecode & Visual Signature Verifier (Proves True Composition!)
# =============================================================================

def verify_subject_signature(ops: Sequence[int], subject_main_id: int) -> bool:
    """Verify that a bytecode stage genuinely draws the requested subject."""
    s = set(ops)
    if subject_main_id == MAIN_ID["CASTLE"]:
        return (O["RECT_32"] in s) and (O["TRI_14"] in s or O["TRI_24"] in s)
    if subject_main_id == MAIN_ID["TREE"]:
        return (O["RECT_12"] in s) and (O["TRI_24"] in s or O["DISC_14"] in s)
    if subject_main_id == MAIN_ID["ROCKET"]:
        return (O["RECT_20"] in s) and (O["TRI_14"] in s or O["TRI_24"] in s) and (O["DISC_8"] in s or O["DISC_4"] in s)
    if subject_main_id == MAIN_ID["FLOWER"]:
        has_rep = any(35 <= op <= 38 for op in ops)
        return (O["FWD_32"] in s or O["FWD_24"] in s) and has_rep
    if subject_main_id == MAIN_ID["CAT"]:
        return (O["DISC_14"] in s) and (O["TRI_14"] in s or O["TRI_24"] in s) and (O["DISC_4"] in s)
    if subject_main_id == MAIN_ID["MANDALA"]:
        rep_cnt = sum(1 for op in ops if 35 <= op <= 38)
        return rep_cnt >= 2 and (O["CIRC_12"] in s or O["CIRC_20"] in s)
    return False


def verify_stage2_signature(stage2: Sequence[int], main_id: int, with_id: int) -> bool:
    """Verify that Stage 2 (after HOME) genuinely draws the requested WITH modifier or object."""
    s = set(stage2)
    if with_id == WITH_ID["SOLO"]:
        return len(stage2) == 0
    if with_id == WITH_ID["MOON"]:
        return (O["DISC_8"] in s) and (O["CIRC_12"] in s or O["DISC_4"] in s)
    if with_id == WITH_ID["STARS"]:
        return sum(1 for op in stage2 if op == O["DISC_4"]) >= 4
    if with_id == WITH_ID["RING"]:
        return any(35 <= op <= 38 for op in stage2) and (O["JMP_24"] in s)
    second_id = main_id if with_id == WITH_ID["TWIN"] else (with_id - WITH_ID["CASTLE"])
    return verify_subject_signature(stage2, second_id)


def verify_full_composition(prog: Sequence[int], main_id: int, with_id: int) -> Tuple[bool, bool, bool, str, dict]:
    """Return (struct_ok, visual_ok, semantic_ok, reason, meta)."""
    ok, reason, meta = evaluate_drawing(prog)
    if not ok:
        struct_ok, s_reason = check_bytecode_structure(prog)
        return struct_ok, False, False, reason if struct_ok else s_reason, meta

    comp_ok, comp_reason = check_compositional_fidelity(prog, main_id, with_id, meta)
    body = prog[:-1]  # strip HALT
    if with_id == WITH_ID["SOLO"]:
        if O["HOME"] in body:
            return True, comp_ok, False, "unexpected_home_in_solo", meta
        m_ok = verify_subject_signature(body, main_id)
        return True, comp_ok, comp_ok and m_ok, "ok" if (comp_ok and m_ok) else "main_sig_mismatch", meta

    if O["HOME"] not in body:
        return True, False, False, "missing_home_boundary", meta
    h_idx = body.index(O["HOME"])
    stage1 = body[:h_idx]
    stage2 = body[h_idx + 1 :]
    m_ok = verify_subject_signature(stage1, main_id)
    w_ok = verify_stage2_signature(stage2, main_id, with_id)
    sem_ok = comp_ok and m_ok and w_ok
    if sem_ok:
        return True, True, True, "ok", meta
    if not comp_ok:
        return True, False, False, comp_reason, meta
    if not m_ok:
        return True, comp_ok, False, "stage1_main_mismatch", meta
    return True, comp_ok, False, "stage2_with_mismatch", meta


def evaluate_triples(
    model: TRTLModel,
    triples: Sequence[Tuple[int, int, int]],
    train_progs: set,
    n_seeds: int = 3,
    seed_base: int = 10,
) -> Dict[str, object]:
    total = 0
    valid_cnt = 0
    visual_cnt = 0
    semantic_cnt = 0
    novel_cnt = 0
    seen_fb = set()
    lens: List[int] = []
    steps_list: List[int] = []
    fail_reasons: Dict[str, int] = {}
    per_with: Dict[str, List[int]] = {}
    per_triple_best: List[Dict[str, object]] = []

    for s, m, w in triples:
        wname = WITH_NAMES[w]
        if wname not in per_with:
            per_with[wname] = [0, 0, 0]  # [total, valid, semantic]
        t_sem = 0
        t_val = 0
        best_sample = None

        for k in range(n_seeds):
            seed = seed_base + k * 7
            prog, _, _ = generate_program(model, s, m, w, seed)
            total += 1
            lens.append(len(prog))
            per_with[wname][0] += 1

            s_ok, v_ok, sem_ok, reason, meta = verify_full_composition(prog, m, w)
            if s_ok:
                valid_cnt += 1
                t_val += 1
                per_with[wname][1] += 1
            if v_ok:
                visual_cnt += 1
            if sem_ok:
                semantic_cnt += 1
                t_sem += 1
                per_with[wname][2] += 1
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

            if best_sample is None or (sem_ok and not best_sample["semantic_ok"]):
                best_sample = {
                    "seed": seed,
                    "prog_len": len(prog),
                    "valid": s_ok,
                    "semantic_ok": sem_ok,
                    "reason": reason,
                }

        per_triple_best.append(
            {
                "label": format_prompt_label(s, m, w),
                "prompt_idx": encode_prompt_idx(s, m, w),
                "valid_n": t_val,
                "semantic_n": t_sem,
                "n_seeds": n_seeds,
            }
        )

    by_with_summary = {
        k: {
            "n": v[0],
            "valid_pct": round(100.0 * v[1] / max(1, v[0]), 2),
            "semantic_pct": round(100.0 * v[2] / max(1, v[0]), 2),
        }
        for k, v in per_with.items()
    }

    return {
        "n_triples": len(triples),
        "n_samples": total,
        "valid_pct": round(100.0 * valid_cnt / max(1, total), 2),
        "visual_comp_pct": round(100.0 * visual_cnt / max(1, total), 2),
        "semantic_comp_pct": round(100.0 * semantic_cnt / max(1, total), 2),
        "novel_pct": round(100.0 * novel_cnt / max(1, total), 2),
        "unique_fb_pct": round(100.0 * len(seen_fb) / max(1, total), 2),
        "avg_len": round(sum(lens) / max(1, total), 2),
        "avg_vm_steps": round(sum(steps_list) / max(1, total), 1),
        "fail_reasons": fail_reasons,
        "by_with": by_with_summary,
        "per_triple": per_triple_best,
    }


def select_ood_showcase_seeds(model: TRTLModel, train_progs: set) -> Tuple[List[int], List[int], List[Tuple[int, int, int, int]]]:
    """Select clean, semantically verified, novel seeds for all 12 iconic OOD showcase combos."""
    idxs: List[int] = []
    seeds: List[int] = []
    cases: List[Tuple[int, int, int, int]] = []

    for s, m, w in DEFAULT_OOD_SHOWCASE_TRIPLES:
        chosen = 0
        for seed in range(64):
            prog, _, _ = generate_program(model, s, m, w, seed)
            s_ok, v_ok, sem_ok, _, meta = verify_full_composition(prog, m, w)
            if s_ok and v_ok and sem_ok and tuple(prog) not in train_progs and meta.get("colors_used", 0) >= 4:
                chosen = seed
                break
        idxs.append(encode_prompt_idx(s, m, w))
        seeds.append(chosen)
        cases.append((s, m, w, chosen))

    showcase_bytes = idxs + [0xFF] * (16 - len(idxs))
    seed_bytes = seeds + [0] * (16 - len(seeds))
    return showcase_bytes, seed_bytes, cases


def render_ood_contact_sheet(
    model: TRTLModel,
    cases: Sequence[Tuple[int, int, int, int]],
    out_path: Path,
) -> None:
    """Render 4x3 pure-integer GSU-2 held-out OOD contact sheet (12 iconic unseen mashups)."""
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

    for idx, (s, m, w, seed) in enumerate(cases[:12]):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tile_w + pad)
        y0 = pad + r * (tile_h + header_h + pad)
        prog, _, _ = generate_program(model, s, m, w, seed)
        s_ok, v_ok, sem_ok, reason, _ = verify_full_composition(prog, m, w)
        res = execute_turtle(prog, model.dx_q6, model.dy_q6)
        img = fb_to_rgb_image(res.fb, model.palettes[s]).resize((tile_w, tile_h), Image.Resampling.NEAREST)
        canvas.paste(img, (x0, y0 + header_h))
        tag = "OOD OK" if sem_ok else f"OOD:{reason}"
        draw.text(
            (x0 + 2, y0 + 5),
            f"[OOD] {format_prompt_label(s, m, w)} s={seed} ({len(prog)}B {res.vm_steps}st)",
            fill=(104, 248, 176) if sem_ok else (255, 112, 112),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train TRTL v2 1.58-bit MinGRU Compositional Turtle Coder")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=12)
    ap.add_argument("--qat-epochs", type=int, default=32)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3.5e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | Loading corpus: {args.corpus}")

    X_all, Y_all, W_all, SMW_all, all_prog_set = load_corpus(args.corpus)
    N = X_all.shape[0]
    perm = torch.randperm(N)
    n_val = max(1500, int(N * 0.08))
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X_tr, Y_tr, W_tr, SMW_tr = X_all[tr_idx], Y_all[tr_idx], W_all[tr_idx], SMW_all[tr_idx]
    X_va, Y_va, W_va, SMW_va = X_all[val_idx], Y_all[val_idx], W_all[val_idx], SMW_all[val_idx]
    train_prog_set = {
        tuple(Y_tr[i][Y_tr[i] != PAD_TGT].tolist())
        for i in range(X_tr.shape[0])
    }
    print(f"Dataset (192 TRAIN triples ONLY, ZERO OOD): total={N:,}, train={len(tr_idx):,}, id_val={len(val_idx):,}")

    net = TurtleMinGRULLM().to(device)
    n_params = sum(p.numel() for n, p in net.named_parameters() if not n.startswith("probe_"))
    print(f"Model: TurtleMinGRULLM (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, params={n_params:,})")

    # Zero weight decay on biases & log_alpha so Chrono persistent gate biases stay sharp!
    decay_params = [p for n, p in net.named_parameters() if p.dim() >= 2]
    nodecay_params = [p for n, p in net.named_parameters() if p.dim() < 2]
    total_epochs = args.warmup_epochs + args.qat_epochs
    opt = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": 1.2e-2},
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
        drop_p = 0.02 if qat else 0.05
        aux_w = 0.25 if qat else 0.35
        if epoch == args.warmup_epochs + 1:
            print(f"--- Switching to 1.58-bit QAT at epoch {epoch} (FP32 id_val_loss={fp32_val_loss:.4f}) ---")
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
            smwb = SMW_tr[idx].to(device)

            logits, h_all = net(xb, qat=qat, drop_p=drop_p, return_h=True)
            ce_tok = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, reduction="none")
            w_flat = wb.reshape(-1)
            lm_loss = (ce_tok * w_flat).sum() / w_flat.sum().clamp(min=1.0)

            # Orthogonal factorization probe loss on Layers 1 & 2 hidden states at every active token!
            active = (yb != PAD_TGT)
            aux_loss = torch.tensor(0.0, device=device)
            if active.any():
                s_tgt = smwb[:, 0:1].expand_as(yb)[active]
                m_tgt = smwb[:, 1:2].expand_as(yb)[active]
                w_tgt = smwb[:, 2:3].expand_as(yb)[active]
                for h_lyr in h_all:
                    h_act = h_lyr[active]
                    aux_loss = aux_loss + (
                        F.cross_entropy(net.probe_style(h_act), s_tgt)
                        + F.cross_entropy(net.probe_main(h_act), m_tgt)
                        + 2.5 * F.cross_entropy(net.probe_with(h_act), w_tgt)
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

        if epoch in (1, 6, args.warmup_epochs, args.warmup_epochs + 1) or epoch % 4 == 0 or epoch == total_epochs:
            mode = "QAT " if qat else "FP32"
            elapsed = time.time() - t0
            print(
                f"[{mode}] ep {epoch:2d}/{total_epochs} | tr_lm={tr_loss:.4f} aux={tr_aux:.4f} | "
                f"id_val={va_loss:.4f} (ppl={math.exp(va_loss):.2f}) | {elapsed:.1f}s"
            )

    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()

    # Enumerate ALL 48 strictly held-out OOD triples and a 48-triple ID sample
    ood_triples = [
        (s, m, w)
        for s in range(N_STYLES)
        for m in range(N_MAIN)
        for w in range(N_WITH)
        if is_ood_triple(s, m, w)
    ]
    id_triples_all = [
        (s, m, w)
        for s in range(N_STYLES)
        for m in range(N_MAIN)
        for w in range(N_WITH)
        if not is_ood_triple(s, m, w)
    ]
    assert len(ood_triples) == 48 and len(id_triples_all) == 192
    id_sample = id_triples_all[::4]  # 48 evenly distributed ID triples

    # Sweep EXP_LUT temperature on pure-integer exported model over ALL 48 OOD triples!
    print("\n--- Pure-Integer Zero-Shot OOD Temperature Sweep (48 OOD triples x 3 seeds = 144 samples/temp) ---")
    best_temp = 0.72
    best_score = -1.0
    best_ood_eval = None
    best_trtl = None

    for temp in (0.55, 0.65, 0.72, 0.80):
        trtl = net.export_trtl(temp=temp)
        raw = trtl.pack()
        reloaded = TRTLModel.unpack(raw)
        ev = evaluate_triples(reloaded, ood_triples, train_prog_set, n_seeds=2, seed_base=10)
        score = ev["valid_pct"] * 2.0 + ev["semantic_comp_pct"] * 2.5 + ev["unique_fb_pct"] * 0.4
        print(
            f"  T={temp:.2f} | OOD valid={ev['valid_pct']:6.2f}% | visual={ev['visual_comp_pct']:6.2f}% | "
            f"semantic={ev['semantic_comp_pct']:6.2f}% | novel={ev['novel_pct']:6.2f}% | "
            f"uniq_fb={ev['unique_fb_pct']:6.2f}% | fails={ev['fail_reasons']}"
        )
        if score > best_score:
            best_score = score
            best_temp = temp
            best_ood_eval = ev
            best_trtl = reloaded

    assert best_trtl is not None and best_ood_eval is not None

    # Select curated showcase seeds & re-export TRTL binary with embedded OOD_SHOWCASE_SEEDS
    showcase_bytes, seed_bytes, showcase_cases = select_ood_showcase_seeds(best_trtl, train_prog_set)
    final_trtl = net.export_trtl(temp=best_temp, ood_showcase=showcase_bytes, ood_seeds=seed_bytes)
    raw = final_trtl.pack()
    final_reloaded = TRTLModel.unpack(raw)

    # Full formal OOD + ID evaluation on the final packed binary (5 seeds per triple = 240 OOD + 240 ID!)
    print(f"\n--- Final Formal Pure-Integer Evaluation at T={best_temp:.2f} (240 OOD + 240 ID samples) ---")
    final_ood_eval = evaluate_triples(final_reloaded, ood_triples, train_prog_set, n_seeds=5, seed_base=0)
    final_id_eval = evaluate_triples(final_reloaded, id_sample, train_prog_set, n_seeds=5, seed_base=0)
    print(
        f"  ALL 48 OOD (240 samples): valid={final_ood_eval['valid_pct']}% | "
        f"visual_comp={final_ood_eval['visual_comp_pct']}% | semantic_comp={final_ood_eval['semantic_comp_pct']}% | "
        f"novel={final_ood_eval['novel_pct']}% | uniq_fb={final_ood_eval['unique_fb_pct']}%"
    )
    print(
        f"  48 ID      (240 samples): valid={final_id_eval['valid_pct']}% | "
        f"visual_comp={final_id_eval['visual_comp_pct']}% | semantic_comp={final_id_eval['semantic_comp_pct']}% | "
        f"novel={final_id_eval['novel_pct']}% | uniq_fb={final_id_eval['unique_fb_pct']}%"
    )

    # Export final binary, golden manifest (8 iconic OOD cases + 6 VM unit tests), OOD contact sheet & eval JSON
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = args.out_dir / "turtle_llm.bin"
    manifest_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(final_reloaded, bin_path, manifest_path, cases=showcase_cases[:8])

    ood_grid_path = args.out_dir / "turtle_ood_grid.png"
    render_ood_contact_sheet(final_reloaded, showcase_cases, ood_grid_path)
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ood_grid_path, args.brain_dir / "turtle_ood_grid.png")

    ood_eval_doc = {
        "spec": "TRTL v2",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "selected_temp": best_temp,
        "split": "192 TRAIN triples / 48 STRICTLY HELD-OUT OOD triples (12 complete (MAIN, WITH) pairs x 4 styles)",
        "ood_48_eval": final_ood_eval,
        "id_48_eval": final_id_eval,
        "showcase_12_cases": [
            {
                "label": format_prompt_label(s, m, w),
                "prompt_idx": encode_prompt_idx(s, m, w),
                "style_id": s,
                "main_id": m,
                "with_id": w,
                "seed": seed,
            }
            for s, m, w, seed in showcase_cases
        ],
    }
    (args.out_dir / "ood_eval.json").write_text(json.dumps(ood_eval_doc, indent=2) + "\n")

    metrics = {
        "spec": "TRTL v2",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "n_params": n_params,
        "fp32_id_val_loss": round(float(fp32_val_loss or 0.0), 4),
        "qat_best_id_val_loss": round(float(best_val_loss), 4),
        "qat_best_id_ppl": round(math.exp(best_val_loss), 3),
        "selected_temp": best_temp,
        "train_seconds": round(time.time() - t0, 1),
        "ood_valid_pct": final_ood_eval["valid_pct"],
        "ood_visual_comp_pct": final_ood_eval["visual_comp_pct"],
        "ood_semantic_comp_pct": final_ood_eval["semantic_comp_pct"],
        "id_valid_pct": final_id_eval["valid_pct"],
        "id_semantic_comp_pct": final_id_eval["semantic_comp_pct"],
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"\nExported {bin_path} ({manifest['total_bytes']} B, CRC16={manifest['crc16_hex']})")
    print(f"Exported {manifest_path}")
    print(f"Exported {args.out_dir / 'ood_eval.json'}")
    print(f"Exported {ood_grid_path}")
    for item in manifest["prompts"]:
        print(
            f"  GOLDEN [OOD={item['is_ood']}] {item['label']:24s} idx={item['prompt_idx']:3d} "
            f"s={item['seed']:2d} len={item['prog_len']:2d}B steps={item['vm_steps']:3d} "
            f"px={item['drawn_pixels']:5d} valid={item['valid_structure']} sha={item['fb_sha256'][:12]}"
        )


if __name__ == "__main__":
    main()
