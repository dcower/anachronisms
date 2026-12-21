#!/usr/bin/env python3
"""
True Anisotropic (Oriented Elliptical) 3D Gaussian Splatting trainer & SNES
SuperFX GSU-2 exporter!

Each splat has:
  - 3D position p = (x, y, z)
  - 3D unit tangent axis u in S^2 (quantized to 64 Fibonacci-sphere directions)
  - Major radius r_maj and aspect ratio a in [1.0, 4.0] (quantized to {1:1, 2:1, 3:1, 4:1})
  - Solid-core Super-Gaussian alpha (eliminates hairy Bayer-dithered edges!)
  - Color quantized to 208 optimal SNES BGR555 colors (zero spatial color-blur!)

Exports:
  - `out/{slug}_aniso.pkl`: quantized anisotropic splats, 64-dir Fibonacci LUT, 208-col palette
  - `out/{slug}_aniso_compare.png`: GT | FP32 Aniso 3DGS | Bit-Exact SNES Elliptical Render
"""
from __future__ import annotations

import argparse
import math
import pickle
import struct
import sys
import time
from pathlib import Path
from typing import List, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image

ROOT = Path(__file__).resolve().parent
ML_DIR = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dataset import build_camera_orbit
from ref_render import (
    CAM_DIST,
    FOCAL_PX,
    HEIGHT,
    INV_Z_LUT,
    SIN_LUT,
    WIDTH,
    bgr555_to_rgb888,
    rgb888_to_bgr555,
)
from train_3dgs import build_optimal_palette_bgr555, ssim_torch
from train_glb_viewdep import BG_RGB, MultiMeshRenderer, init_stratified, load_glb_parts

ASPECTS = (1.0, 1.85, 2.75, 3.85)  # 4 quantized ellipse aspect ratios: 1:1, ~2:1, ~3:1, ~4:1
N_DIRS = 64                         # 64 Fibonacci-sphere 3D unit tangent directions
N_ANGLES = 8                        # 8 screen-space orientations (0, 22.5, ..., 157.5 deg)
MAX_R = 7                           # Up to 15x15 px oriented ellipses!


def build_fibonacci_dirs(n: int = N_DIRS) -> np.ndarray:
    """64 uniform unit vectors on the 3D hemisphere (since u and -u define the same ellipse axis!)."""
    golden = math.pi * (3.0 - math.sqrt(5.0))
    dirs = np.zeros((n, 3), dtype=np.float32)
    for i in range(n):
        # Upper hemisphere z >= 0 covers all undirected 3D axes uniformly!
        z = (i + 0.5) / n  # 0..1
        r = math.sqrt(max(0.0, 1.0 - z * z))
        theta = golden * i
        dirs[i] = [math.cos(theta) * r, math.sin(theta) * r, z]
    return dirs


def build_aniso_stamp_table() -> Tuple[bytes, dict]:
    """
    Build crisp solid-core oriented elliptical stamp bitmasks for r = 1..MAX_R (7),
    25 shapes per radius:
      shape 0      : 1:1 circle
      shape 1..8   : aspect 1 (~2:1) at 8 angles (0..157.5 deg)
      shape 9..16  : aspect 2 (~3:1) at 8 angles
      shape 17..24 : aspect 3 (~4:1) at 8 angles
    Layout at $41:$7000 (fits easily inside 35,344 B!):
      - $7000..$71FF (512 B): offset table: offset[(r-1)*32 + shape] -> uint16 ROM addr
      - $7200..             : (2r+1) uint16 row bitmasks (MSB bit 15 = left pixel dx=-r)
    """
    base_addr = 0x7000
    off_table = bytearray(MAX_R * 32 * 2)  # 7 * 64 = 448 B -> pad to 512 B
    off_table.extend(bytes(512 - len(off_table)))
    data = bytearray()
    cur = base_addr + 512
    py_masks = {}

    for r in range(1, MAX_R + 1):
        stride = 2 * r + 1
        r_eff = r + 0.35
        for shape in range(25):
            if shape == 0:
                asp = 1.0
                ang = 0.0
            else:
                asp_idx = 1 + (shape - 1) // N_ANGLES
                ang_idx = (shape - 1) % N_ANGLES
                asp = ASPECTS[asp_idx]
                ang = ang_idx * math.pi / N_ANGLES
            ca, sa = math.cos(ang), math.sin(ang)
            r_maj = r_eff
            r_min = max(0.72, r_eff / asp)

            struct.pack_into("<H", off_table, ((r - 1) * 32 + shape) * 2, cur)
            rows_mask = []
            for dy in range(-r, r + 1):
                m16 = 0
                for dx in range(-r, r + 1):
                    # Rotate (dx, dy) into ellipse frame (screen +Y is down, consistent with sy)
                    u = dx * ca + dy * sa
                    v = -dx * sa + dy * ca
                    d2 = (u / r_maj) ** 2 + (v / r_min) ** 2
                    if d2 <= 1.0:
                        m16 |= 0x8000 >> (dx + r)
                if dy == 0 and m16 == 0:
                    m16 = 0x8000 >> r  # guarantee center pixel always hit
                rows_mask.append(m16)
                data.extend(struct.pack("<H", m16))
                cur += 2
            py_masks[(r, shape)] = rows_mask

    blob = bytes(off_table) + bytes(data)
    assert len(blob) <= 35344, f"Aniso stamp blob {len(blob)} > 35344!"
    blob = blob + bytes(35344 - len(blob))
    return blob, py_masks


