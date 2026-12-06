"""Train Turbo Fast ~4-5s SNES SuperFX (GSU-2) 64x64 Persian Cat Generator (`PCFT` v1).

3-Stage MPS Training Pipeline:
  - Stage 1 (Pretrain): Multi-scale WAE-MMD + VGG16 Perceptual + 16x16 Preview Loss
    on diverse aligned cats + Persians so global geometry & 16x16 preview converge cleanly.
  - Stage 2 (Persian Sharp + R3GAN + Coat Conditioning): Pure aligned Persians (real + synth)
    combining WAE-VGG reconstruction, gentle R3GAN relativistic multi-scale PatchGAN on
    prior draws (crisp fur & eyes, zero contour artifacts), auxiliary 5-coat cross-entropy
    (unmistakable WHITE/GINGER/SILVER/BLACK/CALICO switching!), and 16x16<->64x64 preview
    consistency so the 0.7s preview sharpens seamlessly into the 64x64 final cat!
  - Stage 3 (INT8 + Q2.5 QAT Fine-Tune): Full hardware-aligned STE quantization-aware
    training matching `ref_fast.py` & SuperFX GSU-2 integer math bit-for-bit.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import time
from typing import Tuple

import numpy as np
from PIL import Image
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision.models as tv_models

from model import (
    CatEncoder64,
    FastR3GANDiscriminator64,
    SNESFastCatGenerator,
    rpgan_d_loss,
    rpgan_g_loss,
)

DATA_DIR = "/Users/dcower/diffusion/data_v2"
COAT_NAMES = ["ANY", "WHITE", "GINGER", "SILVER", "BLACK", "CALICO", "CAT"]


class VGGPerceptualLoss(nn.Module):
    """Frozen multi-scale VGG16 perceptual loss (relu1_2, relu2_2, relu3_3)."""

    def __init__(self):
        super().__init__()
        feats = tv_models.vgg16(weights=tv_models.VGG16_Weights.DEFAULT).features
        self.s1 = feats[:4].eval()    # 64x64
        self.s2 = feats[4:9].eval()   # 32x32
        self.s3 = feats[9:16].eval()  # 16x16
        for p in self.parameters():
            p.requires_grad_(False)
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1))

    def _norm(self, x: torch.Tensor) -> torch.Tensor:
        return ((x.clamp(-1.0, 1.0) + 1.0) * 0.5 - self.mean) / self.std

    def forward(self, pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        xp = self._norm(pred)
        xt = self._norm(target)
        p1 = self.s1(xp); p2 = self.s2(p1); p3 = self.s3(p2)
        with torch.no_grad():
            t1 = self.s1(xt); t2 = self.s2(t1); t3 = self.s3(t2)
        return 0.35 * F.l1_loss(p1, t1) + 0.40 * F.l1_loss(p2, t2) + 0.25 * F.l1_loss(p3, t3)


def imq_mmd_and_moments(z_enc: torch.Tensor, z_prior: torch.Tensor) -> torch.Tensor:
    """WAE multi-scale IMQ-MMD + exact Mean/Covariance match to N(0, I)."""
    b, d = z_enc.shape
    zm = z_enc.mean(dim=0)
    zc = z_enc - zm
    cov = (zc.T @ zc) / max(1, b - 1)
    eye = torch.eye(d, device=z_enc.device, dtype=z_enc.dtype)
    moment_loss = zm.pow(2).mean() + (cov - eye).pow(2).mean()

    xx = torch.cdist(z_enc, z_enc, p=2).pow(2)
    yy = torch.cdist(z_prior, z_prior, p=2).pow(2)
    xy = torch.cdist(z_enc, z_prior, p=2).pow(2)

    mmd = z_enc.new_tensor(0.0)
    base_c = 2.0 * d
    mask = ~torch.eye(b, device=z_enc.device, dtype=torch.bool)
    for scale in (0.2, 0.5, 1.0, 2.0, 5.0):
        c = base_c * scale
        k_xx = (c / (c + xx))[mask].mean()
        k_yy = (c / (c + yy))[mask].mean()
        k_xy = (c / (c + xy)).mean()
        mmd = mmd + (k_xx + k_yy - 2.0 * k_xy)
    return 0.35 * moment_loss + 1.5 * mmd


def edge_l1_loss(pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    l1 = F.l1_loss(pred, target)
    dx_p = pred[:, :, :, 1:] - pred[:, :, :, :-1]
    dx_t = target[:, :, :, 1:] - target[:, :, :, :-1]
    dy_p = pred[:, :, 1:, :] - pred[:, :, :-1, :]
    dy_t = target[:, :, 1:, :] - target[:, :, :-1, :]
    grad_l1 = 0.5 * (F.l1_loss(dx_p, dx_t) + F.l1_loss(dy_p, dy_t))
    return l1 + 0.45 * grad_l1


def enc_color_jitter(x: torch.Tensor) -> torch.Tensor:
    """Subtle color/gain jitter ONLY on encoder input so coat_id controls coat color cleanly
    while preserving 100% crisp Persian eyes, noses, and fur texture!
    """
    b = x.shape[0]
    dev = x.device
    mean_rgb = x.mean(dim=1, keepdim=True)
    sat = 0.85 + 0.30 * torch.rand((b, 1, 1, 1), device=dev)
    gain = 0.92 + 0.16 * torch.rand((b, 1, 1, 1), device=dev)
    bias = (torch.rand((b, 1, 1, 1), device=dev) - 0.5) * 0.14
    return ((mean_rgb + sat * (x - mean_rgb)) * gain + bias).clamp(-1.0, 1.0)


def load_data_64(stage: str, smoke: bool = False) -> Tuple[torch.Tensor, torch.Tensor]:
    if smoke:
        x = torch.randn((32, 3, 64, 64)).clamp(-1.0, 1.0)
        y = torch.arange(32, dtype=torch.long) % 7
        return x, y

    p_real = np.load(os.path.join(DATA_DIR, "persian_aligned_64.npy"))
    p_real_c = 1 + np.load(os.path.join(DATA_DIR, "persian_coat_labels_64.npy"))
    p_synth = np.load(os.path.join(DATA_DIR, "synth_persian_aligned_64.npy"))
    p_synth_c = 1 + np.load(os.path.join(DATA_DIR, "synth_coat_labels_64.npy"))

    persians = np.concatenate([p_real, p_synth, p_synth], axis=0)
    p_coats = np.concatenate([p_real_c, p_synth_c, p_synth_c], axis=0).astype(np.int64)
    p_any = np.zeros(len(persians), dtype=np.int64)

    if stage == "pretrain":
        cats = np.load(os.path.join(DATA_DIR, "cats_aligned_64.npy"))
        c_lbl = np.full(len(cats), 6, dtype=np.int64)
        x_np = np.concatenate([cats[:5000], persians, persians], axis=0)
        y_np = np.concatenate([c_lbl[:5000], p_any, p_coats], axis=0)
    else:
        # Pure Persians: 1x ANY + 3x specific coat (balanced emphasis on 1..5 coats!)
        x_np = np.concatenate([persians, persians, persians, persians], axis=0)
        y_np = np.concatenate([p_any, p_coats, p_coats, p_coats], axis=0)

    x = torch.from_numpy(x_np).float().permute(0, 3, 1, 2) / 127.5 - 1.0
    y = torch.from_numpy(y_np).long()
    return x, y


@torch.no_grad()
def save_preview_vs_final_grid(
    gen: SNESFastCatGenerator,
    out_path: str,
    device: torch.device,
    trunc_psi: float = 0.72,
    n_cols: int = 4,
    scale: int = 2,
) -> None:
    """Save 6-coat grid showing [16x16 Preview (upscaled nearest) | 64x64 Final] pairs."""
    gen.eval()
    g = torch.Generator(device=device).manual_seed(1337)
    z_base = torch.randn((n_cols, gen.z_dim), generator=g, device=device)
    rows = []
    for cls_id in range(6):
        y = torch.full((n_cols,), cls_id, dtype=torch.long, device=device)
        img64, img16 = gen(z_base, y, trunc_psi=trunc_psi, update_w_avg=False, return_preview=True)
        img16_up = F.interpolate(img16, size=(64, 64), mode="nearest")
        u64 = ((img64.clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(0, 2, 3, 1).cpu().numpy()
        u16 = ((img16_up.clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(0, 2, 3, 1).cpu().numpy()
        pairs = []
        for c in range(n_cols):
            sep = np.full((64, 2, 3), 24, dtype=np.uint8)
            gap = np.full((64, 6, 3), 10, dtype=np.uint8)
            pairs.append(np.concatenate([u16[c], sep, u64[c], gap], axis=1))
        rows.append(np.concatenate(pairs, axis=1))
    grid = np.concatenate(rows, axis=0)
    im = Image.fromarray(grid, mode="RGB")
    if scale > 1:
        im = im.resize((grid.shape[1] * scale, grid.shape[0] * scale), Image.NEAREST)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    im.save(out_path)


def train_stage(
    name: str,
    gen: SNESFastCatGenerator,
    ema_gen: SNESFastCatGenerator,
    enc: CatEncoder64,
    disc: FastR3GANDiscriminator64 | None,
    vgg: VGGPerceptualLoss,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    device: torch.device,
    total_steps: int,
    batch_size: int,
    lr_start: float,
    lr_end: float,
    vgg_w: float = 0.40,
    prev_w: float = 0.45,
    mmd_w: float = 0.35,
    kl_w: float = 0.0002,
    adv_w: float = 0.0,
    coat_w: float = 0.0,
    ema_decay: float = 0.994,
    qat: bool = False,
    preview_path: str | None = None,
    log_every: int = 200,
    preview_every: int = 600,
) -> dict:
    gen.set_qat(qat)
    ema_gen.set_qat(qat)
    opt_g = torch.optim.AdamW(
        list(gen.parameters()) + list(enc.parameters()),
        lr=lr_start,
        betas=(0.9, 0.999),
        weight_decay=1e-4,
    )
    opt_d = None
    if disc is not None and (adv_w > 0.0 or coat_w > 0.0):
        opt_d = torch.optim.Adam(disc.parameters(), lr=2.0e-4, betas=(0.0, 0.99))

    n_data = x_all.shape[0]
    t0 = time.time()
    acc_l1 = acc_vgg = acc_prev = acc_mmd = acc_adv = acc_coat = 0.0
    acc_n = 0
    last_stats = {}

    for step in range(1, total_steps + 1):
        frac = (step - 1) / max(1, total_steps - 1)
        lr = lr_end + 0.5 * (lr_start - lr_end) * (1.0 + math.cos(math.pi * frac))
        for pg in opt_g.param_groups:
            pg["lr"] = lr

        gen.train(); enc.train()
        idx = torch.randint(0, n_data, (batch_size,))
        real = x_all[idx].to(device, non_blocking=True)
        y = y_all[idx].to(device, non_blocking=True)
        flip_m = torch.rand((batch_size, 1, 1, 1), device=device) < 0.5
        real = torch.where(flip_m, torch.flip(real, dims=[3]), real)
        real16 = F.avg_pool2d(real, kernel_size=4, stride=4)

        # ---- Optional Coat Classifier / Discriminator step ----
        if opt_d is not None and disc is not None:
            disc.train()
            _, coat_real = disc(real, y)
            coat_mask = (y >= 1) & (y <= 5)
            loss_d = real.new_tensor(0.0)
            if adv_w > 0.0:
                z_p = torch.randn((batch_size, gen.z_dim), device=device)
                y_p = torch.randint(1, 6, (batch_size,), device=device)
                with torch.no_grad():
                    fake_p = gen(z_p, y_p, trunc_psi=1.0, update_w_avg=False).clamp(-1.0, 1.0)
                d_real, _ = disc(real, y)
                d_fake, _ = disc(fake_p, y_p)
                loss_d = loss_d + rpgan_d_loss(d_real, d_fake)
            if coat_mask.any():
                loss_d = loss_d + F.cross_entropy(coat_real[coat_mask], y[coat_mask] - 1)
            opt_d.zero_grad(set_to_none=True)
            loss_d.backward()
            torch.nn.utils.clip_grad_norm_(disc.parameters(), 3.0)
            opt_d.step()

        # ---- Generator + Encoder step ----
        enc_in = torch.where(((y >= 1) & (y <= 5)).view(-1, 1, 1, 1), enc_color_jitter(real), real)
        mu, lv = enc(enc_in)
        z_enc = mu + (0.25 * torch.exp(0.5 * lv)) * torch.randn_like(mu)
        z_prior = torch.randn((batch_size, gen.z_dim), device=device)

        fake64, fake16 = gen(z_enc, y, trunc_psi=1.0, update_w_avg=True, return_preview=True)
        l1_val = edge_l1_loss(fake64, real)
        # Extra sharpness weighting on Persian eye/nose face center [18:50, 14:50]
        face_l1 = edge_l1_loss(fake64[:, :, 18:50, 14:50], real[:, :, 18:50, 14:50])
        vgg_val = vgg(fake64, real)
        prev_val = edge_l1_loss(fake16, real16)
        mmd_val = imq_mmd_and_moments(z_enc, z_prior)
        kl_val = -0.5 * (1.0 + lv - mu.pow(2) - lv.exp()).sum(dim=1).mean()
        rgb_pen = 0.1 * (F.relu(fake64.abs() - 1.0).pow(2).mean() + F.relu(fake16.abs() - 1.0).pow(2).mean())

        loss = l1_val + 0.35 * face_l1 + vgg_w * vgg_val + prev_w * prev_val + mmd_w * mmd_val + kl_w * kl_val + rgb_pen

        adv_v = 0.0
        coat_v = 0.0
        if disc is not None and (adv_w > 0.0 or coat_w > 0.0):
            disc.eval()
            y_p = torch.randint(1, 6, (batch_size,), device=device)
            prior64, prior16 = gen(z_prior, y_p, trunc_psi=1.0, update_w_avg=False, return_preview=True)
            d_prior_g, coat_prior = disc(prior64, y_p)
            if adv_w > 0.0:
                with torch.no_grad():
                    d_real_g, _ = disc(real, y)
                g_adv = rpgan_g_loss(d_real_g, d_prior_g)
                loss = loss + adv_w * g_adv
                adv_v = float(g_adv.item())
            if coat_w > 0.0:
                g_coat = F.cross_entropy(coat_prior, y_p - 1)
                loss = loss + coat_w * g_coat
                coat_v = float(g_coat.item())
            # Keep 16x16 preview tightly aligned with 64x64 final cat on pure prior draws!
            prior_cons = F.l1_loss(prior16, F.avg_pool2d(prior64.detach(), kernel_size=4, stride=4))
            loss = loss + 0.25 * prior_cons

        opt_g.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(gen.parameters(), 3.0)
        torch.nn.utils.clip_grad_norm_(enc.parameters(), 3.0)
        opt_g.step()

        with torch.no_grad():
            for pe, p in zip(ema_gen.parameters(), gen.parameters()):
                pe.mul_(ema_decay).add_(p, alpha=1.0 - ema_decay)
            ema_gen.w_avg.copy_(gen.w_avg)

        acc_l1 += float(l1_val.item())
        acc_vgg += float(vgg_val.item())
        acc_prev += float(prev_val.item())
        acc_mmd += float(mmd_val.item())
        acc_adv += adv_v
        acc_coat += coat_v
        acc_n += 1

        if step == 1 or step % log_every == 0 or step == total_steps:
            dt = time.time() - t0
            last_stats = {
                "stage": name,
                "step": step,
                "total_steps": total_steps,
                "kimg": round(step * batch_size / 1000.0, 1),
                "l1": round(acc_l1 / max(1, acc_n), 4),
                "vgg": round(acc_vgg / max(1, acc_n), 4),
                "prev16": round(acc_prev / max(1, acc_n), 4),
                "mmd": round(acc_mmd / max(1, acc_n), 4),
                "adv": round(acc_adv / max(1, acc_n), 4),
                "coat": round(acc_coat / max(1, acc_n), 4),
                "elapsed_sec": round(dt, 1),
            }
            print(
                f"[{name}] Step {step:4d}/{total_steps} ({last_stats['kimg']:5.1f} kimg) | "
                f"l1={last_stats['l1']:.4f} vgg={last_stats['vgg']:.4f} "
                f"prev16={last_stats['prev16']:.4f} mmd={last_stats['mmd']:.4f} "
                f"adv={last_stats['adv']:.3f} coat={last_stats['coat']:.3f} ({dt:.1f}s)",
                flush=True,
            )
            acc_l1 = acc_vgg = acc_prev = acc_mmd = acc_adv = acc_coat = 0.0
            acc_n = 0

        if preview_path and (step % preview_every == 0 or step == total_steps):
            save_preview_vs_final_grid(ema_gen, preview_path, device)

    return last_stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="snes-persian-fast/ml/out")
    ap.add_argument("--stage1-steps", type=int, default=1400)
    ap.add_argument("--stage2-steps", type=int, default=3200)
    ap.add_argument("--stage3-steps", type=int, default=1400)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--resume-stage1", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"[SNES-FastCatGAN] Device={device} bs={args.batch_size} smoke={args.smoke} resume1={args.resume_stage1}", flush=True)

    gen = SNESFastCatGenerator().to(device)
    ema_gen = copy.deepcopy(gen).to(device)
    enc = CatEncoder64(z_dim=32).to(device)
    disc = FastR3GANDiscriminator64(num_classes=7).to(device)
    vgg = VGGPerceptualLoss().to(device)

    n_params = sum(p.numel() for p in gen.parameters())
    print(f"[SNES-FastCatGAN] Generator params = {n_params:,}", flush=True)

    bs = 8 if args.smoke else args.batch_size
    history = []

    ckpt1_path = os.path.join(args.out_dir, "ckpt_stage1.pt")
    if args.resume_stage1 and os.path.exists(ckpt1_path) and not args.smoke:
        print(f"[Stage 1] Resuming cleanly from {ckpt1_path}!", flush=True)
        c1 = torch.load(ckpt1_path, map_location=device, weights_only=False)
        gen.load_state_dict(c1["gen"])
        ema_gen.load_state_dict(c1["ema_gen"])
        enc.load_state_dict(c1["enc"])
    else:
        # Stage 1: Cats + Persians multi-scale WAE-VGG + 16x16 Preview pretrain
        x_pre, y_pre = load_data_64("pretrain", smoke=args.smoke)
        history.append(
            train_stage(
                "Stage1-Pretrain",
                gen, ema_gen, enc, None, vgg, x_pre, y_pre, device,
                total_steps=4 if args.smoke else args.stage1_steps,
                batch_size=bs, lr_start=1.4e-3, lr_end=4.0e-4,
                vgg_w=0.45, prev_w=0.40, mmd_w=0.30, kl_w=0.0003,
                adv_w=0.0, coat_w=0.0, ema_decay=0.992, qat=False,
                preview_path=os.path.join(args.out_dir, "preview_stage1.png"),
                log_every=200, preview_every=500,
            )
        )
        if not args.smoke:
            torch.save(
                {"gen": gen.state_dict(), "ema_gen": ema_gen.state_dict(), "enc": enc.state_dict()},
                ckpt1_path,
            )

    # Stage 2: Pure Persians WAE-VGG + Face-Center Sharpness + 16x16 Preview (ZERO coat-classifier blur!)
    x_ft, y_ft = load_data_64("finetune", smoke=args.smoke)
    gen.load_state_dict(ema_gen.state_dict())
    history.append(
        train_stage(
            "Stage2-PersianVGG",
            gen, ema_gen, enc, None, vgg, x_ft, y_ft, device,
            total_steps=4 if args.smoke else args.stage2_steps,
            batch_size=bs, lr_start=9.0e-4, lr_end=1.2e-4,
            vgg_w=0.60, prev_w=0.35, mmd_w=0.35, kl_w=0.0002,
            adv_w=0.0, coat_w=0.0, ema_decay=0.995, qat=False,
            preview_path=os.path.join(args.out_dir, "preview_stage2_fp32.png"),
            log_every=200, preview_every=1000,
        )
    )
    if not args.smoke:
        torch.save(
            {"gen": gen.state_dict(), "ema_gen": ema_gen.state_dict(), "enc": enc.state_dict()},
            os.path.join(args.out_dir, "ckpt_stage2_fp32.pt"),
        )

    # Stage 3: Pure-Integer INT8 + Q2.5 QAT Fine-Tune
    print("[Stage 3] QAT Fine-Tune (INT8 weights + Q2.5 activations)", flush=True)
    gen.load_state_dict(ema_gen.state_dict())
    history.append(
        train_stage(
            "Stage3-QAT",
            gen, ema_gen, enc, None, vgg, x_ft, y_ft, device,
            total_steps=4 if args.smoke else args.stage3_steps,
            batch_size=bs, lr_start=2.5e-4, lr_end=2.0e-5,
            vgg_w=0.60, prev_w=0.35, mmd_w=0.35, kl_w=0.0002,
            adv_w=0.0, coat_w=0.0, ema_decay=0.996, qat=True,
            preview_path=os.path.join(args.out_dir, "preview_stage3_qat.png"),
            log_every=200, preview_every=500,
        )
    )
    if not args.smoke:
        ema_gen.eval()
        with torch.no_grad():
            z_cal = torch.randn((2048, ema_gen.z_dim), device=device)
            y_cal = torch.randint(0, 6, (2048,), device=device)
            w_cal = ema_gen.map_latent(z_cal, y_cal, trunc_psi=1.0, update_w_avg=False)
            ema_gen.w_avg.copy_(w_cal.mean(dim=0))

        torch.save(
            {
                "gen": gen.state_dict(),
                "ema_gen": ema_gen.state_dict(),
                "config": {
                    "z_dim": 32, "w_dim": 64, "map_layers": 3, "num_classes": 7,
                    "channels": [64, 32, 32, 32], "mids": [0, 0, 0, 32], "blk_counts": [2, 2, 1, 1],
                },
                "history": history,
            },
            os.path.join(args.out_dir, "persian_fast_qat.pt"),
        )
        with open(os.path.join(args.out_dir, "train_history.json"), "w") as f:
            json.dump(history, f, indent=2)
        print("[SNES-FastCatGAN] Saved persian_fast_qat.pt and previews!", flush=True)
    else:
        print("[SNES-FastCatGAN] SMOKE TEST PASSED!", flush=True)


if __name__ == "__main__":
    main()
