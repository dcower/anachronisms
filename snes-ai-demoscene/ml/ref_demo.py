"""Bit-exact pure-integer reference implementation of DSFX v1 (Engine A LLM + Engine B Stack-VM).

Follows snes-ai-demoscene/ml/SPEC.md bit-for-bit:
  - Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN Code-Gen LLM (L=3, D=96, D_ff=96, V=38, M_out=32)
  - Engine B: 32-opcode Demoscene Stack-VM (80x64, 8-deep int16 stack, 100% terminating)
  - Binary format: single-bank 60,448-byte DSFX v1 file (fits in ONE 64 KB GSU-2 ROM bank!)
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
# Constants & Opcode Tables
# =============================================================================

MAGIC = b"DSFX"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
VOCAB_SIZE = 38
M_OUT = 32
N_VIBES = 6
TOP_K = 8
MIN_LEN = 8
MAX_LEN = 24
VM_W = 80
VM_H = 64
VM_PIXELS = VM_W * VM_H  # 5,120

# Fixed offsets in DSFX v1 (all 256B LUTs page-aligned, total 60,448 B < 64 KB)
OFF_HEADER = 0x0000
OFF_LUTS = 0x0100
OFF_SIN_LUT = 0x0100
OFF_COLOR_MAP = 0x0200
OFF_SIGMOID_LUT = 0x0300
OFF_TANH_LUT = 0x0400
OFF_EXP_LUT = 0x0500
OFF_RAD_LUT = 0x0600
OFF_ANG_LUT = 0x1A00
OFF_RINV_LUT = 0x2E00
OFF_PALETTES = 0x4200
OFF_EMB = 0x4E00
OFF_LAYERS = 0x5C40
OFF_LM_HEAD = 0xE8FE
TOTAL_BYTES = 0xEC20  # 60,448 B

OP_NAMES: Tuple[str, ...] = (
    # 0..7 Inputs
    "X", "Y", "T", "CX", "CY", "RAD", "ANG", "RINV",
    # 8..13 Constants
    "K1", "K2", "K3", "K4", "K8", "K16",
    # 14..20 Unary
    "SIN", "COS", "ABS", "NEG", "SHR1", "SHR2", "SHL1",
    # 21..27 Binary
    "ADD", "SUB", "MUL", "XOR", "AND", "OR", "MIX",
    # 28..29 Stack
    "DUP", "SWAP",
    # 30..31 Control
    "HALT", "NOP",
    # 32..37 Vibe prompt tokens (LLM input only)
    "<PLASMA>", "<TUNNEL>", "<SPIRAL>", "<WAVES>", "<RIPPLE>", "<CHECKER>",
)

OP_BY_NAME: Dict[str, int] = {name: i for i, name in enumerate(OP_NAMES)}

VIBE_NAMES: Tuple[str, ...] = ("PLASMA", "TUNNEL", "SPIRAL", "WAVES", "RIPPLE", "CHECKER")

# Stack delta and min required stack depth per opcode 0..31
# (min_depth_before, delta)
OP_STACK_EFFECT: Dict[int, Tuple[int, int]] = {
    **{i: (0, +1) for i in range(0, 14)},   # inputs + constants push 1
    **{i: (1, 0) for i in range(14, 21)},   # unary pops 1 pushes 1
    **{i: (2, -1) for i in range(21, 28)},  # binary pops 2 pushes 1
    28: (1, +1),                            # DUP
    29: (2, 0),                             # SWAP
    30: (1, 0),                             # HALT (needs >=1 value)
    31: (0, 0),                             # NOP
}

# HUD CGRAM indices 0..3 (identical across all 6 vibes, SNES BGR555)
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
# Standard LUTs & 6 Curated Demoscene Palettes
# =============================================================================

def build_sin_lut() -> List[int]:
    return [int(round(127.0 * math.sin(2.0 * math.pi * i / 256.0))) for i in range(256)]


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


def _cyclic_stops_palette(stops: Sequence[Tuple[int, int, int]]) -> List[int]:
    """Interpolate a smooth periodic 252-color SNES BGR555 palette (indices 4..255)."""
    pal = list(HUD_PALETTE_BGR555)
    n = len(stops)
    for k in range(252):
        t = (k / 252.0) * n
        i0 = int(t) % n
        i1 = (i0 + 1) % n
        f = t - math.floor(t)
        # Cosine ease for silky gradients without sharp Mach bands
        w = 0.5 - 0.5 * math.cos(math.pi * f)
        r = int(round(stops[i0][0] * (1.0 - w) + stops[i1][0] * w))
        g = int(round(stops[i0][1] * (1.0 - w) + stops[i1][1] * w))
        b = int(round(stops[i0][2] * (1.0 - w) + stops[i1][2] * w))
        pal.append(rgb888_to_bgr555(r, g, b))
    assert len(pal) == 256
    return pal


def build_palettes() -> List[List[int]]:
    """6 iconic cyclic 252-color SNES Mode 3 demoscene palettes (indices 4..255)."""
    return [
        # 0: PLASMA — Amiga / Future Crew Neon Rainbow Fire
        _cyclic_stops_palette([
            (16, 8, 56), (110, 16, 168), (248, 32, 136), (255, 132, 24),
            (255, 244, 96), (48, 236, 216), (24, 96, 232),
        ]),
        # 1: TUNNEL — Cyberpunk Acid Void (high-contrast 3D depth)
        _cyclic_stops_palette([
            (8, 6, 20), (48, 12, 112), (24, 152, 248), (216, 252, 255),
            (248, 40, 192), (72, 12, 96),
        ]),
        # 2: SPIRAL — Psychedelic Ultraviolet / Acid Sunset
        _cyclic_stops_palette([
            (28, 8, 64), (224, 24, 144), (255, 168, 32), (188, 255, 56),
            (24, 216, 192), (88, 36, 216),
        ]),
        # 3: WAVES — Bioluminescent Ocean & Aurora
        _cyclic_stops_palette([
            (6, 14, 48), (16, 56, 168), (24, 176, 240), (72, 252, 192),
            (224, 255, 248), (24, 136, 192), (12, 40, 112),
        ]),
        # 4: RIPPLE — Liquid Mercury & Neon Plasma
        _cyclic_stops_palette([
            (10, 14, 32), (32, 64, 168), (48, 216, 248), (248, 252, 255),
            (168, 112, 248), (40, 24, 96),
        ]),
        # 5: CHECKER — Synthwave Vapor Grid
        _cyclic_stops_palette([
            (24, 8, 48), (236, 24, 160), (255, 96, 64), (255, 232, 72),
            (32, 240, 248), (96, 24, 192),
        ]),
    ]


# =============================================================================
# Ternary Packing / Unpacking (4 trits/byte LSB-first: 00=0, 01=+1, 10=-1, 11=0)
# =============================================================================

TRIT_DECODE = (0, 1, -1, 0)


def pack_ternary(w_mat: np.ndarray) -> bytes:
    """Pack int8 array (M, K) with values in {-1, 0, +1} into M*(K//4) bytes."""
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
# DSFX v1 Model Container (Pack / Unpack)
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
class DSFXModel:
    sin_lut: List[int]              # 256 int8
    color_map: List[int]            # 256 uint8
    sigmoid_lut: List[int]          # 256 uint8
    tanh_lut: List[int]             # 256 int8
    exp_lut: List[int]              # 256 uint8
    rad_lut: List[int]              # 5120 uint8
    ang_lut: List[int]              # 5120 uint8
    rinv_lut: List[int]             # 5120 uint8
    palettes: List[List[int]]       # 6 x 256 uint16 BGR555
    emb: List[List[int]]            # 38 x 96 int8
    layers: List[LayerBlocks]       # 3 layers
    lm_head: TernaryBlock           # 32 x 96
    crc16: int = 0

    def to_bytes(self) -> bytes:
        body = bytearray()
        # 0x0040..0x00FF padding (192 B)
        body.extend(b"\x00" * (OFF_LUTS - 64))
        assert 64 + len(body) == OFF_SIN_LUT
        body.extend(struct.pack("<256b", *self.sin_lut))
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
                OFF_PALETTES,
                OFF_EMB,
                OFF_LAYERS,
                OFF_LM_HEAD,
                TOTAL_BYTES,
                crc_val,
                0,
                b"\x00" * 32,
            )

        raw_zero = _make_hdr(0) + bytes(body)
        assert len(raw_zero) == TOTAL_BYTES
        crc = crc16_ccitt(raw_zero)
        self.crc16 = crc
        return _make_hdr(crc) + bytes(body)

    @classmethod
    def from_bytes(cls, data: bytes) -> "DSFXModel":
        assert len(data) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(data)}"
        fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHH32s", data, 0)
        magic, ver, nl, dm, dff, vs, mout, nv, tk, minl, maxl, w, h = fields[:13]
        off_luts, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored, flags = fields[13:21]
        assert magic == MAGIC and ver == VERSION
        assert (nl, dm, dff, vs, mout, nv, tk, minl, maxl, w, h) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_VIBES, TOP_K, MIN_LEN, MAX_LEN, VM_W, VM_H
        )
        assert (off_luts, off_pal, off_emb, off_layers, off_lm, total_b) == (
            OFF_LUTS, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
        )
        # Verify CRC16
        chk = bytearray(data)
        chk[0x1C] = 0
        chk[0x1D] = 0
        crc_calc = crc16_ccitt(bytes(chk))
        assert crc_calc == crc_stored, f"CRC mismatch: calc={crc_calc:#06x} stored={crc_stored:#06x}"

        sin_lut = list(struct.unpack_from("<256b", data, OFF_SIN_LUT))
        color_map = list(data[OFF_COLOR_MAP : OFF_COLOR_MAP + 256])
        sigmoid_lut = list(data[OFF_SIGMOID_LUT : OFF_SIGMOID_LUT + 256])
        tanh_lut = list(struct.unpack_from("<256b", data, OFF_TANH_LUT))
        exp_lut = list(data[OFF_EXP_LUT : OFF_EXP_LUT + 256])
        rad_lut = list(data[OFF_RAD_LUT : OFF_RAD_LUT + VM_PIXELS])
        ang_lut = list(data[OFF_ANG_LUT : OFF_ANG_LUT + VM_PIXELS])
        rinv_lut = list(data[OFF_RINV_LUT : OFF_RINV_LUT + VM_PIXELS])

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
            color_map=color_map,
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            rad_lut=rad_lut,
            ang_lut=ang_lut,
            rinv_lut=rinv_lut,
            palettes=palettes,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
            crc16=crc_stored,
        )

    @classmethod
    def load(cls, path: Path | str) -> "DSFXModel":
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


