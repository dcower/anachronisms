"""100% Random Procedural 16x16 CSG Shape Corpus & MPS-Accelerated Exact Greedy-Oracle Solver.

Generates 60,000+ completely random arbitrary 16x16 binary shapes (ZERO overlap with the
12 OOD showcase shapes!) and computes canonical highest-IoU-gain next-primitive transitions
using exact MPS matmul scoring over the entire 10-opcode CSG primitive bank.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import List, Tuple

import numpy as np
import torch

from ref_sketch import (
    OOD_PRESETS,
    P2_MAX,
    R2_LUT,
    ascii_to_grid,
    rasterize_instr,
)


def make_features_576_batch(tgt_np: np.ndarray, cur_np: np.ndarray) -> np.ndarray:
    """Vectorized exact mirror of ref_sketch.build_features_int (int8 in [-48..+48])."""
    t2d = tgt_np.reshape(-1, 16, 16).astype(np.int16)
    c2d = cur_np.reshape(-1, 16, 16).astype(np.int16)
    res = t2d - c2d
    miss = (res > 0).astype(np.int16)
    over = (res < 0).astype(np.int16)
    f0 = res.reshape(-1, 256) * 48
    f1 = (t2d.reshape(-1, 256) * 2 - 1) * 48
    f2 = miss.sum(axis=2) * 3
    f3 = miss.sum(axis=1) * 3
    f4 = over.sum(axis=2) * 3
    f5 = over.sum(axis=1) * 3
    return np.concatenate([f0, f1, f2, f3, f4, f5], axis=1).astype(np.int8)


def build_primitive_bank(device: torch.device) -> Tuple[List[Tuple[int, int, int, int, int]], torch.Tensor, List[Tuple[int, int, int, int, int]], torch.Tensor]:
    """Build complete canonical additive & subtractive primitive banks on device.

    Canonicalization:
    - Thin horizontal bars (h <= 2, w >= 4) -> HLINE_ADD (op 4)
    - Thin vertical bars   (w <= 2, h >= 4) -> VLINE_ADD (op 5)
    - All other boxes -> RECT_ADD (op 0)
    - Subtractive bank -> RECT_SUB (op 1) + CIRC_SUB (op 3)
    """
    ops_add: List[Tuple[int, int, int, int, int]] = []
    masks_add: List[np.ndarray] = []
    ops_sub: List[Tuple[int, int, int, int, int]] = []
    masks_sub: List[np.ndarray] = []

    # RECT / HLINE / VLINE
    for x in range(16):
        for y in range(16):
            for p1 in range(16 - x):
                w = p1 + 1
                for p2 in range(16 - y):
                    h = p2 + 1
                    m = np.zeros((16, 16), dtype=np.float32)
                    m[y : y + h, x : x + w] = 1.0
                    flat = m.reshape(256)
                    # Always available as RECT_SUB (op 1)
                    ops_sub.append((1, x, y, p1, p2))
                    masks_sub.append(flat)
                    # Canonical ADD op
                    if h <= 2 and w >= 4:
                        ops_add.append((4, x, y, p1, h - 1))
                    elif w <= 2 and h >= 4:
                        ops_add.append((5, x, y, p2, w - 1))
                    else:
                        ops_add.append((0, x, y, p1, p2))
                    masks_add.append(flat)

    # CIRC_ADD (op 2) & CIRC_SUB (op 3)
    yy, xx = np.mgrid[0:16, 0:16]
    for cx in range(16):
        for cy in range(16):
            d2 = (xx - cx) ** 2 + (yy - cy) ** 2
            for r_idx, r2 in enumerate(R2_LUT):
                if r_idx == 0:
                    continue  # 1-px circle covered by 1x1 RECT
                flat = (d2 <= r2).astype(np.float32).reshape(256)
                ops_add.append((2, cx, cy, r_idx, 0))
                masks_add.append(flat)
                ops_sub.append((3, cx, cy, r_idx, 0))
                masks_sub.append(flat)

    # DIAG_R_ADD (op 6)
    for x in range(16):
        for y in range(16):
            for p1 in range(2, 16):
                for thick in range(4):
                    m = np.zeros((16, 16), dtype=np.float32)
                    for i in range(p1 + 1):
                        py = y + i
                        if py >= 16:
                            break
                        for t in range(thick + 1):
                            px = x + i + t
                            if 0 <= px < 16:
                                m[py, px] = 1.0
                    if m.sum() >= 3:
                        ops_add.append((6, x, y, p1, thick))
                        masks_add.append(m.reshape(256))

    # DIAG_L_ADD (op 7)
    for x in range(16):
        for y in range(16):
            for p1 in range(2, 16):
                for thick in range(4):
                    m = np.zeros((16, 16), dtype=np.float32)
                    for i in range(p1 + 1):
                        py = y + i
                        if py >= 16:
                            break
                        for t in range(thick + 1):
                            px = x - i - t
                            if 0 <= px < 16:
                                m[py, px] = 1.0
                    if m.sum() >= 3:
                        ops_add.append((7, x, y, p1, thick))
                        masks_add.append(m.reshape(256))

    # TRI_ADD (op 8)
    for x in range(16):
        for y in range(16):
            for p1 in range(2, 12):
                for d in range(2):
                    m = np.zeros((16, 16), dtype=np.float32)
                    for dy in range(p1 + 1):
                        py = (y + dy) if d == 0 else (y - dy)
                        if 0 <= py < 16:
                            m[py, max(0, x - dy) : min(15, x + dy) + 1] = 1.0
                    if m.sum() >= 4:
                        ops_add.append((8, x, y, p1, d))
                        masks_add.append(m.reshape(256))

    M_add = torch.from_numpy(np.array(masks_add, dtype=np.float32)).to(device)
    M_sub = torch.from_numpy(np.array(masks_sub, dtype=np.float32)).to(device)
    return ops_add, M_add, ops_sub, M_sub


def _apply_np(canv: np.ndarray, op: int, x: int, y: int, p1: int, p2: int) -> None:
    buf = canv.reshape(256).tolist()
    rasterize_instr(buf, op, x, y, (p1 << 4) | p2)
    canv[:] = np.array(buf, dtype=np.uint8).reshape(16, 16)


def generate_random_targets(n_shapes: int, seed: int = 2026) -> np.ndarray:
    """Generate 100% random procedural 16x16 shapes with STRICT zero overlap against all 12 OOD presets."""
    ood_grids = [np.array(ascii_to_grid(rows), dtype=np.uint8) for _, rows in OOD_PRESETS]
    ood_bytes = {g.tobytes() for g in ood_grids}

    rng = np.random.default_rng(seed)
    tgts = np.zeros((n_shapes, 256), dtype=np.uint8)
    count = 0

    while count < n_shapes:
        canv = np.zeros((16, 16), dtype=np.uint8)
        archetype = int(rng.integers(0, 6))
        sym = rng.random() < 0.35

        if archetype == 0:
            # Random hollow box or ring + random attachments/notches
            if rng.random() < 0.55:
                w = int(rng.integers(5, 15))
                h = int(rng.integers(5, 15))
                x = int(rng.integers(0, 17 - w))
                y = int(rng.integers(0, 17 - h))
                canv[y : y + h, x : x + w] = 1
                bw = int(rng.integers(1, 3))
                bh = int(rng.integers(1, 3))
                if w > 2 * bw and h > 2 * bh:
                    canv[y + bh : y + h - bh, x + bw : x + w - bw] = 0
            else:
                cx = int(rng.integers(3, 13))
                cy = int(rng.integers(3, 13))
                r_out = int(rng.integers(6, 15))
                r_in = int(rng.integers(2, max(3, r_out - 2)))
                _apply_np(canv, 2, cx, cy, r_out, 0)
                _apply_np(canv, 3, cx, cy, r_in, 0)
            for _ in range(int(rng.integers(1, 4))):
                op = int(rng.choice([0, 1, 2, 4, 5, 6, 7]))
                _apply_random_prim(canv, rng, op)

        elif archetype == 1:
            # Thin-stroke / diagonal / angular compositions
            for _ in range(int(rng.integers(2, 6))):
                op = int(rng.choice([6, 7, 4, 5, 0, 8], p=[0.27, 0.27, 0.14, 0.14, 0.10, 0.08]))
                _apply_random_prim(canv, rng, op)

        elif archetype == 2:
            # Solid base + 2..4 targeted cutouts (teaches subtractive carving!)
            base_op = int(rng.choice([0, 2, 8], p=[0.45, 0.35, 0.20]))
            _apply_random_prim(canv, rng, base_op, large=True)
            if rng.random() < 0.5:
                _apply_random_prim(canv, rng, int(rng.choice([0, 2, 8])))
            for _ in range(int(rng.integers(1, 5))):
                sub_op = int(rng.choice([1, 3], p=[0.65, 0.35]))
                _apply_random_prim(canv, rng, sub_op, small=True)

        elif archetype == 3:
            # Multi-part disconnected/connected random primitives (2..7)
            n_p = int(rng.integers(2, 8))
            for k in range(n_p):
                allow_sub = (k >= 1) and (rng.random() < 0.38)
                if allow_sub:
                    op = int(rng.choice([1, 3], p=[0.65, 0.35]))
                else:
                    op = int(rng.choice([0, 2, 4, 5, 6, 7, 8], p=[0.28, 0.22, 0.09, 0.09, 0.10, 0.10, 0.12]))
                _apply_random_prim(canv, rng, op)

        else:
            # General CSG + freehand-like small pixel jitter (simulates human D-pad drawings!)
            n_p = int(rng.integers(2, 7))
            for k in range(n_p):
                allow_sub = (k >= 1) and (rng.random() < 0.42)
                op = int(rng.choice([1, 3], p=[0.6, 0.4])) if allow_sub else int(
                    rng.choice([0, 2, 4, 5, 6, 7, 8], p=[0.28, 0.22, 0.09, 0.09, 0.10, 0.10, 0.12])
                )
                _apply_random_prim(canv, rng, op)
            # Small morphological jitter on 20% of archetype 4/5
            if archetype == 5 and rng.random() < 0.5:
                for _ in range(int(rng.integers(1, 4))):
                    jx = int(rng.integers(1, 15))
                    jy = int(rng.integers(1, 15))
                    canv[jy, jx] = int(rng.integers(0, 2))

        if sym:
            canv = np.maximum(canv, canv[:, ::-1])

        s = int(canv.sum())
        if 12 <= s <= 215:
            flat = canv.reshape(256)
            if flat.tobytes() not in ood_bytes:
                tgts[count] = flat
                count += 1
    return tgts


def _apply_random_prim(canv: np.ndarray, rng: np.random.Generator, op: int, large: bool = False, small: bool = False) -> None:
    if op in (0, 1):
        lo, hi = (6, 15) if large else ((1, 6) if small else (1, 13))
        w = int(rng.integers(lo, hi))
        h = int(rng.integers(lo, hi))
        x = int(rng.integers(0, 17 - w))
        y = int(rng.integers(0, 17 - h))
        canv[y : y + h, x : x + w] = 1 if op == 0 else 0
    elif op in (2, 3):
        lo, hi = (8, 16) if large else ((1, 7) if small else (1, 15))
        p1 = int(rng.integers(lo, hi))
        x = int(rng.integers(1, 15))
        y = int(rng.integers(1, 15))
        _apply_np(canv, op, x, y, p1, 0)
    elif op == 4:
        l = int(rng.integers(3, 15))
        x = int(rng.integers(0, 17 - l))
        y = int(rng.integers(0, 15))
        thick = int(rng.integers(1, 3))
        canv[y : min(16, y + thick), x : x + l] = 1
    elif op == 5:
        l = int(rng.integers(3, 15))
        x = int(rng.integers(0, 15))
        y = int(rng.integers(0, 17 - l))
        thick = int(rng.integers(1, 3))
        canv[y : y + l, x : min(16, x + thick)] = 1
    elif op == 6:
        l = int(rng.integers(3, 15))
        x = int(rng.integers(0, 14))
        y = int(rng.integers(0, 14))
        p2 = int(rng.integers(0, 4))
        _apply_np(canv, 6, x, y, l - 1, p2)
    elif op == 7:
        l = int(rng.integers(3, 15))
        x = int(rng.integers(2, 16))
        y = int(rng.integers(0, 14))
        p2 = int(rng.integers(0, 4))
        _apply_np(canv, 7, x, y, l - 1, p2)
    elif op == 8:
        d = int(rng.integers(0, 2))
        lo, hi = (5, 10) if large else (3, 9)
        h = int(rng.integers(lo, hi))
        x = int(rng.integers(2, 14))
        y = int(rng.integers(0, 16 - h)) if d == 0 else int(rng.integers(h, 16))
        _apply_np(canv, 8, x, y, h - 1, d)


@torch.no_grad()
def solve_oracle_batch(
    tgts_np: np.ndarray,
    ops_add: List[Tuple[int, int, int, int, int]],
    M_add: torch.Tensor,
    ops_sub: List[Tuple[int, int, int, int, int]],
    M_sub: torch.Tensor,
    device: torch.device,
    curs_np: np.ndarray | None = None,
    max_steps: int = 7,
    batch_size: int = 256,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute exact greedy-oracle (target, current) -> best_next_primitive transitions on MPS."""
    n = len(tgts_np)
    T_chunks: List[np.ndarray] = []
    C_chunks: List[np.ndarray] = []
    Y_chunks: List[np.ndarray] = []

    ops_add_arr = np.array(ops_add, dtype=np.uint8)
    ops_sub_arr = np.array(ops_sub, dtype=np.uint8)

    for start in range(0, n, batch_size):
        tgt = torch.from_numpy(tgts_np[start : start + batch_size].astype(np.float32)).to(device)
        B = tgt.shape[0]
        cur = (
            torch.zeros_like(tgt)
            if curs_np is None
            else torch.from_numpy(curs_np[start : start + batch_size].astype(np.float32)).to(device)
        )
        alive = torch.ones(B, dtype=torch.bool, device=device)
        steps_n = max_steps if curs_np is None else 1

        for _ in range(steps_n):
            if not alive.any():
                break
            missing = tgt * (1.0 - cur)
            overdrawn = (1.0 - tgt) * cur
            matched = tgt * cur
            empty = (1.0 - tgt) * (1.0 - cur)
            cur_inter = matched.sum(dim=1, keepdim=True)
            cur_union = (tgt + cur - matched).sum(dim=1, keepdim=True)
            cur_iou = cur_inter / cur_union.clamp(min=1.0)

            add_iou = (cur_inter + missing @ M_add.T) / (cur_union + empty @ M_add.T).clamp(min=1.0)
            best_add_iou, best_add_idx = add_iou.max(dim=1)

            sub_iou = (cur_inter - matched @ M_sub.T) / (cur_union - overdrawn @ M_sub.T).clamp(min=1.0)
            best_sub_iou, best_sub_idx = sub_iou.max(dim=1)

            use_sub = (best_sub_iou > best_add_iou) & (cur.sum(dim=1) > 0)
            best_iou = torch.where(use_sub, best_sub_iou, best_add_iou)
            improved = alive & (best_iou > cur_iou.squeeze(1) + 1e-4)
            if not improved.any():
                break

            imp_idx = torch.nonzero(improved, as_tuple=False).squeeze(1).cpu().numpy()
            sub_cpu = use_sub.cpu().numpy()[imp_idx]
            ai_cpu = best_add_idx.cpu().numpy()[imp_idx]
            si_cpu = best_sub_idx.cpu().numpy()[imp_idx]
            cur_cpu = cur.cpu().numpy().astype(np.uint8)[imp_idx]
            tgt_cpu = tgt.cpu().numpy().astype(np.uint8)[imp_idx]

            y_sel = np.where(sub_cpu[:, None], ops_sub_arr[si_cpu], ops_add_arr[ai_cpu])
            T_chunks.append(tgt_cpu)
            C_chunks.append(cur_cpu)
            Y_chunks.append(y_sel)

            add_m = M_add[best_add_idx]
            sub_m = M_sub[best_sub_idx]
            new_cur = torch.where(
                use_sub.unsqueeze(1),
                cur * (1.0 - sub_m),
                torch.clamp(cur + add_m, 0.0, 1.0),
            )
            cur = torch.where(improved.unsqueeze(1), new_cur, cur)
            alive = improved & (best_iou < 0.999)

    return (
        np.concatenate(T_chunks, axis=0),
        np.concatenate(C_chunks, axis=0),
        np.concatenate(Y_chunks, axis=0),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-shapes", type=int, default=60000)
    ap.add_argument("--max-steps", type=int, default=7)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "out" / "corpus_oracle.npz")
    args = ap.parse_args()

    t0 = time.time()
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Building canonical primitive bank on {device}...")
    ops_add, M_add, ops_sub, M_sub = build_primitive_bank(device)
    print(f"Bank ready: N_add={len(ops_add)}, N_sub={len(ops_sub)} ({time.time()-t0:.1f}s)")

    print(f"Generating {args.n_shapes:,} 100% random procedural targets (zero OOD overlap)...")
    tgts = generate_random_targets(args.n_shapes, seed=args.seed)
    print(f"Generated {len(tgts):,} targets in {time.time()-t0:.1f}s. Solving exact greedy oracle...")

    T_tr, C_tr, Y_tr = solve_oracle_batch(tgts, ops_add, M_add, ops_sub, M_sub, device, max_steps=args.max_steps)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out, T=T_tr, C=C_tr, Y=Y_tr)

    # Op distribution summary
    vals, cnts = np.unique(Y_tr[:, 0], return_counts=True)
    dist = ", ".join(f"op{v}:{c}" for v, c in zip(vals.tolist(), cnts.tolist()))
    print(f"Saved {len(Y_tr):,} transitions to {args.out} in {time.time()-t0:.1f}s")
    print(f"Op distribution: {dist}")


if __name__ == "__main__":
    main()
