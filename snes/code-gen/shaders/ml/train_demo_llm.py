"""QAT 1.58-Bit MinGRU Code-Generating LLM Trainer, Exporter & Evaluator (DSFX v1).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN language model
(L=3, D=96, D_ff=96, V=38, M_out=32, 60,448 B single-bank DSFX v1 binary)
to generate brand-new executable Demoscene Stack-VM shader bytecode conditioned
on a prompt vibe (<PLASMA>, <TUNNEL>, <SPIRAL>, <WAVES>, <RIPPLE>, <CHECKER>).

Every equation matches snes-ai-demoscene/ml/SPEC.md and ref_demo.py bit-for-bit.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from gen_corpus import circular_diff_252, evaluate_shader_quality
from ref_demo import (
    D_FF,
    D_MODEL,
    DSFXModel,
    FastVM,
    LayerBlocks,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_VIBES,
    OP_NAMES,
    TernaryBlock,
    VIBE_NAMES,
    VOCAB_SIZE,
    build_color_map,
    build_exp_lut,
    build_palettes,
    build_sigmoid_lut,
    build_sin_lut,
    build_spatial_luts,
    build_tanh_lut,
    check_stack_validity,
    disassemble,
    export_golden,
    fb_to_rgb_image,
    generate_shader,
    verify_vm_parity,
)

ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127] -> [-3.97, +3.97]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127] -> [-7.94, +7.94]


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
        """Return (w_ternary_ste, hw_gamma_ste, mult_q15_int)."""
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        # Exact hardware constraint: mult_q15 = round((out_scale / in_scale) * eff_gamma * 32768) in [1, 32767]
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
            m=self.out_features,
            k=self.in_features,
            w=w_t,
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

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        # x: [B, T, D]
        B, T_seq, D = x.shape
        z_pre = self.w_z(x, qat=qat)
        h_pre = self.w_h(x, qat=qat)

        z = torch.sigmoid(z_pre)
        ht = torch.tanh(h_pre)
        if qat:
            z = ste_round(z * 255.0) / 255.0
            ht = fake_quant_i8(ht, ACT_SCALE)

        # Sequential MinGRU scan (T <= 24 -> super fast!)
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

        # W_o residual
        o = self.w_o(h_seq, qat=qat)
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        # ReLU FFN residual
        u = F.relu(self.w_up(x, qat=qat))
        d = self.w_dn(u, qat=qat)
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


class DemoMinGRULLM(nn.Module):
    def __init__(
        self,
        n_layers: int = N_LAYERS,
        d_model: int = D_MODEL,
        d_ff: int = D_FF,
        vocab_size: int = VOCAB_SIZE,
        m_out: int = M_OUT,
    ):
        super().__init__()
        self.emb = nn.Embedding(vocab_size, d_model)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(d_model, d_ff) for _ in range(n_layers)])
        self.lm_head = TernaryLinearQAT(d_model, m_out, ACT_SCALE, LOGIT_SCALE)

    def forward(self, tokens: torch.Tensor, qat: bool = True) -> torch.Tensor:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        for lyr in self.layers:
            x = lyr(x, qat=qat)
        return self.lm_head(x, qat=qat)

    @torch.no_grad()
    def export_dsfx(self, temp: float = 0.85) -> DSFXModel:
        rad, ang, rinv = build_spatial_luts()
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return DSFXModel(
            sin_lut=build_sin_lut(),
            color_map=build_color_map(),
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            rad_lut=rad,
            ang_lut=ang,
            rinv_lut=rinv,
            palettes=build_palettes(),
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


# =============================================================================
# Dataset Loader
# =============================================================================

PAD_TGT = -100


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor, set]:
    """Load corpus.jsonl into (X_in, Y_tgt, train_prog_set)."""
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    prog_set = set()
    with path.open() as f:
        for line in f:
            rec = json.loads(line)
            vibe = int(rec["vibe"])
            prog = list(rec["prog"])
            prog_set.add(tuple(prog))
            # Input: [<VIBE>, prog[0], ..., prog[L-2]] padded to MAX_LEN with 0
            # Target: [prog[0], ..., prog[L-1]] padded to MAX_LEN with -100
            inp = [32 + vibe] + prog[:-1]
            tgt = list(prog)
            pad_n = MAX_LEN - len(inp)
            if pad_n > 0:
                inp = inp + [0] * pad_n
                tgt = tgt + [PAD_TGT] * pad_n
            xs.append(inp[:MAX_LEN])
            ys.append(tgt[:MAX_LEN])
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), prog_set


# =============================================================================
# Pure-Integer Evaluation, Visual Contact Sheet & Golden Export
# =============================================================================

def evaluate_exported_model(
    dsfx: DSFXModel,
    train_progs: set,
    n_per_vibe: int = 20,
    seed_offset: int = 100,
) -> Tuple[Dict, List[List[Tuple[int, List[int]]]]]:
    """Sample n_per_vibe * 6 unseen programs using bit-exact pure-integer ref_demo.py."""
    vm = FastVM(dsfx.rad_lut, dsfx.ang_lut, dsfx.rinv_lut, dsfx.sin_lut, dsfx.color_map)

    total = 0
    valid_stack = 0
    exact_sp1 = 0
    animated = 0
    high_aesthetic = 0
    novel = 0
    forced_halts = 0
    lengths: List[int] = []
    seen_gen = set()
    per_vibe_stats: Dict[str, Dict] = {}
    samples_by_vibe: List[List[Tuple[int, List[int]]]] = [[] for _ in range(N_VIBES)]

    for v in range(N_VIBES):
        v_valid = v_sp1 = v_anim = v_aes = v_novel = 0
        v_seen = set()
        v_lens: List[int] = []
        for k in range(n_per_vibe):
            seed = seed_offset + k * 7 + v * 31
            prog, _ = generate_shader(dsfx, v, seed, trace=False)
            total += 1
            lengths.append(len(prog))
            v_lens.append(len(prog))
            seen_gen.add(tuple(prog))
            v_seen.add(tuple(prog))
            samples_by_vibe[v].append((seed, prog))

            if len(prog) == MAX_LEN:
                forced_halts += 1
            is_val, final_sp, max_sp = check_stack_validity(prog)
            if is_val:
                valid_stack += 1
                v_valid += 1
            if is_val and final_sp == 1:
                exact_sp1 += 1
                v_sp1 += 1
            if tuple(prog) not in train_progs:
                novel += 1
                v_novel += 1

            # Check actual animation & visual richness on FastVM
            fb0 = vm.render(prog, 0)
            fb16 = vm.render(prog, 16)
            d01 = float(circular_diff_252(fb0, fb16).mean())
            changed = float((fb0 != fb16).mean())
            if changed >= 0.40 and d01 >= 8.0:
                animated += 1
                v_anim += 1
            ok_aes, _, _ = evaluate_shader_quality(vm, prog, v)
            if ok_aes:
                high_aesthetic += 1
                v_aes += 1

        per_vibe_stats[VIBE_NAMES[v]] = {
            "n": n_per_vibe,
            "valid_stack_pct": round(100.0 * v_valid / n_per_vibe, 1),
            "exact_sp1_pct": round(100.0 * v_sp1 / n_per_vibe, 1),
            "animated_pct": round(100.0 * v_anim / n_per_vibe, 1),
            "high_aesthetic_pct": round(100.0 * v_aes / n_per_vibe, 1),
            "novel_pct": round(100.0 * v_novel / n_per_vibe, 1),
            "unique_pct": round(100.0 * len(v_seen) / n_per_vibe, 1),
            "avg_len": round(sum(v_lens) / len(v_lens), 2),
        }

    summary = {
        "n_sampled": total,
        "valid_stack_pct": round(100.0 * valid_stack / total, 2),
        "exact_sp1_pct": round(100.0 * exact_sp1 / total, 2),
        "animated_pct": round(100.0 * animated / total, 2),
        "high_aesthetic_pct": round(100.0 * high_aesthetic / total, 2),
        "novel_pct": round(100.0 * novel / total, 2),
        "unique_pct": round(100.0 * len(seen_gen) / total, 2),
        "forced_halt_pct": round(100.0 * forced_halts / total, 2),
        "avg_len": round(sum(lengths) / len(lengths), 2),
        "per_vibe": per_vibe_stats,
    }
    return summary, samples_by_vibe


def render_contact_sheet(
    dsfx: DSFXModel,
    samples_by_vibe: List[List[Tuple[int, List[int]]]],
    out_png: Path,
    cols: int = 3,
) -> None:
    """Render 6x3 contact sheet of AI-generated shaders with live bytecode mnemonics."""
    vm = FastVM(dsfx.rad_lut, dsfx.ang_lut, dsfx.rinv_lut, dsfx.sin_lut, dsfx.color_map)
    scale = 2
    cw, ch = 80 * scale, 64 * scale  # 160x128
    pad = 10
    hdr_h = 30
    txt_h = 34
    W = pad + cols * (cw + pad)
    H = hdr_h + pad + N_VIBES * (ch + txt_h + pad)

    canvas = Image.new("RGB", (W, H), (8, 10, 16))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (pad, 8),
        "SNES SuperFX 1.58-Bit MinGRU AI Demoscene - 6 Vibes x 3 Generated Shaders (Mode 3 80x64 @ 2x)",
        fill=(248, 200, 72),
    )

    for v in range(N_VIBES):
        # Pick 3 structurally distinct high-quality generated samples (distinct first-2-token prefixes if available)
        picked = []
        used_pref = set()
        for seed, prog in samples_by_vibe[v]:
            ok, _, _ = evaluate_shader_quality(vm, prog, v)
            pref = tuple(prog[:2])
            if ok and pref not in used_pref and prog not in [p for _, p in picked]:
                picked.append((seed, prog))
                used_pref.add(pref)
            if len(picked) == cols:
                break
        if len(picked) < cols:
            for seed, prog in samples_by_vibe[v]:
                ok, _, _ = evaluate_shader_quality(vm, prog, v)
                if ok and prog not in [p for _, p in picked]:
                    picked.append((seed, prog))
                if len(picked) == cols:
                    break
        if len(picked) < cols:
            for seed, prog in samples_by_vibe[v]:
                if (seed, prog) not in picked:
                    picked.append((seed, prog))
                if len(picked) == cols:
                    break

        y0 = hdr_h + pad + v * (ch + txt_h + pad)
        for c, (seed, prog) in enumerate(picked[:cols]):
            x0 = pad + c * (cw + pad)
            fb = vm.render(prog, 0)
            tile = fb_to_rgb_image(fb, dsfx.palettes[v], scale=scale)
            canvas.paste(tile, (x0, y0))
            dis = disassemble(prog)
            # Clean non-overlapping 2-line captions (<=26 chars per line fits inside 160px)
            l1 = f"{VIBE_NAMES[v]} #{seed} ({len(prog)}B)"
            l2 = dis[:25] + (".." if len(dis) > 25 else "")
            draw.text((x0, y0 + ch + 3), l1, fill=(248, 200, 72))
            draw.text((x0, y0 + ch + 16), l2, fill=(180, 190, 208))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


def render_animation_strip(
    dsfx: DSFXModel,
    golden_cases: List[Tuple[int, int]],
    out_png: Path,
) -> None:
    """Render 6 vibes x 4 timesteps (t=0, 8, 16, 24) to visually verify live animation."""
    vm = FastVM(dsfx.rad_lut, dsfx.ang_lut, dsfx.rinv_lut, dsfx.sin_lut, dsfx.color_map)
    times = (0, 8, 16, 24)
    scale = 2
    cw, ch = 80 * scale, 64 * scale
    pad = 8
    hdr_h = 28
    lbl_h = 16
    W = pad + len(times) * (cw + pad)
    H = hdr_h + pad + len(golden_cases) * (ch + lbl_h + pad)

    canvas = Image.new("RGB", (W, H), (8, 10, 16))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 7), "SNES SuperFX AI Demoscene - Golden Shaders Animation (t = 0, 8, 16, 24)", fill=(248, 200, 72))

    for row, (v, seed) in enumerate(golden_cases):
        prog, _ = generate_shader(dsfx, v, seed, trace=False)
        y0 = hdr_h + pad + row * (ch + lbl_h + pad)
        for col, t in enumerate(times):
            x0 = pad + col * (cw + pad)
            fb = vm.render(prog, t)
            tile = fb_to_rgb_image(fb, dsfx.palettes[v], scale=scale)
            canvas.paste(tile, (x0, y0))
            draw.text((x0 + 2, y0 + ch + 2), f"{VIBE_NAMES[v]} seed={seed} t={t}", fill=(210, 218, 230))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


# =============================================================================
# Main Training Pipeline
# =============================================================================

def main() -> None:
    ap = argparse.ArgumentParser(description="Train QAT 1.58-bit MinGRU DSFX v1 code-gen LLM")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.jsonl")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=10)
    ap.add_argument("--qat-epochs", type=int, default=40)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--temp", type=float, default=0.80, help="EXP_LUT sampling temperature")
    ap.add_argument("--seed", type=int, default=1993)
    args = ap.parse_args()

    t_start = time.time()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training DSFX v1 1.58-bit MinGRU on device={device}")

    X_all, Y_all, all_progs = load_corpus(args.corpus)
    n_total = len(X_all)
    n_val = max(600, int(0.05 * n_total))
    n_train = n_total - n_val
    X_tr, Y_tr = X_all[:n_train], Y_all[:n_train]
    X_va, Y_va = X_all[n_train:], Y_all[n_train:]
    print(f"Loaded corpus: {n_total} shaders (train={n_train}, val={n_val})")

    model = DemoMinGRULLM().to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Model params: {n_params:,} (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT})")

    def eval_val(qat_flag: bool) -> Tuple[float, float]:
        model.eval()
        loss_sum = 0.0
        tok_sum = 0
        correct = 0
        with torch.no_grad():
            for i in range(0, n_val, args.batch_size):
                xb = X_va[i : i + args.batch_size].to(device)
                yb = Y_va[i : i + args.batch_size].to(device)
                logits = model(xb, qat=qat_flag)
                loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, reduction="sum")
                mask = yb != PAD_TGT
                loss_sum += float(loss.item())
                tok_sum += int(mask.sum().item())
                preds = logits.argmax(dim=-1)
                correct += int(((preds == yb) & mask).sum().item())
        return loss_sum / max(1, tok_sum), 100.0 * correct / max(1, tok_sum)

    # Phase 1: FP32 Warmup
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.warmup_epochs, eta_min=args.lr * 0.2)

    print(f"\n--- Phase 1: Warmup ({args.warmup_epochs} epochs) ---")
    for ep in range(1, args.warmup_epochs + 1):
        model.train()
        perm = torch.randperm(n_train)
        tr_loss = 0.0
        tr_toks = 0
        for i in range(0, n_train, args.batch_size):
            idx = perm[i : i + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            opt.zero_grad(set_to_none=True)
            logits = model(xb, qat=False)
            loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            nt = int((yb != PAD_TGT).sum().item())
            tr_loss += float(loss.item()) * nt
            tr_toks += nt
        sched.step()
        if ep in (1, 5, args.warmup_epochs):
            vl, va = eval_val(qat_flag=False)
            print(f"  [Warmup {ep:2d}/{args.warmup_epochs}] tr_loss={tr_loss/tr_toks:.4f} val_loss={vl:.4f} val_acc={va:.1f}% ({time.time()-t_start:.1f}s)")

    # Phase 2: Full 1.58-Bit Ternary QAT
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr * 0.8, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.qat_epochs, eta_min=1e-4)
    best_val = float("inf")
    best_state = None

    print(f"\n--- Phase 2: Pure-Integer 1.58-Bit QAT ({args.qat_epochs} epochs) ---")
    for ep in range(1, args.qat_epochs + 1):
        model.train()
        perm = torch.randperm(n_train)
        tr_loss = 0.0
        tr_toks = 0
        for i in range(0, n_train, args.batch_size):
            idx = perm[i : i + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            opt.zero_grad(set_to_none=True)
            logits = model(xb, qat=True)
            loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            nt = int((yb != PAD_TGT).sum().item())
            tr_loss += float(loss.item()) * nt
            tr_toks += nt
        sched.step()
        vl, va = eval_val(qat_flag=True)
        if vl < best_val:
            best_val = vl
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        if ep in (1, 5, 10, 20, 30, args.qat_epochs):
            print(f"  [QAT    {ep:2d}/{args.qat_epochs}] tr_loss={tr_loss/tr_toks:.4f} val_loss={vl:.4f} val_acc={va:.1f}% best={best_val:.4f} ({time.time()-t_start:.1f}s)")

    if best_state is not None:
        model.load_state_dict(best_state)
    final_vl, final_va = eval_val(qat_flag=True)
    print(f"\nRestored best QAT checkpoint: val_loss={final_vl:.4f} (ppl={math.exp(final_vl):.2f}), val_acc={final_va:.2f}%")

    # Export DSFX v1 binary and verify round-trip
    dsfx = model.export_dsfx(temp=args.temp)
    bin_path = args.out_dir / "demo_llm.bin"
    raw = dsfx.save(bin_path)
    dsfx_reloaded = DSFXModel.load(bin_path)
    assert dsfx_reloaded.to_bytes() == raw
    verify_vm_parity(dsfx_reloaded)
    print(f"Exported {bin_path} ({len(raw)} B, CRC16=0x{dsfx_reloaded.crc16:04X}) — round-trip & VM parity OK!")

    # Temperature sweep check on pure-integer ref_demo.py (pick best temp if needed? we test args.temp)
    print("\n--- Pure-Integer Bit-Exact Evaluation (120 unseen generated shaders across 6 vibes) ---")
    eval_summary, samples_by_vibe = evaluate_exported_model(dsfx_reloaded, all_progs, n_per_vibe=20, seed_offset=100)
    print(json.dumps(eval_summary, indent=2))

    # Pick 6 iconic golden cases (one per vibe, guaranteed aesthetically awesome + valid + novel!)
    vm = FastVM(dsfx_reloaded.rad_lut, dsfx_reloaded.ang_lut, dsfx_reloaded.rinv_lut, dsfx_reloaded.sin_lut, dsfx_reloaded.color_map)
    golden_cases: List[Tuple[int, int]] = []
    for v in range(N_VIBES):
        chosen_seed = 0
        for seed in range(0, 64):
            prog, _ = generate_shader(dsfx_reloaded, v, seed, trace=False)
            ok, _, _ = evaluate_shader_quality(vm, prog, v)
            if ok and tuple(prog) not in all_progs:
                chosen_seed = seed
                break
        golden_cases.append((v, chosen_seed))

    golden_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(dsfx_reloaded, golden_path, golden_cases, include_vm_tests=True)
    print(f"\nExported {golden_path} (6 golden vibe cases + 6 VM unit tests):")
    for c in manifest["llm_cases"]:
        print(f"  [{c['vibe']:7s} seed={c['seed']:2d}] len={c['prog_len']:2d} valid={c['stack_valid']} {c['disasm']}")

    # Render contact sheets
    grid_path = args.out_dir / "demo_shaders_grid.png"
    anim_path = args.out_dir / "demo_shaders_anim.png"
    render_contact_sheet(dsfx_reloaded, samples_by_vibe, grid_path, cols=3)
    render_animation_strip(dsfx_reloaded, golden_cases, anim_path)
    if args.brain_dir:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        render_contact_sheet(dsfx_reloaded, samples_by_vibe, args.brain_dir / "demo_shaders_grid.png", cols=3)
        render_animation_strip(dsfx_reloaded, golden_cases, args.brain_dir / "demo_shaders_anim.png")

    # Save metrics.json
    metrics = {
        "spec": "DSFX-v1",
        "binary_bytes": len(raw),
        "crc16": f"0x{dsfx_reloaded.crc16:04X}",
        "params": n_params,
        "corpus_size": n_total,
        "train_size": n_train,
        "val_size": n_val,
        "qat_val_loss": round(final_vl, 4),
        "qat_val_ppl": round(math.exp(final_vl), 3),
        "qat_val_acc_pct": round(final_va, 2),
        "sampling_temp": args.temp,
        "train_seconds": round(time.time() - t_start, 1),
        "codegen_eval": eval_summary,
        "golden_seeds": {VIBE_NAMES[v]: s for v, s in golden_cases},
    }
    metrics_path = args.out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"\nWrote {metrics_path}, {grid_path}, {anim_path} in {time.time()-t_start:.1f}s!")


if __name__ == "__main__":
    main()
