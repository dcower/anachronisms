"""Bit-exact pure-integer SNES SuperFX (GSU-2) reference inference engine (`PCFX` v1).

Implements BOTH full-frame and 8-row overlap strip-tiled inference matching
`snes-persian-gen/ml/SPEC.md` and `snes-persian-gen/rom/src/gsu_catgan.asm` bit-for-bit.
Zero floating-point math is used anywhere during inference.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct
from typing import List, Tuple

import numpy as np


@dataclass
class PWLayer:
    c_in: int
    c_out: int
    pre_shift: int
    out_mode: int  # 0 = int8+128, 1 = uint8 (0..255)
    bias_folded: np.ndarray  # int32 [c_out]
    mult_q15: np.ndarray     # int16 [c_out]
    w_u8: np.ndarray         # uint8 [c_out, c_in] (unpacked from [c_out/4, c_in, 4])


@dataclass
class DWLayer:
    c: int
    pre_shift: int
    out_mode: int
    bias_folded: np.ndarray  # int32 [c]
    mult_q15: np.ndarray     # int16 [c]
    w_u8: np.ndarray         # uint8 [c, 9]


@dataclass
class BlockRec:
    dw_conv: DWLayer
    norm_gamma_q12: np.ndarray  # int16 [c]
    ada_proj: PWLayer
    pw1: PWLayer
    pw2: PWLayer


@dataclass
class PCFXModel:
    version: int
    flags: int
    z_dim: int
    w_dim: int
    map_layers: int
    num_classes: int
    n_stages: int
    trunc_psi_q15: int
    ch: Tuple[int, ...]
    mid: Tuple[int, ...]
    blk: Tuple[int, ...]

    rgb555_lut: np.ndarray    # uint8 [32768]
    cgram_pal: np.ndarray     # uint16 [256]
    silu_lut: np.ndarray      # uint8 [256]
    gauss_lut: np.ndarray     # uint8 [256]
    invsqrt_lo: np.ndarray    # int16 [256]
    invsqrt_hi: np.ndarray    # int16 [256]
    bayer4_d3: np.ndarray     # uint8 [4, 4]

    class_emb_i8: np.ndarray  # int8 [num_classes, w_dim]
    w_avg_i8: np.ndarray      # int8 [w_dim]
    map_fcs: List[PWLayer]
    const_4x4_u8: np.ndarray  # uint8 [4, 4, ch0]
    up_projs: List[PWLayer | None]
    stages: List[List[BlockRec]]
    out_norm_gamma_q12: np.ndarray  # int16 [ch4]
    to_rgb: PWLayer


def _read_pw(buf: bytes, off: int) -> Tuple[PWLayer, int]:
    c_in, c_out, pre_shift, out_mode, res = struct.unpack_from("<HHbBH", buf, off)
    assert res == 0 and c_out % 4 == 0, f"Bad PW header at {off}"
    off += 8
    bias_folded = np.frombuffer(buf, dtype="<i4", count=c_out, offset=off).copy()
    off += c_out * 4
    mult_q15 = np.frombuffer(buf, dtype="<i2", count=c_out, offset=off).copy()
    off += c_out * 2
    w_inter = np.frombuffer(buf, dtype=np.uint8, count=c_out * c_in, offset=off).reshape(c_out // 4, c_in, 4)
    off += c_out * c_in
    # Unpack [c_out/4, c_in, 4] -> [c_out, c_in]
    w_u8 = np.ascontiguousarray(w_inter.transpose(0, 2, 1).reshape(c_out, c_in))
    return PWLayer(c_in, c_out, int(pre_shift), int(out_mode), bias_folded, mult_q15, w_u8), off


def _read_dw(buf: bytes, off: int) -> Tuple[DWLayer, int]:
    c, k, pre_shift, out_mode, res = struct.unpack_from("<HHbBH", buf, off)
    assert k == 9 and res == 0, f"Bad DW header at {off}"
    off += 8
    bias_folded = np.frombuffer(buf, dtype="<i4", count=c, offset=off).copy()
    off += c * 4
    mult_q15 = np.frombuffer(buf, dtype="<i2", count=c, offset=off).copy()
    off += c * 2
    w_u8 = np.frombuffer(buf, dtype=np.uint8, count=c * 9, offset=off).reshape(c, 9).copy()
    off += c * 9
    return DWLayer(c, int(pre_shift), int(out_mode), bias_folded, mult_q15, w_u8), off


def parse_pcfx(buf: bytes) -> PCFXModel:
    assert len(buf) >= 64 and buf[:4] == b"PCFX", "Invalid PCFX magic"
    ver, flags = struct.unpack_from("<HH", buf, 4)
    assert ver == 1, f"Unsupported PCFX version {ver}"
    z_dim, w_dim, map_layers, num_classes, n_stages, res0, trunc_psi_q15 = struct.unpack_from("<BBBBBBH", buf, 8)
    ch = struct.unpack_from("<5B", buf, 16)
    mid = struct.unpack_from("<5B", buf, 21)
    blk = struct.unpack_from("<5B", buf, 26)
    lut_off, w_off, total_bytes = struct.unpack_from("<III", buf, 32)
    assert total_bytes == len(buf), f"total_bytes {total_bytes} != file len {len(buf)}"
    assert n_stages == 5

    # LUT section
    o = lut_off
    rgb555_lut = np.frombuffer(buf, dtype=np.uint8, count=32768, offset=o).copy(); o += 32768
    cgram_pal = np.frombuffer(buf, dtype="<u2", count=256, offset=o).copy(); o += 512
    silu_lut = np.frombuffer(buf, dtype=np.uint8, count=256, offset=o).copy(); o += 256
    gauss_lut = np.frombuffer(buf, dtype=np.uint8, count=256, offset=o).copy(); o += 256
    invsqrt_lo = np.frombuffer(buf, dtype="<i2", count=256, offset=o).copy(); o += 512
    invsqrt_hi = np.frombuffer(buf, dtype="<i2", count=256, offset=o).copy(); o += 512
    bayer_raw = np.frombuffer(buf, dtype=np.uint8, count=32, offset=o).copy(); o += 32
    assert o == w_off, f"LUT end {o} != weights_offset {w_off}"
    bayer4_d3 = bayer_raw[:16].reshape(4, 4).copy()

    # Weights section
    o = w_off
    class_emb_i8 = np.frombuffer(buf, dtype=np.int8, count=num_classes * w_dim, offset=o).reshape(num_classes, w_dim).copy()
    o += num_classes * w_dim
    w_avg_i8 = np.frombuffer(buf, dtype=np.int8, count=w_dim, offset=o).copy()
    o += w_dim

    map_fcs = []
    for _ in range(map_layers):
        ly, o = _read_pw(buf, o)
        map_fcs.append(ly)

    const_4x4_u8 = np.frombuffer(buf, dtype=np.uint8, count=16 * ch[0], offset=o).reshape(4, 4, ch[0]).copy()
    o += 16 * ch[0]

    up_projs: List[PWLayer | None] = [None]
    stages: List[List[BlockRec]] = []
    for s in range(n_stages):
        if s > 0:
            up, o = _read_pw(buf, o)
            up_projs.append(up)
        blks_s = []
        for _ in range(blk[s]):
            dw, o = _read_dw(buf, o)
            ng = np.frombuffer(buf, dtype="<i2", count=ch[s], offset=o).copy(); o += ch[s] * 2
            ada, o = _read_pw(buf, o)
            pw1, o = _read_pw(buf, o)
            pw2, o = _read_pw(buf, o)
            blks_s.append(BlockRec(dw, ng, ada, pw1, pw2))
        stages.append(blks_s)

    out_norm_gamma_q12 = np.frombuffer(buf, dtype="<i2", count=ch[4], offset=o).copy(); o += ch[4] * 2
    to_rgb, o = _read_pw(buf, o)
    assert o == len(buf), f"Weights end {o} != EOF {len(buf)}"

    return PCFXModel(
        version=ver, flags=flags, z_dim=z_dim, w_dim=w_dim, map_layers=map_layers,
        num_classes=num_classes, n_stages=n_stages, trunc_psi_q15=trunc_psi_q15,
        ch=ch, mid=mid, blk=blk,
        rgb555_lut=rgb555_lut, cgram_pal=cgram_pal, silu_lut=silu_lut,
        gauss_lut=gauss_lut, invsqrt_lo=invsqrt_lo, invsqrt_hi=invsqrt_hi,
        bayer4_d3=bayer4_d3,
        class_emb_i8=class_emb_i8, w_avg_i8=w_avg_i8, map_fcs=map_fcs,
        const_4x4_u8=const_4x4_u8, up_projs=up_projs, stages=stages,
        out_norm_gamma_q12=out_norm_gamma_q12, to_rgb=to_rgb,
    )


def load_pcfx(path: str) -> PCFXModel:
    with open(path, "rb") as f:
        return parse_pcfx(f.read())


# ---- Bit-Exact Fixed-Point Primitives ----

def prng_z(seed_u16: int, gauss_lut: np.ndarray, z_dim: int = 32) -> np.ndarray:
    state = (int(seed_u16) ^ 0xACE1) & 0xFFFF
    z = np.empty(z_dim, dtype=np.uint8)
    for i in range(z_dim):
        state = (state * 25173 + 13849) & 0xFFFF
        z[i] = gauss_lut[state >> 8]
    return z


def _requantize(acc_i32: np.ndarray, pre_shift: int, mult_q15: np.ndarray, out_mode: int) -> np.ndarray:
    acc = acc_i32.astype(np.int64)
    if pre_shift >= 0:
        v16 = np.clip(acc >> pre_shift, -32768, 32767)
    else:
        v16 = np.clip(acc << (-pre_shift), -32768, 32767)
    # Exact GSU-2 FMULT + ADC #0
    y = (v16 * mult_q15.astype(np.int64) + 32768) >> 16
    if out_mode == 0:
        return (np.clip(y, -128, 127) + 128).astype(np.uint8)
    return np.clip(y, 0, 255).astype(np.uint8)


def pw_apply(x_u8: np.ndarray, layer: PWLayer) -> np.ndarray:
    """Apply PWLayer to [..., c_in] uint8 tensor -> [..., c_out] uint8 tensor."""
    orig_shape = x_u8.shape[:-1]
    a = x_u8.reshape(-1, layer.c_in).astype(np.int64)
    w = layer.w_u8.astype(np.int64)  # [c_out, c_in]
    sum_aw = a @ w.T                 # [N, c_out]
    sum_a = a.sum(axis=1, keepdims=True)  # [N, 1]
    acc = sum_aw - (sum_a << 7) + layer.bias_folded.astype(np.int64)[None, :]
    out = _requantize(acc, layer.pre_shift, layer.mult_q15[None, :], layer.out_mode)
    return out.reshape(*orig_shape, layer.c_out)


def dw_conv3x3_window(
    x_u8: np.ndarray,
    layer: DWLayer,
    h_full: int,
    y_in_lo: int,
    y_out_lo: int,
    y_out_hi: int,
) -> np.ndarray:
    """Bit-exact depthwise 3x3 conv producing global rows [y_out_lo .. y_out_hi] inclusive."""
    w_full = x_u8.shape[1]
    c = layer.c
    h_out = y_out_hi - y_out_lo + 1
    sum_aw = np.zeros((h_out, w_full, c), dtype=np.int64)
    sum_a = np.zeros((h_out, w_full, c), dtype=np.int64)
    w_u8 = layer.w_u8.astype(np.int64)  # [c, 9]

    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            k = (dy + 1) * 3 + (dx + 1)
            tap = np.full((h_out, w_full, c), 128, dtype=np.int64)
            for oy in range(h_out):
                gy = y_out_lo + oy + dy
                if 0 <= gy < h_full:
                    iy = gy - y_in_lo
                    if dx == -1:
                        tap[oy, 1:, :] = x_u8[iy, :-1, :]
                    elif dx == 0:
                        tap[oy, :, :] = x_u8[iy, :, :]
                    else:
                        tap[oy, :-1, :] = x_u8[iy, 1:, :]
            sum_aw += tap * w_u8[:, k][None, None, :]
            sum_a += tap

    acc = sum_aw - (sum_a << 7) + layer.bias_folded.astype(np.int64)[None, None, :]
    return _requantize(acc, layer.pre_shift, layer.mult_q15[None, None, :], layer.out_mode)


def rmsnorm_ada(
    h_u8: np.ndarray,
    fused_gain_q12: np.ndarray,
    fused_shift_q5: np.ndarray,
    invsqrt_lo: np.ndarray,
    invsqrt_hi: np.ndarray,
) -> np.ndarray:
    """Exact per-pixel Channel-RMSNorm + fused AdaMod (zero shift loops, matches GSU-2 FMULT)."""
    h_i8 = h_u8.astype(np.int64) - 128  # [..., C]
    c = h_i8.shape[-1]
    sum_sq = (h_i8 * h_i8).sum(axis=-1)  # [...]
    if c == 16:
        mean_sq = sum_sq >> 4
    elif c == 32:
        mean_sq = sum_sq >> 5
    elif c == 64:
        mean_sq = sum_sq >> 6
    elif c == 48:
        mean_sq = ((sum_sq >> 5) * 21845) >> 15
    elif c == 96:
        mean_sq = ((sum_sq >> 6) * 21845) >> 15
    else:
        raise ValueError(f"Unsupported channel count C={c} for exact mean_sq")

    lo_idx = np.clip(mean_sq, 0, 255)
    hi_idx = np.clip(mean_sq >> 6, 0, 255)
    inv_rms = np.where(mean_sq < 256, invsqrt_lo[lo_idx], invsqrt_hi[hi_idx]).astype(np.int64)

    # h_norm_q8 = ((h_i8 << 8) * inv_rms_q11) >> 16
    h_norm_q8 = ((h_i8 << 8) * inv_rms[..., None]) >> 16
    # y = ((h_norm_q8 * fused_gain_q12) >> 15) + fused_shift_q5
    y = ((h_norm_q8 * fused_gain_q12.astype(np.int64)) >> 15) + fused_shift_q5.astype(np.int64)
    return (np.clip(y, -128, 127) + 128).astype(np.uint8)


def bilinear_2x_window(
    src_u8: np.ndarray,
    src_y0: int,
    h_src_full: int,
    dst_y_lo: int,
    dst_y_hi: int,
) -> np.ndarray:
    """Exact integer bilinear 2x upsample (align_corners=False) for global dst rows [dst_y_lo..dst_y_hi]."""
    w_src = src_u8.shape[1]
    c = src_u8.shape[2]
    w_dst = w_src * 2
    h_dst = dst_y_hi - dst_y_lo + 1
    out = np.empty((h_dst, w_dst, c), dtype=np.uint8)

    xs = np.arange(w_dst)
    xi0 = xs >> 1
    xi1 = np.where((xs & 1) == 0, np.maximum(0, xi0 - 1), np.minimum(w_src - 1, xi0 + 1))

    for oy, yo in enumerate(range(dst_y_lo, dst_y_hi + 1)):
        yi0 = yo >> 1
        yi1 = max(0, yi0 - 1) if (yo & 1) == 0 else min(h_src_full - 1, yi0 + 1)
        r0 = src_u8[yi0 - src_y0].astype(np.int64)
        r1 = src_u8[yi1 - src_y0].astype(np.int64)
        p00 = r0[xi0]
        p01 = r0[xi1]
        p10 = r1[xi0]
        p11 = r1[xi1]
        out[oy] = ((9 * p00 + 3 * p01 + 3 * p10 + p11 + 8) >> 4).astype(np.uint8)
    return out


def residual_add(x_u8: np.ndarray, h_u8: np.ndarray) -> np.ndarray:
    y = (x_u8.astype(np.int64) - 128) + (h_u8.astype(np.int64) - 128)
    return (np.clip(y, -128, 127) + 128).astype(np.uint8)


def map_and_precompute_styles(
    model: PCFXModel, seed_u16: int, coat_id: int
) -> List[List[Tuple[np.ndarray, np.ndarray]]]:
    """Run PRNG -> Mapping MLP -> truncation -> precompute fused (gain_q12, shift_q5) for every block."""
    assert 0 <= coat_id < model.num_classes
    z_u8 = prng_z(seed_u16, model.gauss_lut, model.z_dim)

    h_u8 = pw_apply(z_u8, model.map_fcs[0])
    # Add class embedding
    h_i8 = np.clip((h_u8.astype(np.int64) - 128) + model.class_emb_i8[coat_id].astype(np.int64), -128, 127)
    h_u8 = (h_i8 + 128).astype(np.uint8)

    for l in range(1, model.map_layers):
        h_u8 = model.silu_lut[h_u8]
        h_u8 = pw_apply(h_u8, model.map_fcs[l])

    # Truncation (exact FMULT; ROL)
    diff = (h_u8.astype(np.int64) - 128) - model.w_avg_i8.astype(np.int64)
    w_i8 = np.clip(model.w_avg_i8.astype(np.int64) + ((diff * model.trunc_psi_q15) >> 15), -128, 127)
    w_silu_u8 = model.silu_lut[(w_i8 + 128).astype(np.uint8)]

    styles: List[List[Tuple[np.ndarray, np.ndarray]]] = []
    for s in range(model.n_stages):
        st_s = []
        c = model.ch[s]
        for blk in model.stages[s]:
            ada_u8 = pw_apply(w_silu_u8, blk.ada_proj)
            shift_q5 = (ada_u8[:c].astype(np.int64) - 128).astype(np.int16)
            scale_i8 = (ada_u8[c:2 * c].astype(np.int64) - 128)
            gain_q12 = np.clip((blk.norm_gamma_q12.astype(np.int64) * (32 + scale_i8)) >> 5, -32768, 32767).astype(np.int16)
            st_s.append((gain_q12, shift_q5))
        styles.append(st_s)
    return styles


def _run_block_window(
    x_u8: np.ndarray,
    blk: BlockRec,
    gain_q12: np.ndarray,
    shift_q5: np.ndarray,
    model: PCFXModel,
    h_full: int,
    y_in_lo: int,
    y_out_lo: int,
    y_out_hi: int,
) -> np.ndarray:
    h = dw_conv3x3_window(x_u8, blk.dw_conv, h_full, y_in_lo, y_out_lo, y_out_hi)
    h = rmsnorm_ada(h, gain_q12, shift_q5, model.invsqrt_lo, model.invsqrt_hi)
    h = pw_apply(h, blk.pw1)
    h = model.silu_lut[h]
    h = pw_apply(h, blk.pw2)
    x_crop = x_u8[y_out_lo - y_in_lo : y_out_hi - y_in_lo + 1]
    return residual_add(x_crop, h)


def rgb_to_mode3_strip(
    rgb_u8: np.ndarray, y_lo: int, model: PCFXModel
) -> Tuple[np.ndarray, np.ndarray]:
    """Apply 4x4 Bayer dither -> BGR555 -> RGB555_LUT -> Mode 3 palette indices & decoded RGB24."""
    h, w, _ = rgb_u8.shape
    ys = (np.arange(y_lo, y_lo + h) & 3)[:, None]
    xs = (np.arange(w) & 3)[None, :]
    d = model.bayer4_d3[ys, xs].astype(np.int32)

    r5 = np.minimum(31, (rgb_u8[:, :, 0].astype(np.int32) + d) >> 3)
    g5 = np.minimum(31, (rgb_u8[:, :, 1].astype(np.int32) + d) >> 3)
    b5 = np.minimum(31, (rgb_u8[:, :, 2].astype(np.int32) + d) >> 3)
    bgr555 = (b5 << 10) | (g5 << 5) | r5
    idx = model.rgb555_lut[bgr555]  # uint8 in 4..255

    pal = model.cgram_pal[idx]
    pr = ((pal & 0x1F) << 3) | ((pal & 0x1F) >> 2)
    pg = (((pal >> 5) & 0x1F) << 3) | (((pal >> 5) & 0x1F) >> 2)
    pb = (((pal >> 10) & 0x1F) << 3) | (((pal >> 10) & 0x1F) >> 2)
    snes_rgb = np.stack([pr, pg, pb], axis=-1).astype(np.uint8)
    return idx, snes_rgb


def infer_full(model: PCFXModel, seed_u16: int, coat_id: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Full-frame pure-integer reference inference.
    Returns (mode3_idx[64,64], snes_rgb[64,64,3], raw_rgb[64,64,3]).
    """
    styles = map_and_precompute_styles(model, seed_u16, coat_id)
    x = model.const_4x4_u8.copy()
    for s in range(model.n_stages):
        res = 4 << s
        if s > 0:
            x = pw_apply(x, model.up_projs[s])
            x = bilinear_2x_window(x, 0, res >> 1, 0, res - 1)
        for b_idx, blk in enumerate(model.stages[s]):
            gain, shift = styles[s][b_idx]
            x = _run_block_window(x, blk, gain, shift, model, res, 0, 0, res - 1)

    zero_shift = np.zeros(model.ch[4], dtype=np.int16)
    x = rmsnorm_ada(x, model.out_norm_gamma_q12, zero_shift, model.invsqrt_lo, model.invsqrt_hi)
    x = model.silu_lut[x]
    rgb4 = pw_apply(x, model.to_rgb)
    raw_rgb = rgb4[:, :, :3]
    mode3_idx, snes_rgb = rgb_to_mode3_strip(raw_rgb, 0, model)
    return mode3_idx, snes_rgb, raw_rgb


