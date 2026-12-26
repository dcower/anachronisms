#!/usr/bin/env python3
"""v7 Multi-Decade Motif + Bit-Exact 128-D MinGRU Hidden-State Interpolation (h(alpha)) Curator.

Reuses the exact v3 winning `chiptune_weights.bin` (17,202 B, CRC16 0x6FDB) and
`vocab_tables.bin` (1,024 B, CRC16 0xA9C1) to compose a 3-decade + LSD Wormhole
+ 4-bar OUTRO song 100% live on the SNES SuperFX GSU-2:
  - Act I  (1975 Teapot):  Seed A = 0x9E4E (Am-F-C-G soaring Euro-keygen anthem) -> snapshot h_A[128]
  - Act II (1994 Bunny):   Seed B (bright major/arcade rave pop!) -> snapshot h_B[128]
  - Act III (2029 T-800):  Seed C (dark menacing cyber-industrial minor!) -> snapshot h_C[128]
  - Act IV (LSD Wormhole): 4-bar LEAD_LSD ($1288) using TRUE bit-exact integer h(alpha) LERP
                           on (h_A, h_B, h_C) with elevated psychedelic temp on b25-b26!
  - Act IV Climax (b28-31): +2 Bm octave-doubled return of LEAD_A (0x9E4E)
  - Act V  (b32-37):       100% GSU-composed 4-bar OUTRO ($1350) restoring h_A -> Bar 37 Bm stab!

Exports:
  - `ml/out/v7_cand_{0,1,2}.json` (Top-3 Decade Trios for `@spc-sound` real bsnes WAV renders!)
  - `ml/out/v7_golden_vectors.json` (Full bit-exact traces incl. h_A, h_B, h_C, h_lerp, every step!)
  - `ml/out/v7_trio_report.json`
"""

from __future__ import annotations

import hashlib
import json
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ref_chiptune import (
    AMIN_HARM_PCS,
    ARP_STYLE_BASE,
    BASS_WORD_BASE,
    CHORD_BASE,
    CHORD_NAMES,
    CHORD_PCS,
    D_MODEL,
    DEFAULT_TEMP,
    DRUM_GROOVE_BASE,
    DUR_FX_TABLE,
    M_CMD_INIT,
    M_CMD_STEP_PREFIX,
    M_CMD_STEP_SAMPLE,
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
    ROLE_CHORDS_A,
    ROLE_CHORDS_B,
    ROLE_DRUM_FILL,
    ROLE_DRUMS_A,
    ROLE_LEAD_A,
    ROLE_OUTRO,
    VOCAB_OFF_CRC,
    ChipModel,
    VocabTables,
    clamp_i8,
    decode_bass_aram,
    decode_chords_aram,
    decode_drums_1bar,
    decode_drums_4bar,
    decode_melody_bar,
    format_melody_tracker,
    init_session,
    sample_top_k,
    state_crc16,
    token_to_blip_midi,
)

OUT_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml/out")
SEED_A_LOCKED = 0x9E4E

ARAM_V7_ADDRS: Dict[str, int] = {
    "CHORDS_A": 0x1000,
    "CHORDS_B": 0x1012,
    "ARP_CFG": 0x1024,
    "BASS_A": 0x1040,
    "BASS_B": 0x1084,
    "BASS_OUTRO": 0x1084,
    "DRUMS_A": 0x10C8,
    "DRUMS_B": 0x110C,
    "DRUMS_FILL": 0x1150,
    "LEAD_A": 0x1180,
    "LEAD_B": 0x1204,
    "LEAD_LSD": 0x1288,
    "OUTRO": 0x1350,
    "CHORDS_OUTRO": 0x13D4,
    "CHORDS_C": 0x1540,
    "BASS_C": 0x1554,
    "LEAD_C": 0x1598,
}


# =============================================================================
# Exact Bit-Exact Integer 128-D Hidden-State LERP (65C816 <-> Python)
# =============================================================================


def lerp_50(h_a: List[List[int]], h_b: List[List[int]]) -> List[List[int]]:
    """Exact bit-exact 0.50*a + 0.50*b: (a + b) >> 1 (signed 16-bit ASR)."""
    return [
        [clamp_i8((h_a[l][i] + h_b[l][i]) >> 1) for i in range(D_MODEL)]
        for l in range(N_LAYERS)
    ]


def lerp_75_25(h_a: List[List[int]], h_b: List[List[int]]) -> List[List[int]]:
    """Exact bit-exact 0.75*a + 0.25*b: (3*a + b) >> 2 (signed 16-bit ASR)."""
    return [
        [clamp_i8((h_a[l][i] * 3 + h_b[l][i]) >> 2) for i in range(D_MODEL)]
        for l in range(N_LAYERS)
    ]


def clone_h(h: List[List[int]]) -> List[List[int]]:
    return [list(h[0]), list(h[1])]


# =============================================================================
# Standalone Decade Generators (for Fast Independent Scanning of Seed B & C!)
# =============================================================================


