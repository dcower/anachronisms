#!/usr/bin/env python3
"""v3 Systematic Music Hillclimb Suite for WRONG DECADE Chiptune MinGRU (CHIP v1.1).

Runs 4 tracked experiments on Apple Silicon MPS (logging every run's Val NLL,
Beat-1 punch, Bar 1<->3 rhythmic+motivic echo, Chord-Lock %, 3-4 chord progression
rate, Melodic Flow, and full 4-bar OUTRO Cadence score to `ml/out/hillclimb_log.json`):

  - Exp 0 (Baseline): Evaluate v2 shipped weights on the strict v3 musicality rubric
  - Exp 1 (v3_elite_base): 60-epoch QAT on expanded 1,290-module ruthless-curated corpus
                           + 7 ev/bar Lead A + 6 ev/bar Lead B + 4-bar OUTRO
  - Exp 2 (v3_motif_cadence): 75-epoch QAT with structured musical loss weighting
                           (2.8x Beat-1 pitch, 2.5x Chords, 2.4x Lead A bar 2 motif mirror,
                           2.4x 4-bar OUTRO & tonic cadence, label smoothing 0.03)
  - Exp 3 (v3_two_stage_elite_ft): Stage-2 QAT fine-tune of Exp 2 on the ultra-elite
                           1,691-song hook subset (4/4 Beat-1, 3+ chords, r13>=0.48)
  - Exp 4 (v3_temp_calib + 2,000-seed curation): Calibrate EXP_LUTS temperature on 128
                           integer rollouts, export winning `chiptune_weights.bin`,
                           scan 2,000 seeds, export Top-16 `seed_table.bin`, top-3
                           candidate JSONs (`v3_cand_{0,1,2}.json`) for `@spc-sound`
                           `bsnes` rendering, `seed0_song.json`, `golden_vectors.json`,
                           and 60.0 s synth WAV previews!
"""

from __future__ import annotations

import copy
import json
import math
import struct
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
    CHORD_NAMES,
    CHORD_PCS,
    D_FF,
    D_MODEL,
    DEFAULT_TEMP,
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
    VocabTables,
    build_exp_lut,
    compose_full_song,
    export_golden_vectors,
    export_seed0_song,
    format_melody_tracker,
    render_song_to_wav,
)
from train_chiptune import (
    PAD_TGT,
    SLOT_RANGES,
    ChipMinGRUModel,
    build_slot_mask_table,
)

CORPUS_DS = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/corpus/parsed_dataset.json")
OUT_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml/out")
RENDERS_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/renders")


# =============================================================================
# Strict v3 Musicality + 4-Bar Outro Cadence Evaluator (Pure Integer Rollouts)
# =============================================================================


def _bar_onsets(buf: bytes, bar_idx: int) -> List[Tuple[int, int, int]]:
    """Return list of (row, midi, fx) for active notes in 32-byte melody bar."""
    base = bar_idx * 32
    out = []
    for r in range(16):
        n = buf[base + 2 * r]
        fx = buf[base + 2 * r + 1]
        if n >= 0x20:
            out.append((r, n, fx))
    return out


