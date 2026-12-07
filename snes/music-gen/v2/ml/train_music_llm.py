"""1.58-Bit QAT MinGRU Trainer, 64-Bar Macro-Arc Evaluator & Exporter (SMUS v2).

Trains a 2-layer pure-integer 1.58-bit MinGRU + ReLU FFN (L=2, D=64, D_ff=64,
V=112, M_out=96, 30 tokens/bar, 22,006 B = 0x55F6 single-bank binary) on Apple
Silicon MPS GPU with:
  - Exact 33-token-per-bar stream alignment ([STYLE, SECTION, POS] + bar[0..29])
  - Slot-masked weighted Cross-Entropy matching SLOT_BOUNDS[0..29] verbatim
  - Multi-timescale Chrono gate-bias initialization (fast slot / medium phrase / slow macro-arc)
  - 50% persistent-state carry-over across 16-bar batches for infinite 64+ bar stability
  - Pure-integer 64-bar continuous macro-arc rollout selection across all 8 styles + live morph
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from ref_music import (
    ARC_LEN,
    D_FF,
    D_MODEL,
    M_OUT,
    N_LAYERS,
    N_STYLES,
    POS_TOK_BASE,
    SECTION_TOK_BASE,
    SLOT_BOUNDS,
    STYLE_NAMES,
    STYLE_TOK_BASE,
    TEMP_NAMES,
    TOKENS_PER_BAR,
    TOTAL_BYTES,
    VOCAB_SIZE,
    LayerBlocks,
    SMUSModel,
    TernaryBlock,
    build_exp_luts,
    build_sigmoid_lut,
    build_tanh_lut,
    evaluate_stream,
    export_golden,
    generate_stream,
    render_bars_to_wav,
    render_piano_roll_showcase,
    verify_all_ai_brr_patches,
)

ACT_SCALE = 127.0    # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0    # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0   # Q3.4 logits in [-127, 127]
PAD_TGT = -100
BAR_STREAM_LEN = TOKENS_PER_BAR + 3  # 33 tokens per bar: [STYLE, SECTION, POS, b0..b29]
BARS_PER_SEQ = ARC_LEN               # 16 bars per macro-arc symphony
SEQ_LEN = BARS_PER_SEQ * BAR_STREAM_LEN  # 528


def ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_i8(x: torch.Tensor, scale: float) -> torch.Tensor:
    q = ste_round(torch.clamp(x * scale, -127.0, 127.0))
    return q / scale


class TernaryLinearQAT(nn.Module):
    """BitNet b1.58 ternary linear layer matching exact GSU-2 FMULT; ROL scaling."""

    def __init__(self, in_features: int, out_features: int, in_scale: float, out_scale: float):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.in_scale = in_scale
        self.out_scale = out_scale

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        init_alpha = 1.5 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_alpha)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_params(self) -> Tuple[torch.Tensor, torch.Tensor, int]:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        mult_f = torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0), 1.0, 32767.0)
        hw_gamma_val = (mult_f / 32768.0) * (self.in_scale / self.out_scale)
        hw_gamma = eff_gamma + (hw_gamma_val - eff_gamma.detach())
        return w_q, hw_gamma, int(mult_f.item())

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        if not qat:
            y = F.linear(x, self.weight, self.bias)
            return torch.clamp(y, -127.0 / self.out_scale, 127.0 / self.out_scale)

        w_q, hw_gamma, _ = self._quant_params()
        b_q = fake_quant_i8(self.bias, self.out_scale)
        y = F.linear(x, w_q * hw_gamma, b_q)
        return fake_quant_i8(y, self.out_scale)

    @torch.no_grad()
    def export_block(self) -> TernaryBlock:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_t = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8).cpu().tolist()
        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        mult_q15 = int(torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0), 1.0, 32767.0).item())
        bias_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return TernaryBlock(
            rows=self.out_features,
            cols=self.in_features,
            weights=w_t,
            bias=bias_i8,
            mult_q15=mult_q15,
        )


class MinGRULayerQAT(nn.Module):
    def __init__(self, d_model: int, d_ff: int):
        super().__init__()
        self.w_z = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_h = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_o = TernaryLinearQAT(d_model, d_model, ACT_SCALE, ACT_SCALE)
        self.w_up = TernaryLinearQAT(d_model, d_ff, ACT_SCALE, ACT_SCALE)
        self.w_dn = TernaryLinearQAT(d_ff, d_model, ACT_SCALE, ACT_SCALE)

        # Multi-timescale Chrono gate-bias init:
        #   ch 0..23:  fast (30-slot tracking, chord/bass/expr lock)
        #   ch 24..47: medium (2-4 bar motif & section dynamics)
        #   ch 48..63: slow (style identity & 16-64+ bar macro song arc)
        with torch.no_grad():
            self.w_z.bias[:24].uniform_(-0.3, 0.8)
            self.w_z.bias[24:48].uniform_(-2.3, -1.0)
            self.w_z.bias[48:].uniform_(-4.2, -3.0)

    def forward(
        self,
        x: torch.Tensor,
        qat: bool,
        h_init: Optional[torch.Tensor] = None,
        drop_p: float = 0.0,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        B, T_seq, D = x.shape
        z_pre = self.w_z(x, qat=qat)
        h_pre = self.w_h(x, qat=qat)

        z = torch.sigmoid(z_pre)
        ht = torch.tanh(h_pre)
        if qat:
            z = ste_round(z * 255.0) / 255.0
            ht = fake_quant_i8(ht, ACT_SCALE)

        h_cur = torch.zeros((B, D), device=x.device, dtype=x.dtype) if h_init is None else h_init
        h_list = []
        for t in range(T_seq):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h_cur = (1.0 - zt) * h_cur + zt * htt
            if qat:
                h_cur = fake_quant_i8(h_cur, ACT_SCALE)
            h_list.append(h_cur)
        h_seq = torch.stack(h_list, dim=1)

        o = self.w_o(h_seq, qat=qat)
        if drop_p > 0.0 and self.training:
            o = F.dropout(o, p=drop_p, training=True)
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        u = F.relu(self.w_up(x, qat=qat))
        if drop_p > 0.0 and self.training:
            u = F.dropout(u, p=drop_p, training=True)
        d = self.w_dn(u, qat=qat)
        x = torch.clamp(x + d, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        return x, h_cur

    @torch.no_grad()
    def export_layer(self) -> LayerBlocks:
        return LayerBlocks(
            w_z=self.w_z.export_block(),
            w_h=self.w_h.export_block(),
            w_o=self.w_o.export_block(),
            w_up=self.w_up.export_block(),
            w_dn=self.w_dn.export_block(),
        )


class MusicMinGRULLM(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

    def forward(
        self,
        tokens: torch.Tensor,
        qat: bool = True,
        h_inits: Optional[List[torch.Tensor]] = None,
        drop_p: float = 0.0,
    ) -> Tuple[torch.Tensor, List[torch.Tensor]]:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        h_finals: List[torch.Tensor] = []
        for idx, lyr in enumerate(self.layers):
            hi = None if h_inits is None else h_inits[idx]
            x, hf = lyr(x, qat=qat, h_init=hi, drop_p=drop_p)
            h_finals.append(hf)
        logits = self.lm_head(x, qat=qat)
        return logits, h_finals

    @torch.no_grad()
    def export_smus(self) -> SMUSModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return SMUSModel(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_luts=build_exp_luts(),
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


def build_slot_mask_and_weights(device: torch.device) -> Tuple[torch.Tensor, torch.Tensor]:
    """Build [SEQ_LEN, M_OUT] additive logit mask and [SEQ_LEN] loss weights."""
    mask = torch.zeros((SEQ_LEN, M_OUT), dtype=torch.float32, device=device)
    weights = torch.zeros((SEQ_LEN,), dtype=torch.float32, device=device)

    for b in range(BARS_PER_SEQ):
        base = b * BAR_STREAM_LEN
        # offset 0: STYLE_TOK -> no target
        # offset 1: SECTION_TOK -> no target
        # offset 2..31: predicts bar[0..29]
        for pos in range(TOKENS_PER_BAR):
            t = base + 2 + pos
            lo, hi = SLOT_BOUNDS[pos]
            mask[t, :] = -1e4
            mask[t, lo : hi + 1] = 0.0
            if pos in (0, 1):        # CHORD_H1, CHORD_H2
                weights[t] = 2.2
            elif pos == 3:           # DYN_GROOVE (macro section arc!)
                weights[t] = 2.0
            elif pos in (4, 5):      # AI_TIMBRE_VOWEL, AI_VOICE_ROLE
                weights[t] = 1.8
            elif pos in (6, 7, 8, 9):  # DRUM_B0..B3
                weights[t] = 1.3
            elif pos in (10, 14):    # BASS beats 1 & 3
                weights[t] = 1.7
            elif pos in (18, 22):    # LEAD beats 1 & 3
                weights[t] = 1.5
            elif pos >= 26:          # LEAD_EXPR_B0..B3
                weights[t] = 1.3
            else:
                weights[t] = 1.0
        # offset 32: bar[29] tail commit -> no target
    return mask, weights


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor]:
    data = json.loads(path.read_text())
    xs: List[List[int]] = []
    ys: List[List[int]] = []

    for rec in data["records"]:
        styles: List[int] = rec["styles"]
        sections: List[int] = rec["sections"]
        ppos_list: List[int] = rec["phrase_pos"]
        bars: List[List[int]] = rec["bars"]
        assert len(styles) == BARS_PER_SEQ and len(bars) == BARS_PER_SEQ

        inp: List[int] = []
        tgt: List[int] = []
        for bi in range(BARS_PER_SEQ):
            s_id = int(styles[bi])
            sec_id = int(sections[bi])
            ppos = int(ppos_list[bi])
            bar = [int(v) for v in bars[bi]]
            assert len(bar) == TOKENS_PER_BAR
            # [STYLE, SECTION, POS, bar[0..29]] -> 33 tokens
            inp.append(STYLE_TOK_BASE + s_id)
            inp.append(SECTION_TOK_BASE + sec_id)
            inp.append(POS_TOK_BASE + ppos)
            inp.extend(bar)

            # Targets: PAD on STYLE, PAD on SECTION, bar[0..29] on POS..bar[28], PAD on bar[29]
            tgt.append(PAD_TGT)
            tgt.append(PAD_TGT)
            tgt.extend(bar)
            tgt.append(PAD_TGT)

        assert len(inp) == SEQ_LEN and len(tgt) == SEQ_LEN
        xs.append(inp)
        ys.append(tgt)

    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long)


def evaluate_macro_all_styles(
    smus: SMUSModel,
    temp_idx: int = 1,
    n_bars: int = 64,
) -> Dict[str, object]:
    """Run full pure-integer 64-bar continuous macro-arc rollouts in ALL 8 styles + 16-bar morph."""
    per_style: Dict[str, Dict[str, float]] = {}
    agg_cons, agg_lead, agg_bass, agg_chord = [], [], [], []
    agg_contrast, agg_uniq, agg_nonsil, agg_choir, agg_expr = [], [], [], [], []

    for s_id in range(N_STYLES):
        bars, _, _ = generate_stream(smus, [s_id] * n_bars, seed_u16=300 + s_id, temp_idx=temp_idx)
        m = evaluate_stream(bars, [s_id] * n_bars)
        per_style[STYLE_NAMES[s_id]] = m
        agg_cons.append(m["scale_consonance"])
        agg_lead.append(m["lead_scale_acc"])
        agg_bass.append(m["bass_chord_acc"])
        agg_chord.append(m["style_chord_acc"])
        agg_contrast.append(m["section_energy_contrast"])
        agg_uniq.append(m["unique_bar_ratio"])
        agg_nonsil.append(m["non_silent_bar_rate"])
        agg_choir.append(m["ai_choir_active_rate"])
        agg_expr.append(m["lead_expr_rate"])

    # Live 16-bar style-morph rollout across 4 styles (NO state reset)
    morph_styles = [0] * 4 + [1] * 4 + [2] * 4 + [3] * 4
    morph_bars, _, _ = generate_stream(smus, morph_styles, seed_u16=42, temp_idx=temp_idx)
    morph_m = evaluate_stream(morph_bars, morph_styles)

    mean_cons = sum(agg_cons) / N_STYLES
    mean_lead = sum(agg_lead) / N_STYLES
    mean_bass = sum(agg_bass) / N_STYLES
    mean_chord = sum(agg_chord) / N_STYLES
    mean_contrast = sum(agg_contrast) / N_STYLES
    mean_uniq = sum(agg_uniq) / N_STYLES
    mean_nonsil = sum(agg_nonsil) / N_STYLES
    mean_choir = sum(agg_choir) / N_STYLES
    mean_expr = sum(agg_expr) / N_STYLES

    score = (
        0.30 * mean_cons
        + 0.20 * mean_contrast
        + 0.15 * mean_bass
        + 0.15 * mean_chord
        + 0.10 * min(1.0, mean_uniq / 0.95)
        + 0.10 * mean_nonsil
    )

    return {
        "temp_idx": temp_idx,
        "temp_name": TEMP_NAMES[temp_idx],
        "n_bars_per_style": n_bars,
        "composite_score": round(score, 4),
        "mean_scale_consonance": round(mean_cons, 4),
        "mean_lead_scale_acc": round(mean_lead, 4),
        "mean_bass_chord_acc": round(mean_bass, 4),
        "mean_style_chord_acc": round(mean_chord, 4),
        "mean_section_energy_contrast": round(mean_contrast, 4),
        "mean_unique_bar_ratio": round(mean_uniq, 4),
        "mean_non_silent_bar_rate": round(mean_nonsil, 4),
        "mean_ai_choir_active_rate": round(mean_choir, 4),
        "mean_lead_expr_rate": round(mean_expr, 4),
        "morph_16bar": morph_m,
        "per_style": per_style,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train SMUS v2 1.58-Bit MinGRU on MPS")
    parser.add_argument("--corpus", type=Path, default=Path("snes-ai-music/ml/out/corpus.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("snes-ai-music/ml/out"))
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--warmup-epochs", type=int, default=7)
    parser.add_argument("--batch-size", type=int, default=512)
    parser.add_argument("--lr", type=float, default=4.5e-3)
    parser.add_argument("--seed", type=int, default=1994)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training SMUS v2 (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, tok/bar={TOKENS_PER_BAR}) on {device}")

    t0 = time.time()
    X, Y = load_corpus(args.corpus)
    N = X.shape[0]
    n_val = max(256, int(N * 0.05))
    X_tr, Y_tr = X[:-n_val], Y[:-n_val]
    X_va, Y_va = X[-n_val:], Y[-n_val:]
    print(f"Loaded {N} 16-bar symphonies ({X_tr.shape[0]} train / {X_va.shape[0]} val, seq_len={SEQ_LEN}, 2x8-bar TBPTT) in {time.time()-t0:.1f}s")

    model = MusicMinGRULLM().to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Model parameters: {n_params:,}")

    slot_mask, slot_weights = build_slot_mask_and_weights(device)
    half_len = SEQ_LEN // 2  # 8 bars = 264 tokens per TBPTT chunk
    sm_chunks = (slot_mask[:half_len], slot_mask[half_len:])
    sw_chunks = (slot_weights[:half_len], slot_weights[half_len:])
    sw_norms = (sw_chunks[0].sum(), sw_chunks[1].sum())

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=2e-4)

    best_score = -1.0
    best_smus: Optional[SMUSModel] = None
    best_eval: Optional[Dict[str, object]] = None
    best_epoch = 0

    prev_h_pool: Optional[List[torch.Tensor]] = None

    for epoch in range(1, args.epochs + 1):
        qat = epoch > args.warmup_epochs
        model.train()
        perm = torch.randperm(X_tr.shape[0])
        tr_loss_sum = 0.0
        n_steps = 0
        ep_t0 = time.time()

        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = perm[start : start + args.batch_size]
            xb_full = X_tr[idx].to(device)
            yb_full = Y_tr[idx].to(device)
            B = xb_full.shape[0]

            # 50% persistent-state carry-over across 16-bar symphonies for infinite 64+ bar stability!
            h_cur: Optional[List[torch.Tensor]] = None
            if prev_h_pool is not None and prev_h_pool[0].shape[0] >= B:
                rperm = torch.randperm(prev_h_pool[0].shape[0], device=device)[:B]
                keep_mask = (torch.rand((B, 1), device=device) < 0.50).float()
                h_cur = [h_l[rperm] * keep_mask for h_l in prev_h_pool]

            # 2 x 8-bar TBPTT across each 16-bar symphony (exact h carried bar 7 -> bar 8!)
            for ci in range(2):
                s0 = ci * half_len
                s1 = s0 + half_len
                xb = xb_full[:, s0:s1]
                yb = yb_full[:, s0:s1]

                logits, h_finals = model(xb, qat=qat, h_inits=h_cur, drop_p=0.05 if not qat else 0.0)
                h_cur = [hf.detach() for hf in h_finals]

                masked_logits = logits + sm_chunks[ci].unsqueeze(0)
                per_tok_loss = F.cross_entropy(
                    masked_logits.reshape(-1, M_OUT),
                    yb.reshape(-1),
                    ignore_index=PAD_TGT,
                    reduction="none",
                ).reshape(B, half_len)
                loss = (per_tok_loss * sw_chunks[ci].unsqueeze(0)).sum() / (B * sw_norms[ci])

                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()

                tr_loss_sum += float(loss.item())
                n_steps += 1

            prev_h_pool = h_cur

        scheduler.step()

        model.eval()
        with torch.no_grad():
            va_loss_sum = 0.0
            va_n = 0
            for start in range(0, X_va.shape[0], args.batch_size):
                xb_full = X_va[start : start + args.batch_size].to(device)
                yb_full = Y_va[start : start + args.batch_size].to(device)
                B = xb_full.shape[0]
                h_va: Optional[List[torch.Tensor]] = None
                for ci in range(2):
                    s0 = ci * half_len
                    s1 = s0 + half_len
                    logits, h_va = model(xb_full[:, s0:s1], qat=qat, h_inits=h_va)
                    masked_logits = logits + sm_chunks[ci].unsqueeze(0)
                    per_tok_loss = F.cross_entropy(
                        masked_logits.reshape(-1, M_OUT),
                        yb_full[:, s0:s1].reshape(-1),
                        ignore_index=PAD_TGT,
                        reduction="none",
                    ).reshape(B, half_len)
                    va_loss_sum += float((per_tok_loss * sw_chunks[ci].unsqueeze(0)).sum().item() / (B * sw_norms[ci]))
                    va_n += 1

        tr_loss = tr_loss_sum / max(1, n_steps)
        va_loss = va_loss_sum / max(1, va_n)
        dt = time.time() - ep_t0
        phase = "QAT" if qat else "FP32"
        msg = f"Epoch {epoch:02d}/{args.epochs} [{phase}] tr={tr_loss:.4f} va={va_loss:.4f} ({dt:.1f}s)"

        # Evaluate true exported pure-integer SMUSModel on 32-bar macro-arcs during training (64-bar at end!)
        if qat and (epoch in (args.warmup_epochs + 2, args.epochs) or epoch % 5 == 0):
            smus_cand = model.export_smus()
            ev = evaluate_macro_all_styles(smus_cand, temp_idx=1, n_bars=32)
            sc = float(ev["composite_score"])
            msg += (
                f" | INT8 32-bar: score={sc:.4f} cons={ev['mean_scale_consonance']:.3f}"
                f" contrast={ev['mean_section_energy_contrast']:.3f}"
                f" bass={ev['mean_bass_chord_acc']:.3f} chord={ev['mean_style_chord_acc']:.3f}"
                f" uniq={ev['mean_unique_bar_ratio']:.3f}"
            )
            if sc > best_score:
                best_score = sc
                best_smus = smus_cand
                best_eval = ev
                best_epoch = epoch
                msg += "  *BEST*"
        print(msg, flush=True)

    assert best_smus is not None and best_eval is not None

    # Export final artifacts
    args.out_dir.mkdir(parents=True, exist_ok=True)
    bin_bytes = best_smus.pack()
    assert len(bin_bytes) == TOTAL_BYTES and len(bin_bytes) < 36864
    reloaded = SMUSModel.unpack(bin_bytes)
    assert reloaded.pack() == bin_bytes

    bin_path = args.out_dir / "music_llm.bin"
    bin_path.write_bytes(bin_bytes)
    print(f"\nExported {bin_path} ({len(bin_bytes):,} B = 0x{len(bin_bytes):04X}, best_epoch={best_epoch})")

    # Export golden manifest (includes all 8 AI_TIMBRE_VOWEL 72-byte BRR golden vectors!)
    golden_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(reloaded, bin_bytes, golden_path)
    print(f"Exported {golden_path} (CRC16=0x{manifest['crc16']:04X})")

    # Full 64-bar continuous macro-arc evaluation across ALL 8 styles x ALL 4 temperatures!
    print("Running full 64-bar continuous macro-arc evaluations across all 4 temperatures...", flush=True)
    temp_evals = {}
    for t_idx in range(4):
        temp_evals[TEMP_NAMES[t_idx]] = evaluate_macro_all_styles(reloaded, temp_idx=t_idx, n_bars=64)

    brr_audit = verify_all_ai_brr_patches()
    macs_sliced = int(manifest["hyperparams"]["macs_per_bar_sliced"])  # type: ignore[index]
    metrics = {
        "format": "SMUS_v2",
        "best_epoch": best_epoch,
        "total_bytes": len(bin_bytes),
        "crc16": f"0x{manifest['crc16']:04X}",
        "bin_sha256": manifest["bin_sha256"],
        "macs_per_bar_sliced": macs_sliced,
        "macs_per_bar_full": manifest["hyperparams"]["macs_per_bar_full"],  # type: ignore[index]
        "est_superfx_neural_sec_bsnes": round(macs_sliced / 1_186_000.0, 3),
        "est_superfx_brr_synth_sec_bsnes": 0.002,
        "est_superfx_total_sec_bsnes": round(macs_sliced / 1_186_000.0 + 0.002, 3),
        "ai_brr_snr_audit": brr_audit,
        "balanced_64bar": temp_evals["BALANCED"],
        "all_temps_64bar_summary": {
            name: {
                "composite_score": ev["composite_score"],
                "mean_scale_consonance": ev["mean_scale_consonance"],
                "mean_section_energy_contrast": ev["mean_section_energy_contrast"],
                "mean_bass_chord_acc": ev["mean_bass_chord_acc"],
                "mean_style_chord_acc": ev["mean_style_chord_acc"],
                "mean_unique_bar_ratio": ev["mean_unique_bar_ratio"],
                "mean_non_silent_bar_rate": ev["mean_non_silent_bar_rate"],
                "mean_ai_choir_active_rate": ev["mean_ai_choir_active_rate"],
                "mean_lead_expr_rate": ev["mean_lead_expr_rate"],
            }
            for name, ev in temp_evals.items()
        },
    }
    metrics_path = args.out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2))
    print(f"Exported {metrics_path}")
    print("BALANCED 64-bar summary:")
    print(json.dumps(metrics["all_temps_64bar_summary"]["BALANCED"], indent=2))

    # Render 16-bar macro-arc showcase PNG (+ live AI BRR waveforms + 8 styles + 12-bar live morph!)
    macro_bars16, _, _ = generate_stream(reloaded, [0] * 16, seed_u16=100, temp_idx=1)
    style_streams = {
        entry["style_id"]: entry["bars"]
        for entry in manifest["style_rollouts_8bar"]  # type: ignore[index]
    }
    morph_entry = manifest["morph_rollout_12bar"]  # type: ignore[index]
    png_path = args.out_dir / "piano_roll_showcase.png"
    render_piano_roll_showcase(
        macro_arc_bars=macro_bars16,
        macro_arc_style=0,
        style_streams=style_streams,
        morph_bars=morph_entry["bars"],
        morph_styles=morph_entry["styles"],
        out_path=png_path,
    )
    print(f"Rendered {png_path}")

    # Render lush 16-bar macro-arc stereo SNES WAV previews (with live BRR choir Voice 4 + 16th expr!)
    for name, s_id, seed in (("overworld", 0, 100), ("boss", 1, 101), ("water", 2, 102)):
        bars16, _, _ = generate_stream(reloaded, [s_id] * 16, seed_u16=seed, temp_idx=1)
        wav_path = args.out_dir / f"preview_{name}.wav"
        render_bars_to_wav(bars16, [s_id] * 16, wav_path)
        print(f"Rendered {wav_path} (16-bar macro-arc symphony, {STYLE_NAMES[s_id]})")


if __name__ == "__main__":
    main()
