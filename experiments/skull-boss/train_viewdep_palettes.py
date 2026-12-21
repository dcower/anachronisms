#!/usr/bin/env python3
"""
Compute 32 view-dependent 208-color SNES BGR555 palettes (SNES "SH-Palette")
for the real 3DGS-trained DamagedHelmet!

How it works:
  1. Loads the 560-splat QAT-trained DamagedHelmet geometry (`helmet_qat_scene.pkl`).
  2. Clusters the 560 splats into 208 spatial+color clusters so left/center/right
     regions of the curved metallic visor & armor get distinct palette indices.
  3. Renders 32 PBR ground-truth views (yaw = 0, 8, ..., 248) with crisp metallic
     studio HDRI reflections that glide across the visor as the camera orbits.
  4. For each yaw bin b in 0..31, runs the exact SNES fixed-point rasterizer to get
     the pixel-to-palette-index map, solves the exact least-squares optimal RGB for
     every visible cluster, applies circular 3-tap smoothing across yaw bins, and
     quantizes to SNES BGR555.
  5. Evaluates static SH-0 vs 32-bin View-Dependent PSNR and saves:
       - `out/helmet_viewdep.pkl` (re-indexed 560 splats + 32 x 208 BGR555 palettes)
       - `out/viewdep_compare.png` (visual sweep across 6 visor angles showing
         the moving specular reflection!)
"""
from __future__ import annotations

import math
import pickle
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
ML_DIR = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ref_render import Scene, Splat, bgr555_to_rgb888, render_scene_rgb, rgb888_to_bgr555
from train_helmet import BG_RGB, HelmetRenderer, load_damaged_helmet

N_BINS = 32
N_COLORS = 208


def cluster_splats_spatial_color(scene: Scene, n_colors: int = N_COLORS, seed: int = 42) -> np.ndarray:
    """Assign each of N splats to one of 208 spatial+color clusters via weighted k-means++."""
    rng = np.random.default_rng(seed)
    n = len(scene.splats)
    feats = np.zeros((n, 6), dtype=np.float32)
    for i, sp in enumerate(scene.splats):
        r, g, b = bgr555_to_rgb888(int(scene.palette[int(sp.color_idx)]))
        # Weight 3D position strongly enough that left/center/right visor patches separate cleanly
        feats[i, 0:3] = np.array([r, g, b], dtype=np.float32) / 255.0 * 1.35
        feats[i, 3:6] = np.array([sp.x, sp.y, sp.z], dtype=np.float32) / 8192.0 * 1.15

    # K-means++ init
    centers = np.zeros((n_colors, 6), dtype=np.float32)
    centers[0] = feats[rng.integers(0, n)]
    min_d2 = np.sum((feats - centers[0]) ** 2, axis=1)
    for ci in range(1, n_colors):
        s = float(min_d2.sum())
        if s <= 1e-12:
            centers[ci] = feats[rng.integers(0, n)]
        else:
            centers[ci] = feats[rng.choice(n, p=min_d2 / s)]
        d2 = np.sum((feats - centers[ci]) ** 2, axis=1)
        min_d2 = np.minimum(min_d2, d2)

    assign = np.zeros(n, dtype=np.int32)
    for _ in range(25):
        d2 = np.sum((feats[:, None, :] - centers[None, :, :]) ** 2, axis=2)
        assign = np.argmin(d2, axis=1)
        for ci in range(n_colors):
            m = assign == ci
            if np.any(m):
                centers[ci] = feats[m].mean(axis=0)
    return assign


def psnr_u8(a: np.ndarray, b: np.ndarray) -> float:
    mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
    return 60.0 if mse <= 1e-9 else 10.0 * math.log10((255.0 * 255.0) / mse)


