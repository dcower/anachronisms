#!/usr/bin/env python3
"""WRONG DECADE v12.3 — True 1-to-1 Digit-by-Digit 3DGS Morph Pair: 1993 <-> 2026!

Outputs in assets/out/:
  - digits_1993_512.bin        (6,144 B = 512 splats, 128/digit, CGRAM 32..111 silver chrome)
  - digits_2026_512.bin        (6,144 B = 512 splats, 128/digit, CGRAM 112..191 molten copper-gold)
  - digits_morph_pal.bin       (320 B = 160 BGR555: 32..111 silver chrome + 112..191 molten copper-gold)
  - aniso_digits_1993_512.bin  (1,024 B = 2 B/splat, #800 ABI)
  - aniso_digits_2026_512.bin  (1,024 B = 2 B/splat, #800 ABI)

Both 1993 and 2026 face FORWARD (-Z, yaw=0, NOT X-mirrored!) and are Hungarian-matched 1-to-1
DIGIT-BY-DIGIT (1->2, 9->0, 9->2, 3->6) with round-robin interleaving across all 4 digits so
GsuVfxMorph (Block 9) smoothly swirls and morphs 1993 <-> 2026 in 3D space with zero cross-digit soup!

Visual QC:
  - _local/wrong-decade/renders/digits_morph_preview.png
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter
from scipy.optimize import linear_sum_assignment

from common import (
    OUT,
    RENDERS,
    farthest_point_order,
    full_palette,
    hex_rgb,
    knn_spacing,
    lerp_stops,
    pack_pal,
    pack_splats,
    save_sheet,
    to_rgb,
    unpack_splats,
)
from gen_digits import GAP, GLYPHS, SHEAR, SUB, T, WIDTH_W
from gen_mesh import ramp_quantize


def sample_single_digit(ch: str, slot_idx: int, n_splats: int = 128):
    """Sample one sculpted 3D beveled numeral at horizontal slot `slot_idx` (0..3) facing -Z."""
    cols_total = 4 * 8 + 3 * GAP
    cell_w = WIDTH_W / cols_total
    px = cell_w / SUB
    rows = GLYPHS[ch]
    m = np.zeros((12 * SUB, 8 * SUB), dtype=bool)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v == "#":
                m[r * SUB:(r + 1) * SUB, c * SUB:(c + 1) * SUB] = True

    H, W = m.shape
    d = distance_transform_edt(m)
    bev = 0.75 * SUB
    ds = gaussian_filter(d, 1.2)
    gy, gx = np.gradient(ds)

    ys, xs = np.nonzero(m)
    dd = d[ys, xs]
    s = np.clip(1.0 - dd / bev, 0.0, 1.0)
    ox = -gx[ys, xs]
    oy = gy[ys, xs]
    on = np.sqrt(ox * ox + oy * oy) + 1e-9
    ox, oy = ox / on, oy / on

    x0_cell = slot_idx * (8 + GAP)
    wx = (x0_cell * SUB + xs + 0.5 - cols_total * SUB / 2.0) * px
    wy = (H / 2.0 - (ys + 0.5)) * px
    wx = wx + SHEAR * wy
    wz = -(T - 0.035 * s)

    # Smooth barrel chrome curvature about X so classic Amiga horizon gleams across every numeral!
    curv = 0.52 * (wy / (H / 2.0 * px))
    n = np.stack([ox * s * 0.65, oy * s * 0.85 + curv, np.full_like(s, -1.0)], axis=1)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    n[:, 1] = n[:, 1] - SHEAR * n[:, 0]
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9

    pts = np.stack([wx, wy, wz], axis=1)
    w = 1.0 + 0.75 * s
    cx = (x0_cell + 4.0 - cols_total / 2.0) * cell_w
    start = int(np.argmin((wx - cx) ** 2 + wy ** 2))
    order = farthest_point_order(pts, n_splats, weight=w, start=start)
    P, N = pts[order], n[order]
    sp = knn_spacing(P, k=4)
    R = np.clip(sp * 1.48, 0.030, 0.062)
    return P, N, R


def bake_digit_chrome(P: np.ndarray, N: np.ndarray, gold: bool) -> np.ndarray:
    """High-contrast Amiga chrome-silver (1993) or molten copper-gold (2026) baked onto numerals!"""
    e = np.clip(N[:, 1] + 0.12 * np.sin(P[:, 0] * 3.0), -1.0, 1.0)
    if not gold:
        stops = [
            (-1.00, hex_rgb("#26345A")),
            (-0.45, hex_rgb("#5E7BB2")),
            (-0.14, hex_rgb("#C4DCF8")),
            (-0.04, hex_rgb("#2C3E6E")),  # crisp chrome horizon seam
            (+0.06, hex_rgb("#9EC2EC")),
            (+0.18, hex_rgb("#F0F8FF")),
            (+0.38, hex_rgb("#FFFFFF")),
            (+0.75, hex_rgb("#B8D4F4")),
            (+1.00, hex_rgb("#FFFFFF")),
        ]
    else:
        stops = [
            (-1.00, hex_rgb("#5A1E08")),
            (-0.45, hex_rgb("#B84610")),
            (-0.14, hex_rgb("#FFA03C")),
            (-0.04, hex_rgb("#682408")),  # rich copper horizon seam
            (+0.06, hex_rgb("#E87420")),
            (+0.18, hex_rgb("#FFE29C")),
            (+0.38, hex_rgb("#FFFFFF")),
            (+0.75, hex_rgb("#FFC468")),
            (+1.00, hex_rgb("#FFF4D0")),
        ]
    col = lerp_stops(stops, e)
    L1 = np.array([0.28, 0.44, -0.85]); L1 /= np.linalg.norm(L1)
    sp = np.clip(N @ L1, 0.0, 1.0) ** 12.0
    col = col * (1.0 - 0.72 * sp[:, None]) + np.array([255.0, 255.0, 255.0]) * (0.72 * sp[:, None])
    return np.clip(col, 0, 255)


def main():
    pairs = [("1", "2"), ("9", "0"), ("9", "2"), ("3", "6")]
    d1993, d2026 = [], []
    mean_dists = []

    for slot, (c_a, c_b) in enumerate(pairs):
        Pa, Na, Ra = sample_single_digit(c_a, slot, 128)
        Pb, Nb, Rb = sample_single_digit(c_b, slot, 128)
        # Exact 128x128 digit-by-digit Hungarian matching!
        cost = ((Pa[:, None, :] - Pb[None, :, :]) ** 2).sum(-1)
        ri, ci = linear_sum_assignment(cost)
        perm_b = ci[np.argsort(ri)]
        mean_dists.append(float(np.sqrt(cost[ri, ci]).mean()))
        d1993.append((Pa, Na, Ra))
        d2026.append((Pb[perm_b], Nb[perm_b], Rb[perm_b]))

    # Round-robin interleave all 4 digits so any prefix stays balanced across all 4 digits!
    Pa_all, Na_all, Ra_all = [], [], []
    Pb_all, Nb_all, Rb_all = [], [], []
    for i in range(128):
        for slot in range(4):
            Pa, Na, Ra = d1993[slot]
            Pb, Nb, Rb = d2026[slot]
            Pa_all.append(Pa[i]); Na_all.append(Na[i]); Ra_all.append(Ra[i])
            Pb_all.append(Pb[i]); Nb_all.append(Nb[i]); Rb_all.append(Rb[i])

    Pa_all, Na_all, Ra_all = np.array(Pa_all), np.array(Na_all), np.array(Ra_all)
    Pb_all, Nb_all, Rb_all = np.array(Pb_all), np.array(Nb_all), np.array(Rb_all)
    assert len(Pa_all) == 512 and len(Pb_all) == 512

    Ca_rgb = bake_digit_chrome(Pa_all, Na_all, gold=False)
    Cb_rgb = bake_digit_chrome(Pb_all, Nb_all, gold=True)

    # Dual palette partition: 1993 in CGRAM 32..111 (5x16 silver chrome), 2026 in CGRAM 112..191 (5x16 molten gold)!
    idx_a, pal_a = ramp_quantize(Ca_rgb, 5, 32, rng_seed=1993)
    idx_b, pal_b = ramp_quantize(Cb_rgb, 5, 112, rng_seed=2026)
    assert idx_a.min() >= 32 and idx_a.max() <= 111
    assert idx_b.min() >= 112 and idx_b.max() <= 191

    raw_a = pack_splats(Pa_all, Ra_all, idx_a, np.full(512, 64), Na_all, bg1_range=(32, 111))
    raw_b = pack_splats(Pb_all, Rb_all, idx_b, np.full(512, 64), Nb_all, bg1_range=(112, 191))
    morph_pal = pal_a + pal_b
    assert len(morph_pal) == 160

    (OUT / "digits_1993_512.bin").write_bytes(raw_a)
    (OUT / "digits_2026_512.bin").write_bytes(raw_b)
    (OUT / "digits_morph_pal.bin").write_bytes(pack_pal(morph_pal))
    print(f"digits_1993_512.bin ({len(raw_a)} B) <-> digits_2026_512.bin ({len(raw_b)} B)")
    print(f"  per-digit Hungarian mean travel (1->2, 9->0, 9->2, 3->6): {[round(d, 3) for d in mean_dists]}")

    # Build matching anisotropic sidecars & render Col B Solid-Core morph progression preview!
    from gen_aniso import compute_scene_aniso, render_stamp_preview
    an_a = compute_scene_aniso(OUT / "digits_1993_512.bin", mode="text", target_frac=0.65)
    an_b = compute_scene_aniso(OUT / "digits_2026_512.bin", mode="text", target_frac=0.65)

    sa = unpack_splats(raw_a)
    sb = unpack_splats(raw_b)
    pm = full_palette(morph_pal, "#06070F")
    circ = (OUT / "stamp_luts.bin").read_bytes()
    anst = (OUT / "aniso_stamps.bin").read_bytes()

    tiles, labels = [], []
    for t in (0.0, 0.25, 0.50, 0.75, 1.0):
        m = {k: v.copy() for k, v in sa.items()}
        for k in ("x", "y", "z", "r"):
            m[k] = np.round(sa[k] * (1.0 - t) + sb[k] * t).astype(np.int32)
        # Staggered color transition (matches GsuVfxMorph!)
        m["c"] = np.where((np.arange(512) / 512.0) < t, sb["c"], sa["c"])
        # Subtle mid-morph Z swirl arc so transition feels 3D!
        sw = np.sin(t * np.pi) * 2200.0
        m["z"] = (m["z"] - np.round(sw * np.sin(np.arange(512) * 0.7)).astype(np.int32))
        an_use = an_a if t < 0.5 else an_b
        fb = render_stamp_preview(m, an_use, circ, anst, int(round(np.sin(t * np.pi) * 14)), 4,
                                  cam_dist=16384, prefix=512, rad_mul=1.12, max_r=4, gbuf=False, cull=False)
        tiles.append(to_rgb(fb, pm))
        labels.append(f"1993 -> 2026 MORPH t={t:.2f}")

    save_sheet(tiles, 5, RENDERS / "digits_morph_preview.png", scale=2, labels=labels)
    print("Saved", RENDERS / "digits_morph_preview.png")


if __name__ == "__main__":
    main()