def compose_decade_a(model: ChipModel, vocab: VocabTables, seed_a: int = SEED_A_LOCKED) -> Dict[str, Any]:
    """Run exact v3 W1 + W2 for Seed A (0x9E4E) and snapshot h_A[2][64]."""
    h, rng = init_session(seed_a)
    exp1 = model.exp_luts[DEFAULT_TEMP]
    cur_tok: Optional[int] = None
    win_steps = [0, 0]
    decrunch_blips: List[int] = []

    def prefix(tok: int, w: int) -> None:
        model.forward_layers(tok, h)
        win_steps[w] += 1

    def sample(tok: int, lo: int, hi: int, w: int) -> int:
        nonlocal rng
        logits = model.step_logits(tok, h, lo, hi)
        ch, rng = sample_top_k(logits, lo, hi, exp1, rng)
        win_steps[w] += 1
        if w == 0:
            decrunch_blips.append(token_to_blip_midi(ch))
        return ch

    def push(c: int, w: int) -> None:
        nonlocal cur_tok
        if cur_tok is not None:
            prefix(cur_tok, w)
        cur_tok = c

    def emit_fixed(role: int, cnt: int, lo: int, hi: int, w: int) -> List[int]:
        nonlocal cur_tok
        push(role, w)
        out = []
        for _ in range(cnt):
            assert cur_tok is not None
            nxt = sample(cur_tok, lo, hi, w)
            out.append(nxt)
            cur_tok = nxt
        return out

    def emit_bar(ch_tok: int, max_ev: int, w: int, role: Optional[int] = None) -> List[Tuple[int, int]]:
        nonlocal cur_tok
        if role is not None:
            push(role, w)
        push(ch_tok, w)
        evs = []
        row = 0
        ev = 0
        while row < 16 and ev < max_ev:
            assert cur_tok is not None
            pt = sample(cur_tok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1, w)
            cur_tok = pt
            d_hi = MEL_DUR_BASE + 5 if pt == MEL_REST_TOK else MEL_DUR_BASE + N_MEL_DUR_FX - 1
            dt = sample(cur_tok, MEL_DUR_BASE, d_hi, w)
            cur_tok = dt
            evs.append((pt, dt))
            d_r = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
            row += (16 - row) if (ev == max_ev - 1) else min(d_r, 16 - row)
            ev += 1
        return evs

    ch_a = emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 0)
    _ch_b_unused = emit_fixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 0)
    arp_toks = emit_fixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, 0)
    bass_a = emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, 0)
    drums_a = emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, 0)
    drums_fill = emit_fixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, 0)
    la0 = emit_bar(ch_a[0], 7, 0, ROLE_LEAD_A)
    la1 = emit_bar(ch_a[1], 7, 0)
    la2 = emit_bar(ch_a[2], 7, 1)
    la3 = emit_bar(ch_a[3], 7, 1)
    assert cur_tok is not None
    prefix(cur_tok, 1)  # commit final token of LEAD_A into h_A!

    return {
        "seed": seed_a,
        "chords": ch_a,
        "arp_toks": arp_toks,
        "bass_toks": bass_a,
        "drums_toks": drums_a,
        "drums_fill_toks": drums_fill,
        "lead_bars": [la0, la1, la2, la3],
        "lead_bin": b"".join(decode_melody_bar(b, 7) for b in (la0, la1, la2, la3)),
        "h": clone_h(h),
        "win_steps": win_steps,
        "decrunch_blips": decrunch_blips,
    }


def compose_fresh_decade(
    model: ChipModel,
    vocab: VocabTables,
    seed: int,
    with_drums: bool = True,
    max_ev: int = 5,
) -> Dict[str, Any]:
    """Re-seed MinGRU to `seed` and compose CHORDS(4) + BASS(4) [+ DRUMS(4)] + LEAD(4 bars) + snapshot h."""
    h, rng = init_session(seed)
    exp1 = model.exp_luts[DEFAULT_TEMP]
    cur_tok: Optional[int] = None
    steps = 0

    def prefix(tok: int) -> None:
        nonlocal steps
        model.forward_layers(tok, h)
        steps += 1

    def sample(tok: int, lo: int, hi: int) -> int:
        nonlocal rng, steps
        logits = model.step_logits(tok, h, lo, hi)
        ch, rng = sample_top_k(logits, lo, hi, exp1, rng)
        steps += 1
        return ch

    def push(c: int) -> None:
        nonlocal cur_tok
        if cur_tok is not None:
            prefix(cur_tok)
        cur_tok = c

    def emit_fixed(role: int, cnt: int, lo: int, hi: int) -> List[int]:
        nonlocal cur_tok
        push(role)
        out = []
        for _ in range(cnt):
            assert cur_tok is not None
            nxt = sample(cur_tok, lo, hi)
            out.append(nxt)
            cur_tok = nxt
        return out

    ch = emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1)
    bass = emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1)
    drums = emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1) if with_drums else []

    lead_bars = []
    for bi in range(4):
        if bi == 0:
            push(ROLE_LEAD_A)
        push(ch[bi])
        evs = []
        row = 0
        ev = 0
        while row < 16 and ev < max_ev:
            assert cur_tok is not None
            pt = sample(cur_tok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1)
            cur_tok = pt
            d_hi = MEL_DUR_BASE + 5 if pt == MEL_REST_TOK else MEL_DUR_BASE + N_MEL_DUR_FX - 1
            dt = sample(cur_tok, MEL_DUR_BASE, d_hi)
            cur_tok = dt
            evs.append((pt, dt))
            d_r = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
            row += (16 - row) if (ev == max_ev - 1) else min(d_r, 16 - row)
            ev += 1
        lead_bars.append(evs)

    assert cur_tok is not None
    prefix(cur_tok)  # commit final token into h snapshot!

    return {
        "seed": seed,
        "chords": ch,
        "bass_toks": bass,
        "drums_toks": drums,
        "lead_bars": lead_bars,
        "lead_bin": b"".join(decode_melody_bar(b, max_ev) for b in lead_bars),
        "h": clone_h(h),
        "rng_after": rng,
        "steps": steps,
    }


