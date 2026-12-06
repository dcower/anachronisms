"""Compositional Raw SuperFX GSU-2 Machine-Code Shader Corpus Generator & Execution Filter.

Generates 18,000+ (3,000 per prompt) diverse, animated, visually distinct raw GSU-2
machine-code shader programs across 6 demoscene prompts:
  0: PLASMA, 1: VORTEX, 2: TUNNEL, 3: MOIRE, 4: WARP, 5: NEBULA

Every candidate program is executed on the bit-exact FastJIT simulator at t=0, 16, 32
and filtered for:
  1. Valid length (10..28 tokens, ends in HALT, <= 162 B raw GSU-2 machine code).
  2. Visual richness (distinct palette colors & luminance spread).
  3. Aesthetic structure (rejects flat/blank AND noisy TV static).
  4. True animated motion (high changed-pixel ratio & strong circular color delta across t=0,16,32).
  5. Prompt-authentic visual geometry & exact bytecode + visual t=0 deduplication.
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

from ref_jit import (
    FastJIT,
    HALT_TOK,
    MAX_LEN,
    MIN_LEN,
    N_VIBES,
    OP_BY_NAME,
    VIBE_NAMES,
    VM_H,
    VM_W,
    build_color_map,
    build_cos_lut,
    build_palettes,
    build_sin_lut,
    build_spatial_luts,
    check_jit_validity,
    disassemble_tokens,
    emit_gsu2_bytes,
    fb_to_rgb_image,
)

O = OP_BY_NAME
LD_X, LD_Y, LD_T, LD_CX, LD_CY = O["LD_X"], O["LD_Y"], O["LD_T"], O["LD_CX"], O["LD_CY"]
LD_RAD, LD_ANG, LD_RINV = O["LD_RAD"], O["LD_ANG"], O["LD_RINV"]
ST_A, ST_B, LD_A, LD_B = O["ST_A"], O["ST_B"], O["LD_A"], O["LD_B"]
ADD_X, ADD_Y, ADD_T, ADD_CX, ADD_CY, ADD_A, ADD_B = (
    O["ADD_X"], O["ADD_Y"], O["ADD_T"], O["ADD_CX"], O["ADD_CY"], O["ADD_A"], O["ADD_B"],
)
SUB_X, SUB_Y, SUB_T, SUB_A, SUB_B = O["SUB_X"], O["SUB_Y"], O["SUB_T"], O["SUB_A"], O["SUB_B"]
XOR_A, XOR_B, XOR_X, XOR_Y, AND_A = O["XOR_A"], O["XOR_B"], O["XOR_X"], O["XOR_Y"], O["AND_A"]
SHL1, ASR, HIB, MUL_3, MUL_A, MUL_B = O["SHL1"], O["ASR"], O["HIB"], O["MUL_3"], O["MUL_A"], O["MUL_B"]
SIN, COS, MIX_A, MIX_B, HALT = O["SIN"], O["COS"], O["MIX_A"], O["MIX_B"], O["HALT"]


# =============================================================================
# Reusable Raw GSU-2 Register-Machine Building Blocks (Produce result in R0)
# =============================================================================

def scale_r0(rng: random.Random, modes: Sequence[str]) -> List[int]:
    m = rng.choice(modes)
    if m == "1":
        return []
    if m == "2":
        return [SHL1]
    if m == "3":
        return [MUL_3]
    if m == "4":
        return [SHL1, SHL1]
    if m == "6":
        return [MUL_3, SHL1]
    if m == "half":
        return [ASR]
    return []


def add_t_mod(rng: random.Random, modes: Sequence[str] = ("+1", "-1", "+2", "-2")) -> List[int]:
    m = rng.choice(modes)
    if m == "+1":
        return [ADD_T]
    if m == "-1":
        return [SUB_T]
    if m == "+2":
        return [ADD_T, ADD_T]
    if m == "-2":
        return [SUB_T, SUB_T]
    if m == "0":
        return []
    return [ADD_T]


def trig(rng: random.Random) -> int:
    return rng.choice([SIN, COS])


def wave_stage(
    rng: random.Random,
    load_op: int,
    scales: Sequence[str],
    t_modes: Sequence[str] = ("+1", "-1", "+2", "-2"),
    extra_coord: Sequence[int] = (),
    post_asr_prob: float = 0.25,
) -> List[int]:
    seq = [load_op] + scale_r0(rng, scales)
    if extra_coord:
        seq.append(rng.choice(extra_coord))
    seq.extend(add_t_mod(rng, t_modes))
    seq.append(trig(rng))
    if rng.random() < post_asr_prob:
        seq.append(ASR)
    return seq


def comb_a(rng: random.Random, choices: Sequence[int] = (ADD_A, SUB_A, MIX_A)) -> int:
    return rng.choice(choices)


def comb_b(rng: random.Random, choices: Sequence[int] = (ADD_B, SUB_B, MIX_B)) -> int:
    return rng.choice(choices)


# =============================================================================
# 6 Distinct Demoscene Prompt Generators (Raw GSU-2 Accumulator + A/B Style)
# =============================================================================

def gen_plasma(rng: random.Random) -> List[int]:
    fam = rng.randrange(7)
    if fam == 0:
        # Classic 3-wave plasma: A=sin(x*k±t), B=cos(y*m±t), sin(rad*p±t) + A + B
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.2) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_Y, LD_CY]), ("2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.2) + [ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RAD, LD_X, LD_Y]), ("1", "2", "3"), ("+1", "-1"), post_asr_prob=0.0)
        tail = [comb_a(rng), comb_b(rng)]
        if rng.random() < 0.35:
            tail.append(rng.choice([ASR, SHL1, trig(rng)]))
        return s1 + s2 + s3 + tail + [HALT]

    if fam == 1:
        # Diagonal + Cartesian interference plasma
        s1 = [rng.choice([LD_X, LD_CX])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_Y, SUB_Y, ADD_CY])] + scale_r0(rng, ("1", "2")) + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), ST_A]
        s2 = [rng.choice([LD_X, LD_CX])] + scale_r0(rng, ("1", "2")) + [rng.choice([SUB_Y, ADD_Y, ADD_CX])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RAD, LD_Y, LD_X]), ("1", "2"), ("+1", "-1"), post_asr_prob=0.0)
        return s1 + s2 + s3 + [comb_a(rng), comb_b(rng), HALT]

    if fam == 2:
        # Phase-modulated harmonic plasma: A=sin(x*k±t), B=sin(y*m+A±t), cos(rad+B) + A
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3", "4"), ("+1", "-1"), post_asr_prob=0.35) + [ST_A]
        s2 = [rng.choice([LD_Y, LD_CY])] + scale_r0(rng, ("2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "0")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_RAD, LD_X, LD_Y])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_B, SUB_B, MIX_B])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_a(rng), HALT]
        return s1 + s2 + s3

    if fam == 3:
        # Compact 2-wave + radial fold plasma (13-19 tokens)
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.15) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_Y, LD_CY]), ("2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.15) + [comb_a(rng), ST_B]
        s3 = [LD_RAD] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3

    if fam == 4:
        # Product-harmonic plasma: (sin(x) * cos(y))>>8 + sin(rad±t)
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3"), ("+1", "-1"), post_asr_prob=0.0) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_Y, LD_CY]), ("2", "3"), ("+1", "-1"), post_asr_prob=0.0) + [ST_B]
        s3 = [LD_A, MUL_B, HIB, SHL1, ST_A]
        s4 = wave_stage(rng, rng.choice([LD_RAD, LD_X, LD_Y]), ("1", "2"), ("+1", "-1"), post_asr_prob=0.0) + [comb_a(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 5:
        # Nested trig plasma: sin(sin(x*k±t) + cos(y*m±t) + x/y/rad)
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3", "4"), ("+1", "-1"), post_asr_prob=0.2) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_Y, LD_CY]), ("2", "3", "4"), ("+1", "-1"), post_asr_prob=0.2) + [comb_a(rng)]
        mid = [rng.choice([ADD_X, ADD_Y, SUB_X, SUB_Y, ADD_CX, ADD_CY]), trig(rng), ST_B]
        s3 = [LD_RAD] + scale_r0(rng, ("1", "2")) + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + mid + s3

    # fam == 6: Pure 4-quadrant wave sum with SHL1 harmonic boost
    s1 = wave_stage(rng, LD_X, ("2", "3"), ("+1", "-1", "+2"), (ADD_Y, SUB_Y), post_asr_prob=0.2) + [ST_A]
    s2 = wave_stage(rng, LD_Y, ("2", "3"), ("+1", "-1", "-2"), (SUB_X, ADD_X), post_asr_prob=0.2) + [ST_B]
    s3 = [LD_A, comb_b(rng)] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_a(rng), HALT]
    return s1 + s2 + s3


def gen_vortex(rng: random.Random) -> List[int]:
    fam = rng.randrange(7)
    if fam == 0:
        # Classic multi-arm spiral vortex: A=ang*k±t, sin(rad*m ± A ± t) + cos(rad ± A)
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4", "6")) + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [ST_A]
        s2 = [LD_RAD] + scale_r0(rng, ("1", "2", "3", "4")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2", "0")) + [trig(rng)] + ([ASR] if rng.random() < 0.25 else []) + [ST_B]
        s3 = [rng.choice([LD_RAD, LD_RINV, LD_ANG])] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([SUB_A, ADD_A])] + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), comb_b(rng)]
        if rng.random() < 0.45:
            s3.append(rng.choice([SHL1, ASR, ADD_T, SUB_T, trig(rng)]))
        return s1 + s2 + s3 + [HALT]

    if fam == 1:
        # Swirling galaxy with sinusoidal arm twist
        s1 = wave_stage(rng, rng.choice([LD_RAD, LD_RINV]), ("1", "2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.45) + [ST_A]
        s2 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4", "6")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RAD, LD_ANG, LD_CX, LD_CY]), ("1", "2", "3"), ("-1", "+1", "+2", "-2"), post_asr_prob=0.25) + [comb_b(rng)]
        if rng.random() < 0.45:
            s3.append(rng.choice([trig(rng), SHL1, ASR]))
        return s1 + s2 + s3 + [HALT]

    if fam == 2:
        # Counter-rotating double vortex
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("+1", "+2", "-1")) + [ST_A]
        s2 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("0", "+1", "-1")) + [trig(rng), ST_B]
        s3 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("-1", "-2", "+1")) + [ST_A]
        s4 = [rng.choice([LD_RAD, LD_RINV])] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([SUB_A, ADD_A]), trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 3:
        # Pinwheel vortex modulated by depth (RINV + ANG)
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4", "6")) + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [ST_A]
        s2 = [LD_RINV] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_RAD, LD_ANG])] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("-1", "+1", "-2")) + [trig(rng), comb_b(rng)]
        if rng.random() < 0.35:
            s3.append(rng.choice([SHL1, ASR, trig(rng)]))
        return s1 + s2 + s3 + [HALT]

    if fam == 4:
        # Multiplicative floral vortex: (sin(ang*k±t) * cos(rad*m±t))>>8 + spiral
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4", "6")) + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), ST_A]
        s2 = [rng.choice([LD_RAD, LD_RINV])] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("-1", "+1", "-2", "+2")) + [trig(rng), ST_B]
        s3 = [LD_A, MUL_B, HIB] + ([SHL1] if rng.random() < 0.7 else []) + [ST_A]
        s4 = [rng.choice([LD_RAD, LD_ANG])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 5:
        # Vortex with radial-offset wave warp
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + [rng.choice([ADD_CX, ADD_CY, SUB_X, SUB_Y])] + add_t_mod(rng, ("+1", "-1", "+2")) + [ST_A]
        s2 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A]), trig(rng), ST_B]
        s3 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + [rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("+1", "-1", "-2")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3

    # fam == 6: Nested spiral swirl with XOR/MIX petal interference
    s1 = [LD_ANG] + scale_r0(rng, ("2", "3", "4", "6")) + [rng.choice([ADD_T, SUB_T])] + [ST_A]
    s2 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A]), trig(rng), ST_B]
    s3 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), rng.choice([ADD_B, SUB_B, MIX_B]), trig(rng), HALT]
    return s1 + s2 + s3


def gen_tunnel(rng: random.Random) -> List[int]:
    fam = rng.randrange(6)
    if fam == 0:
        # Classic 3D XOR texture flying tunnel: (rinv*k ± t) ^ (ang*m ± t) + depth tint
        s1 = [LD_RINV] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [ST_A]
        s2 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("+1", "-1", "+2", "0")) + [ST_B]
        s3 = [LD_A, XOR_B] + ([ASR] if rng.random() < 0.35 else []) + [ST_A]
        s4 = [LD_RINV] + scale_r0(rng, ("half", "1", "2")) + [rng.choice([ADD_A, MIX_A, SUB_A])]
        if rng.random() < 0.45:
            s4.append(trig(rng))
        return s1 + s2 + s3 + s4 + [HALT]

    if fam == 1:
        # Sinusoidal glowing wormhole: sin(rinv*k ± t) + cos(ang*m ± t) + rinv>>1
        s1 = wave_stage(rng, LD_RINV, ("1", "2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.2) + [ST_A]
        s2 = wave_stage(rng, LD_ANG, ("1", "2", "3", "4"), ("+1", "-1", "+2", "0"), post_asr_prob=0.2) + [ST_B]
        s3 = [LD_RINV] + scale_r0(rng, ("half", "1")) + [comb_a(rng), comb_b(rng)]
        if rng.random() < 0.4:
            s3.append(rng.choice([SHL1, ASR, trig(rng)]))
        return s1 + s2 + s3 + [HALT]

    if fam == 2:
        # Twisted hyperdrive corridor: sin(rinv*k + ang*m ± t) + cos(rinv*p ± t)
        s1 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("+1", "-1", "0")) + [ST_A]
        s2 = [LD_RINV] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RINV, LD_RAD]), ("1", "2", "3"), ("+2", "-2", "+1", "-1"), post_asr_prob=0.25) + [comb_b(rng)]
        if rng.random() < 0.35:
            s3.append(rng.choice([SHL1, ASR, trig(rng)]))
        return s1 + s2 + s3 + [HALT]

    if fam == 3:
        # Ribbed perspective rings + angular stripes with MUL_B HIB shading
        s1 = wave_stage(rng, LD_RINV, ("1", "2", "3", "4"), ("+2", "-2", "+1", "-1"), post_asr_prob=0.0) + [ST_A]
        s2 = wave_stage(rng, LD_ANG, ("1", "2", "3", "4"), ("+1", "-1", "+2"), post_asr_prob=0.0) + [ST_B]
        s3 = [LD_A, MUL_B, HIB] + ([SHL1] if rng.random() < 0.7 else []) + [ST_A]
        s4 = [LD_RINV] + scale_r0(rng, ("1", "2")) + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), comb_a(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 4:
        # Dual-frequency XOR + trig tunnel with perspective bands
        s1 = [LD_RINV] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+2", "-2", "+1", "-1")) + [ST_A]
        s2 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + [rng.choice([ADD_A, SUB_A]), trig(rng), ST_B]
        s3 = [LD_A, rng.choice([XOR_B, ADD_B, SUB_B]), rng.choice([MIX_A, ADD_B, ASR, SHL1])]
        if rng.random() < 0.5:
            s3.append(trig(rng))
        return s1 + s2 + s3 + [HALT]

    # fam == 5: Perspective corridor with radial-depth wave modulation
    s1 = [LD_RINV] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [ST_A]
    s2 = [LD_ANG] + scale_r0(rng, ("1", "2", "3", "4")) + add_t_mod(rng, ("-1", "+1", "0")) + [ST_B]
    s3 = [LD_A, rng.choice([XOR_B, ADD_B, SUB_B]), trig(rng), ST_A]
    s4 = [LD_RINV, rng.choice([ASR, SHL1]), comb_a(rng), comb_b(rng, (MIX_B, ADD_B, SUB_B)), HALT]
    return s1 + s2 + s3 + s4


def gen_moire(rng: random.Random) -> List[int]:
    fam = rng.randrange(6)
    if fam == 0:
        # Fresnel quadratic paraboloid / hyperbolic saddle moire: (cx*cx)>>2 ± (cy*cy)>>2 + trig
        sh = [ASR, ASR] if rng.random() < 0.7 else [ASR]
        s1 = [LD_CX, ST_A, MUL_A] + sh + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [ST_B]
        s2 = [LD_CY, ST_A, MUL_A] + sh + add_t_mod(rng, ("-1", "+1", "-2", "+2")) + [rng.choice([ADD_B, SUB_B, XOR_B])]
        s3 = [trig(rng)] + ([rng.choice([ADD_B, SUB_B, MIX_B, SHL1])] if rng.random() < 0.5 else [])
        if rng.random() < 0.4:
            s3.append(trig(rng))
        return s1 + s2 + s3 + [HALT]

    if fam == 1:
        # Hyperbolic cx*cy saddle moire + radial beat rings
        sh = [ASR, ASR] if rng.random() < 0.65 else [ASR]
        s1 = [LD_CX, ST_A, LD_CY, MUL_A] + sh + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), ST_B]
        s2 = wave_stage(rng, rng.choice([LD_RAD, LD_ANG]), ("1", "2", "3", "4"), ("-1", "+1", "+2"), post_asr_prob=0.15)
        s3 = [rng.choice([XOR_B, ADD_B, SUB_B, MIX_B])]
        if rng.random() < 0.45:
            s3.append(trig(rng))
        return s1 + s2 + s3 + [HALT]

    if fam == 2:
        # Classic XOR optical interference carpet with animated wave phase
        s1 = [rng.choice([LD_X, LD_CX])] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+1", "-1", "+2")) + [ST_A]
        s2 = [rng.choice([LD_Y, LD_CY])] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("-1", "+1", "-2")) + [XOR_A, ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RAD, LD_X, LD_Y, LD_ANG]), ("1", "2", "3"), ("+1", "-1"), post_asr_prob=0.1)
        s4 = [rng.choice([XOR_B, ADD_B, SUB_B, MIX_B])]
        if rng.random() < 0.45:
            s4.append(trig(rng))
        return s1 + s2 + s3 + s4 + [HALT]

    if fam == 3:
        # Dual-center beating moire circles: (cx+sin(t))^2 + cy^2 vs rad
        s1 = [LD_CX] + add_t_mod(rng, ("+1", "-1")) + [ST_A, MUL_A, ASR, ASR, ST_B]
        s2 = [LD_CY] + add_t_mod(rng, ("-1", "+1")) + [ST_A, MUL_A, ASR, ASR, rng.choice([ADD_B, SUB_B]), trig(rng), ST_B]
        s3 = wave_stage(rng, rng.choice([LD_RAD, LD_X, LD_Y]), ("2", "3", "4"), ("-1", "+1", "+2"), post_asr_prob=0.1) + [rng.choice([ADD_B, SUB_B, XOR_B, MIX_B]), HALT]
        return s1 + s2 + s3

    if fam == 4:
        # Amplitude-modulated laser grating: (sin(cx*k±t) * cos(cy*m±t))>>8 ^ wave
        s1 = wave_stage(rng, rng.choice([LD_CX, LD_X]), ("2", "3", "4"), ("+1", "-1", "+2"), post_asr_prob=0.0) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_CY, LD_Y]), ("2", "3", "4"), ("-1", "+1", "-2"), post_asr_prob=0.0) + [ST_B]
        s3 = [LD_A, MUL_B, HIB, SHL1, ST_A]
        s4 = wave_stage(rng, rng.choice([LD_RAD, LD_ANG, LD_X, LD_Y]), ("1", "2", "3"), ("+1", "-1"), post_asr_prob=0.0) + [rng.choice([XOR_A, ADD_A, SUB_A, MIX_A]), HALT]
        return s1 + s2 + s3 + s4

    # fam == 5: XOR_X / XOR_Y interference lattice with radial/angular lens
    s1 = wave_stage(rng, rng.choice([LD_RAD, LD_CX, LD_CY]), ("1", "2", "3"), ("+1", "-1", "+2"), post_asr_prob=0.0) + [ST_A]
    s2 = [LD_A, rng.choice([XOR_X, XOR_Y]), rng.choice([XOR_Y, XOR_X, ADD_T, SUB_T]), ST_B]
    s3 = wave_stage(rng, rng.choice([LD_ANG, LD_RAD, LD_X, LD_Y]), ("1", "2", "3"), ("-1", "+1"), post_asr_prob=0.0) + [rng.choice([MIX_B, ADD_B, SUB_B, XOR_B]), HALT]
    return s1 + s2 + s3


def gen_warp(rng: random.Random) -> List[int]:
    fam = rng.randrange(6)
    if fam == 0:
        # 2D domain warp: A=sin(x*k±t)>>1, B=cos(y*m±t)>>1, sin(rad + A - B) + cos(ang + B)
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3", "4"), ("+1", "-1", "+2"), post_asr_prob=0.6) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_Y, LD_CY]), ("2", "3", "4"), ("-1", "+1", "-2"), post_asr_prob=0.6) + [ST_B]
        s3 = [LD_RAD] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_A, SUB_A]), rng.choice([ADD_B, SUB_B]), trig(rng), ST_A]
        s4 = [rng.choice([LD_ANG, LD_X, LD_Y, LD_RAD])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_a(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 1:
        # Liquid feedback warp: A=sin(rad+t), B=cos(x+A-t), sin(y+B+A)
        s1 = wave_stage(rng, rng.choice([LD_RAD, LD_RINV]), ("1", "2", "3"), ("+1", "-1", "+2"), post_asr_prob=0.5) + [ST_A]
        s2 = [rng.choice([LD_X, LD_CX])] + scale_r0(rng, ("2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_Y, LD_CY])] + scale_r0(rng, ("2", "3")) + [rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("-1", "+1", "-2")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3

    if fam == 2:
        # Polar liquid lens warp: A=sin(ang*k±t), B=cos(rad*m+A±t), sin(x+B) + cos(y-A)
        s1 = wave_stage(rng, LD_ANG, ("1", "2", "3", "4"), ("+1", "-1", "+2", "-2"), post_asr_prob=0.5) + [ST_A]
        s2 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_X, LD_CX, LD_Y, LD_CY])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("+1", "-1", "0")) + [trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3

    if fam == 3:
        # Chromatic ripple warp: warped X/Y multiplied via MUL_B HIB
        s1 = [LD_RAD] + scale_r0(rng, ("1", "2", "3")) + add_t_mod(rng, ("+1", "-1", "+2")) + [trig(rng), ASR, ST_A]
        s2 = [rng.choice([LD_CX, LD_X]), rng.choice([ADD_A, SUB_A]), SHL1] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_CY, LD_Y]), rng.choice([SUB_A, ADD_A]), SHL1] + add_t_mod(rng, ("-1", "+1")) + [trig(rng), ST_A]
        s4 = [LD_A, MUL_B, HIB, SHL1, comb_b(rng), trig(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 4:
        # Double-folded aurora curtain warp
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("2", "3"), ("+1", "-1", "+2"), (ADD_Y, SUB_Y), post_asr_prob=0.5) + [ST_A]
        s2 = [rng.choice([LD_Y, LD_CY])] + scale_r0(rng, ("2", "3")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "-2")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_X, LD_RAD]), SHL1, rng.choice([ADD_B, SUB_B]), trig(rng), comb_a(rng), comb_b(rng), HALT]
        return s1 + s2 + s3

    # fam == 5: Hyperbolic warp lens (cx*cy>>2 warps radial phase)
    s1 = [LD_CX, ST_A, LD_CY, MUL_A, ASR, ASR, ST_A]
    s2 = [LD_RAD, rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1", "+2", "-2")) + [trig(rng), ST_B]
    s3 = [LD_ANG] + scale_r0(rng, ("1", "2", "3")) + [rng.choice([SUB_A, ADD_A])] + add_t_mod(rng, ("-1", "+1", "+2")) + [trig(rng), comb_b(rng), HALT]
    return s1 + s2 + s3


def gen_nebula(rng: random.Random) -> List[int]:
    fam = rng.randrange(6)
    if fam == 0:
        # Multi-octave fBm-like cosmic cloud: low-freq envelope * high-freq filament + radial glow
        s1 = wave_stage(rng, LD_CX, ("1", "2"), ("+1", "-1"), (ADD_CY, SUB_Y), post_asr_prob=0.3) + [ST_A]
        s2 = wave_stage(rng, LD_CY, ("1", "2"), ("-1", "+1"), (SUB_X, ADD_CX), post_asr_prob=0.3) + [ST_B]
        s3 = [LD_A, MUL_B, HIB, SHL1, ST_A]
        s4 = [LD_RAD, ASR, ADD_A] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_b(rng, (MIX_B, ADD_B, SUB_B)), HALT]
        return s1 + s2 + s3 + s4

    if fam == 1:
        # Soft layered solar nebula using MIX_A / MIX_B smoothing
        s1 = wave_stage(rng, rng.choice([LD_X, LD_CX]), ("1", "2"), ("+1", "-1"), (ADD_Y, SUB_Y), post_asr_prob=0.4) + [ST_A]
        s2 = wave_stage(rng, LD_RAD, ("1", "2"), ("-1", "+1"), post_asr_prob=0.4) + [comb_a(rng), ST_B]
        s3 = [LD_ANG] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_a(rng), comb_b(rng)]
        if rng.random() < 0.4:
            s3.append(trig(rng))
        return s1 + s2 + s3 + [HALT]

    if fam == 2:
        # Cosmic filament swirl: radial falloff + softly warped angular clouds
        s1 = wave_stage(rng, LD_ANG, ("1", "2"), ("+1", "-1"), post_asr_prob=0.5) + [ST_A]
        s2 = [rng.choice([LD_CX, LD_X])] + scale_r0(rng, ("1", "2")) + [rng.choice([ADD_A, SUB_A])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), ST_B]
        s3 = [rng.choice([LD_CY, LD_Y])] + scale_r0(rng, ("1", "2")) + [rng.choice([SUB_A, ADD_A])] + add_t_mod(rng, ("-1", "+1")) + [trig(rng), comb_b(rng), ST_A]
        s4 = [LD_RAD, ASR, rng.choice([ADD_A, SUB_A]), trig(rng), comb_b(rng), HALT]
        return s1 + s2 + s3 + s4

    if fam == 3:
        # Galactic core glow: RINV soft envelope blended with dual oblique clouds
        s1 = [LD_CX, rng.choice([ADD_CY, SUB_Y])] + scale_r0(rng, ("1", "2")) + add_t_mod(rng, ("+1", "-1")) + [trig(rng), ASR, ST_A]
        s2 = [LD_CX, rng.choice([SUB_Y, ADD_Y])] + scale_r0(rng, ("1", "2")) + add_t_mod(rng, ("-1", "+1")) + [trig(rng), ASR, ST_B]
        s3 = [LD_RINV, ASR, rng.choice([ADD_A, SUB_A]), rng.choice([ADD_B, SUB_B]), trig(rng), comb_a(rng), HALT]
        return s1 + s2 + s3

    if fam == 4:
        # Deep-space plasma cloud: 2-stage soft trig modulation + MIX_B
        s1 = wave_stage(rng, rng.choice([LD_CX, LD_X]), ("1", "2"), ("+1", "-1"), post_asr_prob=0.45) + [ST_A]
        s2 = wave_stage(rng, rng.choice([LD_CY, LD_Y]), ("1", "2"), ("-1", "+1"), post_asr_prob=0.45) + [ST_B]
        s3 = [LD_RAD, rng.choice([ADD_A, SUB_A]), rng.choice([SUB_B, ADD_B]), trig(rng), comb_a(rng), ST_A]
        s4 = [LD_A, rng.choice([ADD_B, SUB_B])] + add_t_mod(rng, ("+1", "-1")) + [trig(rng), comb_a(rng), HALT]
        return s1 + s2 + s3 + s4

    # fam == 5: Starburst aurora nebula: (sin(ang+t) * cos(rad-t))>>8 + soft x/y drift
    s1 = wave_stage(rng, LD_ANG, ("1", "2", "3"), ("+1", "-1"), post_asr_prob=0.0) + [ST_A]
    s2 = wave_stage(rng, LD_RAD, ("1", "2"), ("-1", "+1"), post_asr_prob=0.0) + [ST_B]
    s3 = [LD_A, MUL_B, HIB, SHL1, ST_A]
    s4 = wave_stage(rng, rng.choice([LD_X, LD_Y, LD_CX, LD_CY]), ("1", "2"), ("+1", "-1"), post_asr_prob=0.4) + [comb_a(rng), comb_b(rng), HALT]
    return s1 + s2 + s3 + s4


VIBE_GENS = (gen_plasma, gen_vortex, gen_tunnel, gen_moire, gen_warp, gen_nebula)


# =============================================================================
# Aesthetic & Animation Execution Quality Filter
# =============================================================================

def circular_diff_252(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Periodic color distance in the 252-color palette ring (indices 4..255)."""
    da = np.abs(a.astype(np.int16) - b.astype(np.int16))
    return np.minimum(da, 252 - da)