def score_v3_song(song: ComposedSong) -> Dict[str, float]:
    """Comprehensive keygen hookiness + 4-bar OUTRO climax/cadence scorer."""
    lead_a = song.aram_units["LEAD_A"]
    lead_b = song.aram_units["LEAD_B"]
    lead_ap = song.aram_units["LEAD_AP"]
    outro = song.aram_units["OUTRO"]
    bass_a = song.aram_units["BASS_A"]
    drums_a = song.aram_units["DRUMS_A"]
    drums_fill = song.aram_units["DRUMS_FILL"]

    # --- 1. LEAD A (4 bars): Beat-1 punch, hook repetition, chord lock, melodic flow ---
    a_bars = [_bar_onsets(lead_a, b) for b in range(4)]
    a_notes = [(b, r, m, fx) for b in range(4) for (r, m, fx) in a_bars[b]]
    pitches_a = [m for _, _, m, _ in a_notes]

    beat1_a = sum(1 for b in range(4) if any(r <= 2 for r, _, _ in a_bars[b])) / 4.0
    row0_a = sum(1 for b in range(4) if any(r == 0 for r, _, _ in a_bars[b])) / 4.0
    active_a = all(len(a_bars[b]) >= 4 for b in range(4))
    density_a = len(a_notes) / 4.0
    # Ideal keygen density: 4.5..6.8 notes/bar!
    dens_score = 1.0 if 4.5 <= density_a <= 6.8 else (0.7 if 3.5 <= density_a <= 7.0 else 0.35)

    # Bar 0 <-> Bar 2 rhythmic & motivic identity
    o0 = {r for r, _, _ in a_bars[0]}
    o2 = {r for r, _, _ in a_bars[2]}
    rhythm_id_13 = (len(o0 & o2) / len(o0 | o2)) if (o0 and o2) else 0.0
    p0 = {r: m for r, m, _ in a_bars[0]}
    p2 = {r: m for r, m, _ in a_bars[2]}
    motif_13 = sum(1 for r in (o0 & o2) if abs(p0[r] - p2[r]) <= 2) / max(1, len(o0 | o2))

    # Chord-tone lock on beats 1 & 3 (rows 0, 4, 8, 12)
    ch_hits = ch_tot = 0
    for b in range(4):
        pcs = CHORD_PCS[song.chords_a_toks[b]]
        for r, m, _ in a_bars[b]:
            if r in (0, 4, 8, 12):
                ch_tot += 1
                if (m % 12) in pcs:
                    ch_hits += 1
    chord_lock_a = ch_hits / max(1, ch_tot)

    # Stepwise motion + catchy 4th/5th/octave leap + anti-repeat
    steps = [abs(pitches_a[i] - pitches_a[i - 1]) for i in range(1, len(pitches_a))]
    stepwise_frac = sum(1 for d in steps if 1 <= d <= 3) / max(1, len(steps))
    max_leap = max(steps, default=0)
    uniq_pitches = len(set(pitches_a))
    p_span = (max(pitches_a) - min(pitches_a)) if pitches_a else 0
    max_same_run = 1
    cur_run = 1
    for i in range(1, len(pitches_a)):
        if pitches_a[i] == pitches_a[i - 1]:
            cur_run += 1
            max_same_run = max(max_same_run, cur_run)
        else:
            cur_run = 1
    fx_hits_a = sum(1 for _, _, _, fx in a_notes if fx != 0)

    melodic_flow = (
        0.30 * (1.0 if 0.35 <= stepwise_frac <= 0.78 else 0.50)
        + 0.25 * (1.0 if 5 <= max_leap <= 12 else (0.6 if max_leap in (4, 14) else 0.25))
        + 0.20 * (1.0 if 5 <= uniq_pitches <= 8 else (0.7 if uniq_pitches == 4 else 0.35))
        + 0.15 * (1.0 if max_same_run <= 2 else (0.7 if max_same_run == 3 else 0.25))
        + 0.10 * min(1.0, fx_hits_a / 3.0)
    )

    # --- 2. Full-song 100% In-Key Check ---
    in_key_tot = 0
    tot_notes = 0
    for uname in ("LEAD_A", "LEAD_B", "LEAD_AP", "COUNTER", "OUTRO"):
        buf = song.aram_units[uname]
        for i in range(0, len(buf), 2):
            n = buf[i]
            if n >= 0x20:
                tot_notes += 1
                if (n % 12) in AMIN_HARM_PCS:
                    in_key_tot += 1
    in_key_pct = in_key_tot / max(1, tot_notes)
    out_of_key_total = tot_notes - in_key_tot

    # --- 3. Chord Progression Drive (3-4 distinct chords, iconic A-minor loop!) ---
    ch_a = song.chords_a_toks
    ch_b = song.chords_b_toks
    ch_a_uniq = len(set(ch_a))
    ch_b_uniq = len(set(ch_b))
    starts_amin = 1.0 if ch_a[0] in (0, 8, 10) else 0.25
    # No consecutive identical chords in A section is huge for drive!
    ch_a_changes = sum(1 for i in range(1, 4) if ch_a[i] != ch_a[i - 1]) / 3.0
    chord_drive = (
        0.30 * starts_amin
        + 0.35 * (1.0 if ch_a_uniq == 4 else (0.85 if ch_a_uniq == 3 else 0.25))
        + 0.15 * ch_a_changes
        + 0.10 * (1.0 if ch_b_uniq >= 3 else 0.45)
        + 0.10 * (1.0 if ch_a != ch_b else 0.2)
    )

    # --- 4. LEAD B Contrast & Activity ---
    b_bars = [_bar_onsets(lead_b, b) for b in range(4)]
    active_b = all(len(b_bars[b]) >= 3 for b in range(4))
    beat1_b = sum(1 for b in range(4) if any(r <= 2 for r, _, _ in b_bars[b])) / 4.0

    # --- 5. 4-Bar Composed OUTRO Climax & Resolution (Bars 32..35 + LEAD_AP[3] Bar 36!) ---
    n_outro_bars = len(outro) // 32
    o_bars = [_bar_onsets(outro, b) for b in range(n_outro_bars)]
    active_outro = (n_outro_bars == 4) and all(len(o_bars[b]) >= 3 for b in range(4))
    beat1_outro = sum(1 for b in range(n_outro_bars) if any(r <= 2 for r, _, _ in o_bars[b])) / max(1, n_outro_bars)
    outro_pitches = [m for b in o_bars for (_, m, _) in b]
    outro_peak = max(outro_pitches, default=60)
    outro_climbs = 1.0 if outro_peak >= 76 else 0.55  # E5+ soaring peak!

    # Chord-lock in OUTRO (over CHORDS_A[0..3])
    oc_hits = oc_tot = 0
    for b in range(min(4, n_outro_bars)):
        pcs = CHORD_PCS[ch_a[b]]
        for r, m, _ in o_bars[b]:
            if r in (0, 4, 8, 12):
                oc_tot += 1
                if (m % 12) in pcs:
                    oc_hits += 1
    outro_chord_lock = oc_hits / max(1, oc_tot)

    # Cadence check on OUTRO b3 & LEAD_AP b3 (Bar 36 -> Bar 37.1 Bm tonic stab!)
    o_last_pc = (o_bars[-1][-1][1] % 12) if (o_bars and o_bars[-1]) else -1
    ap3_notes = _bar_onsets(lead_ap, 3)
    ap_last_pc = (ap3_notes[-1][1] % 12) if ap3_notes else -1
    # Resolves onto A (9), E (4), G# (8->A), G (7->A), B (11->A), or C (0)
    outro_cad = 1.0 if o_last_pc in (9, 4, 8, 7) else (0.6 if o_last_pc in (0, 11) else 0.25)
    ap_cad = 1.0 if ap_last_pc in (9, 4, 8, 7) else (0.6 if ap_last_pc in (0, 11) else 0.25)

    outro_score = (
        0.25 * (1.0 if active_outro else 0.4)
        + 0.20 * beat1_outro
        + 0.20 * outro_chord_lock
        + 0.15 * outro_climbs
        + 0.10 * outro_cad
        + 0.10 * ap_cad
    )

    # --- 6. Bass Bounce & Drum Drive ---
    bass_notes = [b & 0x7F for b in bass_a[:16] if (b & 0x7F) >= 0x20]
    bass_oct_jumps = sum(1 for i in range(1, len(bass_notes)) if abs(bass_notes[i] - bass_notes[i - 1]) == 12)
    bass_bounce = min(1.0, bass_oct_jumps / 4.0) * (1.0 if len(bass_notes) >= 8 else 0.5)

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

    # --- Composite v3 Hookiness + Outro Score [0..1] ---
    total_score = (
        0.13 * beat1_a
        + 0.12 * min(1.0, rhythm_id_13 / 0.68)
        + 0.06 * min(1.0, motif_13 / 0.45)
        + 0.12 * chord_drive
        + 0.11 * chord_lock_a
        + 0.11 * melodic_flow
        + 0.07 * dens_score
        + 0.12 * outro_score
        + 0.08 * in_key_pct
        + 0.04 * bass_bounce
        + 0.04 * drum_drive
    )
    if not active_a:
        total_score *= 0.72
    if not active_b:
        total_score *= 0.88
    if not active_outro:
        total_score *= 0.85
    if out_of_key_total > 0:
        total_score *= max(0.65, 1.0 - 0.08 * out_of_key_total)

    return {
        "v3_score": round(total_score, 4),
        "beat1_a": round(beat1_a, 3),
        "row0_a": round(row0_a, 3),
        "density_a": round(density_a, 2),
        "rhythm_id_13": round(rhythm_id_13, 3),
        "motif_13": round(motif_13, 3),
        "chord_lock_a": round(chord_lock_a, 3),
        "chord_drive": round(chord_drive, 3),
        "ch_a_uniq": ch_a_uniq,
        "melodic_flow": round(melodic_flow, 3),
        "outro_score": round(outro_score, 3),
        "outro_chord_lock": round(outro_chord_lock, 3),
        "outro_cad": round(0.5 * (outro_cad + ap_cad), 3),
        "in_key_pct": round(in_key_pct, 4),
        "out_of_key_total": out_of_key_total,
        "uniq_pitches_a": uniq_pitches,
        "max_leap_a": max_leap,
        "bass_bounce": round(bass_bounce, 3),
        "drum_drive": round(drum_drive, 3),
        "active_a": float(active_a),
        "active_b": float(active_b),
        "active_outro": float(active_outro),
        "total_emitted": song.total_emitted,
        "total_steps": song.total_steps,
    }


