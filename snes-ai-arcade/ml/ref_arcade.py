"""Bit-exact Python reference implementation of ARCD v1 (Engine A + Engine B).

Implements:
- ARCD v1 binary packer/unpacker (48,080 B = 0xBBD0, single GSU-2 Bank $41)
- Engine A: pure-integer 3-layer 1.58-bit MinGRU Game-Coding LLM (L=3, D=96, D_ff=96)
- Engine B: pure-integer 60 FPS Micro-Game Rule Compiler & Physics/Collision Simulator
- Headless smart-bot vs idle-player playtester for corpus filtering & evaluation
- 256x224 retro Mode-1 visual renderer for gameplay gallery & inspection
- Synthetic fixture & golden manifest exporter for SNES ROM verification

Every equation matches snes-ai-arcade/ml/SPEC.md bit-for-bit.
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

# ---------------------------------------------------------------------------
# Spec Constants
# ---------------------------------------------------------------------------

MAGIC = b"ARCD"
VERSION = 1
N_LAYERS = 3
D_MODEL = 96
D_FF = 96
M_OUT = 80
N_GENRES = 6
VOCAB_SIZE = M_OUT + N_GENRES  # 86
TOP_K = 8
MIN_LEN = 24
MAX_LEN = 40
MAX_ENT = 16
MAX_PBUL = 8
MAX_EBUL = 12

OFF_LUTS = 0x0100
OFF_PALETTES = 0x0500
OFF_EMB = 0x0700
OFF_LAYERS = 0x2740
OFF_LM_HEAD = 0xB3FE
TOTAL_BYTES = 0xBBD0  # 48,080 B

HALT_ID = 78
NOP_ID = 79

GENRE_NAMES = ["SHMUP", "DODGER", "CATCHER", "ARENA", "BREAKER", "RUNNER"]

OP_NAMES: List[str] = [
    # 0..5 BG
    "BG_STARS", "BG_GRID", "BG_SUNSET", "BG_MATRIX", "BG_CAVE", "BG_OCEAN",
    # 6..11 PAL
    "PAL_NEON", "PAL_FIRE", "PAL_MINT", "PAL_GOLD", "PAL_CYBER", "PAL_ROYAL",
    # 12..15 GRAV
    "GRAV_NONE", "GRAV_LOW", "GRAV_MED", "GRAV_HIGH",
    # 16..17 BOUNDS
    "BOUNDS_CLAMP", "BOUNDS_WRAP",
    # 18..21 CTRL
    "CTRL_FREE4", "CTRL_HORIZ", "CTRL_JUMP", "CTRL_ORBIT",
    # 22..24 SPD
    "SPD_SLOW", "SPD_MED", "SPD_FAST",
    # 25..30 ACT
    "ACT_SHOOT_UP", "ACT_SHOOT_RIGHT", "ACT_SHOOT_AIM", "ACT_DASH", "ACT_SHIELD", "ACT_NONE",
    # 31..34 PLAYER
    "PLAYER_SHIP", "PLAYER_BOT", "PLAYER_PADDLE", "PLAYER_RUNNER",
    # 35..36 ENT selector
    "ENT_A", "ENT_B",
    # 37..43 SPR
    "SPR_ALIEN", "SPR_METEOR", "SPR_ORB", "SPR_DRONE", "SPR_GEM", "SPR_BLOCK", "SPR_SPIKE",
    # 44..48 SPAWN
    "SPAWN_TOP", "SPAWN_RIGHT", "SPAWN_EDGE", "SPAWN_GRID", "SPAWN_RAIN",
    # 49..51 RATE
    "RATE_SLOW", "RATE_MED", "RATE_FAST",
    # 52..58 AI
    "AI_FALL", "AI_SINE", "AI_CHASE", "AI_BOUNCE", "AI_SWOOP", "AI_SCROLL_L", "AI_STATIC",
    # 59..63 FIRE
    "FIRE_NONE", "FIRE_DOWN", "FIRE_AIM", "FIRE_RING", "FIRE_SPREAD",
    # 64..77 RULES, GOAL, HP
    "ON_SHOT_KILL", "ON_SHOT_BOUNCE",
    "ON_TOUCH_SCORE", "ON_TOUCH_HURT", "ON_TOUCH_BOUNCE",
    "ON_MISS_HURT",
    "GOAL_SCORE_10", "GOAL_SCORE_20", "GOAL_SURVIVE_15S", "GOAL_CLEAR_ALL",
    "HP_1", "HP_3", "HP_5",
    "ON_MISS_SCORE",
    # 78..79 CONTROL
    "HALT", "NOP",
]
assert len(OP_NAMES) == M_OUT
OP_ID: Dict[str, int] = {name: idx for idx, name in enumerate(OP_NAMES)}

# Arena Q8.8 bounds
X_MIN = 8 << 8
X_MAX = 232 << 8
Y_MIN = 24 << 8
Y_MAX = 192 << 8

# Joypad bitmask (SNES $4218)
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

PLAYER_SPD = (0x0180, 0x0240, 0x0320)
GRAV_ACC = (0x0000, 0x0028, 0x0048, 0x0070)
JUMP_VEL = (-0x0520, -0x0420, -0x0520, -0x0640)
RATE_INT = (68, 44, 28)

# ---------------------------------------------------------------------------
# Integer & LUT Helpers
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


def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float = 0.75) -> List[int]:
    denom = 16.0 * temp
    lut = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    lut[0] = 31
    return lut


def build_sin_lut() -> List[int]:
    return [int(round(127.0 * math.sin(2.0 * math.pi * i / 256.0))) for i in range(256)]


SIGMOID_LUT = build_sigmoid_lut()
TANH_LUT = build_tanh_lut()
SIN_LUT = build_sin_lut()


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r = (c & 0x1F) << 3
    g = ((c >> 5) & 0x1F) << 3
    b = ((c >> 10) & 0x1F) << 3
    return (r | (r >> 5), g | (g >> 5), b | (b >> 5))


def build_palettes() -> List[List[int]]:
    """6 vibrant SNES Mode 1 theme palettes (each 32 BGR555 entries: 0..15 BG1, 16..31 OBJ)."""
    themes_rgb: List[List[Tuple[int, int, int]]] = [
        # 0: PAL_NEON (Synthwave dark indigo + cyan/magenta/gold sprites)
        [
            # BG1 0..15
            (8, 10, 24), (16, 20, 48), (28, 32, 76), (44, 24, 96),
            (72, 24, 124), (120, 32, 168), (188, 48, 212), (248, 80, 224),
            (24, 72, 112), (32, 128, 176), (48, 208, 240), (144, 244, 255),
            (255, 216, 80), (255, 136, 56), (112, 120, 152), (248, 248, 255),
            # OBJ 16..31
            (0, 0, 0),
            (24, 144, 216), (56, 224, 255), (184, 248, 255), (255, 255, 255),  # Player cyan
            (168, 24, 96), (240, 48, 152), (255, 128, 208), (255, 224, 240),   # EntA magenta
            (208, 136, 16), (255, 208, 48), (255, 244, 136), (112, 255, 160),  # EntB gold/gem
            (255, 248, 120), (255, 96, 56), (255, 255, 255),                   # Bullets/FX
        ],
        # 1: PAL_FIRE (Volcanic crimson + amber/flame sprites)
        [
            (20, 8, 12), (44, 14, 18), (76, 22, 24), (116, 32, 24),
            (164, 52, 24), (212, 88, 24), (248, 144, 32), (255, 212, 80),
            (64, 24, 40), (104, 36, 56), (156, 56, 72), (216, 96, 88),
            (255, 240, 160), (255, 176, 64), (136, 104, 104), (255, 248, 240),
            (0, 0, 0),
            (48, 152, 224), (96, 216, 255), (200, 244, 255), (255, 255, 255),
            (184, 32, 24), (248, 80, 32), (255, 168, 48), (255, 232, 128),
            (40, 176, 96), (96, 240, 144), (192, 255, 200), (255, 224, 72),
            (255, 248, 144), (255, 120, 32), (255, 255, 255),
        ],
        # 2: PAL_MINT (Deep emerald matrix + mint/lime/coral sprites)
        [
            (6, 20, 16), (12, 36, 28), (18, 56, 44), (24, 84, 64),
            (32, 124, 88), (48, 176, 120), (88, 228, 156), (168, 255, 204),
            (16, 52, 68), (24, 88, 112), (48, 152, 176), (120, 224, 232),
            (255, 216, 96), (248, 104, 104), (104, 140, 128), (240, 255, 248),
            (0, 0, 0),
            (32, 184, 136), (88, 248, 192), (192, 255, 232), (255, 255, 255),
            (192, 48, 72), (248, 96, 112), (255, 160, 152), (255, 224, 216),
            (216, 168, 24), (255, 224, 64), (255, 248, 152), (96, 216, 255),
            (168, 255, 112), (255, 112, 96), (255, 255, 255),
        ],
        # 3: PAL_GOLD (Royal dusk + golden temple/amber/turquoise sprites)
        [
            (18, 14, 8), (36, 28, 16), (60, 44, 22), (92, 64, 28),
            (136, 92, 32), (184, 128, 36), (232, 176, 48), (255, 224, 96),
            (28, 36, 56), (48, 64, 96), (72, 112, 152), (120, 184, 216),
            (255, 112, 64), (112, 240, 192), (144, 132, 104), (255, 250, 232),
            (0, 0, 0),
            (208, 144, 24), (255, 208, 56), (255, 244, 152), (255, 255, 255),
            (144, 40, 160), (208, 72, 224), (240, 144, 255), (255, 216, 255),
            (24, 168, 160), (64, 232, 216), (176, 255, 248), (255, 128, 64),
            (255, 240, 96), (255, 88, 72), (255, 255, 255),
        ],
        # 4: PAL_CYBER (Midnight teal + electric lime/cyan/hot-pink sprites)
        [
            (6, 12, 20), (10, 24, 40), (16, 40, 64), (20, 64, 96),
            (24, 96, 136), (32, 144, 184), (56, 200, 232), (136, 240, 255),
            (40, 16, 64), (80, 24, 112), (144, 40, 176), (224, 72, 216),
            (152, 255, 72), (255, 80, 136), (96, 128, 152), (240, 252, 255),
            (0, 0, 0),
            (104, 200, 32), (168, 255, 72), (224, 255, 160), (255, 255, 255),
            (200, 32, 104), (255, 64, 144), (255, 144, 192), (255, 224, 240),
            (32, 160, 232), (80, 224, 255), (184, 248, 255), (255, 224, 64),
            (168, 255, 128), (255, 72, 128), (255, 255, 255),
        ],
        # 5: PAL_ROYAL (Deep sapphire/violet + silver/rose/gold sprites)
        [
            (12, 8, 28), (24, 16, 56), (40, 24, 88), (64, 36, 128),
            (92, 52, 168), (128, 72, 208), (168, 104, 240), (216, 160, 255),
            (24, 40, 88), (40, 72, 144), (64, 120, 200), (128, 184, 248),
            (255, 208, 72), (255, 104, 136), (128, 120, 160), (248, 248, 255),
            (0, 0, 0),
            (120, 152, 224), (176, 208, 255), (224, 240, 255), (255, 255, 255),
            (184, 40, 80), (240, 80, 120), (255, 152, 176), (255, 224, 232),
            (208, 152, 24), (255, 212, 64), (255, 244, 160), (80, 232, 176),
            (255, 232, 120), (255, 96, 136), (255, 255, 255),
        ],
    ]
    return [[rgb888_to_bgr555(r, g, b) for (r, g, b) in pal] for pal in themes_rgb]


# ---------------------------------------------------------------------------
# Engine A: Ternary 1.58-bit MinGRU Model & ARCD v1 Binary Pack/Unpack
# ---------------------------------------------------------------------------


@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]  # rows x cols, values in {-1, 0, +1}
    bias: List[int]           # rows, int8 in [-127, 127]
    mult_q15: int             # uint16 in [0, 32767]

    def pack(self) -> bytes:
        assert self.cols % 4 == 0
        out = bytearray()
        for r in range(self.rows):
            row = self.weights[r]
            for c in range(0, self.cols, 4):
                b = 0
                for j in range(4):
                    w = row[c + j]
                    code = 1 if w > 0 else (2 if w < 0 else 0)
                    b |= code << (2 * j)
                out.append(b)
        for v in self.bias:
            out.append(clamp_i8(v) & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15 & 0x7FFF))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, rows: int, cols: int) -> Tuple["TernaryBlock", int]:
        assert cols % 4 == 0
        n_w = rows * (cols // 4)
        w_bytes = buf[offset : offset + n_w]
        offset += n_w
        weights: List[List[int]] = []
        idx = 0
        for _ in range(rows):
            row: List[int] = []
            for _ in range(cols // 4):
                b = w_bytes[idx]
                idx += 1
                for j in range(4):
                    code = (b >> (2 * j)) & 0x3
                    row.append(1 if code == 1 else (-1 if code == 2 else 0))
            weights.append(row)
        bias = [struct.unpack_from("<b", buf, offset + r)[0] for r in range(rows)]
        offset += rows
        (mult_q15,) = struct.unpack_from("<H", buf, offset)
        offset += 2
        return cls(rows=rows, cols=cols, weights=weights, bias=bias, mult_q15=mult_q15), offset


@dataclass
class LayerBlocks:
    w_z: TernaryBlock
    w_h: TernaryBlock
    w_o: TernaryBlock
    w_up: TernaryBlock
    w_dn: TernaryBlock

    def pack(self) -> bytes:
        return (
            self.w_z.pack()
            + self.w_h.pack()
            + self.w_o.pack()
            + self.w_up.pack()
            + self.w_dn.pack()
        )

    @classmethod
    def unpack(cls, buf: bytes, offset: int) -> Tuple["LayerBlocks", int]:
        w_z, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_h, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_o, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_up, offset = TernaryBlock.unpack(buf, offset, D_FF, D_MODEL)
        w_dn, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_FF)
        return cls(w_z=w_z, w_h=w_h, w_o=w_o, w_up=w_up, w_dn=w_dn), offset


@dataclass
class ARCDModel:
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_lut: List[int]
    sin_lut: List[int]
    palettes: List[List[int]]  # 6 x 32 BGR555
    emb: List[List[int]]       # 86 x 96 int8
    layers: List[LayerBlocks]  # 3 layers
    lm_head: TernaryBlock      # 80 x 96

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)
        # Header (64 B) with crc16=0 initially
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHH",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_GENRES,
            TOP_K,
            MIN_LEN,
            MAX_LEN,
            MAX_ENT,
            MAX_PBUL,
            OFF_LUTS,
            OFF_PALETTES,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            TOTAL_BYTES,
            0,  # crc16 placeholder
        )
        # LUTs @ 0x0100..0x04FF
        buf[0x0100:0x0200] = bytes(v & 0xFF for v in self.sigmoid_lut)
        buf[0x0200:0x0300] = bytes(v & 0xFF for v in self.tanh_lut)
        buf[0x0300:0x0400] = bytes(v & 0xFF for v in self.exp_lut)
        buf[0x0400:0x0500] = bytes(v & 0xFF for v in self.sin_lut)

        # Palettes @ 0x0500 (384 B)
        off = OFF_PALETTES
        for p in range(N_GENRES):
            for c in range(32):
                struct.pack_into("<H", buf, off, self.palettes[p][c] & 0x7FFF)
                off += 2
        assert off == 0x0680

        # EMB @ 0x0700 (8,256 B)
        off = OFF_EMB
        for v in range(VOCAB_SIZE):
            for k in range(D_MODEL):
                buf[off] = clamp_i8(self.emb[v][k]) & 0xFF
                off += 1
        assert off == OFF_LAYERS

        # LAYERS @ 0x2740 (36,030 B)
        for lyr in self.layers:
            raw = lyr.pack()
            buf[off : off + len(raw)] = raw
            off += len(raw)
        assert off == OFF_LM_HEAD

        # LM_HEAD @ 0xB3FE (2,002 B)
        lm_raw = self.lm_head.pack()
        buf[off : off + len(lm_raw)] = lm_raw
        off += len(lm_raw)
        assert off == TOTAL_BYTES

        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x1C, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, raw: bytes) -> "ARCDModel":
        assert len(raw) == TOTAL_BYTES, f"Expected {TOTAL_BYTES}B, got {len(raw)}B"
        (
            magic, ver, nl, dm, dff, vs, mout, ng, topk, minl, maxl,
            maxe, maxp, off_luts, off_pals, off_emb, off_lyrs, off_lm, tot, crc_stored,
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHH", raw, 0)
        assert magic == MAGIC and ver == VERSION
        assert (nl, dm, dff, vs, mout, ng, topk, minl, maxl, maxe, maxp) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_GENRES, TOP_K, MIN_LEN, MAX_LEN, MAX_ENT, MAX_PBUL
        )
        assert (off_luts, off_pals, off_emb, off_lyrs, off_lm, tot) == (
            OFF_LUTS, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
        )
        chk = bytearray(raw)
        chk[0x1C] = 0
        chk[0x1D] = 0
        assert crc16_ccitt(bytes(chk)) == crc_stored, "CRC16 mismatch"

        sig = list(raw[0x0100:0x0200])
        tanh = [struct.unpack_from("<b", raw, 0x0200 + i)[0] for i in range(256)]
        exp = list(raw[0x0300:0x0400])
        sin = [struct.unpack_from("<b", raw, 0x0400 + i)[0] for i in range(256)]

        pals: List[List[int]] = []
        off = off_pals
        for _ in range(N_GENRES):
            p = [struct.unpack_from("<H", raw, off + 2 * i)[0] for i in range(32)]
            pals.append(p)
            off += 64

        emb: List[List[int]] = []
        off = off_emb
        for _ in range(VOCAB_SIZE):
            row = [struct.unpack_from("<b", raw, off + k)[0] for k in range(D_MODEL)]
            emb.append(row)
            off += D_MODEL

        layers: List[LayerBlocks] = []
        off = off_lyrs
        for _ in range(N_LAYERS):
            lyr, off = LayerBlocks.unpack(raw, off)
            layers.append(lyr)
        assert off == off_lm

        lm_head, off = TernaryBlock.unpack(raw, off, M_OUT, D_MODEL)
        assert off == TOTAL_BYTES

        return cls(
            sigmoid_lut=sig,
            tanh_lut=tanh,
            exp_lut=exp,
            sin_lut=sin,
            palettes=pals,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def scaled_dot_row(w_row: Sequence[int], vec: Sequence[int], mult_q15: int, bias_i8: int) -> int:
    acc = 0
    for w, v in zip(w_row, vec):
        if w == 1:
            acc += v
        elif w == -1:
            acc -= v
    val = (acc * mult_q15) >> 15
    return clamp_i8(val + bias_i8)


def step_token(model: ARCDModel, tok: int, h: List[List[int]]) -> List[int]:
    x = list(model.emb[tok])
    sig = model.sigmoid_lut
    tanh = model.tanh_lut
    for l in range(N_LAYERS):
        lyr = model.layers[l]
        hl = h[l]
        # MinGRU gate & candidate update
        wz_w, wz_b, wz_m = lyr.w_z.weights, lyr.w_z.bias, lyr.w_z.mult_q15
        wh_w, wh_b, wh_m = lyr.w_h.weights, lyr.w_h.bias, lyr.w_h.mult_q15
        for i in range(D_MODEL):
            z_pre = scaled_dot_row(wz_w[i], x, wz_m, wz_b[i])
            h_pre = scaled_dot_row(wh_w[i], x, wh_m, wh_b[i])
            z_u8 = sig[z_pre + 128]
            ht_i8 = tanh[h_pre + 128]
            num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
            hl[i] = clamp_i8((num >> 8) - 128)
        # MinGRU output residual
        wo_w, wo_b, wo_m = lyr.w_o.weights, lyr.w_o.bias, lyr.w_o.mult_q15
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + scaled_dot_row(wo_w[j], hl, wo_m, wo_b[j]))
        # ReLU FFN residual
        wu_w, wu_b, wu_m = lyr.w_up.weights, lyr.w_up.bias, lyr.w_up.mult_q15
        tmp = [max(0, scaled_dot_row(wu_w[m], x, wu_m, wu_b[m])) for m in range(D_FF)]
        wd_w, wd_b, wd_m = lyr.w_dn.weights, lyr.w_dn.bias, lyr.w_dn.mult_q15
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + scaled_dot_row(wd_w[j], tmp, wd_m, wd_b[j]))

    lm_w, lm_b, lm_m = model.lm_head.weights, model.lm_head.bias, model.lm_head.mult_q15
    return [scaled_dot_row(lm_w[v], x, lm_m, lm_b[v]) for v in range(M_OUT)]


def state_crc16(h: List[List[int]]) -> int:
    raw = bytes((v & 0xFF) for layer in h for v in layer)
    return crc16_ccitt(raw)


def generate_program(
    model: ARCDModel,
    genre_id: int,
    seed_u16: int,
    trace: bool = False,
) -> Tuple[List[int], int, int, Optional[List[Dict[str, object]]]]:
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = (seed_u16 ^ (((genre_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    if rng == 0:
        rng = 0xACE1
    tok = M_OUT + genre_id
    prog: List[int] = []
    steps_log: Optional[List[Dict[str, object]]] = [] if trace else None

    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(HALT_ID)
            if steps_log is not None:
                steps_log.append({
                    "step": step,
                    "forced_halt": True,
                    "out_tok": HALT_ID,
                    "rng_after": rng,
                    "state_crc16": state_crc16(h),
                })
            break

        logits = step_token(model, tok, h)
        logits[NOP_ID] = -128
        if step < MIN_LEN:
            logits[HALT_ID] = -128

        # Top-8 selection (strict >, lower token ID wins ties)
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
        ws = [model.exp_lut[min(255, max_l - top_val[i])] for i in range(TOP_K)]
        sum_w = sum(ws)

        lsb = rng & 1
        rng >>= 1
        if lsb:
            rng ^= 0xB400

        thresh = ((rng & 0xFF) * sum_w) >> 8
        acc = 0
        next_tok = top_idx[TOP_K - 1]
        for i in range(TOP_K):
            acc += ws[i]
            if acc > thresh:
                next_tok = top_idx[i]
                break

        prog.append(next_tok)
        if steps_log is not None:
            steps_log.append({
                "step": step,
                "in_tok": tok,
                "out_tok": next_tok,
                "top8_idx": list(top_idx),
                "top8_val": list(top_val),
                "rng_after": rng,
                "state_crc16": state_crc16(h),
            })

        if next_tok == HALT_ID:
            break
        tok = next_tok

    return prog, rng, state_crc16(h), steps_log


def disassemble(prog: Sequence[int]) -> List[str]:
    return [OP_NAMES[t] if 0 <= t < M_OUT else f"UNK_{t}" for t in prog]


# ---------------------------------------------------------------------------
# Engine B: Bytecode Compiler & Bit-Exact 60 FPS Simulator
# ---------------------------------------------------------------------------


@dataclass
class EntityClassConfig:
    enabled: int = 0
    spr: int = 0        # 0..6: ALIEN, METEOR, ORB, DRONE, GEM, BLOCK, SPIKE
    spawn: int = 0      # 0..4: TOP, RIGHT, EDGE, GRID, RAIN
    rate: int = 1       # 0..2: SLOW, MED, FAST
    ai: int = 0         # 0..6: FALL, SINE, CHASE, BOUNCE, SWOOP, SCROLL_L, STATIC
    fire: int = 0       # 0..4: NONE, DOWN, AIM, RING, SPREAD
    on_shot: int = 0    # 0=NONE, 1=KILL, 2=BOUNCE
    on_touch: int = 2   # 0=NONE, 1=SCORE, 2=HURT, 3=BOUNCE
    on_miss: int = 0    # 0=NONE, 1=HURT, 2=SCORE


@dataclass
class GameConfig:
    bg: int = 0          # 0..5
    pal: int = 0         # 0..5
    grav: int = 0        # 0..3
    bounds: int = 0      # 0..1
    ctrl: int = 0        # 0..3
    spd: int = 1         # 0..2
    act: int = 0         # 0..5
    player_spr: int = 0  # 0..3
    goal: int = 0        # 0..3
    hp_max: int = 3      # 1, 3, 5
    ent: List[EntityClassConfig] = field(default_factory=lambda: [
        EntityClassConfig(enabled=0, spr=0, spawn=0, rate=1, ai=0, fire=0, on_shot=0, on_touch=2, on_miss=0),
        EntityClassConfig(enabled=0, spr=4, spawn=0, rate=0, ai=0, fire=0, on_shot=0, on_touch=1, on_miss=0),
    ])


def compile_game(prog: Sequence[int]) -> GameConfig:
    cfg = GameConfig()
    cur_cls = 0
    for op in prog:
        if op == HALT_ID:
            break
        if 0 <= op <= 5:
            cfg.bg = op
        elif 6 <= op <= 11:
            cfg.pal = op - 6
        elif 12 <= op <= 15:
            cfg.grav = op - 12
        elif 16 <= op <= 17:
            cfg.bounds = op - 16
        elif 18 <= op <= 21:
            cfg.ctrl = op - 18
        elif 22 <= op <= 24:
            cfg.spd = op - 22
        elif 25 <= op <= 30:
            cfg.act = op - 25
        elif 31 <= op <= 34:
            cfg.player_spr = op - 31
        elif op == 35:
            cur_cls = 0
            cfg.ent[0].enabled = 1
            cfg.ent[0].on_shot = 0
            cfg.ent[0].on_touch = 0
            cfg.ent[0].on_miss = 0
        elif op == 36:
            cur_cls = 1
            cfg.ent[1].enabled = 1
            cfg.ent[1].on_shot = 0
            cfg.ent[1].on_touch = 0
            cfg.ent[1].on_miss = 0
        elif 37 <= op <= 43:
            cfg.ent[cur_cls].spr = op - 37
        elif 44 <= op <= 48:
            cfg.ent[cur_cls].spawn = op - 44
        elif 49 <= op <= 51:
            cfg.ent[cur_cls].rate = op - 49
        elif 52 <= op <= 58:
            cfg.ent[cur_cls].ai = op - 52
        elif 59 <= op <= 63:
            cfg.ent[cur_cls].fire = op - 59
        elif op == 64:
            cfg.ent[cur_cls].on_shot = 1
        elif op == 65:
            cfg.ent[cur_cls].on_shot = 2
        elif op == 66:
            cfg.ent[cur_cls].on_touch = 1
        elif op == 67:
            cfg.ent[cur_cls].on_touch = 2
        elif op == 68:
            cfg.ent[cur_cls].on_touch = 3
        elif op == 69:
            cfg.ent[cur_cls].on_miss = 1
        elif 70 <= op <= 73:
            cfg.goal = op - 70
        elif 74 <= op <= 76:
            cfg.hp_max = (1, 3, 5)[op - 74]
        elif op == 77:
            cfg.ent[cur_cls].on_miss = 2
    if cfg.ent[0].enabled == 0:
        cfg.ent[0].enabled = 1
    return cfg


def check_bytecode_structure(prog: Sequence[int]) -> Tuple[bool, str]:
    if not (MIN_LEN <= len(prog) <= MAX_LEN):
        return False, f"len={len(prog)}"
    if prog[-1] != HALT_ID:
        return False, "missing_halt"
    if any(t == HALT_ID for t in prog[:-1]):
        return False, "early_halt"
    if any(t < 0 or t >= M_OUT or t == NOP_ID for t in prog):
        return False, "bad_op"
    if OP_ID["ENT_A"] not in prog:
        return False, "no_ent_a"
    has_goal = any(70 <= t <= 73 for t in prog)
    has_hp = any(74 <= t <= 76 for t in prog)
    has_ctrl = any(18 <= t <= 21 for t in prog)
    if not (has_goal and has_hp and has_ctrl):
        return False, "missing_core_clause"
    return True, "ok"


@dataclass
class EntitySlot:
    active: int = 0
    cls: int = 0
    x: int = 0
    y: int = 0
    vx: int = 0
    vy: int = 0
    age: int = 0
    fire_cd: int = 0


@dataclass
class BulletSlot:
    active: int = 0
    x: int = 0
    y: int = 0
    vx: int = 0
    vy: int = 0


def rand_x_208(r: int) -> int:
    v = r & 0xFF
    if v >= 208:
        v -= 208
    return 16 + v


def rand_y_160(r: int) -> int:
    v = r & 0xFF
    if v >= 160:
        v -= 160
    return 32 + v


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


def orbit_pos(p_ang: int, sin_lut: Sequence[int] = SIN_LUT) -> Tuple[int, int]:
    sx = sin_lut[p_ang & 0xFF]
    cy = sin_lut[(p_ang + 64) & 0xFF]
    ox = (sx + (sx << 1)) >> 3
    oy = (cy + (cy << 1)) >> 3
    return ((120 + ox) << 8, (108 - oy) << 8)


class ArcadeSim:
    """Bit-exact 60 FPS SNES Micro-Game Engine B simulator."""

    def __init__(self, cfg: GameConfig, genre_id: int, seed_u16: int, sin_lut: Sequence[int] = SIN_LUT):
        self.cfg = cfg
        self.genre_id = genre_id
        self.seed_u16 = seed_u16 & 0xFFFF
        self.sin_lut = sin_lut
        self.ents: List[EntitySlot] = [EntitySlot() for _ in range(MAX_ENT)]
        self.pbuls: List[BulletSlot] = [BulletSlot() for _ in range(MAX_PBUL)]
        self.ebuls: List[BulletSlot] = [BulletSlot() for _ in range(MAX_EBUL)]
        self.spawn_timer: List[int] = [0xFFFF, 0xFFFF]
        self.reset()

    def next_rng(self) -> int:
        lsb = self.game_rng & 1
        self.game_rng >>= 1
        if lsb:
            self.game_rng ^= 0xB400
        return self.game_rng

    def reset(self) -> None:
        self.game_rng = ((self.seed_u16 ^ (((self.genre_id + 1) * 0x5A3D) & 0xFFFF)) ^ 0xA55A) & 0xFFFF
        if self.game_rng == 0:
            self.game_rng = 0xBEEF
        self.frame = 0
        self.score = 0
        self.hp = self.cfg.hp_max
        self.status = 0  # 0=PLAYING, 1=WIN, 2=LOSE
        self.invuln = 0
        self.act_cd = 0
        self.dash_timer = 0
        self.shield_timer = 0
        self.prev_pad = 0
        self.last_rule_op = 0xFF
        self.rule_flash = 0
        self.p_vx = 0
        self.p_vy = 0
        self.p_ang = 0
        self.on_ground = 0

        if self.cfg.ctrl == 0:  # CTRL_FREE4
            self.p_x, self.p_y = 120 << 8, 148 << 8
        elif self.cfg.ctrl == 1:  # CTRL_HORIZ
            self.p_x, self.p_y = 120 << 8, 188 << 8
        elif self.cfg.ctrl == 2:  # CTRL_JUMP
            self.p_x, self.p_y = 40 << 8, 192 << 8
            self.on_ground = 1
        else:  # CTRL_ORBIT
            self.p_ang = 0
            self.p_x, self.p_y = orbit_pos(0, self.sin_lut)

        for e in self.ents:
            e.active = 0
            e.cls = 0
            e.x = e.y = e.vx = e.vy = e.age = e.fire_cd = 0
        for b in self.pbuls:
            b.active = 0
            b.x = b.y = b.vx = b.vy = 0
        for b in self.ebuls:
            b.active = 0
            b.x = b.y = b.vx = b.vy = 0

        for c in (0, 1):
            ec = self.cfg.ent[c]
            if ec.enabled == 0:
                self.spawn_timer[c] = 0xFFFF
            elif ec.spawn == 3:  # SPAWN_GRID
                for row in range(2):
                    for col in range(6):
                        slot = self._alloc_ent()
                        if slot is not None:
                            e = self.ents[slot]
                            e.active = 1
                            e.cls = c
                            e.x = (28 + col * 36) << 8
                            e.y = (38 + row * 24) << 8
                            e.vx = 0
                            e.vy = 0
                            e.age = 0
                            e.fire_cd = 40 + ((row * 6 + col) << 2)
                self.spawn_timer[c] = 0xFFFF
            else:
                self.spawn_timer[c] = 15 if c == 0 else 35

    def _alloc_ent(self) -> Optional[int]:
        for i in range(MAX_ENT):
            if self.ents[i].active == 0:
                return i
        return None

    def _spawn_pbul(self, x: int, y: int, vx: int, vy: int) -> None:
        for b in self.pbuls:
            if b.active == 0:
                b.active = 1
                b.x = x & 0xFFFF
                b.y = y & 0xFFFF
                b.vx = to_i16(vx)
                b.vy = to_i16(vy)
                return

    def _spawn_ebul(self, x: int, y: int, vx: int, vy: int) -> None:
        for b in self.ebuls:
            if b.active == 0:
                b.active = 1
                b.x = x & 0xFFFF
                b.y = y & 0xFFFF
                b.vx = to_i16(vx)
                b.vy = to_i16(vy)
                return

    def step_frame(self, pad: int) -> None:
        pad &= 0xFFFF
        if self.status != 0:
            self.prev_pad = pad
            return

        # 1. Frame & Timers
        self.frame += 1
        pressed = pad & (~self.prev_pad & 0xFFFF)
        self.prev_pad = pad
        if self.invuln > 0:
            self.invuln -= 1
        if self.act_cd > 0:
            self.act_cd -= 1
        if self.dash_timer > 0:
            self.dash_timer -= 1
        if self.shield_timer > 0:
            self.shield_timer -= 1
        if self.rule_flash > 0:
            self.rule_flash -= 1

        # 2. Player Movement & Bounds
        cfg = self.cfg
        spd = PLAYER_SPD[cfg.spd]
        if self.dash_timer > 0:
            spd <<= 1

        if cfg.ctrl == 0:  # CTRL_FREE4
            dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)
            dy = (spd if (pad & BTN_DOWN) else 0) - (spd if (pad & BTN_UP) else 0)
            self.p_x = (self.p_x + dx) & 0xFFFF
            if cfg.grav == 0:
                self.p_y = (self.p_y + dy) & 0xFFFF
            else:
                self.p_vy = max(-0x0400, min(0x0400, self.p_vy + GRAV_ACC[cfg.grav] + (dy >> 2)))
                self.p_y = (self.p_y + self.p_vy) & 0xFFFF
        elif cfg.ctrl == 1:  # CTRL_HORIZ
            dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)
            self.p_x = (self.p_x + dx) & 0xFFFF
            self.p_y = 188 << 8
        elif cfg.ctrl == 2:  # CTRL_JUMP
            dx = ((spd >> 1) if (pad & BTN_RIGHT) else 0) - ((spd >> 1) if (pad & BTN_LEFT) else 0)
            self.p_x = max(16 << 8, min(224 << 8, (self.p_x + dx) & 0xFFFF))
            g_acc = GRAV_ACC[cfg.grav] if cfg.grav > 0 else 0x0048
            j_vel = JUMP_VEL[cfg.grav]
            if (pressed & (BTN_UP | BTN_B | BTN_Y)) != 0 and self.on_ground == 1:
                self.p_vy = j_vel
                self.on_ground = 0
            self.p_vy = min(0x0500, self.p_vy + g_acc)
            self.p_y = (self.p_y + self.p_vy) & 0xFFFF
            if self.p_y >= Y_MAX:
                self.p_y = Y_MAX
                self.p_vy = 0
                self.on_ground = 1
            elif self.p_y < Y_MIN:
                self.p_y = Y_MIN
                self.p_vy = 0
        else:  # CTRL_ORBIT
            ang_step = 2 + cfg.spd
            if self.dash_timer > 0:
                ang_step <<= 1
            if pad & (BTN_RIGHT | BTN_DOWN):
                self.p_ang = (self.p_ang + ang_step) & 0xFF
            if pad & (BTN_LEFT | BTN_UP):
                self.p_ang = (self.p_ang - ang_step) & 0xFF
            self.p_x, self.p_y = orbit_pos(self.p_ang, self.sin_lut)

        if cfg.ctrl in (0, 1):
            if cfg.bounds == 0:  # BOUNDS_CLAMP
                self.p_x = max(X_MIN, min(X_MAX, self.p_x))
                self.p_y = max(Y_MIN, min(Y_MAX, self.p_y))
                if cfg.grav != 0 and (self.p_y == Y_MIN or self.p_y == Y_MAX):
                    self.p_vy = 0
            else:  # BOUNDS_WRAP
                if self.p_x < X_MIN:
                    self.p_x = X_MAX
                elif self.p_x > X_MAX:
                    self.p_x = X_MIN
                if self.p_y < Y_MIN:
                    self.p_y = Y_MAX
                elif self.p_y > Y_MAX:
                    self.p_y = Y_MIN

        # 3. Player Action
        act_held = (pad & (BTN_B | BTN_Y)) != 0
        act_edge = (pressed & (BTN_B | BTN_Y)) != 0
        if self.act_cd == 0:
            if cfg.act == 0 and act_held:  # ACT_SHOOT_UP
                self._spawn_pbul(self.p_x + 0x0400, self.p_y - 0x0400, 0, -0x0480)
                self.act_cd = 10
            elif cfg.act == 1 and act_held:  # ACT_SHOOT_RIGHT
                self._spawn_pbul(self.p_x + 0x0C00, self.p_y + 0x0400, 0x0480, 0)
                self.act_cd = 10
            elif cfg.act == 2 and act_held:  # ACT_SHOOT_AIM
                px, py = self.p_x >> 8, self.p_y >> 8
                best_d = 9999
                best_dx, best_dy = 0, -1
                found = False
                for e in self.ents:
                    if e.active:
                        edx = (e.x >> 8) - px
                        edy = (e.y >> 8) - py
                        d = abs(edx) + abs(edy)
                        if d < best_d:
                            best_d = d
                            best_dx, best_dy = edx, edy
                            found = True
                if found:
                    vx, vy = octant_vel(best_dx, best_dy, 0x0400, 0x02D0, -0x0400)
                else:
                    vx, vy = 0, -0x0400
                self._spawn_pbul(self.p_x + 0x0400, self.p_y + 0x0400, vx, vy)
                self.act_cd = 11
            elif cfg.act == 3 and act_edge:  # ACT_DASH
                self.dash_timer = 10
                self.act_cd = 32
            elif cfg.act == 4 and act_edge:  # ACT_SHIELD
                self.shield_timer = 24
                self.act_cd = 75

        # 4. Entity Spawners (c = 0, then c = 1)
        for c in (0, 1):
            ec = cfg.ent[c]
            if ec.enabled == 0 or ec.spawn == 3:  # disabled or SPAWN_GRID
                continue
            self.spawn_timer[c] -= 1
            if self.spawn_timer[c] == 0:
                self.spawn_timer[c] = RATE_INT[ec.rate]
                if ec.ai == 3 and ec.on_touch == 3:
                    cap = 2 if ec.rate == 2 else 1
                else:
                    cap = 7
                cnt = sum(1 for e in self.ents if e.active and e.cls == c)
                if cnt < cap:
                    slot = self._alloc_ent()
                    if slot is not None:
                        r = self.next_rng()
                        e = self.ents[slot]
                        if ec.ai == 3 and ec.on_touch == 3:  # Breaker ball spawn
                            e.x = (96 + (r & 0x3F)) << 8
                            e.y = 92 << 8
                            e.vx = 0x0180 if (r & 0x0100) == 0 else -0x0180
                            e.vy = 0x01C0
                        else:
                            if ec.spawn in (0, 4):  # SPAWN_TOP, SPAWN_RAIN
                                e.x = rand_x_208(r) << 8
                                e.y = 24 << 8
                            elif ec.spawn == 1:  # SPAWN_RIGHT
                                e.x = 232 << 8
                                if cfg.ctrl == 2 and ec.ai == 5:  # CTRL_JUMP + AI_SCROLL_L
                                    e.y = (192 << 8) if (r & 3) != 0 else (156 << 8)
                                else:
                                    e.y = rand_y_160(r) << 8
                            else:  # SPAWN_EDGE (2)
                                side = (r >> 8) & 3
                                if side == 0:
                                    e.x, e.y = rand_x_208(r) << 8, 24 << 8
                                elif side == 1:
                                    e.x, e.y = rand_x_208(r) << 8, 192 << 8
                                elif side == 2:
                                    e.x, e.y = 8 << 8, rand_y_160(r) << 8
                                else:
                                    e.x, e.y = 232 << 8, rand_y_160(r) << 8

                            if ec.ai == 0:  # AI_FALL
                                e.vx, e.vy = 0, (0x01E0 if ec.spawn == 4 else 0x0150)
                            elif ec.ai == 1:  # AI_SINE
                                e.vx, e.vy = (-0x0150, 0) if ec.spawn == 1 else (0, 0x0100)
                            elif ec.ai == 2:  # AI_CHASE
                                e.vx, e.vy = 0, 0
                            elif ec.ai == 3:  # AI_BOUNCE
                                e.vx = 0x0180 if (r & 0x0100) == 0 else -0x0180
                                e.vy = 0x0180 if (r & 0x0200) == 0 else -0x0180
                            elif ec.ai == 4:  # AI_SWOOP
                                e.vx, e.vy = 0, 0x0180
                            elif ec.ai == 5:  # AI_SCROLL_L
                                e.vx, e.vy = -0x0240, 0
                            else:  # AI_STATIC
                                e.vx, e.vy = 0, 0

                        e.active = 1
                        e.cls = c
                        e.age = 0
                        e.fire_cd = 40 + ((r >> 8) & 0x1F)

        # 5. Update Player Bullets
        for b in self.pbuls:
            if b.active:
                b.x = (b.x + b.vx) & 0xFFFF
                b.y = (b.y + b.vy) & 0xFFFF
                bx, by = b.x >> 8, b.y >> 8
                if bx < 6 or bx > 242 or by < 20 or by > 204:
                    b.active = 0

        # 6. Update Enemy Bullets
        for b in self.ebuls:
            if b.active:
                b.x = (b.x + b.vx) & 0xFFFF
                b.y = (b.y + b.vy) & 0xFFFF
                bx, by = b.x >> 8, b.y >> 8
                if bx < 6 or bx > 242 or by < 20 or by > 204:
                    b.active = 0

        # 7. Update Entities
        for e in self.ents:
            if not e.active:
                continue
            ec = cfg.ent[e.cls]
            e.age = (e.age + 1) & 0xFFFF
            if ec.ai == 0:  # AI_FALL
                e.y = (e.y + e.vy) & 0xFFFF
            elif ec.ai == 1:  # AI_SINE
                wave = self.sin_lut[(e.age << 2) & 0xFF]
                if ec.spawn == 1:  # SPAWN_RIGHT
                    e.x = (e.x + e.vx) & 0xFFFF
                    e.y = max(Y_MIN, min(Y_MAX, (e.y + (wave << 1)) & 0xFFFF))
                else:
                    e.x = max(X_MIN, min(X_MAX, (e.x + (wave << 1)) & 0xFFFF))
                    e.y = (e.y + e.vy) & 0xFFFF
            elif ec.ai == 2:  # AI_CHASE
                vx, vy = octant_vel((self.p_x >> 8) - (e.x >> 8), (self.p_y >> 8) - (e.y >> 8), 0x0110, 0x00C0, 0x0110)
                e.vx, e.vy = vx, vy
                e.x = (e.x + vx) & 0xFFFF
                e.y = (e.y + vy) & 0xFFFF
            elif ec.ai == 3:  # AI_BOUNCE
                e.x = (e.x + e.vx) & 0xFFFF
                e.y = (e.y + e.vy) & 0xFFFF
                if e.x < X_MIN:
                    e.x = X_MIN
                    if e.vx < 0:
                        e.vx = -e.vx
                elif e.x > X_MAX:
                    e.x = X_MAX
                    if e.vx > 0:
                        e.vx = -e.vx
                if e.y < Y_MIN:
                    e.y = Y_MIN
                    if e.vy < 0:
                        e.vy = -e.vy
                if ec.on_touch != 3:
                    if e.y > Y_MAX:
                        e.y = Y_MAX
                        if e.vy > 0:
                            e.vy = -e.vy
            elif ec.ai == 4:  # AI_SWOOP
                if e.age == 36:
                    e.vx = 0x0200 if (self.p_x >> 8) >= (e.x >> 8) else -0x0200
                    e.vy = 0x00C0
                e.x = (e.x + e.vx) & 0xFFFF
                e.y = (e.y + e.vy) & 0xFFFF
            elif ec.ai == 5:  # AI_SCROLL_L
                e.x = (e.x + e.vx) & 0xFFFF
            # AI_STATIC (6): no-op

            # Off-screen / Miss check
            if ec.ai != 6:
                ex, ey = e.x >> 8, e.y >> 8
                if ex < 6 or ex > 240 or ey < 18 or ey > 200:
                    e.active = 0
                    if ec.on_miss == 1:  # ON_MISS_HURT
                        if self.hp > 0:
                            self.hp -= 1
                        self.last_rule_op = 69
                        self.rule_flash = 20
                    elif ec.on_miss == 2:  # ON_MISS_SCORE
                        self.score += 1
                        self.last_rule_op = 77
                        self.rule_flash = 20
                    continue

            # Entity Firing
            if ec.fire != 0:
                if e.fire_cd > 0:
                    e.fire_cd -= 1
                if e.fire_cd == 0:
                    e.fire_cd = 54 if ec.rate == 2 else 72
                    bx0, by0 = (e.x + 0x0400) & 0xFFFF, (e.y + 0x0400) & 0xFFFF
                    if ec.fire == 1:  # FIRE_DOWN
                        self._spawn_ebul(bx0, by0, 0, 0x0240)
                    elif ec.fire == 2:  # FIRE_AIM
                        vx, vy = octant_vel(
                            (self.p_x >> 8) - (e.x >> 8),
                            (self.p_y >> 8) - (e.y >> 8),
                            0x0220, 0x0180, 0x0220,
                        )
                        self._spawn_ebul(bx0, by0, vx, vy)
                    elif ec.fire == 3:  # FIRE_RING
                        if (e.age & 1) == 0:
                            for vx, vy in ((0x0200, 0), (-0x0200, 0), (0, 0x0200), (0, -0x0200)):
                                self._spawn_ebul(bx0, by0, vx, vy)
                        else:
                            for vx, vy in ((0x0170, 0x0170), (-0x0170, 0x0170), (0x0170, -0x0170), (-0x0170, -0x0170)):
                                self._spawn_ebul(bx0, by0, vx, vy)
                    elif ec.fire == 4:  # FIRE_SPREAD
                        for vx, vy in ((-0x0100, 0x0200), (0, 0x0240), (0x0100, 0x0200)):
                            self._spawn_ebul(bx0, by0, vx, vy)

        # 8a. Player Bullets vs Entities
        for b in self.pbuls:
            if not b.active:
                continue
            bx, by = b.x >> 8, b.y >> 8
            for e in self.ents:
                if not e.active:
                    continue
                ex, ey = e.x >> 8, e.y >> 8
                if (ex - 6) <= bx <= (ex + 14) and (ey - 6) <= by <= (ey + 14):
                    ec = cfg.ent[e.cls]
                    if ec.on_shot == 1:  # ON_SHOT_KILL
                        b.active = 0
                        e.active = 0
                        self.score += 1
                        self.last_rule_op = 64
                        self.rule_flash = 20
                        break
                    elif ec.on_shot == 2:  # ON_SHOT_BOUNCE
                        b.active = 0
                        e.vy = -0x0240
                        self.score += 1
                        self.last_rule_op = 65
                        self.rule_flash = 20
                        break

        # 8b. AI_BOUNCE vs AI_STATIC (Breaker Ball vs Brick)
        for i in range(MAX_ENT):
            ei = self.ents[i]
            if not ei.active or cfg.ent[ei.cls].ai != 3:
                continue
            ex, ey = ei.x >> 8, ei.y >> 8
            for j in range(MAX_ENT):
                if j == i:
                    continue
                ej = self.ents[j]
                if not ej.active or cfg.ent[ej.cls].ai != 6:
                    continue
                jx, jy = ej.x >> 8, ej.y >> 8
                if abs(ex - jx) < 14 and abs(ey - jy) < 14:
                    ej.active = 0
                    ei.vy = -ei.vy
                    self.score += 1
                    self.last_rule_op = 68
                    self.rule_flash = 20
                    break

        # 8c. Player vs Entities
        px, py = self.p_x >> 8, self.p_y >> 8
        has_static_cls = any(cfg.ent[c].enabled and cfg.ent[c].ai == 6 for c in (0, 1))
        for e in self.ents:
            if not e.active:
                continue
            ex, ey = e.x >> 8, e.y >> 8
            if abs(px - ex) < 13 and abs(py - ey) < 13:
                ec = cfg.ent[e.cls]
                if ec.on_touch == 1:  # ON_TOUCH_SCORE
                    e.active = 0
                    self.score += 1
                    self.last_rule_op = 66
                    self.rule_flash = 20
                elif ec.on_touch == 3:  # ON_TOUCH_BOUNCE
                    av = -e.vy if e.vy < 0 else e.vy
                    e.vy = -(av if av >= 0x0200 else 0x0200)
                    e.vx = max(-0x0280, min(0x0280, (ex - px) << 4))
                    e.y = max(Y_MIN, self.p_y - (14 << 8))
                    self.last_rule_op = 68
                    self.rule_flash = 20
                    if not has_static_cls:
                        self.score += 1
                elif ec.on_touch == 2:  # ON_TOUCH_HURT
                    if self.shield_timer > 0:
                        e.active = 0
                        self.score += 1
                        self.last_rule_op = 29
                        self.rule_flash = 20
                    elif self.invuln == 0 and self.dash_timer == 0:
                        if self.hp > 0:
                            self.hp -= 1
                        self.invuln = 45
                        self.last_rule_op = 67
                        self.rule_flash = 20
                        if ec.ai != 6:
                            e.active = 0

        # 8d. Player vs Enemy Bullets
        for b in self.ebuls:
            if not b.active:
                continue
            bx, by = b.x >> 8, b.y >> 8
            if (px - 5) <= bx <= (px + 13) and (py - 5) <= by <= (py + 13):
                b.active = 0
                if self.shield_timer == 0 and self.invuln == 0 and self.dash_timer == 0:
                    if self.hp > 0:
                        self.hp -= 1
                    self.invuln = 45
                    self.last_rule_op = 67
                    self.rule_flash = 20

        # 9. Win / Lose Goal Check
        if self.hp == 0:
            self.status = 2
        else:
            if cfg.goal == 0:  # GOAL_SCORE_10
                if self.score >= 10:
                    self.status = 1
            elif cfg.goal == 1:  # GOAL_SCORE_20
                if self.score >= 20:
                    self.status = 1
            elif cfg.goal == 2:  # GOAL_SURVIVE_15S
                if self.frame >= 900:
                    self.status = 1
            elif cfg.goal == 3:  # GOAL_CLEAR_ALL
                has_grid = any(cfg.ent[c].enabled and cfg.ent[c].spawn == 3 for c in (0, 1))
                if has_grid:
                    rem = sum(1 for e in self.ents if e.active and cfg.ent[e.cls].spawn == 3)
                    if rem == 0:
                        self.status = 1
                else:
                    if self.score >= 10:
                        self.status = 1

    def snapshot_bytes(self) -> bytes:
        """Canonical compact binary state snapshot for bit-exact ROM comparison."""
        out = bytearray()
        out.extend(struct.pack(
            "<HHHHHBBBBBBBBhHH",
            self.frame & 0xFFFF,
            self.score & 0xFFFF,
            self.p_x & 0xFFFF,
            self.p_y & 0xFFFF,
            self.game_rng & 0xFFFF,
            self.hp & 0xFF,
            self.status & 0xFF,
            self.invuln & 0xFF,
            self.act_cd & 0xFF,
            self.dash_timer & 0xFF,
            self.shield_timer & 0xFF,
            self.p_ang & 0xFF,
            self.on_ground & 0xFF,
            to_i16(self.p_vy),
            self.spawn_timer[0] & 0xFFFF,
            self.spawn_timer[1] & 0xFFFF,
        ))
        for e in self.ents:
            out.extend(struct.pack(
                "<BBHHhhHB",
                e.active, e.cls, e.x & 0xFFFF, e.y & 0xFFFF,
                to_i16(e.vx), to_i16(e.vy), e.age & 0xFFFF, e.fire_cd & 0xFF,
            ))
        for b in self.pbuls:
            out.extend(struct.pack("<BHHhh", b.active, b.x & 0xFFFF, b.y & 0xFFFF, to_i16(b.vx), to_i16(b.vy)))
        for b in self.ebuls:
            out.extend(struct.pack("<BHHhh", b.active, b.x & 0xFFFF, b.y & 0xFFFF, to_i16(b.vx), to_i16(b.vy)))
        return bytes(out)

    def snapshot_dict(self) -> Dict[str, object]:
        return {
            "frame": self.frame,
            "score": self.score,
            "hp": self.hp,
            "status": self.status,
            "p_x": self.p_x,
            "p_y": self.p_y,
            "p_x_px": self.p_x >> 8,
            "p_y_px": self.p_y >> 8,
            "p_vy": self.p_vy,
            "p_ang": self.p_ang,
            "game_rng": self.game_rng,
            "n_active_ent": sum(1 for e in self.ents if e.active),
            "n_active_pbul": sum(1 for b in self.pbuls if b.active),
            "n_active_ebul": sum(1 for b in self.ebuls if b.active),
            "state_crc16": crc16_ccitt(self.snapshot_bytes()),
            "ents_active": [
                {"i": i, "cls": e.cls, "x": e.x >> 8, "y": e.y >> 8, "vx": e.vx, "vy": e.vy}
                for i, e in enumerate(self.ents) if e.active
            ],
        }


# ---------------------------------------------------------------------------
# Headless Smart-Bot Playtester (for Corpus Filtering & Eval)
# ---------------------------------------------------------------------------


def smart_bot_pad(sim: ArcadeSim) -> int:
    """Heuristic SNES gamepad player tailored to the compiled game rules."""
    cfg = sim.cfg
    px, py = sim.p_x >> 8, sim.p_y >> 8
    pad = 0

    # Identify active entities by role
    targets_catch: List[Tuple[int, int, int]] = []   # (dist, ex, ey) to intercept (score/bounce)
    targets_shoot: List[Tuple[int, int, int]] = []   # (dist, ex, ey) to shoot
    threats: List[Tuple[int, int, int]] = []         # (dist, ex, ey) to dodge

    for e in sim.ents:
        if not e.active:
            continue
        ec = cfg.ent[e.cls]
        ex, ey = e.x >> 8, e.y >> 8
        d = abs(ex - px) + abs(ey - py)
        if ec.on_touch == 3:  # Breaker ball: highest priority when descending!
            prio = d - (120 if e.vy > 0 else 0)
            targets_catch.append((prio, ex, ey))
        elif ec.on_touch == 1:  # Collectible gem/orb
            targets_catch.append((d, ex, ey))
        if ec.on_shot in (1, 2):
            targets_shoot.append((d, ex, ey))
        if ec.on_touch == 2:
            threats.append((d, ex, ey))

    for b in sim.ebuls:
        if b.active:
            bx, by = b.x >> 8, b.y >> 8
            d = abs(bx - px) + abs(by - py)
            threats.append((d, bx, by))

    threats.sort()
    targets_catch.sort()
    targets_shoot.sort()

    # Control-specific navigation
    if cfg.ctrl == 2:  # CTRL_JUMP (Runner)
        # Jump over approaching ground hazards!
        for _, tx, ty in threats:
            if 0 < (tx - px) < 42 and ty >= 176:
                if sim.on_ground and (sim.prev_pad & BTN_UP) == 0:
                    pad |= BTN_UP
                break
        # Grab high gems or shoot right
        if cfg.act in (0, 1, 2) and targets_shoot:
            pad |= BTN_B
        elif cfg.act == 4 and threats and threats[0][0] < 24 and (sim.prev_pad & BTN_B) == 0:
            pad |= BTN_B
        return pad

    if cfg.ctrl == 3:  # CTRL_ORBIT
        # Orbit away from nearest threat, or fire continuously
        if threats and threats[0][0] < 48:
            pad |= BTN_RIGHT
        elif (sim.frame // 25) % 2 == 0:
            pad |= BTN_RIGHT
        else:
            pad |= BTN_LEFT
        if cfg.act in (0, 1, 2):
            pad |= BTN_B
        elif cfg.act in (3, 4) and threats and threats[0][0] < 36 and (sim.prev_pad & BTN_B) == 0:
            pad |= BTN_B
        return pad

    # CTRL_HORIZ (1) or CTRL_FREE4 (0)
    danger = threats[0] if (threats and threats[0][0] < 42) else None
    if danger is not None and not (targets_catch and cfg.ent[0].spawn == 3):
        _, tx, ty = danger
        if tx >= px:
            pad |= BTN_LEFT if px > 24 else BTN_RIGHT
        else:
            pad |= BTN_RIGHT if px < 216 else BTN_LEFT
        if cfg.ctrl == 0:
            if ty >= py:
                pad |= BTN_UP if py > 40 else BTN_DOWN
            else:
                pad |= BTN_DOWN if py < 176 else BTN_UP
        if cfg.act in (3, 4) and danger[0] < 28 and (sim.prev_pad & BTN_B) == 0:
            pad |= BTN_B
    elif targets_catch:
        _, gx, gy = targets_catch[0]
        # In Breaker (static bricks + bouncing orb), offset paddle slightly to steer ball toward bricks!
        if cfg.ent[0].spawn == 3:
            target_x = gx + (7 if ((sim.frame // 45) & 1) == 0 else -7)
        else:
            target_x = gx
        if target_x > px + 3:
            pad |= BTN_RIGHT
        elif target_x < px - 3:
            pad |= BTN_LEFT
        if cfg.ctrl == 0:
            if gy > py + 4:
                pad |= BTN_DOWN
            elif gy < py - 4:
                pad |= BTN_UP
    elif targets_shoot:
        _, sx, sy = targets_shoot[0]
        if cfg.act == 0:  # SHOOT_UP: align X below target
            if sx > px + 5:
                pad |= BTN_RIGHT
            elif sx < px - 5:
                pad |= BTN_LEFT
            if cfg.ctrl == 0 and py < 148:
                pad |= BTN_DOWN
        elif cfg.act == 1:  # SHOOT_RIGHT: align Y left of target
            if cfg.ctrl == 0:
                if sy > py + 5:
                    pad |= BTN_DOWN
                elif sy < py - 5:
                    pad |= BTN_UP
                if px > 64:
                    pad |= BTN_LEFT
        else:  # SHOOT_AIM: strafe safely
            if (sim.frame // 30) % 2 == 0:
                pad |= BTN_RIGHT
            else:
                pad |= BTN_LEFT
    else:
        # Gentle patrol so bot isn't static
        if (sim.frame // 40) % 2 == 0:
            pad |= BTN_RIGHT
        else:
            pad |= BTN_LEFT

    if cfg.act in (0, 1, 2):
        pad |= BTN_B
    return pad


def playtest_game(
    prog: Sequence[int],
    genre_id: int,
    seed_u16: int = 0,
    frames: int = 180,
) -> Tuple[bool, str, Dict[str, object]]:
    """Headless 180-frame smart-bot vs idle-player playtest."""
    ok_struct, s_reason = check_bytecode_structure(prog)
    if not ok_struct:
        return False, f"struct:{s_reason}", {}

    cfg = compile_game(prog)

    # Smart bot run
    bot_sim = ArcadeSim(cfg, genre_id, seed_u16)
    max_ent_seen = 0
    total_active_frames = 0
    for _ in range(frames):
        pad = smart_bot_pad(bot_sim)
        bot_sim.step_frame(pad)
        na = sum(1 for e in bot_sim.ents if e.active)
        if na > max_ent_seen:
            max_ent_seen = na
        if na > 0:
            total_active_frames += 1

    # Idle player run (zero input)
    idle_sim = ArcadeSim(cfg, genre_id, seed_u16)
    idle_frames = max(frames, 240)
    for _ in range(idle_frames):
        idle_sim.step_frame(0)

    # Extended bot run (up to 360f) for win/score responsiveness check
    bot_ext = ArcadeSim(cfg, genre_id, seed_u16)
    for _ in range(360):
        bot_ext.step_frame(smart_bot_pad(bot_ext))
        if bot_ext.status != 0:
            break

    meta = {
        "max_ent_seen": max_ent_seen,
        "active_frames": total_active_frames,
        "bot_score_180": bot_sim.score,
        "bot_hp_180": bot_sim.hp,
        "bot_status_180": bot_sim.status,
        "bot_score_360": bot_ext.score,
        "bot_status_360": bot_ext.status,
        "idle_score": idle_sim.score,
        "idle_hp": idle_sim.hp,
        "idle_hp_lost": cfg.hp_max - idle_sim.hp,
        "idle_status": idle_sim.status,
    }

    # Playability gate:
    # 1. Visually lively: at least 2 entities active at some point & active >= 120/180 frames
    if max_ent_seen < 2 or total_active_frames < 110:
        return False, "not_lively", meta
    # 2. Scorable / winnable by bot (or bot survives cleanly in SURVIVE_15S)
    if cfg.goal == 2:  # GOAL_SURVIVE_15S
        if bot_sim.status == 2:
            return False, "bot_died_fast", meta
    else:
        if bot_ext.score < 2 and bot_ext.status != 1:
            return False, "bot_low_score", meta
    # 3. Interactive & challenging: either bot beats idle in score OR idle loses HP / dies, AND bot doesn't instantly die
    has_danger = (idle_sim.hp < cfg.hp_max) or (idle_sim.status == 2) or (cfg.ent[0].on_touch == 2) or (cfg.ent[0].on_miss == 1) or (cfg.ent[1].enabled and (cfg.ent[1].on_touch == 2 or cfg.ent[1].on_miss == 1))
    bot_outperforms = (bot_ext.score > idle_sim.score) or (bot_sim.hp > idle_sim.hp) or (bot_sim.status == 1 and idle_sim.status != 1)
    if not has_danger:
        return False, "no_danger", meta
    if not bot_outperforms and cfg.goal != 2:
        return False, "bot_no_gain", meta

    return True, "ok", meta


# ---------------------------------------------------------------------------
# Retro 256x224 Mode-1 Gameplay Renderer (for Gallery Inspection)
# ---------------------------------------------------------------------------

# 8x8 mini bitmaps (scaled 2x -> 16x16 crisp retro sprites!)
SPRITE_8X8: Dict[str, List[str]] = {
    "PLAYER_SHIP": [
        "...22...",
        "..2332..",
        "..2332..",
        ".122221.",
        "11233211",
        "12222221",
        "1.1..1.1",
        "..4..4..",
    ],
    "PLAYER_BOT": [
        "..1221..",
        ".123321.",
        ".124421.",
        "..1221..",
        ".122221.",
        "11233211",
        "..1..1..",
        ".11..11.",
    ],
    "PLAYER_PADDLE": [
        "........",
        "........",
        ".122221.",
        "12333321",
        "12222221",
        ".111111.",
        "........",
        "........",
    ],
    "PLAYER_RUNNER": [
        "..222...",
        "..232...",
        "..121...",
        ".12221..",
        ".1.22.1.",
        "..2..2..",
        ".2....2.",
        "11....11",
    ],
    "SPR_ALIEN": [
        ".1....1.",
        "..1..1..",
        ".122221.",
        "12322321",
        "12222221",
        "1.2222.1",
        "1.1..1.1",
        "..1..1..",
    ],
    "SPR_METEOR": [
        "..111...",
        ".12221..",
        "1232211.",
        "12221211",
        "12122221",
        ".122221.",
        "..1121..",
        "...11...",
    ],
    "SPR_ORB": [
        "..1221..",
        ".123321.",
        "12344221",
        "12342221",
        "12222221",
        "12222211",
        ".122211.",
        "..1111..",
    ],
    "SPR_DRONE": [
        "1..22..1",
        ".123321.",
        "..2442..",
        "12233221",
        "12233221",
        "..2222..",
        ".1.22.1.",
        "1......1",
    ],
    "SPR_GEM": [
        "...33...",
        "..2332..",
        ".123421.",
        "12344321",
        "12233221",
        ".122221.",
        "..1221..",
        "...11...",
    ],
    "SPR_BLOCK": [
        "11111111",
        "13333321",
        "13222221",
        "13222221",
        "13222221",
        "12222221",
        "12222211",
        "11111111",
    ],
    "SPR_SPIKE": [
        "...33...",
        "...22...",
        "..2332..",
        "..2222..",
        ".123321.",
        ".122221.",
        "11222211",
        "11111111",
    ],
}

PLAYER_SPR_NAMES = ["PLAYER_SHIP", "PLAYER_BOT", "PLAYER_PADDLE", "PLAYER_RUNNER"]
ENT_SPR_NAMES = ["SPR_ALIEN", "SPR_METEOR", "SPR_ORB", "SPR_DRONE", "SPR_GEM", "SPR_BLOCK", "SPR_SPIKE"]


def render_frame_rgb(sim: ArcadeSim, palettes: Sequence[Sequence[int]], genre_id: int):
    """Render a crisp 256x224 retro SNES Mode 1 gameplay frame as a PIL Image."""
    from PIL import Image, ImageDraw

    pal_bgr = palettes[sim.cfg.pal]
    pal = [bgr555_to_rgb888(c) for c in pal_bgr]

    img = Image.new("RGB", (256, 224), pal[0])
    px_map = img.load()
    draw = ImageDraw.Draw(img)

    # Background pattern inside arena [8..247] x [24..207]
    bg = sim.cfg.bg
    f = sim.frame
    if bg == 0:  # BG_STARS
        for s in range(44):
            sx = 10 + ((s * 53 + (f >> (s & 1))) % 236)
            sy = 26 + ((s * 37 + (f >> (1 + (s & 1)))) % 180)
            c = pal[11 if (s % 5 == 0) else (9 if (s % 2 == 0) else 2)]
            px_map[sx, sy] = c
    elif bg == 1:  # BG_GRID
        off = f & 15
        for gx in range(8, 248, 16):
            draw.line([(gx, 24), (gx, 207)], fill=pal[2])
        for gy in range(24 + off, 208, 16):
            draw.line([(8, gy), (247, gy)], fill=pal[3])
    elif bg == 2:  # BG_SUNSET
        for band in range(8):
            y0 = 24 + band * 23
            draw.rectangle([8, y0, 247, min(207, y0 + 22)], fill=pal[min(7, band)])
        draw.ellipse([96, 68, 160, 132], fill=pal[12], outline=pal[13])
        for gy in range(136, 208, 12):
            draw.line([(8, gy), (247, gy)], fill=pal[1])
    elif bg == 3:  # BG_MATRIX
        for col in range(12, 244, 16):
            hy = 24 + ((col * 7 + f * 2) % 176)
            for k in range(5):
                yy = 24 + ((hy - 24 - k * 8) % 180)
                draw.rectangle([col, yy, col + 3, yy + 4], fill=pal[7 - k])
    elif bg == 4:  # BG_CAVE
        for x in range(8, 248, 16):
            h_top = 8 + ((x * 3 + 7) % 14)
            h_bot = 8 + ((x * 5 + 3) % 12)
            draw.rectangle([x, 24, x + 15, 24 + h_top], fill=pal[3])
            draw.rectangle([x, 207 - h_bot, x + 15, 207], fill=pal[2])
    else:  # BG_OCEAN
        for wy in range(36, 204, 24):
            pts = []
            for wx in range(8, 248, 8):
                dy = (SIN_LUT[(wx * 2 + f * 3 + wy) & 0xFF] >> 5)
                pts.append((wx, wy + dy))
            draw.line(pts, fill=pal[9])

    # Runner floor line if CTRL_JUMP
    if sim.cfg.ctrl == 2:
        draw.rectangle([8, 204, 247, 207], fill=pal[10])

    # Arena border
    draw.rectangle([7, 23, 248, 208], outline=pal[14])

    def draw_spr(name: str, sx: int, sy: int, ramp_base: int) -> None:
        bmp = SPRITE_8X8[name]
        for r, row_s in enumerate(bmp):
            for c, ch in enumerate(row_s):
                if ch == ".":
                    continue
                col = pal[ramp_base + int(ch) - 1]
                x0 = sx + c * 2
                y0 = sy + r * 2
                for dy in (0, 1):
                    for dx in (0, 1):
                        xx, yy = x0 + dx, y0 + dy
                        if 8 <= xx < 248 and 24 <= yy < 208:
                            px_map[xx, yy] = col

    # Entities
    for e in sim.ents:
        if not e.active:
            continue
        ec = sim.cfg.ent[e.cls]
        ramp = 21 if e.cls == 0 else 25
        draw_spr(ENT_SPR_NAMES[ec.spr], e.x >> 8, e.y >> 8, ramp)

    # Player
    px, py = sim.p_x >> 8, sim.p_y >> 8
    if sim.shield_timer > 0:
        draw.ellipse([px - 3, py - 3, px + 18, py + 18], outline=pal[11])
    draw_spr(PLAYER_SPR_NAMES[sim.cfg.player_spr], px, py, 17)

    # Bullets
    for b in sim.pbuls:
        if b.active:
            bx, by = b.x >> 8, b.y >> 8
            draw.rectangle([bx + 2, by + 1, bx + 5, by + 6], fill=pal[29], outline=pal[31])
    for b in sim.ebuls:
        if b.active:
            bx, by = b.x >> 8, b.y >> 8
            draw.ellipse([bx + 1, by + 1, bx + 6, by + 6], fill=pal[30], outline=pal[31])

    # Top HUD bar
    draw.rectangle([0, 0, 255, 22], fill=(8, 10, 18))
    goal_tag = ["S10", "S20", "15S", "CLR"][sim.cfg.goal]
    draw.text((6, 4), f"{GENRE_NAMES[genre_id]:7s} SC:{sim.score:02d} HP:{sim.hp}/{sim.cfg.hp_max} {goal_tag}", fill=(248, 224, 96))

    # Bottom bar
    draw.rectangle([0, 209, 255, 223], fill=(8, 10, 18))
    rule_txt = OP_NAMES[sim.last_rule_op] if (0 <= sim.last_rule_op < M_OUT and sim.rule_flash > 0) else f"F:{sim.frame:03d} {OP_NAMES[18 + sim.cfg.ctrl]}"
    draw.text((6, 211), f"{rule_txt:16s} {OP_NAMES[25 + sim.cfg.act]}", fill=(144, 240, 255))

    return img


# ---------------------------------------------------------------------------
# Synthetic Model & Golden Manifest Export (for ROM Bring-Up & Verification)
# ---------------------------------------------------------------------------


def make_synthetic_model(seed: int = 1337) -> ARCDModel:
    """Create a deterministic random-weight ARCD v1 model for early ROM bring-up."""
    rng = random.Random(seed)

    def rand_block(rows: int, cols: int, mult: int) -> TernaryBlock:
        w = [[rng.choice((-1, 0, 1)) for _ in range(cols)] for _ in range(rows)]
        b = [rng.randint(-30, 30) for _ in range(rows)]
        return TernaryBlock(rows=rows, cols=cols, weights=w, bias=b, mult_q15=mult)

    emb = [[rng.randint(-64, 64) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]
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
    lm_head = rand_block(M_OUT, D_MODEL, 720)
    return ARCDModel(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(temp=0.75),
        sin_lut=build_sin_lut(),
        palettes=build_palettes(),
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def scripted_pad_for_frame(genre_id: int, frame_idx: int) -> int:
    """Deterministic scripted SNES joypad input sequence for golden parity tests.

    Cycles realistic movement + action inputs so both Python and real SNES bsnes
    exercise movement, shooting/dashing/jumping, spawning, collisions, and scoring!
    """
    phase = (frame_idx // 15) % 8
    pad = 0
    if genre_id == 5:  # RUNNER: periodic jumps + fire
        if (frame_idx % 28) in (0, 1, 2):
            pad |= BTN_UP
        if (frame_idx % 12) < 6:
            pad |= BTN_B
        if phase in (2, 3):
            pad |= BTN_RIGHT
        elif phase in (6, 7):
            pad |= BTN_LEFT
        return pad

    if phase in (0, 1, 4):
        pad |= BTN_RIGHT
    elif phase in (2, 3, 5):
        pad |= BTN_LEFT
    if phase in (1, 5):
        pad |= BTN_UP
    elif phase in (3, 7):
        pad |= BTN_DOWN
    if (frame_idx % 10) < 6:
        pad |= BTN_B
    return pad


def build_vm_unit_tests() -> List[Dict[str, object]]:
    """6 handcrafted micro-games covering all 6 genres & every core opcode for Engine B ROM parity."""
    cases: List[Tuple[str, int, int, List[str]]] = [
        (
            "unit_shmup", 0, 7,
            [
                "BG_STARS", "PAL_NEON", "GRAV_NONE", "BOUNDS_CLAMP",
                "CTRL_FREE4", "SPD_MED", "ACT_SHOOT_UP", "PLAYER_SHIP",
                "ENT_A", "SPR_ALIEN", "SPAWN_TOP", "RATE_FAST", "AI_SINE", "FIRE_DOWN", "ON_SHOT_KILL", "ON_TOUCH_HURT",
                "ENT_B", "SPR_DRONE", "SPAWN_TOP", "RATE_MED", "AI_SWOOP", "FIRE_AIM", "ON_SHOT_KILL", "ON_TOUCH_HURT",
                "GOAL_SCORE_10", "HP_3", "HALT",
            ],
        ),
        (
            "unit_dodger", 1, 11,
            [
                "BG_MATRIX", "PAL_FIRE", "GRAV_NONE", "BOUNDS_WRAP",
                "CTRL_FREE4", "SPD_FAST", "ACT_DASH", "PLAYER_SHIP",
                "ENT_A", "SPR_METEOR", "SPAWN_RAIN", "RATE_FAST", "AI_FALL", "FIRE_NONE", "ON_TOUCH_HURT", "ON_MISS_SCORE",
                "ENT_B", "SPR_GEM", "SPAWN_TOP", "RATE_MED", "AI_FALL", "FIRE_NONE", "ON_TOUCH_SCORE",
                "GOAL_SURVIVE_15S", "HP_3", "HALT",
            ],
        ),
        (
            "unit_catcher", 2, 13,
            [
                "BG_OCEAN", "PAL_MINT", "GRAV_NONE", "BOUNDS_CLAMP",
                "CTRL_HORIZ", "SPD_FAST", "ACT_DASH", "PLAYER_PADDLE",
                "ENT_A", "SPR_GEM", "SPAWN_TOP", "RATE_MED", "AI_FALL", "FIRE_NONE", "ON_TOUCH_SCORE", "ON_MISS_HURT",
                "ENT_B", "SPR_SPIKE", "SPAWN_TOP", "RATE_SLOW", "AI_FALL", "FIRE_NONE", "ON_TOUCH_HURT", "ON_MISS_SCORE",
                "GOAL_SCORE_10", "HP_3", "HALT",
            ],
        ),
        (
            "unit_arena", 3, 17,
            [
                "BG_GRID", "PAL_CYBER", "GRAV_NONE", "BOUNDS_CLAMP",
                "CTRL_ORBIT", "SPD_MED", "ACT_SHOOT_AIM", "PLAYER_BOT",
                "ENT_A", "SPR_DRONE", "SPAWN_EDGE", "RATE_MED", "AI_CHASE", "FIRE_RING", "ON_SHOT_KILL", "ON_TOUCH_HURT",
                "ENT_B", "SPR_ORB", "SPAWN_EDGE", "RATE_SLOW", "AI_BOUNCE", "FIRE_SPREAD", "ON_SHOT_BOUNCE", "ON_TOUCH_HURT",
                "GOAL_SCORE_20", "HP_5", "HALT",
            ],
        ),
        (
            "unit_breaker", 4, 19,
            [
                "BG_SUNSET", "PAL_GOLD", "GRAV_NONE", "BOUNDS_CLAMP",
                "CTRL_HORIZ", "SPD_FAST", "ACT_NONE", "PLAYER_PADDLE",
                "ENT_A", "SPR_BLOCK", "SPAWN_GRID", "RATE_SLOW", "AI_STATIC", "FIRE_NONE", "ON_SHOT_KILL",
                "ENT_B", "SPR_ORB", "SPAWN_TOP", "RATE_SLOW", "AI_BOUNCE", "FIRE_NONE", "ON_TOUCH_BOUNCE", "ON_MISS_HURT",
                "GOAL_CLEAR_ALL", "HP_3", "HALT",
            ],
        ),
        (
            "unit_runner", 5, 23,
            [
                "BG_CAVE", "PAL_ROYAL", "GRAV_MED", "BOUNDS_CLAMP",
                "CTRL_JUMP", "SPD_MED", "ACT_SHOOT_RIGHT", "PLAYER_RUNNER",
                "ENT_A", "SPR_SPIKE", "SPAWN_RIGHT", "RATE_MED", "AI_SCROLL_L", "FIRE_NONE", "ON_TOUCH_HURT", "ON_MISS_SCORE",
                "ENT_B", "SPR_GEM", "SPAWN_RIGHT", "RATE_MED", "AI_SINE", "FIRE_NONE", "ON_TOUCH_SCORE", "ON_SHOT_KILL",
                "GOAL_SCORE_10", "HP_3", "HALT",
            ],
        ),
    ]

    out: List[Dict[str, object]] = []
    for name, gid, seed, mnemonics in cases:
        prog = [OP_ID[m] for m in mnemonics]
        cfg = compile_game(prog)
        sim = ArcadeSim(cfg, gid, seed)
        snap0 = sim.snapshot_dict()
        for f in range(60):
            sim.step_frame(scripted_pad_for_frame(gid, f))
        snap60 = sim.snapshot_dict()
        for f in range(60, 120):
            sim.step_frame(scripted_pad_for_frame(gid, f))
        snap120 = sim.snapshot_dict()
        out.append({
            "name": name,
            "genre_id": gid,
            "genre": GENRE_NAMES[gid],
            "seed": seed,
            "prog_bytes": prog,
            "prog_len": len(prog),
            "mnemonics": mnemonics,
            "snap_f0": snap0,
            "snap_f60": snap60,
            "snap_f120": snap120,
        })
    return out


def export_golden(
    model: ARCDModel,
    bin_path: Path,
    manifest_path: Path,
    seeds: Optional[Sequence[int]] = None,
) -> Dict[str, object]:
    raw = model.pack()
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_bytes(raw)
    reloaded = ARCDModel.unpack(raw)
    crc_val = struct.unpack_from("<H", raw, 0x1C)[0]

    if seeds is None:
        seeds = [0] * N_GENRES

    genres_out: List[Dict[str, object]] = []
    for gid in range(N_GENRES):
        seed = int(seeds[gid])
        prog, rng_after, st_crc, steps_log = generate_program(reloaded, gid, seed, trace=True)
        ok_struct, s_reason = check_bytecode_structure(prog)
        cfg = compile_game(prog)
        sim = ArcadeSim(cfg, gid, seed, reloaded.sin_lut)
        snap0 = sim.snapshot_dict()
        for f in range(60):
            sim.step_frame(scripted_pad_for_frame(gid, f))
        snap60 = sim.snapshot_dict()
        for f in range(60, 120):
            sim.step_frame(scripted_pad_for_frame(gid, f))
        snap120 = sim.snapshot_dict()
        pt_ok, pt_reason, pt_meta = playtest_game(prog, gid, seed, frames=180)
        genres_out.append({
            "genre_id": gid,
            "genre": GENRE_NAMES[gid],
            "seed": seed,
            "prog_len": len(prog),
            "prog_bytes": prog,
            "mnemonics": disassemble(prog),
            "valid_structure": ok_struct,
            "structure_reason": s_reason,
            "playtest_ok": pt_ok,
            "playtest_reason": pt_reason,
            "playtest_meta": pt_meta,
            "rng_after": rng_after,
            "state_crc16": st_crc,
            "per_step": steps_log,
            "snap_f0": snap0,
            "snap_f60": snap60,
            "snap_f120": snap120,
        })

    manifest: Dict[str, object] = {
        "spec": "ARCD v1",
        "binary_file": bin_path.name,
        "total_bytes": len(raw),
        "crc16": crc_val,
        "crc16_hex": f"0x{crc_val:04X}",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "genres": genres_out,
        "vm_unit_tests": build_vm_unit_tests(),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="ARCD v1 reference & synthetic fixture exporter")
    ap.add_argument("--export-synthetic", action="store_true", help="Write out/synthetic_arcade.bin + out/synthetic_golden.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = ap.parse_args()

    if args.export_synthetic:
        model = make_synthetic_model(1337)
        bin_path = args.out_dir / "synthetic_arcade.bin"
        man_path = args.out_dir / "synthetic_golden.json"
        man = export_golden(model, bin_path, man_path, seeds=[0, 1, 2, 3, 4, 5])
        print(f"Exported {bin_path} ({man['total_bytes']} B, CRC16={man['crc16_hex']})")
        print(f"Exported {man_path} (6 synthetic genre rollouts + 6 Engine B unit tests)")
        for u in man["vm_unit_tests"]:
            f60, f120 = u["snap_f60"], u["snap_f120"]
            print(
                f"  UNIT {u['name']:12s} len={u['prog_len']:2d}B | "
                f"f60(sc={f60['score']:2d} hp={f60['hp']} ent={f60['n_active_ent']:2d} crc=0x{f60['state_crc16']:04X}) | "
                f"f120(sc={f120['score']:2d} hp={f120['hp']} ent={f120['n_active_ent']:2d} crc=0x{f120['state_crc16']:04X})"
            )


if __name__ == "__main__":
    main()
