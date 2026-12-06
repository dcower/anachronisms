"""Compositional Demoscene Stack-VM Shader Corpus Generator & Execution Filter.

Generates 18,000+ diverse, non-degenerate, stack-balanced, visually stunning RPN
bytecode shaders across all 6 vibes (PLASMA, TUNNEL, SPIRAL, WAVES, RIPPLE, CHECKER).

EVERY candidate program is executed on the bit-exact FastVM at t=0, 16, 32 and must pass:
  1. Strict stack validity (8..24 ops, zero underflow/overflow, final_sp == 1, ends with HALT).
  2. Visual richness (distinct color count & color variance).
  3. Aesthetic smoothness / non-staticness (rejects blank/flat AND noisy TV static).
  4. True animated motion (high changed-pixel ratio, strong mean delta, non-uniform motion).
  5. Exact bytecode & visual t=0 deduplication.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from ref_demo import (
    FastVM,
    MAX_LEN,
    MIN_LEN,
    N_VIBES,
    OP_BY_NAME,
    VIBE_NAMES,
    build_palettes,
    check_stack_validity,
    disassemble,
    fb_to_rgb_image,
)

# Opcode constants
X, Y, T, CX, CY, RAD, ANG, RINV = 0, 1, 2, 3, 4, 5, 6, 7
K1, K2, K3, K4, K8, K16 = 8, 9, 10, 11, 12, 13
SIN, COS, ABS, NEG, SHR1, SHR2, SHL1 = 14, 15, 16, 17, 18, 19, 20
ADD, SUB, MUL, XOR, AND, OR, MIX = 21, 22, 23, 24, 25, 26, 27
DUP, SWAP, HALT, NOP = 28, 29, 30, 31


# =============================================================================
# Compositional RPN Building Blocks (Every helper produces net stack delta +1)
# =============================================================================

def scale_expr(rng: random.Random, expr: List[int], modes: Sequence[str]) -> List[int]:
    m = rng.choice(modes)
    if m == "1":
        return list(expr)
    if m == "shl1":
        return expr + [SHL1]
    if m == "k2":
        return expr + [K2, MUL]
    if m == "k3":
        return expr + [K3, MUL]
    if m == "k4":
        return expr + [K4, MUL]
    if m == "k8":
        return expr + [K8, MUL]
    if m == "shr1":
        return expr + [SHR1]
    if m == "shr2":
        return expr + [SHR2]
    if m == "neg":
        return expr + [NEG]
    return list(expr)


def time_expr(rng: random.Random, modes: Sequence[str] = ("1", "shl1", "k2", "k3", "shr1")) -> List[int]:
    return scale_expr(rng, [T], modes)


def trig_op(rng: random.Random) -> int:
    return rng.choice([SIN, COS])


def add_sub(rng: random.Random) -> int:
    return rng.choice([ADD, SUB])


def maybe_post(rng: random.Random, expr: List[int], ops: Sequence[int], prob: float = 0.35) -> List[int]:
    if rng.random() < prob:
        return expr + [rng.choice(ops)]
    return expr


def phase_var(
    rng: random.Random,
    var: int,
    var_scales: Sequence[str],
    t_scales: Sequence[str] = ("1", "shl1", "k2", "k3", "shr1"),
    with_t_prob: float = 0.85,
) -> List[int]:
    e = scale_expr(rng, [var], var_scales)
    if rng.random() < with_t_prob:
        te = time_expr(rng, t_scales)
        op = add_sub(rng)
        if rng.random() < 0.15 and op == ADD:
            return te + e + [ADD]
        return e + te + [op]
    return e


def osc(
    rng: random.Random,
    arg: List[int],
    post_ops: Sequence[int] = (SHR1, SHR2, ABS),
    post_prob: float = 0.25,
) -> List[int]:
    e = arg + [trig_op(rng)]
    return maybe_post(rng, e, post_ops, post_prob)


# =============================================================================
# 6 Rich Vibe-Specific Compositional Shader Generators
# =============================================================================

def gen_plasma(rng: random.Random) -> List[int]:
    fam = rng.randrange(11)
    if fam == 0:
        # Compact 2-oscillator + radial plasma (12-18B)
        v1 = rng.choice([X, CX])
        v2 = rng.choice([Y, CY])
        e1 = osc(rng, phase_var(rng, v1, ("shl1", "k3", "k4"), ("1", "shl1")))
        e2 = osc(rng, phase_var(rng, v2, ("shl1", "k3", "k4"), ("1", "shl1")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), RAD, rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 1:
        # Compact warped plasma: sin(x*k + sin(y*m + t)) + cos(rad - t) (14-19B)
        w = osc(rng, phase_var(rng, Y, ("shl1", "k3", "k4"), ("1", "shl1")), (SHR1,), 0.4)
        e1 = scale_expr(rng, [X], ("shl1", "k3", "k4")) + w + [add_sub(rng), trig_op(rng)]
        e2 = osc(rng, phase_var(rng, rng.choice([RAD, Y]), ("1", "shl1", "k2"), ("1", "shl1")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 2:
        # Classic 3-oscillator plasma: sin(ax +- t) + cos(by +- t) + sin(r*c +- t)
        v1 = rng.choice([X, CX])
        v2 = rng.choice([Y, CY])
        e1 = osc(rng, phase_var(rng, v1, ("shl1", "k3", "k4"), ("1", "shl1")))
        e2 = osc(rng, phase_var(rng, v2, ("shl1", "k3", "k4"), ("1", "shl1")))
        e3 = osc(rng, phase_var(rng, rng.choice([RAD, ANG]), ("1", "shl1", "k2"), ("1", "shl1")))
        op1 = rng.choice([ADD, SUB, MIX])
        op2 = rng.choice([ADD, SUB, MIX])
        return e1 + e2 + [op1] + e3 + [op2, HALT]

    if fam == 3:
        # 2-oscillator + diagonal (X +/- Y) plasma
        e1 = osc(rng, phase_var(rng, rng.choice([X, CX]), ("shl1", "k3", "k4"), ("1", "shl1")))
        e2 = osc(rng, phase_var(rng, rng.choice([Y, CY]), ("shl1", "k3", "k4"), ("1", "shl1")))
        diag = [rng.choice([X, CX]), rng.choice([Y, CY]), add_sub(rng), SHL1]
        e3 = osc(rng, diag + [T, add_sub(rng)])
        return e1 + e2 + [rng.choice([ADD, MIX])] + e3 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 4:
        # Domain-warped plasma: sin(x*k + sin(y*m + t) + t) + cos(y*n - t)
        w1 = osc(rng, phase_var(rng, Y, ("shl1", "k3", "k4"), ("1", "shl1")), (SHR1, SHR2), 0.55)
        e1 = scale_expr(rng, [X], ("shl1", "k3", "k4")) + w1 + [add_sub(rng)]
        if rng.random() < 0.5:
            e1 = e1 + [T, add_sub(rng)]
        e1 = e1 + [trig_op(rng)]
        e2 = osc(rng, phase_var(rng, rng.choice([Y, RAD, CY]), ("shl1", "k3"), ("1", "shl1")))
        out = e1 + e2 + [rng.choice([ADD, SUB, MIX])]
        if rng.random() < 0.35:
            out = out + [trig_op(rng)]
        return out + [HALT]

    if fam == 5:
        # Nested plasma interference: sin(sin(x*k+t) + cos(y*m-t) + rad)
        e1 = osc(rng, phase_var(rng, rng.choice([X, CX]), ("shl1", "k3", "k4"), ("1", "shl1")))
        e2 = osc(rng, phase_var(rng, rng.choice([Y, CY]), ("shl1", "k3", "k4"), ("1", "shl1")))
        e3 = scale_expr(rng, [rng.choice([RAD, X, Y])], ("1", "shl1", "shr1"))
        core = e1 + e2 + [add_sub(rng)] + e3 + [add_sub(rng)]
        return core + [trig_op(rng), HALT]

    if fam == 6:
        # Product-modulated plasma (CX*CY >> 2 + waves)
        base = [CX, CY, MUL, SHR2, T, add_sub(rng), trig_op(rng)]
        w1 = osc(rng, phase_var(rng, X, ("shl1", "k3"), ("1", "shl1")))
        w2 = osc(rng, phase_var(rng, Y, ("shl1", "k3"), ("1", "shl1")))
        return base + w1 + [rng.choice([ADD, MIX])] + w2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 7:
        # Harmonic self-warped plasma using DUP: v = sin(x*k+t)+cos(y*m-t); v + sin(v*2 + rad)
        e1 = osc(rng, phase_var(rng, rng.choice([X, CX]), ("shl1", "k3", "k4"), ("1", "shl1")))
        e2 = osc(rng, phase_var(rng, rng.choice([Y, CY]), ("shl1", "k3", "k4"), ("1", "shl1")))
        core = e1 + e2 + [add_sub(rng)]
        return core + [DUP, rng.choice([SHL1, SHR1, SIN, COS]), RAD, add_sub(rng), trig_op(rng), rng.choice([ADD, MIX]), HALT]

    if fam == 8:
        # Diamond / Manhattan plasma
        d = [CX, ABS, CY, ABS, add_sub(rng), SHL1, T, add_sub(rng), trig_op(rng)]
        e2 = osc(rng, phase_var(rng, rng.choice([X, Y, RAD]), ("shl1", "k3"), ("1", "shl1")))
        return d + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 9:
        # Compact diagonal waves (12-16B)
        a1 = [X, SHL1, Y, ADD, T, add_sub(rng), trig_op(rng)]
        a2 = [X, Y, SHL1, SUB, T, add_sub(rng), trig_op(rng)]
        return a1 + a2 + [rng.choice([ADD, MIX]), RAD, rng.choice([ADD, MIX]), HALT]

    # fam == 10: Compact trig-of-sum plasma (11-15B)
    e1 = osc(rng, phase_var(rng, X, ("shl1", "k3", "k4"), ("1", "shl1")))
    e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2"), ("1", "shl1")))
    return e1 + e2 + [rng.choice([ADD, SUB, MIX]), Y, SHL1, add_sub(rng), trig_op(rng), HALT]


def gen_tunnel(rng: random.Random) -> List[int]:
    fam = rng.randrange(8)
    if fam == 0:
        # Classic 3D XOR texture flying tunnel: (rinv*k1 +- t*s1) ^ (ang*k2 +- t*s2) + rinv>>1
        r = phase_var(rng, RINV, ("1", "shl1", "k2", "k3"), ("1", "shl1", "k2", "k3"))
        a = phase_var(rng, ANG, ("1", "shl1", "k2", "k3", "k4"), ("1", "shl1", "shr1"), with_t_prob=0.8)
        out = r + a + [XOR]
        if rng.random() < 0.7:
            out = out + scale_expr(rng, [RINV], ("shr1", "shr2", "1")) + [rng.choice([ADD, MIX])]
        elif rng.random() < 0.5:
            out = out + [trig_op(rng)]
        return out + [HALT]

    if fam == 1:
        # Sinusoidal wormhole tunnel: sin(rinv*k1 +- t*s1) + cos(ang*k2 +- t*s2) + rinv>>1
        r = osc(rng, phase_var(rng, RINV, ("1", "shl1", "k2", "k3"), ("1", "shl1", "k2", "k3")))
        a = osc(rng, phase_var(rng, ANG, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "k2", "shr1")))
        out = r + a + [rng.choice([ADD, SUB, MIX])]
        if rng.random() < 0.75:
            out = out + scale_expr(rng, [RINV], ("1", "shr1", "shr2")) + [rng.choice([ADD, SUB, MIX])]
        return out + [HALT]

    if fam == 2:
        # Twisted hyperdrive tunnel: sin(rinv*k + ang*m +- t*s) + cos(rinv*p +- t*q)
        r1 = scale_expr(rng, [RINV], ("1", "shl1", "k2", "k3"))
        a1 = scale_expr(rng, [ANG], ("1", "shl1", "k2", "k3", "k4"))
        t1 = time_expr(rng, ("1", "shl1", "k2", "k3"))
        e1 = r1 + a1 + [add_sub(rng)] + t1 + [add_sub(rng), trig_op(rng)]
        e2 = osc(rng, phase_var(rng, RINV, ("1", "shl1", "k2"), ("shl1", "k2", "k3")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 3:
        # Ribbed perspective tunnel: sin(rinv*k - t*s) + (ang +- t) + rinv>>1
        e1 = osc(rng, phase_var(rng, RINV, ("shl1", "k2", "k3", "k4"), ("shl1", "k2", "k3")))
        e2 = phase_var(rng, ANG, ("1", "shl1", "k2", "k3"), ("1", "shr1", "shl1"))
        if rng.random() < 0.6:
            e2 = e2 + [trig_op(rng)]
        out = e1 + e2 + [rng.choice([ADD, MIX, XOR])]
        if rng.random() < 0.5:
            out = out + [RINV, rng.choice([SHR1, SHR2]), ADD]
        return out + [HALT]

    if fam == 4:
        # Warped tunnel: rinv modulated by sin(ang*k + t)
        w = osc(rng, phase_var(rng, ANG, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "shr1")), (SHR1, SHR2), 0.7)
        r = scale_expr(rng, [RINV], ("1", "shl1", "k2")) + w + [add_sub(rng)]
        r = r + time_expr(rng, ("1", "shl1", "k2", "k3")) + [add_sub(rng)]
        out = r + [trig_op(rng)]
        if rng.random() < 0.65:
            out = out + scale_expr(rng, [RINV], ("1", "shr1")) + [rng.choice([ADD, MIX])]
        return out + [HALT]

    if fam == 5:
        # Bit-textured cyber tunnel: ((rinv + t) ^ (ang + t)) &/sin + depth glow
        r = phase_var(rng, RINV, ("1", "shl1", "k2"), ("1", "shl1", "k2"))
        a = phase_var(rng, ANG, ("1", "shl1", "k2"), ("1", "shr1"))
        tex = r + a + [rng.choice([XOR, AND, OR])]
        if rng.random() < 0.5:
            tex = tex + [rng.choice([SHL1, K2, K3])]
            if tex[-1] in (K2, K3):
                tex.append(MUL)
        else:
            tex = tex + [trig_op(rng)]
        depth = scale_expr(rng, [RINV], ("1", "shr1", "shr2"))
        return tex + depth + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 6:
        # Dual-ring tunnel with DUP: v = rinv*2 - t*2; sin(v) + cos(v>>1 + ang*k)
        base = phase_var(rng, RINV, ("shl1", "k2", "k3"), ("1", "shl1", "k2", "k3"))
        e = base + [DUP, trig_op(rng), SWAP, rng.choice([SHR1, SHL1])]
        e = e + scale_expr(rng, [ANG], ("1", "k2", "k3", "k4")) + [add_sub(rng), trig_op(rng)]
        return e + [rng.choice([ADD, MIX]), HALT]

    # fam == 7: Wobbling off-axis tunnel (rinv + sin(cx/cy) + ang)
    r = osc(rng, phase_var(rng, RINV, ("shl1", "k2", "k3"), ("shl1", "k2", "k3")))
    a = osc(rng, phase_var(rng, ANG, ("k2", "k3", "k4"), ("1", "shl1")))
    w = osc(rng, phase_var(rng, rng.choice([CX, CY]), ("k2", "k3", "shl1")), (SHR1, SHR2), 0.8)
    return r + a + [ADD] + w + [rng.choice([ADD, SUB, MIX]), HALT]


def gen_spiral(rng: random.Random) -> List[int]:
    fam = rng.randrange(8)
    if fam == 0:
        # Counter-rotating twin spiral: sin(ang*k1 + rad*m1 - t*s) + cos(ang*k2 - rad*m2 + t*s2)
        a1 = scale_expr(rng, [ANG], ("1", "shl1", "k2", "k3", "k4"))
        r1 = scale_expr(rng, [RAD], ("1", "shl1", "k2", "shr1"))
        e1 = a1 + r1 + [ADD] + time_expr(rng, ("1", "shl1", "k2", "k3")) + [SUB, trig_op(rng)]
        a2 = scale_expr(rng, [ANG], ("1", "shl1", "k2", "k3"))
        r2 = scale_expr(rng, [RAD], ("1", "shl1", "shr1"))
        e2 = a2 + r2 + [SUB] + time_expr(rng, ("1", "shl1", "k2")) + [ADD, trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 1:
        # Classic hypnotic arm spiral: sin(ang*k + rad*m +- t*s) + rad>>1
        a = scale_expr(rng, [ANG], ("k2", "k3", "k4", "k8", "shl1"))
        r = scale_expr(rng, [RAD], ("1", "shl1", "k2", "k3", "shr1"))
        core = a + r + [add_sub(rng)] + time_expr(rng, ("1", "shl1", "k2", "k3")) + [add_sub(rng)]
        out = core + [trig_op(rng)]
        if rng.random() < 0.7:
            sec = osc(rng, phase_var(rng, rng.choice([RAD, ANG]), ("1", "k2", "k3")))
            out = out + sec + [rng.choice([ADD, SUB, MIX])]
        else:
            out = out + scale_expr(rng, [RAD], ("1", "shr1")) + [rng.choice([ADD, MIX])]
        return out + [HALT]

    if fam == 2:
        # Logarithmic vortex spiral (ANG + RINV)
        a = scale_expr(rng, [ANG], ("k2", "k3", "k4", "shl1"))
        r = scale_expr(rng, [RINV], ("1", "shl1", "k2", "k3"))
        e1 = a + r + [add_sub(rng)] + time_expr(rng, ("1", "shl1", "k2", "k3")) + [add_sub(rng), trig_op(rng)]
        if rng.random() < 0.65:
            e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2")))
            return e1 + e2 + [rng.choice([ADD, MIX]), HALT]
        return e1 + [RAD, rng.choice([SHR1, SHR2]), ADD, HALT]

    if fam == 3:
        # Warped floral kaleidoscope spiral: sin(ang*k + sin(rad*m - t*s) + t)
        w = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2", "k3"), ("1", "shl1", "k2")), (SHR1, SHR2), 0.5)
        a = scale_expr(rng, [ANG], ("k2", "k3", "k4", "k8", "shl1"))
        e = a + w + [add_sub(rng)]
        if rng.random() < 0.6:
            e = e + time_expr(rng, ("1", "shl1", "shr1")) + [add_sub(rng)]
        out = e + [trig_op(rng)]
        if rng.random() < 0.5:
            out = out + osc(rng, phase_var(rng, RAD, ("k2", "k3"))) + [rng.choice([ADD, MIX])]
        return out + [HALT]

    if fam == 4:
        # Folded ABS starburst spiral
        a = scale_expr(rng, [ANG], ("k2", "k3", "k4", "k8"))
        r = scale_expr(rng, [RAD], ("1", "shl1", "k2"))
        e1 = a + r + [add_sub(rng)] + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng), ABS]
        e2 = osc(rng, phase_var(rng, ANG, ("k2", "k3", "k4"), ("1", "shl1")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 5:
        # Pinwheel interference: sin(ang*k + t) + cos(rad*m - t) + sin(ang*p - rad + t)
        e1 = osc(rng, phase_var(rng, ANG, ("k2", "k3", "k4", "k8"), ("1", "shl1", "k2")))
        e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2", "k3"), ("1", "shl1", "k2")))
        e3 = [ANG, RAD, add_sub(rng)] + time_expr(rng, ("1", "shl1")) + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, MIX])] + e3 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 6:
        # DUP harmonic swirl: v = ang*k + rad - t; sin(v) + cos(v*2)
        a = scale_expr(rng, [ANG], ("k2", "k3", "k4", "shl1"))
        core = a + scale_expr(rng, [RAD], ("1", "shl1", "shr1")) + [add_sub(rng)]
        core = core + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng)]
        return core + [DUP, trig_op(rng), SWAP, rng.choice([SHL1, SHR1]), trig_op(rng), rng.choice([ADD, SUB, MIX]), HALT]

    # fam == 7: Spiral XOR galaxy
    a = scale_expr(rng, [ANG], ("k2", "k3", "k4"))
    r = scale_expr(rng, [RAD], ("1", "shl1", "k2"))
    e1 = a + r + [add_sub(rng)] + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng)]
    e2 = osc(rng, phase_var(rng, RAD, ("k2", "k3")))
    return e1 + [trig_op(rng)] + e2 + [rng.choice([XOR, ADD, MIX]), HALT]


def gen_waves(rng: random.Random) -> List[int]:
    fam = rng.randrange(8)
    if fam == 0:
        # Domain-warped ocean wave: sin(x*k + sin(y*m + t)>>1 + t) + cos(y*n - t)
        w = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "k2")), (SHR1, SHR2), 0.75)
        e1 = scale_expr(rng, [X], ("k2", "k3", "k4", "shl1")) + w + [add_sub(rng)]
        e1 = e1 + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        e2 = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "k2")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 1:
        # Vertical aurora curtains: y*k + sin(x*m + t*s) + cos(x*p - t*q)
        w1 = osc(rng, phase_var(rng, X, ("k2", "k3", "k4", "k8", "shl1"), ("1", "shl1", "k2")))
        w2 = osc(rng, phase_var(rng, X, ("k2", "k3", "k4"), ("1", "shl1", "k3")))
        y_base = scale_expr(rng, [Y], ("1", "shl1", "k2", "k3"))
        out = y_base + w1 + [add_sub(rng)] + w2 + [rng.choice([ADD, SUB, MIX])]
        if rng.random() < 0.55:
            out = out + [trig_op(rng)]
        return out + [HALT]

    if fam == 2:
        # Diagonal crossing wave ribbons: sin(x*a + y*b + t) + cos(x*c - y*d - t)
        d1 = scale_expr(rng, [X], ("1", "shl1", "k2", "k3")) + scale_expr(rng, [Y], ("1", "shl1", "k2", "k3")) + [ADD]
        e1 = d1 + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        d2 = scale_expr(rng, [X], ("1", "shl1", "k2", "k3")) + scale_expr(rng, [Y], ("1", "shl1", "k2", "k3")) + [SUB]
        e2 = d2 + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 3:
        # Double domain-warped sine ribbons
        w1 = osc(rng, phase_var(rng, X, ("k2", "k3", "k4"), ("1", "shl1")), (SHR1, SHR2), 0.7)
        e1 = scale_expr(rng, [Y], ("k2", "k3", "k4")) + w1 + [add_sub(rng), trig_op(rng)]
        w2 = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4"), ("1", "shl1")), (SHR1, SHR2), 0.7)
        e2 = scale_expr(rng, [X], ("k2", "k3", "k4")) + w2 + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 4:
        # Wave crest ABS ridges: abs(sin(x*k+t) + cos(y*m-t)) + sin(x*p+y*q+t)
        e1 = osc(rng, phase_var(rng, X, ("k2", "k3", "k4")))
        e2 = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4")))
        e3 = [X, Y, add_sub(rng)] + time_expr(rng, ("shl1", "k2", "k3")) + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [ADD, ABS] + e3 + [rng.choice([ADD, MIX]), HALT]

    if fam == 5:
        # Horizontal surfing sine wave: sin(y*k + sin(x*m + t*s)) + sin(x*p - t)
        w = osc(rng, phase_var(rng, X, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "k2")))
        e1 = scale_expr(rng, [Y], ("k2", "k3", "k4")) + w + [add_sub(rng), trig_op(rng)]
        e2 = osc(rng, phase_var(rng, rng.choice([X, CX]), ("k2", "k3", "shl1"), ("1", "shl1", "k2")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 6:
        # Standing wave grid: sin(x*k+t) * sin(y*m-t) >> 2 + sin(x*p+t)
        e1 = osc(rng, phase_var(rng, X, ("k2", "k3", "k4")), (SHR2,), 1.0)
        e2 = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4")), (SHR2,), 1.0)
        prod = e1 + e2 + [MUL]
        if rng.random() < 0.5:
            prod = prod + [trig_op(rng)]
        w = osc(rng, phase_var(rng, rng.choice([X, Y]), ("k2", "k3")))
        return prod + w + [rng.choice([ADD, MIX]), HALT]

    # fam == 7: Triple harmonic wave train along X or Y
    axis = rng.choice([X, Y])
    other = Y if axis == X else X
    e1 = osc(rng, phase_var(rng, axis, ("k2", "k3"), ("1", "shl1")))
    e2 = osc(rng, phase_var(rng, axis, ("k4", "k8"), ("shl1", "k2", "k3")), (SHR1,), 0.6)
    e3 = osc(rng, phase_var(rng, other, ("k2", "k3", "k4"), ("1", "shl1")))
    return e1 + e2 + [ADD] + e3 + [rng.choice([ADD, SUB, MIX]), HALT]


def gen_ripple(rng: random.Random) -> List[int]:
    fam = rng.randrange(8)
    if fam == 0:
        # Concentric expanding rings + cross interference: sin(rad*k - t*s) + sin(cx*m +- cy*n + t)
        e1 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4", "shl1"), ("shl1", "k2", "k3")))
        c = scale_expr(rng, [CX], ("k2", "k3", "shl1")) + scale_expr(rng, [CY], ("k2", "k3", "shl1")) + [add_sub(rng)]
        e2 = c + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 1:
        # Dual-frequency concentric water ripple: sin(rad*k1 - t*s1) + cos(rad*k2 + t*s2)
        e1 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4"), ("1", "shl1", "k2", "k3")))
        e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2", "k3"), ("1", "shl1", "k2")))
        out = e1 + e2 + [rng.choice([ADD, SUB, MIX])]
        if rng.random() < 0.5:
            out = out + osc(rng, phase_var(rng, rng.choice([CX, CY]), ("k2", "k3")), (SHR1, SHR2), 0.7) + [ADD]
        return out + [HALT]

    if fam == 2:
        # Parabolic quadratic ripple: ((cx*cx + cy*cy) >> 2 - t*s) -> sin + rad wave
        q = [CX, DUP, MUL, CY, DUP, MUL, ADD, SHR2]
        if rng.random() < 0.5:
            q = q + [SHR1]
        e1 = q + time_expr(rng, ("1", "shl1", "k2", "k3")) + [add_sub(rng), trig_op(rng)]
        if rng.random() < 0.55:
            e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2"), ("1", "shl1")))
            return e1 + e2 + [rng.choice([ADD, MIX]), HALT]
        return e1 + [RAD, rng.choice([SHR1, SHR2]), add_sub(rng), HALT]

    if fam == 3:
        # Two-droplet interference using |cx| + |cy| vs RAD
        d = [CX, ABS, CY, ABS, ADD]
        d = scale_expr(rng, d, ("shl1", "k2", "k3", "k4"))
        e1 = d + time_expr(rng, ("shl1", "k2", "k3")) + [SUB, trig_op(rng)]
        e2 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4", "shl1"), ("1", "shl1", "k2")))
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 4:
        # Warped liquid pond: sin(rad*k - t*s + sin(cx*m + t)>>1)
        w = osc(rng, phase_var(rng, rng.choice([CX, CY]), ("k2", "k3", "k4"), ("1", "shl1")), (SHR1, SHR2), 0.8)
        r = scale_expr(rng, [RAD], ("k2", "k3", "k4", "shl1")) + w + [add_sub(rng)]
        e1 = r + time_expr(rng, ("shl1", "k2", "k3")) + [SUB, trig_op(rng)]
        if rng.random() < 0.6:
            e2 = osc(rng, phase_var(rng, RAD, ("1", "k2"), ("1", "shl1")))
            return e1 + e2 + [rng.choice([ADD, MIX]), HALT]
        return e1 + [RAD, SHR1, ADD, HALT]

    if fam == 5:
        # Pulsing standing-wave target: abs(sin(rad*k - t*s)) + cos(rad*m + t) + sin(ang*2)
        e1 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4"), ("shl1", "k2", "k3")), (ABS,), 1.0)
        e2 = osc(rng, phase_var(rng, RAD, ("1", "shl1", "k2"), ("1", "shl1")))
        out = e1 + e2 + [rng.choice([ADD, SUB, MIX])]
        if rng.random() < 0.5:
            out = out + [ANG, rng.choice([SHL1, K3, K4])]
            if out[-1] in (K3, K4):
                out.append(MUL)
            out = out + [trig_op(rng), SHR2, ADD]
        return out + [HALT]

    if fam == 6:
        # Hyperbolic saddle + circular ripple: sin(rad*k - t) + cos((cx*cy)>>2 + t)
        e1 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4"), ("shl1", "k2", "k3")))
        e2 = [CX, CY, MUL, SHR2] + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        return e1 + e2 + [rng.choice([ADD, SUB, MIX]), HALT]

    # fam == 7: Off-center shifted ripple: (cx+k)^2 + cy^2 or |cx - k| + |cy| + rad
    e1 = osc(rng, phase_var(rng, RAD, ("k2", "k3", "k4"), ("shl1", "k2", "k3")))
    e2 = osc(rng, phase_var(rng, CX, ("k3", "k4", "shl1"), ("1", "shl1", "k2")), (SHR1, SHR2), 0.5)
    e3 = osc(rng, phase_var(rng, CY, ("k3", "k4", "shl1"), ("1", "shl1", "k2")), (SHR1, SHR2), 0.5)
    return e1 + e2 + [ADD] + e3 + [rng.choice([ADD, SUB, MIX]), HALT]


def gen_checker(rng: random.Random) -> List[int]:
    fam = rng.randrange(8)
    if fam == 0:
        # Classic Munching Squares + wave: ((x +- t) ^ (y +- t)) * k + sin(rad +- t)
        ex = phase_var(rng, rng.choice([X, CX]), ("1", "shl1", "k2"), ("1", "shl1", "shr1"))
        ey = phase_var(rng, rng.choice([Y, CY]), ("1", "shl1", "k2"), ("1", "shl1", "shr1"))
        core = ex + ey + [XOR]
        core = scale_expr(rng, core, ("1", "shl1", "k2", "k3", "k4"))
        if rng.random() < 0.45:
            core = core + [trig_op(rng)]
        sec = osc(rng, phase_var(rng, rng.choice([RAD, X, Y]), ("1", "shl1", "k2")))
        return core + sec + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 1:
        # Dual bitwise plaid: ((x+t) ^ (y-t)) + ((x-t) & (y+t))*k
        p1 = [X] + time_expr(rng, ("1", "shr1")) + [ADD, Y] + time_expr(rng, ("1", "shr1")) + [SUB, XOR]
        p2 = [X, Y, rng.choice([ADD, SUB])] + time_expr(rng, ("1", "shl1")) + [add_sub(rng), rng.choice([AND, XOR, SIN, COS])]
        if p2[-1] in (AND, XOR):
            p2 = [X] + time_expr(rng, ("1",)) + [SUB, Y] + time_expr(rng, ("1",)) + [ADD, rng.choice([AND, OR])]
        out = scale_expr(rng, p1, ("shl1", "k2", "k3")) + scale_expr(rng, p2, ("1", "shl1", "k2")) + [rng.choice([ADD, SUB, MIX])]
        return out + [HALT]

    if fam == 2:
        # Warped XOR checkerboard: (x + sin(y*k+t)>>2) ^ (y + cos(x*m-t)>>2)
        wx = osc(rng, phase_var(rng, Y, ("k2", "k3", "k4")), (SHR2, SHR1), 1.0)
        wy = osc(rng, phase_var(rng, X, ("k2", "k3", "k4")), (SHR2, SHR1), 1.0)
        ex = [X] + wx + [add_sub(rng)]
        ey = [Y] + wy + [add_sub(rng)]
        out = ex + ey + [XOR]
        out = scale_expr(rng, out, ("shl1", "k2", "k3", "k4"))
        if rng.random() < 0.4:
            out = out + [trig_op(rng)]
        return out + [HALT]

    if fam == 3:
        # Centered roto/mirror XOR fractal: (|cx| + t) ^ (|cy| - t)
        ex = [CX, ABS] + time_expr(rng, ("1", "shl1", "shr1")) + [add_sub(rng)]
        ey = [CY, ABS] + time_expr(rng, ("1", "shl1", "shr1")) + [add_sub(rng)]
        core = scale_expr(rng, ex + ey + [rng.choice([XOR, AND, OR])], ("shl1", "k2", "k3", "k4"))
        if rng.random() < 0.6:
            core = core + scale_expr(rng, [RAD], ("1", "shr1")) + [rng.choice([ADD, SUB, MIX])]
        else:
            core = core + [trig_op(rng)]
        return core + [HALT]

    if fam == 4:
        # Perspective synthwave grid: (rinv +- t) ^ (cx/x * k +- t) or (rinv + t) ^ (ang - t)
        e1 = phase_var(rng, RINV, ("1", "shl1", "k2"), ("1", "shl1", "k2"))
        e2 = phase_var(rng, rng.choice([ANG, CX, X]), ("1", "shl1", "k2"), ("1", "shr1"))
        core = scale_expr(rng, e1 + e2 + [XOR], ("1", "shl1", "k2", "k3"))
        out = core + scale_expr(rng, [rng.choice([RAD, RINV])], ("1", "shr1")) + [rng.choice([ADD, MIX])]
        return out + [HALT]

    if fam == 5:
        # Sierpinski / bit-AND interference: ((x+t) & (y+t)) * k + sin(x^y + t)
        e1 = phase_var(rng, X, ("1", "shl1"), ("1", "shr1"))
        e2 = phase_var(rng, Y, ("1", "shl1"), ("1", "shr1"))
        b = scale_expr(rng, e1 + e2 + [rng.choice([AND, XOR])], ("k2", "k3", "k4", "shl1"))
        w = [X, Y, XOR] + time_expr(rng, ("1", "shl1", "k2")) + [add_sub(rng), trig_op(rng)]
        return b + w + [rng.choice([ADD, SUB, MIX]), HALT]

    if fam == 6:
        # Classic checkered sine-XOR plaid: (x*k + t) ^ (y*m - t) -> sin + (x^y)
        ex = phase_var(rng, X, ("1", "shl1", "k2", "k3"), ("1", "shl1"))
        ey = phase_var(rng, Y, ("1", "shl1", "k2", "k3"), ("1", "shl1"))
        core = ex + ey + [XOR]
        return core + [DUP, trig_op(rng), SWAP, rng.choice([SHL1, SHR1]), rng.choice([ADD, MIX]), HALT]

    # fam == 7: Checkerboard grid via AND K8/K16 + XOR + plasma tint
    ex = phase_var(rng, CX, ("1", "shl1", "k2"), ("1", "shr1"))
    ey = phase_var(rng, CY, ("1", "shl1", "k2"), ("1", "shr1"))
    mask = rng.choice([K8, K16])
    c1 = ex + ey + [XOR, mask, rng.choice([AND, OR, XOR])]
    c1 = scale_expr(rng, c1, ("k2", "k4", "k8", "shl1"))
    c2 = osc(rng, phase_var(rng, rng.choice([RAD, X, Y]), ("k2", "k3")))
    return c1 + c2 + [rng.choice([ADD, SUB, MIX]), HALT]


VIBE_GENERATORS = [
    gen_plasma,
    gen_tunnel,
    gen_spiral,
    gen_waves,
    gen_ripple,
    gen_checker,
]


# =============================================================================
# Execution-Based Aesthetic & Dynamic Quality Filter
# =============================================================================

def circular_diff_252(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Shortest circular distance on the 252-color palette [4..255]."""
    d = np.abs(a.astype(np.int16) - b.astype(np.int16))
    return np.minimum(d, 252 - d)