# =============================================================================
# Full Bit-Exact 5-Window v7 Song Composer (with Optional Full Golden Trace!)
# =============================================================================


def compose_v7_song(
    model: ChipModel,
    vocab: VocabTables,
    seed_a: int,
    seed_b: int,
    seed_c: int,
    record_trace: bool = False,
) -> Dict[str, Any]:
    """Run the EXACT 5-window v7 GSU-2 protocol with bit-exact 128-D h(alpha) LERP."""
    trace: Optional[List[Dict[str, Any]]] = [] if record_trace else None
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = 0
    step_cnt = 0
    cur_tok: Optional[int] = None
    win_steps = [0, 0, 0, 0, 0]  # W1, W2, W3, W3B, W4
    decrunch_blips: List[int] = []

    def do_init(sd: int, w: int) -> None:
        nonlocal h, rng, cur_tok
        h, rng = init_session(sd)
        cur_tok = None
        if trace is not None:
            trace.append({
                "step": step_cnt, "window": w, "cmd": M_CMD_INIT,
                "seed": sd, "rng_after": rng, "state_crc16": state_crc16(h),
            })

    def do_set_h(new_h: List[List[int]], w: int, label: str) -> None:
        nonlocal h, cur_tok
        h = clone_h(new_h)
        cur_tok = None
        if trace is not None:
            trace.append({
                "step": step_cnt, "window": w, "cmd": "LERP_SET_H", "label": label,
                "rng_after": rng, "state_crc16": state_crc16(h),
                "h0": list(h[0]), "h1": list(h[1]),
            })

    def do_prefix(tok: int, w: int) -> None:
        nonlocal step_cnt
        model.forward_layers(tok, h)
        step_cnt += 1
        win_steps[w] += 1
        if trace is not None:
            trace.append({
                "step": step_cnt, "window": w, "cmd": M_CMD_STEP_PREFIX,
                "in_tok": tok, "lo": 0, "hi": 0, "out_tok": None,
                "rng_after": rng, "state_crc16": state_crc16(h),
                "h0": list(h[0]), "h1": list(h[1]),
            })

    def do_sample(tok: int, lo: int, hi: int, temp_idx: int, w: int) -> int:
        nonlocal step_cnt, rng
        logits = model.step_logits(tok, h, lo, hi)
        chosen, rng = sample_top_k(logits, lo, hi, model.exp_luts[temp_idx & 3], rng)
        step_cnt += 1
        win_steps[w] += 1
        if w == 0:
            decrunch_blips.append(token_to_blip_midi(chosen))
        if trace is not None:
            trace.append({
                "step": step_cnt, "window": w, "cmd": M_CMD_STEP_SAMPLE,
                "in_tok": tok, "lo": lo, "hi": hi, "temp_idx": temp_idx, "out_tok": chosen,
                "rng_after": rng, "state_crc16": state_crc16(h),
                "h0": list(h[0]), "h1": list(h[1]),
            })
        return chosen

    def push_cond(cond_tok: int, w: int) -> None:
        nonlocal cur_tok
        if cur_tok is not None:
            do_prefix(cur_tok, w)
        cur_tok = cond_tok

    def emit_fixed(role: int, cnt: int, lo: int, hi: int, w: int, temp_idx: int = DEFAULT_TEMP) -> List[int]:
        nonlocal cur_tok
        push_cond(role, w)
        out = []
        for _ in range(cnt):
            assert cur_tok is not None
            nxt = do_sample(cur_tok, lo, hi, temp_idx, w)
            out.append(nxt)
            cur_tok = nxt
        return out

    def emit_mel_bar(ch_tok: int, max_ev: int, w: int, temp_idx: int = DEFAULT_TEMP, role: Optional[int] = None) -> List[Tuple[int, int]]:
        nonlocal cur_tok
        if role is not None:
            push_cond(role, w)
        push_cond(ch_tok, w)
        evs = []
        row = 0
        ev = 0
        while row < 16 and ev < max_ev:
            assert cur_tok is not None
            pt = do_sample(cur_tok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1, temp_idx, w)
            cur_tok = pt
            d_hi = MEL_DUR_BASE + 5 if pt == MEL_REST_TOK else MEL_DUR_BASE + N_MEL_DUR_FX - 1
            dt = do_sample(cur_tok, MEL_DUR_BASE, d_hi, temp_idx, w)
            cur_tok = dt
            evs.append((pt, dt))
            d_r = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
            row += (16 - row) if (ev == max_ev - 1) else min(d_r, 16 - row)
            ev += 1
        return evs

    # ---- W1 (b1) + W2 (b2): 1975 Seed A ----
    do_init(seed_a, 0)
    ch_a = emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 0)
    _ch_b_unused = emit_fixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 0)
    arp_toks = emit_fixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, 0)
    bass_a = emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, 0)
    drums_a = emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, 0)
    drums_fill = emit_fixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, 0)
    la0 = emit_mel_bar(ch_a[0], 7, 0, DEFAULT_TEMP, ROLE_LEAD_A)
    la1 = emit_mel_bar(ch_a[1], 7, 0)
    la2 = emit_mel_bar(ch_a[2], 7, 1)
    la3 = emit_mel_bar(ch_a[3], 7, 1)
    assert cur_tok is not None
    do_prefix(cur_tok, 1)
    h_a = clone_h(h)

    # ---- W3 (b11 Freeze #1): 1994 Seed B (Bright Arcade Pop!) ----
    do_init(seed_b, 2)
    ch_b = emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 2)
    bass_b = emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, 2)
    drums_b = emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, 2)
    lead_b_bars = [
        emit_mel_bar(ch_b[0], 5, 2, DEFAULT_TEMP, ROLE_LEAD_A),
        emit_mel_bar(ch_b[1], 5, 2),
        emit_mel_bar(ch_b[2], 5, 2),
        emit_mel_bar(ch_b[3], 5, 2),
    ]
    assert cur_tok is not None
    do_prefix(cur_tok, 2)
    h_b = clone_h(h)

    # ---- W3B (b12..b16 Slack): 2029 Seed C (Dark Cyber-Industrial!) ----
    do_init(seed_c, 3)
    ch_c = emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, 3)
    bass_c = emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, 3)
    lead_c_bars = [
        emit_mel_bar(ch_c[0], 5, 3, DEFAULT_TEMP, ROLE_LEAD_A),
        emit_mel_bar(ch_c[1], 5, 3),
        emit_mel_bar(ch_c[2], 5, 3),
        emit_mel_bar(ch_c[3], 5, 3),
    ]
    assert cur_tok is not None
    do_prefix(cur_tok, 3)
    h_c = clone_h(h)

    # ---- W4 (b23 Freeze #2): 4-Bar h(alpha) LEAD_LSD + 4-Bar OUTRO (<= 66 steps!) ----
    lsd_specs = [
        ("b24_0.75C_0.25A", lerp_75_25(h_c, h_a), 1, ch_a[0]),
        ("b25_0.50A_0.50B", lerp_50(h_a, h_b),    2, ch_a[1]),
        ("b26_0.50B_0.50C", lerp_50(h_b, h_c),    2, ch_a[2]),
        ("b27_0.75A_0.25C", lerp_75_25(h_a, h_c), 1, ch_a[3]),
    ]
    lsd_bars: List[List[Tuple[int, int]]] = []
    for label, h_blend, t_idx, ch_ctx in lsd_specs:
        do_set_h(h_blend, 4, label)
        lsd_bars.append(emit_mel_bar(ch_ctx, 4, 4, t_idx))

    # Restore h_A for triumphant 4-bar OUTRO (caps 4, 3, 4, 4 -> <= 34 steps; W4 total <= 66!)
    do_set_h(h_a, 4, "restore_h_A_for_OUTRO")
    outro_caps = (4, 3, 4, 4)
    outro_bars = [
        emit_mel_bar(ch_a[0], outro_caps[0], 4, DEFAULT_TEMP, ROLE_OUTRO),
        emit_mel_bar(ch_a[1], outro_caps[1], 4, DEFAULT_TEMP),
        emit_mel_bar(ch_a[2], outro_caps[2], 4, DEFAULT_TEMP),
        emit_mel_bar(ch_a[3], outro_caps[3], 4, DEFAULT_TEMP),
    ]

    # Detokenize ALL ARAM units!
    chords_a_bin = decode_chords_aram(ch_a)
    chords_b_bin = decode_chords_aram(ch_b)
    chords_c_bin = decode_chords_aram(ch_c)
    arp_cfg_bin = bytes((arp_toks[0] - ARP_STYLE_BASE, arp_toks[1] - ARP_STYLE_BASE, 0))
    bass_a_bin = decode_bass_aram(bass_a, ch_a, vocab)
    bass_b_bin = decode_bass_aram(bass_b, ch_b, vocab)
    bass_c_bin = decode_bass_aram(bass_c, ch_c, vocab)
    drums_fill_bin = decode_drums_1bar(drums_fill, vocab)
    drums_a_bin = decode_drums_4bar(decode_drums_1bar(drums_a, vocab), drums_fill_bin)
    drums_b_bin = decode_drums_4bar(decode_drums_1bar(drums_b, vocab), drums_fill_bin)

    lead_a_bin = b"".join(decode_melody_bar(b, 7) for b in (la0, la1, la2, la3))
    lead_b_bin = b"".join(decode_melody_bar(b, 5) for b in lead_b_bars)
    lead_c_bin = b"".join(decode_melody_bar(b, 5) for b in lead_c_bars)
    lead_lsd_bin = b"".join(decode_melody_bar(b, 4) for b in lsd_bars)
    outro_bin = b"".join(decode_melody_bar(b, cap) for b, cap in zip(outro_bars, outro_caps))

    aram_units: Dict[str, bytes] = {
        "CHORDS_A": chords_a_bin,
        "CHORDS_B": chords_b_bin,
        "CHORDS_C": chords_c_bin,
        "CHORDS_OUTRO": chords_a_bin,
        "ARP_CFG": arp_cfg_bin,
        "BASS_A": bass_a_bin,
        "BASS_B": bass_b_bin,
        "BASS_C": bass_c_bin,
        "BASS_OUTRO": bass_a_bin,
        "DRUMS_A": drums_a_bin,
        "DRUMS_B": drums_b_bin,
        "DRUMS_FILL": drums_fill_bin,
        "LEAD_A": lead_a_bin,
        "LEAD_B": lead_b_bin,
        "LEAD_C": lead_c_bin,
        "LEAD_LSD": lead_lsd_bin,
        "OUTRO": outro_bin,
    }

    assert win_steps[4] <= 66, f"W4 exceeded 66 steps: {win_steps[4]}"
    assert win_steps[2] <= 61, f"W3 exceeded 61 steps: {win_steps[2]}"
    assert win_steps[3] <= 56, f"W3B exceeded 56 steps: {win_steps[3]}"

    return {
        "seed_a": seed_a, "seed_b": seed_b, "seed_c": seed_c,
        "chords_a": ch_a, "chords_b": ch_b, "chords_c": ch_c,
        "win_steps": win_steps,
        "total_steps": sum(win_steps),
        "h_a": h_a, "h_b": h_b, "h_c": h_c,
        "h_a_crc": state_crc16(h_a), "h_b_crc": state_crc16(h_b), "h_c_crc": state_crc16(h_c),
        "rng_after": rng,
        "final_state_crc16": state_crc16(h),
        "decrunch_blips": decrunch_blips,
        "aram_units": aram_units,
        "trace": trace,
    }


