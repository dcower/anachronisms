#!/usr/bin/env python3
"""Build unified CHQ2 polyphonic chiptune dataset from local .xm/.mod + NES-MDB MIDI.

Outputs (gitignored under _local/wrong-decade/hq_train/):
  - chq2_dataset.npz          (uint8 flat arrays + int32 offsets: pretrain_train/val, sft_train/val)
  - chq2_dataset_stats.json   (full corpus breakdown, chord/voice coverage, grammar checks)
  - chq2_vocab.json           (canonical JSON vocabulary table for JS inference parity)
"""

from __future__ import annotations

import collections
import hashlib
import json
import math
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import mido
import numpy as np

THIS_DIR = Path(__file__).resolve().parent
SNES_ML_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml")
sys.path.insert(0, str(THIS_DIR))
sys.path.insert(0, str(SNES_ML_DIR))

from chq2_vocab import (  # noqa: E402
    ALL_DUR_MAX,
    ALL_DUR_MIN,
    ARP_BASE,
    BAR,
    BOS,
    CHORD_BASE,
    CHORD_NAMES,
    DRUM_BASE,
    DRUM_CH,
    DRUM_CR,
    DRUM_K,
    DRUM_OH,
    DRUM_S,
    DRUM_TH,
    DRUM_TL,
    DRUM_TM,
    ENERGY_BASE,
    EOS,
    MODE_MAJOR,
    MODE_MINOR,
    N_ARP,
    N_CHORDS,
    N_DRUM,
    N_ENERGY,
    PITCH_BASE,
    REST,
    SEC_A,
    SEC_AP,
    SEC_B,
    SEC_BREAK,
    SEC_CLIMAX,
    SEC_INTRO,
    STYLE_DEMO,
    STYLE_KEYGEN,
    STYLE_NAMES,
    STYLE_NES,
    TRACK_TOK_RANGE,
    TRK_BASS,
    TRK_DRUM,
    TRK_HARM,
    TRK_LEAD,
    VOCAB_SIZE,
    decode_dur_tok,
    detect_key_and_mode,
    encode_track_events,
    export_vocab_json,
    infer_chord_36,
)
from parse_modules import ParsedModule, parse_mod, parse_xm  # noqa: E402

CORPUS_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/corpus")
NESMDB_DIR = CORPUS_DIR / "nesmdb" / "nesmdb_midi"
OUT_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train")

MAX_SEQ_LEN = 960


# =============================================================================
# Bar & Window Representation
# =============================================================================

def _bar_onset_set(rows_16: Sequence[Tuple[int, str]]) -> set[int]:
    return {r for r, (v, _) in enumerate(rows_16) if v > 0}


