"""Turbo Fast ~4-5s SNES SuperFX (GSU-2) 64x64 Persian Cat Generator (`PCFT` v1).

Hybrid Depthwise-Separable + StyleConvNeXt + 2x2 Pixel-Shuffle architecture with an
instant 16x16 coarse preview head (~0.7s on 21.47 MHz GSU-2) followed by 16 silky
horizontal sharpening strips into full 64x64 Mode 3 (~4.2-4.6s total!).

Key hardware-aligned properties:
  - 4 stages (4 -> 8 -> 16 -> 32 -> 2x2 Pixel-Shuffle -> 64):
      ch  = (64, 32, 32, 32)  (ONLY 32 & 64 -> pure bit-shift ChannelRMSNorm!)
      mid = (0,  0,  0,  32)  (mid==0: DS AdaResBlock; mid>0: StyleConvNeXtBlock)
      blk = (2,  2,  1,  1)   (6 blocks total, ~0.82M preview / ~3.87M total MACs)
  - Instant 16x16 preview head (`to_rgb_16`) branches right off Stage 2 before `up_proj[3]`.
  - Stage 3 (32x32) outputs 12 subpixel channels in `[TL_RGB, TR_RGB, BL_RGB, BR_RGB]`
    order (`c12 = (dy * 2 + dx) * 3 + ch`), unpacking cleanly to 64x64x3 with ZERO
    duplicate PW/norm work across 16 horizontal strips!
  - All activations quantized in Q2.5 signed int8 (1.0 = 32, [-4.0, +3.96875]).
  - All weights per-output-channel symmetric signed int8 ([-127, +127]).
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


class DSAdaResBlock(nn.Module):
    """Lightweight Depthwise-Separable AdaResBlock (`mid == 0`):
      h = dw_conv(x)
      h = (1 + scale) * RMSNorm(h) * gamma + shift
      h = pw_out(SiLU(h))
      out = x + h
    Half the MACs of ConvNeXt — ideal for blazing-fast 4x4/8x8/16x16 (~0.7s preview!).
    """

    def __init__(self, c: int, w_dim: int = 64):
        super().__init__()
        self.c = c
        self.mid = 0
        self.dw_conv = QConv2d(c, c, kernel_size=3, padding=1, groups=c, bias=True)
        self.norm = ChannelRMSNorm2D(c)
        self.ada_proj = QLinear(w_dim, 2 * c, bias=True)
        self.pw_out = QConv2d(c, c, kernel_size=1, padding=0, bias=True)
        self.qat = False

        nn.init.normal_(self.ada_proj.weight, std=0.25)
        nn.init.zeros_(self.ada_proj.bias)
        nn.init.normal_(self.pw_out.weight, std=0.14)
        nn.init.zeros_(self.pw_out.bias)

    def forward(self, x: torch.Tensor, w_silu: torch.Tensor) -> torch.Tensor:
        q = self.qat
        h = self.dw_conv(x)
        if q:
            h = fake_quant_q25(h)
        h = self.norm(h)
        ada = self.ada_proj(w_silu)
        if q:
            ada = fake_quant_q25(ada)
        shift, scale = ada.chunk(2, dim=1)
        h = (1.0 + scale[:, :, None, None]) * h + shift[:, :, None, None]
        if q:
            h = fake_quant_q25(h)
        h = F.silu(h)
        if q:
            h = fake_quant_q25(h)
        h = self.pw_out(h)
        if q:
            h = fake_quant_q25(h)
        out = x + h
        return fake_quant_q25(out) if q else soft_clamp_q25(out)


class StyleConvNeXtBlock(nn.Module):
    """Style-Modulated ConvNeXt residual block (`mid > 0`):
      h = dw_conv(x)
      h = (1 + scale) * RMSNorm(h) * gamma + shift
      h = pw2(SiLU(pw1(h)))
      out = x + h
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
        ada = self.ada_proj(w_silu)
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
        return fake_quant_q25(out) if q else soft_clamp_q25(out)


def unpack_ps12_to_rgb64(ps12: torch.Tensor) -> torch.Tensor:
    """Unpack (B, 12, H, W) in [TL_RGB, TR_RGB, BL_RGB, BR_RGB] order -> (B, 3, 2H, 2W).
    Exact match to c12 = (dy * 2 + dx) * 3 + ch in PCFT v1 SPEC.md!
    """
    b, c, h, w = ps12.shape
    assert c == 12
    return ps12.view(b, 2, 2, 3, h, w).permute(0, 3, 4, 1, 5, 2).reshape(b, 3, h * 2, w * 2)


