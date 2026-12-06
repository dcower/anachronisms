"""Bit-exact pure-integer Sanyo LC8670 reference engine & VSSM v1/v2/v3 serializer.

ZERO floating-point operations occur inside the inference step, matching the
Dreamcast VMU LC8670 assembly kernel instruction-for-instruction (see SPEC.md).
Supports VSSM v3 (L<=3, D=64, D_ff=48, n_ffn=2..3, V<=512 u16, INT4 LUT emb,
INT4 sign-mag lm_head with x>>1 pre-shift) as well as VSSM v1 & v2 headers.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from corpus import BOS_ID, EOS_ID, MAX_TOK_BYTES, TinyBPETokenizer

MAGIC = b"VSSM"
HEADER_V2_FMT = "<4sBBBBBBHHHHHHHB7s"
HEADER_V3_FMT = "<4sBBBBHHHHHHHHBBBB4s"
HEADER_SIZE = 32
assert struct.calcsize(HEADER_V2_FMT) == HEADER_SIZE
assert struct.calcsize(HEADER_V3_FMT) == HEADER_SIZE

FLAG_INT4_EMB = 0x01
FLAG_INT4_LM_HEAD = 0x02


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
    rows: List[List[int]]  # unpacked ints in [-7..+7]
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


@dataclass
class LayerBlock:
    w_z: TernaryMatrix
    w_h: TernaryMatrix
    w_o: TernaryMatrix
    ffn_pairs: List[Tuple[TernaryMatrix, TernaryMatrix]]  # n_ffn sequential (W_up, W_dn)

    @property
    def w_up(self) -> TernaryMatrix:
        return self.ffn_pairs[0][0]

    @property
    def w_dn(self) -> TernaryMatrix:
        return self.ffn_pairs[0][1]

    def to_bytes(self) -> bytes:
        parts = [self.w_z.to_bytes(), self.w_h.to_bytes(), self.w_o.to_bytes()]
        for w_up, w_dn in self.ffn_pairs:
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
    lm_head: TernaryMatrix | Int4Matrix
    tok_bytes: int = MAX_TOK_BYTES
    top_k: int = 12
    n_ffn: int = 1
    flags: int = 0
    ver: int = 2
    emb_lut: Optional[List[int]] = None      # 16 x int8 when flags & FLAG_INT4_EMB
    emb_packed: Optional[bytes] = None       # V*(D/2) bytes when flags & FLAG_INT4_EMB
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
        assert 1 <= self.L <= 3 and self.D % 4 == 0 and self.D_ff % 4 == 0
        b1_layers = min(2, self.L)
        assert (b1_layers + 1) * self.D + self.D_ff <= 240, "Exceeds Bank 1 240B vector limit!"
        if self.L == 3:
            assert self.D <= 64, "Layer 2 h[2] exceeds Bank 0 64B slot!"

        sig_b = bytes(self.sigmoid_lut)
        tan_b = bytes((v & 0xFF) for v in self.tanh_lut)
        exp_b = bytes(self.exp_lut)
        luts_b = sig_b + tan_b + exp_b
        assert len(luts_b) == 768

        if self.flags & FLAG_INT4_EMB:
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

        off_vocab = HEADER_SIZE
        off_luts = off_vocab + len(self.vocab_bytes)
        off_emb = off_luts + len(luts_b)
        off_layers = off_emb + len(emb_b)
        off_lm_head = off_layers + len(layers_b)
        total_bytes = off_lm_head + len(lm_b)
        max_bytes = 59392 if self.ver >= 3 else 57344
        assert total_bytes <= max_bytes, f"Exceeds single-bank LDC budget ({max_bytes}B): {total_bytes}B"

        body = self.vocab_bytes + luts_b + emb_b + layers_b + lm_b

        if self.ver >= 3:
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
        assert ver in (1, 2, 3), f"Bad version: {ver}"

        if ver >= 3:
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
        sig_lut = list(data[off_luts : off_luts + 256])
        tan_lut = [to_i8(b) for b in data[off_luts + 256 : off_luts + 512]]
        exp_lut = list(data[off_luts + 512 : off_luts + 768])

        emb_lut: Optional[List[int]] = None
        emb_packed: Optional[bytes] = None
        emb: List[List[int]] = []
        if flags & FLAG_INT4_EMB:
            emb_lut = [to_i8(b) for b in data[off_emb : off_emb + 16]]
            emb_packed = data[off_emb + 16 : off_emb + 16 + V * (D // 2)]
            pos = 0
            for _ in range(V):
                row: List[int] = []
                for _ in range(D // 2):
                    b = emb_packed[pos]
                    pos += 1
                    row.append(emb_lut[b & 0x0F])
                    row.append(emb_lut[(b >> 4) & 0x0F])
                emb.append(row)
        else:
            pos = off_emb
            for _ in range(V):
                emb.append([to_i8(data[pos + c]) for c in range(D)])
                pos += D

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
            lm_head, pos = Int4Matrix.from_bytes(data, off_lm_head, V, D)
        else:
            lm_head, pos = TernaryMatrix.from_bytes(data, off_lm_head, V, D)
        assert pos == total_bytes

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
            total_bytes=total_bytes,
            crc16=crc,
        )

    @classmethod
    def from_file(cls, path: Path) -> "VSSMModel":
        return cls.from_bytes(path.read_bytes())


class VMUIntegerEngine:
    """Pure-integer bit-exact LC8670 state-space inference engine (VSSM v1, v2 & v3)."""

    def __init__(self, model: VSSMModel):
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

    def forward_logits(self, tok: int) -> List[int]:
        """Run one pure-integer SSM token step and return all V int8 logits."""
        m = self.m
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


def _np_scaled_matvec(W: np.ndarray, b: np.ndarray, scale_u8: int, shift_u8: int, vec: np.ndarray) -> np.ndarray:
    acc = W @ vec
    neg = acc < 0
    mag = np.where(neg, -acc, acc)
    q = (mag * scale_u8) >> shift_u8
    val = np.where(neg, -q, q)
    return np.clip(val + b, -127, 127)


def eval_integer_perplexity(
    vssm: VSSMModel,
    token_seqs: Sequence[Sequence[int]],
    total_chars: Optional[int] = None,
) -> Dict[str, float]:
    """Evaluate exact bit-exact integer engine NLL, PPL, and BPC on held-out sequences."""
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