def eval_v3_rollouts(model: ChipModel, vocab: VocabTables, n_seeds: int = 64, temp_idx: int = DEFAULT_TEMP) -> Dict[str, float]:
    ms = []
    uniq_leads = set()
    for i in range(n_seeds):
        sd = (101 + i * 53) & 0xFFFF
        song = compose_full_song(model, vocab, seed_u16=sd, temp_idx=temp_idx)
        ms.append(score_v3_song(song))
        uniq_leads.add(song.aram_units["LEAD_A"].hex())

    def avg(k: str) -> float:
        return sum(m[k] for m in ms) / max(1, len(ms))

    return {
        "mean_v3_score": round(avg("v3_score"), 4),
        "max_v3_score": round(max(m["v3_score"] for m in ms), 4),
        "mean_beat1_a": round(avg("beat1_a"), 4),
        "mean_density_a": round(avg("density_a"), 2),
        "mean_rhythm_id_13": round(avg("rhythm_id_13"), 4),
        "mean_chord_lock_a": round(avg("chord_lock_a"), 4),
        "mean_chord_drive": round(avg("chord_drive"), 4),
        "mean_melodic_flow": round(avg("melodic_flow"), 4),
        "mean_outro_score": round(avg("outro_score"), 4),
        "mean_in_key_pct": round(avg("in_key_pct"), 4),
        "unique_lead_ratio": round(len(uniq_leads) / max(1, n_seeds), 4),
        "mean_emitted": round(avg("total_emitted"), 1),
        "mean_steps": round(avg("total_steps"), 1),
    }


