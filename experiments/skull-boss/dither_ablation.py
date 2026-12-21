#!/usr/bin/env python3
"""
Dither ablation for SNES SuperFX 3DGS (Mario, 16 held-out views).

All variants keep the GSU-friendly PLOT rule: per pixel, hit = (op*g*L >> 12) > M[(y+oy)%k][(x+ox)%k],
i.e. one table lookup + compare (no read-modify-write). Only the threshold matrix M (k x k, L = k*k levels)
changes. Bayer 4x4 with L=16 reproduces the original renderer bit-exactly.

Per variant we re-calibrate a single opacity gamma on 8 TRAIN views (no test leakage).
Metrics: PSNR (pixel-exact) and PSNR after a sigma=1 px blur (approximates CRT / viewing distance,
where dither grain averages out).
"""
from __future__ import annotations

import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
sys.path.insert(0, str(ROOT))
import aniso_bayer_mario as ab  # noqa: E402
from ref_render import CAM_DIST, FOCAL_PX, HEIGHT, INV_Z_LUT, MAX_R, WIDTH, Z_NEAR, bgr555_to_rgb888, fmult, read_splats_bin, rotation_matrix_q15  # noqa: E402


def bayer(n: int) -> np.ndarray:
    m = np.array([[0]])
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return m


def blue_noise(n: int = 16, sigma: float = 1.5, seed: int = 7) -> np.ndarray:
    """Void-and-cluster (Ulichney) blue-noise threshold matrix, values 0..n*n-1."""
    rng = np.random.default_rng(seed)
    N = n * n
    yy, xx = np.mgrid[0:n, 0:n]
    dy = np.minimum(yy, n - yy); dx = np.minimum(xx, n - xx)
    ker = np.exp(-(dx * dx + dy * dy) / (2 * sigma * sigma))
    K = np.fft.fft2(ker)

    def energy(b):
        return np.real(np.fft.ifft2(np.fft.fft2(b.astype(float)) * K))

    pat = np.zeros((n, n), bool)
    pat.flat[rng.choice(N, N // 10, replace=False)] = True
    while True:  # relax initial pattern
        e = energy(pat)
        c = np.argmax(np.where(pat, e, -1e9)); pat.flat[c] = False
        e = energy(pat)
        v = np.argmin(np.where(~pat, e, 1e9))
        if v == c:
            pat.flat[c] = True; break
        pat.flat[v] = True
    rank = np.zeros(N, int)
    p = pat.copy(); ones = int(p.sum())
    for r in range(ones - 1, -1, -1):
        e = energy(p); c = np.argmax(np.where(p, e, -1e9)); p.flat[c] = False; rank[c] = r
    p = pat.copy()
    for r in range(ones, N):
        e = energy(p); v = np.argmin(np.where(~p, e, 1e9)); p.flat[v] = True; rank[v] = r
    return rank.reshape(n, n)


def render(splats, palette, yaw, pitch, M, L, offset_mode="idx"):
    k = M.shape[0]
    sh = max(1, int(math.log2(k))) if k > 1 else 0
    r00, r01, r02, r10, r11, r12, r20, r21, r22 = rotation_matrix_q15(yaw, pitch)
    Rf = np.array([[r00, r01, r02], [r10, r11, r12], [r20, r21, r22]], dtype=np.float64) / 32768.0
    dscr = ab.DIRS.astype(np.float64) @ Rf.T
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
        r_px = min(MAX_R, max(1, fmult(rad, iz)))
        d = dscr[flags & 255]
        key = ab.shape_key(r_px, (flags >> 8) & 3, (float(d[0]), float(-d[1])))
        head[zi].append((idx, cx + fmult(vx, iz), cy - fmult(vy, iz), r_px, cidx, op, key))
    fb = np.zeros((HEIGHT, WIDTH), np.uint8)
    for zi in range(255, -1, -1):
        for idx, sx, sy, r, cidx, op, key in reversed(head[zi]):
            g = ab.AG_LUTS[key]
            x0, x1 = max(0, sx - r), min(WIDTH, sx + r + 1)
            y0, y1 = max(0, sy - r), min(HEIGHT, sy + r + 1)
            if x0 >= x1 or y0 >= y1:
                continue
            gw = g[y0 - (sy - r): y1 - (sy - r), x0 - (sx - r): x1 - (sx - r)]
            if offset_mode == "idx":
                ox, oy = idx & (k - 1), (idx >> sh) & (k - 1)
            else:  # hashed offsets decorrelate neighbouring splats better for large k
                hh = (idx * 2654435761) & 0xFFFFFFFF
                ox, oy = hh & (k - 1), (hh >> 8) & (k - 1)
            th = M[((np.arange(y0, y1) + oy) % k)[:, None], ((np.arange(x0, x1) + ox) % k)[None, :]]
            w = (op * gw * L) >> 12
            hit = (gw > 0) & (w > th)
            fb[y0:y1, x0:x1][hit] = cidx
    pal = np.array([bgr555_to_rgb888(c) for c in palette], np.uint8)
    return pal[fb]


def regamma(splats, g):
    return [(x, y, z, r, c, min(64, max(4, int(round(64 * (o / 64) ** g)))), f) for x, y, z, r, c, o, f in splats]


def blur(img, s=1.0):
    t = torch.from_numpy(img.astype(np.float32)).permute(2, 0, 1)[None]
    k = torch.arange(-3, 4, dtype=torch.float32)
    k = torch.exp(-k * k / (2 * s * s)); k /= k.sum()
    t = torch.nn.functional.conv2d(torch.nn.functional.pad(t, (3, 3, 0, 0), mode="replicate"), k.view(1, 1, 1, 7).repeat(3, 1, 1, 1), groups=3)
    t = torch.nn.functional.conv2d(torch.nn.functional.pad(t, (0, 0, 3, 3), mode="replicate"), k.view(1, 1, 7, 1).repeat(3, 1, 1, 1), groups=3)
    return t[0].permute(1, 2, 0).numpy()


def psnr(a, b):
    mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
    return 99.0 if mse < 1e-9 else 10 * math.log10(255 * 255 / mse)


def main():
    scene = sys.argv[1] if len(sys.argv) > 1 else "mario"
    z = np.load(OUT / f"{scene}_ds.npz")
    te_a = [(int(a[0]), int(a[1])) for a in z["test_angles"]]
    tr_a = [(int(a[0]), int(a[1])) for a in z["train_angles"]]
    te_gt = [(im * 255).round().clip(0, 255).astype(np.uint8) for im in z["test_imgs"]]
    tr_gt = [(im * 255).round().clip(0, 255).astype(np.uint8) for im in z["train_imgs"]]
    cal = list(range(0, len(tr_a), len(tr_a) // 8))[:8]

    orig = read_splats_bin(ab.ML_DIR / scene / "out" / f"{scene}_splats.bin").scenes[0]
    models = {
        "iso1532": ([(s.x, s.y, s.z, s.radius_q13, s.color_idx, s.opacity_q6, 0) for s in orig.splats], orig.palette),
    }
    d = pickle.load(open(OUT / f"{scene}_aniso_bayer_1536.pkl", "rb"))
    models["aniso"] = (d["splats"], d["palette"])
    models["iso"] = models.pop("iso1532")

    bn16 = blue_noise(16)
    variants = {
        "bayer4 (original)": (bayer(4), 16, "idx"),
        "bayer8": (bayer(8), 64, "idx"),
        "bluenoise16": (bn16, 256, "hash"),
        "hard (no dither)": (np.zeros((1, 1), int), 2, "idx"),
    }

    res, imgs = {}, {}
    for mname, (sp, pal) in models.items():
        for vname, (M, L, om) in variants.items():
            best_g, best = 1.0, -1
            for g in (0.6, 0.8, 1.0, 1.25, 1.6):
                s2 = regamma(sp, g)
                p = np.mean([psnr(blur(render(s2, pal, *tr_a[i], M, L, om)), blur(tr_gt[i])) for i in cal])
                if p > best:
                    best, best_g = p, g
            s2 = regamma(sp, best_g)
            out = [render(s2, pal, y, p, M, L, om) for y, p in te_a]
            r = {
                "psnr": float(np.mean([psnr(a, b) for a, b in zip(out, te_gt)])),
                "psnr_blur1": float(np.mean([psnr(blur(a), blur(b)) for a, b in zip(out, te_gt)])),
                "gamma": best_g,
            }
            res[f"{mname} | {vname}"] = r
            imgs[(mname, vname)] = out
            print(f"{mname:10s} | {vname:18s} | PSNR {r['psnr']:.2f} dB | blurred PSNR {r['psnr_blur1']:.2f} dB | gamma {best_g}", flush=True)
    (OUT / f"{scene}_dither_ablation.json").write_text(json.dumps(res, indent=2))

    # Sheet: rows = variants (aniso1526 + iso baseline), cols = 2 views at 3x + face crop at 6x
    S = 3
    rows = [("GROUND TRUTH", te_gt)] + [
        (f"{m} | {v}  (PSNR {res[f'{m} | {v}']['psnr']:.2f} / blurred {res[f'{m} | {v}']['psnr_blur1']:.2f})", imgs[(m, v)])
        for m, v in [("iso", "bayer4 (original)"), ("aniso", "bayer4 (original)"), ("iso", "hard (no dither)"), ("aniso", "hard (no dither)")]
    ]
    cw = WIDTH * S * 2 + 64 * 6
    sheet = Image.new("RGB", (cw, (HEIGHT * S + 16) * len(rows)), (10, 12, 20))
    dr = ImageDraw.Draw(sheet)
    for ri, (lbl, ims) in enumerate(rows):
        y0 = ri * (HEIGHT * S + 16)
        dr.text((6, y0 + 2), lbl, fill=(235, 240, 255))
        for ci, vi in enumerate((0, 8)):
            sheet.paste(Image.fromarray(ims[vi]).resize((WIDTH * S, HEIGHT * S), Image.NEAREST), (ci * WIDTH * S, y0 + 16))
        crop = Image.fromarray(ims[0]).crop((48, 6, 112, 70)).resize((64 * 6, 64 * 6), Image.NEAREST)
        sheet.paste(crop.crop((0, 0, 64 * 6, HEIGHT * S)), (WIDTH * S * 2, y0 + 16))
    sheet.save(OUT / f"{scene}_dither_ablation.png")
    print("Saved", OUT / f"{scene}_dither_ablation.png")


if __name__ == "__main__":
    main()
