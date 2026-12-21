#!/usr/bin/env python3
"""
Apples-to-apples diff on MARIO:
  Original snes-superfx-3dgs Isotropic Bayer 3DGS (1,536 splats)
  vs.
  New Anisotropic Elliptical 3DGS (640 splats, solid-core oriented ellipses, zero Bayer fuzz!)
"""
from __future__ import annotations

import math
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
ML_DIR = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ref_render import (
    CAM_DIST,
    HEIGHT,
    INV_Z_LUT,
    SIN_LUT,
    WIDTH,
    bgr555_to_rgb888,
    read_splats_bin,
    render_scene_rgb,
)
from train_3dgs import build_optimal_palette_bgr555, ssim_torch
from train_aniso_3dgs import (
    ASPECTS,
    MAX_R,
    N_ANGLES,
    N_DIRS,
    AnisoGaussianModel,
    build_aniso_stamp_table,
    build_fibonacci_dirs,
)
from train_glb_viewdep import init_stratified


def render_snes_aniso_canonical(splats_aniso, dirs64, pal_208, py_masks, bg_rgb, yaw_idx, pitch_idx):
    """Bit-exact SNES Anisotropic Elliptical rasterizer at canonical SPEC.md scale (160x128)."""
    sy = SIN_LUT[yaw_idx & 255] / 32768.0
    cy = SIN_LUT[(yaw_idx + 64) & 255] / 32768.0
    sp = SIN_LUT[pitch_idx & 255] / 32768.0
    cp = SIN_LUT[(pitch_idx + 64) & 255] / 32768.0
    R = np.array([[cy, 0.0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]], dtype=np.float32)

    dir_lut = []
    for dv in dirs64:
        dc = R @ dv
        vx, vy = float(dc[0]), float(-dc[1])
        l2 = min(1.0, math.hypot(vx, vy))
        ang_idx = int(round((math.atan2(vy, vx) % math.pi) * N_ANGLES / math.pi)) % N_ANGLES
        dir_lut.append((ang_idx, l2))

    rgb_pal = [bgr555_to_rgb888(c) for c in pal_208]
    img = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    img[:, :] = bg_rgb

    cam_rel = CAM_DIST - 8192
    buckets = [[] for _ in range(256)]
    for x, y, z, rad_q13_x2, col_i, asp_idx, dir_id in splats_aniso:
        # Canonical SPEC.md projection (exact match to ref_render.py scale!)
        vx = int(R[0, 0] * x + R[0, 2] * z)
        vy = int(R[1, 0] * x + R[1, 1] * y + R[1, 2] * z)
        vz = int(R[2, 0] * x + R[2, 1] * y + R[2, 2] * z) + cam_rel
        if vz < 0:
            continue
        zidx = (vz * 2) >> 8
        if zidx < 0 or zidx >= 256:
            continue
        invz = INV_Z_LUT[zidx]
        rad_q13 = rad_q13_x2 // 2
        r_px = max(1, min(MAX_R, (rad_q13 * invz) >> 16))
        sx = 80 + ((vx * invz) >> 16)
        sy_p = 64 - ((vy * invz) >> 16)
        ang_idx, l2 = dir_lut[dir_id]
        eff_asp = int(round(asp_idx * l2))
        shape = 0 if eff_asp == 0 else (1 + (eff_asp - 1) * N_ANGLES + ang_idx)
        buckets[zidx].append((sx, sy_p, r_px, col_i, shape))

    for zidx in range(255, -1, -1):
        for sx, sy_p, r_px, col_i, shape in buckets[zidx]:
            rows_mask = py_masks[(r_px, shape)]
            rgb = rgb_pal[col_i]
            x0, y0, stride = sx - r_px, sy_p - r_px, 2 * r_px + 1
            for dy_i, m16 in enumerate(rows_mask):
                yy = y0 + dy_i
                if 0 <= yy < HEIGHT and m16:
                    for dx_i in range(stride):
                        if m16 & (0x8000 >> dx_i):
                            xx = x0 + dx_i
                            if 0 <= xx < WIDTH:
                                img[yy, xx] = rgb
    return img


def psnr_u8(a: np.ndarray, b: np.ndarray) -> float:
    mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
    return 60.0 if mse <= 1e-9 else 10.0 * math.log10((255.0 * 255.0) / mse)


