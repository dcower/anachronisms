"""Bit-Exact Pure-Integer Reference for GMIX v1 (SUPER FX2 // AI GAME MIXER).

Implements every equation from snes-game-mixer/ml/SPEC.md bit-for-bit:
  - Engine A: 3-layer pure-integer 1.58-bit MinGRU LLM (L=3, D=96, D_ff=96, V=127, M_out=104)
  - AI Art Forge: 36 modular 16x16 2bpp pixel-art parts + BGR555 palette fusion
    + single-pass auto-outline + exact 512 B SNES 4bpp OBJ planar tile packer
  - Engine B: 60 FPS deterministic Q8.8 multi-mechanic runtime (pipes, bricks,
    traffic, aliens, meteors, drones, bouncing energy ball, glowing neon trail,
    lasers, shield, pickups, 4 twists)
  - GMIX v1 single-bank ($41) binary packer/unpacker (54,920 B = 0xD688)
  - Headless smart-bot playtester, multi-game fusion verifier, RGB renderer,
    and synthetic golden exporter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

# ---------------------------------------------------------------------------
# GMIX v1 Constants & Offsets
# ---------------------------------------------------------------------------

MAGIC = b"GMIX"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
M_OUT = 104
N_GAMES = 6
N_GAME_C = 7   # 0=NONE, 1..6=SPACE..ASTEROID
N_TWISTS = 4
N_PROMPTS = N_GAMES * N_GAMES * N_GAME_C * N_TWISTS  # 1,008
VOCAB_SIZE = M_OUT + N_GAMES + N_GAMES + N_GAME_C + N_TWISTS  # 127

TOP_K = 8
MIN_LEN = 28
MAX_LEN = 56
N_ART_PARTS = 36

TOK_A_BASE = 104      # 104..109
TOK_B_BASE = 110      # 110..115
TOK_C_BASE = 116      # 116..122 (0=NONE, 1..6=SPACE..ASTEROID)
TOK_T_BASE = 123      # 123..126

OP_ART_DONE = 60
OP_HALT = 102
OP_NOP = 103

OFF_HEADER = 0x0000
OFF_OOD_MASK = 0x0040       # 126 B (1,008 bits)
OFF_OOD_SHOWCASE = 0x00C0   # 64 B (16 x 4 bytes)
OFF_LUTS = 0x0100           # 1,024 B (4 x 256 B)
OFF_PALS = 0x0500           # 144 B (BG_RAMP 96 B + OBJ_RAMP 48 B)
OFF_ART_PARTS = 0x0600      # 2,304 B (36 x 64 B)
OFF_EMB = 0x1000            # 12,192 B (127 x 96 int8)
OFF_LAYERS = 0x3FA0         # 36,030 B (3 x 12,010 B)
OFF_LM_HEAD = 0xCC5E        # 2,602 B (104 x 96 ternary block)
TOTAL_BYTES = 0xD688        # 54,920 B

GAME_NAMES = ["SPACE", "FLAPPY", "BRICK", "SNAKE", "FROGGER", "ASTEROID"]
GAME_C_NAMES = ["NONE"] + GAME_NAMES
TWIST_NAMES = ["CLASSIC", "LOW-GRAV", "TURBO", "CHAOS"]

# Opcode names (0..103)
OP_NAMES: List[str] = [
    # 0..5
    "PAL_A_SPACE", "PAL_A_FLAPPY", "PAL_A_BRICK", "PAL_A_SNAKE", "PAL_A_FROG", "PAL_A_ASTRO",
    # 6..11
    "PAL_B_SPACE", "PAL_B_FLAPPY", "PAL_B_BRICK", "PAL_B_SNAKE", "PAL_B_FROG", "PAL_B_ASTRO",
    # 12..15
    "FORGE_HERO", "FORGE_ENEMY", "FORGE_HAZARD", "FORGE_PICKUP",
    # 16..19
    "RAMP_A", "RAMP_B", "RAMP_BLEND", "RAMP_HOT",
    # 20..25 (ART_PARTS 0..5)
    "H_SHIP", "H_BIRD", "H_PADDLE", "H_VIPER", "H_FROG", "H_DELTA",
    # 26..31 (ART_PARTS 6..11)
    "A_WINGS", "A_BEAK", "A_BUMPER", "A_FANGS", "A_LEGS", "A_THRUST",
    # 32..39 (ART_PARTS 12..19)
    "E_ALIEN", "E_PIPE", "E_BRICK", "E_CAR", "E_METEOR", "E_DRONE", "E_TURRET", "E_SPIKES",
    # 40..45 (ART_PARTS 20..25)
    "Z_PIPE", "Z_BRICK", "Z_CAR", "Z_ROCK", "Z_LASER", "Z_NEON",
    # 46..51 (ART_PARTS 26..31)
    "P_APPLE", "P_STAR", "P_RING", "P_GEM", "P_LILY", "P_COIN",
    # 52..55 (ART_PARTS 32..35)
    "P_HALO", "P_SPARK", "Z_SHIELD", "Z_CROWN",
    # 56..59
    "BG_STARS", "BG_SKY", "BG_GRID", "BG_HIGHWAY",
    # 60
    "ART_DONE",
    # 61..65
    "MOVE_FLAP", "MOVE_HORIZ", "MOVE_FREE4", "MOVE_LANE_HOP", "MOVE_DRIFT",
    # 66..68
    "SPD_SLOW", "SPD_MED", "SPD_FAST",
    # 69..73
    "TOOL_LASER_UP", "TOOL_LASER_FWD", "TOOL_BALL", "TOOL_TRAIL", "TOOL_SHIELD",
    # 74..76
    "WORLD_PIPES", "WORLD_BRICKS", "WORLD_TRAFFIC",
    # 77..80
    "ENEMY_NONE", "ENEMY_ALIENS", "ENEMY_METEORS", "ENEMY_DRONES",
    # 81..83
    "EFIRE_NONE", "EFIRE_DOWN", "EFIRE_AIM",
    # 84..86
    "RATE_SLOW", "RATE_MED", "RATE_FAST",
    # 87..89
    "PICKUP_NONE", "PICKUP_DRIFT", "PICKUP_ARENA",
    # 90..93
    "SCORE_KILL", "SCORE_GATE", "SCORE_BRICK", "SCORE_PICKUP",
    # 94..95
    "GOAL_12", "GOAL_20",
    # 96..97
    "HP_3", "HP_5",
    # 98..101
    "TWIST_CLASSIC", "TWIST_LOWGRAV", "TWIST_TURBO", "TWIST_CHAOS",
    # 102..103
    "HALT", "NOP",
]
assert len(OP_NAMES) == M_OUT
OP_BY_NAME: Dict[str, int] = {name: i for i, name in enumerate(OP_NAMES)}

# SNES Joypad Bitmask ($4218)
BTN_R = 0x0010
BTN_L = 0x0020
BTN_X = 0x0040
BTN_A = 0x0080
BTN_RIGHT = 0x0100
BTN_LEFT = 0x0200
BTN_DOWN = 0x0400
BTN_UP = 0x0800
BTN_START = 0x1000
BTN_SELECT = 0x2000
BTN_Y = 0x4000
BTN_B = 0x8000

# Playfield Q8.8 Bounds
X_MIN = 8 << 8
X_MAX = 232 << 8
Y_MIN = 24 << 8
Y_MAX = 192 << 8

# Engine B Lookup Tables (Zero-Mul, Zero-Div)
HERO_SPD = (
    (0x01A0, 0x01A0, 0x0240, 0x01E0),  # SLOW
    (0x0240, 0x0240, 0x0300, 0x0280),  # MED
    (0x02E0, 0x02E0, 0x03C0, 0x0340),  # FAST
)
FLAP_GRAV = (0x002C, 0x0018, 0x0038, 0x0030)
FLAP_VEL = (-0x03E0, -0x02E0, -0x0480, -0x0420)
PIPE_SPD = (0x0120, 0x0100, 0x01A0, 0x0160)
PIPE_GAP = (64, 72, 60, 58)
BALL_SPD = (0x01B0, 0x0140, 0x0250, 0x0200)
CAR_SPD = (0x0140, 0x0110, 0x01E0, 0x01A0)
CAR_SPD_F = (0x01C0, 0x0170, 0x0280, 0x0240)
RATE_INT = (
    (68, 72, 50, 48),  # SLOW
    (48, 52, 36, 34),  # MED
    (34, 38, 26, 24),  # FAST
)
SHOT_CD = (10, 10, 8, 8)
EFIRE_CD = (72, 76, 56, 44)
BRICK_X = (32, 76, 120, 164, 208)
BRICK_Y = (34, 56)
LANE_Y = (88, 124, 160)

# ---------------------------------------------------------------------------
# Strict Zero-Leakage OOD Split (656 / 1,008 Mashups Held Out!)
# ---------------------------------------------------------------------------

# 12 Complete 2-Game Held-Out (A, B) Pairs (exact 2 per A, 1..3 per B)
OOD_PAIRS_2G: List[Tuple[int, int]] = [
    (1, 0),  # FLAPPY + SPACE
    (3, 4),  # SNAKE + FROGGER
    (2, 0),  # BRICK + SPACE
    (1, 2),  # FLAPPY + BRICK
    (0, 3),  # SPACE + SNAKE
    (2, 3),  # BRICK + SNAKE
    (4, 0),  # FROGGER + SPACE
    (5, 2),  # ASTEROID + BRICK
    (3, 1),  # SNAKE + FLAPPY
    (4, 2),  # FROGGER + BRICK
    (5, 1),  # ASTEROID + FLAPPY
    (0, 5),  # SPACE + ASTEROID
]
OOD_PAIRS_2G_SET = set(OOD_PAIRS_2G)

# Curated Headline OOD Showcase (16 x (game_a, game_b, game_c, twist))
OOD_SHOWCASE: List[Tuple[int, int, int, int]] = [
    (1, 0, 0, 0),  # FLAPPY + SPACE (CLASSIC)
    (1, 0, 3, 2),  # FLAPPY + SPACE + BRICK (TURBO)
    (3, 4, 0, 0),  # SNAKE + FROGGER (CLASSIC)
    (3, 4, 1, 3),  # SNAKE + FROGGER + SPACE (CHAOS)
    (2, 0, 0, 0),  # BRICK + SPACE (CLASSIC)
    (2, 5, 2, 1),  # BRICK + ASTEROID + FLAPPY (LOW-GRAV)
    (1, 2, 0, 0),  # FLAPPY + BRICK (CLASSIC)
    (0, 3, 5, 0),  # SPACE + SNAKE + FROGGER (CLASSIC)
    (0, 3, 0, 2),  # SPACE + SNAKE (TURBO)
    (2, 3, 0, 0),  # BRICK + SNAKE (CLASSIC)
    (4, 0, 0, 0),  # FROGGER + SPACE (CLASSIC)
    (5, 2, 0, 1),  # ASTEROID + BRICK (LOW-GRAV)
    (3, 1, 0, 0),  # SNAKE + FLAPPY (CLASSIC)
    (4, 2, 0, 2),  # FROGGER + BRICK (TURBO)
    (5, 1, 0, 0),  # ASTEROID + FLAPPY (CLASSIC)
    (0, 5, 0, 3),  # SPACE + ASTEROID (CHAOS)
]


def prompt_index(game_a: int, game_b: int, game_c: int, twist: int) -> int:
    return ((game_a * N_GAMES + game_b) * N_GAME_C + game_c) * N_TWISTS + twist


def decode_prompt_index(idx: int) -> Tuple[int, int, int, int]:
    twist = idx % N_TWISTS
    idx //= N_TWISTS
    game_c = idx % N_GAME_C
    idx //= N_GAME_C
    game_b = idx % N_GAMES
    game_a = idx // N_GAMES
    return game_a, game_b, game_c, twist


def format_mashup(game_a: int, game_b: int, game_c: int, twist: int) -> str:
    base = f"{GAME_NAMES[game_a]}+{GAME_NAMES[game_b]}"
    if game_c > 0:
        base += f"+{GAME_C_NAMES[game_c]}"
    return f"{base} [{TWIST_NAMES[twist]}]"


def build_ood_sets() -> Tuple[set, set]:
    """Return (train_triples, ood_triples) over all 6*6*7 = 252 (a, b, c) triples.

    - 2-game (c == 0): 12 OOD pairs (48 mashups), 24 TRAIN pairs (96 mashups).
    - 3-game (c in 1..6): 152 OOD triples (608 mashups, 70.4%), 64 TRAIN triples (256 mashups).
      Every triple with (a, b) in OOD_PAIRS_2G is held out (72 triples), PLUS 80 additional
      triples from the remaining 144 (always holding out headline triples like
      BRICK+ASTEROID+FLAPPY), while guaranteeing every c in 1..6 has 10-11 diverse TRAIN triples
      covering all 6 game_a and all 6 game_b roles.
    Total: 352 TRAIN mashups, 656 STRICTLY HELD-OUT [OOD] mashups (65.1% OOD!).
    """
    train_triples = set()
    ood_triples = set()

    # 2-game split (c == 0)
    for a in range(N_GAMES):
        for b in range(N_GAMES):
            if (a, b) in OOD_PAIRS_2G_SET:
                ood_triples.add((a, b, 0))
            else:
                train_triples.add((a, b, 0))

    # 3-game split (c in 1..6)
    forced_ood_3g = {(2, 5, 2)}  # BRICK + ASTEROID + FLAPPY
    cand_3g: List[Tuple[int, int, int]] = []
    for a in range(N_GAMES):
        for b in range(N_GAMES):
            for c in range(1, N_GAME_C):
                if (a, b) in OOD_PAIRS_2G_SET or (a, b, c) in forced_ood_3g:
                    ood_triples.add((a, b, c))
                else:
                    cand_3g.append((a, b, c))

    # Select 64 balanced training 3-game triples across all (a, b, c) deterministically
    rng = random.Random(20261206)
    by_c: Dict[int, List[Tuple[int, int, int]]] = {c: [] for c in range(1, N_GAME_C)}
    for t in cand_3g:
        by_c[t[2]].append(t)

    # Target 10 or 11 train triples per c (4*11 + 2*10 = 64)
    chosen_3g = set()
    for c in range(1, N_GAME_C):
        pool = list(by_c[c])
        rng.shuffle(pool)
        target_n = 11 if c <= 4 else 10
        # Greedy coverage of distinct a and b values first
        seen_a = set()
        seen_b = set()
        picked: List[Tuple[int, int, int]] = []
        for t in pool:
            if len(picked) >= target_n:
                break
            if t[0] not in seen_a or t[1] not in seen_b:
                picked.append(t)
                seen_a.add(t[0])
                seen_b.add(t[1])
        for t in pool:
            if len(picked) >= target_n:
                break
            if t not in picked:
                picked.append(t)
        chosen_3g.update(picked)

    for t in cand_3g:
        if t in chosen_3g:
            train_triples.add(t)
        else:
            ood_triples.add(t)

    assert len(train_triples) + len(ood_triples) == N_GAMES * N_GAMES * N_GAME_C
    assert len(train_triples & ood_triples) == 0
    for a, b, c, _tw in OOD_SHOWCASE:
        assert (a, b, c) in ood_triples, f"Showcase {(a, b, c)} must be OOD!"
    return train_triples, ood_triples


TRAIN_TRIPLES, OOD_TRIPLES = build_ood_sets()


def build_ood_mask() -> List[int]:
    mask = [0] * 126
    for a, b, c in OOD_TRIPLES:
        for tw in range(N_TWISTS):
            pidx = prompt_index(a, b, c, tw)
            mask[pidx >> 3] |= 1 << (pidx & 7)
    return mask


def is_ood_prompt(mask: Sequence[int], pidx: int) -> bool:
    return bool((mask[pidx >> 3] >> (pidx & 7)) & 1)


# ---------------------------------------------------------------------------
# Integer Helpers & CRC-16/CCITT
# ---------------------------------------------------------------------------

def to_u16(x: int) -> int:
    return x & 0xFFFF


def to_i16(x: int) -> int:
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


def clamp_i8(x: int) -> int:
    if x < -127:
        return -127
    if x > 127:
        return 127
    return x


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def lfsr_step(rng: int) -> int:
    lsb = rng & 1
    rng >>= 1
    if lsb:
        rng ^= 0xB400
    return rng & 0xFFFF


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    r5 = (r * 31 + 127) // 255
    g5 = (g * 31 + 127) // 255
    b5 = (b * 31 + 127) // 255
    return (b5 << 10) | (g5 << 5) | r5


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r5 = c & 0x1F
    g5 = (c >> 5) & 0x1F
    b5 = (c >> 10) & 0x1F
    return (
        (r5 << 3) | (r5 >> 2),
        (g5 << 3) | (g5 >> 2),
        (b5 << 3) | (b5 >> 2),
    )


def blend_bgr555(c1: int, c2: int) -> int:
    return ((c1 & 0x7BDE) >> 1) + ((c2 & 0x7BDE) >> 1)


# ---------------------------------------------------------------------------
# Shared LUTs & 6 Game Palette Ramps
# ---------------------------------------------------------------------------

def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float = 0.70) -> List[int]:
    lut = [int(round(31.0 * math.exp(-d / (16.0 * temp)))) for d in range(256)]
    lut[0] = 31
    return lut


def build_sin_lut() -> List[int]:
    return [int(round(127.0 * math.sin(2.0 * math.pi * i / 256.0))) for i in range(256)]


def build_pal_ramps() -> Tuple[List[List[int]], List[List[int]]]:
    """Build 6 vivid SNES BGR555 palettes: BG_RAMP[6][8] and OBJ_RAMP[6][4]."""
    bg_rgb = [
        # 0: SPACE (deep cosmic navy -> electric indigo starlight)
        [(8, 10, 28), (14, 18, 48), (22, 30, 76), (34, 52, 112), (48, 86, 152), (80, 136, 198), (138, 198, 240), (220, 244, 255)],
        # 1: FLAPPY (twilight sky blue -> warm sunset clouds)
        [(16, 26, 54), (24, 44, 86), (36, 68, 122), (52, 102, 156), (76, 144, 184), (124, 184, 198), (192, 212, 180), (248, 224, 152)],
        # 2: BRICK (synthwave royal plum -> magenta neon grid)
        [(20, 8, 34), (36, 14, 58), (58, 22, 88), (88, 32, 122), (128, 46, 156), (176, 72, 188), (224, 118, 216), (255, 192, 244)],
        # 3: SNAKE (matrix obsidian -> cyber emerald grid)
        [(6, 20, 14), (10, 34, 24), (16, 54, 36), (24, 82, 52), (36, 120, 72), (62, 168, 96), (112, 218, 132), (196, 255, 204)],
        # 4: FROGGER (midnight asphalt -> teal highway lines)
        [(14, 16, 22), (24, 28, 38), (38, 46, 58), (54, 68, 82), (76, 98, 110), (110, 142, 144), (176, 194, 142), (248, 226, 128)],
        # 5: ASTEROID (deep obsidian slate -> steel nebula)
        [(12, 14, 20), (22, 26, 36), (38, 44, 60), (58, 68, 88), (86, 100, 126), (124, 142, 168), (176, 194, 216), (232, 242, 255)],
    ]
    obj_rgb = [
        # [shadow, mid, bright, hot_accent]
        [(24, 96, 184),  (48, 178, 248), (156, 238, 255), (255, 108, 48)],   # 0: SPACE (cyan / plasma orange)
        [(184, 108, 16), (248, 188, 32), (255, 240, 128), (248, 84, 32)],    # 1: FLAPPY (golden bird / orange beak)
        [(168, 24, 96),  (240, 56, 148), (255, 152, 212), (48, 232, 248)],   # 2: BRICK (magenta ruby / neon cyan)
        [(16, 128, 48),  (48, 224, 96),  (164, 255, 168), (248, 48, 64)],    # 3: SNAKE (neon emerald / apple red)
        [(40, 144, 32),  (104, 220, 56), (200, 255, 120), (255, 208, 32)],   # 4: FROGGER (frog green / taxi gold)
        [(76, 92, 120),  (148, 176, 212),(228, 240, 255), (255, 128, 40)],   # 5: ASTEROID (silver steel / molten orange)
    ]
    bg_ramps = [[rgb888_to_bgr555(*c) for c in row] for row in bg_rgb]
    obj_ramps = [[rgb888_to_bgr555(*c) for c in row] for row in obj_rgb]
    return bg_ramps, obj_ramps


def fuse_palettes(
    pal_a: int,
    pal_b: int,
    bg_ramps: Sequence[Sequence[int]],
    obj_ramps: Sequence[Sequence[int]],
) -> Tuple[List[int], List[int]]:
    pa = pal_a % N_GAMES
    pb = pal_b % N_GAMES
    bg_pal = list(bg_ramps[pa][:8]) + list(bg_ramps[pb][:8])
    ra = obj_ramps[pa]
    rb = obj_ramps[pb]
    obj_pal = [
        0x0000,
        0x0842,
        ra[0], ra[1], ra[2],
        rb[0], rb[1], rb[2],
        blend_bgr555(ra[0], rb[0]),
        blend_bgr555(ra[1], rb[1]),
        blend_bgr555(ra[2], rb[2]),
        ra[3], rb[3], blend_bgr555(rb[3], 0x7FFF),
        0x5EFB,
        0x7FFF,
    ]
    return bg_pal, obj_pal


# ---------------------------------------------------------------------------
# 36 Hand-Crafted 16x16 2bpp Modular Pixel-Art Parts (1993 SNES Quality!)
# ---------------------------------------------------------------------------

ART_PARTS_ASCII: List[Tuple[str, List[str]]] = [
    # --- 0..5: Hero Base Bodies (centered, leave outer margins for attachments!) ---
    ("H_SHIP", [
        "................",
        ".......33.......",
        "......2332......",
        "......2332......",
        ".....123321.....",
        ".....123321.....",
        "....12233221....",
        "....12333321....",
        "....12233221....",
        "....11222211....",
        ".....122221.....",
        ".....112211.....",
        "......1..1......",
        "................",
        "................",
        "................",
    ]),
    ("H_BIRD", [
        "................",
        "................",
        "................",
        ".....122221.....",
        "....12233221....",
        "...1223333221...",
        "...1222331321...",
        "...1222331321...",
        "...1222222221...",
        "....12222221....",
        ".....112211.....",
        "......1111......",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("H_PADDLE", [
        "................",
        "................",
        "................",
        "................",
        "................",
        "...1222222221...",
        "..123333333321..",
        "..123322223321..",
        "..122222222221..",
        "..111122221111..",
        "...1111111111...",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("H_VIPER", [
        "................",
        "................",
        ".....122221.....",
        "....12333321....",
        "...1231221321...",
        "...1233223321...",
        "...1222332221...",
        "....12233221....",
        "....12222221....",
        ".....123321.....",
        ".....112211.....",
        "......1221......",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("H_FROG", [
        "................",
        "................",
        "....122..221....",
        "...1231..1321...",
        "...1222222221...",
        "...1233223321...",
        "...1222222221...",
        "...1223333221...",
        "....12233221....",
        "....12222221....",
        ".....112211.....",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("H_DELTA", [
        "................",
        ".......22.......",
        "......2332......",
        ".....123321.....",
        ".....123321.....",
        "....12233221....",
        "....12322321....",
        "...1222332221...",
        "...1223333221...",
        "...1122222211...",
        "....11122111....",
        ".....11..11.....",
        "................",
        "................",
        "................",
        "................",
    ]),

    # --- 6..11: Hero Fused Attachments (wrap AROUND base body!) ---
    ("A_WINGS", [
        "................",
        "................",
        "................",
        "................",
        "...3........3...",
        "..23........32..",
        "..221......122..",
        ".1222......2221.",
        ".1232......2321.",
        ".1221......1221.",
        ".111........111.",
        "..1..........1..",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("A_BEAK", [
        "................",
        "......233.......",
        ".....1232.......",
        "................",
        "................",
        "................",
        "...........233..",
        "..23......23332.",
        ".1232.....12221.",
        "..121......111..",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("A_BUMPER", [
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        ".23..........32.",
        ".22..........22.",
        ".12333333333321.",
        "..122222222221..",
        "...1111111111...",
        "................",
        "................",
    ]),
    ("A_FANGS", [
        "................",
        "......2332......",
        ".......22.......",
        "................",
        "................",
        "............23..",
        "..3..........32.",
        ".23..........23.",
        ".12..........12.",
        "..1..........1..",
        ".....3....3.....",
        ".....2....2.....",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("A_LEGS", [
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "..2..........2..",
        ".122........221.",
        ".1232......2321.",
        ".122........221.",
        ".1.2........2.1.",
        ".11..........11.",
        "................",
        "................",
    ]),
    ("A_THRUST", [
        "................",
        "................",
        "...3........3...",
        "..23........32..",
        "..12........21..",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        ".....23..32.....",
        ".....33..33.....",
        ".....2....2.....",
        "......1..1......",
        "................",
    ]),

    # --- 12..19: Enemy Bases & Fused Overlays ---
    ("E_ALIEN", [
        "................",
        "................",
        "...2........2...",
        "....2......2....",
        "...1222222221...",
        "..122322223221..",
        "..123322223321..",
        ".12222222222221.",
        ".12122222222121.",
        ".1212......2121.",
        "...122....221...",
        "....11....11....",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_PIPE", [
        "................",
        "................",
        "..122333322221..",
        "..123332222111..",
        "..122222222111..",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "..122333322221..",
        "..111111111111..",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_BRICK", [
        "................",
        "................",
        "................",
        ".33333333333332.",
        ".32222222222221.",
        ".32333333333221.",
        ".32322222221221.",
        ".32322222221221.",
        ".32311111111221.",
        ".32222222222221.",
        ".21111111111111.",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_CAR", [
        "................",
        "................",
        "................",
        "....11....11....",
        "..122222222221..",
        ".12332233322321.",
        ".12222333322221.",
        ".12222333322221.",
        ".12332233322321.",
        "..122222222221..",
        "....11....11....",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_METEOR", [
        "................",
        "................",
        ".....12221......",
        "...122332221....",
        "..12332221221...",
        "..122211222221..",
        ".1222112223221..",
        ".1222222222221..",
        "..12122221121...",
        "..12222211221...",
        "...112222211....",
        ".....11211......",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_DRONE", [
        "................",
        "................",
        ".....122221.....",
        "...1223333221...",
        "..123222222321..",
        "..122233332221..",
        "..122332233221..",
        "..122332233221..",
        "..122233332221..",
        "..123222222321..",
        "...1223333221...",
        ".....122221.....",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("E_TURRET", [
        "................",
        "......3..3......",
        "......2..2......",
        "......1..1......",
        "................",
        "................",
        "......3333......",
        "......3223......",
        "......3333......",
        "................",
        "................",
        "......1..1......",
        "......2..2......",
        "......3..3......",
        "................",
        "................",
    ]),
    ("E_SPIKES", [
        "................",
        ".3............3.",
        "..2....33....2..",
        "................",
        "................",
        "................",
        ".3............3.",
        ".2............2.",
        ".2............2.",
        ".3............3.",
        "................",
        "................",
        "................",
        "..2....33....2..",
        ".3............3.",
        "................",
    ]),

    # --- 20..25: Hazard / Obstacle Bases & Fused Overlays ---
    ("Z_PIPE", [
        "..122333322211..",
        "..123332222111..",
        "..122222222111..",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "...1233222111...",
        "..122333322211..",
        "..123332222111..",
        "..111111111111..",
    ]),
    ("Z_BRICK", [
        "................",
        "................",
        ".33333333333332.",
        ".32222222222221.",
        ".32233333333221.",
        ".32232222221221.",
        ".32232333321221.",
        ".32232333321221.",
        ".32232222221221.",
        ".32211111111221.",
        ".32222222222221.",
        ".21111111111111.",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("Z_CAR", [
        "................",
        "................",
        "................",
        "...11......11...",
        ".12222222222221.",
        ".12322333322331.",
        ".12223333332221.",
        ".12223333332221.",
        ".12322333322331.",
        ".12222222222221.",
        "...11......11...",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("Z_ROCK", [
        "................",
        "....1222221.....",
        "..12233322221...",
        ".1233222212221..",
        ".12221122222221.",
        ".12211222332221.",
        ".12222222322221.",
        ".12222222221121.",
        ".12122222211221.",
        "..122222222221..",
        "..11222222211...",
        "....1122211.....",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("Z_LASER", [
        "................",
        "................",
        "................",
        "................",
        "................",
        ".32..........23.",
        ".332........233.",
        ".33322333322333.",
        ".33322333322333.",
        ".332........233.",
        ".32..........23.",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("Z_NEON", [
        "................",
        "..33........33..",
        "..3..........3..",
        "................",
        "................",
        "......3..3......",
        ".....3....3.....",
        "................",
        "................",
        ".....3....3.....",
        "......3..3......",
        "................",
        "................",
        "..3..........3..",
        "..33........33..",
        "................",
    ]),

    # --- 26..31: Pickup Bases ---
    ("P_APPLE", [
        "................",
        ".......33.......",
        "......32........",
        "....122..221....",
        "...1233222221...",
        "..123322222221..",
        "..123222222221..",
        "..122222222221..",
        "..122222222221..",
        "...1222222221...",
        "...1222222221...",
        "....12222221....",
        ".....112211.....",
        "................",
        "................",
        "................",
    ]),
    ("P_STAR", [
        "................",
        ".......33.......",
        "......2332......",
        "......2332......",
        "..222233332222..",
        "...1233333321...",
        "....12333321....",
        ".....233332.....",
        "....12333321....",
        "....12322321....",
        "...1221..1221...",
        "...11......11...",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("P_RING", [
        "................",
        "................",
        ".....123321.....",
        "...1233333321...",
        "..12332..23321..",
        "..1232....2321..",
        "..123......321..",
        "..123......321..",
        "..1232....2321..",
        "..12332..23321..",
        "...1233333321...",
        ".....122221.....",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("P_GEM", [
        "................",
        "................",
        ".......33.......",
        "......2332......",
        ".....233332.....",
        "....12333321....",
        "...1233333321...",
        "...1223333221...",
        "....12233221....",
        ".....122221.....",
        "......1221......",
        ".......11.......",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("P_LILY", [
        "................",
        "................",
        ".....122221.....",
        "...1223333221...",
        "..122332233221..",
        "..12222..22221..",
        "..1222....2221..",
        "..122222222221..",
        "..122332233221..",
        "...1223333221...",
        ".....122221.....",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("P_COIN", [
        "................",
        "................",
        ".....123321.....",
        "...1233333321...",
        "..123322223321..",
        "..123223322321..",
        "..123223322321..",
        "..123223322321..",
        "..123223322321..",
        "..123322223321..",
        "...1233333321...",
        ".....122221.....",
        "................",
        "................",
        "................",
        "................",
    ]),

    # --- 32..35: Extra Fused Accents ---
    ("P_HALO", [
        "................",
        "....33333333....",
        "..3..........3..",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "..3..........3..",
        "....33333333....",
        "................",
    ]),
    ("P_SPARK", [
        "................",
        "..3..........3..",
        ".333........333.",
        "..3..........3..",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "..3..........3..",
        ".333........333.",
        "..3..........3..",
        "................",
    ]),
    ("Z_SHIELD", [
        "................",
        "....33333333....",
        "..332222222233..",
        ".32..........23.",
        ".3............3.",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        ".3............3.",
        ".32..........23.",
        "..332222222233..",
        "....33333333....",
        "................",
    ]),
    ("Z_CROWN", [
        "................",
        "....3..33..3....",
        "....32.33.23....",
        "....23333332....",
        ".....222222.....",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
]
assert len(ART_PARTS_ASCII) == N_ART_PARTS


def pack_art_part_2bpp(grid: Sequence[str]) -> bytes:
    assert len(grid) == 16
    out = bytearray(64)
    ch_map = {".": 0, "1": 1, "2": 2, "3": 3}
    for y in range(16):
        row = grid[y]
        assert len(row) == 16
        for x in range(16):
            v = ch_map[row[x]]
            out[y * 4 + (x >> 2)] |= v << ((x & 3) << 1)
    return bytes(out)


def build_art_parts() -> List[bytes]:
    return [pack_art_part_2bpp(grid) for _name, grid in ART_PARTS_ASCII]


# ---------------------------------------------------------------------------
# Engine A: Pure-Integer 1.58-Bit MinGRU & GMIX v1 Binary Model
# ---------------------------------------------------------------------------

def pack_ternary_weights(w: Sequence[Sequence[int]]) -> bytes:
    out = bytearray()
    for row in w:
        assert len(row) % 4 == 0
        for i in range(0, len(row), 4):
            b = 0
            for k in range(4):
                v = row[i + k]
                code = 1 if v > 0 else (2 if v < 0 else 0)
                b |= code << (2 * k)
            out.append(b)
    return bytes(out)


def unpack_ternary_weights(raw: bytes, rows: int, cols: int) -> List[List[int]]:
    row_bytes = cols // 4
    w: List[List[int]] = []
    pos = 0
    for _ in range(rows):
        row: List[int] = []
        for _ in range(row_bytes):
            b = raw[pos]
            pos += 1
            for k in range(4):
                code = (b >> (2 * k)) & 3
                row.append(1 if code == 1 else (-1 if code == 2 else 0))
        w.append(row)
    return w


@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]
    bias: List[int]
    mult_q15: int

    def pack(self) -> bytes:
        wb = pack_ternary_weights(self.weights)
        bb = struct.pack(f"<{self.rows}b", *[clamp_i8(x) for x in self.bias])
        mb = struct.pack("<H", self.mult_q15 & 0x7FFF)
        return wb + bb + mb

    @classmethod
    def unpack(cls, raw: bytes, offset: int, rows: int, cols: int) -> Tuple["TernaryBlock", int]:
        w_sz = rows * (cols // 4)
        w = unpack_ternary_weights(raw[offset : offset + w_sz], rows, cols)
        offset += w_sz
        bias = list(struct.unpack(f"<{rows}b", raw[offset : offset + rows]))
        offset += rows
        (mult_q15,) = struct.unpack("<H", raw[offset : offset + 2])
        offset += 2
        return cls(rows=rows, cols=cols, weights=w, bias=bias, mult_q15=mult_q15), offset

    def matvec(self, vec: Sequence[int]) -> List[int]:
        out: List[int] = []
        m = self.mult_q15
        for r in range(self.rows):
            row = self.weights[r]
            acc = 0
            for k in range(self.cols):
                w = row[k]
                if w == 1:
                    acc += vec[k]
                elif w == -1:
                    acc -= vec[k]
            val = (acc * m) >> 15
            out.append(clamp_i8(val + self.bias[r]))
        return out


@dataclass
class LayerBlocks:
    w_z: TernaryBlock
    w_h: TernaryBlock
    w_o: TernaryBlock
    w_up: TernaryBlock
    w_dn: TernaryBlock

    def pack(self) -> bytes:
        return self.w_z.pack() + self.w_h.pack() + self.w_o.pack() + self.w_up.pack() + self.w_dn.pack()

    @classmethod
    def unpack(cls, raw: bytes, offset: int) -> Tuple["LayerBlocks", int]:
        w_z, offset = TernaryBlock.unpack(raw, offset, D_MODEL, D_MODEL)
        w_h, offset = TernaryBlock.unpack(raw, offset, D_MODEL, D_MODEL)
        w_o, offset = TernaryBlock.unpack(raw, offset, D_MODEL, D_MODEL)
        w_up, offset = TernaryBlock.unpack(raw, offset, D_FF, D_MODEL)
        w_dn, offset = TernaryBlock.unpack(raw, offset, D_MODEL, D_FF)
        return cls(w_z=w_z, w_h=w_h, w_o=w_o, w_up=w_up, w_dn=w_dn), offset


@dataclass
class GMIXModel:
    ood_mask: List[int]
    ood_showcase: List[Tuple[int, int, int, int]]
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_lut: List[int]
    sin_lut: List[int]
    bg_ramps: List[List[int]]
    obj_ramps: List[List[int]]
    art_parts: List[bytes]
    emb: List[List[int]]
    layers: List[LayerBlocks]
    lm_head: TernaryBlock

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)

        # OOD mask (0x0040..0x00BD)
        assert len(self.ood_mask) == 126
        buf[OFF_OOD_MASK : OFF_OOD_MASK + 126] = bytes(self.ood_mask)

        # OOD showcase (0x00C0..0x00FF)
        for i in range(16):
            off = OFF_OOD_SHOWCASE + i * 4
            if i < len(self.ood_showcase):
                a, b, c, tw = self.ood_showcase[i]
                buf[off : off + 4] = bytes([a, b, c, tw])
            else:
                buf[off : off + 4] = bytes([0xFF, 0xFF, 0xFF, 0xFF])

        # Page-aligned LUTs (0x0100..0x04FF)
        buf[0x0100:0x0200] = bytes(self.sigmoid_lut)
        buf[0x0200:0x0300] = struct.pack("<256b", *self.tanh_lut)
        buf[0x0300:0x0400] = bytes(self.exp_lut)
        buf[0x0400:0x0500] = struct.pack("<256b", *self.sin_lut)

        # Palettes (0x0500..0x058F)
        pos = OFF_PALS
        for g in range(N_GAMES):
            for c in self.bg_ramps[g]:
                struct.pack_into("<H", buf, pos, c & 0x7FFF)
                pos += 2
        for g in range(N_GAMES):
            for c in self.obj_ramps[g]:
                struct.pack_into("<H", buf, pos, c & 0x7FFF)
                pos += 2
        assert pos == OFF_PALS + 144

        # Art Parts (0x0600..0x0EFF)
        assert len(self.art_parts) == N_ART_PARTS
        pos = OFF_ART_PARTS
        for p in self.art_parts:
            assert len(p) == 64
            buf[pos : pos + 64] = p
            pos += 64

        # Embeddings (0x1000..0x3F9F)
        pos = OFF_EMB
        for row in self.emb:
            buf[pos : pos + D_MODEL] = struct.pack(f"<{D_MODEL}b", *[clamp_i8(x) for x in row])
            pos += D_MODEL
        assert pos == OFF_LAYERS

        # Layers (0x3FA0..0xCC5D)
        for lyr in self.layers:
            lb = lyr.pack()
            buf[pos : pos + len(lb)] = lb
            pos += len(lb)
        assert pos == OFF_LM_HEAD

        # LM Head (0xCC5E..0xD687)
        hb = self.lm_head.pack()
        buf[pos : pos + len(hb)] = hb
        pos += len(hb)
        assert pos == TOTAL_BYTES

        # Header (with crc16 zeroed first)
        header_wo_crc = struct.pack(
            "<4sBBBBBBBBBBBBHHHHHHHHHH28s",
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_GAMES,
            N_TWISTS,
            TOP_K,
            MIN_LEN,
            MAX_LEN,
            N_ART_PARTS,
            OFF_OOD_MASK,
            OFF_LUTS,
            OFF_PALS,
            OFF_ART_PARTS,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            TOTAL_BYTES,
            0,  # crc16 placeholder
            0,  # flags
            bytes(28),
        )
        assert len(header_wo_crc) == 64
        buf[0:64] = header_wo_crc
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x20, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, raw: bytes) -> "GMIXModel":
        assert len(raw) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(raw)}"
        assert raw[0:4] == MAGIC
        stored_crc = struct.unpack_from("<H", raw, 0x20)[0]
        check = bytearray(raw)
        check[0x20:0x22] = b"\x00\x00"
        calc_crc = crc16_ccitt(bytes(check))
        assert stored_crc == calc_crc, f"CRC mismatch: stored=0x{stored_crc:04X}, calc=0x{calc_crc:04X}"

        ood_mask = list(raw[OFF_OOD_MASK : OFF_OOD_MASK + 126])
        ood_showcase: List[Tuple[int, int, int, int]] = []
        for i in range(16):
            off = OFF_OOD_SHOWCASE + i * 4
            if raw[off] == 0xFF:
                break
            ood_showcase.append((raw[off], raw[off + 1], raw[off + 2], raw[off + 3]))

        sigmoid_lut = list(raw[0x0100:0x0200])
        tanh_lut = list(struct.unpack("<256b", raw[0x0200:0x0300]))
        exp_lut = list(raw[0x0300:0x0400])
        sin_lut = list(struct.unpack("<256b", raw[0x0400:0x0500]))

        bg_ramps: List[List[int]] = []
        pos = OFF_PALS
        for _ in range(N_GAMES):
            bg_ramps.append(list(struct.unpack_from("<8H", raw, pos)))
            pos += 16
        obj_ramps: List[List[int]] = []
        for _ in range(N_GAMES):
            obj_ramps.append(list(struct.unpack_from("<4H", raw, pos)))
            pos += 8

        art_parts = [raw[OFF_ART_PARTS + i * 64 : OFF_ART_PARTS + (i + 1) * 64] for i in range(N_ART_PARTS)]

        emb: List[List[int]] = []
        pos = OFF_EMB
        for _ in range(VOCAB_SIZE):
            emb.append(list(struct.unpack_from(f"<{D_MODEL}b", raw, pos)))
            pos += D_MODEL

        layers: List[LayerBlocks] = []
        pos = OFF_LAYERS
        for _ in range(N_LAYERS):
            lyr, pos = LayerBlocks.unpack(raw, pos)
            layers.append(lyr)
        lm_head, pos = TernaryBlock.unpack(raw, OFF_LM_HEAD, M_OUT, D_MODEL)
        assert pos == TOTAL_BYTES

        return cls(
            ood_mask=ood_mask,
            ood_showcase=ood_showcase,
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            sin_lut=sin_lut,
            bg_ramps=bg_ramps,
            obj_ramps=obj_ramps,
            art_parts=art_parts,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def step_layers(model: GMIXModel, tok: int, h: List[List[int]]) -> List[int]:
    x = list(model.emb[tok])
    sig = model.sigmoid_lut
    tan = model.tanh_lut
    for l_idx in range(N_LAYERS):
        lyr = model.layers[l_idx]
        z_pre = lyr.w_z.matvec(x)
        h_pre = lyr.w_h.matvec(x)
        hl = h[l_idx]
        for i in range(D_MODEL):
            z_u8 = sig[z_pre[i] + 128]
            ht_i8 = tan[h_pre[i] + 128]
            num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
            hl[i] = clamp_i8((num >> 8) - 128)
        o_vec = lyr.w_o.matvec(hl)
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + o_vec[j])
        up_vec = lyr.w_up.matvec(x)
        tmp = [v if v > 0 else 0 for v in up_vec]
        dn_vec = lyr.w_dn.matvec(tmp)
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + dn_vec[j])
    return x


def step_token(model: GMIXModel, tok: int, h: List[List[int]]) -> List[int]:
    x = step_layers(model, tok, h)
    return model.lm_head.matvec(x)


def generate_program(
    model: GMIXModel,
    game_a: int,
    game_b: int,
    game_c: int,
    twist: int,
    seed_u16: int,
) -> Tuple[List[int], int, int]:
    """Deterministic Engine A generation matching SPEC.md Section 5 bit-for-bit.

    Returns (prog, rng_after, prompt_idx).
    """
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    pidx = prompt_index(game_a, game_b, game_c, twist)
    rng = (seed_u16 ^ (((pidx + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    if rng == 0:
        rng = 0xACE1

    # 3-token prompt prefill (skip LM_HEAD)
    step_layers(model, TOK_A_BASE + game_a, h)
    step_layers(model, TOK_B_BASE + game_b, h)
    step_layers(model, TOK_C_BASE + game_c, h)

    tok = TOK_T_BASE + twist
    prog: List[int] = []
    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(OP_HALT)
            break
        logits = step_token(model, tok, h)
        logits[OP_NOP] = -128
        if step < MIN_LEN:
            logits[OP_HALT] = -128

        # Top-8 selection (ascending v, strict >, lower ID wins ties)
        top_tok = [-1] * TOP_K
        top_val = [-129] * TOP_K
        for v in range(M_OUT):
            lv = logits[v]
            if lv > top_val[TOP_K - 1]:
                pos = TOP_K - 1
                while pos > 0 and lv > top_val[pos - 1]:
                    top_val[pos] = top_val[pos - 1]
                    top_tok[pos] = top_tok[pos - 1]
                    pos -= 1
                top_val[pos] = lv
                top_tok[pos] = v

        w = [model.exp_lut[min(255, top_val[0] - top_val[i])] for i in range(TOP_K)]
        sum_w = sum(w)
        rng = lfsr_step(rng)
        thresh = ((rng & 0xFF) * sum_w) >> 8
        cum = 0
        chosen = top_tok[0]
        for i in range(TOP_K):
            cum += w[i]
            if cum > thresh:
                chosen = top_tok[i]
                break

        prog.append(chosen)
        if chosen == OP_HALT:
            break
        tok = chosen

    return prog, rng, pidx


# ---------------------------------------------------------------------------
# AI Art Forge & Bytecode Compiler
# ---------------------------------------------------------------------------

@dataclass
class MixConfig:
    pal_a: int = 0
    pal_b: int = 1
    bg: int = 0
    move: int = 2         # FREE4
    spd: int = 1          # MED
    tools: int = 0        # bitmask: 0=LASER_UP,1=LASER_FWD,2=BALL,3=TRAIL,4=SHIELD
    world_mask: int = 0   # bitmask: 0=PIPES,1=BRICKS,2=TRAFFIC
    enemy: int = 0        # 0=NONE,1=ALIENS,2=METEORS,3=DRONES
    efire: int = 0        # 0=NONE,1=DOWN,2=AIM
    rate: int = 1         # 0=SLOW,1=MED,2=FAST
    pickup: int = 0       # 0=NONE,1=DRIFT,2=ARENA
    score_mask: int = 0   # bitmask: 0=KILL,1=GATE,2=BRICK,3=PICKUP
    goal: int = 12
    hp_max: int = 5
    twist: int = 0


def stamp_part_onto_canvas(canvas: List[int], part_bytes: bytes, ramp: int) -> None:
    base = 2 + (ramp & 3) * 3
    for y in range(16):
        row_off = y * 4
        y16 = y * 16
        for x in range(16):
            p2 = (part_bytes[row_off + (x >> 2)] >> ((x & 3) << 1)) & 3
            if p2 != 0:
                canvas[y16 + x] = base + (p2 - 1)


def apply_auto_outline(canvas: List[int]) -> None:
    for i in range(256):
        if canvas[i] == 1:
            canvas[i] = 0
    for y in range(16):
        y16 = y * 16
        for x in range(16):
            idx = y16 + x
            if canvas[idx] == 0:
                hit = False
                if x > 0 and canvas[idx - 1] >= 2:
                    hit = True
                elif x < 15 and canvas[idx + 1] >= 2:
                    hit = True
                elif y > 0 and canvas[idx - 16] >= 2:
                    hit = True
                elif y < 15 and canvas[idx + 16] >= 2:
                    hit = True
                if hit:
                    canvas[idx] = 1


def pack_canvas_to_snes_4bpp(canvas: Sequence[int]) -> bytes:
    """Pack one 16x16 chunky canvas (256 bytes of 0..15) into 4 SNES 8x8 4bpp tiles (128 B)."""
    out = bytearray(128)
    tile_coords = ((0, 0), (8, 0), (0, 8), (8, 8))
    for t_idx, (tx, ty) in enumerate(tile_coords):
        t_off = t_idx * 32
        for ry in range(8):
            bp0 = bp1 = bp2 = bp3 = 0
            y16 = (ty + ry) * 16
            for rx in range(8):
                px = canvas[y16 + tx + rx] & 0x0F
                bit = 1 << (7 - rx)
                if px & 1:
                    bp0 |= bit
                if px & 2:
                    bp1 |= bit
                if px & 4:
                    bp2 |= bit
                if px & 8:
                    bp3 |= bit
            out[t_off + ry * 2] = bp0
            out[t_off + ry * 2 + 1] = bp1
            out[t_off + 16 + ry * 2] = bp2
            out[t_off + 16 + ry * 2 + 1] = bp3
    return bytes(out)


def compile_and_forge(
    prog: Sequence[int],
    art_parts: Sequence[bytes],
    bg_ramps: Sequence[Sequence[int]],
    obj_ramps: Sequence[Sequence[int]],
) -> Tuple[MixConfig, List[List[int]], bytes, List[int], List[int]]:
    """Compile unified GMIX v1 bytecode into (MixConfig, canvases[4], tiles_4bpp_512b, bg_pal, obj_pal)."""
    cfg = MixConfig()
    canvases = [[0] * 256 for _ in range(4)]
    cur_slot = 0
    cur_ramp = 0

    for op in prog:
        if op == OP_HALT:
            break
        if 0 <= op <= 5:
            cfg.pal_a = op
        elif 6 <= op <= 11:
            cfg.pal_b = op - 6
        elif 12 <= op <= 15:
            cur_slot = op - 12
        elif 16 <= op <= 19:
            cur_ramp = op - 16
        elif 20 <= op <= 55:
            stamp_part_onto_canvas(canvases[cur_slot], art_parts[op - 20], cur_ramp)
        elif 56 <= op <= 59:
            cfg.bg = op - 56
        elif op == OP_ART_DONE:
            pass
        elif 61 <= op <= 65:
            cfg.move = op - 61
        elif 66 <= op <= 68:
            cfg.spd = op - 66
        elif 69 <= op <= 73:
            cfg.tools |= 1 << (op - 69)
        elif 74 <= op <= 76:
            cfg.world_mask |= 1 << (op - 74)
        elif 77 <= op <= 80:
            cfg.enemy = op - 77
        elif 81 <= op <= 83:
            cfg.efire = op - 81
        elif 84 <= op <= 86:
            cfg.rate = op - 84
        elif 87 <= op <= 89:
            cfg.pickup = op - 87
        elif 90 <= op <= 93:
            cfg.score_mask |= 1 << (op - 90)
        elif op == 94:
            cfg.goal = 12
        elif op == 95:
            cfg.goal = 20
        elif op == 96:
            cfg.hp_max = 3
        elif op == 97:
            cfg.hp_max = 5
        elif 98 <= op <= 101:
            cfg.twist = op - 98

    # Safety guards (SPEC.md 3.3)
    if cfg.world_mask == 0 and cfg.enemy == 0 and cfg.pickup == 0:
        cfg.enemy = 1
    if cfg.tools == 0 and (cfg.enemy != 0 or (cfg.world_mask & 2) != 0):
        cfg.tools = 1
    if cfg.score_mask == 0:
        cfg.score_mask = 0x0F

    defaults = (0, 12, 20, 26)
    tiles = bytearray()
    for s in range(4):
        if not any(canvases[s]):
            stamp_part_onto_canvas(canvases[s], art_parts[defaults[s]], s & 3)
        apply_auto_outline(canvases[s])
        tiles.extend(pack_canvas_to_snes_4bpp(canvases[s]))

    bg_pal, obj_pal = fuse_palettes(cfg.pal_a, cfg.pal_b, bg_ramps, obj_ramps)
    return cfg, canvases, bytes(tiles), bg_pal, obj_pal


# ---------------------------------------------------------------------------
# Engine B: Exact 60 FPS Deterministic Multi-Mechanic Runtime
# ---------------------------------------------------------------------------

def rand_x_192(r: int) -> int:
    v = r & 0xFF
    if v >= 192:
        v -= 192
    return 24 + v


def rand_y_128(r: int) -> int:
    return 44 + (r & 0x7F)


def octant_vel(dx: int, dy: int, card_spd: int, diag_spd: int, def_vy: int) -> Tuple[int, int]:
    adx = -dx if dx < 0 else dx
    ady = -dy if dy < 0 else dy
    if adx == 0 and ady == 0:
        return (0, def_vy)
    if adx > (ady << 1):
        return (card_spd if dx >= 0 else -card_spd, 0)
    if ady > (adx << 1):
        return (0, card_spd if dy >= 0 else -card_spd)
    return (diag_spd if dx >= 0 else -diag_spd, diag_spd if dy >= 0 else -diag_spd)


@dataclass
class PipeSlot:
    x: int = 0
    gap_y: int = 96
    scored: int = 0
    active: int = 0


@dataclass
class CarSlot:
    x: int = 0
    vx: int = 0
    active: int = 0


@dataclass
class BallSlot:
    x: int = 0
    y: int = 0
    vx: int = 0
    vy: int = 0
    active: int = 0


@dataclass
class EntSlot:
    x: int = 0
    y: int = 0
    vx: int = 0
    vy: int = 0
    age: int = 0
    fire_cd: int = 0
    active: int = 0


@dataclass
class BulletSlot:
    x: int = 0
    y: int = 0
    vx: int = 0
    vy: int = 0
    active: int = 0


class MixerSim:
    """Bit-exact 60 FPS multi-mechanic Engine B matching SPEC.md Section 4."""

    def __init__(self, cfg: MixConfig, prompt_idx: int, seed_u16: int, sin_lut: Sequence[int]):
        self.cfg = cfg
        self.prompt_idx = prompt_idx
        self.seed_u16 = seed_u16 & 0xFFFF
        self.sin_lut = sin_lut
        self.reset()

    def _next_rng(self) -> int:
        self.game_rng = lfsr_step(self.game_rng)
        return self.game_rng

    def reset(self) -> None:
        cfg = self.cfg
        self.game_rng = ((self.seed_u16 ^ (((self.prompt_idx + 1) * 0x5A3D) & 0xFFFF)) ^ 0xA55A) & 0xFFFF
        if self.game_rng == 0:
            self.game_rng = 0xBEEF

        self.frame = 0
        self.score = 0
        self.hp = cfg.hp_max
        self.status = 0
        self.invuln = 0
        self.shot_cd = 0
        self.shield_timer = 0
        self.shield_cd = 0
        self.hop_cd = 0
        self.frog_crossed = 0
        self.prev_pad = 0
        self.last_rule_op = 0xFF
        self.rule_flash = 0
        self.p_vx = 0
        self.p_vy = 0

        if cfg.move == 0:    # FLAP
            self.p_x, self.p_y = 56 << 8, 104 << 8
        elif cfg.move == 1:  # HORIZ
            self.p_x, self.p_y = 120 << 8, 186 << 8
        elif cfg.move == 2:  # FREE4
            self.p_x, self.p_y = 120 << 8, 136 << 8
        elif cfg.move == 3:  # LANE_HOP
            self.p_x, self.p_y = 120 << 8, 184 << 8
        else:                # DRIFT
            self.p_x, self.p_y = 120 << 8, 128 << 8

        self.ents = [EntSlot() for _ in range(6)]
        self.pbuls = [BulletSlot() for _ in range(6)]
        self.ebuls = [BulletSlot() for _ in range(8)]

        if cfg.world_mask & 1:
            self.pipes = [
                PipeSlot(x=136 << 8, gap_y=96, scored=0, active=1),
                PipeSlot(x=236 << 8, gap_y=116, scored=0, active=1),
            ]
        else:
            self.pipes = [PipeSlot(), PipeSlot()]

        self.bricks = [1] * 10 if (cfg.world_mask & 2) else [0] * 10

        if cfg.world_mask & 4:
            sp = CAR_SPD[cfg.twist]
            spf = CAR_SPD_F[cfg.twist]
            self.cars = [
                CarSlot(24 << 8, +sp, 1),
                CarSlot(152 << 8, +sp, 1),
                CarSlot(64 << 8, -spf, 1),
                CarSlot(192 << 8, -spf, 1),
                CarSlot(100 << 8, +sp, 1),
                CarSlot(220 << 8, +sp, 1),
            ]
        else:
            self.cars = [CarSlot() for _ in range(6)]

        if cfg.tools & 4:
            bs = BALL_SPD[cfg.twist]
            b0 = BallSlot(120 << 8, 104 << 8, +bs, +bs, 1)
            b1 = BallSlot(136 << 8, 92 << 8, -bs, +bs, 1) if cfg.twist == 3 else BallSlot()
            self.balls = [b0, b1]
        else:
            self.balls = [BallSlot(), BallSlot()]

        if cfg.tools & 8:
            self.trail_len = 4
            self.trail_cd = 0
            self.trail = [[self.p_x, self.p_y] for _ in range(8)]
        else:
            self.trail_len = 0
            self.trail_cd = 0
            self.trail = [[0, 0] for _ in range(8)]

        self.spawn_timer = 18 if cfg.enemy != 0 else 0xFFFF

        self.pickups = [BulletSlot() for _ in range(2)]
        if cfg.pickup == 2:
            self.pickup_timer = 0xFFFF
            for pk in self.pickups:
                rx = self._next_rng()
                ry = self._next_rng()
                pk.x = rand_x_192(rx) << 8
                pk.y = rand_y_128(ry) << 8
                pk.vx = 0
                pk.vy = 0
                pk.active = 1
        elif cfg.pickup == 1:
            self.pickup_timer = 32
        else:
            self.pickup_timer = 0xFFFF

    def _spawn_pbul(self, x: int, y: int, vx: int, vy: int) -> None:
        for b in self.pbuls:
            if b.active == 0:
                b.x = x & 0xFFFF
                b.y = y & 0xFFFF
                b.vx = vx
                b.vy = vy
                b.active = 1
                return

    def _spawn_ebul(self, x: int, y: int, vx: int, vy: int) -> None:
        for b in self.ebuls:
            if b.active == 0:
                b.x = x & 0xFFFF
                b.y = y & 0xFFFF
                b.vx = vx
                b.vy = vy
                b.active = 1
                return

    def _hurt_hero(self) -> None:
        if self.shield_timer == 0 and self.invuln == 0:
            self.hp = max(0, self.hp - 1)
            self.invuln = 45

    def step_frame(self, pad: int) -> None:
        if self.status != 0:
            self.prev_pad = pad & 0xFFFF
            return

        cfg = self.cfg
        tw = cfg.twist
        pad &= 0xFFFF
        pressed = pad & (~self.prev_pad & 0xFFFF)
        self.prev_pad = pad

        # 1. Frame & Timers
        self.frame = (self.frame + 1) & 0xFFFF
        if self.invuln > 0:
            self.invuln -= 1
        if self.shot_cd > 0:
            self.shot_cd -= 1
        if self.shield_timer > 0:
            self.shield_timer -= 1
        if self.shield_cd > 0:
            self.shield_cd -= 1
        if self.hop_cd > 0:
            self.hop_cd -= 1
        if self.rule_flash > 0:
            self.rule_flash -= 1

        # 2. Hero Movement
        spd = HERO_SPD[cfg.spd][tw]
        if self.shield_timer > 0:
            spd += 0x00C0

        if cfg.move == 0:  # MOVE_FLAP
            dx = ((spd >> 1) if (pad & BTN_RIGHT) else 0) - ((spd >> 1) if (pad & BTN_LEFT) else 0)
            self.p_x = max(16 << 8, min(224 << 8, (self.p_x + dx) & 0xFFFF))
            if (pressed & (BTN_UP | BTN_B)) != 0:
                self.p_vy = FLAP_VEL[tw]
            self.p_vy = min(0x0480, self.p_vy + FLAP_GRAV[tw])
            self.p_y = (self.p_y + self.p_vy) & 0xFFFF
            if self.p_y < Y_MIN or self.p_y >= 0xE000:
                self.p_y = Y_MIN
                self.p_vy = 0
            elif self.p_y > Y_MAX:
                self.p_y = Y_MAX
                self.p_vy = 0
        elif cfg.move == 1:  # MOVE_HORIZ
            dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)
            dy = ((spd >> 1) if (pad & BTN_DOWN) else 0) - ((spd >> 1) if (pad & BTN_UP) else 0)
            self.p_x = max(X_MIN, min(X_MAX, (self.p_x + dx) & 0xFFFF))
            self.p_y = max(168 << 8, min(Y_MAX, (self.p_y + dy) & 0xFFFF))
        elif cfg.move == 2:  # MOVE_FREE4
            dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)
            dy = (spd if (pad & BTN_DOWN) else 0) - (spd if (pad & BTN_UP) else 0)
            self.p_x = max(X_MIN, min(X_MAX, (self.p_x + dx) & 0xFFFF))
            self.p_y = max(Y_MIN, min(Y_MAX, (self.p_y + dy) & 0xFFFF))
        elif cfg.move == 3:  # MOVE_LANE_HOP
            dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)
            self.p_x = max(X_MIN, min(X_MAX, (self.p_x + dx) & 0xFFFF))
            if self.hop_cd == 0:
                if pad & BTN_UP:
                    self.p_y = max(Y_MIN, self.p_y - (24 << 8))
                    self.hop_cd = 10
                elif pad & BTN_DOWN:
                    self.p_y = min(Y_MAX, self.p_y + (24 << 8))
                    self.hop_cd = 10
            if (cfg.world_mask & 4) != 0:
                if self.p_y <= (40 << 8) and self.frog_crossed == 0:
                    self.frog_crossed = 1
                    self.score += 2
                    self.last_rule_op = 91
                    self.rule_flash = 20
                elif self.p_y >= (168 << 8):
                    self.frog_crossed = 0
        else:  # MOVE_DRIFT
            acc = 0x0058 if tw == 2 else 0x0040
            if pad & BTN_RIGHT:
                self.p_vx += acc
            if pad & BTN_LEFT:
                self.p_vx -= acc
            if pad & BTN_DOWN:
                self.p_vy += acc
            if pad & BTN_UP:
                self.p_vy -= acc
            sh = 5 if tw == 1 else 4
            self.p_vx -= self.p_vx >> sh
            self.p_vy -= self.p_vy >> sh
            self.p_vx = max(-spd, min(spd, self.p_vx))
            self.p_vy = max(-spd, min(spd, self.p_vy))
            self.p_x = (self.p_x + self.p_vx) & 0xFFFF
            self.p_y = (self.p_y + self.p_vy) & 0xFFFF
            if self.p_x < X_MIN or self.p_x >= 0xF800:
                self.p_x = X_MAX
            elif self.p_x > X_MAX:
                self.p_x = X_MIN
            if self.p_y < Y_MIN or self.p_y >= 0xE800:
                self.p_y = Y_MAX
            elif self.p_y > Y_MAX:
                self.p_y = Y_MIN

        # 3. Hero Tools
        fire_held = ((pad & BTN_Y) != 0) or (cfg.move != 0 and (pad & BTN_B) != 0)
        fire_edge = ((pressed & BTN_Y) != 0) or (cfg.move != 0 and (pressed & BTN_B) != 0)
        if (cfg.tools & 3) != 0 and fire_held and self.shot_cd == 0:
            if cfg.tools & 1:
                self._spawn_pbul(self.p_x + 0x0400, self.p_y - 0x0400, 0, -0x0480)
            if cfg.tools & 2:
                if cfg.move == 0:
                    self._spawn_pbul(self.p_x + 0x0C00, self.p_y + 0x0400, +0x0480, 0)
                else:
                    px, py = self.p_x >> 8, self.p_y >> 8
                    best_d = 9999
                    best_e: Optional[EntSlot] = None
                    for e in self.ents:
                        if e.active:
                            d = abs((e.x >> 8) - px) + abs((e.y >> 8) - py)
                            if d < best_d:
                                best_d = d
                                best_e = e
                    if best_e is not None:
                        vx, vy = octant_vel((best_e.x >> 8) - px, (best_e.y >> 8) - py, 0x0440, 0x0300, -0x0440)
                    else:
                        vx, vy = (0, -0x0440)
                    self._spawn_pbul(self.p_x + 0x0400, self.p_y + 0x0400, vx, vy)
            self.shot_cd = SHOT_CD[tw]

        if (cfg.tools & 16) != 0 and fire_edge and self.shield_cd == 0:
            self.shield_timer = 24
            self.shield_cd = 64

        if (cfg.tools & 8) != 0:
            if cfg.move == 0:
                ps = PIPE_SPD[tw]
                for k in range(self.trail_len):
                    nx = self.trail[k][0] - ps
                    self.trail[k][0] = X_MIN if nx < X_MIN else nx
            if self.trail_cd > 0:
                self.trail_cd -= 1
            if self.trail_cd == 0:
                d_man = abs((self.p_x >> 8) - (self.trail[0][0] >> 8)) + abs((self.p_y >> 8) - (self.trail[0][1] >> 8))
                if d_man >= 5 or cfg.move == 0:
                    for k in range(7, 0, -1):
                        self.trail[k][0] = self.trail[k - 1][0]
                        self.trail[k][1] = self.trail[k - 1][1]
                    self.trail[0][0] = self.p_x
                    self.trail[0][1] = self.p_y
                    self.trail_cd = 4

        # 4. World Obstacles
        if cfg.world_mask & 1:
            ps = PIPE_SPD[tw]
            for pipe in self.pipes:
                pipe.x = (pipe.x - ps) & 0xFFFF
                if pipe.x < 0x0400 or pipe.x >= 0xF000:
                    pipe.x = 238 << 8
                    pipe.gap_y = 64 + (self._next_rng() & 0x3F)
                    pipe.scored = 0
                if pipe.scored == 0 and (pipe.x >> 8) + 16 < (self.p_x >> 8):
                    pipe.scored = 1
                    self.score += 1
                    self.last_rule_op = 91
                    self.rule_flash = 20

        if cfg.world_mask & 4:
            for car in self.cars:
                car.x = (car.x + car.vx) & 0xFFFF
                if car.vx > 0 and car.x > (240 << 8):
                    car.x = 8 << 8
                elif car.vx < 0 and (car.x < (8 << 8) or car.x >= 0xF000):
                    car.x = 240 << 8

        # 5. Bouncing Energy Balls
        if cfg.tools & 4:
            px, py = self.p_x >> 8, self.p_y >> 8
            bs = BALL_SPD[tw]
            for ball in self.balls:
                if ball.active == 0:
                    continue
                ball.x = (ball.x + ball.vx) & 0xFFFF
                ball.y = (ball.y + ball.vy) & 0xFFFF
                if ball.x < X_MIN or ball.x >= 0xF800:
                    ball.x = X_MIN
                    ball.vx = abs(ball.vx)
                elif ball.x > X_MAX:
                    ball.x = X_MAX
                    ball.vx = -abs(ball.vx)
                if ball.y < Y_MIN or ball.y >= 0xE800:
                    ball.y = Y_MIN
                    ball.vy = abs(ball.vy)
                if ball.y > Y_MAX:
                    ball.y = Y_MAX
                    ball.vy = -abs(ball.vy)
                bx, by = ball.x >> 8, ball.y >> 8
                if abs(bx - px) < 16 and abs(by - py) < 14 and ball.vy > 0:
                    ball.vy = -bs
                    nvx = max(-0x0280, min(0x0280, (bx - px) << 4))
                    if nvx == 0:
                        nvx = bs if (self.frame & 1) == 0 else -bs
                    ball.vx = nvx
                    ball.y = max(Y_MIN, self.p_y - (12 << 8))
                    if (cfg.world_mask & 2) == 0 and cfg.enemy == 0:
                        self.score += 1
                        self.last_rule_op = 92
                        self.rule_flash = 20

        # 6. Spawners
        if cfg.enemy != 0:
            self.spawn_timer -= 1
            if self.spawn_timer == 0:
                self.spawn_timer = RATE_INT[cfg.rate][tw]
                n_act = sum(1 for e in self.ents if e.active)
                if n_act < 5:
                    for e in self.ents:
                        if e.active == 0:
                            r = self._next_rng()
                            if cfg.enemy == 1:  # ALIENS
                                if cfg.move == 0:
                                    e.x = 232 << 8
                                    e.y = rand_y_128(r) << 8
                                    e.vx = -PIPE_SPD[tw]
                                    e.vy = 0
                                else:
                                    e.x = rand_x_192(r) << 8
                                    e.y = 26 << 8
                                    e.vx = 0
                                    e.vy = 0x0180 if tw >= 2 else 0x0120
                            elif cfg.enemy == 2:  # METEORS
                                side = (r >> 8) & 3
                                if side == 0:
                                    e.x, e.y = rand_x_192(r) << 8, 26 << 8
                                elif side == 1:
                                    e.x, e.y = rand_x_192(r) << 8, 190 << 8
                                elif side == 2:
                                    e.x, e.y = 10 << 8, rand_y_128(r) << 8
                                else:
                                    e.x, e.y = 230 << 8, rand_y_128(r) << 8
                                ms = 0x01A0 if tw >= 2 else 0x0130
                                e.vx = +ms if (r & 0x0400) == 0 else -ms
                                e.vy = +ms if (r & 0x0800) == 0 else -ms
                            else:  # DRONES
                                if cfg.move == 0:
                                    e.x, e.y = 232 << 8, rand_y_128(r) << 8
                                else:
                                    e.x, e.y = rand_x_192(r) << 8, 26 << 8
                                e.vx, e.vy = 0, 0
                            e.active = 1
                            e.age = 0
                            e.fire_cd = 36 + ((r >> 8) & 0x1F)
                            break

        if cfg.pickup == 1:
            self.pickup_timer -= 1
            if self.pickup_timer == 0:
                self.pickup_timer = 76
                for pk in self.pickups:
                    if pk.active == 0:
                        r = self._next_rng()
                        if cfg.move == 0:
                            pk.x, pk.y = 232 << 8, rand_y_128(r) << 8
                            pk.vx, pk.vy = -PIPE_SPD[tw], 0
                        else:
                            pk.x, pk.y = rand_x_192(r) << 8, 26 << 8
                            pk.vx, pk.vy = 0, 0x0100
                        pk.active = 1
                        break

        # 7. Update Bullets, Pickups & Enemies
        for b in self.pbuls:
            if b.active:
                b.x = (b.x + b.vx) & 0xFFFF
                b.y = (b.y + b.vy) & 0xFFFF
                bx, by = b.x >> 8, b.y >> 8
                if bx < 6 or bx > 242 or by < 20 or by > 204:
                    b.active = 0

        for b in self.ebuls:
            if b.active:
                b.x = (b.x + b.vx) & 0xFFFF
                b.y = (b.y + b.vy) & 0xFFFF
                bx, by = b.x >> 8, b.y >> 8
                if bx < 6 or bx > 242 or by < 20 or by > 204:
                    b.active = 0

        if cfg.pickup == 1:
            for pk in self.pickups:
                if pk.active:
                    pk.x = (pk.x + pk.vx) & 0xFFFF
                    pk.y = (pk.y + pk.vy) & 0xFFFF
                    pkx, pky = pk.x >> 8, pk.y >> 8
                    if pkx < 6 or pkx > 242 or pky < 20 or pky > 204:
                        pk.active = 0

        eff_efire = cfg.efire if cfg.efire != 0 else (1 if tw == 3 else 0)
        for e in self.ents:
            if e.active == 0:
                continue
            e.age = (e.age + 1) & 0xFFFF
            if cfg.enemy == 1:  # ALIENS
                wave = self.sin_lut[(e.age << 2) & 0xFF]
                if cfg.move == 0:
                    e.x = (e.x + e.vx) & 0xFFFF
                    e.y = max(Y_MIN, min(Y_MAX, (e.y + (wave << 1)) & 0xFFFF))
                else:
                    e.x = max(X_MIN, min(X_MAX, (e.x + (wave << 1)) & 0xFFFF))
                    e.y = (e.y + e.vy) & 0xFFFF
            elif cfg.enemy == 2:  # METEORS
                e.x = (e.x + e.vx) & 0xFFFF
                e.y = (e.y + e.vy) & 0xFFFF
                if e.x < X_MIN or e.x >= 0xF800:
                    e.x = X_MIN
                    e.vx = abs(e.vx)
                elif e.x > X_MAX:
                    e.x = X_MAX
                    e.vx = -abs(e.vx)
                if e.y < Y_MIN or e.y >= 0xE800:
                    e.y = Y_MIN
                    e.vy = abs(e.vy)
                elif e.y > Y_MAX:
                    e.y = Y_MAX
                    e.vy = -abs(e.vy)
            else:  # DRONES
                ds = 0x0130 if tw >= 2 else 0x00F0
                dd = 0x00D8 if tw >= 2 else 0x00A8
                vx, vy = octant_vel((self.p_x >> 8) - (e.x >> 8), (self.p_y >> 8) - (e.y >> 8), ds, dd, ds)
                e.vx, e.vy = vx, vy
                e.x = (e.x + vx) & 0xFFFF
                e.y = (e.y + vy) & 0xFFFF

            ex, ey = e.x >> 8, e.y >> 8
            if cfg.enemy != 2 and (ex < 6 or ex > 240 or ey < 18 or ey > 200):
                e.active = 0
                continue

            if eff_efire != 0:
                if e.fire_cd > 0:
                    e.fire_cd -= 1
                if e.fire_cd == 0:
                    e.fire_cd = EFIRE_CD[tw]
                    bx0, by0 = (e.x + 0x0400) & 0xFFFF, (e.y + 0x0400) & 0xFFFF
                    if eff_efire == 1:
                        if cfg.move == 0:
                            self._spawn_ebul(bx0, by0, -0x0220, 0)
                        else:
                            self._spawn_ebul(bx0, by0, 0, +0x0220)
                    else:
                        vx, vy = octant_vel((self.p_x >> 8) - ex, (self.p_y >> 8) - ey, 0x0220, 0x0180, 0x0220)
                        self._spawn_ebul(bx0, by0, vx, vy)

        # 8. Collisions
        # 8a. Player bullets vs bricks, ents, cars
        for b in self.pbuls:
            if b.active == 0:
                continue
            bx, by = b.x >> 8, b.y >> 8
            hit = False
            if cfg.world_mask & 2:
                for bi in range(10):
                    if self.bricks[bi]:
                        brx = BRICK_X[bi % 5]
                        bry = BRICK_Y[bi // 5]
                        if abs(bx - brx) < 12 and abs(by - bry) < 12:
                            self.bricks[bi] = 0
                            b.active = 0
                            self.score += 1
                            self.last_rule_op = 92
                            self.rule_flash = 20
                            hit = True
                            break
            if hit:
                continue
            for e in self.ents:
                if e.active:
                    ex, ey = e.x >> 8, e.y >> 8
                    if ex - 6 <= bx <= ex + 14 and ey - 6 <= by <= ey + 14:
                        e.active = 0
                        b.active = 0
                        self.score += 1
                        self.last_rule_op = 90
                        self.rule_flash = 20
                        hit = True
                        break
            if hit:
                continue
            if cfg.world_mask & 4:
                for ci, car in enumerate(self.cars):
                    cx, cy = car.x >> 8, LANE_Y[ci >> 1]
                    if cx - 6 <= bx <= cx + 14 and cy - 6 <= by <= cy + 14:
                        car.x = (8 << 8) if car.vx > 0 else (240 << 8)
                        b.active = 0
                        self.score += 1
                        self.last_rule_op = 90
                        self.rule_flash = 20
                        break

        # 8b. Balls vs bricks, ents, cars
        if cfg.tools & 4:
            for ball in self.balls:
                if ball.active == 0:
                    continue
                bx, by = ball.x >> 8, ball.y >> 8
                if cfg.world_mask & 2:
                    for bi in range(10):
                        if self.bricks[bi]:
                            if abs(bx - BRICK_X[bi % 5]) < 14 and abs(by - BRICK_Y[bi // 5]) < 14:
                                self.bricks[bi] = 0
                                ball.vy = -ball.vy
                                self.score += 1
                                self.last_rule_op = 92
                                self.rule_flash = 20
                                break
                for e in self.ents:
                    if e.active:
                        if abs(bx - (e.x >> 8)) < 14 and abs(by - (e.y >> 8)) < 14:
                            e.active = 0
                            ball.vy = -ball.vy
                            self.score += 1
                            self.last_rule_op = 90
                            self.rule_flash = 20
                            break
                if cfg.world_mask & 4:
                    for ci, car in enumerate(self.cars):
                        if abs(bx - (car.x >> 8)) < 14 and abs(by - LANE_Y[ci >> 1]) < 14:
                            car.x = (8 << 8) if car.vx > 0 else (240 << 8)
                            ball.vy = -ball.vy
                            self.score += 1
                            self.last_rule_op = 90
                            self.rule_flash = 20
                            break

        # 8c. Neon Trail vs ents & bricks
        if cfg.tools & 8:
            for k in range(1, self.trail_len):
                tx, ty = self.trail[k][0] >> 8, self.trail[k][1] >> 8
                for e in self.ents:
                    if e.active and abs(tx - (e.x >> 8)) < 12 and abs(ty - (e.y >> 8)) < 12:
                        e.active = 0
                        self.score += 1
                        self.last_rule_op = 90
                        self.rule_flash = 20
                if cfg.world_mask & 2:
                    for bi in range(10):
                        if self.bricks[bi] and abs(tx - BRICK_X[bi % 5]) < 12 and abs(ty - BRICK_Y[bi // 5]) < 12:
                            self.bricks[bi] = 0
                            self.score += 1
                            self.last_rule_op = 92
                            self.rule_flash = 20

        # 8d. Brick Wave Clear Respawn
        if (cfg.world_mask & 2) != 0 and not any(self.bricks):
            self.bricks = [1] * 10
            self.score += 3
            self.last_rule_op = 92
            self.rule_flash = 20

        # 8e. Hero vs Pickups
        px, py = self.p_x >> 8, self.p_y >> 8
        for pk in self.pickups:
            if pk.active and abs(px - (pk.x >> 8)) < 14 and abs(py - (pk.y >> 8)) < 14:
                self.score += 1
                self.last_rule_op = 93
                self.rule_flash = 20
                if (cfg.tools & 8) != 0 and self.trail_len < 8:
                    self.trail_len += 1
                if cfg.pickup == 2:
                    pk.x = rand_x_192(self._next_rng()) << 8
                    pk.y = rand_y_128(self._next_rng()) << 8
                else:
                    pk.active = 0

        # 8f. Hero vs Hazards
        if cfg.world_mask & 1:
            half_g = PIPE_GAP[tw] >> 1
            for pipe in self.pipes:
                ppx = pipe.x >> 8
                if abs(px - ppx) < 13 and (py < pipe.gap_y - half_g + 4 or py + 14 > pipe.gap_y + half_g - 4):
                    self._hurt_hero()

        if cfg.world_mask & 4:
            for ci, car in enumerate(self.cars):
                if abs(px - (car.x >> 8)) < 13 and abs(py - LANE_Y[ci >> 1]) < 12:
                    if self.shield_timer > 0:
                        car.x = (8 << 8) if car.vx > 0 else (240 << 8)
                        self.score += 1
                        self.last_rule_op = 90
                        self.rule_flash = 20
                    else:
                        self._hurt_hero()

        for e in self.ents:
            if e.active and abs(px - (e.x >> 8)) < 13 and abs(py - (e.y >> 8)) < 13:
                if self.shield_timer > 0:
                    e.active = 0
                    self.score += 1
                    self.last_rule_op = 90
                    self.rule_flash = 20
                elif self.invuln == 0:
                    self._hurt_hero()
                    e.active = 0

        for b in self.ebuls:
            if b.active:
                bx, by = b.x >> 8, b.y >> 8
                if px - 5 <= bx <= px + 13 and py - 5 <= by <= py + 13:
                    b.active = 0
                    self._hurt_hero()

        # 9. Win / Lose Check
        if self.hp == 0:
            self.status = 2
        elif self.score >= cfg.goal:
            self.status = 1

    def state_bytes(self) -> bytes:
        """Exact canonical binary serialization of Engine B state for bit-exact CRC-16 parity."""
        out = bytearray()
        out.extend(
            struct.pack(
                "<HHHBBHHhhBBBBBBBBBB",
                self.frame,
                self.game_rng,
                self.score,
                self.hp,
                self.status,
                self.p_x,
                self.p_y,
                to_i16(self.p_vx),
                to_i16(self.p_vy),
                self.invuln,
                self.shot_cd,
                self.shield_timer,
                self.shield_cd,
                self.hop_cd,
                self.frog_crossed,
                self.last_rule_op,
                self.rule_flash,
                self.trail_len,
                self.trail_cd,
            )
        )
        for p in self.pipes:
            out.extend(struct.pack("<HBBB", p.x, p.gap_y, p.scored, p.active))
        out.extend(bytes(self.bricks))
        for c in self.cars:
            out.extend(struct.pack("<HhB", c.x, to_i16(c.vx), c.active))
        for bl in self.balls:
            out.extend(struct.pack("<HHhhB", bl.x, bl.y, to_i16(bl.vx), to_i16(bl.vy), bl.active))
        for t in self.trail:
            out.extend(struct.pack("<HH", t[0], t[1]))
        for e in self.ents:
            out.extend(struct.pack("<HHhhHBB", e.x, e.y, to_i16(e.vx), to_i16(e.vy), e.age, e.fire_cd, e.active))
        for pk in self.pickups:
            out.extend(struct.pack("<HHhhB", pk.x, pk.y, to_i16(pk.vx), to_i16(pk.vy), pk.active))
        for b in self.pbuls:
            out.extend(struct.pack("<HHhhB", b.x, b.y, to_i16(b.vx), to_i16(b.vy), b.active))
        for b in self.ebuls:
            out.extend(struct.pack("<HHhhB", b.x, b.y, to_i16(b.vx), to_i16(b.vy), b.active))
        return bytes(out)

    def snapshot(self) -> Dict[str, object]:
        sb = self.state_bytes()
        return {
            "frame": self.frame,
            "score": self.score,
            "hp": self.hp,
            "status": self.status,
            "p_x": self.p_x,
            "p_y": self.p_y,
            "game_rng": self.game_rng,
            "n_active_ent": sum(1 for e in self.ents if e.active),
            "n_bricks": sum(self.bricks),
            "state_crc16": crc16_ccitt(sb),
        }


# ---------------------------------------------------------------------------
# Smart Multi-Mechanic Playtest Bot & Structural / Fusion Validators
# ---------------------------------------------------------------------------

def deterministic_test_pad(frame: int, move: int) -> int:
    """Deterministic test input script shared between Python golden & bsnes ROM verification."""
    pad = BTN_Y | BTN_B
    if move == 0:  # FLAP: rhythmic flap every 18 frames
        pad = BTN_Y
        if frame % 18 == 0:
            pad |= BTN_B
        if (frame // 40) % 2 == 0:
            pad |= BTN_RIGHT
        else:
            pad |= BTN_LEFT
    elif move == 3:  # LANE_HOP: weave & hop upward
        if frame % 16 == 0:
            pad |= BTN_UP
        if (frame // 24) % 2 == 0:
            pad |= BTN_RIGHT
        else:
            pad |= BTN_LEFT
    else:
        if (frame // 30) % 2 == 0:
            pad |= BTN_RIGHT
        else:
            pad |= BTN_LEFT
        if move in (2, 4):
            if (frame // 20) % 2 == 0:
                pad |= BTN_UP
            else:
                pad |= BTN_DOWN
    return pad


def smart_bot_pad(sim: MixerSim) -> int:
    """Multi-mechanic AI playtester capable of playing all 1,008 mashups cleanly."""
    cfg = sim.cfg
    px, py = sim.p_x >> 8, sim.p_y >> 8
    pad = 0

    # Fire lasers / shield whenever useful
    if (cfg.tools & 3) != 0:
        pad |= BTN_Y
        if cfg.move != 0:
            pad |= BTN_B
    if (cfg.tools & 16) != 0 and sim.shield_cd == 0 and sim.frame % 35 == 0:
        pad |= BTN_Y

    if cfg.move == 0:  # MOVE_FLAP: aim smoothly for next pipe gap center (or pickup/center)
        target_y = 104
        if cfg.world_mask & 1:
            ahead = [p for p in sim.pipes if (p.x >> 8) + 14 >= px]
            if ahead:
                nearest = min(ahead, key=lambda p: p.x)
                target_y = nearest.gap_y
        elif cfg.pickup != 0:
            act_pk = [pk for pk in sim.pickups if pk.active]
            if act_pk:
                target_y = act_pk[0].y >> 8
        if py > target_y + 4 and sim.p_vy >= -0x0080 and (sim.frame & 3) == 0:
            pad |= BTN_B
        if px < 64:
            pad |= BTN_RIGHT
        elif px > 96:
            pad |= BTN_LEFT
        return pad

    # Check immediate bullet / enemy / car danger for evasion
    danger_dx = 0
    danger_dy = 0
    for b in sim.ebuls:
        if b.active:
            dx = px - (b.x >> 8)
            dy = py - (b.y >> 8)
            if abs(dx) < 20 and abs(dy) < 24:
                danger_dx += 1 if dx >= 0 else -1
                danger_dy += 1 if dy >= 0 else -1
    if cfg.world_mask & 4:
        for ci, car in enumerate(sim.cars):
            cy = LANE_Y[ci >> 1]
            cx = car.x >> 8
            if abs(py - cy) < 16 and abs(px - cx) < 28:
                danger_dy += -1 if py <= cy else 1
                danger_dx += -1 if car.vx > 0 else 1

    if danger_dx != 0 or danger_dy != 0:
        if danger_dx > 0:
            pad |= BTN_RIGHT
        elif danger_dx < 0:
            pad |= BTN_LEFT
        if cfg.move in (2, 3, 4):
            if danger_dy < 0:
                pad |= BTN_UP
            elif danger_dy > 0:
                pad |= BTN_DOWN
        return pad

    # Priority targets: descending ball (if TOOL_BALL), then arena pickup, then shootable enemy/brick, then lane crossing
    target_x: Optional[int] = None
    target_y_opt: Optional[int] = None

    if (cfg.tools & 4) != 0 and cfg.move == 1:
        falling = [bl for bl in sim.balls if bl.active and bl.vy > 0]
        if falling:
            bl = max(falling, key=lambda b: b.y)
            target_x = (bl.x >> 8) + (6 if ((sim.frame // 40) & 1) == 0 else -6)

    if target_x is None and cfg.pickup != 0:
        act_pk = [pk for pk in sim.pickups if pk.active]
        if act_pk:
            best_pk = min(act_pk, key=lambda p: abs((p.x >> 8) - px) + abs((p.y >> 8) - py))
            target_x = best_pk.x >> 8
            target_y_opt = best_pk.y >> 8

    if target_x is None and (cfg.tools & 1) != 0:
        act_e = [e for e in sim.ents if e.active]
        if act_e:
            best_e = min(act_e, key=lambda e: abs((e.x >> 8) - px))
            target_x = best_e.x >> 8
        elif cfg.world_mask & 2:
            for bi in range(10):
                if sim.bricks[bi]:
                    target_x = BRICK_X[bi % 5]
                    break

    if target_x is None and cfg.move == 3 and (cfg.world_mask & 4) != 0:
        target_y_opt = 32 if sim.frog_crossed == 0 else 184
        target_x = 120 + (40 if ((sim.frame // 50) & 1) == 0 else -40)

    if target_x is None:
        target_x = 180 if ((sim.frame // 45) & 1) == 0 else 60
        target_y_opt = 140 if ((sim.frame // 60) & 1) == 0 else 80

    if target_x > px + 4:
        pad |= BTN_RIGHT
    elif target_x < px - 4:
        pad |= BTN_LEFT
    if cfg.move in (2, 3, 4) and target_y_opt is not None:
        if target_y_opt < py - 6:
            pad |= BTN_UP
        elif target_y_opt > py + 6:
            pad |= BTN_DOWN
    return pad


def check_bytecode_structure(prog: Sequence[int]) -> Tuple[bool, str]:
    if len(prog) < MIN_LEN or len(prog) > MAX_LEN:
        return False, f"len={len(prog)}"
    if prog[-1] != OP_HALT:
        return False, "no_halt"
    if OP_NOP in prog:
        return False, "has_nop"
    if OP_ART_DONE not in prog:
        return False, "no_art_done"
    art_idx = prog.index(OP_ART_DONE)
    part1 = prog[:art_idx]
    part2 = prog[art_idx + 1 : -1]
    if len(part1) < 12:
        return False, "short_art"
    if len(part2) < 6:
        return False, "short_game"
    if any(op >= OP_ART_DONE for op in part1):
        return False, "game_op_in_art"
    if any(op <= OP_ART_DONE or op >= OP_HALT for op in part2):
        return False, "art_op_in_game"
    if not any(12 <= op <= 15 for op in part1):
        return False, "no_forge_slot"
    if not any(20 <= op <= 55 for op in part1):
        return False, "no_art_parts"
    if not any(61 <= op <= 65 for op in part2):
        return False, "no_move"
    return True, "ok"


def game_signature_present(
    prog: Sequence[int],
    cfg: MixConfig,
    game_id: int,
    role: str,
) -> bool:
    """Programmatically verify that `game_id` visibly manifests in Art Forge AND/OR Game Logic."""
    # Check Art Forge parts/palettes
    has_pal = (cfg.pal_a == game_id) or (cfg.pal_b == game_id)
    part_ops = set(op for op in prog if 20 <= op <= 55)
    game_art_ops = {
        0: {20, 26, 32, 38, 44, 47},       # SPACE: H_SHIP, A_WINGS, E_ALIEN, E_TURRET, Z_LASER, P_STAR
        1: {21, 27, 33, 40, 48},           # FLAPPY: H_BIRD, A_BEAK, E_PIPE, Z_PIPE, P_RING
        2: {22, 28, 34, 41, 51},           # BRICK: H_PADDLE, A_BUMPER, E_BRICK, Z_BRICK, P_COIN
        3: {23, 29, 37, 45, 46},           # SNAKE: H_VIPER, A_FANGS, E_DRONE, Z_NEON, P_APPLE
        4: {24, 30, 35, 42, 50},           # FROGGER: H_FROG, A_LEGS, E_CAR, Z_CAR, P_LILY
        5: {25, 31, 36, 43, 49},           # ASTEROID: H_DELTA, A_THRUST, E_METEOR, Z_ROCK, P_GEM
    }
    has_art = bool(part_ops & game_art_ops[game_id]) or has_pal

    # Check Game Logic mechanics
    if game_id == 0:    # SPACE
        has_mech = ((cfg.tools & 3) != 0) or (cfg.enemy == 1)
    elif game_id == 1:  # FLAPPY
        has_mech = (cfg.move == 0) or ((cfg.world_mask & 1) != 0)
    elif game_id == 2:  # BRICK
        has_mech = ((cfg.tools & 4) != 0) or ((cfg.world_mask & 2) != 0)
    elif game_id == 3:  # SNAKE
        has_mech = ((cfg.tools & 8) != 0) or (cfg.pickup == 2)
    elif game_id == 4:  # FROGGER
        has_mech = (cfg.move == 3) or ((cfg.world_mask & 4) != 0)
    else:               # ASTEROID
        has_mech = (cfg.move == 4) or (cfg.enemy == 2) or ((cfg.tools & 2) != 0)

    if role == "A":
        return has_art and has_mech
    elif role == "B":
        return has_art and has_mech
    else:  # C additive layer
        return has_mech or has_art


def check_multi_fusion(
    prog: Sequence[int],
    cfg: MixConfig,
    game_a: int,
    game_b: int,
    game_c: int,
    twist: int,
) -> Tuple[bool, Dict[str, bool]]:
    ok_a = game_signature_present(prog, cfg, game_a, "A")
    ok_b = game_signature_present(prog, cfg, game_b, "B")
    ok_c = True if game_c == 0 else game_signature_present(prog, cfg, game_c - 1, "C")
    ok_t = (cfg.twist == twist)
    return (ok_a and ok_b and ok_c and ok_t), {
        "game_a": ok_a,
        "game_b": ok_b,
        "game_c": ok_c,
        "twist": ok_t,
    }


def playtest_mix(
    prog: Sequence[int],
    game_a: int,
    game_b: int,
    game_c: int,
    twist: int,
    seed_u16: int,
    art_parts: Sequence[bytes],
    bg_ramps: Sequence[Sequence[int]],
    obj_ramps: Sequence[Sequence[int]],
    sin_lut: Sequence[int],
    frames: int = 220,
) -> Tuple[bool, str, Dict[str, object]]:
    ok_s, s_reason = check_bytecode_structure(prog)
    if not ok_s:
        return False, f"struct:{s_reason}", {}

    cfg, canvases, tiles, _bp, _op = compile_and_forge(prog, art_parts, bg_ramps, obj_ramps)
    ok_f, f_map = check_multi_fusion(prog, cfg, game_a, game_b, game_c, twist)

    pidx = prompt_index(game_a, game_b, game_c, twist)
    bot_sim = MixerSim(cfg, pidx, seed_u16, sin_lut)
    max_obj_seen = 0
    for _ in range(frames):
        bot_sim.step_frame(smart_bot_pad(bot_sim))
        n_obj = (
            sum(1 for e in bot_sim.ents if e.active)
            + sum(1 for p in bot_sim.pipes if p.active)
            + sum(bot_sim.bricks)
            + sum(1 for c in bot_sim.cars if c.active)
            + sum(1 for pk in bot_sim.pickups if pk.active)
            + sum(1 for bl in bot_sim.balls if bl.active)
        )
        if n_obj > max_obj_seen:
            max_obj_seen = n_obj
        if bot_sim.status != 0:
            break

    meta = {
        "fusion_ok": ok_f,
        "fusion": f_map,
        "bot_score": bot_sim.score,
        "bot_hp": bot_sim.hp,
        "bot_status": bot_sim.status,
        "max_obj_seen": max_obj_seen,
        "art_4bpp_crc16": crc16_ccitt(tiles),
    }
    if max_obj_seen < 2:
        return False, "not_lively", meta
    if bot_sim.status == 2 and bot_sim.frame < 60:
        return False, "instant_death", meta
    if bot_sim.score < 1 and bot_sim.status != 1:
        return False, "zero_score", meta
    return True, "ok", meta


# ---------------------------------------------------------------------------
# Crisp 256x224 Mode-1 Gameplay & Forged-Sprite RGB Renderer (for Visual QA)
# ---------------------------------------------------------------------------

def render_canvas_rgba(canvas: Sequence[int], obj_pal: Sequence[int]) -> Image.Image:
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    px = img.load()
    pal_rgb = [bgr555_to_rgb888(c) for c in obj_pal]
    for y in range(16):
        y16 = y * 16
        for x in range(16):
            ci = canvas[y16 + x] & 0x0F
            if ci != 0:
                r, g, b = pal_rgb[ci]
                px[x, y] = (r, g, b, 255)
    return img


def render_frame_rgb(
    sim: MixerSim,
    canvases: Sequence[Sequence[int]],
    bg_pal: Sequence[int],
    obj_pal: Sequence[int],
    game_a: int,
    game_b: int,
    game_c: int,
    twist: int,
    is_ood: bool,
) -> Image.Image:
    cfg = sim.cfg
    bg_rgb = [bgr555_to_rgb888(c) for c in bg_pal]
    obj_rgb = [bgr555_to_rgb888(c) for c in obj_pal]

    img = Image.new("RGB", (256, 224), bg_rgb[0])
    draw = ImageDraw.Draw(img)

    # Playfield BG pattern
    if cfg.bg == 0:  # STARS
        for i in range(42):
            sx = ((i * 67 + sim.frame * (1 + (i & 1))) % 240) + 8
            sy = ((i * 43 + 19) % 180) + 26
            col = bg_rgb[5 + (i % 3)] if (i & 1) == 0 else bg_rgb[13 + (i % 3)]
            draw.point((sx, sy), fill=col)
    elif cfg.bg == 1:  # SKY
        for band in range(6):
            y0 = 24 + band * 30
            draw.rectangle([8, y0, 247, min(207, y0 + 29)], fill=bg_rgb[min(7, band)])
        for c in range(4):
            cx = ((c * 72 - sim.frame // 2) % 240) + 8
            cy = 40 + (c % 2) * 28
            draw.rounded_rectangle([cx, cy, cx + 32, cy + 10], radius=4, fill=bg_rgb[13])
    elif cfg.bg == 2:  # GRID
        for gx in range(8, 248, 24):
            draw.line([(gx, 24), (gx, 207)], fill=bg_rgb[2])
        for gy in range(24, 208, 24):
            draw.line([(8, gy), (247, gy)], fill=bg_rgb[10])
    else:  # HIGHWAY
        for li, ly in enumerate(LANE_Y):
            draw.rectangle([8, ly - 4, 247, ly + 19], fill=bg_rgb[2])
            for dx in range(12, 244, 24):
                x0 = ((dx + (sim.frame if li != 1 else -sim.frame)) % 240) + 8
                draw.rectangle([x0, ly + 6, min(246, x0 + 10), ly + 8], fill=bg_rgb[14])

    spr_imgs = [render_canvas_rgba(canvases[s], obj_pal) for s in range(4)]

    # World: Pipes (Slot 2: HAZARD)
    if cfg.world_mask & 1:
        half_g = PIPE_GAP[cfg.twist] >> 1
        for p in sim.pipes:
            px = p.x >> 8
            if 0 <= px <= 240:
                gap_top = p.gap_y - half_g
                gap_bot = p.gap_y + half_g
                for py in range(24, gap_top - 4, 16):
                    img.paste(spr_imgs[2], (px, py), spr_imgs[2])
                for py in range(gap_bot, 196, 16):
                    img.paste(spr_imgs[2], (px, py), spr_imgs[2])

    # World: Bricks (Slot 2 normally, Slot 1 if Pipes also active)
    if cfg.world_mask & 2:
        b_spr = spr_imgs[1] if (cfg.world_mask & 1) else spr_imgs[2]
        for bi in range(10):
            if sim.bricks[bi]:
                img.paste(b_spr, (BRICK_X[bi % 5], BRICK_Y[bi // 5]), b_spr)

    # World: Traffic (Slot 2 normally, Slot 1 if Pipes or Bricks also active)
    if cfg.world_mask & 4:
        c_spr = spr_imgs[1] if (cfg.world_mask & 3) else spr_imgs[2]
        for ci, car in enumerate(sim.cars):
            cx = car.x >> 8
            if 0 <= cx <= 240:
                img.paste(c_spr, (cx, LANE_Y[ci >> 1]), c_spr)

    # Neon Trail (blended glowing orbs)
    if cfg.tools & 8:
        for k in range(sim.trail_len - 1, 0, -1):
            tx, ty = sim.trail[k][0] >> 8, sim.trail[k][1] >> 8
            c_out = obj_rgb[8] if (k & 1) == 0 else obj_rgb[5]
            c_in = obj_rgb[10] if (k & 1) == 0 else obj_rgb[14]
            draw.ellipse([tx + 2, ty + 2, tx + 13, ty + 13], fill=c_out, outline=obj_rgb[1])
            draw.ellipse([tx + 5, ty + 5, tx + 10, ty + 10], fill=c_in)

    # Pickups (Slot 3: PICKUP)
    for pk in sim.pickups:
        if pk.active:
            img.paste(spr_imgs[3], (pk.x >> 8, pk.y >> 8), spr_imgs[3])

    # Dynamic Enemies (Slot 1: ENEMY)
    for e in sim.ents:
        if e.active:
            img.paste(spr_imgs[1], (e.x >> 8, e.y >> 8), spr_imgs[1])

    # Bouncing Energy Balls
    if cfg.tools & 4:
        for bl in sim.balls:
            if bl.active:
                bx, by = bl.x >> 8, bl.y >> 8
                draw.ellipse([bx + 2, by + 2, bx + 13, by + 13], fill=obj_rgb[12], outline=obj_rgb[1])
                draw.ellipse([bx + 4, by + 4, bx + 9, by + 9], fill=obj_rgb[15])

    # Bullets
    for b in sim.pbuls:
        if b.active:
            bx, by = b.x >> 8, b.y >> 8
            draw.rectangle([bx + 2, by + 1, bx + 5, by + 7], fill=obj_rgb[15], outline=obj_rgb[11])
    for b in sim.ebuls:
        if b.active:
            bx, by = b.x >> 8, b.y >> 8
            draw.ellipse([bx + 1, by + 1, bx + 6, by + 6], fill=obj_rgb[12], outline=obj_rgb[15])

    # Hero (Slot 0: HERO)
    hx, hy = sim.p_x >> 8, sim.p_y >> 8
    if sim.shield_timer > 0:
        draw.ellipse([hx - 3, hy - 3, hx + 18, hy + 18], outline=obj_rgb[15])
    img.paste(spr_imgs[0], (hx, hy), spr_imgs[0])

    # Top & Bottom SNES HUD bars
    draw.rectangle([0, 0, 255, 23], fill=(12, 16, 32))
    draw.line([(0, 23), (255, 23)], fill=(88, 164, 240))
    title = format_mashup(game_a, game_b, game_c, twist)
    draw.text((4, 3), title[:26], fill=(248, 224, 96))
    if is_ood:
        draw.rectangle([212, 2, 252, 12], fill=(24, 176, 224))
        draw.text((216, 2), "OOD", fill=(8, 12, 24))
    draw.text((4, 13), f"SC:{sim.score:02d}/{cfg.goal} HP:{sim.hp}/{cfg.hp_max} F:{sim.frame:03d}", fill=(224, 240, 255))

    draw.rectangle([0, 208, 255, 223], fill=(12, 16, 32))
    draw.line([(0, 208), (255, 208)], fill=(88, 164, 240))
    rule_txt = OP_NAMES[sim.last_rule_op] if sim.last_rule_op < M_OUT else "READY"
    rule_col = (96, 248, 144) if sim.rule_flash > 0 else (160, 184, 212)
    draw.text((4, 211), f"RULE:{rule_txt}", fill=rule_col)
    return img


# ---------------------------------------------------------------------------
# Synthetic Model & Golden Manifest Exporter (for Immediate ROM Bring-Up)
# ---------------------------------------------------------------------------

def build_synthetic_model(seed: int = 1993) -> GMIXModel:
    """Build a deterministic, valid 54,920 B GMIX v1 binary for ROM bring-up."""
    rng = random.Random(seed)
    emb = [[rng.randint(-40, 40) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]

    def rand_block(rows: int, cols: int, mult: int) -> TernaryBlock:
        w = [[rng.choice((-1, 0, 0, 1)) for _ in range(cols)] for _ in range(rows)]
        b = [rng.randint(-12, 12) for _ in range(rows)]
        return TernaryBlock(rows=rows, cols=cols, weights=w, bias=b, mult_q15=mult)

    layers = [
        LayerBlocks(
            w_z=rand_block(D_MODEL, D_MODEL, 480),
            w_h=rand_block(D_MODEL, D_MODEL, 480),
            w_o=rand_block(D_MODEL, D_MODEL, 640),
            w_up=rand_block(D_FF, D_MODEL, 640),
            w_dn=rand_block(D_MODEL, D_FF, 640),
        )
        for _ in range(N_LAYERS)
    ]
    lm_head = rand_block(M_OUT, D_MODEL, 420)
    # Bias ART_DONE and HALT slightly so synthetic tests exercise both Part 1 & Part 2 cleanly
    lm_head.bias[OP_ART_DONE] = 18
    lm_head.bias[OP_HALT] = 12

    bg_ramps, obj_ramps = build_pal_ramps()
    return GMIXModel(
        ood_mask=build_ood_mask(),
        ood_showcase=list(OOD_SHOWCASE),
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(temp=0.70),
        sin_lut=build_sin_lut(),
        bg_ramps=bg_ramps,
        obj_ramps=obj_ramps,
        art_parts=build_art_parts(),
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def export_golden(
    model: GMIXModel,
    bin_path: Path,
    manifest_path: Path,
    cases: Optional[Sequence[Tuple[int, int, int, int, int]]] = None,
) -> Dict[str, object]:
    """Pack GMIX v1 binary and export bit-exact golden verification vectors."""
    raw = model.pack()
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_bytes(raw)
    reloaded = GMIXModel.unpack(raw)
    crc = struct.unpack_from("<H", raw, 0x20)[0]

    if cases is None:
        # 8 headline strictly held-out [OOD] mashups (both 2-game and 3-game!)
        cases = [
            (1, 0, 0, 0, 0),  # FLAPPY + SPACE (CLASSIC) [OOD]
            (1, 0, 3, 2, 1),  # FLAPPY + SPACE + BRICK (TURBO) [OOD]
            (3, 4, 0, 0, 2),  # SNAKE + FROGGER (CLASSIC) [OOD]
            (3, 4, 1, 3, 3),  # SNAKE + FROGGER + SPACE (CHAOS) [OOD]
            (2, 0, 0, 0, 4),  # BRICK + SPACE (CLASSIC) [OOD]
            (2, 5, 2, 1, 5),  # BRICK + ASTEROID + FLAPPY (LOW-GRAV) [OOD]
            (1, 2, 0, 0, 6),  # FLAPPY + BRICK (CLASSIC) [OOD]
            (0, 3, 5, 0, 7),  # SPACE + SNAKE + FROGGER (CLASSIC) [OOD]
        ]

    entries: List[Dict[str, object]] = []
    for ga, gb, gc, tw, seed in cases:
        prog, rng_after, pidx = generate_program(reloaded, ga, gb, gc, tw, seed)
        cfg, canvases, tiles_4bpp, bg_pal, obj_pal = compile_and_forge(
            prog, reloaded.art_parts, reloaded.bg_ramps, reloaded.obj_ramps
        )
        ok_p, p_reason, p_meta = playtest_mix(
            prog, ga, gb, gc, tw, seed,
            reloaded.art_parts, reloaded.bg_ramps, reloaded.obj_ramps, reloaded.sin_lut
        )
        # Run 120 frames under deterministic_test_pad for bit-exact bsnes parity
        sim = MixerSim(cfg, pidx, seed, reloaded.sin_lut)
        snap_f60 = None
        for f in range(1, 121):
            sim.step_frame(deterministic_test_pad(f, cfg.move))
            if f == 60:
                snap_f60 = sim.snapshot()
        snap_f120 = sim.snapshot()

        entries.append({
            "label": format_mashup(ga, gb, gc, tw),
            "game_a": ga,
            "game_b": gb,
            "game_c": gc,
            "twist": tw,
            "prompt_idx": pidx,
            "is_ood": is_ood_prompt(reloaded.ood_mask, pidx),
            "seed": seed,
            "prog_len": len(prog),
            "prog_bytes": prog,
            "prog_mnemonics": [OP_NAMES[op] for op in prog],
            "rng_after": rng_after,
            "art_4bpp_crc16": crc16_ccitt(tiles_4bpp),
            "art_4bpp_sha256": hashlib.sha256(tiles_4bpp).hexdigest(),
            "art_4bpp_hex": tiles_4bpp.hex(),
            "bg_pal_u16": bg_pal,
            "obj_pal_u16": obj_pal,
            "compiled_cfg": {
                "pal_a": cfg.pal_a,
                "pal_b": cfg.pal_b,
                "bg": cfg.bg,
                "move": cfg.move,
                "spd": cfg.spd,
                "tools": cfg.tools,
                "world_mask": cfg.world_mask,
                "enemy": cfg.enemy,
                "efire": cfg.efire,
                "rate": cfg.rate,
                "pickup": cfg.pickup,
                "score_mask": cfg.score_mask,
                "goal": cfg.goal,
                "hp_max": cfg.hp_max,
                "twist": cfg.twist,
            },
            "playtest_ok": ok_p,
            "playtest_reason": p_reason,
            "fusion_ok": p_meta.get("fusion_ok", False),
            "snap_f60": snap_f60,
            "snap_f120": snap_f120,
        })

    manifest = {
        "spec": "GMIX v1",
        "total_bytes": len(raw),
        "crc16": crc,
        "crc16_hex": f"0x{crc:04X}",
        "n_train_mashups": len(TRAIN_TRIPLES) * N_TWISTS,
        "n_ood_mashups": len(OOD_TRIPLES) * N_TWISTS,
        "cases": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="GMIX v1 Reference Self-Test & Synthetic Exporter")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--synthetic", action="store_true", help="Export synthetic_mixer.bin & synthetic_golden.json")
    args = ap.parse_args()

    model = build_synthetic_model()
    raw = model.pack()
    reloaded = GMIXModel.unpack(raw)
    assert reloaded.pack() == raw, "Pack/unpack roundtrip mismatch!"
    print(f"GMIX v1 binary self-test OK: {len(raw)} B (0x{len(raw):04X}), CRC16=0x{struct.unpack_from('<H', raw, 0x20)[0]:04X}")
    print(f"OOD Split: {len(TRAIN_TRIPLES)*4} TRAIN mashups, {len(OOD_TRIPLES)*4} OOD mashups ({100.0*len(OOD_TRIPLES)/252:.1f}% OOD)")

    if args.synthetic:
        bin_path = args.out_dir / "synthetic_mixer.bin"
        man_path = args.out_dir / "synthetic_golden.json"
        man = export_golden(model, bin_path, man_path)
        print(f"Exported {bin_path} ({man['total_bytes']} B, CRC16={man['crc16_hex']})")
        print(f"Exported {man_path} ({len(man['cases'])} OOD golden cases)")
        for c in man["cases"]:
            f60, f120 = c["snap_f60"], c["snap_f120"]
            print(
                f"  {c['label']:34s} pidx={c['prompt_idx']:4d} OOD={c['is_ood']} len={c['prog_len']:2d}B "
                f"artCRC=0x{c['art_4bpp_crc16']:04X} f60=0x{f60['state_crc16']:04X} f120=0x{f120['state_crc16']:04X}"
            )


if __name__ == "__main__":
    main()