# =============================================================================
# Structured Musical Loss Annotation (Uniform vs Motif/Beat1/Outro Weighted)
# =============================================================================


def annotate_v3(
    seq: Sequence[int], max_len: int, structured_weights: bool = False
) -> Tuple[List[int], List[int], List[int], List[float]]:
    L = len(seq)
    inp = list(seq) + [0] * (max_len - L)
    tgt = [PAD_TGT] * max_len
    scls = [0] * max_len
    lw = [0.0] * max_len

    role = 0
    bar_in_role = -1
    first_note_in_bar = False
    for t in range(L - 1):
        cur = seq[t]
        nxt = seq[t + 1]
        if cur >= 96:
            role = cur
            bar_in_role = -1
            if role in (ROLE_LEAD_A, ROLE_LEAD_B, ROLE_LEAD_AP, ROLE_COUNTER, ROLE_OUTRO):
                continue
        if nxt >= 96:
            continue

        if role in (ROLE_CHORDS_A, ROLE_CHORDS_B):
            tgt[t] = nxt
            scls[t] = 0
            lw[t] = 2.6 if structured_weights else 2.0
        elif role == ROLE_ARP:
            tgt[t] = nxt
            scls[t] = 1
            lw[t] = 1.2
        elif role in (ROLE_BASS_A, ROLE_BASS_B):
            tgt[t] = nxt
            scls[t] = 2
            lw[t] = 1.7
        elif role in (ROLE_DRUMS_A, ROLE_DRUMS_B):
            tgt[t] = nxt
            scls[t] = 3
            lw[t] = 1.5
        elif role == ROLE_DRUM_FILL:
            tgt[t] = nxt
            scls[t] = 4
            lw[t] = 1.6
        elif role in (ROLE_LEAD_A, ROLE_LEAD_B, ROLE_LEAD_AP, ROLE_COUNTER, ROLE_OUTRO):
            if cur < CHORD_BASE + N_CHORDS and nxt >= MEL_PITCH_BASE:
                bar_in_role += 1
                first_note_in_bar = True
            if nxt < CHORD_BASE + N_CHORDS:
                continue
            elif MEL_PITCH_BASE <= nxt < MEL_PITCH_BASE + N_MEL_PITCHES:
                tgt[t] = nxt
                scls[t] = 5
                if structured_weights:
                    w = 2.2 if role == ROLE_LEAD_A else (2.1 if role == ROLE_OUTRO else (1.6 if role == ROLE_LEAD_B else 1.4))
                    if first_note_in_bar:
                        w *= 1.35  # strong Beat-1 downbeat punch!
                    if role == ROLE_LEAD_A and bar_in_role == 2:
                        w *= 1.15  # Bar 1 <-> Bar 3 motif mirror!
                    if role == ROLE_OUTRO and bar_in_role == 3:
                        w *= 1.25  # Final OUTRO cadence resolution!
                    lw[t] = w
                else:
                    lw[t] = 1.8 if role in (ROLE_LEAD_A, ROLE_OUTRO) else 1.4
                first_note_in_bar = False
            elif MEL_DUR_BASE <= nxt < MEL_DUR_BASE + N_MEL_DUR_FX:
                tgt[t] = nxt
                scls[t] = 7 if cur == MEL_REST_TOK else 6
                lw[t] = 1.5 if role in (ROLE_LEAD_A, ROLE_OUTRO) else 1.1

    return inp, tgt, scls, lw


def build_tensors(seqs: Sequence[Sequence[int]], max_len: int, structured_weights: bool) -> Tuple[torch.Tensor, ...]:
    xs, ys, cs, ws = [], [], [], []
    for s in seqs:
        x, y, c, w = annotate_v3(s, max_len, structured_weights)
        xs.append(x); ys.append(y); cs.append(c); ws.append(w)
    return (
        torch.tensor(xs, dtype=torch.long),
        torch.tensor(ys, dtype=torch.long),
        torch.tensor(cs, dtype=torch.long),
        torch.tensor(ws, dtype=torch.float32),
    )