# =============================================================================
# Contrasting Mood Scorers: Bright 1994 Arcade Pop (Seed B) vs Dark 2029 Cyber (Seed C)
# =============================================================================


def _mel_stats(mel_bin: bytes, chords: Sequence[int]) -> Dict[str, Any]:
    bars = []
    all_p = []
    in_key = 0
    ch_h = ch_t = 0
    max_same = 1
    cur_same = 1
    prev_p = None
    for b in range(4):
        bn = []
        pcs = CHORD_PCS[chords[b]]
        for r in range(16):
            n = mel_bin[b * 32 + 2 * r]
            if n >= 0x20:
                bn.append((r, n))
                all_p.append(n)
                if (n % 12) in AMIN_HARM_PCS:
                    in_key += 1
                if r in (0, 4, 8, 12):
                    ch_t += 1
                    if (n % 12) in pcs:
                        ch_h += 1
                if prev_p is not None and n == prev_p:
                    cur_same += 1
                    max_same = max(max_same, cur_same)
                else:
                    cur_same = 1
                prev_p = n
        bars.append(bn)
    o0 = {r for r, _ in bars[0]}
    o2 = {r for r, _ in bars[2]}
    r13 = len(o0 & o2) / len(o0 | o2) if (o0 and o2) else 0.0
    return {
        "bars": bars,
        "n_notes": len(all_p),
        "min_bar_notes": min(len(b) for b in bars),
        "beat1": sum(1 for b in bars if any(r <= 2 for r, _ in b)) / 4.0,
        "mean_pitch": sum(all_p) / max(1, len(all_p)),
        "uniq_pitches": len(set(all_p)),
        "span": (max(all_p) - min(all_p)) if all_p else 0,
        "out_of_key": len(all_p) - in_key,
        "chord_lock": ch_h / max(1, ch_t),
        "r13": r13,
        "max_same": max_same,
        "syncop": sum(1 for b in bars for r, _ in b if (r % 4) in (2, 3)) / max(1, len(all_p)),
    }


