"""Export trained SNESCatGenerator to bit-exact `PCFX` v1 binary (`out/persian_snes.bin`).

Also builds:
  - Optimal 252-color SNES BGR555 Persian cat palette (indices 4..255; 0..3 HUD reserved)
  - 32,768-byte BGR555 -> Mode 3 palette LUT
  - Exact shared LUTs (SILU_LUT, GAUSS_LUT, INVSQRT_LO/HI, BAYER4_D3)
  - Synthetic smoke exporter (`--synthetic`) for immediate ROM bring-up & parity testing.
"""
from __future__ import annotations

import argparse
import io
import math
import os
import struct
from typing import Tuple

import numpy as np
import torch

from model import Q25_SCALE, SNESCatGenerator

DATA_DIR = "/Users/dcower/diffusion/data_v2"

HUD_PALETTE_BGR555 = np.array([0x1041, 0x7FFF, 0x273F, 0x45EE], dtype=np.uint16)

BAYER4_D3 = np.array(
    [
        [0, 4, 1, 5],
        [6, 2, 7, 3],
        [1, 5, 0, 4],
        [7, 3, 6, 2],
    ],
    dtype=np.uint8,
)


def _clamp_i8(v: int) -> int:
    return max(-128, min(127, int(v)))


def build_shared_luts() -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build exact SPEC.md Section 4 LUTs: SILU, GAUSS, INVSQRT_LO, INVSQRT_HI, BAYER4_DUP."""
    # 1. SILU_LUT[256] (uint8: a_u8 -> a_u8)
    silu_lut = np.empty(256, dtype=np.uint8)
    for u in range(256):
        x = (u - 128) / 32.0
        y = x / (1.0 + math.exp(-x))
        silu_lut[u] = _clamp_i8(round(y * 32.0)) + 128

    # 2. GAUSS_LUT[256] (uint8: idx -> z_u8 in Q2.5 + 128)
    ps = torch.tensor([(i + 0.5) / 256.0 for i in range(256)], dtype=torch.float64)
    zs = torch.erfinv(2.0 * ps - 1.0) * math.sqrt(2.0)
    gauss_lut = np.array([_clamp_i8(round(float(z) * 32.0)) + 128 for z in zs], dtype=np.uint8)

    # 3. INVSQRT_LO[256] & INVSQRT_HI[256] (int16 LE)
    invsqrt_lo = np.empty(256, dtype="<i2")
    invsqrt_hi = np.empty(256, dtype="<i2")
    for m in range(256):
        invsqrt_lo[m] = min(32767, round(2048.0 * 32.0 / math.sqrt(m + 0.1024)))
    for idx in range(256):
        m_mid = idx * 64 + 32
        invsqrt_hi[idx] = min(32767, round(2048.0 * 32.0 / math.sqrt(m_mid + 0.1024)))

    # 4. BAYER4_DUP[32] (uint8)
    bayer_flat = BAYER4_D3.reshape(-1)
    bayer_dup = np.concatenate([bayer_flat, bayer_flat]).astype(np.uint8)

    return silu_lut, gauss_lut, invsqrt_lo, invsqrt_hi, bayer_dup


def build_persian_palette_and_lut(
    extra_imgs_u8: np.ndarray | None = None,
    seed: int = 42,
    synthetic: bool = False,
) -> Tuple[np.ndarray, np.ndarray]:
    """Learn optimal 252-color SNES BGR555 Persian cat palette (indices 4..255) & 32KB BGR555 LUT."""
    if synthetic or not os.path.exists(os.path.join(DATA_DIR, "persian_aligned_64.npy")):
        # Fast uniform 6x7x6 RGB cube (252 colors) for synthetic smoke tests
        pal = np.zeros(256, dtype="<u2")
        pal[:4] = HUD_PALETTE_BGR555
        idx = 4
        for r in range(6):
            for g in range(7):
                for b in range(6):
                    r5 = round(r * 31 / 5)
                    g5 = round(g * 31 / 6)
                    b5 = round(b * 31 / 5)
                    pal[idx] = (b5 << 10) | (g5 << 5) | r5
                    idx += 1
    else:
        rng = np.random.default_rng(seed)
        p_real = np.load(os.path.join(DATA_DIR, "persian_aligned_64.npy"))
        p_synth = np.load(os.path.join(DATA_DIR, "synth_persian_aligned_64.npy"))
        all_imgs = np.concatenate([p_real, p_synth], axis=0)
        if extra_imgs_u8 is not None and len(extra_imgs_u8) > 0:
            all_imgs = np.concatenate([all_imgs, extra_imgs_u8], axis=0)

        # Sample 180,000 pixels + 40,000 eye/nose-region pixels for crisp facial colors
        flat = all_imgs.reshape(-1, 3)
        pix_global = flat[rng.integers(0, len(flat), size=180_000)]
        face_crop = all_imgs[:, 22:48, 16:48, :].reshape(-1, 3)
        pix_face = face_crop[rng.integers(0, len(face_crop), size=40_000)]
        # Also add a tiny uniform grid so extreme/saturated colors still map cleanly
        g6 = np.linspace(0, 255, 6)
        rr, gg, bb = np.meshgrid(g6, g6, g6, indexing="ij")
        grid_pts = np.stack([rr.ravel(), gg.ravel(), bb.ravel()], axis=-1).astype(np.uint8)
        pts = np.concatenate([pix_global, pix_face, grid_pts], axis=0).astype(np.float32)

        # Perceptual RGB weighting (sqrt([2, 4, 3]) ≈ [1.414, 2.0, 1.732])
        w_rgb = np.array([1.4142, 2.0, 1.7321], dtype=np.float32)
        pts_w = pts * w_rgb[None, :]

        # K-means++ init (252 clusters)
        k = 252
        n = len(pts_w)
        # Subsample 25,000 points for fast k-means++ seeding
        sub = pts_w[rng.integers(0, n, size=25_000)]
        centers = np.empty((k, 3), dtype=np.float32)
        centers[0] = sub[rng.integers(0, len(sub))]
        min_d2 = np.sum((sub - centers[0]) ** 2, axis=1)
        for ci in range(1, k):
            probs = min_d2 / max(1e-12, float(min_d2.sum()))
            chosen = rng.choice(len(sub), p=probs)
            centers[ci] = sub[chosen]
            d2 = np.sum((sub - centers[ci]) ** 2, axis=1)
            min_d2 = np.minimum(min_d2, d2)

        # Lloyd iterations (vectorized mini-batch + full refinement)
        for it in range(25):
            batch = pts_w if it >= 18 else pts_w[rng.integers(0, n, size=60_000)]
            # Squared distances via ||a||^2 + ||b||^2 - 2 a.b
            c_norm2 = np.sum(centers ** 2, axis=1)
            # Chunk to keep RAM low
            assign = np.empty(len(batch), dtype=np.int32)
            for start in range(0, len(batch), 20_000):
                b_sl = batch[start : start + 20_000]
                d = c_norm2[None, :] - 2.0 * (b_sl @ centers.T)
                assign[start : start + 20_000] = np.argmin(d, axis=1)
            for ci in range(k):
                mask = assign == ci
                if np.any(mask):
                    centers[ci] = batch[mask].mean(axis=0)

        rgb_centers = np.clip(np.round(centers / w_rgb[None, :]), 0, 255)
        r5 = np.clip(np.round(rgb_centers[:, 0] * 31.0 / 255.0), 0, 31).astype(np.uint16)
        g5 = np.clip(np.round(rgb_centers[:, 1] * 31.0 / 255.0), 0, 31).astype(np.uint16)
        b5 = np.clip(np.round(rgb_centers[:, 2] * 31.0 / 255.0), 0, 31).astype(np.uint16)
        bgr555 = (b5 << 10) | (g5 << 5) | r5

        # Deduplicate any colliding 15-bit entries by nudging duplicates slightly
        seen = set()
        for ci in range(k):
            val = int(bgr555[ci])
            if val in seen:
                rb, gb, bb_ = val & 31, (val >> 5) & 31, (val >> 10) & 31
                found = False
                for dr in (0, 1, -1, 2, -2):
                    for dg in (0, 1, -1, 2, -2):
                        for db in (0, 1, -1):
                            nr, ng, nb = min(31, max(0, rb + dr)), min(31, max(0, gb + dg)), min(31, max(0, bb_ + db))
                            cand = (nb << 10) | (ng << 5) | nr
                            if cand not in seen:
                                val = cand
                                found = True
                                break
                        if found:
                            break
                    if found:
                        break
                bgr555[ci] = val
            seen.add(val)

        # Sort palette by luminance for a visually clean CGRAM strip
        lum = 0.299 * (bgr555 & 31) + 0.587 * ((bgr555 >> 5) & 31) + 0.114 * ((bgr555 >> 10) & 31)
        bgr555 = bgr555[np.argsort(lum)]

        pal = np.zeros(256, dtype="<u2")
        pal[:4] = HUD_PALETTE_BGR555
        pal[4:] = bgr555

    # Build 32,768-byte BGR555 -> palette index (4..255) LUT
    pal_cat = pal[4:]
    pr = ((pal_cat & 31) * (255.0 / 31.0)).astype(np.float32)
    pg = (((pal_cat >> 5) & 31) * (255.0 / 31.0)).astype(np.float32)
    pb = (((pal_cat >> 10) & 31) * (255.0 / 31.0)).astype(np.float32)
    w_rgb = np.array([1.4142, 2.0, 1.7321], dtype=np.float32)
    pal_w = np.stack([pr, pg, pb], axis=-1) * w_rgb[None, :]  # [252, 3]
    pal_n2 = np.sum(pal_w ** 2, axis=1)

    all_idx = np.arange(32768, dtype=np.int32)
    qr = ((all_idx & 31) * (255.0 / 31.0)).astype(np.float32)
    qg = (((all_idx >> 5) & 31) * (255.0 / 31.0)).astype(np.float32)
    qb = (((all_idx >> 10) & 31) * (255.0 / 31.0)).astype(np.float32)
    q_w = np.stack([qr, qg, qb], axis=-1) * w_rgb[None, :]  # [32768, 3]

    rgb555_lut = np.empty(32768, dtype=np.uint8)
    for start in range(0, 32768, 4096):
        q_sl = q_w[start : start + 4096]
        d = pal_n2[None, :] - 2.0 * (q_sl @ pal_w.T)
        rgb555_lut[start : start + 4096] = (4 + np.argmin(d, axis=1)).astype(np.uint8)

    return pal, rgb555_lut


def _quantize_layer_params(
    w_real: np.ndarray,
    b_real: np.ndarray,
    out_mode: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Quantize [C_out, K] weights + [C_out] bias to biased-uint8 + folded int32 bias + mult_q15 + pre_shift."""
    c_out, k = w_real.shape
    out_scale = 32.0 if out_mode == 0 else 127.5
    b_eff = b_real.astype(np.float64) if out_mode == 0 else (b_real.astype(np.float64) + 1.0)

    # Per-output-channel symmetric scale; floor ensures bias never overflows int16 post-shift
    max_abs = np.max(np.abs(w_real.astype(np.float64)), axis=1)
    w_scale = np.maximum(max_abs / 127.0, np.maximum(np.abs(b_eff) / 1500.0, 1e-4))
    # Prevent tiny dead channels from collapsing relative to active channels if bias != 0
    max_ws = float(np.max(w_scale))
    w_scale = np.maximum(w_scale, max_ws / 256.0)

    w_i8 = np.clip(np.round(w_real.astype(np.float64) / w_scale[:, None]), -127, 127).astype(np.int8)
    w_u8 = (w_i8.astype(np.int16) + 128).astype(np.uint8)

    eff_scale = (out_scale * w_scale) / Q25_SCALE  # multiplier from acc_i32 -> target output
    max_eff = float(np.max(eff_scale))

    # Pick largest pre_shift in [-4, +8] such that max_eff * 65536 * (2^pre_shift) <= 32767
    best_shift = -4
    for s in range(8, -5, -1):
        scale_factor = 65536.0 * (2.0 ** s)
        if max_eff * scale_factor <= 32767.0:
            best_shift = s
            break
    # Verify worst-case mult_q15 fits in int16 [0, 32767]
    mult_f = eff_scale * 65536.0 * (2.0 ** best_shift)
    mult_q15 = np.clip(np.round(mult_f), 0, 32767).astype("<i2")

    # Raw integer bias & folded bias for UMULT identity
    b_raw = np.round(b_eff * Q25_SCALE / w_scale).astype(np.int64)
    w_sum = np.sum(w_i8.astype(np.int64), axis=1)
    bias_folded = np.clip(b_raw - 128 * w_sum, -2**31, 2**31 - 1).astype("<i4")

    return w_u8, bias_folded, mult_q15, best_shift


