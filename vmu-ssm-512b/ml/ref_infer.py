"""Bit-exact pure-integer Sanyo LC8670 reference engine & VSSM v2 serializer.

ZERO floating-point operations occur inside the inference step, matching the
Dreamcast VMU LC8670 assembly kernel instruction-for-instruction (see SPEC.md).
Supports VSSM v2 (L<=3, D=64, D_ff=48, V<=255, tok_bytes=6, top_k=12) and
remains backward-compatible with VSSM v1 headers.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

from corpus import BOS_ID, EOS_ID, MAX_TOK_BYTES, TinyBPETokenizer

MAGIC = b"VSSM"
VERSION = 2
HEADER_FMT = "<4sBBBBBBHHHHHHHB7s"
HEADER_SIZE = struct.calcsize(HEADER_FMT)
assert HEADER_SIZE == 32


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
    """Standard CRC-16/CCITT (poly 0x1021, init 0x0000)."""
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
    """Generate the three 256-byte LUTs embedded in ssm_weights.bin.

    For VSSM v2 (top_k=12): EXP_LUT[d] = round(21 * exp(-d / 16.0)) (0..21 -> sum <= 252).
    For VSSM v1 (top_k=4):  EXP_LUT[d] = round(255 * exp(-d / 16.0)) >> 2 (0..63 -> sum <= 252).
    """
    sig = bytearray(256)
    tan = bytearray(256)
    exp = bytearray(256)
    max_w = 252 // max(1, top_k)  # 21 for top_k=12, 31 for top_k=8, 63 for top_k=4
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
    """Pack MxK matrix of {-1, 0, +1} into M*(K/4) bytes, 4 trits/byte LSB-first."""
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
    """Unpack M*(K/4) bytes into M lists of K trits in {-1, 0, +1}."""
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
        mag = -acc
        q = (mag * scale_u8) >> shift_u8
        val = -q
    else:
        q = (acc * scale_u8) >> shift_u8
        val = q
    return clamp_i8(val + bias_i8)


@dataclass
class LayerBlock:
    w_z: TernaryMatrix
    w_h: TernaryMatrix
    w_o: TernaryMatrix
    w_up: TernaryMatrix
    w_dn: TernaryMatrix

    def to_bytes(self) -> bytes:
        return (
            self.w_z.to_bytes()
            + self.w_h.to_bytes()
            + self.w_o.to_bytes()
            + self.w_up.to_bytes()
            + self.w_dn.to_bytes()
        )


@dataclass
class VSSMModel:
    L: int
    D: int
    D_ff: int
    V: int
    vocab_bytes: bytes         # V * tok_bytes bytes
    sigmoid_lut: List[int]     # 256 uint8 (0..255)
    tanh_lut: List[int]        # 256 int8 (-127..127)
    exp_lut: List[int]         # 256 uint8
    emb: List[List[int]]       # V x D int8 (-127..127)
    layers: List[LayerBlock]
    lm_head: TernaryMatrix
    tok_bytes: int = MAX_TOK_BYTES
    top_k: int = 12
    ver: int = VERSION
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
        assert 1 <= self.L <= 3 and self.D % 4 == 0 and self.D_ff % 4 == 0 and self.V <= 255
        b1_layers = min(2, self.L)
        assert (b1_layers + 1) * self.D + self.D_ff <= 240, "Exceeds Bank 1 240B vector limit!"
        if self.L == 3:
            assert self.D <= 64, "Layer 2 h[2] exceeds Bank 0 64B slot!"

        sig_b = bytes(self.sigmoid_lut)
        tan_b = bytes((v & 0xFF) for v in self.tanh_lut)
        exp_b = bytes(self.exp_lut)
        luts_b = sig_b + tan_b + exp_b
        assert len(luts_b) == 768

        emb_b = bytearray(self.V * self.D)
        p = 0
        for r in range(self.V):
            for c in range(self.D):
                emb_b[p] = clamp_i8(self.emb[r][c]) & 0xFF
                p += 1

        layers_b = b"".join(layer.to_bytes() for layer in self.layers)
        lm_b = self.lm_head.to_bytes()

        off_vocab = HEADER_SIZE
        off_luts = off_vocab + len(self.vocab_bytes)
        off_emb = off_luts + len(luts_b)
        off_layers = off_emb + len(emb_b)
        off_lm_head = off_layers + len(layers_b)
        total_bytes = off_lm_head + len(lm_b)
        assert total_bytes <= 57344, f"Exceeds 56 KB single-bank budget: {total_bytes}B"

        header_zero_crc = struct.pack(
            HEADER_FMT,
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
            0,
            self.top_k,
            b"\x00" * 7,
        )
        body = self.vocab_bytes + luts_b + bytes(emb_b) + layers_b + lm_b
        crc = crc16_ccitt(header_zero_crc + body)
        header = struct.pack(
            HEADER_FMT,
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
            crc,
            self.top_k,
            b"\x00" * 7,
        )
        self.total_bytes = total_bytes
        self.crc16 = crc
        return header + body

    @classmethod
    def from_bytes(cls, data: bytes) -> "VSSMModel":
        assert len(data) >= HEADER_SIZE
        (
            magic,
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
        ) = struct.unpack(HEADER_FMT, data[:HEADER_SIZE])

        assert magic == MAGIC, f"Bad magic: {magic!r}"
        assert ver in (1, 2), f"Bad version: {ver}"
        tok_bytes = tok_bytes_hdr if tok_bytes_hdr != 0 else 4
        top_k = top_k_hdr if top_k_hdr != 0 else 4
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

        emb: List[List[int]] = []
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
            w_up, pos = TernaryMatrix.from_bytes(data, pos, D_ff, D)
            w_dn, pos = TernaryMatrix.from_bytes(data, pos, D, D_ff)
            layers.append(LayerBlock(w_z, w_h, w_o, w_up, w_dn))
        assert pos == off_lm_head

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
            ver=ver,
            total_bytes=total_bytes,
            crc16=crc,
        )

    @classmethod
    def from_file(cls, path: Path) -> "VSSMModel":
        return cls.from_bytes(path.read_bytes())


class VMUIntegerEngine:
    """Pure-integer bit-exact LC8670 state-space inference engine (VSSM v1 & v2)."""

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

            # 1. MinGRU fused in-place state update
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

            # 2. Output projection + residual in-place on x
            for j in range(m.D):
                delta = scaled_dot_row(
                    lb.w_o.rows[j], hl, lb.w_o.scale_u8, lb.w_o.shift_u8, lb.w_o.bias[j]
                )
                x[j] = clamp_i8(x[j] + delta)

            # 3. ReLU FFN + residual in-place on x
            for k in range(m.D_ff):
                v = scaled_dot_row(
                    lb.w_up.rows[k], x, lb.w_up.scale_u8, lb.w_up.shift_u8, lb.w_up.bias[k]
                )
                tmp[k] = v if v > 0 else 0
            for j in range(m.D):
                delta = scaled_dot_row(
                    lb.w_dn.rows[j], tmp, lb.w_dn.scale_u8, lb.w_dn.shift_u8, lb.w_dn.bias[j]
                )
                x[j] = clamp_i8(x[j] + delta)

        # 4. LM Head logits
        logits: List[int] = []
        lm = m.lm_head
        for v in range(m.V):
            logits.append(scaled_dot_row(lm.rows[v], x, lm.scale_u8, lm.shift_u8, lm.bias[v]))
        return logits

    def sample_from_logits(self, logits: Sequence[int], temp_mul: int) -> Tuple[int, List[Tuple[int, int]]]:
        """Streaming Top-K selection + exact 16-bit Galois LFSR sampling."""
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
        """Generate a VMU text slip from start_tok + seed (and optional prompt tokens)."""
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
    """Convert trained PyTorch VMUMinGRULM into bit-exact VSSMModel (v2)."""
    cfg = py_model.cfg
    sig_b, tan_b, exp_b = build_luts(top_k=cfg.top_k)

    emb_w = py_model.emb.weight.detach().cpu().numpy()
    emb_i8 = np.clip(np.round(emb_w * 127.0), -127, 127).astype(np.int8)
    emb_list = [[int(v) for v in row] for row in emb_i8]

    def conv_lin(lin) -> TernaryMatrix:
        w_t, b_i8, scale_u8, shift_u8 = lin.export_ternary()
        w_np = w_t.numpy()
        packed = pack_ternary_matrix(w_np)
        rows = [[int(v) for v in row] for row in w_np]
        bias = [int(v) for v in b_i8.numpy()]
        return TernaryMatrix(
            M=w_np.shape[0],
            K=w_np.shape[1],
            packed=packed,
            rows=rows,
            bias=bias,
            scale_u8=scale_u8,
            shift_u8=shift_u8,
        )

    layers: List[LayerBlock] = []
    for lb in py_model.layers:
        layers.append(
            LayerBlock(
                w_z=conv_lin(lb.w_z),
                w_h=conv_lin(lb.w_h),
                w_o=conv_lin(lb.w_o),
                w_up=conv_lin(lb.w_up),
                w_dn=conv_lin(lb.w_dn),
            )
        )
    lm_head = conv_lin(py_model.lm_head)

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
        ver=VERSION,
    )
    _ = vssm.to_bytes()
    return vssm


def _np_scaled_matvec(W: np.ndarray, b: np.ndarray, scale_u8: int, shift_u8: int, vec: np.ndarray) -> np.ndarray:
    """Bit-exact NumPy int32 vectorized equivalent of scaled_dot_row."""
    acc = W @ vec
    neg = acc < 0
    mag = np.where(neg, -acc, acc)
    q = (mag * scale_u8) >> shift_u8
    val = np.where(neg, -q, q)
    return np.clip(val + b, -127, 127)


def eval_integer_perplexity(vssm: VSSMModel, token_seqs: Sequence[Sequence[int]]) -> Dict[str, float]:
    """Evaluate exact bit-exact integer engine NLL & perplexity on held-out sequences."""
    sig_lut = np.array(vssm.sigmoid_lut, dtype=np.int32)
    tan_lut = np.array(vssm.tanh_lut, dtype=np.int32)
    emb = np.array(vssm.emb, dtype=np.int32)
    layers_np = []
    for lb in vssm.layers:
        layers_np.append(
            (
                (np.array(lb.w_z.rows, dtype=np.int32), np.array(lb.w_z.bias, dtype=np.int32), lb.w_z.scale_u8, lb.w_z.shift_u8),
                (np.array(lb.w_h.rows, dtype=np.int32), np.array(lb.w_h.bias, dtype=np.int32), lb.w_h.scale_u8, lb.w_h.shift_u8),
                (np.array(lb.w_o.rows, dtype=np.int32), np.array(lb.w_o.bias, dtype=np.int32), lb.w_o.scale_u8, lb.w_o.shift_u8),
                (np.array(lb.w_up.rows, dtype=np.int32), np.array(lb.w_up.bias, dtype=np.int32), lb.w_up.scale_u8, lb.w_up.shift_u8),
                (np.array(lb.w_dn.rows, dtype=np.int32), np.array(lb.w_dn.bias, dtype=np.int32), lb.w_dn.scale_u8, lb.w_dn.shift_u8),
            )
        )
    lm_np = (
        np.array(vssm.lm_head.rows, dtype=np.int32),
        np.array(vssm.lm_head.bias, dtype=np.int32),
        vssm.lm_head.scale_u8,
        vssm.lm_head.shift_u8,
    )

    def step_np(tok: int, h_list: List[np.ndarray]) -> np.ndarray:
        x = emb[tok].copy()
        for l_idx, (wz, wh, wo, wup, wdn) in enumerate(layers_np):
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

            delta_o = _np_scaled_matvec(*wo, hl)
            x = np.clip(x + delta_o, -127, 127)
            tmp = np.maximum(0, _np_scaled_matvec(*wup, x))
            delta_ff = _np_scaled_matvec(*wdn, tmp)
            x = np.clip(x + delta_ff, -127, 127)
        return _np_scaled_matvec(*lm_np, x)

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
    return {
        "nll": avg_nll,
        "ppl": math.exp(avg_nll),
        "tokens": total_toks,
    }


if __name__ == "__main__":
    import torch
    from corpus import AITA_ID, build_reddit_corpus
    from model import SSMConfig, VMUMinGRULM

    tr, _, _ = build_reddit_corpus()
    tok = TinyBPETokenizer.train([x.text for x in tr[:500]])
    cfg = SSMConfig(n_layers=3, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="ternary")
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
    print(f"VSSM v2 binary size: {len(raw):,} bytes, CRC16=0x{vssm.crc16:04X}")
    print(f"PyTorch QAT vs Pure-Integer LC8670 logit MAE: {sum(diffs)/len(diffs):.3f} (max={max(diffs)} i8 units)")
    gen = eng.generate(seed=0x1998, temp_mul=2, start_tok=AITA_ID, max_chars=48, trace=True)
    print(f"Smoke test generated {len(gen['tokens'])} toks, final_crc=0x{gen['final_state_crc16']:04X}")