def score_seed_b_arcade_pop(d: Dict[str, Any]) -> float:
    """Reward BRIGHT, UPBEAT, BOUNCY 90s Major-Key SNES Arcade Pop (F/C/G bright chords, high bouncy hook!)."""
    ch = d["chords"]
    st = _mel_stats(d["lead_bin"], ch)
    if st["out_of_key"] > 0 or st["min_bar_notes"] < 3 or st["max_same"] > 3:
        return -1.0
    # Major chords: F(1), C(2), G(3), G_oct(9), C_oct(11)
    major_set = {1, 2, 3, 9, 11}
    n_major = sum(1 for c in ch if c in major_set)
    starts_major = 1.0 if ch[0] in (1, 2, 3) else 0.0
    diff_from_a = 1.0 if ch != [0, 1, 2, 3] else 0.0
    n_uniq_ch = len(set(ch))
    # Bright high register (mean >= 73 = C#5+), lively bounce (syncopation + 5..8 uniq pitches)
    bright_reg = min(1.0, max(0.0, (st["mean_pitch"] - 68.0) / 10.0))
    return (
        0.22 * starts_major
        + 0.16 * (n_major / 4.0)
        + 0.12 * (1.0 if n_uniq_ch >= 3 else 0.3)
        + 0.10 * diff_from_a
        + 0.14 * bright_reg
        + 0.10 * st["chord_lock"]
        + 0.08 * min(1.0, st["r13"] / 0.65)
        + 0.08 * (1.0 if 5 <= st["uniq_pitches"] <= 8 else 0.4)
        + 0.05 * st["beat1"]
        + 0.05 * min(1.0, st["syncop"] / 0.45)
    )


