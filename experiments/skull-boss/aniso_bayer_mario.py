#!/usr/bin/env python3
"""
Anisotropic + Bayer 3DGS for SNES SuperFX, apples-to-apples vs the original isotropic Mario.

Design: a strict superset of the original snes-superfx-3dgs renderer.
  - Same 12-byte splat (Q2.14 xyz, Q3.13 radius, color_idx, opacity_q6), same projection, same
    fmult truncation, same per-splat Bayer 4x4 offset, same PLOT rule `(op*g)>>8 > bayer`,
    same MAX_R=15, same 252-color palette, same QAT + calibration recipe.
  - The only change: the unused 16-bit `flags` field now holds an ellipse descriptor
    (aspect idx << 8 | 3D axis idx in 256 Fibonacci dirs), and the Gaussian LUT becomes an
    oriented-ellipse LUT g[r][aspect][foreshortening][angle].
  - With aspect = 1:1 this reduces *exactly* to the original isotropic splat.
  - Foreshortening is modeled properly: an elongated splat seen end-on shrinks to a small
    circle of its minor radius (the previous prototype wrongly drew a big circle).
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
ML_DIR = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
for p in (ML_DIR, ML_DIR / "mario"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from ref_render import (  # noqa: E402
    BAYER4,
    CAM_DIST,
    FOCAL_PX,
    HEIGHT,
    INV_Z_LUT,
    MAX_R,
    WIDTH,
    Z_NEAR,
    bgr555_to_rgb888,
    fmult,
    read_splats_bin,
    render_scene_rgb,
    rgb888_to_bgr555,
    rotation_matrix_q15,
)
from train_3dgs import build_optimal_palette_bgr555, rotation_matrix_float, ssim_torch, ste_quant_palette, ste_round  # noqa: E402
from train_mario import init_stratified_mario_splats, load_mario_dataset_npz  # noqa: E402

sys.path.insert(0, str(ML_DIR / "link"))
SCENE = "mario"  # set by --scene


def init_splats(sfm_pts, sfm_cols, n, seed):
    if SCENE == "link":
        from train_link import init_stratified_link_splats
        return init_stratified_link_splats(sfm_pts, sfm_cols, n, seed=seed)
    return init_stratified_mario_splats(sfm_pts, sfm_cols, n, seed=seed)

ASPECTS = (1.0, 1.8, 2.7, 3.8)
LEN_LV = (0.0, 0.45, 0.75, 1.0)
N_ANG = 8
N_DIRS = 256
HARD = False  # set by --hard: train/render with binary (undithered) coverage


def fib_dirs(n: int = N_DIRS) -> np.ndarray:
    """Uniform undirected 3D axes (upper hemisphere)."""
    g = math.pi * (3.0 - math.sqrt(5.0))
    out = np.zeros((n, 3), dtype=np.float32)
    for i in range(n):
        z = (i + 0.5) / n
        r = math.sqrt(max(0.0, 1.0 - z * z))
        out[i] = (math.cos(g * i) * r, math.sin(g * i) * r, z)
    return out


DIRS = fib_dirs()


def ellipse_axes(asp: float, l: float) -> tuple[float, float]:
    """Screen semi-axes (fractions of r_eff) of a prolate ellipsoid (major=1, minor=1/asp) whose axis projects with length l."""
    b = 1.0 / asp
    a = math.sqrt(l * l + (1.0 - l * l) * b * b)
    return a, b


def build_aniso_gauss_luts() -> dict:
    """g[(r, ai, li, ang)] -> (2r+1)^2 uint8 in 0..64. ai=0 is the original isotropic LUT exactly."""
    luts = {}
    for r in range(1, MAX_R + 1):
        r_eff = r + 0.5
        ys, xs = np.mgrid[-r : r + 1, -r : r + 1].astype(np.float64)
        for ai, asp in enumerate(ASPECTS):
            for li, l in enumerate(LEN_LV):
                a, b = ellipse_axes(asp, l)
                A = a * r_eff
                B = max(0.55, b * r_eff)
                for ang in range(N_ANG):
                    th = ang * math.pi / N_ANG
                    ca, sa = math.cos(th), math.sin(th)
                    u = xs * ca + ys * sa
                    v = -xs * sa + ys * ca
                    q = (u / A) ** 2 + (v / B) ** 2
                    g = np.where(q > 1.0, 0, np.clip(np.round(64.0 * np.exp(-2.0 * q)), 0, 64)).astype(np.int32)
                    luts[(r, ai, li, ang)] = g
                    if ai == 0:
                        break  # circle: angle/len irrelevant
                if ai == 0:
                    break
    return luts


AG_LUTS = build_aniso_gauss_luts()


def shape_key(r: int, ai: int, dir_screen: tuple[float, float]) -> tuple:
    if ai == 0:
        return (r, 0, 0, 0)
    vx, vy = dir_screen
    l = min(1.0, math.hypot(vx, vy))
    li = int(np.argmin([abs(l - x) for x in LEN_LV]))
    ang = int(round((math.atan2(vy, vx) % math.pi) * N_ANG / math.pi)) % N_ANG
    return (r, ai, li, ang)


def render_snes_aniso(splats, palette, yaw_idx, pitch_idx):
    """Bit-exact mirror of ref_render.render_scene_indices with oriented-ellipse LUTs. splats: list of (x,y,z,rad,cidx,op,flags)."""
    r00, r01, r02, r10, r11, r12, r20, r21, r22 = rotation_matrix_q15(yaw_idx, pitch_idx)
    Rf = np.array([[r00, r01, r02], [r10, r11, r12], [r20, r21, r22]], dtype=np.float64) / 32768.0
    dir_scr = DIRS.astype(np.float64) @ Rf.T  # per-frame 256-entry axis LUT
    cx, cy = WIDTH >> 1, HEIGHT >> 1
    head = [[] for _ in range(256)]
    for idx, (x, y, z, rad, cidx, op, flags) in enumerate(splats):
        vx = fmult(x, r00) + fmult(y, r01) + fmult(z, r02)
        vy = fmult(x, r10) + fmult(y, r11) + fmult(z, r12)
        vz = fmult(x, r20) + fmult(y, r21) + fmult(z, r22) + CAM_DIST
        if vz < Z_NEAR:
            continue
        zi = (vz - Z_NEAR) >> 7
        if zi > 255:
            continue
        iz = INV_Z_LUT[zi]
        sx = cx + fmult(vx, iz)
        sy = cy - fmult(vy, iz)
        r_px = min(MAX_R, max(1, fmult(rad, iz)))
        ai = (flags >> 8) & 3
        d = dir_scr[flags & 255]
        key = shape_key(r_px, ai, (float(d[0]), float(-d[1])))
        head[zi].append((idx, sx, sy, r_px, cidx, op, key))

    fb = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    bayer = np.array(BAYER4, dtype=np.int32).reshape(4, 4)
    for zi in range(255, -1, -1):
        # original walks a LIFO linked list per bucket -> reverse insertion order
        for idx, sx, sy, r, cidx, op, key in reversed(head[zi]):
            g = AG_LUTS[key]
            x0, x1 = max(0, sx - r), min(WIDTH, sx + r + 1)
            y0, y1 = max(0, sy - r), min(HEIGHT, sy + r + 1)
            if x0 >= x1 or y0 >= y1:
                continue
            gw = g[y0 - (sy - r) : y1 - (sy - r), x0 - (sx - r) : x1 - (sx - r)]
            ox, oy = idx & 3, (idx >> 2) & 3
            py = (np.arange(y0, y1) + oy) & 3
            px = (np.arange(x0, x1) + ox) & 3
            th = bayer[py[:, None], px[None, :]]
            w = (op * gw) >> 8
            hit = (gw > 0) & (w > th)
            if HARD:
                hit = (op * gw) >= 2048
            fb[y0:y1, x0:x1][hit] = cidx
    pal = np.array([bgr555_to_rgb888(c) for c in palette], dtype=np.uint8)
    return pal[fb]


class AnisoModel(nn.Module):
    def __init__(self, init_pts, init_cols, bg_rgb, init_radius):
        super().__init__()
        n = init_pts.shape[0]
        dev = init_pts.device
        self.means = nn.Parameter(init_pts.clone())
        self.log_radius = nn.Parameter(torch.full((n,), math.log(init_radius), device=dev))
        self.aspect_raw = nn.Parameter(torch.full((n,), -2.0, device=dev))  # starts ~isotropic (asp ~1.3)
        self.axis = nn.Parameter(F.normalize(torch.randn((n, 3), device=dev), dim=-1))
        self.opacity_logits = nn.Parameter(torch.full((n,), 1.25, device=dev))
        self.color_logits = nn.Parameter(torch.logit(init_cols.clamp(0.02, 0.98)))
        self.register_buffer("bg", torch.tensor([c / 255.0 for c in bg_rgb], dtype=torch.float32))
        yy, xx = torch.meshgrid(torch.arange(HEIGHT, dtype=torch.float32), torch.arange(WIDTH, dtype=torch.float32), indexing="ij")
        self.register_buffer("px", xx.reshape(-1))
        self.register_buffer("py", yy.reshape(-1))
        self.register_buffer("dirs", torch.from_numpy(DIRS))
        self.register_buffer("asp_lv", torch.tensor(ASPECTS))
        self.register_buffer("len_lv", torch.tensor(LEN_LV))

    def params(self, quantize=False, palette_rgb=None):
        means = self.means.clamp(-1.0, 1.0)
        radius = torch.exp(self.log_radius).clamp(0.02, 0.28)
        asp = 1.0 + 2.8 * torch.sigmoid(self.aspect_raw)
        axis = F.normalize(self.axis, dim=-1)
        op = torch.sigmoid(self.opacity_logits)
        col = torch.sigmoid(self.color_logits)
        if quantize:
            means = ste_round(means * 16384.0) / 16384.0
            radius = ste_round(radius * 8192.0) / 8192.0
            op = ste_round(op.clamp(4 / 64, 1.0) * 64.0) / 64.0
            ai = torch.argmin((asp[:, None] - self.asp_lv[None, :]).abs(), dim=1)
            asp = asp + (self.asp_lv[ai] - asp).detach()
            dot = axis @ self.dirs.T
            di = dot.abs().argmax(dim=1)
            sgn = torch.sign(dot.gather(1, di[:, None])).squeeze(1)
            axis = axis + (self.dirs[di] * sgn[:, None] - axis).detach()
            if palette_rgb is not None:
                col = ste_quant_palette(col, palette_rgb)
        return means, radius, asp, axis, op, col

    def render(self, yaw_idx, pitch_idx, quantize=False, palette_rgb=None, chunk=128):
        dev = self.means.device
        yaw = yaw_idx * 2 * math.pi / 256
        ps = pitch_idx - 256 if pitch_idx >= 128 else pitch_idx
        R = rotation_matrix_float(yaw, ps * 2 * math.pi / 256, dev)
        means, radius, asp, axis, op, col = self.params(quantize, palette_rgb)
        v = means @ R.T
        vz = v[:, 2] + CAM_DIST / 8192.0
        valid = (vz > 1.0) & (vz < 4.9)
        vzs = vz.clamp_min(1.0)
        iz = float(FOCAL_PX) / vzs
        sx = WIDTH * 0.5 + v[:, 0] * iz
        sy = HEIGHT * 0.5 - v[:, 1] * iz
        r_px = (radius * iz).clamp(1.0, float(MAX_R))
        if quantize:
            r_px = (r_px + (torch.floor(r_px) - r_px).detach()).clamp(1.0, float(MAX_R))
        r_eff = r_px + 0.5

        a3 = axis @ R.T
        ex, ey = a3[:, 0], -a3[:, 1]
        l = torch.sqrt(ex * ex + ey * ey + 1e-8).clamp(max=1.0)
        th = torch.atan2(ey, ex)
        if quantize:
            li = torch.argmin((l[:, None] - self.len_lv[None, :]).abs(), dim=1)
            l = l + (self.len_lv[li] - l).detach()
            thq = torch.round(torch.remainder(th, math.pi) * N_ANG / math.pi) * (math.pi / N_ANG)
            th = th + (thq - th).detach()
        b = 1.0 / asp
        a = torch.sqrt(l * l + (1 - l * l) * b * b)
        A = a * r_eff
        B = torch.maximum(b * r_eff, torch.full_like(b, 0.55))
        ca, sa = torch.cos(th), torch.sin(th)

        order = torch.argsort(vzs)
        sx, sy, A, B, ca, sa = sx[order], sy[order], A[order], B[order], ca[order], sa[order]
        opv = (op * valid.float())[order]
        cols = col[order]
        P = self.px.shape[0]
        T = torch.ones(P, device=dev)
        C = torch.zeros(P, 3, device=dev)
        n = order.shape[0]
        for s in range(0, n, chunk):
            e = min(n, s + chunk)
            dx = self.px[:, None] - sx[None, s:e]
            dy = self.py[:, None] - sy[None, s:e]
            u = dx * ca[None, s:e] + dy * sa[None, s:e]
            w = -dx * sa[None, s:e] + dy * ca[None, s:e]
            q = (u / A[None, s:e]) ** 2 + (w / B[None, s:e]) ** 2
            g = torch.exp(-2.0 * q.clamp(max=30.0))
            if quantize:
                g = g * (q <= 1.0).float()
            alpha = (opv[None, s:e] * g).clamp(0.0, 0.995)
            if quantize and getattr(self, "hard", False):
                # Hard coverage: pixel is written iff op*g >= 0.5 (STE through the smooth alpha)
                hard_a = (alpha >= 0.5).float() * 0.995
                alpha = alpha + (hard_a - alpha).detach()
            lo = torch.log((1 - alpha).clamp_min(1e-6))
            Tc = T[:, None] * torch.exp(torch.cumsum(lo, 1) - lo)
            C = C + (Tc * alpha) @ cols[s:e]
            T = T * torch.exp(lo.sum(1))
        return (C + T[:, None] * self.bg[None]).view(HEIGHT, WIDTH, 3).clamp(0, 1)


def export(model, pal_rgb, radius_add_px=0.0, op_gamma=1.0):
    with torch.no_grad():
        means, radius, asp, axis, op, col = model.params(False)
        m, r, a, ax, o, c = (t.cpu().numpy() for t in (means, radius, asp, axis, op, col))
    w = np.array([0.30, 0.59, 0.11], dtype=np.float32)
    pidx = np.argmin((((c[:, None] - pal_rgb[None]) ** 2) * w).sum(2), axis=1) + 4
    world_add = radius_add_px * ((CAM_DIST / 8192.0) / FOCAL_PX)
    out = []
    for i in range(len(m)):
        if o[i] < 0.08:
            continue
        opq = min(64, max(4, int(round((float(o[i]) ** op_gamma) * 64))))
        xq, yq, zq = (max(-16384, min(16384, int(round(float(m[i, k]) * 16384)))) for k in range(3))
        rq = max(128, min(4096, int(round((float(r[i]) + world_add) * 8192))))
        ai = int(np.argmin(np.abs(np.array(ASPECTS) - a[i])))
        di = int(np.argmax(np.abs(DIRS @ ax[i])))
        out.append((xq, yq, zq, rq, int(pidx[i]), opq, (ai << 8) | di))
    return out


def psnr(a, b):
    mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
    return 99.0 if mse < 1e-9 else 10 * math.log10(255 * 255 / mse)


def train(ds, n, steps_fp32, steps_qat, dev, seed=42):
    t0 = time.time()
    tr_a, tr_i = ds["train_angles"], ds["train_imgs"]
    init_rad = float(np.clip(0.088 * math.sqrt(512.0 / n), 0.036, 0.12))
    ip, ic = init_splats(ds["sfm_pts"], ds["sfm_cols"], n, seed)
    model = AnisoModel(ip, ic, ds["bg_rgb"], init_rad).to(dev)
    model.hard = HARD
    opt = torch.optim.Adam([
        {"params": [model.means], "lr": 0.008},
        {"params": [model.log_radius], "lr": 0.025},
        {"params": [model.aspect_raw], "lr": 0.04},
        {"params": [model.axis], "lr": 0.04},
        {"params": [model.opacity_logits], "lr": 0.045},
        {"params": [model.color_logits], "lr": 0.035},
    ])
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps_fp32, eta_min=1e-4)
    rng = np.random.default_rng(seed)
    order, ptr = rng.permutation(len(tr_a)), 0

    def next_view():
        nonlocal order, ptr
        if ptr >= len(tr_a):
            order, ptr = rng.permutation(len(tr_a)), 0
        vi = int(order[ptr]); ptr += 1
        return vi

    for step in range(steps_fp32):
        vi = next_view()
        pred = model.render(*tr_a[vi])
        gt = tr_i[vi]
        loss = 0.8 * F.l1_loss(pred, gt) + 0.2 * (1 - ssim_torch(pred, gt)) + 0.004 * F.relu(torch.exp(model.log_radius) - 0.16).mean()
        opt.zero_grad(set_to_none=True); loss.backward(); opt.step(); sch.step()
        if step in (steps_fp32 // 3, 2 * steps_fp32 // 3):
            with torch.no_grad():
                op = torch.sigmoid(model.opacity_logits); rad = torch.exp(model.log_radius)
                dead = op < 0.08; nd = int(dead.sum())
                if nd:
                    sc = op * rad; sc[dead] = -1
                    top = torch.topk(sc, min(nd, n - nd)).indices
                    di = torch.nonzero(dead).squeeze(1)[: top.shape[0]]
                    model.means.data[di] = (model.means.data[top] + torch.randn(len(top), 3, device=dev) * rad[top, None] * 0.35).clamp(-0.98, 0.98)
                    model.log_radius.data[di] = model.log_radius.data[top] - math.log(1.35)
                    model.log_radius.data[top] -= math.log(1.25)
                    model.aspect_raw.data[di] = model.aspect_raw.data[top]
                    model.axis.data[di] = model.axis.data[top]
                    model.opacity_logits.data[di] = 1.0
                    model.color_logits.data[di] = model.color_logits.data[top]
        if (step + 1) % 300 == 0:
            print(f"  [n={n} FP32 {step+1}/{steps_fp32}] loss={loss.item():.4f} ({time.time()-t0:.0f}s)", flush=True)

    def palette():
        with torch.no_grad():
            _, rad, asp, _, op, col = model.params(False)
            wts = (op * rad * rad / asp).cpu().numpy()
        return build_optimal_palette_bgr555(col.cpu().numpy(), wts, ds["bg_rgb"], n_colors=252, seed=seed)

    pal555, pal_rgb = palette()
    pal_t = torch.from_numpy(pal_rgb).to(dev)
    qopt = torch.optim.Adam([
        {"params": [model.means], "lr": 0.0025},
        {"params": [model.log_radius], "lr": 0.010},
        {"params": [model.aspect_raw], "lr": 0.015},
        {"params": [model.axis], "lr": 0.012},
        {"params": [model.opacity_logits], "lr": 0.030},
        {"params": [model.color_logits], "lr": 0.015},
    ])
    qsch = torch.optim.lr_scheduler.CosineAnnealingLR(qopt, T_max=max(1, steps_qat), eta_min=5e-5)
    for step in range(steps_qat):
        vi = next_view()
        pred = model.render(*tr_a[vi], quantize=True, palette_rgb=pal_t)
        gt = tr_i[vi]
        op = torch.sigmoid(model.opacity_logits)
        op_push = (op * (1 - op)).mean() + 0.008 * F.relu(0.92 - op).mean()
        loss = 0.8 * F.l1_loss(pred, gt) + 0.2 * (1 - ssim_torch(pred, gt)) + 0.018 * op_push + 0.004 * F.relu(torch.exp(model.log_radius) - 0.16).mean()
        qopt.zero_grad(set_to_none=True); loss.backward(); qopt.step(); qsch.step()
        if (step + 1) % 200 == 0:
            print(f"  [n={n} QAT {step+1}/{steps_qat}] loss={loss.item():.4f} ({time.time()-t0:.0f}s)", flush=True)

    pal555, pal_rgb = palette()
    pal555 = (list(pal555) + [0] * 256)[:256]

    # Same calibration grid as the original, on 8 train views only
    cal = list(range(0, len(tr_a), max(1, len(tr_a) // 8)))[:8]
    gts = [(tr_i[i].cpu().numpy() * 255).round().clip(0, 255).astype(np.uint8) for i in cal]
    best, best_p = (0.5, 0.5), -1
    for r_add in (0.0, 0.5, 0.9):
        for g in (0.25, 0.5, 0.8):
            sp = export(model, pal_rgb, r_add, g)
            p = np.mean([psnr(render_snes_aniso(sp, pal555, *tr_a[i]), gt) for i, gt in zip(cal, gts)])  # noqa
            if p > best_p:
                best_p, best = p, (r_add, g)
    splats = export(model, pal_rgb, *best)
    print(f"  [n={n}] done in {time.time()-t0:.0f}s, calib={best}", flush=True)
    return model, splats, pal555


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--counts", type=str, default="640,1536")
    ap.add_argument("--steps-fp32", type=int, default=1200)
    ap.add_argument("--steps-qat", type=int, default=600)
    ap.add_argument("--hard", action="store_true")
    ap.add_argument("--scene", default="mario", choices=["mario", "link"])
    args = ap.parse_args()
    global HARD, SCENE
    HARD = args.hard
    SCENE = args.scene
    tag = ("_hard" if HARD else "")
    pre = SCENE

    dev = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    ds = load_mario_dataset_npz(OUT / f"{pre}_ds.npz", dev)
    te_a = ds["test_angles"]
    te_gt = [(t.cpu().numpy() * 255).round().clip(0, 255).astype(np.uint8) for t in ds["test_imgs"]]

    orig = read_splats_bin(ML_DIR / pre / "out" / f"{pre}_splats.bin").scenes[0]
    orig_imgs = [np.asarray(render_scene_rgb(orig, y, p)[1], dtype=np.uint8) for y, p in te_a]
    results = {"orig_iso_1532": {"psnr": float(np.mean([psnr(a, b) for a, b in zip(orig_imgs, te_gt)])), "n": len(orig.splats)}}
    print(f"Original isotropic Bayer ({len(orig.splats)} splats): {results['orig_iso_1532']['psnr']:.2f} dB", flush=True)

    rows = {"orig": orig_imgs}
    for n in [int(x) for x in args.counts.split(",")]:
        model, splats, pal = train(ds, n, args.steps_fp32, args.steps_qat, dev)
        imgs = [render_snes_aniso(splats, pal, y, p) for y, p in te_a]
        hist = np.bincount([(s[6] >> 8) & 3 for s in splats], minlength=4).tolist()
        results[f"aniso_bayer_{n}"] = {"psnr": float(np.mean([psnr(a, b) for a, b in zip(imgs, te_gt)])), "n": len(splats), "aspect_hist": hist}
        print(f"Aniso+Bayer ({len(splats)} splats, aspect hist {hist}): {results[f'aniso_bayer_{n}']['psnr']:.2f} dB", flush=True)
        rows[n] = imgs
        with open(OUT / f"{pre}_aniso_bayer_{n}{tag}.pkl", "wb") as f:
            pickle.dump({"splats": splats, "palette": pal, "aspects": ASPECTS, "len_lv": LEN_LV, "n_ang": N_ANG, "dirs": DIRS}, f)

    (OUT / f"{pre}_aniso_bayer_metrics{tag}.json").write_text(json.dumps(results, indent=2))

    pick = [0, 4, 8, 12]
    labels = [("GROUND TRUTH", te_gt), (f"ORIGINAL ISOTROPIC + BAYER ({results['orig_iso_1532']['n']} splats, {results['orig_iso_1532']['psnr']:.2f} dB)", orig_imgs)]
    for n in [int(x) for x in args.counts.split(",")]:
        r = results[f"aniso_bayer_{n}"]
        labels.append((f"ANISOTROPIC + BAYER ({r['n']} splats, {r['psnr']:.2f} dB)", rows[n]))
    S = 2
    sheet = Image.new("RGB", (WIDTH * 4 * S, (HEIGHT * S + 16) * len(labels)), (10, 12, 20))
    dr = ImageDraw.Draw(sheet)
    for ri, (lbl, imgs) in enumerate(labels):
        y0 = ri * (HEIGHT * S + 16)
        dr.text((6, y0 + 2), lbl, fill=(235, 240, 255))
        strip = np.concatenate([imgs[i] for i in pick], axis=1)
        sheet.paste(Image.fromarray(strip).resize((WIDTH * 4 * S, HEIGHT * S), Image.NEAREST), (0, y0 + 16))
    sheet.save(OUT / f"{pre}_iso_vs_aniso_bayer{tag}.png")
    print(f"Saved {OUT / f'{pre}_iso_vs_aniso_bayer{tag}.png'}")


if __name__ == "__main__":
    main()
