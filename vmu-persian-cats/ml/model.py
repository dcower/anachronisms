"""24-Token VQ-Tile 3-Layer MinGRU + Multi-Tile ReLU FFN (VCAT v1) + Transformer Teacher.

Hardware-faithful QAT model matching SPEC.md bit-for-bit on export:
  - INT4 LUT token embeddings (V=264, D=64, step=15/127)
  - INT4 LUT spatial positional embeddings (n_pos=24, D=64, step=10/127)
  - x = clamp_i8(emb[tok] + pos_emb[p])
  - L=3 MinGRU + n_ffn sequential 48-wide ReLU FFN blocks (1.58-bit ternary)
  - INT4 sign-magnitude lm_head (M_tiles=256 output rows) with x>>1 pre-shift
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

# Uniform 16-level symmetric-zero INT4 LUTs (exact 0 at index 7)
DEFAULT_EMB_LUT_I8 = [-105, -90, -75, -60, -45, -30, -15, 0, 15, 30, 45, 60, 75, 90, 105, 120]
DEFAULT_POS_LUT_I8 = [-70, -60, -50, -40, -30, -20, -10, 0, 10, 20, 30, 40, 50, 60, 70, 80]


@dataclass
class VCATConfig:
    n_layers: int = 3
    d_model: int = 64
    d_ff: int = 48
    n_ffn: int = 3
    vocab_size: int = 264
    m_tiles: int = 256
    n_pos: int = 24
    top_k: int = 12
    quant_mode: str = "ternary"  # "fp32" or "ternary"


def _ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_signed(x: torch.Tensor, scale: float, max_int: int = 127) -> torch.Tensor:
    q = _ste_round(torch.clamp(x * scale, -max_int, max_int))
    return q / scale


def fake_quant_arith_rshift1(x: torch.Tensor) -> torch.Tensor:
    """Differentiable STE model of two's-complement arithmetic right shift by 1 (x_i8 >> 1)."""
    x_i = torch.round(torch.clamp(x * ACT_SCALE, -127.0, 127.0))
    x_s7 = torch.floor(x_i / 2.0)
    y = x_s7 / HALF_ACT_SCALE
    return x + (y - x).detach()


