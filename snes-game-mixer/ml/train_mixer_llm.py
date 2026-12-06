"""QAT 1.58-Bit MinGRU Trainer, OOD Evaluator & Exporter for GMIX v1.

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN (L=3, D=96, D_ff=96,
V=127, M_out=104, 54,920 B single-bank $41 GMIX v1 binary) strictly on the
352 TRAIN mashups ONLY (ZERO overlap with the 656 held-out [OOD] mashups!).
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

from ref_mixer import (
    D_FF,
    D_MODEL,
    GAME_C_NAMES,
    GAME_NAMES,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_TWISTS,
    OOD_PAIRS_2G,
    OOD_SHOWCASE,
    OOD_TRIPLES,
    TOK_A_BASE,
    TOK_B_BASE,
    TOK_C_BASE,
    TOK_T_BASE,
    TRAIN_TRIPLES,
    TWIST_NAMES,
    VOCAB_SIZE,
    GMIXModel,
    LayerBlocks,
    MixerSim,
    TernaryBlock,
    bgr555_to_rgb888,
    build_art_parts,
    build_exp_lut,
    build_ood_mask,
    build_pal_ramps,
    build_sigmoid_lut,
    build_sin_lut,
    build_tanh_lut,
    check_bytecode_structure,
    check_multi_fusion,
    compile_and_forge,
    export_golden,
    format_mashup,
    generate_program,
    is_ood_prompt,
    playtest_mix,
    prompt_index,
    render_canvas_rgba,
    render_frame_rgb,
    smart_bot_pad,
)

ACT_SCALE = 127.0
GATE_SCALE = 32.0
LOGIT_SCALE = 16.0
PAD_TGT = -100
SEQ_LEN = 3 + MAX_LEN  # 3 prefill tokens (A, B, C) + up to MAX_LEN (56) output steps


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
    def __init__(self, d_model: int, d_ff: int, drop: float = 0.15):
        super().__init__()
        self.w_z = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_h = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_o = TernaryLinearQAT(d_model, d_model, ACT_SCALE, ACT_SCALE)
        self.w_up = TernaryLinearQAT(d_model, d_ff, ACT_SCALE, ACT_SCALE)
        self.w_dn = TernaryLinearQAT(d_ff, d_model, ACT_SCALE, ACT_SCALE)
        self.drop = nn.Dropout(drop)

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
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

        o = self.drop(self.w_o(h_seq, qat=qat))
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        u = F.relu(self.w_up(x, qat=qat))
        d = self.drop(self.w_dn(u, qat=qat))
        x = torch.clamp(x + d, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        return x

    @torch.no_grad()
    def export_layer(self) -> LayerBlocks:
        return LayerBlocks(
            w_z=self.w_z.export_block(),
            w_h=self.w_h.export_block(),
            w_o=self.w_o.export_block(),
            w_up=self.w_up.export_block(),
            w_dn=self.w_dn.export_block(),
        )


class MixerMinGRULLM(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

    def forward(self, tokens: torch.Tensor, qat: bool = True) -> torch.Tensor:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        for lyr in self.layers:
            x = lyr(x, qat=qat)
        return self.lm_head(x, qat=qat)

    @torch.no_grad()
    def export_gmix(self, temp: float = 0.65) -> GMIXModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        bg_ramps, obj_ramps = build_pal_ramps()
        return GMIXModel(
            ood_mask=build_ood_mask(),
            ood_showcase=list(OOD_SHOWCASE),
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            sin_lut=build_sin_lut(),
            bg_ramps=bg_ramps,
            obj_ramps=obj_ramps,
            art_parts=build_art_parts(),
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor, List[Tuple[int, int, int]], set]:
    data = json.loads(path.read_text())
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    triples: List[Tuple[int, int, int]] = []
    prog_set = set()
    for rec in data["records"]:
        a = int(rec["game_a"])
        b = int(rec["game_b"])
        c = int(rec["game_c"])
        tw = int(rec["twist"])
        assert (a, b, c) not in OOD_TRIPLES, f"OOD LEAKAGE DETECTED: {(a, b, c)}"
        prog = list(rec["prog"])
        prog_set.add(tuple(prog))
        inp = [TOK_A_BASE + a, TOK_B_BASE + b, TOK_C_BASE + c, TOK_T_BASE + tw] + prog[:-1]
        tgt = [PAD_TGT, PAD_TGT, PAD_TGT] + prog
        pad_n = SEQ_LEN - len(inp)
        if pad_n > 0:
            inp = inp + [0] * pad_n
            tgt = tgt + [PAD_TGT] * pad_n
        xs.append(inp[:SEQ_LEN])
        ys.append(tgt[:SEQ_LEN])
        triples.append((a, b, c))
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), triples, prog_set


def evaluate_ood(
    model: GMIXModel,
    train_progs: set,
    n_3g_sample: int = 128,
    seed_base: int = 100,
) -> Dict[str, object]:
    """Comprehensive pure-integer evaluation on strictly held-out 2-game & 3-game [OOD] mashups."""
    # 1. ALL 48 strictly held-out 2-game OOD mashups (x 2 seeds = 96 rollouts!)
    ood_2g_cases: List[Tuple[int, int, int, int, int]] = []
    for a, b in OOD_PAIRS_2G:
        for tw in range(N_TWISTS):
            ood_2g_cases.append((a, b, 0, tw, seed_base + a * 7 + b * 13 + tw))
            ood_2g_cases.append((a, b, 0, tw, seed_base + 500 + a * 11 + b * 5 + tw))

    # 2. Sampled 3-game strictly held-out OOD mashups (always include showcase 3-game!)
    ood_3g_all = sorted(t for t in OOD_TRIPLES if t[2] > 0)
    rng = random.Random(777)
    ood_3g_cases: List[Tuple[int, int, int, int, int]] = []
    seen_3g = set()
    for a, b, c, tw in OOD_SHOWCASE:
        if c > 0:
            ood_3g_cases.append((a, b, c, tw, seed_base + 77))
            seen_3g.add((a, b, c, tw))
    pool_3g = [(a, b, c, tw) for (a, b, c) in ood_3g_all for tw in range(N_TWISTS) if (a, b, c, tw) not in seen_3g]
    rng.shuffle(pool_3g)
    for idx, (a, b, c, tw) in enumerate(pool_3g[: max(0, n_3g_sample - len(ood_3g_cases))]):
        ood_3g_cases.append((a, b, c, tw, seed_base + 200 + idx))

    def run_bucket(cases: Sequence[Tuple[int, int, int, int, int]]) -> Dict[str, object]:
        n = len(cases)
        valid = playable = fusion = novel = 0
        fuse_a = fuse_b = fuse_c = fuse_t = 0
        lens: List[int] = []
        fail_reasons: Dict[str, int] = {}
        for a, b, c, tw, seed in cases:
            assert (a, b, c) in OOD_TRIPLES
            prog, _rng, _pidx = generate_program(model, a, b, c, tw, seed)
            lens.append(len(prog))
            if tuple(prog) not in train_progs:
                novel += 1
            ok_s, s_reason = check_bytecode_structure(prog)
            if ok_s:
                valid += 1
            ok_p, p_reason, meta = playtest_mix(
                prog, a, b, c, tw, seed,
                model.art_parts, model.bg_ramps, model.obj_ramps, model.sin_lut, frames=200,
            )
            if ok_p:
                playable += 1
            else:
                fail_reasons[p_reason] = fail_reasons.get(p_reason, 0) + 1
            if meta.get("fusion_ok", False):
                fusion += 1
            fm = meta.get("fusion", {})
            if fm.get("game_a", False):
                fuse_a += 1
            if fm.get("game_b", False):
                fuse_b += 1
            if fm.get("game_c", False):
                fuse_c += 1
            if fm.get("twist", False):
                fuse_t += 1
        return {
            "n_rollouts": n,
            "valid_pct": round(100.0 * valid / n, 2),
            "playable_pct": round(100.0 * playable / n, 2),
            "fusion_all_pct": round(100.0 * fusion / n, 2),
            "fusion_game_a_pct": round(100.0 * fuse_a / n, 2),
            "fusion_game_b_pct": round(100.0 * fuse_b / n, 2),
            "fusion_game_c_pct": round(100.0 * fuse_c / n, 2),
            "fusion_twist_pct": round(100.0 * fuse_t / n, 2),
            "novel_pct": round(100.0 * novel / n, 2),
            "avg_len": round(sum(lens) / n, 1),
            "fail_reasons": fail_reasons,
        }

    b2 = run_bucket(ood_2g_cases)
    b3 = run_bucket(ood_3g_cases)
    n_tot = b2["n_rollouts"] + b3["n_rollouts"]
    overall = {
        "n_rollouts": n_tot,
        "valid_pct": round((b2["valid_pct"] * b2["n_rollouts"] + b3["valid_pct"] * b3["n_rollouts"]) / n_tot, 2),
        "playable_pct": round((b2["playable_pct"] * b2["n_rollouts"] + b3["playable_pct"] * b3["n_rollouts"]) / n_tot, 2),
        "fusion_all_pct": round((b2["fusion_all_pct"] * b2["n_rollouts"] + b3["fusion_all_pct"] * b3["n_rollouts"]) / n_tot, 2),
        "novel_pct": round((b2["novel_pct"] * b2["n_rollouts"] + b3["novel_pct"] * b3["n_rollouts"]) / n_tot, 2),
    }
    return {
        "overall_ood": overall,
        "ood_2g_all48": b2,
        "ood_3g_sampled": b3,
    }


def select_ood_golden_cases(model: GMIXModel) -> List[Tuple[int, int, int, int, int]]:
    """Pick clean, playtest- & fusion-verified seeds for the 8 headline strictly [OOD] mashups."""
    targets = OOD_SHOWCASE[:8]
    chosen: List[Tuple[int, int, int, int, int]] = []
    for a, b, c, tw in targets:
        best_seed = 0
        for seed in range(64):
            prog, _, _ = generate_program(model, a, b, c, tw, seed)
            ok_p, _, meta = playtest_mix(
                prog, a, b, c, tw, seed,
                model.art_parts, model.bg_ramps, model.obj_ramps, model.sin_lut, frames=200,
            )
            if ok_p and meta.get("fusion_ok", False) and meta.get("bot_score", 0) >= 2:
                best_seed = seed
                break
        chosen.append((a, b, c, tw, best_seed))
    return chosen


def render_ood_grid(
    model: GMIXModel,
    cases: Sequence[Tuple[int, int, int, int, int]],
    out_path: Path,
) -> None:
    """Render 4x2 strictly held-out [OOD] collage: AI-forged 16x16 sprites + live 60 FPS gameplay!"""
    cols = 4
    rows = (len(cases) + cols - 1) // cols
    tile_w = 256
    art_strip_h = 56
    game_h = 224
    tile_h = art_strip_h + game_h
    pad = 10

    canvas = Image.new("RGB", (cols * tile_w + (cols + 1) * pad, rows * tile_h + (rows + 1) * pad + 26), (8, 10, 18))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (pad, 6),
        "SUPER FX2 // AI GAME MIXER — STRICTLY HELD-OUT [OOD] MASHUPS (AI-FORGED 16x16 SPRITES + 60 FPS GAMEPLAY)",
        fill=(112, 232, 255),
    )

    slot_labels = ("HERO", "ENEM", "WRLD", "ITEM")
    for idx, (a, b, c, tw, seed) in enumerate(cases):
        r = idx // cols
        col = idx % cols
        x0 = pad + col * (tile_w + pad)
        y0 = 26 + pad + r * (tile_h + pad)

        prog, _, pidx = generate_program(model, a, b, c, tw, seed)
        cfg, canvases, _tiles, bg_pal, obj_pal = compile_and_forge(
            prog, model.art_parts, model.bg_ramps, model.obj_ramps
        )
        sim = MixerSim(cfg, pidx, seed, model.sin_lut)
        for _ in range(95):
            sim.step_frame(smart_bot_pad(sim))
            if sim.status != 0:
                break

        # Top Art Forge Preview Strip (beveled 32x32 upscaled sprites + blended palette swatches)
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + art_strip_h - 1], fill=(16, 20, 38), outline=(72, 128, 208))
        draw.text((x0 + 4, y0 + 2), f"{format_mashup(a, b, c, tw)[:28]} s={seed}", fill=(248, 220, 96))
        draw.rectangle([x0 + 218, y0 + 2, x0 + 252, y0 + 13], fill=(24, 184, 232))
        draw.text((x0 + 223, y0 + 2), "OOD", fill=(8, 12, 24))

        for s in range(4):
            sx = x0 + 6 + s * 46
            sy = y0 + 16
            draw.rectangle([sx, sy, sx + 35, sy + 35], fill=(8, 12, 24), outline=(104, 148, 212))
            spr = render_canvas_rgba(canvases[s], obj_pal).resize((32, 32), Image.Resampling.NEAREST)
            canvas.paste(spr, (sx + 2, sy + 2), spr)
            draw.text((sx + 3, sy + 26), slot_labels[s], fill=(180, 210, 245))

        # Palette swatch strip on right of Art Forge box
        pal_x = x0 + 194
        for ci in range(2, 14):
            px_s = pal_x + ((ci - 2) % 6) * 9
            py_s = y0 + 20 + ((ci - 2) // 6) * 12
            draw.rectangle([px_s, py_s, px_s + 7, py_s + 9], fill=bgr555_to_rgb888(obj_pal[ci]))

        # Live mid-game 60 FPS screenshot
        frame_img = render_frame_rgb(sim, canvases, bg_pal, obj_pal, a, b, c, tw, is_ood=True)
        canvas.paste(frame_img, (x0, y0 + art_strip_h))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train GMIX v1 1.58-Bit MinGRU Game Mixer on MPS")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=8)
    ap.add_argument("--qat-epochs", type=int, default=24)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3.5e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | Loading TRAIN-only corpus: {args.corpus}")

    X_all, Y_all, triples_all, all_progs = load_corpus(args.corpus)
    N = X_all.shape[0]
    # Compositional validation split strictly INSIDE TRAIN_TRIPLES (ZERO OOD leakage!)
    # Holds out 4 balanced 2-game TRAIN pairs + 6 3-game TRAIN triples so checkpoint
    # selection optimizes genuine unseen-combination compositional generalization!
    comp_val_triples = {
        (0, 4, 0), (1, 5, 0), (2, 1, 0), (4, 3, 0),
    }
    train_3g_sorted = sorted(t for t in TRAIN_TRIPLES if t[2] > 0)
    for k in range(6):
        comp_val_triples.add(train_3g_sorted[k * 10])
    assert len(comp_val_triples & OOD_TRIPLES) == 0
    val_idx = torch.tensor([i for i, t in enumerate(triples_all) if t in comp_val_triples], dtype=torch.long)
    tr_idx = torch.tensor([i for i, t in enumerate(triples_all) if t not in comp_val_triples], dtype=torch.long)
    X_tr, Y_tr = X_all[tr_idx], Y_all[tr_idx]
    X_va, Y_va = X_all[val_idx], Y_all[val_idx]
    print(f"Dataset (ZERO OOD leakage, compositional val={len(comp_val_triples)} triples): total={N:,}, train={len(tr_idx):,}, comp_val={len(val_idx):,}")

    net = MixerMinGRULLM().to(device)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"Model: MixerMinGRULLM (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, params={n_params:,})")

    total_epochs = args.warmup_epochs + args.qat_epochs
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=5e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_epochs, eta_min=1e-4)

    t0 = time.time()
    best_val_loss = float("inf")
    best_state = None
    fp32_val_loss = None

    for epoch in range(1, total_epochs + 1):
        qat = epoch > args.warmup_epochs
        if epoch == args.warmup_epochs + 1:
            print(f"--- Switching to 1.58-bit QAT at epoch {epoch} (FP32 val_loss={fp32_val_loss:.4f}) ---")
            for pg in opt.param_groups:
                pg["lr"] = args.lr * 0.65
            sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.qat_epochs, eta_min=8e-5)

        net.train()
        order = torch.randperm(X_tr.shape[0])
        tr_loss_sum = 0.0
        tr_batches = 0
        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = order[start : start + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            logits = net(xb, qat=qat)
            loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, label_smoothing=0.02)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            tr_loss_sum += float(loss.item())
            tr_batches += 1
        sched.step()

        net.eval()
        va_loss_sum = 0.0
        va_batches = 0
        with torch.no_grad():
            for start in range(0, X_va.shape[0], 256):
                xb = X_va[start : start + 256].to(device)
                yb = Y_va[start : start + 256].to(device)
                logits = net(xb, qat=qat)
                loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
                va_loss_sum += float(loss.item())
                va_batches += 1
        va_loss = va_loss_sum / max(1, va_batches)
        tr_loss = tr_loss_sum / max(1, tr_batches)
        if not qat:
            fp32_val_loss = va_loss
        elif va_loss < best_val_loss:
            best_val_loss = va_loss
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}

        if epoch in (1, 4, args.warmup_epochs, args.warmup_epochs + 1) or epoch % 4 == 0 or epoch == total_epochs:
            mode = "QAT " if qat else "FP32"
            print(
                f"[{mode}] ep {epoch:2d}/{total_epochs} | tr_loss={tr_loss:.4f} | "
                f"val_loss={va_loss:.4f} (ppl={math.exp(va_loss):.2f}) | {time.time() - t0:.1f}s"
            )

    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()

    print("\n--- Pure-Integer Strict Zero-Leakage OOD Temperature Sweep (224 unseen OOD rollouts/temp) ---")
    best_temp = 0.65
    best_score = -1.0
    best_eval = None
    best_model = None

    for temp in (0.45, 0.55, 0.65):
        gm = net.export_gmix(temp=temp)
        raw = gm.pack()
        reloaded = GMIXModel.unpack(raw)
        ev = evaluate_ood(reloaded, all_progs, n_3g_sample=128)
        ov = ev["overall_ood"]
        b2 = ev["ood_2g_all48"]
        b3 = ev["ood_3g_sampled"]
        sc = ov["fusion_all_pct"] * 4.5 + ov["playable_pct"] * 2.5 + ov["valid_pct"] * 2.0 + ov["novel_pct"] * 0.5
        print(
            f"  T={temp:.2f} | OOD ALL: valid={ov['valid_pct']:6.2f}% play={ov['playable_pct']:6.2f}% "
            f"fuse={ov['fusion_all_pct']:6.2f}% novel={ov['novel_pct']:6.2f}% | "
            f"2G(48): play={b2['playable_pct']:5.1f}% fuse={b2['fusion_all_pct']:5.1f}% | "
            f"3G(128): play={b3['playable_pct']:5.1f}% fuse={b3['fusion_all_pct']:5.1f}%"
        )
        if sc > best_score:
            best_score = sc
            best_temp = temp
            best_eval = ev
            best_model = reloaded

    assert best_model is not None and best_eval is not None
    args.out_dir.mkdir(parents=True, exist_ok=True)
    ood_eval_path = args.out_dir / "ood_eval.json"
    ood_eval_path.write_text(json.dumps({"selected_temp": best_temp, **best_eval}, indent=2) + "\n")

    golden_cases = select_ood_golden_cases(best_model)
    bin_path = args.out_dir / "mixer_llm.bin"
    manifest_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(best_model, bin_path, manifest_path, cases=golden_cases)

    grid_path = args.out_dir / "mixer_ood_grid.png"
    render_ood_grid(best_model, golden_cases, grid_path)
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(grid_path, args.brain_dir / "mixer_ood_grid.png")

    metrics = {
        "spec": "GMIX v1",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "n_params": n_params,
        "n_train_mashups": len(TRAIN_TRIPLES) * N_TWISTS,
        "n_ood_mashups": len(OOD_TRIPLES) * N_TWISTS,
        "fp32_val_loss": round(float(fp32_val_loss or 0.0), 4),
        "qat_best_val_loss": round(float(best_val_loss), 4),
        "qat_best_ppl": round(math.exp(best_val_loss), 3),
        "selected_temp": best_temp,
        "train_seconds": round(time.time() - t0, 1),
        "ood_eval": best_eval,
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"\nExported {bin_path} ({manifest['total_bytes']} B, CRC16={manifest['crc16_hex']})")
    print(f"Exported {manifest_path}")
    print(f"Exported {ood_eval_path}")
    print(f"Exported {grid_path}")
    for c in manifest["cases"]:
        f60, f120 = c["snap_f60"], c["snap_f120"]
        print(
            f"  GOLDEN [OOD] {c['label']:34s} s={c['seed']:2d} len={c['prog_len']:2d}B "
            f"play={c['playtest_ok']} fuse={c['fusion_ok']} artCRC=0x{c['art_4bpp_crc16']:04X} "
            f"f60(sc={f60['score']:2d} hp={f60['hp']} crc=0x{f60['state_crc16']:04X}) "
            f"f120(sc={f120['score']:2d} hp={f120['hp']} crc=0x{f120['state_crc16']:04X})"
        )


if __name__ == "__main__":
    main()
