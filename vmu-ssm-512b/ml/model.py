"""2024 MinGRU + ReLU FFN State-Space Language Model with BitNet b1.58 QAT.

Supports three quantization modes for systematic ablation:
  - "fp32":    Unquantized FP32 baseline (same MinGRU + ReLU FFN architecture).
  - "int8":    Symmetric INT8 weight + INT8 activation QAT (STE).
  - "ternary": BitNet b1.58 ({-1, 0, +1}) weights + exact VMU integer grid QAT.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127] -> [-3.97, +3.97]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127] -> [-7.94, +7.94]


@dataclass
class SSMConfig:
    n_layers: int = 3
    d_model: int = 64
    d_ff: int = 48
    vocab_size: int = 255
    tok_bytes: int = 6
    top_k: int = 12
    quant_mode: str = "ternary"  # "fp32", "int8", "ternary"

    @property
    def state_bytes(self) -> int:
        return self.n_layers * self.d_model

    @property
    def bank1_bytes(self) -> int:
        # Bank 1 holds 16B hot regs + up to 2*D hidden state + D x + D_ff tmp (h[2] lives in Bank 0)
        b1_layers = min(2, self.n_layers)
        return 16 + (b1_layers + 1) * self.d_model + self.d_ff


def _ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_signed(x: torch.Tensor, scale: float, max_int: int = 127) -> torch.Tensor:
    q = _ste_round(torch.clamp(x * scale, -max_int, max_int))
    return q / scale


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
    """Linear layer supporting FP32, INT8 QAT, and BitNet b1.58 ternary QAT."""

    def __init__(
        self,
        in_features: int,
        out_features: int,
        in_scale: float,
        out_scale: float,
        quant_mode: str = "ternary",
    ):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.in_scale = in_scale
        self.out_scale = out_scale
        self.quant_mode = quant_mode

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        # Learnable scale multiplier (folds into hardware scale_u8/shift_u8; zero extra ROM bytes!)
        init_scale_mult = 2.0 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_scale_mult)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_weight_and_scale(self) -> Tuple[torch.Tensor, float]:
        if self.quant_mode == "fp32":
            return self.weight, 1.0

        if self.quant_mode == "int8":
            max_abs = self.weight.detach().abs().max().clamp(min=1e-5)
            w_q = _ste_round(torch.clamp(self.weight / max_abs * 127.0, -127.0, 127.0))
            return w_q * (max_abs / 127.0), float(max_abs / 127.0)

        # BitNet b1.58 ternary quantization: {-1, 0, +1} * alpha * gamma
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = _ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        # Learnable effective scale (clamped to hardware scale_u8/shift_u8 range)
        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        # Quantize eff_gamma to exact (scale_u8, shift_u8) hardware grid on-device (ZERO .item() sync!)
        int_scale = (self.out_scale / self.in_scale) * eff_gamma.detach()
        shift = torch.clamp(torch.floor(torch.log2(255.0 / int_scale.clamp(min=1e-6))), 8.0, 15.0)
        pow2 = torch.pow(2.0, shift)
        scale_u8 = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
        hw_gamma_val = (scale_u8 / pow2) * (self.in_scale / self.out_scale)
        hw_gamma = eff_gamma + (hw_gamma_val - eff_gamma.detach())

        # STE on ternary weights + smooth gradient through hw_gamma (log_alpha)
        w_tern_ste = w_scaled + (w_q - w_scaled).detach()
        w_eff = w_tern_ste * hw_gamma
        return w_eff, 1.0

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w, _ = self._quant_weight_and_scale()
        if self.quant_mode == "fp32":
            return F.linear(x, w, self.bias)
        b_q = fake_quant_signed(self.bias, self.out_scale, 127)
        y = F.linear(x, w, b_q)
        return fake_quant_signed(y, self.out_scale, 127)

    @torch.no_grad()
    def export_ternary(self) -> Tuple[torch.Tensor, torch.Tensor, int, int]:
        """Export exact ternary weights {-1,0,+1}, int8 bias, scale_u8, shift_u8."""
        gamma_base = self.weight.abs().mean().clamp(min=1e-4)
        w_tern = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8)
        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        int_scale = float((self.out_scale / self.in_scale) * eff_gamma.item())
        scale_u8, shift_u8 = quantize_scale_shift(int_scale)
        b_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8)
        return w_tern.cpu(), b_i8.cpu(), scale_u8, shift_u8


class MinGRUBlock(nn.Module):
    """Single MinGRU + ReLU FFN block matching the VMU LC8670 execution order."""

    def __init__(self, d_model: int, d_ff: int, quant_mode: str = "ternary"):
        super().__init__()
        self.d_model = d_model
        self.d_ff = d_ff
        self.quant_mode = quant_mode

        self.w_z = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode)
        self.w_h = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode)
        self.w_o = QuantLinear(d_model, d_model, ACT_SCALE, ACT_SCALE, quant_mode)
        self.w_up = QuantLinear(d_model, d_ff, ACT_SCALE, ACT_SCALE, quant_mode)
        self.w_dn = QuantLinear(d_ff, d_model, ACT_SCALE, ACT_SCALE, quant_mode)

        # Multi-timescale SSM gate initialization (HiPPO/Mamba-inspired):
        # spans fast spelling/syntax channels (b_z ~ -0.2) to slow theme/line-count channels (b_z ~ -3.0)
        with torch.no_grad():
            self.w_z.bias.copy_(torch.linspace(-3.0, -0.2, d_model))

    def forward(
        self,
        x_seq: torch.Tensor,
        h_init: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """x_seq: [B, T, D] -> (out_seq: [B, T, D], h_last: [B, D])."""
        B, T, D = x_seq.shape
        pre_z = self.w_z(x_seq)  # [B, T, D] in Q2.5
        pre_h = self.w_h(x_seq)  # [B, T, D] in Q2.5

        z = torch.sigmoid(pre_z)
        ht = torch.tanh(pre_h)
        if self.quant_mode != "fp32":
            z = _ste_round(z * 255.0) / 255.0
            ht = fake_quant_signed(ht, ACT_SCALE, 127)

        h = torch.zeros(B, D, device=x_seq.device, dtype=x_seq.dtype) if h_init is None else h_init
        h_list = []
        for t in range(T):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h = (1.0 - zt) * h + zt * htt
            if self.quant_mode != "fp32":
                h = fake_quant_signed(h, ACT_SCALE, 127)
            h_list.append(h)
        h_seq = torch.stack(h_list, dim=1)  # [B, T, D]

        # Output projection + residual
        delta_o = self.w_o(h_seq)
        x_mid = x_seq + delta_o
        if self.quant_mode != "fp32":
            x_mid = fake_quant_signed(x_mid, ACT_SCALE, 127)

        # ReLU FFN + residual
        ff_h = F.relu(self.w_up(x_mid))
        delta_ff = self.w_dn(ff_h)
        x_out = x_mid + delta_ff
        if self.quant_mode != "fp32":
            x_out = fake_quant_signed(x_out, ACT_SCALE, 127)

        return x_out, h


class VMUMinGRULM(nn.Module):
    """Complete VMU 512-byte MinGRU Language Model."""

    def __init__(self, cfg: SSMConfig):
        super().__init__()
        self.cfg = cfg
        self.emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)

        self.layers = nn.ModuleList(
            [MinGRUBlock(cfg.d_model, cfg.d_ff, cfg.quant_mode) for _ in range(cfg.n_layers)]
        )
        self.lm_head = QuantLinear(cfg.d_model, cfg.vocab_size, ACT_SCALE, LOGIT_SCALE, cfg.quant_mode)

    def set_quant_mode(self, mode: str) -> None:
        self.cfg.quant_mode = mode
        for layer in self.layers:
            layer.quant_mode = mode
            for lin in (layer.w_z, layer.w_h, layer.w_o, layer.w_up, layer.w_dn):
                lin.quant_mode = mode
        self.lm_head.quant_mode = mode

    def forward(
        self,
        input_ids: torch.Tensor,
        h_init: Optional[list[torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, list[torch.Tensor]]:
        x = self.emb(input_ids)
        if self.cfg.quant_mode != "fp32":
            x = fake_quant_signed(x, ACT_SCALE, 127)

        h_out = []
        for idx, layer in enumerate(self.layers):
            hi = None if h_init is None else h_init[idx]
            x, hl = layer(x, hi)
            h_out.append(hl)

        logits = self.lm_head(x)
        return logits, h_out

    def count_params(self) -> Dict[str, int]:
        emb_p = self.cfg.vocab_size * self.cfg.d_model
        tern_p = 0
        bias_p = 0
        for layer in self.layers:
            for lin in (layer.w_z, layer.w_h, layer.w_o, layer.w_up, layer.w_dn):
                tern_p += lin.weight.numel()
                bias_p += lin.bias.numel()
        tern_p += self.lm_head.weight.numel()
        bias_p += self.lm_head.bias.numel()
        return {
            "embedding_params": emb_p,
            "ternary_weights": tern_p,
            "biases": bias_p,
            "total_params": emb_p + tern_p + bias_p,
        }