def evaluate_jit_quality(
    fast: FastJIT,
    prog: Sequence[int],
    vibe_id: int,
) -> Tuple[bool, Dict[str, float], np.ndarray]:
    """Execute prog at t=0, 16, 32 on FastJIT and check visual richness, smoothness & motion."""
    valid, gsu_len = check_jit_validity(prog)
    if not valid:
        return False, {"reason": -1.0}, np.zeros(VM_W * VM_H, dtype=np.uint8)

    fb0 = fast.render(prog, 0)
    fb16 = fast.render(prog, 16)
    fb32 = fast.render(prog, 32)

    uniq = int(np.unique(fb0).size)
    std0 = float(fb0.std())
    if uniq < 36 or std0 < 22.0:
        return False, {"uniq": float(uniq), "std": std0}, fb0

    # Spatial smoothness (2D neighbor circular diff)
    img0 = fb0.reshape(VM_H, VM_W)
    dx = circular_diff_252(img0[:, 1:], img0[:, :-1])
    dy = circular_diff_252(img0[1:, :], img0[:-1, :])
    mean_edge = 0.5 * (float(dx.mean()) + float(dy.mean()))
    active_edge = 0.5 * (float((dx >= 2).mean()) + float((dy >= 2).mean()))
    harsh_frac = 0.5 * (float((dx > 64).mean()) + float((dy > 64).mean()))

    # Allow crisp high-contrast edges for TUNNEL (2) & MOIRE (3), smoother for others
    max_edge = 44.0 if vibe_id in (2, 3) else 28.0
    max_harsh = 0.28 if vibe_id in (2, 3) else 0.14
    if mean_edge < 1.6 or mean_edge > max_edge or active_edge < 0.20 or harsh_frac > max_harsh:
        return False, {"edge": mean_edge, "harsh": harsh_frac}, fb0

    # True animated motion across t=0 -> 16 -> 32
    d01 = circular_diff_252(fb0, fb16)
    d12 = circular_diff_252(fb16, fb32)
    changed01 = float((fb0 != fb16).mean())
    changed12 = float((fb16 != fb32).mean())
    mean_d01 = float(d01.mean())
    mean_d12 = float(d12.mean())
    # Check non-trivial motion (not just static or tiny flicker)
    if changed01 < 0.45 or changed12 < 0.45 or mean_d01 < 9.0 or mean_d12 < 9.0:
        return False, {"changed01": changed01, "d01": mean_d01}, fb0

    metrics = {
        "uniq": float(uniq),
        "std": round(std0, 2),
        "edge": round(mean_edge, 2),
        "harsh": round(harsh_frac, 3),
        "changed01": round(changed01, 3),
        "d01": round(mean_d01, 2),
        "gsu_len": float(gsu_len),
    }
    return True, metrics, fb0


