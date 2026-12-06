"""Bit-Exact Pure-Integer Reference Engine for SNES SuperFX (GSU-2) Pixel Diffusion (`PFDF` v1).

Implements every single equation, rounding rule, clamp, LUT lookup, 8-strip decoder scan-wave,
and Rectified Flow step update in `snes-persian-diffusion/ml/SPEC.md` using pure integer arithmetic.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Dict, List, Tuple

import numpy as np


SCHEDULE_6_SLOTS = (0, 1, 3, 4, 5, 7)
SCHEDULE_6_ALPHAS_Q15 = (5461, 6554, 8192, 10923, 16384, 0)
SCHEDULE_4_SLOTS = (0, 2, 4, 6)
SCHEDULE_4_ALPHAS_Q15 = (8192, 10923, 16384, 0)

COAT_NAMES = ["ANY", "WHITE", "GINGER", "SILVER", "BLACK", "CALICO"]
BLOCK_CHANNELS = (16, 32, 48, 48, 96, 96, 48, 48, 32, 16)
STYLE_BYTES = sum(BLOCK_CHANNELS) * 4  # 1920 bytes


@dataclass
class PWRecord:
    c_in: int
    c_out: int
    pre_shift: int
    out_mode: int
    bias_folded: np.ndarray  # int32 [c_out]
    mult_q15: np.ndarray     # int16 [c_out]
    w_u8: np.ndarray         # uint8 [c_out, c_in] (uninterleaved for fast numpy math)


@dataclass
class DWRecord:
    c: int
    k: int
    pre_shift: int
    out_mode: int
    bias_folded: np.ndarray  # int32 [c]
    mult_q15: np.ndarray     # int16 [c]
    w_u8: np.ndarray         # uint8 [c, 9]


@dataclass
class PFDFModel:
    header: dict
    rgb555_lut: np.ndarray        # uint8 [32768]
    cgram_pal: np.ndarray         # uint16 [256]
    silu_lut: np.ndarray          # uint8 [256]
    gauss_lut: np.ndarray         # uint8 [256]
    invsqrt_lo: np.ndarray        # int16 [256]
    invsqrt_hi: np.ndarray        # int16 [256]
    bayer4: np.ndarray            # uint8 [4, 4]
    pos_8x8_u8: np.ndarray        # uint8 [8, 8, 48]
    pos_4x4_u8: np.ndarray        # uint8 [4, 4, 96]
    out_norm_gamma_q12: np.ndarray  # int16 [16]
    records: List[PWRecord | DWRecord]  # 28 records (0..27)
    ada_tables: np.ndarray        # int16 [48, 480, 2] -> (gain_q12, shift_q5)


def _read_pw(buf: bytes, off: int) -> Tuple[PWRecord, int]:
    c_in, c_out, pre_shift, out_mode, _ = struct.unpack_from("<HHbBH", buf, off)
    off += 8
    bias = np.frombuffer(buf, dtype="<i4", count=c_out, offset=off).copy()
    off += 4 * c_out
    mult = np.frombuffer(buf, dtype="<i2", count=c_out, offset=off).copy()
    off += 2 * c_out
    w_raw = np.frombuffer(buf, dtype=np.uint8, count=c_out * c_in, offset=off)
    off += c_out * c_in
    # Uninterleave [c_out/4, c_in, 4] -> [c_out, c_in]
    w_u8 = w_raw.reshape(c_out // 4, c_in, 4).transpose(0, 2, 1).reshape(c_out, c_in).copy()
    return PWRecord(c_in, c_out, int(pre_shift), int(out_mode), bias, mult, w_u8), off


def _read_dw(buf: bytes, off: int) -> Tuple[DWRecord, int]:
    c, k, pre_shift, out_mode, _ = struct.unpack_from("<HHbBH", buf, off)
    assert k == 9
    off += 8
    bias = np.frombuffer(buf, dtype="<i4", count=c, offset=off).copy()
    off += 4 * c
    mult = np.frombuffer(buf, dtype="<i2", count=c, offset=off).copy()
    off += 2 * c
    w_u8 = np.frombuffer(buf, dtype=np.uint8, count=c * 9, offset=off).reshape(c, 9).copy()
    off += c * 9
    return DWRecord(c, k, int(pre_shift), int(out_mode), bias, mult, w_u8), off


RECORD_IS_DW = {1, 4, 7, 9, 12, 14, 17, 19, 22, 25}


def load_pfdf(path: str) -> PFDFModel:
    with open(path, "rb") as f:
        buf = f.read()
    magic, version, flags, num_coats, num_t_slots, num_blocks, num_records = struct.unpack_from("<4sHHBBBB", buf, 0)
    assert magic == b"PFDF", f"Bad magic: {magic!r}"
    assert version == 1, f"Unsupported version: {version}"
    ch = struct.unpack_from("<4B", buf, 12)
    blk_enc = struct.unpack_from("<4B", buf, 16)
    blk_dec = struct.unpack_from("<4B", buf, 20)
    style_bytes, _r0, lut_off, w_off, ada_off, total_bytes = struct.unpack_from("<HHIIII", buf, 24)
    assert total_bytes == len(buf), f"Size mismatch: header={total_bytes}, file={len(buf)}"
    assert num_coats == 6 and num_t_slots == 8 and num_blocks == 10 and num_records == 28
    assert style_bytes == STYLE_BYTES

    header = {
        "magic": magic.decode("ascii"),
        "version": version,
        "flags": flags,
        "num_coats": num_coats,
        "num_t_slots": num_t_slots,
        "num_blocks": num_blocks,
        "num_records": num_records,
        "ch": list(ch),
        "blk_enc": list(blk_enc),
        "blk_dec": list(blk_dec),
        "style_bytes": style_bytes,
        "lut_offset": lut_off,
        "weights_offset": w_off,
        "ada_offset": ada_off,
        "total_bytes": total_bytes,
    }

    # LUT section (34,848 B)
    rgb555_lut = np.frombuffer(buf, dtype=np.uint8, count=32768, offset=lut_off).copy()
    cgram_pal = np.frombuffer(buf, dtype="<u2", count=256, offset=lut_off + 0x8000).copy()
    silu_lut = np.frombuffer(buf, dtype=np.uint8, count=256, offset=lut_off + 0x8200).copy()
    gauss_lut = np.frombuffer(buf, dtype=np.uint8, count=256, offset=lut_off + 0x8300).copy()
    invsqrt_lo = np.frombuffer(buf, dtype="<i2", count=256, offset=lut_off + 0x8400).copy()
    invsqrt_hi = np.frombuffer(buf, dtype="<i2", count=256, offset=lut_off + 0x8600).copy()
    bayer4 = np.frombuffer(buf, dtype=np.uint8, count=16, offset=lut_off + 0x8800).reshape(4, 4).copy()

    # Weights section
    off = w_off
    pos_8x8_u8 = np.frombuffer(buf, dtype=np.uint8, count=8 * 8 * 48, offset=off).reshape(8, 8, 48).copy()
    off += 8 * 8 * 48
    pos_4x4_u8 = np.frombuffer(buf, dtype=np.uint8, count=4 * 4 * 96, offset=off).reshape(4, 4, 96).copy()
    off += 4 * 4 * 96
    out_norm_gamma_q12 = np.frombuffer(buf, dtype="<i2", count=16, offset=off).copy()
    off += 32

    records: List[PWRecord | DWRecord] = []
    for rec_id in range(num_records):
        if rec_id in RECORD_IS_DW:
            rec, off = _read_dw(buf, off)
        else:
            rec, off = _read_pw(buf, off)
        records.append(rec)
    assert off == ada_off, f"Weights end {off} != ada_offset {ada_off}"

    n_ada = num_t_slots * num_coats  # 48
    ada_tables = np.frombuffer(buf, dtype="<i2", count=n_ada * 480 * 2, offset=ada_off).reshape(n_ada, 480, 2).copy()
    assert ada_off + n_ada * STYLE_BYTES == total_bytes

    return PFDFModel(
        header=header,
        rgb555_lut=rgb555_lut,
        cgram_pal=cgram_pal,
        silu_lut=silu_lut,
        gauss_lut=gauss_lut,
        invsqrt_lo=invsqrt_lo,
        invsqrt_hi=invsqrt_hi,
        bayer4=bayer4,
        pos_8x8_u8=pos_8x8_u8,
        pos_4x4_u8=pos_4x4_u8,
        out_norm_gamma_q12=out_norm_gamma_q12,
        records=records,
        ada_tables=ada_tables,
    )


# ---- Exact Integer Primitives (100% Bit-Exact to SPEC.md §2) ----

def _requant(acc_i32: np.ndarray, pre_shift: int, mult_q15: np.ndarray, out_mode: int) -> np.ndarray:
    acc = acc_i32.astype(np.int64)
    if pre_shift >= 0:
        v = acc >> pre_shift
    else:
        v = acc << (-pre_shift)
    v16 = np.clip(v, -32768, 32767)
    y = (v16 * mult_q15.astype(np.int64) + 32768) >> 16
    if out_mode == 0:
        return (np.clip(y, -128, 127) + 128).astype(np.uint8)
    return np.clip(y, 0, 255).astype(np.uint8)


def run_pw(x_u8: np.ndarray, rec: PWRecord) -> np.ndarray:
    """Exact UMULT PW 1x1 conv on (..., C_in) -> (..., C_out)."""
    orig_shape = x_u8.shape[:-1]
    a = x_u8.reshape(-1, rec.c_in).astype(np.int64)
    sum_aw = a @ rec.w_u8.astype(np.int64).T
    sum_a = a.sum(axis=1, keepdims=True)
    acc = sum_aw - (sum_a << 7) + rec.bias_folded.astype(np.int64)[None, :]
    out = _requant(acc, rec.pre_shift, rec.mult_q15, rec.out_mode)
    return out.reshape(*orig_shape, rec.c_out)


def run_dw3x3(
    x_u8: np.ndarray,
    rec: DWRecord,
    y_in_lo: int = 0,
    y_out_lo: int = 0,
    y_out_hi: int | None = None,
    h_full: int | None = None,
) -> np.ndarray:
    """Exact UMULT DW 3x3 conv with pad_u8=128 at true image borders [0..h_full-1] x [0..W-1]."""
    h_in, w, c = x_u8.shape
    if h_full is None:
        h_full = h_in
    if y_out_hi is None:
        y_out_hi = h_full - 1
    h_out = y_out_hi - y_out_lo + 1
    assert c == rec.c

    # Pad width by 1 on left/right with 128; build exact tap indices for each output row
    acc = np.zeros((h_out, w, c), dtype=np.int64)
    sum_a = np.zeros((h_out, w, c), dtype=np.int64)
    w_u8 = rec.w_u8.astype(np.int64)  # [C, 9]

    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            k_idx = (dy + 1) * 3 + (dx + 1)
            tap = np.full((h_out, w, c), 128, dtype=np.int64)
            for oy in range(h_out):
                gy = y_out_lo + oy + dy
                if 0 <= gy < h_full:
                    iy = gy - y_in_lo
                    assert 0 <= iy < h_in
                    if dx == -1:
                        tap[oy, 1:, :] = x_u8[iy, :-1, :]
                    elif dx == 0:
                        tap[oy, :, :] = x_u8[iy, :, :]
                    else:
                        tap[oy, :-1, :] = x_u8[iy, 1:, :]
            acc += tap * w_u8[None, None, :, k_idx]
            sum_a += tap

    acc_i32 = acc - (sum_a << 7) + rec.bias_folded.astype(np.int64)[None, None, :]
    return _requant(acc_i32, rec.pre_shift, rec.mult_q15, rec.out_mode)


def run_rmsnorm_ada(
    x_u8: np.ndarray,
    gain_q12: np.ndarray,
    shift_q5: np.ndarray,
    invsqrt_lo: np.ndarray,
    invsqrt_hi: np.ndarray,
) -> np.ndarray:
    """Exact SPEC.md §2.4 ChannelRMSNorm + Fused AdaMod."""
    c = x_u8.shape[-1]
    h_i8 = x_u8.astype(np.int64) - 128
    sum_sq = (h_i8 * h_i8).sum(axis=-1)
    if c == 16:
        mean_sq = sum_sq >> 4
    elif c == 32:
        mean_sq = sum_sq >> 5
    elif c == 48:
        mean_sq = ((sum_sq >> 5) * 21845) >> 15
    elif c == 96:
        mean_sq = ((sum_sq >> 6) * 21845) >> 15
    else:
        raise ValueError(f"Unsupported RMSNorm channels: {c}")

    inv_rms = np.where(
        mean_sq < 256,
        invsqrt_lo[np.minimum(255, mean_sq)],
        invsqrt_hi[np.minimum(255, mean_sq >> 6)],
    ).astype(np.int64)

    h_norm_q8 = ((h_i8 << 8) * inv_rms[..., None]) >> 16
    y = ((h_norm_q8 * gain_q12.astype(np.int64)) >> 15) + shift_q5.astype(np.int64)
    return (np.clip(y, -128, 127) + 128).astype(np.uint8)


def run_res_add(a_u8: np.ndarray, b_u8: np.ndarray) -> np.ndarray:
    s = (a_u8.astype(np.int32) - 128) + (b_u8.astype(np.int32) - 128)
    return (np.clip(s, -128, 127) + 128).astype(np.uint8)


def run_avgpool2x2(x_u8: np.ndarray) -> np.ndarray:
    h, w, c = x_u8.shape
    a = x_u8.astype(np.int32).reshape(h // 2, 2, w // 2, 2, c)
    return ((a[:, 0, :, 0, :] + a[:, 0, :, 1, :] + a[:, 1, :, 0, :] + a[:, 1, :, 1, :] + 2) >> 2).astype(np.uint8)


def run_bilinear2x(
    src_u8: np.ndarray,
    y_out_lo: int = 0,
    y_out_hi: int | None = None,
) -> np.ndarray:
    """Exact SPEC.md §2.5 integer bilinear 2x upsample (align_corners=False)."""
    h, w, c = src_u8.shape
    if y_out_hi is None:
        y_out_hi = 2 * h - 1
    out_h = y_out_hi - y_out_lo + 1
    out_w = 2 * w
    src = src_u8.astype(np.int32)

    yo = np.arange(y_out_lo, y_out_hi + 1)
    yi0 = yo >> 1
    yi1 = np.where((yo & 1) == 0, np.maximum(0, yi0 - 1), np.minimum(h - 1, yi0 + 1))

    xo = np.arange(out_w)
    xi0 = xo >> 1
    xi1 = np.where((xo & 1) == 0, np.maximum(0, xi0 - 1), np.minimum(w - 1, xi0 + 1))

    p00 = src[yi0[:, None], xi0[None, :], :]
    p01 = src[yi0[:, None], xi1[None, :], :]
    p10 = src[yi1[:, None], xi0[None, :], :]
    p11 = src[yi1[:, None], xi1[None, :], :]
    dst = (9 * p00 + 3 * p01 + 3 * p10 + p11 + 8) >> 4
    return dst.astype(np.uint8)


def init_noise_xstate(seed_u16: int, gauss_lut: np.ndarray) -> np.ndarray:
    """Exact SPEC.md §2.2 V_CMD=0 PRNG -> X_STATE[32, 32, 12] uint8."""
    state = (int(seed_u16) ^ 0xACE1) & 0xFFFF
    out = np.empty(32 * 32 * 12, dtype=np.uint8)
    for i in range(32 * 32 * 12):
        state = (state * 25173 + 13849) & 0xFFFF
        out[i] = gauss_lut[state >> 8]
    return out.reshape(32, 32, 12)


def xstate_to_rgb64_step0(x_state: np.ndarray) -> np.ndarray:
    """Convert X_STATE[32, 32, 12] (Q2.5 + 128) -> 64x64x3 uint8 RGB for Step 0 display."""
    rgb_p = np.clip(((x_state.astype(np.int32) - 128) << 2) + 128, 0, 255).astype(np.uint8)
    return unpatchify_hwc(rgb_p)


def unpatchify_hwc(p_hwc: np.ndarray) -> np.ndarray:
    """(H32, 32, 12) -> (2*H32, 64, 3) from channel order [TL_RGB, TR_RGB, BL_RGB, BR_RGB]."""
    h32, w32, c12 = p_hwc.shape
    assert w32 == 32 and c12 == 12
    return p_hwc.reshape(h32, w32, 2, 2, 3).transpose(0, 2, 1, 3, 4).reshape(h32 * 2, w32 * 2, 3)


def rgb64_to_mode3(rgb_u8: np.ndarray, bayer4: np.ndarray, rgb555_lut: np.ndarray, y64_lo: int = 0) -> np.ndarray:
    """Exact SPEC.md §2.7 4x4 Bayer -> BGR555 -> RGB555_LUT Mode 3 palette indices."""
    h, w, _ = rgb_u8.shape
    ys = (np.arange(y64_lo, y64_lo + h) & 3)[:, None]
    xs = (np.arange(w) & 3)[None, :]
    d = bayer4[ys, xs].astype(np.int32)
    r5 = np.minimum(31, (rgb_u8[:, :, 0].astype(np.int32) + d) >> 3)
    g5 = np.minimum(31, (rgb_u8[:, :, 1].astype(np.int32) + d) >> 3)
    b5 = np.minimum(31, (rgb_u8[:, :, 2].astype(np.int32) + d) >> 3)
    bgr555 = (b5 << 10) | (g5 << 5) | r5
    return rgb555_lut[bgr555]


def mode3_to_rgb888(idx_2d: np.ndarray, cgram_pal: np.ndarray) -> np.ndarray:
    """Decode Mode 3 palette indices via SNES CGRAM BGR555 -> exact bsnes RGB888 (bit-replicated 5->8)."""
    bgr = cgram_pal[idx_2d].astype(np.uint16)
    r5 = (bgr & 31).astype(np.uint8)
    g5 = ((bgr >> 5) & 31).astype(np.uint8)
    b5 = ((bgr >> 10) & 31).astype(np.uint8)
    r8 = (r5 << 3) | (r5 >> 2)
    g8 = (g5 << 3) | (g5 >> 2)
    b8 = (b5 << 3) | (b5 >> 2)
    return np.stack([r8, g8, b8], axis=-1)


def _get_block_ada(model: PFDFModel, t_slot: int, coat_id: int) -> List[Tuple[np.ndarray, np.ndarray]]:
    table = model.ada_tables[t_slot * 6 + coat_id]  # [480, 2]
    slices = []
    pos = 0
    for c in BLOCK_CHANNELS:
        sl = table[pos : pos + c]
        slices.append((sl[:, 0], sl[:, 1]))
        pos += c
    return slices


def _run_ds_block(
    x_u8: np.ndarray,
    dw_rec: DWRecord,
    pw_rec: PWRecord,
    gain_q12: np.ndarray,
    shift_q5: np.ndarray,
    model: PFDFModel,
    y_in_lo: int = 0,
    y_out_lo: int = 0,
    y_out_hi: int | None = None,
    h_full: int | None = None,
) -> np.ndarray:
    h = run_dw3x3(x_u8, dw_rec, y_in_lo=y_in_lo, y_out_lo=y_out_lo, y_out_hi=y_out_hi, h_full=h_full)
    h = run_rmsnorm_ada(h, gain_q12, shift_q5, model.invsqrt_lo, model.invsqrt_hi)
    h = model.silu_lut[h]
    h = run_pw(h, pw_rec)
    if h_full is None:
        x_crop = x_u8
    else:
        y_hi = (h_full - 1) if y_out_hi is None else y_out_hi
        x_crop = x_u8[y_out_lo - y_in_lo : y_hi - y_in_lo + 1]
    return run_res_add(x_crop, h)


def _apply_rf_update(x_slice: np.ndarray, pred_u8: np.ndarray, alpha_q15: int) -> Tuple[np.ndarray, np.ndarray]:
    """Exact SPEC.md §2.6 Rectified Flow step update.
    Returns (x_next_u8 in Q2.5+128, display_rgb_patch_u8 in 0..255).
    """
    if alpha_q15 == 0:
        x_next = (np.clip((pred_u8.astype(np.int32) - 128 + 2) >> 2, -128, 127) + 128).astype(np.uint8)
        return x_next, pred_u8.copy()
    xt_q7 = (x_slice.astype(np.int64) - 128) << 2
    x1_q7 = pred_u8.astype(np.int64) - 128
    diff_q7 = x1_q7 - xt_q7
    delta_q7 = (diff_q7 * int(alpha_q15)) >> 15
    xn_q7 = xt_q7 + delta_q7
    x_next = (np.clip((xn_q7 + 2) >> 2, -128, 127) + 128).astype(np.uint8)
    rgb_p = np.clip(xn_q7 + 128, 0, 255).astype(np.uint8)
    return x_next, rgb_p


def run_step(
    model: PFDFModel,
    x_state: np.ndarray,
    t_slot: int,
    coat_id: int,
    alpha_q15: int,
    strip_tiled: bool = True,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Run ONE complete denoising step (`V_CMD=1, 2, 3`).

    Returns:
      x_next: uint8 [32, 32, 12] updated X_STATE
      rgb64:  uint8 [64, 64, 3] display RGB888 before Bayer
      idx64:  uint8 [64, 64] exact Mode 3 palette indices (4..255)
    """
    recs = model.records
    ada = _get_block_ada(model, t_slot, coat_id)

    # V_CMD=1: Encoder 32 -> 16 -> 8 -> 4
    h = run_pw(x_state, recs[0])  # stem32
    skip32 = _run_ds_block(h, recs[1], recs[2], ada[0][0], ada[0][1], model)

    h = run_avgpool2x2(skip32)
    h = run_pw(h, recs[3])  # down16
    skip16 = _run_ds_block(h, recs[4], recs[5], ada[1][0], ada[1][1], model)

    h = run_avgpool2x2(skip16)
    h = run_pw(h, recs[6])  # down8
    h = run_res_add(h, model.pos_8x8_u8)
    h = _run_ds_block(h, recs[7], recs[8], ada[2][0], ada[2][1], model)
    skip8 = _run_ds_block(h, recs[9], recs[10], ada[3][0], ada[3][1], model)

    h = run_avgpool2x2(skip8)
    h = run_pw(h, recs[11])  # down4
    h = run_res_add(h, model.pos_4x4_u8)

    # V_CMD=2: Bottleneck 4x4 + Decoder 8 -> 16
    h = _run_ds_block(h, recs[12], recs[13], ada[4][0], ada[4][1], model)
    h = _run_ds_block(h, recs[14], recs[15], ada[5][0], ada[5][1], model)

    h = run_pw(h, recs[16])  # up8
    h = run_bilinear2x(h)
    h = run_res_add(h, skip8)
    h = _run_ds_block(h, recs[17], recs[18], ada[6][0], ada[6][1], model)
    h = _run_ds_block(h, recs[19], recs[20], ada[7][0], ada[7][1], model)

    h = run_pw(h, recs[21])  # up16
    h = run_bilinear2x(h)
    h = run_res_add(h, skip16)
    h = _run_ds_block(h, recs[22], recs[23], ada[8][0], ada[8][1], model)

    res16_dec = run_pw(h, recs[24])  # up32 -> 16x16x16

    zero_shift = np.zeros(16, dtype=np.int16)
    x_next = x_state.copy()

    if not strip_tiled:
        s_in = run_bilinear2x(res16_dec)
        s_in = run_res_add(s_in, skip32)
        s_out = _run_ds_block(s_in, recs[25], recs[26], ada[9][0], ada[9][1], model)
        s_out = run_rmsnorm_ada(s_out, model.out_norm_gamma_q12, zero_shift, model.invsqrt_lo, model.invsqrt_hi)
        s_out = model.silu_lut[s_out]
        pred_u8 = run_pw(s_out, recs[27])  # head (out_mode=1)
        x_next, rgb_p = _apply_rf_update(x_state, pred_u8, alpha_q15)
        rgb64 = unpatchify_hwc(rgb_p)
        idx64 = rgb64_to_mode3(rgb64, model.bayer4, model.rgb555_lut, y64_lo=0)
        return x_next, rgb64, idx64

    # V_CMD=3: Exact 8-Strip Decoder Scan-Wave (strip = 0..7)
    rgb64 = np.empty((64, 64, 3), dtype=np.uint8)
    idx64 = np.empty((64, 64), dtype=np.uint8)
    for strip in range(8):
        y32_lo = 4 * strip
        y32_hi = y32_lo + 3
        y32_in_lo = max(0, y32_lo - 1)
        y32_in_hi = min(31, y32_hi + 1)

        s_in = run_bilinear2x(res16_dec, y_out_lo=y32_in_lo, y_out_hi=y32_in_hi)
        s_in = run_res_add(s_in, skip32[y32_in_lo : y32_in_hi + 1])
        s_out = _run_ds_block(
            s_in, recs[25], recs[26], ada[9][0], ada[9][1], model,
            y_in_lo=y32_in_lo, y_out_lo=y32_lo, y_out_hi=y32_hi, h_full=32,
        )
        s_out = run_rmsnorm_ada(s_out, model.out_norm_gamma_q12, zero_shift, model.invsqrt_lo, model.invsqrt_hi)
        s_out = model.silu_lut[s_out]
        pred_u8 = run_pw(s_out, recs[27])  # [4, 32, 12]

        xn_strip, rgb_p_strip = _apply_rf_update(x_next[y32_lo : y32_hi + 1], pred_u8, alpha_q15)
        x_next[y32_lo : y32_hi + 1] = xn_strip

        y64_lo = 8 * strip
        rgb_strip = unpatchify_hwc(rgb_p_strip)  # [8, 64, 3]
        idx_strip = rgb64_to_mode3(rgb_strip, model.bayer4, model.rgb555_lut, y64_lo=y64_lo)
        rgb64[y64_lo : y64_lo + 8] = rgb_strip
        idx64[y64_lo : y64_lo + 8] = idx_strip

    return x_next, rgb64, idx64