def main():
    z = np.load(OUT / "mario_ds.npz")
    train_angles = [(int(a[0]), int(a[1])) for a in z["train_angles"]]
    test_angles = [(int(a[0]), int(a[1])) for a in z["test_angles"]]
    bg_rgb = tuple(int(c) for c in z["bg_rgb"].tolist())

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    train_t = torch.from_numpy(z["train_imgs"]).to(device)
    test_imgs_np = z["test_imgs"]
    sfm_pts = torch.from_numpy(z["sfm_pts"]).to(device)
    sfm_cols = torch.from_numpy(z["sfm_cols"]).to(device)

    # Load original snes-superfx-3dgs 1,536-splat Isotropic Bayer Mario
    orig_scenes = read_splats_bin(ML_DIR / "mario" / "out" / "mario_splats.bin")
    orig_scene = orig_scenes.scenes[0]
    print(f"Loaded original Isotropic Mario: {len(orig_scene.splats)} splats")

    # Train 640-splat Anisotropic Elliptical Mario on exact same 48 train views!
    num_splats, steps = 640, 650
    t0 = time.time()
    init_pts, init_cols = init_stratified(sfm_pts, sfm_cols, num_splats, seed=42)
    model = AnisoGaussianModel(init_pts, init_cols, bg_rgb).to(device)

    opt = torch.optim.Adam(
        [
            {"params": [model.means], "lr": 0.008},
            {"params": [model.log_rmaj], "lr": 0.025},
            {"params": [model.aspect_raw], "lr": 0.045},
            {"params": [model.tangents], "lr": 0.055},
            {"params": [model.opacity_logits], "lr": 0.04},
            {"params": [model.color_logits], "lr": 0.035},
        ]
    )
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=1e-4)
    rng = np.random.default_rng(42)
    order, ptr = rng.permutation(len(train_angles)), 0

    for step in range(steps):
        if ptr >= len(train_angles):
            order, ptr = rng.permutation(len(train_angles)), 0
        vi = int(order[ptr]); ptr += 1
        y, p = train_angles[vi]
        pred = model.render(y, p, chunk_size=160)
        gt = train_t[vi]
        op = torch.sigmoid(model.opacity_logits)
        loss = 0.8 * F.l1_loss(pred, gt) + 0.2 * (1.0 - ssim_torch(pred, gt)) + 0.012 * (op * (1.0 - op)).mean()
        opt.zero_grad(set_to_none=True); loss.backward(); opt.step(); sched.step()
        if step in (steps // 3, (2 * steps) // 3):
            with torch.no_grad():
                op_n = torch.sigmoid(model.opacity_logits)
                rm_n = torch.exp(model.log_rmaj)
                dead = op_n < 0.15
                nd = int(dead.sum().item())
                if nd > 0:
                    sc = op_n * rm_n; sc[dead] = -1.0
                    top = torch.topk(sc, min(nd, num_splats - nd)).indices
                    di = torch.nonzero(dead, as_tuple=False).squeeze(1)[: top.shape[0]]
                    model.means.data[di] = (model.means.data[top] + torch.randn((top.shape[0], 3), device=device) * rm_n[top, None] * 0.35).clamp(-0.97, 0.97)
                    model.log_rmaj.data[di] = model.log_rmaj.data[top] - math.log(1.25)
                    model.tangents.data[di] = model.tangents.data[top]
                    model.aspect_raw.data[di] = model.aspect_raw.data[top]
                    model.opacity_logits.data[di] = 2.0
                    model.color_logits.data[di] = model.color_logits.data[top]
        if (step + 1) % 200 == 0 or step == steps - 1:
            print(f"  [Mario Aniso {step+1}/{steps}] loss={loss.item():.4f} ({time.time()-t0:.1f}s)", flush=True)

    dirs64 = build_fibonacci_dirs(N_DIRS)
    stamp_blob, py_masks = build_aniso_stamp_table()
    with torch.no_grad():
        means, r_maj, aspect, u, op, cols = model.get_params()
        means_np, rmaj_np, asp_np, u_np, op_np, cols_np = (
            means.cpu().numpy(), r_maj.cpu().numpy(), aspect.cpu().numpy(),
            u.cpu().numpy(), op.cpu().numpy(), cols.cpu().numpy()
        )
    keep = op_np >= 0.30
    means_np, rmaj_np, asp_np, u_np, op_np, cols_np = (
        means_np[keep], rmaj_np[keep], asp_np[keep], u_np[keep], op_np[keep], cols_np[keep]
    )
    wts_np = op_np * (rmaj_np * rmaj_np) / np.maximum(asp_np, 1.0)
    pal_555_raw, pal_rgb_np = build_optimal_palette_bgr555(cols_np, wts_np, bg_rgb, n_colors=208, seed=42)
    pal_208 = [int(c) for c in pal_555_raw[4 : 4 + 208]]

    rgb_w = np.array([0.30, 0.59, 0.11], dtype=np.float32)
    asp_arr = np.array(ASPECTS, dtype=np.float32)
    splats_aniso = []
    for i in range(len(means_np)):
        col_i = int(np.argmin(np.sum(((pal_rgb_np - cols_np[i]) ** 2) * rgb_w[None, :], axis=1)))
        dir_id = int(np.argmax(np.abs(dirs64 @ u_np[i])))
        asp_idx = int(np.argmin(np.abs(asp_arr - asp_np[i])))
        x_q = int(np.clip(round(means_np[i, 0] * 8192.0), -8191, 8191))
        y_q = int(np.clip(round(means_np[i, 1] * 8192.0), -8191, 8191))
        z_q = int(np.clip(round(means_np[i, 2] * 8192.0), -8191, 8191))
        r_q = int(np.clip(round(rmaj_np[i] * 8192.0 * 2.0), 64, 4096))
        splats_aniso.append((x_q, y_q, z_q, r_q, col_i, asp_idx, dir_id))

    # Evaluate all 16 held-out test views!
    p_orig, p_fp32, p_aniso = [], [], []
    for ti, (y, p) in enumerate(test_angles):
        gt_u8 = (test_imgs_np[ti] * 255.0).clip(0, 255).round().astype(np.uint8)
        _, orig_u8 = render_scene_rgb(orig_scene, y, p)
        with torch.no_grad():
            fp_u8 = (model.render(y, p).cpu().numpy() * 255.0).clip(0, 255).round().astype(np.uint8)
        an_u8 = render_snes_aniso_canonical(splats_aniso, dirs64, pal_208, py_masks, bg_rgb, y, p)
        p_orig.append(psnr_u8(np.asarray(orig_u8, dtype=np.uint8), gt_u8))
        p_fp32.append(psnr_u8(fp_u8, gt_u8))
        p_aniso.append(psnr_u8(an_u8, gt_u8))

    print(
        f"MARIO 16-View Test PSNR:\n"
        f"  Original Isotropic Bayer (1,536 splats): {np.mean(p_orig):.2f} dB\n"
        f"  FP32 Anisotropic Ellipses (  640 splats): {np.mean(p_fp32):.2f} dB\n"
        f"  SNES Anisotropic Ellipses (  640 splats): {np.mean(p_aniso):.2f} dB",
        flush=True,
    )

    with open(OUT / "mario_aniso.pkl", "wb") as f:
        pickle.dump({"splats": splats_aniso, "dirs64": dirs64, "pal_208": pal_208, "stamp_blob": stamp_blob}, f)

    # Save crisp labeled 4-row comparison sheet (2x nearest-neighbor upscaled for easy visual diff!)
    pick = [0, 4, 8, 12]
    rows_imgs = []
    labels = [
        "1. GROUND TRUTH (PBR)",
        f"2. ORIGINAL SNES ISOTROPIC BAYER (1,536 splats | {np.mean(p_orig):.1f} dB)",
        f"3. FP32 ANISOTROPIC ELLIPSES (640 splats | {np.mean(p_fp32):.1f} dB)",
        f"4. SNES ANISOTROPIC ELLIPSES (640 splats | {np.mean(p_aniso):.1f} dB)",
    ]
    r0, r1, r2, r3 = [], [], [], []
    for ti in pick:
        y, p = test_angles[ti]
        r0.append((test_imgs_np[ti] * 255.0).clip(0, 255).round().astype(np.uint8))
        r1.append(np.asarray(render_scene_rgb(orig_scene, y, p)[1], dtype=np.uint8))
        with torch.no_grad():
            r2.append((model.render(y, p).cpu().numpy() * 255.0).clip(0, 255).round().astype(np.uint8))
        r3.append(render_snes_aniso_canonical(splats_aniso, dirs64, pal_208, py_masks, bg_rgb, y, p))

    W_tot = WIDTH * 4
    out_im = Image.new("RGB", (W_tot, (HEIGHT + 16) * 4), (10, 12, 20))
    draw = ImageDraw.Draw(out_im)
    for ri, (row_tiles, lbl) in enumerate(zip([r0, r1, r2, r3], labels)):
        y_off = ri * (HEIGHT + 16)
        draw.text((6, y_off + 2), lbl, fill=(235, 240, 255))
        strip = Image.fromarray(np.concatenate(row_tiles, axis=1), mode="RGB")
        out_im.paste(strip, (0, y_off + 16))
    out_path = OUT / "mario_iso_vs_aniso_diff.png"
    out_im.save(out_path)
    print(f"Saved Mario side-by-side diff -> {out_path}")


if __name__ == "__main__":
    main()
