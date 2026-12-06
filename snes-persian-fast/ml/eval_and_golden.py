"""Evaluate Turbo Fast `PCFT` v1 Persian Cat GAN:
  - Builds `out/fast_gan_grid.png` showing `[0.7s 16x16 Preview | 4-5s Final 64x64 Mode 3]`
    side-by-side across all 6 coats (`ANY, WHITE, GINGER, SILVER, BLACK, CALICO`)!
  - Builds `out/fp32_vs_snes_comparison.png` comparing PyTorch QAT vs INT8 Raw vs SNES Mode 3.
  - Verifies 100% bit-exact parity between `infer_full` and `infer_striped` (both 16x16 preview
    and 64x64 16-strip output) and emits `out/golden_manifest.json` + `out/metrics.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageDraw
import torch

from model import SNESFastCatGenerator
from ref_fast import fb_sha256, infer_full, infer_striped, load_pcft, prng_z

COAT_NAMES = ["ANY", "WHITE", "GINGER", "SILVER", "BLACK", "CALICO"]


def compute_psnr(img_a: np.ndarray, img_b: np.ndarray) -> float:
    mse = float(np.mean((img_a.astype(np.float64) - img_b.astype(np.float64)) ** 2))
    if mse < 1e-12:
        return 99.0
    return 10.0 * math.log10((255.0 ** 2) / mse)


def compute_ssim_simple(img_a: np.ndarray, img_b: np.ndarray) -> float:
    a = img_a.astype(np.float64)
    b = img_b.astype(np.float64)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    scores = []
    h, w, _ = a.shape
    step = 8 if h >= 64 else 4
    for y in range(0, h, step):
        for x in range(0, w, step):
            pa = a[y : y + step, x : x + step]
            pb = b[y : y + step, x : x + step]
            ma, mb = pa.mean(), pb.mean()
            va, vb = pa.var(), pb.var()
            cov = ((pa - ma) * (pb - mb)).mean()
            s = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
            scores.append(float(s))
    return float(np.mean(scores))


@torch.no_grad()
def infer_fp32_from_pcft_seed(
    gen: SNESFastCatGenerator,
    model_pcft,
    seed_u16: int,
    coat_id: int,
    trunc_psi: float,
) -> Tuple[np.ndarray, np.ndarray]:
    z_u8 = prng_z(seed_u16, model_pcft.gauss_lut, model_pcft.z_dim)
    z_f = torch.from_numpy((z_u8.astype(np.float32) - 128.0) / 32.0).unsqueeze(0)
    y_t = torch.tensor([coat_id], dtype=torch.long)
    img64, img16 = gen(z_f, y_t, trunc_psi=trunc_psi, update_w_avg=False, return_preview=True)
    u64 = ((img64[0].clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(1, 2, 0).numpy()
    u16 = ((img16[0].clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(1, 2, 0).numpy()
    return u16, u64


def make_preview_final_grid(
    rows_pairs: List[List[Tuple[np.ndarray, np.ndarray]]],
    row_labels: List[str],
    title: str,
    cell: int = 128,
    pad: int = 6,
    inner_gap: int = 3,
    label_w: int = 86,
    header_h: int = 34,
) -> Image.Image:
    n_rows = len(rows_pairs)
    n_cols = len(rows_pairs[0])
    pair_w = cell * 2 + inner_gap
    w = label_w + n_cols * (pair_w + pad) + pad
    h = header_h + n_rows * (cell + pad) + pad
    canvas = Image.new("RGB", (w, h), (12, 14, 22))
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 6), title, fill=(248, 200, 72))

    for c in range(n_cols):
        x0 = label_w + pad + c * (pair_w + pad)
        draw.text((x0 + 14, 20), "0.7s 16x16", fill=(140, 210, 255))
        draw.text((x0 + cell + inner_gap + 14, 20), "4-5s 64x64", fill=(120, 245, 160))

    for r in range(n_rows):
        y0 = header_h + pad + r * (cell + pad)
        draw.text((8, y0 + cell // 2 - 6), row_labels[r], fill=(235, 238, 248))
        for c in range(n_cols):
            x0 = label_w + pad + c * (pair_w + pad)
            prev_u8, fin_u8 = rows_pairs[r][c]
            im_p = Image.fromarray(prev_u8, mode="RGB").resize((cell, cell), Image.NEAREST)
            im_f = Image.fromarray(fin_u8, mode="RGB").resize((cell, cell), Image.NEAREST)
            canvas.paste(im_p, (x0, y0))
            canvas.paste(im_f, (x0 + cell + inner_gap, y0))
    return canvas


def make_labeled_grid(
    rows_imgs: List[List[np.ndarray]],
    row_labels: List[str],
    title: str,
    scale: int = 2,
    pad: int = 4,
    label_w: int = 92,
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
    ap.add_argument("--ckpt", default="snes-persian-fast/ml/out/persian_fast_qat.pt")
    ap.add_argument("--bin", default="snes-persian-fast/ml/out/persian_fast_snes.bin")
    ap.add_argument("--out-dir", default="snes-persian-fast/ml/out")
    ap.add_argument("--artifact-grid", default="")
    ap.add_argument("--trunc-psi", type=float, default=0.88)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(args.bin, "rb") as f:
        bin_bytes = f.read()
    bin_sha = hashlib.sha256(bin_bytes).hexdigest()
    model_pcft = load_pcft(args.bin)

    ckpt = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    gen = SNESFastCatGenerator()
    gen.load_state_dict(ckpt["ema_gen"])
    gen.eval()
    gen.set_qat(True)

    # 1. Build 6-coat [0.7s 16x16 Preview | 4-5s Final 64x64 Mode 3] gallery (4 seeds per coat)
    gallery_seeds = [64, 88, 314, 2026]
    rows_pairs: List[List[Tuple[np.ndarray, np.ndarray]]] = []
    fp32_vs_raw_psnrs, fp32_vs_snes_psnrs = [], []
    fp32_vs_raw_ssims, fp32_vs_snes_ssims = [], []
    prev_psnrs = []

    for coat_id in range(6):
        row = []
        for seed in gallery_seeds:
            fp16, fp64 = infer_fp32_from_pcft_seed(gen, model_pcft, seed, coat_id, args.trunc_psi)
            p_idx, p_snes, p_raw, fb_s, snes_rgb, raw_rgb = infer_striped(model_pcft, seed, coat_id)
            row.append((p_snes, snes_rgb))
            prev_psnrs.append(compute_psnr(fp16, p_raw))
            fp32_vs_raw_psnrs.append(compute_psnr(fp64, raw_rgb))
            fp32_vs_snes_psnrs.append(compute_psnr(fp64, snes_rgb))
            fp32_vs_raw_ssims.append(compute_ssim_simple(fp64, raw_rgb))
            fp32_vs_snes_ssims.append(compute_ssim_simple(fp64, snes_rgb))
        rows_pairs.append(row)

    grid_im = make_preview_final_grid(
        rows_pairs,
        [f"{i}:{COAT_NAMES[i]}" for i in range(6)],
        "SNES SuperFX GSU-2 TURBO GAN (PCFT v1): [~0.7s 16x16 Preview | ~4-5s 64x64 Mode 3] (Seeds 64, 88, 314, 2026)",
        cell=128,
    )
    grid_path = os.path.join(args.out_dir, "fast_gan_grid.png")
    grid_im.save(grid_path)

    # 2. Build PyTorch-QAT vs INT8-Raw vs SNES-Mode3 comparison strip (6 distinct coat/seed pairs)
    cmp_pairs = [(88, 0), (2026, 1), (314, 2), (7, 3), (256, 4), (64, 5)]
    cmp_rows = [[], [], [], []]
    for seed, coat_id in cmp_pairs:
        _, fp64 = infer_fp32_from_pcft_seed(gen, model_pcft, seed, coat_id, args.trunc_psi)
        _, p_snes, _, _, snes_rgb, raw_rgb = infer_striped(model_pcft, seed, coat_id)
        p_up = np.array(Image.fromarray(p_snes, mode="RGB").resize((64, 64), Image.NEAREST))
        cmp_rows[0].append(p_up)
        cmp_rows[1].append(fp64)
        cmp_rows[2].append(raw_rgb)
        cmp_rows[3].append(snes_rgb)
    cmp_im = make_labeled_grid(
        cmp_rows,
        ["0.7s 16x16", "PyTorch QAT", "INT8 Raw", "SNES Mode 3"],
        f"Turbo GAN (PCFT v1): Preview vs QAT vs INT8 Raw ({np.mean(fp32_vs_raw_psnrs):.1f} dB) vs SNES Mode 3 ({np.mean(fp32_vs_snes_psnrs):.1f} dB)",
        scale=2,
    )
    cmp_path = os.path.join(args.out_dir, "fp32_vs_snes_comparison.png")
    cmp_im.save(cmp_path)

    if args.artifact_grid:
        os.makedirs(os.path.dirname(args.artifact_grid) or ".", exist_ok=True)
        grid_im.save(args.artifact_grid)

    # 3. Export 10 golden seeds (full == 16-strip bit-exact assertion on BOTH preview & 64x64!)
    golden_specs = [
        (88, 0),
        (2026, 1),
        (314, 2),
        (7, 3),
        (256, 4),
        (64, 5),
        (777, 0),
        (99, 2),
        (1, 0),
        (64, 1),
    ]
    golden_entries = []
    for seed, coat_id in golden_specs:
        p_idx_f, p_snes_f, p_raw_f, fb_f, snes_f, raw_f = infer_full(model_pcft, seed, coat_id)
        p_idx_s, p_snes_s, p_raw_s, fb_s, snes_s, raw_s = infer_striped(model_pcft, seed, coat_id)
        assert np.array_equal(p_idx_f, p_idx_s), f"PREVIEW MISMATCH seed={seed} coat={coat_id}"
        assert np.array_equal(fb_f, fb_s), f"STRIP MISMATCH seed={seed} coat={coat_id}"
        assert np.array_equal(raw_f, raw_s), f"RAW MISMATCH seed={seed} coat={coat_id}"
        assert int(p_idx_s.min()) >= 4 and int(fb_s.min()) >= 4

        png_name = f"golden_s{seed}_c{coat_id}.png"
        Image.fromarray(snes_s, mode="RGB").save(os.path.join(args.out_dir, png_name))
        golden_entries.append(
            {
                "seed": seed,
                "coat_id": coat_id,
                "coat_name": COAT_NAMES[coat_id],
                "prev16_fb_sha256": fb_sha256(p_idx_s),
                "prev16_raw_sha256": fb_sha256(p_raw_s),
                "fb_sha256": fb_sha256(fb_s),
                "raw_rgb_sha256": fb_sha256(raw_s),
                "prev16_unique_colors": int(len(np.unique(p_idx_s))),
                "unique_palette_indices": int(len(np.unique(fb_s))),
                "png": png_name,
            }
        )

    manifest = {
        "spec": "PCFT v1",
        "bin_file": os.path.basename(args.bin),
        "bin_bytes": len(bin_bytes),
        "bin_sha256": bin_sha,
        "preview_width": 16,
        "preview_height": 16,
        "width": 64,
        "height": 64,
        "n_strips": 16,
        "trunc_psi": args.trunc_psi,
        "trunc_psi_q15": int(model_pcft.trunc_psi_q15),
        "golden": golden_entries,
    }
    with open(os.path.join(args.out_dir, "golden_manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    metrics = {
        "architecture": "TurboFast-PersianGAN (PCFT v1: DS-AdaRes + ConvNeXt + 2x2 PixelShuffle)",
        "z_dim": model_pcft.z_dim,
        "w_dim": model_pcft.w_dim,
        "map_layers": model_pcft.map_layers,
        "num_classes": model_pcft.num_classes,
        "channels": list(model_pcft.ch),
        "mids": list(model_pcft.mid),
        "blk_counts": list(model_pcft.blk),
        "n_strips": model_pcft.n_strips,
        "params": int(sum(p.numel() for p in gen.parameters())),
        "pcft_bytes": len(bin_bytes),
        "pcft_kb": round(len(bin_bytes) / 1024.0, 2),
        "pcft_sha256": bin_sha,
        "prev16_fp32_vs_int8_psnr_db": round(float(np.mean(prev_psnrs)), 2),
        "fp32_vs_int8_raw_psnr_db": round(float(np.mean(fp32_vs_raw_psnrs)), 2),
        "fp32_vs_int8_raw_ssim": round(float(np.mean(fp32_vs_raw_ssims)), 4),
        "fp32_vs_snes_mode3_psnr_db": round(float(np.mean(fp32_vs_snes_psnrs)), 2),
        "fp32_vs_snes_mode3_ssim": round(float(np.mean(fp32_vs_snes_ssims)), 4),
        "strip_tiled_bit_exact": True,
        "train_history": ckpt.get("history", []),
    }
    with open(os.path.join(args.out_dir, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)

    print("=== TURBO GAN EVALUATION & GOLDEN EXPORT COMPLETE ===", flush=True)
    print(json.dumps(metrics, indent=2), flush=True)
    for g in golden_entries:
        print(
            f"  Golden seed={g['seed']:4d} coat={g['coat_id']}:{g['coat_name']:6s} | "
            f"prev16={g['prev16_fb_sha256'][:12]}... | fb64={g['fb_sha256'][:12]}... | colors={g['unique_palette_indices']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
