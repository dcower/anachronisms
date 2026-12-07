"""Train the 1.58-bit MinGRU Pocket Bytecode Shader LLM (VBC1 v1) on MPS with QAT.

Exact match to SPEC.md:
- L=3, D=64, D_ff=48, n_ffn=2, V=32, M_out=28
- INT4 16-level EMB_LUT + packed nibbles
- 1.58-bit ternary W_z, W_h, W_o, 2x(W_up, W_dn)
- INT4 sign-magnitude LM_HEAD with x >> 1 pre-shift
- CE loss on logits_i8 / 16.0 (exact Q4 scale matching EXP_LUT[d] = 31*exp(-d/16))

Exports:
- out/vmu_bytecode_llm.bin (23,736 B, CRC-16/CCITT)
- out/golden_tests.json (4 vibes x multiple seeds + full step trace + t0/t8 lcd_sha256 + piezo)
- out/metrics.json
- out/vmu_shaders_grid.png (4x3 olive-LCD visual showcase of generated shaders)
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from gen_corpus import evaluate_program_quality
from ref_vbc import (
    DEFAULT_D,
    DEFAULT_D_FF,
    DEFAULT_FLAGS,
    DEFAULT_L,
    DEFAULT_M_OUT,
    DEFAULT_MAX_LEN,
    DEFAULT_MIN_LEN,
    DEFAULT_N_FFN,
    DEFAULT_N_VIBES,
    DEFAULT_TEMP,
    DEFAULT_TOP_K,
    DEFAULT_V,
    MNEMONICS_4B,
    OP_HALT,
    VIBE_NAMES,
    Int4Block,
    LayerWeights,
    TernaryBlock,
    VBCModel,
    build_golden_json,
    build_luts,
    check_stack_valid,
    disasm,
    generate_program,
    grid_to_lcd_fb,
    lcd_fb_to_bits,
    load_vbc,
    pack_vbc,
    render_olive_lcd,
    step_token,
    vm_eval_grid_fast,
)


def ste_round(x: torch.Tensor) -> torch.Tensor:
    return (x.round() - x).detach() + x


def ste_clamp(x: torch.Tensor, lo: float, hi: float) -> torch.Tensor:
    return (x.clamp(lo, hi) - x).detach() + x


def best_scale_shift(gain: float) -> Tuple[int, int]:
    """Find (scale_u8 in 1..255, shift_u8 in 8..15) closest to gain."""
    gain = max(1e-6, float(gain))
    best_err = float("inf")
    best_pair = (1, 15)
    for sh in range(8, 16):
        sc = int(round(gain * (1 << sh)))
        sc = max(1, min(255, sc))
        approx = sc / float(1 << sh)
        err = abs(approx - gain)
        if err < best_err:
            best_err = err
            best_pair = (sc, sh)
    return best_pair


class TernaryLinearQAT(nn.Module):
    def __init__(self, in_f: int, out_f: int, init_gain: float = 0.08):
        super().__init__()
        self.in_f = in_f
        self.out_f = out_f
        self.weight = nn.Parameter(torch.randn(out_f, in_f) * (1.0 / math.sqrt(in_f)))
        self.bias = nn.Parameter(torch.zeros(out_f))
        self.log_gain = nn.Parameter(torch.tensor(math.log(init_gain), dtype=torch.float32))

    def _quant_w(self) -> torch.Tensor:
        alpha = self.weight.abs().mean().clamp(min=1e-5)
        return ste_round((self.weight / alpha).clamp(-1.0, 1.0))

    def _eff_gain(self, exact_shift: bool) -> torch.Tensor:
        g = self.log_gain.exp().clamp(min=1.0 / 32768.0, max=0.996)
        if exact_shift:
            sc, sh = best_scale_shift(float(g.detach().item()))
            q = torch.tensor(sc / float(1 << sh), device=g.device, dtype=g.dtype)
            return (q - g).detach() + g
        return g

    def forward(self, x: torch.Tensor, exact_shift: bool = False) -> torch.Tensor:
        wq = self._quant_w()
        g = self._eff_gain(exact_shift)
        b = self.bias.clamp(-127.0, 127.0)
        if exact_shift:
            b = ste_round(b)
        acc = F.linear(x, wq)
        val = acc * g
        if exact_shift:
            val = (torch.trunc(val) - val).detach() + val
        out = (val + b).clamp(-127.0, 127.0)
        return ste_round(out) if exact_shift else out

    @torch.no_grad()
    def export_block(self) -> TernaryBlock:
        alpha = self.weight.abs().mean().clamp(min=1e-5)
        wq = (self.weight / alpha).round().clamp(-1, 1).cpu().numpy().astype(np.int8)
        b = self.bias.round().clamp(-127, 127).cpu().numpy().astype(np.int8)
        g = float(self.log_gain.exp().clamp(min=1.0 / 32768.0, max=0.996).item())
        sc, sh = best_scale_shift(g)
        return TernaryBlock(self.out_f, self.in_f, wq, b, sc, sh)


class Int4SignMagHeadQAT(nn.Module):
    def __init__(self, in_f: int, out_f: int, init_gain: float = 0.05):
        super().__init__()
        self.in_f = in_f
        self.out_f = out_f
        self.weight = nn.Parameter(torch.randn(out_f, in_f) * (1.0 / math.sqrt(in_f)))
        self.bias = nn.Parameter(torch.zeros(out_f))
        self.log_gain = nn.Parameter(torch.tensor(math.log(init_gain), dtype=torch.float32))

    def _quant_w(self) -> torch.Tensor:
        scale = (self.weight.abs().amax() / 7.0).clamp(min=1e-5)
        return ste_round((self.weight / scale).clamp(-7.0, 7.0))

    def _eff_gain(self, exact_shift: bool) -> torch.Tensor:
        g = self.log_gain.exp().clamp(min=1.0 / 32768.0, max=0.996)
        if exact_shift:
            sc, sh = best_scale_shift(float(g.detach().item()))
            q = torch.tensor(sc / float(1 << sh), device=g.device, dtype=g.dtype)
            return (q - g).detach() + g
        return g

    def forward(self, x: torch.Tensor, exact_shift: bool = False) -> torch.Tensor:
        # Exact match to SPEC.md: x_s7 = x >> 1 (floor div 2)
        x_s7 = (torch.floor(x / 2.0) - x / 2.0).detach() + x / 2.0 if exact_shift else (x * 0.5)
        wq = self._quant_w()
        g = self._eff_gain(exact_shift)
        b = self.bias.clamp(-127.0, 127.0)
        if exact_shift:
            b = ste_round(b)
        acc = F.linear(x_s7, wq)
        val = acc * g
        if exact_shift:
            val = (torch.trunc(val) - val).detach() + val
        out = (val + b).clamp(-127.0, 127.0)
        return ste_round(out) if exact_shift else out

    @torch.no_grad()
    def export_block(self) -> Int4Block:
        scale = (self.weight.abs().amax() / 7.0).clamp(min=1e-5)
        wq = (self.weight / scale).round().clamp(-7, 7).cpu().numpy().astype(np.int8)
        b = self.bias.round().clamp(-127, 127).cpu().numpy().astype(np.int8)
        g = float(self.log_gain.exp().clamp(min=1.0 / 32768.0, max=0.996).item())
        sc, sh = best_scale_shift(g)
        return Int4Block(self.out_f, self.in_f, wq, b, sc, sh)


class MinGRULayerQAT(nn.Module):
    def __init__(self, d: int, d_ff: int, n_ffn: int):
        super().__init__()
        self.W_z = TernaryLinearQAT(d, d, init_gain=0.10)
        self.W_h = TernaryLinearQAT(d, d, init_gain=0.10)
        self.W_o = TernaryLinearQAT(d, d, init_gain=0.07)
        self.ffn_up = nn.ModuleList([TernaryLinearQAT(d, d_ff, init_gain=0.10) for _ in range(n_ffn)])
        self.ffn_dn = nn.ModuleList([TernaryLinearQAT(d_ff, d, init_gain=0.07) for _ in range(n_ffn)])

    def step(self, x: torch.Tensor, h_prev: torch.Tensor, exact_shift: bool = False) -> Tuple[torch.Tensor, torch.Tensor]:
        z_pre = self.W_z(x, exact_shift)
        h_pre = self.W_h(x, exact_shift)
        z = torch.sigmoid(z_pre / 32.0)
        ht = 127.0 * torch.tanh(h_pre / 32.0)
        h_new = (1.0 - z) * h_prev + z * ht
        if exact_shift:
            h_new = ste_round(h_new).clamp(-127.0, 127.0)
        x = (x + self.W_o(h_new, exact_shift)).clamp(-127.0, 127.0)
        for up, dn in zip(self.ffn_up, self.ffn_dn):
            tmp = F.relu(up(x, exact_shift))
            x = (x + dn(tmp, exact_shift)).clamp(-127.0, 127.0)
        return x, h_new


class VBCMinGRUQAT(nn.Module):
    def __init__(
        self,
        L: int = DEFAULT_L,
        D: int = DEFAULT_D,
        D_ff: int = DEFAULT_D_FF,
        n_ffn: int = DEFAULT_N_FFN,
        V: int = DEFAULT_V,
        M_out: int = DEFAULT_M_OUT,
    ):
        super().__init__()
        self.L = L
        self.D = D
        self.D_ff = D_ff
        self.n_ffn = n_ffn
        self.V = V
        self.M_out = M_out

        # Uniform 16-level symmetric EMB_LUT spanning -120..+120 (step 16!)
        lut_vals = np.linspace(-120, 120, 16).round().astype(np.int8)
        self.register_buffer("emb_lut", torch.tensor(lut_vals, dtype=torch.float32))
        self.emb = nn.Parameter(torch.randn(V, D) * 32.0)

        self.layers = nn.ModuleList([MinGRULayerQAT(D, D_ff, n_ffn) for _ in range(L)])
        self.lm_head = Int4SignMagHeadQAT(D, M_out, init_gain=0.04)

    def _quant_emb(self, tok_ids: torch.Tensor) -> torch.Tensor:
        raw = self.emb[tok_ids]  # (B, T, D)
        # Snap to nearest entry in 16-level uniform grid (-120..120, step 16) via STE
        idx = ((raw + 120.0) / 16.0).round().clamp(0, 15)
        q = idx * 16.0 - 120.0
        return (q - raw).detach() + raw

    def forward(self, inp: torch.Tensor, exact_shift: bool = False) -> torch.Tensor:
        """inp: (B, T) token IDs -> returns logits_i8 (B, T, M_out) in [-127, 127]."""
        B, T = inp.shape
        x_seq = self._quant_emb(inp)
        hs = [torch.zeros(B, self.D, device=inp.device, dtype=x_seq.dtype) for _ in range(self.L)]
        outs = []
        for t in range(T):
            x = x_seq[:, t, :]
            for l, layer in enumerate(self.layers):
                x, hs[l] = layer.step(x, hs[l], exact_shift=exact_shift)
            outs.append(self.lm_head(x, exact_shift=exact_shift))
        return torch.stack(outs, dim=1)

    @torch.no_grad()
    def export_vbc(self, default_temp: int = DEFAULT_TEMP) -> VBCModel:
        emb_lut = self.emb_lut.round().clamp(-127, 127).cpu().numpy().astype(np.int8)
        emb_raw = self.emb.detach().cpu().numpy()
        # Nearest index in emb_lut
        dists = np.abs(emb_raw[:, :, None] - emb_lut[None, None, :].astype(np.float32))
        emb_idx = dists.argmin(axis=2).astype(np.uint8)

        layers = []
        for ly in self.layers:
            pairs = [(u.export_block(), d.export_block()) for u, d in zip(ly.ffn_up, ly.ffn_dn)]
            layers.append(
                LayerWeights(
                    W_z=ly.W_z.export_block(),
                    W_h=ly.W_h.export_block(),
                    W_o=ly.W_o.export_block(),
                    ffn_pairs=pairs,
                )
            )

        luts = build_luts()
        return VBCModel(
            L=self.L, D=self.D, D_ff=self.D_ff, n_ffn=self.n_ffn,
            V=self.V, M_out=self.M_out, n_vibes=DEFAULT_N_VIBES,
            top_k=DEFAULT_TOP_K, min_len=DEFAULT_MIN_LEN, max_len=DEFAULT_MAX_LEN,
            flags=DEFAULT_FLAGS, default_temp=default_temp, mnem=list(MNEMONICS_4B),
            bayer2x2=luts["bayer2x2"], sigmoid=luts["sigmoid"], tanh=luts["tanh"],
            exp_lut=luts["exp"], sin_lut=luts["sin"], dist_lut=luts["dist"], ang_lut=luts["ang"],
            emb_lut=emb_lut, emb_idx=emb_idx, layers=layers, lm_head=self.lm_head.export_block(),
        )


# ---------------------------------------------------------------------------
# Dataset & Pure-Integer Evaluation
# ---------------------------------------------------------------------------

def make_tensors(items: List[dict]) -> Tuple[torch.Tensor, torch.Tensor]:
    """Build padded (inp, tgt) tensors; tgt uses -100 on padding."""
    N = len(items)
    T = DEFAULT_MAX_LEN
    inp = np.full((N, T), OP_HALT, dtype=np.int64)
    tgt = np.full((N, T), -100, dtype=np.int64)
    for i, it in enumerate(items):
        vibe_tok = DEFAULT_M_OUT + int(it["vibe"])
        prog = it["prog"]
        L = len(prog)
        seq_in = [vibe_tok] + prog[:-1]
        inp[i, :L] = seq_in
        tgt[i, :L] = prog
    return torch.from_numpy(inp), torch.from_numpy(tgt)


def eval_pure_integer_val(model: VBCModel, val_items: List[dict], max_items: int = 400) -> Tuple[float, float]:
    """Compute exact pure-integer validation NLL (nats) and perplexity."""
    total_nll = 0.0
    total_toks = 0
    for it in val_items[:max_items]:
        h = [np.zeros(model.D, dtype=np.int8) for _ in range(model.L)]
        tok = model.M_out + int(it["vibe"])
        for tgt_tok in it["prog"]:
            logits = np.array(step_token(model, tok, h), dtype=np.float64) / 16.0
            m = logits.max()
            lse = m + math.log(float(np.exp(logits - m).sum()))
            total_nll += lse - logits[tgt_tok]
            total_toks += 1
            tok = tgt_tok
    nll = total_nll / max(1, total_toks)
    return nll, math.exp(nll)


def audit_generated_shaders(
    model: VBCModel,
    train_set: Set[Tuple[int, ...]],
    n_per_vibe: int = 50,
    temp_mul: int = DEFAULT_TEMP,
) -> dict:
    """Generate n_per_vibe * 4 shaders with pure-integer Engine A and audit on Engine B."""
    total = 0
    valid_stack = 0
    animated = 0
    high_qual = 0
    novel = 0
    seen_gen: Set[Tuple[int, ...]] = set()
    by_vibe: Dict[str, dict] = {}
    examples: Dict[int, List[Tuple[int, List[int]]]] = {v: [] for v in range(4)}

    for vibe_id in range(4):
        v_valid = 0
        v_anim = 0
        v_hq = 0
        v_novel = 0
        for s in range(n_per_vibe):
            seed = 0x100 + s * 37 + vibe_id * 11
            prog, _rng, _tr = generate_program(model, vibe_id, seed, temp_mul=temp_mul)
            key = tuple(prog)
            total += 1
            seen_gen.add(key)

            ok_s, _ = check_stack_valid(prog)
            if ok_s:
                valid_stack += 1
                v_valid += 1
            if key not in train_set:
                novel += 1
                v_novel += 1

            # Check live animation on 48x32 LCD
            b0 = lcd_fb_to_bits(grid_to_lcd_fb(vm_eval_grid_fast(prog, 0)))
            b8 = lcd_fb_to_bits(grid_to_lcd_fb(vm_eval_grid_fast(prog, 8)))
            b16 = lcd_fb_to_bits(grid_to_lcd_fb(vm_eval_grid_fast(prog, 16)))
            if np.mean(b0 != b8) >= 0.04 and np.mean(b8 != b16) >= 0.04:
                animated += 1
                v_anim += 1

            ok_q, _ = evaluate_program_quality(prog, vibe_id)
            if ok_q:
                high_qual += 1
                v_hq += 1
                if len(examples[vibe_id]) < 6:
                    examples[vibe_id].append((seed, prog))

        by_vibe[VIBE_NAMES[vibe_id]] = {
            "valid_pct": round(100.0 * v_valid / n_per_vibe, 2),
            "animated_pct": round(100.0 * v_anim / n_per_vibe, 2),
            "high_quality_pct": round(100.0 * v_hq / n_per_vibe, 2),
            "novel_pct": round(100.0 * v_novel / n_per_vibe, 2),
        }

    return {
        "temp_mul": temp_mul,
        "n_samples": total,
        "valid_stack_pct": round(100.0 * valid_stack / total, 2),
        "animated_pct": round(100.0 * animated / total, 2),
        "high_quality_pct": round(100.0 * high_qual / total, 2),
        "novel_pct": round(100.0 * novel / total, 2),
        "unique_pct": round(100.0 * len(seen_gen) / total, 2),
        "by_vibe": by_vibe,
        "examples": examples,
    }


def render_vmu_shaders_grid(
    model: VBCModel,
    out_path: Path,
    temp_mul: int = DEFAULT_TEMP,
    seeds: Sequence[int] = (0x0101, 0x0202, 0x0303),
) -> List[dict]:
    """Render a 4x3 olive-LCD contact sheet (4 vibes x 3 generated shaders, showing t=0 & t=8 mini diff)."""
    scale = 4
    cell_w = 48 * scale  # 192
    cell_h = 32 * scale  # 128
    pad = 16
    hdr_h = 34
    label_w = 96
    rows = 4
    cols = len(seeds)
    W = label_w + cols * (cell_w + pad) + pad
    H = 44 + rows * (cell_h + hdr_h + pad) + pad
    canvas = Image.new("RGB", (W, H), (22, 26, 22))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (16, 12),
        f"Dreamcast VMU 512B AI Bytecode Shaders (Pure-Integer VBC1, temp={temp_mul}, 48x32 Olive LCD)",
        fill=(215, 238, 192),
    )

    picked = []
    for v in range(rows):
        y0 = 44 + v * (cell_h + hdr_h + pad)
        draw.text((14, y0 + hdr_h + cell_h // 2 - 8), VIBE_NAMES[v], fill=(195, 228, 165))
        for c, seed in enumerate(seeds):
            prog, _, _ = generate_program(model, v, seed, temp_mul=temp_mul)
            fb = grid_to_lcd_fb(vm_eval_grid_fast(prog, 0))
            img = render_olive_lcd(fb, scale=scale, pixel_grid=True)
            x0 = label_w + c * (cell_w + pad)
            asm_str = disasm(prog[:-1])
            line1 = asm_str[:30]
            line2 = asm_str[30:60] if len(asm_str) > 30 else f"seed=0x{seed:04X} ({len(prog)}B)"
            draw.text((x0, y0 + 2), line1, fill=(185, 210, 170))
            draw.text((x0, y0 + 16), line2, fill=(135, 160, 125))
            canvas.paste(img, (x0, y0 + hdr_h))
            draw.rectangle([x0 - 1, y0 + hdr_h - 1, x0 + cell_w, y0 + hdr_h + cell_h], outline=(68, 92, 62))
            picked.append({"vibe": VIBE_NAMES[v], "seed": seed, "asm": disasm(prog), "len": len(prog)})

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    return picked


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=Path(__file__).parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    ap.add_argument("--epochs", type=int, default=45)
    ap.add_argument("--polish-start", type=int, default=32)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=4e-3)
    ap.add_argument("--seed", type=int, default=1998)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training VBC1 1.58-bit MinGRU on {device}")

    corpus = json.loads(args.corpus.read_text())
    train_items = corpus["train"]
    val_items = corpus["val"]
    train_set = {tuple(it["prog"]) for it in train_items}
    print(f"Loaded corpus: train={len(train_items)}, val={len(val_items)}")

    tr_inp, tr_tgt = make_tensors(train_items)
    va_inp, va_tgt = make_tensors(val_items)

    net = VBCMinGRUQAT().to(device)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"Model params: {n_params:,} (L={net.L}, D={net.D}, D_ff={net.D_ff}, n_ffn={net.n_ffn})")

    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs, eta_min=8e-5)

    best_int_nll = float("inf")
    best_vbc: VBCModel | None = None
    best_epoch = 0

    t0 = time.time()
    N = tr_inp.shape[0]

    for epoch in range(1, args.epochs + 1):
        exact_shift = epoch >= args.polish_start
        net.train()
        perm = torch.randperm(N)
        tr_loss_sum = 0.0
        tr_batches = 0

        for start in range(0, N, args.batch_size):
            idx = perm[start : start + args.batch_size]
            xb = tr_inp[idx].to(device)
            yb = tr_tgt[idx].to(device)

            opt.zero_grad(set_to_none=True)
            logits_i8 = net(xb, exact_shift=exact_shift)
            loss = F.cross_entropy(logits_i8.reshape(-1, net.M_out) / 16.0, yb.reshape(-1), ignore_index=-100)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()

            tr_loss_sum += float(loss.item())
            tr_batches += 1

        sched.step()

        # Validation pass (FP QAT)
        net.eval()
        with torch.no_grad():
            va_logits = net(va_inp.to(device), exact_shift=exact_shift)
            va_loss = float(
                F.cross_entropy(va_logits.reshape(-1, net.M_out) / 16.0, va_tgt.to(device).reshape(-1), ignore_index=-100).item()
            )

        do_int_eval = (epoch % 5 == 0) or (epoch >= args.epochs - 3) or (epoch == args.polish_start)
        if do_int_eval:
            vbc = net.export_vbc()
            int_nll, int_ppl = eval_pure_integer_val(vbc, val_items, max_items=400)
            gap = int_nll - va_loss
            tag = " [BEST]" if int_nll < best_int_nll else ""
            if int_nll < best_int_nll:
                best_int_nll = int_nll
                best_vbc = vbc
                best_epoch = epoch
            print(
                f"ep {epoch:2d}/{args.epochs} ({'INT' if exact_shift else 'QAT'}) | "
                f"tr={tr_loss_sum/tr_batches:.4f} va={va_loss:.4f} | "
                f"int_va={int_nll:.4f} (ppl={int_ppl:.2f}, gap={gap:+.4f}) | {time.time()-t0:.1f}s{tag}"
            )
        elif epoch == 1 or epoch % 2 == 0:
            print(
                f"ep {epoch:2d}/{args.epochs} ({'INT' if exact_shift else 'QAT'}) | "
                f"tr={tr_loss_sum/tr_batches:.4f} va={va_loss:.4f} | {time.time()-t0:.1f}s"
            )

    assert best_vbc is not None
    print(f"\nBest pure-integer checkpoint: epoch {best_epoch}, int_val_nll={best_int_nll:.4f} (ppl={math.exp(best_int_nll):.2f})")

    # Audit temp_mul = 1 and temp_mul = 2 to pick the optimal default_temp
    audit_t1 = audit_generated_shaders(best_vbc, train_set, n_per_vibe=60, temp_mul=1)
    audit_t2 = audit_generated_shaders(best_vbc, train_set, n_per_vibe=60, temp_mul=2)
    print("\n--- Pure-Integer Generation Audit (240 samples each) ---")
    for lbl, aud in [("temp_mul=1 (T=1.0)", audit_t1), ("temp_mul=2 (T=0.5)", audit_t2)]:
        print(
            f"{lbl}: valid={aud['valid_stack_pct']:.1f}% | anim={aud['animated_pct']:.1f}% | "
            f"hq={aud['high_quality_pct']:.1f}% | novel={aud['novel_pct']:.1f}% | uniq={aud['unique_pct']:.1f}%"
        )
        for vn, vd in aud["by_vibe"].items():
            print(f"   {vn:6s}: {vd}")

    # Pick temp_mul=2 when it achieves higher validity/visual quality while staying >=98% unique
    chosen_temp = 2 if (audit_t2["high_quality_pct"] >= audit_t1["high_quality_pct"] and audit_t2["unique_pct"] >= 98.0) else 1
    best_vbc.default_temp = chosen_temp
    chosen_audit = audit_t1 if chosen_temp == 1 else audit_t2
    print(f"\nSelected default_temp = {chosen_temp}")

    # Export binary & verify round-trip
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = args.out_dir / "vmu_bytecode_llm.bin"
    blob = pack_vbc(best_vbc)
    bin_path.write_bytes(blob)
    reloaded, crc = load_vbc(bin_path)
    print(f"Exported {bin_path}: {len(blob)} bytes, CRC16=0x{crc:04X}")

    # Golden tests across all 4 vibes + temp modes + zero seed
    golden_cases = [
        (0, 0x0101, chosen_temp),
        (1, 0x0202, chosen_temp),
        (2, 0x0303, chosen_temp),
        (3, 0x0404, chosen_temp),
        (0, 0x0000, chosen_temp),
        (1, 0x1998, 0),  # greedy argmax
        (2, 0xBEEF, 1),
        (3, 0xCAFE, 2),
    ]
    golden = build_golden_json(reloaded, crc, len(blob), golden_cases)
    golden_path = args.out_dir / "golden_tests.json"
    golden_path.write_text(json.dumps(golden, indent=2) + "\n")
    print(f"Exported {golden_path}: {len(golden_cases)} e2e cases + {len(golden['vm_unit_tests'])} VM unit tests")

    # Render 4x3 olive-LCD contact sheet
    grid_path = args.out_dir / "vmu_shaders_grid.png"
    picked = render_vmu_shaders_grid(reloaded, grid_path, temp_mul=chosen_temp, seeds=(0x0101, 0x0202, 0x0303))
    print(f"Rendered {grid_path}")
    for p in picked:
        print(f"  [{p['vibe']:6s}] seed=0x{p['seed']:04X} ({p['len']:2d}B): {p['asm']}")

    # Save metrics.json
    metrics = {
        "best_epoch": best_epoch,
        "pure_int_val_nll": round(best_int_nll, 4),
        "pure_int_val_ppl": round(math.exp(best_int_nll), 3),
        "binary_bytes": len(blob),
        "crc16": f"0x{crc:04X}",
        "default_temp": chosen_temp,
        "audit_t1": {k: v for k, v in audit_t1.items() if k != "examples"},
        "audit_t2": {k: v for k, v in audit_t2.items() if k != "examples"},
        "chosen_audit": {k: v for k, v in chosen_audit.items() if k != "examples"},
        "grid_samples": picked,
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"Saved {args.out_dir / 'metrics.json'}")


if __name__ == "__main__":
    main()
