"""SNES SuperFX (GSU-2) Single-Pass 64x64 Style-Modulated ConvNeXt R3GAN.

Engineered bit-for-bit for the 1993 SNES + SuperFX GSU-2 (21.47 MHz, 64 KB SRAM,
<= 2 MB linear ROM, 512B I-cache, 256-color Mode 3).

Key hardware-aligned properties:
  - Uniform StyleConvNeXtBlock across all 5 stages (4 -> 8 -> 16 -> 32 -> 64):
      dw3x3 -> ChannelRMSNorm + AdaMod(w) -> pw1(1x1) -> SiLU -> pw2(1x1) + residual
  - Only ONE 3x3 spatial op per block (halo = +/-1 row) + strictly per-pixel ChannelRMSNorm,
    making 8-row overlap strip-tiling at 32x32 & 64x64 100% bit-exact inside 64 KB SRAM.
  - All activations quantized in Q2.5 signed int8 (1.0 = 32, range [-4.0, +3.96875]).
  - All weights per-output-channel symmetric signed int8 ([-127, +127]).
"""
from __future__ import annotations

from typing import Sequence, Tuple
import math

import torch
import torch.nn as nn
import torch.nn.functional as F


Q25_SCALE = 32.0
Q25_MIN = -128.0 / Q25_SCALE   # -4.0
Q25_MAX = 127.0 / Q25_SCALE    # +3.96875


def fake_quant_q25(x: torch.Tensor) -> torch.Tensor:
    """STE fake quantization to Q2.5 signed int8 (1.0 = 32, [-4.0, +3.96875]).
    Zero gradient outside clamp bounds (prevents runaway weight explosion!).
    """
    xc = x.clamp(Q25_MIN, Q25_MAX)
    q = torch.round(xc * Q25_SCALE) / Q25_SCALE
    return xc + (q - xc).detach()


def soft_clamp_q25(x: torch.Tensor) -> torch.Tensor:
    """Smooth range bound inside Q2.5 [-4.0, +3.96875] using tanh-like soft saturation."""
    return 3.9 * torch.tanh(x / 3.9)


class QConv2d(nn.Conv2d):
    """Conv2d with optional per-output-channel symmetric INT8 STE QAT."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.qat = False

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.weight
        if self.qat:
            # Per-output-channel symmetric INT8 [-127, 127]
            max_abs = w.detach().abs().amax(dim=(1, 2, 3), keepdim=True).clamp(min=1e-6)
            scale = max_abs / 127.0
            w_q = torch.round(w / scale).clamp(-127.0, 127.0) * scale
            w = w + (w_q - w).detach()
        return F.conv2d(x, w, self.bias, self.stride, self.padding, self.dilation, self.groups)


class QLinear(nn.Linear):
    """Linear with optional per-output-channel symmetric INT8 STE QAT."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.qat = False

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.weight
        if self.qat:
            max_abs = w.detach().abs().amax(dim=1, keepdim=True).clamp(min=1e-6)
            scale = max_abs / 127.0
            w_q = torch.round(w / scale).clamp(-127.0, 127.0) * scale
            w = w + (w_q - w).detach()
        return F.linear(x, w, self.bias)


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


