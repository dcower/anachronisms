"""Formal OOD Composition Split & Diverse Mini-ARC Puzzle Generator.

Formally partitions the 2-op and 3-op Grid-DSL composition space into:
  - TRAIN_2OP vs HELD_OUT_2OP (120 unseen ordered 2-op pairs)
  - TRAIN_3OP vs HELD_OUT_3OP (120 unseen ordered 3-op triples)

Strict zero-leakage guarantee:
  1. ZERO instances of any (a, b) in HELD_OUT_2OP appear as 2-op training programs.
  2. ZERO 3-op training programs contain ANY consecutive bigram (a, b) from HELD_OUT_2OP.
  3. ZERO instances of any (a, b, c) in HELD_OUT_3OP appear in training.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

from ref_arc import (
    F_IN,
    MAX_LEN,
    MAX_OPS,
    OP_HALT,
    OP_NAMES,
    TOK_BOS,
    apply_op,
    extract_features,
    run_vm,
)

# Semantic opcode families (0..26)
GEO_OPS = (0, 1, 2, 3, 4, 5)          # ROT90, ROT180, ROT270, FLIP_H, FLIP_V, TRANSPOSE
PHYS_OPS = (6, 7, 8, 9, 10, 11)       # GRAV_D, GRAV_U, GRAV_L, GRAV_R, SHIFT_R, SHIFT_D
TOPO_OPS = (12, 13, 14, 15, 16, 17)   # MIRROR_L2R, MIRROR_T2B, FILL_BBOX, OUTLINE, HOLLOW_INNER, TILE_2X2
COLOR_OPS = (18, 19, 20, 21, 22, 23, 24, 25, 26)  # SWAP_*, C*_TO_C*, DEL_C*, INVERT_BG

FAMILY_OF: Dict[int, str] = {}
for _op in GEO_OPS:
    FAMILY_OF[_op] = "GEO"
for _op in PHYS_OPS:
    FAMILY_OF[_op] = "PHYS"
for _op in TOPO_OPS:
    FAMILY_OF[_op] = "TOPO"
for _op in COLOR_OPS:
    FAMILY_OF[_op] = "COLOR"

# Opposite gravity axes where second op largely undoes/overrides first
OPPOSITE_GRAV = {(6, 7), (7, 6), (8, 9), (9, 8)}


def is_valid_bigram(a: int, b: int) -> bool:
    """Reject algebraically trivial consecutive op pairs."""
    if a == b:
        return False
    # Any 2 geometric ops collapse to 1 geometric op (or identity)
    if a in GEO_OPS and b in GEO_OPS:
        return False
    if (a, b) in OPPOSITE_GRAV:
        return False
    # INVERT_BG followed by INVERT_BG already caught; INVERT_BG -> DEL_C1 clears whole grid
    if a == 26 and b in (24, 25, 19, 22, 23):
        return False
    # DEL_C1 -> C1_TO_C2 or DEL_C2 -> C2_TO_C3 is a no-op
    if a == 24 and b == 21:
        return False
    if a == 25 and b == 22:
        return False
    return True


def build_composition_splits(
    seed: int = 2026,
    n_held_out_2op: int = 120,
    n_held_out_3op: int = 120,
) -> Dict:
    """Deterministically partition 2-op and 3-op compositions into TRAIN vs HELD_OUT."""
    rng = random.Random(seed)

    all_2op: List[Tuple[int, int]] = [
        (a, b) for a in range(27) for b in range(27) if is_valid_bigram(a, b)
    ]

    # Stratify 2-op holdout across all cross-family buckets so every op family is tested OOD
    buckets: Dict[Tuple[str, str], List[Tuple[int, int]]] = {}
    for a, b in all_2op:
        buckets.setdefault((FAMILY_OF[a], FAMILY_OF[b]), []).append((a, b))

    held_out_2op: List[Tuple[int, int]] = []
    # Curated iconic pairs we DEFINITELY want in HELD_OUT_2OP (never seen in training!)
    iconic_2op = [
        (6, 0),    # GRAV_D -> ROT90
        (14, 16),  # FILL_BBOX -> HOLLOW_INNER
        (12, 18),  # MIRROR_L2R -> SWAP_1_2
        (15, 3),   # OUTLINE -> FLIP_H
        (17, 19),  # TILE_2X2 -> SWAP_2_3
        (9, 15),   # GRAV_R -> OUTLINE
        (13, 6),   # MIRROR_T2B -> GRAV_D
        (5, 14),   # TRANSPOSE -> FILL_BBOX
        (10, 15),  # SHIFT_R -> OUTLINE
        (7, 2),    # GRAV_U -> ROT270
        (11, 12),  # SHIFT_D -> MIRROR_L2R
        (14, 20),  # FILL_BBOX -> SWAP_1_3
    ]
    held_set_2: Set[Tuple[int, int]] = set()
    for p in iconic_2op:
        if is_valid_bigram(*p) and p not in held_set_2:
            held_set_2.add(p)
            held_out_2op.append(p)

    # Fill remaining held-out 2-op evenly across family buckets
    bucket_keys = sorted(buckets.keys())
    for k in bucket_keys:
        rng.shuffle(buckets[k])
    idx_per_bucket = {k: 0 for k in bucket_keys}
    while len(held_out_2op) < n_held_out_2op:
        progressed = False
        for k in bucket_keys:
            if len(held_out_2op) >= n_held_out_2op:
                break
            lst = buckets[k]
            i = idx_per_bucket[k]
            while i < len(lst) and lst[i] in held_set_2:
                i += 1
            if i < len(lst):
                p = lst[i]
                held_set_2.add(p)
                held_out_2op.append(p)
                idx_per_bucket[k] = i + 1
                progressed = True
        if not progressed:
            break

    train_2op = [p for p in all_2op if p not in held_set_2]

    # Build HELD_OUT_3OP: 60 novel-triple (bigrams from train_2op) + 60 novel-bigram triples (contains held_out_2op)
    iconic_3op = [
        (6, 0, 18),    # GRAV_D -> ROT90 -> SWAP_1_2
        (14, 16, 15),  # FILL_BBOX -> HOLLOW_INNER -> OUTLINE
        (12, 6, 21),   # MIRROR_L2R -> GRAV_D -> C1_TO_C2
        (10, 15, 2),   # SHIFT_R -> OUTLINE -> ROT270
        (17, 4, 19),   # TILE_2X2 -> FLIP_V -> SWAP_2_3
        (9, 14, 24),   # GRAV_R -> FILL_BBOX -> DEL_C1
        (13, 15, 20),  # MIRROR_T2B -> OUTLINE -> SWAP_1_3
        (7, 3, 22),    # GRAV_U -> FLIP_H -> C2_TO_C3
    ]
    held_out_3op: List[Tuple[int, int, int]] = []
    held_set_3: Set[Tuple[int, int, int]] = set()
    for t in iconic_3op:
        if is_valid_bigram(t[0], t[1]) and is_valid_bigram(t[1], t[2]) and t not in held_set_3:
            held_set_3.add(t)
            held_out_3op.append(t)

    # Sample diverse 3-op triples (half with at least one held-out bigram, half purely novel triples)
    train_2_set = set(train_2op)
    attempts = 0
    while len(held_out_3op) < n_held_out_3op and attempts < 50000:
        attempts += 1
        want_novel_bigram = len(held_out_3op) < (n_held_out_3op // 2)
        if want_novel_bigram:
            a, b = rng.choice(held_out_2op)
            c = rng.randint(0, 26)
            if not is_valid_bigram(b, c):
                continue
        else:
            a, b = rng.choice(train_2op)
            c = rng.randint(0, 26)
            if (b, c) not in train_2_set:
                continue
        # Prefer diverse families (avoid 3 color ops in a row)
        if FAMILY_OF[a] == FAMILY_OF[b] == FAMILY_OF[c]:
            continue
        t = (a, b, c)
        if t not in held_set_3:
            held_set_3.add(t)
            held_out_3op.append(t)

    # Build a large pool of valid TRAIN_3OP strictly disjoint from HELD_OUT_3OP and HELD_OUT_2OP bigrams!
    train_3op: List[Tuple[int, int, int]] = []
    train_3_set: Set[Tuple[int, int, int]] = set()
    # Index train_2op by first element for fast composition
    next_by_first: Dict[int, List[int]] = {}
    for a, b in train_2op:
        next_by_first.setdefault(a, []).append(b)

    for a, b in train_2op:
        for c in next_by_first.get(b, ()):
            if FAMILY_OF[a] == FAMILY_OF[b] == FAMILY_OF[c]:
                continue
            t = (a, b, c)
            if t in held_set_3:
                continue
            # Double-check zero held-out bigrams!
            if (a, b) in held_set_2 or (b, c) in held_set_2:
                continue
            train_3op.append(t)
            train_3_set.add(t)

    # Formal zero-leakage assertions
    assert len(set(train_2op) & held_set_2) == 0
    for a, b, c in train_3op:
        assert (a, b) not in held_set_2
        assert (b, c) not in held_set_2
        assert (a, b, c) not in held_set_3

    return {
        "train_1op": [(i,) for i in range(27)],
        "train_2op": train_2op,
        "held_out_2op": held_out_2op,
        "train_3op": train_3op,
        "held_out_3op": held_out_3op,
    }


# ---------------------------------------------------------------------------
# Diverse 6x6 Grid Generators (ARC Sprites + Human D-Pad Doodles)
# ---------------------------------------------------------------------------
def sample_input_grid(rng: random.Random, mode: int = -1) -> List[int]:
    """Generate a diverse 6x6 4-color grid suitable for rich ARC transformations."""
    if mode < 0:
        mode = rng.choices([0, 1, 2, 3, 4, 5], weights=[30, 20, 14, 12, 12, 12])[0]

    g = [0] * 36
    if mode == 0:
        # Structured multi-color sprites (rects, L-shapes, crosses) + 1-3 accents
        n_shapes = rng.randint(1, 2)
        for _ in range(n_shapes):
            c = rng.randint(1, 3)
            kind = rng.randint(0, 3)
            if kind == 0:  # rectangle
                w, h = rng.randint(1, 3), rng.randint(1, 3)
                x0, y0 = rng.randint(0, 6 - w), rng.randint(0, 6 - h)
                for y in range(y0, y0 + h):
                    for x in range(x0, x0 + w):
                        g[y * 6 + x] = c
            elif kind == 1:  # L-shape
                x0, y0 = rng.randint(0, 3), rng.randint(0, 3)
                sz = rng.randint(2, 3)
                for k in range(sz):
                    g[(y0 + k) * 6 + x0] = c
                    g[(y0 + sz - 1) * 6 + (x0 + k)] = c
            elif kind == 2:  # plus / T
                cx, cy = rng.randint(1, 4), rng.randint(1, 4)
                for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                    g[(cy + dy) * 6 + (cx + dx)] = c
            else:  # diagonal stroke
                x0, y0 = rng.randint(0, 3), rng.randint(0, 3)
                for k in range(rng.randint(2, 3)):
                    g[(y0 + k) * 6 + (x0 + k)] = c
        for _ in range(rng.randint(1, 3)):
            g[rng.randint(0, 35)] = rng.randint(1, 3)

    elif mode == 1:
        # Scattered multi-color blocks (great for GRAV_*, SHIFT_*, COLOR)
        n_cells = rng.randint(5, 14)
        palette = rng.sample([1, 2, 3], k=rng.randint(2, 3))
        for _ in range(n_cells):
            g[rng.randint(0, 35)] = rng.choice(palette)

    elif mode == 2:
        # Left-half or top-half asymmetric motif (great for MIRROR_L2R / MIRROR_T2B)
        half_lr = rng.random() < 0.5
        palette = rng.sample([1, 2, 3], k=rng.randint(2, 3))
        if half_lr:
            for y in range(6):
                for x in range(3):
                    if rng.random() < 0.42:
                        g[y * 6 + x] = rng.choice(palette)
            # Optionally add 1-2 distractor cells on right
            if rng.random() < 0.35:
                g[rng.randint(0, 5) * 6 + rng.randint(3, 5)] = rng.choice(palette)
        else:
            for y in range(3):
                for x in range(6):
                    if rng.random() < 0.42:
                        g[y * 6 + x] = rng.choice(palette)
            if rng.random() < 0.35:
                g[rng.randint(3, 5) * 6 + rng.randint(0, 5)] = rng.choice(palette)

    elif mode == 3:
        # Top-left 3x3 pattern (great for TILE_2X2)
        palette = rng.sample([1, 2, 3], k=rng.randint(1, 3))
        for y in range(3):
            for x in range(3):
                if rng.random() < 0.55:
                    g[y * 6 + x] = rng.choice(palette)
        if rng.random() < 0.3:
            g[rng.randint(3, 5) * 6 + rng.randint(3, 5)] = rng.choice(palette)

    elif mode == 4:
        # Thick 3x3 or 4x4 filled blob + border accents (great for HOLLOW_INNER / FILL_BBOX / INVERT)
        w = rng.randint(3, 4)
        h = rng.randint(3, 4)
        x0 = rng.randint(0, 6 - w)
        y0 = rng.randint(0, 6 - h)
        c1 = rng.randint(1, 3)
        c2 = rng.choice([c for c in (1, 2, 3) if c != c1])
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                g[y * 6 + x] = c1
        # Optional hole or accent
        if rng.random() < 0.4:
            g[(y0 + 1) * 6 + (x0 + 1)] = 0
        if rng.random() < 0.6:
            g[rng.randint(0, 35)] = c2

    else:
        # Minimal sparse 3-7 cell user-style doodle (D-pad edit robustness!)
        palette = rng.sample([1, 2, 3], k=rng.randint(1, 3))
        for _ in range(rng.randint(3, 7)):
            g[rng.randint(0, 35)] = rng.choice(palette)

    # Guarantee at least 2 non-zero cells
    if sum(1 for v in g if v != 0) < 2:
        g[7] = 1
        g[14] = 2
    return g


def is_non_redundant_on_grid(grid_in: Sequence[int], ops: Sequence[int]) -> bool:
    """Verify every op in `ops` genuinely alters the state AND skipping any op changes the final grid."""
    states = [list(grid_in)]
    cur = list(grid_in)
    for op in ops:
        nxt = apply_op(op, cur)
        if nxt == cur:
            return False
        states.append(nxt)
        cur = nxt

    final = states[-1]
    if final == states[0]:
        return False
    # Reject empty all-zero outputs (boring)
    if all(v == 0 for v in final):
        return False

    # Check skipping any single op produces a different final grid
    k = len(ops)
    if k >= 2:
        for skip in range(k):
            sub_ops = [ops[i] for i in range(k) if i != skip]
            if run_vm(grid_in, sub_ops) == final:
                return False
    return True


def sample_puzzle_for_ops(
    rng: random.Random,
    ops: Sequence[int],
    max_attempts: int = 80,
) -> Tuple[List[int], List[int], List[int], List[int], List[int], List[int]] | None:
    """Sample (ex1_in, ex1_out, ex2_in, ex2_out, test_in, test_out) where `ops` is non-redundant on all 3 grids."""
    # Bias input grid mode when specific ops need rich structure (e.g. HOLLOW_INNER needs thick blobs)
    preferred_modes: List[int] = []
    if 16 in ops:  # HOLLOW_INNER
        preferred_modes.extend([4, 0])
    if 12 in ops or 13 in ops:
        preferred_modes.extend([2, 0])
    if 17 in ops:
        preferred_modes.extend([3, 0])

    grids: List[Tuple[List[int], List[int]]] = []
    for attempt in range(max_attempts):
        if preferred_modes and attempt < 40:
            mode = rng.choice(preferred_modes)
        else:
            mode = -1
        g_in = sample_input_grid(rng, mode=mode)
        if not is_non_redundant_on_grid(g_in, ops):
            continue
        g_out = run_vm(g_in, ops)
        # Ensure distinct grids across ex1, ex2, test
        if any(g_in == prev[0] for prev in grids):
            continue
        grids.append((g_in, g_out))
        if len(grids) == 3:
            return (
                grids[0][0], grids[0][1],
                grids[1][0], grids[1][1],
                grids[2][0], grids[2][1],
            )
    return None


def make_repl_trajectory(
    ex1_in: Sequence[int],
    ex1_out: Sequence[int],
    ex2_in: Sequence[int],
    ex2_out: Sequence[int],
    ops: Sequence[int],
) -> Tuple[List[List[int]], List[List[int]], List[int], List[int], int]:
    """Build exact teacher-forced REPL step features (f1[T,352], f2[T,352], prev_toks[T], targets[T], valid_len).

    Length is k + 1 (ops[0..k-1] followed by HALT=27), padded to MAX_LEN=5.
    Note: At step k, cur1 == ex1_out and cur2 == ex2_out, and target == HALT (27).
    """
    k = len(ops)
    assert 1 <= k <= MAX_OPS
    seq_len = k + 1  # <= 5

    f1_seq: List[List[int]] = []
    f2_seq: List[List[int]] = []
    prev_toks: List[int] = []
    targets: List[int] = []

    cur1 = list(ex1_in)
    cur2 = list(ex2_in)
    prev = TOK_BOS

    for step in range(seq_len):
        f1_seq.append(extract_features(cur1, ex1_out))
        f2_seq.append(extract_features(cur2, ex2_out))
        prev_toks.append(prev)
        if step < k:
            tgt = ops[step]
            targets.append(tgt)
            cur1 = apply_op(tgt, cur1)
            cur2 = apply_op(tgt, cur2)
            prev = tgt
        else:
            targets.append(OP_HALT)

    # Pad to MAX_LEN
    zero_f = [0] * F_IN
    while len(f1_seq) < MAX_LEN:
        f1_seq.append(zero_f)
        f2_seq.append(zero_f)
        prev_toks.append(OP_HALT)
        targets.append(-100)  # CrossEntropy ignore_index

    return f1_seq, f2_seq, prev_toks, targets, seq_len


if __name__ == "__main__":
    splits = build_composition_splits()
    print(
        f"Splits built cleanly:\n"
        f"  train_1op    = {len(splits['train_1op'])}\n"
        f"  train_2op    = {len(splits['train_2op'])}\n"
        f"  held_out_2op = {len(splits['held_out_2op'])}\n"
        f"  train_3op    = {len(splits['train_3op'])}\n"
        f"  held_out_3op = {len(splits['held_out_3op'])}\n"
    )
    # Smoke-test sampling across all held-out 2-op and 3-op compositions
    rng = random.Random(99)
    ok2 = sum(1 for ops in splits["held_out_2op"] if sample_puzzle_for_ops(rng, ops) is not None)
    ok3 = sum(1 for ops in splits["held_out_3op"] if sample_puzzle_for_ops(rng, ops) is not None)
    print(f"Sampled non-redundant puzzles: held_out_2op={ok2}/{len(splits['held_out_2op'])}, held_out_3op={ok3}/{len(splits['held_out_3op'])}")
