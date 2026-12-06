"""Evaluate trained `PFDF` v1 SNES Diffusion binary, render SNES Mode 3 trajectory & diversity grids,
and export `out/golden_manifest.json` + `out/metrics.json`.

Always run via `uv run --with torch --with numpy --with pillow ...`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil

import numpy as np
from PIL import Image, ImageDraw
import torch

from model import SNESDiffusionUNet
from ref_diff import (
    COAT_NAMES,
    generate_trajectory,
    init_noise_xstate,
    load_pfdf,
    unpatchify_hwc,
    verify_strip_parity,
)


def compute_psnr_ssim(a_u8: np.ndarray, b_u8: np.ndarray) -> tuple[float, float]:
    a = a_u8.astype(np.float64)
    b = b_u8.astype(np.float64)
    mse = float(np.mean((a - b) ** 2))
    psnr = 99.0 if mse < 1e-12 else 10.0 * math.log10((255.0 ** 2) / mse)
    # Global SSIM approximation per channel
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    ssims = []
    for ch in range(3):
        x = a[..., ch]
        y = b[..., ch]
        mx, my = x.mean(), y.mean()
        vx, vy = x.var(), y.var()
        cov = np.mean((x - mx) * (y - my))
        ssims.append(((2 * mx * my + c1) * (2 * cov + c2)) / ((mx**2 + my**2 + c1) * (vx + vy + c2)))
    return psnr, float(np.mean(ssims))


def render_trajectory_grid(
    model,
    seeds_by_coat: list[int],
    n_steps: int,
    out_path: str,
    title: str,
    scale: int = 2,
) -> list[dict]:
    """Render 6 coats x (n_steps + 1) trajectory grid in EXACT SNES Mode 3 256-color output."""
    cell = 64 * scale
    pad = 4
    left_w = 88
    top_h = 34
    n_cols = n_steps + 1
    n_rows = 6
    w_img = left_w + n_cols * (cell + pad) + pad
    h_img = top_h + n_rows * (cell + pad) + pad

    canvas = Image.new("RGB", (w_img, h_img), (16, 20, 30))
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 6), title, fill=(248, 208, 80))

    col_labels = ["STEP 0: NOISE"] + [f"STEP {k}" for k in range(1, n_steps)] + [f"STEP {n_steps}: CAT"]
    for c_idx, lbl in enumerate(col_labels):
        cx = left_w + pad + c_idx * (cell + pad) + 4
        draw.text((cx, 20), lbl, fill=(210, 224, 240))

    trajs = []
    for coat_id in range(6):
        seed = seeds_by_coat[coat_id]
        traj = generate_trajectory(model, seed, coat_id, n_steps=n_steps, strip_tiled=True)
        trajs.append(traj)
        ry = top_h + pad + coat_id * (cell + pad)
        draw.text((8, ry + cell // 2 - 10), f"{coat_id}:{COAT_NAMES[coat_id]}", fill=(240, 244, 248))
        draw.text((8, ry + cell // 2 + 4), f"seed={seed}", fill=(150, 170, 195))
        for s_idx, s_data in enumerate(traj["steps"]):
            im = Image.fromarray(s_data["snes_rgb64"], mode="RGB").resize((cell, cell), Image.NEAREST)
            cx = left_w + pad + s_idx * (cell + pad)
            canvas.paste(im, (cx, ry))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    canvas.save(out_path)
    return trajs


def render_diversity_grid(
    model,
    seeds: list[int],
    n_steps: int,
    out_path: str,
    title: str,
    scale: int = 2,
) -> None:
    """Render 6 coats x len(seeds) final SNES Mode 3 cats to audit coat separation & seed diversity."""
    cell = 64 * scale
    pad = 4
    left_w = 82
    top_h = 30
    w_img = left_w + len(seeds) * (cell + pad) + pad
    h_img = top_h + 6 * (cell + pad) + pad

    canvas = Image.new("RGB", (w_img, h_img), (16, 20, 30))
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 8), title, fill=(248, 208, 80))

    for coat_id in range(6):
        ry = top_h + pad + coat_id * (cell + pad)
        draw.text((8, ry + cell // 2 - 6), f"{coat_id}:{COAT_NAMES[coat_id]}", fill=(240, 244, 248))
        for j, seed in enumerate(seeds):
            traj = generate_trajectory(model, seed, coat_id, n_steps=n_steps, strip_tiled=True)
            im = Image.fromarray(traj["steps"][-1]["snes_rgb64"], mode="RGB").resize((cell, cell), Image.NEAREST)
            cx = left_w + pad + j * (cell + pad)
            canvas.paste(im, (cx, ry))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", default="snes-persian-diffusion/ml/out/persian_diff_snes.bin")
    ap.add_argument("--ckpt", default="snes-persian-diffusion/ml/out/persian_diff_qat.pt")
    ap.add_argument("--out-dir", default="snes-persian-diffusion/ml/out")
    ap.add_argument("--brain-dir", default="")
    args = ap.parse_args()

    model = load_pfdf(args.bin)
    with open(args.bin, "rb") as f:
        bin_bytes = f.read()

    # 1. Verify strip-tiled == full-frame bit-exact parity
    assert verify_strip_parity(model, seed_u16=0, coat_id=0, n_steps=6)
    assert verify_strip_parity(model, seed_u16=2, coat_id=2, n_steps=4)
    print("[Eval] Strip-tiled == Full-frame 100% BIT-EXACT (both 6-step and 4-step)!", flush=True)

    # 2. Measure FP32 vs Pure-Integer INT8 & SNES Mode 3 fidelity
    raw_psnrs, raw_ssims, m3_psnrs, m3_ssims = [], [], [], []
    if os.path.exists(args.ckpt):
        net = SNESDiffusionUNet()
        ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
        net.load_state_dict(ck["ema_net"])
        net.eval()
        with torch.no_grad():
            for coat_id in range(6):
                seed = coat_id + 1
                x0_u8 = init_noise_xstate(seed, model.gauss_lut)
                x0_f = (unpatchify_hwc(x0_u8).astype(np.float32) - 128.0) / 32.0
                z_ten = torch.from_numpy(x0_f).permute(2, 0, 1).unsqueeze(0)
                c_ten = torch.tensor([coat_id], dtype=torch.long)
                fp32_out = net.sample_ode(z_ten, c_ten, steps=6, cfg_scale=1.0)[0]
                fp32_u8 = ((fp32_out.clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(1, 2, 0).numpy()

                traj = generate_trajectory(model, seed, coat_id, n_steps=6, strip_tiled=True)
                p1, s1 = compute_psnr_ssim(fp32_u8, traj["steps"][-1]["rgb64"])
                p2, s2 = compute_psnr_ssim(fp32_u8, traj["steps"][-1]["snes_rgb64"])
                raw_psnrs.append(p1); raw_ssims.append(s1)
                m3_psnrs.append(p2); m3_ssims.append(s2)

    # 3. Render 6-step trajectory grid (ALL 6 coats, Step 0..6) & 4-step trajectory grid & diversity grid
    seeds_traj = [0, 1, 2, 3, 4, 5]
    traj6_path = os.path.join(args.out_dir, "diff_trajectory_grid.png")
    render_trajectory_grid(
        model, seeds_traj, n_steps=6, out_path=traj6_path,
        title="SNES SuperFX GSU-2 Mode 3 Pixel Diffusion (6-Step HQ, Pure INT8/Q2.5 + 252-Color Bayer)",
    )
    traj4_path = os.path.join(args.out_dir, "diff_trajectory_4step.png")
    render_trajectory_grid(
        model, seeds_traj, n_steps=4, out_path=traj4_path,
        title="SNES SuperFX GSU-2 Mode 3 Pixel Diffusion (4-Step FAST, Pure INT8/Q2.5 + 252-Color Bayer)",
    )
    div_path = os.path.join(args.out_dir, "diff_coats_diversity_grid.png")
    render_diversity_grid(
        model, [0, 7, 19, 42, 77, 1337], n_steps=6, out_path=div_path,
        title="SNES SuperFX Pixel Diffusion 6-Step Final Cats (Seeds 0, 7, 19, 42, 77, 1337 across All 6 Coats)",
    )

    if args.brain_dir:
        os.makedirs(args.brain_dir, exist_ok=True)
        for p in (traj6_path, traj4_path, div_path):
            shutil.copy2(p, os.path.join(args.brain_dir, os.path.basename(p)))

    # 4. Export golden_manifest.json (8 golden cats covering all 6 coats in 6-step HQ + 2 in 4-step FAST!)
    golden_cases = [
        (0, 0, 6),  # Boot default: seed=0, ANY, 6-step HQ
        (1, 1, 6),  # WHITE, 6-step HQ
        (2, 2, 6),  # GINGER, 6-step HQ
        (3, 3, 6),  # SILVER, 6-step HQ
        (4, 4, 6),  # BLACK, 6-step HQ
        (5, 5, 6),  # CALICO, 6-step HQ
        (0, 0, 4),  # ANY, 4-step FAST
        (2, 2, 4),  # GINGER, 4-step FAST
    ]
    entries = []
    for seed_u16, coat_id, n_steps in golden_cases:
        traj = generate_trajectory(model, seed_u16, coat_id, n_steps=n_steps, strip_tiled=True)
        entries.append(
            {
                "seed": seed_u16,
                "coat_id": coat_id,
                "coat_name": traj["coat_name"],
                "n_steps": n_steps,
                "steps": [
                    {
                        "step": s["step"],
                        "t_slot": s["t_slot"],
                        "alpha_q15": s["alpha_q15"],
                        "fb_sha256": s["fb_sha256"],
                        "x_sha256": s["x_sha256"],
                        "first16_idx": [int(v) for v in s["idx64"].reshape(-1)[:16]],
                    }
                    for s in traj["steps"]
                ],
            }
        )

    manifest = {
        "format": "PFDF v1",
        "bin_file": os.path.basename(args.bin),
        "bin_bytes": len(bin_bytes),
        "bin_sha256": hashlib.sha256(bin_bytes).hexdigest(),
        "strip_tiled_bit_exact": True,
        "cases": entries,
    }
    manifest_path = os.path.join(args.out_dir, "golden_manifest.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    metrics = {
        "format": "PFDF v1",
        "architecture": "Patchified DS-AdaRes U-Net (64x64 <-> 32x32x12, ch=16-32-48-96, 10 blks)",
        "pfdf_bytes": len(bin_bytes),
        "pfdf_kb": round(len(bin_bytes) / 1024.0, 2),
        "pfdf_sha256": manifest["bin_sha256"],
        "strip_tiled_bit_exact": True,
        "fp32_vs_int8_raw_psnr_db": round(float(np.mean(raw_psnrs)), 2) if raw_psnrs else None,
        "fp32_vs_int8_raw_ssim": round(float(np.mean(raw_ssims)), 4) if raw_ssims else None,
        "fp32_vs_snes_mode3_psnr_db": round(float(np.mean(m3_psnrs)), 2) if m3_psnrs else None,
        "fp32_vs_snes_mode3_ssim": round(float(np.mean(m3_ssims)), 4) if m3_ssims else None,
    }
    with open(os.path.join(args.out_dir, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)

    print(f"[Eval] Metrics: {json.dumps(metrics, indent=2)}", flush=True)
    print(f"[Eval] Wrote {manifest_path}, {traj6_path}, {traj4_path}, {div_path}", flush=True)


if __name__ == "__main__":
    main()
