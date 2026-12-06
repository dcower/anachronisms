"""MPS QAT Training, Teacher KD, Evaluation, and VCAT v1 Export for 512B VMU Persian Cats.

Staged pipeline:
  1. Load cached tokenized 24-tile datasets + K=256 8x8 codebook from out/cache/vcat_dataset.npz
  2. Train FP32 VisualTransformerTeacher (~3.3M params) on general aligned cats -> Persian cats
  3. Train 512B VCATMinGRU (L=3, D=64, D_ff=48, n_ffn=3, 1.58b ternary + INT4 emb/pos/lm_head):
     - Stage A: Pretrain on 30,944 aligned general cats (KD + CE)
     - Stage B: Fine-tune on Persian cats with coat conditioning (KD warm-start -> pure CE polish)
  4. Export bit-exact out/vmu_cats.bin, out/golden_tests.json, out/metrics.json, and contact sheets!
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from codebook import (
    CACHE_DIR,
    pack_codebook_bytes,
    render_tiles_to_32x48,
)
from model import VCATConfig, VCATMinGRU, VisualTransformerTeacher
from prep_dataset import COAT_LABEL_NAMES, OUT_DIR, make_contact_sheet
from ref_infer import (
    COAT_ANY,
    COAT_BLACK,
    COAT_CALICO,
    COAT_GINGER,
    COAT_NAMES,
    COAT_SILVER,
    COAT_WHITE,
    VCATIntegerEngine,
    VCATModel,
    build_golden_tests,
    eval_integer_nll,
    export_pytorch_vcat,
)


def get_device() -> torch.device:
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def make_xy(tile_seqs: np.ndarray, start_toks: np.ndarray) -> Tuple[torch.Tensor, torch.Tensor]:
    """Build (x, y) tensors of shape (N, 24): x = [start, t0..t22], y = [t0..t23]."""
    N = len(tile_seqs)
    x = np.empty((N, 24), dtype=np.int64)
    x[:, 0] = start_toks.astype(np.int64)
    x[:, 1:] = tile_seqs[:, :-1].astype(np.int64)
    y = tile_seqs.astype(np.int64)
    return torch.from_numpy(x), torch.from_numpy(y)


@torch.no_grad()
def eval_pytorch_nll(
    model: nn.Module,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    device: torch.device,
    batch_size: int = 256,
    is_teacher: bool = False,
) -> Dict[str, float]:
    model.eval()
    total_nats = 0.0
    total_toks = 0
    for i in range(0, x_all.size(0), batch_size):
        xb = x_all[i : i + batch_size].to(device)
        yb = y_all[i : i + batch_size].to(device)
        logits = model(xb) if is_teacher else model(xb)[0]
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), yb.reshape(-1), reduction="sum")
        total_nats += float(loss.item())
        total_toks += yb.numel()
    nll = total_nats / max(1, total_toks)
    return {
        "nll": nll,
        "bpt": nll / math.log(2.0),
        "ppl": math.exp(nll),
        "tokens": total_toks,
    }


def train_teacher(
    x_pre: torch.Tensor,
    y_pre: torch.Tensor,
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    x_va: torch.Tensor,
    y_va: torch.Tensor,
    device: torch.device,
    pre_epochs: int = 12,
    ft_epochs: int = 18,
    batch_size: int = 256,
    seed: int = 1998,
) -> Tuple[VisualTransformerTeacher, Dict[str, float]]:
    torch.manual_seed(seed)
    teacher = VisualTransformerTeacher(
        vocab_size=264, m_tiles=256, n_pos=24, d_model=256, n_layers=4, n_heads=8, d_ff=1024, dropout=0.15
    ).to(device)
    n_params = sum(p.numel() for p in teacher.parameters())
    print(f"\n=== Training FP32 Transformer Teacher ({n_params/1e6:.2f}M params) ===")
    t0 = time.time()

    # Stage A: Pretrain on general aligned cats
    opt = torch.optim.AdamW(teacher.parameters(), lr=1.5e-3, weight_decay=0.02)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=pre_epochs, eta_min=1e-4)
    N_pre = x_pre.size(0)
    for ep in range(1, pre_epochs + 1):
        teacher.train()
        perm = torch.randperm(N_pre)
        for i in range(0, N_pre, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_pre[idx].to(device)
            yb = y_pre[idx].to(device)
            opt.zero_grad(set_to_none=True)
            logits = teacher(xb)
            loss = F.cross_entropy(logits.reshape(-1, 256), yb.reshape(-1), label_smoothing=0.02)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(teacher.parameters(), 1.0)
            opt.step()
        sched.step()
        if ep in (1, pre_epochs // 2, pre_epochs):
            vm = eval_pytorch_nll(teacher, x_va, y_va, device, is_teacher=True)
            print(f"  [Teacher Pre {ep:02d}/{pre_epochs}] persian_val_bpt={vm['bpt']:.4f} ppl={vm['ppl']:.2f} ({time.time()-t0:.1f}s)")

    # Stage B: Fine-tune on Persian cats with coat conditioning + 15% ANY dropout
    opt = torch.optim.AdamW(teacher.parameters(), lr=4e-4, weight_decay=0.03)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=ft_epochs, eta_min=1e-5)
    best_bpt = float("inf")
    best_state = None
    N_tr = x_tr.size(0)
    for ep in range(1, ft_epochs + 1):
        teacher.train()
        perm = torch.randperm(N_tr)
        for i in range(0, N_tr, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            mask = torch.rand(xb.size(0)) < 0.15
            xb[mask, 0] = COAT_ANY
            xb = xb.to(device)
            yb = y_tr[idx].to(device)
            opt.zero_grad(set_to_none=True)
            logits = teacher(xb)
            loss = F.cross_entropy(logits.reshape(-1, 256), yb.reshape(-1), label_smoothing=0.03)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(teacher.parameters(), 1.0)
            opt.step()
        sched.step()
        vm = eval_pytorch_nll(teacher, x_va, y_va, device, is_teacher=True)
        if vm["bpt"] < best_bpt:
            best_bpt = vm["bpt"]
            best_state = {k: v.detach().cpu().clone() for k, v in teacher.state_dict().items()}
        if ep in (1, 6, 12, ft_epochs):
            print(f"  [Teacher FT  {ep:02d}/{ft_epochs}] persian_val_bpt={vm['bpt']:.4f} ppl={vm['ppl']:.2f} (best={best_bpt:.4f}, {time.time()-t0:.1f}s)")

    if best_state is not None:
        teacher.load_state_dict(best_state)
    teacher.eval()
    final_vm = eval_pytorch_nll(teacher, x_va, y_va, device, is_teacher=True)
    return teacher, final_vm


def train_student_stage(
    model: VCATMinGRU,
    x_data: torch.Tensor,
    y_data: torch.Tensor,
    x_va: torch.Tensor,
    y_va: torch.Tensor,
    device: torch.device,
    epochs: int,
    lr: float,
    eta_min: float,
    batch_size: int = 256,
    teacher: Optional[VisualTransformerTeacher] = None,
    kd_alpha_start: float = 0.0,
    kd_alpha_end: float = 0.0,
    kd_temp: float = 2.0,
    any_dropout: float = 0.0,
    hamming_soft_w: float = 0.0,
    hamming_probs: Optional[torch.Tensor] = None,
    tag: str = "Train",
    seed: int = 1998,
) -> Dict[str, float]:
    torch.manual_seed(seed)
    model = model.to(device)
    if teacher is not None:
        teacher = teacher.to(device)
        teacher.eval()

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=eta_min)

    best_bpt = float("inf")
    best_state = None
    N = x_data.size(0)
    t0 = time.time()

    for ep in range(1, epochs + 1):
        model.train()
        perm = torch.randperm(N)
        frac = (ep - 1) / max(1, epochs - 1)
        alpha_kd = kd_alpha_start + frac * (kd_alpha_end - kd_alpha_start)

        ep_ce = 0.0
        ep_toks = 0
        for i in range(0, N, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_data[idx].clone()
            if any_dropout > 0.0:
                mask = torch.rand(xb.size(0)) < any_dropout
                xb[mask, 0] = COAT_ANY
            xb = xb.to(device)
            yb = y_data[idx].to(device)

            opt.zero_grad(set_to_none=True)
            s_logits, _ = model(xb)
            s_flat = s_logits.reshape(-1, 256)
            y_flat = yb.reshape(-1)
            ce_loss = F.cross_entropy(s_flat, y_flat)

            loss = ce_loss
            if teacher is not None and alpha_kd > 0.0:
                with torch.no_grad():
                    t_logits = teacher(xb).reshape(-1, 256)
                kd_loss = F.kl_div(
                    F.log_softmax(s_flat / kd_temp, dim=-1),
                    F.softmax(t_logits / kd_temp, dim=-1),
                    reduction="batchmean",
                ) * (kd_temp * kd_temp)
                loss = (1.0 - alpha_kd) * ce_loss + alpha_kd * kd_loss

            if hamming_soft_w > 0.0 and hamming_probs is not None:
                soft_t = hamming_probs[y_flat]
                soft_loss = -(soft_t * F.log_softmax(s_flat, dim=-1)).sum(dim=-1).mean()
                loss = (1.0 - hamming_soft_w) * loss + hamming_soft_w * soft_loss

            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()

            ep_ce += float(ce_loss.item()) * y_flat.numel()
            ep_toks += y_flat.numel()

        sched.step()
        vm = eval_pytorch_nll(model, x_va, y_va, device)
        if vm["bpt"] < best_bpt:
            best_bpt = vm["bpt"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        if ep == 1 or ep % max(1, epochs // 5) == 0 or ep == epochs:
            tr_bpt = (ep_ce / max(1, ep_toks)) / math.log(2.0)
            print(
                f"  [{tag:10s} {ep:02d}/{epochs}] tr_bpt={tr_bpt:.4f}  "
                f"val_bpt={vm['bpt']:.4f} (best={best_bpt:.4f})  kd={alpha_kd:.2f}  ({time.time()-t0:.1f}s)"
            )

    if best_state is not None:
        model.load_state_dict(best_state)
    return eval_pytorch_nll(model, x_va, y_va, device)


def audit_generated_cats(
    vcat: VCATModel,
    codebook_256x64: np.ndarray,
    train_tiles_all: np.ndarray,
    temp_mul: int = 2,
    n_per_coat: int = 10,
) -> Dict[str, object]:
    """Audit diversity, novelty (nearest training cat pixel distance), and coat separation."""
    eng = VCATIntegerEngine(vcat)
    # Precompute flat 1536-bit vectors for all unique training cats
    train_bits = np.stack([render_tiles_to_32x48(seq, codebook_256x64).reshape(-1) for seq in train_tiles_all], axis=0).astype(np.float32)
    train_sum = train_bits.sum(axis=1)

    coat_tokens = [COAT_ANY, COAT_WHITE, COAT_GINGER, COAT_SILVER, COAT_BLACK, COAT_CALICO]
    all_hashes = set()
    nn_dists = []
    density_by_coat: Dict[str, float] = {}
    sample_grids: List[Tuple[str, np.ndarray]] = []

    for c_tok in coat_tokens:
        cname = COAT_NAMES[c_tok]
        dens_list = []
        for i in range(n_per_coat):
            seed = (0x1998 + c_tok * 331 + i * 7919) & 0xFFFF
            res = eng.generate(seed=seed, temp_mul=temp_mul, start_tok=c_tok, trace=False)
            all_hashes.add(res["lcd_sha256"])
            pix = vcat.render_pixels(res["tiles"])  # (32, 48)
            dens_list.append(float(pix.mean()))

            # Nearest neighbor Hamming distance in 1536-pixel space
            v = pix.reshape(-1).astype(np.float32)
            d = train_sum + float(v.sum()) - 2.0 * (train_bits @ v)
            nn_dists.append(float(d.min()))

            if i < 4:
                sample_grids.append((f"{cname} #{seed:04X}", pix))
        density_by_coat[cname] = float(np.mean(dens_list))

    total = len(coat_tokens) * n_per_coat
    return {
        "temp_mul": temp_mul,
        "n_samples": total,
        "unique_rate": len(all_hashes) / total,
        "exact_copy_rate": sum(1 for d in nn_dists if d == 0.0) / total,
        "mean_nn_pixel_hamming": float(np.mean(nn_dists)),
        "min_nn_pixel_hamming": float(np.min(nn_dists)),
        "mean_nn_pixel_diff_pct": 100.0 * float(np.mean(nn_dists)) / 1536.0,
        "dark_density_by_coat": density_by_coat,
        "_samples": sample_grids,
    }


def render_4x4_showcase(
    vcat: VCATModel,
    out_png: Path,
    temp_mul: int = 2,
    title: str = "VMU 512B Persian Cat Generator (VCAT v1 — Pure Integer)",
) -> None:
    """Render a crisp 4x4 contact sheet across all coat styles and unseen seeds."""
    eng = VCATIntegerEngine(vcat)
    # 16 diverse cats: 3 WHITE, 3 GINGER, 3 SILVER, 3 BLACK, 2 CALICO, 2 ANY
    plan = [
        (COAT_WHITE, 0x1998), (COAT_WHITE, 0x2A41), (COAT_WHITE, 0x5C19), (COAT_ANY, 0x1998),
        (COAT_GINGER, 0x1998), (COAT_GINGER, 0x3B77), (COAT_GINGER, 0x71D3), (COAT_ANY, 0x4C3C),
        (COAT_SILVER, 0x1998), (COAT_SILVER, 0x62E5), (COAT_SILVER, 0x904B), (COAT_CALICO, 0x1998),
        (COAT_BLACK, 0x1998), (COAT_BLACK, 0x48F1), (COAT_BLACK, 0x8C23), (COAT_CALICO, 0x5E29),
    ]
    bits_list = []
    labels = []
    for c_tok, seed in plan:
        res = eng.generate(seed=seed, temp_mul=temp_mul, start_tok=c_tok, trace=False)
        bits_list.append(vcat.render_pixels(res["tiles"]))
        labels.append(f"{COAT_NAMES[c_tok]} 0x{seed:04X}")

    sheet = make_contact_sheet(bits_list, labels=labels, cols=4, scale=5, title=title)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    print(f"Saved 4x4 showcase grid: {out_png}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-ffn", type=int, default=3, choices=[2, 3, 4])
    ap.add_argument("--pre-epochs", type=int, default=22)
    ap.add_argument("--kd-epochs", type=int, default=28)
    ap.add_argument("--ce-epochs", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1998)
    ap.add_argument("--brain-dir", type=Path, default=None)
    args = ap.parse_args()

    device = get_device()
    print(f"Device: {device}")

    npz = np.load(CACHE_DIR / "vcat_dataset.npz")
    cb = npz["codebook"]          # (256, 64)
    pre_toks = npz["pre_toks"]    # (N_pre, 24)
    tr_toks = npz["tr_toks"]      # (N_tr, 24)
    tr_coats = npz["tr_coats"]    # (N_tr,)
    va_toks = npz["va_toks"]      # (N_va, 24)
    va_coats = npz["va_coats"]    # (N_va,)
    te_toks = npz["te_toks"]      # (N_te, 24)
    te_coats = npz["te_coats"]    # (N_te,)
    cb_bytes = pack_codebook_bytes(cb)

    # Start tokens: general cats -> COAT_ANY (256); Persian cats -> 257 + coat (0..4)
    pre_starts = np.full(len(pre_toks), COAT_ANY, dtype=np.int64)
    tr_starts = (257 + tr_coats.astype(np.int64))
    va_starts = (257 + va_coats.astype(np.int64))
    te_starts = (257 + te_coats.astype(np.int64))

    x_pre, y_pre = make_xy(pre_toks, pre_starts)
    x_tr, y_tr = make_xy(tr_toks, tr_starts)
    x_va, y_va = make_xy(va_toks, va_starts)
    x_te, y_te = make_xy(te_toks, te_starts)

    # Pairwise codebook Hamming soft targets (tiny smoothing toward visually identical tiles)
    cb_f = cb.astype(np.float32)
    cb_sum = cb_f.sum(axis=1)
    ham_mat = cb_sum[:, None] + cb_sum[None, :] - 2.0 * (cb_f @ cb_f.T)
    ham_logits = -ham_mat / 2.2
    ham_logits -= ham_logits.max(axis=1, keepdims=True)
    ham_probs = np.exp(ham_logits)
    ham_probs /= ham_probs.sum(axis=1, keepdims=True)
    ham_probs_t = torch.from_numpy(ham_probs.astype(np.float32)).to(device)

    # 1. Train FP32 Transformer Teacher
    teacher, teacher_val = train_teacher(
        x_pre, y_pre, x_tr, y_tr, x_va, y_va, device=device,
        pre_epochs=12, ft_epochs=18, batch_size=256, seed=args.seed,
    )
    teacher_test = eval_pytorch_nll(teacher, x_te, y_te, device, is_teacher=True)
    print(f"Teacher Persian TEST: bpt={teacher_test['bpt']:.4f}, ppl={teacher_test['ppl']:.2f}")

    # 2. Train 512B VCATMinGRU student
    cfg = VCATConfig(
        n_layers=3, d_model=64, d_ff=48, n_ffn=args.n_ffn,
        vocab_size=264, m_tiles=256, n_pos=24, top_k=12, quant_mode="ternary",
    )
    student = VCATMinGRU(cfg).to(device)

    print(f"\n=== Stage A: Pretrain 512B VCATMinGRU (n_ffn={args.n_ffn}) on {len(pre_toks):,} aligned cats ===")
    pre_val = train_student_stage(
        student, x_pre, y_pre, x_va, y_va, device=device,
        epochs=args.pre_epochs, lr=0.012, eta_min=0.002, batch_size=256,
        teacher=teacher, kd_alpha_start=0.50, kd_alpha_end=0.25, kd_temp=2.0,
        any_dropout=0.0, hamming_soft_w=0.0, tag="Pre-KD", seed=args.seed,
    )

    print(f"\n=== Stage B1: Persian Fine-Tune (Teacher KD warm-start) on {len(tr_toks):,} cats ===")
    kd_val = train_student_stage(
        student, x_tr, y_tr, x_va, y_va, device=device,
        epochs=args.kd_epochs, lr=0.006, eta_min=0.001, batch_size=256,
        teacher=teacher, kd_alpha_start=0.60, kd_alpha_end=0.15, kd_temp=2.0,
        any_dropout=0.15, hamming_soft_w=0.04, hamming_probs=ham_probs_t,
        tag="Pers-KD", seed=args.seed + 1,
    )

    print(f"\n=== Stage B2: Pure CE Cosine Polish (matching integer logits!) ===")
    ce_val = train_student_stage(
        student, x_tr, y_tr, x_va, y_va, device=device,
        epochs=args.ce_epochs, lr=0.0025, eta_min=0.0001, batch_size=256,
        teacher=None, kd_alpha_start=0.0, kd_alpha_end=0.0,
        any_dropout=0.15, hamming_soft_w=0.0,
        tag="Pers-CE", seed=args.seed + 2,
    )

    student_test_pyt = eval_pytorch_nll(student, x_te, y_te, device)
    print(f"\nStudent PyTorch TEST: bpt={student_test_pyt['bpt']:.4f}, ppl={student_test_pyt['ppl']:.2f}")

    # 3. Export bit-exact VCATModel & verify pure-integer test BPT!
    vcat = export_pytorch_vcat(student, cb_bytes)
    blob = vcat.to_bytes()
    vcat_rt = VCATModel.from_bytes(blob)
    assert vcat_rt.to_bytes() == blob

    t_int = time.time()
    int_test = eval_integer_nll(vcat_rt, te_toks, te_starts)
    int_val = eval_integer_nll(vcat_rt, va_toks, va_starts)
    print(
        f"Student INTEGER TEST: bpt={int_test['bpt']:.4f}, ppl={int_test['ppl']:.2f} "
        f"(gap={int_test['bpt'] - student_test_pyt['bpt']:+.4f} BPT, eval {time.time()-t_int:.1f}s)"
    )
    print(f"Binary size: {vcat_rt.total_bytes:,} B / 59,392 B (CRC16=0x{vcat_rt.crc16:04X})")

    # 4. Audit generated cats (novelty, uniqueness, coat tone separation)
    audit_bal = audit_generated_cats(vcat_rt, cb, tr_toks[::6], temp_mul=2, n_per_coat=10)
    audit_calm = audit_generated_cats(vcat_rt, cb, tr_toks[::6], temp_mul=4, n_per_coat=10)
    for name, a in [("BAL (t=2)", audit_bal), ("CALM (t=4)", audit_calm)]:
        print(
            f"Audit {name}: unique={a['unique_rate']*100:.0f}%, exact_copy={a['exact_copy_rate']*100:.0f}%, "
            f"mean_NN_diff={a['mean_nn_pixel_diff_pct']:.1f}% ({a['mean_nn_pixel_hamming']:.0f}/1536 px)"
        )
        dens_str = "  ".join(f"{k}={v:.2f}" for k, v in a["dark_density_by_coat"].items())
        print(f"  Coat dark density: {dens_str}")

    # 5. Save artifacts
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bin_path = OUT_DIR / "vmu_cats.bin"
    bin_path.write_bytes(blob)

    golden_spec = [
        (0x1998, 2, COAT_ANY),
        (0x1998, 2, COAT_WHITE),
        (0x1998, 2, COAT_GINGER),
        (0x1998, 2, COAT_SILVER),
        (0x1998, 2, COAT_BLACK),
        (0x1998, 2, COAT_CALICO),
        (0x4C3C, 4, COAT_WHITE),
        (0x352F, 1, COAT_GINGER),
        (0x71D3, 0, COAT_BLACK),
        (0x0000, 2, COAT_SILVER),
    ]
    golden = build_golden_tests(vcat_rt, golden_spec)
    (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2) + "\n")

    render_4x4_showcase(
        vcat_rt, OUT_DIR / "vmu_cats_grid.png", temp_mul=2,
        title="VMU 512B Persian Cats (VCAT v1 - Pure Integer, BAL temp=2)",
    )
    render_4x4_showcase(
        vcat_rt, OUT_DIR / "vmu_cats_grid_calm.png", temp_mul=4,
        title="VMU 512B Persian Cats (VCAT v1 - Pure Integer, CALM temp=4)",
    )
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        render_4x4_showcase(
            vcat_rt, args.brain_dir / "vmu_cats_grid_bal.png", temp_mul=2,
            title="VMU 512B Persian Cats (VCAT v1 - Pure Integer, BAL temp=2)",
        )
        render_4x4_showcase(
            vcat_rt, args.brain_dir / "vmu_cats_grid_calm.png", temp_mul=4,
            title="VMU 512B Persian Cats (VCAT v1 - Pure Integer, CALM temp=4)",
        )

    dataset_meta = json.loads((CACHE_DIR / "dataset_meta.json").read_text())
    metrics = {
        "format": "VCAT v1",
        "config": {
            "L": cfg.n_layers,
            "D": cfg.d_model,
            "D_ff": cfg.d_ff,
            "n_ffn": cfg.n_ffn,
            "V": cfg.vocab_size,
            "M_tiles": cfg.m_tiles,
            "n_pos": cfg.n_pos,
            "top_k": cfg.top_k,
        },
        "binary_bytes": vcat_rt.total_bytes,
        "binary_crc16": f"0x{vcat_rt.crc16:04X}",
        "dataset": dataset_meta,
        "teacher_val": teacher_val,
        "teacher_test": teacher_test,
        "student_val_pre": pre_val,
        "student_val_kd": kd_val,
        "student_val_ce": ce_val,
        "student_val_int": int_val,
        "student_test_pyt": student_test_pyt,
        "student_test_int": int_test,
        "quant_gap_bpt": int_test["bpt"] - student_test_pyt["bpt"],
        "audit_bal": {k: v for k, v in audit_bal.items() if not k.startswith("_")},
        "audit_calm": {k: v for k, v in audit_calm.items() if not k.startswith("_")},
    }
    (OUT_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"Wrote {bin_path}, golden_tests.json, metrics.json, and 4x4 contact sheets!")


if __name__ == "__main__":
    main()