def _write_pw(buf: io.BytesIO, w_real: np.ndarray, b_real: np.ndarray, out_mode: int = 0) -> None:
    """Serialize PWLayer with [C_out/4, C_in, 4] interleaved weights."""
    c_out, c_in = w_real.shape
    assert c_out % 4 == 0
    w_u8, bias_folded, mult_q15, pre_shift = _quantize_layer_params(w_real, b_real, out_mode)
    buf.write(struct.pack("<HHbBH", c_in, c_out, pre_shift, out_mode, 0))
    buf.write(bias_folded.tobytes())
    buf.write(mult_q15.tobytes())
    # Interleave [c_out, c_in] -> [c_out/4, 4, c_in] -> [c_out/4, c_in, 4]
    w_inter = np.ascontiguousarray(w_u8.reshape(c_out // 4, 4, c_in).transpose(0, 2, 1))
    buf.write(w_inter.tobytes())


def _write_dw(buf: io.BytesIO, w_real: np.ndarray, b_real: np.ndarray) -> None:
    """Serialize DWLayer [C, 9]."""
    c, k = w_real.shape
    assert k == 9
    w_u8, bias_folded, mult_q15, pre_shift = _quantize_layer_params(w_real, b_real, out_mode=0)
    buf.write(struct.pack("<HHbBH", c, 9, pre_shift, 0, 0))
    buf.write(bias_folded.tobytes())
    buf.write(mult_q15.tobytes())
    buf.write(np.ascontiguousarray(w_u8).tobytes())


def _linear_wb(layer) -> Tuple[np.ndarray, np.ndarray]:
    w = layer.weight.detach().float().cpu().numpy()
    b = layer.bias.detach().float().cpu().numpy() if layer.bias is not None else np.zeros(w.shape[0], dtype=np.float32)
    return w.reshape(w.shape[0], -1), b


def export_pcfx_bytes(
    gen: SNESCatGenerator,
    pal_bgr555: np.ndarray,
    rgb555_lut: np.ndarray,
    trunc_psi: float = 0.72,
) -> bytes:
    """Serialize SNESCatGenerator into exact `PCFX` v1 binary bytes."""
    m = gen.eval().cpu()
    silu_lut, gauss_lut, invsqrt_lo, invsqrt_hi, bayer_dup = build_shared_luts()

    lut_buf = io.BytesIO()
    lut_buf.write(rgb555_lut.astype(np.uint8).tobytes())
    lut_buf.write(pal_bgr555.astype("<u2").tobytes())
    lut_buf.write(silu_lut.tobytes())
    lut_buf.write(gauss_lut.tobytes())
    lut_buf.write(invsqrt_lo.tobytes())
    lut_buf.write(invsqrt_hi.tobytes())
    lut_buf.write(bayer_dup.tobytes())
    lut_bytes = lut_buf.getvalue()
    assert len(lut_bytes) == 34848

    w_buf = io.BytesIO()
    # 1. class_emb_i8 [num_classes, w_dim]
    ce = np.clip(np.round(m.class_emb.weight.detach().float().numpy() * Q25_SCALE), -128, 127).astype(np.int8)
    w_buf.write(ce.tobytes())
    # 2. w_avg_i8 [w_dim]
    wa = np.clip(np.round(m.w_avg.detach().float().numpy() * Q25_SCALE), -128, 127).astype(np.int8)
    w_buf.write(wa.tobytes())
    # 3. map_fcs
    for fc in m.map_fcs:
        w, b = _linear_wb(fc)
        _write_pw(w_buf, w, b, out_mode=0)
    # 4. const_4x4_u8 [4, 4, ch0] HWC
    c4_chw = m.const_4x4.detach().float().numpy()[0]  # [ch0, 4, 4]
    c4_hwc = np.transpose(c4_chw, (1, 2, 0))          # [4, 4, ch0]
    c4_u8 = (np.clip(np.round(c4_hwc * Q25_SCALE), -128, 127).astype(np.int16) + 128).astype(np.uint8)
    w_buf.write(np.ascontiguousarray(c4_u8).tobytes())

    # 5. Stages
    for s in range(m.n_stages):
        if s > 0:
            w, b = _linear_wb(m.up_projs[s])
            _write_pw(w_buf, w, b, out_mode=0)
        for blk in m.stages[s]:
            dw_w, dw_b = _linear_wb(blk.dw_conv)  # [c, 9]
            _write_dw(w_buf, dw_w, dw_b)
            ng = np.clip(np.round(blk.norm.weight.detach().float().numpy() * 4096.0), -32768, 32767).astype("<i2")
            w_buf.write(ng.tobytes())
            aw, ab = _linear_wb(blk.ada_proj)
            _write_pw(w_buf, aw, ab, out_mode=0)
            p1w, p1b = _linear_wb(blk.pw1)
            _write_pw(w_buf, p1w, p1b, out_mode=0)
            p2w, p2b = _linear_wb(blk.pw2)
            _write_pw(w_buf, p2w, p2b, out_mode=0)

    # 6. Output head
    ong = np.clip(np.round(m.out_norm.weight.detach().float().numpy() * 4096.0), -32768, 32767).astype("<i2")
    w_buf.write(ong.tobytes())
    rw, rb = _linear_wb(m.to_rgb)  # [3, ch4] -> pad to [4, ch4]
    rw4 = np.zeros((4, rw.shape[1]), dtype=np.float32)
    rb4 = np.zeros((4,), dtype=np.float32)
    rw4[:3] = rw
    rb4[:3] = rb
    _write_pw(w_buf, rw4, rb4, out_mode=1)

    w_bytes = w_buf.getvalue()
    lut_offset = 64
    weights_offset = lut_offset + len(lut_bytes)
    total_bytes = weights_offset + len(w_bytes)
    trunc_psi_q15 = max(0, min(32767, round(trunc_psi * 32768.0)))

    hdr = bytearray(64)
    struct.pack_into(
        "<4sHHBBBBBBH5B5B5BBIII",
        hdr,
        0,
        b"PCFX",
        1,  # version
        0,  # flags
        m.z_dim,
        m.w_dim,
        m.map_layers,
        m.num_classes,
        m.n_stages,
        0,
        trunc_psi_q15,
        *m.channels,
        *m.mids,
        *m.blk_counts,
        0,
        lut_offset,
        weights_offset,
        total_bytes,
    )
    return bytes(hdr) + lut_bytes + w_bytes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="snes-persian-gen/ml/out/persian_snes_qat.pt")
    ap.add_argument("--out-bin", default="snes-persian-gen/ml/out/persian_snes.bin")
    ap.add_argument("--trunc-psi", type=float, default=0.72)
    ap.add_argument("--synthetic", action="store_true", help="Export deterministic synthetic PCFX blob for ROM bring-up")
    args = ap.parse_args()

    gen = SNESCatGenerator()
    if args.synthetic:
        torch.manual_seed(12345)
        # Non-zero init for pw2 & to_rgb so synthetic output has rich structure
        with torch.no_grad():
            for name, p in gen.named_parameters():
                if "weight" in name and p.ndim >= 2:
                    torch.nn.init.normal_(p, mean=0.0, std=0.15)
                elif "bias" in name:
                    torch.nn.init.normal_(p, mean=0.0, std=0.05)
        pal, lut = build_persian_palette_and_lut(synthetic=True)
    else:
        ckpt = torch.load(args.ckpt, map_location="cpu", weights_only=False)
        gen.load_state_dict(ckpt["ema_gen"])
        pal, lut = build_persian_palette_and_lut(synthetic=False)

    payload = export_pcfx_bytes(gen, pal, lut, trunc_psi=args.trunc_psi)
    os.makedirs(os.path.dirname(args.out_bin) or ".", exist_ok=True)
    with open(args.out_bin, "wb") as f:
        f.write(payload)
    print(f"Exported {args.out_bin}: {len(payload):,} bytes ({len(payload)/1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    main()