def evaluate_shader_quality(vm: FastVM, prog: Sequence[int], vibe_id: int) -> Tuple[bool, str, Dict]:
    """Execute prog at t=0, 16, 32 and verify strict stack, aesthetic, and animation quality."""
    valid, final_sp, max_sp = check_stack_validity(prog)
    if not valid or final_sp != 1:
        return False, "stack", {}
    if T not in prog:
        return False, "no_t", {}

    fb0 = vm.render(prog, 0)
    fb16 = vm.render(prog, 16)
    fb32 = vm.render(prog, 32)

    # 1. Color richness
    uniq0 = int(np.unique(fb0).size)
    min_uniq = 36 if vibe_id == 5 else 56
    if uniq0 < min_uniq:
        return False, "low_colors", {}

    std0 = float(np.std(fb0.astype(np.float32)))
    if std0 < 28.0:
        return False, "low_std", {}

    # 2. Spatial smoothness / structure (reject blank AND TV static)
    dx = circular_diff_252(fb0[:, 1:], fb0[:, :-1])
    dy = circular_diff_252(fb0[1:, :], fb0[:-1, :])
    mean_grad = 0.5 * (float(dx.mean()) + float(dy.mean()))
    med_grad = 0.5 * (float(np.median(dx)) + float(np.median(dy)))

    max_med = 44.0 if vibe_id in (1, 5) else 28.0
    max_mean = 56.0 if vibe_id in (1, 5) else 42.0
    if mean_grad < 2.5 or mean_grad > max_mean or med_grad > max_med:
        return False, "grad", {}

    # 3. True dynamic animation across t=0 -> 16 -> 32
    d01 = circular_diff_252(fb0, fb16)
    d12 = circular_diff_252(fb16, fb32)
    changed_frac = float((fb0 != fb16).mean())
    mean_d01 = float(d01.mean())
    mean_d12 = float(d12.mean())
    if changed_frac < 0.60 or mean_d01 < 12.0 or mean_d12 < 12.0:
        return False, "static", {}

    # Reject trivial uniform-scroll-only shaders (constant raw index shift everywhere)
    raw_shift = (fb16.astype(np.int16) - fb0.astype(np.int16)) % 252
    # Circular spread of raw_shift: if >92% of pixels shifted by the exact same delta, reject!
    vals, counts = np.unique(raw_shift, return_counts=True)
    if counts.max() / float(fb0.size) > 0.90:
        return False, "uniform_scroll", {}

    h0 = hashlib.sha256(fb0.tobytes()).hexdigest()[:16]
    return True, "ok", {
        "uniq": uniq0,
        "std": round(std0, 1),
        "grad": round(mean_grad, 1),
        "motion": round(mean_d01, 1),
        "fb0_hash": h0,
    }


