"""Bit-exact pure-integer Sanyo LC8670 reference engine & VCAT v1 serializer.

ZERO floating-point operations occur inside the inference step, matching the
Dreamcast VMU LC8670 assembly kernel instruction-for-instruction (see SPEC.md).
Implements VCAT v1: L=3, D=64, D_ff=48, n_ffn=2..4, V=264, M_tiles=256,
24-position INT4 LUT spatial embeddings, INT4 LUT token embeddings,
1.58-bit ternary layers, INT4 sign-mag lm_head with x>>1 pre-shift,
and 256 x 8-byte 1-bit visual tile codebook.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

MAGIC = b"VCAT"
HEADER_FMT = "<4sBBBBHHHHHHHHBBBBHH"
HEADER_SIZE = 32
assert struct.calcsize(HEADER_FMT) == HEADER_SIZE

FLAG_INT4_EMB = 0x01
FLAG_INT4_LM_HEAD = 0x02
FLAG_INT4_POS = 0x04

MAX_WEIGHTS_BYTES = 59392  # $1800..$FFFF single-bank LDC

# Coat start tokens (256..261)
COAT_ANY = 256
COAT_WHITE = 257
COAT_GINGER = 258
COAT_SILVER = 259
COAT_BLACK = 260
COAT_CALICO = 261

COAT_NAMES: Dict[int, str] = {
    COAT_ANY: "ANY",
    COAT_WHITE: "WHITE",
    COAT_GINGER: "GINGER",
    COAT_SILVER: "SILVER",
    COAT_BLACK: "BLACK",
    COAT_CALICO: "CALICO",
}


def to_i8(u: int) -> int:
    u &= 0xFF
    return u - 256 if u >= 128 else u


def clamp_i8(v: int) -> int:
    if v < -127:
        return -127
    if v > 127:
        return 127
    return v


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
    """Pack MxK values in [-7..+7] into M*(K/2) bytes, low=k+0, high=k+1."""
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


def unpack_int4_lut_table(lut: Sequence[int], packed: bytes, M: int, K: int) -> List[List[int]]:
    assert len(lut) == 16
    assert len(packed) == M * (K // 2)
    rows: List[List[int]] = []
    pos = 0
    for _ in range(M):
        row: List[int] = []
        for _ in range(K // 2):
            b = packed[pos]
            pos += 1
            row.append(lut[b & 0x0F])
            row.append(lut[(b >> 4) & 0x0F])
        rows.append(row)
    return rows


@dataclass
class TernaryMatrix:
    M: int
    K: int
    packed: bytes
    rows: List[List[int]]
    bias: List[int]
    scale_u8: int
    shift_u8: int

    def to_bytes(self) -> bytes:
        bias_bytes = bytes((b & 0xFF) for b in self.bias)
        return self.packed + bias_bytes + bytes([self.scale_u8, self.shift_u8])

    @classmethod
    def from_bytes(cls, buf: bytes, offset: int, M: int, K: int) -> Tuple["TernaryMatrix", int]:
        w_len = M * (K // 4)
        packed = buf[offset : offset + w_len]
        offset += w_len
        bias = [to_i8(buf[offset + i]) for i in range(M)]
        offset += M
        scale_u8 = buf[offset]
        shift_u8 = buf[offset + 1]
        offset += 2
        rows = unpack_ternary_matrix(packed, M, K)
        return cls(M, K, packed, rows, bias, scale_u8, shift_u8), offset


@dataclass
class Int4Matrix:
    M: int
    K: int
    packed: bytes
    rows: List[List[int]]
    bias: List[int]
    scale_u8: int
    shift_u8: int

    def to_bytes(self) -> bytes:
        bias_bytes = bytes((b & 0xFF) for b in self.bias)
        return self.packed + bias_bytes + bytes([self.scale_u8, self.shift_u8])

    @classmethod
    def from_bytes(cls, buf: bytes, offset: int, M: int, K: int) -> Tuple["Int4Matrix", int]:
        w_len = M * (K // 2)
        packed = buf[offset : offset + w_len]
        offset += w_len
        bias = [to_i8(buf[offset + i]) for i in range(M)]
        offset += M
        scale_u8 = buf[offset]
        shift_u8 = buf[offset + 1]
        offset += 2
        rows = unpack_int4_signmag(packed, M, K)
        return cls(M, K, packed, rows, bias, scale_u8, shift_u8), offset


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
    """Exact LC8670 scaled sign-mag INT4 dot product on x>>1 pre-shifted vec_s7."""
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


@dataclass
class LayerBlock:
    w_z: TernaryMatrix
    w_h: TernaryMatrix
    w_o: TernaryMatrix
    ffn_pairs: List[Tuple[TernaryMatrix, TernaryMatrix]]

    def to_bytes(self) -> bytes:
        parts = [self.w_z.to_bytes(), self.w_h.to_bytes(), self.w_o.to_bytes()]
        for w_up, w_dn in self.ffn_pairs:
            parts.append(w_up.to_bytes())
            parts.append(w_dn.to_bytes())
        return b"".join(parts)


@dataclass
class VCATModel:
    L: int
    D: int
    D_ff: int
    V: int
    M_tiles: int
    codebook_bytes: bytes                 # M_tiles * 8 bytes (row-major MSB-first, 1=dark ON)
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_lut: List[int]
    emb: List[List[int]]                  # V x D int8 (-127..127)
    pos_emb: List[List[int]]              # n_pos x D int8 (-127..127)
    layers: List[LayerBlock]
    lm_head: Int4Matrix | TernaryMatrix   # M_tiles x D
    top_k: int = 12
    n_pos: int = 24
    n_ffn: int = 3
    flags: int = FLAG_INT4_EMB | FLAG_INT4_LM_HEAD | FLAG_INT4_POS
    ver: int = 1
    emb_lut: Optional[List[int]] = None
    emb_packed: Optional[bytes] = None
    pos_lut: Optional[List[int]] = None
    pos_packed: Optional[bytes] = None
    total_bytes: int = 0
    crc16: int = 0

    def render_lcd_bytes(self, tiles: Sequence[int]) -> bytes:
        """Render 24 tiles (6x4 grid of 8x8) into canonical 192-byte row-major LCD."""
        assert len(tiles) == self.n_pos == 24
        fb = bytearray(192)
        cb = self.codebook_bytes
        for p, tok in enumerate(tiles):
            assert 0 <= tok < self.M_tiles
            tile_row = p // 6
            col = p % 6
            tbase = tok * 8
            for r in range(8):
                y = tile_row * 8 + r
                fb[y * 6 + col] = cb[tbase + r]
        return bytes(fb)

    def render_pixels(self, tiles: Sequence[int]) -> np.ndarray:
        """Return (32, 48) uint8 binary array (1=dark ON, 0=light olive OFF)."""
        fb = self.render_lcd_bytes(tiles)
        arr = np.unpackbits(np.frombuffer(fb, dtype=np.uint8)).reshape(32, 48)
        return arr

    def to_bytes(self) -> bytes:
        assert 1 <= self.L <= 3 and self.D % 4 == 0 and self.D_ff % 4 == 0
        b1_layers = min(2, self.L)
        assert (b1_layers + 1) * self.D + self.D_ff <= 240, "Exceeds Bank 1 240B limit!"
        if self.L == 3:
            assert self.D <= 64, "Layer 2 h[2] exceeds Bank 0 64B slot!"
        assert len(self.codebook_bytes) == self.M_tiles * 8

        luts_b = (
            bytes(self.sigmoid_lut)
            + bytes((v & 0xFF) for v in self.tanh_lut)
            + bytes(self.exp_lut)
        )
        assert len(luts_b) == 768

        if self.flags & FLAG_INT4_EMB:
            assert self.emb_lut is not None and len(self.emb_lut) == 16
            assert self.emb_packed is not None and len(self.emb_packed) == self.V * (self.D // 2)
            emb_b = bytes((v & 0xFF) for v in self.emb_lut) + self.emb_packed
        else:
            emb_b = bytes((clamp_i8(v) & 0xFF) for row in self.emb for v in row)

        if self.flags & FLAG_INT4_POS:
            assert self.pos_lut is not None and len(self.pos_lut) == 16
            assert self.pos_packed is not None and len(self.pos_packed) == self.n_pos * (self.D // 2)
            pos_b = bytes((v & 0xFF) for v in self.pos_lut) + self.pos_packed
        else:
            pos_b = b""

        layers_b = b"".join(layer.to_bytes() for layer in self.layers)
        lm_b = self.lm_head.to_bytes()

        off_codebook = HEADER_SIZE
        off_luts = off_codebook + len(self.codebook_bytes)
        off_emb = off_luts + len(luts_b)
        off_pos = off_emb + len(emb_b)
        off_layers = off_pos + len(pos_b)
        off_lm_head = off_layers + len(layers_b)
        total_bytes = off_lm_head + len(lm_b)
        assert total_bytes <= MAX_WEIGHTS_BYTES, (
            f"Exceeds single-bank LDC budget ({MAX_WEIGHTS_BYTES}B): {total_bytes}B"
        )

        body = self.codebook_bytes + luts_b + emb_b + pos_b + layers_b + lm_b

        def pack_hdr(crc_val: int) -> bytes:
            return struct.pack(
                HEADER_FMT,
                MAGIC,
                self.ver,
                self.L,
                self.D,
                self.D_ff,
                self.V,
                off_codebook,
                off_luts,
                off_emb,
                off_layers,
                off_lm_head,
                total_bytes,
                crc_val,
                self.top_k,
                self.n_pos,
                self.n_ffn,
                self.flags,
                off_pos,
                self.M_tiles,
            )

        crc = crc16_ccitt(pack_hdr(0) + body)
        self.total_bytes = total_bytes
        self.crc16 = crc
        return pack_hdr(crc) + body

    @classmethod
    def from_bytes(cls, data: bytes) -> "VCATModel":
        assert len(data) >= HEADER_SIZE
        (
            magic,
            ver,
            L,
            D,
            D_ff,
            V,
            off_codebook,
            off_luts,
            off_emb,
            off_layers,
            off_lm_head,
            total_bytes,
            crc,
            top_k,
            n_pos,
            n_ffn,
            flags,
            off_pos,
            M_tiles,
        ) = struct.unpack(HEADER_FMT, data[:HEADER_SIZE])

        assert magic == MAGIC, f"Bad magic: {magic!r}"
        assert ver == 1, f"Bad version: {ver}"
        assert len(data) == total_bytes, f"Length mismatch: {len(data)} != {total_bytes}"

        check_buf = bytearray(data)
        check_buf[0x16] = 0
        check_buf[0x17] = 0
        calc_crc = crc16_ccitt(bytes(check_buf))
        assert calc_crc == crc, f"CRC mismatch: calc=0x{calc_crc:04X} vs hdr=0x{crc:04X}"

        codebook_bytes = data[off_codebook : off_codebook + M_tiles * 8]
        sig_lut = list(data[off_luts : off_luts + 256])
        tan_lut = [to_i8(b) for b in data[off_luts + 256 : off_luts + 512]]
        exp_lut = list(data[off_luts + 512 : off_luts + 768])

        emb_lut: Optional[List[int]] = None
        emb_packed: Optional[bytes] = None
        if flags & FLAG_INT4_EMB:
            emb_lut = [to_i8(b) for b in data[off_emb : off_emb + 16]]
            emb_packed = data[off_emb + 16 : off_emb + 16 + V * (D // 2)]
            emb = unpack_int4_lut_table(emb_lut, emb_packed, V, D)
        else:
            emb = [
                [to_i8(data[off_emb + r * D + c]) for c in range(D)]
                for r in range(V)
            ]

        pos_lut: Optional[List[int]] = None
        pos_packed: Optional[bytes] = None
        if flags & FLAG_INT4_POS:
            pos_lut = [to_i8(b) for b in data[off_pos : off_pos + 16]]
            pos_packed = data[off_pos + 16 : off_pos + 16 + n_pos * (D // 2)]
            pos_emb = unpack_int4_lut_table(pos_lut, pos_packed, n_pos, D)
        else:
            pos_emb = [[0] * D for _ in range(n_pos)]

        layers: List[LayerBlock] = []
        pos = off_layers
        for _ in range(L):
            w_z, pos = TernaryMatrix.from_bytes(data, pos, D, D)
            w_h, pos = TernaryMatrix.from_bytes(data, pos, D, D)
            w_o, pos = TernaryMatrix.from_bytes(data, pos, D, D)
            ffn_pairs: List[Tuple[TernaryMatrix, TernaryMatrix]] = []
            for _ in range(n_ffn):
                w_up, pos = TernaryMatrix.from_bytes(data, pos, D_ff, D)
                w_dn, pos = TernaryMatrix.from_bytes(data, pos, D, D_ff)
                ffn_pairs.append((w_up, w_dn))
            layers.append(LayerBlock(w_z, w_h, w_o, ffn_pairs))
        assert pos == off_lm_head

        if flags & FLAG_INT4_LM_HEAD:
            lm_head, pos = Int4Matrix.from_bytes(data, off_lm_head, M_tiles, D)
        else:
            lm_head, pos = TernaryMatrix.from_bytes(data, off_lm_head, M_tiles, D)
        assert pos == total_bytes

        return cls(
            L=L,
            D=D,
            D_ff=D_ff,
            V=V,
            M_tiles=M_tiles,
            codebook_bytes=codebook_bytes,
            sigmoid_lut=sig_lut,
            tanh_lut=tan_lut,
            exp_lut=exp_lut,
            emb=emb,
            pos_emb=pos_emb,
            layers=layers,
            lm_head=lm_head,
            top_k=top_k,
            n_pos=n_pos,
            n_ffn=n_ffn,
            flags=flags,
            ver=ver,
            emb_lut=emb_lut,
            emb_packed=emb_packed,
            pos_lut=pos_lut,
            pos_packed=pos_packed,
            total_bytes=total_bytes,
            crc16=crc,
        )

    @classmethod
    def from_file(cls, path: Path) -> "VCATModel":
        return cls.from_bytes(path.read_bytes())


class VCATIntegerEngine:
    """Pure-integer bit-exact LC8670 visual MinGRU inference engine (VCAT v1)."""

    def __init__(self, model: VCATModel):
        self.m = model
        self.h: List[List[int]] = []
        self.rng: int = 0xACE1
        self.reset(0xACE1)

    def reset(self, seed: int = 0xACE1) -> None:
        self.h = [[0] * self.m.D for _ in range(self.m.L)]
        seed &= 0xFFFF
        self.rng = seed if seed != 0 else 0xACE1

    def state_bytes(self) -> bytes:
        out = bytearray()
        for layer_h in self.h:
            for v in layer_h:
                out.append(v & 0xFF)
        return bytes(out)

    def state_crc16(self) -> int:
        return crc16_ccitt(self.state_bytes())

    def forward_logits(self, tok: int, pos_idx: int) -> List[int]:
        """Run one pure-integer MinGRU+FFN step at tile pos_idx (0..23) -> M_tiles int8 logits."""
        m = self.m
        if m.flags & FLAG_INT4_POS:
            e = m.emb[tok]
            pe = m.pos_emb[pos_idx]
            x = [clamp_i8(e[k] + pe[k]) for k in range(m.D)]
        else:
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
            x_s7 = [v >> 1 for v in x]
            for v in range(m.M_tiles):
                logits.append(scaled_dot_int4_row(lm.rows[v], x_s7, lm.scale_u8, lm.shift_u8, lm.bias[v]))
        else:
            for v in range(m.M_tiles):
                logits.append(scaled_dot_row(lm.rows[v], x, lm.scale_u8, lm.shift_u8, lm.bias[v]))
        return logits

    def sample_from_logits(self, logits: Sequence[int], temp_mul: int) -> Tuple[int, List[Tuple[int, int]]]:
        K = self.m.top_k
        top_tok = [0] * K
        top_val = [-128] * K
        for v, logit in enumerate(logits):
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
            diff = (top_val[0] - top_val[k]) * temp_mul
            if diff > 255:
                diff = 255
            wk = self.m.exp_lut[diff]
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

    def generate(
        self,
        seed: int = 0x1998,
        temp_mul: int = 2,
        start_tok: int = COAT_ANY,
        trace: bool = False,
    ) -> Dict[str, object]:
        self.reset(seed)
        tok = start_tok
        tiles: List[int] = []
        step_trace: List[Dict[str, object]] = []

        for p in range(self.m.n_pos):
            logits = self.forward_logits(tok, p)
            next_tok, topk = self.sample_from_logits(logits, temp_mul)
            tiles.append(next_tok)
            if trace:
                step_trace.append(
                    {
                        "pos": p,
                        "in_tok": tok,
                        "out_tok": next_tok,
                        "rng_after": self.rng,
                        "state_crc16": self.state_crc16(),
                        "top12": [[t, v] for t, v in topk],
                    }
                )
            tok = next_tok

        lcd_bytes = self.m.render_lcd_bytes(tiles)
        lcd_sha256 = hashlib.sha256(lcd_bytes).hexdigest()
        return {
            "start_tok": start_tok,
            "coat": COAT_NAMES.get(start_tok, str(start_tok)),
            "seed": seed,
            "temp_mul": temp_mul,
            "tiles": tiles,
            "final_state_crc16": self.state_crc16(),
            "final_rng": self.rng,
            "lcd_sha256": lcd_sha256,
            "trace": step_trace if trace else None,
        }


def make_synthetic_vcat(n_ffn: int = 3, seed: int = 1998) -> VCATModel:
    """Create a deterministic synthetic VCAT v1 model for early LC8670 ROM bringup."""
    rng = np.random.default_rng(seed)
    L, D, D_ff, V, M_tiles, n_pos, top_k = 3, 64, 48, 264, 256, 24, 12
    sig_b, tan_b, exp_b = build_luts(top_k=top_k)

    # Distinct recognizable 8x8 test patterns for codebook
    cb = bytearray(M_tiles * 8)
    for t in range(M_tiles):
        for r in range(8):
            cb[t * 8 + r] = ((t * 37 + r * 29 + (t >> 3)) & 0xFF)
    cb[0:8] = bytes([0x00] * 8)
    cb[8:16] = bytes([0xFF] * 8)
    cb[16:24] = bytes([0xAA, 0x55, 0xAA, 0x55, 0xAA, 0x55, 0xAA, 0x55])

    emb_lut = [-105, -90, -75, -60, -45, -30, -15, 0, 15, 30, 45, 60, 75, 90, 105, 120]
    pos_lut = [-60, -52, -44, -36, -28, -20, -12, 0, 12, 20, 28, 36, 44, 52, 60, 68]
    emb_idx = rng.integers(0, 16, size=(V, D), dtype=np.uint8)
    pos_idx = rng.integers(0, 16, size=(n_pos, D), dtype=np.uint8)
    emb_packed = pack_int4_nibbles(emb_idx)
    pos_packed = pack_int4_nibbles(pos_idx)
    emb = [[emb_lut[int(i)] for i in row] for row in emb_idx]
    pos_emb = [[pos_lut[int(i)] for i in row] for row in pos_idx]

    def rand_tern(M: int, K: int, scale: int, shift: int) -> TernaryMatrix:
        w = rng.choice([-1, 0, 1], size=(M, K), p=[0.3, 0.4, 0.3]).astype(np.int8)
        b = rng.integers(-20, 21, size=(M,), dtype=np.int8)
        return TernaryMatrix(
            M=M,
            K=K,
            packed=pack_ternary_matrix(w),
            rows=[[int(v) for v in row] for row in w],
            bias=[int(v) for v in b],
            scale_u8=scale,
            shift_u8=shift,
        )

    layers: List[LayerBlock] = []
    for _ in range(L):
        ffn_pairs = [
            (rand_tern(D_ff, D, 32, 10), rand_tern(D, D_ff, 36, 10))
            for _ in range(n_ffn)
        ]
        layers.append(
            LayerBlock(
                w_z=rand_tern(D, D, 28, 10),
                w_h=rand_tern(D, D, 28, 10),
                w_o=rand_tern(D, D, 32, 10),
                ffn_pairs=ffn_pairs,
            )
        )

    w_lm = rng.integers(-7, 8, size=(M_tiles, D), dtype=np.int8)
    b_lm = rng.integers(-16, 17, size=(M_tiles,), dtype=np.int8)
    lm_head = Int4Matrix(
        M=M_tiles,
        K=D,
        packed=pack_int4_signmag(w_lm),
        rows=[[int(v) for v in row] for row in w_lm],
        bias=[int(v) for v in b_lm],
        scale_u8=24,
        shift_u8=11,
    )

    return VCATModel(
        L=L,
        D=D,
        D_ff=D_ff,
        V=V,
        M_tiles=M_tiles,
        codebook_bytes=bytes(cb),
        sigmoid_lut=list(sig_b),
        tanh_lut=list(to_i8(b) for b in tan_b),
        exp_lut=list(exp_b),
        emb=emb,
        pos_emb=pos_emb,
        layers=layers,
        lm_head=lm_head,
        top_k=top_k,
        n_pos=n_pos,
        n_ffn=n_ffn,
        flags=FLAG_INT4_EMB | FLAG_INT4_LM_HEAD | FLAG_INT4_POS,
        ver=1,
        emb_lut=emb_lut,
        emb_packed=emb_packed,
        pos_lut=pos_lut,
        pos_packed=pos_packed,
    )


def build_golden_tests(model: VCATModel, cases_spec: Sequence[Tuple[int, int, int]]) -> Dict[str, object]:
    """Generate traced golden test cases for bit-exact LC8670 ROM verification."""
    eng = VCATIntegerEngine(model)
    cases = []
    for seed, temp_mul, start_tok in cases_spec:
        res = eng.generate(seed=seed, temp_mul=temp_mul, start_tok=start_tok, trace=True)
        cases.append(res)
    return {
        "format": "VCAT",
        "ver": model.ver,
        "L": model.L,
        "D": model.D,
        "D_ff": model.D_ff,
        "n_ffn": model.n_ffn,
        "V": model.V,
        "M_tiles": model.M_tiles,
        "n_pos": model.n_pos,
        "top_k": model.top_k,
        "flags": model.flags,
        "total_bytes": model.total_bytes,
        "crc16": model.crc16,
        "cases": cases,
    }


def export_pytorch_vcat(py_model, codebook_bytes: bytes) -> VCATModel:
    """Convert trained PyTorch VCATMinGRU into bit-exact VCATModel."""
    cfg = py_model.cfg
    sig_b, tan_b, exp_b = build_luts(top_k=cfg.top_k)

    emb_lut, emb_idx_t = py_model.export_emb_int4()
    emb_idx_np = emb_idx_t.numpy()
    emb_packed = pack_int4_nibbles(emb_idx_np)
    emb_list = [[emb_lut[int(i)] for i in row] for row in emb_idx_np]

    pos_lut, pos_idx_t = py_model.export_pos_int4()
    pos_idx_np = pos_idx_t.numpy()
    pos_packed = pack_int4_nibbles(pos_idx_np)
    pos_list = [[pos_lut[int(i)] for i in row] for row in pos_idx_np]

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

    lm_head = conv_int4(py_model.lm_head)

    vcat = VCATModel(
        L=cfg.n_layers,
        D=cfg.d_model,
        D_ff=cfg.d_ff,
        V=cfg.vocab_size,
        M_tiles=cfg.m_tiles,
        codebook_bytes=codebook_bytes,
        sigmoid_lut=list(sig_b),
        tanh_lut=[to_i8(b) for b in tan_b],
        exp_lut=list(exp_b),
        emb=emb_list,
        pos_emb=pos_list,
        layers=layers,
        lm_head=lm_head,
        top_k=cfg.top_k,
        n_pos=cfg.n_pos,
        n_ffn=cfg.n_ffn,
        flags=FLAG_INT4_EMB | FLAG_INT4_LM_HEAD | FLAG_INT4_POS,
        ver=1,
        emb_lut=emb_lut,
        emb_packed=emb_packed,
        pos_lut=pos_lut,
        pos_packed=pos_packed,
    )
    _ = vcat.to_bytes()
    return vcat


def eval_integer_nll(model: VCATModel, tile_seqs: np.ndarray, start_toks: np.ndarray) -> Dict[str, float]:
    """Evaluate exact pure-integer NLL / BPT on held-out tile sequences (N, 24).

    Note: Uses softmax(logits_i8 / 16.0) matching LOGIT_SCALE = 16.0 (Q3.4).
    """
    eng = VCATIntegerEngine(model)
    total_nats = 0.0
    total_toks = 0
    for i in range(len(tile_seqs)):
        eng.reset(0xACE1)
        tok = int(start_toks[i])
        seq = tile_seqs[i]
        for p in range(model.n_pos):
            logits = eng.forward_logits(tok, p)
            arr = np.array(logits, dtype=np.float64) / 16.0
            arr -= arr.max()
            log_probs = arr - np.log(np.exp(arr).sum())
            tgt = int(seq[p])
            total_nats -= float(log_probs[tgt])
            total_toks += 1
            tok = tgt
    nll = total_nats / max(1, total_toks)
    return {
        "nll": nll,
        "bpt": nll / math.log(2.0),
        "ppl": math.exp(nll),
        "tokens": total_toks,
    }


if __name__ == "__main__":
    out_dir = Path(__file__).resolve().parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    m = make_synthetic_vcat(n_ffn=3, seed=1998)
    blob = m.to_bytes()
    # Verify round-trip
    m2 = VCATModel.from_bytes(blob)
    assert m2.to_bytes() == blob
    syn_path = out_dir / "synthetic_vcat.bin"
    syn_path.write_bytes(blob)

    cases_spec = [
        (0x1998, 2, COAT_ANY),
        (0x1998, 0, COAT_WHITE),
        (0x4C3C, 4, COAT_GINGER),
        (0x352F, 1, COAT_BLACK),
        (0x0000, 2, COAT_CALICO),
    ]
    golden = build_golden_tests(m2, cases_spec)
    g_path = out_dir / "synthetic_golden.json"
    g_path.write_text(json.dumps(golden, indent=2) + "\n")
    print(
        f"Wrote {syn_path} ({m.total_bytes:,} B, CRC16=0x{m.crc16:04X}) "
        f"and {g_path} ({len(cases_spec)} cases)"
    )
