#!/usr/bin/env python3
"""3-Stage Trainer & Per-Row INT8 Exporter for CHIP_HQ_v1 (1.52M Causal Transformer).

Pipeline:
  Stage 1: Pretraining on expanded local .xm/.mod tracker corpus (strict song-level val split)
  Stage 2: SFT on elite chip-authentic high-hook keygen sequences
  Stage 3: Online GRPO RL (batched KV-cache rollouts on MPS) with KL anchor & diversity guard
  Stage 4: Per-row INT8 quantization -> chiptune_hq.bin (CHQ1 format + CRC-32) + parity golden file
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

SNES_ML_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml")
sys.path.insert(0, str(SNES_ML_DIR))

from ref_chiptune import (  # noqa: E402
    AMIN_HARM_PCS,
    ARP_STYLE_BASE,
    BASS_WORD_BASE,
    CHORD_BASE,
    DRUM_GROOVE_BASE,
    DUR_FX_TABLE,
    M_OUT,
    MEL_DUR_BASE,
    MEL_PITCH_BASE,
    MEL_REST_TOK,
    N_ARP_STYLES,
    N_BASS_WORDS,
    N_CHORDS,
    N_DRUM_GROOVE,
    N_DRUM_WORDS,
    N_MEL_DUR_FX,
    N_MEL_PITCHES,
    ROLE_ARP,
    ROLE_BASS_A,
    ROLE_BASS_B,
    ROLE_CHORDS_A,
    ROLE_CHORDS_B,
    ROLE_COUNTER,
    ROLE_DRUM_FILL,
    ROLE_DRUMS_A,
    ROLE_DRUMS_B,
    ROLE_LEAD_A,
    ROLE_LEAD_AP,
    ROLE_LEAD_B,
    ROLE_OUTRO,
    VOCAB_SIZE,
    ComposedSong,
    VocabTables,
    decode_bass_aram,
    decode_chords_aram,
    decode_drums_1bar,
    decode_drums_4bar,
    decode_melody_bar,
)
from train_chiptune import (  # noqa: E402
    PAD_TGT,
    annotate_sequence,
    build_slot_mask_table,
    score_composed_song,
)

# =============================================================================
# CHQ1 Architecture Constants (CHIP_HQ_v3: ~1.31M params, fast & well-regularized)
# =============================================================================

CHQ_MAGIC = b"CHQ1"
CHQ_VERSION = 1
N_LAYERS = 6
D_MODEL = 128
N_HEADS = 4
HEAD_DIM = D_MODEL // N_HEADS  # 32 (even, divisible by 2)
D_FF = 384
MAX_SEQ_LEN = 512
ROPE_THETA = 10000.0
RMS_EPS = 1e-5

DEFAULT_DATASET = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train/hq_dataset.json")
CKPT_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train")
OUT_BIN = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/chiptune/chiptune_hq.bin")
OUT_METRICS = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/chiptune/hq_metrics.json")
OUT_GOLDEN = Path("/Users/dcower/.gemini/antigravity/brain/ae7f4845-fa5b-4f3c-af27-7d8269006e84/scratch/hq_golden.json")
LOCKED_VOCAB = SNES_ML_DIR / "out" / "vocab_tables.bin"
SNES_METRICS = SNES_ML_DIR / "out" / "train_metrics.json"


# =============================================================================
# Model Definition (RMSNorm + RoPE + Causal MHA + SwiGLU)
# =============================================================================


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = RMS_EPS):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(dim))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        rms = torch.rsqrt(x.pow(2).mean(dim=-1, keepdim=True) + self.eps)
        return x * rms * self.weight


def build_rope_tables(max_seq_len: int, head_dim: int, theta: float = ROPE_THETA) -> Tuple[torch.Tensor, torch.Tensor]:
    half = head_dim // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, half, dtype=torch.float32) * 2.0 / head_dim))
    pos = torch.arange(0, max_seq_len, dtype=torch.float32)
    freqs = torch.outer(pos, inv_freq)  # [max_seq_len, half]
    return torch.cos(freqs), torch.sin(freqs)


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    """Split-half RoPE: x [B, H, T, D], cos/sin [T, D/2]."""
    half = x.shape[-1] // 2
    x0 = x[..., :half]
    x1 = x[..., half:]
    c = cos.unsqueeze(0).unsqueeze(0)
    s = sin.unsqueeze(0).unsqueeze(0)
    return torch.cat([x0 * c - x1 * s, x0 * s + x1 * c], dim=-1)


class TransformerBlock(nn.Module):
    def __init__(self, d_model: int, n_heads: int, d_ff: int, dropout: float):
        super().__init__()
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.rms_att = RMSNorm(d_model)
        self.wq = nn.Linear(d_model, d_model, bias=False)
        self.wk = nn.Linear(d_model, d_model, bias=False)
        self.wv = nn.Linear(d_model, d_model, bias=False)
        self.wo = nn.Linear(d_model, d_model, bias=False)
        self.attn_drop = nn.Dropout(dropout)
        self.resid_drop = nn.Dropout(dropout)

        self.rms_ffn = RMSNorm(d_model)
        self.w_gate = nn.Linear(d_model, d_ff, bias=False)
        self.w_up = nn.Linear(d_model, d_ff, bias=False)
        self.w_down = nn.Linear(d_ff, d_model, bias=False)
        self.ffn_drop = nn.Dropout(dropout)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        causal_mask: torch.Tensor,
    ) -> torch.Tensor:
        B, T, D = x.shape
        h = self.rms_att(x)
        q = self.wq(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        v = self.wv(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)

        q = apply_rope(q, cos, sin)
        k = apply_rope(k, cos, sin)

        att = torch.matmul(q, k.transpose(-2, -1)) * (1.0 / math.sqrt(self.head_dim))
        att = att + causal_mask[:, :, :T, :T]
        att = F.softmax(att, dim=-1)
        att = self.attn_drop(att)
        out = torch.matmul(att, v).transpose(1, 2).contiguous().view(B, T, D)
        x = x + self.resid_drop(self.wo(out))

        hf = self.rms_ffn(x)
        ff = F.silu(self.w_gate(hf)) * self.w_up(hf)
        ff = self.ffn_drop(self.w_down(ff))
        return x + ff

    def forward_step(
        self,
        x: torch.Tensor,
        pos: int,
        cos_pos: torch.Tensor,
        sin_pos: torch.Tensor,
        k_cache: torch.Tensor,
        v_cache: torch.Tensor,
    ) -> torch.Tensor:
        """Single-token KV-cached step: x [B, D], k_cache/v_cache [B, H, max_seq, head_dim]."""
        B, D = x.shape
        h = self.rms_att(x)
        q = self.wq(h).view(B, self.n_heads, self.head_dim)
        k = self.wk(h).view(B, self.n_heads, self.head_dim)
        v = self.wv(h).view(B, self.n_heads, self.head_dim)

        half = self.head_dim // 2
        c = cos_pos.unsqueeze(0).unsqueeze(0)  # [1, 1, half]
        s = sin_pos.unsqueeze(0).unsqueeze(0)
        q = torch.cat([q[..., :half] * c - q[..., half:] * s, q[..., :half] * s + q[..., half:] * c], dim=-1)
        k = torch.cat([k[..., :half] * c - k[..., half:] * s, k[..., :half] * s + k[..., half:] * c], dim=-1)

        k_cache[:, :, pos, :] = k
        v_cache[:, :, pos, :] = v

        k_slice = k_cache[:, :, : pos + 1, :]  # [B, H, L, head_dim]
        v_slice = v_cache[:, :, : pos + 1, :]
        scores = torch.einsum("bhd,bhld->bhl", q, k_slice) * (1.0 / math.sqrt(self.head_dim))
        probs = F.softmax(scores, dim=-1)
        out = torch.einsum("bhl,bhld->bhd", probs, v_slice).contiguous().view(B, D)
        x = x + self.wo(out)

        hf = self.rms_ffn(x)
        ff = F.silu(self.w_gate(hf)) * self.w_up(hf)
        return x + self.w_down(ff)


class ChipTransformerHQ(nn.Module):
    def __init__(
        self,
        n_layers: int = N_LAYERS,
        d_model: int = D_MODEL,
        n_heads: int = N_HEADS,
        d_ff: int = D_FF,
        vocab_size: int = VOCAB_SIZE,
        m_out: int = M_OUT,
        max_seq_len: int = MAX_SEQ_LEN,
        dropout: float = 0.15,
    ):
        super().__init__()
        self.n_layers = n_layers
        self.d_model = d_model
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.d_ff = d_ff
        self.vocab_size = vocab_size
        self.m_out = m_out
        self.max_seq_len = max_seq_len

        self.emb = nn.Embedding(vocab_size, d_model)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.02)
        self.emb_drop = nn.Dropout(dropout)
        self.layers = nn.ModuleList([TransformerBlock(d_model, n_heads, d_ff, dropout) for _ in range(n_layers)])
        self.rms_final = RMSNorm(d_model)
        self.lm_head = nn.Linear(d_model, m_out, bias=True)
        nn.init.normal_(self.lm_head.weight, mean=0.0, std=0.02)
        nn.init.zeros_(self.lm_head.bias)

        # Residual projection scaling (GPT-2 style)
        for blk in self.layers:
            nn.init.normal_(blk.wq.weight, std=0.02)
            nn.init.normal_(blk.wk.weight, std=0.02)
            nn.init.normal_(blk.wv.weight, std=0.02)
            nn.init.normal_(blk.wo.weight, std=0.02 / math.sqrt(2 * n_layers))
            nn.init.normal_(blk.w_gate.weight, std=0.02)
            nn.init.normal_(blk.w_up.weight, std=0.02)
            nn.init.normal_(blk.w_down.weight, std=0.02 / math.sqrt(2 * n_layers))

        cos, sin = build_rope_tables(max_seq_len, self.head_dim, ROPE_THETA)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)
        mask = torch.full((1, 1, max_seq_len, max_seq_len), float("-inf"), dtype=torch.float32)
        mask = torch.triu(mask, diagonal=1)
        self.register_buffer("causal_mask", mask, persistent=False)

    def set_dropout(self, p: float) -> None:
        self.emb_drop.p = p
        for blk in self.layers:
            blk.attn_drop.p = p
            blk.resid_drop.p = p
            blk.ffn_drop.p = p

    def forward(self, tokens: torch.Tensor) -> torch.Tensor:
        B, T = tokens.shape
        x = self.emb_drop(self.emb(tokens))
        cos = self.rope_cos[:T]
        sin = self.rope_sin[:T]
        for blk in self.layers:
            x = blk(x, cos, sin, self.causal_mask)
        return self.lm_head(self.rms_final(x))

    def alloc_kv(self, batch_size: int, device: torch.device) -> List[Tuple[torch.Tensor, torch.Tensor]]:
        return [
            (
                torch.zeros((batch_size, self.n_heads, self.max_seq_len, self.head_dim), device=device, dtype=torch.float32),
                torch.zeros((batch_size, self.n_heads, self.max_seq_len, self.head_dim), device=device, dtype=torch.float32),
            )
            for _ in range(self.n_layers)
        ]

    @torch.no_grad()
    def forward_step(
        self,
        tok: torch.Tensor,
        pos: int,
        kv_cache: List[Tuple[torch.Tensor, torch.Tensor]],
    ) -> torch.Tensor:
        """Single-step forward: tok [B] long -> logits [B, M_OUT]."""
        x = self.emb(tok)
        cos_p = self.rope_cos[pos]
        sin_p = self.rope_sin[pos]
        for l, blk in enumerate(self.layers):
            kc, vc = kv_cache[l]
            x = blk.forward_step(x, pos, cos_p, sin_p, kc, vc)
        return self.lm_head(self.rms_final(x))


# =============================================================================
# Dataset Tensor Packing
# =============================================================================


def pack_tensors(seqs: Sequence[Sequence[int]], max_len: int) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    xs, ys, cs, ws = [], [], [], []
    for s in seqs:
        x, y, c, w = annotate_sequence(s, max_len)
        xs.append(x)
        ys.append(y)
        cs.append(c)
        ws.append(w)
    return (
        torch.tensor(xs, dtype=torch.long),
        torch.tensor(ys, dtype=torch.long),
        torch.tensor(cs, dtype=torch.long),
        torch.tensor(ws, dtype=torch.float32),
    )


def compute_val_loss(
    model: ChipTransformerHQ,
    X: torch.Tensor,
    Y: torch.Tensor,
    C: torch.Tensor,
    W: torch.Tensor,
    slot_mask_tbl: torch.Tensor,
    device: torch.device,
    batch_size: int = 64,
) -> float:
    model.eval()
    loss_sum = 0.0
    n_b = 0
    T = X.shape[1]
    with torch.no_grad():
        for start in range(0, X.shape[0], batch_size):
            xb = X[start : start + batch_size].to(device)
            yb = Y[start : start + batch_size].to(device)
            cb = C[start : start + batch_size].to(device)
            wb = W[start : start + batch_size].to(device)
            logits = model(xb) + slot_mask_tbl[cb]
            per_tok = F.cross_entropy(
                logits.reshape(-1, M_OUT),
                yb.reshape(-1),
                ignore_index=PAD_TGT,
                reduction="none",
            ).reshape(xb.shape[0], T)
            loss_sum += float(((per_tok * wb).sum() / wb.sum().clamp(min=1.0)).item())
            n_b += 1
    return loss_sum / max(1, n_b)


# =============================================================================
# Fast Batched Song Rollouts on MPS/CPU (Used for Eval & GRPO RL)
# =============================================================================


@torch.no_grad()
def batch_compose_songs(
    model: ChipTransformerHQ,
    vocab: VocabTables,
    batch_size: int,
    device: torch.device,
    temp: float = 0.72,
    top_k: int = 12,
    seed: Optional[int] = None,
    record_golden: bool = False,
) -> Tuple[List[ComposedSong], List[List[int]], List[Tuple[int, int, int, int]], Optional[List[Dict[str, Any]]]]:
    """Generate `batch_size` full 4-window songs in parallel with KV-cache.

    Returns:
      songs: list of ComposedSong
      trajs: list of raw token trajectories [len_i]
      slot_bounds_list: [(pos, lo, hi, scls), ...] for RL logp masking
      golden_steps: optional first-5-step debug trace (when record_golden=True)
    """
    was_training = model.training
    model.eval()

    gen = torch.Generator(device="cpu")
    if seed is not None:
        gen.manual_seed(seed)
    else:
        gen.seed()

    kv = model.alloc_kv(batch_size, device)
    pos = 0
    cur_tok = None
    trajs: List[List[int]] = [[] for _ in range(batch_size)]
    golden_steps: Optional[List[Dict[str, Any]]] = [] if record_golden else None

    def _feed_prefix(tok_tensor: torch.Tensor) -> None:
        nonlocal pos
        model.forward_step(tok_tensor, pos, kv)
        t_list = tok_tensor.cpu().tolist()
        for b in range(batch_size):
            trajs[b].append(t_list[b])
        pos += 1

    def _push_cond(tok_tensor: torch.Tensor) -> None:
        nonlocal cur_tok
        if cur_tok is not None:
            _feed_prefix(cur_tok)
        cur_tok = tok_tensor

    def _sample(lo: int, hi: int) -> torch.Tensor:
        nonlocal pos, cur_tok
        logits = model.forward_step(cur_tok, pos, kv)  # [B, M_OUT]
        in_list = cur_tok.cpu().tolist()
        for b in range(batch_size):
            trajs[b].append(in_list[b])
        pos += 1

        sliced = logits[:, lo : hi + 1] / max(0.05, temp)
        k = min(top_k, hi - lo + 1)
        top_v, top_i = torch.topk(sliced, k, dim=-1)
        probs = F.softmax(top_v, dim=-1).cpu()
        pick = torch.multinomial(probs, num_samples=1, generator=gen).squeeze(-1)
        chosen = top_i.cpu().gather(1, pick.unsqueeze(1)).squeeze(1) + lo

        if golden_steps is not None and len(golden_steps) < 8:
            golden_steps.append({
                "pos": pos - 1,
                "in_tok": int(in_list[0]),
                "lo": int(lo),
                "hi": int(hi),
                "logits": [round(float(x), 6) for x in logits[0, lo : hi + 1].cpu().tolist()],
                "chosen": int(chosen[0].item()),
            })
        cur_tok = chosen.to(device)
        return chosen

    def _const_tok(val: int) -> torch.Tensor:
        return torch.full((batch_size,), val, dtype=torch.long, device=device)

    def _emit_fixed(role_tok: int, count: int, lo: int, hi: int) -> List[List[int]]:
        _push_cond(_const_tok(role_tok))
        out = [[] for _ in range(batch_size)]
        for _ in range(count):
            c = _sample(lo, hi).tolist()
            for b in range(batch_size):
                out[b].append(c[b])
        return out

    def _emit_mel_bar(ch_toks_col: List[int], max_events: int, role_tok: Optional[int] = None) -> List[List[Tuple[int, int]]]:
        if role_tok is not None:
            _push_cond(_const_tok(role_tok))
        _push_cond(torch.tensor(ch_toks_col, dtype=torch.long, device=device))

        rows = [0] * batch_size
        evs = [0] * batch_size
        out: List[List[Tuple[int, int]]] = [[] for _ in range(batch_size)]

        # Step up to max_events in lockstep; inactive items keep sampling safely and ignore results
        for ev_step in range(max_events):
            if all(rows[b] >= 16 for b in range(batch_size)):
                break
            pt = _sample(MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1).tolist()
            # Choose dur range per sample (rest -> [80..85], note -> [80..95])
            dt_full = _sample(MEL_DUR_BASE, MEL_DUR_BASE + N_MEL_DUR_FX - 1).tolist()
            for b in range(batch_size):
                if rows[b] < 16 and evs[b] < max_events:
                    p_b = pt[b]
                    d_b = dt_full[b]
                    if p_b == MEL_REST_TOK and d_b > MEL_DUR_BASE + 5:
                        d_b = MEL_DUR_BASE + 5
                    out[b].append((p_b, d_b))
                    d_rows = DUR_FX_TABLE[d_b - MEL_DUR_BASE][0]
                    eff = (16 - rows[b]) if (evs[b] == max_events - 1) else min(d_rows, 16 - rows[b])
                    rows[b] += eff
                    evs[b] += 1
        return out

    ch_a = _emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1)
    ch_b = _emit_fixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1)
    arp = _emit_fixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1)
    bass_a = _emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1)
    drums_a = _emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1)
    drums_fill = _emit_fixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1)

    lead_a_b0 = _emit_mel_bar([ch_a[b][0] for b in range(batch_size)], 7, ROLE_LEAD_A)
    lead_a_b1 = _emit_mel_bar([ch_a[b][1] for b in range(batch_size)], 7)
    lead_a_b2 = _emit_mel_bar([ch_a[b][2] for b in range(batch_size)], 7)
    lead_a_b3 = _emit_mel_bar([ch_a[b][3] for b in range(batch_size)], 7)

    bass_b = _emit_fixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1)
    drums_b = _emit_fixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1)

    lead_b_b0 = _emit_mel_bar([ch_b[b][0] for b in range(batch_size)], 6, ROLE_LEAD_B)
    lead_b_b1 = _emit_mel_bar([ch_b[b][1] for b in range(batch_size)], 6)
    lead_b_b2 = _emit_mel_bar([ch_b[b][2] for b in range(batch_size)], 6)
    lead_b_b3 = _emit_mel_bar([ch_b[b][3] for b in range(batch_size)], 6)

    lead_ap_b3 = _emit_mel_bar([ch_a[b][3] for b in range(batch_size)], 5, ROLE_LEAD_AP)
    cnt_b0 = _emit_mel_bar([ch_a[b][2] for b in range(batch_size)], 3, ROLE_COUNTER)
    cnt_b1 = _emit_mel_bar([ch_a[b][3] for b in range(batch_size)], 3)
    out_b0 = _emit_mel_bar([ch_a[b][0] for b in range(batch_size)], 4, ROLE_OUTRO)
    out_b1 = _emit_mel_bar([ch_a[b][1] for b in range(batch_size)], 4)
    out_b2 = _emit_mel_bar([ch_a[b][2] for b in range(batch_size)], 4)
    out_b3 = _emit_mel_bar([ch_a[b][3] for b in range(batch_size)], 5)

    # Append final token cleanly into trajectories for teacher-forced RL scoring
    last_list = cur_tok.cpu().tolist()
    for b in range(batch_size):
        trajs[b].append(last_list[b])

    songs: List[ComposedSong] = []
    clean_trajs: List[List[int]] = []
    for b in range(batch_size):
        lead_a_bars = [lead_a_b0[b], lead_a_b1[b], lead_a_b2[b], lead_a_b3[b]]
        lead_b_bars = [lead_b_b0[b], lead_b_b1[b], lead_b_b2[b], lead_b_b3[b]]
        counter_bars = [cnt_b0[b], cnt_b1[b]]
        outro_bars = [out_b0[b], out_b1[b], out_b2[b], out_b3[b]]

        # Rebuild exact clean sequence (no extra padding tokens from lockstep batching)
        cseq: List[int] = []
        cseq.extend([ROLE_CHORDS_A] + ch_a[b])
        cseq.extend([ROLE_CHORDS_B] + ch_b[b])
        cseq.extend([ROLE_ARP] + arp[b])
        cseq.extend([ROLE_BASS_A] + bass_a[b])
        cseq.extend([ROLE_DRUMS_A] + drums_a[b])
        cseq.extend([ROLE_DRUM_FILL] + drums_fill[b])
        cseq.append(ROLE_LEAD_A)
        for bi in range(4):
            cseq.append(ch_a[b][bi])
            for pt, dt in lead_a_bars[bi]:
                cseq.extend((pt, dt))
        cseq.extend([ROLE_BASS_B] + bass_b[b])
        cseq.extend([ROLE_DRUMS_B] + drums_b[b])
        cseq.append(ROLE_LEAD_B)
        for bi in range(4):
            cseq.append(ch_b[b][bi])
            for pt, dt in lead_b_bars[bi]:
                cseq.extend((pt, dt))
        cseq.extend([ROLE_LEAD_AP, ch_a[b][3]])
        for pt, dt in lead_ap_b3[b]:
            cseq.extend((pt, dt))
        cseq.append(ROLE_COUNTER)
        for bi, ch_ctx in enumerate((ch_a[b][2], ch_a[b][3])):
            cseq.append(ch_ctx)
            for pt, dt in counter_bars[bi]:
                cseq.extend((pt, dt))
        cseq.append(ROLE_OUTRO)
        for bi in range(4):
            cseq.append(ch_a[b][bi])
            for pt, dt in outro_bars[bi]:
                cseq.extend((pt, dt))
        clean_trajs.append(cseq)

        chords_a_bin = decode_chords_aram(ch_a[b])
        chords_b_bin = decode_chords_aram(ch_b[b])
        arp_cfg_bin = bytes((arp[b][0] - ARP_STYLE_BASE, arp[b][1] - ARP_STYLE_BASE, 0))
        bass_a_bin = decode_bass_aram(bass_a[b], ch_a[b], vocab)
        bass_b_bin = decode_bass_aram(bass_b[b], ch_b[b], vocab)
        drums_fill_bin = decode_drums_1bar(drums_fill[b], vocab)
        drums_a_bin = decode_drums_4bar(decode_drums_1bar(drums_a[b], vocab), drums_fill_bin)
        drums_b_bin = decode_drums_4bar(decode_drums_1bar(drums_b[b], vocab), drums_fill_bin)

        lead_a_bin = b"".join(decode_melody_bar(bar, 7) for bar in lead_a_bars)
        lead_b_bin = b"".join(decode_melody_bar(bar, 6) for bar in lead_b_bars)
        lead_ap_bin = lead_a_bin[:96] + decode_melody_bar(lead_ap_b3[b], 5)
        counter_bin = decode_melody_bar(counter_bars[0], 3) + decode_melody_bar(counter_bars[1], 3)
        outro_bin = b"".join(decode_melody_bar(bar, cap) for bar, cap in zip(outro_bars, (4, 4, 4, 5)))

        songs.append(ComposedSong(
            seed_u16=b,
            temp_idx=1,
            chords_a_toks=ch_a[b],
            chords_b_toks=ch_b[b],
            arp_toks=arp[b],
            bass_a_toks=bass_a[b],
            bass_b_toks=bass_b[b],
            drums_a_toks=drums_a[b],
            drums_b_toks=drums_b[b],
            drums_fill_toks=drums_fill[b],
            lead_a_bars=lead_a_bars,
            lead_b_bars=lead_b_bars,
            lead_ap_b3=lead_ap_b3[b],
            counter_bars=counter_bars,
            outro_bars=outro_bars,
            window_emitted=[0, 0, 0, 0],
            window_steps=[0, 0, 0, 0],
            total_emitted=len(cseq) - 22,
            total_steps=len(cseq),
            aram_units={
                "CHORDS_A": chords_a_bin,
                "CHORDS_B": chords_b_bin,
                "ARP_CFG": arp_cfg_bin,
                "BASS_A": bass_a_bin,
                "BASS_B": bass_b_bin,
                "DRUMS_A": drums_a_bin,
                "DRUMS_B": drums_b_bin,
                "DRUMS_FILL": drums_fill_bin,
                "LEAD_A": lead_a_bin,
                "LEAD_B": lead_b_bin,
                "LEAD_AP": lead_ap_bin,
                "COUNTER": counter_bin,
                "OUTRO": outro_bin,
            },
            decrunch_blips=[],
            rng_after=0,
            final_state_crc16=0,
        ))

    if was_training:
        model.train()
    return songs, clean_trajs, [], golden_steps


def _song_extra_stats(s: ComposedSong) -> Dict[str, float]:
    la = s.aram_units["LEAD_A"]
    fx_cnt = sum(1 for i in range(0, len(la), 2) if la[i] >= 0x20 and la[i + 1] != 0)
    uniq_bw = len(set(s.bass_a_toks + s.bass_b_toks))
    uniq_dw = len(set(s.drums_a_toks + s.drums_b_toks))
    driving_bw = sum(1 for t in s.bass_a_toks if (t - BASS_WORD_BASE) in (0, 1, 2, 4, 5, 12))
    return {
        "fx_cnt": float(fx_cnt),
        "uniq_bw": float(uniq_bw),
        "uniq_dw": float(uniq_dw),
        "driving_bw": float(driving_bw),
    }


def eval_hq_rollouts(model: ChipTransformerHQ, vocab: VocabTables, device: torch.device, n_seeds: int = 32, temp: float = 0.72) -> Dict[str, float]:
    songs, _, _, _ = batch_compose_songs(model, vocab, batch_size=n_seeds, device=device, temp=temp, top_k=12, seed=4242)
    ms = [score_composed_song(s) for s in songs]
    xs = [_song_extra_stats(s) for s in songs]
    uniq = len({s.aram_units["LEAD_A"].hex() for s in songs})
    contrast = sum(1.0 for s in songs if s.chords_a_toks != s.chords_b_toks) / max(1, len(songs))

    def avg(k: str) -> float:
        return sum(m[k] for m in ms) / max(1, len(ms))

    def avg_x(k: str) -> float:
        return sum(x[k] for x in xs) / max(1, len(xs))

    return {
        "mean_hook_score": round(avg("hook_score"), 4),
        "max_hook_score": round(max(m["hook_score"] for m in ms), 4),
        "mean_rhythm_id_13": round(avg("rhythm_id_13"), 4),
        "mean_in_key_pct": round(avg("in_key_pct"), 4),
        "mean_chord_lock": round(avg("chord_lock"), 4),
        "mean_beat_balance": round(avg("beat_balance"), 4),
        "mean_bass_bounce": round(avg("bass_bounce"), 4),
        "mean_drum_drive": round(avg("drum_drive"), 4),
        "avg_fx_per_4bars": round(avg_x("fx_cnt"), 2),
        "uniq_bass_words": round(avg_x("uniq_bw"), 2),
        "uniq_drum_words": round(avg_x("uniq_dw"), 2),
        "driving_bass_beats": round(avg_x("driving_bw"), 2),
        "ab_chord_contrast": round(contrast, 4),
        "unique_lead_ratio": round(uniq / max(1, n_seeds), 4),
    }


def compute_rl_rewards(songs: Sequence[ComposedSong]) -> List[float]:
    seen_p: Dict[bytes, int] = {}
    keys = [s.aram_units["LEAD_A"][:64] for s in songs]
    for k in keys:
        seen_p[k] = seen_p.get(k, 0) + 1

    rewards: List[float] = []
    for s, k in zip(songs, keys):
        m = score_composed_song(s)
        x = _song_extra_stats(s)

        # Balanced multi-objective reward: hook + chord_lock + drums + bass diversity + FX + contrast
        bass_richness = 0.40 * m["bass_bounce"] + 0.35 * min(1.0, x["uniq_bw"] / 3.0) + 0.25 * min(1.0, x["driving_bw"] / 2.0)
        fx_expr = 1.0 if 2 <= x["fx_cnt"] <= 8 else (0.5 if x["fx_cnt"] == 1 else (0.6 if x["fx_cnt"] > 8 else 0.0))

        contrast = 0.0
        if s.chords_a_toks != s.chords_b_toks:
            contrast += 0.5
        if s.aram_units["LEAD_A"][:64] != s.aram_units["LEAD_B"][:64]:
            contrast += 0.5

        outro = s.aram_units["OUTRO"]
        last_midi = 0
        for i in range(len(outro) - 2, -1, -2):
            if outro[i] >= 0x20:
                last_midi = outro[i]
                break
        outro_cad = 1.0 if (last_midi and (last_midi % 12) in (9, 4, 0)) else 0.0

        r = (
            0.50 * m["hook_score"]
            + 0.14 * m["chord_lock"]
            + 0.12 * m["drum_drive"]
            + 0.10 * bass_richness
            + 0.06 * fx_expr
            + 0.05 * contrast
            + 0.03 * outro_cad
        )

        # Group-level anti-collapse penalty
        if seen_p[k] > 1:
            r -= 0.25 * (seen_p[k] - 1)
        rewards.append(r)
    return rewards


# =============================================================================
# Per-Row INT8 Quantization & CHQ1 Binary Export
# =============================================================================


def quantize_row_int8(w: torch.Tensor) -> Tuple[bytes, bytes]:
    """Quantize 2D tensor [rows, cols] per-row to symmetric int8 + float32 scale."""
    wf = w.detach().float().cpu()
    abs_max = wf.abs().amax(dim=-1).clamp(min=1e-8)  # [rows]
    scale = (abs_max / 127.0).to(torch.float32)
    q = torch.round(wf / scale.unsqueeze(-1)).clamp(-127, 127).to(torch.int8)
    return q.contiguous().numpy().tobytes() if False else bytes(((q.reshape(-1) & 0xFF).to(torch.uint8)).tolist()), struct.pack(f"<{scale.numel()}f", *scale.tolist())


def export_chq1_bin(model: ChipTransformerHQ, out_path: Path) -> Dict[str, Any]:
    """Export ChipTransformerHQ to compact per-row INT8 CHQ1 binary with CRC-32."""
    payload = bytearray()

    def write_f32_vec(t: torch.Tensor) -> None:
        v = t.detach().float().cpu().reshape(-1).tolist()
        payload.extend(struct.pack(f"<{len(v)}f", *v))

    def write_q_mat(w: torch.Tensor) -> None:
        q_bytes, s_bytes = quantize_row_int8(w)
        payload.extend(q_bytes)
        payload.extend(s_bytes)

    write_q_mat(model.emb.weight)
    for blk in model.layers:
        write_f32_vec(blk.rms_att.weight)
        write_q_mat(blk.wq.weight)
        write_q_mat(blk.wk.weight)
        write_q_mat(blk.wv.weight)
        write_q_mat(blk.wo.weight)
        write_f32_vec(blk.rms_ffn.weight)
        write_q_mat(blk.w_gate.weight)
        write_q_mat(blk.w_up.weight)
        write_q_mat(blk.w_down.weight)

    write_f32_vec(model.rms_final.weight)
    write_q_mat(model.lm_head.weight)
    write_f32_vec(model.lm_head.bias)

    crc = zlib.crc32(payload) & 0xFFFFFFFF
    n_params = sum(p.numel() for p in model.parameters())
    header = struct.pack(
        "<4sHHHHHHHHII36x",
        CHQ_MAGIC,
        CHQ_VERSION,
        model.n_layers,
        model.d_model,
        model.n_heads,
        model.d_ff,
        model.vocab_size,
        model.m_out,
        model.max_seq_len,
        n_params,
        crc,
    )
    assert len(header) == 64
    full = header + bytes(payload)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(full)
    return {"bytes": len(full), "n_params": n_params, "crc32": crc}


def load_dequantized_chq1(bin_path: Path, device: torch.device) -> ChipTransformerHQ:
    """Reload CHQ1 binary and dequantize exact INT8*scale weights back into PyTorch for parity check."""
    raw = bin_path.read_bytes()
    header = raw[:64]
    magic, ver, n_l, d_m, n_h, d_ff, vocab, m_out, max_seq, n_params, crc_stored = struct.unpack_from(
        "<4sHHHHHHHHII", header, 0
    )
    assert magic == CHQ_MAGIC and ver == CHQ_VERSION
    payload = raw[64:]
    assert (zlib.crc32(payload) & 0xFFFFFFFF) == crc_stored

    model = ChipTransformerHQ(n_l, d_m, n_h, d_ff, vocab, m_out, max_seq, dropout=0.0).to(device)
    off = 0

    def read_f32(n: int) -> torch.Tensor:
        nonlocal off
        vals = struct.unpack_from(f"<{n}f", payload, off)
        off += 4 * n
        return torch.tensor(vals, dtype=torch.float32, device=device)

    def read_q_mat(rows: int, cols: int) -> torch.Tensor:
        nonlocal off
        n = rows * cols
        q_u8 = payload[off : off + n]
        off += n
        # Convert unsigned byte view to signed int8
        q = torch.tensor(list(q_u8), dtype=torch.int16, device=device)
        q = torch.where(q >= 128, q - 256, q).float().view(rows, cols)
        scales = read_f32(rows).view(rows, 1)
        return q * scales

    with torch.no_grad():
        model.emb.weight.copy_(read_q_mat(vocab, d_m))
        for blk in model.layers:
            blk.rms_att.weight.copy_(read_f32(d_m))
            blk.wq.weight.copy_(read_q_mat(d_m, d_m))
            blk.wk.weight.copy_(read_q_mat(d_m, d_m))
            blk.wv.weight.copy_(read_q_mat(d_m, d_m))
            blk.wo.weight.copy_(read_q_mat(d_m, d_m))
            blk.rms_ffn.weight.copy_(read_f32(d_m))
            blk.w_gate.weight.copy_(read_q_mat(d_ff, d_m))
            blk.w_up.weight.copy_(read_q_mat(d_ff, d_m))
            blk.w_down.weight.copy_(read_q_mat(d_m, d_ff))
        model.rms_final.weight.copy_(read_f32(d_m))
        model.lm_head.weight.copy_(read_q_mat(m_out, d_m))
        model.lm_head.bias.copy_(read_f32(m_out))

    assert off == len(payload), f"Trailing bytes: {len(payload) - off}"
    return model


# =============================================================================
# Main 3-Stage Training Pipeline
# =============================================================================


def make_epoch_batches(
    seqs: Sequence[Sequence[int]],
    batch_size: int,
    rng: random.Random,
    long_frac: float = 0.30,
    max_long: int = 440,
) -> List[List[Sequence[int]]]:
    """Build length-bucketed batches with fresh online 2-cycle sequences each epoch.

    Single-song batches stay at T~218 (4x cheaper attention than padding to 440),
    while ~30% of batches pair random training songs into brand-new 2-cycle sequences
    so RoPE covers positions 0..440 with zero memorization of static pairs.
    """
    n = len(seqs)
    idx = list(range(n))
    rng.shuffle(idx)
    n_long_target = int(n * long_frac)
    n_single_batches = max(1, (n - n_long_target) // batch_size)
    n_long_batches = max(1, n_long_target // batch_size)

    batches: List[List[Sequence[int]]] = []
    pos = 0
    for _ in range(n_single_batches):
        if pos >= n:
            break
        b_idx = idx[pos : pos + batch_size]
        pos += batch_size
        if b_idx:
            batches.append([seqs[i] for i in b_idx])

    for _ in range(n_long_batches):
        long_b: List[Sequence[int]] = []
        for _ in range(batch_size):
            s1 = seqs[rng.randrange(n)]
            s2 = seqs[rng.randrange(n)]
            long_b.append((list(s1) + list(s2))[:max_long])
        batches.append(long_b)

    rng.shuffle(batches)
    return batches


def main() -> None:
    parser = argparse.ArgumentParser(description="Train CHIP_HQ_v3 (1.31M, Zero-Waste High-ROI RL)")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--pretrain-epochs", type=int, default=16)
    parser.add_argument("--sft-epochs", type=int, default=10)
    parser.add_argument("--rl-steps", type=int, default=150)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    py_rng = random.Random(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    vocab = VocabTables.unpack(LOCKED_VOCAB.read_bytes())
    CKPT_DIR.mkdir(parents=True, exist_ok=True)

    t_start = time.time()
    raw = json.loads(args.dataset.read_text())
    pre_tr_seqs = raw["pretrain_train"]
    sft_tr_seqs = raw["sft_train"]
    val_max_len = min(MAX_SEQ_LEN, max(raw["stats"]["max_seq_len"], 220))
    print(f"Loaded HQ dataset: {json.dumps(raw['stats'])}", flush=True)
    print(f"Device: {device} | val_max_len={val_max_len} | online 2-cycle batches enabled", flush=True)

    Xp_va, Yp_va, Cp_va, Wp_va = pack_tensors(raw["pretrain_val"], val_max_len)
    Xs_va, Ys_va, Cs_va, Ws_va = pack_tensors(raw["sft_val"], val_max_len)

    slot_mask_tbl = build_slot_mask_table(device)
    model = ChipTransformerHQ(dropout=0.20).to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"CHIP_HQ_v3 Transformer: L={N_LAYERS}, D={D_MODEL}, H={N_HEADS}, D_ff={D_FF} -> {n_params:,} params", flush=True)

    def _run_stage_epoch(seqs: Sequence[Sequence[int]], opt: torch.optim.Optimizer, sched=None) -> float:
        model.train()
        batches = make_epoch_batches(seqs, args.batch_size, py_rng, long_frac=0.30, max_long=440)
        tr_sum = 0.0
        for b_seqs in batches:
            t_b = max(len(s) for s in b_seqs)
            xb, yb, cb, wb = pack_tensors(b_seqs, t_b)
            xb, yb, cb, wb = xb.to(device), yb.to(device), cb.to(device), wb.to(device)
            logits = model(xb) + slot_mask_tbl[cb]
            per_tok = F.cross_entropy(
                logits.reshape(-1, M_OUT), yb.reshape(-1),
                ignore_index=PAD_TGT, reduction="none",
            ).reshape(xb.shape[0], t_b)
            loss = (per_tok * wb).sum() / wb.sum().clamp(min=1.0)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            if sched is not None:
                sched.step()
            tr_sum += float(loss.item())
        return tr_sum / max(1, len(batches))

    # -------------------------------------------------------------------------
    # Stage 1: Pretraining with Early Stopping + Dynamic 2-Cycle Buckets
    # -------------------------------------------------------------------------
    t_pre = time.time()
    print("\n=== STAGE 1: PRETRAINING (Early Stop) ===", flush=True)
    opt = torch.optim.AdamW(model.parameters(), lr=1.5e-3, weight_decay=0.08, betas=(0.9, 0.95))
    est_bpe = max(1, len(pre_tr_seqs) // args.batch_size)
    total_steps = 12 * est_bpe
    warmup_steps = est_bpe

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return (step + 1) / max(1, warmup_steps)
        prog = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.10 + 0.90 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda)
    best_pre_va = float("inf")
    no_imp = 0
    pre_best_path = CKPT_DIR / "pretrain_v3_best.pt"

    for ep in range(1, args.pretrain_epochs + 1):
        t0 = time.time()
        tr_loss = _run_stage_epoch(pre_tr_seqs, opt, sched)
        va_loss = compute_val_loss(model, Xp_va, Yp_va, Cp_va, Wp_va, slot_mask_tbl, device, batch_size=args.batch_size)
        msg = f"PRE {ep:02d}/{args.pretrain_epochs} tr={tr_loss:.4f} va={va_loss:.4f} ({time.time()-t0:.1f}s)"
        if va_loss < best_pre_va - 1e-4:
            best_pre_va = va_loss
            no_imp = 0
            torch.save(model.state_dict(), pre_best_path)
            msg += " *BEST*"
        else:
            no_imp += 1
            msg += f" (stale {no_imp}/{args.patience})"
        print(msg, flush=True)
        if no_imp >= args.patience:
            print(f"Pretrain early-stopped at epoch {ep} (best va={best_pre_va:.4f})", flush=True)
            break

    model.load_state_dict(torch.load(pre_best_path, map_location=device))
    pre_eval = eval_hq_rollouts(model, vocab, device, n_seeds=32)
    pre_sec = time.time() - t_pre
    print(f"Best Pretrain ({pre_sec:.1f}s, va={best_pre_va:.4f}): {pre_eval}", flush=True)

    # -------------------------------------------------------------------------
    # Stage 2: Elite SFT with Early Stopping
    # -------------------------------------------------------------------------
    t_sft = time.time()
    print("\n=== STAGE 2: ELITE SFT (Early Stop) ===", flush=True)
    model.set_dropout(0.16)
    opt = torch.optim.AdamW(model.parameters(), lr=2.5e-4, weight_decay=0.06, betas=(0.9, 0.95))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.sft_epochs, eta_min=2.5e-5)
    best_sft_va = float("inf")
    no_imp = 0
    sft_best_path = CKPT_DIR / "sft_v3_best.pt"

    for ep in range(1, args.sft_epochs + 1):
        t0 = time.time()
        tr_loss = _run_stage_epoch(sft_tr_seqs, opt, None)
        sched.step()
        va_loss = compute_val_loss(model, Xs_va, Ys_va, Cs_va, Ws_va, slot_mask_tbl, device, batch_size=args.batch_size)
        msg = f"SFT {ep:02d}/{args.sft_epochs} tr={tr_loss:.4f} va={va_loss:.4f} ({time.time()-t0:.1f}s)"
        if va_loss < best_sft_va - 1e-4:
            best_sft_va = va_loss
            no_imp = 0
            torch.save(model.state_dict(), sft_best_path)
            msg += " *BEST*"
        else:
            no_imp += 1
            msg += f" (stale {no_imp}/{args.patience})"
        if ep % 2 == 0 or no_imp == 0:
            ev = eval_hq_rollouts(model, vocab, device, n_seeds=32)
            msg += (
                f" | hook={ev['mean_hook_score']:.3f} r13={ev['mean_rhythm_id_13']:.2f}"
                f" ch={ev['mean_chord_lock']:.2f} dr={ev['mean_drum_drive']:.2f}"
                f" bs={ev['mean_bass_bounce']:.2f}(u{ev['uniq_bass_words']:.1f}) fx={ev['avg_fx_per_4bars']:.1f}"
            )
        print(msg, flush=True)
        if no_imp >= args.patience:
            print(f"SFT early-stopped at epoch {ep} (best va={best_sft_va:.4f})", flush=True)
            break

    model.load_state_dict(torch.load(sft_best_path, map_location=device))
    sft_eval = eval_hq_rollouts(model, vocab, device, n_seeds=32)
    sft_sec = time.time() - t_sft
    print(f"Best SFT ({sft_sec:.1f}s, va={best_sft_va:.4f}): {sft_eval}", flush=True)

    # -------------------------------------------------------------------------
    # Stage 3: High-Compute Multi-Objective GRPO RL (150 steps, G=24)
    # -------------------------------------------------------------------------
    t_rl = time.time()
    print("\n=== STAGE 3: ONLINE GRPO RL (150 steps, G=24) ===", flush=True)
    ref_model = copy.deepcopy(model).to(device)
    ref_model.set_dropout(0.0)
    ref_model.eval()
    for p in ref_model.parameters():
        p.requires_grad_(False)

    model.set_dropout(0.0)
    opt = torch.optim.AdamW(model.parameters(), lr=4e-5, weight_decay=0.0)
    rl_sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.rl_steps, eta_min=5e-6)
    beta_kl = 0.06
    G = 24
    best_rl_path = CKPT_DIR / "rl_v3_best.pt"

    def _sel_score(ev: Dict[str, float]) -> float:
        return (
            0.50 * ev["mean_hook_score"]
            + 0.14 * ev["mean_chord_lock"]
            + 0.12 * ev["mean_drum_drive"]
            + 0.10 * (0.40 * ev["mean_bass_bounce"] + 0.35 * min(1.0, ev["uniq_bass_words"] / 3.0) + 0.25 * min(1.0, ev["driving_bass_beats"] / 2.0))
            + 0.06 * min(1.0, ev["avg_fx_per_4bars"] / 3.0)
            + 0.08 * ev["ab_chord_contrast"]
        )

    best_rl_sel = _sel_score(sft_eval)
    rl_eval = sft_eval
    winner_stage = "SFT"

    for step in range(1, args.rl_steps + 1):
        t0 = time.time()
        songs, clean_trajs, _, _ = batch_compose_songs(model, vocab, batch_size=G, device=device, temp=0.82, top_k=12)
        rewards = compute_rl_rewards(songs)
        r_t = torch.tensor(rewards, dtype=torch.float32, device=device)
        r_mean = r_t.mean()
        r_std = r_t.std().clamp(min=1e-4)
        adv = ((r_t - r_mean) / r_std).clamp(-3.0, 3.0)

        t_max = max(len(s) for s in clean_trajs)
        xb, yb, cb, wb = pack_tensors(clean_trajs, t_max)
        xb, yb, cb, wb = xb.to(device), yb.to(device), cb.to(device), wb.to(device)
        valid_mask = (yb != PAD_TGT).float()

        model.train()
        logits_pi = model(xb) + slot_mask_tbl[cb]
        logp_all_pi = F.log_softmax(logits_pi, dim=-1)
        safe_y = yb.clamp(min=0)
        logp_pi = logp_all_pi.gather(-1, safe_y.unsqueeze(-1)).squeeze(-1)

        with torch.no_grad():
            logits_ref = ref_model(xb) + slot_mask_tbl[cb]
            logp_all_ref = F.log_softmax(logits_ref, dim=-1)
            logp_ref = logp_all_ref.gather(-1, safe_y.unsqueeze(-1)).squeeze(-1)

        diff = (logp_ref - logp_pi).clamp(-10.0, 10.0)
        kl = torch.exp(diff) - diff - 1.0
        denom = valid_mask.sum().clamp(min=1.0)
        pg_loss = -(adv.unsqueeze(1) * logp_pi * valid_mask).sum() / denom
        kl_loss = (kl * valid_mask).sum() / denom
        loss = pg_loss + beta_kl * kl_loss

        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
        opt.step()
        rl_sched.step()

        if step % 15 == 0 or step == args.rl_steps:
            ev = eval_hq_rollouts(model, vocab, device, n_seeds=32)
            va_chk = compute_val_loss(model, Xs_va, Ys_va, Cs_va, Ws_va, slot_mask_tbl, device, batch_size=args.batch_size)
            sel = _sel_score(ev)
            msg = (
                f"RL {step:03d}/{args.rl_steps} R={float(r_mean.item()):.3f} kl={float(kl_loss.item()):.4f} va={va_chk:.3f} ({time.time()-t0:.1f}s)"
                f" | hook={ev['mean_hook_score']:.3f} r13={ev['mean_rhythm_id_13']:.2f}"
                f" ch={ev['mean_chord_lock']:.2f} dr={ev['mean_drum_drive']:.2f}"
                f" bs={ev['mean_bass_bounce']:.2f}(u{ev['uniq_bass_words']:.1f},drv{ev['driving_bass_beats']:.1f})"
                f" fx={ev['avg_fx_per_4bars']:.1f} uniq={ev['unique_lead_ratio']:.2f} sel={sel:.3f}"
            )
            if ev["unique_lead_ratio"] >= 0.95 and sel > best_rl_sel:
                best_rl_sel = sel
                rl_eval = ev
                winner_stage = f"RL (step {step})"
                torch.save(model.state_dict(), best_rl_path)
                msg += " *BEST*"
            print(msg, flush=True)

    rl_sec = time.time() - t_rl
    # Select honest winner (RL only if it beats SFT with diversity intact)
    if best_rl_path.exists() and winner_stage.startswith("RL"):
        model.load_state_dict(torch.load(best_rl_path, map_location=device))
        print(f"\nSelected winner: {winner_stage} ({rl_sec:.1f}s, sel={best_rl_sel:.4f})", flush=True)
    else:
        model.load_state_dict(torch.load(sft_best_path, map_location=device))
        winner_stage = "SFT"
        print(f"\nSelected winner: SFT ({rl_sec:.1f}s, RL did not beat SFT with >=0.95 diversity)", flush=True)
    print(f"Stage timings: pretrain={pre_sec:.1f}s, sft={sft_sec:.1f}s, rl={rl_sec:.1f}s, total={time.time()-t_start:.1f}s", flush=True)

    # -------------------------------------------------------------------------
    # Stage 4: Export Per-Row INT8 CHQ1 + Reload Verify + Golden Logits
    # -------------------------------------------------------------------------
    print("\n=== STAGE 4: INT8 EXPORT & VERIFICATION ===", flush=True)
    info = export_chq1_bin(model, OUT_BIN)
    print(f"Exported {OUT_BIN} ({info['bytes']:,} B, {info['n_params']:,} params, CRC32=0x{info['crc32']:08X})", flush=True)

    q_model = load_dequantized_chq1(OUT_BIN, device)
    int8_eval = eval_hq_rollouts(q_model, vocab, device, n_seeds=32)
    print(f"Reloaded INT8 CHQ1 32-seed eval: {int8_eval}", flush=True)

    # Export golden first-8-step logits on CPU for exact JS parity verification
    q_cpu = load_dequantized_chq1(OUT_BIN, torch.device("cpu"))
    _, _, _, golden_steps = batch_compose_songs(q_cpu, vocab, batch_size=1, device=torch.device("cpu"), temp=0.72, top_k=12, seed=0x9E4E, record_golden=True)
    OUT_GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    OUT_GOLDEN.write_text(json.dumps({
        "magic": "CHQ1",
        "bytes": info["bytes"],
        "crc32": info["crc32"],
        "steps": golden_steps,
    }, indent=2))
    print(f"Wrote golden parity file: {OUT_GOLDEN}", flush=True)

    snes_eval = {}
    if SNES_METRICS.exists():
        snes_eval = json.loads(SNES_METRICS.read_text()).get("int8_eval_32seeds", {})

    metrics = {
        "format": "CHQ1",
        "n_params": info["n_params"],
        "bytes": info["bytes"],
        "crc32": f"0x{info['crc32']:08X}",
        "arch": {
            "n_layers": N_LAYERS,
            "d_model": D_MODEL,
            "n_heads": N_HEADS,
            "head_dim": HEAD_DIM,
            "d_ff": D_FF,
            "vocab_size": VOCAB_SIZE,
            "m_out": M_OUT,
            "max_seq_len": MAX_SEQ_LEN,
        },
        "dataset_stats": raw["stats"],
        "winner_stage": winner_stage,
        "train_time_sec": round(time.time() - t_start, 1),
        "comparison_32seeds": {
            "snes_38k_ternary": snes_eval,
            "hq_pretrain_fp32": pre_eval,
            "hq_sft_fp32": sft_eval,
            "hq_rl_fp32": rl_eval,
            "hq_final_int8": int8_eval,
        },
    }
    OUT_METRICS.write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"\nWrote {OUT_METRICS}")
    print(json.dumps(metrics["comparison_32seeds"], indent=2))


if __name__ == "__main__":
    main()
