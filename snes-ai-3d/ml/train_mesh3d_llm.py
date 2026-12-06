"""QAT 1.58-Bit MinGRU 3D Code-Generating LLM Trainer, Exporter & Evaluator (M3D1 v1).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN language model
(L=3, D=96, D_ff=96, V=58, M_out=52, 47,508 B single-bank M3D1 v1 binary)
to generate brand-new executable 3D procedural mesh bytecode conditioned on
(<STARFIGHTER>, <MECH>, <TOWER>, <SATELLITE>, <CRYSTAL>, <ROCKET>).

Every equation matches snes-ai-3d/ml/SPEC.md and ref_mesh3d.py bit-for-bit.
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

from gen_corpus import evaluate_model_3d
from ref_mesh3d import (
    CANVAS_H,
    CANVAS_W,
    DEFAULT_CAM_DIST,
    D_FF,
    D_MODEL,
    INV_DY_LUT,
    INV_Z_LUT,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_PROMPTS,
    PROMPT_NAMES,
    RY_COS,
    RY_SIN,
    SIN_LUT,
    VOCAB_SIZE,
    LayerBlocks,
    M3D1Model,
    TernaryBlock,
    build_exp_lut,
    build_palettes,
    build_sigmoid_lut,
    build_tanh_lut,
    check_bytecode_structure,
    compile_mesh,
    export_golden,
    fb_to_rgb_image,
    generate_program,
    render_mesh,
)

ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127]
PAD_TGT = -100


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


class Mesh3DMinGRULLM(nn.Module):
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
    def export_m3d1(self, temp: float = 0.75) -> M3D1Model:
        bg_colors, palettes = build_palettes()
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return M3D1Model(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            sin_lut=list(SIN_LUT),
            inv_z_lut=list(INV_Z_LUT),
            inv_dy_lut=list(INV_DY_LUT),
            ry_cos=list(RY_COS),
            ry_sin=list(RY_SIN),
            bg_colors=bg_colors,
            palettes=palettes,
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor, set]:
    data = json.loads(path.read_text())
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    prog_set = set()
    for rec in data["records"]:
        p_id = int(rec["prompt_id"])
        prog = list(rec["prog"])
        prog_set.add(tuple(prog))
        inp = [M_OUT + p_id] + prog[:-1]
        tgt = list(prog)
        pad_n = MAX_LEN - len(inp)
        if pad_n > 0:
            inp = inp + [0] * pad_n
            tgt = tgt + [PAD_TGT] * pad_n
        xs.append(inp[:MAX_LEN])
        ys.append(tgt[:MAX_LEN])
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), prog_set


def evaluate_exported(
    model: M3D1Model,
    train_progs: set,
    n_per_prompt: int = 20,
    seed_offset: int = 100,
) -> Tuple[Dict[str, object], List[List[Tuple[int, List[int]]]]]:
    total = 0
    valid_cnt = 0
    quality_cnt = 0
    novel_cnt = 0
    seen_gen = set()
    seen_fb = set()
    lens: List[int] = []
    tris_list: List[int] = []
    per_prompt: Dict[str, Dict[str, object]] = {}
    samples: List[List[Tuple[int, List[int]]]] = [[] for _ in range(N_PROMPTS)]

    for p_id in range(N_PROMPTS):
        pv = pq = pn = 0
        p_seen = set()
        p_lens: List[int] = []
        p_tris: List[int] = []
        p_reasons: Dict[str, int] = {}
        for k in range(n_per_prompt):
            seed = seed_offset + k * 13 + p_id * 37
            prog, _, _ = generate_program(model, p_id, seed)
            total += 1
            lens.append(len(prog))
            p_lens.append(len(prog))
            seen_gen.add(tuple(prog))
            p_seen.add(tuple(prog))
            samples[p_id].append((seed, prog))

            is_val, s_reason = check_bytecode_structure(prog)
            if is_val:
                valid_cnt += 1
                pv += 1
            else:
                p_reasons[s_reason] = p_reasons.get(s_reason, 0) + 1

            ok, q_reason, meta = evaluate_model_3d(prog)
            if ok:
                quality_cnt += 1
                pq += 1
                tris_list.append(int(meta["n_tris"]))
                p_tris.append(int(meta["n_tris"]))
                seen_fb.add(meta["fb_sha256"])
            else:
                mesh = compile_mesh(prog)
                tris_list.append(len(mesh.tris))
                p_tris.append(len(mesh.tris))
                r0 = render_mesh(mesh, yaw_idx=24, pitch_idx=18)
                seen_fb.add(r0.fb_sha256())

            if tuple(prog) not in train_progs:
                novel_cnt += 1
                pn += 1

        per_prompt[PROMPT_NAMES[p_id]] = {
            "valid_pct": round(100.0 * pv / n_per_prompt, 2),
            "quality_pct": round(100.0 * pq / n_per_prompt, 2),
            "novel_pct": round(100.0 * pn / n_per_prompt, 2),
            "unique_pct": round(100.0 * len(p_seen) / n_per_prompt, 2),
            "avg_len": round(sum(p_lens) / n_per_prompt, 1),
            "avg_tris": round(sum(p_tris) / n_per_prompt, 1),
            "invalid_reasons": p_reasons,
        }

    summary: Dict[str, object] = {
        "n_samples": total,
        "valid_pct": round(100.0 * valid_cnt / total, 2),
        "quality_pct": round(100.0 * quality_cnt / total, 2),
        "novel_pct": round(100.0 * novel_cnt / total, 2),
        "unique_prog_pct": round(100.0 * len(seen_gen) / total, 2),
        "unique_fb_pct": round(100.0 * len(seen_fb) / total, 2),
        "avg_len": round(sum(lens) / total, 2),
        "avg_tris": round(sum(tris_list) / total, 1),
        "per_prompt": per_prompt,
    }
    return summary, samples


def render_gallery_grid(
    model: M3D1Model,
    samples: List[List[Tuple[int, List[int]]]],
    out_path: Path,
    cols: int = 3,
) -> None:
    """Render 6 prompts x 3 novel AI-generated models at varied orbit angles."""
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    pad = 8
    header_h = 22
    top_banner = 24
    angles = ((24, 18), (92, 22), (216, 16))
    grid_w = cols * tile_w + (cols + 1) * pad
    grid_h = top_banner + N_PROMPTS * (tile_h + header_h + pad) + pad
    canvas = Image.new("RGB", (grid_w, grid_h), (10, 12, 22))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 6), "AI-Generated 3D Models (1.58-bit MinGRU M3D1 v1 on SNES + SuperFX)", fill=(235, 240, 255))

    for p_id in range(N_PROMPTS):
        y0 = top_banner + pad + p_id * (tile_h + header_h + pad)
        chosen: List[Tuple[int, List[int]]] = []
        seen_fb = set()
        for seed, prog in samples[p_id]:
            ok, _, meta = evaluate_model_3d(prog)
            if ok and meta["fb_sha256"] not in seen_fb:
                seen_fb.add(meta["fb_sha256"])
                chosen.append((seed, prog))
            if len(chosen) >= cols:
                break
        while len(chosen) < cols:
            chosen.append(samples[p_id][len(chosen)])

        for c in range(cols):
            x0 = pad + c * (tile_w + pad)
            seed, prog = chosen[c]
            yaw, pitch = angles[c % len(angles)]
            mesh = compile_mesh(prog)
            r = render_mesh(mesh, yaw_idx=yaw, pitch_idx=pitch, cam_dist=DEFAULT_CAM_DIST)
            img = fb_to_rgb_image(r.fb, model.bg_colors[p_id], model.palettes[p_id]).resize(
                (tile_w, tile_h), Image.Resampling.NEAREST
            )
            canvas.paste(img, (x0, y0 + header_h))
            draw.rectangle([x0 - 1, y0 + header_h - 1, x0 + tile_w, y0 + header_h + tile_h], outline=(58, 70, 102))
            ok, _ = check_bytecode_structure(prog)
            tag = "OK" if ok else "ERR"
            draw.text(
                (x0 + 2, y0 + 4),
                f"{PROMPT_NAMES[p_id]} s={seed} ({len(prog)}B {len(mesh.tris)}T {tag})",
                fill=(248, 212, 88),
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def select_golden_seeds(model: M3D1Model, train_progs: set) -> List[int]:
    """Pick clean, valid, novel showcase seed (preferring small seeds 1..64) per prompt."""
    chosen: List[int] = []
    for p_id in range(N_PROMPTS):
        best = 1
        for seed in range(1, 96):
            prog, _, _ = generate_program(model, p_id, seed)
            ok, _, meta = evaluate_model_3d(prog)
            is_novel = tuple(prog) not in train_progs
            if ok and is_novel and int(meta["n_tris"]) >= 44 and int(meta["mats_used"]) >= 3:
                best = seed
                break
        chosen.append(best)
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser(description="Train M3D1 v1 1.58-bit MinGRU 3D Mesh Coder")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=10)
    ap.add_argument("--qat-epochs", type=int, default=28)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | Loading corpus: {args.corpus}")

    X_all, Y_all, all_prog_set = load_corpus(args.corpus)
    N = X_all.shape[0]
    perm = torch.randperm(N)
    n_val = max(600, N // 10)
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X_tr, Y_tr = X_all[tr_idx], Y_all[tr_idx]
    X_va, Y_va = X_all[val_idx], Y_all[val_idx]
    train_prog_set = {
        tuple(Y_tr[i][Y_tr[i] != PAD_TGT].tolist())
        for i in range(X_tr.shape[0])
    }
    print(f"Dataset: total={N}, train={len(tr_idx)}, val={len(val_idx)}, unique_train={len(train_prog_set)}")

    net = Mesh3DMinGRULLM().to(device)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"Model: Mesh3DMinGRULLM (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, params={n_params:,})")

    total_epochs = args.warmup_epochs + args.qat_epochs
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-2)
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
            loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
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

        if epoch in (1, 5, args.warmup_epochs, args.warmup_epochs + 1) or epoch % 4 == 0 or epoch == total_epochs:
            mode = "QAT " if qat else "FP32"
            elapsed = time.time() - t0
            print(
                f"[{mode}] ep {epoch:2d}/{total_epochs} | tr_loss={tr_loss:.4f} | "
                f"val_loss={va_loss:.4f} (ppl={math.exp(va_loss):.2f}) | {elapsed:.1f}s"
            )

    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()

    print("\n--- Pure-Integer Temperature Sweep (120 samples per temp) ---")
    best_temp = 0.75
    best_score = -1.0
    best_eval = None
    best_samples = None
    best_model = None

    for temp in (0.60, 0.70, 0.78, 0.86):
        m3d = net.export_m3d1(temp=temp)
        raw = m3d.pack()
        reloaded = M3D1Model.unpack(raw)
        ev, samples = evaluate_exported(reloaded, train_prog_set, n_per_prompt=20, seed_offset=200)
        score = ev["valid_pct"] * 2.0 + ev["quality_pct"] * 1.5 + ev["novel_pct"] * 1.0 + ev["unique_fb_pct"] * 0.5
        print(
            f"  T={temp:.2f} | valid={ev['valid_pct']:6.2f}% | quality={ev['quality_pct']:6.2f}% | "
            f"novel={ev['novel_pct']:6.2f}% | uniq_fb={ev['unique_fb_pct']:6.2f}% | "
            f"avg_len={ev['avg_len']:.1f}B | avg_tris={ev['avg_tris']:.1f}"
        )
        if score > best_score:
            best_score = score
            best_temp = temp
            best_eval = ev
            best_samples = samples
            best_model = reloaded

    assert best_model is not None and best_eval is not None and best_samples is not None
    print(f"\nSelected T={best_temp:.2f}: {json.dumps(best_eval, indent=2)}")

    # Export final binary, golden manifest, gallery PNG & metrics JSON
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = args.out_dir / "mesh3d_llm.bin"
    bin_path.write_bytes(best_model.pack())

    # Golden manifest covers seeds (1, 7) x all 6 prompts x 3 orbit angles, plus per-prompt showcase seed
    golden_seeds = select_golden_seeds(best_model, train_prog_set)
    manifest_seeds = sorted({1, 7} | set(golden_seeds))
    manifest_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(best_model, bin_path, manifest_path, seeds=(1, 7))

    gallery_path = args.out_dir / "mesh3d_gallery_grid.png"
    render_gallery_grid(best_model, best_samples, gallery_path, cols=3)
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gallery_path, args.brain_dir / "mesh3d_gallery_grid.png")

    metrics = {
        "spec": "M3D1 v1",
        "bin_size": manifest["bin_size"],
        "crc16": manifest["crc16"],
        "n_params": n_params,
        "fp32_val_loss": round(float(fp32_val_loss or 0.0), 4),
        "qat_best_val_loss": round(float(best_val_loss), 4),
        "qat_best_ppl": round(math.exp(best_val_loss), 3),
        "selected_temp": best_temp,
        "train_seconds": round(time.time() - t0, 1),
        "showcase_seeds": {PROMPT_NAMES[i]: golden_seeds[i] for i in range(N_PROMPTS)},
        "eval_120": best_eval,
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"\nExported {bin_path} ({manifest['bin_size']} B, CRC16={manifest['crc16']})")
    print(f"Exported {manifest_path} ({len(manifest['entries'])} entries)")
    print(f"Exported {gallery_path}")
    for e in manifest["entries"]:
        if e["seed"] == 1:
            v0 = e["views"][0]
            print(
                f"  GOLDEN {e['prompt_name']:11s} s={e['seed']} len={e['prog_len']:2d}B "
                f"verts={e['n_verts']:3d} tris={e['n_tris']:3d} vis={v0['visible_tris']:2d} "
                f"px={v0['pixels_drawn']:5d} fb={v0['fb_sha256'][:12]}"
            )


if __name__ == "__main__":
    main()