def rot_mat_torch(yaw_idx: int, pitch_idx: int, device: torch.device) -> torch.Tensor:
    y = yaw_idx * 2.0 * math.pi / 256.0
    p_s = pitch_idx - 256 if pitch_idx >= 128 else pitch_idx
    p = p_s * 2.0 * math.pi / 256.0
    sy, cy = math.sin(y), math.cos(y)
    sp, cp = math.sin(p), math.cos(p)
    return torch.tensor(
        [[cy, 0.0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]],
        dtype=torch.float32,
        device=device,
    )


class AnisoGaussianModel(nn.Module):
    def __init__(self, init_pts: torch.Tensor, init_cols: torch.Tensor, bg_rgb: Tuple[int, int, int]):
        super().__init__()
        n = init_pts.shape[0]
        self.means = nn.Parameter(init_pts.clone())
        self.log_rmaj = nn.Parameter(torch.full((n,), math.log(0.085), dtype=torch.float32, device=init_pts.device))
        # aspect in [1.0, 3.85]: start around 2.0 so splats immediately align with edges!
        self.aspect_raw = nn.Parameter(torch.full((n,), -0.4, dtype=torch.float32, device=init_pts.device))
        # Unnormalized 3D tangent vector u_i
        rand_u = torch.randn((n, 3), dtype=torch.float32, device=init_pts.device)
        rand_u = F.normalize(rand_u, dim=-1)
        self.tangents = nn.Parameter(rand_u)
        self.opacity_logits = nn.Parameter(torch.full((n,), 2.2, dtype=torch.float32, device=init_pts.device))
        c_clamped = init_cols.clamp(0.02, 0.98)
        self.color_logits = nn.Parameter(torch.logit(c_clamped))

        self.register_buffer("bg", torch.tensor([c / 255.0 for c in bg_rgb], dtype=torch.float32))
        ys = torch.arange(HEIGHT, dtype=torch.float32)
        xs = torch.arange(WIDTH, dtype=torch.float32)
        gy, gx = torch.meshgrid(ys, xs, indexing="ij")
        self.register_buffer("gx", gx)  # [H, W]
        self.register_buffer("gy", gy)  # [H, W]

    def get_params(self):
        means = self.means.clamp(-0.97, 0.97)
        r_maj = torch.exp(self.log_rmaj).clamp(0.022, 0.145)
        aspect = 1.0 + 2.85 * torch.sigmoid(self.aspect_raw)  # [1.0, 3.85]
        u = F.normalize(self.tangents, dim=-1)
        op = torch.sigmoid(self.opacity_logits)
        cols = torch.sigmoid(self.color_logits)
        return means, r_maj, aspect, u, op, cols

    def render(self, yaw_idx: int, pitch_idx: int, chunk_size: int = 160) -> torch.Tensor:
        means, r_maj, aspect, u, op, cols = self.get_params()
        R = rot_mat_torch(yaw_idx, pitch_idx, means.device)
        cam_dist = CAM_DIST / 8192.0  # 2.5

        vc = means @ R.T
        z = vc[:, 2] + cam_dist
        valid = z > 0.65
        vc, z, r_maj, aspect, u, op, cols = vc[valid], z[valid], r_maj[valid], aspect[valid], u[valid], op[valid], cols[valid]

        # Sort back-to-front
        order = torch.argsort(z, descending=True)
        vc, z, r_maj, aspect, u, op, cols = vc[order], z[order], r_maj[order], aspect[order], u[order], op[order], cols[order]

        inv_z = float(FOCAL_PX) / z
        sx = (WIDTH * 0.5) + vc[:, 0] * inv_z
        sy = (HEIGHT * 0.5) - vc[:, 1] * inv_z
        r_px = (r_maj * inv_z).clamp(1.0, float(MAX_R))

        # Project 3D unit tangent u into 2D screen space (note screen +Y is down -> negate vy!)
        uc = u @ R.T
        vx = uc[:, 0]
        vy = -uc[:, 1]
        len2d = torch.sqrt(vx * vx + vy * vy + 1e-6).clamp(0.0, 1.0)
        ex = vx / (len2d + 1e-6)
        ey = vy / (len2d + 1e-6)
        # Foreshortened 2D aspect ratio
        a_2d = 1.0 + (aspect - 1.0) * len2d
        inv_rmaj = 1.0 / (r_px + 0.35)
        inv_rmin = a_2d / (r_px + 0.35)

        img = self.bg.view(1, 1, 3).expand(HEIGHT, WIDTH, 3).clone()
        n = vc.shape[0]
        for s0 in range(0, n, chunk_size):
            s1 = min(n, s0 + chunk_size)
            dx = self.gx[None, :, :] - sx[s0:s1, None, None]
            dy = self.gy[None, :, :] - sy[s0:s1, None, None]
            proj_u = (dx * ex[s0:s1, None, None] + dy * ey[s0:s1, None, None]) * inv_rmaj[s0:s1, None, None]
            proj_v = (-dx * ey[s0:s1, None, None] + dy * ex[s0:s1, None, None]) * inv_rmin[s0:s1, None, None]
            d2 = proj_u * proj_u + proj_v * proj_v
            # Sharp Super-Gaussian falloff matching crisp solid-core SNES elliptical stamps!
            g = torch.exp(-2.6 * (d2 * d2).clamp(max=20.0))
            alpha = (op[s0:s1, None, None] * g).clamp(0.0, 0.995)
            # Composite back-to-front in chunk
            one_minus = 1.0 - alpha
            # Fast sequential front-to-back transmittance inside chunk
            # Reverse chunk for cumprod transmittance
            a_rev = torch.flip(alpha, dims=[0])
            c_rev = torch.flip(cols[s0:s1], dims=[0])
            om_rev = torch.flip(one_minus, dims=[0])
            T = torch.cumprod(torch.cat([torch.ones_like(om_rev[:1]), om_rev[:-1]], dim=0), dim=0)
            w = a_rev * T
            chunk_col = (w[..., None] * c_rev[:, None, None, :]).sum(dim=0)
            chunk_T = om_rev.prod(dim=0)[..., None]
            img = chunk_col + chunk_T * img
        return img


