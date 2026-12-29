#!/usr/bin/env python3
"""CHQ2 Unified 200-Token Polyphonic Chiptune Vocabulary & Music-Theory Helpers.

Shared canonical spec between Python dataset/training (`build_chq2_dataset.py`,
`train_chq2.py`) and browser Web Audio inference (`chq2_engine.js`).

Token layout (VOCAB_SIZE = 200, fits in uint8):
    0..3   : Control (PAD=0, BOS=1, EOS=2, BAR=3)
    4..7   : Styles (KEYGEN=4, NES=5, DEMO=6, CHIP=7)
    8..9   : Modes (MINOR=8 -> A minor, MAJOR=9 -> C major)
   10..15  : Sections (INTRO=10, A=11, AP=12, B=13, BREAK=14, CLIMAX=15)
   16..19  : Track headers (LEAD=16, HARM=17, BASS=18, DRUM=19)
   20..55  : 36 Rich Chords (triads, 7ths, sus2/sus4, secondary dominants, borrowed)
   56..63  : 8 Arp Modes (OFF, TRILL_16, TRILL_8, MEL_UP, MEL_UPDN, OCT_BOUNCE, CHORD_8, SHIMMER)
   64      : REST
   65..124 : 60 Chromatic MIDI Pitches (MIDI 36 C2 .. MIDI 95 B6)
  125..140 : 16 Drum Hit Combinations (S-DSP bitmasks: K, S, CH, OH, CR, TH, TM, TL)
  141..156 : 16 Plain Durations (1..16 sixteenth-note rows, legato)
  157..188 : 32 Expressive Duration+FX Tokens (cut, vib, slide, acc)
  189..192 : 4 Energy Tags (LOW, MID, HIGH, PEAK)
  193..199 : Reserved
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

# =============================================================================
# Token ID Constants
# =============================================================================

VOCAB_SIZE = 200

# Control
PAD = 0
BOS = 1
EOS = 2
BAR = 3

# Styles
STYLE_BASE = 4
STYLE_KEYGEN = 4
STYLE_NES = 5
STYLE_DEMO = 6
STYLE_CHIP = 7
N_STYLES = 4
STYLE_NAMES = ("KEYGEN", "NES", "DEMO", "CHIP")

# Modes (normalized: minor -> A minor, major -> C major)
MODE_BASE = 8
MODE_MINOR = 8
MODE_MAJOR = 9
N_MODES = 2
MODE_NAMES = ("MINOR", "MAJOR")

# Sections
SEC_BASE = 10
SEC_INTRO = 10
SEC_A = 11
SEC_AP = 12
SEC_B = 13
SEC_BREAK = 14
SEC_CLIMAX = 15
N_SECTIONS = 6
SEC_NAMES = ("INTRO", "A", "A'", "B", "BREAK", "CLIMAX")

# Track headers
TRK_BASE = 16
TRK_LEAD = 16
TRK_HARM = 17
TRK_BASS = 18
TRK_DRUM = 19
N_TRACKS = 4
TRK_NAMES = ("LEAD", "HARM", "BASS", "DRUM")

# 36 Rich Chords: (name, arp_root_midi, intervals_tuple, pitch_classes_frozenset)
CHORD_BASE = 20
_NOTE_PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
            "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}


def _chord_def(name: str, root_name: str, arp_root_midi: int, intervals: Tuple[int, ...]) -> Tuple[str, int, Tuple[int, ...], FrozenSet[int]]:
    rpc = _NOTE_PC[root_name]
    pcs = frozenset((rpc + iv) % 12 for iv in intervals)
    return (name, arp_root_midi, intervals, pcs)


CHORD_DEFS: Tuple[Tuple[str, int, Tuple[int, ...], FrozenSet[int]], ...] = (
    # Core A minor / C major diatonic triads (0..6)
    _chord_def("Am",    "A",  57, (0, 3, 7)),
    _chord_def("F",     "F",  53, (0, 4, 7)),
    _chord_def("C",     "C",  48, (0, 4, 7)),
    _chord_def("G",     "G",  55, (0, 4, 7)),
    _chord_def("Dm",    "D",  50, (0, 3, 7)),
    _chord_def("Em",    "E",  52, (0, 3, 7)),
    _chord_def("E",     "E",  52, (0, 4, 7)),
    # 7ths (7..13)
    _chord_def("E7",    "E",  52, (0, 4, 7, 10)),
    _chord_def("Am7",   "A",  57, (0, 3, 7, 10)),
    _chord_def("Fmaj7", "F",  53, (0, 4, 7, 11)),
    _chord_def("Cmaj7", "C",  48, (0, 4, 7, 11)),
    _chord_def("G7",    "G",  55, (0, 4, 7, 10)),
    _chord_def("Dm7",   "D",  50, (0, 3, 7, 10)),
    _chord_def("Em7",   "E",  52, (0, 3, 7, 10)),
    # Sus2 / Sus4 (14..18)
    _chord_def("Asus4", "A",  57, (0, 5, 7)),
    _chord_def("Esus4", "E",  52, (0, 5, 7)),
    _chord_def("Dsus4", "D",  50, (0, 5, 7)),
    _chord_def("Csus2", "C",  48, (0, 2, 7)),
    _chord_def("Gsus4", "G",  55, (0, 5, 7)),
    # Secondary dominants & bright lifts (19..22)
    _chord_def("D",     "D",  50, (0, 4, 7)),
    _chord_def("D7",    "D",  50, (0, 4, 7, 10)),
    _chord_def("A",     "A",  57, (0, 4, 7)),
    _chord_def("A7",    "A",  57, (0, 4, 7, 10)),
    # Borrowed / chromatic chiptune staples (23..31)
    _chord_def("Fm",    "F",  53, (0, 3, 7)),
    _chord_def("Bb",    "Bb", 58, (0, 4, 7)),
    _chord_def("Eb",    "Eb", 51, (0, 4, 7)),
    _chord_def("Ab",    "Ab", 56, (0, 4, 7)),
    _chord_def("Bdim",  "B",  59, (0, 3, 6)),
    _chord_def("G#dim", "G#", 56, (0, 3, 6)),
    _chord_def("F#m",   "F#", 54, (0, 3, 7)),
    _chord_def("Bm",    "B",  59, (0, 3, 7)),
    _chord_def("B7",    "B",  59, (0, 4, 7, 10)),
    # Power / octave chords (32..35)
    _chord_def("C_oct", "C",  48, (0, 12)),
    _chord_def("G_oct", "G",  55, (0, 12)),
    _chord_def("A_oct", "A",  57, (0, 12)),
    _chord_def("D_oct", "D",  50, (0, 12)),
)
N_CHORDS = len(CHORD_DEFS)
assert N_CHORDS == 36
CHORD_NAMES = tuple(c[0] for c in CHORD_DEFS)
CHORD_PCS = tuple(c[3] for c in CHORD_DEFS)
CHORD_ROOT_PCS = tuple(_NOTE_PC[c[0].split("_")[0].rstrip("m7djsua42i#")] if False else (c[1] % 12) for c in CHORD_DEFS)

# 8 Arp modes
ARP_BASE = 56
N_ARP = 8
ARP_NAMES = ("OFF", "TRILL_16", "TRILL_8", "MEL_UP", "MEL_UPDN", "OCT_BOUNCE", "CHORD_8", "SHIMMER")

# Rest
REST = 64

# 60 Shared chromatic MIDI pitches: MIDI 36 (C2) .. MIDI 95 (B6)
PITCH_BASE = 65
N_PITCH = 60
PITCH_MIN_MIDI = 36
PITCH_MAX_MIDI = 95

TRACK_MIDI_RANGE: Dict[str, Tuple[int, int]] = {
    "lead": (55, 95),  # PITCH_BASE+19 .. PITCH_BASE+59
    "harm": (48, 88),  # PITCH_BASE+12 .. PITCH_BASE+52
    "bass": (36, 67),  # PITCH_BASE+0  .. PITCH_BASE+31
}
TRACK_TOK_RANGE: Dict[str, Tuple[int, int]] = {
    k: (PITCH_BASE + (lo - PITCH_MIN_MIDI), PITCH_BASE + (hi - PITCH_MIN_MIDI))
    for k, (lo, hi) in TRACK_MIDI_RANGE.items()
}

# 16 Drum Hit Combinations (S-DSP bitmasks)
DRUM_K = 1
DRUM_S = 2
DRUM_CH = 4
DRUM_OH = 8
DRUM_CR = 16
DRUM_TH = 32
DRUM_TM = 64
DRUM_TL = 128

DRUM_BASE = 125
DRUM_MASKS: Tuple[int, ...] = (
    DRUM_K,
    DRUM_S,
    DRUM_CH,
    DRUM_OH,
    DRUM_CR,
    DRUM_K | DRUM_CH,
    DRUM_S | DRUM_CH,
    DRUM_K | DRUM_OH,
    DRUM_S | DRUM_OH,
    DRUM_K | DRUM_CR,
    DRUM_S | DRUM_CR,
    DRUM_K | DRUM_S,
    DRUM_TH,
    DRUM_TM,
    DRUM_TL,
    DRUM_K | DRUM_TL,
)
N_DRUM = len(DRUM_MASKS)
assert N_DRUM == 16
DRUM_MASK_TO_ID: Dict[int, int] = {m: i for i, m in enumerate(DRUM_MASKS)}

# 16 Plain durations (1..16 sixteenth-note rows, legato)
DUR_BASE = 141
N_DUR = 16  # tok = DUR_BASE + (dur - 1)

# 32 Expressive Duration+FX tokens (157..188)
DUR_FX_BASE = 157
FX_DEFS: Tuple[Tuple[str, Tuple[int, ...]], ...] = (
    ("cut",   (1, 2, 3, 4, 5, 6, 7, 8)),      # 157..164
    ("vib",   (2, 3, 4, 6, 8, 10, 12, 16)),   # 165..172
    ("slide", (1, 2, 3, 4, 6, 8, 12, 16)),    # 173..180
    ("acc",   (1, 2, 3, 4, 6, 8, 12, 16)),    # 181..188
)
DUR_FX_TABLE: List[Tuple[int, str]] = []
FX_LOOKUP: Dict[Tuple[str, int], int] = {}
for _fx_name, _durs in FX_DEFS:
    for _d in _durs:
        _tok = DUR_FX_BASE + len(DUR_FX_TABLE)
        DUR_FX_TABLE.append((_d, _fx_name))
        FX_LOOKUP[(_fx_name, _d)] = _tok
N_DUR_FX = len(DUR_FX_TABLE)
assert N_DUR_FX == 32

# Energy tags (189..192)
ENERGY_BASE = 189
N_ENERGY = 4
ENERGY_NAMES = ("LOW", "MID", "HIGH", "PEAK")

# Combined duration range helper
ALL_DUR_MIN = DUR_BASE
ALL_DUR_MAX = DUR_FX_BASE + N_DUR_FX - 1  # 188


# =============================================================================
# Token Helpers
# =============================================================================

def is_dur_tok(tok: int) -> bool:
    return ALL_DUR_MIN <= tok <= ALL_DUR_MAX


def decode_dur_tok(tok: int) -> Tuple[int, str]:
    if DUR_BASE <= tok < DUR_BASE + N_DUR:
        return (tok - DUR_BASE + 1, "legato")
    if DUR_FX_BASE <= tok < DUR_FX_BASE + N_DUR_FX:
        return DUR_FX_TABLE[tok - DUR_FX_BASE]
    raise ValueError(f"Not a duration token: {tok}")


def encode_dur_tok(dur: int, fx: str = "legato") -> int:
    d = max(1, min(16, int(dur)))
    if fx != "legato":
        # Pick exact or closest duration for this FX class
        if (fx, d) in FX_LOOKUP:
            return FX_LOOKUP[(fx, d)]
        for name, durs in FX_DEFS:
            if name == fx:
                closest = min(durs, key=lambda x: abs(x - d))
                if abs(closest - d) <= 1 or d >= 10:
                    return FX_LOOKUP[(fx, closest)]
                break
    return DUR_BASE + (d - 1)


def fold_midi_to_track(midi: int, kind: str) -> int:
    lo, hi = TRACK_MIDI_RANGE[kind]
    m = int(midi)
    while m < lo:
        m += 12
    while m > hi:
        m -= 12
    return max(lo, min(hi, m))


def nearest_drum_tok(mask: int) -> int:
    """Map an arbitrary S-DSP drum bitmask to the closest of the 16 drum tokens."""
    if mask in DRUM_MASK_TO_ID:
        return DRUM_BASE + DRUM_MASK_TO_ID[mask]
    best_i = 0
    best_sc = -999.0
    for i, cand in enumerate(DRUM_MASKS):
        sc = 0.0
        for bit, w in ((DRUM_K, 4.0), (DRUM_S, 4.0), (DRUM_CR, 2.5), (DRUM_OH, 1.8),
                       (DRUM_CH, 1.5), (DRUM_TH, 1.4), (DRUM_TM, 1.4), (DRUM_TL, 1.4)):
            if (mask & bit) and (cand & bit):
                sc += w
            elif (mask & bit) != (cand & bit):
                sc -= w * 0.65
        if sc > best_sc:
            best_sc = sc
            best_i = i
    return DRUM_BASE + best_i


def encode_track_events(rows_16: Sequence[Tuple[int, str]], kind: str) -> List[int]:
    """Encode 16 sixteenth-note rows into (event_tok, dur_tok) pairs summing to exact length 16.

    For melodic tracks (`lead`, `harm`, `bass`):
        Each row is `(val, fx)` where:
            val == 0  -> hold/continue previous event
            val == -1 -> rest
            val > 0   -> note-on MIDI pitch
    For `drum`:
        Each row is `(mask, _)` where:
            mask == 0 -> rest / no hit
            mask > 0  -> drum hit bitmask
    """
    assert len(rows_16) == 16, f"Expected 16 rows, got {len(rows_16)}"
    toks: List[int] = []

    if kind == "drum":
        r = 0
        while r < 16:
            mask = int(rows_16[r][0])
            ev_tok = REST if mask == 0 else nearest_drum_tok(mask)
            d = 1
            while r + d < 16 and int(rows_16[r + d][0]) == 0:
                d += 1
            toks.append(ev_tok)
            toks.append(DUR_BASE + (d - 1))
            r += d
        return toks

    # Melodic tracks: lead / harm / bass
    # Normalize leading holds to rest
    events: List[Tuple[int, int, str]] = []  # (ev_tok, start_row, fx)
    r = 0
    while r < 16:
        val, fx = int(rows_16[r][0]), rows_16[r][1] or "legato"
        if val == 0:
            if not events:
                events.append((REST, r, "legato"))
            r += 1
            continue
        elif val < 0:
            ev_tok = REST
            fx = "legato"
        else:
            midi = fold_midi_to_track(val, kind)
            ev_tok = PITCH_BASE + (midi - PITCH_MIN_MIDI)
        # Merge consecutive rests
        if ev_tok == REST and events and events[-1][0] == REST:
            r += 1
            continue
        events.append((ev_tok, r, fx))
        r += 1

    if not events:
        return [REST, DUR_BASE + 15]

    for i, (ev_tok, st, fx) in enumerate(events):
        en = events[i + 1][1] if i + 1 < len(events) else 16
        dur = en - st
        if ev_tok == REST:
            fx = "legato"
        # Use exact matching FX duration when possible, else plain legato dur
        if fx != "legato" and (fx, dur) in FX_LOOKUP:
            dt = FX_LOOKUP[(fx, dur)]
        elif fx != "legato":
            # Map only if close (within 1 row) so duration stays exact
            dt = DUR_BASE + (dur - 1)
            for name, durs in FX_DEFS:
                if name == fx:
                    closest = min(durs, key=lambda x: abs(x - dur))
                    if abs(closest - dur) == 0:
                        dt = FX_LOOKUP[(fx, closest)]
                    break
        else:
            dt = DUR_BASE + (dur - 1)
        toks.append(ev_tok)
        toks.append(dt)

    return toks


def decode_track_events(tokens: Sequence[int], kind: str) -> List[Tuple[int, str]]:
    """Decode (event_tok, dur_tok) token sequence back into exact 16-row representation."""
    assert len(tokens) % 2 == 0, f"Track tokens must be even length, got {len(tokens)}"
    rows: List[Tuple[int, str]] = []
    for i in range(0, len(tokens), 2):
        ev, dt = int(tokens[i]), int(tokens[i + 1])
        dur, fx = decode_dur_tok(dt)
        if kind == "drum":
            if ev == REST:
                val = 0
            elif DRUM_BASE <= ev < DRUM_BASE + N_DRUM:
                val = DRUM_MASKS[ev - DRUM_BASE]
            else:
                raise ValueError(f"Invalid drum token {ev}")
            rows.append((val, "legato"))
            for _ in range(dur - 1):
                rows.append((0, "legato"))
        else:
            lo_t, hi_t = TRACK_TOK_RANGE[kind]
            if ev == REST:
                val = -1
            elif lo_t <= ev <= hi_t:
                val = PITCH_MIN_MIDI + (ev - PITCH_BASE)
            else:
                raise ValueError(f"Invalid {kind} pitch token {ev} (valid {lo_t}..{hi_t})")
            rows.append((val, fx))
            for _ in range(dur - 1):
                rows.append((0 if val > 0 else -1, "legato"))
    if len(rows) != 16:
        raise ValueError(f"Decoded {kind} track has {len(rows)} rows (expected 16)")
    return rows


# =============================================================================
# Krumhansl-Schmuckler Key Detection & 36-Chord Inference
# =============================================================================

# Krumhansl-Schmuckler tonal hierarchy profiles (index 0 = tonic)
_KS_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_KS_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
_C_MAJOR_PCS = frozenset((0, 2, 4, 5, 7, 9, 11))
_A_MINOR_PCS = frozenset((9, 11, 0, 2, 4, 5, 7, 8))  # includes harmonic G#


def _pearson(a: Sequence[float], b: Sequence[float]) -> float:
    ma = sum(a) / len(a)
    mb = sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = math.sqrt(sum((x - ma) ** 2 for x in a))
    db = math.sqrt(sum((y - mb) ** 2 for y in b))
    if da <= 1e-9 or db <= 1e-9:
        return 0.0
    return num / (da * db)


def detect_key_and_mode(pc_hist: Sequence[float]) -> Tuple[int, bool, float]:
    """Detect best key & mode from 12-bin pitch-class histogram.

    Returns (semitone_shift, is_minor, in_key_ratio):
      - Minor keys normalize to A minor (tonic PC 9)
      - Major keys normalize to C major (tonic PC 0)
    """
    total = sum(pc_hist)
    if total <= 1e-9:
        return (0, True, 0.0)

    best_score = -999.0
    best_tonic = 9
    best_minor = True

    for tonic in range(12):
        rot = [pc_hist[(tonic + i) % 12] for i in range(12)]
        sc_maj = _pearson(rot, _KS_MAJOR)
        sc_min = _pearson(rot, _KS_MINOR)
        if sc_maj > best_score:
            best_score = sc_maj
            best_tonic = tonic
            best_minor = False
        if sc_min > best_score:
            best_score = sc_min
            best_tonic = tonic
            best_minor = True

    target_tonic = 9 if best_minor else 0
    shift = target_tonic - best_tonic
    # Wrap to shortest transposition (-5..+6)
    while shift > 6:
        shift -= 12
    while shift < -5:
        shift += 12

    scale_pcs = _A_MINOR_PCS if best_minor else _C_MAJOR_PCS
    in_key = sum(pc_hist[pc] for pc in range(12) if ((pc + shift) % 12) in scale_pcs) / total
    return (shift, best_minor, in_key)


def infer_chord_36(
    bass_pcs: Sequence[int],
    harm_pcs: Sequence[int],
    lead_pcs: Sequence[int],
    arp_pcs: Sequence[int],
    is_minor: bool,
) -> int:
    """Infer best chord index 0..35 from weighted bar pitch classes."""
    all_pcs = set(bass_pcs) | set(harm_pcs) | set(lead_pcs) | set(arp_pcs)
    accomp_pcs = set(bass_pcs) | set(harm_pcs) | set(arp_pcs)
    if not all_pcs:
        return 0 if is_minor else 2  # Am or C

    best_c = 0 if is_minor else 2
    best_sc = -1e9
    diatonic_set = _A_MINOR_PCS if is_minor else _C_MAJOR_PCS

    for cid, (name, arp_root, ivs, pcs) in enumerate(CHORD_DEFS):
        rpc = arp_root % 12
        sc = 0.0
        # Bass anchors the chord root heavily
        for idx, bp in enumerate(bass_pcs):
            w = 4.2 if idx == 0 else 1.6
            if bp == rpc:
                sc += w
            elif bp in pcs:
                sc += w * 0.45
            else:
                sc -= w * 0.55
        # Arp notes are very pure chord tones
        for ap in arp_pcs:
            sc += 2.4 if ap in pcs else -1.0
        # Harmony voice defines thirds/sevenths
        for hp in harm_pcs:
            sc += 1.5 if hp in pcs else -0.6
        # Lead notes (allow passing tones softly)
        for lp in lead_pcs:
            if lp in pcs:
                sc += 0.85
            elif lp in diatonic_set:
                sc -= 0.15
            else:
                sc -= 0.85

        # Strong triad prior: only pick 7ths/sus/borrowed when accompaniment supports it!
        if cid <= 6:
            sc += 1.45
        elif cid <= 13:  # 7ths: require matching 4th tone in accompaniment
            if len(pcs & accomp_pcs) >= 4:
                sc += 0.35
            else:
                sc -= 1.25
        elif cid <= 18:  # sus chords: require matching sus tone in accompaniment
            if len(pcs & accomp_pcs) >= 3:
                sc += 0.10
            else:
                sc -= 1.40
        elif cid >= 32:  # power/octave chords only if accompaniment really is 1-2 PCs
            if len(accomp_pcs) <= 2:
                sc += 0.10
            else:
                sc -= 1.40
        else:
            # Secondary dom / borrowed chromatic chord: reward non-diatonic hits in accomp_pcs
            non_dia_hits = sum(1 for p in (pcs & accomp_pcs) if p not in diatonic_set)
            sc += non_dia_hits * 1.25 - 0.55

        if sc > best_sc:
            best_sc = sc
            best_c = cid
    return best_c


def export_vocab_json() -> Dict[str, Any]:
    return {
        "vocab_size": VOCAB_SIZE,
        "pad": PAD,
        "bos": BOS,
        "eos": EOS,
        "bar": BAR,
        "style_base": STYLE_BASE,
        "style_names": list(STYLE_NAMES),
        "mode_base": MODE_BASE,
        "mode_names": list(MODE_NAMES),
        "sec_base": SEC_BASE,
        "sec_names": list(SEC_NAMES),
        "trk_base": TRK_BASE,
        "trk_lead": TRK_LEAD,
        "trk_harm": TRK_HARM,
        "trk_bass": TRK_BASS,
        "trk_drum": TRK_DRUM,
        "chord_base": CHORD_BASE,
        "chords": [
            {"name": n, "rootMidi": r, "intervals": list(ivs)}
            for (n, r, ivs, _) in CHORD_DEFS
        ],
        "arp_base": ARP_BASE,
        "arp_names": list(ARP_NAMES),
        "rest": REST,
        "pitch_base": PITCH_BASE,
        "pitch_min_midi": PITCH_MIN_MIDI,
        "pitch_max_midi": PITCH_MAX_MIDI,
        "track_midi_range": {k: list(v) for k, v in TRACK_MIDI_RANGE.items()},
        "drum_base": DRUM_BASE,
        "drum_masks": list(DRUM_MASKS),
        "dur_base": DUR_BASE,
        "n_dur": N_DUR,
        "dur_fx_base": DUR_FX_BASE,
        "dur_fx_table": [{"dur": d, "fx": f} for d, f in DUR_FX_TABLE],
        "energy_base": ENERGY_BASE,
        "energy_names": list(ENERGY_NAMES),
    }


def _self_test() -> None:
    # 1. Lead round-trip with rests, legato, cut, vib, slide, acc
    lead = [
        (69, "legato"), (0, ""), (72, "vib"), (0, ""),
        (0, ""), (0, ""), (76, "cut"), (0, ""),
        (-1, ""), (0, ""), (79, "slide"), (0, ""),
        (76, "acc"), (0, ""), (74, "legato"), (0, ""),
    ]
    toks = encode_track_events(lead, "lead")
    dec = decode_track_events(toks, "lead")
    assert len(dec) == 16 and dec[0][0] == 69 and dec[2] == (72, "vib") and dec[6] == (76, "cut")
    assert dec[8][0] == -1 and dec[10] == (79, "slide") and dec[12] == (76, "acc")

    # 2. Harmony round-trip
    harm = [(60, "legato")] + [(0, "")] * 7 + [(64, "vib")] + [(0, "")] * 7
    h_toks = encode_track_events(harm, "harm")
    h_dec = decode_track_events(h_toks, "harm")
    assert h_dec[0][0] == 60 and h_dec[8] == (64, "vib")

    # 3. Bass round-trip (auto-folding octave)
    bass = [(45, "acc"), (0, ""), (57, "cut"), (0, ""), (45, "legato"), (0, ""), (48, "legato"), (0, "")] * 2
    b_toks = encode_track_events(bass, "bass")
    b_dec = decode_track_events(b_toks, "bass")
    assert len(b_dec) == 16 and b_dec[0][0] == 45 and b_dec[2][0] == 57

    # 4. Drum round-trip
    drums = [(DRUM_K | DRUM_CH, "")] + [(0, "")] + [(DRUM_CH, "")] + [(0, "")] + \
            [(DRUM_S | DRUM_CH, "")] + [(0, "")] + [(DRUM_OH, "")] + [(0, "")] + \
            [(DRUM_K, "")] + [(0, "")] + [(DRUM_CH, "")] + [(0, "")] + \
            [(DRUM_S | DRUM_CR, "")] + [(0, "")] + [(DRUM_TL, "")] + [(DRUM_K, "")]
    d_toks = encode_track_events(drums, "drum")
    d_dec = decode_track_events(d_toks, "drum")
    assert [r[0] for r in d_dec] == [r[0] for r in drums]

    # 5. Key detection & chord inference
    amin_hist = [0.0] * 12
    for pc, w in ((9, 10), (0, 7), (4, 8), (5, 4), (7, 5), (2, 4), (11, 3)):
        amin_hist[pc] = w
    sh, is_min, ink = detect_key_and_mode(amin_hist)
    assert sh == 0 and is_min and ink > 0.99, (sh, is_min, ink)

    cmaj_hist = [0.0] * 12
    for pc, w in ((0, 12), (4, 8), (7, 9), (5, 6), (2, 4), (9, 4), (11, 3)):
        cmaj_hist[(pc + 3) % 12] = w  # Eb major -> shift should be -3
    sh2, is_min2, ink2 = detect_key_and_mode(cmaj_hist)
    assert sh2 == -3 and not is_min2 and ink2 > 0.99, (sh2, is_min2, ink2)

    assert CHORD_NAMES[infer_chord_36([9], [0, 4], [9, 0], [9, 0, 4], True)] == "Am"
    assert CHORD_NAMES[infer_chord_36([4], [8, 11, 2], [4], [4, 8, 11], True)] in ("E7", "E")
    assert CHORD_NAMES[infer_chord_36([5], [8, 0], [0], [], False)] == "Fm"

    # 6. Check all vocab IDs fit in 0..199
    assert ENERGY_BASE + N_ENERGY <= VOCAB_SIZE
    print(f"[PASS] chq2_vocab self-test OK! VOCAB_SIZE={VOCAB_SIZE}, N_CHORDS={N_CHORDS}, "
          f"N_PITCH={N_PITCH}, N_DRUM={N_DRUM}, N_DUR={N_DUR}, N_DUR_FX={N_DUR_FX}")


if __name__ == "__main__":
    _self_test()