class StyleConvNeXtBlock(nn.Module):
    """SNES-friendly Style-Modulated ConvNeXt residual block.

    Exact dataflow:
      h = dw_conv(x)                               # depthwise 3x3, pad=1
      h = (1 + scale) * RMSNorm(h) * gamma + shift # fused per-pixel norm + AdaMod
      h = pw2(SiLU(pw1(h)))                        # 1x1 expand -> SiLU -> 1x1 project
      out = x + h                                  # residual
    """

    def __init__(self, c: int, mid: int, w_dim: int = 64):
        super().__init__()
        self.c = c
        self.mid = mid
        self.dw_conv = QConv2d(c, c, kernel_size=3, padding=1, groups=c, bias=True)
        self.norm = ChannelRMSNorm2D(c)
        self.ada_proj = QLinear(w_dim, 2 * c, bias=True)
        self.pw1 = QConv2d(c, mid, kernel_size=1, padding=0, bias=True)
        self.pw2 = QConv2d(mid, c, kernel_size=1, padding=0, bias=True)
        self.qat = False

        # Healthy non-zero init so z & coat_id modulate features strongly from step 0
        nn.init.normal_(self.ada_proj.weight, std=0.25)
        nn.init.zeros_(self.ada_proj.bias)
        nn.init.normal_(self.pw2.weight, std=0.12)
        nn.init.zeros_(self.pw2.bias)

    def forward(self, x: torch.Tensor, w_silu: torch.Tensor) -> torch.Tensor:
        q = self.qat
        h = self.dw_conv(x)
        if q:
            h = fake_quant_q25(h)
        h = self.norm(h)
        ada = self.ada_proj(w_silu)  # (B, 2*c) -> [shift, scale]
        if q:
            ada = fake_quant_q25(ada)
        shift, scale = ada.chunk(2, dim=1)
        h = (1.0 + scale[:, :, None, None]) * h + shift[:, :, None, None]
        if q:
            h = fake_quant_q25(h)
        h = self.pw1(h)
        if q:
            h = fake_quant_q25(h)
        h = F.silu(h)
        if q:
            h = fake_quant_q25(h)
        h = self.pw2(h)
        if q:
            h = fake_quant_q25(h)
        out = x + h
        out = fake_quant_q25(out) if q else soft_clamp_q25(out)
        return out


class SNESCatGenerator(nn.Module):
    """Single-Pass 64x64 Style-Modulated ConvNeXt R3GAN Generator for SNES GSU-2."""

    def __init__(
        self,
        z_dim: int = 32,
        w_dim: int = 64,
        map_layers: int = 3,
        num_classes: int = 7,
        channels: Sequence[int] = (96, 64, 48, 32, 16),
        mids: Sequence[int] = (192, 128, 72, 32, 16),
        blk_counts: Sequence[int] = (2, 2, 2, 1, 1),
    ):
        super().__init__()
        self.z_dim = z_dim
        self.w_dim = w_dim
        self.map_layers = map_layers
        self.num_classes = num_classes
        self.channels = tuple(channels)
        self.mids = tuple(mids)
        self.blk_counts = tuple(blk_counts)
        self.n_stages = len(self.channels)
        self.qat = False
        assert self.n_stages == 5, "Expected 5 stages: 4->8->16->32->64"

        self.register_buffer("w_avg", torch.zeros(w_dim))

        # Mapping MLP (He/SiLU gain so w stays ~unit std!)
        self.class_emb = nn.Embedding(num_classes, w_dim)
        nn.init.normal_(self.class_emb.weight, std=0.6)
        self.map_fcs = nn.ModuleList()
        for i in range(map_layers):
            ic = z_dim if i == 0 else w_dim
            fc = QLinear(ic, w_dim, bias=True)
            nn.init.normal_(fc.weight, std=math.sqrt(2.0 / ic))
            nn.init.zeros_(fc.bias)
            self.map_fcs.append(fc)

        # Learned 4x4 seed (modest std so latent w & coat_id dominate variation)
        self.const_4x4 = nn.Parameter(torch.randn(1, self.channels[0], 4, 4) * 0.12)

        # Progressive stages (4 -> 8 -> 16 -> 32 -> 64)
        self.up_projs = nn.ModuleList()
        self.stages = nn.ModuleList()
        for s in range(self.n_stages):
            if s > 0:
                self.up_projs.append(QConv2d(self.channels[s - 1], self.channels[s], kernel_size=1, bias=True))
            else:
                self.up_projs.append(nn.Identity())
            self.stages.append(
                nn.ModuleList(
                    [StyleConvNeXtBlock(self.channels[s], self.mids[s], w_dim=w_dim) for _ in range(self.blk_counts[s])]
                )
            )

        self.out_norm = ChannelRMSNorm2D(self.channels[-1])
        self.to_rgb = QConv2d(self.channels[-1], 3, kernel_size=1, padding=0, bias=True)
        nn.init.normal_(self.to_rgb.weight, std=0.05)
        nn.init.zeros_(self.to_rgb.bias)

    def set_qat(self, enabled: bool) -> None:
        self.qat = enabled
        for m in self.modules():
            if isinstance(m, (QConv2d, QLinear, StyleConvNeXtBlock)):
                m.qat = enabled

    def map_latent(
        self,
        z: torch.Tensor,
        y: torch.Tensor,
        trunc_psi: float = 1.0,
        update_w_avg: bool = False,
    ) -> torch.Tensor:
        q = self.qat
        if q:
            z = fake_quant_q25(z)
        emb = self.class_emb(y)
        if q:
            emb = fake_quant_q25(emb)
        h = self.map_fcs[0](z) + emb
        h = fake_quant_q25(h) if q else soft_clamp_q25(h)
        for i in range(1, self.map_layers):
            h = F.silu(h)
            if q:
                h = fake_quant_q25(h)
            h = self.map_fcs[i](h)
            h = fake_quant_q25(h) if q else soft_clamp_q25(h)
        if update_w_avg and self.training:
            with torch.no_grad():
                self.w_avg.lerp_(h.detach().mean(dim=0), 0.01)
        if trunc_psi < 1.0:
            h = self.w_avg.unsqueeze(0) + trunc_psi * (h - self.w_avg.unsqueeze(0))
            if q:
                h = fake_quant_q25(h)
        return h

    def synthesize(self, w: torch.Tensor) -> torch.Tensor:
        q = self.qat
        b = w.shape[0]
        w_silu = F.silu(w)
        if q:
            w_silu = fake_quant_q25(w_silu)
        c4 = fake_quant_q25(self.const_4x4) if q else soft_clamp_q25(self.const_4x4)
        h = c4.expand(b, -1, -1, -1).contiguous()
        for s in range(self.n_stages):
            if s > 0:
                h = self.up_projs[s](h)
                h = fake_quant_q25(h) if q else soft_clamp_q25(h)
                h = F.interpolate(h, scale_factor=2, mode="bilinear", align_corners=False)
                if q:
                    h = fake_quant_q25(h)
            for blk in self.stages[s]:
                h = blk(h, w_silu)
        h = self.out_norm(h)
        if q:
            h = fake_quant_q25(h)
        h = F.silu(h)
        if q:
            h = fake_quant_q25(h)
        rgb = self.to_rgb(h)
        return rgb.clamp(-1.0, 1.0) if not self.training else rgb

    def forward(
        self,
        z: torch.Tensor,
        y: torch.Tensor,
        trunc_psi: float = 1.0,
        update_w_avg: bool = False,
    ) -> torch.Tensor:
        w = self.map_latent(z, y, trunc_psi=trunc_psi, update_w_avg=update_w_avg)
        return self.synthesize(w)