def render_snes_aniso_exact(
    splats_aniso: List[Tuple[int, int, int, int, int, int, int]],
    dirs64: np.ndarray,
    pal_208: List[int],
    py_masks: dict,
    yaw_idx: int,
    pitch_idx: int,
) -> np.ndarray:
    """Bit-exact Python mirror of the SNES SuperFX GSU-2 Anisotropic Elliptical Rasterizer!"""
    sy = SIN_LUT[yaw_idx & 255] / 32768.0
    cy = SIN_LUT[(yaw_idx + 64) & 255] / 32768.0
    sp = SIN_LUT[pitch_idx & 255] / 32768.0
    cp = SIN_LUT[(pitch_idx + 64) & 255] / 32768.0
    R = np.array([[cy, 0.0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]], dtype=np.float32)

    # Precompute 64-entry per-frame 2D orientation & foreshortening LUT (exact mirror of GsuBuildDirLut!)
    dir_lut = []
    for d in dirs64:
        dc = R @ d
        vx, vy = float(dc[0]), float(-dc[1])  # screen +Y is down
        len2d = math.hypot(vx, vy)
        ang = math.atan2(vy, vx) % math.pi
        ang_idx = int(round(ang * N_ANGLES / math.pi)) % N_ANGLES
        dir_lut.append((ang_idx, min(1.0, len2d)))

    rgb_pal = [bgr555_to_rgb888(c) for c in pal_208]
    img = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    img[:, :] = BG_RGB

    cam_rel = CAM_DIST - 8192
    buckets = [[] for _ in range(256)]
    for x, y, z, rad_q13, col_i, asp_idx, dir_id in splats_aniso:
        # GSU fmult is (a*b)>>16, so R_q15 * pos_q13 >> 16 = pos_q12 (half of Q13)
        vx = int(R[0, 0] * x * 0.5 + R[0, 2] * z * 0.5)
        vy = int(R[1, 0] * x * 0.5 + R[1, 1] * y * 0.5 + R[1, 2] * z * 0.5)
        vz = int(R[2, 0] * x * 0.5 + R[2, 1] * y * 0.5 + R[2, 2] * z * 0.5) + cam_rel
        if vz < 0:
            continue
        zidx = (vz * 2) >> 8
        if zidx < 0 or zidx >= 256:
            continue
        invz = INV_Z_LUT[zidx]
        r_px = max(1, min(MAX_R, (rad_q13 * invz) >> 16))
        sx = 80 + ((vx * invz) >> 16)
        sy_p = 64 - ((vy * invz) >> 16)
        if sx + r_px < 0 or sx - r_px >= WIDTH or sy_p + r_px < 0 or sy_p - r_px >= HEIGHT:
            continue
        ang_idx, len2d = dir_lut[dir_id]
        # Foreshorten aspect ratio when viewed end-on
        eff_asp = int(round(asp_idx * len2d))
        shape = 0 if eff_asp == 0 else (1 + (eff_asp - 1) * N_ANGLES + ang_idx)
        buckets[zidx].append((sx, sy_p, r_px, col_i, shape))

    for zidx in range(255, -1, -1):
        for sx, sy_p, r_px, col_i, shape in buckets[zidx]:
            rows_mask = py_masks[(r_px, shape)]
            rgb = rgb_pal[col_i]
            x0 = sx - r_px
            y0 = sy_p - r_px
            stride = 2 * r_px + 1
            for dy_i, m16 in enumerate(rows_mask):
                yy = y0 + dy_i
                if yy < 0 or yy >= HEIGHT or m16 == 0:
                    continue
                for dx_i in range(stride):
                    if m16 & (0x8000 >> dx_i):
                        xx = x0 + dx_i
                        if 0 <= xx < WIDTH:
                            img[yy, xx] = rgb
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", type=Path, required=True)
    ap.add_argument("--slug", type=str, required=True)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "out")
    ap.add_argument("--yaw-deg", type=float, default=0.0)
    ap.add_argument("--dragon-style", action="store_true")
    ap.add_argument("--num-splats", type=int, default=640)
    ap.add_argument("--steps", type=int, default=750)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    parts = load_glb_parts(args.glb, yaw_deg=args.yaw_deg, dragon_style=args.dragon_style)
    renderer = MultiMeshRenderer(parts, supersample=2)

    try:
        train_angles, test_angles = build_camera_orbit(48, 16)
        train_imgs, all_pts, all_cols = [], [], []
        for y, p in train_angles:
            img_ds, _, pts, cols = renderer.render_view(y, p)
            train_imgs.append(torch.from_numpy(img_ds))
            all_pts.append(torch.from_numpy(pts))
            all_cols.append(torch.from_numpy(cols))
        test_imgs = [torch.from_numpy(renderer.render_view(y, p)[0]) for y, p in test_angles]
    finally:
        renderer.release()

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training ANISOTROPIC 3DGS ({args.slug}) on {device}: {args.num_splats} elliptical splats, {args.steps} steps", flush=True)
    train_t = torch.stack(train_imgs, dim=0).to(device)
    test_t = torch.stack(test_imgs, dim=0).to(device)
    sfm_pts = torch.cat(all_pts, dim=0).to(device)
    sfm_cols = torch.cat(all_cols, dim=0).to(device)

    t0 = time.time()
    init_pts, init_cols = init_stratified(sfm_pts, sfm_cols, args.num_splats, seed=42)
    model = AnisoGaussianModel(init_pts, init_cols, BG_RGB).to(device)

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
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=1e-4)
    rng = np.random.default_rng(42)
    order, ptr = rng.permutation(len(train_angles)), 0

    for step in range(args.steps):
        if ptr >= len(train_angles):
            order, ptr = rng.permutation(len(train_angles)), 0
        vi = int(order[ptr]); ptr += 1
        y, p = train_angles[vi]
        pred = model.render(y, p, chunk_size=160)
        gt = train_t[vi]
        l1 = F.l1_loss(pred, gt)
        ss = 1.0 - ssim_torch(pred, gt)
        op = torch.sigmoid(model.opacity_logits)
        # Encourage crisp opaque splats (solid-core ellipses!)
        op_reg = 0.012 * (op * (1.0 - op)).mean()
        loss = 0.8 * l1 + 0.2 * ss + op_reg
        opt.zero_grad(set_to_none=True); loss.backward(); opt.step(); sched.step()

        if step in (args.steps // 3, (2 * args.steps) // 3):
            with torch.no_grad():
                op_now = torch.sigmoid(model.opacity_logits)
                rm_now = torch.exp(model.log_rmaj)
                dead = op_now < 0.15
                nd = int(dead.sum().item())
                if nd > 0:
                    sc = op_now * rm_now; sc[dead] = -1.0
                    top = torch.topk(sc, min(nd, args.num_splats - nd)).indices
                    di = torch.nonzero(dead, as_tuple=False).squeeze(1)[: top.shape[0]]
                    model.means.data[di] = (model.means.data[top] + torch.randn((top.shape[0], 3), device=device) * rm_now[top, None] * 0.35).clamp(-0.97, 0.97)
                    model.log_rmaj.data[di] = model.log_rmaj.data[top] - math.log(1.25)
                    model.tangents.data[di] = model.tangents.data[top]
                    model.aspect_raw.data[di] = model.aspect_raw.data[top]
                    model.opacity_logits.data[di] = 2.0
                    model.color_logits.data[di] = model.color_logits.data[top]

        if (step + 1) % 150 == 0 or step == args.steps - 1:
            print(f"  [Aniso {step+1:4d}/{args.steps}] loss={loss.item():.4f} l1={l1.item():.4f} ({time.time()-t0:.1f}s)", flush=True)

    # Quantize to SNES Anisotropic format!
    dirs64 = build_fibonacci_dirs(N_DIRS)
    stamp_blob, py_masks = build_aniso_stamp_table()
    with torch.no_grad():
        means, r_maj, aspect, u, op, cols = model.get_params()
        means_np = means.cpu().numpy()
        rmaj_np = r_maj.cpu().numpy()
        asp_np = aspect.cpu().numpy()
        u_np = u.cpu().numpy()
        op_np = op.cpu().numpy()
        cols_np = cols.cpu().numpy()

    # Keep only visible opaque splats
    keep = op_np >= 0.30
    means_np, rmaj_np, asp_np, u_np, op_np, cols_np = (
        means_np[keep], rmaj_np[keep], asp_np[keep], u_np[keep], op_np[keep], cols_np[keep]
    )
    wts_np = op_np * (rmaj_np * rmaj_np) / np.maximum(asp_np, 1.0)
    pal_555_raw, pal_rgb_np = build_optimal_palette_bgr555(cols_np, wts_np, BG_RGB, n_colors=208, seed=42)
    pal_208 = [int(c) for c in pal_555_raw[4 : 4 + 208]]

    # Snap each splat to nearest 208 color, nearest 64 Fibonacci dir, nearest 4 aspect ratios
    rgb_w = np.array([0.30, 0.59, 0.11], dtype=np.float32)
    splats_aniso = []
    asp_arr = np.array(ASPECTS, dtype=np.float32)
    for i in range(len(means_np)):
        # Color
        d2 = np.sum(((pal_rgb_np - cols_np[i]) ** 2) * rgb_w[None, :], axis=1)
        col_i = int(np.argmin(d2))
        # Direction (undirected: maximize |dot(u, d)|)
        dir_id = int(np.argmax(np.abs(dirs64 @ u_np[i])))
        # Aspect
        asp_idx = int(np.argmin(np.abs(asp_arr - asp_np[i])))
        # Fixed-point coords (note GSU fmult shifts by 16 -> multiply radius by 2 to match invz>>16!)
        x_q = int(np.clip(round(means_np[i, 0] * 8192.0), -8191, 8191))
        y_q = int(np.clip(round(means_np[i, 1] * 8192.0), -8191, 8191))
        z_q = int(np.clip(round(means_np[i, 2] * 8192.0), -8191, 8191))
        r_q = int(np.clip(round(rmaj_np[i] * 8192.0 * 2.0), 64, 4096))
        splats_aniso.append((x_q, y_q, z_q, r_q, col_i, asp_idx, dir_id))

    # Evaluate FP32 vs Bit-Exact SNES Anisotropic PSNR on held-out test views!
    def psnr_u8(a, b):
        mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
        return 60.0 if mse <= 1e-9 else 10.0 * math.log10((255.0 * 255.0) / mse)

    p_fp32, p_snes = [], []
    for ti, (y, p) in enumerate(test_angles):
        gt_u8 = (test_imgs[ti].numpy() * 255.0).clip(0, 255).round().astype(np.uint8)
        with torch.no_grad():
            fp_u8 = (model.render(y, p).cpu().numpy() * 255.0).clip(0, 255).round().astype(np.uint8)
        sn_u8 = render_snes_aniso_exact(splats_aniso, dirs64, pal_208, py_masks, y, p)
        p_fp32.append(psnr_u8(fp_u8, gt_u8))
        p_snes.append(psnr_u8(sn_u8, gt_u8))

    asp_hist = [sum(1 for s in splats_aniso if s[5] == k) for k in range(4)]
    print(
        f"  [{args.slug} ANISO DONE in {time.time()-t0:.1f}s] {len(splats_aniso)} splats "
        f"(asp 1:1/2:1/3:1/4:1 = {asp_hist}) | FP32={np.mean(p_fp32):.2f} dB | SNES-Aniso={np.mean(p_snes):.2f} dB!",
        flush=True,
    )

    out_pkl = args.out_dir / f"{args.slug}_aniso.pkl"
    with open(out_pkl, "wb") as f:
        pickle.dump(
            {
                "splats": splats_aniso,
                "dirs64": dirs64,
                "pal_208": pal_208,
                "stamp_blob": stamp_blob,
                "psnr_fp32": float(np.mean(p_fp32)),
                "psnr_snes": float(np.mean(p_snes)),
            },
            f,
        )

    # Save 3-row visual comparison (GT | FP32 Aniso | Bit-Exact SNES Aniso) across 4 test views
    pick = [0, 4, 8, 12]
    r_gt, r_fp, r_sn = [], [], []
    for ti in pick:
        y, p = test_angles[ti]
        r_gt.append((test_imgs[ti].numpy() * 255.0).clip(0, 255).round().astype(np.uint8))
        with torch.no_grad():
            r_fp.append((model.render(y, p).cpu().numpy() * 255.0).clip(0, 255).round().astype(np.uint8))
        r_sn.append(render_snes_aniso_exact(splats_aniso, dirs64, pal_208, py_masks, y, p))
    comp = np.concatenate([np.concatenate(r_gt, axis=1), np.concatenate(r_fp, axis=1), np.concatenate(r_sn, axis=1)], axis=0)
    comp_path = args.out_dir / f"{args.slug}_aniso_compare.png"
    Image.fromarray(comp, mode="RGB").save(comp_path)
    print(f"Saved {comp_path} ({comp.shape[1]}x{comp.shape[0]})")


if __name__ == "__main__":
    main()
