"""Bit-Exact Pure-Integer Reference Implementation & SKTC v1 Packer/Unpacker.

Matches snes-ai-sketch/ml/SPEC.md and snes-ai-sketch/rom/src/gsu_sketch.asm bit-for-bit:
- Exact 10-opcode 16x16 CSG drawing rasterizer (zero floats, zero divisions)
- Exact 576-dim spatial residual feature extractor (int8 in [-48..+48], max |acc|=27,648)
- Exact 1.58-bit ternary scaled_dot (GSU-2 FMULT; ROL semantics)
- Exact On-Chip Execution-Verified SmartBeam Rollout (uint16-safe IoU comparison)
- SKTC v1 binary serializer/deserializer (62,896 B = 0xF5B0, single Bank $41)
- Synthetic fixture & unit-vector generator for parallel ROM bring-up
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

# =============================================================================
# Constants (Locked to SPEC.md)
# =============================================================================

MAGIC = b"SKTC"
VERSION = 1
D_MODEL = 128
N_OPS = 10
MAX_STEPS = 8
N_PRESETS = 12
GRID_SIZE = 16
K_IN = 576

OFF_LUTS = 0x0040
OFF_PRESETS = 0x0080
OFF_EMB = 0x0280
OFF_ENC = 0x1F80
OFF_AR = 0xAA0A
OFF_HEADS = 0xEC12
TOTAL_BYTES = 0xF5B0  # 62,896 B < 65,536 B (Single Bank $41)

R2_LUT: Tuple[int, ...] = (0, 1, 2, 4, 5, 8, 10, 13, 17, 20, 25, 29, 34, 40, 49, 64)
SQ_LUT: Tuple[int, ...] = tuple(i * i for i in range(16))
P2_MAX: Tuple[int, ...] = (15, 15, 0, 0, 1, 1, 3, 3, 1, 0)

OP_NAMES: Tuple[str, ...] = (
    "RECT_ADD",
    "RECT_SUB",
    "CIRC_ADD",
    "CIRC_SUB",
    "HLINE_AD",
    "VLINE_AD",
    "DIAGR_AD",
    "DIAGL_AD",
    "TRI_ADD",
    "HALT",
)

OP_FULL_NAMES: Tuple[str, ...] = (
    "RECT_ADD",
    "RECT_SUB",
    "CIRC_ADD",
    "CIRC_SUB",
    "HLINE_ADD",
    "VLINE_ADD",
    "DIAG_R_ADD",
    "DIAG_L_ADD",
    "TRI_ADD",
    "HALT",
)

# 12 Hand-Crafted Iconic 16x16 OOD Drawings (NEVER in training distribution!)
OOD_PRESETS: List[Tuple[str, List[str]]] = [
    ("HEART   ", [
        "................",
        "................",
        "..####....####..",
        ".######..######.",
        ".##############.",
        ".##############.",
        ".##############.",
        "..############..",
        "...##########...",
        "....########....",
        ".....######.....",
        "......####......",
        ".......##.......",
        "................",
        "................",
        "................",
    ]),
    ("SMILEY  ", [
        "................",
        ".....######.....",
        "...##########...",
        "..############..",
        "..############..",
        ".###..####..###.",
        ".###..####..###.",
        ".##############.",
        ".##############.",
        ".##############.",
        ".###.######.###.",
        "..##..####..##..",
        "..###......###..",
        "...##########...",
        ".....######.....",
        "................",
    ]),
    ("HOUSE   ", [
        ".......##.......",
        "......####......",
        ".....######.....",
        "....########....",
        "...##########...",
        "..############..",
        ".##############.",
        "..############..",
        "..##..####..##..",
        "..##..####..##..",
        "..############..",
        "..#####..#####..",
        "..#####..#####..",
        "..#####..#####..",
        "..#####..#####..",
        "................",
    ]),
    ("SWORD   ", [
        ".............###",
        "............###.",
        "...........###..",
        "..........###...",
        ".........###....",
        "........###.....",
        ".......###......",
        "......###.......",
        "..##.###........",
        "...####.........",
        "....##..........",
        "...####.........",
        "..##..##........",
        ".##.............",
        "##..............",
        "................",
    ]),
    ("STAR    ", [
        ".......##.......",
        ".......##.......",
        "......####......",
        "......####......",
        ".##############.",
        "..############..",
        "...##########...",
        "....########....",
        "....########....",
        "...##########...",
        "...####..####...",
        "..####....####..",
        "..##........##..",
        "................",
        "................",
        "................",
    ]),
    ("CROWN   ", [
        "................",
        "................",
        "................",
        ".##....##....##.",
        ".###..####..###.",
        ".##############.",
        ".##############.",
        ".##############.",
        ".##############.",
        ".##############.",
        ".##############.",
        "..############..",
        "..############..",
        "................",
        "................",
        "................",
    ]),
    ("MUG     ", [
        "................",
        "................",
        "..#########.....",
        "..#########.....",
        "..#.......#####.",
        "..#.......#...#.",
        "..#.......#...#.",
        "..#.......#...#.",
        "..#.......#...#.",
        "..#.......#####.",
        "..#.......#.....",
        "..#.......#.....",
        "..#########.....",
        "..#########.....",
        "................",
        "................",
    ]),
    ("CAT     ", [
        "................",
        "..##........##..",
        "..###......###..",
        "..####....####..",
        "..############..",
        "..############..",
        "..##..####..##..",
        "..##..####..##..",
        "..############..",
        "..#####..#####..",
        "..############..",
        "...##########...",
        "....########....",
        "................",
        "................",
        "................",
    ]),
    ("TREE    ", [
        ".......##.......",
        "......####......",
        ".....######.....",
        "....########....",
        ".....######.....",
        "....########....",
        "...##########...",
        "..############..",
        "...##########...",
        "..############..",
        ".##############.",
        "......####......",
        "......####......",
        "......####......",
        "......####......",
        "................",
    ]),
    ("LETTER A", [
        "................",
        "......####......",
        ".....######.....",
        "....###..###....",
        "...###....###...",
        "...###....###...",
        "..###......###..",
        "..############..",
        "..############..",
        "..###......###..",
        "..###......###..",
        "..###......###..",
        "..###......###..",
        "..###......###..",
        "................",
        "................",
    ]),
    ("INVADER ", [
        "................",
        "....#......#....",
        ".....#....#.....",
        "....########....",
        "...##.####.##...",
        "..############..",
        "..############..",
        "..#.########.#..",
        "..#.#......#.#..",
        ".....##..##.....",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
    ("KEY     ", [
        "................",
        "................",
        "................",
        "...#####........",
        "..#######.......",
        "..##...##.......",
        "..##...#########",
        "..##...#########",
        "..##...##..##.##",
        "..#######..##.##",
        "...#####........",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]),
]


# =============================================================================
# Pure-Integer Helpers (Exact GSU-2 Semantics)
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


def relu_i8(x: int) -> int:
    return x if x > 0 else 0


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


def ascii_to_grid(rows: Sequence[str]) -> List[int]:
    assert len(rows) == 16
    out = []
    for r in rows:
        assert len(r) == 16
        for c in r:
            out.append(1 if c == "#" else 0)
    return out


def pack_bitmap_32(grid: Sequence[int]) -> bytes:
    """Pack 256-entry 0/1 grid into 32 bytes (16 rows x uint16 LE, bit x = pixel (x,y))."""
    assert len(grid) == 256
    buf = bytearray(32)
    for y in range(16):
        w = 0
        base = y * 16
        for x in range(16):
            if grid[base + x]:
                w |= 1 << x
        buf[2 * y] = w & 0xFF
        buf[2 * y + 1] = (w >> 8) & 0xFF
    return bytes(buf)


def unpack_bitmap_32(data: bytes) -> List[int]:
    assert len(data) == 32
    grid = [0] * 256
    for y in range(16):
        w = data[2 * y] | (data[2 * y + 1] << 8)
        base = y * 16
        for x in range(16):
            grid[base + x] = (w >> x) & 1
    return grid


def grid_sha256(grid: Sequence[int]) -> str:
    return hashlib.sha256(bytes(grid)).hexdigest()


# =============================================================================
# Engine B: Exact Integer 16x16 CSG Rasterizer
# =============================================================================

def rasterize_instr(canvas: List[int], op: int, x: int, y: int, param: int) -> None:
    """Exact bit-for-bit integer rasterizer on 256-byte 0/1 canvas (in-place)."""
    p1 = (param >> 4) & 0x0F
    p2 = param & 0x0F
    if op == 0 or op == 1:  # RECT_ADD / RECT_SUB
        val = 1 if op == 0 else 0
        x_end = min(15, x + p1)
        y_end = min(15, y + p2)
        for py in range(y, y_end + 1):
            row = py * 16
            for px in range(x, x_end + 1):
                canvas[row + px] = val
    elif op == 2 or op == 3:  # CIRC_ADD / CIRC_SUB
        val = 1 if op == 2 else 0
        r2 = R2_LUT[p1]
        for py in range(16):
            dy = py - y
            dy2 = SQ_LUT[-dy if dy < 0 else dy]
            if dy2 > r2:
                continue
            row = py * 16
            for px in range(16):
                dx = px - x
                dx2 = SQ_LUT[-dx if dx < 0 else dx]
                if dy2 + dx2 <= r2:
                    canvas[row + px] = val
    elif op == 4:  # HLINE_ADD
        thick = (p2 & 1) + 1
        x_end = min(15, x + p1)
        y_end = min(15, y + thick - 1)
        for py in range(y, y_end + 1):
            row = py * 16
            for px in range(x, x_end + 1):
                canvas[row + px] = 1
    elif op == 5:  # VLINE_ADD
        thick = (p2 & 1) + 1
        x_end = min(15, x + thick - 1)
        y_end = min(15, y + p1)
        for py in range(y, y_end + 1):
            row = py * 16
            for px in range(x, x_end + 1):
                canvas[row + px] = 1
    elif op == 6:  # DIAG_R_ADD (\)
        thick = (p2 & 3) + 1
        for i in range(p1 + 1):
            py = y + i
            if py >= 16:
                break
            row = py * 16
            for t in range(thick):
                px = x + i + t
                if 0 <= px < 16:
                    canvas[row + px] = 1
    elif op == 7:  # DIAG_L_ADD (/)
        thick = (p2 & 3) + 1
        for i in range(p1 + 1):
            py = y + i
            if py >= 16:
                break
            row = py * 16
            for t in range(thick):
                px = x - i - t
                if 0 <= px < 16:
                    canvas[row + px] = 1
    elif op == 8:  # TRI_ADD
        d = p2 & 1
        for dy in range(p1 + 1):
            py = (y + dy) if d == 0 else (y - dy)
            if 0 <= py < 16:
                x0 = x - dy
                if x0 < 0:
                    x0 = 0
                x1 = x + dy
                if x1 > 15:
                    x1 = 15
                row = py * 16
                for px in range(x0, x1 + 1):
                    canvas[row + px] = 1
    elif op == 9:  # HALT
        return
    else:
        raise ValueError(f"Unknown opcode {op}")


def compute_inter_union(rendered: Sequence[int], target: Sequence[int]) -> Tuple[int, int, int]:
    """Return (inter, union, iou_pct) with exact integer floor division."""
    inter = 0
    union = 0
    for i in range(256):
        r = rendered[i]
        t = target[i]
        if r & t:
            inter += 1
        if r | t:
            union += 1
    iou_pct = (inter * 100) // union if union > 0 else 0
    return inter, union, iou_pct


def replay_program(prog: Sequence[Tuple[int, int, int, int]], n_steps: int | None = None) -> List[int]:
    canvas = [0] * 256
    limit = len(prog) if n_steps is None else min(len(prog), n_steps)
    for i in range(limit):
        op, x, y, param = prog[i]
        if op == 9:
            break
        rasterize_instr(canvas, op, x, y, param)
    return canvas


def format_instr(cmd: Tuple[int, int, int, int]) -> str:
    op, x, y, param = cmd
    p1 = (param >> 4) & 0x0F
    p2 = param & 0x0F
    if op == 0:
        return f"RECT+ {x:X},{y:X} {p1+1}x{p2+1}"
    if op == 1:
        return f"RECT- {x:X},{y:X} {p1+1}x{p2+1}"
    if op == 2:
        return f"CIRC+ {x:X},{y:X} r{p1}"
    if op == 3:
        return f"CIRC- {x:X},{y:X} r{p1}"
    if op == 4:
        return f"HLIN+ {x:X},{y:X} L{p1+1}t{(p2&1)+1}"
    if op == 5:
        return f"VLIN+ {x:X},{y:X} L{p1+1}t{(p2&1)+1}"
    if op == 6:
        return f"DGR+  {x:X},{y:X} L{p1+1}t{(p2&3)+1}"
    if op == 7:
        return f"DGL+  {x:X},{y:X} L{p1+1}t{(p2&3)+1}"
    if op == 8:
        return f"TRI+  {x:X},{y:X} H{p1+1}{'U' if (p2&1)==0 else 'D'}"
    return "HALT"


# =============================================================================
# Engine A: Pure-Integer 1.58-Bit Ternary Model & SKTC v1 Serialization
# =============================================================================

@dataclass
class TernaryBlock:
    m: int
    k: int
    w: List[List[int]]  # [m][k] in {-1, 0, +1}
    bias: List[int]     # [m] in [-127, 127]
    mult_q15: int       # uint16 in [0, 32767]

    def packed_size(self) -> int:
        assert self.k % 4 == 0
        return self.m * (self.k // 4) + self.m + 2

    def pack(self) -> bytes:
        assert len(self.w) == self.m and len(self.bias) == self.m
        assert 0 <= self.mult_q15 <= 32767
        out = bytearray()
        for r in range(self.m):
            row = self.w[r]
            assert len(row) == self.k
            for k0 in range(0, self.k, 4):
                byte = 0
                for j in range(4):
                    t = row[k0 + j]
                    code = 1 if t == 1 else (2 if t == -1 else 0)
                    byte |= code << (2 * j)
                out.append(byte)
        for b in self.bias:
            assert -127 <= b <= 127
            out.append(b & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, m: int, k: int) -> Tuple["TernaryBlock", int]:
        assert k % 4 == 0
        row_bytes = k // 4
        w: List[List[int]] = []
        pos = offset
        for _ in range(m):
            row = [0] * k
            for kb in range(row_bytes):
                byte = buf[pos]
                pos += 1
                base = kb * 4
                for j in range(4):
                    code = (byte >> (2 * j)) & 3
                    row[base + j] = 1 if code == 1 else (-1 if code == 2 else 0)
            w.append(row)
        bias = [struct.unpack_from("<b", buf, pos + i)[0] for i in range(m)]
        pos += m
        mult_q15 = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        return cls(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15), pos

    def scaled_dot_row(self, row_idx: int, vec: Sequence[int]) -> int:
        row = self.w[row_idx]
        acc = 0
        for k in range(self.k):
            t = row[k]
            if t == 1:
                acc += vec[k]
            elif t == -1:
                acc -= vec[k]
        assert -32768 <= acc <= 32767, f"int16 overflow: acc={acc}"
        val = (acc * self.mult_q15) >> 15
        return clamp_i8(val + self.bias[row_idx])

    def matvec(self, vec: Sequence[int], max_rows: int | None = None) -> List[int]:
        n = self.m if max_rows is None else max_rows
        return [self.scaled_dot_row(r, vec) for r in range(n)]


@dataclass
class SKTCModel:
    preset_bitmaps: List[bytes]      # [12] x 32 B
    preset_names: List[bytes]        # [12] x 8 B
    emb_op: List[List[int]]          # [10][128] int8
    emb_x: List[List[int]]           # [16][128] int8
    emb_y: List[List[int]]           # [16][128] int8
    emb_p1: List[List[int]]          # [16][128] int8
    w_enc1: TernaryBlock             # 128 x 576
    w_enc2: TernaryBlock             # 128 x 128
    w_enc3: TernaryBlock             # 128 x 128
    w_enc4: TernaryBlock             # 128 x 128
    w_enc5: TernaryBlock             # 128 x 128
    w_ar0: TernaryBlock              # 128 x 128
    w_ar1: TernaryBlock              # 128 x 128
    w_ar2: TernaryBlock              # 128 x 128
    w_ar3: TernaryBlock              # 128 x 128
    w_head_op: TernaryBlock          # 10 x 128
    w_head_x: TernaryBlock           # 16 x 128
    w_head_y: TernaryBlock           # 16 x 128
    w_head_p1: TernaryBlock          # 16 x 128
    w_head_p2: TernaryBlock          # 16 x 128

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)

        # LUTs @ 0x0040
        buf[0x0040:0x0050] = bytes(R2_LUT)
        buf[0x0050:0x0060] = bytes(SQ_LUT)
        buf[0x0060:0x006A] = bytes(P2_MAX)

        # Presets @ 0x0080
        pos = OFF_PRESETS
        assert len(self.preset_bitmaps) == N_PRESETS and len(self.preset_names) == N_PRESETS
        for bmp in self.preset_bitmaps:
            assert len(bmp) == 32
            buf[pos:pos + 32] = bmp
            pos += 32
        assert pos == 0x0200
        for nm in self.preset_names:
            assert len(nm) == 8
            buf[pos:pos + 8] = nm
            pos += 8
        assert pos == 0x0260

        # Embeddings @ 0x0280
        pos = OFF_EMB
        for table in (self.emb_op, self.emb_x, self.emb_y, self.emb_p1):
            for row in table:
                assert len(row) == D_MODEL
                for v in row:
                    assert -127 <= v <= 127
                    buf[pos] = v & 0xFF
                    pos += 1
        assert pos == OFF_ENC, f"EMB end 0x{pos:04X} != 0x{OFF_ENC:04X}"

        # Visual Encoder @ 0x1F80
        for blk in (self.w_enc1, self.w_enc2, self.w_enc3, self.w_enc4, self.w_enc5):
            raw = blk.pack()
            buf[pos:pos + len(raw)] = raw
            pos += len(raw)
        assert pos == OFF_AR, f"ENC end 0x{pos:04X} != 0x{OFF_AR:04X}"

        # AR Transition Blocks @ 0xAA0A
        for blk in (self.w_ar0, self.w_ar1, self.w_ar2, self.w_ar3):
            raw = blk.pack()
            buf[pos:pos + len(raw)] = raw
            pos += len(raw)
        assert pos == OFF_HEADS, f"AR end 0x{pos:04X} != 0x{OFF_HEADS:04X}"

        # Output Heads @ 0xEC12
        for blk in (self.w_head_op, self.w_head_x, self.w_head_y, self.w_head_p1, self.w_head_p2):
            raw = blk.pack()
            buf[pos:pos + len(raw)] = raw
            pos += len(raw)
        assert pos == 0xF5A6, f"HEADS end 0x{pos:04X} != 0xF5A6"

        # Header @ 0x0000 (crc16=0 first)
        struct.pack_into(
            "<4sBBBBBBHHHHHHHHHH",
            buf,
            0x0000,
            MAGIC,
            VERSION,
            D_MODEL,
            N_OPS,
            MAX_STEPS,
            N_PRESETS,
            GRID_SIZE,
            K_IN,
            OFF_LUTS,
            OFF_PRESETS,
            OFF_EMB,
            OFF_ENC,
            OFF_AR,
            OFF_HEADS,
            TOTAL_BYTES,
            0,  # crc16 placeholder
            0,  # flags
        )
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x001A, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "SKTCModel":
        assert len(data) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(data)}"
        hdr = struct.unpack_from("<4sBBBBBBHHHHHHHHHH", data, 0)
        magic, ver, d_model, n_ops, max_steps, n_presets, grid_size, k_in, \
            off_luts, off_presets, off_emb, off_enc, off_ar, off_heads, total_bytes, crc_stored, flags = hdr
        assert magic == MAGIC and ver == VERSION
        assert (d_model, n_ops, max_steps, n_presets, grid_size, k_in) == (D_MODEL, N_OPS, MAX_STEPS, N_PRESETS, GRID_SIZE, K_IN)
        assert (off_luts, off_presets, off_emb, off_enc, off_ar, off_heads, total_bytes) == (
            OFF_LUTS, OFF_PRESETS, OFF_EMB, OFF_ENC, OFF_AR, OFF_HEADS, TOTAL_BYTES
        )
        check_buf = bytearray(data)
        check_buf[0x1A] = 0
        check_buf[0x1B] = 0
        assert crc16_ccitt(bytes(check_buf)) == crc_stored, "CRC-16 mismatch!"
        assert tuple(data[0x0040:0x0050]) == R2_LUT
        assert tuple(data[0x0050:0x0060]) == SQ_LUT
        assert tuple(data[0x0060:0x006A]) == P2_MAX

        preset_bitmaps = [data[OFF_PRESETS + 32 * i : OFF_PRESETS + 32 * (i + 1)] for i in range(N_PRESETS)]
        preset_names = [data[0x0200 + 8 * i : 0x0200 + 8 * (i + 1)] for i in range(N_PRESETS)]

        pos = OFF_EMB
        def read_emb(rows: int) -> List[List[int]]:
            nonlocal pos
            out = []
            for _ in range(rows):
                out.append([struct.unpack_from("<b", data, pos + j)[0] for j in range(D_MODEL)])
                pos += D_MODEL
            return out

        emb_op = read_emb(10)
        emb_x = read_emb(16)
        emb_y = read_emb(16)
        emb_p1 = read_emb(16)
        assert pos == OFF_ENC

        w_enc1, pos = TernaryBlock.unpack(data, pos, D_MODEL, K_IN)
        w_enc2, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_enc3, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_enc4, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_enc5, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        assert pos == OFF_AR

        w_ar0, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_ar1, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_ar2, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        w_ar3, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_MODEL)
        assert pos == OFF_HEADS

        w_head_op, pos = TernaryBlock.unpack(data, pos, 10, D_MODEL)
        w_head_x, pos = TernaryBlock.unpack(data, pos, 16, D_MODEL)
        w_head_y, pos = TernaryBlock.unpack(data, pos, 16, D_MODEL)
        w_head_p1, pos = TernaryBlock.unpack(data, pos, 16, D_MODEL)
        w_head_p2, pos = TernaryBlock.unpack(data, pos, 16, D_MODEL)
        assert pos == 0xF5A6

        return cls(
            preset_bitmaps=preset_bitmaps,
            preset_names=preset_names,
            emb_op=emb_op,
            emb_x=emb_x,
            emb_y=emb_y,
            emb_p1=emb_p1,
            w_enc1=w_enc1,
            w_enc2=w_enc2,
            w_enc3=w_enc3,
            w_enc4=w_enc4,
            w_enc5=w_enc5,
            w_ar0=w_ar0,
            w_ar1=w_ar1,
            w_ar2=w_ar2,
            w_ar3=w_ar3,
            w_head_op=w_head_op,
            w_head_x=w_head_x,
            w_head_y=w_head_y,
            w_head_p1=w_head_p1,
            w_head_p2=w_head_p2,
        )


# =============================================================================
# Exact Pure-Integer Forward & SmartBeam Synthesis (Matches GSU-2 Bit-for-Bit)
# =============================================================================

def build_features_int(target: Sequence[int], rendered: Sequence[int]) -> List[int]:
    """Exact 576-dim int8 feature vector in [-48..+48] (Section 4.2)."""
    v = [0] * K_IN
    miss_row = [0] * 16
    miss_col = [0] * 16
    over_row = [0] * 16
    over_col = [0] * 16
    for y in range(16):
        row = y * 16
        for x in range(16):
            idx = row + x
            t = target[idx]
            r = rendered[idx]
            d = t - r
            v[idx] = d * 48
            v[256 + idx] = 48 if t else -48
            if d > 0:
                miss_row[y] += 3
                miss_col[x] += 3
            elif d < 0:
                over_row[y] += 3
                over_col[x] += 3
    for i in range(16):
        v[512 + i] = miss_row[i]
        v[528 + i] = miss_col[i]
        v[544 + i] = over_row[i]
        v[560 + i] = over_col[i]
    return v


def topk_int(logits: Sequence[int], k: int) -> List[int]:
    """Exact deterministic top-K selection (lower ID wins ties, Section 4.5)."""
    top_idx = [-1] * k
    top_val = [-129] * k
    for v, lv in enumerate(logits):
        for p in range(k):
            if lv > top_val[p]:
                for q in range(k - 1, p, -1):
                    top_idx[q] = top_idx[q - 1]
                    top_val[q] = top_val[q - 1]
                top_idx[p] = v
                top_val[p] = lv
                break
    return top_idx


def encode_int(model: SKTCModel, v_in: Sequence[int]) -> List[int]:
    """Exact pure-integer Visual Encoder (Section 4.3)."""
    h = [relu_i8(val) for val in model.w_enc1.matvec(v_in)]
    tmp = [relu_i8(val) for val in model.w_enc2.matvec(h)]
    d1 = model.w_enc3.matvec(tmp)
    h = [clamp_i8(h[i] + d1[i]) for i in range(D_MODEL)]
    tmp = [relu_i8(val) for val in model.w_enc4.matvec(h)]
    d2 = model.w_enc5.matvec(tmp)
    h = [clamp_i8(h[i] + d2[i]) for i in range(D_MODEL)]
    return h


def ar_step_int(s_in: Sequence[int], emb_row: Sequence[int], w_ar: TernaryBlock) -> List[int]:
    """Exact pure-integer autoregressive transition step (Section 4.4)."""
    tmp = [relu_i8(clamp_i8(s_in[i] + emb_row[i])) for i in range(D_MODEL)]
    delta = w_ar.matvec(tmp)
    return [clamp_i8(s_in[i] + delta[i]) for i in range(D_MODEL)]


def synthesize_step_int(
    model: SKTCModel,
    target: Sequence[int],
    rendered: List[int],
    step_idx: int,
    return_debug: bool = False,
) -> Dict:
    """Execute one exact residual-guided SmartBeam step (Section 4.6). Mutates rendered in-place if improved."""
    cur_inter, cur_union, cur_iou_pct = compute_inter_union(rendered, target)
    if cur_union == 0 or cur_inter == cur_union or step_idx >= MAX_STEPS:
        return {
            "cmd": (9, 0, 0, 0),
            "improved": False,
            "done": True,
            "inter": cur_inter,
            "union": cur_union,
            "iou_pct": 100 if cur_union > 0 else 0,
            "n_cands": 0,
        }

    v_in = build_features_int(target, rendered)
    h = encode_int(model, v_in)
    logits_op = model.w_head_op.matvec(h)
    top_ops = topk_int(logits_op[:9], 3)  # exclude HALT (9)

    best_inter = cur_inter
    best_union = cur_union
    best_cmd = (9, 0, 0, 0)
    best_canv: List[int] | None = None
    found = False
    n_cands = 0
    cand_log = []

    for oi, op in enumerate(top_ops):
        s1 = ar_step_int(h, model.emb_op[op], model.w_ar0)
        logits_x = model.w_head_x.matvec(s1)
        kx = 2 if oi < 2 else 1
        top_xs = topk_int(logits_x, kx)
        for xi, x in enumerate(top_xs):
            s2 = ar_step_int(s1, model.emb_x[x], model.w_ar1)
            logits_y = model.w_head_y.matvec(s2)
            ky = 2 if oi == 0 else 1
            top_ys = topk_int(logits_y, ky)
            for yi, y in enumerate(top_ys):
                s3 = ar_step_int(s2, model.emb_y[y], model.w_ar2)
                logits_p1 = model.w_head_p1.matvec(s3)
                kp1 = 2 if (oi == 0 and xi == 0 and yi == 0) else 1
                top_p1s = topk_int(logits_p1, kp1)
                for p1 in top_p1s:
                    if P2_MAX[op] == 0:
                        top_p2s = [0]
                    else:
                        s4 = ar_step_int(s3, model.emb_p1[p1], model.w_ar3)
                        n_p2 = P2_MAX[op] + 1
                        logits_p2 = model.w_head_p2.matvec(s4, max_rows=n_p2)
                        top_p2s = topk_int(logits_p2, 2)
                    for p2 in top_p2s:
                        param = (p1 << 4) | p2
                        cand = list(rendered)
                        rasterize_instr(cand, op, x, y, param)
                        inter, union, _ = compute_inter_union(cand, target)
                        n_cands += 1
                        if return_debug:
                            cand_log.append([op, x, y, param, inter, union])
                        if union > 0 and best_inter < best_union:
                            if (inter == union) or (inter * best_union > best_inter * union):
                                best_inter = inter
                                best_union = union
                                best_cmd = (op, x, y, param)
                                best_canv = cand
                                found = True

    if found and best_canv is not None:
        rendered[:] = best_canv
        iou_pct = (best_inter * 100) // best_union if best_union > 0 else 0
        done = (step_idx + 1 >= MAX_STEPS) or (best_inter == best_union)
        res = {
            "cmd": best_cmd,
            "improved": True,
            "done": done,
            "inter": best_inter,
            "union": best_union,
            "iou_pct": iou_pct,
            "n_cands": n_cands,
        }
    else:
        res = {
            "cmd": (9, 0, 0, 0),
            "improved": False,
            "done": True,
            "inter": cur_inter,
            "union": cur_union,
            "iou_pct": cur_iou_pct,
            "n_cands": n_cands,
        }
    if return_debug:
        res["h_sha256"] = hashlib.sha256(bytes((x & 0xFF) for x in h)).hexdigest()
        res["logits_op"] = logits_op
        res["cands"] = cand_log
    return res


def synthesize_full_int(model: SKTCModel, target: Sequence[int], return_debug: bool = False) -> Dict:
    """Run full 8-step pure-integer closed-loop synthesis matching GSU-2 bit-for-bit."""
    rendered = [0] * 256
    prog: List[Tuple[int, int, int, int]] = []
    trace = []
    init_inter, init_union, init_iou = compute_inter_union(rendered, target)

    if init_union == 0:
        return {
            "prog": [],
            "rendered": rendered,
            "rendered_sha256": grid_sha256(rendered),
            "inter": 0,
            "union": 0,
            "iou_pct": 0,
            "trace": [],
        }

    for k in range(MAX_STEPS):
        step_res = synthesize_step_int(model, target, rendered, k, return_debug=return_debug)
        cmd = step_res["cmd"]
        prog.append(cmd)
        rec = {
            "step": k,
            "cmd": list(cmd),
            "asm": format_instr(cmd),
            "improved": step_res["improved"],
            "inter": step_res["inter"],
            "union": step_res["union"],
            "iou_pct": step_res["iou_pct"],
            "n_cands": step_res["n_cands"],
            "rendered_sha256": grid_sha256(rendered),
        }
        if return_debug and "h_sha256" in step_res:
            rec["h_sha256"] = step_res["h_sha256"]
            rec["logits_op"] = step_res["logits_op"]
        trace.append(rec)
        if step_res["done"]:
            break

    inter, union, iou_pct = compute_inter_union(rendered, target)
    # Cross-check replay parity!
    replayed = replay_program(prog)
    assert replayed == rendered, "Replay mismatch with live synthesis!"
    return {
        "prog": [list(c) for c in prog],
        "asm": [format_instr(c) for c in prog],
        "rendered": rendered,
        "rendered_sha256": grid_sha256(rendered),
        "inter": inter,
        "union": union,
        "iou_pct": iou_pct,
        "iou_float": inter / union if union > 0 else 0.0,
        "trace": trace,
    }


# =============================================================================
# Fast NumPy Vectorized Bit-Exact Evaluator (for rapid OOD checking during QAT)
# =============================================================================

class FastIntModel:
    """NumPy-accelerated BIT-EXACT mirror of SKTCModel (asserted 100% identical to pure-Python)."""

    def __init__(self, m: SKTCModel):
        self.m = m
        self.emb_op = np.array(m.emb_op, dtype=np.int32)
        self.emb_x = np.array(m.emb_x, dtype=np.int32)
        self.emb_y = np.array(m.emb_y, dtype=np.int32)
        self.emb_p1 = np.array(m.emb_p1, dtype=np.int32)

        def prep(blk: TernaryBlock):
            return (
                np.array(blk.w, dtype=np.int32),
                np.array(blk.bias, dtype=np.int32),
                int(blk.mult_q15),
            )

        self.enc = [prep(b) for b in (m.w_enc1, m.w_enc2, m.w_enc3, m.w_enc4, m.w_enc5)]
        self.ar = [prep(b) for b in (m.w_ar0, m.w_ar1, m.w_ar2, m.w_ar3)]
        self.heads = [prep(b) for b in (m.w_head_op, m.w_head_x, m.w_head_y, m.w_head_p1, m.w_head_p2)]

    @staticmethod
    def _mv(blk_t, vec: np.ndarray, max_rows: int | None = None) -> np.ndarray:
        w, b, mult = blk_t
        if max_rows is not None:
            w = w[:max_rows]
            b = b[:max_rows]
        acc = w @ vec
        val = (acc * mult) >> 15
        return np.clip(val + b, -127, 127)

    def encode(self, v_in: np.ndarray) -> np.ndarray:
        h = np.maximum(0, self._mv(self.enc[0], v_in))
        t1 = np.maximum(0, self._mv(self.enc[1], h))
        h = np.clip(h + self._mv(self.enc[2], t1), -127, 127)
        t2 = np.maximum(0, self._mv(self.enc[3], h))
        h = np.clip(h + self._mv(self.enc[4], t2), -127, 127)
        return h

    def ar_step(self, s: np.ndarray, emb_row: np.ndarray, idx: int) -> np.ndarray:
        tmp = np.maximum(0, np.clip(s + emb_row, -127, 127))
        return np.clip(s + self._mv(self.ar[idx], tmp), -127, 127)

    def synthesize(self, target: Sequence[int]) -> Dict:
        rendered = [0] * 256
        prog = []
        trace = []
        for k in range(MAX_STEPS):
            cur_inter, cur_union, cur_iou_pct = compute_inter_union(rendered, target)
            if cur_union == 0 or cur_inter == cur_union:
                prog.append((9, 0, 0, 0))
                break
            v_in = np.array(build_features_int(target, rendered), dtype=np.int32)
            h = self.encode(v_in)
            logits_op = self._mv(self.heads[0], h).tolist()
            top_ops = topk_int(logits_op[:9], 3)

            best_inter, best_union = cur_inter, cur_union
            best_cmd = (9, 0, 0, 0)
            best_canv = None
            found = False

            for oi, op in enumerate(top_ops):
                s1 = self.ar_step(h, self.emb_op[op], 0)
                logits_x = self._mv(self.heads[1], s1).tolist()
                top_xs = topk_int(logits_x, 2 if oi < 2 else 1)
                for xi, x in enumerate(top_xs):
                    s2 = self.ar_step(s1, self.emb_x[x], 1)
                    logits_y = self._mv(self.heads[2], s2).tolist()
                    top_ys = topk_int(logits_y, 2 if oi == 0 else 1)
                    for yi, y in enumerate(top_ys):
                        s3 = self.ar_step(s2, self.emb_y[y], 2)
                        logits_p1 = self._mv(self.heads[3], s3).tolist()
                        top_p1s = topk_int(logits_p1, 2 if (oi == 0 and xi == 0 and yi == 0) else 1)
                        for p1 in top_p1s:
                            if P2_MAX[op] == 0:
                                top_p2s = [0]
                            else:
                                s4 = self.ar_step(s3, self.emb_p1[p1], 3)
                                logits_p2 = self._mv(self.heads[4], s4, max_rows=P2_MAX[op] + 1).tolist()
                                top_p2s = topk_int(logits_p2, 2)
                            for p2 in top_p2s:
                                param = (p1 << 4) | p2
                                cand = list(rendered)
                                rasterize_instr(cand, op, x, y, param)
                                inter, union, _ = compute_inter_union(cand, target)
                                if union > 0 and best_inter < best_union:
                                    if (inter == union) or (inter * best_union > best_inter * union):
                                        best_inter, best_union = inter, union
                                        best_cmd = (op, x, y, param)
                                        best_canv = cand
                                        found = True
            if found and best_canv is not None:
                rendered[:] = best_canv
                prog.append(best_cmd)
                iou_pct = (best_inter * 100) // best_union
                trace.append({"step": k, "cmd": list(best_cmd), "inter": best_inter, "union": best_union, "iou_pct": iou_pct})
                if best_inter == best_union:
                    break
            else:
                prog.append((9, 0, 0, 0))
                break
        inter, union, iou_pct = compute_inter_union(rendered, target)
        return {
            "prog": [list(c) for c in prog],
            "asm": [format_instr(c) for c in prog],
            "rendered": rendered,
            "rendered_sha256": grid_sha256(rendered),
            "inter": inter,
            "union": union,
            "iou_pct": iou_pct,
            "iou_float": inter / union if union > 0 else 0.0,
            "trace": trace,
        }


# =============================================================================
# Synthetic Fixture & Unit Test Vector Generator (for Early ROM Bring-Up)
# =============================================================================

def build_ood_preset_arrays() -> Tuple[List[bytes], List[bytes]]:
    bmps = [pack_bitmap_32(ascii_to_grid(rows)) for _, rows in OOD_PRESETS]
    names = [nm.encode("ascii") for nm, _ in OOD_PRESETS]
    for nm in names:
        assert len(nm) == 8
    return bmps, names


def make_synthetic_model(seed: int = 2026) -> SKTCModel:
    """Create a deterministic non-trivial SKTC v1 model for early GSU-2 bring-up & bit-exact parity testing."""
    rng = np.random.default_rng(seed)

    def rand_blk(m: int, k: int, mult_q15: int) -> TernaryBlock:
        w = rng.choice([-1, 0, 1], size=(m, k), p=[0.30, 0.40, 0.30]).tolist()
        b = rng.integers(-24, 25, size=m).tolist()
        return TernaryBlock(m=m, k=k, w=w, bias=b, mult_q15=mult_q15)

    def rand_emb(rows: int) -> List[List[int]]:
        return rng.integers(-64, 65, size=(rows, D_MODEL)).tolist()

    bmps, names = build_ood_preset_arrays()
    return SKTCModel(
        preset_bitmaps=bmps,
        preset_names=names,
        emb_op=rand_emb(10),
        emb_x=rand_emb(16),
        emb_y=rand_emb(16),
        emb_p1=rand_emb(16),
        w_enc1=rand_blk(D_MODEL, K_IN, 420),
        w_enc2=rand_blk(D_MODEL, D_MODEL, 1600),
        w_enc3=rand_blk(D_MODEL, D_MODEL, 1200),
        w_enc4=rand_blk(D_MODEL, D_MODEL, 1600),
        w_enc5=rand_blk(D_MODEL, D_MODEL, 1200),
        w_ar0=rand_blk(D_MODEL, D_MODEL, 1500),
        w_ar1=rand_blk(D_MODEL, D_MODEL, 1500),
        w_ar2=rand_blk(D_MODEL, D_MODEL, 1500),
        w_ar3=rand_blk(D_MODEL, D_MODEL, 1500),
        w_head_op=rand_blk(10, D_MODEL, 1800),
        w_head_x=rand_blk(16, D_MODEL, 1800),
        w_head_y=rand_blk(16, D_MODEL, 1800),
        w_head_p1=rand_blk(16, D_MODEL, 1800),
        w_head_p2=rand_blk(16, D_MODEL, 1800),
    )


def build_rasterizer_unit_vectors() -> List[Dict]:
    """Deterministic unit-test vectors covering ALL 10 opcodes + boundary clipping."""
    cases = [
        ("rect_add_clip", [(0, 12, 11, (7 << 4) | 9)]),
        ("rect_add_sub", [(0, 2, 2, (11 << 4) | 11), (1, 5, 5, (5 << 4) | 5)]),
        ("circ_add_sub_ring", [(2, 8, 8, (12 << 4) | 0), (3, 8, 8, (6 << 4) | 0)]),
        ("hline_vline", [(4, 1, 3, (13 << 4) | 1), (5, 7, 1, (14 << 4) | 0)]),
        ("diag_r_l_thick", [(6, 1, 1, (13 << 4) | 2), (7, 14, 1, (13 << 4) | 1)]),
        ("tri_up_down", [(8, 7, 1, (6 << 4) | 0), (8, 8, 14, (5 << 4) | 1)]),
        ("halt_early", [(0, 3, 3, (4 << 4) | 4), (9, 0, 0, 0), (0, 0, 0, (15 << 4) | 15)]),
    ]
    out = []
    for name, prog in cases:
        canv = replay_program(prog)
        out.append({
            "name": name,
            "prog": [list(c) for c in prog],
            "canvas_bitmap_hex": pack_bitmap_32(canv).hex(),
            "canvas_sha256": grid_sha256(canv),
            "pixel_count": sum(canv),
        })
    return out


def export_golden_manifest(model: SKTCModel, bin_path: Path, out_json: Path, include_debug_presets: int = 3) -> Dict:
    raw = bin_path.read_bytes()
    crc = struct.unpack_from("<H", raw, 0x1A)[0]
    fast = FastIntModel(model)

    presets_out = []
    for idx in range(N_PRESETS):
        name = model.preset_names[idx].decode("ascii").strip()
        target = unpack_bitmap_32(model.preset_bitmaps[idx])
        res = synthesize_full_int(model, target, return_debug=(idx < include_debug_presets))
        res_fast = fast.synthesize(target)
        assert res["prog"] == res_fast["prog"] and res["rendered_sha256"] == res_fast["rendered_sha256"], \
            f"FastIntModel mismatch on preset {name}!"
        presets_out.append({
            "preset_id": idx,
            "name": name,
            "target_bitmap_hex": model.preset_bitmaps[idx].hex(),
            "target_sha256": grid_sha256(target),
            "prog": res["prog"],
            "asm": res["asm"],
            "inter": res["inter"],
            "union": res["union"],
            "iou_pct": res["iou_pct"],
            "rendered_bitmap_hex": pack_bitmap_32(res["rendered"]).hex(),
            "rendered_sha256": res["rendered_sha256"],
            "trace": res["trace"],
        })

    # Also include 2 custom user-drawn sketches (not in embedded presets!) for live D-pad sketch verification!
    custom_sketches = [
        ("CUSTOM_L", [
            "................",
            "................",
            "...###..........",
            "...###..........",
            "...###..........",
            "...###..........",
            "...###..........",
            "...###..........",
            "...###..........",
            "...###..........",
            "...##########...",
            "...##########...",
            "...##########...",
            "................",
            "................",
            "................",
        ]),
        ("CUSTOM_PLUS", [
            "................",
            "................",
            "......####......",
            "......####......",
            "......####......",
            "......####......",
            "..############..",
            "..############..",
            "..############..",
            "..############..",
            "......####......",
            "......####......",
            "......####......",
            "......####......",
            "................",
            "................",
        ]),
    ]
    custom_out = []
    for cname, rows in custom_sketches:
        target = ascii_to_grid(rows)
        res = synthesize_full_int(model, target, return_debug=False)
        custom_out.append({
            "name": cname,
            "target_bitmap_hex": pack_bitmap_32(target).hex(),
            "target_sha256": grid_sha256(target),
            "prog": res["prog"],
            "asm": res["asm"],
            "inter": res["inter"],
            "union": res["union"],
            "iou_pct": res["iou_pct"],
            "rendered_bitmap_hex": pack_bitmap_32(res["rendered"]).hex(),
            "rendered_sha256": res["rendered_sha256"],
            "trace": res["trace"],
        })

    manifest = {
        "format": "SKTC_v1",
        "bin_file": bin_path.name,
        "total_bytes": len(raw),
        "crc16": f"0x{crc:04x}",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "rasterizer_unit_vectors": build_rasterizer_unit_vectors(),
        "presets": presets_out,
        "custom_sketches": custom_out,
    }
    out_json.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--make-synthetic", action="store_true", help="Write out/synthetic_sketch.bin & out/synthetic_golden.json")
    ap.add_argument("--verify-bin", type=Path, help="Verify unpack/repack roundtrip of a SKTC v1 .bin")
    args = ap.parse_args()

    out_dir = Path(__file__).parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.make_synthetic:
        model = make_synthetic_model(seed=2026)
        raw = model.pack()
        assert len(raw) == TOTAL_BYTES
        model2 = SKTCModel.unpack(raw)
        assert model2.pack() == raw, "Roundtrip pack/unpack failed!"
        bin_path = out_dir / "synthetic_sketch.bin"
        bin_path.write_bytes(raw)
        golden_path = out_dir / "synthetic_golden.json"
        man = export_golden_manifest(model2, bin_path, golden_path, include_debug_presets=3)
        print(f"Wrote {bin_path} ({len(raw)} B = 0x{len(raw):04X}, crc16={man['crc16']})")
        print(f"Wrote {golden_path} ({len(man['presets'])} presets, {len(man['rasterizer_unit_vectors'])} VM unit vectors)")
        for p in man["presets"][:4]:
            print(f"  Preset {p['preset_id']:2d} {p['name']:8s}: {len(p['prog'])} cmds -> IoU={p['iou_pct']}% ({p['inter']}/{p['union']})")

    if args.verify_bin:
        raw = args.verify_bin.read_bytes()
        m = SKTCModel.unpack(raw)
        assert m.pack() == raw
        print(f"Verified {args.verify_bin}: {len(raw)} B, CRC-16 OK, roundtrip exact!")


if __name__ == "__main__":
    main()
