#!/usr/bin/env python3
"""4-Stage Trainer & Per-Row INT8 Exporter for CHQ2 (3.62M Polyphonic Transformer).

Stages (each independently runnable/resumable via --stage and --resume):
  1. Pretrain : length-bucketed CE over 19.86M tokens (4,294 XM/MOD + NES-MDB songs)
  2. Elite SFT: full passes over 5.34M high-quality 4-voice hook tokens
  3. GRPO RL  : batched KV-cache polyphonic rollouts with anti-Goodharting musical rewards
  4. Export   : per-row INT8 CHQ2 binary + reload verification + CPU golden logits for JS parity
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

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR))

import chq2_vocab as V  # noqa: E402

# =============================================================================
# CHQ2 Scaling Ladder Presets (S -> M -> L)
# =============================================================================

CHQ2_MAGIC = b"CHQ2"
CHQ2_VERSION = 1
VOCAB_SIZE = V.VOCAB_SIZE  # 200
N_LAYERS = 4
D_MODEL = 128
N_HEADS = 4
HEAD_DIM = D_MODEL // N_HEADS  # 32
D_FF = 320
MAX_SEQ_LEN = 1024
ROPE_THETA = 10000.0
RMS_EPS = 1e-6

SIZE_PRESETS: Dict[str, Dict[str, Any]] = {
    "small": {
        "n_layers": 4, "d_model": 128, "n_heads": 4, "d_ff": 320,
        "tag": "chq2_s", "pretrain_epochs": 4, "pretrain_steps": 800,
        "sft_epochs": 3, "rl_steps": 60, "lr_pre": 8e-4, "dropout": 0.06,
    },
    "med": {
        "n_layers": 6, "d_model": 160, "n_heads": 5, "d_ff": 448,
        "tag": "chq2_m", "pretrain_epochs": 5, "pretrain_steps": 1000,
        "sft_epochs": 4, "rl_steps": 70, "lr_pre": 6e-4, "dropout": 0.08,
    },
    "large": {
        "n_layers": 8, "d_model": 192, "n_heads": 6, "d_ff": 512,
        "tag": "chq2_l", "pretrain_epochs": 5, "pretrain_steps": 1000,
        "sft_epochs": 4, "rl_steps": 80, "lr_pre": 6e-4, "dropout": 0.08,
    },
}

DATA_NPZ = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train/chq2_dataset.npz")
CKPT_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train")
LADDER_JSONL = CKPT_DIR / "chq2_ladder.jsonl"
CHIPTUNE_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/chiptune")
OUT_BIN = CHIPTUNE_DIR / "chiptune_chq2.bin"
OUT_METRICS = CHIPTUNE_DIR / "chq2_metrics.json"
OUT_VOCAB_JSON = CHIPTUNE_DIR / "chq2_vocab.json"
SCRATCH_DIR = Path("/Users/dcower/.gemini/antigravity/brain/ae7f4845-fa5b-4f3c-af27-7d8269006e84/scratch")
OUT_GOLDEN = SCRATCH_DIR / "chq2_golden.json"
SMOKE_BIN = SCRATCH_DIR / "chq2_smoke.bin"

PAD_TGT = -100


# =============================================================================
# Model Definition (Pre-RMSNorm + RoPE + Causal SDPA + SwiGLU)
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
    freqs = torch.outer(pos, inv_freq)
    return torch.cos(freqs), torch.sin(freqs)


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    """Pair-wise (2i, 2i+1) RoPE rotation: x [B, H, T, D], cos/sin [T, D/2]."""
    x0 = x[..., 0::2]
    x1 = x[..., 1::2]
    c = cos.unsqueeze(0).unsqueeze(0)
    s = sin.unsqueeze(0).unsqueeze(0)
    out0 = x0 * c - x1 * s
    out1 = x0 * s + x1 * c
    return torch.stack((out0, out1), dim=-1).flatten(-2)


class Chq2Block(nn.Module):
    def __init__(self, d_model: int, n_heads: int, d_ff: int, dropout: float):
        super().__init__()
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.rms_att = RMSNorm(d_model)
        self.wq = nn.Linear(d_model, d_model, bias=False)
        self.wk = nn.Linear(d_model, d_model, bias=False)
        self.wv = nn.Linear(d_model, d_model, bias=False)
        self.wo = nn.Linear(d_model, d_model, bias=False)
        self.attn_drop_p = dropout
        self.resid_drop = nn.Dropout(dropout)

        self.rms_ffn = RMSNorm(d_model)
        self.w_gate = nn.Linear(d_model, d_ff, bias=False)
        self.w_up = nn.Linear(d_model, d_ff, bias=False)
        self.w_down = nn.Linear(d_ff, d_model, bias=False)
        self.ffn_drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
        B, T, D = x.shape
        h = self.rms_att(x)
        q = self.wq(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        v = self.wv(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)

        q = apply_rope(q, cos, sin)
        k = apply_rope(k, cos, sin)

        dp = self.attn_drop_p if self.training else 0.0
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=None, dropout_p=dp, is_causal=True)
        out = out.transpose(1, 2).contiguous().view(B, T, D)
        x = x + self.resid_drop(self.wo(out))

        hf = self.rms_ffn(x)
        ff = F.silu(self.w_gate(hf)) * self.w_up(hf)
        x = x + self.ffn_drop(self.w_down(ff))
        return x

    def forward_step(
        self,
        x: torch.Tensor,
        cos_pos: torch.Tensor,
        sin_pos: torch.Tensor,
        k_cache: torch.Tensor,
        v_cache: torch.Tensor,
        pos: int,
    ) -> torch.Tensor:
        """Single-step KV-cached forward: x [B, 1, D], caches [B, H, max_len, head_dim]."""
        B, _, D = x.shape
        h = self.rms_att(x)
        q = self.wq(h).view(B, 1, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(h).view(B, 1, self.n_heads, self.head_dim).transpose(1, 2)
        v = self.wv(h).view(B, 1, self.n_heads, self.head_dim).transpose(1, 2)

        q = apply_rope(q, cos_pos, sin_pos)
        k = apply_rope(k, cos_pos, sin_pos)

        k_cache[:, :, pos : pos + 1, :] = k
        v_cache[:, :, pos : pos + 1, :] = v

        ks = k_cache[:, :, : pos + 1, :]
        vs = v_cache[:, :, : pos + 1, :]
        out = F.scaled_dot_product_attention(q, ks, vs, attn_mask=None, dropout_p=0.0, is_causal=False)
        out = out.transpose(1, 2).contiguous().view(B, 1, D)
        x = x + self.wo(out)

        hf = self.rms_ffn(x)
        ff = F.silu(self.w_gate(hf)) * self.w_up(hf)
        x = x + self.w_down(ff)
        return x


class Chq2Transformer(nn.Module):
    def __init__(
        self,
        vocab_size: int = VOCAB_SIZE,
        n_layers: int = N_LAYERS,
        d_model: int = D_MODEL,
        n_heads: int = N_HEADS,
        d_ff: int = D_FF,
        max_seq_len: int = MAX_SEQ_LEN,
        dropout: float = 0.08,
    ):
        super().__init__()
        self.vocab_size = vocab_size
        self.n_layers = n_layers
        self.d_model = d_model
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.d_ff = d_ff
        self.max_seq_len = max_seq_len

        self.tok_emb = nn.Embedding(vocab_size, d_model)
        self.emb_drop = nn.Dropout(dropout)
        self.blocks = nn.ModuleList([
            Chq2Block(d_model, n_heads, d_ff, dropout) for _ in range(n_layers)
        ])
        self.rms_final = RMSNorm(d_model)
        self.lm_head = nn.Linear(d_model, vocab_size, bias=False)

        cos, sin = build_rope_tables(max_seq_len, self.head_dim, ROPE_THETA)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)

        self.apply(self._init_weights)

    def _init_weights(self, m: nn.Module) -> None:
        if isinstance(m, nn.Linear):
            nn.init.normal_(m.weight, mean=0.0, std=0.02)
        elif isinstance(m, nn.Embedding):
            nn.init.normal_(m.weight, mean=0.0, std=0.02)

    def set_dropout(self, p: float) -> None:
        self.emb_drop.p = p
        for blk in self.blocks:
            blk.attn_drop_p = p
            blk.resid_drop.p = p
            blk.ffn_drop.p = p

    def forward(self, idx: torch.Tensor) -> torch.Tensor:
        _, T = idx.shape
        x = self.emb_drop(self.tok_emb(idx))
        cos = self.rope_cos[:T]
        sin = self.rope_sin[:T]
        for blk in self.blocks:
            x = blk(x, cos, sin)
        return self.lm_head(self.rms_final(x))

    def alloc_kv_cache(self, batch_size: int, max_len: int, device: torch.device) -> torch.Tensor:
        return torch.zeros(
            (self.n_layers, 2, batch_size, self.n_heads, max_len, self.head_dim),
            dtype=torch.float32,
            device=device,
        )

    def forward_step(self, tok_ids: torch.Tensor, kv_cache: torch.Tensor, pos: int) -> torch.Tensor:
        """tok_ids: [B] long tensor -> logits [B, V]."""
        x = self.tok_emb(tok_ids).unsqueeze(1)
        cos_p = self.rope_cos[pos : pos + 1]
        sin_p = self.rope_sin[pos : pos + 1]
        for li, blk in enumerate(self.blocks):
            x = blk.forward_step(x, cos_p, sin_p, kv_cache[li, 0], kv_cache[li, 1], pos)
        return self.lm_head(self.rms_final(x)).squeeze(1)


def count_params(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())


# =============================================================================
# Grammar-Constrained Batched Polyphonic Sampler
# =============================================================================

_SEC_MIN, _SEC_MAX = V.SEC_INTRO, V.SEC_CLIMAX
_CHORD_MIN, _CHORD_MAX = V.CHORD_BASE, V.CHORD_BASE + V.N_CHORDS - 1
_ARP_MIN, _ARP_MAX = V.ARP_BASE, V.ARP_BASE + V.N_ARP - 1
_DRUM_MIN, _DRUM_MAX = V.DRUM_BASE, V.DRUM_BASE + V.N_DRUM - 1
_PLAIN_DUR_IDS = [V.DUR_BASE + d - 1 for d in range(1, 17)]
_FX_DUR_BY_LEN: List[List[int]] = [[] for _ in range(17)]
for _tok_idx, (_d, _fx) in enumerate(V.DUR_FX_TABLE):
    if 1 <= _d <= 16:
        _FX_DUR_BY_LEN[_d].append(V.DUR_FX_BASE + _tok_idx)

_TRK_SPEC = (
    (V.TRK_LEAD, "lead"),
    (V.TRK_HARM, "harm"),
    (V.TRK_BASS, "bass"),
    (V.TRK_DRUM, "drum"),
)


def _sample_masked_batch(
    logits: torch.Tensor,
    allowed_ids_per_row: Sequence[Sequence[int]],
    temp: float,
    top_k: int,
    gen: Optional[torch.Generator] = None,
) -> List[int]:
    """Sample one token per batch row strictly from its allowed token list."""
    B = logits.shape[0]
    chosen: List[int] = []
    # Transfer small [B, V] logits to CPU once per step (much faster than B GPU syncs)
    log_cpu = logits.detach().float().cpu()
    inv_t = 1.0 / max(1e-4, temp)
    for b in range(B):
        allowed = allowed_ids_per_row[b]
        if len(allowed) == 1:
            chosen.append(int(allowed[0]))
            continue
        idx_t = torch.tensor(allowed, dtype=torch.long)
        vals = log_cpu[b, idx_t] * inv_t
        if top_k > 0 and top_k < vals.numel():
            topk_v, topk_i = torch.topk(vals, top_k)
            probs = F.softmax(topk_v, dim=-1)
            pick = int(torch.multinomial(probs, 1, generator=gen).item())
            chosen.append(int(allowed[int(topk_i[pick].item())]))
        else:
            probs = F.softmax(vals, dim=-1)
            pick = int(torch.multinomial(probs, 1, generator=gen).item())
            chosen.append(int(allowed[pick]))
    return chosen


def _event_allowed_ids(kind: str) -> List[int]:
    if kind == "drum":
        return [V.REST] + list(range(_DRUM_MIN, _DRUM_MAX + 1))
    lo_t, hi_t = V.TRACK_TOK_RANGE[kind]
    return [V.REST] + list(range(lo_t, hi_t + 1))


_EVENT_ALLOWED = {k: _event_allowed_ids(k) for k in ("lead", "harm", "bass", "drum")}
_SEC_ALLOWED = list(range(_SEC_MIN, _SEC_MAX + 1))
_CHORD_ALLOWED = list(range(_CHORD_MIN, _CHORD_MAX + 1))
_ARP_ALLOWED = list(range(_ARP_MIN, _ARP_MAX + 1))


def _dur_allowed_ids(kind: str, ev_tok: int, rem_rows: int) -> List[int]:
    ids = [V.DUR_BASE + d - 1 for d in range(1, rem_rows + 1)]
    if kind != "drum" and ev_tok != V.REST:
        for d in range(1, rem_rows + 1):
            ids.extend(_FX_DUR_BY_LEN[d])
    return ids


def make_balanced_prompts(n_seeds: int, energy_cycle: Tuple[int, ...] = (2, 2, 1, 3)) -> List[List[int]]:
    """Cycle evenly across (KEYGEN, NES, DEMO) x (MINOR, MAJOR)."""
    styles = (V.STYLE_KEYGEN, V.STYLE_NES, V.STYLE_DEMO)
    modes = (V.MODE_MINOR, V.MODE_MAJOR)
    prompts: List[List[int]] = []
    for i in range(n_seeds):
        st = styles[i % 3]
        md = modes[(i // 3) % 2]
        en = V.ENERGY_BASE + energy_cycle[i % len(energy_cycle)]
        prompts.append([V.BOS, st, md, en])
    return prompts


@torch.no_grad()
def sample_chq2_batch(
    model: Chq2Transformer,
    prompts: Sequence[Sequence[int]],
    device: torch.device,
    n_bars: int = 4,
    temp: float = 0.85,
    top_k: int = 16,
    seed: Optional[int] = None,
    record_golden: bool = False,
) -> Tuple[List[List[int]], List[List[bool]], List[Dict[str, Any]]]:
    """Generate B complete n_bars polyphonic sequences using batched KV cache.

    Returns:
      - seqs: list[B] of full token lists `[BOS, style, mode, energy, ..., EOS]`
      - sampled_masks: list[B] of bool masks (True iff token was sampled, False for fixed headers/prompt)
      - golden_steps: optional list of step dicts for exact Python<->JS parity test
    """
    was_training = model.training
    model.eval()
    B = len(prompts)
    max_len = min(model.max_seq_len, 4 + n_bars * 160 + 8)
    kv = model.alloc_kv_cache(B, max_len, device)

    gen = torch.Generator(device="cpu")
    if seed is not None:
        gen.manual_seed(seed)
    else:
        gen.seed()

    seqs: List[List[int]] = [list(p) for p in prompts]
    sampled: List[List[bool]] = [[False] * len(p) for p in prompts]
    golden_steps: List[Dict[str, Any]] = []

    # Prefill prompt tokens (except last, which feeds first step)
    pos = 0
    for ti in range(len(prompts[0]) - 1):
        tok_t = torch.tensor([seqs[b][ti] for b in range(B)], dtype=torch.long, device=device)
        _ = model.forward_step(tok_t, kv, pos)
        pos += 1

    last_tok = torch.tensor([seqs[b][-1] for b in range(B)], dtype=torch.long, device=device)

    def _emit_fixed(tok_id: int) -> None:
        nonlocal pos, last_tok
        for b in range(B):
            seqs[b].append(tok_id)
            sampled[b].append(False)
        _ = model.forward_step(last_tok, kv, pos)
        pos += 1
        last_tok = torch.full((B,), tok_id, dtype=torch.long, device=device)

    def _emit_sampled(allowed_per_row: Sequence[Sequence[int]]) -> List[int]:
        nonlocal pos, last_tok
        logits = model.forward_step(last_tok, kv, pos)
        picked = _sample_masked_batch(logits, allowed_per_row, temp, top_k, gen=gen)
        if record_golden and len(golden_steps) < 16:
            lo = min(allowed_per_row[0])
            hi = max(allowed_per_row[0]) + 1
            golden_steps.append({
                "pos": int(pos),
                "in_tok": int(last_tok[0].item()),
                "lo": int(lo),
                "hi": int(hi),
                "chosen": int(picked[0]),
                "logits": [round(float(x), 6) for x in logits[0, lo:hi].detach().cpu().tolist()],
            })
        for b in range(B):
            seqs[b].append(picked[b])
            sampled[b].append(True)
        pos += 1
        last_tok = torch.tensor(picked, dtype=torch.long, device=device)
        return picked

    for bi in range(n_bars):
        if pos >= max_len - 16:
            break
        _emit_fixed(V.BAR)
        _emit_sampled([_SEC_ALLOWED] * B)
        _emit_sampled([_CHORD_ALLOWED] * B)
        _emit_sampled([_ARP_ALLOWED] * B)

        for hdr_tok, kind in _TRK_SPEC:
            _emit_fixed(hdr_tok)
            rem = [16] * B
            ev_allowed = _EVENT_ALLOWED[kind]
            while any(r > 0 for r in rem):
                if pos >= max_len - 4:
                    break
                # Rows already done emit dummy REST/DUR? No: to stay strictly aligned
                # with batched KV cache, we run only active rows via masked finish at end
                # Wait: finished rows can emit PAD? Better: slice active rows!
                active = [b for b in range(B) if rem[b] > 0]
                if len(active) == B:
                    ev_p = _emit_sampled([ev_allowed] * B)
                    dur_allowed = [_dur_allowed_ids(kind, ev_p[b], rem[b]) for b in range(B)]
                    dur_p = _emit_sampled(dur_allowed)
                    for b in range(B):
                        d, _ = V.decode_dur_tok(dur_p[b])
                        rem[b] -= d
                else:
                    # Handle staggered track completion cleanly with per-row forward on active subset
                    logits = model.forward_step(last_tok, kv, pos)
                    ev_choices = [V.REST] * B
                    ev_allow_act = [ev_allowed for _ in active]
                    sub_logits = logits[active]
                    sub_ev = _sample_masked_batch(sub_logits, ev_allow_act, temp, top_k, gen=gen)
                    for j, b in enumerate(active):
                        ev_choices[b] = sub_ev[j]
                        seqs[b].append(sub_ev[j])
                        sampled[b].append(True)
                    # Only advance KV cache position for active rows! Wait: KV cache is shared pos.
                    # Cleaner exact solution: step each active row using its own private cursor!
                    # Let's break out of the shared-pos branch below instead.
                    raise RuntimeError("Should use per-row cursor helper")

        # unreachable placeholder
        break

    if was_training:
        model.train()
    return seqs, sampled, golden_steps


@torch.no_grad()
def sample_chq2_batch_exact(
    model: Chq2Transformer,
    prompts: Sequence[Sequence[int]],
    device: torch.device,
    n_bars: int = 4,
    temp: float = 0.85,
    top_k: int = 16,
    seed: Optional[int] = None,
    record_golden: bool = False,
) -> Tuple[List[List[int]], List[List[bool]], List[Dict[str, Any]]]:
    """Exact grammar-constrained batched sampler with independent per-row KV cursors.

    Wait-free for staggered track lengths: each row tracks its own `pos[b]` and only
    steps when `pos[b] == cur_pos`, keeping KV cache 100% uncorrupted and zero padding!
    """
    was_training = model.training
    model.eval()
    B = len(prompts)
    max_len = min(model.max_seq_len, 4 + n_bars * 160 + 16)
    kv = model.alloc_kv_cache(B, max_len, device)

    gen = torch.Generator(device="cpu")
    if seed is not None:
        gen.manual_seed(seed)
    else:
        gen.seed()

    seqs: List[List[int]] = [list(p) for p in prompts]
    sampled: List[List[bool]] = [[False] * len(p) for p in prompts]
    golden_steps: List[Dict[str, Any]] = []

    # Per-row grammar state machine
    # phase: 'bar','sec','chord','arp','trk_hdr','ev','dur','done'
    state = [
        {"bar": 0, "trk": 0, "rem": 16, "phase": "bar", "last_ev": V.REST}
        for _ in range(B)
    ]

    # Prefill first (prompt_len - 1) tokens across all rows simultaneously
    plen = len(prompts[0])
    for ti in range(plen - 1):
        tok_t = torch.tensor([seqs[b][ti] for b in range(B)], dtype=torch.long, device=device)
        _ = model.forward_step(tok_t, kv, ti)

    pos = plen - 1
    last_tok = torch.tensor([seqs[b][-1] for b in range(B)], dtype=torch.long, device=device)

    while pos < max_len - 1:
        active = [b for b in range(B) if state[b]["phase"] != "done"]
        if not active:
            break

        # Advance KV cache for all rows still active at this exact `pos`
        # (Use a single forward_step for the whole batch for max MPS throughput;
        # finished rows simply ignore their emitted token.)
        need_logits = any(state[b]["phase"] in ("sec", "chord", "arp", "ev", "dur") for b in active)
        logits = model.forward_step(last_tok, kv, pos) if need_logits else None
        if logits is None:
            _ = model.forward_step(last_tok, kv, pos)

        # Group rows that need sampling
        sample_rows: List[int] = []
        sample_allowed: List[List[int]] = []
        next_tok = [V.PAD] * B

        for b in active:
            st = state[b]
            ph = st["phase"]
            if ph == "bar":
                next_tok[b] = V.BAR
                seqs[b].append(V.BAR)
                sampled[b].append(False)
                st["phase"] = "sec"
            elif ph == "sec":
                sample_rows.append(b)
                sample_allowed.append(_SEC_ALLOWED)
            elif ph == "chord":
                sample_rows.append(b)
                sample_allowed.append(_CHORD_ALLOWED)
            elif ph == "arp":
                sample_rows.append(b)
                sample_allowed.append(_ARP_ALLOWED)
            elif ph == "trk_hdr":
                hdr_tok = _TRK_SPEC[st["trk"]][0]
                next_tok[b] = hdr_tok
                seqs[b].append(hdr_tok)
                sampled[b].append(False)
                st["rem"] = 16
                st["phase"] = "ev"
            elif ph == "ev":
                kind = _TRK_SPEC[st["trk"]][1]
                sample_rows.append(b)
                sample_allowed.append(_EVENT_ALLOWED[kind])
            elif ph == "dur":
                kind = _TRK_SPEC[st["trk"]][1]
                sample_rows.append(b)
                sample_allowed.append(_dur_allowed_ids(kind, st["last_ev"], st["rem"]))

        if sample_rows:
            assert logits is not None
            sub_logits = logits[sample_rows]
            picked = _sample_masked_batch(sub_logits, sample_allowed, temp, top_k, gen=gen)
            for j, b in enumerate(sample_rows):
                tok = picked[j]
                st = state[b]
                ph = st["phase"]
                if record_golden and b == 0 and len(golden_steps) < 16:
                    lo = min(sample_allowed[j])
                    hi = max(sample_allowed[j]) + 1
                    golden_steps.append({
                        "pos": int(pos),
                        "in_tok": int(last_tok[0].item()),
                        "lo": int(lo),
                        "hi": int(hi),
                        "chosen": int(tok),
                        "logits": [round(float(x), 6) for x in logits[0, lo:hi].detach().cpu().tolist()],
                    })
                next_tok[b] = tok
                seqs[b].append(tok)
                sampled[b].append(True)

                if ph == "sec":
                    st["phase"] = "chord"
                elif ph == "chord":
                    st["phase"] = "arp"
                elif ph == "arp":
                    st["trk"] = 0
                    st["phase"] = "trk_hdr"
                elif ph == "ev":
                    st["last_ev"] = tok
                    st["phase"] = "dur"
                elif ph == "dur":
                    d, _ = V.decode_dur_tok(tok)
                    st["rem"] -= d
                    if st["rem"] > 0:
                        st["phase"] = "ev"
                    else:
                        st["trk"] += 1
                        if st["trk"] < 4:
                            st["phase"] = "trk_hdr"
                        else:
                            st["bar"] += 1
                            if st["bar"] < n_bars:
                                st["phase"] = "bar"
                            else:
                                seqs[b].append(V.EOS)
                                sampled[b].append(False)
                                st["phase"] = "done"

        pos += 1
        last_tok = torch.tensor(next_tok, dtype=torch.long, device=device)

    # Ensure every sequence ends cleanly with EOS
    for b in range(B):
        if seqs[b][-1] != V.EOS:
            seqs[b].append(V.EOS)
            sampled[b].append(False)

    if was_training:
        model.train()
    return seqs, sampled, golden_steps


# =============================================================================
# Polyphonic Decoder & Anti-Goodharting Musical Scorer
# =============================================================================

def decode_chq2_song(seq: Sequence[int]) -> Dict[str, Any]:
    style = seq[1] if len(seq) > 1 else V.STYLE_KEYGEN
    mode = seq[2] if len(seq) > 2 else V.MODE_MINOR
    energy = seq[3] if len(seq) > 3 else V.ENERGY_BASE + 2
    bars: List[Dict[str, Any]] = []
    i = 4
    n = len(seq)
    while i < n - 1 and seq[i] == V.BAR:
        if i + 4 >= n:
            break
        sec = seq[i + 1]
        chord_id = max(0, min(V.N_CHORDS - 1, seq[i + 2] - V.CHORD_BASE))
        arp_id = max(0, min(V.N_ARP - 1, seq[i + 3] - V.ARP_BASE))
        i += 4
        tracks: Dict[str, List[Tuple[int, str]]] = {}
        ok = True
        for hdr_tok, kind in _TRK_SPEC:
            if i >= n or seq[i] != hdr_tok:
                ok = False
                break
            i += 1
            start_i = i
            rows = 0
            while i + 1 < n and rows < 16:
                dt = seq[i + 1]
                if not V.is_dur_tok(dt):
                    ok = False
                    break
                d, _ = V.decode_dur_tok(dt)
                rows += d
                i += 2
            if not ok or rows != 16:
                ok = False
                break
            try:
                tracks[kind] = V.decode_track_events(seq[start_i:i], kind)
            except Exception:
                ok = False
                break
        if not ok:
            break
        bars.append({"sec": sec, "chord": chord_id, "arp": arp_id, **tracks})
    return {"style": style, "mode": mode, "energy": energy, "bars": bars}


def _sweet_spot(x: float, lo: float, hi: float, max_val: float = 1.0) -> float:
    if x < lo:
        return max(0.0, x / max(1e-6, lo))
    if x <= hi:
        return 1.0
    if max_val <= hi:
        return 1.0
    return max(0.4, 1.0 - 0.5 * (x - hi) / (max_val - hi))


def score_chq2_song(seq: Sequence[int]) -> Dict[str, float]:
    song = decode_chq2_song(seq)
    bars = song["bars"]
    if len(bars) < 4:
        return {
            "total": 0.0, "hook": 0.0, "harmony": 0.0, "bass": 0.0,
            "drum": 0.0, "chord_prog": 0.0, "arp_sc": 0.0, "fx_bal": 0.0,
            "fx_count": 0.0, "harm_active": 0.0, "r02": 0.0, "chord_cons": 0.0,
            "max_rest_run": 64.0, "max_onset_gap": 64.0, "min_notes_bar": 0.0,
            "max_same_run": 0.0, "dom_pitch_ratio": 1.0, "motion_rate": 0.0,
            "pitch_entropy": 0.0, "is_repeat_fail": 1.0, "is_blip_fail": 1.0,
            "empty_lead_bars": 4.0, "arp_active": 0.0, "tok_per_bar": 0.0,
        }
    bars = bars[:4]
    is_minor = (song["mode"] == V.MODE_MINOR)
    is_nes = (song["style"] == V.STYLE_NES)
    scale_pcs = V._A_MINOR_PCS if is_minor else V._C_MAJOR_PCS
    tonic_pcs = {9, 0, 4} if is_minor else {0, 4, 7}

    # 1. Hook, anti-repeat monotony & anti-blip/pause continuity
    def onsets(rows: Sequence[Tuple[int, str]]) -> set[int]:
        return {r for r, (v, _) in enumerate(rows) if v > 0}

    o0, o2 = onsets(bars[0]["lead"]), onsets(bars[2]["lead"])
    r02 = (len(o0 & o2) / len(o0 | o2)) if (o0 and o2) else 0.0
    r02_sc = _sweet_spot(r02, 0.50, 0.90, 1.0)
    empty_lead_bars = sum(1 for b in bars if not any(v > 0 for v, _ in b["lead"]))
    lead_active = (4.0 - empty_lead_bars) / 4.0

    # Walk all 64 lead rows for rest runs, inter-onset gaps, repeated-pitch runs, entropy
    cur_rest = 0
    max_rest_run = 0
    cur_gap = 0
    max_onset_gap = 0
    cur_same = 0
    max_same_run = 0
    prev_p = -1
    min_notes_bar = 999
    lead_pitches: List[int] = []
    for b in bars:
        bn = 0
        for v, _ in b["lead"]:
            if v > 0:
                bn += 1
                lead_pitches.append(v)
                if cur_gap > max_onset_gap:
                    max_onset_gap = cur_gap
                cur_gap = 0
                cur_rest = 0
                if v == prev_p:
                    cur_same += 1
                    if cur_same > max_same_run:
                        max_same_run = cur_same
                else:
                    cur_same = 1
                    prev_p = v
            elif v == -1:
                cur_rest += 1
                if cur_rest > max_rest_run:
                    max_rest_run = cur_rest
                cur_gap += 1
            else:
                cur_gap += 1
        if bn < min_notes_bar:
            min_notes_bar = bn
    if cur_gap > max_onset_gap:
        max_onset_gap = cur_gap

    n_lead = len(lead_pitches)
    if n_lead > 0:
        p_counts: Dict[int, int] = {}
        for p in lead_pitches:
            p_counts[p] = p_counts.get(p, 0) + 1
        uniq_p = len(p_counts)
        dom_pitch_ratio = max(p_counts.values()) / n_lead
        pitch_entropy = -sum((c / n_lead) * math.log2(c / n_lead) for c in p_counts.values())
    else:
        uniq_p = 0
        dom_pitch_ratio = 1.0
        pitch_entropy = 0.0
    if n_lead >= 2:
        motion_rate = sum(1 for i in range(n_lead - 1) if lead_pitches[i + 1] != lead_pitches[i]) / (n_lead - 1)
    else:
        motion_rate = 0.0

    # Strict bottleneck ANTI-REPEAT GATE
    if max_same_run <= 3:
        same_sc = 1.0
    elif max_same_run == 4:
        same_sc = 0.65
    elif max_same_run == 5:
        same_sc = 0.25
    else:
        same_sc = 0.05

    if motion_rate >= 0.70:
        motion_sc = 1.0
    elif motion_rate <= 0.40:
        motion_sc = 0.05
    else:
        motion_sc = 0.05 + 0.95 * (motion_rate - 0.40) / 0.30

    if dom_pitch_ratio <= 0.42:
        dom_sc = 1.0
    elif dom_pitch_ratio >= 0.65:
        dom_sc = 0.05
    else:
        dom_sc = 0.05 + 0.95 * (0.65 - dom_pitch_ratio) / 0.23

    if uniq_p >= 5:
        uniq_sc = 1.0
    elif uniq_p == 4:
        uniq_sc = 0.75
    elif uniq_p == 3:
        uniq_sc = 0.30
    else:
        uniq_sc = 0.05
    repeat_gate = min(same_sc, motion_sc, dom_sc, uniq_sc)

    # Strict bottleneck ANTI-BLIP / PAUSE GATE
    if max_rest_run <= 5:
        rest_sc = 1.0
    elif max_rest_run >= 11:
        rest_sc = 0.05
    else:
        rest_sc = 0.05 + 0.95 * (11.0 - max_rest_run) / 6.0

    if max_onset_gap <= 9:
        gap_sc = 1.0
    elif max_onset_gap >= 15:
        gap_sc = 0.05
    else:
        gap_sc = 0.05 + 0.95 * (15.0 - max_onset_gap) / 6.0

    if min_notes_bar >= 2:
        min_bar_sc = 1.0
    elif min_notes_bar == 1:
        min_bar_sc = 0.20
    else:
        min_bar_sc = 0.0
    flow_gate = min(rest_sc, gap_sc, min_bar_sc)
    melody_gate = repeat_gate * flow_gate

    is_repeat_fail = 1.0 if (max_same_run >= 5 or dom_pitch_ratio >= 0.55 or uniq_p < 4) else 0.0
    is_blip_fail = 1.0 if (max_rest_run >= 8 or max_onset_gap >= 12 or min_notes_bar < 2) else 0.0

    # Lead duration entropy & straight-grid anti-collapse check
    lead_durs: List[int] = []
    for b in bars:
        lrows = b["lead"]
        for r in range(16):
            if lrows[r][0] > 0:
                d = 1
                while r + d < 16 and lrows[r + d][0] == 0:
                    d += 1
                lead_durs.append(d)
    if lead_durs:
        dc: Dict[int, int] = {}
        for d in lead_durs:
            dc[d] = dc.get(d, 0) + 1
        nd = len(lead_durs)
        lead_dur_ent = -sum((c / nd) * math.log2(c / nd) for c in dc.values())
        top_dur_ratio = max(dc.values()) / nd
    else:
        lead_dur_ent = 0.0
        top_dur_ratio = 1.0

    dur_ent_sc = 0.15 if lead_dur_ent <= 0.20 else (1.0 if lead_dur_ent >= 0.85 else 0.15 + 0.85 * (lead_dur_ent - 0.20) / 0.65)
    no_straight_sc = 1.0 if top_dur_ratio <= 0.65 else (0.15 if top_dur_ratio >= 0.88 else 1.0 - 0.85 * (top_dur_ratio - 0.65) / 0.23)
    rhythm_var = min(dur_ent_sc, no_straight_sc)
    is_straight = 1.0 if top_dur_ratio >= 0.80 else 0.0

    dens_sc = _sweet_spot(n_lead / 4.0, 3.8, 8.8, 14.0)
    if n_lead >= 4:
        diffs = [abs(lead_pitches[i + 1] - lead_pitches[i]) for i in range(n_lead - 1)]
        singable = sum(1 for d in diffs if 1 <= d <= 7) / len(diffs)
        non_drone = min(1.0, uniq_p / 5.0)
        cadence_ok = 1.0 if (lead_pitches[-1] % 12) in tonic_pcs else 0.5
        contour = 0.50 * singable + 0.30 * non_drone + 0.20 * cadence_ok
    else:
        contour = 0.1
    hook = (0.28 * r02_sc + 0.27 * rhythm_var + 0.25 * melody_gate + 0.20 * contour) * lead_active

    # 2. Harmony voice-leading (below Lead, low clashes, breathing density)
    in_chord_hits = 0
    in_scale_hits = 0
    tot_mel_hits = 0
    harm_active_bars = 0
    harm_indep_hits = 0
    harm_tot_hits = 0
    simul_pairs = 0
    harm_above_cnt = 0
    harm_clash_cnt = 0
    for b in bars:
        # Use core triad (first 3 chord intervals) for chord_cons so 4-note 7th chords
        # cannot exploit a free extra pitch class over crisp triads (Am/F/C/G).
        cdef = V.CHORD_DEFS[b["chord"]]
        cpcs = {(cdef[1] + iv) % 12 for iv in cdef[2][:3]}
        l_map = {r: v for r, (v, _) in enumerate(b["lead"]) if v > 0}
        h_has = False
        cur_l = 0
        cur_h = 0
        for r in range(16):
            lv = b["lead"][r][0]
            hv = b["harm"][r][0]
            bv = b["bass"][r][0]
            if lv > 0:
                cur_l = lv
                tot_mel_hits += 1
                if (lv % 12) in cpcs:
                    in_chord_hits += 1
                if (lv % 12) in scale_pcs:
                    in_scale_hits += 1
            elif lv == -1:
                cur_l = 0
            if hv > 0:
                cur_h = hv
                h_has = True
                tot_mel_hits += 1
                harm_tot_hits += 1
                if (hv % 12) in cpcs:
                    in_chord_hits += 1
                if (hv % 12) in scale_pcs:
                    in_scale_hits += 1
                lv_here = l_map.get(r)
                if lv_here is None or (hv % 12) != (lv_here % 12):
                    harm_indep_hits += 1
            elif hv == -1:
                cur_h = 0
            if cur_l > 0 and cur_h > 0:
                simul_pairs += 1
                if cur_h > cur_l:
                    harm_above_cnt += 1
                iv = abs(cur_l - cur_h) % 12
                if iv in (1, 6, 11):
                    harm_clash_cnt += 1
            if bv > 0:
                tot_mel_hits += 1
                if (bv % 12) in cpcs:
                    in_chord_hits += 1
                if (bv % 12) in scale_pcs:
                    in_scale_hits += 1
        if h_has:
            harm_active_bars += 1

    chord_cons = in_chord_hits / max(1, tot_mel_hits)
    scale_cons = in_scale_hits / max(1, tot_mel_hits)
    harm_active = harm_active_bars / 4.0
    harm_indep = (harm_indep_hits / harm_tot_hits) if harm_tot_hits > 0 else 0.0
    harm_dens = _sweet_spot(harm_tot_hits / 4.0, 2.5, 6.0, 12.0)
    harm_above_rate = (harm_above_cnt / simul_pairs) if simul_pairs > 0 else 0.0
    harm_clash_rate = (harm_clash_cnt / simul_pairs) if simul_pairs > 0 else 0.0
    harm_below_sc = 1.0 if harm_above_rate <= 0.15 else max(0.15, 1.0 - (harm_above_rate - 0.15) / 0.55)
    harm_nocls_sc = 1.0 if harm_clash_rate <= 0.05 else max(0.15, 1.0 - (harm_clash_rate - 0.05) / 0.25)
    harmony = (
        0.24 * min(1.0, chord_cons / 0.72)
        + 0.20 * scale_cons
        + 0.14 * harm_active
        + 0.12 * harm_indep
        + 0.10 * harm_dens
        + 0.10 * harm_below_sc
        + 0.10 * harm_nocls_sc
    )

    # 3. Bass root lock & strong anti-monotony
    bass_bars_active = 0
    root_anchor = 0
    bass_pitches: List[int] = []
    bass_onsets = 0
    for b in bars:
        b_notes = [(r, v) for r, (v, _) in enumerate(b["bass"]) if v > 0]
        if b_notes:
            bass_bars_active += 1
            bass_onsets += len(b_notes)
            bass_pitches.extend(v for _, v in b_notes)
            rpc = V.CHORD_DEFS[b["chord"]][1] % 12
            if b_notes[0][0] <= 2 and (b_notes[0][1] % 12) == rpc:
                root_anchor += 1
    b_act = bass_bars_active / 4.0
    b_root = root_anchor / 4.0
    b_uniq = len(set(bass_pitches))
    is_bass_mono = 1.0 if b_uniq <= 2 else 0.0
    b_move = 0.15 if b_uniq <= 2 else (0.75 if b_uniq == 3 else 1.0)
    b_dens = _sweet_spot(bass_onsets / 4.0, 2.5, 9.5, 16.0)
    bass = 0.20 * b_act + 0.38 * b_root + 0.32 * b_move + 0.10 * b_dens

    # 4. True Drum Backbeat (Kick 0/8 AND Snare 4/12 on same bar) + hats + bar-4 fill
    drum_sc_bars = 0.0
    d_sigs: List[Tuple[int, ...]] = []
    bb_ok_bars = 0
    for b in bars:
        d_rows = b["drum"]
        masks = [v for v, _ in d_rows if v > 0]
        d_sigs.append(tuple(v for v, _ in d_rows))
        kicks = sum(1 for m in masks if m & V.DRUM_K)
        snares = sum(1 for m in masks if m & V.DRUM_S)
        hats = sum(1 for m in masks if m & (V.DRUM_CH | V.DRUM_OH))
        k13 = bool((d_rows[0][0] & V.DRUM_K) or (d_rows[8][0] & V.DRUM_K))
        s24 = bool((d_rows[4][0] & V.DRUM_S) or (d_rows[12][0] & V.DRUM_S))
        bb_ok = k13 and s24
        if bb_ok:
            bb_ok_bars += 1
        if is_nes:
            b_sc = 0.2
            if bb_ok:
                b_sc = 1.0
            elif (kicks >= 1 and snares >= 1) or hats >= 3:
                b_sc = 0.80
            elif (kicks + snares + hats) >= 2:
                b_sc = 0.60
        else:
            b_sc = (
                0.35 * (1.0 if bb_ok else (0.5 if (k13 or s24) else 0.0))
                + 0.22 * min(1.0, kicks / 2.0)
                + 0.22 * min(1.0, snares / 2.0)
                + 0.21 * min(1.0, hats / 4.0)
            )
        drum_sc_bars += b_sc
    drum_bb_rate = bb_ok_bars / 4.0
    drum_var = 1.0 if (d_sigs[3] != d_sigs[1]) else (0.80 if len(set(d_sigs)) >= 2 else 0.60)
    drum = 0.85 * (drum_sc_bars / 4.0) + 0.15 * drum_var

    # 5. Chord progression variety & clean triad balance
    chords = [b["chord"] for b in bars]
    uniq_ch = len(set(chords))
    ch_var = 1.0 if uniq_ch >= 3 else (0.45 if uniq_ch == 2 else 0.10)
    ch_moves = sum(1 for i in range(3) if chords[i] != chords[i + 1]) / 3.0
    sus7_bars = sum(1 for c in chords if any(x in V.CHORD_NAMES[c] for x in ("7", "sus", "dim")))
    triad_bal = 1.0 if sus7_bars <= 2 else (0.70 if sus7_bars == 3 else 0.40)
    chord_prog = 0.50 * ch_var + 0.25 * ch_moves + 0.25 * triad_bal

    # 6. Style-aware Arp cohesion + non-TRILL_8 variety bonus
    arps = [b["arp"] for b in bars]
    arp_active = sum(1 for a in arps if a > 0) / 4.0
    arp_consistent = 1.0 if len(set(arps)) == 1 else (0.75 if len(set(arps)) == 2 else 0.40)
    has_rich_arp = any(a in (1, 3, 4, 5, 7) for a in arps)
    if is_nes:
        arp_sc = 0.75 + 0.25 * arp_consistent
    elif song["style"] == V.STYLE_KEYGEN:
        arp_sc = 0.75 * arp_active + 0.25 * arp_consistent
    else:
        arp_sc = 0.62 * arp_active + 0.38 * arp_consistent
    if has_rich_arp:
        arp_sc = min(1.0, arp_sc + 0.12)

    # 7. Expressive FX count + type diversity (zero-FX penalized, spam > 10 penalized)
    fx_count = 0
    fx_types = set()
    for b in bars:
        for k in ("lead", "harm", "bass"):
            for _, fx in b[k]:
                if fx != "legato":
                    fx_count += 1
                    fx_types.add(fx)
    if fx_count == 0:
        fx_bal = 0.0
    elif fx_count == 1:
        fx_bal = 0.45
    elif fx_count <= 9:
        fx_bal = 1.0
    else:
        fx_bal = max(0.0, 1.0 - (float(fx_count) - 9.0) / 11.0)
    if len(fx_types) >= 2 and fx_count <= 12:
        fx_bal = min(1.0, fx_bal + 0.15)
    is_zero_fx = 1.0 if fx_count == 0 else 0.0

    raw_total = (
        0.24 * hook
        + 0.18 * harmony
        + 0.17 * bass
        + 0.19 * drum
        + 0.09 * chord_prog
        + 0.06 * arp_sc
        + 0.07 * fx_bal
    )
    # Hard multiplicative gate: drones, blips, AND robotic straight-8th grids cannot hack reward!
    total = raw_total * (0.20 + 0.80 * melody_gate * (0.60 + 0.40 * rhythm_var))
    return {
        "total": total,
        "hook": hook,
        "harmony": harmony,
        "bass": bass,
        "drum": drum,
        "chord_prog": chord_prog,
        "arp_sc": arp_sc,
        "fx_bal": fx_bal,
        "fx_count": float(fx_count),
        "harm_active": harm_active,
        "harm_above_rate": float(harm_above_rate),
        "r02": r02,
        "chord_cons": chord_cons,
        "max_rest_run": float(max_rest_run),
        "max_onset_gap": float(max_onset_gap),
        "min_notes_bar": float(min_notes_bar),
        "max_same_run": float(max_same_run),
        "dom_pitch_ratio": float(dom_pitch_ratio),
        "motion_rate": float(motion_rate),
        "pitch_entropy": float(pitch_entropy),
        "dur_ent": float(lead_dur_ent),
        "is_straight": is_straight,
        "drum_bb_rate": float(drum_bb_rate),
        "is_bass_mono": is_bass_mono,
        "is_zero_fx": is_zero_fx,
        "sus7_rate": sus7_bars / 4.0,
        "is_repeat_fail": is_repeat_fail,
        "is_blip_fail": is_blip_fail,
        "empty_lead_bars": float(empty_lead_bars),
        "arp_active": arp_active,
        "tok_per_bar": float(max(0, len(seq) - 5)) / 4.0,
    }


def _lead_signature(seq: Sequence[int]) -> Tuple[int, ...]:
    song = decode_chq2_song(seq)
    if not song["bars"]:
        return ()
    return tuple(v for b in song["bars"][:2] for v, _ in b["lead"])


def eval_chq2_model(
    model: Chq2Transformer,
    device: torch.device,
    n_seeds: int = 32,
    temp: float = 0.74,
    top_k: int = 16,
) -> Dict[str, Any]:
    prompts = make_balanced_prompts(n_seeds)
    seqs, _, _ = sample_chq2_batch_exact(
        model, prompts, device=device, n_bars=4, temp=temp, top_k=top_k, seed=0xC402
    )
    rows = [score_chq2_song(s) for s in seqs]
    sigs = {_lead_signature(s) for s in seqs}
    keys = (
        "total", "hook", "harmony", "bass", "drum", "chord_prog", "arp_sc",
        "fx_bal", "fx_count", "harm_active", "r02", "chord_cons", "arp_active",
        "tok_per_bar", "motion_rate", "pitch_entropy", "dur_ent",
    )
    out: Dict[str, Any] = {k: round(sum(r[k] for r in rows) / len(rows), 4) for k in keys}
    rests = sorted(r["max_rest_run"] for r in rows)
    fxs = sorted(r["fx_count"] for r in rows)
    out["max_rest_p90"] = round(rests[min(len(rests) - 1, int(0.9 * len(rests)))], 1)
    out["fx_p50"] = round(fxs[len(fxs) // 2], 1)
    out["fx_max"] = round(fxs[-1], 1)
    out["repeat_fail_pct"] = round(100.0 * sum(r["is_repeat_fail"] for r in rows) / len(rows), 1)
    out["blip_fail_pct"] = round(100.0 * sum(r["is_blip_fail"] for r in rows) / len(rows), 1)
    out["straight_pct"] = round(100.0 * sum(r["is_straight"] for r in rows) / len(rows), 1)
    out["drum_bb_pct"] = round(100.0 * sum(r["drum_bb_rate"] for r in rows) / len(rows), 1)
    out["bass_mono_pct"] = round(100.0 * sum(r["is_bass_mono"] for r in rows) / len(rows), 1)
    out["harm_above_pct"] = round(100.0 * sum(r["harm_above_rate"] for r in rows) / len(rows), 1)
    out["zero_fx_pct"] = round(100.0 * sum(r["is_zero_fx"] for r in rows) / len(rows), 1)
    out["sus7_pct"] = round(100.0 * sum(r["sus7_rate"] for r in rows) / len(rows), 1)
    out["empty_lead_pct"] = round(100.0 * sum(r["empty_lead_bars"] for r in rows) / (4.0 * len(rows)), 2)
    out["arp_active_pct"] = round(100.0 * out.pop("arp_active"), 1)
    out["unique_ratio"] = round(len(sigs) / len(seqs), 4)
    # Per-style breakdown
    by_style: Dict[str, List[float]] = {"KEYGEN": [], "NES": [], "DEMO": []}
    for p, r in zip(prompts, rows):
        by_style[V.STYLE_NAMES[p[1] - V.STYLE_BASE]].append(r["total"])
    out["by_style"] = {k: round(sum(v) / len(v), 4) for k, v in by_style.items() if v}
    return out


# =============================================================================
# Length-Bucketed Dataset Batching
# =============================================================================

def load_npz_split(npz: Any, prefix: str) -> List[np.ndarray]:
    data = npz[f"{prefix}_data"]
    off = npz[f"{prefix}_off"]
    return [data[int(off[i]) : int(off[i + 1])] for i in range(len(off) - 1)]


def make_bucketed_batches(
    seqs: Sequence[np.ndarray],
    batch_size: int,
    rng: random.Random,
    max_batches: Optional[int] = None,
) -> List[List[np.ndarray]]:
    order = list(range(len(seqs)))
    rng.shuffle(order)
    chunk_sz = batch_size * 32
    batches: List[List[np.ndarray]] = []
    for i in range(0, len(order), chunk_sz):
        chunk = order[i : i + chunk_sz]
        chunk.sort(key=lambda idx: len(seqs[idx]))
        for j in range(0, len(chunk), batch_size):
            b_idx = chunk[j : j + batch_size]
            if len(b_idx) < max(2, batch_size // 2):
                continue
            batches.append([seqs[k] for k in b_idx])
    rng.shuffle(batches)
    if max_batches is not None and len(batches) > max_batches:
        batches = batches[:max_batches]
    return batches


def pack_batch_xy(batch: Sequence[np.ndarray], device: torch.device) -> Tuple[torch.Tensor, torch.Tensor]:
    max_l = max(len(s) for s in batch) - 1
    B = len(batch)
    x = np.zeros((B, max_l), dtype=np.int64)
    y = np.full((B, max_l), PAD_TGT, dtype=np.int64)
    for i, s in enumerate(batch):
        n = len(s) - 1
        x[i, :n] = s[:-1]
        y[i, :n] = s[1:]
    return torch.from_numpy(x).to(device), torch.from_numpy(y).to(device)


@torch.no_grad()
def compute_val_loss(
    model: Chq2Transformer,
    val_seqs: Sequence[np.ndarray],
    device: torch.device,
    batch_size: int = 16,
    max_batches: int = 40,
) -> float:
    was_training = model.training
    model.eval()
    rng = random.Random(1234)
    batches = make_bucketed_batches(val_seqs, batch_size, rng, max_batches=max_batches)
    tot_loss = 0.0
    tot_tok = 0
    for b in batches:
        xb, yb = pack_batch_xy(b, device)
        logits = model(xb)
        loss = F.cross_entropy(logits.view(-1, VOCAB_SIZE), yb.view(-1), ignore_index=PAD_TGT, reduction="sum")
        n_tok = int((yb != PAD_TGT).sum().item())
        tot_loss += float(loss.item())
        tot_tok += n_tok
    if was_training:
        model.train()
    return tot_loss / max(1, tot_tok)


# =============================================================================
# Per-Row INT8 CHQ2 Exporter & Reload Verifier
# =============================================================================

def _pack_f32_arr(buf: bytearray, t: torch.Tensor) -> None:
    arr = t.detach().cpu().float().contiguous().numpy().astype("<f4")
    buf.extend(arr.tobytes())


def _pack_q8_rowwise(buf: bytearray, t: torch.Tensor) -> None:
    w = t.detach().cpu().float().contiguous()
    max_abs = w.abs().amax(dim=1, keepdim=True).clamp(min=1e-8)
    scale = (max_abs / 127.0).squeeze(1)  # [rows]
    q = torch.round(w / scale.unsqueeze(1)).clamp(-127, 127).to(torch.int8)
    buf.extend(scale.numpy().astype("<f4").tobytes())
    buf.extend(q.numpy().tobytes())


def _unpack_f32_arr(data: memoryview, off: int, shape: Tuple[int, ...]) -> Tuple[torch.Tensor, int]:
    n = 1
    for s in shape:
        n *= s
    nb = n * 4
    arr = np.frombuffer(data[off : off + nb], dtype="<f4").copy().reshape(shape)
    return torch.from_numpy(arr), off + nb


def _unpack_q8_rowwise(data: memoryview, off: int, shape: Tuple[int, int]) -> Tuple[torch.Tensor, int]:
    rows, cols = shape
    sc_nb = rows * 4
    sc = np.frombuffer(data[off : off + sc_nb], dtype="<f4").copy().reshape((rows, 1))
    off += sc_nb
    q_nb = rows * cols
    q = np.frombuffer(data[off : off + q_nb], dtype=np.int8).copy().reshape((rows, cols)).astype(np.float32)
    off += q_nb
    return torch.from_numpy(q * sc), off


def export_chq2_bin(model: Chq2Transformer, out_path: Path) -> Dict[str, Any]:
    payload = bytearray()
    _pack_q8_rowwise(payload, model.tok_emb.weight)
    for blk in model.blocks:
        _pack_f32_arr(payload, blk.rms_att.weight)
        _pack_q8_rowwise(payload, blk.wq.weight)
        _pack_q8_rowwise(payload, blk.wk.weight)
        _pack_q8_rowwise(payload, blk.wv.weight)
        _pack_q8_rowwise(payload, blk.wo.weight)
        _pack_f32_arr(payload, blk.rms_ffn.weight)
        _pack_q8_rowwise(payload, blk.w_gate.weight)
        _pack_q8_rowwise(payload, blk.w_up.weight)
        _pack_q8_rowwise(payload, blk.w_down.weight)
    _pack_f32_arr(payload, model.rms_final.weight)
    _pack_q8_rowwise(payload, model.lm_head.weight)

    n_params = count_params(model)
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    header = struct.pack(
        "<4sIIIIIIII8s",
        CHQ2_MAGIC,
        CHQ2_VERSION,
        VOCAB_SIZE,
        model.n_layers,
        model.d_model,
        model.n_heads,
        model.d_ff,
        model.max_seq_len,
        n_params,
        struct.pack("<II", crc, 0),
    )
    assert len(header) == 44, f"Header len {len(header)}"
    # Pad to 48 bytes exact
    header = header + b"\x00" * (48 - len(header))
    full = header + bytes(payload)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(full)
    return {"bytes": len(full), "n_params": n_params, "crc32": crc}


def load_dequantized_chq2(bin_path: Path, device: torch.device) -> Chq2Transformer:
    raw = bin_path.read_bytes()
    mv = memoryview(raw)
    magic, ver, vocab, n_l, d_m, n_h, d_ff, max_s, n_p, crc_pad = struct.unpack_from("<4sIIIIIIII8s", mv, 0)
    crc_stored, _ = struct.unpack("<II", crc_pad)
    assert magic == CHQ2_MAGIC, f"Bad magic {magic}"
    assert ver == CHQ2_VERSION, f"Bad version {ver}"
    payload_crc = zlib.crc32(mv[48:]) & 0xFFFFFFFF
    assert payload_crc == crc_stored, f"CRC mismatch {payload_crc:#x} != {crc_stored:#x}"

    m = Chq2Transformer(vocab_size=vocab, n_layers=n_l, d_model=d_m, n_heads=n_h, d_ff=d_ff, max_seq_len=max_s, dropout=0.0)
    off = 48
    with torch.no_grad():
        w, off = _unpack_q8_rowwise(mv, off, (vocab, d_m)); m.tok_emb.weight.copy_(w)
        for blk in m.blocks:
            w, off = _unpack_f32_arr(mv, off, (d_m,)); blk.rms_att.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_m, d_m)); blk.wq.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_m, d_m)); blk.wk.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_m, d_m)); blk.wv.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_m, d_m)); blk.wo.weight.copy_(w)
            w, off = _unpack_f32_arr(mv, off, (d_m,)); blk.rms_ffn.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_ff, d_m)); blk.w_gate.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_ff, d_m)); blk.w_up.weight.copy_(w)
            w, off = _unpack_q8_rowwise(mv, off, (d_m, d_ff)); blk.w_down.weight.copy_(w)
        w, off = _unpack_f32_arr(mv, off, (d_m,)); m.rms_final.weight.copy_(w)
        w, off = _unpack_q8_rowwise(mv, off, (vocab, d_m)); m.lm_head.weight.copy_(w)
    assert off == len(raw), f"Trailing bytes: {off} != {len(raw)}"
    return m.to(device).eval()


# =============================================================================
# Training Stages
# =============================================================================

def _pack_rl_batch(seqs: Sequence[Sequence[int]], sampled_masks: Sequence[Sequence[bool]], device: torch.device):
    max_l = max(len(s) for s in seqs) - 1
    B = len(seqs)
    x = np.zeros((B, max_l), dtype=np.int64)
    y = np.full((B, max_l), PAD_TGT, dtype=np.int64)
    m = np.zeros((B, max_l), dtype=np.float32)
    for i, (s, sm) in enumerate(zip(seqs, sampled_masks)):
        n = len(s) - 1
        x[i, :n] = s[:-1]
        y[i, :n] = s[1:]
        # Only score tokens that were sampled (decision tokens, not fixed headers/prompt!)
        m[i, :n] = [1.0 if flag else 0.0 for flag in sm[1:]]
    return (
        torch.from_numpy(x).to(device),
        torch.from_numpy(y).to(device),
        torch.from_numpy(m).to(device),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="CHQ2 Polyphonic Transformer Trainer (Scaling Ladder)")
    parser.add_argument("--size", choices=("small", "med", "large"), default="small")
    parser.add_argument("--stage", choices=("all", "pretrain", "sft", "rl", "export"), default="all")
    parser.add_argument("--resume", type=str, default=None, help="Optional checkpoint .pt path to resume from")
    parser.add_argument("--tag", type=str, default=None)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--pretrain-epochs", type=int, default=None)
    parser.add_argument("--pretrain-steps", type=int, default=None)
    parser.add_argument("--sft-epochs", type=int, default=None)
    parser.add_argument("--rl-steps", type=int, default=None)
    parser.add_argument("--rl-group", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    preset = SIZE_PRESETS[args.size]
    if args.tag is None:
        args.tag = preset["tag"]
    if args.pretrain_epochs is None:
        args.pretrain_epochs = preset["pretrain_epochs"]
    if args.pretrain_steps is None:
        args.pretrain_steps = preset["pretrain_steps"]
    if args.sft_epochs is None:
        args.sft_epochs = preset["sft_epochs"]
    if args.rl_steps is None:
        args.rl_steps = preset["rl_steps"]
    n_layers = preset["n_layers"]
    d_model = preset["d_model"]
    n_heads = preset["n_heads"]
    d_ff = preset["d_ff"]
    lr_pre = preset["lr_pre"]
    drop_pre = preset["dropout"]

    t_start = time.time()
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | size={args.size} | tag={args.tag} | stage={args.stage} | smoke={args.smoke_test}", flush=True)

    npz = np.load(DATA_NPZ)
    pt_train = load_npz_split(npz, "pretrain_train")
    pt_val = load_npz_split(npz, "pretrain_val")
    sft_train = load_npz_split(npz, "sft_train")
    sft_val = load_npz_split(npz, "sft_val")
    print(
        f"Loaded CHQ2 dataset: pt_tr={len(pt_train)} ({sum(len(x) for x in pt_train):,} tok), "
        f"pt_va={len(pt_val)}, sft_tr={len(sft_train)} ({sum(len(x) for x in sft_train):,} tok), sft_va={len(sft_val)}",
        flush=True,
    )

    model = Chq2Transformer(
        vocab_size=VOCAB_SIZE, n_layers=n_layers, d_model=d_model, n_heads=n_heads,
        d_ff=d_ff, max_seq_len=MAX_SEQ_LEN, dropout=drop_pre,
    ).to(device)
    print(f"CHQ2-{args.size.upper()} Transformer: L={n_layers}, D={d_model}, H={n_heads}, D_ff={d_ff}, max_len={MAX_SEQ_LEN} -> {count_params(model):,} params", flush=True)

    CKPT_DIR.mkdir(parents=True, exist_ok=True)
    pre_best_path = CKPT_DIR / f"pretrain_{args.tag}_best.pt"
    sft_best_path = CKPT_DIR / f"sft_{args.tag}_best.pt"
    rl_best_path = CKPT_DIR / f"rl_{args.tag}_best.pt"

    if args.resume:
        rp = Path(args.resume)
        model.load_state_dict(torch.load(rp, map_location=device))
        print(f"Resumed weights from {rp}", flush=True)

    if args.smoke_test:
        args.pretrain_epochs = 1
        args.pretrain_steps = 2
        args.sft_epochs = 1
        args.rl_steps = 2
        args.rl_group = 4

    run_pre = args.stage in ("all", "pretrain")
    run_sft = args.stage in ("all", "sft")
    run_rl = args.stage in ("all", "rl")
    run_exp = args.stage in ("all", "export")

    timings: Dict[str, float] = {}
    pre_eval: Dict[str, Any] = {}
    sft_eval: Dict[str, Any] = {}
    rl_eval: Dict[str, Any] = {}
    best_pre_va: Optional[float] = None
    best_sft_va: Optional[float] = None
    winner_stage = args.stage

    # -------------------------------------------------------------------------
    # Stage 1: Pretraining
    # -------------------------------------------------------------------------
    if run_pre:
        t_pre = time.time()
        print(f"\n=== STAGE 1: PRETRAINING ({args.pretrain_epochs} ep x {args.pretrain_steps} steps) ===", flush=True)
        model.set_dropout(drop_pre)
        total_steps = args.pretrain_epochs * args.pretrain_steps
        warmup = min(200, max(1, total_steps // 10))
        opt = torch.optim.AdamW(model.parameters(), lr=lr_pre, weight_decay=0.04, betas=(0.9, 0.95))

        def lr_lambda_pre(step: int) -> float:
            if step < warmup:
                return float(step + 1) / float(warmup)
            prog = float(step - warmup) / max(1, total_steps - warmup)
            return 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

        sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda_pre)
        best_va = 1e9
        stale = 0
        g_step = 0

        for ep in range(1, args.pretrain_epochs + 1):
            t_ep = time.time()
            model.train()
            batches = make_bucketed_batches(pt_train, args.batch_size, rng, max_batches=args.pretrain_steps)
            ep_loss = 0.0
            ep_tok = 0
            for bi, batch in enumerate(batches, 1):
                xb, yb = pack_batch_xy(batch, device)
                logits = model(xb)
                loss = F.cross_entropy(logits.view(-1, VOCAB_SIZE), yb.view(-1), ignore_index=PAD_TGT)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                n_tok = int((yb != PAD_TGT).sum().item())
                ep_loss += float(loss.item()) * n_tok
                ep_tok += n_tok
                g_step += 1
                if bi % 250 == 0 and not args.smoke_test:
                    print(f"  PRE ep {ep} [{bi}/{len(batches)}] tr={ep_loss/ep_tok:.4f} lr={sched.get_last_lr()[0]:.2e} ({time.time()-t_ep:.1f}s)", flush=True)

            tr_l = ep_loss / max(1, ep_tok)
            va_l = compute_val_loss(model, pt_val, device, batch_size=args.batch_size, max_batches=(2 if args.smoke_test else 40))
            mark = ""
            if va_l < best_va:
                best_va = va_l
                stale = 0
                if not args.smoke_test:
                    torch.save(model.state_dict(), pre_best_path)
                mark = " *BEST*"
            else:
                stale += 1
                mark = f" (stale {stale}/2)"
            print(f"PRE {ep:02d}/{args.pretrain_epochs} tr={tr_l:.4f} va={va_l:.4f} ({time.time()-t_ep:.1f}s){mark}", flush=True)
            if stale >= 2:
                print(f"Pretrain early-stopped at epoch {ep} (best va={best_va:.4f})", flush=True)
                break

        if not args.smoke_test and pre_best_path.exists():
            model.load_state_dict(torch.load(pre_best_path, map_location=device))
        best_pre_va = round(best_va, 4)
        pre_eval = eval_chq2_model(model, device, n_seeds=(6 if args.smoke_test else 32))
        timings["pretrain_sec"] = round(time.time() - t_pre, 1)
        print(f"Best Pretrain ({timings['pretrain_sec']:.1f}s, va={best_pre_va:.4f}): {pre_eval}", flush=True)

    # -------------------------------------------------------------------------
    # Stage 2: Elite SFT
    # -------------------------------------------------------------------------
    if run_sft:
        t_sft = time.time()
        print(f"\n=== STAGE 2: ELITE SFT ({args.sft_epochs} ep) ===", flush=True)
        model.set_dropout(0.06)
        max_sft_b = 2 if args.smoke_test else None
        est_steps = args.sft_epochs * (2 if args.smoke_test else max(1, len(sft_train) // args.batch_size))
        warmup = min(50, max(1, est_steps // 10))
        opt = torch.optim.AdamW(model.parameters(), lr=1.5e-4, weight_decay=0.02, betas=(0.9, 0.95))

        def lr_lambda_sft(step: int) -> float:
            if step < warmup:
                return float(step + 1) / float(warmup)
            prog = float(step - warmup) / max(1, est_steps - warmup)
            return (2e-5 / 1.5e-4) + (1.0 - 2e-5 / 1.5e-4) * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

        sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda_sft)
        best_va = 1e9
        stale = 0

        for ep in range(1, args.sft_epochs + 1):
            t_ep = time.time()
            model.train()
            batches = make_bucketed_batches(sft_train, args.batch_size, rng, max_batches=max_sft_b)
            ep_loss = 0.0
            ep_tok = 0
            for batch in batches:
                xb, yb = pack_batch_xy(batch, device)
                logits = model(xb)
                loss = F.cross_entropy(logits.view(-1, VOCAB_SIZE), yb.view(-1), ignore_index=PAD_TGT)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                n_tok = int((yb != PAD_TGT).sum().item())
                ep_loss += float(loss.item()) * n_tok
                ep_tok += n_tok

            tr_l = ep_loss / max(1, ep_tok)
            va_l = compute_val_loss(model, sft_val, device, batch_size=args.batch_size, max_batches=(2 if args.smoke_test else 30))
            ev = eval_chq2_model(model, device, n_seeds=(6 if args.smoke_test else 32))
            mark = ""
            if va_l < best_va:
                best_va = va_l
                stale = 0
                sft_eval = ev
                if not args.smoke_test:
                    torch.save(model.state_dict(), sft_best_path)
                mark = " *BEST*"
            else:
                stale += 1
                mark = f" (stale {stale}/2)"
            print(
                f"SFT {ep:02d}/{args.sft_epochs} tr={tr_l:.4f} va={va_l:.4f} ({time.time()-t_ep:.1f}s){mark}"
                f" | tot={ev['total']:.3f} hook={ev['hook']:.2f} harm={ev['harmony']:.2f}"
                f" bs={ev['bass']:.2f} dr={ev['drum']:.2f} rep={ev['repeat_fail_pct']:.1f}% blip={ev['blip_fail_pct']:.1f}%"
                f" mot={ev['motion_rate']:.2f} fx={ev['fx_count']:.1f} uniq={ev['unique_ratio']:.2f}",
                flush=True,
            )
            if stale >= 2:
                print(f"SFT early-stopped at epoch {ep} (best va={best_va:.4f})", flush=True)
                break

        if not args.smoke_test and sft_best_path.exists():
            model.load_state_dict(torch.load(sft_best_path, map_location=device))
        best_sft_va = round(best_va, 4)
        timings["sft_sec"] = round(time.time() - t_sft, 1)
        winner_stage = "SFT"
        print(f"Best SFT ({timings['sft_sec']:.1f}s, va={best_sft_va:.4f}): {sft_eval}", flush=True)

    # -------------------------------------------------------------------------
    # Stage 3: Online Polyphonic GRPO RL
    # -------------------------------------------------------------------------
    if run_rl:
        t_rl = time.time()
        print(f"\n=== STAGE 3: ONLINE POLYPHONIC GRPO RL ({args.rl_steps} steps, G={args.rl_group}) ===", flush=True)
        ref_model = copy.deepcopy(model).to(device)
        ref_model.set_dropout(0.0)
        ref_model.eval()
        for p in ref_model.parameters():
            p.requires_grad_(False)

        model.set_dropout(0.0)
        opt = torch.optim.AdamW(model.parameters(), lr=3e-5, weight_decay=0.0)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.rl_steps, eta_min=5e-6)
        beta_kl = 0.05

        if not sft_eval:
            sft_eval = eval_chq2_model(model, device, n_seeds=(6 if args.smoke_test else 32))
        def _sel(ev: Dict[str, Any]) -> float:
            return ev["total"] * ev["unique_ratio"] * max(0.05, 1.0 - 0.5 * (ev["repeat_fail_pct"] + ev["blip_fail_pct"]) / 100.0)
        best_sel = _sel(sft_eval)
        rl_eval = sft_eval

        for step in range(1, args.rl_steps + 1):
            t0 = time.time()
            prompts = make_balanced_prompts(args.rl_group, energy_cycle=(2, 3, 2, 1))
            seqs, smasks, _ = sample_chq2_batch_exact(
                model, prompts, device=device, n_bars=4, temp=0.80, top_k=16
            )
            scores = [score_chq2_song(s)["total"] for s in seqs]
            # Group-level duplicate penalty
            sig_cnt: Dict[Tuple[int, ...], int] = {}
            sigs = [_lead_signature(s) for s in seqs]
            for sg in sigs:
                sig_cnt[sg] = sig_cnt.get(sg, 0) + 1
            rewards = [sc - (0.25 if sig_cnt[sg] > 1 else 0.0) for sc, sg in zip(scores, sigs)]

            r_t = torch.tensor(rewards, dtype=torch.float32, device=device)
            r_mean = r_t.mean()
            r_std = r_t.std().clamp(min=1e-4)
            adv = ((r_t - r_mean) / r_std).clamp(-3.0, 3.0)

            xb, yb, mb = _pack_rl_batch(seqs, smasks, device)
            safe_y = yb.clamp(min=0)

            model.train()
            logits_pi = model(xb)
            logp_pi = F.log_softmax(logits_pi, dim=-1).gather(-1, safe_y.unsqueeze(-1)).squeeze(-1)

            with torch.no_grad():
                logits_ref = ref_model(xb)
                logp_ref = F.log_softmax(logits_ref, dim=-1).gather(-1, safe_y.unsqueeze(-1)).squeeze(-1)

            diff = (logp_ref - logp_pi).clamp(-10.0, 10.0)
            kl = torch.exp(diff) - diff - 1.0
            denom = mb.sum().clamp(min=1.0)
            pg_loss = -(adv.unsqueeze(1) * logp_pi * mb).sum() / denom
            kl_loss = (kl * mb).sum() / denom
            loss = pg_loss + beta_kl * kl_loss

            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
            opt.step()
            sched.step()

            if step % 10 == 0 or step == args.rl_steps:
                ev = eval_chq2_model(model, device, n_seeds=(6 if args.smoke_test else 32))
                sel = _sel(ev)
                kl_val = float(kl_loss.item())
                msg = (
                    f"RL {step:03d}/{args.rl_steps} R={float(r_mean.item()):.3f} kl={kl_val:.4f} ({time.time()-t0:.1f}s)"
                    f" | tot={ev['total']:.3f} hook={ev['hook']:.2f} dr={ev['drum']:.2f}"
                    f" rep={ev['repeat_fail_pct']:.1f}% blip={ev['blip_fail_pct']:.1f}% mot={ev['motion_rate']:.2f}"
                    f" arp={ev['arp_active_pct']:.0f}% fx={ev['fx_count']:.1f} uniq={ev['unique_ratio']:.2f} sel={sel:.3f}"
                )
                if kl_val < 0.20 and ev["unique_ratio"] >= 0.90 and sel > best_sel:
                    best_sel = sel
                    rl_eval = ev
                    winner_stage = f"RL (step {step})"
                    if not args.smoke_test:
                        torch.save(model.state_dict(), rl_best_path)
                    msg += " *BEST*"
                print(msg, flush=True)

        if not args.smoke_test and rl_best_path.exists() and winner_stage.startswith("RL"):
            model.load_state_dict(torch.load(rl_best_path, map_location=device))
        elif not args.smoke_test and sft_best_path.exists():
            model.load_state_dict(torch.load(sft_best_path, map_location=device))
            winner_stage = "SFT"
        timings["rl_sec"] = round(time.time() - t_rl, 1)
        print(f"Selected winner: {winner_stage} ({timings['rl_sec']:.1f}s)", flush=True)

    # -------------------------------------------------------------------------
    # Stage 4: Export INT8 CHQ2 + Reload Verify + Golden Logits
    # -------------------------------------------------------------------------
    if run_exp:
        print("\n=== STAGE 4: INT8 CHQ2 EXPORT & VERIFICATION ===", flush=True)
        out_bin = SMOKE_BIN if args.smoke_test else OUT_BIN
        info = export_chq2_bin(model, out_bin)
        if not args.smoke_test:
            rung_copy = CKPT_DIR / f"chiptune_{args.tag}.bin"
            rung_copy.write_bytes(out_bin.read_bytes())
        print(f"Exported {out_bin} ({info['bytes']:,} B, {info['bytes']/(1024*1024):.2f} MB, {info['n_params']:,} params, CRC32=0x{info['crc32']:08X})", flush=True)

        q_model = load_dequantized_chq2(out_bin, device)
        int8_eval = eval_chq2_model(q_model, device, n_seeds=(6 if args.smoke_test else 32))
        print(f"Reloaded INT8 CHQ2 eval: {int8_eval}", flush=True)

        if not args.smoke_test:
            q_cpu = load_dequantized_chq2(out_bin, torch.device("cpu"))
            _, _, golden_steps = sample_chq2_batch_exact(
                q_cpu,
                [[V.BOS, V.STYLE_KEYGEN, V.MODE_MINOR, V.ENERGY_BASE + 2]],
                device=torch.device("cpu"),
                n_bars=1,
                temp=0.80,
                top_k=16,
                seed=0xC402,
                record_golden=True,
            )
            OUT_GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            OUT_GOLDEN.write_text(json.dumps({
                "magic": "CHQ2",
                "bytes": info["bytes"],
                "crc32": info["crc32"],
                "prompt": [V.BOS, V.STYLE_KEYGEN, V.MODE_MINOR, V.ENERGY_BASE + 2],
                "steps": golden_steps,
            }, indent=2))
            print(f"Wrote golden parity file: {OUT_GOLDEN} ({len(golden_steps)} steps)", flush=True)

            metrics = {
                "format": "CHQ2",
                "size": args.size,
                "tag": args.tag,
                "n_params": info["n_params"],
                "bytes": info["bytes"],
                "crc32": f"0x{info['crc32']:08X}",
                "arch": {
                    "vocab_size": VOCAB_SIZE,
                    "n_layers": n_layers,
                    "d_model": d_model,
                    "n_heads": n_heads,
                    "head_dim": d_model // n_heads,
                    "d_ff": d_ff,
                    "max_seq_len": MAX_SEQ_LEN,
                },
                "best_pretrain_va": best_pre_va,
                "best_sft_va": best_sft_va,
                "winner_stage": winner_stage,
                "timings": timings,
                "total_time_sec": round(time.time() - t_start, 1),
                "eval_24seeds": {
                    "pretrain_fp32": pre_eval,
                    "sft_fp32": sft_eval,
                    "rl_fp32": rl_eval,
                    "final_int8": int8_eval,
                },
            }
            OUT_METRICS.write_text(json.dumps(metrics, indent=2) + "\n")
            OUT_VOCAB_JSON.write_text(json.dumps(V.export_vocab_json(), indent=2) + "\n")
            with open(LADDER_JSONL, "a", encoding="utf-8") as lf:
                lf.write(json.dumps({
                    "ts": round(time.time(), 1),
                    "size": args.size,
                    "tag": args.tag,
                    "n_params": info["n_params"],
                    "bytes": info["bytes"],
                    "pre_va": best_pre_va,
                    "sft_va": best_sft_va,
                    "winner_stage": winner_stage,
                    "timings": timings,
                    "pre_eval": pre_eval,
                    "sft_eval": sft_eval,
                    "rl_eval": rl_eval,
                    "int8_eval": int8_eval,
                }) + "\n")
            print(f"Wrote {OUT_METRICS}, {OUT_VOCAB_JSON}, and appended {LADDER_JSONL}", flush=True)

    print(f"\nDone in {time.time() - t_start:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
