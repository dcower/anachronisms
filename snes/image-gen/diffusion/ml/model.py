"""SNES SuperFX (GSU-2) 64x64 Patchified Rectified Flow Diffusion U-Net (`PFDF` v1).

Bit-exact PyTorch architecture corresponding 1-to-1 with `snes-persian-diffusion/ml/SPEC.md`:
  - 2x2 Space-to-Depth Patchified State: 64x64x3 <-> 32x32x12 (channel order: [TL_RGB, TR_RGB, BL_RGB, BR_RGB])
  - 4-scale U-Net (32 -> 16 -> 8 -> 4 -> 8 -> 16 -> 32) with channels (16, 32, 48, 96)
  - 10 uniform DS AdaResBlocks:
      DW3x3(pad=1) -> ChannelRMSNorm + AdaMod(t, coat) -> SiLU -> PW1x1(C->C) + ResAdd
  - Zero-MAC learned spatial priors pos_8x8 (8x8x48) and pos_4x4 (4x4x96) for aligned Persian faces
  - x1-prediction Rectified Flow (predicts clean image x1 in [-1, 1] from x_t = (1-t)*z + t*x1)
  - Supports Classifier-Free Guidance (CFG) during training/teacher rollouts AND direct conditional
    execution (pre-baked per-(t_slot, coat) Ada tables, zero runtime MLP on SNES!).
"""
from __future__ import annotations

import math
from typing import Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


Q25_SCALE = 32.0
Q25_MIN = -128.0 / Q25_SCALE   # -4.0
Q25_MAX = 127.0 / Q25_SCALE    # +3.96875

# 8 unique timestep slots shared across 6-step HQ and 4-step FAST schedules
T_SLOTS = (0.0, 1.0 / 6.0, 0.25, 2.0 / 6.0, 0.5, 4.0 / 6.0, 0.75, 5.0 / 6.0)
SCHEDULE_6_SLOTS = (0, 1, 3, 4, 5, 7)
SCHEDULE_6_ALPHAS_Q15 = (5461, 6554, 8192, 10923, 16384, 0)
SCHEDULE_4_SLOTS = (0, 2, 4, 6)
SCHEDULE_4_ALPHAS_Q15 = (8192, 10923, 16384, 0)


def patchify_64_to_32(x: torch.Tensor) -> torch.Tensor:
    """(B, 3, 64, 64) -> (B, 12, 32, 32) with channel order [TL_RGB, TR_RGB, BL_RGB, BR_RGB]."""
    b, c, h, w = x.shape
    assert c == 3 and h == 64 and w == 64
    # (B, 3, 32, 2, 32, 2) -> (B, 2(dy), 2(dx), 3(ch), 32, 32) -> (B, 12, 32, 32)
    return x.view(b, 3, 32, 2, 32, 2).permute(0, 3, 5, 1, 2, 4).reshape(b, 12, 32, 32)


def unpatchify_32_to_64(p: torch.Tensor) -> torch.Tensor:
    """(B, 12, 32, 32) -> (B, 3, 64, 64) from channel order [TL_RGB, TR_RGB, BL_RGB, BR_RGB]."""
    b, c12, h, w = p.shape
    assert c12 == 12 and h == 32 and w == 32
    return p.view(b, 2, 2, 3, 32, 32).permute(0, 3, 4, 1, 5, 2).reshape(b, 3, 64, 64)


def fake_quant_q25(x: torch.Tensor) -> torch.Tensor:
    """STE fake quantization to Q2.5 signed int8 (1.0 = 32, [-4.0, +3.96875])."""
    xc = x.clamp(Q25_MIN, Q25_MAX)
    q = torch.round(xc * Q25_SCALE) / Q25_SCALE
    return xc + (q - xc).detach()


def soft_clamp_q25(x: torch.Tensor) -> torch.Tensor:
    """Smooth range bound inside Q2.5 [-4.0, +3.96875]."""
    return 3.9 * torch.tanh(x / 3.9)