class SNESFastCatGenerator(nn.Module):
    """Turbo Fast 64x64 Persian Cat Generator (`PCFT` v1) with instant 16x16 preview head."""

    def __init__(
        self,
        z_dim: int = 32,
        w_dim: int = 64,
        map_layers: int = 3,
        num_classes: int = 7,
        channels: Sequence[int] = (64, 32, 32, 32),
        mids: Sequence[int] = (0, 0, 0, 32),
        blk_counts: Sequence[int] = (2, 2, 1, 1),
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
        self.n_strips = 16
        self.qat = False
        assert self.n_stages == 4, "Expected 4 stages: 4->8->16->32 (+ 2x2 PixelShuffle -> 64)"

        self.register_buffer("w_avg", torch.zeros(w_dim))

        # Mapping MLP + coat class embedding
        self.class_emb = nn.Embedding(num_classes, w_dim)
        nn.init.normal_(self.class_emb.weight, std=0.8)
        self.map_fcs = nn.ModuleList()
        for i in range(map_layers):
            ic = z_dim if i == 0 else w_dim
            fc = QLinear(ic, w_dim, bias=True)
            nn.init.normal_(fc.weight, std=math.sqrt(2.0 / ic))
            nn.init.zeros_(fc.bias)
            self.map_fcs.append(fc)

        # Learned 4x4 seed
        self.const_4x4 = nn.Parameter(torch.randn(1, self.channels[0], 4, 4) * 0.12)

        # 4 stages (4 -> 8 -> 16 -> 32)
        self.up_projs = nn.ModuleList()
        self.stages = nn.ModuleList()
        for s in range(self.n_stages):
            if s > 0:
                self.up_projs.append(QConv2d(self.channels[s - 1], self.channels[s], kernel_size=1, bias=True))
            else:
                self.up_projs.append(nn.Identity())
            blks = []
            for _ in range(self.blk_counts[s]):
                if self.mids[s] == 0:
                    blks.append(DSAdaResBlock(self.channels[s], w_dim=w_dim))
                else:
                    blks.append(StyleConvNeXtBlock(self.channels[s], self.mids[s], w_dim=w_dim))
            self.stages.append(nn.ModuleList(blks))

        # Instant 16x16 coarse preview head (branches right off Stage 2 output)
        self.prev_norm = ChannelRMSNorm2D(self.channels[2])
        self.to_rgb_16 = QConv2d(self.channels[2], 3, kernel_size=1, padding=0, bias=True)
        nn.init.normal_(self.to_rgb_16.weight, std=0.06)
        nn.init.zeros_(self.to_rgb_16.bias)

        # Final 64x64 2x2 Pixel-Shuffle head at 32x32 (32 -> 12 = [TL,TR,BL,BR] RGB)
        self.out_norm = ChannelRMSNorm2D(self.channels[3])
        self.to_rgb_ps = QConv2d(self.channels[3], 12, kernel_size=1, padding=0, bias=True)
        nn.init.normal_(self.to_rgb_ps.weight, std=0.06)
        nn.init.zeros_(self.to_rgb_ps.bias)

    def set_qat(self, enabled: bool) -> None:
        self.qat = enabled
        for m in self.modules():
            if isinstance(m, (QConv2d, QLinear, DSAdaResBlock, StyleConvNeXtBlock)):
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

    def synthesize(self, w: torch.Tensor, return_preview: bool = False):
        q = self.qat
        b = w.shape[0]
        w_silu = F.silu(w)
        if q:
            w_silu = fake_quant_q25(w_silu)
        c4 = fake_quant_q25(self.const_4x4) if q else soft_clamp_q25(self.const_4x4)
        h = c4.expand(b, -1, -1, -1).contiguous()

        rgb16 = None
        for s in range(self.n_stages):
            if s > 0:
                h = self.up_projs[s](h)
                h = fake_quant_q25(h) if q else soft_clamp_q25(h)
                h = F.interpolate(h, scale_factor=2, mode="bilinear", align_corners=False)
                if q:
                    h = fake_quant_q25(h)
            for blk in self.stages[s]:
                h = blk(h, w_silu)
            if s == 2:
                # Instant 16x16 coarse preview head
                p = self.prev_norm(h)
                if q:
                    p = fake_quant_q25(p)
                p = F.silu(p)
                if q:
                    p = fake_quant_q25(p)
                rgb16 = self.to_rgb_16(p)
                if not self.training:
                    rgb16 = rgb16.clamp(-1.0, 1.0)

        h = self.out_norm(h)
        if q:
            h = fake_quant_q25(h)
        h = F.silu(h)
        if q:
            h = fake_quant_q25(h)
        ps12 = self.to_rgb_ps(h)
        rgb64 = unpack_ps12_to_rgb64(ps12)
        if not self.training:
            rgb64 = rgb64.clamp(-1.0, 1.0)

        if return_preview:
            return rgb64, rgb16
        return rgb64

    def forward(
        self,
        z: torch.Tensor,
        y: torch.Tensor,
        trunc_psi: float = 1.0,
        update_w_avg: bool = False,
        return_preview: bool = False,
    ):
        w = self.map_latent(z, y, trunc_psi=trunc_psi, update_w_avg=update_w_avg)
        return self.synthesize(w, return_preview=return_preview)


# ---- Training-only helper networks (never exported to SNES ROM!) ----

def _sn(module: nn.Module) -> nn.Module:
    return nn.utils.spectral_norm(module)


class CatEncoder64(nn.Module):
    """Training-only coat-agnostic 64x64 -> (mu, logvar) encoder in R^z_dim.
    Deliberately does NOT receive coat label y (or drops it) so z captures pose/face/fur
    geometry while coat_id cleanly controls coat color across WHITE/GINGER/SILVER/BLACK/CALICO!
    """

    def __init__(self, z_dim: int = 32, ch: Sequence[int] = (48, 96, 128, 192)):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(3, ch[0], 4, 2, 1), nn.SiLU(inplace=True),                             # 32
            nn.Conv2d(ch[0], ch[1], 4, 2, 1), nn.GroupNorm(8, ch[1]), nn.SiLU(inplace=True), # 16
            nn.Conv2d(ch[1], ch[2], 4, 2, 1), nn.GroupNorm(8, ch[2]), nn.SiLU(inplace=True), # 8
            nn.Conv2d(ch[2], ch[3], 4, 2, 1), nn.GroupNorm(8, ch[3]), nn.SiLU(inplace=True), # 4
        )
        self.fc_mu = nn.Linear(ch[3] * 4 * 4, z_dim)
        self.fc_logvar = nn.Linear(ch[3] * 4 * 4, z_dim)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        h = self.net(x).flatten(1)
        mu = self.fc_mu(h).clamp(-4.0, 4.0)
        logvar = self.fc_logvar(h).clamp(-6.0, 2.0)
        return mu, logvar