def render_preview_grid(
    fast: FastJIT,
    palettes: List[List[int]],
    samples_by_vibe: List[List[List[int]]],
    out_png: Path,
    cols: int = 4,
) -> None:
    scale = 2
    cw, ch = VM_W * scale, VM_H * scale
    pad = 10
    hdr_h = 28
    txt_h = 24
    W = pad + cols * (cw + pad)
    H = hdr_h + pad + N_VIBES * (ch + txt_h + pad)
    canvas = Image.new("RGB", (W, H), (8, 10, 16))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 8), "SJIT v1 Corpus Preview - 6 Prompts x 4 Raw SuperFX GSU-2 Shaders", fill=(248, 200, 72))

    for v in range(N_VIBES):
        y0 = hdr_h + pad + v * (ch + txt_h + pad)
        for c in range(cols):
            x0 = pad + c * (cw + pad)
            prog = samples_by_vibe[v][c]
            fb = fast.render(prog, 0)
            tile = fb_to_rgb_image(fb, palettes[v], scale=scale)
            canvas.paste(tile, (x0, y0))
            raw_len = len(emit_gsu2_bytes(prog))
            draw.text((x0 + 2, y0 + ch + 3), f"{VIBE_NAMES[v]} #{c+1} ({len(prog)}t/{raw_len}B)", fill=(240, 240, 248))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate execution-filtered SJIT v1 raw GSU-2 corpus")
    parser.add_argument("--per-vibe", type=int, default=3200, help="Target unique shaders per prompt")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "out" / "corpus.jsonl")
    parser.add_argument("--preview", type=Path, default=Path(__file__).parent / "out" / "corpus_preview.png")
    args = parser.parse_args()

    t0 = time.time()
    sin_lut = build_sin_lut()
    cos_lut = build_cos_lut(sin_lut)
    cmap = build_color_map()
    rad, ang, rinv = build_spatial_luts()
    palettes = build_palettes()
    fast = FastJIT(rad, ang, rinv, sin_lut, cos_lut, cmap)

    rng = random.Random(args.seed)
    records: List[Dict] = []
    seen_progs = set()
    seen_visuals = set()
    preview_by_vibe: List[List[List[int]]] = [[] for _ in range(N_VIBES)]

    for v in range(N_VIBES):
        gen_fn = VIBE_GENS[v]
        accepted = 0
        attempts = 0
        max_attempts = args.per_vibe * 25
        while accepted < args.per_vibe and attempts < max_attempts:
            attempts += 1
            prog = gen_fn(rng)
            if not (MIN_LEN <= len(prog) <= MAX_LEN):
                continue
            key = tuple(prog)
            if key in seen_progs:
                continue
            ok, metrics, fb0 = evaluate_jit_quality(fast, prog, v)
            if not ok:
                continue
            # Visual t=0 deduplication on downsampled 20x16 quantized grid to ensure true diversity
            thumb = (fb0.reshape(VM_H, VM_W)[::4, ::4] >> 3).tobytes()
            vhash = (v, hashlib.md5(thumb).digest())
            if vhash in seen_visuals:
                continue
            seen_progs.add(key)
            seen_visuals.add(vhash)
            accepted += 1
            records.append({
                "vibe": v,
                "prog": prog,
                "gsu_len": int(metrics["gsu_len"]),
            })
            if len(preview_by_vibe[v]) < 4 and accepted in (1, 100, 500, 1200):
                preview_by_vibe[v].append(prog)
        # Ensure 4 preview samples even for small --per-vibe
        if len(preview_by_vibe[v]) < 4:
            v_recs = [r["prog"] for r in records if r["vibe"] == v]
            for p in v_recs[:4]:
                if p not in preview_by_vibe[v]:
                    preview_by_vibe[v].append(p)
        print(
            f"[gen_corpus] {VIBE_NAMES[v]:<7s}: {accepted:4d}/{args.per_vibe} accepted "
            f"({attempts:6d} attempts, {100.0*accepted/max(1,attempts):.1f}% pass)"
        )

    rng.shuffle(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    render_preview_grid(fast, palettes, preview_by_vibe, args.preview, cols=4)
    lens = [len(r["prog"]) for r in records]
    gsu_lens = [r["gsu_len"] for r in records]
    print(
        f"[gen_corpus] Done in {time.time() - t0:.1f}s: {len(records):,} unique raw GSU-2 shaders -> {args.out}\n"
        f"             avg_toks={np.mean(lens):.1f} (min={min(lens)}, max={max(lens)}), "
        f"avg_gsu2_bytes={np.mean(gsu_lens):.1f} B (max={max(gsu_lens)} B <= 162 B)"
    )


if __name__ == "__main__":
    main()