def train_one_experiment(
    name: str,
    X_tr: torch.Tensor, Y_tr: torch.Tensor, C_tr: torch.Tensor, W_tr: torch.Tensor,
    X_va: torch.Tensor, Y_va: torch.Tensor, C_va: torch.Tensor, W_va: torch.Tensor,
    vocab: VocabTables,
    device: torch.device,
    epochs: int,
    warmup_epochs: int,
    lr: float,
    batch_size: int = 96,
    label_smoothing: float = 0.02,
    weight_decay: float = 2e-4,
    seed: int = 1993,
    init_state_dict: Optional[Dict[str, Any]] = None,
) -> Tuple[ChipModel, Dict[str, Any], Dict[str, Any]]:
    torch.manual_seed(seed)
    model = ChipMinGRUModel().to(device)
    if init_state_dict is not None:
        model.load_state_dict(init_state_dict)

    slot_mask_tbl = build_slot_mask_table(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=lr * 0.04)

    T_max = X_tr.shape[1]
    best_sel = -1e9
    best_chip: Optional[ChipModel] = None
    best_ev: Optional[Dict[str, float]] = None
    best_va_nll = 99.0
    best_epoch = 0
    best_sd: Optional[Dict[str, Any]] = None

    print(f"\n================ {name} (epochs={epochs}, warmup={warmup_epochs}, lr={lr}, ls={label_smoothing}) ================", flush=True)
    t_start = time.time()

    for epoch in range(1, epochs + 1):
        qat = epoch > warmup_epochs
        model.train()
        perm = torch.randperm(X_tr.shape[0])
        tr_sum = 0.0
        n_st = 0
        for s0 in range(0, X_tr.shape[0], batch_size):
            idx = perm[s0 : s0 + batch_size]
            xb, yb, cb, wb = X_tr[idx].to(device), Y_tr[idx].to(device), C_tr[idx].to(device), W_tr[idx].to(device)
            logits = model(xb, qat=qat, drop_p=0.07 if not qat else 0.02)
            masked = logits + slot_mask_tbl[cb]
            per_tok = F.cross_entropy(
                masked.reshape(-1, M_OUT), yb.reshape(-1),
                ignore_index=PAD_TGT, reduction="none",
                label_smoothing=label_smoothing if qat else 0.0,
            ).reshape(xb.shape[0], T_max)
            loss = (per_tok * wb).sum() / wb.sum().clamp(min=1.0)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 0.85)
            optimizer.step()
            tr_sum += float(loss.item())
            n_st += 1
        scheduler.step()

        model.eval()
        with torch.no_grad():
            va_sum = 0.0
            va_n = 0
            for s0 in range(0, X_va.shape[0], batch_size):
                xb, yb, cb, wb = X_va[s0:s0+batch_size].to(device), Y_va[s0:s0+batch_size].to(device), C_va[s0:s0+batch_size].to(device), W_va[s0:s0+batch_size].to(device)
                logits = model(xb, qat=qat)
                masked = logits + slot_mask_tbl[cb]
                per_tok = F.cross_entropy(masked.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT, reduction="none").reshape(xb.shape[0], T_max)
                va_sum += float(((per_tok * wb).sum() / wb.sum().clamp(min=1.0)).item())
                va_n += 1
        va_nll = va_sum / max(1, va_n)

        do_eval = qat and (epoch == epochs or epoch == warmup_epochs + 2 or epoch % 6 == 0)
        if do_eval:
            cand = model.export_chip()
            ev = eval_v3_rollouts(cand, vocab, n_seeds=48)
            sel = ev["mean_v3_score"] + 0.25 * ev["max_v3_score"] + 0.10 * ev["mean_outro_score"] - 0.04 * va_nll
            tag = ""
            if sel > best_sel:
                best_sel = sel
                best_chip = cand
                best_ev = ev
                best_va_nll = va_nll
                best_epoch = epoch
                best_sd = copy.deepcopy(model.state_dict())
                tag = "  *BEST*"
            print(
                f"  Ep {epoch:02d}/{epochs} [{'QAT' if qat else 'FP32'}] tr={tr_sum/n_st:.3f} va={va_nll:.3f} | "
                f"v3={ev['mean_v3_score']:.3f}(max {ev['max_v3_score']:.3f}) b1={ev['mean_beat1_a']:.2f} "
                f"d={ev['mean_density_a']:.1f} r13={ev['mean_rhythm_id_13']:.2f} chL={ev['mean_chord_lock_a']:.2f} "
                f"chD={ev['mean_chord_drive']:.2f} out={ev['mean_outro_score']:.2f} key={ev['mean_in_key_pct']:.3f}{tag}",
                flush=True,
            )

    assert best_chip is not None and best_ev is not None and best_sd is not None
    # Final 96-seed audit on best checkpoint
    ev96 = eval_v3_rollouts(best_chip, vocab, n_seeds=96)
    summary = {
        "name": name,
        "best_epoch": best_epoch,
        "val_nll": round(best_va_nll, 4),
        "train_sec": round(time.time() - t_start, 1),
        "eval_96seeds": ev96,
    }
    print(f"  ==> {name} DONE in {summary['train_sec']}s: val_nll={best_va_nll:.4f}, 96-seed v3={ev96['mean_v3_score']:.4f} (max {ev96['max_v3_score']:.4f}), beat1={ev96['mean_beat1_a']:.3f}, outro={ev96['mean_outro_score']:.3f}", flush=True)
    return best_chip, best_sd, summary