# ---- Spectral-Normalized Multi-Scale Patch + Projection Discriminator (training-only) ----
def _sn(module: nn.Module) -> nn.Module:
    return nn.utils.spectral_norm(module)


class R3GANDiscriminator64(nn.Module):
    """Fast, rock-solid Spectral-Normalized Patch (8x8 + 4x4) + Global Projection Discriminator."""

    def __init__(self, num_classes: int = 7, channels: Sequence[int] = (64, 128, 192, 256)):
        super().__init__()
        c0, c1, c2, c3 = channels[:4]
        self.b1 = nn.Sequential(_sn(nn.Conv2d(3, c0, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True))    # 32x32
        self.b2 = nn.Sequential(_sn(nn.Conv2d(c0, c1, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True))   # 16x16
        self.b3 = nn.Sequential(_sn(nn.Conv2d(c1, c2, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True))   # 8x8
        self.b4 = nn.Sequential(_sn(nn.Conv2d(c2, c3, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True))   # 4x4
        self.b5 = nn.Sequential(_sn(nn.Conv2d(c3, c3, 3, 1, 1)), nn.LeakyReLU(0.2, inplace=True))   # 4x4

        # Multi-scale patch heads + class projection
        self.patch8 = _sn(nn.Conv2d(c2, 1, 3, 1, 1))
        self.patch4 = _sn(nn.Conv2d(c3, 1, 3, 1, 1))
        self.cls_proj = _sn(nn.Embedding(num_classes, c3))
        self.aux_coat = _sn(nn.Linear(c3, 5))

    def forward(self, x: torch.Tensor, y: torch.Tensor, return_coat: bool = False, return_feats: bool = False):
        h1 = self.b1(x)
        h2 = self.b2(h1)
        h3 = self.b3(h2)  # [B, c2, 8, 8]
        h4 = self.b5(self.b4(h3))  # [B, c3, 4, 4]

        # Spatial patch logits (averaged per image for hinge loss, preserving spatial gradients!)
        p8 = self.patch8(h3)  # [B, 1, 8, 8]
        p4 = self.patch4(h4)  # [B, 1, 4, 4]
        feat = h4.mean(dim=(2, 3))  # [B, c3]
        cond = (feat * self.cls_proj(y)).sum(dim=-1) / (feat.shape[-1] ** 0.5)

        # Combine 8x8 local detail + 4x4 face structure + class projection
        out = 0.35 * p8.mean(dim=(1, 2, 3)) + 0.65 * p4.mean(dim=(1, 2, 3)) + 0.5 * cond
        if return_feats:
            return out, self.aux_coat(feat), (h1, h2, h3, h4)
        if return_coat:
            return out, self.aux_coat(feat)
        return out


class CatEncoder64(nn.Module):
    """Training-only 64x64 -> (mu, logvar) encoder in R^z_dim for VAE-GAN warmstart.
    Never exported to SNES ROM (zero bytes, zero MACs on hardware).
    """

    def __init__(self, z_dim: int = 32, num_classes: int = 7, ch: Sequence[int] = (48, 96, 128, 192)):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(3, ch[0], 4, 2, 1), nn.SiLU(inplace=True),       # 32
            nn.Conv2d(ch[0], ch[1], 4, 2, 1), nn.GroupNorm(8, ch[1]), nn.SiLU(inplace=True),  # 16
            nn.Conv2d(ch[1], ch[2], 4, 2, 1), nn.GroupNorm(8, ch[2]), nn.SiLU(inplace=True),  # 8
            nn.Conv2d(ch[2], ch[3], 4, 2, 1), nn.GroupNorm(8, ch[3]), nn.SiLU(inplace=True),  # 4
        )
        self.cls_emb = nn.Embedding(num_classes, ch[3])
        self.fc_mu = nn.Linear(ch[3] * 4 * 4 + ch[3], z_dim)
        self.fc_logvar = nn.Linear(ch[3] * 4 * 4 + ch[3], z_dim)

    def forward(self, x: torch.Tensor, y: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        h = self.net(x).flatten(1)
        h = torch.cat([h, self.cls_emb(y)], dim=1)
        mu = self.fc_mu(h).clamp(-4.0, 4.0)
        logvar = self.fc_logvar(h).clamp(-6.0, 2.0)
        return mu, logvar


def rpgan_d_loss(real_logits: torch.Tensor, fake_logits: torch.Tensor) -> torch.Tensor:
    return F.softplus(-(real_logits - fake_logits)).mean()


def rpgan_g_loss(real_logits: torch.Tensor, fake_logits: torch.Tensor) -> torch.Tensor:
    return F.softplus(-(fake_logits - real_logits.detach())).mean()


def zero_centered_gp(logits: torch.Tensor, inputs: torch.Tensor) -> torch.Tensor:
    (grads,) = torch.autograd.grad(
        outputs=logits.sum(), inputs=inputs, create_graph=True, retain_graph=True, only_inputs=True
    )
    return grads.pow(2).flatten(1).sum(dim=1).mean()


def ada_diff_augment(x: torch.Tensor, p: float = 0.5) -> torch.Tensor:
    """Differentiable ADA augmentation (hflip + mild color/contrast/sat + small shift)."""
    if p <= 0.0:
        return x
    b = x.shape[0]
    dev = x.device
    # Horizontal flip
    m_flip = torch.rand((b, 1, 1, 1), device=dev) < (0.5 * p)
    out = torch.where(m_flip, torch.flip(x, dims=[3]), x)
    # Color/brightness/saturation jitter
    m_col = (torch.rand((b, 1, 1, 1), device=dev) < p).float()
    gain = 1.0 + m_col * (torch.rand((b, 1, 1, 1), device=dev) * 0.24 - 0.12)
    bias = m_col * (torch.rand((b, 1, 1, 1), device=dev) * 0.16 - 0.08)
    out = out * gain + bias
    mean_rgb = out.mean(dim=1, keepdim=True)
    sat = 1.0 + m_col * (torch.rand((b, 1, 1, 1), device=dev) * 0.30 - 0.15)
    return (mean_rgb + sat * (out - mean_rgb)).clamp(-1.0, 1.0)
