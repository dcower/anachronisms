"""Bit-exact verification harness for `r/VMU` (VSSM v4 & v3):
- VSSM v4: L<=3 (192B state across Bank 1 & Bank 0 $C0..$FF) or L=4 (256B state),
  D=64, D_ff=48, n_ffn=1..3 sequential FFN tiles, V<=512 (u16 token IDs),
  weight-tied INT4 Emb+LM, unified on-the-fly |x|>>1 INT4 MatMul, Scale-Folded
  L1 Pre-Norm, ACT_LUT / Fused GLU, Flash-fetched k=3 causal depthwise conv,
  diagonal state feedback, per-subreddit INT4 h_init, CUR_COL/CUR_ROW pos emb,
  and per-row scale_u8 on lm_head / layers.
"""

from __future__ import annotations

import argparse
import math
import random
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from build_rom import build_vms
from vmu_emu import BTN_A, VMUEmulator, calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent
SUB_START_TOKS = [4, 5, 6, 7, 0]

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


def i8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x >= 128 else x


def clamp_i7(x: int) -> int:
    return -127 if x < -127 else (127 if x > 127 else x)


def mul_i8_q7(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    q = (abs(a) * abs(b)) >> 7
    return -q if ((a < 0) ^ (b < 0)) else q


def sym_rshift1(v: int) -> int:
    return -((-v) >> 1) if v < 0 else (v >> 1)


def fold_prenorm_scale(scale_u8: int, shift_u8: int, g_u8: int) -> Tuple[int, int]:
    prod = scale_u8 * g_u8
    sh = shift_u8 + 6
    while prod > 255 and sh > 8:
        prod >>= 1
        sh -= 1
    while sh > 15:
        prod >>= 1
        sh -= 1
    return max(1, min(255, prod)), sh


def sub_tok_slot(tok: int) -> int:
    if tok in SUB_START_TOKS:
        return SUB_START_TOKS.index(tok)
    return 4


def unpack_ternary_row(buf: bytes, offset: int, k: int) -> List[int]:
    out = []
    for bi in range(k // 4):
        b = buf[offset + bi]
        for s in (0, 2, 4, 6):
            code = (b >> s) & 3
            out.append(1 if code == 1 else (-1 if code == 2 else 0))
    return out


def pack_ternary_matrix(mat: List[List[int]]) -> bytes:
    out = bytearray()
    for row in mat:
        assert len(row) % 4 == 0
        for i in range(0, len(row), 4):
            b = 0
            for j in range(4):
                v = row[i + j]
                code = 1 if v > 0 else (2 if v < 0 else 0)
                b |= code << (2 * j)
            out.append(b)
    return bytes(out)


def encode_signmag_int4(v: int) -> int:
    assert -7 <= v <= 7
    if v >= 0:
        return v & 0x07
    return 0x08 | ((-v) & 0x07)


def decode_signmag_int4(nib: int) -> int:
    mag = nib & 0x07
    if mag == 0:
        return 0
    return -mag if (nib & 0x08) else mag


def pack_int4_signmag_matrix(mat: List[List[int]]) -> bytes:
    out = bytearray()
    for row in mat:
        assert len(row) % 2 == 0
        for i in range(0, len(row), 2):
            lo = encode_signmag_int4(row[i])
            hi = encode_signmag_int4(row[i + 1])
            out.append((hi << 4) | lo)
    return bytes(out)


def unpack_int4_signmag_row(buf: bytes, offset: int, k: int) -> List[int]:
    out = []
    for bi in range(k // 2):
        b = buf[offset + bi]
        out.append(decode_signmag_int4(b & 0x0F))
        out.append(decode_signmag_int4((b >> 4) & 0x0F))
    return out


def scaled_ternary_dot(
    buf: bytes, w_off: int, x: List[int], bias: int, scale_u8: int, shift_u8: int
) -> int:
    w = unpack_ternary_row(buf, w_off, len(x))
    acc = 0
    for wi, xi in zip(w, x):
        if wi == 1:
            acc += xi
        elif wi == -1:
            acc -= xi
    mag = abs(acc)
    q = (mag * scale_u8) >> shift_u8
    val = -q if acc < 0 else q
    return clamp_i7(val + bias)


def scaled_int4_dot(
    buf: bytes, w_off: int, x_half: List[int], bias: int, scale_u8: int, shift_u8: int
) -> int:
    w = unpack_int4_signmag_row(buf, w_off, len(x_half))
    acc = 0
    for wi, xi in zip(w, x_half):
        acc += wi * xi
    assert -32768 <= acc <= 32767, f"INT4 acc overflow: {acc}"
    mag = abs(acc)
    q = (mag * scale_u8) >> shift_u8
    val = -q if acc < 0 else q
    return clamp_i7(val + bias)


class RefSSM:
    def __init__(self, data: bytes):
        self.data = data
        assert data[:4] == b"VSSM"
        self.ver = data[4]
        self.L = data[5]
        self.D = data[6]
        self.D_ff = data[7]
        self.flags2 = 0
        self.decode_cfg = 0
        self.off_extra = 0
        if self.ver >= 4:
            self.V = struct.unpack_from("<H", data, 8)[0]
            self.tok_bytes = data[0x19] or 6
            self.n_ffn = data[0x1A] or 1
            self.flags = data[0x1B]
            self.flags2 = data[0x1C]
            self.decode_cfg = data[0x1D]
            self.off_extra = struct.unpack_from("<H", data, 0x1E)[0]
        elif self.ver >= 3:
            self.V = struct.unpack_from("<H", data, 8)[0]
            self.tok_bytes = data[0x19] or 6
            self.n_ffn = data[0x1A] or 1
            self.flags = data[0x1B]
        else:
            self.V = data[8]
            self.tok_bytes = data[9] or 4
            self.n_ffn = 1
            self.flags = 0
        (
            self.off_vocab,
            self.off_luts,
            self.off_emb,
            self.off_layers,
            self.off_lm_head,
            self.total_bytes,
            self.crc16,
        ) = struct.unpack_from("<HHHHHHH", data, 10)
        self.top_k = data[0x18] or 4

        self.vocab = []
        for v in range(self.V):
            raw = data[self.off_vocab + v * self.tok_bytes : self.off_vocab + (v + 1) * self.tok_bytes]
            self.vocab.append(raw.split(b"\x00", 1)[0].decode("ascii", errors="replace"))
        lpos = self.off_luts
        self.sig_lut = list(data[lpos : lpos + 256])
        lpos += 256
        self.tanh_lut = [i8(b) for b in data[lpos : lpos + 256]]
        lpos += 256
        self.exp_lut = list(data[lpos : lpos + 256])
        lpos += 256
        self.inv_norm_lut: Optional[List[int]] = None
        self.act_lut: Optional[List[int]] = None
        if self.ver >= 4 and (self.flags & FLAG_PRENORM):
            self.inv_norm_lut = list(data[lpos : lpos + 256])
            lpos += 256
        if self.ver >= 4 and (self.flags & FLAG_ACT_LUT):
            self.act_lut = [i8(b) for b in data[lpos : lpos + 256]]
            lpos += 256

        if (self.flags & FLAG_INT4_EMB) or (self.flags & FLAG_TIED_EMB_LM):
            self.emb_lut = [i8(b) for b in data[self.off_emb : self.off_emb + 16]]
        else:
            self.emb_lut = None

        self.conv_w1: Optional[List[int]] = None
        self.conv_w2: Optional[List[int]] = None
        self.h_init: Optional[List[List[List[int]]]] = None
        self.pos_lut: Optional[List[int]] = None
        self.col_emb_off = 0
        self.row_emb_off = 0
        if self.ver >= 4 and self.off_extra != 0:
            ep = self.off_extra
            if self.flags2 & FLAG2_CONV_L0:
                self.conv_w1 = [i8(data[ep + i]) for i in range(self.D)]
                ep += self.D
                self.conv_w2 = [i8(data[ep + i]) for i in range(self.D)]
                ep += self.D
            if self.flags2 & FLAG2_H_INIT:
                assert self.emb_lut is not None
                self.h_init = []
                for _s in range(5):
                    slot_h = []
                    for _l in range(self.L):
                        vec = []
                        for bi in range(self.D // 2):
                            b = data[ep + bi]
                            vec.append(self.emb_lut[b & 0x0F])
                            vec.append(self.emb_lut[(b >> 4) & 0x0F])
                        ep += self.D // 2
                        slot_h.append(vec)
                    self.h_init.append(slot_h)
            if self.flags2 & FLAG2_POS_EMB:
                self.pos_lut = [i8(data[ep + i]) for i in range(16)]
                ep += 16
                self.col_emb_off = ep
                ep += 12 * (self.D // 2)
                self.row_emb_off = ep
                ep += 4 * (self.D // 2)

    def _parse_mat(
        self, off: int, m: int, row_bytes: int, per_row: bool = False
    ) -> Tuple[int, int, Optional[int], int, int, int]:
        w_off = off
        b_off = off + m * row_bytes
        if per_row:
            sc_off = b_off + m
            shift_u8 = self.data[sc_off + m]
            return w_off, b_off, sc_off, 0, shift_u8, sc_off + m + 1
        scale_u8 = self.data[b_off + m]
        shift_u8 = self.data[b_off + m + 1]
        return w_off, b_off, None, scale_u8, shift_u8, b_off + m + 2

    def _load_emb(self, tok: int) -> List[int]:
        if (self.ver >= 4) and (self.flags & FLAG_TIED_EMB_LM):
            assert self.emb_lut is not None
            base = self.off_lm_head + tok * (self.D // 2)
            out = []
            for bi in range(self.D // 2):
                b = self.data[base + bi]
                out.append(self.emb_lut[b & 0x0F])
                out.append(self.emb_lut[(b >> 4) & 0x0F])
            return out
        if self.flags & FLAG_INT4_EMB:
            assert self.emb_lut is not None
            base = self.off_emb + 16 + tok * (self.D // 2)
            out = []
            for bi in range(self.D // 2):
                b = self.data[base + bi]
                out.append(self.emb_lut[b & 0x0F])
                out.append(self.emb_lut[(b >> 4) & 0x0F])
            return out
        e_off = self.off_emb + tok * self.D
        return [i8(self.data[e_off + i]) for i in range(self.D)]

    def _unpack_pos(self, base: int, idx: int) -> List[int]:
        assert self.pos_lut is not None
        p = base + idx * (self.D // 2)
        out = []
        for bi in range(self.D // 2):
            b = self.data[p + bi]
            out.append(self.pos_lut[b & 0x0F])
            out.append(self.pos_lut[(b >> 4) & 0x0F])
        return out

    def _prenorm_g(self, x: List[int]) -> Optional[int]:
        if not (self.ver >= 4 and (self.flags & FLAG_PRENORM) and self.inv_norm_lut is not None):
            return None
        s = sum(abs(v) for v in x)
        return self.inv_norm_lut[min(255, s >> 5)]

    def _dot_row(
        self,
        w_off: int,
        b_off: int,
        sc_off: Optional[int],
        sc_scalar: int,
        sh: int,
        row_idx: int,
        row_bytes: int,
        vec: List[int],
        is_i4: bool,
        g: Optional[int],
    ) -> int:
        sc = self.data[sc_off + row_idx] if sc_off is not None else sc_scalar
        eff_sh = sh
        if g is not None:
            sc, eff_sh = fold_prenorm_scale(sc, eff_sh, g)
        bias = i8(self.data[b_off + row_idx])
        if is_i4:
            xh = [sym_rshift1(v) for v in vec] if self.ver >= 4 else vec
            return scaled_int4_dot(self.data, w_off + row_idx * row_bytes, xh, bias, sc, eff_sh)
        return scaled_ternary_dot(self.data, w_off + row_idx * row_bytes, vec, bias, sc, eff_sh)

    def generate(
        self, seed: int, temp_mul: int = 2, start_tok: int = 4, max_steps: int = 48, max_chars: int = 192
    ) -> Dict[str, object]:
        rng = seed & 0xFFFF
        if rng == 0:
            rng = 0xACE1
        if self.ver >= 4 and (self.flags2 & FLAG2_H_INIT) and self.h_init is not None:
            slot = sub_tok_slot(start_tok)
            h = [list(self.h_init[slot][l]) for l in range(self.L)]
        else:
            h = [[0] * self.D for _ in range(self.L)]

        tok = start_tok
        tokens = []
        text = ""
        chars = 0
        hist: List[int] = []
        col = 0
        row = 0

        i4_mg = bool(self.ver >= 4 and (self.flags & FLAG_INT4_MINGRU))
        i4_up = bool(self.ver >= 4 and (self.flags & FLAG_INT4_FFN_UP))
        i4_dn = bool(self.ver >= 4 and (self.flags & FLAG_INT4_FFN_DN))
        use_act_lut = bool(self.ver >= 4 and (self.flags & FLAG_ACT_LUT) and self.act_lut is not None)
        use_glu = bool(self.ver >= 4 and (self.flags2 & FLAG2_GLU))
        use_diag = bool(self.ver >= 4 and (self.flags2 & FLAG2_DIAG_FB))
        pr_lay = bool(self.ver >= 4 and (self.flags2 & FLAG2_PER_ROW_LAYERS))
        pr_lm = bool(self.ver >= 4 and (self.flags2 & FLAG2_PER_ROW_LM))

        for _ in range(max_steps):
            x = self._load_emb(tok)
            if self.ver >= 4:
                if (self.flags2 & FLAG2_CONV_L0) and self.conv_w1 is not None and self.conv_w2 is not None:
                    if len(hist) >= 1:
                        e1 = self._load_emb(hist[-1])
                        for k in range(self.D):
                            x[k] = clamp_i7(x[k] + mul_i8_q7(self.conv_w1[k], e1[k]))
                    if len(hist) >= 2:
                        e2 = self._load_emb(hist[-2])
                        for k in range(self.D):
                            x[k] = clamp_i7(x[k] + mul_i8_q7(self.conv_w2[k], e2[k]))
                hist.append(tok)
                if len(hist) > 4:
                    hist.pop(0)
                if (self.flags2 & FLAG2_POS_EMB) and self.pos_lut is not None:
                    c_idx = 0 if col >= 12 else col
                    r_idx = min(3, row + (1 if col >= 12 else 0))
                    ce = self._unpack_pos(self.col_emb_off, c_idx)
                    re = self._unpack_pos(self.row_emb_off, r_idx)
                    for k in range(self.D):
                        x[k] = clamp_i7(clamp_i7(x[k] + ce[k]) + re[k])

            cur = self.off_layers
            mg_rb = self.D // 2 if i4_mg else self.D // 4
            up_rb = self.D // 2 if i4_up else self.D // 4
            dn_rb = self.D_ff // 2 if i4_dn else self.D_ff // 4

            for l in range(self.L):
                g_mg = self._prenorm_g(x)
                wz_w, wz_b, wz_sc_off, wz_s, wz_sh, cur = self._parse_mat(cur, self.D, mg_rb, pr_lay)
                wh_w, wh_b, wh_sc_off, wh_s, wh_sh, cur = self._parse_mat(cur, self.D, mg_rb, pr_lay)
                uz_off = uh_off = 0
                if use_diag:
                    uz_off = cur
                    uh_off = cur + self.D
                    cur += 2 * self.D
                for i in range(self.D):
                    pre_z = self._dot_row(wz_w, wz_b, wz_sc_off, wz_s, wz_sh, i, mg_rb, x, i4_mg, g_mg)
                    pre_h = self._dot_row(wh_w, wh_b, wh_sc_off, wh_s, wh_sh, i, mg_rb, x, i4_mg, g_mg)
                    if use_diag:
                        pre_z = clamp_i7(pre_z + mul_i8_q7(i8(self.data[uz_off + i]), h[l][i]))
                        pre_h = clamp_i7(pre_h + mul_i8_q7(i8(self.data[uh_off + i]), h[l][i]))
                    z = self.sig_lut[(pre_z & 0xFF) ^ 0x80]
                    ht = self.tanh_lut[(pre_h & 0xFF) ^ 0x80]
                    hu = (h[l][i] & 0xFF) ^ 0x80
                    htu = (ht & 0xFF) ^ 0x80
                    h_new_u = ((((255 - z) * hu + z * htu + 128) >> 8) ^ 0x80) & 0xFF
                    h[l][i] = i8(h_new_u)

                wo_w, wo_b, wo_sc_off, wo_s, wo_sh, cur = self._parse_mat(cur, self.D, mg_rb, pr_lay)
                for j in range(self.D):
                    d = self._dot_row(wo_w, wo_b, wo_sc_off, wo_s, wo_sh, j, mg_rb, h[l], i4_mg, None)
                    x[j] = clamp_i7(x[j] + d)

                for _f in range(self.n_ffn):
                    g_ff = self._prenorm_g(x)
                    tmp = [0] * self.D_ff
                    if use_glu:
                        wg_w, wg_b, wg_sc_off, wg_s, wg_sh, cur = self._parse_mat(cur, self.D_ff, up_rb, pr_lay)
                        wup_w, wup_b, wup_sc_off, wup_s, wup_sh, cur = self._parse_mat(cur, self.D_ff, up_rb, pr_lay)
                        for m in range(self.D_ff):
                            gv = self._dot_row(wg_w, wg_b, wg_sc_off, wg_s, wg_sh, m, up_rb, x, i4_up, g_ff)
                            ga = self.act_lut[(gv & 0xFF) ^ 0x80] if use_act_lut else max(0, gv)
                            uv = self._dot_row(wup_w, wup_b, wup_sc_off, wup_s, wup_sh, m, up_rb, x, i4_up, g_ff)
                            tmp[m] = mul_i8_q7(ga, uv)
                    else:
                        wup_w, wup_b, wup_sc_off, wup_s, wup_sh, cur = self._parse_mat(cur, self.D_ff, up_rb, pr_lay)
                        for m in range(self.D_ff):
                            d = self._dot_row(wup_w, wup_b, wup_sc_off, wup_s, wup_sh, m, up_rb, x, i4_up, g_ff)
                            tmp[m] = self.act_lut[(d & 0xFF) ^ 0x80] if use_act_lut else max(0, d)

                    wdn_w, wdn_b, wdn_sc_off, wdn_s, wdn_sh, cur = self._parse_mat(cur, self.D, dn_rb, pr_lay)
                    for j in range(self.D):
                        d = self._dot_row(wdn_w, wdn_b, wdn_sc_off, wdn_s, wdn_sh, j, dn_rb, tmp, i4_dn, None)
                        x[j] = clamp_i7(x[j] + d)

            # LM head + optional v4 decode_cfg (b0=4x12 wrap guard, b1=4-tok BPE rep pen) + Top-K
            g_lm = self._prenorm_g(x)
            i4_lm = bool(self.flags & FLAG_INT4_LM_HEAD)
            lm_rb = self.D // 2 if i4_lm else self.D // 4
            lm_in = [v >> 1 for v in x] if (i4_lm and self.ver < 4) else x
            lm_w, lm_b, lm_sc_off, lm_s, lm_sh, _ = self._parse_mat(self.off_lm_head, self.V, lm_rb, pr_lm)
            dec_cfg = self.decode_cfg if self.ver >= 4 else 0
            rep_pen = (dec_cfg & 0xFC) if (dec_cfg & 0xFC) else 24
            top: List[Tuple[int, int]] = [(-128, 0)] * self.top_k
            for v in range(self.V):
                logit = self._dot_row(lm_w, lm_b, lm_sc_off, lm_s, lm_sh, v, lm_rb, lm_in, i4_lm, g_lm)
                if dec_cfg & 0x01:
                    if v == 1:
                        pass  # <EOS> always allowed
                    elif v == 0 or (4 <= v <= 7):
                        continue
                    elif v == 2:  # '\n'
                        if col == 0 or row >= 3:
                            continue
                    elif v == 3:  # ' '
                        if col == 0 or col >= 12:
                            continue
                    else:  # v >= 8
                        piece_v = self.vocab[v]
                        if len(piece_v) == 0:
                            continue
                        if col == 0 and piece_v[0] == " ":
                            continue
                        if col + len(piece_v) > 12:
                            continue
                if (dec_cfg & 0x02) and v >= 52 and (v in hist):
                    logit = clamp_i7(logit - rep_pen)
                if logit > top[-1][0]:
                    top[-1] = (logit, v)
                    top.sort(key=lambda t: (-t[0], t[1]))

            if temp_mul == 0:
                tok = top[0][1]
            else:
                rng = (rng >> 1) ^ (0xB400 if (rng & 1) else 0)
                w_list = []
                for k in range(self.top_k):
                    if top[k][0] == -128:
                        w_list.append(0)
                    else:
                        diff = (top[0][0] - top[k][0]) & 0xFF
                        if temp_mul == 3:
                            scaled_d = min(255, diff + (diff >> 1))
                        else:
                            scaled_d = min(255, diff * temp_mul)
                        w_list.append(self.exp_lut[scaled_d])
                s = sum(w_list)
                thresh = ((rng & 0xFF) * s) >> 8
                cum = 0
                tok = top[-1][1]
                for k in range(self.top_k):
                    cum += w_list[k]
                    if cum > thresh:
                        tok = top[k][1]
                        break

            tokens.append(tok)
            if tok == 1:
                break

            piece = self.vocab[tok]
            for ch in piece:
                if chars >= max_chars:
                    break
                text += ch
                chars += 1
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
            if chars >= max_chars:
                break

        return {
            "seed": seed,
            "temp_mul": temp_mul,
            "start_tok": start_tok,
            "tokens": tokens,
            "text": text,
            "final_h": bytes((v & 0xFF) for layer in h for v in layer),
            "final_x": bytes((v & 0xFF) for v in x),
            "final_rng": rng,
            "char_count": chars,
        }


def make_synthetic_v4_weights(
    L: int = 3,
    D: int = 64,
    D_ff: int = 48,
    n_ffn: int = 2,
    V: int = 448,
    tok_bytes: int = 8,
    top_k: int = 12,
    flags: int = 0xFF,
    flags2: int = 0x3E,
    decode_cfg: int = 0,
) -> bytes:
    """Create a synthetic VSSM v4 binary exercising any combination of flags/flags2."""
    rng = random.Random(20260400 + V + n_ffn + flags + flags2)
    vocab_tokens = ["", "", "\n", " ", "", "", "", ""]
    single = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'-:/")
    vocab_tokens.extend(single[:44])
    merges = [
        "WHAT ", "WHY ", "AITA ", "FOR ", "ELI5 ", "MY ", "BOSS ", "CAT ",
        "DREAM", "CAST ", "WIFI ", "TODAY", "NIGHT", "WATER", "BRAIN", "SLEEP",
        "MOVIE", "PIZZA", "DOG ", "JOKE ", "WALK ", "INTO ", "A BAR", "TIME ",
        "PEOPLE", "THINK ", "NEVER ", "ALWAYS", "WOULD ", "COULD ", "ABOUT ", "THING ",
    ]
    while len(vocab_tokens) < V:
        vocab_tokens.append(merges[(len(vocab_tokens) - 52) % len(merges)][:tok_bytes])

    vocab_bytes = bytearray()
    for t in vocab_tokens[:V]:
        b = t.encode("ascii")[:tok_bytes]
        vocab_bytes.extend(b + b"\x00" * (tok_bytes - len(b)))

    sig_lut = bytes(round(255 / (1.0 + math.exp(-((u - 128) / 32.0)))) for u in range(256))
    tanh_lut = bytes((round(127 * math.tanh((u - 128) / 32.0))) & 0xFF for u in range(256))
    exp_max = 252 // max(1, top_k)
    exp_lut = bytes(round(exp_max * math.exp(-d / 16.0)) for d in range(256))
    luts_bytes = bytearray(sig_lut + tanh_lut + exp_lut)
    if flags & FLAG_PRENORM:
        inv_lut = bytes(
            max(1, min(255, round(64.0 * (D * 32.0) / max(D * 8.0, idx * 32.0 + 16.0))))
            for idx in range(256)
        )
        luts_bytes.extend(inv_lut)
    if flags & FLAG_ACT_LUT:
        act_lut = bytes(
            clamp_i7(round(32.0 * (((u - 128) / 32.0) / (1.0 + math.exp(-((u - 128) / 32.0)))))) & 0xFF
            for u in range(256)
        )
        luts_bytes.extend(act_lut)

    emb_lut = bytes(
        clamp_i7(round((-(n & 7) if (n & 8) else (n & 7)) * 16.0)) & 0xFF for n in range(16)
    )
    if flags & FLAG_TIED_EMB_LM:
        emb_bytes = emb_lut
    else:
        emb_nib = bytes((rng.randint(0, 15) << 4) | rng.randint(0, 15) for _ in range(V * (D // 2)))
        emb_bytes = emb_lut + emb_nib

    def rand_mat(m: int, k: int, is_i4: bool, per_row: bool, scale: int, shift: int) -> bytes:
        if is_i4:
            mat = [[rng.randint(-7, 7) for _ in range(k)] for _ in range(m)]
            w = pack_int4_signmag_matrix(mat)
        else:
            mat = [[rng.choice([-1, 0, 0, 1]) for _ in range(k)] for _ in range(m)]
            w = pack_ternary_matrix(mat)
        b = bytes(rng.randint(-12, 12) & 0xFF for _ in range(m))
        if per_row:
            sc = bytes(rng.randint(max(32, scale - 40), min(255, scale + 40)) for _ in range(m))
            return w + b + sc + bytes([shift])
        return w + b + bytes([scale, shift])

    i4_mg = bool(flags & FLAG_INT4_MINGRU)
    i4_up = bool(flags & FLAG_INT4_FFN_UP)
    i4_dn = bool(flags & FLAG_INT4_FFN_DN)
    pr_lay = bool(flags2 & FLAG2_PER_ROW_LAYERS)
    pr_lm = bool(flags2 & FLAG2_PER_ROW_LM)

    layers_bytes = bytearray()
    for _ in range(L):
        layers_bytes.extend(rand_mat(D, D, i4_mg, pr_lay, 150, 11))
        layers_bytes.extend(rand_mat(D, D, i4_mg, pr_lay, 150, 11))
        if flags2 & FLAG2_DIAG_FB:
            layers_bytes.extend(bytes(rng.randint(-40, 40) & 0xFF for _ in range(2 * D)))
        layers_bytes.extend(rand_mat(D, D, i4_mg, pr_lay, 130, 11))
        for _f in range(n_ffn):
            if flags2 & FLAG2_GLU:
                layers_bytes.extend(rand_mat(D_ff, D, i4_up, pr_lay, 150, 11))
            layers_bytes.extend(rand_mat(D_ff, D, i4_up, pr_lay, 150, 11))
            layers_bytes.extend(rand_mat(D, D_ff, i4_dn, pr_lay, 130, 11))

    lm_bytes = rand_mat(V, D, bool(flags & FLAG_INT4_LM_HEAD), pr_lm, 170, 12)

    extra_bytes = bytearray()
    if flags2 & FLAG2_CONV_L0:
        extra_bytes.extend(bytes(rng.randint(-40, 40) & 0xFF for _ in range(2 * D)))
    if flags2 & FLAG2_H_INIT:
        extra_bytes.extend(bytes((rng.randint(0, 15) << 4) | rng.randint(0, 15) for _ in range(5 * L * (D // 2))))
    if flags2 & FLAG2_POS_EMB:
        pos_lut = bytes(clamp_i7(round((i - 8) * 4.0)) & 0xFF for i in range(16))
        extra_bytes.extend(pos_lut)
        extra_bytes.extend(bytes((rng.randint(0, 15) << 4) | rng.randint(0, 15) for _ in range(16 * (D // 2))))

    off_vocab = 32
    off_luts = off_vocab + len(vocab_bytes)
    off_emb = off_luts + len(luts_bytes)
    off_layers = off_emb + len(emb_bytes)
    off_lm = off_layers + len(layers_bytes)
    off_extra = off_lm + len(lm_bytes)
    total = off_extra + len(extra_bytes)

    hdr = struct.pack(
        "<4sBBBBHHHHHHHHBBBBBBH",
        b"VSSM", 4, L, D, D_ff, V,
        off_vocab, off_luts, off_emb, off_layers, off_lm, total, 0,
        top_k, tok_bytes, n_ffn, flags, flags2, decode_cfg,
        off_extra if extra_bytes else 0,
    )
    payload = bytearray(hdr + vocab_bytes + luts_bytes + emb_bytes + layers_bytes + lm_bytes + extra_bytes)
    crc = calc_vms_crc16(bytes(payload), zero_offset=22)
    payload[22:24] = crc.to_bytes(2, "little")
    return bytes(payload)


def read_full_h(emu: VMUEmulator, L: int, D: int) -> bytes:
    b1_h0 = emu.read_ram(0, 0x0C)
    h = emu.read_ram_slice(1, b1_h0, min(L, 2) * D)
    if L == 3:
        h += emu.read_ram_slice(0, 0xC0, D)
    elif L == 4:
        h += emu.read_ram_slice(0, 0x80, 2 * D)
    return h


def verify_model(
    weights_path: Path,
    out_vms: Path,
    cases: List[Tuple[int, int, int]],
    screenshot_dir: Path | None = None,
) -> None:
    build_vms(weights_path, out_vms)
    rom_bytes = out_vms.read_bytes()
    hdr = validate_vms_header(rom_bytes)
    assert hdr["crc16_valid"]

    ref = RefSSM(weights_path.read_bytes())
    print(
        f"Model: v{ref.ver} L={ref.L}, D={ref.D}, D_ff={ref.D_ff}x{ref.n_ffn}, V={ref.V}, "
        f"tok_bytes={ref.tok_bytes}, top_k={ref.top_k}, flags=0x{ref.flags:02X}, "
        f"flags2=0x{ref.flags2:02X}, weights={len(ref.data)}B"
    )

    for seed, temp_mul, sub_idx in cases:
        start_tok = SUB_START_TOKS[sub_idx]
        ref_out = ref.generate(seed=seed, temp_mul=temp_mul, start_tok=start_tok)

        emu = VMUEmulator(rom_bytes)
        assert emu.run(500_000) == 2
        emu.state.ram[0][0x5E] = seed & 0xFF
        emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
        emu.state.ram[0][0x60] = temp_mul & 0xFF
        emu.state.ram[0][0x61] = sub_idx & 0xFF
        emu.state.cycles = 0
        emu.state.mul_count = 0
        emu.state.ldc_count = 0
        emu.state.buzz_count = 0
        emu.set_buttons(BTN_A)
        assert emu.run(300_000_000) == 2, f"Generation timed out for seed=0x{seed:04X}"
        emu.set_buttons(0)

        h_emu = read_full_h(emu, ref.L, ref.D)
        x_emu = emu.read_ram_slice(1, emu.read_ram(0, 0x0E), ref.D)
        rng_emu = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
        steps_emu = emu.read_ram(0, 0x63)
        chars_emu = emu.read_ram(0, 0x64)

        assert steps_emu == len(ref_out["tokens"]), f"Steps mismatch: emu={steps_emu} vs ref={len(ref_out['tokens'])}"
        assert h_emu == ref_out["final_h"], f"Hidden state h mismatch for seed=0x{seed:04X}!"
        assert x_emu == ref_out["final_x"], f"x mismatch for seed=0x{seed:04X}!"
        assert rng_emu == ref_out["final_rng"], f"LFSR mismatch: 0x{rng_emu:04X} vs 0x{ref_out['final_rng']:04X}"
        assert chars_emu == ref_out["char_count"], f"Chars mismatch: {chars_emu} vs {ref_out['char_count']}"

        rr = emu.ram_usage_report()
        assert rr["total_wram_touched"] <= 512, f"WRAM overflow: {rr['total_wram_touched']}"
        assert rr["vtrbf_used"] is False
        assert rr["stack_max_sp"] <= 0x9F, f"Stack overflow past $9F: SP_max=0x{rr['stack_max_sp']:02X}"

        cyc_per_tok = emu.cycles / max(1, steps_emu)
        secs = emu.cycles / 100_000.0
        cps = chars_emu / secs if secs > 0 else 0.0
        print(
            f"  [BIT-EXACT V{ref.ver} PASS] sub={sub_idx}(tok={start_tok}) seed=0x{seed:04X} t={temp_mul} | "
            f"toks={steps_emu} chars={chars_emu} | {cyc_per_tok:,.0f} cyc/tok ({cps:.2f} c/s @600kHz) | "
            f"WRAM={rr['total_wram_touched']}/512B (B0={rr['bank0_bytes_touched']}B B1={rr['bank1_bytes_touched']}B SP={rr['stack_depth_bytes']}B) | "
            f"MUL={emu.state.mul_count:,} | {ref_out['text']!r}"
        )
        if screenshot_dir is not None:
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            emu.save_lcd_png(screenshot_dir / f"vmu_v{ref.ver}_sub{sub_idx}_seed_{seed:04x}.png", scale=10, bezel=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=ROM_DIR / "build" / "smoke_v4.vms")
    ap.add_argument("--screenshots", type=Path, default=None)
    args = ap.parse_args()

    if args.weights is None:
        w = ROM_DIR / "build" / "smoke_v4_weights.bin"
        w.parent.mkdir(exist_ok=True)
        w.write_bytes(make_synthetic_v4_weights(L=3, D=64, D_ff=48, n_ffn=2, V=448, tok_bytes=6, top_k=12))
        weights_path = w
    else:
        weights_path = args.weights

    cases = [(0x1998, 2, 0), (0x1999, 0, 1), (0x0042, 4, 2), (0xBEEF, 3, 3), (0x0000, 1, 4)]
    verify_model(weights_path, args.out, cases, screenshot_dir=args.screenshots)


if __name__ == "__main__":
    main()
