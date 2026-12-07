#!/usr/bin/env python3
"""Generate a deterministic synthetic PCFX v1 binary for immediate bit-exact GSU-2 testing."""

from __future__ import annotations

import argparse
import math
import struct
from pathlib import Path

import numpy as np

BAYER4_D3 = [
    0, 4, 1, 5,
    6, 2, 7, 3,
    1, 5, 0, 4,
    7, 3, 6, 2,
]


def clamp_i8(v: int) -> int:
    return max(-128, min(127, v))


def pack_pw(rng: np.random.Generator, c_in: int, c_out: int, pre_shift: int, out_mode: int = 0) -> bytes:
    assert c_out % 4 == 0
    w_i8 = rng.integers(-64, 65, size=(c_out, c_in), dtype=np.int16)
    w_u8 = (w_i8 + 128).astype(np.uint8)
    # Interleave [c_out/4, c_in, 4]
    w_inter = np.ascontiguousarray(w_u8.reshape(c_out // 4, 4, c_in).transpose(0, 2, 1))
    if out_mode == 1:
        bias_raw = rng.integers(8000, 16000, size=(c_out,), dtype=np.int32)
        mult_q15 = rng.integers(12000, 24000, size=(c_out,), dtype=np.int16)
    else:
        bias_raw = rng.integers(-4000, 4001, size=(c_out,), dtype=np.int32)
        mult_q15 = rng.integers(16384, 32767, size=(c_out,), dtype=np.int16)
    bias_folded = (bias_raw - 128 * w_i8.sum(axis=1).astype(np.int32)).astype("<i4")
    hdr = struct.pack("<HHbBH", c_in, c_out, pre_shift, out_mode, 0)
    return hdr + bias_folded.tobytes() + mult_q15.astype("<i2").tobytes() + w_inter.tobytes()


def pack_dw(rng: np.random.Generator, c: int, pre_shift: int) -> bytes:
    w_i8 = rng.integers(-64, 65, size=(c, 9), dtype=np.int16)
    w_u8 = (w_i8 + 128).astype(np.uint8)
    bias_raw = rng.integers(-2000, 2001, size=(c,), dtype=np.int32)
    mult_q15 = rng.integers(16384, 32767, size=(c,), dtype=np.int16)
    bias_folded = (bias_raw - 128 * w_i8.sum(axis=1).astype(np.int32)).astype("<i4")
    hdr = struct.pack("<HHbBH", c, 9, pre_shift, 0, 0)
    return hdr + bias_folded.tobytes() + mult_q15.astype("<i2").tobytes() + w_u8.tobytes()


def normal_icdf_approx(p: float) -> float:
    # Acklam rational approximation (fine for smoke LUT)
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow = 0.02425
    phigh = 1 - plow
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
    q = math.sqrt(-2 * math.log(1 - p))
    return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)


def make_smoke_pcfx(out_path: Path, seed: int = 1234) -> None:
    rng = np.random.default_rng(seed)
    z_dim, w_dim, map_layers, num_classes, n_stages = 32, 64, 3, 7, 5
    trunc_psi_q15 = 23593  # 0.72
    ch = (96, 64, 48, 32, 16)
    mid = (192, 128, 72, 32, 16)
    blk = (2, 2, 2, 1, 1)

    # 1. CGRAM palette (0..3 reserved HUD, 4..255 6x7x6 color cube = 252 colors)
    pal = np.zeros(256, dtype="<u2")
    pal[0] = 0x1041
    pal[1] = 0x7FFF
    pal[2] = 0x273F
    pal[3] = 0x45EE
    idx = 4
    for r in range(6):
        for g in range(7):
            for b in range(6):
                r5 = int(round(r * 31 / 5))
                g5 = int(round(g * 31 / 6))
                b5 = int(round(b * 31 / 5))
                pal[idx] = (b5 << 10) | (g5 << 5) | r5
                idx += 1
    assert idx == 256

    # 2. RGB555 LUT (32768B, indexed by BGR555 -> 4..255)
    bgr = np.arange(32768, dtype=np.int32)
    r5 = bgr & 31
    g5 = (bgr >> 5) & 31
    b5 = (bgr >> 10) & 31
    rq = (r5 * 5 + 15) // 31
    gq = (g5 * 6 + 15) // 31
    bq = (b5 * 5 + 15) // 31
    rgb555_lut = (4 + rq * 42 + gq * 6 + bq).astype(np.uint8)

    # 3. Shared LUTs matching SPEC.md §4
    silu_lut = np.array([
        clamp_i8(round(((u - 128) / 32.0) / (1.0 + math.exp(-((u - 128) / 32.0))) * 32.0)) + 128
        for u in range(256)
    ], dtype=np.uint8)
    gauss_lut = np.array([
        clamp_i8(round(normal_icdf_approx((i + 0.5) / 256.0) * 32.0)) + 128
        for i in range(256)
    ], dtype=np.uint8)
    invsqrt_lo = np.array([
        min(32767, round(2048.0 * 32.0 / math.sqrt(m + 0.1024)))
        for m in range(256)
    ], dtype="<i2")
    invsqrt_hi = np.array([
        min(32767, round(2048.0 * 32.0 / math.sqrt(i * 64 + 32 + 0.1024)))
        for i in range(256)
    ], dtype="<i2")
    bayer_raw = bytes(BAYER4_D3 + BAYER4_D3)

    lut_blob = (
        rgb555_lut.tobytes()
        + pal.tobytes()
        + silu_lut.tobytes()
        + gauss_lut.tobytes()
        + invsqrt_lo.tobytes()
        + invsqrt_hi.tobytes()
        + bayer_raw
    )
    assert len(lut_blob) == 34848

    # 4. Weights section (test both positive & negative pre_shifts!)
    w_blob = bytearray()
    class_emb_i8 = rng.integers(-32, 33, size=(num_classes, w_dim), dtype=np.int8)
    w_avg_i8 = rng.integers(-24, 25, size=(w_dim,), dtype=np.int8)
    w_blob.extend(class_emb_i8.tobytes())
    w_blob.extend(w_avg_i8.tobytes())

    w_blob.extend(pack_pw(rng, z_dim, w_dim, pre_shift=2))
    w_blob.extend(pack_pw(rng, w_dim, w_dim, pre_shift=3))
    w_blob.extend(pack_pw(rng, w_dim, w_dim, pre_shift=-1))  # exercise negative pre_shift!

    const_4x4_u8 = rng.integers(64, 192, size=(4, 4, ch[0]), dtype=np.uint8)
    w_blob.extend(const_4x4_u8.tobytes())

    for s in range(n_stages):
        if s > 0:
            w_blob.extend(pack_pw(rng, ch[s - 1], ch[s], pre_shift=2))
        for b in range(blk[s]):
            w_blob.extend(pack_dw(rng, ch[s], pre_shift=0 if b == 0 else -1))
            ng = rng.integers(2048, 6144, size=(ch[s],), dtype="<i2")
            w_blob.extend(ng.tobytes())
            w_blob.extend(pack_pw(rng, w_dim, 2 * ch[s], pre_shift=3))
            w_blob.extend(pack_pw(rng, ch[s], mid[s], pre_shift=2))
            w_blob.extend(pack_pw(rng, mid[s], ch[s], pre_shift=3))

    out_ng = rng.integers(3072, 5120, size=(ch[4],), dtype="<i2")
    w_blob.extend(out_ng.tobytes())
    w_blob.extend(pack_pw(rng, ch[4], 4, pre_shift=0, out_mode=1))

    lut_off = 64
    w_off = lut_off + len(lut_blob)
    total_bytes = w_off + len(w_blob)
    hdr = struct.pack(
        "<4sHHBBBBBBH5B5B5BBIII20s",
        b"PCFX", 1, 0,
        z_dim, w_dim, map_layers, num_classes, n_stages, 0, trunc_psi_q15,
        *ch, *mid, *blk, 0,
        lut_off, w_off, total_bytes,
        b"\x00" * 20,
    )
    assert len(hdr) == 64

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(hdr + lut_blob + bytes(w_blob))
    print(f"Wrote synthetic smoke PCFX: {out_path} ({total_bytes} bytes)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1234)
    args = ap.parse_args()
    make_smoke_pcfx(Path(args.out), seed=args.seed)


if __name__ == "__main__":
    main()