def infer_striped(model: PCFXModel, seed_u16: int, coat_id: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bit-exact 8-row overlap strip-tiled inference matching 64 KB SRAM SuperFX GSU-2 execution.
    Returns (mode3_idx[64,64], snes_rgb[64,64,3], raw_rgb[64,64,3]).
    """
    assert model.blk[3] == 1 and model.blk[4] == 1, "Strip tiling spec assumes blk[3]=blk[4]=1"
    styles = map_and_precompute_styles(model, seed_u16, coat_id)

    # Global stages 0 (4x4), 1 (8x8), 2 (16x16)
    x = model.const_4x4_u8.copy()
    for s in range(3):
        res = 4 << s
        if s > 0:
            x = pw_apply(x, model.up_projs[s])
            x = bilinear_2x_window(x, 0, res >> 1, 0, res - 1)
        for b_idx, blk in enumerate(model.stages[s]):
            gain, shift = styles[s][b_idx]
            x = _run_block_window(x, blk, gain, shift, model, res, 0, 0, res - 1)

    # Resident 16x16x32 buffer (8 KB in SRAM!) after up_proj[3]
    res16_u8 = pw_apply(x, model.up_projs[3])  # [16, 16, 32]

    mode3_full = np.empty((64, 64), dtype=np.uint8)
    snes_full = np.empty((64, 64, 3), dtype=np.uint8)
    raw_full = np.empty((64, 64, 3), dtype=np.uint8)
    zero_shift = np.zeros(model.ch[4], dtype=np.int16)

    for strip in range(8):
        y64_lo = strip * 8
        y64_hi = y64_lo + 7
        y64_in_lo = max(0, y64_lo - 1)
        y64_in_hi = min(63, y64_hi + 1)

        y32_out_lo = max(0, (y64_in_lo - 1) >> 1)
        y32_out_hi = min(31, (y64_in_hi + 1) >> 1)
        y32_in_lo = max(0, y32_out_lo - 1)
        y32_in_hi = min(31, y32_out_hi + 1)

        # Stage 3 (32x32) strip
        x32_in = bilinear_2x_window(res16_u8, 0, 16, y32_in_lo, y32_in_hi)
        g3, s3 = styles[3][0]
        x32_out = _run_block_window(x32_in, model.stages[3][0], g3, s3, model, 32, y32_in_lo, y32_out_lo, y32_out_hi)
        x32_proj = pw_apply(x32_out, model.up_projs[4])

        # Stage 4 (64x64) strip
        x64_in = bilinear_2x_window(x32_proj, y32_out_lo, 32, y64_in_lo, y64_in_hi)
        g4, s4 = styles[4][0]
        x64_out = _run_block_window(x64_in, model.stages[4][0], g4, s4, model, 64, y64_in_lo, y64_lo, y64_hi)

        # Output head -> Bayer -> RGB555 LUT
        h = rmsnorm_ada(x64_out, model.out_norm_gamma_q12, zero_shift, model.invsqrt_lo, model.invsqrt_hi)
        h = model.silu_lut[h]
        rgb4 = pw_apply(h, model.to_rgb)
        raw_strip = rgb4[:, :, :3]
        idx_strip, snes_strip = rgb_to_mode3_strip(raw_strip, y64_lo, model)

        mode3_full[y64_lo : y64_hi + 1] = idx_strip
        snes_full[y64_lo : y64_hi + 1] = snes_strip
        raw_full[y64_lo : y64_hi + 1] = raw_strip

    return mode3_full, snes_full, raw_full


def fb_sha256(mode3_idx: np.ndarray) -> str:
    return hashlib.sha256(mode3_idx.tobytes()).hexdigest()