class FastR3GANDiscriminator64(nn.Module):
    """Training-only Spectral-Normalized Multi-Scale Patch + Coat Classifier Discriminator.
    Sharpens fur texture & round Persian eyes and enforces crisp 6-coat conditioning!
    """

    def __init__(self, num_classes: int = 7, channels: Sequence[int] = (64, 128, 192, 256)):
        super().__init__()
        c0, c1, c2, c3 = channels[:4]
        self.b1 = nn.Sequential(_sn(nn.Conv2d(3, c0, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True))  # 32
        self.b2 = nn.Sequential(_sn(nn.Conv2d(c0, c1, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True)) # 16
        self.b3 = nn.Sequential(_sn(nn.Conv2d(c1, c2, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True)) # 8
        self.b4 = nn.Sequential(_sn(nn.Conv2d(c2, c3, 4, 2, 1)), nn.LeakyReLU(0.2, inplace=True)) # 4
        self.b5 = nn.Sequential(_sn(nn.Conv2d(c3, c3, 3, 1, 1)), nn.LeakyReLU(0.2, inplace=True)) # 4

        self.patch16 = _sn(nn.Conv2d(c1, 1, 3, 1, 1))
        self.patch8 = _sn(nn.Conv2d(c2, 1, 3, 1, 1))
        self.patch4 = _sn(nn.Conv2d(c3, 1, 3, 1, 1))
        self.cls_proj = _sn(nn.Embedding(num_classes, c3))
        self.aux_coat = _sn(nn.Linear(c3, 5))  # 5 specific coats: 1..5 -> 0..4

    def forward(self, x: torch.Tensor, y: torch.Tensor):
        h1 = self.b1(x)
        h2 = self.b2(h1)  # 16x16
        h3 = self.b3(h2)  # 8x8
        h4 = self.b5(self.b4(h3))  # 4x4

        p16 = self.patch16(h2).mean(dim=(1, 2, 3))
        p8 = self.patch8(h3).mean(dim=(1, 2, 3))
        p4 = self.patch4(h4).mean(dim=(1, 2, 3))
        feat = h4.mean(dim=(2, 3))
        cond = (feat * self.cls_proj(y)).sum(dim=-1) / (feat.shape[-1] ** 0.5)

        logit = 0.20 * p16 + 0.35 * p8 + 0.45 * p4 + 0.45 * cond
        coat_logits = self.aux_coat(feat)
        return logit, coat_logits


def rpgan_d_loss(real_logits: torch.Tensor, fake_logits: torch.Tensor) -> torch.Tensor:
    return F.softplus(-(real_logits - fake_logits)).mean()


def rpgan_g_loss(real_logits: torch.Tensor, fake_logits: torch.Tensor) -> torch.Tensor:
    return F.softplus(-(fake_logits - real_logits.detach())).mean()