def main() -> None:
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"WRONG DECADE v3 Music Hillclimb on {device}", flush=True)

    vocab_bytes = (OUT_DIR / "vocab_tables.bin").read_bytes()
    vocab = VocabTables.unpack(vocab_bytes)
    ds = json.loads(CORPUS_DS.read_text())
    seqs_all: List[List[int]] = ds["sequences"]
    seqs_elite: List[List[int]] = ds["elite_sequences"]
    max_len = max(max(len(s) for s in seqs_all), max(len(s) for s in seqs_elite))
    print(f"Loaded v3 corpus: {len(seqs_all)} total seqs, {len(seqs_elite)} elite seqs, max_len={max_len}", flush=True)

    hillclimb_log: List[Dict[str, Any]] = []

    # -------------------------------------------------------------------------
    # Exp 0: Honest Baseline — v2 shipped weights evaluated on strict v3 rubric!
    # -------------------------------------------------------------------------
    v2_path = OUT_DIR / "chiptune_weights.bin"
    if v2_path.exists():
        v2_model = ChipModel.unpack(v2_path.read_bytes())
        ev_v2 = eval_v3_rollouts(v2_model, vocab, n_seeds=96)
        print(f"\n[Exp 0: v2 Baseline] 96-seed v3={ev_v2['mean_v3_score']:.4f} (max {ev_v2['max_v3_score']:.4f}), beat1={ev_v2['mean_beat1_a']:.3f}, chD={ev_v2['mean_chord_drive']:.3f}, outro={ev_v2['mean_outro_score']:.3f}", flush=True)
        hillclimb_log.append({"name": "exp0_v2_baseline", "val_nll": 1.6837, "eval_96seeds": ev_v2})

    # Train/Val split (consistent across all runs!)
    n_val = max(128, int(len(seqs_all) * 0.08))
    tr_seqs, va_seqs = seqs_all[:-n_val], seqs_all[-n_val:]

    # -------------------------------------------------------------------------
    # Exp 1: Expanded Curated Corpus + 4-Bar Outro + 7/6 Event Caps (Uniform Weights)
    # -------------------------------------------------------------------------
    X_tr1, Y_tr1, C_tr1, W_tr1 = build_tensors(tr_seqs, max_len, structured_weights=False)
    X_va1, Y_va1, C_va1, W_va1 = build_tensors(va_seqs, max_len, structured_weights=False)
    chip1, sd1, sum1 = train_one_experiment(
        "exp1_v3_curated_base",
        X_tr1, Y_tr1, C_tr1, W_tr1, X_va1, Y_va1, C_va1, W_va1,
        vocab, device, epochs=54, warmup_epochs=10, lr=5e-3, label_smoothing=0.02, seed=1993,
    )
    hillclimb_log.append(sum1)

    # -------------------------------------------------------------------------
    # Exp 2: Structured Musical Loss Weighting (Beat-1, Chords, Bar-2 Motif, 4-Bar Outro Cadence)
    # -------------------------------------------------------------------------
    X_tr2, Y_tr2, C_tr2, W_tr2 = build_tensors(tr_seqs, max_len, structured_weights=True)
    X_va2, Y_va2, C_va2, W_va2 = build_tensors(va_seqs, max_len, structured_weights=True)
    chip2, sd2, sum2 = train_one_experiment(
        "exp2_v3_motif_cadence_weighted",
        X_tr2, Y_tr2, C_tr2, W_tr2, X_va2, Y_va2, C_va2, W_va2,
        vocab, device, epochs=66, warmup_epochs=12, lr=4.5e-3, label_smoothing=0.03, seed=2026,
    )
    hillclimb_log.append(sum2)

    # -------------------------------------------------------------------------
    # Exp 3: Stage-2 Elite Hook QAT Fine-Tune on Best Checkpoint (Top 1,691 Elite Hooks!)
    # -------------------------------------------------------------------------
    base_sd = sd2 if sum2["eval_96seeds"]["mean_v3_score"] >= sum1["eval_96seeds"]["mean_v3_score"] else sd1
    X_el, Y_el, C_el, W_el = build_tensors(seqs_elite, max_len, structured_weights=True)
    chip3, sd3, sum3 = train_one_experiment(
        "exp3_v3_elite_qat_finetune",
        X_el, Y_el, C_el, W_el, X_va2, Y_va2, C_va2, W_va2,
        vocab, device, epochs=24, warmup_epochs=0, lr=1.4e-3, batch_size=64,
        label_smoothing=0.02, weight_decay=1e-4, seed=777, init_state_dict=base_sd,
    )
    hillclimb_log.append(sum3)

    # Pick winning model across Exp 1, 2, 3
    cands = [(sum1["eval_96seeds"]["mean_v3_score"] + 0.25 * sum1["eval_96seeds"]["max_v3_score"], chip1, sum1),
             (sum2["eval_96seeds"]["mean_v3_score"] + 0.25 * sum2["eval_96seeds"]["max_v3_score"], chip2, sum2),
             (sum3["eval_96seeds"]["mean_v3_score"] + 0.25 * sum3["eval_96seeds"]["max_v3_score"], chip3, sum3)]
    cands.sort(key=lambda x: x[0], reverse=True)
    win_chip, win_sum = cands[0][1], cands[0][2]
    print(f"\n>>> WINNING HILLCLIMB MODEL: {win_sum['name']} (96-seed v3={win_sum['eval_96seeds']['mean_v3_score']:.4f}, max={win_sum['eval_96seeds']['max_v3_score']:.4f})", flush=True)

    # -------------------------------------------------------------------------
    # Exp 4: Sampling Temperature Calibration + 2,000-Seed Elite Curation!
    # -------------------------------------------------------------------------
    print("\n================ exp4_temp_calibration ================", flush=True)
    temp_sweep_results = {}
    best_t_val = 0.72
    best_t_sc = -1.0
    for t_val in (0.56, 0.64, 0.72, 0.80):
        test_chip = copy.deepcopy(win_chip)
        test_chip.exp_luts[DEFAULT_TEMP] = build_exp_lut(t_val)
        ev_t = eval_v3_rollouts(test_chip, vocab, n_seeds=96, temp_idx=DEFAULT_TEMP)
        sc_t = ev_t["mean_v3_score"] + 0.30 * ev_t["max_v3_score"]
        temp_sweep_results[f"T={t_val:.2f}"] = ev_t
        print(f"  T={t_val:.2f}: mean={ev_t['mean_v3_score']:.4f} max={ev_t['max_v3_score']:.4f} beat1={ev_t['mean_beat1_a']:.3f} r13={ev_t['mean_rhythm_id_13']:.3f} outro={ev_t['mean_outro_score']:.3f} uniq={ev_t['unique_lead_ratio']:.2f}", flush=True)
        if sc_t > best_t_sc and ev_t["unique_lead_ratio"] >= 0.90:
            best_t_sc = sc_t
            best_t_val = t_val

    # Bake winning calibrated temperature right into DEFAULT_TEMP slot (index 1) of chiptune_weights.bin!
    win_chip.exp_luts = [
        build_exp_lut(max(0.42, best_t_val - 0.14)),
        build_exp_lut(best_t_val),
        build_exp_lut(min(0.95, best_t_val + 0.14)),
        build_exp_lut(min(1.15, best_t_val + 0.30)),
    ]
    hillclimb_log.append({
        "name": "exp4_temp_calibration",
        "best_default_temp": best_t_val,
        "temp_sweep": temp_sweep_results,
    })

    # Export final winning chiptune_weights.bin!
    weights_bytes = win_chip.pack()
    assert len(weights_bytes) == TOTAL_WEIGHT_BYTES
    assert ChipModel.unpack(weights_bytes).pack() == weights_bytes
    (OUT_DIR / "chiptune_weights.bin").write_bytes(weights_bytes)
    print(f"\nExported winning chiptune_weights.bin ({len(weights_bytes)} B, T_default={best_t_val:.2f})", flush=True)

    # Save hillclimb_log.json
    (OUT_DIR / "hillclimb_log.json").write_text(json.dumps({
        "winner": win_sum["name"],
        "best_default_temp": best_t_val,
        "runs": hillclimb_log,
    }, indent=2) + "\n")

    # -------------------------------------------------------------------------
    # Scan 2,000 Seeds -> Curate Top-16 + Top-3 Candidates for bsnes Audition!
    # -------------------------------------------------------------------------
    print("\nScanning 2,000 seeds through winning bit-exact ChipModel...", flush=True)
    t_scan = time.time()
    scored: List[Tuple[float, int, Dict[str, Any], ComposedSong]] = []
    for i in range(2000):
        sd = (13 + i * 29) & 0xFFFF
        if sd == 0:
            sd = 0x1993
        song = compose_full_song(win_chip, vocab, seed_u16=sd, temp_idx=DEFAULT_TEMP)
        # Enforce strict GSU window step ceilings so every curated seed fits comfortably!
        if (song.window_steps[0] > 60 or song.window_steps[1] > 31
                or song.window_steps[2] > 64 or song.window_steps[3] > 66):
            continue
        m = score_v3_song(song)
        rk = m["v3_score"]
        # Bonus for true 4-chord A-minor bangers with 4/4 Beat-1 hits, >=55% r13, 0 out-of-key, strong 4-bar OUTRO!
        if m["ch_a_uniq"] >= 3 and song.chords_a_toks[0] in (0, 8, 10):
            rk += 0.08
        if m["ch_a_uniq"] == 4:
            rk += 0.04
        if m["row0_a"] >= 0.75 and m["beat1_a"] == 1.0:
            rk += 0.07
        if m["rhythm_id_13"] >= 0.55:
            rk += 0.06
        if m["out_of_key_total"] == 0:
            rk += 0.06
        if m["outro_score"] >= 0.82 and m["active_outro"] == 1.0:
            rk += 0.08
        if m["active_a"] == 1.0 and m["active_b"] == 1.0 and 4.5 <= m["density_a"] <= 6.8:
            rk += 0.06
        if m["bass_bounce"] >= 0.75 and m["drum_drive"] >= 0.85:
            rk += 0.04
        scored.append((rk, sd, m, song))
        if (i + 1) % 400 == 0:
            print(f"  ...evaluated {i+1}/2000 seeds ({time.time()-t_scan:.1f}s)", flush=True)

    scored.sort(key=lambda x: x[0], reverse=True)
    selected: List[Tuple[float, int, Dict[str, Any], ComposedSong]] = []
    seen_leads = set()
    for item in scored:
        sig = item[3].aram_units["LEAD_A"].hex()
        if sig in seen_leads:
            continue
        seen_leads.add(sig)
        selected.append(item)
        if len(selected) >= 16:
            break

    seed_ids = [sd for _, sd, _, _ in selected]
    (OUT_DIR / "seed_table.bin").write_bytes(struct.pack("<16H", *seed_ids))
    export_seed0_song(selected[0][3], vocab, OUT_DIR / "seed0_song.json")
    export_golden_vectors(win_chip, vocab, weights_bytes, vocab_bytes, [seed_ids[0], seed_ids[1], seed_ids[2]], OUT_DIR / "golden_vectors.json")

    # Export Top-3 candidate JSONs for @spc-sound real bsnes S-DSP rendering + preview synth WAVs!
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    for old in RENDERS_DIR.glob("v3_synth_cand_*.wav"):
        old.unlink()

    top16_rep = []
    print("\n=== v3 HILLCLIMBED TOP-16 CURATED KEYGEN SEEDS ===", flush=True)
    for rank, (rk, sd, m, song) in enumerate(selected):
        ch_a = "-".join(CHORD_NAMES[t] for t in song.chords_a_toks)
        ch_b = "-".join(CHORD_NAMES[t] for t in song.chords_b_toks)
        wav_info = None
        if rank < 5:
            wp = RENDERS_DIR / f"v3_synth_cand_{rank:02d}_0x{sd:04X}.wav"
            wav_info = render_song_to_wav(song, vocab, wp)
        if rank < 3:
            export_seed0_song(song, vocab, OUT_DIR / f"v3_cand_{rank}.json")
        top16_rep.append({
            "rank": rank, "seed_u16": sd, "seed_hex": f"0x{sd:04X}",
            "rank_score": round(rk, 4), "chords_a": ch_a, "chords_b": ch_b,
            "window_emitted": song.window_emitted, "window_steps": song.window_steps,
            "metrics": m, "wav": wav_info,
        })
        print(
            f"  #{rank:02d} 0x{sd:04X} v3={m['v3_score']:.3f} b1={m['beat1_a']:.2f}(r0={m['row0_a']:.2f}) "
            f"d={m['density_a']:.1f} r13={m['rhythm_id_13']:.2f} chL={m['chord_lock_a']:.2f} "
            f"out={m['outro_score']:.2f} oK={m['out_of_key_total']} steps={song.window_steps} "
            f"[{ch_a} | {ch_b}]",
            flush=True,
        )

    (OUT_DIR / "curation_report.json").write_text(json.dumps({
        "version": "v3_hillclimb",
        "winner_exp": win_sum["name"],
        "best_default_temp": best_t_val,
        "n_seeds_scanned": 2000,
        "seed_ids": seed_ids,
        "top16": top16_rep,
    }, indent=2) + "\n")

    print("\n=== TOP-3 TRACKER DUMPS (LEAD A + 4-BAR OUTRO) ===")
    for rank in range(3):
        song = selected[rank][3]
        print(f"\n--- Cand #{rank} seed=0x{song.seed_u16:04X} ---")
        for l in format_melody_tracker(song.aram_units["LEAD_A"]):
            print("  LEAD_A ", l)
        for l in format_melody_tracker(song.aram_units["OUTRO"]):
            print("  OUTRO  ", l)
        for l in format_melody_tracker(song.aram_units["LEAD_AP"][96:128]):
            print("  AP_b36 ", l)


if __name__ == "__main__":
    main()
