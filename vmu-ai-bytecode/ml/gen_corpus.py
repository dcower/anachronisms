"""Generate and VM-filter 16,000+ diverse 8-bit Pocket Bytecode shaders across 4 vibes.

Every candidate program is:
1. Strictly stack-balanced (no underflow, max depth <= 6, final depth == 1, length 9..16 ending in HALT).
2. Executed live on the bit-exact 24x16 -> 48x32 Bayer VM at t = 0, 8, 16.
3. Filtered for rich olive-LCD contrast, spatial structure, smooth live animation,
   and animated piezo Bytebeat pitch variation.

Outputs:
- out/corpus.json (train + val split, deduplicated)
- out/corpus_samples.png (4x4 olive-LCD visual audit across all 4 vibes)
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

from ref_vbc import (
    DEFAULT_MAX_LEN,
    DEFAULT_MIN_LEN,
    OP_ADD,
    OP_AND,
    OP_ANG,
    OP_AVG,
    OP_CX,
    OP_CY,
    OP_DIST,
    OP_DUP,
    OP_HALT,
    OP_K1,
    OP_K15,
    OP_K2,
    OP_K3,
    OP_K4,
    OP_K7,
    OP_MUL,
    OP_OR,
    OP_SHL1,
    OP_SHL2,
    OP_SHR1,
    OP_SHR2,
    OP_SIN,
    OP_SUB,
    OP_SWAP,
    OP_T,
    OP_X,
    OP_XOR,
    OP_Y,
    VIBE_NAMES,
    check_stack_valid,
    disasm,
    grid_to_lcd_fb,
    lcd_fb_to_bits,
    render_olive_lcd,
    vm_eval_grid_fast,
    vm_eval_piezo,
)

# ---------------------------------------------------------------------------
# Compositional RPN Building Blocks
# ---------------------------------------------------------------------------

T_EXPRS_FAST: List[List[int]] = [
    [OP_T],
    [OP_T, OP_SHL1],
    [OP_T, OP_SHL2],
    [OP_T, OP_SHR1],
    [OP_T, OP_K3, OP_MUL],
    [OP_T, OP_K4, OP_MUL],
    [OP_T, OP_K7, OP_MUL],
]

T_EXPRS_SHORT: List[List[int]] = [
    [OP_T],
    [OP_T, OP_SHL1],
    [OP_T, OP_SHL2],
    [OP_T, OP_SHR1],
]

X_SCALES: List[List[int]] = [
    [OP_X, OP_SHL2],
    [OP_X, OP_K7, OP_MUL],
    [OP_X, OP_K15, OP_MUL],
    [OP_X, OP_K4, OP_MUL],
    [OP_X, OP_K3, OP_MUL],
    [OP_X, OP_SHL1],
    [OP_X, OP_SHL2, OP_SHL1],
]

Y_SCALES: List[List[int]] = [
    [OP_Y, OP_SHL2],
    [OP_Y, OP_K15, OP_MUL],
    [OP_Y, OP_K7, OP_MUL],
    [OP_Y, OP_K4, OP_MUL],
    [OP_Y, OP_K3, OP_MUL],
    [OP_Y, OP_SHL1],
    [OP_Y, OP_SHL2, OP_SHL1],
]

CX_SCALES: List[List[int]] = [
    [OP_CX, OP_SHL2],
    [OP_CX, OP_K7, OP_MUL],
    [OP_CX, OP_K15, OP_MUL],
    [OP_CX, OP_K4, OP_MUL],
    [OP_CX, OP_SHL2, OP_SHL1],
]

CY_SCALES: List[List[int]] = [
    [OP_CY, OP_SHL2],
    [OP_CY, OP_K7, OP_MUL],
    [OP_CY, OP_K15, OP_MUL],
    [OP_CY, OP_K4, OP_MUL],
    [OP_CY, OP_SHL2, OP_SHL1],
]

DIST_SCALES: List[List[int]] = [
    [OP_DIST],
    [OP_DIST, OP_SHL1],
    [OP_DIST, OP_SHL2],
    [OP_DIST, OP_SHR1],
    [OP_DIST, OP_K2, OP_MUL],
    [OP_DIST, OP_K3, OP_MUL],
    [OP_DIST, OP_K4, OP_MUL],
]

ANG_SCALES: List[List[int]] = [
    [OP_ANG],
    [OP_ANG, OP_SHL1],
    [OP_ANG, OP_SHL2],
    [OP_ANG, OP_SHR1],
    [OP_ANG, OP_K2, OP_MUL],
    [OP_ANG, OP_K3, OP_MUL],
    [OP_ANG, OP_K4, OP_MUL],
]

RAW_X_MATRIX: List[List[int]] = [
    [OP_X],
    [OP_X, OP_SHL1],
    [OP_X, OP_SHL2],
    [OP_X, OP_K3, OP_MUL],
    [OP_X, OP_K4, OP_MUL],
    [OP_X, OP_K7, OP_MUL],
    [OP_X, OP_K15, OP_MUL],
]

RAW_Y_MATRIX: List[List[int]] = [
    [OP_Y],
    [OP_Y, OP_SHL1],
    [OP_Y, OP_SHL2],
    [OP_Y, OP_K3, OP_MUL],
    [OP_Y, OP_K4, OP_MUL],
    [OP_Y, OP_K7, OP_MUL],
    [OP_Y, OP_K15, OP_MUL],
]

POST_SMOOTH: List[List[int]] = [
    [],
    [OP_SIN],
    [OP_SHL1],
    [OP_SHL1, OP_SIN],
    [OP_K2, OP_MUL, OP_SIN],
    [OP_DUP, OP_ADD, OP_SIN],
]

POST_MATRIX: List[List[int]] = [
    [],
    [OP_SHL1],
    [OP_SHL2],
    [OP_SHL2, OP_SHL1],
    [OP_K3, OP_MUL],
    [OP_K4, OP_MUL],
    [OP_K7, OP_MUL],
    [OP_K15, OP_MUL],
    [OP_SIN],
    [OP_SHL1, OP_SIN],
    [OP_SHL2, OP_SIN],
    [OP_K7, OP_MUL, OP_SIN],
    [OP_K15, OP_MUL, OP_SIN],
    [OP_DUP, OP_SHL1, OP_XOR],
    [OP_DUP, OP_SHR1, OP_XOR],
]


def _pick(rng: random.Random, xs: Sequence) -> object:
    return xs[rng.randrange(len(xs))]


def _add_sub(rng: random.Random) -> int:
    return OP_ADD if rng.random() < 0.5 else OP_SUB


def _sample_plasma(rng: random.Random) -> List[int]:
    """Vibe 0: Organic sine interference, diagonal blobs, kaleidoscope plasma."""
    fam = rng.randrange(7)
    if fam == 0:
        # SIN(c1 +- t1) <AVG|ADD|SUB> SIN(c2 +- t2) [post]
        c1 = _pick(rng, X_SCALES + CX_SCALES + DIST_SCALES[:4])
        c2 = _pick(rng, Y_SCALES + CY_SCALES + X_SCALES[:3])
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        comb = _pick(rng, [OP_AVG, OP_AVG, OP_ADD, OP_SUB])
        post = _pick(rng, [[], [OP_SIN], [OP_SHL1]])
        ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(c2) + list(t2) + [_add_sub(rng), OP_SIN, comb] + list(post)
    elif fam == 1:
        # Diagonal + second wave: SIN((c1 +- c2) +- t1) AVG SIN(c3 +- t2)
        c1 = _pick(rng, X_SCALES[:5])
        c2 = _pick(rng, Y_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        c3 = _pick(rng, [OP_DIST, OP_X, OP_Y, OP_CX, OP_CY])
        t2 = _pick(rng, T_EXPRS_SHORT[:3])
        comb = _pick(rng, [OP_AVG, OP_ADD, OP_SUB, OP_XOR])
        ops = list(c1) + list(c2) + [_add_sub(rng)] + list(t1) + [_add_sub(rng), OP_SIN, c3] + list(t2) + [_add_sub(rng), OP_SIN, comb]
    elif fam == 2:
        # Domain-warped / phase-modulated plasma: SIN(c1 +- t1) [SHR1|id] +- c2 +- t2 -> SIN
        c1 = _pick(rng, X_SCALES + Y_SCALES + DIST_SCALES[:4])
        c2 = _pick(rng, Y_SCALES + X_SCALES + CX_SCALES + CY_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        t2 = _pick(rng, T_EXPRS_SHORT)
        sh = _pick(rng, [[], [OP_SHR1], [OP_SHR2]])
        ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(sh) + list(c2) + [_add_sub(rng)] + list(t2) + [_add_sub(rng), OP_SIN]
    elif fam == 3:
        # Symmetric kaleidoscope plasma: SIN(CX*a +- t1) <AVG|ADD|XOR> SIN(CY*b +- t2)
        c1 = _pick(rng, CX_SCALES)
        c2 = _pick(rng, CY_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        t2 = _pick(rng, T_EXPRS_SHORT)
        comb = _pick(rng, [OP_AVG, OP_AVG, OP_ADD, OP_SUB, OP_XOR])
        post = _pick(rng, [[], [OP_SIN], [OP_SHL1]])
        ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(c2) + list(t2) + [_add_sub(rng), OP_SIN, comb] + list(post)
    elif fam == 4:
        # Self-modulated harmonic plasma with DUP / SWAP
        c1 = _pick(rng, X_SCALES + DIST_SCALES[:4])
        c2 = _pick(rng, Y_SCALES + CX_SCALES[:3])
        t1 = _pick(rng, T_EXPRS_SHORT)
        mod = _pick(rng, [OP_SHL1, OP_SHR1, OP_SIN])
        comb = _pick(rng, [OP_AVG, OP_ADD, OP_SUB])
        if rng.random() < 0.5:
            ops = list(c1) + list(c2) + [_add_sub(rng)] + list(t1) + [_add_sub(rng), OP_SIN, OP_DUP, mod, comb, OP_SIN]
        else:
            ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(c2) + [OP_SWAP, _add_sub(rng), OP_SIN, OP_DUP, mod, comb]
    elif fam == 5:
        # Radial + linear interference: SIN(DIST +- t1) AVG SIN(X*a +- Y*b)
        d = _pick(rng, DIST_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        c1 = _pick(rng, X_SCALES[:5])
        c2 = _pick(rng, Y_SCALES[:5])
        comb = _pick(rng, [OP_AVG, OP_AVG, OP_ADD, OP_SUB])
        ops = list(d) + list(t1) + [_add_sub(rng), OP_SIN] + list(c1) + list(c2) + [_add_sub(rng), OP_SIN, comb]
    else:
        # Bilinear / product plasma: (X*a +- t1) SIN * (Y*b +- t2) SIN or AVG
        c1 = _pick(rng, X_SCALES[:5] + CX_SCALES[:3])
        c2 = _pick(rng, Y_SCALES[:5] + CY_SCALES[:3])
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(c2) + list(t2) + [_add_sub(rng), OP_SIN, OP_AVG, OP_DUP, OP_ADD, OP_SIN]

    return ops + [OP_HALT]


def _sample_radar(rng: random.Random) -> List[int]:
    """Vibe 1: Concentric DIST rings, rotating ANG sweeps, polar spirals, diamond sonar."""
    fam = rng.randrange(6)
    if fam == 0:
        # Polar spiral: SIN(DIST*a +- ANG*b +- t) [post]
        d = _pick(rng, DIST_SCALES)
        a = _pick(rng, ANG_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        post = _pick(rng, POST_SMOOTH[:4])
        ops = list(d) + list(a) + [_add_sub(rng)] + list(t1) + [_add_sub(rng), OP_SIN] + list(post)
    elif fam == 1:
        # Concentric rings + rotating radar beam: SIN(DIST*a - t1) <AVG|XOR|ADD|SUB> SIN(ANG*b + t2)
        d = _pick(rng, DIST_SCALES[:5])
        a = _pick(rng, ANG_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        comb = _pick(rng, [OP_AVG, OP_AVG, OP_XOR, OP_ADD, OP_SUB])
        ops = list(d) + list(t1) + [_add_sub(rng), OP_SIN] + list(a) + list(t2) + [_add_sub(rng), OP_SIN, comb]
    elif fam == 2:
        # Wobbling polar flower / tunnel: SIN(ANG*b +- t1) [SHR1|SHR2] +- DIST*a +- t2 -> SIN
        a = _pick(rng, ANG_SCALES)
        d = _pick(rng, DIST_SCALES)
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        sh = _pick(rng, [[OP_SHR1], [OP_SHR2], []])
        ops = list(a) + list(t1) + [_add_sub(rng), OP_SIN] + list(sh) + list(d) + [_add_sub(rng)] + list(t2) + [_add_sub(rng), OP_SIN]
    elif fam == 3:
        # Expanding sonar pulse with harmonic: SIN(DIST*a +- t1) DUP [SHL1|SHR1] <AVG|ADD|XOR> [ANG]
        d = _pick(rng, DIST_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        mod = _pick(rng, [OP_SHL1, OP_SHR1, OP_SIN])
        comb = _pick(rng, [OP_AVG, OP_ADD, OP_SUB, OP_XOR])
        if rng.random() < 0.5:
            ops = list(d) + list(t1) + [_add_sub(rng), OP_SIN, OP_DUP, mod, comb, OP_ANG, OP_AVG]
        else:
            ops = list(d) + list(t1) + [_add_sub(rng), OP_SIN, OP_ANG, OP_T, _add_sub(rng), OP_SIN, comb]
    elif fam == 4:
        # Diamond / Manhattan sonar rings: SIN((CX*a + CY*b) +- t1) [AVG SIN(ANG +- t2)]
        cx = _pick(rng, CX_SCALES)
        cy = _pick(rng, CY_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        if rng.random() < 0.55:
            ops = list(cx) + list(cy) + [_add_sub(rng)] + list(t1) + [_add_sub(rng), OP_SIN, OP_DIST, OP_T, _add_sub(rng), OP_SIN, OP_AVG]
        else:
            post = _pick(rng, [[], [OP_DUP, OP_SHL1, OP_AVG], [OP_ANG, OP_ADD, OP_SIN]])
            ops = list(cx) + list(cy) + [OP_ADD] + list(t1) + [_add_sub(rng), OP_SIN] + list(post)
    else:
        # Rotating radar sweep + distance falloff
        a = _pick(rng, ANG_SCALES)
        d = _pick(rng, DIST_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_FAST)
        comb = _pick(rng, [OP_ADD, OP_SUB, OP_AVG, OP_XOR])
        ops = list(a) + list(t1) + [_add_sub(rng), OP_SIN] + list(d) + [OP_T, _add_sub(rng), comb, OP_SIN]

    return ops + [OP_HALT]


def _sample_waves(rng: random.Random) -> List[int]:
    """Vibe 2: Undulating horizontal ocean waves, vertical aurora curtains, V-wakes."""
    fam = rng.randrange(6)
    if fam == 0:
        # Horizontal undulating wave: SIN(Y*a +- SIN(X*b +- t1) >> k [+- t2])
        x = _pick(rng, X_SCALES)
        y = _pick(rng, Y_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        sh = _pick(rng, [[OP_SHR1], [OP_SHR2], []])
        tail = _pick(rng, [[], [OP_T, _add_sub(rng)], [OP_T, OP_SHR1, _add_sub(rng)]])
        ops = list(x) + list(t1) + [_add_sub(rng), OP_SIN] + list(sh) + list(y) + [_add_sub(rng)] + list(tail) + [OP_SIN]
    elif fam == 1:
        # Vertical aurora curtains: SIN(X*a +- SIN(Y*b +- t1) >> k [+- t2])
        y = _pick(rng, Y_SCALES)
        x = _pick(rng, X_SCALES)
        t1 = _pick(rng, T_EXPRS_FAST)
        sh = _pick(rng, [[OP_SHR1], [OP_SHR2], []])
        tail = _pick(rng, [[], [OP_T, _add_sub(rng)], [OP_T, OP_SHR1, _add_sub(rng)]])
        ops = list(y) + list(t1) + [_add_sub(rng), OP_SIN] + list(sh) + list(x) + [_add_sub(rng)] + list(tail) + [OP_SIN]
    elif fam == 2:
        # Dual-frequency ocean swell interference: SIN(X*a + t1) AVG SIN(X*b - t2 + Y*c)
        x1 = _pick(rng, X_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        y1 = _pick(rng, Y_SCALES[:5])
        t2 = _pick(rng, T_EXPRS_SHORT)
        comb = _pick(rng, [OP_AVG, OP_AVG, OP_ADD, OP_SUB])
        ops = list(x1) + list(t1) + [_add_sub(rng), OP_SIN] + list(y1) + [OP_X, OP_SHL1, _add_sub(rng)] + list(t2) + [_add_sub(rng), OP_SIN, comb]
    elif fam == 3:
        # Symmetric V-wake waves (CX + Y) or mirror curtains (CY + X)
        t1 = _pick(rng, T_EXPRS_FAST)
        sh = _pick(rng, [[OP_SHR1], [OP_SHR2], []])
        if rng.random() < 0.5:
            c1 = _pick(rng, CX_SCALES)
            c2 = _pick(rng, Y_SCALES)
        else:
            c1 = _pick(rng, CY_SCALES)
            c2 = _pick(rng, X_SCALES)
        ops = list(c1) + list(t1) + [_add_sub(rng), OP_SIN] + list(sh) + list(c2) + [_add_sub(rng), OP_SIN]
    elif fam == 4:
        # Surfing diagonal wave ribbons with SWAP / harmonic
        x = _pick(rng, X_SCALES[:5])
        y = _pick(rng, Y_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        sh = _pick(rng, [OP_SHR1, OP_SHR2])
        ops = list(x) + list(y) + [_add_sub(rng)] + list(t1) + [_add_sub(rng), OP_SIN, sh, OP_Y, OP_SHL2, OP_ADD, OP_SIN]
    else:
        # Standing wave beats: SIN(X*a + t1) AVG SIN(X*a - t1) modulated by Y
        x = _pick(rng, X_SCALES[:5])
        y = _pick(rng, Y_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        ops = list(x) + list(t1) + [OP_ADD, OP_SIN] + list(y) + list(t1) + [OP_SUB, OP_SIN, OP_AVG, OP_DUP, OP_SHR1, OP_ADD]

    return ops + [OP_HALT]


def _sample_matrix(rng: random.Random) -> List[int]:
    """Vibe 3: Bitwise XOR/AND munching squares, digital rain, cyber lattices."""
    fam = rng.randrange(7)
    if fam == 0:
        # Classic animated munching squares: ((X*a +- t1) <XOR|AND> (Y*b +- t2)) [post]
        x = _pick(rng, RAW_X_MATRIX)
        y = _pick(rng, RAW_Y_MATRIX)
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        bitop = _pick(rng, [OP_XOR, OP_XOR, OP_AND, OP_OR])
        post = _pick(rng, POST_MATRIX)
        ops = list(x) + list(t1) + [_add_sub(rng)] + list(y) + list(t2) + [_add_sub(rng), bitop] + list(post)
    elif fam == 1:
        # Pulsing XOR / AND fractal: ((X*a <XOR|AND> Y*b) +- t1) [post]
        x = _pick(rng, RAW_X_MATRIX)
        y = _pick(rng, RAW_Y_MATRIX)
        t1 = _pick(rng, T_EXPRS_FAST)
        bitop = _pick(rng, [OP_XOR, OP_XOR, OP_AND])
        post = _pick(rng, POST_MATRIX)
        ops = list(x) + list(y) + [bitop] + list(t1) + [_add_sub(rng)] + list(post)
    elif fam == 2:
        # Symmetric cyber circuit: ((CX*a +- t1) XOR (CY*b +- t2)) [post]
        cx = _pick(rng, [[OP_CX], [OP_CX, OP_SHL1], [OP_CX, OP_SHL2], [OP_CX, OP_K3, OP_MUL], [OP_CX, OP_K7, OP_MUL]])
        cy = _pick(rng, [[OP_CY], [OP_CY, OP_SHL1], [OP_CY, OP_SHL2], [OP_CY, OP_K3, OP_MUL], [OP_CY, OP_K7, OP_MUL]])
        t1 = _pick(rng, T_EXPRS_SHORT)
        t2 = _pick(rng, T_EXPRS_SHORT)
        bitop = _pick(rng, [OP_XOR, OP_XOR, OP_AND, OP_OR])
        post = _pick(rng, POST_MATRIX[:10])
        ops = list(cx) + list(t1) + [_add_sub(rng)] + list(cy) + list(t2) + [_add_sub(rng), bitop] + list(post)
    elif fam == 3:
        # Digital rain columns: (X*a SIN + Y*b - t1) <XOR|AND> (X*c + t2)
        x1 = _pick(rng, X_SCALES[:5])
        y1 = _pick(rng, RAW_Y_MATRIX[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        bitop = _pick(rng, [OP_XOR, OP_AND])
        ops = list(x1) + [OP_SIN] + list(y1) + [OP_ADD] + list(t1) + [OP_SUB, OP_X, OP_SHL2, bitop, OP_SHL1]
    elif fam == 4:
        # Hyperbolic cyber grid: (X*a MUL Y*b) <XOR|ADD|SUB> t1 [post]
        x = _pick(rng, RAW_X_MATRIX[:5])
        y = _pick(rng, RAW_Y_MATRIX[:5])
        t1 = _pick(rng, T_EXPRS_FAST)
        op2 = _pick(rng, [OP_XOR, OP_ADD, OP_SUB])
        post = _pick(rng, POST_MATRIX[:11])
        ops = list(x) + list(y) + [OP_MUL] + list(t1) + [op2] + list(post)
    elif fam == 5:
        # Polar cyber matrix: ((DIST +- t1) <XOR|AND> (ANG +- t2)) [post]
        d = _pick(rng, DIST_SCALES[:5])
        a = _pick(rng, ANG_SCALES[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        bitop = _pick(rng, [OP_XOR, OP_XOR, OP_AND])
        post = _pick(rng, [[], [OP_SHL1], [OP_SHL2], [OP_SIN]])
        ops = list(d) + list(t1) + [_add_sub(rng)] + list(a) + [bitop] + list(post)
    else:
        # Cascaded bitwise glitch lattice with DUP
        x = _pick(rng, RAW_X_MATRIX[:5])
        y = _pick(rng, RAW_Y_MATRIX[:5])
        t1 = _pick(rng, T_EXPRS_SHORT)
        bitop1 = _pick(rng, [OP_XOR, OP_AND])
        bitop2 = _pick(rng, [OP_XOR, OP_OR, OP_AND])
        sh = _pick(rng, [OP_SHL1, OP_SHL2, OP_SHR1])
        ops = list(x) + list(t1) + [_add_sub(rng)] + list(y) + [bitop1, OP_DUP, sh, bitop2, OP_SHL1]

    return ops + [OP_HALT]


VIBE_GENERATORS = [_sample_plasma, _sample_radar, _sample_waves, _sample_matrix]


# ---------------------------------------------------------------------------
# VM Quality Filter (Executes Every Program at t = 0, 8, 16!)
# ---------------------------------------------------------------------------

def evaluate_program_quality(prog: Sequence[int], vibe_id: int) -> Tuple[bool, dict]:
    """Execute on 8-bit VM and verify stack validity, contrast, structure, animation, and piezo."""
    ok, reason = check_stack_valid(prog)
    if not ok:
        return False, {"reason": reason}
    if not (DEFAULT_MIN_LEN + 1 <= len(prog) <= DEFAULT_MAX_LEN):
        return False, {"reason": f"len={len(prog)}"}

    # Must reference time T so it can animate
    if OP_T not in prog:
        return False, {"reason": "no_time"}

    g0 = vm_eval_grid_fast(prog, 0)
    g8 = vm_eval_grid_fast(prog, 8)
    g16 = vm_eval_grid_fast(prog, 16)

    # Dynamic range check on raw 8-bit shade values
    dr0 = int(np.percentile(g0, 95) - np.percentile(g0, 5))
    dr8 = int(np.percentile(g8, 95) - np.percentile(g8, 5))
    if dr0 < 100 or dr8 < 100:
        return False, {"reason": "low_range"}

    # Render to actual 48x32 1-bit olive LCD via BAYER2X2_LUT
    b0 = lcd_fb_to_bits(grid_to_lcd_fb(g0))
    b8 = lcd_fb_to_bits(grid_to_lcd_fb(g8))
    b16 = lcd_fb_to_bits(grid_to_lcd_fb(g16))

    ink0 = float(b0.mean())
    ink8 = float(b8.mean())
    ink16 = float(b16.mean())
    if not (0.20 <= ink0 <= 0.80 and 0.20 <= ink8 <= 0.80 and 0.20 <= ink16 <= 0.80):
        return False, {"reason": "ink_bounds"}

    # Visible animation across t=0->8, 8->16, and 0->16
    flip08 = float(np.mean(b0 != b8))
    flip816 = float(np.mean(b8 != b16))
    flip016 = float(np.mean(b0 != b16))
    if flip08 < 0.08 or flip816 < 0.08 or flip016 < 0.08:
        return False, {"reason": "static"}

    # Spatial gradient structure on 24x16 grid (rejects uniform stripes or pure chaotic static)
    dx0 = float(np.mean(np.abs(np.diff(g0.astype(np.int16), axis=1))))
    dy0 = float(np.mean(np.abs(np.diff(g0.astype(np.int16), axis=0))))
    sdiff = dx0 + dy0
    max_sdiff = 170.0 if vibe_id == 3 else 135.0
    if sdiff < 18.0 or sdiff > max_sdiff:
        return False, {"reason": "spatial_struct"}
    # Require 2D visual variation (both horizontal and vertical structure)
    if dx0 < 4.0 or dy0 < 4.0:
        return False, {"reason": "1d_only"}

    # Piezo Bytebeat liveliness: at least 3 distinct Timer-1 pitches across 8 beats
    pitches = {vm_eval_piezo(prog, t)[1] for t in (0, 4, 8, 12, 16, 20, 24, 28)}
    if len(pitches) < 3:
        return False, {"reason": "flat_piezo"}

    return True, {
        "ink": round(ink0, 3),
        "dr": dr0,
        "flip08": round(flip08, 3),
        "sdiff": round(sdiff, 1),
        "piezo_pitches": len(pitches),
    }


def render_contact_sheet(samples_by_vibe: Dict[int, List[List[int]]], out_path: Path) -> None:
    """Render 4 rows (vibes) x 4 cols (programs) at t=0 and t=8 side-by-side on olive LCD."""
    scale = 4
    cell_w = 48 * scale  # 192
    cell_h = 32 * scale  # 128
    pad = 14
    header_h = 26
    label_w = 92
    cols = 4
    rows = 4
    W = label_w + cols * (cell_w + pad) + pad
    H = 38 + rows * (cell_h + header_h + pad) + pad
    canvas = Image.new("RGB", (W, H), (24, 28, 24))
    draw = ImageDraw.Draw(canvas)
    draw.text((16, 10), "VMU 512B Pocket Bytecode Corpus Samples (48x32 Olive LCD, Sub-Pixel 4x4 Bayer)", fill=(210, 230, 190))

    for v in range(4):
        y0 = 38 + v * (cell_h + header_h + pad)
        draw.text((14, y0 + header_h + cell_h // 2 - 6), VIBE_NAMES[v], fill=(195, 225, 165))
        for c in range(cols):
            prog = samples_by_vibe[v][c]
            fb = grid_to_lcd_fb(vm_eval_grid_fast(prog, 0))
            img = render_olive_lcd(fb, scale=scale, pixel_grid=True)
            x0 = label_w + c * (cell_w + pad)
            # Shortened asm caption
            asm_short = disasm(prog[:-1])
            if len(asm_short) > 28:
                asm_short = asm_short[:27] + ".."
            draw.text((x0, y0 + 6), asm_short, fill=(170, 190, 160))
            canvas.paste(img, (x0, y0 + header_h))
            draw.rectangle([x0 - 1, y0 + header_h - 1, x0 + cell_w, y0 + header_h + cell_h], outline=(60, 80, 55))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-vibe", type=int, default=4000, help="Filtered unique programs per vibe")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    all_items: List[dict] = []
    samples_by_vibe: Dict[int, List[List[int]]] = {v: [] for v in range(4)}

    for vibe_id in range(4):
        gen_fn = VIBE_GENERATORS[vibe_id]
        seen: Set[Tuple[int, ...]] = set()
        # Also deduplicate by visual signature at t=0,8 so corpus has true visual diversity!
        seen_vis: Set[bytes] = set()
        accepted: List[List[int]] = []
        attempts = 0
        max_attempts = args.per_vibe * 50

        while len(accepted) < args.per_vibe and attempts < max_attempts:
            attempts += 1
            prog = gen_fn(rng)
            key = tuple(prog)
            if key in seen:
                continue
            ok, _stats = evaluate_program_quality(prog, vibe_id)
            if not ok:
                continue
            # Light visual deduplication: allow same visual only rarely -> crisp diversity
            vis_sig = grid_to_lcd_fb(vm_eval_grid_fast(prog, 0))[:48] + grid_to_lcd_fb(vm_eval_grid_fast(prog, 8))[:48]
            if vis_sig in seen_vis:
                continue
            seen.add(key)
            seen_vis.add(vis_sig)
            accepted.append(prog)

        print(f"Vibe {vibe_id} ({VIBE_NAMES[vibe_id]:6s}): {len(accepted):5d} unique visually-distinct programs from {attempts:6d} attempts ({100.0*len(accepted)/max(1,attempts):.1f}% pass)")
        samples_by_vibe[vibe_id] = accepted[:8]
        for prog in accepted:
            all_items.append({"vibe": vibe_id, "prog": prog})

    rng.shuffle(all_items)
    n_val = max(400, len(all_items) // 10)
    val_items = all_items[:n_val]
    train_items = all_items[n_val:]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    corpus_path = args.out_dir / "corpus.json"
    corpus_path.write_text(json.dumps({
        "total": len(all_items),
        "n_train": len(train_items),
        "n_val": len(val_items),
        "train": train_items,
        "val": val_items,
    }))
    print(f"Saved {corpus_path}: total={len(all_items)}, train={len(train_items)}, val={len(val_items)}")

    sheet_path = args.out_dir / "corpus_samples.png"
    render_contact_sheet(samples_by_vibe, sheet_path)
    print(f"Saved visual audit sheet: {sheet_path}")


if __name__ == "__main__":
    main()
