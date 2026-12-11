"""Bit-exact pure-integer Sanyo LC8670 reference engine & VSSM v1/v2/v3/v4 serializer.

ZERO floating-point operations occur inside the inference step, matching the
Dreamcast VMU LC8670 assembly kernel instruction-for-instruction (see SPEC.md).
Supports VSSM v4 (L<=4, weight-tied INT4 Emb+LM, unified INT4 |x|>>1 MatMul,
scale-folded L1 Pre-Norm, ACT_LUT / Fused GLU, k=3 Flash conv, diag state
feedback, per-sub h_init, CUR_COL/CUR_ROW pos emb, per-row scale_u8) as well
as VSSM v1, v2 & v3 headers.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from corpus import (
    AITA_ID,
    ASKRED_ID,
    BOS_ID,
    DADJOK_ID,
    ELI5_ID,
    EOS_ID,
    MAX_TOK_BYTES,
    NL_ID,
    TinyBPETokenizer,
)

MAGIC = b"VSSM"
HEADER_V2_FMT = "<4sBBBBBBHHHHHHHB7s"
HEADER_V3_FMT = "<4sBBBBHHHHHHHHBBBB4s"
HEADER_V4_FMT = "<4sBBBBHHHHHHHHBBBBBBH"
HEADER_SIZE = 32
assert struct.calcsize(HEADER_V2_FMT) == HEADER_SIZE
assert struct.calcsize(HEADER_V3_FMT) == HEADER_SIZE
assert struct.calcsize(HEADER_V4_FMT) == HEADER_SIZE

FLAG_INT4_EMB = 0x01
FLAG_INT4_LM_HEAD = 0x02
FLAG_TIED_EMB_LM = 0x04
FLAG_INT4_MINGRU = 0x08
FLAG_INT4_FFN_UP = 0x10
FLAG_INT4_FFN_DN = 0x20
FLAG_PRENORM = 0x40
FLAG_ACT_LUT = 0x80

FLAG2_GLU = 0x01
FLAG2_CONV_L0 = 0x02
FLAG2_DIAG_FB = 0x04
FLAG2_H_INIT = 0x08
FLAG2_POS_EMB = 0x10
FLAG2_PER_ROW_LM = 0x20
FLAG2_PER_ROW_LAYERS = 0x40

DECODE_WRAP_GUARD = 0x01
DECODE_REP_PEN = 0x02


def to_i8(u: int) -> int:
    u &= 0xFF
    return u - 256 if u >= 128 else u


def clamp_i8(v: int) -> int:
    if v < -127:
        return -127
    if v > 127:
        return 127
    return v


def mul_i8_q7(a: int, b: int) -> int:
    """Bit-exact LC8670 Q0.7 signed multiply: 0 if either 0 else sign(a*b)*((|a|*|b|)>>7)."""
    if a == 0 or b == 0:
        return 0
    aa = -a if a < 0 else a
    bb = -b if b < 0 else b
    mag = (aa * bb) >> 7
    return -mag if ((a < 0) ^ (b < 0)) else mag


def sym_rshift1(v: int) -> int:
    """Bit-exact LC8670 symmetric halving: sign(v) * (|v| >> 1), zero negative bias."""
    if v < 0:
        return -((-v) >> 1)
    return v >> 1


def fold_prenorm_scale(scale_u8: int, shift_u8: int, g_u8: int) -> Tuple[int, int]:
    """Bit-exact LC8670 Pre-Norm scale folding (#434): eff_sc in 1..255, eff_sh in 8..15."""
    prod = scale_u8 * g_u8
    sh = shift_u8 + 6
    while prod > 255 and sh > 8:
        prod >>= 1
        sh -= 1
    while sh > 15:
        prod >>= 1
        sh -= 1
    if prod < 1:
        prod = 1
    elif prod > 255:
        prod = 255
    return prod, sh


def sub_tok_slot(tok: int) -> int:
    if tok == ASKRED_ID:
        return 0
    if tok == AITA_ID:
        return 1
    if tok == ELI5_ID:
        return 2
    if tok == DADJOK_ID:
        return 3
    return 4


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


def build_luts(top_k: int = 12) -> Tuple[bytes, bytes, bytes]:
    sig = bytearray(256)
    tan = bytearray(256)
    exp = bytearray(256)
    max_w = 252 // max(1, top_k)
    for u in range(256):
        x = (u - 128) / 32.0
        s = int(round(255.0 / (1.0 + math.exp(-x))))
        sig[u] = max(0, min(255, s))
        t = int(round(127.0 * math.tanh(x)))
        tan[u] = clamp_i8(t) & 0xFF
        if top_k == 4:
            e = int(round(255.0 * math.exp(-u / 16.0))) >> 2
        else:
            e = int(round(float(max_w) * math.exp(-u / 16.0)))
        exp[u] = max(0, min(max_w, e))
    return bytes(sig), bytes(tan), bytes(exp)


def pack_ternary_matrix(w_i8: np.ndarray) -> bytes:
    assert w_i8.ndim == 2
    M, K = w_i8.shape
    assert K % 4 == 0
    out = bytearray(M * (K // 4))
    idx = 0
    for r in range(M):
        row = w_i8[r]
        for c in range(0, K, 4):
            b = 0
            for j in range(4):
                v = int(row[c + j])
                code = 1 if v > 0 else (2 if v < 0 else 0)
                b |= code << (2 * j)
            out[idx] = b
            idx += 1
    return bytes(out)


def unpack_ternary_matrix(data: bytes, M: int, K: int) -> List[List[int]]:
    assert K % 4 == 0
    row_bytes = K // 4
    assert len(data) == M * row_bytes
    decode = (0, 1, -1, 0)
    rows: List[List[int]] = []
    pos = 0
    for _ in range(M):
        row: List[int] = []
        for _ in range(row_bytes):
            b = data[pos]
            pos += 1
            row.append(decode[b & 3])
            row.append(decode[(b >> 2) & 3])
            row.append(decode[(b >> 4) & 3])
            row.append(decode[(b >> 6) & 3])
        rows.append(row)
    return rows


def pack_int4_signmag(w_i4: np.ndarray) -> bytes:
    """Pack MxK values in [-7..+7] into M*(K/2) bytes, low=k+0, high=k+1.
    Sign-magnitude nibble: 0..7 -> 0..+7, 8 -> 0, 9..15 -> -1..-7.
    """
    assert w_i4.ndim == 2
    M, K = w_i4.shape
    assert K % 2 == 0
    out = bytearray(M * (K // 2))
    idx = 0
    for r in range(M):
        row = w_i4[r]
        for c in range(0, K, 2):
            v0 = int(row[c])
            v1 = int(row[c + 1])
            n0 = v0 if v0 >= 0 else (8 | (-v0))
            n1 = v1 if v1 >= 0 else (8 | (-v1))
            out[idx] = (n0 & 0x0F) | ((n1 & 0x0F) << 4)
            idx += 1
    return bytes(out)


def unpack_int4_signmag(data: bytes, M: int, K: int) -> List[List[int]]:
    assert K % 2 == 0
    row_bytes = K // 2
    assert len(data) == M * row_bytes
    rows: List[List[int]] = []
    pos = 0
    for _ in range(M):
        row: List[int] = []
        for _ in range(row_bytes):
            b = data[pos]
            pos += 1
            n0 = b & 0x0F
            n1 = (b >> 4) & 0x0F
            row.append(-(n0 & 7) if (n0 & 8) else (n0 & 7))
            row.append(-(n1 & 7) if (n1 & 8) else (n1 & 7))
        rows.append(row)
    return rows


def pack_int4_nibbles(idx_u8: np.ndarray) -> bytes:
    """Pack MxK nibble indices (0..15) into M*(K/2) bytes, low=k+0, high=k+1."""
    assert idx_u8.ndim == 2
    M, K = idx_u8.shape
    assert K % 2 == 0
    out = bytearray(M * (K // 2))
    p = 0
    for r in range(M):
        row = idx_u8[r]
        for c in range(0, K, 2):
            out[p] = (int(row[c]) & 0x0F) | ((int(row[c + 1]) & 0x0F) << 4)
            p += 1
    return bytes(out)


@dataclass
class TernaryMatrix:
    M: int
    K: int
    packed: bytes
    rows: List[List[int]]
    bias: List[int]
    scale_u8: int
    shift_u8: int
    row_scales: Optional[List[int]] = None

    def to_bytes(self) -> bytes:
        bias_bytes = bytes((b & 0xFF) for b in self.bias)
        if self.row_scales is not None:
            assert len(self.row_scales) == self.M
            return self.packed + bias_bytes + bytes(self.row_scales) + bytes([self.shift_u8])
        return self.packed + bias_bytes + bytes([self.scale_u8, self.shift_u8])

    @classmethod
    def from_bytes(
        cls, buf: bytes, offset: int, M: int, K: int, per_row_scale: bool = False
    ) -> Tuple["TernaryMatrix", int]:
        w_len = M * (K // 4)
        packed = buf[offset : offset + w_len]
        offset += w_len
        bias = [to_i8(buf[offset + i]) for i in range(M)]
        offset += M
        if per_row_scale:
            row_scales = [buf[offset + i] for i in range(M)]
            offset += M
            shift_u8 = buf[offset]
            offset += 1
            scale_u8 = row_scales[0] if row_scales else 1
        else:
            row_scales = None
            scale_u8 = buf[offset]
            shift_u8 = buf[offset + 1]
            offset += 2
        rows = unpack_ternary_matrix(packed, M, K)
        return cls(M, K, packed, rows, bias, scale_u8, shift_u8, row_scales=row_scales), offset


@dataclass
class Int4Matrix:
    M: int
    K: int
    packed: bytes
    rows: List[List[int]]  # unpacked ints in [-7..+7]
    bias: List[int]
    scale_u8: int
    shift_u8: int
    row_scales: Optional[List[int]] = None

    def to_bytes(self) -> bytes:
        bias_bytes = bytes((b & 0xFF) for b in self.bias)
        if self.row_scales is not None:
            assert len(self.row_scales) == self.M
            return self.packed + bias_bytes + bytes(self.row_scales) + bytes([self.shift_u8])
        return self.packed + bias_bytes + bytes([self.scale_u8, self.shift_u8])

    @classmethod
    def from_bytes(
        cls, buf: bytes, offset: int, M: int, K: int, per_row_scale: bool = False
    ) -> Tuple["Int4Matrix", int]:
        w_len = M * (K // 2)
        packed = buf[offset : offset + w_len]
        offset += w_len
        bias = [to_i8(buf[offset + i]) for i in range(M)]
        offset += M
        if per_row_scale:
            row_scales = [buf[offset + i] for i in range(M)]
            offset += M
            shift_u8 = buf[offset]
            offset += 1
            scale_u8 = row_scales[0] if row_scales else 1
        else:
            row_scales = None
            scale_u8 = buf[offset]
            shift_u8 = buf[offset + 1]
            offset += 2
        rows = unpack_int4_signmag(packed, M, K)
        return cls(M, K, packed, rows, bias, scale_u8, shift_u8, row_scales=row_scales), offset


def scaled_dot_row(
    w_row: Sequence[int],
    vec: Sequence[int],
    scale_u8: int,
    shift_u8: int,
    bias_i8: int,
) -> int:
    """Exact LC8670 scaled ternary dot product (pure integer)."""
    acc = 0
    for w, x in zip(w_row, vec):
        if w == 1:
            acc += x
        elif w == -1:
            acc -= x
    if acc < 0:
        q = ((-acc) * scale_u8) >> shift_u8
        val = -q
    else:
        val = (acc * scale_u8) >> shift_u8
    return clamp_i8(val + bias_i8)


def scaled_dot_int4_row(
    w_row: Sequence[int],
    vec_s7: Sequence[int],
    scale_u8: int,
    shift_u8: int,
    bias_i8: int,
) -> int:
    """Exact LC8670 scaled sign-mag INT4 dot product on x>>1 pre-shifted vec_s7 (pure integer)."""
    acc = 0
    for w, x in zip(w_row, vec_s7):
        if w != 0:
            acc += w * x
    if acc < 0:
        q = ((-acc) * scale_u8) >> shift_u8
        val = -q
    else:
        val = (acc * scale_u8) >> shift_u8
    return clamp_i8(val + bias_i8)


MatrixType = TernaryMatrix | Int4Matrix


@dataclass
class LayerBlock:
    w_z: MatrixType
    w_h: MatrixType
    w_o: MatrixType
    ffn_pairs: List[Tuple[MatrixType, MatrixType]]  # n_ffn sequential (W_up, W_dn)
    u_z: Optional[List[int]] = None                 # D x int8 when flags2 & FLAG2_DIAG_FB
    u_h: Optional[List[int]] = None                 # D x int8 when flags2 & FLAG2_DIAG_FB
    ffn_gates: Optional[List[MatrixType]] = None    # n_ffn W_gate matrices when flags2 & FLAG2_GLU

    @property
    def w_up(self) -> MatrixType:
        return self.ffn_pairs[0][0]

    @property
    def w_dn(self) -> MatrixType:
        return self.ffn_pairs[0][1]

    def to_bytes(self) -> bytes:
        parts = [self.w_z.to_bytes(), self.w_h.to_bytes()]
        if self.u_z is not None and self.u_h is not None:
            parts.append(bytes((v & 0xFF) for v in self.u_z))
            parts.append(bytes((v & 0xFF) for v in self.u_h))
        parts.append(self.w_o.to_bytes())
        for idx, (w_up, w_dn) in enumerate(self.ffn_pairs):
            if self.ffn_gates is not None:
                parts.append(self.ffn_gates[idx].to_bytes())
            parts.append(w_up.to_bytes())
            parts.append(w_dn.to_bytes())
        return b"".join(parts)


@dataclass
class VSSMModel:
    L: int
    D: int
    D_ff: int
    V: int
    vocab_bytes: bytes
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_lut: List[int]
    emb: List[List[int]]               # V x D int8 (-127..127), unpacked for fast inference
    layers: List[LayerBlock]
    lm_head: MatrixType
    tok_bytes: int = MAX_TOK_BYTES
    top_k: int = 12
    n_ffn: int = 1
    flags: int = 0
    ver: int = 2
    emb_lut: Optional[List[int]] = None      # 16 x int8 when flags & FLAG_INT4_EMB
    emb_packed: Optional[bytes] = None       # V*(D/2) bytes when untied INT4 emb
    flags2: int = 0
    decode_cfg: int = 0
    inv_norm_lut: Optional[List[int]] = None       # 256 x u8 when flags & FLAG_PRENORM
    act_lut: Optional[List[int]] = None            # 256 x i8 when flags & FLAG_ACT_LUT
    conv_w1: Optional[List[int]] = None            # D x i8 when flags2 & FLAG2_CONV_L0
    conv_w2: Optional[List[int]] = None            # D x i8 when flags2 & FLAG2_CONV_L0
    h_init_packed: Optional[bytes] = None          # 5*L*(D/2) nibbles when flags2 & FLAG2_H_INIT
    h_init: Optional[List[List[List[int]]]] = None # [5][L][D] unpacked i8
    pos_lut: Optional[List[int]] = None            # 16 x i8 when flags2 & FLAG2_POS_EMB
    col_emb_packed: Optional[bytes] = None         # 12*(D/2)
    row_emb_packed: Optional[bytes] = None         # 4*(D/2)
    col_emb: Optional[List[List[int]]] = None      # [12][D] unpacked i8
    row_emb: Optional[List[List[int]]] = None      # [4][D] unpacked i8
    total_bytes: int = 0
    crc16: int = 0

    def token_str(self, tok: int) -> str:
        if tok < 0 or tok >= self.V:
            return ""
        chunk = self.vocab_bytes[tok * self.tok_bytes : (tok + 1) * self.tok_bytes]
        if not chunk or chunk[0] == 0:
            return ""
        return chunk.split(b"\x00", 1)[0].decode("ascii")

    def to_bytes(self) -> bytes:
        max_l = 4 if self.ver >= 4 else 3
        assert 1 <= self.L <= max_l and self.D % 4 == 0 and self.D_ff % 4 == 0
        b1_layers = min(2, self.L)
        assert (b1_layers + 1) * self.D + self.D_ff <= 240, "Exceeds Bank 1 240B vector limit!"
        if self.L >= 3:
            assert self.D <= 64, "Bank 0 hidden state exceeds 64B slot!"

        sig_b = bytes(self.sigmoid_lut)
        tan_b = bytes((v & 0xFF) for v in self.tanh_lut)
        exp_b = bytes(self.exp_lut)
        luts_parts = [sig_b, tan_b, exp_b]
        if self.ver >= 4 and (self.flags & FLAG_PRENORM):
            assert self.inv_norm_lut is not None and len(self.inv_norm_lut) == 256
            luts_parts.append(bytes(self.inv_norm_lut))
        if self.ver >= 4 and (self.flags & FLAG_ACT_LUT):
            assert self.act_lut is not None and len(self.act_lut) == 256
            luts_parts.append(bytes((v & 0xFF) for v in self.act_lut))
        luts_b = b"".join(luts_parts)

        if self.ver >= 4 and (self.flags & FLAG_TIED_EMB_LM):
            assert self.emb_lut is not None and len(self.emb_lut) == 16
            emb_b = bytes((v & 0xFF) for v in self.emb_lut)
        elif self.flags & FLAG_INT4_EMB:
            assert self.emb_lut is not None and len(self.emb_lut) == 16
            assert self.emb_packed is not None and len(self.emb_packed) == self.V * (self.D // 2)
            emb_b = bytes((v & 0xFF) for v in self.emb_lut) + self.emb_packed
        else:
            emb_arr = bytearray(self.V * self.D)
            p = 0
            for r in range(self.V):
                for c in range(self.D):
                    emb_arr[p] = clamp_i8(self.emb[r][c]) & 0xFF
                    p += 1
            emb_b = bytes(emb_arr)

        layers_b = b"".join(layer.to_bytes() for layer in self.layers)
        lm_b = self.lm_head.to_bytes()

        extra_parts: List[bytes] = []
        if self.ver >= 4:
            if self.flags2 & FLAG2_CONV_L0:
                assert self.conv_w1 is not None and self.conv_w2 is not None
                extra_parts.append(bytes((v & 0xFF) for v in self.conv_w1))
                extra_parts.append(bytes((v & 0xFF) for v in self.conv_w2))
            if self.flags2 & FLAG2_H_INIT:
                assert self.h_init_packed is not None and len(self.h_init_packed) == 5 * self.L * (self.D // 2)
                extra_parts.append(self.h_init_packed)
            if self.flags2 & FLAG2_POS_EMB:
                assert self.pos_lut is not None and len(self.pos_lut) == 16
                assert self.col_emb_packed is not None and len(self.col_emb_packed) == 12 * (self.D // 2)
                assert self.row_emb_packed is not None and len(self.row_emb_packed) == 4 * (self.D // 2)
                extra_parts.append(bytes((v & 0xFF) for v in self.pos_lut))
                extra_parts.append(self.col_emb_packed)
                extra_parts.append(self.row_emb_packed)
        extra_b = b"".join(extra_parts)

        off_vocab = HEADER_SIZE
        off_luts = off_vocab + len(self.vocab_bytes)
        off_emb = off_luts + len(luts_b)
        off_layers = off_emb + len(emb_b)
        off_lm_head = off_layers + len(layers_b)
        off_extra = off_lm_head + len(lm_b)
        total_bytes = off_extra + len(extra_b)
        max_bytes = 59904 if self.ver >= 4 else (59392 if self.ver >= 3 else 57344)
        assert total_bytes <= max_bytes, f"Exceeds single-bank LDC budget ({max_bytes}B): {total_bytes}B"

        body = self.vocab_bytes + luts_b + emb_b + layers_b + lm_b + extra_b

        if self.ver >= 4:
            def pack_hdr(crc_val: int) -> bytes:
                return struct.pack(
                    HEADER_V4_FMT,
                    MAGIC,
                    self.ver,
                    self.L,
                    self.D,
                    self.D_ff,
                    self.V,
                    off_vocab,
                    off_luts,
                    off_emb,
                    off_layers,
                    off_lm_head,
                    total_bytes,
                    crc_val,
                    self.top_k,
                    self.tok_bytes,
                    self.n_ffn,
                    self.flags,
                    self.flags2,
                    self.decode_cfg,
                    off_extra if extra_b else 0,
                )
        elif self.ver >= 3:
            def pack_hdr(crc_val: int) -> bytes:
                return struct.pack(
                    HEADER_V3_FMT,
                    MAGIC,
                    self.ver,
                    self.L,
                    self.D,
                    self.D_ff,
                    self.V,
                    off_vocab,
                    off_luts,
                    off_emb,
                    off_layers,
                    off_lm_head,
                    total_bytes,
                    crc_val,
                    self.top_k,
                    self.tok_bytes,
                    self.n_ffn,
                    self.flags,
                    b"\x00" * 4,
                )
        else:
            assert self.V <= 255
            def pack_hdr(crc_val: int) -> bytes:
                return struct.pack(
                    HEADER_V2_FMT,
                    MAGIC,
                    self.ver,
                    self.L,
                    self.D,
                    self.D_ff,
                    self.V,
                    self.tok_bytes,
                    off_vocab,
                    off_luts,
                    off_emb,
                    off_layers,
                    off_lm_head,
                    total_bytes,
                    crc_val,
                    self.top_k,
                    b"\x00" * 7,
                )

        crc = crc16_ccitt(pack_hdr(0) + body)
        self.total_bytes = total_bytes
        self.crc16 = crc
        return pack_hdr(crc) + body

    @classmethod
    def from_bytes(cls, data: bytes) -> "VSSMModel":
        assert len(data) >= HEADER_SIZE
        magic = data[:4]
        ver = data[4]
        assert magic == MAGIC, f"Bad magic: {magic!r}"
        assert ver in (1, 2, 3, 4), f"Bad version: {ver}"

        flags2 = 0
        decode_cfg = 0
        off_extra = 0
        if ver >= 4:
            (
                _,
                ver,
                L,
                D,
                D_ff,
                V,
                off_vocab,
                off_luts,
                off_emb,
                off_layers,
                off_lm_head,
                total_bytes,
                crc,
                top_k,
                tok_bytes,
                n_ffn,
                flags,
                flags2,
                decode_cfg,
                off_extra,
            ) = struct.unpack(HEADER_V4_FMT, data[:HEADER_SIZE])
        elif ver >= 3:
            (
                _,
                ver,
                L,
                D,
                D_ff,
                V,
                off_vocab,
                off_luts,
                off_emb,
                off_layers,
                off_lm_head,
                total_bytes,
                crc,
                top_k,
                tok_bytes,
                n_ffn,
                flags,
                _reserved,
            ) = struct.unpack(HEADER_V3_FMT, data[:HEADER_SIZE])
        else:
            (
                _,
                ver,
                L,
                D,
                D_ff,
                V,
                tok_bytes_hdr,
                off_vocab,
                off_luts,
                off_emb,
                off_layers,
                off_lm_head,
                total_bytes,
                crc,
                top_k_hdr,
                _reserved,
            ) = struct.unpack(HEADER_V2_FMT, data[:HEADER_SIZE])
            tok_bytes = tok_bytes_hdr if tok_bytes_hdr != 0 else 4
            top_k = top_k_hdr if top_k_hdr != 0 else 4
            n_ffn = 1
            flags = 0

        assert len(data) == total_bytes, f"Length mismatch: {len(data)} != {total_bytes}"
        check_buf = bytearray(data)
        check_buf[0x16] = 0
        check_buf[0x17] = 0
        calc_crc = crc16_ccitt(bytes(check_buf))
        assert calc_crc == crc, f"CRC mismatch: calc=0x{calc_crc:04X} vs hdr=0x{crc:04X}"

        vocab_bytes = data[off_vocab : off_vocab + V * tok_bytes]
        lpos = off_luts
        sig_lut = list(data[lpos : lpos + 256])
        lpos += 256
        tan_lut = [to_i8(b) for b in data[lpos : lpos + 256]]
        lpos += 256
        exp_lut = list(data[lpos : lpos + 256])
        lpos += 256
        inv_norm_lut: Optional[List[int]] = None
        act_lut: Optional[List[int]] = None
        if ver >= 4 and (flags & FLAG_PRENORM):
            inv_norm_lut = list(data[lpos : lpos + 256])
            lpos += 256
        if ver >= 4 and (flags & FLAG_ACT_LUT):
            act_lut = [to_i8(b) for b in data[lpos : lpos + 256]]
            lpos += 256
        assert lpos == off_emb

        def unpack_lut_nibbles(packed_b: bytes, n_rows: int, n_cols: int, lut16: List[int]) -> List[List[int]]:
            rows_out: List[List[int]] = []
            p = 0
            for _ in range(n_rows):
                row: List[int] = []
                for _ in range(n_cols // 2):
                    b = packed_b[p]
                    p += 1
                    row.append(lut16[b & 0x0F])
                    row.append(lut16[(b >> 4) & 0x0F])
                rows_out.append(row)
            return rows_out

        # Parse layers first, then lm_head (needed if emb is weight-tied to lm_head!)
        per_row_lay = bool(ver >= 4 and (flags2 & FLAG2_PER_ROW_LAYERS))
        i4_mg = bool(ver >= 4 and (flags & FLAG_INT4_MINGRU))
        i4_up = bool(ver >= 4 and (flags & FLAG_INT4_FFN_UP))
        i4_dn = bool(ver >= 4 and (flags & FLAG_INT4_FFN_DN))
        use_glu = bool(ver >= 4 and (flags2 & FLAG2_GLU))
        use_diag = bool(ver >= 4 and (flags2 & FLAG2_DIAG_FB))

        def read_mat(buf: bytes, p: int, M: int, K: int, is_i4: bool, per_row: bool) -> Tuple[MatrixType, int]:
            if is_i4:
                return Int4Matrix.from_bytes(buf, p, M, K, per_row_scale=per_row)
            return TernaryMatrix.from_bytes(buf, p, M, K, per_row_scale=per_row)

        layers: List[LayerBlock] = []
        pos = off_layers
        for _ in range(L):
            w_z, pos = read_mat(data, pos, D, D, i4_mg, per_row_lay)
            w_h, pos = read_mat(data, pos, D, D, i4_mg, per_row_lay)
            u_z = None
            u_h = None
            if use_diag:
                u_z = [to_i8(data[pos + i]) for i in range(D)]
                pos += D
                u_h = [to_i8(data[pos + i]) for i in range(D)]
                pos += D
            w_o, pos = read_mat(data, pos, D, D, i4_mg, per_row_lay)
            ffn_pairs: List[Tuple[MatrixType, MatrixType]] = []
            ffn_gates: Optional[List[MatrixType]] = [] if use_glu else None
            for _ in range(n_ffn):
                if use_glu:
                    assert ffn_gates is not None
                    wg, pos = read_mat(data, pos, D_ff, D, i4_up, per_row_lay)
                    ffn_gates.append(wg)
                w_up, pos = read_mat(data, pos, D_ff, D, i4_up, per_row_lay)
                w_dn, pos = read_mat(data, pos, D, D_ff, i4_dn, per_row_lay)
                ffn_pairs.append((w_up, w_dn))
            layers.append(LayerBlock(w_z, w_h, w_o, ffn_pairs, u_z=u_z, u_h=u_h, ffn_gates=ffn_gates))
        assert pos == off_lm_head

        per_row_lm = bool(ver >= 4 and (flags2 & FLAG2_PER_ROW_LM))
        lm_head, pos = read_mat(data, off_lm_head, V, D, bool(flags & FLAG_INT4_LM_HEAD), per_row_lm)

        # Decode embeddings (possibly weight-tied to lm_head!)
        emb_lut: Optional[List[int]] = None
        emb_packed: Optional[bytes] = None
        emb: List[List[int]] = []
        if ver >= 4 and (flags & FLAG_TIED_EMB_LM):
            emb_lut = [to_i8(b) for b in data[off_emb : off_emb + 16]]
            assert isinstance(lm_head, Int4Matrix)
            emb = unpack_lut_nibbles(lm_head.packed, V, D, emb_lut)
        elif flags & FLAG_INT4_EMB:
            emb_lut = [to_i8(b) for b in data[off_emb : off_emb + 16]]
            emb_packed = data[off_emb + 16 : off_emb + 16 + V * (D // 2)]
            emb = unpack_lut_nibbles(emb_packed, V, D, emb_lut)
        else:
            ep = off_emb
            for _ in range(V):
                emb.append([to_i8(data[ep + c]) for c in range(D)])
                ep += D

        # Parse optional extra section in v4
        conv_w1: Optional[List[int]] = None
        conv_w2: Optional[List[int]] = None
        h_init_packed: Optional[bytes] = None
        h_init: Optional[List[List[List[int]]]] = None
        pos_lut: Optional[List[int]] = None
        col_emb_packed: Optional[bytes] = None
        row_emb_packed: Optional[bytes] = None
        col_emb: Optional[List[List[int]]] = None
        row_emb: Optional[List[List[int]]] = None

        if ver >= 4 and off_extra != 0:
            assert pos == off_extra
            if flags2 & FLAG2_CONV_L0:
                conv_w1 = [to_i8(data[pos + i]) for i in range(D)]
                pos += D
                conv_w2 = [to_i8(data[pos + i]) for i in range(D)]
                pos += D
            if flags2 & FLAG2_H_INIT:
                assert emb_lut is not None
                n_b = 5 * L * (D // 2)
                h_init_packed = data[pos : pos + n_b]
                pos += n_b
                flat_h = unpack_lut_nibbles(h_init_packed, 5 * L, D, emb_lut)
                h_init = [[flat_h[s * L + l] for l in range(L)] for s in range(5)]
            if flags2 & FLAG2_POS_EMB:
                pos_lut = [to_i8(data[pos + i]) for i in range(16)]
                pos += 16
                col_emb_packed = data[pos : pos + 12 * (D // 2)]
                pos += 12 * (D // 2)
                row_emb_packed = data[pos : pos + 4 * (D // 2)]
                pos += 4 * (D // 2)
                col_emb = unpack_lut_nibbles(col_emb_packed, 12, D, pos_lut)
                row_emb = unpack_lut_nibbles(row_emb_packed, 4, D, pos_lut)

        assert pos == total_bytes, f"Trailing bytes mismatch: pos={pos} != total={total_bytes}"

        return cls(
            L=L,
            D=D,
            D_ff=D_ff,
            V=V,
            vocab_bytes=vocab_bytes,
            sigmoid_lut=sig_lut,
            tanh_lut=tan_lut,
            exp_lut=exp_lut,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
            tok_bytes=tok_bytes,
            top_k=top_k,
            n_ffn=n_ffn,
            flags=flags,
            ver=ver,
            emb_lut=emb_lut,
            emb_packed=emb_packed,
            flags2=flags2,
            decode_cfg=decode_cfg,
            inv_norm_lut=inv_norm_lut,
            act_lut=act_lut,
            conv_w1=conv_w1,
            conv_w2=conv_w2,
            h_init_packed=h_init_packed,
            h_init=h_init,
            pos_lut=pos_lut,
            col_emb_packed=col_emb_packed,
            row_emb_packed=row_emb_packed,
            col_emb=col_emb,
            row_emb=row_emb,
            total_bytes=total_bytes,
            crc16=crc,
        )

    @classmethod
    def from_file(cls, path: Path) -> "VSSMModel":
        return cls.from_bytes(path.read_bytes())


class VMUIntegerEngine:
    """Pure-integer bit-exact LC8670 state-space inference engine (VSSM v1, v2, v3 & v4)."""

    def __init__(self, model: VSSMModel):
        self.m = model
        self.h: List[List[int]] = []
        self.rng: int = 0xACE1
        self.hist: List[int] = []
        self.col: int = 0
        self.row: int = 0
        self._step_idx: int = 0
        self.reset(0xACE1)

    def reset(self, seed: int = 0xACE1) -> None:
        self.h = [[0] * self.m.D for _ in range(self.m.L)]
        seed &= 0xFFFF
        self.rng = seed if seed != 0 else 0xACE1
        self.hist = []
        self.col = 0
        self.row = 0
        self._step_idx = 0

    def state_bytes(self) -> bytes:
        out = bytearray()
        for layer_h in self.h:
            for v in layer_h:
                out.append(v & 0xFF)
        return bytes(out)

    def state_crc16(self) -> int:
        return crc16_ccitt(self.state_bytes())

    def _advance_cursor(self, tok: int) -> None:
        if tok == NL_ID:
            self.col = 0
            if self.row < 3:
                self.row += 1
            return
        if tok < 3 or tok in (ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID):
            return
        s = self.m.token_str(tok)
        for ch in s:
            if ch == "\n":
                self.col = 0
                if self.row < 3:
                    self.row += 1
            else:
                if self.col == 12:
                    self.col = 0
                    if self.row < 3:
                        self.row += 1
                self.col += 1

    def _dot_v4_row(
        self,
        mat: MatrixType,
        row_idx: int,
        vec: Sequence[int],
        vec_sym_half: Optional[Sequence[int]],
        g_prenorm: Optional[int],
    ) -> int:
        sc = mat.row_scales[row_idx] if mat.row_scales is not None else mat.scale_u8
        sh = mat.shift_u8
        if g_prenorm is not None:
            sc, sh = fold_prenorm_scale(sc, sh, g_prenorm)
        if isinstance(mat, Int4Matrix):
            assert vec_sym_half is not None
            return scaled_dot_int4_row(mat.rows[row_idx], vec_sym_half, sc, sh, mat.bias[row_idx])
        return scaled_dot_row(mat.rows[row_idx], vec, sc, sh, mat.bias[row_idx])

    def _prenorm_g(self, vec: Sequence[int]) -> Optional[int]:
        if not (self.m.flags & FLAG_PRENORM) or self.m.inv_norm_lut is None:
            return None
        s = sum((-v if v < 0 else v) for v in vec)
        idx = s >> 5
        if idx > 255:
            idx = 255
        return self.m.inv_norm_lut[idx]

    def _forward_logits_v4(self, tok: int) -> List[int]:
        m = self.m
        # Per-subreddit learned h_init loaded on first step of sequence
        if self._step_idx == 0 and (m.flags2 & FLAG2_H_INIT) and m.h_init is not None:
            slot = sub_tok_slot(tok)
            self.h = [list(m.h_init[slot][l]) for l in range(m.L)]

        x = list(m.emb[tok])
        # Flash-fetched k=3 causal depthwise conv at Layer 0
        if (m.flags2 & FLAG2_CONV_L0) and m.conv_w1 is not None and m.conv_w2 is not None:
            if len(self.hist) >= 1:
                e1 = m.emb[self.hist[-1]]
                for k in range(m.D):
                    x[k] = clamp_i8(x[k] + mul_i8_q7(m.conv_w1[k], e1[k]))
            if len(self.hist) >= 2:
                e2 = m.emb[self.hist[-2]]
                for k in range(m.D):
                    x[k] = clamp_i8(x[k] + mul_i8_q7(m.conv_w2[k], e2[k]))

        # Update 4-token history right after conv (matches #432)
        self.hist.append(tok)
        if len(self.hist) > 4:
            self.hist.pop(0)

        # Update cursor & apply CUR_COL / CUR_ROW position embeddings
        self._advance_cursor(tok)
        if (m.flags2 & FLAG2_POS_EMB) and m.col_emb is not None and m.row_emb is not None:
            c_idx = 0 if self.col >= 12 else self.col
            r_idx = min(3, self.row + (1 if self.col >= 12 else 0))
            ce = m.col_emb[c_idx]
            re = m.row_emb[r_idx]
            for k in range(m.D):
                x[k] = clamp_i8(clamp_i8(x[k] + ce[k]) + re[k])

        self._step_idx += 1
        tmp = [0] * m.D_ff
        use_act_lut = bool(m.flags & FLAG_ACT_LUT) and (m.act_lut is not None)
        use_glu = bool(m.flags2 & FLAG2_GLU)
        use_diag = bool(m.flags2 & FLAG2_DIAG_FB)
        i4_mg = bool(m.flags & FLAG_INT4_MINGRU)
        i4_up = bool(m.flags & FLAG_INT4_FFN_UP)
        i4_dn = bool(m.flags & FLAG_INT4_FFN_DN)

        for l in range(m.L):
            lb = m.layers[l]
            hl = self.h[l]
            g_mg = self._prenorm_g(x)
            x_half = [sym_rshift1(v) for v in x] if i4_mg else None

            for i in range(m.D):
                pre_z = self._dot_v4_row(lb.w_z, i, x, x_half, g_mg)
                pre_h = self._dot_v4_row(lb.w_h, i, x, x_half, g_mg)
                if use_diag and lb.u_z is not None and lb.u_h is not None:
                    pre_z = clamp_i8(pre_z + mul_i8_q7(lb.u_z[i], hl[i]))
                    pre_h = clamp_i8(pre_h + mul_i8_q7(lb.u_h[i], hl[i]))
                z = m.sigmoid_lut[(pre_z & 0xFF) ^ 0x80]
                ht = m.tanh_lut[(pre_h & 0xFF) ^ 0x80]
                h_u = (hl[i] & 0xFF) ^ 0x80
                ht_u = (ht & 0xFF) ^ 0x80
                h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
                hl[i] = to_i8(h_new_u ^ 0x80)

            h_half = [sym_rshift1(v) for v in hl] if i4_mg else None
            for j in range(m.D):
                delta = self._dot_v4_row(lb.w_o, j, hl, h_half, None)
                x[j] = clamp_i8(x[j] + delta)

            for fi, (w_up, w_dn) in enumerate(lb.ffn_pairs):
                g_ff = self._prenorm_g(x)
                x_ff_half = [sym_rshift1(v) for v in x] if i4_up else None
                if use_glu and lb.ffn_gates is not None:
                    w_gate = lb.ffn_gates[fi]
                    for k in range(m.D_ff):
                        gv = self._dot_v4_row(w_gate, k, x, x_ff_half, g_ff)
                        ga = m.act_lut[(gv & 0xFF) ^ 0x80] if use_act_lut else (gv if gv > 0 else 0)
                        uv = self._dot_v4_row(w_up, k, x, x_ff_half, g_ff)
                        tmp[k] = mul_i8_q7(ga, uv)
                else:
                    for k in range(m.D_ff):
                        uv = self._dot_v4_row(w_up, k, x, x_ff_half, g_ff)
                        tmp[k] = m.act_lut[(uv & 0xFF) ^ 0x80] if use_act_lut else (uv if uv > 0 else 0)
                tmp_half = [sym_rshift1(v) for v in tmp] if i4_dn else None
                for j in range(m.D):
                    delta = self._dot_v4_row(w_dn, j, tmp, tmp_half, None)
                    x[j] = clamp_i8(x[j] + delta)

        g_lm = self._prenorm_g(x)
        x_lm_half = [sym_rshift1(v) for v in x] if (m.flags & FLAG_INT4_LM_HEAD) else None
        logits: List[int] = []
        for v in range(m.V):
            logits.append(self._dot_v4_row(m.lm_head, v, x, x_lm_half, g_lm))
        return logits

    def forward_logits(self, tok: int) -> List[int]:
        """Run one pure-integer SSM token step and return all V int8 logits."""
        m = self.m
        if m.ver >= 4:
            return self._forward_logits_v4(tok)

        x = list(m.emb[tok])
        tmp = [0] * m.D_ff

        for l in range(m.L):
            lb = m.layers[l]
            hl = self.h[l]

            for i in range(m.D):
                pre_z = scaled_dot_row(
                    lb.w_z.rows[i], x, lb.w_z.scale_u8, lb.w_z.shift_u8, lb.w_z.bias[i]
                )
                pre_h = scaled_dot_row(
                    lb.w_h.rows[i], x, lb.w_h.scale_u8, lb.w_h.shift_u8, lb.w_h.bias[i]
                )
                z = m.sigmoid_lut[(pre_z & 0xFF) ^ 0x80]
                ht = m.tanh_lut[(pre_h & 0xFF) ^ 0x80]
                h_u = (hl[i] & 0xFF) ^ 0x80
                ht_u = (ht & 0xFF) ^ 0x80
                h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
                hl[i] = to_i8(h_new_u ^ 0x80)

            for j in range(m.D):
                delta = scaled_dot_row(
                    lb.w_o.rows[j], hl, lb.w_o.scale_u8, lb.w_o.shift_u8, lb.w_o.bias[j]
                )
                x[j] = clamp_i8(x[j] + delta)

            for w_up, w_dn in lb.ffn_pairs:
                for k in range(m.D_ff):
                    v = scaled_dot_row(w_up.rows[k], x, w_up.scale_u8, w_up.shift_u8, w_up.bias[k])
                    tmp[k] = v if v > 0 else 0
                for j in range(m.D):
                    delta = scaled_dot_row(w_dn.rows[j], tmp, w_dn.scale_u8, w_dn.shift_u8, w_dn.bias[j])
                    x[j] = clamp_i8(x[j] + delta)

        logits: List[int] = []
        lm = m.lm_head
        if m.flags & FLAG_INT4_LM_HEAD:
            # Arithmetic right shift by 1 (two's complement x >> 1 -> [-64..+63])
            x_s7 = [v >> 1 for v in x]
            for v in range(m.V):
                logits.append(scaled_dot_int4_row(lm.rows[v], x_s7, lm.scale_u8, lm.shift_u8, lm.bias[v]))
        else:
            for v in range(m.V):
                logits.append(scaled_dot_row(lm.rows[v], x, lm.scale_u8, lm.shift_u8, lm.bias[v]))
        return logits

    def sample_from_logits(self, logits: Sequence[int], temp_mul: int) -> Tuple[int, List[Tuple[int, int]]]:
        m = self.m
        K = m.top_k
        top_tok = [0] * K
        top_val = [-128] * K
        decode_cfg = m.decode_cfg if m.ver >= 4 else 0
        wrap_guard = bool(decode_cfg & DECODE_WRAP_GUARD)
        use_rep_pen = bool(decode_cfg & DECODE_REP_PEN)
        rep_pen = (decode_cfg & 0xFC) if (decode_cfg & 0xFC) else 24

        for v, raw_logit in enumerate(logits):
            logit = raw_logit
            if wrap_guard:
                if v == 1:
                    pass  # <EOS> always allowed
                elif v == 0 or (4 <= v <= 7):
                    continue  # disallow <ANY>/<SUB>
                elif v == 2:  # '\n': no blank line at col 0, no 5th line at row 3
                    if self.col == 0 or self.row >= 3:
                        continue
                elif v == 3:  # ' ': no leading space, no col-12 wrap
                    if self.col == 0 or self.col >= 12:
                        continue
                else:  # v >= 8: disallow empty, leading space at col 0, or col+len > 12
                    p = m.token_str(v)
                    if len(p) == 0 or (self.col == 0 and p[0] == " ") or (self.col + len(p) > 12):
                        continue
            if use_rep_pen and v >= 52 and (v in self.hist):
                logit = clamp_i8(logit - rep_pen)
            if logit > top_val[K - 1]:
                for k in range(K):
                    if logit > top_val[k]:
                        for s in range(K - 1, k, -1):
                            top_tok[s] = top_tok[s - 1]
                            top_val[s] = top_val[s - 1]
                        top_tok[k] = v
                        top_val[k] = logit
                        break

        topk = list(zip(top_tok, top_val))
        if temp_mul == 0:
            return top_tok[0], topk

        if self.rng == 0:
            self.rng = 0xACE1
        self.rng = ((self.rng >> 1) ^ (0xB400 if (self.rng & 1) else 0)) & 0xFFFF

        w = [0] * K
        total = 0
        for k in range(K):
            if top_val[k] == -128:
                wk = 0
            else:
                diff = (top_val[0] - top_val[k]) * temp_mul
                if diff > 255:
                    diff = 255
                wk = m.exp_lut[diff]
            w[k] = wk
            total += wk

        thresh = ((self.rng & 0xFF) * total) >> 8
        cum = 0
        chosen = top_tok[0]
        for k in range(K):
            cum += w[k]
            if cum > thresh:
                chosen = top_tok[k]
                break
        return chosen, topk

    def step(self, tok: int, temp_mul: int = 2) -> Tuple[int, List[Tuple[int, int]]]:
        logits = self.forward_logits(tok)
        return self.sample_from_logits(logits, temp_mul)

    def generate(
        self,
        seed: int = 0xACE1,
        temp_mul: int = 2,
        start_tok: int = BOS_ID,
        max_chars: int = 48,
        max_steps: int = 48,
        prompt_tokens: Sequence[int] = (),
        trace: bool = False,
    ) -> Dict[str, object]:
        self.reset(seed)
        tok = start_tok
        out_tokens: List[int] = []
        out_chars: List[str] = []
        step_trace: List[Dict[str, object]] = []

        for ptok in prompt_tokens:
            _ = self.forward_logits(tok)
            tok = ptok
            s = self.m.token_str(tok)
            for ch in s:
                if len(out_chars) < max_chars:
                    out_chars.append(ch)
            out_tokens.append(tok)

        for step_idx in range(max_steps):
            next_tok, topk = self.step(tok, temp_mul)
            if trace:
                step_trace.append(
                    {
                        "step": step_idx,
                        "in_tok": tok,
                        "out_tok": next_tok,
                        "rng_after": self.rng,
                        "state_crc16": self.state_crc16(),
                        "top4": [[t, v] for t, v in topk[:4]],
                        "topk": [[t, v] for t, v in topk],
                    }
                )
            if next_tok == EOS_ID:
                break
            out_tokens.append(next_tok)
            s = self.m.token_str(next_tok)
            for ch in s:
                if len(out_chars) >= max_chars:
                    break
                out_chars.append(ch)
            if len(out_chars) >= max_chars:
                break
            tok = next_tok

        return {
            "start_tok": start_tok,
            "seed": seed,
            "temp_mul": temp_mul,
            "tokens": out_tokens,
            "text": "".join(out_chars),
            "final_state_crc16": self.state_crc16(),
            "final_rng": self.rng,
            "trace": step_trace if trace else None,
        }


def export_pytorch_model(py_model, tokenizer: TinyBPETokenizer) -> VSSMModel:
    """Convert trained PyTorch VMUMinGRULM into bit-exact VSSMModel (v2 or v3)."""
    cfg = py_model.cfg
    sig_b, tan_b, exp_b = build_luts(top_k=cfg.top_k)

    flags = 0
    emb_lut: Optional[List[int]] = None
    emb_packed: Optional[bytes] = None
    if cfg.int4_emb:
        flags |= FLAG_INT4_EMB
        emb_lut, idx_t = py_model.export_emb_int4()
        idx_np = idx_t.numpy()
        emb_packed = pack_int4_nibbles(idx_np)
        emb_list = [[emb_lut[int(i)] for i in row] for row in idx_np]
    else:
        emb_w = py_model.emb.weight.detach().cpu().numpy()
        emb_i8 = np.clip(np.round(emb_w * 127.0), -127, 127).astype(np.int8)
        emb_list = [[int(v) for v in row] for row in emb_i8]

    def conv_ternary(lin) -> TernaryMatrix:
        w_t, b_i8, scale_u8, shift_u8 = lin.export_ternary()
        w_np = w_t.numpy()
        return TernaryMatrix(
            M=w_np.shape[0],
            K=w_np.shape[1],
            packed=pack_ternary_matrix(w_np),
            rows=[[int(v) for v in row] for row in w_np],
            bias=[int(v) for v in b_i8.numpy()],
            scale_u8=scale_u8,
            shift_u8=shift_u8,
        )

    def conv_int4(lin) -> Int4Matrix:
        w_4, b_i8, scale_u8, shift_u8 = lin.export_int4()
        w_np = w_4.numpy()
        return Int4Matrix(
            M=w_np.shape[0],
            K=w_np.shape[1],
            packed=pack_int4_signmag(w_np),
            rows=[[int(v) for v in row] for row in w_np],
            bias=[int(v) for v in b_i8.numpy()],
            scale_u8=scale_u8,
            shift_u8=shift_u8,
        )

    layers: List[LayerBlock] = []
    for lb in py_model.layers:
        ffn_pairs = [(conv_ternary(u), conv_ternary(d)) for u, d in zip(lb.ffn_ups, lb.ffn_dns)]
        layers.append(
            LayerBlock(
                w_z=conv_ternary(lb.w_z),
                w_h=conv_ternary(lb.w_h),
                w_o=conv_ternary(lb.w_o),
                ffn_pairs=ffn_pairs,
            )
        )

    if cfg.int4_lm_head:
        flags |= FLAG_INT4_LM_HEAD
        lm_head: TernaryMatrix | Int4Matrix = conv_int4(py_model.lm_head)
    else:
        lm_head = conv_ternary(py_model.lm_head)

    vssm = VSSMModel(
        L=cfg.n_layers,
        D=cfg.d_model,
        D_ff=cfg.d_ff,
        V=cfg.vocab_size,
        vocab_bytes=tokenizer.pack_vocab_bytes(),
        sigmoid_lut=list(sig_b),
        tanh_lut=[to_i8(b) for b in tan_b],
        exp_lut=list(exp_b),
        emb=emb_list,
        layers=layers,
        lm_head=lm_head,
        tok_bytes=cfg.tok_bytes,
        top_k=cfg.top_k,
        n_ffn=cfg.n_ffn,
        flags=flags,
        ver=cfg.ver,
        emb_lut=emb_lut,
        emb_packed=emb_packed,
    )
    _ = vssm.to_bytes()
    return vssm


def export_v4_model(py_model, tokenizer: TinyBPETokenizer) -> VSSMModel:
    """Convert trained PyTorch VMUV4LM into bit-exact VSSMModel (ver=4)."""
    from model_v4 import build_act_lut, build_inv_norm_lut

    cfg = py_model.cfg
    sig_b, tan_b, exp_b = build_luts(top_k=cfg.top_k)
    inv_norm_lut = build_inv_norm_lut(cfg.d_model, cfg.prenorm_target) if cfg.use_prenorm else None
    act_lut = build_act_lut(cfg.ffn_act) if cfg.ffn_act != "relu" else None

    def conv_v4_mat(lin, ext_w=None) -> MatrixType:
        w_t, b_t, sc, sh = lin.export_matrix(ext_weight=ext_w)
        w_np = w_t.numpy()
        b_list = [int(v) for v in b_t.numpy()]
        row_scales = sc if isinstance(sc, list) else None
        scale_u8 = sc[0] if isinstance(sc, list) else int(sc)
        if lin.is_int4:
            return Int4Matrix(
                M=w_np.shape[0],
                K=w_np.shape[1],
                packed=pack_int4_signmag(w_np),
                rows=[[int(v) for v in row] for row in w_np],
                bias=b_list,
                scale_u8=scale_u8,
                shift_u8=sh,
                row_scales=row_scales,
            )
        return TernaryMatrix(
            M=w_np.shape[0],
            K=w_np.shape[1],
            packed=pack_ternary_matrix(w_np),
            rows=[[int(v) for v in row] for row in w_np],
            bias=b_list,
            scale_u8=scale_u8,
            shift_u8=sh,
            row_scales=row_scales,
        )

    lm_head = conv_v4_mat(py_model.lm_head, ext_w=py_model.shared_weight)
    emb_lut = py_model.export_emb_lut_16()

    if cfg.tied_emb_lm:
        assert isinstance(lm_head, Int4Matrix)
        emb_packed = None
        emb_list: List[List[int]] = []
        p = 0
        for _ in range(cfg.vocab_size):
            row: List[int] = []
            for _ in range(cfg.d_model // 2):
                b = lm_head.packed[p]
                p += 1
                row.append(emb_lut[b & 0x0F])
                row.append(emb_lut[(b >> 4) & 0x0F])
            emb_list.append(row)
    else:
        w = py_model.emb.weight.detach().cpu().float().numpy()
        lut_r = np.array(emb_lut, dtype=np.float32) / 127.0
        idx_np = np.abs(w[:, :, None] - lut_r[None, None, :]).argmin(axis=-1).astype(np.uint8)
        emb_packed = pack_int4_nibbles(idx_np)
        emb_list = [[emb_lut[int(i)] for i in row] for row in idx_np]

    layers: List[LayerBlock] = []
    for lb in py_model.layers:
        u_z = None
        u_h = None
        if cfg.use_diag_fb and lb.u_z is not None and lb.u_h is not None:
            u_z = [int(v) for v in np.clip(np.round(lb.u_z.detach().cpu().float().numpy() * 32.0), -127, 127)]
            u_h = [int(v) for v in np.clip(np.round(lb.u_h.detach().cpu().float().numpy() * 32.0), -127, 127)]
        ffn_gates = [conv_v4_mat(g) for g in lb.ffn_gates] if (cfg.use_glu and lb.ffn_gates is not None) else None
        ffn_pairs = [(conv_v4_mat(u), conv_v4_mat(d)) for u, d in zip(lb.ffn_ups, lb.ffn_dns)]
        layers.append(
            LayerBlock(
                w_z=conv_v4_mat(lb.w_z),
                w_h=conv_v4_mat(lb.w_h),
                w_o=conv_v4_mat(lb.w_o),
                ffn_pairs=ffn_pairs,
                u_z=u_z,
                u_h=u_h,
                ffn_gates=ffn_gates,
            )
        )

    conv_w1 = None
    conv_w2 = None
    if cfg.use_conv_l0 and py_model.conv_w1 is not None and py_model.conv_w2 is not None:
        conv_w1 = [int(v) for v in np.clip(np.round(py_model.conv_w1.detach().cpu().float().numpy() * 127.0), -127, 127)]
        conv_w2 = [int(v) for v in np.clip(np.round(py_model.conv_w2.detach().cpu().float().numpy() * 127.0), -127, 127)]

    h_init_packed = None
    h_init_list = None
    if cfg.use_h_init and py_model.h_init_table is not None:
        ht = py_model.h_init_table.detach().cpu().float().numpy()  # (5, L, D)
        lut_r = np.array(emb_lut, dtype=np.float32) / 127.0
        idx_h = np.abs(ht.reshape(5 * cfg.n_layers, cfg.d_model, 1) - lut_r[None, None, :]).argmin(axis=-1).astype(np.uint8)
        h_init_packed = pack_int4_nibbles(idx_h)
        h_init_list = [
            [[emb_lut[int(i)] for i in idx_h[s * cfg.n_layers + l]] for l in range(cfg.n_layers)]
            for s in range(5)
        ]

    pos_lut = None
    col_emb_packed = None
    row_emb_packed = None
    col_emb_list = None
    row_emb_list = None
    if cfg.use_pos_emb and py_model.pos_lut_16 is not None and py_model.col_emb is not None and py_model.row_emb is not None:
        pos_lut = [int(v) for v in np.clip(np.round(py_model.pos_lut_16.detach().cpu().float().numpy() * 127.0), -127, 127)]
        plut_r = np.array(pos_lut, dtype=np.float32) / 127.0
        cw = py_model.col_emb.detach().cpu().float().numpy()
        rw = py_model.row_emb.detach().cpu().float().numpy()
        c_idx = np.abs(cw[:, :, None] - plut_r[None, None, :]).argmin(axis=-1).astype(np.uint8)
        r_idx = np.abs(rw[:, :, None] - plut_r[None, None, :]).argmin(axis=-1).astype(np.uint8)
        col_emb_packed = pack_int4_nibbles(c_idx)
        row_emb_packed = pack_int4_nibbles(r_idx)
        col_emb_list = [[pos_lut[int(i)] for i in row] for row in c_idx]
        row_emb_list = [[pos_lut[int(i)] for i in row] for row in r_idx]

    vssm = VSSMModel(
        L=cfg.n_layers,
        D=cfg.d_model,
        D_ff=cfg.d_ff,
        V=cfg.vocab_size,
        vocab_bytes=tokenizer.pack_vocab_bytes(),
        sigmoid_lut=list(sig_b),
        tanh_lut=[to_i8(b) for b in tan_b],
        exp_lut=list(exp_b),
        emb=emb_list,
        layers=layers,
        lm_head=lm_head,
        tok_bytes=cfg.tok_bytes,
        top_k=cfg.top_k,
        n_ffn=cfg.n_ffn,
        flags=cfg.flags,
        ver=4,
        emb_lut=emb_lut,
        emb_packed=emb_packed,
        flags2=cfg.flags2,
        decode_cfg=cfg.decode_cfg,
        inv_norm_lut=inv_norm_lut,
        act_lut=act_lut,
        conv_w1=conv_w1,
        conv_w2=conv_w2,
        h_init_packed=h_init_packed,
        h_init=h_init_list,
        pos_lut=pos_lut,
        col_emb_packed=col_emb_packed,
        row_emb_packed=row_emb_packed,
        col_emb=col_emb_list,
        row_emb=row_emb_list,
    )
    _ = vssm.to_bytes()
    return vssm


def _np_scaled_matvec(W: np.ndarray, b: np.ndarray, scale_u8: int, shift_u8: int, vec: np.ndarray) -> np.ndarray:
    acc = W @ vec
    neg = acc < 0
    mag = np.where(neg, -acc, acc)
    q = (mag * scale_u8) >> shift_u8
    val = np.where(neg, -q, q)
    return np.clip(val + b, -127, 127)


def _np_mul_i8_q7(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    mag = (np.abs(a) * np.abs(b)) >> 7
    neg = (a < 0) ^ (b < 0)
    zero = (a == 0) | (b == 0)
    return np.where(zero, 0, np.where(neg, -mag, mag))


def _np_sym_rshift1(vec: np.ndarray) -> np.ndarray:
    ax = np.abs(vec) >> 1
    return np.where(vec < 0, -ax, ax)


def _np_fold_prenorm_vec(sc_arr: np.ndarray, sh_scalar: int, g_u8: int) -> Tuple[np.ndarray, np.ndarray]:
    prod = sc_arr.astype(np.int32) * int(g_u8)
    sh = np.full_like(prod, int(sh_scalar) + 6)
    for _ in range(10):
        m = (prod > 255) & (sh > 8)
        if not m.any():
            break
        prod = np.where(m, prod >> 1, prod)
        sh = np.where(m, sh - 1, sh)
    for _ in range(10):
        m = sh > 15
        if not m.any():
            break
        prod = np.where(m, prod >> 1, prod)
        sh = np.where(m, sh - 1, sh)
    return np.clip(prod, 1, 255), sh


def _np_v4_matvec(
    W: np.ndarray,
    b: np.ndarray,
    sc_arr: np.ndarray,
    sh: int,
    is_i4: bool,
    vec: np.ndarray,
    g_u8: Optional[int],
) -> np.ndarray:
    v_in = _np_sym_rshift1(vec) if is_i4 else vec
    acc = W @ v_in
    neg = acc < 0
    mag = np.where(neg, -acc, acc)
    if g_u8 is not None:
        if sc_arr.size == 1:
            esc, esh = fold_prenorm_scale(int(sc_arr[0]), sh, g_u8)
            q = (mag * esc) >> esh
        else:
            esc_v, esh_v = _np_fold_prenorm_vec(sc_arr, sh, g_u8)
            q = (mag * esc_v) >> esh_v
    else:
        if sc_arr.size == 1:
            q = (mag * int(sc_arr[0])) >> sh
        else:
            q = (mag * sc_arr) >> sh
    val = np.where(neg, -q, q)
    return np.clip(val + b, -127, 127)


def _eval_integer_perplexity_v4(
    vssm: VSSMModel,
    token_seqs: Sequence[Sequence[int]],
    total_chars: Optional[int] = None,
) -> Dict[str, float]:
    sig_lut = np.array(vssm.sigmoid_lut, dtype=np.int32)
    tan_lut = np.array(vssm.tanh_lut, dtype=np.int32)
    inv_lut = np.array(vssm.inv_norm_lut, dtype=np.int32) if vssm.inv_norm_lut is not None else None
    act_lut = np.array(vssm.act_lut, dtype=np.int32) if vssm.act_lut is not None else None
    emb = np.array(vssm.emb, dtype=np.int32)

    def pack_mat(mat: MatrixType):
        sc = np.array(mat.row_scales if mat.row_scales is not None else [mat.scale_u8], dtype=np.int32)
        return (np.array(mat.rows, dtype=np.int32), np.array(mat.bias, dtype=np.int32), sc, mat.shift_u8, isinstance(mat, Int4Matrix))

    layers_np = []
    for lb in vssm.layers:
        uz = np.array(lb.u_z, dtype=np.int32) if lb.u_z is not None else None
        uh = np.array(lb.u_h, dtype=np.int32) if lb.u_h is not None else None
        gates = [pack_mat(g) for g in lb.ffn_gates] if lb.ffn_gates is not None else None
        ffns = [(pack_mat(u), pack_mat(d)) for u, d in lb.ffn_pairs]
        layers_np.append((pack_mat(lb.w_z), pack_mat(lb.w_h), uz, uh, pack_mat(lb.w_o), gates, ffns))

    lm_np = pack_mat(vssm.lm_head)
    cw1 = np.array(vssm.conv_w1, dtype=np.int32) if vssm.conv_w1 is not None else None
    cw2 = np.array(vssm.conv_w2, dtype=np.int32) if vssm.conv_w2 is not None else None
    h_init_np = [
        [np.array(vssm.h_init[s][l], dtype=np.int32) for l in range(vssm.L)] for s in range(5)
    ] if vssm.h_init is not None else None
    col_emb_np = np.array(vssm.col_emb, dtype=np.int32) if vssm.col_emb is not None else None
    row_emb_np = np.array(vssm.row_emb, dtype=np.int32) if vssm.row_emb is not None else None

    use_prenorm = bool(vssm.flags & FLAG_PRENORM) and (inv_lut is not None)
    use_act_lut = bool(vssm.flags & FLAG_ACT_LUT) and (act_lut is not None)
    use_glu = bool(vssm.flags2 & FLAG2_GLU)
    use_conv = bool(vssm.flags2 & FLAG2_CONV_L0) and (cw1 is not None) and (cw2 is not None)
    use_diag = bool(vssm.flags2 & FLAG2_DIAG_FB)
    use_h_init = bool(vssm.flags2 & FLAG2_H_INIT) and (h_init_np is not None)
    use_pos = bool(vssm.flags2 & FLAG2_POS_EMB) and (col_emb_np is not None) and (row_emb_np is not None)

    tok_strs = [vssm.token_str(i) for i in range(vssm.V)]

    def step_v4(tok: int, state: Dict[str, object]) -> np.ndarray:
        h_list: List[np.ndarray] = state["h"]  # type: ignore[assignment]
        hist: List[int] = state["hist"]        # type: ignore[assignment]
        if state["step"] == 0 and use_h_init:
            slot = sub_tok_slot(tok)
            for l in range(vssm.L):
                h_list[l] = h_init_np[slot][l].copy()  # type: ignore[index]

        x = emb[tok].copy()
        if use_conv:
            if len(hist) >= 1:
                x = np.clip(x + _np_mul_i8_q7(cw1, emb[hist[-1]]), -127, 127)
            if len(hist) >= 2:
                x = np.clip(x + _np_mul_i8_q7(cw2, emb[hist[-2]]), -127, 127)
        hist.append(tok)
        if len(hist) > 4:
            hist.pop(0)

        col: int = state["col"]  # type: ignore[assignment]
        row: int = state["row"]  # type: ignore[assignment]
        if tok == NL_ID:
            col = 0
            if row < 3:
                row += 1
        elif tok >= 3 and tok not in (ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID):
            for ch in tok_strs[tok]:
                if ch == "\n":
                    col = 0
                    if row < 3:
                        row += 1
                else:
                    if col == 12:
                        col = 0
                        if row < 3:
                            row += 1
                    col += 1
        state["col"] = col
        state["row"] = row
        if use_pos:
            c_idx = 0 if col >= 12 else col
            r_idx = min(3, row + (1 if col >= 12 else 0))
            x = np.clip(np.clip(x + col_emb_np[c_idx], -127, 127) + row_emb_np[r_idx], -127, 127)  # type: ignore[index]
        state["step"] = int(state["step"]) + 1  # type: ignore[arg-type]

        for l_idx, (wz, wh, uz, uh, wo, gates, ffns) in enumerate(layers_np):
            hl = h_list[l_idx]
            g_mg = int(inv_lut[min(255, int(np.abs(x).sum()) >> 5)]) if use_prenorm else None  # type: ignore[index]
            pre_z = _np_v4_matvec(*wz, x, g_mg)
            pre_h = _np_v4_matvec(*wh, x, g_mg)
            if use_diag and uz is not None and uh is not None:
                pre_z = np.clip(pre_z + _np_mul_i8_q7(uz, hl), -127, 127)
                pre_h = np.clip(pre_h + _np_mul_i8_q7(uh, hl), -127, 127)
            z = sig_lut[(pre_z & 0xFF) ^ 0x80]
            ht = tan_lut[(pre_h & 0xFF) ^ 0x80]
            h_u = (hl & 0xFF) ^ 0x80
            ht_u = (ht & 0xFF) ^ 0x80
            h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
            raw = h_new_u ^ 0x80
            hl[:] = np.where(raw >= 128, raw - 256, raw)

            x = np.clip(x + _np_v4_matvec(*wo, hl, None), -127, 127)
            for fi, (wup, wdn) in enumerate(ffns):
                g_ff = int(inv_lut[min(255, int(np.abs(x).sum()) >> 5)]) if use_prenorm else None  # type: ignore[index]
                if use_glu and gates is not None:
                    gv = _np_v4_matvec(*gates[fi], x, g_ff)
                    ga = act_lut[(gv & 0xFF) ^ 0x80] if use_act_lut else np.maximum(0, gv)  # type: ignore[index]
                    uv = _np_v4_matvec(*wup, x, g_ff)
                    tmp = _np_mul_i8_q7(ga, uv)
                else:
                    uv = _np_v4_matvec(*wup, x, g_ff)
                    tmp = act_lut[(uv & 0xFF) ^ 0x80] if use_act_lut else np.maximum(0, uv)  # type: ignore[index]
                x = np.clip(x + _np_v4_matvec(*wdn, tmp, None), -127, 127)

        g_lm = int(inv_lut[min(255, int(np.abs(x).sum()) >> 5)]) if use_prenorm else None  # type: ignore[index]
        return _np_v4_matvec(*lm_np, x, g_lm)

    # Assert bit-exact equivalence against pure-Python scalar VMUIntegerEngine on first sequence
    if token_seqs:
        sc_eng = VMUIntegerEngine(vssm)
        sc_eng.reset(0xACE1)
        st_chk: Dict[str, object] = {
            "h": [np.zeros(vssm.D, dtype=np.int32) for _ in range(vssm.L)],
            "hist": [],
            "col": 0,
            "row": 0,
            "step": 0,
        }
        for tok in token_seqs[0][:8]:
            l_sc = sc_eng.forward_logits(tok)
            l_np = step_v4(tok, st_chk).tolist()
            assert l_sc == l_np, "Vectorized v4 integer eval diverged from scalar LC8670 engine!"

    total_nll = 0.0
    total_toks = 0
    for seq in token_seqs:
        st: Dict[str, object] = {
            "h": [np.zeros(vssm.D, dtype=np.int32) for _ in range(vssm.L)],
            "hist": [],
            "col": 0,
            "row": 0,
            "step": 0,
        }
        for t in range(len(seq) - 1):
            logits_i8 = step_v4(seq[t], st)
            vals = logits_i8.astype(np.float64) / 16.0
            m_val = float(vals.max())
            log_z = m_val + math.log(float(np.exp(vals - m_val).sum()))
            total_nll += log_z - float(vals[seq[t + 1]])
            total_toks += 1
    avg_nll = total_nll / max(1, total_toks)
    res: Dict[str, float] = {
        "nll": avg_nll,
        "ppl": math.exp(avg_nll),
        "tokens": total_toks,
        "total_nats": total_nll,
    }
    if total_chars is not None and total_chars > 0:
        res["bpc"] = total_nll / (math.log(2.0) * total_chars)
    return res


def eval_integer_perplexity(
    vssm: VSSMModel,
    token_seqs: Sequence[Sequence[int]],
    total_chars: Optional[int] = None,
) -> Dict[str, float]:
    """Evaluate exact bit-exact integer engine NLL, PPL, and BPC on held-out sequences."""
    if vssm.ver >= 4:
        return _eval_integer_perplexity_v4(vssm, token_seqs, total_chars=total_chars)
    sig_lut = np.array(vssm.sigmoid_lut, dtype=np.int32)
    tan_lut = np.array(vssm.tanh_lut, dtype=np.int32)
    emb = np.array(vssm.emb, dtype=np.int32)
    layers_np = []
    for lb in vssm.layers:
        ffns_np = [
            (
                (np.array(u.rows, dtype=np.int32), np.array(u.bias, dtype=np.int32), u.scale_u8, u.shift_u8),
                (np.array(d.rows, dtype=np.int32), np.array(d.bias, dtype=np.int32), d.scale_u8, d.shift_u8),
            )
            for u, d in lb.ffn_pairs
        ]
        layers_np.append(
            (
                (np.array(lb.w_z.rows, dtype=np.int32), np.array(lb.w_z.bias, dtype=np.int32), lb.w_z.scale_u8, lb.w_z.shift_u8),
                (np.array(lb.w_h.rows, dtype=np.int32), np.array(lb.w_h.bias, dtype=np.int32), lb.w_h.scale_u8, lb.w_h.shift_u8),
                (np.array(lb.w_o.rows, dtype=np.int32), np.array(lb.w_o.bias, dtype=np.int32), lb.w_o.scale_u8, lb.w_o.shift_u8),
                ffns_np,
            )
        )
    lm_np = (
        np.array(vssm.lm_head.rows, dtype=np.int32),
        np.array(vssm.lm_head.bias, dtype=np.int32),
        vssm.lm_head.scale_u8,
        vssm.lm_head.shift_u8,
    )
    use_int4_lm = bool(vssm.flags & FLAG_INT4_LM_HEAD)

    def step_np(tok: int, h_list: List[np.ndarray]) -> np.ndarray:
        x = emb[tok].copy()
        for l_idx, (wz, wh, wo, ffns_np) in enumerate(layers_np):
            hl = h_list[l_idx]
            pre_z = _np_scaled_matvec(*wz, x)
            pre_h = _np_scaled_matvec(*wh, x)
            z = sig_lut[(pre_z & 0xFF) ^ 0x80]
            ht = tan_lut[(pre_h & 0xFF) ^ 0x80]
            h_u = (hl & 0xFF) ^ 0x80
            ht_u = (ht & 0xFF) ^ 0x80
            h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
            raw = h_new_u ^ 0x80
            hl[:] = np.where(raw >= 128, raw - 256, raw)

            x = np.clip(x + _np_scaled_matvec(*wo, hl), -127, 127)
            for wup, wdn in ffns_np:
                tmp = np.maximum(0, _np_scaled_matvec(*wup, x))
                x = np.clip(x + _np_scaled_matvec(*wdn, tmp), -127, 127)
        if use_int4_lm:
            x = x >> 1
        return _np_scaled_matvec(*lm_np, x)

    # Assert bit-exact equivalence against scalar VMUIntegerEngine on first sequence
    if token_seqs:
        scalar_eng = VMUIntegerEngine(vssm)
        scalar_eng.reset(0xACE1)
        h_check = [np.zeros(vssm.D, dtype=np.int32) for _ in range(vssm.L)]
        for tok in token_seqs[0][:5]:
            l_sc = scalar_eng.forward_logits(tok)
            l_np = step_np(tok, h_check).tolist()
            assert l_sc == l_np, "Vectorized integer eval diverged from scalar LC8670 engine!"

    total_nll = 0.0
    total_toks = 0
    for seq in token_seqs:
        h_list = [np.zeros(vssm.D, dtype=np.int32) for _ in range(vssm.L)]
        for t in range(len(seq) - 1):
            logits_i8 = step_np(seq[t], h_list)
            vals = logits_i8.astype(np.float64) / 16.0
            m_val = float(vals.max())
            log_z = m_val + math.log(float(np.exp(vals - m_val).sum()))
            total_nll += log_z - float(vals[seq[t + 1]])
            total_toks += 1
    avg_nll = total_nll / max(1, total_toks)
    res: Dict[str, float] = {
        "nll": avg_nll,
        "ppl": math.exp(avg_nll),
        "tokens": total_toks,
        "total_nats": total_nll,
    }
    if total_chars is not None and total_chars > 0:
        res["bpc"] = total_nll / (math.log(2.0) * total_chars)
    return res


if __name__ == "__main__":
    import torch
    from corpus import AITA_ID, build_reddit_corpus
    from model import SSMConfig, VMUMinGRULM

    tr, _, _ = build_reddit_corpus()
    tok = TinyBPETokenizer.train([x.text for x in tr[:500]], vocab_size=448, tok_bytes=6)
    cfg = SSMConfig(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=6, top_k=12,
        quant_mode="ternary", int4_emb=True, int4_lm_head=True,
    )
    torch.manual_seed(42)
    py_m = VMUMinGRULM(cfg)
    vssm = export_pytorch_model(py_m, tok)
    raw = vssm.to_bytes()
    vssm2 = VSSMModel.from_bytes(raw)
    assert vssm2.to_bytes() == raw

    eng = VMUIntegerEngine(vssm2)
    logits_int = eng.forward_logits(AITA_ID)
    with torch.no_grad():
        logits_py, _ = py_m(torch.tensor([[AITA_ID]]))
    logits_py_i8 = torch.round(torch.clamp(logits_py[0, 0] * 16.0, -127, 127)).to(torch.int32).tolist()
    diffs = [abs(a - b) for a, b in zip(logits_int, logits_py_i8)]
    print(f"VSSM v3 binary size (V=448, n_ffn=2): {len(raw):,} bytes, CRC16=0x{vssm.crc16:04X}")
    print(f"PyTorch QAT vs Pure-Integer LC8670 logit MAE: {sum(diffs)/len(diffs):.3f} (max={max(diffs)} i8 units)")
    gen = eng.generate(seed=0x1998, temp_mul=2, start_tok=AITA_ID, max_chars=48, trace=True)
    print(f"VSSM v3 smoke test: {len(gen['tokens'])} toks, final_crc=0x{gen['final_state_crc16']:04X}")
