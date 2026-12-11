"""2024 MinGRU + Multi-Tile ReLU FFN State-Space LM (VSSM v2 & v3) + Transformer Teacher.

Supports:
  - VSSM v2: INT8 emb, 1.58-bit ternary layers (n_ffn=1), 1.58-bit ternary lm_head
  - VSSM v3: INT4 LUT emb, 1.58-bit ternary layers (n_ffn=2..3), INT4 sign-mag lm_head (with x>>1 pre-shift)
  - FP32 / INT8 / Ternary ablation modes
  - Fast FP32 Causal Transformer Teacher for Exp 3 Knowledge Distillation
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

ACT_SCALE = 127.0       # Q0.7 activations & hidden state in [-127, 127]
HALF_ACT_SCALE = 63.5   # x >> 1 pre-shifted input to INT4 lm_head in [-64, 63]
GATE_SCALE = 32.0       # Q2.5 pre-sigmoid / pre-tanh in [-127, 127] -> [-3.97, +3.97]
LOGIT_SCALE = 16.0      # Q3.4 logits in [-127, 127] -> [-7.94, +7.94]

# Default 16-level symmetric-zero INT4 embedding LUT (int8 values in [-127..127])
# Covers [-105/127..+120/127] at fine 15/127 resolution with exact 0 at index 7.
DEFAULT_EMB_LUT_I8 = [-105, -90, -75, -60, -45, -30, -15, 0, 15, 30, 45, 60, 75, 90, 105, 120]


@dataclass
class SSMConfig:
    n_layers: int = 3
    d_model: int = 64
    d_ff: int = 48
    n_ffn: int = 2
    vocab_size: int = 448
    tok_bytes: int = 6
    top_k: int = 12
    quant_mode: str = "ternary"   # "fp32", "int8", "ternary"
    int4_emb: bool = True
    int4_lm_head: bool = True
    learn_emb_lut: bool = False
    lsq_step: bool = False
    use_trunc_act: bool = False

    @property
    def state_bytes(self) -> int:
        return self.n_layers * self.d_model

    @property
    def bank1_bytes(self) -> int:
        b1_layers = min(2, self.n_layers)
        return 16 + (b1_layers + 1) * self.d_model + self.d_ff

    @property
    def ver(self) -> int:
        return 3 if (self.int4_emb or self.int4_lm_head or self.n_ffn > 1 or self.vocab_size > 255) else 2


def _ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def _ste_trunc(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.trunc(x) - x).detach()


def _grad_scale(x: torch.Tensor, scale: float) -> torch.Tensor:
    return x * scale + (x - x * scale).detach()


def fake_quant_signed(x: torch.Tensor, scale: float, max_int: int = 127) -> torch.Tensor:
    q = _ste_round(torch.clamp(x * scale, -max_int, max_int))
    return q / scale


def fake_quant_arith_rshift1(x: torch.Tensor) -> torch.Tensor:
    """Differentiable STE model of two's-complement arithmetic right shift by 1 (x_i8 >> 1)."""
    x_i = torch.round(torch.clamp(x * ACT_SCALE, -127.0, 127.0))
    x_s7 = torch.floor(x_i / 2.0)  # matches exact two's complement >> 1 for signed ints!
    y = x_s7 / HALF_ACT_SCALE
    return x + (y - x).detach()


def quantize_scale_shift(int_scale: float) -> Tuple[int, int]:
    """Encode positive int_scale <= 0.996 as (scale_u8 in 1..255, shift_u8 in 8..15)."""
    s = max(1e-6, min(float(int_scale), 255.0 / 256.0))
    best_err = float("inf")
    best_pair = (1, 15)
    for shift in range(8, 16):
        scaled = round(s * (1 << shift))
        if 1 <= scaled <= 255:
            approx = scaled / float(1 << shift)
            err = abs(approx - s)
            if err < best_err:
                best_err = err
                best_pair = (scaled, shift)
    return best_pair


