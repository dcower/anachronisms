"""VSSM v4.0 PyTorch QAT Architecture — exact LC8670 silicon arithmetic match.

Supports all VSSM v4.0 architectural levers strictly inside <= 512 B WRAM (0 B VTRBF)
and <= 64 KB single-bank LDC Flash ROM (see board #432 and #434):
  - Weight-tied INT4 Emb + lm_head (sign-mag W_lm nibbles indexed via learned EMB_LUT[16])
  - Unified INT4 MatMul with on-the-fly symmetric halving |x| >> 1 (for MinGRU, FFN up/dn, lm_head)
  - Scale-folded dynamic L1 Pre-Norm (INV_NORM_LUT[256] folded into scale_u8/shift_u8, 0 B WRAM)
  - Non-ReLU FFN ACT_LUT[256] (SiLU-4x, GELU-3x, ReLU^2) & optional Fused GLU (SwiGLU/ReGLU)
  - Flash-fetched k=3 causal depthwise conv at Layer 0 (4 B WRAM, 128 B Flash)
  - Diagonal state feedback (u_z * h, u_h * h inside MinGRU gate loop)
  - Per-subreddit INT4 h_init (5 x L x D/2 via EMB_LUT)
  - CUR_COL / CUR_ROW INT4 position embeddings (16 B pos_lut + 16 x D/2)
  - Per-row scale_u8 on lm_head and/or layer matrices
  - L = 3 (192 B state) or L = 4 (256 B state) strictly inside 512 B WRAM
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from corpus import AITA_ID, ANY_ID, ASKRED_ID, DADJOK_ID, ELI5_ID, NL_ID
from model import (
    ACT_SCALE,
    GATE_SCALE,
    HALF_ACT_SCALE,
    LOGIT_SCALE,
    _grad_scale,
    _ste_round,
    _ste_trunc,
    fake_quant_signed,
    quantize_scale_shift,
)

# VSSM v4 header flag bits (must match SPEC v4 / rom/vmu_ssm.asm / ref_infer.py)
FLAG_INT4_EMB = 0x01
FLAG_INT4_LM_HEAD = 0x02
FLAG_TIED_EMB_LM = 0x04
FLAG_INT4_MINGRU = 0x08
FLAG_INT4_FFN_UP = 0x10
FLAG_INT4_FFN_DN = 0x20
FLAG_PRENORM = 0x40
FLAG_ACT_LUT = 0x80

FLAG2_GLU = 0x01
FLAG2_CONV_L0 = 0x02
FLAG2_DIAG_FB = 0x04
FLAG2_H_INIT = 0x08
FLAG2_POS_EMB = 0x10
FLAG2_PER_ROW_LM = 0x20
FLAG2_PER_ROW_LAYERS = 0x40

DEFAULT_PRENORM_TARGET_MEAN_ABS = 48.0


def build_inv_norm_lut(d_model: int = 64, target_mean_abs: float = DEFAULT_PRENORM_TARGET_MEAN_ABS) -> List[int]:
    """Build 256-byte INV_NORM_LUT (u8 Q2.6, 64 == 1.0x, 1..255) indexed by min(255, sum(|x|) >> 5)."""
    s_target = d_model * target_mean_abs  # 64 * 48 = 3072 -> idx 96 maps to g=64 (1.0x)
    lut: List[int] = []
    for idx in range(256):
        if idx == 0:
            lut.append(255)
        else:
            s_mid = idx * 32.0 + 16.0
            g = int(round(64.0 * s_target / s_mid))
            lut.append(max(1, min(255, g)))
    return lut


def build_act_lut(kind: str = "silu4") -> List[int]:
    """Build 256-byte signed ACT_LUT (i8 in -127..127), indexed by (d_i8 & 0xFF) ^ 0x80."""
    lut: List[int] = []
    for u in range(256):
        d = u - 128
        if d < -127:
            d = -127
        x = d / 127.0
        if kind == "silu4":
            y = x / (1.0 + math.exp(-4.0 * x))
        elif kind == "silu3":
            y = x / (1.0 + math.exp(-3.0 * x))
        elif kind == "gelu3":
            y = 0.5 * x * (1.0 + math.erf(3.0 * x / math.sqrt(2.0)))
        elif kind == "relu2":
            y = (max(0.0, x) ** 2)
        elif kind == "relu":
            y = max(0.0, x)
        else:
            raise ValueError(f"Unknown ffn_act kind: {kind}")
        q = int(round(127.0 * y))
        lut.append(max(-127, min(127, q)))
    return lut


def fold_prenorm_scale_int(scale_u8: int, shift_u8: int, g_u8: int) -> Tuple[int, int]:
    """Bit-exact LC8670 Pre-Norm scale folding (board #434 item 1): eff_sc in 1..255, eff_sh in 8..15."""
    prod = scale_u8 * g_u8
    sh = shift_u8 + 6
    while prod > 255 and sh > 8:
        prod >>= 1
        sh -= 1
    while sh > 15:
        prod >>= 1
        sh -= 1
    return max(1, min(255, prod)), sh


def fake_quant_sym_rshift1(x: torch.Tensor) -> torch.Tensor:
    """Exact differentiable STE of LC8670 on-the-fly symmetric halving: sign(x) * (|x_i8| >> 1)."""
    x_i = torch.round(torch.clamp(x * ACT_SCALE, -127.0, 127.0))
    x_s = torch.sign(x_i) * torch.floor(x_i.abs() / 2.0)  # exact int in [-63..+63]
    y = x_s / HALF_ACT_SCALE
    return x + (y - x).detach()


def fake_quant_mul_q7(a: torch.Tensor, b: torch.Tensor, a_scale: float = ACT_SCALE, out_scale: float = ACT_SCALE) -> torch.Tensor:
    """Exact differentiable STE of LC8670 mul_i8_q7(a_i8, b_i8): sign(a*b) * ((|a_i8|*|b_i8|) >> 7).

    a is represented in units of (a_i8 / a_scale), b in units of (b_i8 / 127.0).
    Hardware computes q_int = sign(a*b) * ((|a_i8| * |b_i8|) >> 7) in [-126..+126],
    which represents q_int / out_scale in real units!
    """
    real_val = (127.0 / 128.0) * (a_scale / out_scale) * (a * b)
    a_i = torch.round(torch.clamp(a.detach() * a_scale, -127.0, 127.0))
    b_i = torch.round(torch.clamp(b.detach() * ACT_SCALE, -127.0, 127.0))
    mag = torch.floor((a_i.abs() * b_i.abs()) / 128.0)
    sign = torch.sign(a_i * b_i)
    q = (sign * mag) / out_scale
    return real_val + (q - real_val.detach())


def sub_tok_to_slot(tok_ids: torch.Tensor) -> torch.Tensor:
    """Map start token ID to SUB_IDX slot: 4->0, 5->1, 6->2, 7->3, else(0)->4."""
    slot = torch.full_like(tok_ids, 4)
    slot = torch.where(tok_ids == ASKRED_ID, torch.zeros_like(slot), slot)
    slot = torch.where(tok_ids == AITA_ID, torch.ones_like(slot), slot)
    slot = torch.where(tok_ids == ELI5_ID, torch.full_like(slot, 2), slot)
    slot = torch.where(tok_ids == DADJOK_ID, torch.full_like(slot, 3), slot)
    return slot


def compute_col_row_tensors(
    x_ids: torch.Tensor,
    tokens: Sequence[str],
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Precompute exact LC8670 (c_idx in 0..11, r_idx in 0..3) cursor positions for every (b, t).

    Matches #434 item 3 bit-for-bit:
      Start col=0, row=0 at t=0. For each step t, update (col, row) by rendering tok_t,
      then c_idx = 0 if col>=12 else col, r_idx = min(3, row + (1 if col>=12 else 0)).
    """
    N, T = x_ids.shape
    c_out = torch.zeros((N, T), dtype=torch.long)
    r_out = torch.zeros((N, T), dtype=torch.long)
    tok_strs = [tokens[i] if i < len(tokens) else "" for i in range(len(tokens))]
    x_np = x_ids.cpu().numpy()
    c_np = c_out.numpy()
    r_np = r_out.numpy()

    for n in range(N):
        col = 0
        row = 0
        seq = x_np[n]
        cn = c_np[n]
        rn = r_np[n]
        for t in range(T):
            tid = int(seq[t])
            if tid == NL_ID:
                col = 0
                if row < 3:
                    row += 1
            elif tid >= 3 and tid not in (ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID):
                s = tok_strs[tid]
                for ch in s:
                    if ch == "\n":
                        col = 0
                        if row < 3:
                            row += 1
                    else:
                        if col == 12:
                            col = 0
                            if row < 3:
                                row += 1
                        col += 1
            if col >= 12:
                cn[t] = 0
                rn[t] = 3 if row >= 3 else (row + 1)
            else:
                cn[t] = col
                rn[t] = row
    return c_out, r_out


@dataclass
class V4Config:
    n_layers: int = 3
    d_model: int = 64
    d_ff: int = 48
    n_ffn: int = 2
    vocab_size: int = 448
    tok_bytes: int = 8
    top_k: int = 12
    tied_emb_lm: bool = True
    int4_mingru: bool = True
    int4_ffn_up: bool = True
    int4_ffn_dn: bool = True
    use_prenorm: bool = True
    ffn_act: str = "silu4"       # "relu", "silu4", "silu3", "gelu3", "relu2"
    use_glu: bool = False
    use_conv_l0: bool = True
    use_diag_fb: bool = True
    use_h_init: bool = True
    use_pos_emb: bool = True
    per_row_lm_scale: bool = True
    per_row_layer_scale: bool = False
    decode_cfg: int = 0x00       # Raw logits untouched for BPC; set 0x63 for wrap guard + rep pen on ROM
    prenorm_target: float = DEFAULT_PRENORM_TARGET_MEAN_ABS

    @property
    def flags(self) -> int:
        f = FLAG_INT4_EMB | FLAG_INT4_LM_HEAD
        if self.tied_emb_lm:
            f |= FLAG_TIED_EMB_LM
        if self.int4_mingru:
            f |= FLAG_INT4_MINGRU
        if self.int4_ffn_up:
            f |= FLAG_INT4_FFN_UP
        if self.int4_ffn_dn:
            f |= FLAG_INT4_FFN_DN
        if self.use_prenorm:
            f |= FLAG_PRENORM
        if self.ffn_act != "relu":
            f |= FLAG_ACT_LUT
        return f

    @property
    def flags2(self) -> int:
        f2 = 0
        if self.use_glu:
            f2 |= FLAG2_GLU
        if self.use_conv_l0:
            f2 |= FLAG2_CONV_L0
        if self.use_diag_fb:
            f2 |= FLAG2_DIAG_FB
        if self.use_h_init:
            f2 |= FLAG2_H_INIT
        if self.use_pos_emb:
            f2 |= FLAG2_POS_EMB
        if self.per_row_lm_scale:
            f2 |= FLAG2_PER_ROW_LM
        if self.per_row_layer_scale:
            f2 |= FLAG2_PER_ROW_LAYERS
        return f2

    @property
    def state_bytes(self) -> int:
        return self.n_layers * self.d_model

    def estimate_flash_bytes(self) -> int:
        D, D_ff, V = self.d_model, self.d_ff, self.vocab_size
        hdr = 32
        voc = V * self.tok_bytes
        luts = 768 + (256 if self.use_prenorm else 0) + (256 if self.ffn_act != "relu" else 0)
        emb = 16 if self.tied_emb_lm else (16 + V * (D // 2))

        def mat_b(M: int, K: int, is_i4: bool, per_row: bool) -> int:
            w = M * (K // 2 if is_i4 else K // 4)
            sc = (M + 1) if per_row else 2
            return w + M + sc

        layer_b = 3 * mat_b(D, D, self.int4_mingru, self.per_row_layer_scale)
        if self.use_diag_fb:
            layer_b += 2 * D
        for _ in range(self.n_ffn):
            if self.use_glu:
                layer_b += 2 * mat_b(D_ff, D, self.int4_ffn_up, self.per_row_layer_scale)
            else:
                layer_b += mat_b(D_ff, D, self.int4_ffn_up, self.per_row_layer_scale)
            layer_b += mat_b(D, D_ff, self.int4_ffn_dn, self.per_row_layer_scale)

        lm_b = mat_b(V, D, True, self.per_row_lm_scale)
        extra = 0
        if self.use_conv_l0:
            extra += 2 * D
        if self.use_h_init:
            extra += 5 * self.n_layers * (D // 2)
        if self.use_pos_emb:
            extra += 16 + 16 * (D // 2)
        return hdr + voc + luts + emb + self.n_layers * layer_b + lm_b + extra


class V4QuantLinear(nn.Module):
    """VSSM v4 linear layer: ternary or INT4 (|x|>>1), optional per-row scale_u8, optional scale-folded L1 Pre-Norm."""

    def __init__(
        self,
        in_features: int,
        out_features: int,
        out_scale: float,
        is_int4: bool = True,
        per_row_scale: bool = False,
        own_weight: bool = True,
    ):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.is_int4 = is_int4
        self.in_scale = HALF_ACT_SCALE if is_int4 else ACT_SCALE
        self.out_scale = out_scale
        self.per_row_scale = per_row_scale
        self.q_blend: float = 1.0

        if own_weight:
            self.weight = nn.Parameter(torch.empty(out_features, in_features))
            nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))
        else:
            self.weight = None

        self.bias = nn.Parameter(torch.zeros(out_features))
        init_s = (0.25 / 7.0) if is_int4 else 0.12
        max_s = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        init_s = max(1e-4, min(init_s, max_s * 0.8))
        if per_row_scale:
            self.log_step = nn.Parameter(torch.full((out_features, 1), math.log(init_s)))
        else:
            self.log_step = nn.Parameter(torch.tensor(math.log(init_s)))

    @torch.no_grad()
    def init_lsq_step_from_weights(self, ext_weight: Optional[torch.Tensor] = None) -> None:
        w = (self.weight if ext_weight is None else ext_weight).detach().float()
        qmax = 7.0 if self.is_int4 else 1.0
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        if self.per_row_scale:
            # Per-row optimal step (2.5 * mean(|w_row|) / 7 for int4, mean(|w_row|) for ternary)
            row_mean = w.abs().mean(dim=-1, keepdim=True).clamp(min=1e-4)
            row_max = w.abs().amax(dim=-1, keepdim=True).clamp(min=1e-4)
            if self.is_int4:
                best_s = torch.minimum(row_max / 6.5, row_mean * 2.8 / 7.0)
            else:
                best_s = row_mean
            best_s = best_s.clamp(min=1e-5, max=max_step * 0.95)
            self.log_step.copy_(torch.log(best_s))
            return

        w_abs_max = float(w.abs().max().clamp(min=1e-4).item())
        w_abs_mean = float(w.abs().mean().clamp(min=1e-4).item())
        lo = max(1e-5, (w_abs_mean / qmax) * 0.25)
        hi = min(max_step, (w_abs_max / qmax) * 1.5)
        if hi <= lo:
            best_s_val = min(max_step, lo)
        else:
            cands = torch.exp(torch.linspace(math.log(lo), math.log(hi), 80, device=w.device))
            best_err = float("inf")
            best_s_val = float(cands[0].item())
            for s in cands:
                wq = torch.round(torch.clamp(w / s, -qmax, qmax)) * s
                err = float(((w - wq) ** 2).mean().item())
                if err < best_err:
                    best_err = err
                    best_s_val = float(s.item())
        self.log_step.fill_(math.log(max(1e-5, min(best_s_val, max_step))))

    def compute_hw_step(self) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Return (hw_step_ste, scale_u8_detached, shift_u8_detached)."""
        qmax = 7.0 if self.is_int4 else 1.0
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        raw_step = torch.exp(self.log_step.clamp(-10.0, 2.0)).clamp(min=1e-5, max=max_step)
        numel = self.out_features * self.in_features
        gs = 1.0 / math.sqrt(max(1.0, (numel / (self.out_features if self.per_row_scale else 1.0)) * qmax))
        step = _grad_scale(raw_step, gs)

        int_scale = (self.out_scale / self.in_scale) * step.detach()
        max_is = int_scale.max().clamp(min=1e-6)
        shift = torch.clamp(torch.floor(torch.log2(255.0 / max_is)), 8.0, 15.0)
        pow2 = torch.pow(2.0, shift)
        scale_u8 = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
        hw_step_val = (scale_u8 / pow2) * (self.in_scale / self.out_scale)
        hw_step = step + (hw_step_val - step.detach())
        return hw_step, scale_u8, shift

    def quant_weight(self, ext_weight: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Return (w_q_real, w_int, scale_u8, shift_u8)."""
        w_src = self.weight if ext_weight is None else ext_weight
        assert w_src is not None
        qmax = 7.0 if self.is_int4 else 1.0
        hw_step, scale_u8, shift = self.compute_hw_step()
        w_scaled = w_src / hw_step
        w_int = _ste_round(torch.clamp(w_scaled, -qmax, qmax))
        return w_int * hw_step, w_int, scale_u8, shift

    def forward(
        self,
        x: torch.Tensor,
        g_prenorm: Optional[torch.Tensor] = None,
        ext_weight: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        w_src = self.weight if ext_weight is None else ext_weight
        assert w_src is not None
        if self.q_blend <= 0.0:
            x_eff = x if g_prenorm is None else (x * g_prenorm)
            return F.linear(x_eff, w_src, self.bias)

        # Hardware order: for INT4, symmetric halving |x|>>1 happens BEFORE Pre-Norm scale folding!
        x_in = fake_quant_sym_rshift1(x) if self.is_int4 else x
        if self.q_blend < 1.0:
            x_in = (1.0 - self.q_blend) * x + self.q_blend * x_in

        w_q, _, _, _ = self.quant_weight(w_src)
        w = w_q if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * w_src + self.q_blend * w_q)
        b_q = fake_quant_signed(self.bias, self.out_scale, 127)
        b = b_q if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * self.bias + self.q_blend * b_q)

        dot = F.linear(x_in, w, None)
        if g_prenorm is not None:
            dot = dot * g_prenorm

        dot_q = _ste_trunc(dot * self.out_scale) / self.out_scale
        dot_eff = dot_q if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * dot + self.q_blend * dot_q)
        y = dot_eff + b
        y_q = fake_quant_signed(y, self.out_scale, 127)
        return y_q if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * y + self.q_blend * y_q)

    @torch.no_grad()
    def export_matrix(self, ext_weight: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, torch.Tensor, List[int] | int, int]:
        w_src = (self.weight if ext_weight is None else ext_weight).detach().float()
        qmax = 7.0 if self.is_int4 else 1.0
        max_step = (255.0 / 256.0) * (self.in_scale / self.out_scale)
        raw_step = torch.exp(self.log_step.detach().float().clamp(-10.0, 2.0)).clamp(min=1e-5, max=max_step)
        int_scale = (self.out_scale / self.in_scale) * raw_step
        max_is = float(int_scale.max().clamp(min=1e-6).item())
        shift_u8 = int(max(8, min(15, math.floor(math.log2(255.0 / max_is)))))
        pow2 = float(1 << shift_u8)
        scale_t = torch.clamp(torch.round(int_scale * pow2), 1.0, 255.0)
        hw_step = (scale_t / pow2) * (self.in_scale / self.out_scale)
        w_int = torch.round(torch.clamp(w_src / hw_step, -qmax, qmax)).to(torch.int8)
        b_i8 = torch.round(torch.clamp(self.bias.detach().float() * self.out_scale, -127.0, 127.0)).to(torch.int8)
        if self.per_row_scale:
            scales = [int(v) for v in scale_t.reshape(-1).cpu().tolist()]
            return w_int.cpu(), b_i8.cpu(), scales, shift_u8
        return w_int.cpu(), b_i8.cpu(), int(scale_t.item()), shift_u8


class V4MinGRUBlock(nn.Module):
    """Single VSSM v4 MinGRU (+ optional Pre-Norm, Diag Feedback, ACT_LUT / Fused GLU, Mixed INT4)."""

    def __init__(self, cfg: V4Config):
        super().__init__()
        self.cfg = cfg
        self.q_blend: float = 1.0
        D, D_ff = cfg.d_model, cfg.d_ff

        self.w_z = V4QuantLinear(D, D, GATE_SCALE, is_int4=cfg.int4_mingru, per_row_scale=cfg.per_row_layer_scale)
        self.w_h = V4QuantLinear(D, D, GATE_SCALE, is_int4=cfg.int4_mingru, per_row_scale=cfg.per_row_layer_scale)
        self.w_o = V4QuantLinear(D, D, ACT_SCALE, is_int4=cfg.int4_mingru, per_row_scale=cfg.per_row_layer_scale)

        if cfg.use_diag_fb:
            # Diagonal state feedback in GATE_SCALE units (i8[-127..127] / 32.0 -> [-3.97..+3.97])
            self.u_z = nn.Parameter(torch.zeros(D))
            self.u_h = nn.Parameter(torch.zeros(D))
        else:
            self.u_z = None
            self.u_h = None

        if cfg.use_glu:
            self.ffn_gates = nn.ModuleList(
                [V4QuantLinear(D, D_ff, ACT_SCALE, is_int4=cfg.int4_ffn_up, per_row_scale=cfg.per_row_layer_scale) for _ in range(cfg.n_ffn)]
            )
        else:
            self.ffn_gates = None

        self.ffn_ups = nn.ModuleList(
            [V4QuantLinear(D, D_ff, ACT_SCALE, is_int4=cfg.int4_ffn_up, per_row_scale=cfg.per_row_layer_scale) for _ in range(cfg.n_ffn)]
        )
        self.ffn_dns = nn.ModuleList(
            [V4QuantLinear(D_ff, D, ACT_SCALE, is_int4=cfg.int4_ffn_dn, per_row_scale=cfg.per_row_layer_scale) for _ in range(cfg.n_ffn)]
        )

        with torch.no_grad():
            self.w_z.bias.copy_(torch.linspace(-2.8, -0.2, D))

    def _fq(self, x: torch.Tensor, scale: float = ACT_SCALE) -> torch.Tensor:
        if self.q_blend <= 0.0:
            return x
        xq = fake_quant_signed(x, scale, 127)
        return xq if self.q_blend >= 1.0 else (1.0 - self.q_blend) * x + self.q_blend * xq

    def _apply_act(self, x: torch.Tensor) -> torch.Tensor:
        kind = self.cfg.ffn_act
        if kind == "silu4":
            y = x * torch.sigmoid(4.0 * x)
        elif kind == "silu3":
            y = x * torch.sigmoid(3.0 * x)
        elif kind == "gelu3":
            y = 0.5 * x * (1.0 + torch.erf(3.0 * x / math.sqrt(2.0)))
        elif kind == "relu2":
            y = F.relu(x) ** 2
        else:
            y = F.relu(x)
        return self._fq(y, ACT_SCALE)

    def forward(
        self,
        x_seq: torch.Tensor,
        h_init: Optional[torch.Tensor],
        prenorm_fn,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        B, T, D = x_seq.shape
        g_mg = prenorm_fn(x_seq) if self.cfg.use_prenorm else None
        dot_z = self.w_z(x_seq, g_prenorm=g_mg)
        dot_h = self.w_h(x_seq, g_prenorm=g_mg)

        h = torch.zeros(B, D, device=x_seq.device, dtype=x_seq.dtype) if h_init is None else h_init
        h_list = []

        if self.cfg.use_diag_fb and self.u_z is not None and self.u_h is not None:
            uz_q = self._fq(self.u_z, GATE_SCALE)
            uh_q = self._fq(self.u_h, GATE_SCALE)
            uz_i = torch.round(torch.clamp(uz_q.detach() * GATE_SCALE, -127.0, 127.0))
            uh_i = torch.round(torch.clamp(uh_q.detach() * GATE_SCALE, -127.0, 127.0))
            uz_abs = uz_i.abs()
            uh_abs = uh_i.abs()
            use_q = self.q_blend > 0.0
            blend = self.q_blend
            for t in range(T):
                if use_q:
                    h_i = torch.round(torch.clamp(h.detach() * ACT_SCALE, -127.0, 127.0))
                    h_abs = h_i.abs()
                    rz = (127.0 / 128.0) * (uz_q * h)
                    rh = (127.0 / 128.0) * (uh_q * h)
                    qz = (torch.sign(uz_i * h_i) * torch.floor((uz_abs * h_abs) / 128.0)) / GATE_SCALE
                    qh = (torch.sign(uh_i * h_i) * torch.floor((uh_abs * h_abs) / 128.0)) / GATE_SCALE
                    fb_z = rz + (qz - rz.detach())
                    fb_h = rh + (qh - rh.detach())
                    if blend < 1.0:
                        fb_z = (1.0 - blend) * (self.u_z * h) + blend * fb_z
                        fb_h = (1.0 - blend) * (self.u_h * h) + blend * fb_h
                else:
                    fb_z = self.u_z * h
                    fb_h = self.u_h * h
                pre_z = self._fq(dot_z[:, t, :] + fb_z, GATE_SCALE)
                pre_h = self._fq(dot_h[:, t, :] + fb_h, GATE_SCALE)
                z = torch.sigmoid(pre_z)
                ht = torch.tanh(pre_h)
                if use_q:
                    z_q = _ste_round(z * 255.0) / 255.0
                    z = z_q if blend >= 1.0 else (1.0 - blend) * z + blend * z_q
                    ht = self._fq(ht, ACT_SCALE)
                h = (1.0 - z) * h + z * ht
                h = self._fq(h, ACT_SCALE)
                h_list.append(h)
        else:
            z_all = torch.sigmoid(dot_z)
            ht_all = torch.tanh(dot_h)
            if self.q_blend > 0.0:
                z_q = _ste_round(z_all * 255.0) / 255.0
                z_all = z_q if self.q_blend >= 1.0 else (1.0 - self.q_blend) * z_all + self.q_blend * z_q
                ht_all = self._fq(ht_all, ACT_SCALE)
            for t in range(T):
                zt = z_all[:, t, :]
                htt = ht_all[:, t, :]
                h = (1.0 - zt) * h + zt * htt
                h = self._fq(h, ACT_SCALE)
                h_list.append(h)

        h_seq = torch.stack(h_list, dim=1)
        x = self._fq(x_seq + self.w_o(h_seq, g_prenorm=None), ACT_SCALE)

        for fi in range(self.cfg.n_ffn):
            g_ff = prenorm_fn(x) if self.cfg.use_prenorm else None
            up_out = self.ffn_ups[fi](x, g_prenorm=g_ff)
            if self.cfg.use_glu and self.ffn_gates is not None:
                gate_out = self._apply_act(self.ffn_gates[fi](x, g_prenorm=g_ff))
                if self.q_blend > 0.0:
                    ff_h = fake_quant_mul_q7(gate_out, up_out, a_scale=ACT_SCALE, out_scale=ACT_SCALE)
                    if self.q_blend < 1.0:
                        ff_h = (1.0 - self.q_blend) * (gate_out * up_out) + self.q_blend * ff_h
                else:
                    ff_h = gate_out * up_out
            else:
                ff_h = self._apply_act(up_out)
            x = self._fq(x + self.ffn_dns[fi](ff_h, g_prenorm=None), ACT_SCALE)

        return x, h


class VMUV4LM(nn.Module):
    """Complete VSSM v4.0 Language Model matching LC8670 bit-for-bit."""

    def __init__(self, cfg: V4Config):
        super().__init__()
        self.cfg = cfg
        self.q_blend: float = 1.0
        D, V = cfg.d_model, cfg.vocab_size

        # Pre-Norm lookup table buffer
        inv_lut = build_inv_norm_lut(D, cfg.prenorm_target)
        self.register_buffer("inv_norm_lut", torch.tensor(inv_lut, dtype=torch.float32))

        if cfg.tied_emb_lm:
            # Shared weight matrix (V, D) used by both Emb (via EMB_LUT[nib]) and lm_head (INT4 sign-mag)
            self.shared_weight = nn.Parameter(torch.empty(V, D))
            nn.init.normal_(self.shared_weight, mean=0.0, std=0.22)
            self.emb_fp32_scale = nn.Parameter(torch.tensor(1.5))
            # 15 levels corresponding to w_i4 in [-7..+7] -> mapped to EMB_LUT[16] with EMB_LUT[8]=EMB_LUT[0]
            init_15 = [-126, -108, -90, -72, -54, -36, -18, 0, 18, 36, 54, 72, 90, 108, 126]
            self.emb_lut_15 = nn.Parameter(torch.tensor([v / ACT_SCALE for v in init_15], dtype=torch.float32))
            self.emb = None
            self.lm_head = V4QuantLinear(
                D, V, LOGIT_SCALE, is_int4=True, per_row_scale=cfg.per_row_lm_scale, own_weight=False
            )
        else:
            self.shared_weight = None
            self.emb_fp32_scale = None
            self.emb = nn.Embedding(V, D)
            nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
            init_16 = [-127, -106, -88, -71, -55, -39, -24, -8, 8, 24, 39, 55, 71, 88, 106, 127]
            self.emb_lut_16 = nn.Parameter(torch.tensor([v / ACT_SCALE for v in init_16], dtype=torch.float32))
            self.lm_head = V4QuantLinear(
                D, V, LOGIT_SCALE, is_int4=True, per_row_scale=cfg.per_row_lm_scale, own_weight=True
            )

        if cfg.use_conv_l0:
            self.conv_w1 = nn.Parameter(torch.zeros(D))
            self.conv_w2 = nn.Parameter(torch.zeros(D))
        else:
            self.conv_w1 = None
            self.conv_w2 = None

        if cfg.use_h_init:
            self.h_init_table = nn.Parameter(torch.zeros(5, cfg.n_layers, D))
        else:
            self.h_init_table = None

        if cfg.use_pos_emb:
            init_pos = [-64, -54, -44, -35, -26, -18, -10, -3, 3, 10, 18, 26, 35, 44, 54, 64]
            self.pos_lut_16 = nn.Parameter(torch.tensor([v / ACT_SCALE for v in init_pos], dtype=torch.float32))
            self.col_emb = nn.Parameter(torch.zeros(12, D))
            self.row_emb = nn.Parameter(torch.zeros(4, D))
            nn.init.normal_(self.col_emb, mean=0.0, std=0.06)
            nn.init.normal_(self.row_emb, mean=0.0, std=0.06)
        else:
            self.pos_lut_16 = None
            self.col_emb = None
            self.row_emb = None

        self.layers = nn.ModuleList([V4MinGRUBlock(cfg) for _ in range(cfg.n_layers)])

    def set_q_blend(self, blend: float) -> None:
        blend = float(max(0.0, min(1.0, blend)))
        self.q_blend = blend
        for m in self.modules():
            if m is not self and hasattr(m, "q_blend"):
                m.q_blend = blend

    @torch.no_grad()
    def init_qat_from_fp32(self) -> None:
        """Initialize LSQ steps and EMB_LUT / pos_lut from warmed-up FP32 weights."""
        if self.cfg.tied_emb_lm:
            assert self.shared_weight is not None and self.emb_fp32_scale is not None
            self.lm_head.init_lsq_step_from_weights(self.shared_weight)
            # Keep all 15 tied EMB_LUT levels distinct across [-127..+127] (avoid +-127 endpoint collapse!)
            hw_step, _, _ = self.lm_head.compute_hw_step()
            med_step = float(hw_step.median().item())
            sc = float(self.emb_fp32_scale.item())
            max_mag = min(1.0, max(0.75, 7.0 * sc * med_step))
            levels = torch.linspace(-max_mag, max_mag, 15, device=self.shared_weight.device, dtype=torch.float32)
            levels = torch.round(torch.clamp(levels * ACT_SCALE, -127.0, 127.0)) / ACT_SCALE
            self.emb_lut_15.copy_(levels)
        else:
            assert self.emb is not None
            self.lm_head.init_lsq_step_from_weights()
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
            self.emb_lut_16.copy_(torch.round(torch.clamp(centroids * ACT_SCALE, -127.0, 127.0)) / ACT_SCALE)

        for layer in self.layers:
            layer.w_z.init_lsq_step_from_weights()
            layer.w_h.init_lsq_step_from_weights()
            layer.w_o.init_lsq_step_from_weights()
            for u in layer.ffn_ups:
                u.init_lsq_step_from_weights()
            for d in layer.ffn_dns:
                d.init_lsq_step_from_weights()
            if layer.ffn_gates is not None:
                for g in layer.ffn_gates:
                    g.init_lsq_step_from_weights()

        if self.cfg.use_pos_emb and self.pos_lut_16 is not None and self.col_emb is not None and self.row_emb is not None:
            pw = torch.cat([self.col_emb.detach().reshape(-1), self.row_emb.detach().reshape(-1)]).float().clamp(-1.0, 1.0)
            qs = torch.linspace(0.02, 0.98, 16, device=pw.device)
            c = torch.quantile(pw, qs)
            for _ in range(10):
                idx = (pw.unsqueeze(-1) - c).abs().argmin(dim=-1)
                nc = c.clone()
                for k in range(16):
                    mk = idx == k
                    if mk.any():
                        nc[k] = pw[mk].mean()
                c = nc
            c, _ = torch.sort(c)
            self.pos_lut_16.copy_(torch.round(torch.clamp(c * ACT_SCALE, -127.0, 127.0)) / ACT_SCALE)

    def _compute_prenorm_gain(self, x: torch.Tensor) -> torch.Tensor:
        """Compute scale-folded dynamic L1 Pre-Norm gain g (..., 1) matching INV_NORM_LUT[s>>5] / 64."""
        s_target = self.cfg.d_model * (self.cfg.prenorm_target / ACT_SCALE)
        s_real = x.abs().sum(dim=-1, keepdim=True)
        g_fp32 = (s_target / s_real.clamp(min=s_target / (255.0 / 64.0))).clamp(min=1.0 / 64.0, max=255.0 / 64.0)
        if self.q_blend <= 0.0:
            return g_fp32
        x_i = torch.round(torch.clamp(x.detach() * ACT_SCALE, -127.0, 127.0))
        s_int = x_i.abs().sum(dim=-1)  # 0..8128
        idx = torch.clamp(torch.floor(s_int / 32.0).long(), 0, 255)
        g_q = (self.inv_norm_lut[idx] / 64.0).unsqueeze(-1)
        g_ste = g_fp32 + (g_q - g_fp32).detach()
        return g_ste if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * g_fp32 + self.q_blend * g_ste)

    def _lookup_emb_lut_16(self) -> torch.Tensor:
        """Return 16-entry quantized EMB_LUT in real [-1..1] matching Flash EMB_LUT[0..15]."""
        if self.cfg.tied_emb_lm:
            lut15 = fake_quant_signed(self.emb_lut_15, ACT_SCALE, 127)
            # Sign-mag nibble order: 0->0, 1..7->+1..+7, 8->0, 9..15->-1..-7
            pos = lut15[8:15]                 # +1..+7
            neg = torch.flip(lut15[0:7], [0]) # -1..-7
            z = lut15[7:8]
            return torch.cat([z, pos, z, neg], dim=0)
        return fake_quant_signed(self.emb_lut_16, ACT_SCALE, 127)

    def _embed_tokens(self, input_ids: torch.Tensor) -> torch.Tensor:
        if self.cfg.tied_emb_lm:
            assert self.shared_weight is not None and self.emb_fp32_scale is not None
            w_sel = F.embedding(input_ids, self.shared_weight)
            if self.q_blend <= 0.0:
                return torch.clamp(w_sel * self.emb_fp32_scale, -1.0, 1.0)
            hw_step, _, _ = self.lm_head.compute_hw_step()
            s_sel = F.embedding(input_ids, hw_step) if self.cfg.per_row_lm_scale else hw_step
            u = torch.clamp(w_sel / s_sel, -7.0, 7.0)
            lut15 = fake_quant_signed(self.emb_lut_15, ACT_SCALE, 127)
            idx = torch.round(u.detach()).long() + 7
            q = lut15[idx]
            slope = ((lut15[14] - lut15[0]) / 14.0).detach().clamp(min=0.02)
            proxy = u * slope
            y = proxy + (q - proxy.detach())
            if self.q_blend < 1.0:
                fp = torch.clamp(w_sel * self.emb_fp32_scale, -1.0, 1.0)
                return (1.0 - self.q_blend) * fp + self.q_blend * y
            return y

        assert self.emb is not None
        x = self.emb(input_ids)
        if self.q_blend <= 0.0:
            return x
        lut16 = fake_quant_signed(self.emb_lut_16, ACT_SCALE, 127)
        idx = (x.detach().unsqueeze(-1) - lut16.detach()).abs().argmin(dim=-1)
        q = lut16[idx]
        y = x + (q - x.detach())
        return y if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * x + self.q_blend * y)

    def _quant_with_lut16(self, x: torch.Tensor, lut16: torch.Tensor) -> torch.Tensor:
        if self.q_blend <= 0.0:
            return x
        idx = (x.detach().unsqueeze(-1) - lut16.detach()).abs().argmin(dim=-1)
        q = lut16[idx]
        y = x + (q - x.detach())
        return y if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * x + self.q_blend * y)

    def _fq(self, x: torch.Tensor) -> torch.Tensor:
        if self.q_blend <= 0.0:
            return x
        xq = fake_quant_signed(x, ACT_SCALE, 127)
        return xq if self.q_blend >= 1.0 else ((1.0 - self.q_blend) * x + self.q_blend * xq)

    def forward(
        self,
        input_ids: torch.Tensor,
        col_ids: Optional[torch.Tensor] = None,
        row_ids: Optional[torch.Tensor] = None,
        h_init: Optional[List[torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, List[torch.Tensor]]:
        e = self._embed_tokens(input_ids)  # (B, T, D)
        x = e

        # 1. Flash-fetched k=3 causal depthwise conv at Layer 0
        if self.cfg.use_conv_l0 and self.conv_w1 is not None and self.conv_w2 is not None:
            B, T, D = e.shape
            w1 = self._fq(self.conv_w1)
            w2 = self._fq(self.conv_w2)
            # Tap 1 (e_{t-1})
            e_m1 = torch.zeros_like(e)
            if T > 1:
                e_m1[:, 1:, :] = e[:, :-1, :]
            # Tap 2 (e_{t-2})
            e_m2 = torch.zeros_like(e)
            if T > 2:
                e_m2[:, 2:, :] = e[:, :-2, :]
            if self.q_blend > 0.0:
                t1 = fake_quant_mul_q7(w1, e_m1)
                t2 = fake_quant_mul_q7(w2, e_m2)
                if self.q_blend < 1.0:
                    t1 = (1.0 - self.q_blend) * (w1 * e_m1) + self.q_blend * t1
                    t2 = (1.0 - self.q_blend) * (w2 * e_m2) + self.q_blend * t2
            else:
                t1 = w1 * e_m1
                t2 = w2 * e_m2
            # Match hardware two-step sequential clamp: clamp(clamp(e + t1) + t2)
            x = self._fq(e + t1)
            x = self._fq(x + t2)

        # 2. CUR_COL / CUR_ROW INT4 position embeddings
        if self.cfg.use_pos_emb and self.pos_lut_16 is not None and self.col_emb is not None and self.row_emb is not None:
            assert col_ids is not None and row_ids is not None
            pos_lut = fake_quant_signed(self.pos_lut_16, ACT_SCALE, 127)
            c_raw = F.embedding(col_ids, self.col_emb)
            r_raw = F.embedding(row_ids, self.row_emb)
            c_q = self._quant_with_lut16(c_raw, pos_lut)
            r_q = self._quant_with_lut16(r_raw, pos_lut)
            x = self._fq(x + c_q)
            x = self._fq(x + r_q)

        # 3. Per-subreddit learned h_init (quantized via EMB_LUT[16])
        if h_init is None and self.cfg.use_h_init and self.h_init_table is not None:
            slots = sub_tok_to_slot(input_ids[:, 0])  # (B,)
            lut16 = self._lookup_emb_lut_16()
            h_sub = self.h_init_table[slots]          # (B, L, D)
            h_sub_q = self._quant_with_lut16(h_sub, lut16)
            h_init = [h_sub_q[:, l, :] for l in range(self.cfg.n_layers)]

        # 4. SSM Layers
        h_out: List[torch.Tensor] = []
        for idx, layer in enumerate(self.layers):
            hi = None if h_init is None else h_init[idx]
            x, hl = layer(x, hi, self._compute_prenorm_gain)
            h_out.append(hl)

        # 5. INT4 LM Head (with optional Pre-Norm scale folding & weight tying)
        g_lm = self._compute_prenorm_gain(x) if self.cfg.use_prenorm else None
        logits = self.lm_head(x, g_prenorm=g_lm, ext_weight=self.shared_weight)
        return logits, h_out

    @torch.no_grad()
    def export_emb_lut_16(self) -> List[int]:
        if self.cfg.tied_emb_lm:
            lut15 = torch.round(torch.clamp(self.emb_lut_15.detach().cpu().float() * ACT_SCALE, -127.0, 127.0)).to(torch.int32).tolist()
            # 0->0(idx7), 1..7->+1..+7(idx8..14), 8->0(idx7), 9..15->-1..-7(idx6..0)
            return [lut15[7]] + lut15[8:15] + [lut15[7]] + list(reversed(lut15[0:7]))
        lut16 = torch.round(torch.clamp(self.emb_lut_16.detach().cpu().float() * ACT_SCALE, -127.0, 127.0)).to(torch.int32).tolist()
        return [int(v) for v in lut16]

    def count_params(self) -> Dict[str, int]:
        emb_p = 0 if self.cfg.tied_emb_lm else (self.cfg.vocab_size * self.cfg.d_model)
        lm_p = self.cfg.vocab_size * self.cfg.d_model
        i4_p = lm_p + emb_p
        tern_p = 0
        bias_p = self.lm_head.bias.numel()
        extra_p = 0
        for layer in self.layers:
            mats = [layer.w_z, layer.w_h, layer.w_o, *layer.ffn_ups, *layer.ffn_dns]
            if layer.ffn_gates is not None:
                mats.extend(layer.ffn_gates)
            for m in mats:
                n = m.in_features * m.out_features
                if m.is_int4:
                    i4_p += n
                else:
                    tern_p += n
                bias_p += m.bias.numel()
            if layer.u_z is not None:
                extra_p += 2 * self.cfg.d_model
        if self.conv_w1 is not None:
            extra_p += 2 * self.cfg.d_model
        if self.h_init_table is not None:
            extra_p += self.h_init_table.numel()
        if self.col_emb is not None and self.row_emb is not None:
            extra_p += self.col_emb.numel() + self.row_emb.numel()
        return {
            "int4_weights": i4_p,
            "ternary_weights": tern_p,
            "biases": bias_p,
            "extra_params": extra_p,
            "total_params": i4_p + tern_p + bias_p + extra_p,
        }