def quantize_scale_shift(int_scale: float) -> Tuple[int, int]:
    """Encode positive int_scale <= 255/256 as (scale_u8 in 1..255, shift_u8 in 8..15)."""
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
    """Linear layer supporting FP32, BitNet b1.58 ternary, and INT4 sign-magnitude."""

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
        self.quant_mode = quant_mode  # "fp32", "ternary", "int4"

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        init_scale_mult = 2.0 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_scale_mult)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_weight_and_scale(self) -> torch.Tensor:
        if self.quant_mode == "fp32":
            return self.weight

        if self.quant_mode == "int4":
            max_abs = (self.weight.detach().abs().mean() * 3.0).clamp(min=1e-4)
            step_base = max_abs / 7.0
            w_scaled = self.weight / step_base
            w_q = _ste_round(torch.clamp(w_scaled, -7.0, 7.0))

            max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
            alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
            eff_step = (step_base * alpha).clamp(min=1e-5, max=max_step)

            int_scale = (self.out_scale / self.in_scale) * eff_step.detach()
            shift = torch.clamp(torch.floor(torch.log2(255.0 / int_scale.clamp(min=1e-6))), 8.0, 15.0)
            pow2 = torch.pow(2.0, shift)
            scale_u8 = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
            hw_step_val = (scale_u8 / pow2) * (self.in_scale / self.out_scale)
            hw_step = eff_step + (hw_step_val - eff_step.detach())

            w_ste = w_scaled + (w_q - w_scaled).detach()
            return w_ste * hw_step

        # BitNet b1.58 ternary quantization
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = _ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        int_scale = (self.out_scale / self.in_scale) * eff_gamma.detach()
        shift = torch.clamp(torch.floor(torch.log2(255.0 / int_scale.clamp(min=1e-6))), 8.0, 15.0)
        pow2 = torch.pow(2.0, shift)
        scale_u8 = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
        hw_gamma_val = (scale_u8 / pow2) * (self.in_scale / self.out_scale)
        hw_gamma = eff_gamma + (hw_gamma_val - eff_gamma.detach())

        w_tern_ste = w_scaled + (w_q - w_scaled).detach()
        return w_tern_ste * hw_gamma

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self._quant_weight_and_scale()
        if self.quant_mode == "fp32":
            return F.linear(x, w, self.bias)
        b_q = fake_quant_signed(self.bias, self.out_scale, 127)
        y = F.linear(x, w, b_q)
        return fake_quant_signed(y, self.out_scale, 127)

    @torch.no_grad()
    def export_ternary(self) -> Tuple[torch.Tensor, torch.Tensor, int, int]:
        gamma_base = self.weight.abs().mean().clamp(min=1e-4)
        w_tern = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8)
        max_gamma = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        int_scale = float((self.out_scale / self.in_scale) * eff_gamma.item())
        scale_u8, shift_u8 = quantize_scale_shift(int_scale)
        b_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8)
        return w_tern.cpu(), b_i8.cpu(), scale_u8, shift_u8

    @torch.no_grad()
    def export_int4(self) -> Tuple[torch.Tensor, torch.Tensor, int, int]:
        max_abs = (self.weight.abs().mean() * 3.0).clamp(min=1e-4)
        step_base = max_abs / 7.0
        w_i4 = torch.round(torch.clamp(self.weight / step_base, -7.0, 7.0)).to(torch.int8)
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_step = (step_base * alpha).clamp(min=1e-5, max=max_step)
        int_scale = float((self.out_scale / self.in_scale) * eff_step.item())
        scale_u8, shift_u8 = quantize_scale_shift(int_scale)
        b_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8)
        return w_i4.cpu(), b_i8.cpu(), scale_u8, shift_u8


class MinGRUBlock(nn.Module):
    """Single MinGRU + n_ffn sequential 48-wide ReLU FFN tiles."""

    def __init__(self, d_model: int, d_ff: int, n_ffn: int = 3, quant_mode: str = "ternary"):
        super().__init__()
        self.d_model = d_model
        self.d_ff = d_ff
        self.n_ffn = n_ffn
        self.quant_mode = quant_mode

        self.w_z = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode)
        self.w_h = QuantLinear(d_model, d_model, ACT_SCALE, GATE_SCALE, quant_mode)
        self.w_o = QuantLinear(d_model, d_model, ACT_SCALE, ACT_SCALE, quant_mode)

        self.ffn_ups = nn.ModuleList(
            [QuantLinear(d_model, d_ff, ACT_SCALE, ACT_SCALE, quant_mode) for _ in range(n_ffn)]
        )
        self.ffn_dns = nn.ModuleList(
            [QuantLinear(d_ff, d_model, ACT_SCALE, ACT_SCALE, quant_mode) for _ in range(n_ffn)]
        )

        # Multi-timescale gate bias: some channels remember coat/ear/eye across all 24 steps,
        # others track immediate left-neighbor tile continuity!
        with torch.no_grad():
            self.w_z.bias.copy_(torch.linspace(-3.0, 0.2, d_model))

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
        h_seq = torch.stack(h_list, dim=1)

        x = x_seq + self.w_o(h_seq)
        if self.quant_mode != "fp32":
            x = fake_quant_signed(x, ACT_SCALE, 127)

        for w_up, w_dn in zip(self.ffn_ups, self.ffn_dns):
            ff_h = F.relu(w_up(x))
            x = x + w_dn(ff_h)
            if self.quant_mode != "fp32":
                x = fake_quant_signed(x, ACT_SCALE, 127)

        return x, h