class QuantLinear(nn.Module):
    """Linear layer supporting FP32, INT8, BitNet b1.58 ternary, and INT4 sign-magnitude."""

    def __init__(
        self,
        in_features: int,
        out_features: int,
        in_scale: float,
        out_scale: float,
        quant_mode: str = "ternary",
        lsq_step: bool = False,
        use_trunc_act: bool = False,
    ):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.in_scale = in_scale
        self.out_scale = out_scale
        self.quant_mode = quant_mode  # "fp32", "int8", "ternary", "int4"
        self.lsq_step = lsq_step
        self.use_trunc_act = use_trunc_act
        self.q_blend: float = 1.0

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

        if lsq_step:
            with torch.no_grad():
                w_mean = float(self.weight.abs().mean().item())
                init_s = (w_mean * 2.5 / 7.0) if quant_mode == "int4" else max(w_mean, 1e-3)
                max_s = (255.0 / 256.0) * (in_scale / out_scale)
                init_s = max(1e-4, min(init_s, max_s * 0.9))
            self.log_alpha = nn.Parameter(torch.tensor(math.log(init_s)))
        else:
            init_scale_mult = 2.0 if out_scale == LOGIT_SCALE else 1.0
            self.log_alpha = nn.Parameter(torch.tensor(math.log(init_scale_mult)))

    @torch.no_grad()
    def init_lsq_step_from_weights(self) -> None:
        """1D MSE-optimal step search to initialize LSQ step after FP32 warmup."""
        if not self.lsq_step or self.quant_mode not in ("ternary", "int4"):
            return
        qmax = 7.0 if self.quant_mode == "int4" else 1.0
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        w = self.weight.detach().float()
        w_abs_max = float(w.abs().max().clamp(min=1e-4).item())
        w_abs_mean = float(w.abs().mean().clamp(min=1e-4).item())
        lo = max(1e-5, (w_abs_mean / qmax) * 0.25)
        hi = min(max_step, (w_abs_max / qmax) * 1.5)
        if hi <= lo:
            best_s = min(max_step, lo)
        else:
            cands = torch.exp(torch.linspace(math.log(lo), math.log(hi), 80, device=w.device))
            best_err = float("inf")
            best_s = float(cands[0].item())
            for s in cands:
                wq = torch.round(torch.clamp(w / s, -qmax, qmax)) * s
                err = float(((w - wq) ** 2).mean().item())
                if err < best_err:
                    best_err = err
                    best_s = float(s.item())
        self.log_alpha.fill_(math.log(max(1e-5, min(best_s, max_step))))

    def _hw_snap_step(self, eff_step: torch.Tensor) -> torch.Tensor:
        int_scale = (self.out_scale / self.in_scale) * eff_step.detach()
        shift = torch.clamp(torch.floor(torch.log2(255.0 / int_scale.clamp(min=1e-6))), 8.0, 15.0)
        pow2 = torch.pow(2.0, shift)
        scale_u8 = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
        hw_step_val = (scale_u8 / pow2) * (self.in_scale / self.out_scale)
        return eff_step + (hw_step_val - eff_step.detach())

    def _quant_weight_and_scale(self) -> torch.Tensor:
        if self.quant_mode == "fp32":
            return self.weight

        if self.quant_mode == "int8":
            max_abs = self.weight.detach().abs().max().clamp(min=1e-5)
            w_q = _ste_round(torch.clamp(self.weight / max_abs * 127.0, -127.0, 127.0))
            return w_q * (max_abs / 127.0)

        if self.lsq_step and self.quant_mode in ("int4", "ternary"):
            qmax = 7.0 if self.quant_mode == "int4" else 1.0
            max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
            raw_step = torch.exp(self.log_alpha.clamp(-10.0, 2.0)).clamp(min=1e-5, max=max_step)
            gs = 1.0 / math.sqrt(self.weight.numel() * qmax)
            step = _grad_scale(raw_step, gs)
            hw_step = self._hw_snap_step(step)
            w_scaled = self.weight / hw_step
            w_q = _ste_round(torch.clamp(w_scaled, -qmax, qmax))
            return w_q * hw_step

        if self.quant_mode == "int4":
            # Sign-magnitude INT4: w4 in {-7..+7}, real_w = w4 * step
            # On hardware: int_scale = (out_scale / in_scale) * step <= 255/256
            max_abs = (self.weight.detach().abs().mean() * 3.0).clamp(min=1e-4)
            step_base = max_abs / 7.0
            w_scaled = self.weight / step_base
            w_q = _ste_round(torch.clamp(w_scaled, -7.0, 7.0))

            max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
            alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
            eff_step = (step_base * alpha).clamp(min=1e-5, max=max_step)
            hw_step = self._hw_snap_step(eff_step)

            w_ste = w_scaled + (w_q - w_scaled).detach()
            return w_ste * hw_step

        # BitNet b1.58 ternary quantization: {-1, 0, +1} * alpha * gamma
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = _ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        hw_gamma = self._hw_snap_step(eff_gamma)

        w_tern_ste = w_scaled + (w_q - w_scaled).detach()
        return w_tern_ste * hw_gamma

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if self.quant_mode == "fp32" or self.q_blend <= 0.0:
            return F.linear(x, self.weight, self.bias)
        w_q = self._quant_weight_and_scale()
        if self.q_blend < 1.0:
            w = (1.0 - self.q_blend) * self.weight + self.q_blend * w_q
            b_q = fake_quant_signed(self.bias, self.out_scale, 127)
            b = (1.0 - self.q_blend) * self.bias + self.q_blend * b_q
            dot = F.linear(x, w, None)
            if self.use_trunc_act:
                dot_q = _ste_trunc(dot * self.out_scale) / self.out_scale
                dot = (1.0 - self.q_blend) * dot + self.q_blend * dot_q
            y = dot + b
            y_q = fake_quant_signed(y, self.out_scale, 127)
            return (1.0 - self.q_blend) * y + self.q_blend * y_q
        b_q = fake_quant_signed(self.bias, self.out_scale, 127)
        if self.use_trunc_act:
            dot = F.linear(x, w_q, None)
            dot_q = _ste_trunc(dot * self.out_scale) / self.out_scale
            y = dot_q + b_q
            return fake_quant_signed(y, self.out_scale, 127)
        y = F.linear(x, w_q, b_q)
        return fake_quant_signed(y, self.out_scale, 127)

    @torch.no_grad()
    def export_ternary(self) -> Tuple[torch.Tensor, torch.Tensor, int, int]:
        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        if self.lsq_step:
            eff_gamma = torch.exp(self.log_alpha.clamp(-10.0, 2.0)).clamp(min=1e-5, max=max_gamma)
            int_scale = float((self.out_scale / self.in_scale) * eff_gamma.item())
            scale_u8, shift_u8 = quantize_scale_shift(int_scale)
            hw_step = (scale_u8 / float(1 << shift_u8)) * (self.in_scale / self.out_scale)
            w_tern = torch.round(torch.clamp(self.weight / hw_step, -1.0, 1.0)).to(torch.int8)
        else:
            gamma_base = self.weight.abs().mean().clamp(min=1e-4)
            w_tern = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8)
            alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
            eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
            int_scale = float((self.out_scale / self.in_scale) * eff_gamma.item())
            scale_u8, shift_u8 = quantize_scale_shift(int_scale)
        b_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8)
        return w_tern.cpu(), b_i8.cpu(), scale_u8, shift_u8

    @torch.no_grad()
    def export_int4(self) -> Tuple[torch.Tensor, torch.Tensor, int, int]:
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        if self.lsq_step:
            eff_step = torch.exp(self.log_alpha.clamp(-10.0, 2.0)).clamp(min=1e-5, max=max_step)
            int_scale = float((self.out_scale / self.in_scale) * eff_step.item())
            scale_u8, shift_u8 = quantize_scale_shift(int_scale)
            hw_step = (scale_u8 / float(1 << shift_u8)) * (self.in_scale / self.out_scale)
            w_i4 = torch.round(torch.clamp(self.weight / hw_step, -7.0, 7.0)).to(torch.int8)
        else:
            max_abs = (self.weight.abs().mean() * 3.0).clamp(min=1e-4)
            step_base = max_abs / 7.0
            w_i4 = torch.round(torch.clamp(self.weight / step_base, -7.0, 7.0)).to(torch.int8)
            alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
            eff_step = (step_base * alpha).clamp(min=1e-5, max=max_step)
            int_scale = float((self.out_scale / self.in_scale) * eff_step.item())
            scale_u8, shift_u8 = quantize_scale_shift(int_scale)
        b_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8)
        return w_i4.cpu(), b_i8.cpu(), scale_u8, shift_u8