class QConv2d(nn.Conv2d):
    """Conv2d with optional per-output-channel symmetric INT8 STE QAT."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.qat = False

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.weight
        if self.qat:
            max_abs = w.detach().abs().amax(dim=(1, 2, 3), keepdim=True).clamp(min=1e-6)
            scale = max_abs / 127.0
            w_q = torch.round(w / scale).clamp(-127.0, 127.0) * scale
            w = w + (w_q - w).detach()
        return F.conv2d(x, w, self.bias, self.stride, self.padding, self.dilation, self.groups)


class ChannelRMSNorm2D(nn.Module):
    """Per-pixel RMSNorm across channels on (B, C, H, W). 100% strip-tiling exact."""

    def __init__(self, channels: int, eps: float = 1e-4):
        super().__init__()
        self.channels = channels
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(channels))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        rms = torch.sqrt(x.pow(2).mean(dim=1, keepdim=True) + self.eps)
        return (x / rms) * self.weight.view(1, -1, 1, 1)


class TimeCoatEmbedder(nn.Module):
    """Continuous timestep t in [0, 1] + coat class (0..5, plus optional null class 6 for CFG) -> cond_dim.
    Never runs on SNES: all (t_slot, coat) AdaMod outputs are pre-baked into ROM!
    """

    def __init__(self, cond_dim: int = 128, num_classes: int = 7):
        super().__init__()
        self.cond_dim = cond_dim
        self.num_classes = num_classes
        self.half_dim = 32
        freqs = torch.exp(
            -math.log(1000.0) * torch.arange(self.half_dim, dtype=torch.float32) / self.half_dim
        )
        self.register_buffer("freqs", freqs)
        self.t_mlp = nn.Sequential(
            nn.Linear(self.half_dim * 2, cond_dim),
            nn.SiLU(),
            nn.Linear(cond_dim, cond_dim),
        )
        self.coat_emb = nn.Embedding(num_classes, cond_dim)
        nn.init.normal_(self.coat_emb.weight, std=0.5)
        self.mix = nn.Sequential(
            nn.SiLU(),
            nn.Linear(cond_dim, cond_dim),
            nn.SiLU(),
        )

    def forward(self, t: torch.Tensor, coat: torch.Tensor) -> torch.Tensor:
        # t: (B,) in [0, 1]
        ang = t.float().unsqueeze(-1) * self.freqs.unsqueeze(0) * (2.0 * math.pi)
        t_feat = torch.cat([torch.sin(ang), torch.cos(ang)], dim=-1)
        h = self.t_mlp(t_feat) + self.coat_emb(coat)
        return self.mix(h)


class DSAdaResBlock(nn.Module):
    """SNES GSU-2 Depthwise-Separable AdaResBlock.

    Exact dataflow matching SPEC.md:
      h = dw_conv(x)                              # DW3x3, pad=1
      h = (1 + scale) * RMSNorm(h) * gamma + shift
      h = SiLU(h)
      h = pw_conv(h)                              # PW1x1 (C -> C)
      out = x + h                                 # ResAdd
    """

    def __init__(self, c: int, cond_dim: int = 128):
        super().__init__()
        self.c = c
        self.dw_conv = QConv2d(c, c, kernel_size=3, padding=1, groups=c, bias=True)
        self.norm = ChannelRMSNorm2D(c)
        self.ada_proj = nn.Linear(cond_dim, 2 * c, bias=True)
        self.pw_conv = QConv2d(c, c, kernel_size=1, padding=0, bias=True)
        self.qat = False

        nn.init.zeros_(self.ada_proj.weight)
        nn.init.zeros_(self.ada_proj.bias)
        nn.init.normal_(self.pw_conv.weight, std=0.08)
        nn.init.zeros_(self.pw_conv.bias)

    def get_fused_ada(self, cond: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """Return (fused_gain, fused_shift) both shape (B, C) matching SNES fused AdaMod."""
        ada = self.ada_proj(cond)
        shift, scale = ada.chunk(2, dim=1)
        # Keep fused_gain in Q3.12 [-7.9, +7.9] and fused_shift in Q2.5 [-3.9, +3.9]
        fused_gain = (self.norm.weight.unsqueeze(0) * (1.0 + scale)).clamp(-7.9, 7.9)
        fused_shift = shift.clamp(Q25_MIN, Q25_MAX)
        return fused_gain, fused_shift

    def forward(self, x: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        q = self.qat
        h = self.dw_conv(x)
        if q:
            h = fake_quant_q25(h)
        # ChannelRMSNorm + Fused AdaMod
        rms = torch.sqrt(h.pow(2).mean(dim=1, keepdim=True) + self.norm.eps)
        gain, shift = self.get_fused_ada(cond)
        if q:
            # Quantize gain to Q3.12 (1/4096) and shift to Q2.5 (1/32) matching SNES pre-baked ROM!
            gain_q = torch.round(gain * 4096.0).clamp(-32768.0, 32767.0) / 4096.0
            gain = gain + (gain_q - gain).detach()
            shift = fake_quant_q25(shift)
        h = (h / rms) * gain[:, :, None, None] + shift[:, :, None, None]
        if q:
            h = fake_quant_q25(h)
        h = F.silu(h)
        if q:
            h = fake_quant_q25(h)
        h = self.pw_conv(h)
        if q:
            h = fake_quant_q25(h)
        out = x + h
        out = fake_quant_q25(out) if q else soft_clamp_q25(out)
        return out


class SNESDiffusionUNet(nn.Module):
    """Patchified 64x64 -> 32x32x12 DS-AdaRes U-Net for SNES SuperFX GSU-2 (`PFDF` v1).

    Forward takes noisy x_t in 64x64x3 (or patchified 32x32x12) + t in [0, 1] + coat in 0..6,
    and predicts clean x1_hat in [-1, 1] (shape (B, 3, 64, 64) or (B, 12, 32, 32)).
    """

    def __init__(
        self,
        channels: Sequence[int] = (16, 32, 48, 96),
        cond_dim: int = 128,
        num_classes: int = 7,  # 0..5 SNES coats + 6 = null/generic class for CFG
    ):
        super().__init__()
        c32, c16, c8, c4 = tuple(channels)
        self.channels = (c32, c16, c8, c4)
        self.cond_dim = cond_dim
        self.num_classes = num_classes
        self.qat = False

        self.cond_emb = TimeCoatEmbedder(cond_dim=cond_dim, num_classes=num_classes)

        # Learned zero-MAC spatial priors (added via ResAdd after down8 & down4)
        self.pos_8x8 = nn.Parameter(torch.randn(1, c8, 8, 8) * 0.08)
        self.pos_4x4 = nn.Parameter(torch.randn(1, c4, 4, 4) * 0.08)

        # Encoder
        self.stem32 = QConv2d(12, c32, kernel_size=1, bias=True)
        self.blk0 = DSAdaResBlock(c32, cond_dim)
        self.down16 = QConv2d(c32, c16, kernel_size=1, bias=True)
        self.blk1 = DSAdaResBlock(c16, cond_dim)
        self.down8 = QConv2d(c16, c8, kernel_size=1, bias=True)
        self.blk2 = DSAdaResBlock(c8, cond_dim)
        self.blk3 = DSAdaResBlock(c8, cond_dim)
        self.down4 = QConv2d(c8, c4, kernel_size=1, bias=True)

        # Bottleneck (4x4)
        self.blk4 = DSAdaResBlock(c4, cond_dim)
        self.blk5 = DSAdaResBlock(c4, cond_dim)

        # Decoder
        self.up8 = QConv2d(c4, c8, kernel_size=1, bias=True)
        self.blk6 = DSAdaResBlock(c8, cond_dim)
        self.blk7 = DSAdaResBlock(c8, cond_dim)
        self.up16 = QConv2d(c8, c16, kernel_size=1, bias=True)
        self.blk8 = DSAdaResBlock(c16, cond_dim)
        self.up32 = QConv2d(c16, c32, kernel_size=1, bias=True)
        self.blk9 = DSAdaResBlock(c32, cond_dim)

        # Output head
        self.out_norm = ChannelRMSNorm2D(c32)
        self.head = QConv2d(c32, 12, kernel_size=1, bias=True)
        nn.init.normal_(self.head.weight, std=0.05)
        nn.init.zeros_(self.head.bias)

    @property
    def blocks(self) -> list[DSAdaResBlock]:
        """Exact 10 blocks in SPEC.md execution order (blk0..blk9)."""
        return [
            self.blk0, self.blk1, self.blk2, self.blk3, self.blk4,
            self.blk5, self.blk6, self.blk7, self.blk8, self.blk9,
        ]

    def set_qat(self, enabled: bool) -> None:
        self.qat = enabled
        for m in self.modules():
            if isinstance(m, (QConv2d, DSAdaResBlock)):
                m.qat = enabled

    def _q(self, x: torch.Tensor) -> torch.Tensor:
        return fake_quant_q25(x) if self.qat else soft_clamp_q25(x)

    def _q_act(self, x: torch.Tensor) -> torch.Tensor:
        return fake_quant_q25(x) if self.qat else x

    def forward_patches(self, x_p: torch.Tensor, t: torch.Tensor, coat: torch.Tensor) -> torch.Tensor:
        """Forward on patchified (B, 12, 32, 32) tensor -> predicted clean patches (B, 12, 32, 32)."""
        q = self.qat
        if q:
            x_p = fake_quant_q25(x_p)
        cond = self.cond_emb(t, coat)

        # Encoder 32 -> 16 -> 8 -> 4
        h = self._q(self.stem32(x_p))
        skip32 = self.blk0(h, cond)

        h = F.avg_pool2d(skip32, 2, 2)
        h = self._q_act(h)
        h = self._q(self.down16(h))
        skip16 = self.blk1(h, cond)

        h = F.avg_pool2d(skip16, 2, 2)
        h = self._q_act(h)
        h = self._q(self.down8(h))
        p8 = fake_quant_q25(self.pos_8x8) if q else soft_clamp_q25(self.pos_8x8)
        h = self._q(h + p8)
        h = self.blk2(h, cond)
        skip8 = self.blk3(h, cond)

        h = F.avg_pool2d(skip8, 2, 2)
        h = self._q_act(h)
        h = self._q(self.down4(h))
        p4 = fake_quant_q25(self.pos_4x4) if q else soft_clamp_q25(self.pos_4x4)
        h = self._q(h + p4)

        # Bottleneck 4x4
        h = self.blk4(h, cond)
        h = self.blk5(h, cond)

        # Decoder 4 -> 8 -> 16 -> 32
        h = self._q(self.up8(h))
        h = F.interpolate(h, scale_factor=2, mode="bilinear", align_corners=False)
        h = self._q_act(h)
        h = self._q(h + skip8)
        h = self.blk6(h, cond)
        h = self.blk7(h, cond)

        h = self._q(self.up16(h))
        h = F.interpolate(h, scale_factor=2, mode="bilinear", align_corners=False)
        h = self._q_act(h)
        h = self._q(h + skip16)
        h = self.blk8(h, cond)

        h = self._q(self.up32(h))
        h = F.interpolate(h, scale_factor=2, mode="bilinear", align_corners=False)
        h = self._q_act(h)
        h = self._q(h + skip32)
        h = self.blk9(h, cond)

        h = self.out_norm(h)
        h = self._q_act(h)
        h = F.silu(h)
        h = self._q_act(h)
        out = self.head(h)
        return out

    def forward(self, x_img: torch.Tensor, t: torch.Tensor, coat: torch.Tensor) -> torch.Tensor:
        """Forward on 64x64 image (B, 3, 64, 64) -> predicted clean 64x64 image (B, 3, 64, 64)."""
        x_p = patchify_64_to_32(x_img)
        pred_p = self.forward_patches(x_p, t, coat)
        return unpatchify_32_to_64(pred_p)

    @torch.no_grad()
    def sample_ode(
        self,
        z_img: torch.Tensor,
        coat: torch.Tensor,
        steps: int = 6,
        cfg_scale: float = 1.0,
        null_class: int = 6,
        return_trajectory: bool = False,
    ):
        """Rectified Flow ODE sampler using exact x1-prediction Euler updates.

        At step k (k=0..steps-1), t = k/steps, alpha = 1/(steps - k):
            x_{t+dt} = (1 - alpha) * x_t + alpha * x1_hat.
        """
        x = z_img.clone()
        b = x.shape[0]
        dev = x.device
        traj = [x.clamp(-1.0, 1.0).clone()] if return_trajectory else None

        for k in range(steps):
            t_val = k / float(steps)
            t = torch.full((b,), t_val, device=dev, dtype=x.dtype)
            if cfg_scale != 1.0:
                x1_cond = self.forward(x, t, coat)
                null_c = torch.full_like(coat, null_class)
                x1_uncond = self.forward(x, t, null_c)
                x1_hat = (x1_uncond + cfg_scale * (x1_cond - x1_uncond)).clamp(-1.0, 1.0)
            else:
                x1_hat = self.forward(x, t, coat).clamp(-1.0, 1.0)

            alpha = 1.0 / float(steps - k)
            if k == steps - 1:
                x = x1_hat
            else:
                x = (1.0 - alpha) * x + alpha * x1_hat
            if return_trajectory:
                traj.append(x.clamp(-1.0, 1.0).clone())

        if return_trajectory:
            return x, traj
        return x
