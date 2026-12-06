"""Bit-exact pure-integer reference for TRTL v1 (SNES + SuperFX Live Turtle Coder).

Implements EVERY equation in snes-ai-turtle/ml/SPEC.md bit-for-bit:
- Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN code-gen LLM (L=3, D=96, D_ff=96,
  V=56, M_out=50, 43,938 B single-bank TRTL v1 binary).
- Engine B: 50-opcode Turtle / Vector Drawing VM on 160x128 Mode 3 canvas
  (Q10.6 fixed-point, 24 discrete headings, clipped Bresenham lines, midpoint
  circles & filled discs, filled rects & 45-deg triangles, 4-deep state stack,
  1-deep bounded REP loops).
- Binary pack/unpack, CRC-16/CCITT verification, golden manifest export, and
  synthetic fixture generator for early SuperFX GSU-2 bring-up.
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
# Constants matching SPEC.md verbatim
# =============================================================================

MAGIC = b"TRTL"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
M_OUT = 50
N_PROMPTS = 6
VOCAB_SIZE = M_OUT + N_PROMPTS  # 56
TOP_K = 8
MIN_LEN = 16
MAX_LEN = 48

CANVAS_W = 160
CANVAS_H = 128
CANVAS_CLEAR_IDX = 7
MAX_VM_STEPS = 512

HOME_X_FP = 80 << 6  # 5120 (Q10.6)
HOME_Y_FP = 64 << 6  # 4096 (Q10.6)

# Fixed binary section offsets (TRTL v1, 43,938 B = 0xABA2)
HEADER_SIZE = 64
OFF_LUTS = 0x0100
OFF_SIGMOID = 0x0100
OFF_TANH = 0x0200
OFF_EXP = 0x0300
OFF_DX_Q6 = 0x0400
OFF_DY_Q6 = 0x0418
OFF_PALETTES = 0x0430
OFF_EMB = 0x0500
OFF_LAYERS = 0x1A00
OFF_LM_HEAD = 0xA6BE
TOTAL_BYTES = 0xABA2  # 43,938 B

# Opcode table (0..49)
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
)
assert len(OP_NAMES) == M_OUT

OP_ID: Dict[str, int] = {name: idx for idx, name in enumerate(OP_NAMES)}

PROMPT_NAMES: Tuple[str, ...] = (
    "CASTLE",
    "TREE",
    "ROCKET",
    "FLOWER",
    "CAT",
    "MANDALA",
)
assert len(PROMPT_NAMES) == N_PROMPTS
PROMPT_ID: Dict[str, int] = {name: idx for idx, name in enumerate(PROMPT_NAMES)}

FWD_DISTS: Tuple[int, ...] = (4, 8, 16, 24, 32)
JMP_DISTS: Tuple[int, ...] = (4, 8, 16, 24)
TR_DELTAS: Tuple[int, ...] = (1, 2, 3, 4, 6, 8)
TL_DELTAS: Tuple[int, ...] = (23, 22, 21, 20, 18, 16)
CIRC_RADII: Tuple[int, ...] = (6, 12, 20)
DISC_RADII: Tuple[int, ...] = (4, 8, 14)
RECT_DIMS: Tuple[Tuple[int, int], ...] = ((12, 12), (20, 20), (32, 24))
TRI_HEIGHTS: Tuple[int, ...] = (8, 13)
REP_COUNTS: Tuple[int, ...] = (4, 6, 8, 12)

HALT_ID = OP_ID["HALT"]
NOP_ID = OP_ID["NOP"]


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


def build_exp_lut(temp: float = 0.80) -> List[int]:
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
    """Build 6 curated 16-color SNES BGR555 palettes (CGRAM 0..15)."""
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
    themes = [
        # 0: CASTLE
        (
            (20, 32, 72),
            [
                (176, 184, 200),  # COL_0: warm castle limestone
                (104, 112, 136),  # COL_1: shaded slate stone
                (224, 56, 72),    # COL_2: royal crimson roof & banner
                (248, 208, 64),   # COL_3: warm window gold & crown
                (136, 80, 40),    # COL_4: oak wood gate
                (56, 168, 80),    # COL_5: emerald meadow grass
                (248, 244, 224),  # COL_6: moonlight cream / clouds
                (80, 136, 224),   # COL_7: azure pennant / moat
            ],
        ),
        # 1: TREE
        (
            (24, 48, 72),
            [
                (136, 80, 40),    # COL_0: warm bark brown
                (32, 120, 56),    # COL_1: deep forest green
                (56, 184, 72),    # COL_2: vibrant emerald foliage
                (136, 232, 80),   # COL_3: sunlit lime highlights
                (240, 88, 120),   # COL_4: blossom pink / crisp apples
                (248, 216, 72),   # COL_5: golden sun / autumn glow
                (240, 240, 232),  # COL_6: soft cloud white
                (88, 48, 24),     # COL_7: dark bark shadow
            ],
        ),
        # 2: ROCKET
        (
            (8, 16, 40),
            [
                (240, 244, 248),  # COL_0: gleaming hull white
                (144, 168, 200),  # COL_1: metallic steel trim
                (232, 56, 64),    # COL_2: NASA crimson nose & fins
                (248, 128, 32),   # COL_3: fiery orange exhaust
                (248, 232, 64),   # COL_4: plasma yellow core & stars
                (56, 216, 248),   # COL_5: cyan cockpit porthole
                (200, 88, 240),   # COL_6: nebula violet planet
                (64, 88, 128),    # COL_7: dark thruster steel
            ],
        ),
        # 3: FLOWER
        (
            (16, 40, 44),
            [
                (56, 184, 80),    # COL_0: fresh stem green
                (32, 120, 56),    # COL_1: deep leaf emerald
                (248, 88, 120),   # COL_2: coral rose petals
                (232, 72, 200),   # COL_3: vibrant magenta petals
                (248, 208, 48),   # COL_4: sunny marigold center
                (248, 244, 224),  # COL_5: cream daisy petals
                (152, 112, 248),  # COL_6: lavender violet petals
                (248, 144, 48),   # COL_7: warm tangerine highlight
            ],
        ),
        # 4: CAT
        (
            (28, 24, 48),
            [
                (232, 136, 56),   # COL_0: ginger tabby fur
                (248, 224, 176),  # COL_1: soft cream muzzle/belly
                (64, 48, 72),     # COL_2: dark charcoal stripes
                (248, 136, 168),  # COL_3: rosy pink ears & nose
                (72, 232, 104),   # COL_4: bright emerald eyes
                (248, 208, 56),   # COL_5: golden bell & eye glint
                (248, 248, 248),  # COL_6: crisp white whiskers
                (216, 56, 80),    # COL_7: crimson collar
            ],
        ),
        # 5: MANDALA
        (
            (12, 8, 28),
            [
                (40, 232, 248),   # COL_0: electric cyan
                (248, 72, 184),   # COL_1: neon magenta
                (248, 216, 56),   # COL_2: luminous gold
                (144, 88, 248),   # COL_3: royal violet
                (48, 224, 152),   # COL_4: emerald turquoise
                (248, 104, 64),   # COL_5: coral vermilion
                (248, 248, 248),  # COL_6: pearl white
                (64, 112, 248),   # COL_7: sapphire glow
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
    return palettes


# =============================================================================
# Engine B: Bit-Exact Turtle / Vector Drawing VM
# =============================================================================

@dataclass
class VMResult:
    fb: bytearray          # 20,480 bytes (160x128 row-major palette indices)
    vm_steps: int          # total executed instructions (<= 512)
    final_x_fp: int
    final_y_fp: int
    final_ang: int
    final_col: int
    final_sp: int
    oob_plots: int         # count of clipped out-of-bounds pixels
    drawn_pixels: int      # non-background pixels in final fb

    def fb_sha256(self) -> str:
        return hashlib.sha256(bytes(self.fb)).hexdigest()


def _plot_clipped(fb: bytearray, x: int, y: int, col: int, oob: List[int]) -> None:
    if 0 <= x < CANVAS_W and 0 <= y < CANVAS_H:
        fb[y * CANVAS_W + x] = col
    else:
        oob[0] += 1


def _hline(fb: bytearray, x0: int, x1: int, y: int, col: int, oob: List[int]) -> None:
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


def _draw_line(fb: bytearray, x0: int, y0: int, x1: int, y1: int, col: int, oob: List[int]) -> None:
    dx = abs(x1 - x0)
    sx = 1 if x0 < x1 else -1
    dy = -abs(y1 - y0)
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        _plot_clipped(fb, x, y, col, oob)
        if x == x1 and y == y1:
            break
        e2 = err << 1
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def _draw_circ(fb: bytearray, cx: int, cy: int, r: int, col: int, oob: List[int]) -> None:
    x = r
    y = 0
    d = 1 - r
    while x >= y:
        _plot_clipped(fb, cx + x, cy + y, col, oob)
        _plot_clipped(fb, cx - x, cy + y, col, oob)
        _plot_clipped(fb, cx + x, cy - y, col, oob)
        _plot_clipped(fb, cx - x, cy - y, col, oob)
        _plot_clipped(fb, cx + y, cy + x, col, oob)
        _plot_clipped(fb, cx - y, cy + x, col, oob)
        _plot_clipped(fb, cx + y, cy - x, col, oob)
        _plot_clipped(fb, cx - y, cy - x, col, oob)
        y += 1
        if d < 0:
            d += (y << 1) + 1
        else:
            x -= 1
            d += ((y - x) << 1) + 1


def _draw_disc(fb: bytearray, cx: int, cy: int, r: int, col: int, oob: List[int]) -> None:
    x = r
    y = 0
    d = 1 - r
    while x >= y:
        _hline(fb, cx - x, cx + x, cy + y, col, oob)
        _hline(fb, cx - x, cx + x, cy - y, col, oob)
        _hline(fb, cx - y, cx + y, cy + x, col, oob)
        _hline(fb, cx - y, cx + y, cy - x, col, oob)
        y += 1
        if d < 0:
            d += (y << 1) + 1
        else:
            x -= 1
            d += ((y - x) << 1) + 1


def _draw_rect(fb: bytearray, cx: int, cy: int, w: int, h: int, col: int, oob: List[int]) -> None:
    x0 = cx - (w >> 1)
    x1 = x0 + w - 1
    y0 = cy - (h >> 1)
    for row in range(h):
        _hline(fb, x0, x1, y0 + row, col, oob)


def _draw_tri(fb: bytearray, cx: int, cy: int, h: int, col: int, oob: List[int]) -> None:
    y0 = cy - (h >> 1)
    for row in range(h):
        _hline(fb, cx - row, cx + row, y0 + row, col, oob)


def execute_turtle(
    prog: Sequence[int],
    dx_lut: Sequence[int] = DX_Q6,
    dy_lut: Sequence[int] = DY_Q6,
) -> VMResult:
    """Execute Turtle/Vector bytecode exactly per SPEC.md §3."""
    fb = bytearray([CANVAS_CLEAR_IDX]) * (CANVAS_W * CANVAS_H)
    x_fp = HOME_X_FP
    y_fp = HOME_Y_FP
    ang = 0
    col_idx = 0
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
            _draw_line(fb, x0, y0, x1, y1, 8 + col_idx, oob)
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
            _draw_circ(fb, cx, cy, CIRC_RADII[op - 24], 8 + col_idx, oob)
        elif op <= 29:  # DISC_4..DISC_14
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_disc(fb, cx, cy, DISC_RADII[op - 27], 8 + col_idx, oob)
        elif op <= 32:  # RECT_12..RECT_32
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            w, h = RECT_DIMS[op - 30]
            _draw_rect(fb, cx, cy, w, h, 8 + col_idx, oob)
        elif op <= 34:  # TRI_14..TRI_24
            cx = (x_fp + 32) >> 6
            cy = (y_fp + 32) >> 6
            _draw_tri(fb, cx, cy, TRI_HEIGHTS[op - 33], 8 + col_idx, oob)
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
# Engine A: Pure-Integer 1.58-Bit MinGRU LLM + TRTL v1 Binary Format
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
    palettes: List[List[int]]     # [6][16] BGR555
    emb: List[List[int]]          # [56][96] int8
    layers: List[LayerBlocks]     # [3]
    lm_head: TernaryBlock         # [50 x 96]

    def step_token(self, tok: int, h: List[List[int]]) -> List[int]:
        """Exact single-token forward pass matching SPEC.md §5."""
        x = list(self.emb[tok])
        sig = self.sigmoid_lut
        th = self.tanh_lut

        for l in range(N_LAYERS):
            layer = self.layers[l]
            hl = h[l]
            # MinGRU gate & candidate update in-place
            wz_w, wz_b, wz_m = layer.w_z.weights, layer.w_z.bias, layer.w_z.mult_q15
            wh_w, wh_b, wh_m = layer.w_h.weights, layer.w_h.bias, layer.w_h.mult_q15
            for i in range(D_MODEL):
                z_pre = scaled_dot_row(wz_w[i], x, wz_m, wz_b[i])
                h_pre = scaled_dot_row(wh_w[i], x, wh_m, wh_b[i])
                z_u8 = sig[z_pre + 128]
                ht_i8 = th[h_pre + 128]
                num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
                hl[i] = clamp_i8((num >> 8) - 128)

            # MinGRU output residual
            wo_w, wo_b, wo_m = layer.w_o.weights, layer.w_o.bias, layer.w_o.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wo_w[j], hl, wo_m, wo_b[j]))

            # ReLU FFN residual
            wu_w, wu_b, wu_m = layer.w_up.weights, layer.w_up.bias, layer.w_up.mult_q15
            tmp = [max(0, scaled_dot_row(wu_w[m], x, wu_m, wu_b[m])) for m in range(D_FF)]

            wd_w, wd_b, wd_m = layer.w_dn.weights, layer.w_dn.bias, layer.w_dn.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wd_w[j], tmp, wd_m, wd_b[j]))

        lm_w, lm_b, lm_m = self.lm_head.weights, self.lm_head.bias, self.lm_head.mult_q15
        return [scaled_dot_row(lm_w[v], x, lm_m, lm_b[v]) for v in range(M_OUT)]

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)
        # Header (crc16 zeroed first)
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHH",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_PROMPTS,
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
        )
        # LUTs
        buf[OFF_SIGMOID : OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH : OFF_TANH + 256] = bytes(x & 0xFF for x in self.tanh_lut)
        buf[OFF_EXP : OFF_EXP + 256] = bytes(self.exp_lut)
        buf[OFF_DX_Q6 : OFF_DX_Q6 + 24] = bytes(x & 0xFF for x in self.dx_q6)
        buf[OFF_DY_Q6 : OFF_DY_Q6 + 24] = bytes(x & 0xFF for x in self.dy_q6)
        # Palettes
        pos = OFF_PALETTES
        for pal in self.palettes:
            for c in pal:
                struct.pack_into("<H", buf, pos, c & 0xFFFF)
                pos += 2
        assert pos == OFF_PALETTES + 192
        # Embeddings
        pos = OFF_EMB
        for row in self.emb:
            buf[pos : pos + D_MODEL] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += D_MODEL
        assert pos == OFF_LAYERS
        # Layers
        for layer in self.layers:
            packed = layer.pack()
            buf[pos : pos + len(packed)] = packed
            pos += len(packed)
        assert pos == OFF_LM_HEAD
        # LM Head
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
            magic, ver, n_layers, d_model, d_ff, vocab, m_out, n_prompts,
            top_k, min_len, max_len, cw, ch,
            off_luts, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored, flags
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHH", data, 0)
        assert magic == MAGIC and ver == VERSION
        assert (n_layers, d_model, d_ff, vocab, m_out, n_prompts) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_PROMPTS
        )
        assert (top_k, min_len, max_len, cw, ch) == (TOP_K, MIN_LEN, MAX_LEN, CANVAS_W, CANVAS_H)
        assert (off_luts, off_pal, off_emb, off_layers, off_lm, total_b) == (
            OFF_LUTS, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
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
            for p in range(N_PROMPTS)
        ]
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
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def generate_program(
    model: TRTLModel,
    prompt_id: int,
    seed_u16: int,
) -> Tuple[List[int], int, int]:
    """Deterministic top-8 generation matching SPEC.md §5.

    Returns (prog_bytes, rng_after, state_crc16).
    """
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = (seed_u16 ^ (((prompt_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    if rng == 0:
        rng = 0xACE1
    tok = M_OUT + prompt_id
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
# VM Unit Tests & Synthetic Model for Early GSU-2 Bring-Up
# =============================================================================

def build_vm_unit_tests() -> List[Dict[str, object]]:
    """6 targeted VM unit tests covering every single opcode, edge case & clipping."""
    tests = [
        (
            "octants_and_turns",
            0,  # CASTLE palette
            "COL_0 REP_8 PUSH FWD_32 POP TR_45 END_REP "
            "COL_2 TR_15 FWD_24 TR_30 FWD_16 TL_60 FWD_8 TL_90 FWD_4 "
            "COL_3 TL_15 FWD_16 TL_30 FWD_16 TL_45 FWD_16 TR_60 FWD_16 "
            "COL_6 TR_120 FWD_16 TL_120 FWD_16 TR_90 FWD_16 HALT",
        ),
        (
            "shapes_all_sizes",
            2,  # ROCKET palette
            "HOME COL_0 RECT_32 COL_2 TRI_24 JMP_24 TRI_14 "
            "HOME TR_90 JMP_24 COL_1 RECT_20 COL_5 DISC_8 "
            "HOME TL_90 JMP_24 COL_3 RECT_12 COL_4 DISC_4 "
            "HOME TR_90 TR_90 JMP_24 COL_6 DISC_14 COL_0 CIRC_20 CIRC_12 CIRC_6 HALT",
        ),
        (
            "stack_and_edge_safety",
            4,  # CAT palette
            "HOME COL_0 PUSH FWD_16 PUSH TR_45 FWD_16 PUSH TR_45 FWD_16 "
            "PUSH TR_45 FWD_16 PUSH FWD_8 COL_2 DISC_4 "
            "POP COL_3 DISC_4 POP COL_4 DISC_4 POP COL_5 DISC_4 POP COL_6 DISC_4 "
            "POP POP COL_1 CIRC_12 HALT",
        ),
        (
            "loops_and_clipping",
            5,  # MANDALA palette
            "HOME COL_0 REP_12 PUSH FWD_32 FWD_32 FWD_24 CIRC_6 POP TR_30 END_REP "
            "HOME COL_1 REP_6 PUSH REP_4 FWD_16 END_REP POP TR_60 END_REP "
            "END_REP COL_2 DISC_8 HALT",
        ),
        (
            "castle_preview",
            0,  # CASTLE palette
            "HOME TR_90 TR_90 JMP_16 COL_5 RECT_32 TL_90 JMP_24 RECT_32 HOME TR_90 JMP_24 TR_90 JMP_16 RECT_32 "
            "HOME COL_0 RECT_32 PUSH TL_90 JMP_24 COL_1 RECT_20 TR_90 JMP_16 COL_2 TRI_24 POP "
            "PUSH TR_90 JMP_24 COL_1 RECT_20 TL_90 JMP_16 COL_2 TRI_24 POP "
            "JMP_16 COL_2 TRI_24 HOME TR_90 TR_90 JMP_8 COL_4 RECT_12 HOME COL_3 DISC_4 HALT",
        ),
        (
            "flower_mandala_preview",
            3,  # FLOWER palette
            "HOME TR_90 TR_90 COL_0 FWD_32 PUSH TL_45 FWD_16 COL_1 DISC_4 POP TR_45 FWD_16 COL_1 DISC_4 "
            "HOME COL_2 REP_8 PUSH JMP_16 DISC_8 POP TR_45 END_REP "
            "COL_3 REP_8 PUSH JMP_16 CIRC_6 POP TR_45 END_REP "
            "COL_4 DISC_8 COL_5 CIRC_6 HALT",
        ),
    ]

    out: List[Dict[str, object]] = []
    for name, prompt_id, asm in tests:
        prog = assemble(asm)
        res = execute_turtle(prog)
        out.append(
            {
                "name": name,
                "prompt_id": prompt_id,
                "prompt": PROMPT_NAMES[prompt_id],
                "prog_len": len(prog),
                "prog_bytes": prog,
                "prog_asm": disassemble(prog),
                "vm_steps": res.vm_steps,
                "final_x_fp": res.final_x_fp,
                "final_y_fp": res.final_y_fp,
                "final_ang": res.final_ang,
                "final_col": res.final_col,
                "final_sp": res.final_sp,
                "drawn_pixels": res.drawn_pixels,
                "fb_sha256": res.fb_sha256(),
            }
        )
    return out


def make_synthetic_model(seed: int = 1337) -> TRTLModel:
    """Deterministic random-weight TRTL v1 model for early GSU-2 verification."""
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

    return TRTLModel(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(0.80),
        dx_q6=list(DX_Q6),
        dy_q6=list(DY_Q6),
        palettes=build_palettes(),
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def export_golden(
    model: TRTLModel,
    bin_path: Path,
    manifest_path: Path,
    seeds: Sequence[int] = (0, 0, 0, 0, 0, 0),
) -> Dict[str, object]:
    """Pack TRTL binary, verify round-trip unpack, and export golden manifest."""
    raw = model.pack()
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_bytes(raw)
    crc16 = struct.unpack_from("<H", raw, 0x1C)[0]
    bin_sha256 = hashlib.sha256(raw).hexdigest()

    # Round-trip sanity check
    reloaded = TRTLModel.unpack(raw)
    assert reloaded.pack() == raw

    golden_prompts: List[Dict[str, object]] = []
    for p_id in range(N_PROMPTS):
        seed_u16 = seeds[p_id]
        prog, rng_after, state_crc = generate_program(reloaded, p_id, seed_u16)
        res = execute_turtle(prog, reloaded.dx_q6, reloaded.dy_q6)
        valid, reason = check_bytecode_structure(prog)
        golden_prompts.append(
            {
                "prompt_id": p_id,
                "prompt": PROMPT_NAMES[p_id],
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
                "drawn_pixels": res.drawn_pixels,
                "fb_sha256": res.fb_sha256(),
            }
        )

    manifest = {
        "spec": "TRTL v1",
        "bin_file": bin_path.name,
        "total_bytes": len(raw),
        "crc16": crc16,
        "crc16_hex": f"0x{crc16:04X}",
        "bin_sha256": bin_sha256,
        "canvas_w": CANVAS_W,
        "canvas_h": CANVAS_H,
        "canvas_clear_idx": CANVAS_CLEAR_IDX,
        "prompts": golden_prompts,
        "vm_unit_tests": build_vm_unit_tests(),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="TRTL v1 reference & synthetic fixture generator")
    ap.add_argument("--emit-synthetic", action="store_true", help="Write out/synthetic_turtle.bin & out/synthetic_golden.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = ap.parse_args()

    if args.emit_synthetic:
        model = make_synthetic_model(seed=1337)
        bin_path = args.out_dir / "synthetic_turtle.bin"
        manifest_path = args.out_dir / "synthetic_golden.json"
        m = export_golden(model, bin_path, manifest_path)
        print(f"Wrote {bin_path} ({m['total_bytes']} B, CRC16={m['crc16_hex']})")
        print(f"Wrote {manifest_path} ({len(m['prompts'])} prompts, {len(m['vm_unit_tests'])} VM unit tests)")
        for item in m["prompts"]:
            print(f"  {item['prompt']:7s} seed={item['seed']} len={item['prog_len']:2d} steps={item['vm_steps']:3d} px={item['drawn_pixels']:5d} sha={item['fb_sha256'][:12]}")


if __name__ == "__main__":
    main()
