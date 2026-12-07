"""QAT 1.58-Bit MinGRU Raw SuperFX GSU-2 Machine-Code LLM Trainer, Exporter & Evaluator (SJIT v1).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN language model
(L=3, D=96, D_ff=96, V=46, M_out=40, 62,184 B single-bank SJIT v1 binary)
that emits ACTUAL RAW 1993 SuperFX (GSU-2) silicon machine code directly into
Cart SRAM ($70:0100..), conditioned on 6 demoscene prompts:
  <PLASMA>, <VORTEX>, <TUNNEL>, <MOIRE>, <WARP>, <NEBULA>.

Every equation matches snes-ai-jit/ml/SPEC.md and ref_jit.py bit-for-bit.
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

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from gen_corpus import circular_diff_252, evaluate_jit_quality
from ref_jit import (
    D_FF,
    D_MODEL,
    FastJIT,
    HALT_TOK,
    LayerBlocks,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_VIBES,
    SJITModel,
    TernaryBlock,
    VIBE_NAMES,
    VM_H,
    VM_W,
    VOCAB_SIZE,
    build_color_map,
    build_cos_lut,
    build_emit_table_bytes,
    build_exp_lut,
    build_palettes,
    build_sigmoid_lut,
    build_sin_lut,
    build_spatial_luts,
    build_tanh_lut,
    check_jit_validity,
    disassemble_tokens,
    emit_gsu2_bytes,
    export_golden,
    fb_to_rgb_image,
    generate_jit_program,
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
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        mult_f = torch.clamp(
            torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0),
            1.0,
            32767.0,
        )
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
        mult_q15 = int(
            torch.clamp(
                torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0),
                1.0,
                32767.0,
            ).item()
        )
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
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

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


class JITMinGRULLM(nn.Module):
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
    def export_sjit(self, temp: float = 0.85) -> SJITModel:
        sin_lut = build_sin_lut()
        cos_lut = build_cos_lut(sin_lut)
        rad, ang, rinv = build_spatial_luts()
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return SJITModel(
            sin_lut=sin_lut,
            cos_lut=cos_lut,
            color_map=build_color_map(),
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            rad_lut=rad,
            ang_lut=ang,
            rinv_lut=rinv,
            emit_tbl=build_emit_table_bytes(),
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
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    prog_set = set()
    with path.open() as f:
        for line in f:
            rec = json.loads(line)
            vibe = int(rec["vibe"])
            prog = list(rec["prog"])
            prog_set.add(tuple(prog))
            inp = [M_OUT + vibe] + prog[:-1]
            tgt = list(prog)
            pad_n = MAX_LEN - len(inp)
            if pad_n > 0:
                inp = inp + [0] * pad_n
                tgt = tgt + [PAD_TGT] * pad_n
            xs.append(inp[:MAX_LEN])
            ys.append(tgt[:MAX_LEN])
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), prog_set


# =============================================================================
# Pure-Integer Evaluation, Contact Sheet & Golden Export
# =============================================================================

def evaluate_exported_model(
    sjit: SJITModel,
    train_progs: set,
    n_per_vibe: int = 25,
    seed_offset: int = 100,
) -> Tuple[Dict, List[List[Tuple[int, List[int]]]]]:
    fast = FastJIT(
        sjit.rad_lut, sjit.ang_lut, sjit.rinv_lut,
        sjit.sin_lut, sjit.cos_lut, sjit.color_map,
    )

    total = 0
    valid_cnt = 0
    animated = 0
    high_aesthetic = 0
    novel = 0
    forced_halts = 0
    lengths: List[int] = []
    gsu_lens: List[int] = []
    seen_gen = set()
    per_vibe_stats: Dict[str, Dict] = {}
    samples_by_vibe: List[List[Tuple[int, List[int]]]] = [[] for _ in range(N_VIBES)]

    for v in range(N_VIBES):
        v_valid = v_anim = v_aes = v_novel = 0
        v_seen = set()
        v_lens: List[int] = []
        v_gsu: List[int] = []
        for k in range(n_per_vibe):
            seed = seed_offset + k * 7 + v * 31
            prog, _ = generate_jit_program(sjit, v, seed, trace=False)
            total += 1
            lengths.append(len(prog))
            v_lens.append(len(prog))
            seen_gen.add(tuple(prog))
            v_seen.add(tuple(prog))
            samples_by_vibe[v].append((seed, prog))

            if len(prog) == MAX_LEN:
                forced_halts += 1
            is_val, gsu_len = check_jit_validity(prog)
            gsu_lens.append(gsu_len)
            v_gsu.append(gsu_len)
            if is_val:
                valid_cnt += 1
                v_valid += 1
            if tuple(prog) not in train_progs:
                novel += 1
                v_novel += 1

            fb0 = fast.render(prog, 0)
            fb16 = fast.render(prog, 16)
            d01 = float(circular_diff_252(fb0, fb16).mean())
            changed = float((fb0 != fb16).mean())
            if changed >= 0.45 and d01 >= 9.0:
                animated += 1
                v_anim += 1
            ok_aes, _, _ = evaluate_jit_quality(fast, prog, v)
            if ok_aes:
                high_aesthetic += 1
                v_aes += 1

        per_vibe_stats[VIBE_NAMES[v]] = {
            "n": n_per_vibe,
            "valid_pct": round(100.0 * v_valid / n_per_vibe, 1),
            "animated_pct": round(100.0 * v_anim / n_per_vibe, 1),
            "high_aesthetic_pct": round(100.0 * v_aes / n_per_vibe, 1),
            "novel_pct": round(100.0 * v_novel / n_per_vibe, 1),
            "unique_pct": round(100.0 * len(v_seen) / n_per_vibe, 1),
            "avg_len": round(sum(v_lens) / len(v_lens), 2),
            "avg_gsu_bytes": round(sum(v_gsu) / len(v_gsu), 1),
        }

    summary = {
        "n_sampled": total,
        "valid_pct": round(100.0 * valid_cnt / total, 2),
        "animated_pct": round(100.0 * animated / total, 2),
        "high_aesthetic_pct": round(100.0 * high_aesthetic / total, 2),
        "novel_pct": round(100.0 * novel / total, 2),
        "unique_pct": round(100.0 * len(seen_gen) / total, 2),
        "forced_halt_pct": round(100.0 * forced_halts / total, 2),
        "avg_len": round(sum(lengths) / len(lengths), 2),
        "avg_gsu_bytes": round(sum(gsu_lens) / len(gsu_lens), 1),
        "max_gsu_bytes": max(gsu_lens),
        "per_vibe": per_vibe_stats,
    }
    return summary, samples_by_vibe


def render_contact_sheet(
    sjit: SJITModel,
    samples_by_vibe: List[List[Tuple[int, List[int]]]],
    out_png: Path,
    cols: int = 3,
) -> None:
    fast = FastJIT(
        sjit.rad_lut, sjit.ang_lut, sjit.rinv_lut,
        sjit.sin_lut, sjit.cos_lut, sjit.color_map,
    )
    scale = 2
    cw, ch = VM_W * scale, VM_H * scale  # 160x128
    pad = 10
    hdr_h = 30
    txt_h = 38
    W = pad + cols * (cw + pad)
    H = hdr_h + pad + N_VIBES * (ch + txt_h + pad)

    canvas = Image.new("RGB", (W, H), (8, 10, 16))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (pad, 8),
        "SNES SuperFX Zero-VM Raw GSU-2 Machine Code JIT - 6 Prompts x 3 AI-Compiled Shaders",
        fill=(248, 200, 72),
    )

    for v in range(N_VIBES):
        picked: List[Tuple[int, List[int]]] = []
        used_pref = set()
        # Always consider seed=0 first if aesthetic, then diverse unseen seeds
        prog0, _ = generate_jit_program(sjit, v, 0, trace=False)
        ok0, _, _ = evaluate_jit_quality(fast, prog0, v)
        if ok0:
            picked.append((0, prog0))
            used_pref.add(tuple(prog0[:2]))
        for seed, prog in samples_by_vibe[v]:
            ok, _, _ = evaluate_jit_quality(fast, prog, v)
            pref = tuple(prog[:2])
            if ok and pref not in used_pref and prog not in [p for _, p in picked]:
                picked.append((seed, prog))
                used_pref.add(pref)
            if len(picked) == cols:
                break
        if len(picked) < cols:
            for seed, prog in samples_by_vibe[v]:
                ok, _, _ = evaluate_jit_quality(fast, prog, v)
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
        for c, (seed, prog) in enumerate(picked):
            x0 = pad + c * (cw + pad)
            fb = fast.render(prog, 0)
            tile = fb_to_rgb_image(fb, sjit.palettes[v], scale=scale)
            canvas.paste(tile, (x0, y0))
            raw = emit_gsu2_bytes(prog, sjit.emit_tbl)
            hex_preview = raw[:9].hex(" ").upper()
            mn = disassemble_tokens(prog)
            if len(mn) > 25:
                mn = mn[:24] + ".."
            draw.text((x0 + 2, y0 + ch + 2), f"{VIBE_NAMES[v]} s={seed} ({len(raw)}B GSU)", fill=(248, 200, 72))
            draw.text((x0 + 2, y0 + ch + 14), hex_preview, fill=(104, 240, 216))
            draw.text((x0 + 2, y0 + ch + 25), mn, fill=(192, 198, 212))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


# =============================================================================
# Training Loop (MPS Accelerated)
# =============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description="Train 1.58-bit MinGRU SJIT v1 Raw GSU-2 Machine-Code LLM")
    parser.add_argument("--corpus", type=Path, default=Path(__file__).parent / "out" / "corpus.jsonl")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    parser.add_argument("--epochs", type=int, default=32)
    parser.add_argument("--warmup-epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--lr", type=float, default=3.5e-3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args = parser.parse_args()

    t_start = time.time()
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"[train_jit] Device: {device} | Loading {args.corpus}...")
    X, Y, train_progs = load_corpus(args.corpus)
    n_total = X.shape[0]
    perm = torch.randperm(n_total)
    n_val = max(600, int(0.05 * n_total))
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X_tr, Y_tr = X[tr_idx].to(device), Y[tr_idx].to(device)
    X_val, Y_val = X[val_idx].to(device), Y[val_idx].to(device)
    print(f"[train_jit] Dataset: {X_tr.shape[0]:,} train, {X_val.shape[0]:,} val (MAX_LEN={MAX_LEN}, V={VOCAB_SIZE}, M_out={M_OUT})")

    model = JITMinGRULLM().to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"[train_jit] Model params: {n_params:,} -> fits in 62,184 B single GSU-2 Bank $41!")

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs, eta_min=2e-4)

    best_val_loss = 1e9
    best_state = None

    for epoch in range(1, args.epochs + 1):
        qat = epoch > args.warmup_epochs
        model.train()
        order = torch.randperm(X_tr.shape[0], device=device)
        tr_loss_sum = 0.0
        n_batches = 0
        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = order[start : start + args.batch_size]
            logits = model(X_tr[idx], qat=qat)
            loss = F.cross_entropy(
                logits.reshape(-1, M_OUT),
                Y_tr[idx].reshape(-1),
                ignore_index=PAD_TGT,
                label_smoothing=0.02,
            )
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            tr_loss_sum += float(loss.item())
            n_batches += 1
        sched.step()

        model.eval()
        with torch.no_grad():
            v_logits = model(X_val, qat=True)
            v_loss = float(
                F.cross_entropy(
                    v_logits.reshape(-1, M_OUT),
                    Y_val.reshape(-1),
                    ignore_index=PAD_TGT,
                ).item()
            )
            preds = v_logits.argmax(dim=-1)
            mask = Y_val != PAD_TGT
            v_acc = float((preds[mask] == Y_val[mask]).float().mean().item()) * 100.0

        if qat and v_loss < best_val_loss:
            best_val_loss = v_loss
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        if epoch == 1 or epoch == args.warmup_epochs + 1 or epoch % 4 == 0 or epoch == args.epochs:
            print(
                f"  epoch {epoch:02d}/{args.epochs} [{'QAT' if qat else 'FP '}] "
                f"tr_loss={tr_loss_sum/n_batches:.4f} val_loss_qat={v_loss:.4f} "
                f"val_acc={v_acc:.1f}% lr={sched.get_last_lr()[0]:.5f} ({time.time()-t_start:.1f}s)"
            )

    assert best_state is not None
    model.load_state_dict(best_state)
    model.eval()

    # Sweep sampling temperatures on exact pure-integer SJIT v1 inference
    best_temp = 0.85
    best_score = -1e9
    best_sjit = None
    best_stats = None
    best_samples = None

    print("\n[train_jit] Sweeping pure-integer EXP_LUT temperature on 150 unseen seeds...")
    for temp in (0.70, 0.80, 0.85, 0.92):
        sjit = model.export_sjit(temp=temp)
        stats, samples = evaluate_exported_model(sjit, train_progs, n_per_vibe=25, seed_offset=100)
        score = (
            1.5 * stats["animated_pct"]
            + 1.5 * stats["high_aesthetic_pct"]
            + 0.8 * stats["novel_pct"]
            + 0.4 * stats["unique_pct"]
            - 0.5 * stats["forced_halt_pct"]
        )
        print(
            f"  T={temp:.2f} | valid={stats['valid_pct']:.1f}% anim={stats['animated_pct']:.1f}% "
            f"aes={stats['high_aesthetic_pct']:.1f}% novel={stats['novel_pct']:.1f}% "
            f"uniq={stats['unique_pct']:.1f}% avg_gsu={stats['avg_gsu_bytes']:.1f}B (max={stats['max_gsu_bytes']}B)"
        )
        if score > best_score:
            best_score = score
            best_temp = temp
            best_sjit = sjit
            best_stats = stats
            best_samples = samples

    assert best_sjit is not None and best_stats is not None and best_samples is not None
    print(f"\n[train_jit] Selected optimal temperature T={best_temp:.2f}!")

    # Save SJIT v1 binary & verify round-trip
    bin_path = args.out_dir / "jit_llm.bin"
    raw = best_sjit.save(bin_path)
    reloaded = SJITModel.load(bin_path)
    assert reloaded.to_bytes() == raw

    # Render 6x3 visual gallery contact sheet
    gallery_path = args.out_dir / "jit_gallery_grid.png"
    render_contact_sheet(reloaded, best_samples, gallery_path, cols=3)
    if args.artifact_dir is not None:
        args.artifact_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gallery_path, args.artifact_dir / "jit_gallery_grid.png")

    # Export bit-exact golden_manifest.json (seed=0 for all 6 prompts + 6 unit tests)
    # Also check quality of seed=0 for all 6 prompts!
    fast = FastJIT(
        reloaded.rad_lut, reloaded.ang_lut, reloaded.rinv_lut,
        reloaded.sin_lut, reloaded.cos_lut, reloaded.color_map,
    )
    golden_pairs = [(v, 0) for v in range(N_VIBES)]
    golden_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(reloaded, golden_path, golden_pairs, include_unit_tests=True)

    # Save training & eval metrics report
    report = {
        "best_temp": best_temp,
        "best_val_loss_qat": round(best_val_loss, 4),
        "total_bytes": len(raw),
        "crc16": f"0x{reloaded.crc16:04X}",
        "train_seconds": round(time.time() - t_start, 1),
        "eval": best_stats,
        "seed0_preview": [],
    }
    print("\n[train_jit] Seed=0 Golden Raw GSU-2 Programs:")
    for g in manifest["golden"]:
        ok0, m0, _ = evaluate_jit_quality(fast, g["prog"], g["vibe_id"])
        is_novel0 = tuple(g["prog"]) not in train_progs
        report["seed0_preview"].append({
            "vibe": g["vibe"],
            "prog_len": g["prog_len"],
            "gsu2_len": g["gsu2_len"],
            "gsu2_hex": g["gsu2_hex"],
            "mnemonics": g["mnemonics"],
            "aesthetic_ok": ok0,
            "novel": is_novel0,
            "fb_t0_sha256": g["fb_t0_sha256"],
        })
        print(
            f"  {g['vibe']:<7s} s=0 | {g['prog_len']:2d}t / {g['gsu2_len']:2d}B GSU | "
            f"aes={ok0} novel={is_novel0} | hex={g['gsu2_hex'][:44]}..."
        )

    metrics_path = args.out_dir / "eval_metrics.json"
    metrics_path.write_text(json.dumps(report, indent=2))
    print(
        f"\n[train_jit] Exported {bin_path} ({len(raw):,} B, CRC16=0x{reloaded.crc16:04X}), "
        f"{golden_path}, {gallery_path} in {time.time()-t_start:.1f}s!"
    )


if __name__ == "__main__":
    main()