class VCATMinGRU(nn.Module):
    """Complete 512-byte Visual MinGRU Persian Cat Generator (VCAT v1)."""

    def __init__(self, cfg: VCATConfig):
        super().__init__()
        self.cfg = cfg
        self.emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.pos_emb = nn.Embedding(cfg.n_pos, cfg.d_model)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.22)
        nn.init.normal_(self.pos_emb.weight, mean=0.0, std=0.16)

        self.layers = nn.ModuleList(
            [MinGRUBlock(cfg.d_model, cfg.d_ff, cfg.n_ffn, cfg.quant_mode) for _ in range(cfg.n_layers)]
        )
        lm_mode = "fp32" if cfg.quant_mode == "fp32" else "int4"
        lm_in_scale = HALF_ACT_SCALE if cfg.quant_mode != "fp32" else ACT_SCALE
        self.lm_head = QuantLinear(cfg.d_model, cfg.m_tiles, lm_in_scale, LOGIT_SCALE, lm_mode)

    def _quant_lut_uniform(self, x: torch.Tensor, step_i8: float) -> torch.Tensor:
        if self.cfg.quant_mode == "fp32":
            return x
        step = step_i8 / ACT_SCALE
        idx = torch.clamp(torch.round(x / step) + 7.0, 0.0, 15.0)
        q = (idx - 7.0) * step
        return x + (q - x).detach()

    @torch.no_grad()
    def export_emb_int4(self) -> Tuple[List[int], torch.Tensor]:
        step = 15.0 / ACT_SCALE
        w = self.emb.weight.detach().cpu()
        idx = torch.clamp(torch.round(w / step) + 7.0, 0.0, 15.0).to(torch.uint8)
        return list(DEFAULT_EMB_LUT_I8), idx

    @torch.no_grad()
    def export_pos_int4(self) -> Tuple[List[int], torch.Tensor]:
        step = 10.0 / ACT_SCALE
        w = self.pos_emb.weight.detach().cpu()
        idx = torch.clamp(torch.round(w / step) + 7.0, 0.0, 15.0).to(torch.uint8)
        return list(DEFAULT_POS_LUT_I8), idx

    def forward(
        self,
        input_ids: torch.Tensor,
        h_init: Optional[List[torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, List[torch.Tensor]]:
        B, T = input_ids.shape
        pos = torch.arange(T, device=input_ids.device).unsqueeze(0)
        e = self._quant_lut_uniform(self.emb(input_ids), 15.0)
        pe = self._quant_lut_uniform(self.pos_emb(pos), 10.0)
        x = e + pe
        if self.cfg.quant_mode != "fp32":
            x = fake_quant_signed(x, ACT_SCALE, 127)

        h_out = []
        for idx, layer in enumerate(self.layers):
            hi = None if h_init is None else h_init[idx]
            x, hl = layer(x, hi)
            h_out.append(hl)

        if self.cfg.quant_mode != "fp32":
            x = fake_quant_arith_rshift1(x)
        logits = self.lm_head(x)
        return logits, h_out


class VisualTransformerTeacher(nn.Module):
    """Fast FP32 Causal Transformer Teacher (~3.3M params) for KD warm-start."""

    def __init__(
        self,
        vocab_size: int = 264,
        m_tiles: int = 256,
        n_pos: int = 24,
        d_model: int = 256,
        n_layers: int = 4,
        n_heads: int = 8,
        d_ff: int = 1024,
        dropout: float = 0.15,
    ):
        super().__init__()
        self.tok_emb = nn.Embedding(vocab_size, d_model)
        self.pos_emb = nn.Embedding(n_pos, d_model)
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
        self.lm_head = nn.Linear(d_model, m_tiles)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        B, T = input_ids.shape
        pos = torch.arange(T, device=input_ids.device).unsqueeze(0)
        x = self.drop(self.tok_emb(input_ids) + self.pos_emb(pos))
        mask = nn.Transformer.generate_square_subsequent_mask(T, device=input_ids.device)
        x = self.blocks(x, mask=mask, is_causal=True)
        return self.lm_head(self.ln_f(x))