def generate_trajectory(
    model: PFDFModel,
    seed_u16: int,
    coat_id: int,
    n_steps: int = 6,
    strip_tiled: bool = True,
) -> Dict:
    """Run complete SNES diffusion trajectory from pure noise (Step 0) through Step n_steps (4 or 6)."""
    assert n_steps in (4, 6), f"Unsupported n_steps: {n_steps}"
    assert 0 <= coat_id < 6
    slots = SCHEDULE_6_SLOTS if n_steps == 6 else SCHEDULE_4_SLOTS
    alphas = SCHEDULE_6_ALPHAS_Q15 if n_steps == 6 else SCHEDULE_4_ALPHAS_Q15

    x_state = init_noise_xstate(seed_u16, model.gauss_lut)
    rgb0 = xstate_to_rgb64_step0(x_state)
    idx0 = rgb64_to_mode3(rgb0, model.bayer4, model.rgb555_lut, y64_lo=0)
    snes0 = mode3_to_rgb888(idx0, model.cgram_pal)

    steps_out = [
        {
            "step": 0,
            "t_slot": -1,
            "alpha_q15": -1,
            "rgb64": rgb0,
            "idx64": idx0,
            "snes_rgb64": snes0,
            "fb_sha256": hashlib.sha256(idx0.tobytes()).hexdigest(),
            "x_sha256": hashlib.sha256(x_state.tobytes()).hexdigest(),
        }
    ]

    for k in range(n_steps):
        x_state, rgb_k, idx_k = run_step(
            model, x_state, t_slot=slots[k], coat_id=coat_id, alpha_q15=alphas[k], strip_tiled=strip_tiled
        )
        snes_k = mode3_to_rgb888(idx_k, model.cgram_pal)
        steps_out.append(
            {
                "step": k + 1,
                "t_slot": slots[k],
                "alpha_q15": alphas[k],
                "rgb64": rgb_k,
                "idx64": idx_k,
                "snes_rgb64": snes_k,
                "fb_sha256": hashlib.sha256(idx_k.tobytes()).hexdigest(),
                "x_sha256": hashlib.sha256(x_state.tobytes()).hexdigest(),
            }
        )

    return {
        "seed": int(seed_u16),
        "coat_id": int(coat_id),
        "coat_name": COAT_NAMES[coat_id],
        "n_steps": n_steps,
        "steps": steps_out,
    }


def verify_strip_parity(model: PFDFModel, seed_u16: int = 1, coat_id: int = 0, n_steps: int = 6) -> bool:
    """Assert 100% bit-exact parity between 8-strip scan-wave and full-frame execution."""
    t_strip = generate_trajectory(model, seed_u16, coat_id, n_steps=n_steps, strip_tiled=True)
    t_full = generate_trajectory(model, seed_u16, coat_id, n_steps=n_steps, strip_tiled=False)
    for s1, s2 in zip(t_strip["steps"], t_full["steps"]):
        assert s1["fb_sha256"] == s2["fb_sha256"], f"Step {s1['step']} fb mismatch!"
        assert s1["x_sha256"] == s2["x_sha256"], f"Step {s1['step']} x_state mismatch!"
        assert np.array_equal(s1["idx64"], s2["idx64"])
    return True