class MinGRUBlock(nn.Module):
    """Single MinGRU + n_ffn sequential 48-wide ReLU FFN tiles."""

    def __init__(
        self,
        d_model: int,
        d_ff: int,
        n_ffn: int = 2,
        quant_mode: str = "ternary",
        lsq_step: bool = False,
        use_trunc_act: bool = False,
    ):
        super().__init__()
        self.d_model = d_model
        self.d_ff = d_ff
        self.n_ffn = n_ffn
        self.quant_mode = quant_mode
        self.q_blend: float = 1.0

        self.w_z = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode, lsq_step, use_trunc_act)
        self.w_h = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode, lsq_step, use_trunc_act)
        self.w_o = QuantLinear(d_model, d_model, ACT_SCALE, ACT_SCALE, quant_mode, lsq_step, use_trunc_act)

        self.ffn_ups = nn.ModuleList(
            [QuantLinear(d_model, d_ff, ACT_SCALE, ACT_SCALE, quant_mode, lsq_step, use_trunc_act) for _ in range(n_ffn)]
        )
        self.ffn_dns = nn.ModuleList(
            [QuantLinear(d_ff, d_model, ACT_SCALE, ACT_SCALE, quant_mode, lsq_step, use_trunc_act) for _ in range(n_ffn)]
        )

        with torch.no_grad():
            self.w_z.bias.copy_(torch.linspace(-3.0, -0.2, d_model))

    def _fq(self, x: torch.Tensor) -> torch.Tensor:
        if self.quant_mode == "fp32" or self.q_blend <= 0.0:
            return x
        xq = fake_quant_signed(x, ACT_SCALE, 127)
        return xq if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * xq

    def forward(
        self,
        x_seq: torch.Tensor,
        h_init: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        B, T, D = x_seq.shape
        pre_z = self.w_z(x_seq)
        pre_h = self.w_h(x_seq)

        z = torch.sigmoid(pre_z)
        ht = torch.tanh(pre_h)
        if self.quant_mode != "fp32" and self.q_blend > 0.0:
            z_q = _ste_round(z * 255.0) / 255.0
            z = z_q if self.q_blend >= 1.0 else (1.0 - self.q_blend) * z + self.q_blend * z_q
            ht = self._fq(ht)

        h = torch.zeros(B, D, device=x_seq.device, dtype=x_seq.dtype) if h_init is None else h_init
        h_list = []
        for t in range(T):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h = (1.0 - zt) * h + zt * htt
            if self.quant_mode != "fp32" and self.q_blend > 0.0:
                h = self._fq(h)
            h_list.append(h)
        h_seq = torch.stack(h_list, dim=1)

        delta_o = self.w_o(h_seq)
        x = self._fq(x_seq + delta_o)

        for w_up, w_dn in zip(self.ffn_ups, self.ffn_dns):
            ff_h = F.relu(w_up(x))
            x = self._fq(x + w_dn(ff_h))

        return x, h


class VMUMinGRULM(nn.Module):
    """Complete VMU 512-byte MinGRU Language Model (VSSM v2 & v3)."""

    def __init__(self, cfg: SSMConfig):
        super().__init__()
        self.cfg = cfg
        self.q_blend: float = 1.0
        self.emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)

        if cfg.learn_emb_lut:
            init_lut = [-127, -106, -88, -71, -55, -39, -24, -8, 8, 24, 39, 55, 71, 88, 106, 127]
            self.emb_lut = nn.Parameter(torch.tensor([v / ACT_SCALE for v in init_lut], dtype=torch.float32))
        else:
            lut_real = torch.tensor([v / ACT_SCALE for v in DEFAULT_EMB_LUT_I8], dtype=torch.float32)
            self.register_buffer("emb_lut_real", lut_real)

        self.layers = nn.ModuleList(
            [
                MinGRUBlock(
                    cfg.d_model, cfg.d_ff, cfg.n_ffn, cfg.quant_mode,
                    lsq_step=cfg.lsq_step, use_trunc_act=cfg.use_trunc_act,
                )
                for _ in range(cfg.n_layers)
            ]
        )
        lm_mode = "fp32" if cfg.quant_mode == "fp32" else ("int4" if cfg.int4_lm_head else cfg.quant_mode)
        lm_in_scale = HALF_ACT_SCALE if (cfg.int4_lm_head and cfg.quant_mode != "fp32") else ACT_SCALE
        self.lm_head = QuantLinear(
            cfg.d_model, cfg.vocab_size, lm_in_scale, LOGIT_SCALE, lm_mode,
            lsq_step=cfg.lsq_step, use_trunc_act=cfg.use_trunc_act,
        )

    def set_q_blend(self, blend: float) -> None:
        blend = float(max(0.0, min(1.0, blend)))
        self.q_blend = blend
        for m in self.modules():
            if m is not self and hasattr(m, "q_blend"):
                m.q_blend = blend

    @torch.no_grad()
    def init_qat_from_fp32(self) -> None:
        """Initialize learned EMB_LUT (via 1D Lloyd-Max k-means) and LSQ steps from warmed-up FP32 weights."""
        if self.cfg.learn_emb_lut and self.cfg.int4_emb:
            w = torch.clamp(self.emb.weight.detach().float(), -1.0, 1.0).reshape(-1)
            qs = torch.linspace(0.02, 0.98, 16, device=w.device)
            centroids = torch.quantile(w, qs)
            for _ in range(15):
                idx = (w.unsqueeze(-1) - centroids).abs().argmin(dim=-1)
                new_c = centroids.clone()
                for k in range(16):
                    mask = idx == k
                    if mask.any():
                        new_c[k] = w[mask].mean()
                centroids = new_c
            centroids, _ = torch.sort(centroids)
            centroids = torch.round(torch.clamp(centroids * ACT_SCALE, -127.0, 127.0)) / ACT_SCALE
            self.emb_lut.copy_(centroids)
        for m in self.modules():
            if isinstance(m, QuantLinear):
                m.init_lsq_step_from_weights()

    def _quant_emb(self, x: torch.Tensor) -> torch.Tensor:
        if self.cfg.quant_mode == "fp32" or self.q_blend <= 0.0:
            return x
        if not self.cfg.int4_emb:
            xq = fake_quant_signed(x, ACT_SCALE, 127)
            return xq if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * xq
        if self.cfg.learn_emb_lut:
            lut_q = fake_quant_signed(self.emb_lut, ACT_SCALE, 127)
            idx = (x.detach().unsqueeze(-1) - lut_q.detach()).abs().argmin(dim=-1)
            q = lut_q[idx]
            # STE to x AND direct centroid gradient to lut_q
            y = x + (q - x.detach())
            return y if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * y
        # Nearest-neighbor STE onto 16-level INT4 EMB_LUT (step = 15/127, [-105..120]/127)
        step = 15.0 / ACT_SCALE
        idx = torch.clamp(torch.round(x / step) + 7.0, 0.0, 15.0)
        q = (idx - 7.0) * step
        y = x + (q - x).detach()
        return y if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * y

    @torch.no_grad()
    def export_emb_int4(self) -> Tuple[List[int], torch.Tensor]:
        """Export EMB_LUT[16] (int8) and V x D nibble indices (0..15)."""
        w = self.emb.weight.detach().cpu().float()
        if self.cfg.learn_emb_lut:
            lut_i8_t = torch.round(torch.clamp(self.emb_lut.detach().cpu().float() * ACT_SCALE, -127.0, 127.0))
            lut_i8 = [int(v) for v in lut_i8_t.tolist()]
            lut_real = lut_i8_t / ACT_SCALE
            idx = (w.unsqueeze(-1) - lut_real).abs().argmin(dim=-1).to(torch.uint8)
            return lut_i8, idx
        step = 15.0 / ACT_SCALE
        idx = torch.clamp(torch.round(w / step) + 7.0, 0.0, 15.0).to(torch.uint8)
        return list(DEFAULT_EMB_LUT_I8), idx

    def forward(
        self,
        input_ids: torch.Tensor,
        h_init: Optional[List[torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, List[torch.Tensor]]:
        x = self._quant_emb(self.emb(input_ids))

        h_out = []
        for idx, layer in enumerate(self.layers):
            hi = None if h_init is None else h_init[idx]
            x, hl = layer(x, hi)
            h_out.append(hl)

        if self.cfg.int4_lm_head and self.cfg.quant_mode != "fp32" and self.q_blend > 0.0:
            x_s7 = fake_quant_arith_rshift1(x)
            x = x_s7 if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * x_s7
        logits = self.lm_head(x)
        return logits, h_out

    def count_params(self) -> Dict[str, int]:
        emb_p = self.cfg.vocab_size * self.cfg.d_model
        tern_p = 0
        lm_p = self.lm_head.weight.numel()
        bias_p = self.lm_head.bias.numel()
        for layer in self.layers:
            for lin in (layer.w_z, layer.w_h, layer.w_o, *layer.ffn_ups, *layer.ffn_dns):
                tern_p += lin.weight.numel()
                bias_p += lin.bias.numel()
        return {
            "embedding_params": emb_p,
            "ternary_weights": tern_p if self.cfg.int4_lm_head else tern_p + lm_p,
            "int4_lm_weights": lm_p if self.cfg.int4_lm_head else 0,
            "biases": bias_p,
            "total_params": emb_p + tern_p + lm_p + bias_p,
        }


class RedditTransformerTeacher(nn.Module):
    """Fast FP32 Causal Transformer Teacher (~8.5M params) for Exp 3 Knowledge Distillation."""

    def __init__(
        self,
        vocab_size: int = 448,
        d_model: int = 384,
        n_layers: int = 5,
        n_heads: int = 6,
        d_ff: int = 1536,
        max_len: int = 64,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.vocab_size = vocab_size
        self.max_len = max_len
        self.tok_emb = nn.Embedding(vocab_size, d_model)
        self.pos_emb = nn.Embedding(max_len, d_model)
        self.drop = nn.Dropout(dropout)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=d_ff,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.blocks = nn.TransformerEncoder(enc_layer, num_layers=n_layers, enable_nested_tensor=False)
        self.ln_f = nn.LayerNorm(d_model)
        self.lm_head = nn.Linear(d_model, vocab_size, bias=False)
        self.lm_head.weight = self.tok_emb.weight  # weight tying

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        B, T = input_ids.shape
        pos = torch.arange(T, device=input_ids.device).unsqueeze(0)
        x = self.drop(self.tok_emb(input_ids) + self.pos_emb(pos))
        mask = nn.Transformer.generate_square_subsequent_mask(T, device=input_ids.device)
        x = self.blocks(x, mask=mask, is_causal=True)
        return self.lm_head(self.ln_f(x))