def score_seed_c_cyber_dark(d: Dict[str, Any]) -> float:
    """Reward DARK, MENACING 2029 Terminator Cyber-Industrial (Am/Dm/Em/E dark minor tension, driving low-mid!)."""
    ch = d["chords"]
    st = _mel_stats(d["lead_bin"], ch)
    if st["out_of_key"] > 0 or st["min_bar_notes"] < 3 or st["max_same"] > 3:
        return -1.0
    # Dark/minor/dominant tension chords: Am(0), Dm(4), Em(5), E(6), Esus4(7), Am_oct(8), Asus4(10)
    dark_set = {0, 4, 5, 6, 7, 8, 10}
    n_dark = sum(1 for c in ch if c in dark_set)
    has_tension = 1.0 if any(c in (4, 5, 6, 7) for c in ch) else 0.0
    starts_dark = 1.0 if ch[0] in (0, 4, 5, 8) else 0.0
    diff_from_a = 1.0 if ch != [0, 1, 2, 3] else 0.0
    n_uniq_ch = len(set(ch))
    # Ominous lower-mid register (mean 64..74, darker than bright Seed B!)
    dark_reg = 1.0 if 63.0 <= st["mean_pitch"] <= 73.0 else 0.45
    return (
        0.22 * (n_dark / 4.0)
        + 0.18 * has_tension
        + 0.12 * starts_dark
        + 0.12 * (1.0 if n_uniq_ch >= 3 else (0.6 if n_uniq_ch == 2 else 0.1))
        + 0.08 * diff_from_a
        + 0.12 * dark_reg
        + 0.10 * st["chord_lock"]
        + 0.08 * min(1.0, st["r13"] / 0.65)
        + 0.08 * (1.0 if 4 <= st["uniq_pitches"] <= 7 else 0.4)
        + 0.05 * st["beat1"]
    )


