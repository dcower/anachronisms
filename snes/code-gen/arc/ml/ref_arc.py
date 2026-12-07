"""Bit-exact pure-integer reference implementation of ARCS v1 (SNES Mini-ARC Synthesizer).

Implements snes-ai-arc/ml/SPEC.md bit-for-bit:
  - Engine B: 28-opcode 6x6 4-color Imperative Grid-DSL Bytecode VM
  - Engine A: 352-dim Spatial/Relational Feature Extractor + Shared 1.58-bit Encoder
              + 3-Layer 1.58-bit MinGRU + REPL Execution-Guided Best-of-12 Search
  - Binary ARCS v1 packer/unpacker (57,600 B, single Bank $41, CRC-16/CCITT)
  - Synthetic fixture & golden trace exporter for early SuperFX GSU-2 bring-up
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
from typing import Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# ARCS v1 Constants (locked to SPEC.md)
# ---------------------------------------------------------------------------
MAGIC = b"ARCS"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
D_ENC = 128
F_IN = 352
VOCAB_SIZE = 29   # 0..27 output tokens + 28 (<BOS>)
M_OUT = 28        # 0..26 grid ops + 27 (HALT)
TOP_K = 8
MAX_OPS = 4
MAX_LEN = 5       # up to 4 ops + HALT
N_TRIES = 12
N_PUZZLES = 12
GRID_DIM = 6
GRID_CELLS = 36

OP_HALT = 27
TOK_BOS = 28

OFF_LUTS = 0x0100
OFF_ENC = 0x0400
OFF_EMB = 0x3CE4
OFF_LAYERS = 0x47C4
OFF_LM_HEAD = 0xD482
OFF_PUZZLES = 0xD800
TOTAL_BYTES = 0xE100  # 57,600 B < 65,536 B

PUZZLE_RECORD_BYTES = 192

OP_NAMES: Tuple[str, ...] = (
    "ROT90",       # 0
    "ROT180",      # 1
    "ROT270",      # 2
    "FLIP_H",      # 3
    "FLIP_V",      # 4
    "TRANSPOSE",   # 5
    "GRAV_D",      # 6
    "GRAV_U",      # 7
    "GRAV_L",      # 8
    "GRAV_R",      # 9
    "SHIFT_R",     # 10
    "SHIFT_D",     # 11
    "MIRROR_L2R",  # 12
    "MIRROR_T2B",  # 13
    "FILL_BBOX",   # 14
    "OUTLINE",     # 15
    "HOLLOW_INNER",# 16
    "TILE_2X2",    # 17
    "SWAP_1_2",    # 18
    "SWAP_2_3",    # 19
    "SWAP_1_3",    # 20
    "C1_TO_C2",    # 21
    "C2_TO_C3",    # 22
    "C3_TO_C1",    # 23
    "DEL_C1",      # 24
    "DEL_C2",      # 25
    "INVERT_BG",   # 26
    "HALT",        # 27
)
assert len(OP_NAMES) == M_OUT

COLOR_LUTS: Dict[int, Tuple[int, int, int, int]] = {
    18: (0, 2, 1, 3),  # SWAP_1_2
    19: (0, 1, 3, 2),  # SWAP_2_3
    20: (0, 3, 2, 1),  # SWAP_1_3
    21: (0, 2, 2, 3),  # C1_TO_C2
    22: (0, 1, 3, 3),  # C2_TO_C3
    23: (0, 1, 2, 1),  # C3_TO_C1
    24: (0, 0, 2, 3),  # DEL_C1
    25: (0, 1, 0, 3),  # DEL_C2
    26: (1, 0, 0, 0),  # INVERT_BG
}

MOD3 = (0, 1, 2, 0, 1, 2)


# ---------------------------------------------------------------------------
# Integer Helpers & Shared LUTs
# ---------------------------------------------------------------------------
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


def build_exp_lut(temp: float = 1.15) -> List[int]:
    denom = 16.0 * temp
    lut = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    lut[0] = 31
    return lut


# ---------------------------------------------------------------------------
# Engine B: 6x6 Imperative Grid-DSL Bytecode VM
# ---------------------------------------------------------------------------
def apply_op(op: int, src: Sequence[int]) -> List[int]:
    """Apply a single Grid-DSL opcode (0..26) to a 36-element grid. Pure integer."""
    if op == OP_HALT:
        return list(src)
    dst = [0] * 36

    if op == 0:  # ROT90 (CW)
        for y in range(6):
            row = y * 6
            for x in range(6):
                dst[x * 6 + (5 - y)] = src[row + x]
    elif op == 1:  # ROT180
        for y in range(6):
            row = y * 6
            drow = (5 - y) * 6
            for x in range(6):
                dst[drow + (5 - x)] = src[row + x]
    elif op == 2:  # ROT270 (CCW)
        for y in range(6):
            row = y * 6
            for x in range(6):
                dst[(5 - x) * 6 + y] = src[row + x]
    elif op == 3:  # FLIP_H
        for y in range(6):
            row = y * 6
            for x in range(6):
                dst[row + (5 - x)] = src[row + x]
    elif op == 4:  # FLIP_V
        for y in range(6):
            row = y * 6
            drow = (5 - y) * 6
            for x in range(6):
                dst[drow + x] = src[row + x]
    elif op == 5:  # TRANSPOSE
        for y in range(6):
            row = y * 6
            for x in range(6):
                dst[x * 6 + y] = src[row + x]
    elif op == 6:  # GRAV_D
        for x in range(6):
            wy = 5
            for y in range(5, -1, -1):
                v = src[y * 6 + x]
                if v != 0:
                    dst[wy * 6 + x] = v
                    wy -= 1
    elif op == 7:  # GRAV_U
        for x in range(6):
            wy = 0
            for y in range(6):
                v = src[y * 6 + x]
                if v != 0:
                    dst[wy * 6 + x] = v
                    wy += 1
    elif op == 8:  # GRAV_L
        for y in range(6):
            row = y * 6
            wx = 0
            for x in range(6):
                v = src[row + x]
                if v != 0:
                    dst[row + wx] = v
                    wx += 1
    elif op == 9:  # GRAV_R
        for y in range(6):
            row = y * 6
            wx = 5
            for x in range(5, -1, -1):
                v = src[row + x]
                if v != 0:
                    dst[row + wx] = v
                    wx -= 1
    elif op == 10:  # SHIFT_R (zero-fill)
        for y in range(6):
            row = y * 6
            dst[row] = 0
            for x in range(1, 6):
                dst[row + x] = src[row + x - 1]
    elif op == 11:  # SHIFT_D (zero-fill)
        for x in range(6):
            dst[x] = 0
        for y in range(1, 6):
            row = y * 6
            prow = (y - 1) * 6
            for x in range(6):
                dst[row + x] = src[prow + x]
    elif op == 12:  # MIRROR_L2R
        for y in range(6):
            row = y * 6
            for x in range(3):
                v = src[row + x]
                dst[row + x] = v
                dst[row + (5 - x)] = v
    elif op == 13:  # MIRROR_T2B
        for y in range(3):
            row = y * 6
            drow = (5 - y) * 6
            for x in range(6):
                v = src[row + x]
                dst[row + x] = v
                dst[drow + x] = v
    elif op == 14:  # FILL_BBOX
        min_x, max_x, min_y, max_y = 6, -1, 6, -1
        cnt1 = cnt2 = cnt3 = 0
        for y in range(6):
            row = y * 6
            for x in range(6):
                v = src[row + x]
                if v != 0:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
                    if v == 1:
                        cnt1 += 1
                    elif v == 2:
                        cnt2 += 1
                    else:
                        cnt3 += 1
        if max_x >= 0:
            c_fill = 1
            best = cnt1
            if cnt2 > best:
                c_fill = 2
                best = cnt2
            if cnt3 > best:
                c_fill = 3
            for y in range(6):
                row = y * 6
                in_y = min_y <= y <= max_y
                for x in range(6):
                    v = src[row + x]
                    if v != 0:
                        dst[row + x] = v
                    elif in_y and min_x <= x <= max_x:
                        dst[row + x] = c_fill
    elif op == 15:  # OUTLINE (1px 4-connected halo in cyclic contrasting color)
        for y in range(6):
            row = y * 6
            for x in range(6):
                v = src[row + x]
                if v != 0:
                    dst[row + x] = v
                else:
                    m = 0
                    if y > 0:
                        nb = src[row - 6 + x]
                        if nb > m:
                            m = nb
                    if y < 5:
                        nb = src[row + 6 + x]
                        if nb > m:
                            m = nb
                    if x > 0:
                        nb = src[row + x - 1]
                        if nb > m:
                            m = nb
                    if x < 5:
                        nb = src[row + x + 1]
                        if nb > m:
                            m = nb
                    if m != 0:
                        dst[row + x] = 1 if m == 3 else (m + 1)
    elif op == 16:  # HOLLOW_INNER
        for y in range(6):
            row = y * 6
            for x in range(6):
                v = src[row + x]
                if (
                    v != 0
                    and 1 <= x <= 4
                    and 1 <= y <= 4
                    and src[row - 6 + x] != 0
                    and src[row + 6 + x] != 0
                    and src[row + x - 1] != 0
                    and src[row + x + 1] != 0
                ):
                    dst[row + x] = 0
                else:
                    dst[row + x] = v
    elif op == 17:  # TILE_2X2
        for y in range(6):
            srow = MOD3[y] * 6
            drow = y * 6
            for x in range(6):
                dst[drow + x] = src[srow + MOD3[x]]
    elif 18 <= op <= 26:
        lut = COLOR_LUTS[op]
        for i in range(36):
            dst[i] = lut[src[i]]
    else:
        raise ValueError(f"Invalid opcode: {op}")

    return dst


def run_vm(grid_in: Sequence[int], prog: Sequence[int], prog_len: Optional[int] = None) -> List[int]:
    """Execute prog[0..prog_len-1] (stopping at HALT=27) on a 6x6 grid."""
    cur = list(grid_in)
    limit = len(prog) if prog_len is None else min(prog_len, len(prog))
    for i in range(limit):
        op = prog[i]
        if op == OP_HALT:
            break
        cur = apply_op(op, cur)
    return cur


def grid_match_score(a: Sequence[int], b: Sequence[int]) -> int:
    s = 0
    for i in range(36):
        if a[i] == b[i]:
            s += 1
    return s


def disassemble(prog: Sequence[int]) -> str:
    return " -> ".join(OP_NAMES[op] for op in prog)


# ---------------------------------------------------------------------------
# Engine A: Feature Extraction (SPEC.md §5.1)
# ---------------------------------------------------------------------------
def extract_features(cur: Sequence[int], out: Sequence[int]) -> List[int]:
    """Exact 352-dim int8 spatial/relational feature vector for (cur, out)."""
    feat = [0] * F_IN

    cur_cnt = [0, 0, 0, 0]
    out_cnt = [0, 0, 0, 0]
    conf = [0] * 16

    c_min_x, c_max_x, c_min_y, c_max_y = 6, -1, 6, -1
    o_min_x, o_max_x, o_min_y, o_max_y = 6, -1, 6, -1

    cur_row_nz = [0] * 6
    cur_col_nz = [0] * 6
    out_row_nz = [0] * 6
    out_col_nz = [0] * 6

    same_all = 0
    same_nz = 0

    for y in range(6):
        row = y * 6
        for x in range(6):
            i = row + x
            cv = cur[i]
            ov = out[i]

            feat[i * 4 + cv] = 64
            feat[144 + i * 4 + ov] = 64

            cur_cnt[cv] += 1
            out_cnt[ov] += 1
            conf[cv * 4 + ov] += 1

            if cv != 0:
                cur_row_nz[y] += 1
                cur_col_nz[x] += 1
                if x < c_min_x:
                    c_min_x = x
                if x > c_max_x:
                    c_max_x = x
                if y < c_min_y:
                    c_min_y = y
                if y > c_max_y:
                    c_max_y = y

            if ov != 0:
                out_row_nz[y] += 1
                out_col_nz[x] += 1
                if x < o_min_x:
                    o_min_x = x
                if x > o_max_x:
                    o_max_x = x
                if y < o_min_y:
                    o_min_y = y
                if y > o_max_y:
                    o_max_y = y

            if cv == ov:
                same_all += 1
            if cv != 0 and ov != 0:
                same_nz += 1

    # 288..299: color counts & deltas
    for c in range(4):
        feat[288 + c] = cur_cnt[c] * 3
        feat[292 + c] = out_cnt[c] * 3
        feat[296 + c] = clamp_i8((out_cnt[c] - cur_cnt[c]) * 3)

    # 300..315: confusion matrix C[a][b] * 3
    for j in range(16):
        feat[300 + j] = conf[j] * 3

    # 316..323: bounding boxes
    if c_max_x < 0:
        feat[316] = feat[317] = feat[318] = feat[319] = -20
    else:
        feat[316] = c_min_x * 20
        feat[317] = c_max_x * 20
        feat[318] = c_min_y * 20
        feat[319] = c_max_y * 20

    if o_max_x < 0:
        feat[320] = feat[321] = feat[322] = feat[323] = -20
    else:
        feat[320] = o_min_x * 20
        feat[321] = o_max_x * 20
        feat[322] = o_min_y * 20
        feat[323] = o_max_y * 20

    # 324..347: row & col non-zero projections
    for k in range(6):
        feat[324 + k] = cur_row_nz[k] * 20
        feat[330 + k] = cur_col_nz[k] * 20
        feat[336 + k] = out_row_nz[k] * 20
        feat[342 + k] = out_col_nz[k] * 20

    # 348..351: diff & symmetry summary
    out_lr_sym = 0
    for y in range(6):
        row = y * 6
        for x in range(3):
            if out[row + x] == out[row + (5 - x)]:
                out_lr_sym += 1

    out_tb_sym = 0
    for y in range(3):
        row = y * 6
        mrow = (5 - y) * 6
        for x in range(6):
            if out[row + x] == out[mrow + x]:
                out_tb_sym += 1

    feat[348] = same_all * 3
    feat[349] = same_nz * 3
    feat[350] = out_lr_sym * 6
    feat[351] = out_tb_sym * 6
    return feat


# ---------------------------------------------------------------------------
# Engine A: Pure-Integer 1.58-Bit Ternary Kernel & Binary Model
# ---------------------------------------------------------------------------
@dataclass
class TernaryBlock:
    m: int
    k: int
    w: List[List[int]]  # [m][k] in {-1, 0, +1}
    bias: List[int]     # [m] in [-127, 127]
    mult_q15: int       # uint16 in [0, 32767]

    def byte_size(self) -> int:
        assert self.k % 4 == 0
        return self.m * (self.k // 4) + self.m + 2

    def pack(self) -> bytes:
        assert self.k % 4 == 0
        out = bytearray()
        for r in range(self.m):
            row = self.w[r]
            for c in range(0, self.k, 4):
                b = 0
                for j in range(4):
                    v = row[c + j]
                    code = 1 if v > 0 else (2 if v < 0 else 0)
                    b |= code << (2 * j)
                out.append(b)
        for b_val in self.bias:
            out.append(clamp_i8(b_val) & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15 & 0x7FFF))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, m: int, k: int) -> Tuple["TernaryBlock", int]:
        assert k % 4 == 0
        n_pack = m * (k // 4)
        w: List[List[int]] = []
        pos = offset
        trit_lut = (0, 1, -1, 0)
        for _ in range(m):
            row: List[int] = []
            for _ in range(k // 4):
                byte = buf[pos]
                pos += 1
                row.append(trit_lut[byte & 3])
                row.append(trit_lut[(byte >> 2) & 3])
                row.append(trit_lut[(byte >> 4) & 3])
                row.append(trit_lut[(byte >> 6) & 3])
            w.append(row)
        bias = [struct.unpack_from("<b", buf, pos + i)[0] for i in range(m)]
        pos += m
        (mult_q15,) = struct.unpack_from("<H", buf, pos)
        pos += 2
        return cls(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15), pos

    def matvec(self, vec: Sequence[int]) -> List[int]:
        out = [0] * self.m
        mult = self.mult_q15
        for r in range(self.m):
            row = self.w[r]
            acc = 0
            for c in range(self.k):
                w_rc = row[c]
                if w_rc == 1:
                    acc += vec[c]
                elif w_rc == -1:
                    acc -= vec[c]
            # Exact GSU-2 FMULT; ROL (signed int16 * uint15 >> 15)
            assert -32768 <= acc <= 32767, f"int16 acc overflow: {acc}"
            val = (acc * mult) >> 15
            out[r] = clamp_i8(val + self.bias[r])
        return out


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
class PuzzleRecord:
    ex1_in: List[int]
    ex1_out: List[int]
    ex2_in: List[int]
    ex2_out: List[int]
    test_in: List[int]
    name: str
    seed_u16: int

    def pack(self) -> bytes:
        assert len(self.ex1_in) == 36 and len(self.ex1_out) == 36
        assert len(self.ex2_in) == 36 and len(self.ex2_out) == 36
        assert len(self.test_in) == 36
        name_b = self.name.upper().encode("ascii", errors="replace")[:10].ljust(10, b" ")
        data = (
            bytes(self.ex1_in)
            + bytes(self.ex1_out)
            + bytes(self.ex2_in)
            + bytes(self.ex2_out)
            + bytes(self.test_in)
            + name_b
            + struct.pack("<H", self.seed_u16 & 0xFFFF)
        )
        assert len(data) == PUZZLE_RECORD_BYTES
        return data

    @classmethod
    def unpack(cls, buf: bytes, offset: int) -> Tuple["PuzzleRecord", int]:
        ex1_in = list(buf[offset : offset + 36])
        ex1_out = list(buf[offset + 36 : offset + 72])
        ex2_in = list(buf[offset + 72 : offset + 108])
        ex2_out = list(buf[offset + 108 : offset + 144])
        test_in = list(buf[offset + 144 : offset + 180])
        name = buf[offset + 180 : offset + 190].decode("ascii").rstrip(" ")
        (seed_u16,) = struct.unpack_from("<H", buf, offset + 190)
        return (
            cls(
                ex1_in=ex1_in,
                ex1_out=ex1_out,
                ex2_in=ex2_in,
                ex2_out=ex2_out,
                test_in=test_in,
                name=name,
                seed_u16=seed_u16,
            ),
            offset + PUZZLE_RECORD_BYTES,
        )


@dataclass
class ARCSModel:
    sigmoid_lut: List[int]       # 256 uint8
    tanh_lut: List[int]          # 256 int8
    exp_lut: List[int]           # 256 uint8
    w_enc1: TernaryBlock         # 128 x 352
    w_enc2: TernaryBlock         # 96 x 128
    emb: List[List[int]]         # 29 x 96 int8
    layers: List[LayerBlocks]    # 3 layers
    lm_head: TernaryBlock        # 28 x 96
    puzzles: List[PuzzleRecord]  # 12 puzzles

    def pack(self) -> bytes:
        assert len(self.sigmoid_lut) == 256
        assert len(self.tanh_lut) == 256
        assert len(self.exp_lut) == 256
        assert len(self.emb) == VOCAB_SIZE and all(len(r) == D_MODEL for r in self.emb)
        assert len(self.layers) == N_LAYERS
        assert len(self.puzzles) == N_PUZZLES

        buf = bytearray(TOTAL_BYTES)

        # LUTs @ 0x0100
        buf[OFF_LUTS : OFF_LUTS + 256] = bytes(v & 0xFF for v in self.sigmoid_lut)
        buf[OFF_LUTS + 256 : OFF_LUTS + 512] = struct.pack("<256b", *self.tanh_lut)
        buf[OFF_LUTS + 512 : OFF_LUTS + 768] = bytes(v & 0xFF for v in self.exp_lut)

        # ENC @ 0x0400
        pos = OFF_ENC
        enc1_b = self.w_enc1.pack()
        buf[pos : pos + len(enc1_b)] = enc1_b
        pos += len(enc1_b)
        enc2_b = self.w_enc2.pack()
        buf[pos : pos + len(enc2_b)] = enc2_b
        pos += len(enc2_b)
        assert pos == OFF_EMB, f"ENC end mismatch: {pos:#x} != {OFF_EMB:#x}"

        # EMB @ 0x3CE4
        for row in self.emb:
            buf[pos : pos + D_MODEL] = struct.pack(f"<{D_MODEL}b", *(clamp_i8(v) for v in row))
            pos += D_MODEL
        assert pos == OFF_LAYERS, f"EMB end mismatch: {pos:#x} != {OFF_LAYERS:#x}"

        # LAYERS @ 0x47C4
        for layer in self.layers:
            lb = layer.pack()
            buf[pos : pos + len(lb)] = lb
            pos += len(lb)
        assert pos == OFF_LM_HEAD, f"LAYERS end mismatch: {pos:#x} != {OFF_LM_HEAD:#x}"

        # LM_HEAD @ 0xD482
        lm_b = self.lm_head.pack()
        buf[pos : pos + len(lm_b)] = lm_b
        pos += len(lm_b)
        assert pos == 0xD740, f"LM_HEAD end mismatch: {pos:#x} != 0xD740"

        # PUZZLES @ 0xD800
        pos = OFF_PUZZLES
        for p in self.puzzles:
            pb = p.pack()
            buf[pos : pos + len(pb)] = pb
            pos += len(pb)
        assert pos == TOTAL_BYTES, f"PUZZLES end mismatch: {pos:#x} != {TOTAL_BYTES:#x}"

        # Header @ 0x0000 (64 B, crc16 zeroed first)
        struct.pack_into(
            "<4s12B10H",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            D_ENC,
            VOCAB_SIZE,
            M_OUT,
            TOP_K,
            MAX_OPS,
            N_TRIES,
            N_PUZZLES,
            GRID_DIM,
            F_IN,
            OFF_LUTS,
            OFF_ENC,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            OFF_PUZZLES,
            TOTAL_BYTES,
            0,  # crc16 placeholder
            0,  # flags
        )
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x20, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "ARCSModel":
        assert len(data) == TOTAL_BYTES, f"Bad length {len(data)} != {TOTAL_BYTES}"
        fields = struct.unpack_from("<4s12B10H", data, 0)
        (
            magic, ver, n_l, d_m, d_ff, d_enc, vocab, m_out, top_k, max_ops,
            n_tries, n_puz, gdim, f_in, off_luts, off_enc, off_emb, off_layers,
            off_lm, off_puz, tot, crc_stored, flags
        ) = fields
        assert magic == MAGIC and ver == VERSION
        assert (n_l, d_m, d_ff, d_enc, vocab, m_out, top_k, max_ops, n_tries, n_puz, gdim, f_in) == (
            N_LAYERS, D_MODEL, D_FF, D_ENC, VOCAB_SIZE, M_OUT, TOP_K, MAX_OPS, N_TRIES, N_PUZZLES, GRID_DIM, F_IN
        )
        assert (off_luts, off_enc, off_emb, off_layers, off_lm, off_puz, tot) == (
            OFF_LUTS, OFF_ENC, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, OFF_PUZZLES, TOTAL_BYTES
        )
        # Verify CRC-16/CCITT
        tmp = bytearray(data)
        tmp[0x20] = 0
        tmp[0x21] = 0
        crc_calc = crc16_ccitt(bytes(tmp))
        assert crc_calc == crc_stored, f"CRC mismatch: {crc_calc:#06x} != {crc_stored:#06x}"

        sigmoid_lut = list(data[off_luts : off_luts + 256])
        tanh_lut = list(struct.unpack_from("<256b", data, off_luts + 256))
        exp_lut = list(data[off_luts + 512 : off_luts + 768])

        pos = off_enc
        w_enc1, pos = TernaryBlock.unpack(data, pos, D_ENC, F_IN)
        w_enc2, pos = TernaryBlock.unpack(data, pos, D_MODEL, D_ENC)
        assert pos == off_emb

        emb = []
        for _ in range(VOCAB_SIZE):
            emb.append(list(struct.unpack_from(f"<{D_MODEL}b", data, pos)))
            pos += D_MODEL
        assert pos == off_layers

        layers = []
        for _ in range(N_LAYERS):
            lb, pos = LayerBlocks.unpack(data, pos)
            layers.append(lb)
        assert pos == off_lm

        lm_head, pos = TernaryBlock.unpack(data, pos, M_OUT, D_MODEL)

        puzzles = []
        pos = off_puz
        for _ in range(N_PUZZLES):
            p, pos = PuzzleRecord.unpack(data, pos)
            puzzles.append(p)
        assert pos == TOTAL_BYTES

        return cls(
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            w_enc1=w_enc1,
            w_enc2=w_enc2,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
            puzzles=puzzles,
        )

    # -----------------------------------------------------------------------
    # Pure-Integer Reference Inference (Bit-Exact to SuperFX GSU-2)
    # -----------------------------------------------------------------------
    def encode_single(self, cur: Sequence[int], out: Sequence[int]) -> List[int]:
        feat = extract_features(cur, out)
        h_raw = self.w_enc1.matvec(feat)
        h_relu = [v if v > 0 else 0 for v in h_raw]
        return self.w_enc2.matvec(h_relu)

    def encode_pair(
        self,
        cur1: Sequence[int],
        out1: Sequence[int],
        cur2: Sequence[int],
        out2: Sequence[int],
    ) -> List[int]:
        e1 = self.encode_single(cur1, out1)
        e2 = self.encode_single(cur2, out2)
        return [clamp_i8((e1[k] + e2[k]) >> 1) for k in range(D_MODEL)]

    def step_decoder(self, prev_tok: int, ctx: Sequence[int], h: List[List[int]]) -> List[int]:
        emb_row = self.emb[prev_tok]
        x = [clamp_i8(emb_row[k] + ctx[k]) for k in range(D_MODEL)]

        sig = self.sigmoid_lut
        th = self.tanh_lut

        for l_idx in range(N_LAYERS):
            layer = self.layers[l_idx]
            hl = h[l_idx]

            z_pre = layer.w_z.matvec(x)
            h_pre = layer.w_h.matvec(x)
            for i in range(D_MODEL):
                z_u8 = sig[z_pre[i] + 128]
                ht_i8 = th[h_pre[i] + 128]
                num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
                hl[i] = clamp_i8((num >> 8) - 128)

            o_out = layer.w_o.matvec(hl)
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + o_out[j])

            up_raw = layer.w_up.matvec(x)
            tmp = [v if v > 0 else 0 for v in up_raw]
            dn_out = layer.w_dn.matvec(tmp)
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + dn_out[j])

        return self.lm_head.matvec(x)

    def init_rng(self, seed_u16: int) -> int:
        rng = seed_u16 & 0xFFFF
        return 0xACE1 if rng == 0 else rng

    def select_token(self, logits: Sequence[int], try_idx: int, rng: int) -> Tuple[int, int]:
        if try_idx == 0:
            best_v = 0
            best_l = logits[0]
            for v in range(1, M_OUT):
                if logits[v] > best_l:
                    best_l = logits[v]
                    best_v = v
            return best_v, rng

        # Top-K descending insertion (strict '>' -> lower ID wins ties)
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
        w = [0] * TOP_K
        sum_w = 0
        for i in range(TOP_K):
            diff = max_l - top_val[i]
            if diff > 255:
                diff = 255
            wi = self.exp_lut[diff]
            w[i] = wi
            sum_w += wi

        # 16-bit Galois LFSR (poly 0xB400)
        lsb = rng & 1
        rng >>= 1
        if lsb:
            rng ^= 0xB400

        thresh = ((rng & 0xFF) * sum_w) >> 8
        acc = 0
        chosen = top_idx[TOP_K - 1]
        for i in range(TOP_K):
            acc += w[i]
            if acc > thresh:
                chosen = top_idx[i]
                break
        return chosen, rng

    def try_one(
        self,
        ex1_in: Sequence[int],
        ex1_out: Sequence[int],
        ex2_in: Sequence[int],
        ex2_out: Sequence[int],
        ctx0: Sequence[int],
        try_idx: int,
        rng: int,
    ) -> Dict:
        """Exact V_CMD = 1 (TRY_ONE) execution."""
        h = [[0] * D_MODEL for _ in range(N_LAYERS)]
        cur1 = list(ex1_in)
        cur2 = list(ex2_in)
        prev_tok = TOK_BOS
        prog: List[int] = []

        for step in range(MAX_LEN):
            if step == MAX_OPS:
                prog.append(OP_HALT)
                break

            ctx = ctx0 if step == 0 else self.encode_pair(cur1, ex1_out, cur2, ex2_out)
            logits = self.step_decoder(prev_tok, ctx, h)
            if step == 0:
                logits[OP_HALT] = -128

            next_tok, rng = self.select_token(logits, try_idx, rng)
            prog.append(next_tok)
            if next_tok == OP_HALT:
                break

            cur1 = apply_op(next_tok, cur1)
            cur2 = apply_op(next_tok, cur2)
            s1 = grid_match_score(cur1, ex1_out)
            s2 = grid_match_score(cur2, ex2_out)
            if s1 == 36 and s2 == 36:
                prog.append(OP_HALT)
                break
            prev_tok = next_tok

        ex1_score = grid_match_score(cur1, ex1_out)
        ex2_score = grid_match_score(cur2, ex2_out)
        return {
            "try": try_idx,
            "prog": prog,
            "prog_len": len(prog),
            "disasm": disassemble(prog),
            "ex1_score": ex1_score,
            "ex2_score": ex2_score,
            "total_score": ex1_score + ex2_score,
            "cur1": cur1,
            "cur2": cur2,
            "rng_end": rng,
        }

    def solve_puzzle(
        self,
        ex1_in: Sequence[int],
        ex1_out: Sequence[int],
        ex2_in: Sequence[int],
        ex2_out: Sequence[int],
        test_in: Sequence[int],
        seed_u16: int,
        n_tries: int = N_TRIES,
    ) -> Dict:
        """Full Best-of-N search matching V_CMD=0 -> N x V_CMD=1 -> V_CMD=2."""
        ctx0 = self.encode_pair(ex1_in, ex1_out, ex2_in, ex2_out)
        rng = self.init_rng(seed_u16)

        traces: List[Dict] = []
        best_score = -1
        best_prog: List[int] = [OP_HALT]
        best_try = 0
        solved = False

        for try_idx in range(n_tries):
            tr = self.try_one(ex1_in, ex1_out, ex2_in, ex2_out, ctx0, try_idx, rng)
            rng = tr["rng_end"]
            traces.append(tr)
            if tr["total_score"] > best_score:
                best_score = tr["total_score"]
                best_prog = list(tr["prog"])
                best_try = try_idx
            if tr["total_score"] == 72:
                solved = True
                break

        test_out = run_vm(test_in, best_prog)
        return {
            "seed_u16": seed_u16,
            "ctx0": list(ctx0),
            "ctx0_sha256": hashlib.sha256(struct.pack(f"<{D_MODEL}b", *ctx0)).hexdigest(),
            "solved": solved,
            "tries_used": len(traces),
            "best_try": best_try,
            "best_score": best_score,
            "best_prog": best_prog,
            "best_disasm": disassemble(best_prog),
            "test_out": test_out,
            "traces": traces,
        }


# ---------------------------------------------------------------------------
# Fast NumPy Evaluator (Verified 100% Bit-Exact to ARCSModel)
# ---------------------------------------------------------------------------
class FastARCSModel:
    """NumPy-accelerated bit-exact ARCSModel for rapid OOD benchmark evaluation."""

    def __init__(self, model: ARCSModel):
        import numpy as np

        self.np = np
        self.model = model
        self.sig = np.array(model.sigmoid_lut, dtype=np.int32)
        self.th = np.array(model.tanh_lut, dtype=np.int32)
        self.exp_lut = model.exp_lut

        def pack_blk(b: TernaryBlock):
            return (
                np.array(b.w, dtype=np.int32),
                np.array(b.bias, dtype=np.int32),
                int(b.mult_q15),
            )

        self.w_enc1 = pack_blk(model.w_enc1)
        self.w_enc2 = pack_blk(model.w_enc2)
        self.emb = np.array(model.emb, dtype=np.int32)
        self.layers = [
            (
                pack_blk(lb.w_z),
                pack_blk(lb.w_h),
                pack_blk(lb.w_o),
                pack_blk(lb.w_up),
                pack_blk(lb.w_dn),
            )
            for lb in model.layers
        ]
        self.lm_head = pack_blk(model.lm_head)

    def _matvec(self, blk, vec):
        w, bias, mult = blk
        acc = w @ vec
        val = (acc * mult) >> 15
        return self.np.clip(val + bias, -127, 127)

    def encode_single(self, cur: Sequence[int], out: Sequence[int]):
        feat = self.np.array(extract_features(cur, out), dtype=self.np.int32)
        h1 = self.np.maximum(0, self._matvec(self.w_enc1, feat))
        return self._matvec(self.w_enc2, h1)

    def encode_pair(self, cur1, out1, cur2, out2):
        e1 = self.encode_single(cur1, out1)
        e2 = self.encode_single(cur2, out2)
        return self.np.clip((e1 + e2) >> 1, -127, 127)

    def step_decoder(self, prev_tok: int, ctx, h):
        np = self.np
        x = np.clip(self.emb[prev_tok] + ctx, -127, 127)
        for l_idx, (w_z, w_h, w_o, w_up, w_dn) in enumerate(self.layers):
            hl = h[l_idx]
            z_pre = self._matvec(w_z, x)
            h_pre = self._matvec(w_h, x)
            z_u8 = self.sig[z_pre + 128]
            ht_i8 = self.th[h_pre + 128]
            num = (255 - z_u8) * (hl + 128) + z_u8 * (ht_i8 + 128) + 128
            hl[:] = np.clip((num >> 8) - 128, -127, 127)
            x = np.clip(x + self._matvec(w_o, hl), -127, 127)
            tmp = np.maximum(0, self._matvec(w_up, x))
            x = np.clip(x + self._matvec(w_dn, tmp), -127, 127)
        return self._matvec(self.lm_head, x).tolist()

    def solve_puzzle(
        self,
        ex1_in: Sequence[int],
        ex1_out: Sequence[int],
        ex2_in: Sequence[int],
        ex2_out: Sequence[int],
        test_in: Sequence[int],
        seed_u16: int,
        n_tries: int = N_TRIES,
    ) -> Dict:
        np = self.np
        ctx0 = self.encode_pair(ex1_in, ex1_out, ex2_in, ex2_out)
        rng = self.model.init_rng(seed_u16)

        traces: List[Dict] = []
        best_score = -1
        best_prog: List[int] = [OP_HALT]
        best_try = 0
        solved = False

        for try_idx in range(n_tries):
            h = [np.zeros(D_MODEL, dtype=np.int32) for _ in range(N_LAYERS)]
            cur1 = list(ex1_in)
            cur2 = list(ex2_in)
            prev_tok = TOK_BOS
            prog: List[int] = []

            for step in range(MAX_LEN):
                if step == MAX_OPS:
                    prog.append(OP_HALT)
                    break
                ctx = ctx0 if step == 0 else self.encode_pair(cur1, ex1_out, cur2, ex2_out)
                logits = self.step_decoder(prev_tok, ctx, h)
                if step == 0:
                    logits[OP_HALT] = -128
                next_tok, rng = self.model.select_token(logits, try_idx, rng)
                prog.append(next_tok)
                if next_tok == OP_HALT:
                    break
                cur1 = apply_op(next_tok, cur1)
                cur2 = apply_op(next_tok, cur2)
                if grid_match_score(cur1, ex1_out) == 36 and grid_match_score(cur2, ex2_out) == 36:
                    prog.append(OP_HALT)
                    break
                prev_tok = next_tok

            s1 = grid_match_score(cur1, ex1_out)
            s2 = grid_match_score(cur2, ex2_out)
            tr = {
                "try": try_idx,
                "prog": prog,
                "prog_len": len(prog),
                "disasm": disassemble(prog),
                "ex1_score": s1,
                "ex2_score": s2,
                "total_score": s1 + s2,
                "cur1": cur1,
                "cur2": cur2,
                "rng_end": rng,
            }
            traces.append(tr)
            if tr["total_score"] > best_score:
                best_score = tr["total_score"]
                best_prog = list(prog)
                best_try = try_idx
            if tr["total_score"] == 72:
                solved = True
                break

        test_out = run_vm(test_in, best_prog)
        return {
            "seed_u16": seed_u16,
            "ctx0": ctx0.tolist(),
            "ctx0_sha256": hashlib.sha256(struct.pack(f"<{D_MODEL}b", *ctx0.tolist())).hexdigest(),
            "solved": solved,
            "tries_used": len(traces),
            "best_try": best_try,
            "best_score": best_score,
            "best_prog": best_prog,
            "best_disasm": disassemble(best_prog),
            "test_out": test_out,
            "traces": traces,
        }


# ---------------------------------------------------------------------------
# Synthetic Fixture & Self-Test Suite (for early SuperFX GSU-2 bring-up)
# ---------------------------------------------------------------------------
def _make_random_grid(rng: random.Random) -> List[int]:
    grid = [0] * 36
    # Place 1-2 structured sprites/blocks + scattered colored cells
    for _ in range(rng.randint(1, 2)):
        c = rng.randint(1, 3)
        w = rng.randint(1, 3)
        h = rng.randint(1, 3)
        x0 = rng.randint(0, 6 - w)
        y0 = rng.randint(0, 6 - h)
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                grid[y * 6 + x] = c
    for _ in range(rng.randint(2, 5)):
        grid[rng.randint(0, 35)] = rng.randint(1, 3)
    return grid


def _make_random_block(rng: random.Random, m: int, k: int, mult_q15: int) -> TernaryBlock:
    w = [[rng.choice((-1, 0, 1)) for _ in range(k)] for _ in range(m)]
    bias = [rng.randint(-12, 12) for _ in range(m)]
    return TernaryBlock(m=m, k=k, w=w, bias=bias, mult_q15=mult_q15)


def build_synthetic_model(seed: int = 1993) -> ARCSModel:
    rng = random.Random(seed)
    w_enc1 = _make_random_block(rng, D_ENC, F_IN, mult_q15=2048)
    w_enc2 = _make_random_block(rng, D_MODEL, D_ENC, mult_q15=4096)
    emb = [[rng.randint(-64, 64) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]
    layers = [
        LayerBlocks(
            w_z=_make_random_block(rng, D_MODEL, D_MODEL, mult_q15=2048),
            w_h=_make_random_block(rng, D_MODEL, D_MODEL, mult_q15=2048),
            w_o=_make_random_block(rng, D_MODEL, D_MODEL, mult_q15=3072),
            w_up=_make_random_block(rng, D_FF, D_MODEL, mult_q15=3072),
            w_dn=_make_random_block(rng, D_MODEL, D_FF, mult_q15=3072),
        )
        for _ in range(N_LAYERS)
    ]
    lm_head = _make_random_block(rng, M_OUT, D_MODEL, mult_q15=2560)

    # 12 deterministic sample puzzles covering diverse multi-op compositions
    sample_progs = [
        [6, 0, 27],        # GRAV_D -> ROT90
        [14, 16, 27],      # FILL_BBOX -> HOLLOW_INNER
        [12, 18, 27],      # MIRROR_L2R -> SWAP_1_2
        [15, 3, 27],       # OUTLINE -> FLIP_H
        [17, 19, 27],      # TILE_2X2 -> SWAP_2_3
        [9, 4, 21, 27],    # GRAV_R -> FLIP_V -> C1_TO_C2
        [5, 10, 27],       # TRANSPOSE -> SHIFT_R
        [13, 15, 27],      # MIRROR_T2B -> OUTLINE
        [7, 2, 20, 27],    # GRAV_U -> ROT270 -> SWAP_1_3
        [11, 14, 24, 27],  # SHIFT_D -> FILL_BBOX -> DEL_C1
        [8, 1, 26, 27],    # GRAV_L -> ROT180 -> INVERT_BG
        [16, 22, 23, 27],  # HOLLOW_INNER -> C2_TO_C3 -> C3_TO_C1
    ]
    puzzles: List[PuzzleRecord] = []
    for idx, prog in enumerate(sample_progs):
        ex1_in = _make_random_grid(rng)
        ex2_in = _make_random_grid(rng)
        test_in = _make_random_grid(rng)
        puzzles.append(
            PuzzleRecord(
                ex1_in=ex1_in,
                ex1_out=run_vm(ex1_in, prog),
                ex2_in=ex2_in,
                ex2_out=run_vm(ex2_in, prog),
                test_in=test_in,
                name=f"SYNTH #{idx + 1:02d}",
                seed_u16=0x1993 + idx * 0x111,
            )
        )

    return ARCSModel(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(),
        w_enc1=w_enc1,
        w_enc2=w_enc2,
        emb=emb,
        layers=layers,
        lm_head=lm_head,
        puzzles=puzzles,
    )


def build_vm_unit_vectors() -> List[Dict]:
    """Deterministic unit test vectors exercising ALL 27 grid ops + edge cases."""
    # Rich asymmetric multi-color grid with a 3x3 block (for HOLLOW_INNER) + isolated cells
    g_rich = [
        1, 2, 0, 0, 3, 0,
        2, 2, 2, 0, 0, 1,
        2, 2, 2, 0, 3, 3,
        2, 2, 2, 0, 0, 0,
        0, 0, 1, 0, 2, 0,
        3, 0, 0, 0, 0, 1,
    ]
    # Tie-breaking grid for FILL_BBOX (equal counts of 1, 2, 3 -> must pick 1) and OUTLINE (all 3 colors)
    g_tie = [
        0, 0, 0, 0, 0, 0,
        0, 3, 0, 2, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 1, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
    ]
    g_empty = [0] * 36

    vectors = []
    for op in range(27):
        vectors.append({
            "op": op,
            "name": OP_NAMES[op],
            "rich_in": g_rich,
            "rich_out": apply_op(op, g_rich),
            "tie_in": g_tie,
            "tie_out": apply_op(op, g_tie),
            "empty_out": apply_op(op, g_empty),
        })
    return vectors


def export_synthetic_fixture(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    model = build_synthetic_model(seed=1993)
    raw = model.pack()
    assert len(raw) == TOTAL_BYTES
    bin_path = out_dir / "synthetic_arc.bin"
    bin_path.write_bytes(raw)

    # Round-trip unpack + verify FastARCSModel bit-exact parity
    unpacked = ARCSModel.unpack(raw)
    fast = FastARCSModel(unpacked)

    puzzle_results = []
    for idx, p in enumerate(unpacked.puzzles[:4]):
        res_ref = unpacked.solve_puzzle(p.ex1_in, p.ex1_out, p.ex2_in, p.ex2_out, p.test_in, p.seed_u16)
        res_fast = fast.solve_puzzle(p.ex1_in, p.ex1_out, p.ex2_in, p.ex2_out, p.test_in, p.seed_u16)
        assert res_ref == res_fast, f"FastARCSModel mismatch on synthetic puzzle {idx}!"
        puzzle_results.append({
            "puzzle_idx": idx,
            "name": p.name,
            "ex1_in": p.ex1_in,
            "ex1_out": p.ex1_out,
            "ex2_in": p.ex2_in,
            "ex2_out": p.ex2_out,
            "test_in": p.test_in,
            "ex1_feat": extract_features(p.ex1_in, p.ex1_out),
            **res_ref,
        })

    golden = {
        "format": "ARCS_v1_synthetic",
        "bin_bytes": len(raw),
        "bin_sha256": hashlib.sha256(raw).hexdigest(),
        "crc16": struct.unpack_from("<H", raw, 0x20)[0],
        "vm_unit_vectors": build_vm_unit_vectors(),
        "puzzles": puzzle_results,
    }
    golden_path = out_dir / "synthetic_golden.json"
    golden_path.write_text(json.dumps(golden, indent=2))
    print(f"Exported {bin_path} ({len(raw)} B, crc16={golden['crc16']:#06x}) and {golden_path}")


def run_self_test() -> None:
    # 1. Verify geometric group identities
    rng = random.Random(42)
    for _ in range(20):
        g = _make_random_grid(rng)
        assert run_vm(g, [0, 0, 0, 0]) == g, "ROT90^4 != I"
        assert run_vm(g, [0, 0]) == apply_op(1, g), "ROT90^2 != ROT180"
        assert run_vm(g, [0, 2]) == g, "ROT90 + ROT270 != I"
        assert run_vm(g, [3, 3]) == g, "FLIP_H^2 != I"
        assert run_vm(g, [4, 4]) == g, "FLIP_V^2 != I"
        assert run_vm(g, [5, 5]) == g, "TRANSPOSE^2 != I"
        assert run_vm(g, [6, 6]) == apply_op(6, g), "GRAV_D not idempotent"
        assert run_vm(g, [12, 12]) == apply_op(12, g), "MIRROR_L2R not idempotent"
        assert run_vm(g, [14, 14]) == apply_op(14, g), "FILL_BBOX not idempotent"
        assert run_vm(g, [18, 18]) == g, "SWAP_1_2^2 != I"
        # Verify feature overflow bound
        f = extract_features(g, apply_op(rng.randint(0, 26), g))
        assert len(f) == F_IN
        assert all(-127 <= v <= 127 for v in f)
        assert sum(abs(v) for v in f) <= 9260

    # 2. Verify empty grid edge cases on all 27 ops
    empty = [0] * 36
    for op in range(27):
        res = apply_op(op, empty)
        if op == 26:
            assert res == [1] * 36
        else:
            assert res == empty, f"Empty grid failed on {OP_NAMES[op]}"

    # 3. Verify pack/unpack + FastARCSModel bit-exact parity
    m = build_synthetic_model(1234)
    raw = m.pack()
    m2 = ARCSModel.unpack(raw)
    assert m2.pack() == raw
    fast = FastARCSModel(m2)
    p = m2.puzzles[0]
    r1 = m2.solve_puzzle(p.ex1_in, p.ex1_out, p.ex2_in, p.ex2_out, p.test_in, p.seed_u16)
    r2 = fast.solve_puzzle(p.ex1_in, p.ex1_out, p.ex2_in, p.ex2_out, p.test_in, p.seed_u16)
    assert r1 == r2
    print("All ref_arc.py self-tests PASSED (27 ops, overflow bounds, ARCS v1 CRC16, FastARCSModel parity)!")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--export-synthetic", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    args = parser.parse_args()
    if args.self_test:
        run_self_test()
    if args.export_synthetic:
        export_synthetic_fixture(args.out_dir)
    if not args.self_test and not args.export_synthetic:
        run_self_test()
        export_synthetic_fixture(args.out_dir)


if __name__ == "__main__":
    main()