def main() -> None:
    pkl_in = OUT / "helmet_qat_scene.pkl"
    with open(pkl_in, "rb") as f:
        base_data = pickle.load(f)
    base_scene: Scene = base_data["scene"]

    # 1. Re-cluster splats into 208 spatial+color clusters
    assign = cluster_splats_spatial_color(base_scene, N_COLORS, seed=42)
    new_splats = []
    for i, sp in enumerate(base_scene.splats):
        new_splats.append(
            Splat(
                x=sp.x,
                y=sp.y,
                z=sp.z,
                radius_q13=sp.radius_q13,
                color_idx=4 + int(assign[i]),
                opacity_q6=sp.opacity_q6,
                flags=sp.flags,
            )
        )

    # Initial fallback RGB per cluster from base static palette
    fallback_rgb = np.zeros((N_COLORS, 3), dtype=np.float32)
    for ci in range(N_COLORS):
        idxs = np.where(assign == ci)[0]
        if len(idxs) > 0:
            cols = [bgr555_to_rgb888(int(base_scene.palette[int(base_scene.splats[j].color_idx)])) for j in idxs]
            fallback_rgb[ci] = np.mean(cols, axis=0) / 255.0

    # 2. Render 32 PBR views around 360 deg with crisp studio reflections
    mesh = load_damaged_helmet(ROOT / "assets" / "DamagedHelmet.glb", yaw_deg=180.0, target_ext=1.78)
    renderer = HelmetRenderer(mesh, supersample=2)

    gt_views = []
    idx_maps = []
    dummy_pal = list(base_scene.palette)
    probe_scene = Scene(
        name="DAMAGED HELMET VD",
        bg_rgb555=base_scene.bg_rgb555,
        palette=dummy_pal,
        splats=new_splats,
    )

    try:
        for b in range(N_BINS):
            yaw_idx = b * (256 // N_BINS)
            img_ds, _, _, _ = renderer.render_view(yaw_idx, 4)
            gt_views.append(img_ds)
            idx_map, _ = render_scene_rgb(probe_scene, yaw_idx, 4)
            idx_maps.append(np.asarray(idx_map, dtype=np.int32))
    finally:
        renderer.release()

    # 3. Solve exact least-squares RGB per (yaw_bin, cluster) + visibility weights
    pal_rgb = np.zeros((N_BINS, N_COLORS, 3), dtype=np.float32)
    vis_cnt = np.zeros((N_BINS, N_COLORS), dtype=np.float32)
    for b in range(N_BINS):
        gt = gt_views[b]
        imap = idx_maps[b]
        for ci in range(N_COLORS):
            m = imap == (4 + ci)
            cnt = int(m.sum())
            if cnt > 0:
                pal_rgb[b, ci] = gt[m].mean(axis=0)
                vis_cnt[b, ci] = float(cnt)

    # Fill unseen bins for each cluster from nearest visible bin (circularly), else fallback
    for ci in range(N_COLORS):
        seen = np.where(vis_cnt[:, ci] > 0)[0]
        if len(seen) == 0:
            pal_rgb[:, ci] = fallback_rgb[ci]
            continue
        for b in range(N_BINS):
            if vis_cnt[b, ci] == 0:
                dists = np.minimum(np.abs(seen - b), N_BINS - np.abs(seen - b))
                nearest = seen[int(np.argmin(dists))]
                pal_rgb[b, ci] = pal_rgb[nearest, ci]

    # Gentle circular 3-tap temporal smoothing ([0.18, 0.64, 0.18]) for silky orbit reflection glides!
    pal_smooth = np.zeros_like(pal_rgb)
    for b in range(N_BINS):
        bm = (b - 1) % N_BINS
        bp = (b + 1) % N_BINS
        pal_smooth[b] = 0.18 * pal_rgb[bm] + 0.64 * pal_rgb[b] + 0.18 * pal_rgb[bp]

    # Quantize all 32 palettes to SNES BGR555
    pal_bins_555 = np.zeros((N_BINS, N_COLORS), dtype=np.uint16)
    for b in range(N_BINS):
        for ci in range(N_COLORS):
            r8, g8, b8 = (np.clip(pal_smooth[b, ci], 0.0, 1.0) * 255.0).round().astype(int)
            pal_bins_555[b, ci] = rgb888_to_bgr555(int(r8), int(g8), int(b8))

    # 4. Evaluate static SH-0 vs 32-bin View-Dependent PSNR across all 32 views!
    psnr_sh0, psnr_vd = [], []
    for b in range(N_BINS):
        yaw_idx = b * (256 // N_BINS)
        gt_u8 = (np.clip(gt_views[b], 0.0, 1.0) * 255.0).round().astype(np.uint8)

        _, rgb_sh0 = render_scene_rgb(base_scene, yaw_idx, 4)
        psnr_sh0.append(psnr_u8(np.asarray(rgb_sh0, dtype=np.uint8), gt_u8))

        pal_full = list(base_scene.palette[:4]) + [int(x) for x in pal_bins_555[b]] + [0] * (252 - N_COLORS)
        sc_b = Scene(name="VD", bg_rgb555=base_scene.bg_rgb555, palette=pal_full, splats=new_splats)
        _, rgb_vd = render_scene_rgb(sc_b, yaw_idx, 4)
        psnr_vd.append(psnr_u8(np.asarray(rgb_vd, dtype=np.uint8), gt_u8))

    print(
        f"32-view PSNR: Static SH-0 = {np.mean(psnr_sh0):.2f} dB  ->  "
        f"View-Dependent 32-bin = {np.mean(psnr_vd):.2f} dB  "
        f"(+{np.mean(psnr_vd) - np.mean(psnr_sh0):.2f} dB gain!)"
    )

    out_pkl = OUT / "helmet_viewdep.pkl"
    with open(out_pkl, "wb") as f:
        pickle.dump(
            {
                "splats": new_splats,
                "pal_bins_555": pal_bins_555,  # shape (32, 208) uint16
                "n_bins": N_BINS,
                "n_colors": N_COLORS,
                "bg_rgb555": base_scene.bg_rgb555,
                "psnr_sh0": float(np.mean(psnr_sh0)),
                "psnr_vd": float(np.mean(psnr_vd)),
            },
            f,
        )
    print(f"Saved view-dependent 3DGS data -> {out_pkl}")

    # 5. Save 3-row visual sweep (GT | Static SH-0 | View-Dependent 32-bin) across 5 visor/orbit angles!
    pick_bins = [28, 30, 0, 2, 4]  # -45, -22.5, 0, +22.5, +45 deg sweep across metallic visor!
    r_gt, r_sh0, r_vd = [], [], []
    for b in pick_bins:
        yaw_idx = b * (256 // N_BINS)
        r_gt.append((np.clip(gt_views[b], 0.0, 1.0) * 255.0).round().astype(np.uint8))
        _, rgb_sh0 = render_scene_rgb(base_scene, yaw_idx, 4)
        r_sh0.append(np.asarray(rgb_sh0, dtype=np.uint8))
        pal_full = list(base_scene.palette[:4]) + [int(x) for x in pal_bins_555[b]] + [0] * (252 - N_COLORS)
        sc_b = Scene(name="VD", bg_rgb555=base_scene.bg_rgb555, palette=pal_full, splats=new_splats)
        _, rgb_vd = render_scene_rgb(sc_b, yaw_idx, 4)
        r_vd.append(np.asarray(rgb_vd, dtype=np.uint8))

    comp = np.concatenate(
        [np.concatenate(r_gt, axis=1), np.concatenate(r_sh0, axis=1), np.concatenate(r_vd, axis=1)],
        axis=0,
    )
    comp_path = OUT / "viewdep_compare.png"
    Image.fromarray(comp, mode="RGB").save(comp_path)
    print(f"Saved visor sweep comparison -> {comp_path} ({comp.shape[1]}x{comp.shape[0]})")


if __name__ == "__main__":
    main()
