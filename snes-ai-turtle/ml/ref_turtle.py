"""Bit-exact pure-integer reference for TRTL v3 (SNES + SuperFX True Conceptual Fusion).

Implements EVERY equation in snes-ai-turtle/ml/SPEC.md bit-for-bit:
- Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN conceptual-fusion code-gen LLM
  (L=3, D=96, D_ff=96, V=82, M_out=56, 4-token prefill <SUBJECT> <ELEMENT> <FORM> <ACCENT>,
  1,280 fused combinations, 384 strictly held-out OOD fusions across 24 complete
  (SUBJECT, ELEMENT) pairs, 46,904 B = 0xB738 single-bank TRTL v3 binary).
- Engine B: 56-opcode expressive Turtle / Vector Drawing VM on 160x128 Mode 3 canvas
  (Q10.6 fixed-point, 24 discrete headings, clipped Bresenham lines, midpoint circles &
  filled discs, filled rects, upright & inverted 45-deg triangles, filled diamonds
  DIAM_8/DIAM_14, 8-way sparkle STAR_8, horizontal MIRROR_X around x=80, double-thick
  RING_16, 4-deep state stack, 1-deep bounded REP loops, MAX_VM_STEPS=640).
- Binary pack/unpack, CRC-16/CCITT verification, OOD_MASK[160] & uint16 OOD_SHOWCASE[16],
  golden manifest export, and synthetic fixture generator for early GSU-2 bring-up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image

# =============================================================================
# Constants matching SPEC.md verbatim (TRTL v3)
# =============================================================================

MAGIC = b"TRTL"
VERSION = 3

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
M_OUT = 56

N_SUBJECTS = 10
N_ELEMENTS = 8
N_FORMS = 4
N_ACCENTS = 4
N_COMBOS = N_SUBJECTS * N_ELEMENTS * N_FORMS * N_ACCENTS  # 1,280

SUBJ_TOK_BASE = M_OUT                       # 56..65
ELEM_TOK_BASE = SUBJ_TOK_BASE + N_SUBJECTS  # 66..73
FORM_TOK_BASE = ELEM_TOK_BASE + N_ELEMENTS  # 74..77
ACC_TOK_BASE = FORM_TOK_BASE + N_FORMS      # 78..81
VOCAB_SIZE = ACC_TOK_BASE + N_ACCENTS       # 82

TOP_K = 8
MIN_LEN = 16
MAX_LEN = 64

CANVAS_W = 160
CANVAS_H = 128
CANVAS_CLEAR_IDX = 7
MAX_VM_STEPS = 640

HOME_X_FP = 80 << 6  # 5120 (Q10.6)
HOME_Y_FP = 64 << 6  # 4096 (Q10.6)

# Fixed binary section offsets (TRTL v3, 46,904 B = 0xB738)
HEADER_SIZE = 64
OFF_LUTS = 0x0100
OFF_SIGMOID = 0x0100
OFF_TANH = 0x0200
OFF_EXP = 0x0300
OFF_DX_Q6 = 0x0400
OFF_DY_Q6 = 0x0418
OFF_PALETTES = 0x0430       # 256 B: PALETTES[8][16] uint16 LE BGR555
OFF_OOD_MASK = 0x0530       # 160 B: 1,280-bit LSB-first OOD bitmap
OFF_OOD_SHOWCASE = 0x05D0   # 32 B: 16 x uint16 LE prompt_idx, 0xFFFF-terminated
OFF_OOD_SEEDS = 0x05F0      # 16 B: uint8 recommended seed per showcase entry
OFF_EMB = 0x0600            # 7,872 B: EMB[82][96] int8 (ends 0x24C0)
OFF_LAYERS = 0x2500         # 36,030 B: 3 x 12,010 B (page-aligned!)
OFF_LM_HEAD = 0xB1BE        # 1,402 B: 56 x 96 ternary block
TOTAL_BYTES = 0xB738        # 46,904 B

OOD_MASK_BYTES = N_COMBOS // 8  # 160
OOD_SHOWCASE_LEN = 16

# Opcode table (0..55): 0..49 identical to v2 + 50..55 new geometry opcodes
OP_NAMES: Tuple[str, ...] = (
    # 0..4: FWD
    "FWD_4", "FWD_8", "FWD_16", "FWD_24", "FWD_32",
    # 5..8: JMP
    "JMP_4", "JMP_8", "JMP_16", "JMP_24",
    # 9..14: Turn right
    "TR_15", "TR_30", "TR_45", "TR_60", "TR_90", "TR_120",
    # 15..20: Turn left
    "TL_15", "TL_30", "TL_45", "TL_60", "TL_90", "TL_120",
    # 21..23: Nav & stack
    "HOME", "PUSH", "POP",
    # 24..26: Circle outline
    "CIRC_6", "CIRC_12", "CIRC_20",
    # 27..29: Filled disc
    "DISC_4", "DISC_8", "DISC_14",
    # 30..32: Filled rect
    "RECT_12", "RECT_20", "RECT_32",
    # 33..34: Filled upright 45-deg triangle
    "TRI_14", "TRI_24",
    # 35..39: Bounded 1-deep loops
    "REP_4", "REP_6", "REP_8", "REP_12", "END_REP",
    # 40..47: Colors
    "COL_0", "COL_1", "COL_2", "COL_3", "COL_4", "COL_5", "COL_6", "COL_7",
    # 48..49: Control
    "HALT", "NOP",
    # 50..55: New v3 high-leverage geometry opcodes
    "DIAM_8", "DIAM_14", "STAR_8", "INV_TRI_14", "MIRROR_X", "RING_16",
)
assert len(OP_NAMES) == M_OUT
OP_ID: Dict[str, int] = {name: idx for idx, name in enumerate(OP_NAMES)}

SUBJECT_NAMES: Tuple[str, ...] = (
    "CAT", "CASTLE", "ROCKET", "TREE", "FLOWER",
    "ROBOT", "SHIP", "OWL", "DRAGON", "CROWN",
)
ELEMENT_NAMES: Tuple[str, ...] = (
    "CLASSIC", "ICE", "FIRE", "CYBER",
    "FLORAL", "ROYAL", "SPOOKY", "COSMIC",
)
FORM_NAMES: Tuple[str, ...] = ("BALANCED", "CHIBI", "TALL", "WIDE")
ACCENT_NAMES: Tuple[str, ...] = ("PURE", "HALO", "SHARDS", "CREST")

assert len(SUBJECT_NAMES) == N_SUBJECTS
assert len(ELEMENT_NAMES) == N_ELEMENTS
assert len(FORM_NAMES) == N_FORMS
assert len(ACCENT_NAMES) == N_ACCENTS

SUBJ_ID: Dict[str, int] = {n: i for i, n in enumerate(SUBJECT_NAMES)}
ELEM_ID: Dict[str, int] = {n: i for i, n in enumerate(ELEMENT_NAMES)}
FORM_ID: Dict[str, int] = {n: i for i, n in enumerate(FORM_NAMES)}
ACC_ID: Dict[str, int] = {n: i for i, n in enumerate(ACCENT_NAMES)}

FWD_DISTS: Tuple[int, ...] = (4, 8, 16, 24, 32)
JMP_DISTS: Tuple[int, ...] = (4, 8, 16, 24)
TR_DELTAS: Tuple[int, ...] = (1, 2, 3, 4, 6, 8)
TL_DELTAS: Tuple[int, ...] = (23, 22, 21, 20, 18, 16)
CIRC_RADII: Tuple[int, ...] = (6, 12, 20)
DISC_RADII: Tuple[int, ...] = (4, 8, 14)
RECT_DIMS: Tuple[Tuple[int, int], ...] = ((12, 12), (20, 20), (32, 24))
TRI_HEIGHTS: Tuple[int, ...] = (8, 13)
REP_COUNTS: Tuple[int, ...] = (4, 6, 8, 12)
DIAM_RADII: Tuple[int, ...] = (4, 7)

HALT_ID = OP_ID["HALT"]
NOP_ID = OP_ID["NOP"]

# =============================================================================
# Strict Zero-Leakage OOD Split: 24 Complete (SUBJECT, ELEMENT) Pairs x 16 = 384
# Balanced: EXACTLY 3 held-out subjects per ELEMENT, 2-3 held-out elements per SUBJECT
# =============================================================================

OOD_SUBJ_ELEM_PAIRS: Tuple[Tuple[int, int], ...] = (
    # CLASSIC (3)
    (SUBJ_ID["ROBOT"], ELEM_ID["CLASSIC"]),
    (SUBJ_ID["SHIP"], ELEM_ID["CLASSIC"]),
    (SUBJ_ID["FLOWER"], ELEM_ID["CLASSIC"]),
    # ICE (3)
    (SUBJ_ID["CAT"], ELEM_ID["ICE"]),
    (SUBJ_ID["DRAGON"], ELEM_ID["ICE"]),
    (SUBJ_ID["FLOWER"], ELEM_ID["ICE"]),
    # FIRE (3)
    (SUBJ_ID["CASTLE"], ELEM_ID["FIRE"]),
    (SUBJ_ID["SHIP"], ELEM_ID["FIRE"]),
    (SUBJ_ID["TREE"], ELEM_ID["FIRE"]),
    # CYBER (3)
    (SUBJ_ID["CASTLE"], ELEM_ID["CYBER"]),
    (SUBJ_ID["CAT"], ELEM_ID["CYBER"]),
    (SUBJ_ID["TREE"], ELEM_ID["CYBER"]),
    # FLORAL (3)
    (SUBJ_ID["ROCKET"], ELEM_ID["FLORAL"]),
    (SUBJ_ID["ROBOT"], ELEM_ID["FLORAL"]),
    (SUBJ_ID["DRAGON"], ELEM_ID["FLORAL"]),
    # ROYAL (3)
    (SUBJ_ID["CAT"], ELEM_ID["ROYAL"]),
    (SUBJ_ID["ROCKET"], ELEM_ID["ROYAL"]),
    (SUBJ_ID["OWL"], ELEM_ID["ROYAL"]),
    # SPOOKY (3)
    (SUBJ_ID["CROWN"], ELEM_ID["SPOOKY"]),
    (SUBJ_ID["CASTLE"], ELEM_ID["SPOOKY"]),
    (SUBJ_ID["OWL"], ELEM_ID["SPOOKY"]),
    # COSMIC (3)
    (SUBJ_ID["OWL"], ELEM_ID["COSMIC"]),
    (SUBJ_ID["ROCKET"], ELEM_ID["COSMIC"]),
    (SUBJ_ID["CROWN"], ELEM_ID["COSMIC"]),
)
OOD_SUBJ_ELEM_SET = set(OOD_SUBJ_ELEM_PAIRS)
assert len(OOD_SUBJ_ELEM_SET) == 24

# 12 headline strictly held-out OOD true conceptual fusions (first 6 = ROM showcase!)
DEFAULT_OOD_SHOWCASE_QUADS: Tuple[Tuple[int, int, int, int], ...] = (
    (SUBJ_ID["CAT"], ELEM_ID["ICE"], FORM_ID["CHIBI"], ACC_ID["SHARDS"]),
    (SUBJ_ID["CASTLE"], ELEM_ID["FIRE"], FORM_ID["TALL"], ACC_ID["CREST"]),
    (SUBJ_ID["ROCKET"], ELEM_ID["FLORAL"], FORM_ID["BALANCED"], ACC_ID["HALO"]),
    (SUBJ_ID["TREE"], ELEM_ID["CYBER"], FORM_ID["WIDE"], ACC_ID["SHARDS"]),
    (SUBJ_ID["DRAGON"], ELEM_ID["ICE"], FORM_ID["WIDE"], ACC_ID["CREST"]),
    (SUBJ_ID["OWL"], ELEM_ID["COSMIC"], FORM_ID["BALANCED"], ACC_ID["HALO"]),
    (SUBJ_ID["CAT"], ELEM_ID["CYBER"], FORM_ID["BALANCED"], ACC_ID["HALO"]),
    (SUBJ_ID["SHIP"], ELEM_ID["FIRE"], FORM_ID["WIDE"], ACC_ID["SHARDS"]),
    (SUBJ_ID["ROBOT"], ELEM_ID["FLORAL"], FORM_ID["CHIBI"], ACC_ID["CREST"]),
    (SUBJ_ID["FLOWER"], ELEM_ID["ICE"], FORM_ID["TALL"], ACC_ID["HALO"]),
    (SUBJ_ID["CROWN"], ELEM_ID["SPOOKY"], FORM_ID["WIDE"], ACC_ID["SHARDS"]),
    (SUBJ_ID["CASTLE"], ELEM_ID["CYBER"], FORM_ID["BALANCED"], ACC_ID["PURE"]),
)


def encode_prompt_idx(subj_id: int, elem_id: int, form_id: int, acc_id: int) -> int:
    assert 0 <= subj_id < N_SUBJECTS
    assert 0 <= elem_id < N_ELEMENTS
    assert 0 <= form_id < N_FORMS
    assert 0 <= acc_id < N_ACCENTS
    return (((subj_id * N_ELEMENTS + elem_id) * N_FORMS + form_id) * N_ACCENTS + acc_id)


def decode_prompt_idx(prompt_idx: int) -> Tuple[int, int, int, int]:
    assert 0 <= prompt_idx < N_COMBOS
    acc_id = prompt_idx & 3
    rem = prompt_idx >> 2
    form_id = rem & 3
    rem >>= 2
    elem_id = rem & 7
    subj_id = rem >> 3
    return subj_id, elem_id, form_id, acc_id


def format_prompt_label(subj_id: int, elem_id: int, form_id: int, acc_id: int) -> str:
    s = SUBJECT_NAMES[subj_id]
    e = ELEMENT_NAMES[elem_id]
    f = FORM_NAMES[form_id]
    a = ACCENT_NAMES[acc_id]
    return f"{s}+{e} · {f} · {a}"


def is_ood_quad(subj_id: int, elem_id: int, form_id: int = 0, acc_id: int = 0) -> bool:
    return (subj_id, elem_id) in OOD_SUBJ_ELEM_SET


def build_ood_mask() -> List[int]:
    """Build 160-byte (1,280-bit) LSB-first OOD bitmap."""
    mask = [0] * OOD_MASK_BYTES
    count = 0
    for s in range(N_SUBJECTS):
        for e in range(N_ELEMENTS):
            for f in range(N_FORMS):
                for a in range(N_ACCENTS):
                    if is_ood_quad(s, e, f, a):
                        idx = encode_prompt_idx(s, e, f, a)
                        mask[idx >> 3] |= 1 << (idx & 7)
                        count += 1
    assert count == 384, f"Expected 384 OOD combos, got {count}"
    return mask


def is_ood_from_mask(ood_mask: Sequence[int], prompt_idx: int) -> bool:
    return bool((ood_mask[prompt_idx >> 3] >> (prompt_idx & 7)) & 1)


def build_default_ood_showcase() -> Tuple[List[int], List[int]]:
    idxs = [encode_prompt_idx(s, e, f, a) for s, e, f, a in DEFAULT_OOD_SHOWCASE_QUADS]
    for s, e, f, a in DEFAULT_OOD_SHOWCASE_QUADS:
        assert is_ood_quad(s, e, f, a), f"Showcase quad {(s, e, f, a)} is not OOD!"
    showcase = idxs + [0xFFFF] * (OOD_SHOWCASE_LEN - len(idxs))
    seeds = [0] * OOD_SHOWCASE_LEN
    return showcase, seeds


# =============================================================================
# Exact Integer Helpers & Lookup Tables
# =============================================================================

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


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    r5 = (r >> 3) & 0x1F
    g5 = (g >> 3) & 0x1F
    b5 = (b >> 3) & 0x1F
    return (b5 << 10) | (g5 << 5) | r5


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r5 = c & 0x1F
    g5 = (c >> 5) & 0x1F
    b5 = (c >> 10) & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))


def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float = 0.65) -> List[int]:
    denom = 16.0 * temp
    lut = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    lut[0] = 31
    return lut


def build_dir_luts() -> Tuple[List[int], List[int]]:
    dx = [int(round(64.0 * math.sin(2.0 * math.pi * a / 24.0))) for a in range(24)]
    dy = [int(round(-64.0 * math.cos(2.0 * math.pi * a / 24.0))) for a in range(24)]
    return dx, dy


DX_Q6, DY_Q6 = build_dir_luts()


def build_palettes() -> List[List[int]]:
    """Build 8 curated 16-color SNES BGR555 ELEMENT palettes (CGRAM 0..15)."""
    shared_hud = [
        0x1041,  # 0: #080A10 dark outer screen backdrop
        0x7FFF,  # 1: #F8F8F8 HUD white
        0x273F,  # 2: #F8C848 HUD gold
        0x45EE,  # 3: #707888 HUD muted gray
        0x7F64,  # 4: #20E8F8 HUD cyan
        0x2F47,  # 5: #38D058 HUD emerald
        0x2908,  # 6: #404050 HUD border frame
    ]

    # Each entry: (sky_PAL7, [COL_0..COL_7]) in RGB888
    # Universal semantic color roles across all 8 elements:
    #   COL_0: primary bright / snow / ivory / starlight
    #   COL_1: secondary structural mid-tone
    #   COL_2: primary elemental hero accent
    #   COL_3: luminous glow / gold / diamond frost / solar core
    #   COL_4: energy / nature / flame orange / tron cyan / emerald / pulsar cyan
    #   COL_5: secondary vivid accent / sky / ember amber / matrix green
    #   COL_6: tertiary warm detail / frost pink / magma scarlet / orchid
    #   COL_7: deep shadow / contrast / obsidian / bark / fjord cobalt
    themes = [
        # 0: CLASSIC — 16-bit SNES Storybook
        (
            (20, 32, 68),
            [
                (240, 240, 232),  # COL_0: ivory white
                (128, 144, 176),  # COL_1: cool slate stone
                (232, 88, 64),    # COL_2: vermilion crimson-ginger
                (248, 216, 64),   # COL_3: warm golden yellow
                (56, 192, 88),    # COL_4: lush emerald green
                (56, 200, 240),   # COL_5: bright sky cyan
                (240, 104, 168),  # COL_6: blossom rose pink
                (144, 88, 48),    # COL_7: warm oak wood
            ],
        ),
        # 1: ICE — Glacial Frost / Snow Crystal
        (
            (8, 24, 48),
            [
                (240, 248, 255),  # COL_0: glacier snow white
                (120, 176, 232),  # COL_1: frosted glacier blue
                (72, 224, 248),   # COL_2: crystal ice cyan
                (192, 248, 255),  # COL_3: diamond frost glint
                (64, 232, 192),   # COL_4: arctic aurora teal
                (144, 152, 248),  # COL_5: polar periwinkle
                (224, 152, 232),  # COL_6: aurora frost pink
                (40, 80, 144),    # COL_7: deep fjord cobalt
            ],
        ),
        # 2: FIRE — Volcanic Obsidian & Molten Flame
        (
            (28, 8, 12),
            [
                (248, 240, 200),  # COL_0: incandescent ash-gold
                (104, 60, 68),    # COL_1: charred volcanic basalt
                (232, 48, 40),    # COL_2: molten lava crimson
                (248, 224, 56),   # COL_3: blazing solar gold
                (248, 128, 32),   # COL_4: roaring flame orange
                (248, 176, 48),   # COL_5: glowing ember amber
                (248, 88, 72),    # COL_6: magma scarlet
                (56, 32, 40),     # COL_7: dark obsidian charcoal
            ],
        ),
        # 3: CYBER — Neon Mecha & Circuit Grid
        (
            (8, 8, 28),
            [
                (240, 248, 255),  # COL_0: laser white
                (72, 80, 144),    # COL_1: cyber gunmetal steel
                (248, 40, 168),   # COL_2: hot neon magenta
                (248, 240, 56),   # COL_3: acid laser yellow
                (24, 240, 248),   # COL_4: electric tron cyan
                (48, 248, 136),   # COL_5: hyper matrix green
                (248, 112, 48),   # COL_6: synthwave orange
                (40, 36, 96),     # COL_7: midnight circuit navy
            ],
        ),
        # 4: FLORAL — Living Botanical Blossom
        (
            (12, 36, 36),
            [
                (248, 244, 224),  # COL_0: petal cream ivory
                (112, 176, 120),  # COL_1: soft botanical sage
                (248, 96, 160),   # COL_2: vibrant rose blossom
                (248, 216, 64),   # COL_3: sunny pollen gold
                (48, 200, 88),    # COL_4: lush leaf emerald
                (112, 208, 248),  # COL_5: morning dew sky
                (248, 136, 96),   # COL_6: hibiscus coral-peach
                (128, 80, 48),    # COL_7: rich garden bark
            ],
        ),
        # 5: ROYAL — Imperial Gold & Gemstone Filigree
        (
            (28, 12, 32),
            [
                (248, 240, 216),  # COL_0: marble alabaster
                (136, 72, 200),   # COL_1: imperial velvet purple
                (224, 48, 72),    # COL_2: crown ruby crimson
                (248, 208, 56),   # COL_3: radiant 24k gold
                (56, 192, 112),   # COL_4: regal emerald
                (72, 160, 248),   # COL_5: royal sapphire
                (248, 152, 56),   # COL_6: gilded amber
                (128, 88, 48),    # COL_7: burnished bronze
            ],
        ),
        # 6: SPOOKY — Haunted Gothic Twilight
        (
            (16, 8, 24),
            [
                (232, 232, 216),  # COL_0: ghostly bone ivory
                (96, 72, 128),    # COL_1: gothic stone purple
                (216, 40, 72),    # COL_2: blood crimson
                (152, 248, 64),   # COL_3: eerie ectoplasm lime
                (64, 224, 152),   # COL_4: spectral mint glow
                (168, 112, 248),  # COL_5: moonlit amethyst
                (248, 128, 32),   # COL_6: jack-o-lantern orange
                (56, 44, 72),     # COL_7: abyssal charcoal
            ],
        ),
        # 7: COSMIC — Celestial Nebula & Starlight
        (
            (8, 8, 28),
            [
                (248, 248, 255),  # COL_0: starlight white
                (96, 64, 184),    # COL_1: deep nebula indigo
                (232, 72, 208),   # COL_2: supernova magenta
                (248, 224, 88),   # COL_3: celestial starlight gold
                (48, 224, 248),   # COL_4: pulsar cyan
                (88, 144, 248),   # COL_5: aurora cosmic blue
                (248, 128, 168),  # COL_6: nebula orchid pink
                (48, 32, 104),    # COL_7: deep void purple
            ],
        ),
    ]

    palettes: List[List[int]] = []
    for sky_rgb, cols in themes:
        pal = list(shared_hud)
        pal.append(rgb888_to_bgr555(*sky_rgb))
        for r, g, b in cols:
            pal.append(rgb888_to_bgr555(r, g, b))
        assert len(pal) == 16
        palettes.append(pal)
    assert len(palettes) == N_ELEMENTS
    return palettes


# =============================================================================
# Engine B: Bit-Exact 56-Opcode Turtle / Vector Drawing VM (with MIRROR_X)
# =============================================================================

@dataclass
class VMResult:
    fb: bytearray          # 20,480 bytes (160x128 row-major palette indices)
    vm_steps: int          # total executed instructions (<= 640)
    final_x_fp: int
    final_y_fp: int
    final_ang: int
    final_col: int
    final_sp: int
    final_mirror_x: int
    oob_plots: int         # count of clipped out-of-bounds pixels
    drawn_pixels: int      # non-background pixels in final fb

    def fb_sha256(self) -> str:
        return hashlib.sha256(bytes(self.fb)).hexdigest()


def _plot_raw(fb: bytearray, x: int, y: int, col: int, oob: List[int]) -> None:
    if 0 <= x < CANVAS_W and 0 <= y < CANVAS_H:
        fb[y * CANVAS_W + x] = col
    else:
        oob[0] += 1


def _plot_clipped(fb: bytearray, x: int, y: int, col: int, oob: List[int], mirror_x: int) -> None:
    _plot_raw(fb, x, y, col, oob)
    if mirror_x:
        _plot_raw(fb, CANVAS_W - x, y, col, oob)


def _hline_raw(fb: bytearray, x0: int, x1: int, y: int, col: int, oob: List[int]) -> None:
    if y < 0 or y >= CANVAS_H or x0 > x1:
        if x0 <= x1:
            oob[0] += (x1 - x0 + 1)
        return
    if x1 < 0 or x0 >= CANVAS_W:
        oob[0] += (x1 - x0 + 1)
        return
    xa = 0 if x0 < 0 else x0
    xb = (CANVAS_W - 1) if x1 >= CANVAS_W else x1
    oob[0] += (xa - x0) + (x1 - xb)
    row_off = y * CANVAS_W
    fb[row_off + xa : row_off + xb + 1] = bytes([col]) * (xb - xa + 1)


def _hline(fb: bytearray, x0: int, x1: int, y: int, col: int, oob: List[int], mirror_x: int) -> None:
    _hline_raw(fb, x0, x1, y, col, oob)
    if mirror_x:
        _hline_raw(fb, CANVAS_W - x1, CANVAS_W - x0, y, col, oob)


def _draw_line(
    fb: bytearray, x0: int, y0: int, x1: int, y1: int, col: int, oob: List[int], mirror_x: int
) -> None:
    dx = abs(x1 - x0)
    sx = 1 if x0 < x1 else -1
    dy = -abs(y1 - y0)
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        _plot_clipped(fb, x, y, col, oob, mirror_x)
        if x == x1 and y == y1:
            break
        e2 = err << 1
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def _draw_circ(fb: bytearray, cx: int, cy: int, r: int, col: int, oob: List[int], mirror_x: int) -> None:
    x = r
    y = 0
    d = 1 - r
    while x >= y:
        _plot_clipped(fb, cx + x, cy + y, col, oob, mirror_x)
        _plot_clipped(fb, cx - x, cy + y, col, oob, mirror_x)
        _plot_clipped(fb, cx + x, cy - y, col, oob, mirror_x)
        _plot_clipped(fb, cx - x, cy - y, col, oob, mirror_x)
        _plot_clipped(fb, cx + y, cy + x, col, oob, mirror_x)
        _plot_clipped(fb, cx - y, cy + x, col, oob, mirror_x)
        _plot_clipped(fb, cx + y, cy - x, col, oob, mirror_x)
        _plot_clipped(fb, cx - y, cy - x, col, oob, mirror_x)
        y += 1
        if d < 0:
            d += (y << 1) + 1
        else:
            x -= 1
            d += ((y - x) << 1) + 1


def _draw_disc(fb: bytearray, cx: int, cy: int, r: int, col: int, oob: List[int], mirror_x: int) -> None:
    x = r
    y = 0
    d = 1 - r
    while x >= y:
        _hline(fb, cx - x, cx + x, cy + y, col, oob, mirror_x)
        _hline(fb, cx - x, cx + x, cy - y, col, oob, mirror_x)
        _hline(fb, cx - y, cx + y, cy + x, col, oob, mirror_x)
        _hline(fb, cx - y, cx + y, cy - x, col, oob, mirror_x)
        y += 1
        if d < 0:
            d += (y << 1) + 1
        else:
            x -= 1
            d += ((y - x) << 1) + 1


def _draw_rect(
    fb: bytearray, cx: int, cy: int, w: int, h: int, col: int, oob: List[int], mirror_x: int
) -> None:
    x0 = cx - (w >> 1)
    x1 = x0 + w - 1
    y0 = cy - (h >> 1)
    for row in range(h):
        _hline(fb, x0, x1, y0 + row, col, oob, mirror_x)


def _draw_tri(fb: bytearray, cx: int, cy: int, h: int, col: int, oob: List[int], mirror_x: int) -> None:
    y0 = cy - (h >> 1)
    for row in range(h):
        _hline(fb, cx - row, cx + row, y0 + row, col, oob, mirror_x)


def _draw_inv_tri(fb: bytearray, cx: int, cy: int, h: int, col: int, oob: List[int], mirror_x: int) -> None:
    y0 = cy - (h >> 1)
    for row in range(h):
        span = (h - 1) - row
        _hline(fb, cx - span, cx + span, y0 + row, col, oob, mirror_x)


def _draw_diam(fb: bytearray, cx: int, cy: int, r: int, col: int, oob: List[int], mirror_x: int) -> None:
    for dy in range(-r, r + 1):
        span = r - abs(dy)
        _hline(fb, cx - span, cx + span, cy + dy, col, oob, mirror_x)


def _draw_star8(fb: bytearray, cx: int, cy: int, col: int, oob: List[int], mirror_x: int) -> None:
    _hline(fb, cx - 4, cx + 4, cy, col, oob, mirror_x)
    for d in range(1, 5):
        _plot_clipped(fb, cx, cy - d, col, oob, mirror_x)
        _plot_clipped(fb, cx, cy + d, col, oob, mirror_x)
    for d in (1, 2):
        _plot_clipped(fb, cx - d, cy - d, col, oob, mirror_x)
        _plot_clipped(fb, cx + d, cy - d, col, oob, mirror_x)
        _plot_clipped(fb, cx - d, cy + d, col, oob, mirror_x)
        _plot_clipped(fb, cx + d, cy + d, col, oob, mirror_x)


def _draw_ring16(fb: bytearray, cx: int, cy: int, col: int, oob: List[int], mirror_x: int) -> None:
    _draw_circ(fb, cx, cy, 16, col, oob, mirror_x)
    _draw_circ(fb, cx, cy, 15, col, oob, mirror_x)


def execute_turtle(
    prog: Sequence[int],
    dx_lut: Sequence[int] = DX_Q6,
    dy_lut: Sequence[int] = DY_Q6,
) -> VMResult:
    """Execute 56-opcode Turtle/Vector bytecode exactly per SPEC.md §3."""
    fb = bytearray([CANVAS_CLEAR_IDX]) * (CANVAS_W * CANVAS_H)
    x_fp = HOME_X_FP
    y_fp = HOME_Y_FP
    ang = 0
    col_idx = 0
    mirror_x = 0
    stack: List[Tuple[int, int, int, int]] = []
    loop_active = 0
    loop_start_pc = 0
    loop_rem = 0
    pc = 0
    prog_len = len(prog)
    vm_steps = 0
    oob = [0]

    while pc < prog_len and vm_steps < MAX_VM_STEPS:
        op = prog[pc]
        vm_steps += 1
        next_pc = pc + 1

        if op <= 4:  # FWD_4..FWD_32
            dist = FWD_DISTS[op]
            x0 = (x_fp + 32) >> 6
            y0 = (y_fp + 32) >> 6
            x_fp = to_i16(x_fp + dist * dx_lut[ang])
            y_fp = to_i16(y_fp + dist * dy_lut[ang])
            x1 = (x_fp + 32) >> 6
            y1 = (y_fp + 32) >> 6
            _draw_line(fb, x0, y0, x1, y1, 8 + col_idx, oob, mirror_x)
        elif op <= 8:  # JMP_4..JMP_24
            dist = JMP_DISTS[op - 5]
            x_fp = to_i16(x_fp + dist * dx_lut[ang])
            y_fp = to_i16(y_fp + dist * dy_lut[ang])
        elif op <= 14:  # TR_15..TR_120
            ang = (ang + TR_DELTAS[op - 9]) % 24
        elif op <= 20:  # TL_15..TL_120
            ang = (ang + TL_DELTAS[op - 15]) % 24
        elif op == 21:  # HOME
            x_fp = HOME_X_FP
            y_fp = HOME_Y_FP
            ang = 0
        elif op == 22:  # PUSH
            if len(stack) < 4:
                stack.append((x_fp, y_fp, ang, col_idx))
        elif op == 23:  # POP
            if stack:
                x_fp, y_fp, ang, col_idx = stack.pop()
        elif op <= 26:  # CIRC_6..CIRC_20
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_circ(fb, cx, cy, CIRC_RADII[op - 24], 8 + col_idx, oob, mirror_x)
        elif op <= 29:  # DISC_4..DISC_14
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_disc(fb, cx, cy, DISC_RADII[op - 27], 8 + col_idx, oob, mirror_x)
        elif op <= 32:  # RECT_12..RECT_32
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            w, h = RECT_DIMS[op - 30]
            _draw_rect(fb, cx, cy, w, h, 8 + col_idx, oob, mirror_x)
        elif op <= 34:  # TRI_14..TRI_24
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_tri(fb, cx, cy, TRI_HEIGHTS[op - 33], 8 + col_idx, oob, mirror_x)
        elif op <= 38:  # REP_4..REP_12
            if loop_active == 0:
                loop_active = 1
                loop_start_pc = pc + 1
                loop_rem = REP_COUNTS[op - 35]
        elif op == 39:  # END_REP
            if loop_active == 1:
                loop_rem -= 1
                if loop_rem > 0:
                    next_pc = loop_start_pc
                else:
                    loop_active = 0
        elif op <= 47:  # COL_0..COL_7
            col_idx = op - 40
        elif op == 48:  # HALT
            break
        elif op == 49:  # NOP
            pass
        elif op <= 51:  # DIAM_8 (50), DIAM_14 (51)
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_diam(fb, cx, cy, DIAM_RADII[op - 50], 8 + col_idx, oob, mirror_x)
        elif op == 52:  # STAR_8
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_star8(fb, cx, cy, 8 + col_idx, oob, mirror_x)
        elif op == 53:  # INV_TRI_14
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_inv_tri(fb, cx, cy, 8, 8 + col_idx, oob, mirror_x)
        elif op == 54:  # MIRROR_X
            mirror_x ^= 1
        elif op == 55:  # RING_16
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_ring16(fb, cx, cy, 8 + col_idx, oob, mirror_x)

        pc = next_pc

    drawn = sum(1 for px in fb if px != CANVAS_CLEAR_IDX)
    return VMResult(
        fb=fb,
        vm_steps=vm_steps,
        final_x_fp=x_fp,
        final_y_fp=y_fp,
        final_ang=ang,
        final_col=col_idx,
        final_sp=len(stack),
        final_mirror_x=mirror_x,
        oob_plots=oob[0],
        drawn_pixels=drawn,
    )


def check_bytecode_structure(prog: Sequence[int]) -> Tuple[bool, str]:
    """Validate structural cleanliness: ends with HALT, balanced PUSH/POP & REP/END_REP, no nested REP, no NOP."""
    if not prog or prog[-1] != HALT_ID:
        return False, "missing_halt"
    if len(prog) < MIN_LEN or len(prog) > MAX_LEN:
        return False, "bad_len"
    sp = 0
    in_rep = False
    for op in prog[:-1]:
        if op == NOP_ID or op == HALT_ID:
            return False, "mid_halt_or_nop"
        if op == 22:  # PUSH
            if sp >= 4:
                return False, "stack_overflow"
            sp += 1
        elif op == 23:  # POP
            if sp <= 0:
                return False, "stack_underflow"
            sp -= 1
        elif 35 <= op <= 38:  # REP_N
            if in_rep:
                return False, "nested_rep"
            in_rep = True
        elif op == 39:  # END_REP
            if not in_rep:
                return False, "unmatched_end_rep"
            in_rep = False
    if in_rep:
        return False, "unclosed_rep"
    if sp != 0:
        return False, "unclosed_push"
    return True, "ok"


def disassemble(prog: Sequence[int]) -> str:
    return " ".join(OP_NAMES[op] if 0 <= op < M_OUT else f"?{op}" for op in prog)


def assemble(text: str) -> List[int]:
    return [OP_ID[tok] for tok in text.strip().split() if tok]


def fb_to_rgb_image(fb: bytes | bytearray, palette_bgr555: Sequence[int]) -> Image.Image:
    rgb_pal = [bgr555_to_rgb888(c) for c in palette_bgr555]
    img = Image.new("RGB", (CANVAS_W, CANVAS_H))
    img.putdata([rgb_pal[idx] for idx in fb])
    return img


# =============================================================================
# Engine A: Pure-Integer 1.58-Bit MinGRU LLM + TRTL v3 Binary Format
# =============================================================================

@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]  # [rows][cols] in {-1, 0, +1}
    bias: List[int]           # [rows] int8 in [-127, 127]
    mult_q15: int             # uint16 in [0, 32767]

    def pack(self) -> bytes:
        assert self.cols % 4 == 0
        out = bytearray()
        for r in range(self.rows):
            row = self.weights[r]
            for c in range(0, self.cols, 4):
                byte = 0
                for k in range(4):
                    w = row[c + k]
                    code = 1 if w > 0 else (2 if w < 0 else 0)
                    byte |= code << (2 * k)
                out.append(byte)
        for b in self.bias:
            out.append(clamp_i8(b) & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15 & 0x7FFF))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, rows: int, cols: int) -> Tuple["TernaryBlock", int]:
        assert cols % 4 == 0
        stride = cols // 4
        weights: List[List[int]] = []
        pos = offset
        for _ in range(rows):
            row: List[int] = []
            for _ in range(stride):
                byte = buf[pos]
                pos += 1
                for k in range(4):
                    code = (byte >> (2 * k)) & 0x3
                    row.append(1 if code == 1 else (-1 if code == 2 else 0))
            weights.append(row)
        bias = [struct.unpack_from("<b", buf, pos + r)[0] for r in range(rows)]
        pos += rows
        mult_q15 = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        return cls(rows=rows, cols=cols, weights=weights, bias=bias, mult_q15=mult_q15), pos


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
    def unpack(cls, buf: bytes, offset: int) -> Tuple["LayerBlocks", int]:
        w_z, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_h, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_o, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_up, offset = TernaryBlock.unpack(buf, offset, D_FF, D_MODEL)
        w_dn, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_FF)
        return cls(w_z=w_z, w_h=w_h, w_o=w_o, w_up=w_up, w_dn=w_dn), offset


def scaled_dot_row(w_row: Sequence[int], vec: Sequence[int], mult_q15: int, bias_i8: int) -> int:
    acc = 0
    for w, v in zip(w_row, vec):
        if w == 1:
            acc += v
        elif w == -1:
            acc -= v
    val = (acc * mult_q15) >> 15
    return clamp_i8(val + bias_i8)


@dataclass
class TRTLModel:
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_lut: List[int]
    dx_q6: List[int]
    dy_q6: List[int]
    palettes: List[List[int]]     # [8][16] BGR555
    ood_mask: List[int]           # [160] uint8 (1,280-bit LSB-first OOD bitmap)
    ood_showcase: List[int]       # [16] uint16 prompt_idx, 0xFFFF-terminated
    ood_seeds: List[int]          # [16] uint8 recommended seeds
    emb: List[List[int]]          # [82][96] int8
    layers: List[LayerBlocks]     # [3]
    lm_head: TernaryBlock         # [56 x 96]

    def forward_layers(self, tok: int, h: List[List[int]]) -> List[int]:
        """Run the 3 MinGRU + ReLU FFN layers in-place on h; returns final x[96]."""
        x = list(self.emb[tok])
        sig = self.sigmoid_lut
        th = self.tanh_lut

        for l in range(N_LAYERS):
            layer = self.layers[l]
            hl = h[l]
            wz_w, wz_b, wz_m = layer.w_z.weights, layer.w_z.bias, layer.w_z.mult_q15
            wh_w, wh_b, wh_m = layer.w_h.weights, layer.w_h.bias, layer.w_h.mult_q15
            for i in range(D_MODEL):
                z_pre = scaled_dot_row(wz_w[i], x, wz_m, wz_b[i])
                h_pre = scaled_dot_row(wh_w[i], x, wh_m, wh_b[i])
                z_u8 = sig[z_pre + 128]
                ht_i8 = th[h_pre + 128]
                num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
                hl[i] = clamp_i8((num >> 8) - 128)

            wo_w, wo_b, wo_m = layer.w_o.weights, layer.w_o.bias, layer.w_o.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wo_w[j], hl, wo_m, wo_b[j]))

            wu_w, wu_b, wu_m = layer.w_up.weights, layer.w_up.bias, layer.w_up.mult_q15
            tmp = [max(0, scaled_dot_row(wu_w[m], x, wu_m, wu_b[m])) for m in range(D_FF)]

            wd_w, wd_b, wd_m = layer.w_dn.weights, layer.w_dn.bias, layer.w_dn.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wd_w[j], tmp, wd_m, wd_b[j]))
        return x

    def step_token(self, tok: int, h: List[List[int]]) -> List[int]:
        """Exact single-token forward pass including LM head matching SPEC.md §5."""
        x = self.forward_layers(tok, h)
        lm_w, lm_b, lm_m = self.lm_head.weights, self.lm_head.bias, self.lm_head.mult_q15
        return [scaled_dot_row(lm_w[v], x, lm_m, lm_b[v]) for v in range(M_OUT)]

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)
        # Header (64 B, crc16 zeroed first)
        # 0x00..0x1F: <4s 12B 8H  (4 + 12 + 16 = 32 B)
        # 0x20..0x2B: 4B 4H       (4 + 8 = 12 B -> ends at 0x2C, 20 B reserved zeros)
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHHBBBBHHHH",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_ELEMENTS,
            TOP_K,
            MIN_LEN,
            MAX_LEN,
            CANVAS_W,
            CANVAS_H,
            OFF_LUTS,
            OFF_PALETTES,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            TOTAL_BYTES,
            0,  # crc16 placeholder
            0,  # flags
            N_SUBJECTS,
            N_FORMS,
            N_ACCENTS,
            0,  # pad
            MAX_VM_STEPS,
            OFF_OOD_MASK,
            OFF_OOD_SHOWCASE,
            OFF_OOD_SEEDS,
        )
        # LUTs
        buf[OFF_SIGMOID : OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH : OFF_TANH + 256] = bytes(x & 0xFF for x in self.tanh_lut)
        buf[OFF_EXP : OFF_EXP + 256] = bytes(self.exp_lut)
        buf[OFF_DX_Q6 : OFF_DX_Q6 + 24] = bytes(x & 0xFF for x in self.dx_q6)
        buf[OFF_DY_Q6 : OFF_DY_Q6 + 24] = bytes(x & 0xFF for x in self.dy_q6)
        # Palettes (8 x 16 uint16 LE = 256 B)
        pos = OFF_PALETTES
        for pal in self.palettes:
            for c in pal:
                struct.pack_into("<H", buf, pos, c & 0xFFFF)
                pos += 2
        assert pos == OFF_OOD_MASK
        # OOD mask & showcase tables
        assert len(self.ood_mask) == OOD_MASK_BYTES
        assert len(self.ood_showcase) == OOD_SHOWCASE_LEN
        assert len(self.ood_seeds) == OOD_SHOWCASE_LEN
        buf[OFF_OOD_MASK : OFF_OOD_MASK + OOD_MASK_BYTES] = bytes(self.ood_mask)
        for i, p_idx in enumerate(self.ood_showcase):
            struct.pack_into("<H", buf, OFF_OOD_SHOWCASE + 2 * i, p_idx & 0xFFFF)
        buf[OFF_OOD_SEEDS : OFF_OOD_SEEDS + OOD_SHOWCASE_LEN] = bytes(self.ood_seeds)
        # Embeddings (82 x 96 = 7,872 B, zero padded to 0x2500)
        pos = OFF_EMB
        for row in self.emb:
            buf[pos : pos + D_MODEL] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += D_MODEL
        assert pos == OFF_EMB + VOCAB_SIZE * D_MODEL <= OFF_LAYERS
        # Layers (page-aligned at 0x2500)
        pos = OFF_LAYERS
        for layer in self.layers:
            packed = layer.pack()
            buf[pos : pos + len(packed)] = packed
            pos += len(packed)
        assert pos == OFF_LM_HEAD
        # LM Head (56 x 96 = 1,402 B)
        lm_packed = self.lm_head.pack()
        buf[pos : pos + len(lm_packed)] = lm_packed
        pos += len(lm_packed)
        assert pos == TOTAL_BYTES

        # CRC-16/CCITT with crc16 field zeroed
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x1C, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "TRTLModel":
        assert len(data) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(data)} B"
        (
            magic, ver, n_layers, d_model, d_ff, vocab, m_out, n_elements,
            top_k, min_len, max_len, cw, ch,
            off_luts, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored, flags,
            n_subj, n_forms, n_accents, pad, max_vm_steps, off_ood_mask, off_ood_show, off_ood_seeds,
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHBBBBHHHH", data, 0)
        assert magic == MAGIC and ver == VERSION
        assert (n_layers, d_model, d_ff, vocab, m_out, n_elements, n_subj, n_forms, n_accents) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_ELEMENTS, N_SUBJECTS, N_FORMS, N_ACCENTS
        )
        assert (top_k, min_len, max_len, cw, ch, max_vm_steps) == (
            TOP_K, MIN_LEN, MAX_LEN, CANVAS_W, CANVAS_H, MAX_VM_STEPS
        )
        assert (off_luts, off_pal, off_emb, off_layers, off_lm, total_b) == (
            OFF_LUTS, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
        )
        assert (off_ood_mask, off_ood_show, off_ood_seeds) == (
            OFF_OOD_MASK, OFF_OOD_SHOWCASE, OFF_OOD_SEEDS
        )
        # Verify CRC
        verify_buf = bytearray(data)
        verify_buf[0x1C] = 0
        verify_buf[0x1D] = 0
        crc_calc = crc16_ccitt(bytes(verify_buf))
        assert crc_calc == crc_stored, f"CRC mismatch: calc=0x{crc_calc:04X}, stored=0x{crc_stored:04X}"

        sigmoid_lut = list(data[OFF_SIGMOID : OFF_SIGMOID + 256])
        tanh_lut = [struct.unpack_from("<b", data, OFF_TANH + i)[0] for i in range(256)]
        exp_lut = list(data[OFF_EXP : OFF_EXP + 256])
        dx_q6 = [struct.unpack_from("<b", data, OFF_DX_Q6 + i)[0] for i in range(24)]
        dy_q6 = [struct.unpack_from("<b", data, OFF_DY_Q6 + i)[0] for i in range(24)]

        palettes = [
            [struct.unpack_from("<H", data, OFF_PALETTES + (p * 16 + c) * 2)[0] for c in range(16)]
            for p in range(N_ELEMENTS)
        ]
        ood_mask = list(data[OFF_OOD_MASK : OFF_OOD_MASK + OOD_MASK_BYTES])
        ood_showcase = [
            struct.unpack_from("<H", data, OFF_OOD_SHOWCASE + 2 * i)[0]
            for i in range(OOD_SHOWCASE_LEN)
        ]
        ood_seeds = list(data[OFF_OOD_SEEDS : OFF_OOD_SEEDS + OOD_SHOWCASE_LEN])
        emb = [
            [struct.unpack_from("<b", data, OFF_EMB + r * D_MODEL + c)[0] for c in range(D_MODEL)]
            for r in range(VOCAB_SIZE)
        ]
        layers: List[LayerBlocks] = []
        pos = OFF_LAYERS
        for _ in range(N_LAYERS):
            lb, pos = LayerBlocks.unpack(data, pos)
            layers.append(lb)
        assert pos == OFF_LM_HEAD
        lm_head, pos = TernaryBlock.unpack(data, pos, M_OUT, D_MODEL)
        assert pos == TOTAL_BYTES

        return cls(
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            dx_q6=dx_q6,
            dy_q6=dy_q6,
            palettes=palettes,
            ood_mask=ood_mask,
            ood_showcase=ood_showcase,
            ood_seeds=ood_seeds,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def generate_program(
    model: TRTLModel,
    subj_id: int,
    elem_id: int,
    form_id: int,
    acc_id: int,
    seed_u16: int,
) -> Tuple[List[int], int, int]:
    """Deterministic 4-token prefill + top-8 generation matching SPEC.md §5.

    Returns (prog_bytes, rng_after, state_crc16).
    """
    prompt_idx = encode_prompt_idx(subj_id, elem_id, form_id, acc_id)
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = (seed_u16 ^ (((prompt_idx + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    if rng == 0:
        rng = 0xACE1

    # 3-step prefill on <SUBJECT>, <ELEMENT>, <FORM> (updates h, skips LM_HEAD/sampler)
    model.forward_layers(SUBJ_TOK_BASE + subj_id, h)
    model.forward_layers(ELEM_TOK_BASE + elem_id, h)
    model.forward_layers(FORM_TOK_BASE + form_id, h)

    tok = ACC_TOK_BASE + acc_id
    prog: List[int] = []

    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(HALT_ID)
            break

        logits = model.step_token(tok, h)
        logits[NOP_ID] = -128
        if step < MIN_LEN:
            logits[HALT_ID] = -128

        # Top-K insertion sort (ascending v, strict >, lower ID wins ties)
        top_idx = [-1] * TOP_K
        top_val = [-129] * TOP_K
        for v in range(M_OUT):
            lv = logits[v]
            for p in range(TOP_K):
                if lv > top_val[p]:
                    for q in range(TOP_K - 1, p, -1):
                        top_idx[q] = top_idx[q - 1]
                        top_val[q] = top_val[q - 1]
                    top_idx[p] = v
                    top_val[p] = lv
                    break

        max_l = top_val[0]
        w = [model.exp_lut[min(255, max_l - top_val[i])] for i in range(TOP_K)]
        sum_w = sum(w)

        # Advance 16-bit Galois LFSR once
        lsb = rng & 1
        rng >>= 1
        if lsb:
            rng ^= 0xB400

        thresh = ((rng & 0xFF) * sum_w) >> 8
        acc = 0
        next_tok = top_idx[TOP_K - 1]
        for i in range(TOP_K):
            acc += w[i]
            if acc > thresh:
                next_tok = top_idx[i]
                break

        prog.append(next_tok)
        if next_tok == HALT_ID:
            break
        tok = next_tok

    state_bytes = bytes((v & 0xFF) for layer_h in h for v in layer_h)
    return prog, rng, crc16_ccitt(state_bytes)


# =============================================================================
# VM Unit Tests (covering ALL 56 opcodes incl. 50..55 + MIRROR_X!) & Synthetic
# =============================================================================

def build_vm_unit_tests() -> List[Dict[str, object]]:
    """8 targeted VM unit tests covering every single opcode (0..55), MIRROR_X & clipping."""
    tests = [
        (
            "octants_and_turns",
            ELEM_ID["CLASSIC"],
            "COL_0 REP_8 PUSH FWD_32 POP TR_45 END_REP "
            "COL_2 TR_15 FWD_24 TR_30 FWD_16 TL_60 FWD_8 TL_90 FWD_4 "
            "COL_3 TL_15 FWD_16 TL_30 FWD_16 TL_45 FWD_16 TR_60 FWD_16 "
            "COL_6 TR_120 FWD_16 TL_120 FWD_16 TR_90 FWD_16 HALT",
        ),
        (
            "shapes_all_sizes",
            ELEM_ID["CYBER"],
            "HOME COL_0 RECT_32 COL_2 TRI_24 JMP_24 TRI_14 "
            "HOME TR_90 JMP_24 COL_1 RECT_20 COL_5 DISC_8 "
            "HOME TL_90 JMP_24 COL_3 RECT_12 COL_4 DISC_4 "
            "HOME TR_90 TR_90 JMP_24 COL_6 DISC_14 COL_0 CIRC_20 CIRC_12 CIRC_6 HALT",
        ),
        (
            "v3_new_opcodes_direct",
            ELEM_ID["ICE"],
            "HOME COL_1 DIAM_14 COL_3 RING_16 "
            "PUSH TL_90 JMP_24 COL_2 DIAM_8 JMP_16 COL_0 STAR_8 POP "
            "PUSH TR_90 JMP_24 COL_4 INV_TRI_14 JMP_16 COL_6 STAR_8 POP "
            "PUSH JMP_24 COL_5 DIAM_8 POP "
            "TR_90 TR_90 JMP_24 COL_2 INV_TRI_14 HALT",
        ),
        (
            "v3_mirror_x_all_prims",
            ELEM_ID["FIRE"],
            "HOME COL_1 RECT_20 MIRROR_X "
            "PUSH TL_90 JMP_16 COL_2 DIAM_14 TR_90 JMP_16 COL_3 TRI_14 JMP_8 COL_0 STAR_8 POP "
            "PUSH TL_90 JMP_24 TR_45 COL_4 FWD_16 COL_5 INV_TRI_14 POP "
            "PUSH TL_90 JMP_16 COL_6 CIRC_6 POP "
            "MIRROR_X HOME COL_3 RING_16 HALT",
        ),
        (
            "v3_mirror_clip_boundary",
            ELEM_ID["COSMIC"],
            "MIRROR_X HOME TL_90 JMP_24 JMP_24 JMP_24 COL_4 DIAM_14 COL_3 STAR_8 "
            "JMP_8 COL_2 RECT_12 COL_0 FWD_16 "
            "HOME TR_90 TR_90 JMP_24 JMP_24 COL_5 INV_TRI_14 MIRROR_X HALT",
        ),
        (
            "stack_and_edge_safety",
            ELEM_ID["ROYAL"],
            "HOME COL_0 PUSH FWD_16 PUSH TR_45 FWD_16 PUSH TR_45 FWD_16 "
            "PUSH TR_45 FWD_16 PUSH FWD_8 COL_2 DISC_4 "
            "POP COL_3 DISC_4 POP COL_4 DISC_4 POP COL_5 DISC_4 POP COL_6 DISC_4 "
            "POP POP COL_1 CIRC_12 HALT",
        ),
        (
            "loops_and_clipping",
            ELEM_ID["SPOOKY"],
            "HOME COL_0 REP_12 PUSH FWD_32 FWD_32 FWD_24 CIRC_6 POP TR_30 END_REP "
            "HOME COL_1 REP_6 PUSH REP_4 FWD_16 END_REP POP TR_60 END_REP "
            "END_REP COL_2 DISC_8 HALT",
        ),
        (
            "ice_cat_preview",
            ELEM_ID["ICE"],
            "COL_0 DISC_14 JMP_16 COL_1 DIAM_14 COL_0 DISC_8 "
            "MIRROR_X PUSH TL_90 JMP_8 TR_90 JMP_8 COL_2 DIAM_8 JMP_4 COL_3 STAR_8 POP "
            "PUSH TL_90 JMP_8 COL_4 DIAM_8 POP "
            "PUSH TL_90 JMP_16 COL_3 FWD_16 POP "
            "MIRROR_X HOME TR_90 TR_90 JMP_16 COL_2 INV_TRI_14 HALT",
        ),
    ]

    out: List[Dict[str, object]] = []
    for name, elem_id, asm in tests:
        prog = assemble(asm)
        res = execute_turtle(prog)
        out.append(
            {
                "name": name,
                "elem_id": elem_id,
                "element": ELEMENT_NAMES[elem_id],
                "prog_len": len(prog),
                "prog_bytes": prog,
                "prog_asm": disassemble(prog),
                "vm_steps": res.vm_steps,
                "final_x_fp": res.final_x_fp,
                "final_y_fp": res.final_y_fp,
                "final_ang": res.final_ang,
                "final_col": res.final_col,
                "final_sp": res.final_sp,
                "final_mirror_x": res.final_mirror_x,
                "drawn_pixels": res.drawn_pixels,
                "fb_sha256": res.fb_sha256(),
            }
        )
    return out


def make_synthetic_model(seed: int = 1337) -> TRTLModel:
    """Deterministic random-weight TRTL v3 model for early GSU-2 verification."""
    rng = random.Random(seed)

    def rand_block(rows: int, cols: int, mult_q15: int) -> TernaryBlock:
        weights = [[rng.choice((-1, 0, 1)) for _ in range(cols)] for _ in range(rows)]
        bias = [rng.randint(-12, 12) for _ in range(rows)]
        return TernaryBlock(rows=rows, cols=cols, weights=weights, bias=bias, mult_q15=mult_q15)

    emb = [[rng.randint(-48, 48) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]
    layers = [
        LayerBlocks(
            w_z=rand_block(D_MODEL, D_MODEL, 4096),
            w_h=rand_block(D_MODEL, D_MODEL, 4096),
            w_o=rand_block(D_MODEL, D_MODEL, 6144),
            w_up=rand_block(D_FF, D_MODEL, 6144),
            w_dn=rand_block(D_MODEL, D_FF, 6144),
        )
        for _ in range(N_LAYERS)
    ]
    lm_head = rand_block(M_OUT, D_MODEL, 6144)
    showcase, seeds = build_default_ood_showcase()

    return TRTLModel(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(0.65),
        dx_q6=list(DX_Q6),
        dy_q6=list(DY_Q6),
        palettes=build_palettes(),
        ood_mask=build_ood_mask(),
        ood_showcase=showcase,
        ood_seeds=seeds,
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def export_golden(
    model: TRTLModel,
    bin_path: Path,
    manifest_path: Path,
    cases: Sequence[Tuple[int, int, int, int, int]] | None = None,
) -> Dict[str, object]:
    """Pack TRTL v3 binary, verify round-trip unpack, and export golden manifest."""
    if cases is None:
        cases = [(s, e, f, a, 0) for s, e, f, a in DEFAULT_OOD_SHOWCASE_QUADS[:8]]

    raw = model.pack()
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_bytes(raw)
    crc16 = struct.unpack_from("<H", raw, 0x1C)[0]
    bin_sha256 = hashlib.sha256(raw).hexdigest()

    # Round-trip sanity check
    reloaded = TRTLModel.unpack(raw)
    assert reloaded.pack() == raw

    golden_prompts: List[Dict[str, object]] = []
    for subj_id, elem_id, form_id, acc_id, seed_u16 in cases:
        prompt_idx = encode_prompt_idx(subj_id, elem_id, form_id, acc_id)
        prog, rng_after, state_crc = generate_program(reloaded, subj_id, elem_id, form_id, acc_id, seed_u16)
        res = execute_turtle(prog, reloaded.dx_q6, reloaded.dy_q6)
        valid, reason = check_bytecode_structure(prog)
        golden_prompts.append(
            {
                "subj_id": subj_id,
                "elem_id": elem_id,
                "form_id": form_id,
                "acc_id": acc_id,
                "prompt_idx": prompt_idx,
                "subject": SUBJECT_NAMES[subj_id],
                "element": ELEMENT_NAMES[elem_id],
                "form": FORM_NAMES[form_id],
                "accent": ACCENT_NAMES[acc_id],
                "label": format_prompt_label(subj_id, elem_id, form_id, acc_id),
                "is_ood": is_ood_from_mask(reloaded.ood_mask, prompt_idx),
                "seed": seed_u16,
                "prog_len": len(prog),
                "prog_bytes": prog,
                "prog_asm": disassemble(prog),
                "valid_structure": valid,
                "structure_reason": reason,
                "rng_after": rng_after,
                "state_crc16": state_crc,
                "vm_steps": res.vm_steps,
                "final_x_fp": res.final_x_fp,
                "final_y_fp": res.final_y_fp,
                "final_ang": res.final_ang,
                "final_col": res.final_col,
                "final_sp": res.final_sp,
                "final_mirror_x": res.final_mirror_x,
                "drawn_pixels": res.drawn_pixels,
                "fb_sha256": res.fb_sha256(),
            }
        )

    manifest = {
        "spec": "TRTL v3",
        "bin_file": bin_path.name,
        "total_bytes": len(raw),
        "crc16": crc16,
        "crc16_hex": f"0x{crc16:04X}",
        "bin_sha256": bin_sha256,
        "canvas_w": CANVAS_W,
        "canvas_h": CANVAS_H,
        "canvas_clear_idx": CANVAS_CLEAR_IDX,
        "max_len": MAX_LEN,
        "max_vm_steps": MAX_VM_STEPS,
        "n_combos": N_COMBOS,
        "ood_count": sum(bin(b).count("1") for b in reloaded.ood_mask),
        "ood_showcase": reloaded.ood_showcase,
        "ood_seeds": reloaded.ood_seeds,
        "prompts": golden_prompts,
        "vm_unit_tests": build_vm_unit_tests(),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="TRTL v3 reference & synthetic fixture generator")
    ap.add_argument("--emit-synthetic", action="store_true", help="Write out/synthetic_turtle.bin & out/synthetic_golden.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = ap.parse_args()

    if args.emit_synthetic:
        model = make_synthetic_model(seed=1337)
        bin_path = args.out_dir / "synthetic_turtle.bin"
        manifest_path = args.out_dir / "synthetic_golden.json"
        m = export_golden(model, bin_path, manifest_path)
        print(f"Wrote {bin_path} ({m['total_bytes']} B, CRC16={m['crc16_hex']})")
        print(f"Wrote {manifest_path} ({len(m['prompts'])} OOD prompts, {len(m['vm_unit_tests'])} VM unit tests)")
        for item in m["prompts"]:
            print(
                f"  {item['label']:32s} idx={item['prompt_idx']:4d} ood={item['is_ood']} "
                f"s={item['seed']} len={item['prog_len']:2d} steps={item['vm_steps']:3d} "
                f"px={item['drawn_pixels']:5d} sha={item['fb_sha256'][:12]}"
            )


if __name__ == "__main__":
    main()
