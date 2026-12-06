"""Train SNES SuperFX (GSU-2) 64x64 Multi-Step Pixel Diffusion (`PFDF` v1) via:
  Stage 1: High-capacity FP32 Teacher Rectified Flow (continuous t, CFG dropout, velocity + VGG)
  Stage 2: Reflow Straightening — generate 12,000 CFG-guided (z, x1, coat) pairs via 25-step ODE
  Stage 3A: Distill SNES `PFDF` v1 Student U-Net on straightened Reflow trajectories (FP32)
  Stage 3B: Pure-Integer INT8/Q2.5 QAT + Multi-Step Self-Rollout Fine-Tune (zero exposure bias!)

Always run via `uv run --with torch --with torchvision --with numpy --with pillow ...`.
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
    Q25_MAX,
    Q25_MIN,
    Q25_SCALE,
    SCHEDULE_4_ALPHAS_Q15,
    SCHEDULE_4_SLOTS,
    SCHEDULE_6_ALPHAS_Q15,
    SCHEDULE_6_SLOTS,
    SNESDiffusionUNet,
    T_SLOTS,
    TimeCoatEmbedder,
    patchify_64_to_32,
    unpatchify_32_to_64,
)

DATA_DIR = "/Users/dcower/diffusion/data_v2"
COAT_NAMES = ["ANY", "WHITE", "GINGER", "SILVER", "BLACK", "CALICO"]


# ---- Perceptual + Edge-L1 Losses ----

class VGGPerceptualLoss(nn.Module):
    """Frozen multi-scale VGG16 perceptual loss (relu1_2, relu2_2, relu3_3)."""

    def __init__(self):
        super().__init__()
        feats = tv_models.vgg16(weights=tv_models.VGG16_Weights.DEFAULT).features
        self.s1 = feats[:4].eval()
        self.s2 = feats[4:9].eval()
        self.s3 = feats[9:16].eval()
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


def edge_l1_loss(pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    l1 = F.l1_loss(pred, target)
    dx_p = pred[:, :, :, 1:] - pred[:, :, :, :-1]
    dx_t = target[:, :, :, 1:] - target[:, :, :, :-1]
    dy_p = pred[:, :, 1:, :] - pred[:, :, :-1, :]
    dy_t = target[:, :, 1:, :] - target[:, :, :-1, :]
    return l1 + 0.4 * 0.5 * (F.l1_loss(dx_p, dx_t) + F.l1_loss(dy_p, dy_t))


# ---- High-Capacity FP32 Teacher U-Net (Training-Only, NEVER exported to SNES!) ----

class TeacherResBlock(nn.Module):
    def __init__(self, c_in: int, c_out: int, cond_dim: int = 192):
        super().__init__()
        g1 = 8 if c_in % 8 == 0 else 4
        g2 = 8 if c_out % 8 == 0 else 4
        self.norm1 = nn.GroupNorm(g1, c_in)
        self.conv1 = nn.Conv2d(c_in, c_out, 3, padding=1)
        self.ada = nn.Linear(cond_dim, 2 * c_out)
        self.norm2 = nn.GroupNorm(g2, c_out)
        self.conv2 = nn.Conv2d(c_out, c_out, 3, padding=1)
        self.skip = nn.Conv2d(c_in, c_out, 1) if c_in != c_out else nn.Identity()
        nn.init.zeros_(self.conv2.weight)
        nn.init.zeros_(self.conv2.bias)

    def forward(self, x: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        h = self.conv1(F.silu(self.norm1(x)))
        shift, scale = self.ada(cond).chunk(2, dim=1)
        h = self.norm2(h) * (1.0 + scale[:, :, None, None]) + shift[:, :, None, None]
        h = self.conv2(F.silu(h))
        return self.skip(x) + h


class SelfAttn2d(nn.Module):
    def __init__(self, c: int, heads: int = 4):
        super().__init__()
        self.heads = heads
        self.norm = nn.GroupNorm(8, c)
        self.qkv = nn.Conv2d(c, 3 * c, 1)
        self.proj = nn.Conv2d(c, c, 1)
        nn.init.zeros_(self.proj.weight)
        nn.init.zeros_(self.proj.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, c, h, w = x.shape
        qkv = self.qkv(self.norm(x)).reshape(b, 3, self.heads, c // self.heads, h * w)
        q, k, v = qkv[:, 0], qkv[:, 1], qkv[:, 2]
        # (B, heads, HW, d)
        q = q.transpose(-1, -2)
        k = k.transpose(-1, -2)
        v = v.transpose(-1, -2)
        out = F.scaled_dot_product_attention(q, k, v)
        out = out.transpose(-1, -2).reshape(b, c, h, w)
        return x + self.proj(out)


class TeacherUNet64(nn.Module):
    """High-capacity FP32 Rectified Flow Velocity Teacher (32->16->8->4->8->16->32 + Self-Attention)."""

    def __init__(self, ch=(48, 96, 128, 192), cond_dim: int = 192, num_classes: int = 7):
        super().__init__()
        c0, c1, c2, c3 = ch
        self.cond_emb = TimeCoatEmbedder(cond_dim=cond_dim, num_classes=num_classes)
        self.stem = nn.Conv2d(12, c0, 3, padding=1)

        self.e0a = TeacherResBlock(c0, c0, cond_dim)
        self.e0b = TeacherResBlock(c0, c0, cond_dim)
        self.d1 = nn.Conv2d(c0, c1, 3, stride=2, padding=1)
        self.e1a = TeacherResBlock(c1, c1, cond_dim)
        self.e1b = TeacherResBlock(c1, c1, cond_dim)
        self.d2 = nn.Conv2d(c1, c2, 3, stride=2, padding=1)
        self.e2a = TeacherResBlock(c2, c2, cond_dim)
        self.e2_attn = SelfAttn2d(c2, heads=4)
        self.e2b = TeacherResBlock(c2, c2, cond_dim)
        self.d3 = nn.Conv2d(c2, c3, 3, stride=2, padding=1)

        self.b0 = TeacherResBlock(c3, c3, cond_dim)
        self.b_attn = SelfAttn2d(c3, heads=4)
        self.b1 = TeacherResBlock(c3, c3, cond_dim)

        self.u2 = nn.Conv2d(c3, c2, 1)
        self.dec2a = TeacherResBlock(c2 * 2, c2, cond_dim)
        self.dec2_attn = SelfAttn2d(c2, heads=4)
        self.dec2b = TeacherResBlock(c2, c2, cond_dim)

        self.u1 = nn.Conv2d(c2, c1, 1)
        self.dec1a = TeacherResBlock(c1 * 2, c1, cond_dim)
        self.dec1b = TeacherResBlock(c1, c1, cond_dim)

        self.u0 = nn.Conv2d(c1, c0, 1)
        self.dec0a = TeacherResBlock(c0 * 2, c0, cond_dim)
        self.dec0b = TeacherResBlock(c0, c0, cond_dim)

        self.out_norm = nn.GroupNorm(8, c0)
        self.head = nn.Conv2d(c0, 12, 3, padding=1)
        nn.init.zeros_(self.head.weight)
        nn.init.zeros_(self.head.bias)

    def forward(self, x_img: torch.Tensor, t: torch.Tensor, coat: torch.Tensor) -> torch.Tensor:
        """Predict Rectified Flow velocity v = x1 - z in image space (B, 3, 64, 64)."""
        cond = self.cond_emb(t, coat)
        h = self.stem(patchify_64_to_32(x_img))
        s0 = self.e0b(self.e0a(h, cond), cond)
        s1 = self.e1b(self.e1a(self.d1(s0), cond), cond)
        s2 = self.e2b(self.e2_attn(self.e2a(self.d2(s1), cond)), cond)
        h = self.b1(self.b_attn(self.b0(self.d3(s2), cond)), cond)

        h = F.interpolate(self.u2(h), scale_factor=2, mode="bilinear", align_corners=False)
        h = self.dec2b(self.dec2_attn(self.dec2a(torch.cat([h, s2], dim=1), cond)), cond)
        h = F.interpolate(self.u1(h), scale_factor=2, mode="bilinear", align_corners=False)
        h = self.dec1b(self.dec1a(torch.cat([h, s1], dim=1), cond), cond)
        h = F.interpolate(self.u0(h), scale_factor=2, mode="bilinear", align_corners=False)
        h = self.dec0b(self.dec0a(torch.cat([h, s0], dim=1), cond), cond)
        v_p = self.head(F.silu(self.out_norm(h)))
        return unpatchify_32_to_64(v_p)

    @torch.no_grad()
    def sample_ode_cfg(
        self,
        z: torch.Tensor,
        coat: torch.Tensor,
        steps: int = 25,
        cfg_scale: float = 2.6,
        null_class: int = 6,
    ) -> torch.Tensor:
        """25-step Rectified Flow Heun/Euler ODE with CFG."""
        x = z.clone()
        b = x.shape[0]
        dev = x.device
        dt = 1.0 / float(steps)
        null_c = torch.full_like(coat, null_class)

        for k in range(steps):
            t_val = k / float(steps)
            t = torch.full((b,), t_val, device=dev, dtype=x.dtype)
            if cfg_scale != 1.0:
                x_cat = torch.cat([x, x], dim=0)
                t_cat = torch.cat([t, t], dim=0)
                c_cat = torch.cat([coat, null_c], dim=0)
                v_both = self.forward(x_cat, t_cat, c_cat)
                v_c, v_u = v_both.chunk(2, dim=0)
                v = v_u + cfg_scale * (v_c - v_u)
            else:
                v = self.forward(x, t, coat)
            x = x + dt * v
        return x.clamp(-1.0, 1.0)


# ---- Data Loading (Balanced Persian Coats 1..5 + ANY 0) ----

def load_persian_dataset(smoke: bool = False) -> Tuple[torch.Tensor, torch.Tensor, np.ndarray]:
    if smoke:
        x = torch.randn((32, 3, 64, 64)).clamp(-1.0, 1.0)
        y = (torch.arange(32, dtype=torch.long) % 5) + 1
        probs = np.ones(32, dtype=np.float64) / 32.0
        return x, y, probs

    p_real = np.load(os.path.join(DATA_DIR, "persian_aligned_64.npy"))
    p_real_c = 1 + np.load(os.path.join(DATA_DIR, "persian_coat_labels_64.npy"))
    p_synth = np.load(os.path.join(DATA_DIR, "synth_persian_aligned_64.npy"))
    p_synth_c = 1 + np.load(os.path.join(DATA_DIR, "synth_coat_labels_64.npy"))

    # Combine real + 1.5x-weighted studio-clean synth (exact same crisp distribution as GAN!)
    imgs = np.concatenate([p_real, p_synth, p_synth], axis=0)
    coats = np.concatenate([p_real_c, p_synth_c, p_synth_c], axis=0).astype(np.int64)

    # Inverse-frequency sampling weights so ALL 5 coats (WHITE, GINGER, SILVER, BLACK, CALICO) train equally!
    counts = np.bincount(coats, minlength=6).astype(np.float64)
    weights = np.array([1.0 / max(1.0, counts[c]) for c in coats], dtype=np.float64)
    probs = weights / weights.sum()

    x = torch.from_numpy(imgs).float().permute(0, 3, 1, 2) / 127.5 - 1.0
    y = torch.from_numpy(coats).long()
    print(
        f"[Data] Loaded {len(x)} Persian cats (real={len(p_real)}, synth={len(p_synth)}) | "
        f"coat counts (1..5): {[int(counts[i]) for i in range(1, 6)]}",
        flush=True,
    )
    return x, y, probs


def sample_q25_gaussian(shape: Tuple[int, ...], device: torch.device, generator=None) -> torch.Tensor:
    """Sample N(0, I) quantized to Q2.5 matching SNES GAUSS_LUT."""
    z = torch.randn(shape, device=device, generator=generator)
    return torch.round(z.clamp(Q25_MIN, Q25_MAX) * Q25_SCALE) / Q25_SCALE


def save_grid_rgb(imgs_bchw: torch.Tensor, out_path: str, n_cols: int = 6, scale: int = 2) -> None:
    arr = ((imgs_bchw.clamp(-1.0, 1.0) + 1.0) * 127.5).round().byte().permute(0, 2, 3, 1).cpu().numpy()
    n_rows = (len(arr) + n_cols - 1) // n_cols
    rows = []
    for r in range(n_rows):
        chunk = arr[r * n_cols : (r + 1) * n_cols]
        rows.append(np.concatenate(list(chunk), axis=1))
    grid = np.concatenate(rows, axis=0)
    im = Image.fromarray(grid, mode="RGB")
    if scale > 1:
        im = im.resize((grid.shape[1] * scale, grid.shape[0] * scale), Image.NEAREST)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    im.save(out_path)


@torch.no_grad()
def save_student_trajectory_preview(net: SNESDiffusionUNet, out_path: str, device: torch.device, steps: int = 6) -> None:
    """Save 6-coat x (steps+1) trajectory grid: Noise -> Step 1 -> ... -> Final Cat."""
    net.eval()
    g = torch.Generator(device=device).manual_seed(2026)
    z_all = sample_q25_gaussian((6, 3, 64, 64), device=device, generator=g)
    coats = torch.arange(6, dtype=torch.long, device=device)
    _, traj = net.sample_ode(z_all, coats, steps=steps, cfg_scale=1.0, return_trajectory=True)
    # traj: list of (steps+1) tensors of shape (6, 3, 64, 64)
    # Interleave per coat row
    flat = []
    for c in range(6):
        for s in range(len(traj)):
            flat.append(traj[s][c])
    save_grid_rgb(torch.stack(flat, dim=0), out_path, n_cols=steps + 1, scale=2)


# ---- Stage 1: Teacher Rectified Flow ----

def train_teacher(
    teacher: TeacherUNet64,
    ema_teacher: TeacherUNet64,
    vgg: VGGPerceptualLoss,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    probs: np.ndarray,
    device: torch.device,
    total_steps: int,
    batch_size: int,
    out_dir: str,
) -> dict:
    opt = torch.optim.AdamW(teacher.parameters(), lr=3.5e-4, betas=(0.9, 0.99), weight_decay=1e-4)
    rng = np.random.default_rng(42)
    n_data = len(x_all)
    t0 = time.time()
    acc_v, acc_p, acc_n = 0.0, 0.0, 0

    for step in range(1, total_steps + 1):
        frac = (step - 1) / max(1, total_steps - 1)
        lr = 5e-5 + 0.5 * (3.5e-4 - 5e-5) * (1.0 + math.cos(math.pi * frac))
        for pg in opt.param_groups:
            pg["lr"] = lr

        teacher.train()
        idx = rng.choice(n_data, size=batch_size, replace=True, p=probs)
        x1 = x_all[idx].to(device, non_blocking=True)
        coat = y_all[idx].to(device, non_blocking=True)
        flip_m = torch.rand((batch_size, 1, 1, 1), device=device) < 0.5
        x1 = torch.where(flip_m, torch.flip(x1, dims=[3]), x1)

        # Label dropout: 12% null (class 6 for CFG), 16% ANY (class 0), 72% exact coat (1..5)
        u_lbl = torch.rand((batch_size,), device=device)
        coat_in = torch.where(u_lbl < 0.12, torch.full_like(coat, 6), coat)
        coat_in = torch.where((u_lbl >= 0.12) & (u_lbl < 0.28), torch.zeros_like(coat), coat_in)

        # Logit-normal + uniform mix for crisp mid-trajectory + clean detail
        u_t = torch.rand((batch_size,), device=device)
        t_ln = torch.sigmoid(torch.randn((batch_size,), device=device) * 0.85)
        t = torch.where(u_t < 0.7, t_ln, torch.rand((batch_size,), device=device)).clamp(0.0, 0.995)

        z = torch.randn_like(x1)
        t_view = t.view(-1, 1, 1, 1)
        x_t = (1.0 - t_view) * z + t_view * x1
        v_target = x1 - z

        v_pred = teacher(x_t, t, coat_in)
        v_loss = F.mse_loss(v_pred, v_target)

        # Mild perceptual sharpness loss on reconstructed x1_hat for clean mid-to-high t
        x1_hat = x_t + (1.0 - t_view) * v_pred
        hi_mask = t > 0.35
        if hi_mask.any():
            p_loss = 0.25 * edge_l1_loss(x1_hat[hi_mask], x1[hi_mask]) + 0.12 * vgg(x1_hat[hi_mask], x1[hi_mask])
        else:
            p_loss = v_loss.new_tensor(0.0)

        loss = v_loss + p_loss
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(teacher.parameters(), 2.0)
        opt.step()

        ema_d = min(0.996, (step + 10) / (step + 50))
        with torch.no_grad():
            for pe, p in zip(ema_teacher.parameters(), teacher.parameters()):
                pe.mul_(ema_d).add_(p, alpha=1.0 - ema_d)

        acc_v += float(v_loss.item())
        acc_p += float(p_loss.item())
        acc_n += 1

        if step == 1 or step % 250 == 0 or step == total_steps:
            dt = time.time() - t0
            print(
                f"[Stage1-Teacher] Step {step:4d}/{total_steps} | v_mse={acc_v/acc_n:.4f} "
                f"perc={acc_p/acc_n:.4f} ({dt:.1f}s)",
                flush=True,
            )
            acc_v, acc_p, acc_n = 0.0, 0.0, 0

        if step % 1000 == 0 or step == total_steps:
            ema_teacher.eval()
            g = torch.Generator(device=device).manual_seed(1337)
            z_vis = sample_q25_gaussian((36, 3, 64, 64), device=device, generator=g)
            c_vis = torch.arange(6, device=device).repeat_interleave(6)
            imgs = ema_teacher.sample_ode_cfg(z_vis, c_vis, steps=25, cfg_scale=2.5)
            save_grid_rgb(imgs, os.path.join(out_dir, "preview_stage1_teacher.png"), n_cols=6, scale=2)

    return {"stage": "Stage1-Teacher", "steps": total_steps, "elapsed_sec": round(time.time() - t0, 1)}


# ---- Stage 2: Generate Straightened CFG-Guided Reflow Pairs ----

@torch.no_grad()
def generate_reflow_pairs(
    ema_teacher: TeacherUNet64,
    n_pairs: int,
    device: torch.device,
    out_dir: str,
    batch_size: int = 128,
    ode_steps: int = 25,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Generate (z_q25, x1_teacher, coat) pairs across all 6 SNES coats with CFG baked in!"""
    ema_teacher.eval()
    t0 = time.time()
    zs_list, x1s_list, cs_list = [], [], []
    g = torch.Generator(device=device).manual_seed(9999)

    per_coat = n_pairs // 6
    for coat_id in range(6):
        # Strong CFG (2.6) for specific coats (1..5), crisp moderate CFG (1.8) for ANY (0)
        cfg = 1.8 if coat_id == 0 else 2.6
        rem = per_coat
        while rem > 0:
            bs = min(batch_size, rem)
            z = sample_q25_gaussian((bs, 3, 64, 64), device=device, generator=g)
            c = torch.full((bs,), coat_id, dtype=torch.long, device=device)
            x1 = ema_teacher.sample_ode_cfg(z, c, steps=ode_steps, cfg_scale=cfg)
            zs_list.append(z.cpu().to(torch.float16))
            x1s_list.append(x1.cpu().to(torch.float16))
            cs_list.append(c.cpu())
            rem -= bs

    z_all = torch.cat(zs_list, dim=0)
    x1_all = torch.cat(x1s_list, dim=0)
    c_all = torch.cat(cs_list, dim=0)

    # Save 6x(min(6, per_coat)) Reflow target preview
    n_vis = min(6, per_coat)
    vis = []
    for coat_id in range(6):
        vis.append(x1_all[coat_id * per_coat : coat_id * per_coat + n_vis].float())
    save_grid_rgb(torch.cat(vis, dim=0), os.path.join(out_dir, "preview_stage2_reflow_targets.png"), n_cols=n_vis, scale=2)
    print(f"[Stage2-Reflow] Generated {len(z_all)} CFG-guided Reflow pairs in {time.time()-t0:.1f}s!", flush=True)
    return z_all, x1_all, c_all


