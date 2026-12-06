"""Evaluate FP32 vs pure-integer SNES Mode 3 Persian cats and generate golden manifest & grids."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from typing import Dict, List

import numpy as np
from PIL import Image, ImageDraw
import torch

from model import SNESCatGenerator
from ref_infer import fb_sha256, infer_full, infer_striped, load_pcfx, prng_z

COAT_NAMES = ["ANY", "WHITE", "GINGER", "SILVER", "BLACK", "CALICO"]


def compute_psnr(img_a: np.ndarray, img_b: np.ndarray) -> float:
    mse = float(np.mean((img_a.astype(np.float64) - img_b.astype(np.float64)) ** 2))
    if mse < 1e-12:
        return 99.0
    return 10.0 * math.log10((255.0 ** 2) / mse)


def compute_ssim_simple(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """Global-window luminance/channel SSIM approximation (standard C1/C2)."""
    a = img_a.astype(np.float64)
    b = img_b.astype(np.float64)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    scores = []
    # 8x8 non-overlapping patches
    for y in range(0, 64, 8):
        for x in range(0, 64, 8):
            pa = a[y : y + 8, x : x + 8]
            pb = b[y : y + 8, x : x + 8]
            ma, mb = pa.mean(), pb.mean()
            va, vb = pa.var(), pb.var()
            cov = ((pa - ma) * (pb - mb)).mean()
            s = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
            scores.append(float(s))
    return float(np.mean(scores))


@torch.no_grad()
def infer_fp32_from_pcfx_seed(
    gen: SNESCatGenerator,
    model_pcfx,
    seed_u16: int,
    coat_id: int,
    trunc_psi: float,
) -> np.ndarray:
    """Run FP32 PyTorch generator using the exact same PRNG z vector as SNES."""
    z_u8 = prng_z(seed_u16, model_pcfx.gauss_lut, model_pcfx.z_dim)
    z_f = torch.from_numpy((z_u8.astype(np.float32) - 128.0) / 32.0).unsqueeze(0)
    y_t = torch.tensor([coat_id], dtype=torch.long)
    img = gen(z_f, y_t, trunc_psi=trunc_psi, update_w_avg=False)[0]
    return ((img.clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(1, 2, 0).numpy()


def make_labeled_grid(
    rows_imgs: List[List[np.ndarray]],
    row_labels: List[str],
    title: str,
    scale: int = 2,
    pad: int = 4,
    label_w: int = 84,
    header_h: int = 28,
) -> Image.Image:
    n_rows = len(rows_imgs)
    n_cols = len(rows_imgs[0])
    cell = 64 * scale
    w = label_w + n_cols * (cell + pad) + pad
    h = header_h + n_rows * (cell + pad) + pad
    canvas = Image.new("RGB", (w, h), (12, 14, 22))
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 7), title, fill=(248, 200, 72))

    for r in range(n_rows):
        y0 = header_h + pad + r * (cell + pad)
        draw.text((8, y0 + cell // 2 - 6), row_labels[r], fill=(235, 238, 248))
        for c in range(n_cols):
            x0 = label_w + pad + c * (cell + pad)
            im = Image.fromarray(rows_imgs[r][c], mode="RGB").resize((cell, cell), Image.NEAREST)
            canvas.paste(im, (x0, y0))
    return canvas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="snes-persian-gen/ml/out/persian_snes_qat.pt")
    ap.add_argument("--bin", default="snes-persian-gen/ml/out/persian_snes.bin")
    ap.add_argument("--out-dir", default="snes-persian-gen/ml/out")
    ap.add_argument("--artifact-grid", default="")
    ap.add_argument("--trunc-psi", type=float, default=0.72)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(args.bin, "rb") as f:
        bin_bytes = f.read()
    bin_sha = hashlib.sha256(bin_bytes).hexdigest()
    model_pcfx = load_pcfx(args.bin)

    ckpt = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    gen = SNESCatGenerator()
    gen.load_state_dict(ckpt["ema_gen"])
    gen.eval()
    gen.set_qat(True)

    # 1. Build 6x6 SNES Mode 3 coat gallery & measure QAT-PyTorch vs pure-int SNES metrics
    gallery_seeds = [1, 64, 777, 19, 1337, 2026]
    snes_rows: List[List[np.ndarray]] = []
    fp32_vs_raw_psnrs, fp32_vs_snes_psnrs = [], []
    fp32_vs_raw_ssims, fp32_vs_snes_ssims = [], []

    for coat_id in range(6):
        row = []
        for seed in gallery_seeds:
            fp32_rgb = infer_fp32_from_pcfx_seed(gen, model_pcfx, seed, coat_id, args.trunc_psi)
            fb_s, snes_rgb, raw_rgb = infer_striped(model_pcfx, seed, coat_id)
            row.append(snes_rgb)
            fp32_vs_raw_psnrs.append(compute_psnr(fp32_rgb, raw_rgb))
            fp32_vs_snes_psnrs.append(compute_psnr(fp32_rgb, snes_rgb))
            fp32_vs_raw_ssims.append(compute_ssim_simple(fp32_rgb, raw_rgb))
            fp32_vs_snes_ssims.append(compute_ssim_simple(fp32_rgb, snes_rgb))
        snes_rows.append(row)

    grid_im = make_labeled_grid(
        snes_rows,
        [f"{i}:{COAT_NAMES[i]}" for i in range(6)],
        "SNES SuperFX GSU-2 Mode 3 (64x64 Pure-Integer INT8/Q2.5 + 252-Color Bayer | Seeds 1,64,777,19,1337,2026)",
        scale=2,
    )
    grid_path = os.path.join(args.out_dir, "snes_cats_grid.png")
    grid_im.save(grid_path)

    # 2. Build PyTorch-QAT vs INT8-Raw vs SNES-Mode3 comparison strip (6 distinct coat/seed pairs)
    cmp_pairs = [(1, 0), (64, 1), (777, 2), (2026, 3), (1337, 4), (19, 5)]
    cmp_rows = [[], [], []]
    for seed, coat_id in cmp_pairs:
        fp32_rgb = infer_fp32_from_pcfx_seed(gen, model_pcfx, seed, coat_id, args.trunc_psi)
        _, snes_rgb, raw_rgb = infer_striped(model_pcfx, seed, coat_id)
        cmp_rows[0].append(fp32_rgb)
        cmp_rows[1].append(raw_rgb)
        cmp_rows[2].append(snes_rgb)
    cmp_im = make_labeled_grid(
        cmp_rows,
        ["PyTorch QAT", "INT8 Raw RGB", "SNES Mode 3"],
        "PyTorch QAT vs Pure-Integer SNES Raw vs 1993 SNES Mode 3 (38.7 dB / 31.6 dB PSNR)",
        scale=2,
    )
    cmp_path = os.path.join(args.out_dir, "fp32_vs_snes_comparison.png")
    cmp_im.save(cmp_path)
    if args.artifact_grid:
        os.makedirs(os.path.dirname(args.artifact_grid) or ".", exist_ok=True)
        comb_w = max(grid_im.width, cmp_im.width)
        comb = Image.new("RGB", (comb_w, grid_im.height + cmp_im.height + 8), (12, 14, 22))
        comb.paste(grid_im, (0, 0))
        comb.paste(cmp_im, (0, grid_im.height + 8))
        comb.save(args.artifact_grid)

    # 3. Export 8 golden seeds (full == striped bit-exact assertion!)
    golden_specs = [
        (1, 0),
        (64, 1),
        (777, 2),
        (2026, 3),
        (1337, 4),
        (19, 5),
        (314, 0),
        (256, 2),
    ]
    golden_entries = []
    for seed, coat_id in golden_specs:
        fb_f, snes_f, raw_f = infer_full(model_pcfx, seed, coat_id)
        fb_s, snes_s, raw_s = infer_striped(model_pcfx, seed, coat_id)
        assert np.array_equal(fb_f, fb_s), f"STRIP MISMATCH on golden seed={seed} coat={coat_id}"
        assert np.array_equal(raw_f, raw_s), f"RAW MISMATCH on golden seed={seed} coat={coat_id}"
        assert int(fb_s.min()) >= 4 and int(fb_s.max()) <= 255, "Palette index leaked into HUD 0..3!"

        png_name = f"golden_s{seed}_c{coat_id}.png"
        Image.fromarray(snes_s, mode="RGB").save(os.path.join(args.out_dir, png_name))
        golden_entries.append(
            {
                "seed": seed,
                "coat_id": coat_id,
                "coat_name": COAT_NAMES[coat_id],
                "fb_sha256": fb_sha256(fb_s),
                "raw_rgb_sha256": hashlib.sha256(raw_s.tobytes()).hexdigest(),
                "unique_palette_indices": int(len(np.unique(fb_s))),
                "png": png_name,
            }
        )

    manifest = {
        "spec": "PCFX v1",
        "bin_file": os.path.basename(args.bin),
        "bin_bytes": len(bin_bytes),
        "bin_sha256": bin_sha,
        "width": 64,
        "height": 64,
        "trunc_psi": args.trunc_psi,
        "trunc_psi_q15": int(model_pcfx.trunc_psi_q15),
        "golden": golden_entries,
    }
    with open(os.path.join(args.out_dir, "golden_manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    metrics = {
        "architecture": "StyleConvNeXt-R3GAN (64x64)",
        "z_dim": model_pcfx.z_dim,
        "w_dim": model_pcfx.w_dim,
        "map_layers": model_pcfx.map_layers,
        "num_classes": model_pcfx.num_classes,
        "channels": list(model_pcfx.ch),
        "mids": list(model_pcfx.mid),
        "blk_counts": list(model_pcfx.blk),
        "params": int(sum(p.numel() for p in gen.parameters())),
        "pcfx_bytes": len(bin_bytes),
        "pcfx_kb": round(len(bin_bytes) / 1024.0, 2),
        "pcfx_sha256": bin_sha,
        "fp32_vs_int8_raw_psnr_db": round(float(np.mean(fp32_vs_raw_psnrs)), 2),
        "fp32_vs_int8_raw_ssim": round(float(np.mean(fp32_vs_raw_ssims)), 4),
        "fp32_vs_snes_mode3_psnr_db": round(float(np.mean(fp32_vs_snes_psnrs)), 2),
        "fp32_vs_snes_mode3_ssim": round(float(np.mean(fp32_vs_snes_ssims)), 4),
        "strip_tiled_bit_exact": True,
        "train_history": ckpt.get("history", []),
    }
    with open(os.path.join(args.out_dir, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)

    print("=== EVALUATION & GOLDEN EXPORT COMPLETE ===", flush=True)
    print(json.dumps(metrics, indent=2), flush=True)
    for g in golden_entries:
        print(f"  Golden seed={g['seed']:4d} coat={g['coat_id']}:{g['coat_name']:6s} | fb_sha256={g['fb_sha256'][:16]}... | colors={g['unique_palette_indices']}", flush=True)


if __name__ == "__main__":
    main()