def step_llm_token(model: DSFXModel, tok: int, h: List[List[int]]) -> List[int]:
    """Run one bit-exact token step, mutating h[3][96] in place; return logits[32] (int8)."""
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

    # LM Head (32 x 96 ternary)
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
    masked[31] = -128  # never sample NOP
    if step < MIN_LEN:
        masked[30] = -128  # suppress HALT before min_len

    top_idx = [-1] * TOP_K
    top_val = [-129] * TOP_K
    for v in range(M_OUT):
        lv = masked[v]
        for p in range(TOP_K):
            if lv > top_val[p]:
                # Shift right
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


def generate_shader(
    model: DSFXModel,
    vibe_id: int,
    seed_u16: int,
    trace: bool = False,
) -> Tuple[List[int], Optional[List[Dict]]]:
    """Generate a complete 8..24-byte shader program bit-exact per SPEC.md."""
    assert 0 <= vibe_id < N_VIBES
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = init_lfsr(vibe_id, seed_u16)
    tok = 32 + vibe_id
    prog: List[int] = []
    steps_trace: List[Dict] = []

    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(30)  # Forced HALT
            if trace:
                steps_trace.append({
                    "step": step,
                    "in_tok": tok,
                    "out_tok": 30,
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
        if next_tok == 30:
            break
        tok = next_tok

    return prog, (steps_trace if trace else None)


# =============================================================================
# Engine B: Bit-Exact Stack-VM (Scalar Reference + Verified Vectorized Numpy)
# =============================================================================

def exec_vm_pixel_scalar(
    prog: Sequence[int],
    x: int,
    y: int,
    t: int,
    rad_val: int,
    ang_val: int,
    rinv_val: int,
    sin_lut: Sequence[int],
    color_map: Sequence[int],
) -> int:
    """Bit-exact scalar Stack-VM execution for a single pixel."""
    S = [0] * 8
    sp = 0
    t16 = to_i16(t)

    def push(v: int) -> None:
        nonlocal sp
        v16 = to_i16(v)
        if sp < 8:
            S[sp] = v16
            sp += 1
        else:
            S[7] = v16

    def pop() -> int:
        nonlocal sp
        if sp > 0:
            sp -= 1
            return S[sp]
        return 0

    for op in prog:
        if op == 0:
            push(x)
        elif op == 1:
            push(y)
        elif op == 2:
            push(t16)
        elif op == 3:
            push(x - 40)
        elif op == 4:
            push(y - 32)
        elif op == 5:
            push(rad_val)
        elif op == 6:
            push(ang_val)
        elif op == 7:
            push(rinv_val)
        elif op == 8:
            push(1)
        elif op == 9:
            push(2)
        elif op == 10:
            push(3)
        elif op == 11:
            push(4)
        elif op == 12:
            push(8)
        elif op == 13:
            push(16)
        elif op == 14:
            a = pop()
            push(sin_lut[a & 0xFF])
        elif op == 15:
            a = pop()
            push(sin_lut[(a + 64) & 0xFF])
        elif op == 16:
            a = pop()
            push(to_i16(-a) if a < 0 else a)
        elif op == 17:
            a = pop()
            push(-a)
        elif op == 18:
            a = pop()
            push(a >> 1)
        elif op == 19:
            a = pop()
            push(a >> 2)
        elif op == 20:
            a = pop()
            push(a << 1)
        elif op == 21:
            b = pop(); a = pop()
            push(a + b)
        elif op == 22:
            b = pop(); a = pop()
            push(a - b)
        elif op == 23:
            b = pop(); a = pop()
            push(a * b)
        elif op == 24:
            b = pop(); a = pop()
            push(a ^ b)
        elif op == 25:
            b = pop(); a = pop()
            push(a & b)
        elif op == 26:
            b = pop(); a = pop()
            push(a | b)
        elif op == 27:
            b = pop(); a = pop()
            push(to_i16(a + b) >> 1)
        elif op == 28:
            push(S[sp - 1] if sp > 0 else 0)
        elif op == 29:
            if sp >= 2:
                S[sp - 1], S[sp - 2] = S[sp - 2], S[sp - 1]
        elif op == 30:
            break
        elif op == 31:
            pass

    tos = S[sp - 1] if sp > 0 else 0
    return color_map[tos & 0xFF]


def render_frame_scalar(
    prog: Sequence[int],
    t: int,
    rad_lut: Sequence[int],
    ang_lut: Sequence[int],
    rinv_lut: Sequence[int],
    sin_lut: Sequence[int],
    color_map: Sequence[int],
) -> bytes:
    """Bit-exact scalar render of an 80x64 Mode 3 index buffer."""
    out = bytearray(VM_PIXELS)
    px = 0
    for y in range(VM_H):
        for x in range(VM_W):
            out[px] = exec_vm_pixel_scalar(
                prog, x, y, t,
                rad_lut[px], ang_lut[px], rinv_lut[px],
                sin_lut, color_map,
            )
            px += 1
    return bytes(out)


class FastVM:
    """Vectorized NumPy Stack-VM, 100% bit-identical to render_frame_scalar."""

    def __init__(
        self,
        rad_lut: Optional[Sequence[int]] = None,
        ang_lut: Optional[Sequence[int]] = None,
        rinv_lut: Optional[Sequence[int]] = None,
        sin_lut: Optional[Sequence[int]] = None,
        color_map: Optional[Sequence[int]] = None,
    ):
        if rad_lut is None or ang_lut is None or rinv_lut is None:
            rad_lut, ang_lut, rinv_lut = build_spatial_luts()
        if sin_lut is None:
            sin_lut = build_sin_lut()
        if color_map is None:
            color_map = build_color_map()

        xs, ys = np.meshgrid(np.arange(VM_W, dtype=np.int16), np.arange(VM_H, dtype=np.int16))
        self.X = xs.reshape(-1)
        self.Y = ys.reshape(-1)
        self.CX = (self.X - np.int16(40)).astype(np.int16)
        self.CY = (self.Y - np.int16(32)).astype(np.int16)
        self.RAD = np.asarray(rad_lut, dtype=np.int16)
        self.ANG = np.asarray(ang_lut, dtype=np.int16)
        self.RINV = np.asarray(rinv_lut, dtype=np.int16)
        self.SIN = np.asarray(sin_lut, dtype=np.int16)
        self.CMAP = np.asarray(color_map, dtype=np.uint8)
        self.ZERO = np.zeros(VM_PIXELS, dtype=np.int16)
        self.CONSTS = {
            8: np.full(VM_PIXELS, 1, dtype=np.int16),
            9: np.full(VM_PIXELS, 2, dtype=np.int16),
            10: np.full(VM_PIXELS, 3, dtype=np.int16),
            11: np.full(VM_PIXELS, 4, dtype=np.int16),
            12: np.full(VM_PIXELS, 8, dtype=np.int16),
            13: np.full(VM_PIXELS, 16, dtype=np.int16),
        }

    def render(self, prog: Sequence[int], t: int) -> np.ndarray:
        """Render 80x64 uint8 Mode 3 palette index array (shape (64, 80))."""
        S = np.zeros((8, VM_PIXELS), dtype=np.int16)
        sp = 0
        t_vec = np.full(VM_PIXELS, np.int16(to_i16(t)), dtype=np.int16)

        def push(arr: np.ndarray) -> None:
            nonlocal sp
            if sp < 8:
                S[sp] = arr
                sp += 1
            else:
                S[7] = arr

        def pop() -> np.ndarray:
            nonlocal sp
            if sp > 0:
                sp -= 1
                return S[sp].copy()
            return self.ZERO

        for op in prog:
            if op == 0:
                push(self.X)
            elif op == 1:
                push(self.Y)
            elif op == 2:
                push(t_vec)
            elif op == 3:
                push(self.CX)
            elif op == 4:
                push(self.CY)
            elif op == 5:
                push(self.RAD)
            elif op == 6:
                push(self.ANG)
            elif op == 7:
                push(self.RINV)
            elif 8 <= op <= 13:
                push(self.CONSTS[op])
            elif op == 14:
                a = pop()
                push(self.SIN[a & 0xFF])
            elif op == 15:
                a = pop()
                push(self.SIN[(a + np.int16(64)) & 0xFF])
            elif op == 16:
                a = pop()
                # Exact two's-complement wrap: ABS(-32768) == -32768
                neg = np.int16(0) - a
                push(np.where(a < 0, neg, a).astype(np.int16))
            elif op == 17:
                a = pop()
                push((np.int16(0) - a).astype(np.int16))
            elif op == 18:
                a = pop()
                push(np.right_shift(a, np.int16(1)))
            elif op == 19:
                a = pop()
                push(np.right_shift(a, np.int16(2)))
            elif op == 20:
                a = pop()
                push(np.left_shift(a, np.int16(1)))
            elif op == 21:
                b = pop(); a = pop()
                push((a.astype(np.int32) + b.astype(np.int32)).astype(np.int16))
            elif op == 22:
                b = pop(); a = pop()
                push((a.astype(np.int32) - b.astype(np.int32)).astype(np.int16))
            elif op == 23:
                b = pop(); a = pop()
                push((a.astype(np.int32) * b.astype(np.int32)).astype(np.int16))
            elif op == 24:
                b = pop(); a = pop()
                push(np.bitwise_xor(a, b))
            elif op == 25:
                b = pop(); a = pop()
                push(np.bitwise_and(a, b))
            elif op == 26:
                b = pop(); a = pop()
                push(np.bitwise_or(a, b))
            elif op == 27:
                b = pop(); a = pop()
                s16 = (a.astype(np.int32) + b.astype(np.int32)).astype(np.int16)
                push(np.right_shift(s16, np.int16(1)))
            elif op == 28:
                push(S[sp - 1].copy() if sp > 0 else self.ZERO)
            elif op == 29:
                if sp >= 2:
                    tmp = S[sp - 1].copy()
                    S[sp - 1] = S[sp - 2]
                    S[sp - 2] = tmp
            elif op == 30:
                break
            elif op == 31:
                pass

        tos = S[sp - 1] if sp > 0 else self.ZERO
        return self.CMAP[tos & 0xFF].reshape(VM_H, VM_W)


# =============================================================================
# Program Validation, Disassembly, and Rendering Utilities
# =============================================================================

def disassemble(prog: Sequence[int]) -> str:
    return " ".join(OP_NAMES[op] for op in prog)


def assemble(src: str) -> List[int]:
    return [OP_BY_NAME[tok] for tok in src.strip().split()]


def check_stack_validity(prog: Sequence[int]) -> Tuple[bool, int, int]:
    """Check strict stack safety: no underflow, no overflow >8, ends with HALT & sp>=1.

    Returns (is_valid, final_sp, max_sp).
    """
    if not (MIN_LEN <= len(prog) <= MAX_LEN):
        return False, 0, 0
    if prog[-1] != 30:
        return False, 0, 0
    sp = 0
    max_sp = 0
    for i, op in enumerate(prog):
        if op < 0 or op >= M_OUT or op == 31:
            return False, sp, max_sp
        if op == 30:
            if i != len(prog) - 1:
                return False, sp, max_sp
            if sp < 1:
                return False, sp, max_sp
            return True, sp, max_sp
        min_req, delta = OP_STACK_EFFECT[op]
        if sp < min_req:
            return False, sp, max_sp
        sp += delta
        if sp > 8:
            return False, sp, max_sp
        if sp > max_sp:
            max_sp = sp
    return False, sp, max_sp


def fb_to_rgb_image(fb: np.ndarray, palette_bgr555: Sequence[int], scale: int = 2) -> Image.Image:
    """Convert (64, 80) uint8 Mode 3 palette index buffer to crisp RGB PIL Image."""
    lut = np.array([bgr555_to_rgb888(c) for c in palette_bgr555], dtype=np.uint8)
    rgb = lut[fb]
    img = Image.fromarray(rgb, mode="RGB")
    if scale != 1:
        img = img.resize((VM_W * scale, VM_H * scale), Image.Resampling.NEAREST)
    return img


def fb_sha256(fb_bytes: bytes) -> str:
    return hashlib.sha256(fb_bytes).hexdigest()


# =============================================================================
# Synthetic DSFX v1 Binary & Golden Bringup Generator (for @demo-rom!)
# =============================================================================

HANDCRAFTED_VM_TESTS: Dict[str, Tuple[int, str]] = {
    "plasma_classic": (0, "X K4 MUL T ADD SIN Y K3 MUL T SUB SIN ADD RAD K2 MUL T ADD COS ADD HALT"),
    "tunnel_xor":     (1, "RINV K2 MUL T K2 MUL ADD ANG K3 MUL T ADD XOR RINV SHR1 ADD HALT"),
    "spiral_twin":    (2, "ANG K3 MUL RAD ADD T K2 MUL SUB SIN ANG K2 MUL RAD SUB T ADD COS ADD HALT"),
    "waves_warp":     (3, "X K3 MUL Y K2 MUL T ADD SIN SHR1 ADD T ADD SIN Y K4 MUL T SUB COS ADD HALT"),
    "ripple_rings":   (4, "RAD K4 MUL T K2 MUL SUB SIN CX K3 MUL CY K3 MUL ADD T ADD SIN MIX HALT"),
    "checker_munch":  (5, "X T ADD Y T SUB XOR K3 MUL SIN X Y ADD T ADD AND K4 MUL ADD HALT"),
}


def make_synthetic_model(seed: int = 1993) -> DSFXModel:
    """Build a deterministic non-degenerate synthetic DSFX v1 model for ROM bringup."""
    rng = np.random.default_rng(seed)

    def _rand_block(m: int, k: int, mult_q15: int) -> TernaryBlock:
        w = rng.choice([-1, 0, 1], size=(m, k), p=[0.33, 0.34, 0.33]).tolist()
        bias = rng.integers(-24, 25, size=m).tolist()
        return TernaryBlock(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15)

    rad, ang, rinv = build_spatial_luts()
    emb = rng.integers(-64, 65, size=(VOCAB_SIZE, D_MODEL)).tolist()
    layers = []
    for _ in range(N_LAYERS):
        layers.append(LayerBlocks(
            w_z=_rand_block(D_MODEL, D_MODEL, 4096),
            w_h=_rand_block(D_MODEL, D_MODEL, 4096),
            w_o=_rand_block(D_MODEL, D_MODEL, 3072),
            w_up=_rand_block(D_FF, D_MODEL, 3584),
            w_dn=_rand_block(D_MODEL, D_FF, 3072),
        ))
    lm_head = _rand_block(M_OUT, D_MODEL, 3584)

    return DSFXModel(
        sin_lut=build_sin_lut(),
        color_map=build_color_map(),
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(0.85),
        rad_lut=rad,
        ang_lut=ang,
        rinv_lut=rinv,
        palettes=build_palettes(),
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def verify_vm_parity(model: DSFXModel) -> None:
    """Assert 100% bit-exact parity between scalar VM and vectorized FastVM."""
    fvm = FastVM(model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map)
    # Test every opcode including edge cases (ABS(-32768), NEG, SWAP, DUP, MIX, MUL, OR, AND, XOR)
    edge_progs = [
        assemble(src) for _, (_, src) in HANDCRAFTED_VM_TESTS.items()
    ] + [
        # Edge-case stress test hitting every single opcode 0..31!
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 21, 22, 23, 24, 25, 26, 27, 28, 29, 14, 15, 16, 17, 30],
        [10, 11, 12, 13, 18, 19, 20, 23, 27, 16, 17, 14, 15, 31, 21, 30],
        # Test ABS(-32768): 16 * 16 = 256, * 16 = 4096, * 8 = 32768 -> -32768 -> ABS -> -32768
        [13, 13, 23, 13, 23, 12, 23, 16, 2, 21, 30],
    ]
    for prog in edge_progs:
        for t in (0, 16, 255):
            b_scalar = render_frame_scalar(
                prog, t, model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map
            )
            b_fast = fvm.render(prog, t).tobytes()
            assert b_scalar == b_fast, f"Scalar vs FastVM mismatch for {disassemble(prog)} at t={t}!"


def export_golden(
    model: DSFXModel,
    out_json: Path,
    cases: Sequence[Tuple[int, int]],
    include_vm_tests: bool = True,
) -> Dict:
    """Export bit-exact golden manifest for Engine A (LLM) + Engine B (VM)."""
    fvm = FastVM(model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map)
    manifest: Dict = {
        "spec": "DSFX-v1",
        "total_bytes": TOTAL_BYTES,
        "crc16": f"0x{model.crc16:04X}",
        "dims": {
            "n_layers": N_LAYERS,
            "d_model": D_MODEL,
            "d_ff": D_FF,
            "vocab_size": VOCAB_SIZE,
            "m_out": M_OUT,
            "vm_w": VM_W,
            "vm_h": VM_H,
        },
        "llm_cases": [],
    }
    for vibe_id, seed_u16 in cases:
        prog, trace = generate_shader(model, vibe_id, seed_u16, trace=True)
        fb0 = fvm.render(prog, 0).tobytes()
        fb16 = fvm.render(prog, 16).tobytes()
        # Cross-check scalar reference on t=0
        fb0_scalar = render_frame_scalar(
            prog, 0, model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map
        )
        assert fb0 == fb0_scalar
        valid, final_sp, max_sp = check_stack_validity(prog)
        manifest["llm_cases"].append({
            "vibe_id": vibe_id,
            "vibe": VIBE_NAMES[vibe_id],
            "seed": seed_u16,
            "rng_init": init_lfsr(vibe_id, seed_u16),
            "prog_len": len(prog),
            "prog_bytes": prog,
            "disasm": disassemble(prog),
            "stack_valid": valid,
            "fb_sha256_t0": fb_sha256(fb0),
            "fb_sha256_t16": fb_sha256(fb16),
            "trace": trace,
        })

    if include_vm_tests:
        vm_tests = []
        for name, (vibe_id, src) in HANDCRAFTED_VM_TESTS.items():
            prog = assemble(src)
            fb0 = render_frame_scalar(
                prog, 0, model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map
            )
            fb16 = render_frame_scalar(
                prog, 16, model.rad_lut, model.ang_lut, model.rinv_lut, model.sin_lut, model.color_map
            )
            vm_tests.append({
                "name": name,
                "vibe_id": vibe_id,
                "vibe": VIBE_NAMES[vibe_id],
                "prog_bytes": prog,
                "disasm": src,
                "fb_sha256_t0": fb_sha256(fb0),
                "fb_sha256_t16": fb_sha256(fb16),
            })
        manifest["vm_unit_tests"] = vm_tests

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="DSFX v1 reference engine & synthetic bringup exporter")
    ap.add_argument("--make-synthetic", action="store_true", help="Write out/synthetic_demo.bin & synthetic_golden.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = ap.parse_args()

    if args.make_synthetic:
        model = make_synthetic_model(seed=1993)
        bin_path = args.out_dir / "synthetic_demo.bin"
        raw = model.save(bin_path)
        # Round-trip reload verification
        reloaded = DSFXModel.load(bin_path)
        assert reloaded.to_bytes() == raw
        verify_vm_parity(reloaded)

        cases = [
            (0, 0x0000),
            (1, 0x0001),
            (2, 0x0042),
            (3, 0x1337),
            (4, 0xBEEF),
            (5, 0xFFFF),
        ]
        golden_path = args.out_dir / "synthetic_golden.json"
        m = export_golden(reloaded, golden_path, cases, include_vm_tests=True)
        print(f"Wrote {bin_path} ({len(raw)} B, CRC16={m['crc16']})")
        print(f"Wrote {golden_path} ({len(m['llm_cases'])} LLM cases + {len(m['vm_unit_tests'])} VM unit tests)")
        for c in m["llm_cases"]:
            print(f"  [{c['vibe']:7s} seed=0x{c['seed']:04X}] len={c['prog_len']:2d} {c['disasm']}")


if __name__ == "__main__":
    main()