# ---- Stage 3A & 3B: Student Reflow Distillation + QAT & Multi-Step Self-Rollout ----

def train_student_stage(
    name: str,
    net: SNESDiffusionUNet,
    ema_net: SNESDiffusionUNet,
    vgg: VGGPerceptualLoss,
    z_ref: torch.Tensor,
    x1_ref: torch.Tensor,
    c_ref: torch.Tensor,
    x_real: torch.Tensor,
    y_real: torch.Tensor,
    real_probs: np.ndarray,
    device: torch.device,
    total_steps: int,
    batch_size: int,
    lr_start: float,
    lr_end: float,
    qat: bool,
    rollout_prob: float,
    out_dir: str,
    preview_name: str,
) -> dict:
    net.set_qat(qat)
    ema_net.set_qat(qat)
    opt = torch.optim.AdamW(net.parameters(), lr=lr_start, betas=(0.9, 0.99), weight_decay=1e-4)
    t_slots_ten = torch.tensor(T_SLOTS, dtype=torch.float32, device=device)
    rng = np.random.default_rng(123 if not qat else 456)

    n_ref = len(z_ref)
    n_real = len(x_real)
    t0 = time.time()
    acc_l1, acc_vgg, acc_n = 0.0, 0.0, 0

    for step in range(1, total_steps + 1):
        frac = (step - 1) / max(1, total_steps - 1)
        lr = lr_end + 0.5 * (lr_start - lr_end) * (1.0 + math.cos(math.pi * frac))
        for pg in opt.param_groups:
            pg["lr"] = lr

        net.train()

        # 1. Sample Reflow pairs
        r_idx = torch.randint(0, n_ref, (batch_size,))
        z = z_ref[r_idx].float().to(device, non_blocking=True)
        x1 = x1_ref[r_idx].float().to(device, non_blocking=True)
        coat = c_ref[r_idx].to(device, non_blocking=True)

        # Random horizontal flip consistently on (z, x1) — valid since noise is isotropic!
        flip_m = torch.rand((batch_size, 1, 1, 1), device=device) < 0.5
        z = torch.where(flip_m, torch.flip(z, dims=[3]), z)
        x1 = torch.where(flip_m, torch.flip(x1, dims=[3]), x1)

        # Mix in 15% real dataset photos at high t (>= 0.5) for extra razor-sharp photographic fur/eyes
        n_mix = max(1, batch_size // 7)
        do_rollout = (rollout_prob > 0.0) and (qat or step >= 800) and (step % 2 == 0)
        if not do_rollout:
            # Standard straight-trajectory Reflow step on exact SNES T_SLOTS (80%) + continuous (20%)
            slot_idx = torch.randint(0, len(T_SLOTS), (batch_size,), device=device)
            t_disc = t_slots_ten[slot_idx]
            t_cont = torch.rand((batch_size,), device=device) * 0.92
            t = torch.where(torch.rand((batch_size,), device=device) < 0.85, t_disc, t_cont)

            # Inject real images at high t (t >= 0.5) on first n_mix slots
            real_idx = rng.choice(n_real, size=n_mix, replace=True, p=real_probs)
            xr = x_real[real_idx].to(device)
            yr = y_real[real_idx].to(device)
            if torch.rand(1).item() < 0.2:
                yr = torch.zeros_like(yr)  # ANY
            fm_r = torch.rand((n_mix, 1, 1, 1), device=device) < 0.5
            xr = torch.where(fm_r, torch.flip(xr, dims=[3]), xr)
            zr = sample_q25_gaussian(xr.shape, device=device)
            tr = t_slots_ten[torch.randint(4, len(T_SLOTS), (n_mix,), device=device)]
            z[:n_mix] = zr
            x1[:n_mix] = xr
            coat[:n_mix] = yr
            t[:n_mix] = tr

            t_view = t.view(-1, 1, 1, 1)
            x_t = (1.0 - t_view) * z + t_view * x1
            if qat:
                x_t = torch.round(x_t.clamp(Q25_MIN, Q25_MAX) * Q25_SCALE) / Q25_SCALE
        else:
            # Self-Rollout Exposure-Bias Correction!
            # Roll out 1..(N-1) exact SNES steps (detached) under 6-step or 4-step schedule,
            # then train the next step directly on the student's OWN intermediate x_t!
            use_6 = (step % 4 == 0)
            sched_slots = SCHEDULE_6_SLOTS if use_6 else SCHEDULE_4_SLOTS
            sched_alphas = SCHEDULE_6_ALPHAS_Q15 if use_6 else SCHEDULE_4_ALPHAS_Q15
            n_st = len(sched_slots)
            k_target = int(torch.randint(1, n_st, (1,)).item())

            with torch.no_grad():
                ema_net.eval()
                x_cur = z.clone()
                for k in range(k_target):
                    tk = torch.full((batch_size,), T_SLOTS[sched_slots[k]], device=device)
                    p_hat = ema_net(x_cur, tk, coat).clamp(-1.0, 1.0)
                    alpha = sched_alphas[k] / 32768.0
                    x_cur = (1.0 - alpha) * x_cur + alpha * p_hat
                    if qat:
                        x_cur = torch.round(x_cur.clamp(Q25_MIN, Q25_MAX) * Q25_SCALE) / Q25_SCALE
            x_t = x_cur.detach()
            t = torch.full((batch_size,), T_SLOTS[sched_slots[k_target]], device=device)

        pred_x1 = net(x_t, t, coat)
        l1_val = edge_l1_loss(pred_x1, x1)
        mse_val = F.mse_loss(pred_x1, x1)
        vgg_val = vgg(pred_x1, x1)
        rgb_pen = 0.1 * F.relu(pred_x1.abs() - 1.0).pow(2).mean()
        loss = l1_val + 0.30 * mse_val + 0.35 * vgg_val + rgb_pen

        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 2.5)
        opt.step()

        ema_d = 0.996 if qat else 0.994
        with torch.no_grad():
            for pe, p in zip(ema_net.parameters(), net.parameters()):
                pe.mul_(ema_d).add_(p, alpha=1.0 - ema_d)

        acc_l1 += float(l1_val.item())
        acc_vgg += float(vgg_val.item())
        acc_n += 1

        if step == 1 or step % 250 == 0 or step == total_steps:
            dt = time.time() - t0
            print(
                f"[{name}] Step {step:4d}/{total_steps} | l1={acc_l1/acc_n:.4f} "
                f"vgg={acc_vgg/acc_n:.4f} ({dt:.1f}s)",
                flush=True,
            )
            acc_l1, acc_vgg, acc_n = 0.0, 0.0, 0

        if step % 1000 == 0 or step == total_steps:
            save_student_trajectory_preview(ema_net, os.path.join(out_dir, preview_name), device, steps=6)

    return {"stage": name, "steps": total_steps, "elapsed_sec": round(time.time() - t0, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="snes-persian-diffusion/ml/out")
    ap.add_argument("--teacher-steps", type=int, default=4500)
    ap.add_argument("--reflow-pairs", type=int, default=12000)
    ap.add_argument("--student-fp32-steps", type=int, default=3500)
    ap.add_argument("--student-qat-steps", type=int, default=2000)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--skip-teacher", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"[SNES-Diff] Device={device} bs={args.batch_size} smoke={args.smoke}", flush=True)

    x_all, y_all, probs = load_persian_dataset(smoke=args.smoke)
    vgg = VGGPerceptualLoss().to(device)
    bs = 8 if args.smoke else args.batch_size

    teacher = TeacherUNet64().to(device)
    ema_teacher = copy.deepcopy(teacher).to(device)
    history = []

    teacher_ckpt = os.path.join(args.out_dir, "ckpt_teacher.pt")
    reflow_cache = os.path.join(args.out_dir, "reflow_pairs.pt")

    if args.skip_teacher and os.path.exists(teacher_ckpt):
        ck = torch.load(teacher_ckpt, map_location=device, weights_only=False)
        ema_teacher.load_state_dict(ck["ema_teacher"])
        print("[Stage1-Teacher] Loaded cached teacher checkpoint!", flush=True)
    else:
        history.append(
            train_teacher(
                teacher, ema_teacher, vgg, x_all, y_all, probs, device,
                total_steps=4 if args.smoke else args.teacher_steps,
                batch_size=bs, out_dir=args.out_dir,
            )
        )
        if not args.smoke:
            torch.save({"teacher": teacher.state_dict(), "ema_teacher": ema_teacher.state_dict()}, teacher_ckpt)

    if args.skip_teacher and os.path.exists(reflow_cache):
        rf = torch.load(reflow_cache, map_location="cpu", weights_only=False)
        z_ref, x1_ref, c_ref = rf["z"], rf["x1"], rf["c"]
        print(f"[Stage2-Reflow] Loaded {len(z_ref)} cached Reflow pairs!", flush=True)
    else:
        n_pairs = 24 if args.smoke else args.reflow_pairs
        z_ref, x1_ref, c_ref = generate_reflow_pairs(
            ema_teacher, n_pairs=n_pairs, device=device, out_dir=args.out_dir,
            batch_size=8 if args.smoke else 128, ode_steps=4 if args.smoke else 25,
        )
        if not args.smoke:
            torch.save({"z": z_ref, "x1": x1_ref, "c": c_ref}, reflow_cache)

    # Free teacher GPU memory before student training
    del teacher, ema_teacher
    if device.type == "mps":
        torch.mps.empty_cache()

    student = SNESDiffusionUNet().to(device)
    ema_student = copy.deepcopy(student).to(device)
    n_params = sum(p.numel() for p in student.parameters())
    print(f"[SNES-Diff] Student PFDF v1 params (incl. train-only cond_emb): {n_params:,}", flush=True)

    # Stage 3A: FP32 Straightened Reflow
    history.append(
        train_student_stage(
            "Stage3A-ReflowFP32", student, ema_student, vgg,
            z_ref, x1_ref, c_ref, x_all, y_all, probs, device,
            total_steps=4 if args.smoke else args.student_fp32_steps,
            batch_size=bs, lr_start=1.0e-3, lr_end=1.5e-4,
            qat=False, rollout_prob=0.5, out_dir=args.out_dir,
            preview_name="preview_stage3a_fp32_traj.png",
        )
    )
    if not args.smoke:
        torch.save(
            {"net": student.state_dict(), "ema_net": ema_student.state_dict()},
            os.path.join(args.out_dir, "ckpt_student_fp32.pt"),
        )

    # Stage 3B: INT8 / Q2.5 QAT + Self-Rollout Fine-Tune
    student.load_state_dict(ema_student.state_dict())
    history.append(
        train_student_stage(
            "Stage3B-QAT", student, ema_student, vgg,
            z_ref, x1_ref, c_ref, x_all, y_all, probs, device,
            total_steps=4 if args.smoke else args.student_qat_steps,
            batch_size=bs, lr_start=2.5e-4, lr_end=2.5e-5,
            qat=True, rollout_prob=0.5, out_dir=args.out_dir,
            preview_name="preview_stage3b_qat_traj.png",
        )
    )

    if not args.smoke:
        torch.save(
            {
                "net": student.state_dict(),
                "ema_net": ema_student.state_dict(),
                "channels": list(student.channels),
                "history": history,
            },
            os.path.join(args.out_dir, "persian_diff_qat.pt"),
        )
        with open(os.path.join(args.out_dir, "train_history.json"), "w") as f:
            json.dump(history, f, indent=2)
        print("[SNES-Diff] Saved persian_diff_qat.pt!", flush=True)
    else:
        print("[SNES-Diff] SMOKE TEST PASSED!", flush=True)


if __name__ == "__main__":
    main()
