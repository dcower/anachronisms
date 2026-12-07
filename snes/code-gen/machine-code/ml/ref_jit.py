"""Bit-exact pure-integer reference implementation of SJIT v1:
  - Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN Code-Gen LLM (L=3, D=96, D_ff=96, V=46, M_out=40)
  - Raw GSU-2 Machine-Code Emitter: translates tokens 0..38 -> raw 1993 SuperFX GSU-2 silicon bytes
  - Bit-Exact Raw GSU-2 Machine-Code Byte Simulator (executes the ACTUAL emitted hex bytes!)
  - Verified Fast Vectorized Simulator (FastJIT) for rapid corpus filtering & gallery rendering
  - Single-bank 62,184-byte SJIT v1 binary pack/unpack (fits in ONE 64 KB GSU-2 ROM bank $41)

Follows snes-ai-jit/ml/SPEC.md bit-for-bit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

# =============================================================================
# Constants & Binary Layout (SJIT v1 — 62,184 B in Single GSU-2 Bank $41)
# =============================================================================

MAGIC = b"SJIT"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
VOCAB_SIZE = 46
M_OUT = 40
N_VIBES = 6
TOP_K = 8
MIN_LEN = 10
MAX_LEN = 28
VM_W = 80
VM_H = 64
VM_PIXELS = VM_W * VM_H  # 5,120

HALT_TOK = 39

# Fixed page-aligned offsets in Bank $41 (total 62,184 B = 0xF2E8 < 65,536 B)
OFF_HEADER = 0x0000
OFF_LUTS = 0x0100
OFF_SIN_LUT = 0x0100
OFF_COS_LUT = 0x0200
OFF_COLOR_MAP = 0x0300
OFF_SIGMOID_LUT = 0x0400
OFF_TANH_LUT = 0x0500
OFF_EXP_LUT = 0x0600
OFF_RAD_LUT = 0x0700
OFF_ANG_LUT = 0x1B00
OFF_RINV_LUT = 0x2F00
OFF_EMIT_TBL = 0x4300
OFF_PALETTES = 0x4500
OFF_EMB = 0x5100
OFF_LAYERS = 0x6240
OFF_LM_HEAD = 0xEEFE
TOTAL_BYTES = 0xF2E8  # 62,184 B

# =============================================================================
# 40-Token Raw SuperFX GSU-2 Machine-Code Vocabulary (Verified via asar 1.91)
# (mnemonic, gsu2_asm, raw_hex_bytes)
# =============================================================================

JIT_OPS: Tuple[Tuple[str, str, bytes], ...] = (
    # 0..7: Input loads into R0
    ("LD_X",    "MOVE R0,R1",                         bytes.fromhex("21 10")),
    ("LD_Y",    "MOVE R0,R2",                         bytes.fromhex("22 10")),
    ("LD_T",    "MOVE R0,R3",                         bytes.fromhex("23 10")),
    ("LD_CX",   "MOVE R0,R4",                         bytes.fromhex("24 10")),
    ("LD_CY",   "MOVE R0,R5",                         bytes.fromhex("25 10")),
    ("LD_RAD",  "IWT R0,#$0700;TO R14;ADD R11;GETB",  bytes.fromhex("F0 00 07 1E 5B EF")),
    ("LD_ANG",  "IWT R0,#$1B00;TO R14;ADD R11;GETB",  bytes.fromhex("F0 00 1B 1E 5B EF")),
    ("LD_RINV", "IWT R0,#$2F00;TO R14;ADD R11;GETB",  bytes.fromhex("F0 00 2F 1E 5B EF")),
    # 8..11: Scratch temp registers A=R7, B=R8
    ("ST_A",    "MOVE R7,R0",                         bytes.fromhex("20 17")),
    ("ST_B",    "MOVE R8,R0",                         bytes.fromhex("20 18")),
    ("LD_A",    "MOVE R0,R7",                         bytes.fromhex("27 10")),
    ("LD_B",    "MOVE R0,R8",                         bytes.fromhex("28 10")),
    # 12..18: 1-byte GSU-2 ADD Rn
    ("ADD_X",   "ADD R1",                             bytes.fromhex("51")),
    ("ADD_Y",   "ADD R2",                             bytes.fromhex("52")),
    ("ADD_T",   "ADD R3",                             bytes.fromhex("53")),
    ("ADD_CX",  "ADD R4",                             bytes.fromhex("54")),
    ("ADD_CY",  "ADD R5",                             bytes.fromhex("55")),
    ("ADD_A",   "ADD R7",                             bytes.fromhex("57")),
    ("ADD_B",   "ADD R8",                             bytes.fromhex("58")),
    # 19..23: 1-byte GSU-2 SUB Rn
    ("SUB_X",   "SUB R1",                             bytes.fromhex("61")),
    ("SUB_Y",   "SUB R2",                             bytes.fromhex("62")),
    ("SUB_T",   "SUB R3",                             bytes.fromhex("63")),
    ("SUB_A",   "SUB R7",                             bytes.fromhex("67")),
    ("SUB_B",   "SUB R8",                             bytes.fromhex("68")),
    # 24..28: GSU-2 Bitwise XOR / AND
    ("XOR_A",   "XOR R7",                             bytes.fromhex("3D C7")),
    ("XOR_B",   "XOR R8",                             bytes.fromhex("3D C8")),
    ("XOR_X",   "XOR R1",                             bytes.fromhex("3D C1")),
    ("XOR_Y",   "XOR R2",                             bytes.fromhex("3D C2")),
    ("AND_A",   "AND R7",                             bytes.fromhex("77")),
    # 29..34: GSU-2 Shift / High-Byte / Hardware Multiply
    ("SHL1",    "ADD R0",                             bytes.fromhex("50")),
    ("ASR",     "ASR",                                bytes.fromhex("96")),
    ("HIB",     "HIB",                                bytes.fromhex("C0")),
    ("MUL_3",   "MULT #3",                            bytes.fromhex("3E 83")),
    ("MUL_A",   "MULT R7",                            bytes.fromhex("87")),
    ("MUL_B",   "MULT R8",                            bytes.fromhex("88")),
    # 35..38: ROM-LUT Trig & Averaging Macros
    ("SIN",     "LOB;TO R14;ADD R9;GETBS",            bytes.fromhex("9E 1E 59 3F EF")),
    ("COS",     "LOB;TO R14;ADD R10;GETBS",           bytes.fromhex("9E 1E 5A 3F EF")),
    ("MIX_A",   "ADD R7;ASR",                         bytes.fromhex("57 96")),
    ("MIX_B",   "ADD R8;ASR",                         bytes.fromhex("58 96")),
    # 39: End JIT body -> append hardware epilogue
    ("HALT",    "EPILOGUE",                           b""),
)

assert len(JIT_OPS) == M_OUT

VIBE_NAMES: Tuple[str, ...] = ("PLASMA", "VORTEX", "TUNNEL", "MOIRE", "WARP", "NEBULA")
PROMPT_NAMES: Tuple[str, ...] = tuple(f"<{v}>" for v in VIBE_NAMES)

OP_NAMES: Tuple[str, ...] = tuple(op[0] for op in JIT_OPS) + PROMPT_NAMES
OP_ASM: Tuple[str, ...] = tuple(op[1] for op in JIT_OPS)
OP_BYTES: Tuple[bytes, ...] = tuple(op[2] for op in JIT_OPS)
OP_BY_NAME: Dict[str, int] = {name: i for i, name in enumerate(OP_NAMES)}

# HUD CGRAM indices 0..3 (identical across all 6 prompts, SNES BGR555)
HUD_PALETTE_BGR555: Tuple[int, int, int, int] = (
    0x1041,  # 0: #080A10 dark backdrop
    0x7FFF,  # 1: #F8F8F8 HUD white
    0x273F,  # 2: #F8C848 HUD gold
    0x45EE,  # 3: #707888 HUD muted gray
)


# =============================================================================
# Integer Helpers & CRC16
# =============================================================================

def to_i16(x: int) -> int:
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


def to_i8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x >= 128 else x


def clamp_i8(x: int) -> int:
    if x < -127:
        return -127
    if x > 127:
        return 127
    return x


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    r5 = max(0, min(31, r >> 3))
    g5 = max(0, min(31, g >> 3))
    b5 = max(0, min(31, b >> 3))
    return (b5 << 10) | (g5 << 5) | r5


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r5 = c & 0x1F
    g5 = (c >> 5) & 0x1F
    b5 = (c >> 10) & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))


# =============================================================================
# Standard LUTs, EMIT_TBL & 6 Curated Demoscene Palettes
# =============================================================================

def build_sin_lut() -> List[int]:
    return [int(round(127.0 * math.sin(2.0 * math.pi * i / 256.0))) for i in range(256)]


def build_cos_lut(sin_lut: Optional[Sequence[int]] = None) -> List[int]:
    s = sin_lut if sin_lut is not None else build_sin_lut()
    return [int(s[(i + 64) & 0xFF]) for i in range(256)]


def build_color_map() -> List[int]:
    return [4 + ((i * 252) >> 8) for i in range(256)]


def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float = 0.85) -> List[int]:
    denom = 16.0 * temp
    out = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    out[0] = 31
    return out


def build_spatial_luts() -> Tuple[List[int], List[int], List[int]]:
    rad = []
    ang = []
    rinv = []
    for y in range(VM_H):
        dy = y - 31.5
        for x in range(VM_W):
            dx = x - 39.5
            r = math.hypot(dx, dy)
            rad.append(min(255, int(round(r * 5.0))))
            a = int(round((math.atan2(dy, dx) + math.pi) / (2.0 * math.pi) * 256.0)) & 0xFF
            ang.append(a)
            rinv.append(min(255, int(round(1536.0 / (r + 5.0)))))
    return rad, ang, rinv


def build_emit_table_bytes() -> bytes:
    """Pack 40 x 8-byte entries: [len_u8, b0..b5, 0]."""
    out = bytearray()
    for _, _, raw in JIT_OPS:
        assert len(raw) <= 6
        entry = bytes([len(raw)]) + raw + b"\x00" * (7 - len(raw))
        assert len(entry) == 8
        out.extend(entry)
    assert len(out) == M_OUT * 8
    return bytes(out)


def _cyclic_stops_palette(stops: Sequence[Tuple[int, int, int]]) -> List[int]:
    pal = list(HUD_PALETTE_BGR555)
    n = len(stops)
    for k in range(252):
        t = (k / 252.0) * n
        i0 = int(t) % n
        i1 = (i0 + 1) % n
        f = t - math.floor(t)
        w = 0.5 - 0.5 * math.cos(math.pi * f)
        r = int(round(stops[i0][0] * (1.0 - w) + stops[i1][0] * w))
        g = int(round(stops[i0][1] * (1.0 - w) + stops[i1][1] * w))
        b = int(round(stops[i0][2] * (1.0 - w) + stops[i1][2] * w))
        pal.append(rgb888_to_bgr555(r, g, b))
    assert len(pal) == 256
    return pal


def build_palettes() -> List[List[int]]:
    """6 iconic cyclic 252-color SNES Mode 3 palettes (indices 4..255)."""
    return [
        # 0: PLASMA — Amiga / Future Crew Neon Rainbow Fire
        _cyclic_stops_palette([
            (18, 8, 56), (120, 16, 176), (248, 32, 136), (255, 136, 24),
            (255, 244, 96), (48, 236, 216), (24, 96, 232),
        ]),
        # 1: VORTEX — Psychedelic Ultraviolet / Electric Vortex
        _cyclic_stops_palette([
            (16, 6, 48), (112, 24, 232), (244, 40, 184), (255, 192, 64),
            (144, 255, 72), (24, 224, 208), (48, 56, 208),
        ]),
        # 2: TUNNEL — Cyberpunk Acid Void (high-contrast 3D depth)
        _cyclic_stops_palette([
            (8, 6, 20), (48, 12, 116), (24, 160, 248), (224, 252, 255),
            (248, 40, 192), (76, 12, 104),
        ]),
        # 3: MOIRE — Laser Interference Cyan / Magenta / Gold
        _cyclic_stops_palette([
            (10, 12, 32), (24, 208, 248), (248, 252, 255), (255, 216, 56),
            (248, 32, 152), (88, 24, 176),
        ]),
        # 4: WARP — Bioluminescent Liquid Chrome & Aurora
        _cyclic_stops_palette([
            (6, 16, 44), (16, 68, 168), (32, 196, 248), (96, 255, 196),
            (240, 255, 252), (160, 120, 255), (28, 32, 112),
        ]),
        # 5: NEBULA — Deep-Space Solar Flare & Cosmic Violet
        _cyclic_stops_palette([
            (10, 4, 28), (64, 12, 112), (192, 24, 128), (255, 104, 32),
            (255, 228, 128), (112, 192, 255), (32, 48, 152),
        ]),
    ]


# =============================================================================
# Ternary Packing / Unpacking (4 trits/byte LSB-first: 00=0, 01=+1, 10=-1, 11=0)
# =============================================================================

TRIT_DECODE = (0, 1, -1, 0)


def pack_ternary(w_mat: np.ndarray) -> bytes:
    m, k = w_mat.shape
    assert k % 4 == 0
    w = np.asarray(w_mat, dtype=np.int8).reshape(m, k // 4, 4)
    codes = np.zeros_like(w, dtype=np.uint8)
    codes[w == 1] = 1
    codes[w == -1] = 2
    packed = (
        codes[:, :, 0]
        | (codes[:, :, 1] << 2)
        | (codes[:, :, 2] << 4)
        | (codes[:, :, 3] << 6)
    )
    return packed.tobytes()


def unpack_ternary(buf: bytes, m: int, k: int) -> List[List[int]]:
    assert k % 4 == 0
    row_bytes = k // 4
    assert len(buf) == m * row_bytes
    rows: List[List[int]] = []
    idx = 0
    for _ in range(m):
        row: List[int] = []
        for _ in range(row_bytes):
            b = buf[idx]
            idx += 1
            row.append(TRIT_DECODE[b & 3])
            row.append(TRIT_DECODE[(b >> 2) & 3])
            row.append(TRIT_DECODE[(b >> 4) & 3])
            row.append(TRIT_DECODE[(b >> 6) & 3])
        rows.append(row)
    return rows


# =============================================================================
# SJIT v1 Model Container (Pack / Unpack)
# =============================================================================

@dataclass
class TernaryBlock:
    m: int
    k: int
    w: List[List[int]]    # m x k in {-1, 0, +1}
    bias: List[int]       # m ints in [-127, 127]
    mult_q15: int         # uint16 in [0, 32767]

    def to_bytes(self) -> bytes:
        w_arr = np.asarray(self.w, dtype=np.int8)
        w_bytes = pack_ternary(w_arr)
        b_bytes = struct.pack(f"<{self.m}b", *[clamp_i8(b) for b in self.bias])
        m_bytes = struct.pack("<H", int(self.mult_q15) & 0x7FFF)
        return w_bytes + b_bytes + m_bytes

    @classmethod
    def from_bytes(cls, data: bytes, offset: int, m: int, k: int) -> Tuple["TernaryBlock", int]:
        wb_len = m * (k // 4)
        w = unpack_ternary(data[offset : offset + wb_len], m, k)
        offset += wb_len
        bias = list(struct.unpack_from(f"<{m}b", data, offset))
        offset += m
        (mult_q15,) = struct.unpack_from("<H", data, offset)
        offset += 2
        return cls(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15), offset


@dataclass
class LayerBlocks:
    w_z: TernaryBlock
    w_h: TernaryBlock
    w_o: TernaryBlock
    w_up: TernaryBlock
    w_dn: TernaryBlock


@dataclass
class SJITModel:
    sin_lut: List[int]              # 256 int8
    cos_lut: List[int]              # 256 int8
    color_map: List[int]            # 256 uint8
    sigmoid_lut: List[int]          # 256 uint8
    tanh_lut: List[int]             # 256 int8
    exp_lut: List[int]              # 256 uint8
    rad_lut: List[int]              # 5120 uint8
    ang_lut: List[int]              # 5120 uint8
    rinv_lut: List[int]             # 5120 uint8
    emit_tbl: bytes                 # 320 bytes (40 x 8B)
    palettes: List[List[int]]       # 6 x 256 uint16 BGR555
    emb: List[List[int]]            # 46 x 96 int8
    layers: List[LayerBlocks]       # 3 layers
    lm_head: TernaryBlock           # 40 x 96
    crc16: int = 0

    def to_bytes(self) -> bytes:
        body = bytearray()
        # 0x0040..0x00FF padding (192 B)
        body.extend(b"\x00" * (OFF_LUTS - 64))
        assert 64 + len(body) == OFF_SIN_LUT
        body.extend(struct.pack("<256b", *self.sin_lut))
        assert 64 + len(body) == OFF_COS_LUT
        body.extend(struct.pack("<256b", *self.cos_lut))
        assert 64 + len(body) == OFF_COLOR_MAP
        body.extend(struct.pack("<256B", *self.color_map))
        assert 64 + len(body) == OFF_SIGMOID_LUT
        body.extend(struct.pack("<256B", *self.sigmoid_lut))
        assert 64 + len(body) == OFF_TANH_LUT
        body.extend(struct.pack("<256b", *self.tanh_lut))
        assert 64 + len(body) == OFF_EXP_LUT
        body.extend(struct.pack("<256B", *self.exp_lut))
        assert 64 + len(body) == OFF_RAD_LUT
        body.extend(bytes(self.rad_lut))
        assert 64 + len(body) == OFF_ANG_LUT
        body.extend(bytes(self.ang_lut))
        assert 64 + len(body) == OFF_RINV_LUT
        body.extend(bytes(self.rinv_lut))
        assert 64 + len(body) == OFF_EMIT_TBL
        assert len(self.emit_tbl) == M_OUT * 8
        body.extend(self.emit_tbl)
        # 0x4440..0x44FF padding (192 B)
        body.extend(b"\x00" * (OFF_PALETTES - (OFF_EMIT_TBL + M_OUT * 8)))
        assert 64 + len(body) == OFF_PALETTES
        for pal in self.palettes:
            assert len(pal) == 256
            body.extend(struct.pack("<256H", *pal))
        assert 64 + len(body) == OFF_EMB
        for row in self.emb:
            assert len(row) == D_MODEL
            body.extend(struct.pack(f"<{D_MODEL}b", *[clamp_i8(v) for v in row]))
        assert 64 + len(body) == OFF_LAYERS
        for lyr in self.layers:
            body.extend(lyr.w_z.to_bytes())
            body.extend(lyr.w_h.to_bytes())
            body.extend(lyr.w_o.to_bytes())
            body.extend(lyr.w_up.to_bytes())
            body.extend(lyr.w_dn.to_bytes())
        assert 64 + len(body) == OFF_LM_HEAD
        body.extend(self.lm_head.to_bytes())
        assert 64 + len(body) == TOTAL_BYTES

        def _make_hdr(crc_val: int) -> bytes:
            return struct.pack(
                "<4sBBBBBBBBBBBBHHHHHHHH32s",
                MAGIC,
                VERSION,
                N_LAYERS,
                D_MODEL,
                D_FF,
                VOCAB_SIZE,
                M_OUT,
                N_VIBES,
                TOP_K,
                MIN_LEN,
                MAX_LEN,
                VM_W,
                VM_H,
                OFF_LUTS,
                OFF_EMIT_TBL,
                OFF_PALETTES,
                OFF_EMB,
                OFF_LAYERS,
                OFF_LM_HEAD,
                TOTAL_BYTES,
                crc_val,
                b"\x00" * 32,
            )

        raw_zero = _make_hdr(0) + bytes(body)
        assert len(raw_zero) == TOTAL_BYTES
        crc = crc16_ccitt(raw_zero)
        self.crc16 = crc
        return _make_hdr(crc) + bytes(body)

    @classmethod
    def from_bytes(cls, data: bytes) -> "SJITModel":
        assert len(data) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(data)}"
        fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHH32s", data, 0)
        magic, ver, nl, dm, dff, vs, mout, nv, tk, minl, maxl, w, h = fields[:13]
        off_luts, off_emit, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored = fields[13:21]
        assert magic == MAGIC and ver == VERSION
        assert (nl, dm, dff, vs, mout, nv, tk, minl, maxl, w, h) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_VIBES, TOP_K, MIN_LEN, MAX_LEN, VM_W, VM_H
        )
        assert (off_luts, off_emit, off_pal, off_emb, off_layers, off_lm, total_b) == (
            OFF_LUTS, OFF_EMIT_TBL, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
        )
        # Verify CRC16 (offset 0x1E..0x1F)
        chk = bytearray(data)
        chk[0x1E] = 0
        chk[0x1F] = 0
        crc_calc = crc16_ccitt(bytes(chk))
        assert crc_calc == crc_stored, f"CRC mismatch: calc={crc_calc:#06x} stored={crc_stored:#06x}"

        sin_lut = list(struct.unpack_from("<256b", data, OFF_SIN_LUT))
        cos_lut = list(struct.unpack_from("<256b", data, OFF_COS_LUT))
        color_map = list(data[OFF_COLOR_MAP : OFF_COLOR_MAP + 256])
        sigmoid_lut = list(data[OFF_SIGMOID_LUT : OFF_SIGMOID_LUT + 256])
        tanh_lut = list(struct.unpack_from("<256b", data, OFF_TANH_LUT))
        exp_lut = list(data[OFF_EXP_LUT : OFF_EXP_LUT + 256])
        rad_lut = list(data[OFF_RAD_LUT : OFF_RAD_LUT + VM_PIXELS])
        ang_lut = list(data[OFF_ANG_LUT : OFF_ANG_LUT + VM_PIXELS])
        rinv_lut = list(data[OFF_RINV_LUT : OFF_RINV_LUT + VM_PIXELS])
        emit_tbl = bytes(data[OFF_EMIT_TBL : OFF_EMIT_TBL + M_OUT * 8])

        palettes = [
            list(struct.unpack_from("<256H", data, OFF_PALETTES + v * 512))
            for v in range(N_VIBES)
        ]
        emb = [
            list(struct.unpack_from(f"<{D_MODEL}b", data, OFF_EMB + tok * D_MODEL))
            for tok in range(VOCAB_SIZE)
        ]

        off = OFF_LAYERS
        layers: List[LayerBlocks] = []
        for _ in range(N_LAYERS):
            wz, off = TernaryBlock.from_bytes(data, off, D_MODEL, D_MODEL)
            wh, off = TernaryBlock.from_bytes(data, off, D_MODEL, D_MODEL)
            wo, off = TernaryBlock.from_bytes(data, off, D_MODEL, D_MODEL)
            wup, off = TernaryBlock.from_bytes(data, off, D_FF, D_MODEL)
            wdn, off = TernaryBlock.from_bytes(data, off, D_MODEL, D_FF)
            layers.append(LayerBlocks(w_z=wz, w_h=wh, w_o=wo, w_up=wup, w_dn=wdn))
        assert off == OFF_LM_HEAD
        lm_head, off = TernaryBlock.from_bytes(data, off, M_OUT, D_MODEL)
        assert off == TOTAL_BYTES

        return cls(
            sin_lut=sin_lut,
            cos_lut=cos_lut,
            color_map=color_map,
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            rad_lut=rad_lut,
            ang_lut=ang_lut,
            rinv_lut=rinv_lut,
            emit_tbl=emit_tbl,
            palettes=palettes,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
            crc16=crc_stored,
        )

    @classmethod
    def load(cls, path: Path | str) -> "SJITModel":
        return cls.from_bytes(Path(path).read_bytes())

    def save(self, path: Path | str) -> bytes:
        raw = self.to_bytes()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(raw)
        return raw


# =============================================================================
# Engine A: Bit-Exact Pure-Integer 1.58-Bit MinGRU Inference
# =============================================================================

def scaled_dot_row(w_row: Sequence[int], vec: Sequence[int], mult_q15: int, bias_i8: int) -> int:
    acc = 0
    for wk, vk in zip(w_row, vec):
        if wk == 1:
            acc += vk
        elif wk == -1:
            acc -= vk
    # Exact GSU-2 FMULT; ROL: arithmetic shift right by 15 of signed 32-bit product
    val = (acc * mult_q15) >> 15
    return clamp_i8(val + bias_i8)


def step_llm_token(model: SJITModel, tok: int, h: List[List[int]]) -> List[int]:
    """Run one bit-exact token step, mutating h[3][96] in place; return logits[40] (int8)."""
    x = list(model.emb[tok])
    sig = model.sigmoid_lut
    th = model.tanh_lut

    for l in range(N_LAYERS):
        lyr = model.layers[l]
        hl = h[l]

        # MinGRU fused gate + candidate + state update
        for i in range(D_MODEL):
            z_pre = scaled_dot_row(lyr.w_z.w[i], x, lyr.w_z.mult_q15, lyr.w_z.bias[i])
            h_pre = scaled_dot_row(lyr.w_h.w[i], x, lyr.w_h.mult_q15, lyr.w_h.bias[i])
            z_u8 = sig[z_pre + 128]
            ht_i8 = th[h_pre + 128]
            num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
            hl[i] = clamp_i8((num >> 8) - 128)

        # W_o residual in-place on x
        for j in range(D_MODEL):
            o_val = scaled_dot_row(lyr.w_o.w[j], hl, lyr.w_o.mult_q15, lyr.w_o.bias[j])
            x[j] = clamp_i8(x[j] + o_val)

        # ReLU FFN residual
        tmp = [0] * D_FF
        for m in range(D_FF):
            u = scaled_dot_row(lyr.w_up.w[m], x, lyr.w_up.mult_q15, lyr.w_up.bias[m])
            tmp[m] = u if u > 0 else 0
        for j in range(D_MODEL):
            d_val = scaled_dot_row(lyr.w_dn.w[j], tmp, lyr.w_dn.mult_q15, lyr.w_dn.bias[j])
            x[j] = clamp_i8(x[j] + d_val)

    lm = model.lm_head
    logits = [scaled_dot_row(lm.w[v], x, lm.mult_q15, lm.bias[v]) for v in range(M_OUT)]
    return logits


def init_lfsr(vibe_id: int, seed_u16: int) -> int:
    rng = ((seed_u16 & 0xFFFF) ^ (((vibe_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    return 0xACE1 if rng == 0 else rng


def step_lfsr(rng: int) -> int:
    lsb = rng & 1
    rng >>= 1
    if lsb:
        rng ^= 0xB400
    return rng & 0xFFFF


def state_crc16(h: List[List[int]]) -> int:
    raw = bytearray()
    for hl in h:
        for v in hl:
            raw.append(v & 0xFF)
    return crc16_ccitt(bytes(raw))


def sample_top8(
    logits: List[int],
    exp_lut: Sequence[int],
    rng: int,
    step: int,
) -> Tuple[int, int, List[Tuple[int, int]], int]:
    """Bit-exact Top-8 sampling (division-free UMULT+HIB). Returns (next_tok, new_rng, top8, thresh)."""
    masked = list(logits)
    if step < MIN_LEN:
        masked[HALT_TOK] = -128  # suppress HALT before min_len

    top_idx = [-1] * TOP_K
    top_val = [-129] * TOP_K
    for v in range(M_OUT):
        lv = masked[v]
        for p in range(TOP_K):
            if lv > top_val[p]:
                for q in range(TOP_K - 1, p, -1):
                    top_idx[q] = top_idx[q - 1]
                    top_val[q] = top_val[q - 1]
                top_idx[p] = v
                top_val[p] = lv
                break

    max_l = top_val[0]
    weights = []
    sum_w = 0
    for i in range(TOP_K):
        d = max_l - top_val[i]
        if d > 255:
            d = 255
        w = exp_lut[d]
        weights.append(w)
        sum_w += w

    rng = step_lfsr(rng)
    thresh = ((rng & 0xFF) * sum_w) >> 8

    acc = 0
    chosen = top_idx[0]
    for i in range(TOP_K):
        acc += weights[i]
        if acc > thresh:
            chosen = top_idx[i]
            break

    top8 = [(top_idx[i], top_val[i]) for i in range(TOP_K)]
    return chosen, rng, top8, thresh


def generate_jit_program(
    model: SJITModel,
    vibe_id: int,
    seed_u16: int,
    trace: bool = False,
) -> Tuple[List[int], Optional[List[Dict]]]:
    """Generate a complete 10..28-token raw GSU-2 JIT program bit-exact per SPEC.md."""
    assert 0 <= vibe_id < N_VIBES
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = init_lfsr(vibe_id, seed_u16)
    tok = M_OUT + vibe_id
    prog: List[int] = []
    steps_trace: List[Dict] = []

    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(HALT_TOK)  # Forced HALT
            if trace:
                steps_trace.append({
                    "step": step,
                    "in_tok": tok,
                    "out_tok": HALT_TOK,
                    "forced_halt": True,
                    "rng_after": rng,
                    "state_crc16": state_crc16(h),
                })
            break

        logits = step_llm_token(model, tok, h)
        next_tok, rng, top8, thresh = sample_top8(logits, model.exp_lut, rng, step)
        prog.append(next_tok)
        if trace:
            steps_trace.append({
                "step": step,
                "in_tok": tok,
                "out_tok": next_tok,
                "top8": top8,
                "thresh": thresh,
                "rng_after": rng,
                "state_crc16": state_crc16(h),
            })
        if next_tok == HALT_TOK:
            break
        tok = next_tok

    return prog, (steps_trace if trace else None)


# =============================================================================
# Raw SuperFX GSU-2 Machine Code Emitter & Exact Silicon Byte Simulator
# =============================================================================

def emit_gsu2_bytes(prog: Sequence[int], emit_tbl: Optional[bytes] = None) -> bytes:
    """Emit raw 1993 SuperFX GSU-2 silicon machine-code bytes for prog (stopping at HALT)."""
    out = bytearray()
    for tok in prog:
        if tok == HALT_TOK:
            break
        if emit_tbl is not None:
            off = tok * 8
            n = emit_tbl[off]
            out.extend(emit_tbl[off + 1 : off + 1 + n])
        else:
            out.extend(OP_BYTES[tok])
    return bytes(out)


def disassemble_tokens(prog: Sequence[int]) -> str:
    return " ".join(OP_NAMES[op] for op in prog)


def disassemble_gsu2(prog: Sequence[int]) -> List[str]:
    """Human-readable GSU-2 assembly listing with exact emitted hex bytes."""
    lines: List[str] = []
    pc = 0
    for tok in prog:
        if tok == HALT_TOK:
            lines.append(f"+{pc:02X}: [EPILOGUE: COLOR; PLOT; LOOP]")
            break
        raw = OP_BYTES[tok]
        lines.append(f"+{pc:02X}: {raw.hex(' ').upper():<17s} ; {OP_NAMES[tok]} ({OP_ASM[tok]})")
        pc += len(raw)
    return lines


def _build_bank41_rom_slice(
    sin_lut: Sequence[int],
    cos_lut: Sequence[int],
    color_map: Sequence[int],
    rad_lut: Sequence[int],
    ang_lut: Sequence[int],
    rinv_lut: Sequence[int],
) -> bytes:
    """Build exact Bank $41 ROM byte image for $0000..$42FF so raw GSU-2 R14+GETB/GETBS reads match hardware."""
    rom = bytearray(OFF_EMIT_TBL)
    rom[OFF_SIN_LUT : OFF_SIN_LUT + 256] = struct.pack("<256b", *sin_lut)
    rom[OFF_COS_LUT : OFF_COS_LUT + 256] = struct.pack("<256b", *cos_lut)
    rom[OFF_COLOR_MAP : OFF_COLOR_MAP + 256] = bytes(color_map)
    rom[OFF_RAD_LUT : OFF_RAD_LUT + VM_PIXELS] = bytes(rad_lut)
    rom[OFF_ANG_LUT : OFF_ANG_LUT + VM_PIXELS] = bytes(ang_lut)
    rom[OFF_RINV_LUT : OFF_RINV_LUT + VM_PIXELS] = bytes(rinv_lut)
    return bytes(rom)


def exec_gsu2_bytes_pixel(
    code_bytes: bytes,
    x: int,
    y: int,
    t: int,
    px: int,
    rom_bank41: bytes,
    color_map: Sequence[int],
) -> int:
    """Bit-exact SuperFX GSU-2 silicon byte decoder executing the ACTUAL emitted machine-code bytes."""
    # Registers R0..R14 (stored as signed int16; hardware is 16-bit)
    R = [0] * 16
    R[0] = 0
    R[1] = to_i16(x)
    R[2] = to_i16(y)
    R[3] = to_i16(t)
    R[4] = to_i16(x - 40)
    R[5] = to_i16(y - 32)
    R[7] = 0
    R[8] = 0
    R[9] = OFF_SIN_LUT
    R[10] = OFF_COS_LUT
    R[11] = to_i16(px)
    R[14] = 0

    rom_buf = 0
    sreg = 0
    dreg = 0
    alt1 = False
    alt2 = False
    b_flag = False

    def reset_prefix() -> None:
        nonlocal sreg, dreg, alt1, alt2, b_flag
        sreg = 0
        dreg = 0
        alt1 = False
        alt2 = False
        b_flag = False

    def write_reg(idx: int, val: int) -> None:
        nonlocal rom_buf
        R[idx] = to_i16(val)
        if idx == 14:
            addr = R[14] & 0xFFFF
            rom_buf = rom_bank41[addr] if addr < len(rom_bank41) else 0

    pc = 0
    n = len(code_bytes)
    while pc < n:
        op = code_bytes[pc]
        pc += 1

        if 0x10 <= op <= 0x1F:
            # TO Rn (or MOVE Rd, Rs when B=1)
            rn = op & 0x0F
            if b_flag:
                write_reg(rn, R[sreg])
                reset_prefix()
            else:
                dreg = rn
        elif 0x20 <= op <= 0x2F:
            # WITH Rn
            rn = op & 0x0F
            sreg = rn
            dreg = rn
            b_flag = True
        elif op == 0x3D:
            alt1 = True
        elif op == 0x3E:
            alt2 = True
        elif op == 0x3F:
            alt1 = True
            alt2 = True
        elif 0xB0 <= op <= 0xBF:
            # FROM Rn (or MOVES Rd, Rs when B=1)
            rn = op & 0x0F
            if b_flag:
                write_reg(dreg, R[rn])
                reset_prefix()
            else:
                sreg = rn
        elif 0x50 <= op <= 0x5F:
            # ADD Rn (alt1=ADC, alt2=ADD #n)
            rn = op & 0x0F
            if not alt1 and not alt2:
                write_reg(dreg, R[sreg] + R[rn])
            elif not alt1 and alt2:
                write_reg(dreg, R[sreg] + rn)
            else:
                raise ValueError(f"Unsupported ADD variant op={op:#x} alt1={alt1} alt2={alt2}")
            reset_prefix()
        elif 0x60 <= op <= 0x6F:
            # SUB Rn
            rn = op & 0x0F
            if not alt1 and not alt2:
                write_reg(dreg, R[sreg] - R[rn])
            elif not alt1 and alt2:
                write_reg(dreg, R[sreg] - rn)
            else:
                raise ValueError(f"Unsupported SUB variant op={op:#x}")
            reset_prefix()
        elif 0x71 <= op <= 0x7F:
            # AND Rn
            rn = op & 0x0F
            if not alt1 and not alt2:
                write_reg(dreg, R[sreg] & R[rn])
            elif not alt1 and alt2:
                write_reg(dreg, R[sreg] & rn)
            else:
                raise ValueError(f"Unsupported AND variant op={op:#x}")
            reset_prefix()
        elif 0x80 <= op <= 0x8F:
            # MULT Rn / UMULT Rn / MULT #n / UMULT #n
            rn = op & 0x0F
            if not alt1 and not alt2:
                write_reg(dreg, to_i8(R[sreg]) * to_i8(R[rn]))
            elif alt1 and not alt2:
                write_reg(dreg, (R[sreg] & 0xFF) * (R[rn] & 0xFF))
            elif not alt1 and alt2:
                write_reg(dreg, to_i8(R[sreg]) * rn)
            else:
                write_reg(dreg, (R[sreg] & 0xFF) * rn)
            reset_prefix()
        elif op == 0x96:
            # ASR (alt1=DIV2 not used)
            assert not alt1 and not alt2
            write_reg(dreg, R[sreg] >> 1)
            reset_prefix()
        elif op == 0x9E:
            # LOB
            assert not alt1 and not alt2
            write_reg(dreg, R[sreg] & 0xFF)
            reset_prefix()
        elif op == 0xC0:
            # HIB: unsigned high byte (R >> 8) & 0xFF
            assert not alt1 and not alt2
            write_reg(dreg, (R[sreg] & 0xFFFF) >> 8)
            reset_prefix()
        elif 0xC1 <= op <= 0xCF:
            # OR Rn (no alt), XOR Rn (alt1), OR #n (alt2), XOR #n (alt3)
            rn = op & 0x0F
            if not alt1 and not alt2:
                write_reg(dreg, R[sreg] | R[rn])
            elif alt1 and not alt2:
                write_reg(dreg, R[sreg] ^ R[rn])
            elif not alt1 and alt2:
                write_reg(dreg, R[sreg] | rn)
            else:
                write_reg(dreg, R[sreg] ^ rn)
            reset_prefix()
        elif op == 0xEF:
            # GETB (no alt), GETBH (alt1), GETBL (alt2), GETBS (alt3)
            if not alt1 and not alt2:
                write_reg(dreg, rom_buf & 0xFF)
            elif alt1 and alt2:
                write_reg(dreg, to_i8(rom_buf))
            else:
                raise ValueError(f"Unsupported GETB variant alt1={alt1} alt2={alt2}")
            reset_prefix()
        elif 0xF0 <= op <= 0xFF:
            # IWT Rn, #imm16 (no alt)
            assert not alt1 and not alt2
            rn = op & 0x0F
            lo = code_bytes[pc]
            hi = code_bytes[pc + 1]
            pc += 2
            write_reg(rn, lo | (hi << 8))
            reset_prefix()
        else:
            raise ValueError(f"Unexpected GSU-2 opcode byte {op:#04x} at pc={pc-1}")

    assert not alt1 and not alt2 and not b_flag and sreg == 0 and dreg == 0
    return color_map[R[0] & 0xFF]


def render_frame_scalar_bytes(
    prog: Sequence[int],
    t: int,
    rad_lut: Sequence[int],
    ang_lut: Sequence[int],
    rinv_lut: Sequence[int],
    sin_lut: Sequence[int],
    cos_lut: Sequence[int],
    color_map: Sequence[int],
) -> bytes:
    """Bit-exact scalar render executing the ACTUAL emitted raw GSU-2 machine-code bytes."""
    code_bytes = emit_gsu2_bytes(prog)
    rom_b41 = _build_bank41_rom_slice(sin_lut, cos_lut, color_map, rad_lut, ang_lut, rinv_lut)
    out = bytearray(VM_PIXELS)
    px = 0
    for y in range(VM_H):
        for x in range(VM_W):
            out[px] = exec_gsu2_bytes_pixel(code_bytes, x, y, t, px, rom_b41, color_map)
            px += 1
    return bytes(out)


# =============================================================================
# Fast Vectorized JIT Simulator (Bit-Exact with Raw GSU-2 Silicon Byte Decoder!)
# =============================================================================

class FastJIT:
    """Numpy-vectorized 80x64 raw GSU-2 JIT simulator (100% bit-exact with exec_gsu2_bytes_pixel)."""

    def __init__(
        self,
        rad_lut: Sequence[int],
        ang_lut: Sequence[int],
        rinv_lut: Sequence[int],
        sin_lut: Sequence[int],
        cos_lut: Sequence[int],
        color_map: Sequence[int],
    ):
        xs = np.tile(np.arange(VM_W, dtype=np.int16), VM_H)
        ys = np.repeat(np.arange(VM_H, dtype=np.int16), VM_W)
        self.X = xs
        self.Y = ys
        self.CX = (xs - np.int16(40)).astype(np.int16)
        self.CY = (ys - np.int16(32)).astype(np.int16)
        self.RAD = np.asarray(rad_lut, dtype=np.int16)
        self.ANG = np.asarray(ang_lut, dtype=np.int16)
        self.RINV = np.asarray(rinv_lut, dtype=np.int16)
        self.SIN = np.asarray(sin_lut, dtype=np.int16)
        self.COS = np.asarray(cos_lut, dtype=np.int16)
        self.CMAP = np.asarray(color_map, dtype=np.uint8)
        self.ZERO = np.zeros(VM_PIXELS, dtype=np.int16)

    def render(self, prog: Sequence[int], t: int) -> np.ndarray:
        """Return uint8[5120] Mode 3 palette indices (4..255), bit-exact with GSU-2 hardware."""
        r0 = self.ZERO.copy()
        r7 = self.ZERO.copy()
        r8 = self.ZERO.copy()
        t16 = np.int16(to_i16(t))

        with np.errstate(over="ignore"):
            for op in prog:
                if op == 0:
                    r0 = self.X.copy()
                elif op == 1:
                    r0 = self.Y.copy()
                elif op == 2:
                    r0 = np.full(VM_PIXELS, t16, dtype=np.int16)
                elif op == 3:
                    r0 = self.CX.copy()
                elif op == 4:
                    r0 = self.CY.copy()
                elif op == 5:
                    r0 = self.RAD.copy()
                elif op == 6:
                    r0 = self.ANG.copy()
                elif op == 7:
                    r0 = self.RINV.copy()
                elif op == 8:
                    r7 = r0.copy()
                elif op == 9:
                    r8 = r0.copy()
                elif op == 10:
                    r0 = r7.copy()
                elif op == 11:
                    r0 = r8.copy()
                elif op == 12:
                    r0 = (r0 + self.X).astype(np.int16)
                elif op == 13:
                    r0 = (r0 + self.Y).astype(np.int16)
                elif op == 14:
                    r0 = (r0 + t16).astype(np.int16)
                elif op == 15:
                    r0 = (r0 + self.CX).astype(np.int16)
                elif op == 16:
                    r0 = (r0 + self.CY).astype(np.int16)
                elif op == 17:
                    r0 = (r0 + r7).astype(np.int16)
                elif op == 18:
                    r0 = (r0 + r8).astype(np.int16)
                elif op == 19:
                    r0 = (r0 - self.X).astype(np.int16)
                elif op == 20:
                    r0 = (r0 - self.Y).astype(np.int16)
                elif op == 21:
                    r0 = (r0 - t16).astype(np.int16)
                elif op == 22:
                    r0 = (r0 - r7).astype(np.int16)
                elif op == 23:
                    r0 = (r0 - r8).astype(np.int16)
                elif op == 24:
                    r0 = (r0 ^ r7).astype(np.int16)
                elif op == 25:
                    r0 = (r0 ^ r8).astype(np.int16)
                elif op == 26:
                    r0 = (r0 ^ self.X).astype(np.int16)
                elif op == 27:
                    r0 = (r0 ^ self.Y).astype(np.int16)
                elif op == 28:
                    r0 = (r0 & r7).astype(np.int16)
                elif op == 29:
                    r0 = (r0 + r0).astype(np.int16)
                elif op == 30:
                    r0 = (r0 >> np.int16(1)).astype(np.int16)
                elif op == 31:
                    # HIB: unsigned high byte (0..255)
                    r0 = (r0.view(np.uint16) >> np.uint16(8)).astype(np.int16)
                elif op == 32:
                    # MULT #3: signed int8(R0) * 3
                    r0 = (r0.astype(np.int8).astype(np.int16) * np.int16(3)).astype(np.int16)
                elif op == 33:
                    # MULT R7: signed int8(R0) * signed int8(R7)
                    r0 = (r0.astype(np.int8).astype(np.int16) * r7.astype(np.int8).astype(np.int16)).astype(np.int16)
                elif op == 34:
                    # MULT R8: signed int8(R0) * signed int8(R8)
                    r0 = (r0.astype(np.int8).astype(np.int16) * r8.astype(np.int8).astype(np.int16)).astype(np.int16)
                elif op == 35:
                    r0 = self.SIN[r0 & np.int16(0xFF)]
                elif op == 36:
                    r0 = self.COS[r0 & np.int16(0xFF)]
                elif op == 37:
                    r0 = ((r0 + r7).astype(np.int16) >> np.int16(1)).astype(np.int16)
                elif op == 38:
                    r0 = ((r0 + r8).astype(np.int16) >> np.int16(1)).astype(np.int16)
                elif op == 39:
                    break

        return self.CMAP[r0 & np.int16(0xFF)]


def fb_sha256(fb: bytes | np.ndarray) -> str:
    raw = fb.tobytes() if isinstance(fb, np.ndarray) else bytes(fb)
    assert len(raw) == VM_PIXELS
    return hashlib.sha256(raw).hexdigest()


def fb_to_rgb_image(fb: bytes | np.ndarray, palette_bgr555: Sequence[int], scale: int = 2) -> Image.Image:
    arr = np.frombuffer(fb, dtype=np.uint8) if not isinstance(fb, np.ndarray) else fb.astype(np.uint8)
    lut = np.array([bgr555_to_rgb888(c) for c in palette_bgr555], dtype=np.uint8)
    rgb = lut[arr].reshape(VM_H, VM_W, 3)
    img = Image.fromarray(rgb, mode="RGB")
    if scale > 1:
        img = img.resize((VM_W * scale, VM_H * scale), Image.Resampling.NEAREST)
    return img


# =============================================================================
# Program Structural Validity & Quality Check
# =============================================================================

def check_jit_validity(prog: Sequence[int]) -> Tuple[bool, int]:
    """Verify prog is 100% valid raw GSU-2 JIT machine code (10..28 tokens, ends in HALT, <=162 B)."""
    if not (MIN_LEN <= len(prog) <= MAX_LEN):
        return False, 0
    if prog[-1] != HALT_TOK:
        return False, 0
    for tok in prog[:-1]:
        if not (0 <= tok < HALT_TOK):
            return False, 0
    raw = emit_gsu2_bytes(prog)
    if len(raw) == 0 or len(raw) > 162:
        return False, len(raw)
    return True, len(raw)


def verify_jit_parity(progs: Sequence[Sequence[int]], ts: Sequence[int] = (0, 16, -7)) -> None:
    """Assert 100% bit-exact parity between raw GSU-2 byte decoder and FastJIT."""
    sin_lut = build_sin_lut()
    cos_lut = build_cos_lut(sin_lut)
    cmap = build_color_map()
    rad, ang, rinv = build_spatial_luts()
    fast = FastJIT(rad, ang, rinv, sin_lut, cos_lut, cmap)
    for idx, prog in enumerate(progs):
        for t in ts:
            fb_s = render_frame_scalar_bytes(prog, t, rad, ang, rinv, sin_lut, cos_lut, cmap)
            fb_f = fast.render(prog, t).tobytes()
            if fb_s != fb_f:
                for p in range(VM_PIXELS):
                    if fb_s[p] != fb_f[p]:
                        raise AssertionError(
                            f"Parity mismatch prog#{idx} t={t} px={p} ({p%80},{p//80}): "
                            f"scalar_bytes={fb_s[p]} fast={fb_f[p]} prog={disassemble_tokens(prog)}"
                        )


# =============================================================================
# Handcrafted Unit-Test Raw GSU-2 JIT Shaders (Covers ALL 40 Opcodes!)
# =============================================================================

def build_unit_test_progs() -> List[Dict]:
    O = OP_BY_NAME
    tests = [
        (
            "unit_plasma_trig",
            0,
            [
                O["LD_X"], O["SHL1"], O["ADD_T"], O["SIN"], O["ST_A"],
                O["LD_Y"], O["SHL1"], O["SUB_T"], O["COS"], O["ST_B"],
                O["LD_RAD"], O["ADD_T"], O["SIN"], O["ADD_A"], O["ADD_B"], O["ASR"], O["HALT"],
            ],
        ),
        (
            "unit_vortex_mul3",
            1,
            [
                O["LD_ANG"], O["MUL_3"], O["ADD_T"], O["ST_A"],
                O["LD_RAD"], O["SHL1"], O["SUB_T"], O["ADD_A"], O["SIN"], O["ST_B"],
                O["LD_RAD"], O["ADD_A"], O["COS"], O["MIX_B"], O["HALT"],
            ],
        ),
        (
            "unit_tunnel_xor",
            2,
            [
                O["LD_RINV"], O["SHL1"], O["ADD_T"], O["ST_A"],
                O["LD_ANG"], O["SHL1"], O["SUB_T"], O["ST_B"],
                O["LD_A"], O["XOR_B"], O["ST_A"],
                O["LD_RINV"], O["ASR"], O["ADD_A"], O["HALT"],
            ],
        ),
        (
            "unit_moire_mul_hib",
            3,
            [
                O["LD_CX"], O["ST_A"], O["MUL_A"], O["HIB"], O["ADD_T"], O["SIN"], O["ST_B"],
                O["LD_CY"], O["ST_A"], O["MUL_A"], O["HIB"], O["SUB_T"], O["COS"], O["ST_A"],
                O["LD_B"], O["MUL_A"], O["HIB"], O["SHL1"], O["SIN"], O["HALT"],
            ],
        ),
        (
            "unit_all_sub_xor_and",
            4,
            [
                O["LD_T"], O["ADD_CX"], O["ADD_CY"], O["ST_A"],
                O["LD_X"], O["SUB_Y"], O["SUB_A"], O["ST_B"],
                O["LD_Y"], O["SUB_X"], O["SUB_B"], O["XOR_X"], O["XOR_Y"], O["ST_A"],
                O["LD_CX"], O["MUL_B"], O["HIB"], O["AND_A"], O["XOR_A"], O["MIX_A"], O["HALT"],
            ],
        ),
        (
            "unit_nebula_add_xy",
            5,
            [
                O["LD_X"], O["ADD_Y"], O["ADD_T"], O["SIN"], O["ST_A"],
                O["LD_CX"], O["SUB_T"], O["COS"], O["ST_B"],
                O["LD_A"], O["MUL_B"], O["HIB"], O["ADD_X"], O["ADD_Y"], O["SIN"],
                O["MIX_A"], O["MIX_B"], O["HALT"],
            ],
        ),
    ]
    # Verify every single one of the 40 opcodes (0..39) is exercised across unit tests!
    covered = set()
    for _, _, p in tests:
        covered.update(p)
    missing = sorted(set(range(M_OUT)) - covered)
    assert not missing, f"Unit tests missing opcodes: {[OP_NAMES[m] for m in missing]}"

    out = []
    for name, vibe, prog in tests:
        raw = emit_gsu2_bytes(prog)
        out.append({
            "name": name,
            "vibe_id": vibe,
            "vibe": VIBE_NAMES[vibe],
            "prog": prog,
            "mnemonics": disassemble_tokens(prog),
            "gsu2_hex": raw.hex(),
            "gsu2_len": len(raw),
            "gsu2_asm": disassemble_gsu2(prog),
        })
    return out


# =============================================================================
# Synthetic Fixture & Golden Manifest Export
# =============================================================================

def make_synthetic_model(seed: int = 1337) -> SJITModel:
    """Deterministic synthetic SJIT v1 model for early @jit-rom bsnes verification."""
    rng = np.random.default_rng(seed)
    sin_lut = build_sin_lut()
    cos_lut = build_cos_lut(sin_lut)

    def _rand_block(m: int, k: int, mult_q15: int) -> TernaryBlock:
        w = rng.choice([-1, 0, 1], size=(m, k), p=[0.25, 0.50, 0.25]).tolist()
        bias = rng.integers(-16, 17, size=m).tolist()
        return TernaryBlock(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15)

    emb = rng.integers(-64, 65, size=(VOCAB_SIZE, D_MODEL)).tolist()
    layers = [
        LayerBlocks(
            w_z=_rand_block(D_MODEL, D_MODEL, 4096),
            w_h=_rand_block(D_MODEL, D_MODEL, 4096),
            w_o=_rand_block(D_MODEL, D_MODEL, 8192),
            w_up=_rand_block(D_FF, D_MODEL, 8192),
            w_dn=_rand_block(D_MODEL, D_FF, 8192),
        )
        for _ in range(N_LAYERS)
    ]
    lm_head = _rand_block(M_OUT, D_MODEL, 6144)

    return SJITModel(
        sin_lut=sin_lut,
        cos_lut=cos_lut,
        color_map=build_color_map(),
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(temp=0.85),
        rad_lut=build_spatial_luts()[0],
        ang_lut=build_spatial_luts()[1],
        rinv_lut=build_spatial_luts()[2],
        emit_tbl=build_emit_table_bytes(),
        palettes=build_palettes(),
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def export_golden(
    model: SJITModel,
    out_json: Path,
    vibe_seeds: Sequence[Tuple[int, int]],
    include_unit_tests: bool = True,
) -> Dict:
    """Export bit-exact golden manifest (Engine A traces + raw GSU-2 hex + t=0/t=16 fb_sha256)."""
    fast = FastJIT(
        model.rad_lut, model.ang_lut, model.rinv_lut,
        model.sin_lut, model.cos_lut, model.color_map,
    )
    entries = []
    for vibe_id, seed_u16 in vibe_seeds:
        prog, trace = generate_jit_program(model, vibe_id, seed_u16, trace=True)
        raw_bytes = emit_gsu2_bytes(prog, model.emit_tbl)
        # Verify raw GSU-2 byte decoder matches FastJIT on t=0 and t=16!
        fb0_s = render_frame_scalar_bytes(
            prog, 0, model.rad_lut, model.ang_lut, model.rinv_lut,
            model.sin_lut, model.cos_lut, model.color_map,
        )
        fb0_f = fast.render(prog, 0).tobytes()
        assert fb0_s == fb0_f
        fb16_s = render_frame_scalar_bytes(
            prog, 16, model.rad_lut, model.ang_lut, model.rinv_lut,
            model.sin_lut, model.cos_lut, model.color_map,
        )
        fb16_f = fast.render(prog, 16).tobytes()
        assert fb16_s == fb16_f
        valid, gsu_len = check_jit_validity(prog)
        entries.append({
            "vibe_id": vibe_id,
            "vibe": VIBE_NAMES[vibe_id],
            "seed": seed_u16,
            "prog": prog,
            "prog_len": len(prog),
            "mnemonics": disassemble_tokens(prog),
            "gsu2_hex": raw_bytes.hex(),
            "gsu2_len": gsu_len,
            "gsu2_asm": disassemble_gsu2(prog),
            "valid": valid,
            "rng_final": trace[-1]["rng_after"],
            "state_crc16": trace[-1]["state_crc16"],
            "fb_t0_sha256": fb_sha256(fb0_s),
            "fb_t16_sha256": fb_sha256(fb16_s),
            "steps": trace,
        })

    unit_tests = []
    if include_unit_tests:
        for ut in build_unit_test_progs():
            prog = ut["prog"]
            fb0_s = render_frame_scalar_bytes(
                prog, 0, model.rad_lut, model.ang_lut, model.rinv_lut,
                model.sin_lut, model.cos_lut, model.color_map,
            )
            fb16_s = render_frame_scalar_bytes(
                prog, 16, model.rad_lut, model.ang_lut, model.rinv_lut,
                model.sin_lut, model.cos_lut, model.color_map,
            )
            assert fb0_s == fast.render(prog, 0).tobytes()
            assert fb16_s == fast.render(prog, 16).tobytes()
            unit_tests.append({
                **ut,
                "fb_t0_sha256": fb_sha256(fb0_s),
                "fb_t16_sha256": fb_sha256(fb16_s),
            })

    manifest = {
        "format": "SJIT",
        "version": VERSION,
        "total_bytes": TOTAL_BYTES,
        "crc16": model.crc16,
        "m_out": M_OUT,
        "vocab_size": VOCAB_SIZE,
        "min_len": MIN_LEN,
        "max_len": MAX_LEN,
        "vm_width": VM_W,
        "vm_height": VM_H,
        "op_table": [
            {"id": i, "mnemonic": m, "asm": a, "hex": b.hex(), "len": len(b)}
            for i, (m, a, b) in enumerate(JIT_OPS)
        ],
        "golden": entries,
        "unit_tests": unit_tests,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(manifest, indent=2))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="SJIT v1 reference simulator & synthetic fixture generator")
    parser.add_argument("--make-synthetic", action="store_true", help="Emit out/synthetic_jit.bin & golden")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    args = parser.parse_args()

    unit_progs = [u["prog"] for u in build_unit_test_progs()]
    verify_jit_parity(unit_progs, ts=(0, 16, -7, 255))
    print(f"[ref_jit] Verified 100% raw GSU-2 byte decoder <-> FastJIT parity across all {M_OUT} opcodes!")

    if args.make_synthetic:
        model = make_synthetic_model(seed=1337)
        bin_path = args.out_dir / "synthetic_jit.bin"
        raw = model.save(bin_path)
        reloaded = SJITModel.load(bin_path)
        assert reloaded.to_bytes() == raw
        golden_path = args.out_dir / "synthetic_golden.json"
        manifest = export_golden(
            reloaded,
            golden_path,
            vibe_seeds=[(v, 0) for v in range(N_VIBES)],
            include_unit_tests=True,
        )
        print(
            f"[ref_jit] Wrote {bin_path} ({len(raw):,} B, CRC16={reloaded.crc16:#06x}) "
            f"and {golden_path} ({len(manifest['golden'])} LLM + {len(manifest['unit_tests'])} unit tests)."
        )


if __name__ == "__main__":
    main()