def render_preview_grid(
    vm: FastVM,
    by_vibe: List[List[List[int]]],
    out_png: Path,
    cols: int = 4,
    seed: int = 777,
) -> None:
    """Render a 6x4 contact sheet of random corpus shaders (t=0) for visual inspection."""
    rng = random.Random(seed)
    palettes = build_palettes()
    scale = 2
    cw, ch = 80 * scale, 64 * scale
    pad = 8
    hdr_h = 26
    label_h = 18
    W = pad + cols * (cw + pad)
    H = hdr_h + pad + N_VIBES * (ch + label_h + pad)

    canvas = Image.new("RGB", (W, H), (10, 12, 18))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 6), "DSFX v1 Filtered Corpus Preview (6 Vibes x 4 Random Shaders, Mode 3 80x64 @ 2x)", fill=(248, 200, 72))

    for v in range(N_VIBES):
        samples = rng.sample(by_vibe[v], min(cols, len(by_vibe[v])))
        y0 = hdr_h + pad + v * (ch + label_h + pad)
        for c, prog in enumerate(samples):
            x0 = pad + c * (cw + pad)
            fb = vm.render(prog, 0)
            tile = fb_to_rgb_image(fb, palettes[v], scale=scale)
            canvas.paste(tile, (x0, y0))
            txt = f"{VIBE_NAMES[v]} ({len(prog)}B)"
            draw.text((x0 + 2, y0 + ch + 2), txt, fill=(220, 224, 232))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate filtered DSFX v1 shader bytecode corpus")
    ap.add_argument("--per-vibe", type=int, default=3500, help="Target unique shaders per vibe (default: 3500 -> 21,000 total)")
    ap.add_argument("--seed", type=int, default=1993)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.jsonl")
    ap.add_argument("--preview-png", type=Path, default=None)
    args = ap.parse_args()

    t0 = time.time()
    rng = random.Random(args.seed)
    vm = FastVM()

    by_vibe: List[List[List[int]]] = [[] for _ in range(N_VIBES)]
    seen_progs = set()
    seen_visual = set()

    for v in range(N_VIBES):
        gen_fn = VIBE_GENERATORS[v]
        rejects: Dict[str, int] = {}
        attempts = 0
        max_attempts = args.per_vibe * 30
        while len(by_vibe[v]) < args.per_vibe and attempts < max_attempts:
            attempts += 1
            prog = gen_fn(rng)
            if not (MIN_LEN <= len(prog) <= MAX_LEN - 2):
                rejects["len"] = rejects.get("len", 0) + 1
                continue
            key = tuple(prog)
            if key in seen_progs:
                rejects["dup_prog"] = rejects.get("dup_prog", 0) + 1
                continue
            ok, reason, stats = evaluate_shader_quality(vm, prog, v)
            if not ok:
                rejects[reason] = rejects.get(reason, 0) + 1
                continue
            vis_key = (v, stats["fb0_hash"])
            if vis_key in seen_visual:
                rejects["dup_vis"] = rejects.get("dup_vis", 0) + 1
                continue
            seen_progs.add(key)
            seen_visual.add(vis_key)
            by_vibe[v].append(prog)

        dt = time.time() - t0
        avg_len = sum(len(p) for p in by_vibe[v]) / max(1, len(by_vibe[v]))
        print(
            f"[{VIBE_NAMES[v]:7s}] collected={len(by_vibe[v]):4d} / {args.per_vibe} "
            f"(attempts={attempts}, avg_len={avg_len:.1f}, t={dt:.1f}s) rejects={rejects}"
        )

    # Shuffle and split train / val (95% / 5%)
    all_records = []
    for v in range(N_VIBES):
        for prog in by_vibe[v]:
            all_records.append({"vibe": v, "prog": prog})
    rng.shuffle(all_records)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        for rec in all_records:
            f.write(json.dumps(rec) + "\n")

    print(f"Wrote {len(all_records)} total filtered unique shaders to {args.out} in {time.time() - t0:.1f}s")

    if args.preview_png:
        render_preview_grid(vm, by_vibe, args.preview_png, cols=4)
        print(f"Saved corpus preview contact sheet to {args.preview_png}")


if __name__ == "__main__":
    main()
