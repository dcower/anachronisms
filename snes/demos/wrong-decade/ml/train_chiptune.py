#!/usr/bin/env python3
"""1.58-Bit Ternary QAT Trainer for WRONG DECADE Chiptune MinGRU (CHIP v1).

Trains a 2-layer pure-integer 1.58-bit MinGRU + ReLU FFN (L=2, D=64, D_ff=32,
direct x += h residual, V=112, M_out=96, 17,202 B single-bank binary) on real
keygen/cracktro .xm/.mod sequences using Apple Silicon MPS / CPU.

Matches `ml/SPEC.md` v1.0 and `ml/ref_chiptune.py` bit-for-bit!
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from ref_chiptune import (
    AMIN_HARM_PCS,
    ARP_STYLE_BASE,
    BASS_WORD_BASE,
    CHORD_BASE,
    CHORD_PCS,
    D_FF,
    D_MODEL,
    DEFAULT_TEMP,
    DRUM_FILL_BASE,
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
    N_LAYERS,
    N_MEL_DUR_FX,
    N_MEL_PITCHES,
    PITCH_TABLE,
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
    TOTAL_WEIGHT_BYTES,
    VOCAB_SIZE,
    ChipModel,
    ComposedSong,
    LayerBlocks,
    TernaryBlock,
    VocabTables,
    build_exp_luts,
    build_sigmoid_lut,
    build_tanh_lut,
    compose_full_song,
)

ACT_SCALE = 127.0   # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0   # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0  # Q3.4 logits in [-127, 127]
PAD_TGT = -100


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

        mult_f = torch.clamp(
            torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0),
            1.0,
            32767.0,
        )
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
        mult_q15 = int(
            torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0), 1.0, 32767.0).item()
        )
        bias_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return TernaryBlock(
            rows=self.out_features,
            cols=self.in_features,
            weights=w_t,
            bias=bias_i8,
            mult_q15=mult_q15,
        )


class ChipMinGRULayerQAT(nn.Module):
    """Feng et al. 2024 MinGRU with direct residual x += h[l] + ReLU FFN (64 -> 32 -> 64)."""

    def __init__(self, d_model: int, d_ff: int):
        super().__init__()
        self.w_z = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_h = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_up = TernaryLinearQAT(d_model, d_ff, ACT_SCALE, ACT_SCALE)
        self.w_dn = TernaryLinearQAT(d_ff, d_model, ACT_SCALE, ACT_SCALE)

        # Multi-timescale Chrono gate-bias init:
        #   ch 0..23:  fast (pitch/dur pairs, beat steps, active chord)
        #   ch 24..47: medium (4-bar hook motif memory: bar 0 -> bar 2!)
        #   ch 48..63: slow (full 4-window song cohesion: A/B/A'/Counter/Outro)
        with torch.no_grad():
            self.w_z.bias[:24].uniform_(-0.2, 0.9)
            self.w_z.bias[24:48].uniform_(-2.2, -0.9)
            self.w_z.bias[48:].uniform_(-3.8, -2.5)

    def forward(
        self,
        x: torch.Tensor,
        qat: bool,
        drop_p: float = 0.0,
    ) -> torch.Tensor:
        B, T_seq, D = x.shape
        z_pre = self.w_z(x, qat=qat)
        h_pre = self.w_h(x, qat=qat)

        z = torch.sigmoid(z_pre)
        ht = torch.tanh(h_pre)
        if qat:
            z = ste_round(z * 255.0) / 255.0
            ht = fake_quant_i8(ht, ACT_SCALE)

        h_cur = torch.zeros((B, D), device=x.device, dtype=x.dtype)
        h_list = []
        for t in range(T_seq):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h_cur = (1.0 - zt) * h_cur + zt * htt
            if qat:
                h_cur = fake_quant_i8(h_cur, ACT_SCALE)
            h_list.append(h_cur)
        h_seq = torch.stack(h_list, dim=1)

        # Direct MinGRU residual: x = clamp_i8(x + h[l]) (matches ml/SPEC.md §2.2!)
        x = torch.clamp(x + h_seq, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        # ReLU FFN: 64 -> 32 -> 64
        u = F.relu(self.w_up(x, qat=qat))
        if drop_p > 0.0 and self.training:
            u = F.dropout(u, p=drop_p, training=True)
        d = self.w_dn(u, qat=qat)
        x = torch.clamp(x + d, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        return x

    @torch.no_grad()
    def export_layer(self) -> LayerBlocks:
        return LayerBlocks(
            w_z=self.w_z.export_block(),
            w_h=self.w_h.export_block(),
            w_up=self.w_up.export_block(),
            w_dn=self.w_dn.export_block(),
        )


class ChipMinGRUModel(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([ChipMinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

    def forward(self, tokens: torch.Tensor, qat: bool = True, drop_p: float = 0.0) -> torch.Tensor:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        for lyr in self.layers:
            x = lyr(x, qat=qat, drop_p=drop_p)
        return self.lm_head(x, qat=qat)

    @torch.no_grad()
    def export_chip(self) -> ChipModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return ChipModel(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_luts=build_exp_luts(),
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


# =============================================================================
# Sequence Alignment & Per-Step Slot Range Annotation (Matching SPEC.md §5)
# =============================================================================

# Slot class IDs -> [lo, hi] masks
SLOT_RANGES: Tuple[Tuple[int, int], ...] = (
    (CHORD_BASE, CHORD_BASE + N_CHORDS - 1),              # 0: CHORD (0..11)
    (ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1),  # 1: ARP (12..14)
    (BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1),  # 2: BASS (16..31)
    (DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1),  # 3: DRUM_GROOVE (32..47)
    (DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1),   # 4: DRUM_FILL (32..55)
    (MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1),      # 5: MEL_PITCH (56..79)
    (MEL_DUR_BASE, MEL_DUR_BASE + N_MEL_DUR_FX - 1),           # 6: MEL_DUR_NOTE (80..95)
    (MEL_DUR_BASE, MEL_DUR_BASE + 5),                          # 7: MEL_DUR_REST (80..85)
)


def build_slot_mask_table(device: torch.device) -> torch.Tensor:
    """[8, M_OUT] additive logit masks indexed by slot_cls."""
    tbl = torch.full((len(SLOT_RANGES), M_OUT), -1e4, dtype=torch.float32, device=device)
    for idx, (lo, hi) in enumerate(SLOT_RANGES):
        tbl[idx, lo : hi + 1] = 0.0
    return tbl


def annotate_sequence(seq: Sequence[int], max_len: int) -> Tuple[List[int], List[int], List[int], List[float]]:
    """Build (inp, tgt, slot_cls, loss_w) padded to max_len matching exact GSU inference."""
    L = len(seq)
    inp = list(seq) + [0] * (max_len - L)
    tgt = [PAD_TGT] * max_len
    scls = [0] * max_len
    lw = [0.0] * max_len

    # Walk token stream to identify conditioning vs predicted target positions
    role = 0
    expect_chord_ctx = False
    for t in range(L - 1):
        cur = seq[t]
        nxt = seq[t + 1]
        if cur >= 96:
            role = cur
            if role in (ROLE_LEAD_A, ROLE_LEAD_B, ROLE_LEAD_AP, ROLE_COUNTER, ROLE_OUTRO):
                # Next token is bar-0 chord context (conditioning, NOT predicted!)
                continue
        if nxt >= 96:
            # Next token is a ROLE prefix -> conditioning, no target!
            continue

        if role in (ROLE_CHORDS_A, ROLE_CHORDS_B):
            tgt[t] = nxt
            scls[t] = 0
            lw[t] = 2.0
        elif role == ROLE_ARP:
            tgt[t] = nxt
            scls[t] = 1
            lw[t] = 1.2
        elif role in (ROLE_BASS_A, ROLE_BASS_B):
            tgt[t] = nxt
            scls[t] = 2
            lw[t] = 1.6
        elif role in (ROLE_DRUMS_A, ROLE_DRUMS_B):
            tgt[t] = nxt
            scls[t] = 3
            lw[t] = 1.5
        elif role == ROLE_DRUM_FILL:
            tgt[t] = nxt
            scls[t] = 4
            lw[t] = 1.5
        elif role in (ROLE_LEAD_A, ROLE_LEAD_B, ROLE_LEAD_AP, ROLE_COUNTER, ROLE_OUTRO):
            if nxt < CHORD_BASE + N_CHORDS:
                # Bar chord conditioning token -> no target!
                continue
            elif MEL_PITCH_BASE <= nxt < MEL_PITCH_BASE + N_MEL_PITCHES:
                tgt[t] = nxt
                scls[t] = 5
                # Emphasize Lead A & Lead B pitch quality!
                lw[t] = 2.0 if role == ROLE_LEAD_A else (1.5 if role == ROLE_LEAD_B else 1.2)
            elif MEL_DUR_BASE <= nxt < MEL_DUR_BASE + N_MEL_DUR_FX:
                tgt[t] = nxt
                scls[t] = 7 if cur == MEL_REST_TOK else 6
                lw[t] = 1.4 if role == ROLE_LEAD_A else 1.1

    return inp, tgt, scls, lw


def load_dataset(path: Path) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    raw = json.loads(path.read_text())
    seqs: List[List[int]] = raw["sequences"]
    max_len = max(len(s) for s in seqs)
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


# =============================================================================
# True Pure-Integer Chiptune Hookiness Evaluator
# =============================================================================


def _melody_bar_onsets(mel_bytes: bytes, bar_idx: int) -> set[int]:
    base = bar_idx * 32
    return {r for r in range(16) if mel_bytes[base + 2 * r] >= 0x20}


def score_composed_song(song: ComposedSong) -> Dict[str, float]:
    """Score a pure-integer composed song on genuine keygen hookiness & musicality."""
    lead_a = song.aram_units["LEAD_A"]
    lead_b = song.aram_units["LEAD_B"]
    bass_a = song.aram_units["BASS_A"]
    drums_a = song.aram_units["DRUMS_A"]
    drums_fill = song.aram_units["DRUMS_FILL"]

    # 1. Lead A analysis (4 bars)
    a_notes: List[Tuple[int, int, int]] = []  # (bar, row, midi)
    bar_note_counts = [0, 0, 0, 0]
    in_key_a = 0
    chord_lock_hits = 0
    chord_lock_tot = 0
    fx_used = 0
    for b in range(4):
        ch_pcs = CHORD_PCS[song.chords_a_toks[b]]
        for r in range(16):
            n = lead_a[b * 32 + 2 * r]
            fx = lead_a[b * 32 + 2 * r + 1]
            if n >= 0x20:
                a_notes.append((b, r, n))
                bar_note_counts[b] += 1
                if (n % 12) in AMIN_HARM_PCS:
                    in_key_a += 1
                if r in (0, 4, 8, 12):
                    chord_lock_tot += 1
                    if (n % 12) in ch_pcs:
                        chord_lock_hits += 1
                if fx != 0:
                    fx_used += 1

    # Also check Lead B & Outro in-key
    all_mel_notes = list(a_notes)
    in_key_all = in_key_a
    tot_all = len(a_notes)
    for unit_name in ("LEAD_B", "COUNTER", "OUTRO"):
        buf = song.aram_units[unit_name]
        for i in range(0, len(buf), 2):
            n = buf[i]
            if n >= 0x20:
                tot_all += 1
                if (n % 12) in AMIN_HARM_PCS:
                    in_key_all += 1

    in_key_pct = in_key_all / max(1, tot_all)
    out_of_key_a = len(a_notes) - in_key_a

    # 2. Bar 1 <-> Bar 3 (b0 <-> b2) rhythmic & motivic identity (Storyboard §8.3: >= 50%!)
    o0 = _melody_bar_onsets(lead_a, 0)
    o2 = _melody_bar_onsets(lead_a, 2)
    rhythm_id_13 = (len(o0 & o2) / len(o0 | o2)) if (o0 and o2) else 0.0
    # Motivic contour overlap: shared pitches on same rows
    p0 = {r: lead_a[2 * r] for r in o0}
    p2 = {r: lead_a[64 + 2 * r] for r in o2}
    same_pitch_13 = sum(1 for r in (o0 & o2) if abs(p0[r] - p2[r]) <= 2) / max(1, len(o0 | o2))

    # 3. Distinct pitches, melodic motion, beat-coverage & rhythmic balance (anti-spam!)
    pitches_a = [m for _, _, m in a_notes]
    uniq_pitches = len(set(pitches_a))
    max_leap = max((abs(pitches_a[i] - pitches_a[i - 1]) for i in range(1, len(pitches_a))), default=0)
    p_span = (max(pitches_a) - min(pitches_a)) if pitches_a else 0
    in_sweet_range = sum(1 for m in pitches_a if 69 <= m <= 88) / max(1, len(pitches_a))

    # Measure rhythmic spread across all 4 beats (penalizes dead beat 1-2 + jammed beat 3!)
    first_half_hits = sum(1 for _, r, _ in a_notes if 2 <= r <= 7)
    second_half_hits = sum(1 for _, r, _ in a_notes if 8 <= r <= 15)
    beat_balance = min(1.0, first_half_hits / 6.0) * 0.65 + min(1.0, second_half_hits / 6.0) * 0.35

    # Penalize consecutive identical pitches (>2 in a row) & consecutive 16th-note bursts (>2 in a row)
    max_same_run = 1
    cur_run = 1
    for i in range(1, len(pitches_a)):
        if pitches_a[i] == pitches_a[i - 1]:
            cur_run += 1
            max_same_run = max(max_same_run, cur_run)
        else:
            cur_run = 1
    melodic_motion = 1.0 if max_same_run <= 2 else (0.75 if max_same_run == 3 else 0.35)

    consec_16th = 0
    max_consec_16th = 0
    for b in range(4):
        onsets = sorted(_melody_bar_onsets(lead_a, b))
        for k in range(1, len(onsets)):
            if onsets[k] - onsets[k - 1] == 1:
                consec_16th += 1
                max_consec_16th = max(max_consec_16th, consec_16th)
            else:
                consec_16th = 0
    rhythm_clean = 1.0 if max_consec_16th <= 1 else (0.75 if max_consec_16th == 2 else 0.35)

    # Syncopation: buoyant 8ths/dotted-8ths/off-16ths (r % 4 in (2, 3))
    syncop_hits = sum(1 for _, r, _ in a_notes if (r % 4) in (2, 3)) / max(1, len(a_notes))
    last_a_pc = (a_notes[-1][2] % 12) if a_notes else -1
    good_cadence = 1.0 if last_a_pc in (9, 4, 0, 7) else 0.3

    # 4. Chord progression quality (strongly reward 3-4 distinct chords & A-minor Euro-scene drive!)
    ch_a = song.chords_a_toks
    ch_b = song.chords_b_toks
    ch_a_uniq = len(set(ch_a))
    ch_b_uniq = len(set(ch_b))
    starts_amin = 1.0 if ch_a[0] in (0, 8, 10) else 0.35
    ch_prog_score = (
        starts_amin * 0.30
        + (1.0 if ch_a_uniq >= 3 else (0.45 if ch_a_uniq == 2 else 0.10)) * 0.45
        + (1.0 if ch_b_uniq >= 3 else (0.55 if ch_b_uniq == 2 else 0.15)) * 0.15
        + (1.0 if ch_a != ch_b else 0.20) * 0.10
    )

    # 5. Bass octave bounce & energy
    bass_notes = [b & 0x7F for b in bass_a[:16] if (b & 0x7F) >= 0x20]
    bass_oct_jumps = sum(
        1 for i in range(1, len(bass_notes)) if abs(bass_notes[i] - bass_notes[i - 1]) == 12
    )
    bass_bounce = min(1.0, bass_oct_jumps / 4.0) * (1.0 if len(bass_notes) >= 8 else 0.5)

    # 6. Drum drive & bar-4 fill energy
    kick_hits = sum(1 for b in drums_a[:16] if b & 0x01)
    snare_hits = sum(1 for b in drums_a[:16] if b & 0x02)
    hat_hits = sum(1 for b in drums_a[:16] if b & 0x0C)
    fill_hits = sum(1 for b in drums_fill[8:16] if b & 0xE2)
    drum_drive = (
        (1.0 if 2 <= kick_hits <= 6 else 0.4) * 0.35
        + (1.0 if 2 <= snare_hits <= 4 else 0.4) * 0.35
        + (1.0 if hat_hits >= 6 else 0.5) * 0.15
        + (1.0 if fill_hits >= 3 else 0.3) * 0.15
    )

    # 7. Activity (zero dead bars in Lead A or Lead B)
    active_a = all(c >= 3 for c in bar_note_counts)
    b_counts = [sum(1 for r in range(16) if lead_b[b * 32 + 2 * r] >= 0x20) for b in range(4)]
    active_b = all(c >= 2 for c in b_counts)

    pitch_sweet = 1.0 if 5 <= uniq_pitches <= 7 else (0.75 if uniq_pitches in (4, 8) else 0.35)
    leap_score = 1.0 if 5 <= max_leap <= 12 else (0.6 if max_leap in (4, 14) else 0.25)
    span_score = 1.0 if 7 <= p_span <= 17 else 0.45
    chord_lock = chord_lock_hits / max(1, chord_lock_tot)

    # Composite hookiness score [0..1]
    hook_score = (
        0.14 * min(1.0, rhythm_id_13 / 0.70)
        + 0.06 * min(1.0, same_pitch_13 / 0.45)
        + 0.13 * in_key_pct
        + 0.10 * ch_prog_score
        + 0.11 * beat_balance
        + 0.08 * melodic_motion
        + 0.07 * rhythm_clean
        + 0.08 * chord_lock
        + 0.06 * pitch_sweet
        + 0.05 * leap_score
        + 0.03 * span_score
        + 0.03 * in_sweet_range
        + 0.02 * min(1.0, syncop_hits / 0.50)
        + 0.02 * good_cadence
        + 0.01 * bass_bounce
        + 0.01 * drum_drive
    )
    if not active_a:
        hook_score *= 0.65
    if not active_b:
        hook_score *= 0.85
    if out_of_key_a > 1:
        hook_score *= 0.75

    return {
        "hook_score": round(hook_score, 4),
        "rhythm_id_13": round(rhythm_id_13, 4),
        "same_pitch_13": round(same_pitch_13, 4),
        "in_key_pct": round(in_key_pct, 4),
        "out_of_key_a": out_of_key_a,
        "chord_lock": round(chord_lock, 4),
        "ch_a_uniq": ch_a_uniq,
        "beat_balance": round(beat_balance, 4),
        "melodic_motion": round(melodic_motion, 4),
        "rhythm_clean": round(rhythm_clean, 4),
        "uniq_pitches_a": uniq_pitches,
        "max_leap_a": max_leap,
        "p_span_a": p_span,
        "syncop_a": round(syncop_hits, 4),
        "bass_bounce": round(bass_bounce, 4),
        "drum_drive": round(drum_drive, 4),
        "active_a": float(active_a),
        "active_b": float(active_b),
        "total_emitted": song.total_emitted,
        "total_steps": song.total_steps,
    }


def eval_integer_rollouts(model: ChipModel, vocab: VocabTables, n_seeds: int = 32) -> Dict[str, float]:
    metrics_list = []
    uniq_leads = set()
    for sd in range(100, 100 + n_seeds):
        song = compose_full_song(model, vocab, seed_u16=sd, temp_idx=DEFAULT_TEMP)
        m = score_composed_song(song)
        metrics_list.append(m)
        uniq_leads.add(song.aram_units["LEAD_A"].hex())

    def avg(key: str) -> float:
        return sum(m[key] for m in metrics_list) / max(1, len(metrics_list))

    return {
        "mean_hook_score": round(avg("hook_score"), 4),
        "max_hook_score": round(max(m["hook_score"] for m in metrics_list), 4),
        "mean_rhythm_id_13": round(avg("rhythm_id_13"), 4),
        "mean_in_key_pct": round(avg("in_key_pct"), 4),
        "mean_chord_lock": round(avg("chord_lock"), 4),
        "mean_bass_bounce": round(avg("bass_bounce"), 4),
        "mean_drum_drive": round(avg("drum_drive"), 4),
        "unique_lead_ratio": round(len(uniq_leads) / max(1, n_seeds), 4),
        "mean_emitted": round(avg("total_emitted"), 1),
        "mean_steps": round(avg("total_steps"), 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train WRONG DECADE 2-Layer D=64 Ternary MinGRU")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/_local/wrong-decade/corpus/parsed_dataset.json"),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml/out"),
    )
    parser.add_argument("--epochs", type=int, default=45)
    parser.add_argument("--warmup-epochs", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=5e-3)
    parser.add_argument("--seed", type=int, default=1993)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training WRONG DECADE CHIP v1 MinGRU (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}) on {device}", flush=True)

    vocab_path = args.out_dir / "vocab_tables.bin"
    vocab = VocabTables.unpack(vocab_path.read_bytes())

    t0 = time.time()
    X, Y, C, W = load_dataset(args.dataset)
    N, T_max = X.shape
    n_val = max(64, int(N * 0.08))
    X_tr, Y_tr, C_tr, W_tr = X[:-n_val], Y[:-n_val], C[:-n_val], W[:-n_val]
    X_va, Y_va, C_va, W_va = X[-n_val:], Y[-n_val:], C[-n_val:], W[-n_val:]
    print(f"Loaded {N} real keygen song sequences ({X_tr.shape[0]} train / {X_va.shape[0]} val, T_max={T_max}) in {time.time()-t0:.1f}s", flush=True)

    model = ChipMinGRUModel().to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Model parameters: {n_params:,}", flush=True)

    slot_mask_tbl = build_slot_mask_table(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=2e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=2e-4)

    best_score = -1.0
    best_chip: Optional[ChipModel] = None
    best_ev: Optional[Dict[str, float]] = None
    best_epoch = 0

    for epoch in range(1, args.epochs + 1):
        qat = epoch > args.warmup_epochs
        model.train()
        perm = torch.randperm(X_tr.shape[0])
        tr_loss_sum = 0.0
        n_steps = 0
        ep_t0 = time.time()

        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = perm[start : start + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            cb = C_tr[idx].to(device)
            wb = W_tr[idx].to(device)

            logits = model(xb, qat=qat, drop_p=0.06 if not qat else 0.02)
            mask = slot_mask_tbl[cb]  # [B, T, M_OUT]
            masked_logits = logits + mask
            per_tok = F.cross_entropy(
                masked_logits.reshape(-1, M_OUT),
                yb.reshape(-1),
                ignore_index=PAD_TGT,
                reduction="none",
            ).reshape(xb.shape[0], T_max)
            loss = (per_tok * wb).sum() / wb.sum().clamp(min=1.0)

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            tr_loss_sum += float(loss.item())
            n_steps += 1

        scheduler.step()

        model.eval()
        with torch.no_grad():
            va_loss_sum = 0.0
            va_n = 0
            for start in range(0, X_va.shape[0], args.batch_size):
                xb = X_va[start : start + args.batch_size].to(device)
                yb = Y_va[start : start + args.batch_size].to(device)
                cb = C_va[start : start + args.batch_size].to(device)
                wb = W_va[start : start + args.batch_size].to(device)
                logits = model(xb, qat=qat)
                masked_logits = logits + slot_mask_tbl[cb]
                per_tok = F.cross_entropy(
                    masked_logits.reshape(-1, M_OUT),
                    yb.reshape(-1),
                    ignore_index=PAD_TGT,
                    reduction="none",
                ).reshape(xb.shape[0], T_max)
                va_loss_sum += float(((per_tok * wb).sum() / wb.sum().clamp(min=1.0)).item())
                va_n += 1

        tr_loss = tr_loss_sum / max(1, n_steps)
        va_loss = va_loss_sum / max(1, va_n)
        dt = time.time() - ep_t0
        phase = "QAT" if qat else "FP32"
        msg = f"Epoch {epoch:02d}/{args.epochs} [{phase}] tr={tr_loss:.4f} va={va_loss:.4f} ({dt:.1f}s)"

        if qat and (epoch in (args.warmup_epochs + 2, args.epochs) or epoch % 5 == 0):
            chip_cand = model.export_chip()
            ev = eval_integer_rollouts(chip_cand, vocab, n_seeds=32)
            # Combine integer musicality + negative val loss for balanced selection
            sel = ev["mean_hook_score"] + 0.15 * ev["max_hook_score"] - 0.05 * va_loss
            msg += (
                f" | INT8: hook={ev['mean_hook_score']:.3f}(max {ev['max_hook_score']:.3f})"
                f" r13={ev['mean_rhythm_id_13']:.2f} key={ev['mean_in_key_pct']:.3f}"
                f" ch={ev['mean_chord_lock']:.2f} bass={ev['mean_bass_bounce']:.2f}"
                f" dr={ev['mean_drum_drive']:.2f} tok={ev['mean_emitted']:.0f}"
            )
            if sel > best_score:
                best_score = sel
                best_chip = chip_cand
                best_ev = ev
                best_epoch = epoch
                msg += "  *BEST*"
        print(msg, flush=True)

    assert best_chip is not None and best_ev is not None
    weights_bytes = best_chip.pack()
    assert len(weights_bytes) == TOTAL_WEIGHT_BYTES
    reloaded = ChipModel.unpack(weights_bytes)
    assert reloaded.pack() == weights_bytes

    weights_path = args.out_dir / "chiptune_weights.bin"
    weights_path.write_bytes(weights_bytes)
    print(f"\nExported {weights_path} ({len(weights_bytes):,} B = 0x{len(weights_bytes):04X}, best_epoch={best_epoch})")

    metrics = {
        "format": "CHIP_v1",
        "best_epoch": best_epoch,
        "weights_bytes": len(weights_bytes),
        "vocab_bytes": len(vocab_path.read_bytes()),
        "macs_per_prefix": N_LAYERS * (D_MODEL * D_MODEL * 2 + D_FF * D_MODEL * 2),
        "macs_per_sample_avg": N_LAYERS * (D_MODEL * D_MODEL * 2 + D_FF * D_MODEL * 2) + 16 * D_MODEL,
        "est_frames_per_prefix_bsnes": round(24576 / 20014.0, 3),
        "est_frames_per_sample_bsnes": round(25600 / 20014.0, 3),
        "int8_eval_32seeds": best_ev,
    }
    (args.out_dir / "train_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