def _jaccard(a: set[int], b: set[int]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _fx_from_tracker(fxt: int, fxp: int) -> str:
    if fxt == 0x04 and fxp > 0:
        return "vib"
    if fxt == 0x03 and fxp > 0:
        return "slide"
    if fxt == 0x0E and (fxp & 0xF0) == 0xC0:
        return "cut"
    if fxt == 0x0E and (fxp & 0xF0) == 0x90:
        return "acc"
    if fxt == 0x0C and fxp >= 0x38:
        return "acc"
    return "legato"


def _energy_for_bar(lead: Sequence[Tuple[int, str]], harm: Sequence[Tuple[int, str]],
                    bass: Sequence[Tuple[int, str]], drum: Sequence[Tuple[int, str]]) -> int:
    hits = (
        sum(1 for v, _ in lead if v > 0) * 1.2
        + sum(1 for v, _ in harm if v > 0) * 0.8
        + sum(1 for v, _ in bass if v > 0) * 0.9
        + sum(1 for v, _ in drum if v > 0) * 0.7
    )
    if hits < 8:
        return 0
    if hits < 18:
        return 1
    if hits < 28:
        return 2
    return 3


def _label_sections_for_window(bars: Sequence[Dict[str, Any]]) -> List[int]:
    """Assign semantic section tags across an 8/12/16-bar window from structure."""
    n = len(bars)
    out: List[int] = []
    if n < 4:
        return [SEC_A] * n

    base_onsets = _bar_onset_set(bars[0]["lead"])
    base_chord = bars[0]["chord"]
    avg_energy = sum(b["energy"] for b in bars) / max(1, n)

    for i, b in enumerate(bars):
        e = b["energy"]
        has_drum = any(v > 0 for v, _ in b["drum"])
        has_bass = any(v > 0 for v, _ in b["bass"])
        if i < 2 and (not has_drum and not has_bass):
            out.append(SEC_INTRO)
        elif e == 0 and avg_energy >= 1.2 and 0 < i < n - 1:
            out.append(SEC_BREAK)
        elif i >= 4 and (i < 8):
            sim0 = _jaccard(_bar_onset_set(b["lead"]), _bar_onset_set(bars[i % 4]["lead"]))
            ch_same = (b["chord"] == bars[i % 4]["chord"])
            if sim0 >= 0.55 and ch_same:
                out.append(SEC_AP)
            else:
                out.append(SEC_B)
        elif i >= 8:
            if e >= 2 and (e >= avg_energy + 0.35 or i >= n - 4):
                out.append(SEC_CLIMAX)
            else:
                sim0 = _jaccard(_bar_onset_set(b["lead"]), base_onsets)
                out.append(SEC_AP if (sim0 >= 0.5 or b["chord"] == base_chord) else SEC_B)
        else:
            out.append(SEC_A)
    return out


def encode_window(
    style_tok: int,
    mode_tok: int,
    bars: Sequence[Dict[str, Any]],
) -> Optional[List[int]]:
    secs = _label_sections_for_window(bars)
    energy_tok = ENERGY_BASE + min(3, max(0, int(round(sum(b["energy"] for b in bars) / max(1, len(bars))))))
    seq: List[int] = [BOS, style_tok, mode_tok, energy_tok]

    for b, sec_tok in zip(bars, secs):
        lead_t = encode_track_events(b["lead"], "lead")
        harm_t = encode_track_events(b["harm"], "harm")
        bass_t = encode_track_events(b["bass"], "bass")
        drum_t = encode_track_events(b["drum"], "drum")
        seq.extend([BAR, sec_tok, CHORD_BASE + b["chord"], ARP_BASE + b["arp"]])
        seq.append(TRK_LEAD)
        seq.extend(lead_t)
        seq.append(TRK_HARM)
        seq.extend(harm_t)
        seq.append(TRK_BASS)
        seq.extend(bass_t)
        seq.append(TRK_DRUM)
        seq.extend(drum_t)
        if len(seq) >= MAX_SEQ_LEN - 1:
            return None

    seq.append(EOS)
    return seq if len(seq) <= MAX_SEQ_LEN else None


def analyze_lead_melody(bars: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    """Compute anti-monotony and anti-blip/pause stats on Lead across the window."""
    notes: List[int] = []
    cur_rest = 0
    max_rest = 0
    cur_gap = 0
    max_gap = 0
    cur_same = 0
    max_same = 0
    prev_p = -1
    min_bar_notes = 999

    for b in bars:
        bn = 0
        for v, _ in b["lead"]:
            if v > 0:
                bn += 1
                notes.append(v)
                if cur_gap > max_gap:
                    max_gap = cur_gap
                cur_gap = 0
                cur_rest = 0
                if v == prev_p:
                    cur_same += 1
                    if cur_same > max_same:
                        max_same = cur_same
                else:
                    cur_same = 1
                    prev_p = v
            elif v == -1:
                cur_rest += 1
                if cur_rest > max_rest:
                    max_rest = cur_rest
                cur_gap += 1
            else:
                cur_gap += 1
        if bn < min_bar_notes:
            min_bar_notes = bn
    if cur_gap > max_gap:
        max_gap = cur_gap

    n_notes = len(notes)
    if n_notes == 0:
        return {
            "min_notes_bar": 0.0, "max_rest_run": float(max_rest),
            "max_onset_gap": float(max_gap), "max_same_run": 0.0,
            "dom_pitch_ratio": 1.0, "motion_rate": 0.0, "uniq_lead": 0.0,
        }
    counts = collections.Counter(notes)
    dom_ratio = counts.most_common(1)[0][1] / n_notes
    if n_notes >= 2:
        motion = sum(1 for i in range(n_notes - 1) if notes[i + 1] != notes[i]) / (n_notes - 1)
    else:
        motion = 0.0
    return {
        "min_notes_bar": float(min_bar_notes),
        "max_rest_run": float(max_rest),
        "max_onset_gap": float(max_gap),
        "max_same_run": float(max_same),
        "dom_pitch_ratio": float(dom_ratio),
        "motion_rate": float(motion),
        "uniq_lead": float(len(counts)),
    }


def _lead_dur_entropy(bars: Sequence[Dict[str, Any]]) -> float:
    durs: List[int] = []
    for b in bars:
        lrows = b["lead"]
        for r in range(16):
            if lrows[r][0] > 0:
                d = 1
                while r + d < 16 and lrows[r + d][0] == 0:
                    d += 1
                durs.append(d)
    if not durs:
        return 0.0
    cnt = collections.Counter(durs)
    n = len(durs)
    return -sum((c / n) * math.log2(c / n) for c in cnt.values())


def _decorate_expressive_fx(
    rows: List[Tuple[int, str]],
    bar_idx: int,
    is_lead: bool,
) -> List[Tuple[int, str]]:
    """Deterministically add tasteful vibrato on sustained notes and beat-1 peak accents."""
    pitches = [v for v, _ in rows if v > 0]
    bar_max = max(pitches) if pitches else 0
    out = list(rows)
    for r in range(16):
        v, fx = out[r]
        if v <= 0 or fx != "legato":
            continue
        d = 1
        while r + d < 16 and out[r + d][0] == 0:
            d += 1
        h = (bar_idx * 31 + r * 17 + v * 7) & 0xFF
        if d >= 6 and (h & 1) == 0:
            out[r] = (v, "vib")
        elif is_lead and r == 0 and v >= bar_max and d >= 2 and (h % 4) == 0:
            out[r] = (v, "acc")
    return out


def score_window_quality(bars: Sequence[Dict[str, Any]], is_nes: bool = False) -> Tuple[float, bool, bool]:
    """Return (quality_score, is_elite_sft, keep_pretrain) for a multi-bar window."""
    n = len(bars)
    if n < 8:
        return (0.0, False, False)
    lead_bars = sum(1 for b in bars if any(v > 0 for v, _ in b["lead"]))
    harm_bars = sum(1 for b in bars if any(v > 0 for v, _ in b["harm"]))
    bass_bars = sum(1 for b in bars if any(v > 0 for v, _ in b["bass"]))
    drum_bars = sum(1 for b in bars if any(v > 0 for v, _ in b["drum"]))
    arp_bars = sum(1 for b in bars if b["arp"] > 0)

    lead_cov = lead_bars / n
    harm_cov = harm_bars / n
    bass_cov = bass_bars / n
    drum_cov = drum_bars / n
    lm = analyze_lead_melody(bars)
    lead_dur_ent = _lead_dur_entropy(bars)
    bass_uniq = len({v for b in bars for v, _ in b["bass"] if v > 0})
    bb_bars = 0
    for b in bars:
        dr = [v for v, _ in b["drum"]]
        std_bb = ((dr[0] & DRUM_K) or (dr[8] & DRUM_K)) and ((dr[4] & DRUM_S) or (dr[12] & DRUM_S))
        half_bb = bool((dr[0] & DRUM_K) and (dr[8] & DRUM_S))
        if std_bb or half_bb:
            bb_bars += 1
    backbeat_cov = bb_bars / n

    chords = [b["chord"] for b in bars]
    uniq_ch = len(set(chords))
    # Hook affinity: bar 0 <-> bar 2 or bar 0 <-> bar 4
    o0 = _bar_onset_set(bars[0]["lead"])
    o2 = _bar_onset_set(bars[2]["lead"])
    o4 = _bar_onset_set(bars[4]["lead"])
    hook = max(_jaccard(o0, o2), _jaccard(o0, o4))

    # Lead note diversity
    lead_notes = [v for b in bars for v, _ in b["lead"] if v > 0]
    uniq_lead = lm["uniq_lead"]
    density = len(lead_notes) / n

    sc = (
        lead_cov * 2.0
        + bass_cov * 1.5
        + drum_cov * 1.5
        + max(harm_cov, arp_bars / n) * 1.2
        + min(uniq_ch, 5) * 0.45
        + hook * 1.8
        + min(uniq_lead, 10) * 0.15
    )
    if density < 2.0 or density > 12.5:
        sc -= 1.2
    if lm["max_rest_run"] > 12:
        sc -= 0.8

    keep_pretrain = (
        lead_cov >= 0.80
        and lm["max_rest_run"] <= 16
        and lm["max_onset_gap"] <= 20
        and lm["max_same_run"] <= 8
        and lm["dom_pitch_ratio"] <= 0.60
        and lm["motion_rate"] >= 0.45
        and uniq_lead >= 4
        and 2.0 <= density <= 12.5
        and sc >= 3.8
    )

    is_elite = (
        lead_cov == 1.0
        and lm["min_notes_bar"] >= 2
        and lm["max_rest_run"] <= 6
        and lm["max_onset_gap"] <= 10
        and lm["max_same_run"] <= 4
        and lm["dom_pitch_ratio"] <= 0.45
        and lm["motion_rate"] >= 0.65
        and uniq_lead >= 5
        and lead_dur_ent >= 0.45
        and bass_cov >= 0.85
        and bass_uniq >= 3
        and drum_cov >= 0.75
        and (is_nes or backbeat_cov >= 0.35)
        and (harm_cov >= 0.50 or arp_bars / n >= 0.50)
        and uniq_ch >= 3
        and hook >= 0.40
        and 3.0 <= density <= 10.5
    )
    return (sc, is_elite, keep_pretrain)


def dedup_hash_for_bars(bars: Sequence[Dict[str, Any]]) -> str:
    h = hashlib.sha1()
    for b in bars[:8]:
        h.update(bytes((v + 2) & 0xFF for v, _ in b["lead"]))
        h.update(bytes((v + 2) & 0xFF for v, _ in b["bass"]))
    return h.hexdigest()[:16]


# =============================================================================
# 1. Local XM / MOD Parser -> CHQ2 Bars
# =============================================================================

def parse_tracker_to_chq2_song(mod: ParsedModule) -> Optional[Dict[str, Any]]:
    if mod.n_channels < 2 or mod.n_channels > 16:
        return None
    if not (70.0 <= mod.eff_bpm <= 250.0):
        return None

    n_ch = mod.n_channels
    raw_rows = mod.rows
    # Normalize double-speed trackers (speed <= 3) 2:1 into true 16th-note rows
    if mod.default_speed <= 3 and len(raw_rows) >= 256:
        ds_rows = []
        for r in range(0, len(raw_rows) - 1, 2):
            a = raw_rows[r]
            b = raw_rows[r + 1]
            merged = []
            for c in range(n_ch):
                ma, ia, fta, fpa = a[c]
                mb, ib, ftb, fpb = b[c]
                si_a = mod.samples.get(ia)
                si_b = mod.samples.get(ib)
                if (si_a and si_a.is_drum) or (si_b and si_b.is_drum):
                    merged.append(a[c] if ma > 0 else b[c])
                else:
                    merged.append(a[c] if ma > 0 else (b[c] if mb > 0 else a[c]))
            ds_rows.append(merged)
        raw_rows = ds_rows

    n_rows = (len(raw_rows) // 16) * 16
    n_bars = n_rows // 16
    if n_bars < 8:
        return None

    ch_notes: List[List[int]] = [[] for _ in range(n_ch)]
    ch_drum_hits = [0] * n_ch
    ch_tot_hits = [0] * n_ch
    ch_arp_hits = [0] * n_ch
    ch_fx_hits = [0] * n_ch

    for row in raw_rows[:n_rows]:
        for c, (midi, inst, fxt, fxp) in enumerate(row):
            if fxt == 0x00 and fxp > 0:
                ch_arp_hits[c] += 1
            if fxt in (0x01, 0x02, 0x03, 0x04) and fxp > 0:
                ch_fx_hits[c] += 1
            if midi > 0:
                ch_tot_hits[c] += 1
                si = mod.samples.get(inst)
                if si is not None and si.is_drum:
                    ch_drum_hits[c] += 1
                else:
                    ch_notes[c].append(midi)

    drum_chs = [c for c in range(n_ch) if ch_tot_hits[c] >= 6 and (ch_drum_hits[c] / ch_tot_hits[c]) >= 0.55]
    pitched_chs = [c for c in range(n_ch) if c not in drum_chs and len(ch_notes[c]) >= 12]
    if len(pitched_chs) < 2:
        return None

    med_pitch = {c: sorted(ch_notes[c])[len(ch_notes[c]) // 2] for c in pitched_chs}
    arp_rate = {c: ch_arp_hits[c] / max(1, n_rows) for c in pitched_chs}
    arp_chs = [c for c in pitched_chs if arp_rate[c] >= 0.03]
    arp_ch = max(arp_chs, key=lambda c: arp_rate[c]) if arp_chs else None

    bass_cands = [c for c in pitched_chs if c != arp_ch] or pitched_chs
    bass_ch = min(bass_cands, key=lambda c: med_pitch[c])

    lead_cands = [c for c in pitched_chs if c != bass_ch]
    if not lead_cands:
        return None

    def lead_sc(c: int) -> float:
        uniq = len(set(ch_notes[c]))
        dens = len(ch_notes[c]) / max(1, n_bars)
        dens_p = 1.0 if 2.0 <= dens <= 12.0 else 0.55
        arp_p = 0.45 if c == arp_ch else 1.0
        return (med_pitch[c] * 0.35 + uniq * 2.4 + min(30, ch_fx_hits[c]) * 0.35) * dens_p * arp_p

    lead_cands.sort(key=lead_sc, reverse=True)
    lead_ch = lead_cands[0]

    # Pick true 2nd melodic channel for Harmony (prefer non-arp, distinct from lead)
    harm_cands = [c for c in lead_cands[1:] if c != arp_ch]
    if not harm_cands:
        harm_cands = [c for c in lead_cands[1:]]
    harm_ch = harm_cands[0] if harm_cands else None

    # Keep Harmony strictly below Lead register (swap if comparable melodic voice sits higher)
    harm_oct_drop = 0
    if harm_ch is not None:
        h_med = med_pitch[harm_ch]
        l_med = med_pitch[lead_ch]
        if h_med >= l_med + 3:
            if len(set(ch_notes[harm_ch])) >= len(set(ch_notes[lead_ch])) * 0.75 and harm_ch != arp_ch:
                lead_ch, harm_ch = harm_ch, lead_ch
            else:
                harm_oct_drop = 12
        elif h_med > l_med + 2:
            harm_oct_drop = 12

    # Key & mode detection (minor -> Am, major -> C)
    pc_hist = [0.0] * 12
    for c in pitched_chs:
        w = 2.0 if c == bass_ch else (1.5 if c == lead_ch else 1.0)
        for m in ch_notes[c]:
            pc_hist[m % 12] += w
    shift, is_minor, in_key = detect_key_and_mode(pc_hist)
    if in_key < 0.78:
        return None

    # Check if song already has explicit Kick / Snare drum bits
    has_explicit_k = False
    has_explicit_s = False
    for dc in drum_chs:
        for row in raw_rows[: min(n_rows, 512)]:
            dm, dinst, _, _ = row[dc]
            if dm > 0:
                si = mod.samples.get(dinst)
                if si is not None:
                    if si.drum_bit & DRUM_K:
                        has_explicit_k = True
                    if si.drum_bit & DRUM_S:
                        has_explicit_s = True

    # Skip harmony if it is almost an identical unison copy of lead
    if harm_ch is not None:
        same_hits = 0
        tot_hits = 0
        for row in raw_rows[: min(n_rows, 512)]:
            lm = row[lead_ch][0]
            hm = row[harm_ch][0]
            if lm > 0 or hm > 0:
                tot_hits += 1
                if lm == hm:
                    same_hits += 1
        if tot_hits > 0 and same_hits / tot_hits > 0.85:
            harm_ch = None

    # Convert bars
    bars: List[Dict[str, Any]] = []
    for bi in range(n_bars):
        r0 = bi * 16
        lead_rows: List[Tuple[int, str]] = []
        harm_rows: List[Tuple[int, str]] = []
        bass_rows: List[Tuple[int, str]] = []
        drum_rows: List[Tuple[int, str]] = []
        lead_pcs: List[int] = []
        harm_pcs: List[int] = []
        bass_pcs: List[int] = []
        arp_pcs: List[int] = []
        arp_pitches_bar: List[int] = []
        arp_hits_bar = 0
        arp_16_count = 0

        for ri in range(16):
            row = raw_rows[r0 + ri]
            # Lead
            lm, _, lfxt, lfxp = row[lead_ch]
            if lm > 0:
                pm = lm + shift
                lead_pcs.append(pm % 12)
                lead_rows.append((pm, _fx_from_tracker(lfxt, lfxp)))
            elif lm == -1:
                lead_rows.append((-1, "legato"))
            else:
                lead_rows.append((0, "legato"))

            # Harmony (folded below Lead register when needed)
            if harm_ch is not None:
                hm, _, hfxt, hfxp = row[harm_ch]
                if hm > 0:
                    pm = hm + shift - harm_oct_drop
                    harm_pcs.append(pm % 12)
                    harm_rows.append((pm, _fx_from_tracker(hfxt, hfxp)))
                elif hm == -1:
                    harm_rows.append((-1, "legato"))
                else:
                    harm_rows.append((0, "legato"))
            else:
                harm_rows.append((-1, "legato"))

            # Bass
            bm, _, bfxt, bfxp = row[bass_ch]
            if bm > 0:
                pm = bm + shift
                bass_pcs.append(pm % 12)
                bass_rows.append((pm, _fx_from_tracker(bfxt, bfxp)))
            elif bm == -1:
                bass_rows.append((-1, "legato"))
            else:
                bass_rows.append((0, "legato"))

            # Arp pitch-class evidence
            if arp_ch is not None:
                am, _, afxt, afxp = row[arp_ch]
                if am > 0:
                    pm_a = am + shift
                    arp_pcs.append(pm_a % 12)
                    arp_pitches_bar.append(pm_a)
                    arp_16_count += 1
                if afxt == 0x00 and afxp > 0:
                    arp_hits_bar += 1
                    if am > 0:
                        s1 = (afxp >> 4) & 0x0F
                        s2 = afxp & 0x0F
                        if s1:
                            arp_pcs.append((am + shift + s1) % 12)
                        if s2:
                            arp_pcs.append((am + shift + s2) % 12)

            # Drums: union masks across all drum channels + backbeat disambiguation
            dmask = 0
            for dc in drum_chs:
                dm, dinst, _, _ = row[dc]
                if dm > 0:
                    si = mod.samples.get(dinst)
                    bit = si.drum_bit if (si is not None and si.drum_bit) else DRUM_CH
                    if not has_explicit_s and ri in (4, 12) and (bit in (DRUM_CH, DRUM_TM)):
                        bit = DRUM_S | DRUM_CH
                    elif not has_explicit_k and ri in (0, 8) and si is not None and si.zcr < 0.12:
                        bit = DRUM_K
                    dmask |= bit
            drum_rows.append((dmask, "legato"))

        lead_rows = _decorate_expressive_fx(lead_rows, bi, is_lead=True)
        harm_rows = _decorate_expressive_fx(harm_rows, bi, is_lead=False)

        # Classify Arp mode (0..7) using both explicit 0xy and melodic contour/register
        uniq_arp_pcs = len(set(arp_pcs))
        harm_active_cnt = sum(1 for v, _ in harm_rows if v > 0)
        harm_uniq_pcs = len(set(harm_pcs))
        if arp_hits_bar >= 4:
            arp_mode = 1 if arp_16_count >= 6 else 2  # TRILL_16 / TRILL_8
        elif arp_hits_bar >= 1:
            arp_mode = 2  # TRILL_8
        elif len(arp_pitches_bar) >= 6 and uniq_arp_pcs >= 3:
            avg_ap = sum(arp_pitches_bar) / len(arp_pitches_bar)
            diffs = [arp_pitches_bar[k + 1] - arp_pitches_bar[k] for k in range(len(arp_pitches_bar) - 1)]
            n_up = sum(1 for d in diffs if d > 0)
            n_dn = sum(1 for d in diffs if d < 0)
            if avg_ap >= 78:
                arp_mode = 7  # SHIMMER (high sparkle)
            elif n_up >= 1 and n_dn >= 1:
                arp_mode = 4  # MEL_UPDN
            else:
                arp_mode = 3  # MEL_UP
        elif len(arp_pitches_bar) >= 4 and len(set(arp_pitches_bar)) >= 2:
            rng_ap = max(arp_pitches_bar) - min(arp_pitches_bar)
            arp_mode = 5 if rng_ap >= 10 else 6  # OCT_BOUNCE / CHORD_8
        elif harm_active_cnt >= 10 and harm_uniq_pcs >= 3:
            avg_hp = sum(v for v, _ in harm_rows if v > 0) / harm_active_cnt
            arp_mode = 7 if avg_hp >= 80 else (4 if bi % 2 == 1 else 3)
        else:
            arp_mode = 0

        chord_id = infer_chord_36(bass_pcs, harm_pcs, lead_pcs, arp_pcs, is_minor)
        bars.append({
            "lead": lead_rows,
            "harm": harm_rows,
            "bass": bass_rows,
            "drum": drum_rows,
            "chord": chord_id,
            "arp": arp_mode,
            "energy": _energy_for_bar(lead_rows, harm_rows, bass_rows, drum_rows),
        })

    # Trim completely silent leading/trailing bars
    def bar_active(b: Dict[str, Any]) -> bool:
        return any(v > 0 for v, _ in b["lead"]) or any(v > 0 for v, _ in b["bass"])

    while bars and not bar_active(bars[0]):
        bars.pop(0)
    while bars and not bar_active(bars[-1]):
        bars.pop()
    if len(bars) < 8:
        return None

    style_tok = STYLE_KEYGEN if (mod.n_chip_samples >= 1 and mod.eff_bpm >= 126.0) else STYLE_DEMO
    return {
        "id": mod.path,
        "source": "tracker",
        "style": style_tok,
        "mode": MODE_MINOR if is_minor else MODE_MAJOR,
        "bars": bars,
        "dedup": dedup_hash_for_bars(bars),
    }


# =============================================================================
# 2. NES-MDB MIDI Parser -> CHQ2 Bars
# =============================================================================

def _extract_nes_notes(track: mido.MidiTrack, sr: float = 44100.0) -> List[Tuple[float, float, int, int]]:
    """Return list of (start_sec, end_sec, midi_pitch, velocity) filtered of APU glitches."""
    t_ticks = 0
    active: Dict[int, Tuple[float, int]] = {}
    notes: List[Tuple[float, float, int, int]] = []
    for msg in track:
        t_ticks += msg.time
        t_sec = t_ticks / sr
        if msg.type == "note_on" and msg.velocity > 0:
            # Close previous note on same pitch if lingering
            if msg.note in active:
                st, vel = active.pop(msg.note)
                if t_sec - st >= 0.030:
                    notes.append((st, t_sec, msg.note, vel))
            active[msg.note] = (t_sec, msg.velocity)
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            if msg.note in active:
                st, vel = active.pop(msg.note)
                if t_sec - st >= 0.030:
                    notes.append((st, t_sec, msg.note, vel))
    return notes


def _collapse_rapid_retriggers(
    notes: List[Tuple[float, float, int, int]], min_gap_sec: float = 0.045
) -> Tuple[List[Tuple[float, float, int, int]], List[float]]:
    """Collapse ultra-fast NES 60 Hz pitch-slide / arp retrigger clusters.

    Returns (cleaned_notes, rapid_cluster_timestamps).
    """
    if not notes:
        return [], []
    notes = sorted(notes, key=lambda x: x[0])
    out: List[Tuple[float, float, int, int]] = []
    rapid_ts: List[float] = []
    for st, en, p, vel in notes:
        if out and (st - out[-1][0]) < min_gap_sec:
            rapid_ts.append(st)
            prev_st, prev_en, prev_p, prev_vel = out[-1]
            if (en - st) > (prev_en - prev_st) * 1.4 or vel > prev_vel + 20:
                out[-1] = (prev_st, max(prev_en, en), p, max(prev_vel, vel))
            else:
                out[-1] = (prev_st, max(prev_en, en), prev_p, prev_vel)
        else:
            out.append((st, en, p, vel))
    return out, rapid_ts


def _estimate_16th_grid(onsets: Sequence[float]) -> Tuple[float, float, float]:
    """Estimate (step_sec, phase_sec, alignment_score) for a 16th-note grid (75..220 BPM).

    Uses fast histogram comb scoring across candidate step sizes.
    """
    if len(onsets) < 8:
        return (0.125, 0.0, 0.0)
    arr = np.asarray(onsets[:256], dtype=np.float64)
    # Candidate step durations (16th note): 0.068s (220 BPM) .. 0.200s (75 BPM)
    # Test IOIs first to get fast candidate seeds, plus a dense sweep
    diffs = np.diff(arr)
    valid_diffs = diffs[(diffs >= 0.055) & (diffs <= 0.45)]
    if len(valid_diffs) < 4:
        return (0.125, 0.0, 0.0)

    cands: List[float] = []
    # Dense log-grid over 16th durations (70 candidates covers ~1.5% spacing)
    for step in np.geomspace(0.068, 0.200, 70):
        cands.append(float(step))

    best_step = 0.125
    best_phase = 0.0
    best_score = -1.0

    # Score alignment via circular mean resultant length (fast exact phase optimum!)
    two_pi = 2.0 * math.pi
    for step in cands:
        angles = (two_pi / step) * arr
        cx = float(np.mean(np.cos(angles)))
        cy = float(np.mean(np.sin(angles)))
        r = math.hypot(cx, cy)
        # Prefer slightly finer (16th) grid over double-long (8th) aliasing gently,
        # while avoiding halving true 16ths into 32nds
        if r > best_score:
            best_score = r
            best_step = step
            phi = math.atan2(cy, cx)
            if phi < 0:
                phi += two_pi
            best_phase = (phi / two_pi) * step

    # If the best period looks like an 8th note (>= 0.155s -> < 97 BPM) and there are
    # many half-step onsets, check halving it.
    if best_step >= 0.155:
        half = best_step * 0.5
        ang_h = (two_pi / half) * arr
        r_h = math.hypot(float(np.mean(np.cos(ang_h))), float(np.mean(np.sin(ang_h))))
        if r_h >= best_score * 0.88:
            phi = math.atan2(float(np.mean(np.sin(ang_h))), float(np.mean(np.cos(ang_h))))
            if phi < 0:
                phi += two_pi
            best_step = half
            best_phase = (phi / two_pi) * half
            best_score = r_h

    return (best_step, best_phase, best_score)


def _quantize_melodic_to_rows(
    notes: Sequence[Tuple[float, float, int, int]],
    total_rows: int,
    step_sec: float,
    phase_sec: float,
    shift: int,
) -> List[Tuple[int, str]]:
    rows: List[Tuple[int, str]] = [(-1, "legato")] * total_rows
    for st, en, p, vel in notes:
        r_st = int(round((st - phase_sec) / step_sec))
        r_en = int(round((en - phase_sec) / step_sec))
        if r_st < 0 or r_st >= total_rows:
            continue
        dur = max(1, min(16, r_en - r_st))
        pm = p + shift
        # Simple expressive FX mapping from duration / velocity
        fx = "legato"
        if dur >= 6:
            fx = "vib"
        elif vel >= 100 and dur <= 2:
            fx = "acc"
        rows[r_st] = (pm, fx)
        for rr in range(r_st + 1, min(total_rows, r_st + dur)):
            if rows[rr][0] == -1:
                rows[rr] = (0, "legato")
    return rows


def parse_nesmdb_to_chq2_song(fp: Path) -> Optional[Dict[str, Any]]:
    try:
        mid = mido.MidiFile(fp)
    except Exception:
        return None
    if mid.length < 8.0 or mid.length > 360.0:
        return None

    sr = float(mid.ticks_per_beat) * 2.0  # tempo=500000 -> 2 beats/sec -> 44100 ticks/sec
    trk_notes: Dict[str, List[Tuple[float, float, int, int]]] = {}
    rapid_all_ts: List[float] = []
    for tr in mid.tracks:
        name = (tr.name or "").strip().lower()
        if name in ("p1", "p2", "tr", "no"):
            raw = _extract_nes_notes(tr, sr=sr)
            if name == "no":
                trk_notes[name] = [n for n in raw if 1 <= n[2] <= 16]
            else:
                cleaned = [n for n in raw if 24 <= n[2] <= 100]
                col, rts = _collapse_rapid_retriggers(cleaned, min_gap_sec=0.045)
                trk_notes[name] = col
                rapid_all_ts.extend(rts)

    mel_names = [k for k in ("p1", "p2", "tr") if len(trk_notes.get(k, [])) >= 16]
    if len(mel_names) < 2:
        return None
    total_pitched = sum(len(trk_notes[k]) for k in mel_names)
    if total_pitched < 45:
        return None

    # Estimate global 16th-note grid from all note onsets
    all_onsets = sorted(n[0] for k in mel_names for n in trk_notes[k])
    step_sec, phase_sec, align_sc = _estimate_16th_grid(all_onsets)
    if align_sc < 0.35:
        return None

    max_end = max(n[1] for k in mel_names for n in trk_notes[k])
    total_rows = int((max_end - phase_sec) / step_sec)
    total_rows = (total_rows // 16) * 16
    n_bars = total_rows // 16
    if n_bars < 8:
        return None

    # Assign Bass / Lead / Harmony by median pitch & melodic activity
    med_p = {k: float(np.median([n[2] for n in trk_notes[k]])) for k in mel_names}
    bass_key = min(mel_names, key=lambda k: med_p[k])
    rem = [k for k in mel_names if k != bass_key]
    if not rem:
        return None
    rem.sort(key=lambda k: (med_p[k] * 0.4 + len(set(n[2] for n in trk_notes[k])) * 2.5 + len(trk_notes[k]) * 0.05), reverse=True)
    lead_key = rem[0]
    harm_key = rem[1] if len(rem) > 1 else None

    # Key & mode detection
    pc_hist = [0.0] * 12
    for k in mel_names:
        w = 2.0 if k == bass_key else (1.5 if k == lead_key else 1.0)
        for _, _, p, _ in trk_notes[k]:
            pc_hist[p % 12] += w
    shift, is_minor, in_key = detect_key_and_mode(pc_hist)
    if in_key < 0.78:
        return None

    lead_all = _quantize_melodic_to_rows(trk_notes[lead_key], total_rows, step_sec, phase_sec, shift)
    nes_harm_drop = 0
    if harm_key and med_p[harm_key] > med_p[lead_key] + 2:
        nes_harm_drop = -12
    harm_all = (
        _quantize_melodic_to_rows(trk_notes[harm_key], total_rows, step_sec, phase_sec, shift + nes_harm_drop)
        if harm_key else [(-1, "legato")] * total_rows
    )
    bass_all = _quantize_melodic_to_rows(trk_notes[bass_key], total_rows, step_sec, phase_sec, shift)

    # Quantize NES noise channel -> drum masks (stronger backbeat mapping on beats 0/8 & 4/12)
    drum_all = [0] * total_rows
    for st, en, p, vel in trk_notes.get("no", []):
        r_st = int(round((st - phase_sec) / step_sec))
        if r_st < 0 or r_st >= total_rows:
            continue
        dur_s = en - st
        beat_pos = r_st % 16
        if p <= 8:
            bit = DRUM_K if dur_s < 0.14 else DRUM_TM
        elif p <= 12:
            if beat_pos in (0, 8):
                bit = DRUM_K
            elif beat_pos in (4, 12) or vel >= 5:
                bit = DRUM_S
            else:
                bit = DRUM_CH
        elif p <= 14:
            if beat_pos in (4, 12):
                bit = DRUM_S
            elif beat_pos in (0, 8) and dur_s >= 0.06:
                bit = DRUM_K
            else:
                bit = DRUM_CH
        else:
            if beat_pos in (4, 12) and dur_s >= 0.065:
                bit = DRUM_S | DRUM_OH
            else:
                bit = DRUM_OH if dur_s >= 0.085 else DRUM_CH
        drum_all[r_st] |= bit

    # Count rapid software-arp retrigger clusters per bar
    rapid_per_bar = [0] * n_bars
    for ts in rapid_all_ts:
        rr = int(round((ts - phase_sec) / step_sec))
        if 0 <= rr < total_rows:
            rapid_per_bar[rr // 16] += 1

    bars: List[Dict[str, Any]] = []
    for bi in range(n_bars):
        r0 = bi * 16
        l_bar = _decorate_expressive_fx(lead_all[r0 : r0 + 16], bi, is_lead=True)
        h_bar = _decorate_expressive_fx(harm_all[r0 : r0 + 16], bi, is_lead=False)
        b_bar = bass_all[r0 : r0 + 16]
        d_bar = [(drum_all[r0 + i], "legato") for i in range(16)]
        l_pcs = [v % 12 for v, _ in l_bar if v > 0]
        h_pcs = [v % 12 for v, _ in h_bar if v > 0]
        b_pcs = [v % 12 for v, _ in b_bar if v > 0]
        chord_id = infer_chord_36(b_pcs, h_pcs, l_pcs, [], is_minor)
        # Detect NES software arps (TRILL_16) and melodic fast chord lines (MEL_UP)
        h_note_cnt = len(h_pcs)
        if rapid_per_bar[bi] >= 4:
            nes_arp = 1  # TRILL_16
        elif h_note_cnt >= 10 and len(set(h_pcs)) >= 3:
            nes_arp = 3  # MEL_UP
        else:
            nes_arp = 0
        bars.append({
            "lead": l_bar,
            "harm": h_bar,
            "bass": b_bar,
            "drum": d_bar,
            "chord": chord_id,
            "arp": nes_arp,
            "energy": _energy_for_bar(l_bar, h_bar, b_bar, d_bar),
        })

    def bar_active(b: Dict[str, Any]) -> bool:
        return any(v > 0 for v, _ in b["lead"]) or any(v > 0 for v, _ in b["bass"])

    while bars and not bar_active(bars[0]):
        bars.pop(0)
    while bars and not bar_active(bars[-1]):
        bars.pop()
    if len(bars) < 8:
        return None

    # Game-level ID prefix (e.g. "045_Castlevania")
    parts = fp.stem.split("_")
    game_id = "_".join(parts[:2]) if len(parts) >= 2 else fp.stem

    return {
        "id": str(fp),
        "game_id": game_id,
        "source": "nesmdb",
        "split_hint": fp.parent.name,  # "train", "valid", "test"
        "style": STYLE_NES,
        "mode": MODE_MINOR if is_minor else MODE_MAJOR,
        "bars": bars,
        "dedup": dedup_hash_for_bars(bars),
    }


# =============================================================================
# Grammar Integrity Checker
# =============================================================================

def verify_sequence_grammar(seq: Sequence[int]) -> None:
    assert len(seq) >= 10, f"Too short: {len(seq)}"
    assert seq[0] == BOS and seq[-1] == EOS
    assert 4 <= seq[1] <= 7, f"Bad style tok {seq[1]}"
    assert seq[2] in (MODE_MINOR, MODE_MAJOR), f"Bad mode tok {seq[2]}"
    assert ENERGY_BASE <= seq[3] < ENERGY_BASE + N_ENERGY, f"Bad energy tok {seq[3]}"

    i = 4
    n_bars = 0
    while i < len(seq) - 1:
        assert seq[i] == BAR, f"Expected BAR at {i}, got {seq[i]}"
        assert SEC_INTRO <= seq[i + 1] <= SEC_CLIMAX, f"Bad section {seq[i+1]}"
        assert CHORD_BASE <= seq[i + 2] < CHORD_BASE + N_CHORDS, f"Bad chord {seq[i+2]}"
        assert ARP_BASE <= seq[i + 3] < ARP_BASE + N_ARP, f"Bad arp {seq[i+3]}"
        i += 4
        for expected_hdr, kind in ((TRK_LEAD, "lead"), (TRK_HARM, "harm"), (TRK_BASS, "bass"), (TRK_DRUM, "drum")):
            assert seq[i] == expected_hdr, f"Expected header {expected_hdr} at {i}, got {seq[i]}"
            i += 1
            rows = 0
            while rows < 16:
                ev = seq[i]
                dt = seq[i + 1]
                assert ALL_DUR_MIN <= dt <= ALL_DUR_MAX, f"Bad dur {dt}"
                d, _ = decode_dur_tok(dt)
                if kind == "drum":
                    assert ev == REST or (DRUM_BASE <= ev < DRUM_BASE + N_DRUM), f"Bad drum ev {ev}"
                else:
                    lo_t, hi_t = TRACK_TOK_RANGE[kind]
                    assert ev == REST or (lo_t <= ev <= hi_t), f"Bad {kind} pitch {ev}"
                rows += d
                i += 2
            assert rows == 16, f"Track {kind} summed to {rows} rows != 16"
        n_bars += 1
    assert n_bars >= 1


def pack_sequences_npz(seqs: Sequence[Sequence[int]]) -> Tuple[np.ndarray, np.ndarray]:
    if not seqs:
        return np.zeros((0,), dtype=np.uint8), np.zeros((1,), dtype=np.int32)
    offsets = np.zeros((len(seqs) + 1,), dtype=np.int32)
    cur = 0
    for i, s in enumerate(seqs):
        cur += len(s)
        offsets[i + 1] = cur
    flat = np.empty((cur,), dtype=np.uint8)
    cur = 0
    for s in seqs:
        n = len(s)
        flat[cur : cur + n] = s
        cur += n
    return flat, offsets


def main() -> None:
    t0 = time.time()
    rng = random.Random(20261229)

    # Export canonical vocab JSON for JS parity
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    vocab_json_path = OUT_DIR / "chq2_vocab.json"
    vocab_json_path.write_text(json.dumps(export_vocab_json(), indent=2))
    print(f"Exported {vocab_json_path}")

    seen_dedup = set()
    tracker_songs: List[Dict[str, Any]] = []
    nes_songs: List[Dict[str, Any]] = []
    counts = collections.Counter()

    # 1. Parse local .xm / .mod corpus
    tracker_files: List[Tuple[Path, str]] = []
    for p in sorted(CORPUS_DIR.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".xm", ".mod"):
            grp = p.parent.name
            tracker_files.append((p, grp))
    print(f"\nScanning {len(tracker_files)} local .xm/.mod tracker files...")
    t_tr = time.time()
    for idx, (fp, grp) in enumerate(tracker_files):
        ext = fp.suffix.lower()
        mod = parse_xm(fp, grp) if ext == ".xm" else parse_mod(fp, grp)
        if mod is None:
            counts["tracker_parse_fail"] += 1
            continue
        song = parse_tracker_to_chq2_song(mod)
        if song is None:
            counts["tracker_reject"] += 1
            continue
        if song["dedup"] in seen_dedup:
            counts["tracker_dup"] += 1
            continue
        seen_dedup.add(song["dedup"])
        tracker_songs.append(song)
        counts["tracker_kept"] += 1
        if (idx + 1) % 1000 == 0:
            print(f"  ...tracker {idx+1}/{len(tracker_files)} (kept={len(tracker_songs)})", flush=True)
    print(f"Tracker scan done in {time.time() - t_tr:.1f}s: kept {len(tracker_songs)} songs")

    # 2. Parse NES-MDB MIDI corpus
    nes_files: List[Path] = []
    for sub in ("train", "valid", "test"):
        d = NESMDB_DIR / sub
        if d.exists():
            nes_files.extend(sorted(d.glob("*.mid")))
    print(f"\nScanning {len(nes_files)} NES-MDB .mid files...")
    t_nes = time.time()
    for idx, fp in enumerate(nes_files):
        song = parse_nesmdb_to_chq2_song(fp)
        if song is None:
            counts["nes_reject"] += 1
            continue
        if song["dedup"] in seen_dedup:
            counts["nes_dup"] += 1
            continue
        seen_dedup.add(song["dedup"])
        nes_songs.append(song)
        counts["nes_kept"] += 1
        if (idx + 1) % 1000 == 0:
            print(f"  ...nesmdb {idx+1}/{len(nes_files)} (kept={len(nes_songs)})", flush=True)
    print(f"NES-MDB scan done in {time.time() - t_nes:.1f}s: kept {len(nes_songs)} songs")

    # 3. Strict song-level / game-level train/val split
    tr_idx = list(range(len(tracker_songs)))
    rng.shuffle(tr_idx)
    n_tr_val = max(40, int(len(tracker_songs) * 0.08))
    tr_val_set = set(tr_idx[:n_tr_val])

    # For NES-MDB, respect official train vs valid+test game-level split!
    pretrain_train: List[List[int]] = []
    pretrain_val: List[List[int]] = []
    sft_train: List[List[int]] = []
    sft_val: List[List[int]] = []

    style_cnt = collections.Counter()
    mode_cnt = collections.Counter()
    chord_cnt = collections.Counter()
    voice_bars = collections.Counter()
    total_bars_kept = 0
    window_lens: List[int] = []

    def process_song(song: Dict[str, Any], is_val: bool) -> None:
        nonlocal total_bars_kept
        bars = song["bars"]
        n_bars = len(bars)
        style_tok = song["style"]
        mode_tok = song["mode"]

        # Extract sliding 8-bar and 12-bar windows (stride 4 for train, stride 8 for val)
        stride = 8 if is_val else 4
        win_sizes = [8, 12] if n_bars >= 12 else [8]
        song_seqs = 0
        max_seqs_per_song = 4 if is_val else 14

        for wsz in win_sizes:
            for start in range(0, n_bars - wsz + 1, stride):
                if song_seqs >= max_seqs_per_song:
                    break
                wbars = bars[start : start + wsz]
                q_sc, is_elite, keep_pre = score_window_quality(wbars, is_nes=(song["source"] == "nesmdb"))
                if not keep_pre:
                    continue
                seq = encode_window(style_tok, mode_tok, wbars)
                if seq is None:
                    continue
                song_seqs += 1
                if is_val:
                    pretrain_val.append(seq)
                    if is_elite:
                        sft_val.append(seq)
                else:
                    pretrain_train.append(seq)
                    if is_elite:
                        sft_train.append(seq)

                # Track stats
                style_cnt[STYLE_NAMES[style_tok - 4]] += 1
                mode_cnt["MINOR" if mode_tok == MODE_MINOR else "MAJOR"] += 1
                window_lens.append(len(seq))
                for b in wbars:
                    total_bars_kept += 1
                    chord_cnt[CHORD_NAMES[b["chord"]]] += 1
                    if any(v > 0 for v, _ in b["lead"]):
                        voice_bars["lead"] += 1
                    if any(v > 0 for v, _ in b["harm"]):
                        voice_bars["harm"] += 1
                    if any(v > 0 for v, _ in b["bass"]):
                        voice_bars["bass"] += 1
                    if any(v > 0 for v, _ in b["drum"]):
                        voice_bars["drum"] += 1
                    if b["arp"] > 0:
                        voice_bars["arp"] += 1

    for i, s in enumerate(tracker_songs):
        process_song(s, is_val=(i in tr_val_set))
    for s in nes_songs:
        process_song(s, is_val=(s["split_hint"] != "train"))

    # Grammar integrity check on 500 random sequences
    all_check = pretrain_train + pretrain_val
    sample_check = rng.sample(all_check, min(500, len(all_check)))
    for seq in sample_check:
        verify_sequence_grammar(seq)
    print(f"\n[PASS] Grammar integrity check passed on {len(sample_check)} random sequences!")

    rng.shuffle(pretrain_train)
    rng.shuffle(pretrain_val)
    rng.shuffle(sft_train)
    rng.shuffle(sft_val)

    pt_tr_d, pt_tr_o = pack_sequences_npz(pretrain_train)
    pt_va_d, pt_va_o = pack_sequences_npz(pretrain_val)
    sf_tr_d, sf_tr_o = pack_sequences_npz(sft_train)
    sf_va_d, sf_va_o = pack_sequences_npz(sft_val)

    npz_path = OUT_DIR / "chq2_dataset.npz"
    np.savez_compressed(
        npz_path,
        pretrain_train_data=pt_tr_d, pretrain_train_off=pt_tr_o,
        pretrain_val_data=pt_va_d, pretrain_val_off=pt_va_o,
        sft_train_data=sf_tr_d, sft_train_off=sf_tr_o,
        sft_val_data=sf_va_d, sft_val_off=sf_va_o,
    )

    stats = {
        "vocab_size": VOCAB_SIZE,
        "max_seq_len": MAX_SEQ_LEN,
        "build_time_sec": round(time.time() - t0, 1),
        "raw_counts": dict(sorted(counts.items())),
        "total_songs": len(tracker_songs) + len(nes_songs),
        "tracker_songs": len(tracker_songs),
        "nes_songs": len(nes_songs),
        "pretrain_train_seqs": len(pretrain_train),
        "pretrain_train_tokens": int(len(pt_tr_d)),
        "pretrain_val_seqs": len(pretrain_val),
        "pretrain_val_tokens": int(len(pt_va_d)),
        "sft_train_seqs": len(sft_train),
        "sft_train_tokens": int(len(sf_tr_d)),
        "sft_val_seqs": len(sft_val),
        "sft_val_tokens": int(len(sf_va_d)),
        "avg_seq_len": round(sum(window_lens) / max(1, len(window_lens)), 1),
        "avg_tokens_per_bar": round(sum(window_lens) / max(1, total_bars_kept), 1),
        "style_breakdown": dict(style_cnt.most_common()),
        "mode_breakdown": dict(mode_cnt.most_common()),
        "voice_coverage_pct": {
            k: round(100.0 * v / max(1, total_bars_kept), 1)
            for k, v in sorted(voice_bars.items())
        },
        "top_20_chords": chord_cnt.most_common(20),
        "unique_chords_used": len(chord_cnt),
    }

    stats_path = OUT_DIR / "chq2_dataset_stats.json"
    stats_path.write_text(json.dumps(stats, indent=2))
    print("\n=== CHQ2 DATASET STATS ===")
    print(json.dumps(stats, indent=2))
    print(f"Wrote {npz_path} ({npz_path.stat().st_size / (1024*1024):.2f} MB)")


if __name__ == "__main__":
    main()