def score_w4_lsd_and_outro(song: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
    """Score the 4-bar h(alpha) LEAD_LSD and 4-bar OUTRO for musicality, zero out-of-key, and variety."""
    ch_a = song["chords_a"]
    lsd_st = _mel_stats(song["aram_units"]["LEAD_LSD"], ch_a)
    out_st = _mel_stats(song["aram_units"]["OUTRO"], ch_a)
    if lsd_st["out_of_key"] > 0 or out_st["out_of_key"] > 0:
        return -1.0, {"lsd": lsd_st, "outro": out_st}
    if lsd_st["min_bar_notes"] < 3 or out_st["min_bar_notes"] < 3:
        return -1.0, {"lsd": lsd_st, "outro": out_st}

    # Check OUTRO resolution note (last note of bar 3)
    o_last_pc = (out_st["bars"][3][-1][1] % 12) if out_st["bars"][3] else -1
    cad = 1.0 if o_last_pc in (9, 4, 7, 8) else (0.6 if o_last_pc in (0, 11) else 0.2)
    # Check LSD is genuinely trippy/exploratory (good pitch variety & span, NOT repetitive 1-note!)
    lsd_sc = (
        0.30 * lsd_st["chord_lock"]
        + 0.25 * (1.0 if 5 <= lsd_st["uniq_pitches"] <= 9 else 0.45)
        + 0.20 * (1.0 if lsd_st["max_same"] <= 2 else (0.6 if lsd_st["max_same"] == 3 else 0.2))
        + 0.15 * lsd_st["beat1"]
        + 0.10 * (1.0 if lsd_st["span"] >= 9 else 0.5)
    )
    out_sc = (
        0.30 * out_st["chord_lock"]
        + 0.20 * (1.0 if 4 <= out_st["uniq_pitches"] <= 8 else 0.45)
        + 0.20 * (1.0 if out_st["max_same"] <= 2 else (0.6 if out_st["max_same"] == 3 else 0.2))
        + 0.15 * out_st["beat1"]
        + 0.15 * cad
    )
    return round(0.50 * lsd_sc + 0.50 * out_sc, 4), {
        "lsd_sc": round(lsd_sc, 3), "out_sc": round(out_sc, 3),
        "lsd_uniq": lsd_st["uniq_pitches"], "lsd_max_same": lsd_st["max_same"],
        "out_uniq": out_st["uniq_pitches"], "out_max_same": out_st["max_same"],
        "out_cad": cad,
    }


def export_v7_candidate_json(song: Dict[str, Any], vocab: VocabTables, out_path: Path) -> Dict[str, Any]:
    units_out: Dict[str, Any] = {}
    for name, raw in song["aram_units"].items():
        padded = bytearray(raw)
        while len(padded) % 3 != 0:
            padded.append(0)
        units_out[name] = {
            "aram_addr": ARAM_V7_ADDRS[name],
            "aram_addr_hex": f"0x{ARAM_V7_ADDRS[name]:04X}",
            "size_bytes": len(raw),
            "triplets": len(padded) // 3,
            "bytes": list(raw),
            "hex": raw.hex(),
        }
    doc = {
        "format": "WRONG_DECADE_V7_TRIO",
        "spc_abi_version": "1.2",
        "bpm": 150,
        "bars_total": 37.5,
        "duration_sec": 60.0,
        "seed_a": song["seed_a"], "seed_a_hex": f"0x{song['seed_a']:04X}",
        "seed_b": song["seed_b"], "seed_b_hex": f"0x{song['seed_b']:04X}",
        "seed_c": song["seed_c"], "seed_c_hex": f"0x{song['seed_c']:04X}",
        "chords_a_names": [CHORD_NAMES[t] for t in song["chords_a"]],
        "chords_b_names": [CHORD_NAMES[t] for t in song["chords_b"]],
        "chords_c_names": [CHORD_NAMES[t] for t in song["chords_c"]],
        "window_steps": song["win_steps"],
        "total_steps": song["total_steps"],
        "h_snapshots_crc16": {
            "h_A": f"0x{song['h_a_crc']:04X}",
            "h_B": f"0x{song['h_b_crc']:04X}",
            "h_C": f"0x{song['h_c_crc']:04X}",
        },
        "decrunch_blips_midi": song["decrunch_blips"],
        "aram_units": units_out,
        "tracker_preview": {
            "LEAD_A_1975": format_melody_tracker(song["aram_units"]["LEAD_A"]),
            "LEAD_B_1994": format_melody_tracker(song["aram_units"]["LEAD_B"]),
            "LEAD_C_2029": format_melody_tracker(song["aram_units"]["LEAD_C"]),
            "LEAD_LSD_h_alpha": format_melody_tracker(song["aram_units"]["LEAD_LSD"]),
            "OUTRO_ACT5": format_melody_tracker(song["aram_units"]["OUTRO"]),
        },
    }
    out_path.write_text(json.dumps(doc, indent=2) + "\n")
    return doc


def main() -> None:
    t0 = time.time()
    wb = (OUT_DIR / "chiptune_weights.bin").read_bytes()
    vb = (OUT_DIR / "vocab_tables.bin").read_bytes()
    model = ChipModel.unpack(wb)
    vocab = VocabTables.unpack(vb)

    # 1. Verify Seed A = 0x9E4E
    dec_a = compose_decade_a(model, vocab, SEED_A_LOCKED)
    print(f"Seed A (1975): 0x{SEED_A_LOCKED:04X} {[CHORD_NAMES[c] for c in dec_a['chords']]} steps={dec_a['win_steps']} h_A_crc=0x{state_crc16(dec_a['h']):04X}", flush=True)

    # 2. Scan 1,200 independent seeds -> find best BRIGHT 1994 Arcade Pop (Seed B) & DARK 2029 Cyber (Seed C)!
    print("Scanning 1,200 seeds for contrasting Bright 1994 (Seed B) & Dark 2029 (Seed C)...", flush=True)
    b_pool: List[Tuple[float, Dict[str, Any]]] = []
    c_pool: List[Tuple[float, Dict[str, Any]]] = []
    for i in range(1200):
        sd = (0x0105 + i * 53) & 0xFFFF
        if sd in (0, SEED_A_LOCKED):
            continue
        d = compose_fresh_decade(model, vocab, sd, with_drums=True, max_ev=5)
        sb = score_seed_b_arcade_pop(d)
        if sb > 0.70:
            b_pool.append((sb, d))
        sc = score_seed_c_cyber_dark(d)
        if sc > 0.70:
            c_pool.append((sc, d))
        if (i + 1) % 300 == 0:
            print(f"  ...scanned {i+1}/1200 ({time.time()-t0:.1f}s) | bright_B={len(b_pool)} dark_C={len(c_pool)}", flush=True)

    b_pool.sort(key=lambda x: x[0], reverse=True)
    c_pool.sort(key=lambda x: x[0], reverse=True)

    # Deduplicate top-12 B and top-12 C by lead hex
    def top_unique(pool, k=12):
        res, seen = [], set()
        for sc, d in pool:
            sig = d["lead_bin"].hex()
            if sig in seen:
                continue
            seen.add(sig)
            res.append((sc, d))
            if len(res) >= k:
                break
        return res

    top_b = top_unique(b_pool, 12)
    top_c = top_unique(c_pool, 12)
    print("\nTop-6 Bright 1994 Seed B candidates:")
    for sc, d in top_b[:6]:
        print(f"  0x{d['seed']:04X} sc={sc:.3f} {['-'.join(CHORD_NAMES[c] for c in d['chords'])][0]} steps={d['steps']}")
    print("Top-6 Dark 2029 Seed C candidates:")
    for sc, d in top_c[:6]:
        print(f"  0x{d['seed']:04X} sc={sc:.3f} {['-'.join(CHORD_NAMES[c] for c in d['chords'])][0]} steps={d['steps']}")

    # 3. Evaluate all top_b x top_c combinations through FULL bit-exact 5-window h(alpha) LERP + OUTRO!
    print(f"\nEvaluating {len(top_b)} x {len(top_c)} = {len(top_b)*len(top_c)} full v7 Decade Trios (incl. 128-D h(alpha) LEAD_LSD + 4-bar OUTRO)...", flush=True)
    trios: List[Tuple[float, Dict[str, Any], Dict[str, Any]]] = []
    for sb, db in top_b:
        for sc, dc in top_c:
            if db["seed"] == dc["seed"]:
                continue
            song = compose_v7_song(model, vocab, SEED_A_LOCKED, db["seed"], dc["seed"], record_trace=False)
            w4_sc, w4_info = score_w4_lsd_and_outro(song)
            if w4_sc < 0:
                continue
            comb = 0.30 * sb + 0.30 * sc + 0.40 * w4_sc
            trios.append((comb, song, {"sb": round(sb, 3), "sc": round(sc, 3), "w4_sc": w4_sc, **w4_info}))

    trios.sort(key=lambda x: x[0], reverse=True)
    # Pick Top-3 trios with distinct Seed B AND distinct Seed C so all 3 sound unmistakably different!
    finalists: List[Tuple[float, Dict[str, Any], Dict[str, Any]]] = []
    used_b, used_c = set(), set()
    for item in trios:
        _, s, _ = item
        if s["seed_b"] in used_b or s["seed_c"] in used_c:
            continue
        used_b.add(s["seed_b"])
        used_c.add(s["seed_c"])
        finalists.append(item)
        if len(finalists) >= 3:
            break

    assert len(finalists) == 3, f"Found only {len(finalists)} distinct trios"

    # Export Top-3 v7_cand_{0,1,2}.json + v7_golden_vectors.json!
    gv_runs = []
    report = []
    print("\n=== TOP-3 v7 MULTI-DECADE + h(alpha) LERP FINALISTS ===", flush=True)
    for idx, (comb, _, info) in enumerate(finalists):
        # Re-run with record_trace=True for golden vectors!
        s_traced = compose_v7_song(
            model, vocab, SEED_A_LOCKED, finalists[idx][1]["seed_b"], finalists[idx][1]["seed_c"], record_trace=True
        )
        p_json = OUT_DIR / f"v7_cand_{idx}.json"
        export_v7_candidate_json(s_traced, vocab, p_json)

        ch_a_s = "-".join(CHORD_NAMES[c] for c in s_traced["chords_a"])
        ch_b_s = "-".join(CHORD_NAMES[c] for c in s_traced["chords_b"])
        ch_c_s = "-".join(CHORD_NAMES[c] for c in s_traced["chords_c"])
        print(f"\n--- v7 Cand #{idx}: A=0x{s_traced['seed_a']:04X}[{ch_a_s}] | B=0x{s_traced['seed_b']:04X}[{ch_b_s}] | C=0x{s_traced['seed_c']:04X}[{ch_c_s}] ---")
        print(f"    score={comb:.4f} info={info} win_steps={s_traced['win_steps']} (total {s_traced['total_steps']})")
        for tag, key in (("1994 LEAD_B", "LEAD_B"), ("2029 LEAD_C", "LEAD_C"), ("LSD h(a)   ", "LEAD_LSD"), ("ACT5 OUTRO ", "OUTRO")):
            for line in format_melody_tracker(s_traced["aram_units"][key]):
                print(f"    {tag} {line}")

        gv_runs.append({
            "cand_idx": idx,
            "seed_a": s_traced["seed_a"],
            "seed_b": s_traced["seed_b"],
            "seed_c": s_traced["seed_c"],
            "win_steps": s_traced["win_steps"],
            "total_steps": s_traced["total_steps"],
            "h_a_crc16": s_traced["h_a_crc"],
            "h_b_crc16": s_traced["h_b_crc"],
            "h_c_crc16": s_traced["h_c_crc"],
            "rng_after": s_traced["rng_after"],
            "final_state_crc16": s_traced["final_state_crc16"],
            "aram_units_hex": {k: v.hex() for k, v in s_traced["aram_units"].items()},
            "steps": s_traced["trace"],
        })
        report.append({
            "cand_idx": idx,
            "seeds": [f"0x{s_traced['seed_a']:04X}", f"0x{s_traced['seed_b']:04X}", f"0x{s_traced['seed_c']:04X}"],
            "chords": {"1975": ch_a_s, "1994": ch_b_s, "2029": ch_c_s},
            "score": round(comb, 4),
            "metrics": info,
            "win_steps": s_traced["win_steps"],
        })

    gv = {
        "format": "CHIP_v7_MULTI_DECADE_LERP",
        "weights_crc16": struct.unpack_from("<H", wb, 0x1C)[0],
        "vocab_crc16": struct.unpack_from("<H", vb, VOCAB_OFF_CRC)[0],
        "lerp_spec": {
            "lerp_50": "(a + b) >> 1",
            "lerp_75_25": "(3*a + b) >> 2",
            "b24": "lerp_75_25(h_C, h_A) @ T=1",
            "b25": "lerp_50(h_A, h_B) @ T=2",
            "b26": "lerp_50(h_B, h_C) @ T=2",
            "b27": "lerp_75_25(h_A, h_C) @ T=1",
            "outro": "restore h_A @ T=1",
        },
        "runs": gv_runs,
    }
    (OUT_DIR / "v7_golden_vectors.json").write_text(json.dumps(gv, indent=2) + "\n")
    (OUT_DIR / "v7_trio_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nExported v7_cand_{{0,1,2}}.json + v7_golden_vectors.json + v7_trio_report.json in {time.time()-t0:.1f}s!")


if __name__ == "__main__":
    main()
