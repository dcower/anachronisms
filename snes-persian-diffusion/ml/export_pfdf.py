"""Export SNESDiffusionUNet to bit-exact `PFDF` v1 binary (`out/persian_diff_snes.bin`).

Also supports `--synthetic` to immediately generate `out/synthetic_diff.bin` and
`out/synthetic_golden.json` (verified 100% strip-tiled == full-frame bit-exact!) for
parallel ROM bring-up & hardware parity testing.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import struct
from typing import Tuple

import numpy as np
import torch

from model import Q25_SCALE, SNESDiffusionUNet, T_SLOTS
from ref_diff import (
    BLOCK_CHANNELS,
    STYLE_BYTES,
    generate_trajectory,
    load_pfdf,
    verify_strip_parity,
)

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
    """Build exact SPEC.md Section 3 LUTs: SILU, GAUSS, INVSQRT_LO, INVSQRT_HI, BAYER4_DUP."""
    silu_lut = np.empty(256, dtype=np.uint8)
    for u in range(256):
        x = (u - 128) / 32.0
        y = x / (1.0 + math.exp(-x))
        silu_lut[u] = _clamp_i8(round(y * 32.0)) + 128

    ps = torch.tensor([(i + 0.5) / 256.0 for i in range(256)], dtype=torch.float64)
    zs = torch.erfinv(2.0 * ps - 1.0) * math.sqrt(2.0)
    gauss_lut = np.array([_clamp_i8(round(float(z) * 32.0)) + 128 for z in zs], dtype=np.uint8)

    invsqrt_lo = np.empty(256, dtype="<i2")
    invsqrt_hi = np.empty(256, dtype="<i2")
    for m in range(256):
        invsqrt_lo[m] = min(32767, round(2048.0 * 32.0 / math.sqrt(m + 0.1024)))
    for idx in range(256):
        m_mid = idx * 64 + 32
        invsqrt_hi[idx] = min(32767, round(2048.0 * 32.0 / math.sqrt(m_mid + 0.1024)))

    bayer_flat = BAYER4_D3.reshape(-1)
    bayer_dup = np.concatenate([bayer_flat, bayer_flat]).astype(np.uint8)

    return silu_lut, gauss_lut, invsqrt_lo, invsqrt_hi, bayer_dup


def build_persian_palette_and_lut(
    extra_imgs_u8: np.ndarray | None = None,
    seed: int = 42,
    synthetic: bool = False,
) -> Tuple[np.ndarray, np.ndarray]:
    """Learn optimal 252-color SNES BGR555 Persian cat palette (4..255) & 32KB BGR555 LUT."""
    if synthetic or not os.path.exists(os.path.join(DATA_DIR, "persian_aligned_64.npy")):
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

        flat = all_imgs.reshape(-1, 3)
        pix_global = flat[rng.integers(0, len(flat), size=180_000)]
        face_crop = all_imgs[:, 22:48, 16:48, :].reshape(-1, 3)
        pix_face = face_crop[rng.integers(0, len(face_crop), size=40_000)]
        # Add 6x6x6 RGB cube (216 pts) so Step 0 pure RGB static ALSO looks vibrant!
        g6 = np.linspace(0, 255, 6)
        rr, gg, bb = np.meshgrid(g6, g6, g6, indexing="ij")
        grid_pts = np.stack([rr.ravel(), gg.ravel(), bb.ravel()], axis=-1).astype(np.uint8)
        pts = np.concatenate([pix_global, pix_face, grid_pts], axis=0).astype(np.float32)

        w_rgb = np.array([1.4142, 2.0, 1.7321], dtype=np.float32)
        pts_w = pts * w_rgb[None, :]

        k = 252
        n = len(pts_w)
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

        for it in range(25):
            batch = pts_w if it >= 18 else pts_w[rng.integers(0, n, size=60_000)]
            c_norm2 = np.sum(centers ** 2, axis=1)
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

        lum = 0.299 * (bgr555 & 31) + 0.587 * ((bgr555 >> 5) & 31) + 0.114 * ((bgr555 >> 10) & 31)
        bgr555 = bgr555[np.argsort(lum)]

        pal = np.zeros(256, dtype="<u2")
        pal[:4] = HUD_PALETTE_BGR555
        pal[4:] = bgr555

    pal_cat = pal[4:]
    pr = ((pal_cat & 31) * (255.0 / 31.0)).astype(np.float32)
    pg = (((pal_cat >> 5) & 31) * (255.0 / 31.0)).astype(np.float32)
    pb = (((pal_cat >> 10) & 31) * (255.0 / 31.0)).astype(np.float32)
    w_rgb = np.array([1.4142, 2.0, 1.7321], dtype=np.float32)
    pal_w = np.stack([pr, pg, pb], axis=-1) * w_rgb[None, :]
    pal_n2 = np.sum(pal_w ** 2, axis=1)

    all_idx = np.arange(32768, dtype=np.int32)
    qr = ((all_idx & 31) * (255.0 / 31.0)).astype(np.float32)
    qg = (((all_idx >> 5) & 31) * (255.0 / 31.0)).astype(np.float32)
    qb = (((all_idx >> 10) & 31) * (255.0 / 31.0)).astype(np.float32)
    q_w = np.stack([qr, qg, qb], axis=-1) * w_rgb[None, :]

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
    c_out, _k = w_real.shape
    out_scale = 32.0 if out_mode == 0 else 127.5
    b_eff = b_real.astype(np.float64) if out_mode == 0 else (b_real.astype(np.float64) + 1.0)

    max_abs = np.max(np.abs(w_real.astype(np.float64)), axis=1)
    w_scale = np.maximum(max_abs / 127.0, np.maximum(np.abs(b_eff) / 1500.0, 1e-4))
    max_ws = float(np.max(w_scale))
    w_scale = np.maximum(w_scale, max_ws / 256.0)

    w_i8 = np.clip(np.round(w_real.astype(np.float64) / w_scale[:, None]), -127, 127).astype(np.int8)
    w_u8 = (w_i8.astype(np.int16) + 128).astype(np.uint8)

    eff_scale = (out_scale * w_scale) / Q25_SCALE
    max_eff = float(np.max(eff_scale))

    best_shift = -4
    for s in range(8, -5, -1):
        scale_factor = 65536.0 * (2.0 ** s)
        if max_eff * scale_factor <= 32767.0:
            best_shift = s
            break
    mult_f = eff_scale * 65536.0 * (2.0 ** best_shift)
    mult_q15 = np.clip(np.round(mult_f), 0, 32767).astype("<i2")

    b_raw = np.round(b_eff * Q25_SCALE / w_scale).astype(np.int64)
    w_sum = np.sum(w_i8.astype(np.int64), axis=1)
    bias_folded = np.clip(b_raw - 128 * w_sum, -2**31, 2**31 - 1).astype("<i4")

    return w_u8, bias_folded, mult_q15, best_shift


def _write_pw(buf: io.BytesIO, w_real: np.ndarray, b_real: np.ndarray, out_mode: int = 0) -> None:
    c_out, c_in = w_real.shape
    assert c_out % 4 == 0
    w_u8, bias_folded, mult_q15, pre_shift = _quantize_layer_params(w_real, b_real, out_mode)
    buf.write(struct.pack("<HHbBH", c_in, c_out, pre_shift, out_mode, 0))
    buf.write(bias_folded.tobytes())
    buf.write(mult_q15.tobytes())
    w_inter = np.ascontiguousarray(w_u8.reshape(c_out // 4, 4, c_in).transpose(0, 2, 1))
    buf.write(w_inter.tobytes())


def _write_dw(buf: io.BytesIO, w_real: np.ndarray, b_real: np.ndarray) -> None:
    c, k = w_real.shape
    assert k == 9
    w_u8, bias_folded, mult_q15, pre_shift = _quantize_layer_params(w_real, b_real, out_mode=0)
    buf.write(struct.pack("<HHbBH", c, 9, pre_shift, 0, 0))
    buf.write(bias_folded.tobytes())
    buf.write(mult_q15.tobytes())
    buf.write(np.ascontiguousarray(w_u8).tobytes())


def _wb(layer) -> Tuple[np.ndarray, np.ndarray]:
    w = layer.weight.detach().float().cpu().numpy()
    b = layer.bias.detach().float().cpu().numpy() if layer.bias is not None else np.zeros(w.shape[0], dtype=np.float32)
    return w.reshape(w.shape[0], -1), b


def export_pfdf_bytes(
    net: SNESDiffusionUNet,
    pal_bgr555: np.ndarray,
    rgb555_lut: np.ndarray,
) -> bytes:
    """Serialize SNESDiffusionUNet into exact `PFDF` v1 binary bytes."""
    m = net.eval().cpu()
    silu_lut, gauss_lut, invsqrt_lo, invsqrt_hi, bayer_dup = build_shared_luts()

    # 1. LUT section (34,848 B)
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

    # 2. Weights section
    w_buf = io.BytesIO()
    # Static arrays: pos_8x8_u8, pos_4x4_u8, out_norm_gamma_q12
    p8_hwc = np.transpose(m.pos_8x8.detach().float().numpy()[0], (1, 2, 0))
    p8_u8 = (np.clip(np.round(p8_hwc * Q25_SCALE), -128, 127).astype(np.int16) + 128).astype(np.uint8)
    w_buf.write(np.ascontiguousarray(p8_u8).tobytes())

    p4_hwc = np.transpose(m.pos_4x4.detach().float().numpy()[0], (1, 2, 0))
    p4_u8 = (np.clip(np.round(p4_hwc * Q25_SCALE), -128, 127).astype(np.int16) + 128).astype(np.uint8)
    w_buf.write(np.ascontiguousarray(p4_u8).tobytes())

    ong = np.clip(np.round(m.out_norm.weight.detach().float().numpy() * 4096.0), -32768, 32767).astype("<i2")
    w_buf.write(ong.tobytes())

    # 28 layer records in exact SPEC.md §4.3 order (0..27)
    _write_pw(w_buf, *_wb(m.stem32), out_mode=0)           # 0
    _write_dw(w_buf, *_wb(m.blk0.dw_conv))                 # 1
    _write_pw(w_buf, *_wb(m.blk0.pw_conv), out_mode=0)     # 2
    _write_pw(w_buf, *_wb(m.down16), out_mode=0)           # 3
    _write_dw(w_buf, *_wb(m.blk1.dw_conv))                 # 4
    _write_pw(w_buf, *_wb(m.blk1.pw_conv), out_mode=0)     # 5
    _write_pw(w_buf, *_wb(m.down8), out_mode=0)            # 6
    _write_dw(w_buf, *_wb(m.blk2.dw_conv))                 # 7
    _write_pw(w_buf, *_wb(m.blk2.pw_conv), out_mode=0)     # 8
    _write_dw(w_buf, *_wb(m.blk3.dw_conv))                 # 9
    _write_pw(w_buf, *_wb(m.blk3.pw_conv), out_mode=0)     # 10
    _write_pw(w_buf, *_wb(m.down4), out_mode=0)            # 11
    _write_dw(w_buf, *_wb(m.blk4.dw_conv))                 # 12
    _write_pw(w_buf, *_wb(m.blk4.pw_conv), out_mode=0)     # 13
    _write_dw(w_buf, *_wb(m.blk5.dw_conv))                 # 14
    _write_pw(w_buf, *_wb(m.blk5.pw_conv), out_mode=0)     # 15
    _write_pw(w_buf, *_wb(m.up8), out_mode=0)              # 16
    _write_dw(w_buf, *_wb(m.blk6.dw_conv))                 # 17
    _write_pw(w_buf, *_wb(m.blk6.pw_conv), out_mode=0)     # 18
    _write_dw(w_buf, *_wb(m.blk7.dw_conv))                 # 19
    _write_pw(w_buf, *_wb(m.blk7.pw_conv), out_mode=0)     # 20
    _write_pw(w_buf, *_wb(m.up16), out_mode=0)             # 21
    _write_dw(w_buf, *_wb(m.blk8.dw_conv))                 # 22
    _write_pw(w_buf, *_wb(m.blk8.pw_conv), out_mode=0)     # 23
    _write_pw(w_buf, *_wb(m.up32), out_mode=0)             # 24
    _write_dw(w_buf, *_wb(m.blk9.dw_conv))                 # 25
    _write_pw(w_buf, *_wb(m.blk9.pw_conv), out_mode=0)     # 26
    _write_pw(w_buf, *_wb(m.head), out_mode=1)             # 27 (out_mode=1: 0..255!)

    w_bytes = w_buf.getvalue()

    # 3. Pre-baked Ada Section: 48 tables (t_slot in 0..7, coat in 0..5), each 1,920 B
    ada_buf = io.BytesIO()
    with torch.no_grad():
        for t_slot, t_val in enumerate(T_SLOTS):
            for coat_id in range(6):
                t_ten = torch.tensor([t_val], dtype=torch.float32)
                c_ten = torch.tensor([coat_id], dtype=torch.long)
                cond = m.cond_emb(t_ten, c_ten)
                table = np.empty((sum(BLOCK_CHANNELS), 2), dtype="<i2")
                pos = 0
                for blk in m.blocks:
                    gain, shift = blk.get_fused_ada(cond)
                    g_q12 = np.clip(np.round(gain[0].numpy() * 4096.0), -32768, 32767).astype("<i2")
                    s_q5 = np.clip(np.round(shift[0].numpy() * 32.0), -128, 127).astype("<i2")
                    c = blk.c
                    table[pos : pos + c, 0] = g_q12
                    table[pos : pos + c, 1] = s_q5
                    pos += c
                assert pos * 4 == STYLE_BYTES
                ada_buf.write(table.tobytes())
    ada_bytes = ada_buf.getvalue()
    assert len(ada_bytes) == 48 * STYLE_BYTES

    lut_offset = 64
    weights_offset = lut_offset + len(lut_bytes)
    ada_offset = weights_offset + len(w_bytes)
    total_bytes = ada_offset + len(ada_bytes)

    hdr = bytearray(64)
    struct.pack_into(
        "<4sHHBBBB4B4B4BHHIIII",
        hdr,
        0,
        b"PFDF",
        1,   # version
        0,   # flags
        6,   # num_coats
        8,   # num_t_slots
        10,  # num_blocks
        28,  # num_records
        16, 32, 48, 96,  # ch
        1, 1, 2, 2,      # blk_enc
        1, 1, 2, 0,      # blk_dec
        STYLE_BYTES,     # style_bytes = 1920
        0,               # reserved0
        lut_offset,
        weights_offset,
        ada_offset,
        total_bytes,
    )
    return bytes(hdr) + lut_bytes + w_bytes + ada_bytes


def build_golden_manifest(bin_path: str, cases: list[tuple[int, int, int]]) -> dict:
    """Compute exact Step 0..N Mode 3 fb_sha256 & x_sha256 for every test case."""
    model = load_pfdf(bin_path)
    with open(bin_path, "rb") as f:
        bin_bytes = f.read()

    # Verify strip-tiled == full-frame bit-exactness on first 6-step and 4-step case
    assert verify_strip_parity(model, seed_u16=cases[0][0], coat_id=cases[0][1], n_steps=6)
    assert verify_strip_parity(model, seed_u16=cases[0][0], coat_id=cases[0][1], n_steps=4)

    entries = []
    for seed_u16, coat_id, n_steps in cases:
        traj = generate_trajectory(model, seed_u16, coat_id, n_steps=n_steps, strip_tiled=True)
        step_recs = []
        for s in traj["steps"]:
            step_recs.append(
                {
                    "step": s["step"],
                    "t_slot": s["t_slot"],
                    "alpha_q15": s["alpha_q15"],
                    "fb_sha256": s["fb_sha256"],
                    "x_sha256": s["x_sha256"],
                    "first16_idx": [int(v) for v in s["idx64"].reshape(-1)[:16]],
                }
            )
        entries.append(
            {
                "seed": seed_u16,
                "coat_id": coat_id,
                "coat_name": traj["coat_name"],
                "n_steps": n_steps,
                "steps": step_recs,
            }
        )

    return {
        "format": "PFDF v1",
        "bin_file": os.path.basename(bin_path),
        "bin_bytes": len(bin_bytes),
        "bin_sha256": hashlib.sha256(bin_bytes).hexdigest(),
        "strip_tiled_bit_exact": True,
        "cases": entries,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="snes-persian-diffusion/ml/out/persian_diff_qat.pt")
    ap.add_argument("--out-bin", default="snes-persian-diffusion/ml/out/persian_diff_snes.bin")
    ap.add_argument("--out-golden", default="snes-persian-diffusion/ml/out/golden_manifest.json")
    ap.add_argument("--synthetic", action="store_true")
    args = ap.parse_args()

    net = SNESDiffusionUNet()
    if args.synthetic:
        torch.manual_seed(20261206)
        with torch.no_grad():
            for name, p in net.named_parameters():
                if "weight" in name and p.ndim >= 2:
                    torch.nn.init.normal_(p, mean=0.0, std=0.18)
                elif "bias" in name:
                    torch.nn.init.normal_(p, mean=0.0, std=0.08)
                elif "pos_" in name:
                    torch.nn.init.normal_(p, mean=0.0, std=0.25)
        pal, lut = build_persian_palette_and_lut(synthetic=True)
        out_bin = "snes-persian-diffusion/ml/out/synthetic_diff.bin"
        out_golden = "snes-persian-diffusion/ml/out/synthetic_golden.json"
        cases = [
            (0, 0, 6),   # boot default: seed=0, ANY, 6-step HQ
            (1, 2, 6),   # seed=1, GINGER, 6-step HQ
            (42, 4, 4),  # seed=42, BLACK, 4-step FAST
            (7, 1, 4),   # seed=7, WHITE, 4-step FAST
        ]
    else:
        ckpt = torch.load(args.ckpt, map_location="cpu", weights_only=False)
        net.load_state_dict(ckpt["ema_net"])
        pal, lut = build_persian_palette_and_lut(synthetic=False)
        out_bin = args.out_bin
        out_golden = args.out_golden
        cases = [
            (0, 0, 6),
            (1, 1, 6),
            (2, 2, 6),
            (3, 3, 6),
            (4, 4, 6),
            (5, 5, 6),
            (0, 0, 4),
            (2, 2, 4),
        ]

    payload = export_pfdf_bytes(net, pal, lut)
    os.makedirs(os.path.dirname(out_bin) or ".", exist_ok=True)
    with open(out_bin, "wb") as f:
        f.write(payload)
    print(f"Exported {out_bin}: {len(payload):,} bytes ({len(payload)/1024:.2f} KB)", flush=True)

    manifest = build_golden_manifest(out_bin, cases)
    with open(out_golden, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"Wrote {out_golden} ({len(cases)} cases, strip_tiled_bit_exact=True)", flush=True)


if __name__ == "__main__":
    main()
