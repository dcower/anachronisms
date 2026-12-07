"""Music-Theory-Grounded 4-Track SNES Polyphonic Corpus Generator (SMUS v1).

Generates coherent 8-bar multi-phrase SNES compositions across all 8 musical
styles (OVERWORLD, BOSS, WATER, STARLIGHT, DUNGEON, FOREST, CYBER, VICTORY),
PLUS smooth mid-piece style-transition pieces covering all 56 ordered style
pairs so live style switching modulates cleanly without resetting MinGRU state.

Each 8-bar piece follows real 16-bit game-music craft (Uematsu / Kondo /
Mitsuda / Wise):
  - Chord-first 4-bar progressions (A -> A' -> B -> Turnaround/Fill) with
    contrasting second 4-bar B-sections so music never stagnates.
  - Motific call-and-response Lead melodies with strong-beat chord anchors,
    stepwise voice-leading, expressive leaps with resolution, breathing rests,
    and rhythmic phrasing.
  - Style-authentic groove-locked Basslines (walking, octave-bounce, pedal
    gallop, sustained sub, pizzicato, marching tuba).
  - Curated 3-voice Chord/Arp textures, dynamic phrase arcs, and authentic
    Bar-4 drum fills launching into Bar-5 cymbal crashes.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ref_music import (
    ARP_BASE,
    ARP_ID,
    BASS_HOLD,
    BASS_MIDI_MIN,
    BASS_N_NOTES,
    BASS_NOTE_BASE,
    BASS_REST,
    CHORD_BASE,
    CHORD_ID,
    CHORD_NOTES,
    DRUM_BASE,
    DRUM_ID,
    DYN_BASE,
    LEAD_HOLD,
    LEAD_MIDI_MIN,
    LEAD_N_NOTES,
    LEAD_NOTE_BASE,
    LEAD_REST,
    N_STYLES,
    STYLE_ID,
    STYLE_NAMES,
    STYLE_SPECS,
    TOKENS_PER_BAR,
    evaluate_stream,
)

C = CHORD_ID
A = ARP_ID
D = DRUM_ID

BASS_MIDI_MAX = BASS_MIDI_MIN + BASS_N_NOTES - 1  # 53 (F3)
LEAD_MIDI_MAX = LEAD_MIDI_MIN + LEAD_N_NOTES - 1  # 84 (C6)

# =============================================================================
# Per-Style Musical DNA: Progressions, Arps, Rhythms, Bass & Drum Grooves
# Each 4-bar progression entry is a tuple of 4 (chord_h1, chord_h2) pairs.
# =============================================================================

STYLE_PROGRESSIONS: Dict[int, List[Tuple[Tuple[int, int], ...]]] = {
    # 0: OVERWORLD (C Major heroic adventure)
    0: [
        ((C["C"], C["C"]), (C["G"], C["G"]), (C["Am"], C["Am"]), (C["F"], C["G"])),
        ((C["C"], C["C"]), (C["Em"], C["Em"]), (C["F"], C["F"]), (C["G"], C["G"])),
        ((C["Am"], C["Am"]), (C["F"], C["F"]), (C["C"], C["C"]), (C["G"], C["G"])),
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Em"], C["Em"]), (C["Am"], C["G"])),  # Royal Road!
        ((C["C"], C["G"]), (C["Am"], C["Em"]), (C["F"], C["C"]), (C["Dm"], C["G"])),
        ((C["C"], C["C"]), (C["F"], C["F"]), (C["Dm"], C["Dm"]), (C["G"], C["G"])),
        ((C["F"], C["G"]), (C["C"], C["Am"]), (C["Dm"], C["G"]), (C["C"], C["G"])),
        ((C["C"], C["C"]), (C["Bb"], C["Bb"]), (C["F"], C["F"]), (C["G"], C["G"])),  # Heroic Mixolydian lift
    ],
    # 1: BOSS (A Minor / Phrygian / Harmonic Minor relentless battle)
    1: [
        ((C["Am"], C["Am"]), (C["G"], C["G"]), (C["F"], C["F"]), (C["E"], C["E"])),     # Andalusian!
        ((C["Am"], C["Am"]), (C["Bb"], C["Bb"]), (C["Am"], C["Am"]), (C["E"], C["E"])), # Phrygian menace
        ((C["Am"], C["Am"]), (C["F"], C["F"]), (C["Dm"], C["Dm"]), (C["Esus4"], C["E"])),
        ((C["Am"], C["G"]), (C["F"], C["E"]), (C["Dm"], C["Am"]), (C["Bb"], C["E"])),
        ((C["Am"], C["Am"]), (C["G"], C["F"]), (C["Bdim"], C["Bdim"]), (C["Esus4"], C["E"])),
        ((C["Dm"], C["Dm"]), (C["Am"], C["Am"]), (C["Bb"], C["F"]), (C["E"], C["E"])),
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Am"], C["G"]), (C["F"], C["E"])),
    ],
    # 2: WATER (D Dorian serene aquatic ambience)
    2: [
        ((C["Dm"], C["Dm"]), (C["C"], C["C"]), (C["G"], C["G"]), (C["Dm"], C["Dm"])),
        ((C["Dm"], C["Dm"]), (C["F"], C["F"]), (C["C"], C["C"]), (C["G"], C["G"])),
        ((C["Dm"], C["Dm"]), (C["Am"], C["Am"]), (C["G"], C["G"]), (C["C"], C["Am"])),
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Am"], C["Am"]), (C["Dm"], C["C"])),
        ((C["Dm"], C["C"]), (C["G"], C["G"]), (C["F"], C["Em"]), (C["Dm"], C["Am"])),
        ((C["C"], C["C"]), (C["G"], C["G"]), (C["Dm"], C["Dm"]), (C["F"], C["G"])),
        ((C["Dm"], C["Dm"]), (C["G"], C["G"]), (C["F"], C["F"]), (C["C"], C["G"])),
    ],
    # 3: STARLIGHT (F Lydian celestial wonder)
    3: [
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Am"], C["Am"]), (C["C"], C["G"])),
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Em"], C["Em"]), (C["Am"], C["G"])),
        ((C["F"], C["F"]), (C["Em"], C["Em"]), (C["Dm"], C["Dm"]), (C["C"], C["G"])),
        ((C["F"], C["F"]), (C["C"], C["C"]), (C["G"], C["G"]), (C["Am"], C["Em"])),
        ((C["F"], C["G"]), (C["Am"], C["G"]), (C["F"], C["Em"]), (C["Dm"], C["G"])),
        ((C["Am"], C["Am"]), (C["G"], C["G"]), (C["F"], C["F"]), (C["G"], C["C"])),
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["F"], C["G"]), (C["C"], C["C"])),
    ],
    # 4: DUNGEON (A Harmonic Minor / Dark gothic chromatic)
    4: [
        ((C["Am"], C["Am"]), (C["Fm"], C["Fm"]), (C["Am"], C["Am"]), (C["E"], C["E"])),
        ((C["Am"], C["Am"]), (C["Bdim"], C["Bdim"]), (C["E"], C["E"]), (C["Am"], C["E"])),
        ((C["Am"], C["Am"]), (C["Dm"], C["Dm"]), (C["Fm"], C["Fm"]), (C["E"], C["E"])),
        ((C["Am"], C["Am"]), (C["Bb"], C["Bb"]), (C["Bdim"], C["E"]), (C["Am"], C["Am"])),
        ((C["Cm"], C["Cm"]), (C["Ab"], C["Ab"]), (C["Fm"], C["Fm"]), (C["G"], C["G"])),
        ((C["Am"], C["Dm"]), (C["Fm"], C["E"]), (C["Am"], C["Bb"]), (C["Bdim"], C["E"])),
        ((C["Dm"], C["Dm"]), (C["Fm"], C["Fm"]), (C["Am"], C["Bdim"]), (C["E"], C["E"])),
    ],
    # 5: FOREST (G Major playful pastoral adventure)
    5: [
        ((C["G"], C["G"]), (C["D"], C["D"]), (C["Em"], C["Em"]), (C["C"], C["D"])),
        ((C["G"], C["G"]), (C["Bm"], C["Bm"]), (C["C"], C["C"]), (C["D"], C["D"])),
        ((C["Em"], C["Em"]), (C["C"], C["C"]), (C["G"], C["G"]), (C["D"], C["D"])),
        ((C["G"], C["G"]), (C["C"], C["C"]), (C["Am"], C["Am"]), (C["D"], C["D"])),
        ((C["C"], C["C"]), (C["D"], C["D"]), (C["Bm"], C["Bm"]), (C["Em"], C["D"])),  # Royal Road in G!
        ((C["G"], C["D"]), (C["Em"], C["Bm"]), (C["C"], C["G"]), (C["Am"], C["D"])),
        ((C["C"], C["G"]), (C["Am"], C["D"]), (C["G"], C["Em"]), (C["C"], C["D"])),
    ],
    # 6: CYBER (E Minor neon synthwave action)
    6: [
        ((C["Em"], C["Em"]), (C["C"], C["C"]), (C["D"], C["D"]), (C["Em"], C["Em"])),
        ((C["Em"], C["Em"]), (C["D"], C["D"]), (C["C"], C["C"]), (C["Bm"], C["D"])),
        ((C["Em"], C["Em"]), (C["G"], C["G"]), (C["D"], C["D"]), (C["C"], C["D"])),
        ((C["Em"], C["D"]), (C["C"], C["Bm"]), (C["Am"], C["C"]), (C["D"], C["Esus4"])),
        ((C["C"], C["C"]), (C["D"], C["D"]), (C["Em"], C["Em"]), (C["G"], C["D"])),
        ((C["Em"], C["Em"]), (C["Am"], C["Am"]), (C["C"], C["D"]), (C["Em"], C["D"])),
        ((C["Em"], C["G"]), (C["D"], C["C"]), (C["Am"], C["Bm"]), (C["C"], C["D"])),
    ],
    # 7: VICTORY (C Major + heroic Ab-Bb-C fanfare)
    7: [
        ((C["C"], C["C"]), (C["G"], C["G"]), (C["Am"], C["Am"]), (C["F"], C["G"])),
        ((C["C"], C["C"]), (C["F"], C["F"]), (C["G"], C["G"]), (C["C"], C["G"])),
        ((C["Ab"], C["Ab"]), (C["Bb"], C["Bb"]), (C["C"], C["C"]), (C["C"], C["G"])),  # Mario/FF Triumph!
        ((C["F"], C["F"]), (C["G"], C["G"]), (C["Ab"], C["Bb"]), (C["C"], C["C"])),
        ((C["C"], C["G"]), (C["F"], C["G"]), (C["Am"], C["F"]), (C["Bb"], C["G"])),
        ((C["C"], C["C"]), (C["D"], C["D"]), (C["F"], C["G"]), (C["C"], C["C"])),
        ((C["F"], C["G"]), (C["C"], C["C"]), (C["Ab"], C["Bb"]), (C["C"], C["G"])),
    ],
}

STYLE_ARPS: Dict[int, List[int]] = {
    0: [A["PULSE_OFF"], A["ARP_UP"], A["STACCATO"], A["SHIMMER"]],
    1: [A["GALLOP"], A["STACCATO"], A["ARP_UP"]],
    2: [A["ARP_UPDOWN"], A["PAD_HOLD"], A["SWAY"], A["SHIMMER"]],
    3: [A["ARP_UP"], A["ARP_UPDOWN"], A["SHIMMER"], A["PAD_HOLD"]],
    4: [A["PAD_HOLD"], A["ARP_UP"], A["SWAY"], A["GALLOP"]],
    5: [A["SWAY"], A["ARP_UP"], A["PULSE_OFF"], A["STACCATO"]],
    6: [A["GALLOP"], A["STACCATO"], A["ARP_UPDOWN"], A["PULSE_OFF"]],
    7: [A["PULSE_OFF"], A["SHIMMER"], A["ARP_UP"], A["STACCATO"]],
}

# Lead 8-step rhythmic skeletons: 'N'=note attack, 'H'=hold, 'R'=rest
STYLE_LEAD_RHYTHMS: Dict[int, List[str]] = {
    0: ["NHNNNHNH", "NNNHNNNH", "NHNNNHHR", "NHNHNNNH", "NNHNNHNH", "NHHNNHNH"],  # Overworld catchy
    1: ["NNNNNHNN", "NNHNNNNN", "NNNNNNNH", "NHNNNNNH", "NNNHNNNN", "NNNNHNNN"],  # Boss aggressive
    2: ["NHHHNHNH", "NHHNNHHH", "NHHNHRNH", "NHHHNNHH", "NHNHHHHR", "NHHNHHHH"],  # Water serene
    3: ["NHHNNHNH", "NHHHNHHH", "NHNNHHNH", "NHHNHRNH", "NNHHNHHH", "NHNHNHHH"],  # Starlight lyrical
    4: ["NHHHNNNH", "NHNNHHNH", "NHNHNHHR", "NNHHNHNH", "NHHHNHNN", "NHHNNHHR"],  # Dungeon dramatic
    5: ["NNHNNHNR", "NHNNNHNR", "NNNHNNHR", "NHNHNNNR", "NNHNHNNH", "NHNNNHNH"],  # Forest playful
    6: ["NNNNHNNH", "NNHNNHNN", "NHNNNNNH", "NNNHNNNH", "NNNNNHNR", "NNHNNNNH"],  # Cyber energetic
    7: ["NHNNNHHH", "NNNHNHHH", "NHNHNNNH", "NHHNNNHN", "NHNNNHNH", "NNHNNHHH"],  # Victory fanfare
}

# Preferred melodic pitch ranges (MIDI) per style
STYLE_LEAD_RANGE: Dict[int, Tuple[int, int]] = {
    0: (64, 81),  # E4..A5
    1: (64, 81),  # E4..A5
    2: (62, 79),  # D4..G5
    3: (65, 84),  # F4..C6 (celestial high register!)
    4: (60, 77),  # C4..F5 (dark lower register)
    5: (62, 79),  # D4..G5
    6: (64, 83),  # E4..B5
    7: (64, 84),  # E4..C6 (soaring brass!)
}

# Drum 4-beat grooves per style: (normal_grooves, bar4_fill_grooves)
STYLE_DRUMS: Dict[int, Tuple[List[Tuple[int, int, int, int]], List[Tuple[int, int, int, int]]]] = {
    0: (
        [
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_HAT_SYNC"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]),
        ],
        [
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_TOM"]),
        ],
    ),
    1: (
        [
            (D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]),
            (D["D_KICK_DBL"], D["D_SNARE_TOM"], D["D_KICK_DBL"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_TOM"]),
        ],
        [
            (D["D_KICK_DBL"], D["D_SNARE_TOM"], D["D_TOM_ROLL"], D["D_TOM_ROLL"]),
            (D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
        ],
    ),
    2: (
        [
            (D["D_REST"], D["D_HAT_SYNC"], D["D_REST"], D["D_HAT_SYNC"]),
            (D["D_KICK_HAT"], D["D_REST"], D["D_HAT_SYNC"], D["D_REST"]),
            (D["D_REST"], D["D_REST"], D["D_HAT_SYNC"], D["D_REST"]),
        ],
        [
            (D["D_REST"], D["D_HAT_SYNC"], D["D_REST"], D["D_SNARE_TOM"]),
            (D["D_KICK_HAT"], D["D_REST"], D["D_HAT_SYNC"], D["D_TOM_ROLL"]),
        ],
    ),
    3: (
        [
            (D["D_KICK_HAT"], D["D_REST"], D["D_HAT_SYNC"], D["D_SNARE_HAT"]),
            (D["D_REST"], D["D_HAT_SYNC"], D["D_KICK_HAT"], D["D_HAT_SYNC"]),
            (D["D_KICK_HAT"], D["D_HAT_SYNC"], D["D_REST"], D["D_SNARE_HAT"]),
        ],
        [
            (D["D_KICK_HAT"], D["D_HAT_SYNC"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
            (D["D_REST"], D["D_HAT_SYNC"], D["D_KICK_HAT"], D["D_SNARE_TOM"]),
        ],
    ),
    4: (
        [
            (D["D_KICK_HAT"], D["D_REST"], D["D_SNARE_TOM"], D["D_REST"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_TOM"]),
            (D["D_KICK_DBL"], D["D_REST"], D["D_KICK_HAT"], D["D_SNARE_HAT"]),
        ],
        [
            (D["D_KICK_HAT"], D["D_SNARE_TOM"], D["D_TOM_ROLL"], D["D_TOM_ROLL"]),
            (D["D_KICK_HAT"], D["D_REST"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
        ],
    ),
    5: (
        [
            (D["D_KICK_HAT"], D["D_HAT_SYNC"], D["D_SNARE_HAT"], D["D_HAT_SYNC"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_HAT_SYNC"], D["D_SNARE_HAT"]),
            (D["D_HAT_SYNC"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_HAT_SYNC"]),
        ],
        [
            (D["D_KICK_HAT"], D["D_HAT_SYNC"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_HAT_SYNC"], D["D_SNARE_TOM"]),
        ],
    ),
    6: (
        [
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]),
            (D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_HAT_SYNC"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_TOM"]),
        ],
        [
            (D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
            (D["D_KICK_HAT"], D["D_SNARE_TOM"], D["D_KICK_DBL"], D["D_TOM_ROLL"]),
        ],
    ),
    7: (
        [
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_HAT"]),
            (D["D_KICK_HAT"], D["D_SNARE_TOM"], D["D_KICK_HAT"], D["D_SNARE_HAT"]),
        ],
        [
            (D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]),
            (D["D_KICK_DBL"], D["D_SNARE_TOM"], D["D_TOM_ROLL"], D["D_TOM_ROLL"]),
        ],
    ),
}


# =============================================================================
# Pitch & Harmonic Utilities
# =============================================================================


def _bass_midi_for_pc(pc: int, prefer_low: bool = True) -> int:
    cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if (m % 12) == pc]
    if not cands:
        return BASS_MIDI_MIN
    return cands[0] if prefer_low else cands[-1]


def _chord_bass_tones(chord_id: int) -> Tuple[int, int, int, int]:
    """Return (root_low, fifth, third, root_high_or_fifth) inside MIDI 40..53."""
    notes = CHORD_NOTES[chord_id]
    r_pc, t_pc, f_pc = notes[0] % 12, notes[1] % 12, notes[2] % 12
    r_lo = _bass_midi_for_pc(r_pc, prefer_low=True)
    r_hi = _bass_midi_for_pc(r_pc, prefer_low=False)
    fifth = _bass_midi_for_pc(f_pc, prefer_low=(r_lo <= 44))
    third = _bass_midi_for_pc(t_pc, prefer_low=True)
    # Pick closest fifth above or near root
    f_cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if (m % 12) == f_pc]
    if f_cands:
        fifth = min(f_cands, key=lambda m: abs(m - (r_lo + 7)))
    if r_hi == r_lo:
        r_hi = fifth
    return r_lo, fifth, third, r_hi


def _scale_pitches_in_range(scale_pcs: Sequence[int], chord_id: int, lo: int, hi: int) -> Tuple[List[int], List[int]]:
    """Return (chord_pitches, full_valid_pitches) inside [lo, hi]."""
    ch_pcs = {n % 12 for n in CHORD_NOTES[chord_id]}
    sc_pcs = set(scale_pcs) | ch_pcs
    # Avoid minor-2nd clash directly against chord root or 3rd unless chord itself contains it
    chord_pitches = [m for m in range(lo, hi + 1) if (m % 12) in ch_pcs]
    scale_pitches = [m for m in range(lo, hi + 1) if (m % 12) in sc_pcs]
    return chord_pitches, scale_pitches


def _encode_bass(midi: Optional[int], is_hold: bool = False) -> int:
    if is_hold:
        return BASS_HOLD
    if midi is None:
        return BASS_REST
    m = max(BASS_MIDI_MIN, min(BASS_MIDI_MAX, midi))
    return BASS_NOTE_BASE + (m - BASS_MIDI_MIN)


def _encode_lead(midi: Optional[int], is_hold: bool = False) -> int:
    if is_hold:
        return LEAD_HOLD
    if midi is None:
        return LEAD_REST
    m = max(LEAD_MIDI_MIN, min(LEAD_MIDI_MAX, midi))
    return LEAD_NOTE_BASE + (m - LEAD_MIDI_MIN)


# =============================================================================
# Bassline & Lead Melody Generators
# =============================================================================


def _generate_bass_bar(
    style_id: int,
    c1: int,
    c2: int,
    next_c1: int,
    bar_in_phrase: int,
    rng: random.Random,
) -> List[int]:
    r1, f1, t1, h1 = _chord_bass_tones(c1)
    r2, f2, t2, h2 = _chord_bass_tones(c2)
    rn, _, _, _ = _chord_bass_tones(next_c1)

    # Smooth walking approach tone on step 7 toward next bar's root
    def walk_to(cur: int, target: int) -> int:
        if abs(target - cur) <= 2:
            return target
        step = cur + (2 if target > cur else -2)
        return max(BASS_MIDI_MIN, min(BASS_MIDI_MAX, step))

    toks: List[int] = []
    if style_id == 1:  # BOSS: relentless driving 8th-note gallop/pedal
        pat = rng.choice((0, 1, 2))
        if pat == 0:
            seq = [r1, r1, f1, r1, r2, r2, h2, f2]
            toks = [_encode_bass(m) for m in seq]
        elif pat == 1:
            toks = [
                _encode_bass(r1), _encode_bass(r1), BASS_HOLD, _encode_bass(f1),
                _encode_bass(r2), _encode_bass(r2), _encode_bass(h2), _encode_bass(f2),
            ]
        else:
            seq = [r1, h1, r1, f1, r2, h2, r2, f2]
            toks = [_encode_bass(m) for m in seq]
    elif style_id == 6:  # CYBER: synthwave octave bounce
        pat = rng.choice((0, 1, 2))
        if pat == 0:
            seq = [r1, h1, r1, h1, r2, h2, r2, f2]
            toks = [_encode_bass(m) for m in seq]
        elif pat == 1:
            toks = [
                _encode_bass(r1), BASS_REST, _encode_bass(h1), _encode_bass(r1),
                _encode_bass(r2), BASS_REST, _encode_bass(h2), _encode_bass(f2),
            ]
        else:
            seq = [r1, r1, h1, f1, r2, r2, h2, f2]
            toks = [_encode_bass(m) for m in seq]
    elif style_id in (2, 3):  # WATER / STARLIGHT: deep sustained floating bass
        pat = rng.choice((0, 1, 2))
        if pat == 0:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, BASS_HOLD, _encode_bass(r2 if c2 != c1 else f2), BASS_HOLD, BASS_HOLD, BASS_HOLD]
        elif pat == 1:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, _encode_bass(f1), _encode_bass(r2), BASS_HOLD, BASS_HOLD, BASS_HOLD]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(f1), BASS_HOLD, _encode_bass(r2), BASS_HOLD, _encode_bass(t2), BASS_HOLD]
    elif style_id == 4:  # DUNGEON: ominous half-note pedal + dark approach
        pat = rng.choice((0, 1))
        if pat == 0:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, _encode_bass(f1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), _encode_bass(t2)]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(r1), BASS_HOLD, _encode_bass(r2), BASS_HOLD, _encode_bass(f2), BASS_HOLD]
    elif style_id == 5:  # FOREST: bouncy pizzicato / folk walking
        pat = rng.choice((0, 1, 2))
        if pat == 0:
            toks = [_encode_bass(r1), BASS_REST, _encode_bass(f1), BASS_REST, _encode_bass(r2), BASS_REST, _encode_bass(t2), _encode_bass(f2)]
        elif pat == 1:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(t1), _encode_bass(f1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), _encode_bass(h2)]
        else:
            toks = [_encode_bass(r1), BASS_REST, _encode_bass(t1), _encode_bass(f1), _encode_bass(r2), BASS_REST, _encode_bass(f2), BASS_REST]
    else:  # OVERWORLD (0) & VICTORY (7): heroic bouncy root-5th-octave + walkups
        pat = rng.choice((0, 1, 2))
        if pat == 0:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(f1), _encode_bass(r1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), _encode_bass(h2)]
        elif pat == 1:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(t1), _encode_bass(f1), _encode_bass(r2), BASS_HOLD, _encode_bass(t2), _encode_bass(f2)]
        else:
            toks = [_encode_bass(r1), _encode_bass(r1), _encode_bass(f1), BASS_HOLD, _encode_bass(r2), _encode_bass(r2), _encode_bass(h2), _encode_bass(f2)]

    # On Bar-4 turnaround, add crisp leading move on step 7 toward next chord root
    if bar_in_phrase == 3 and rng.random() < 0.55 and toks[7] not in (BASS_HOLD, BASS_REST):
        # Use chord 5th or 3rd of c2 for guaranteed consonance
        toks[7] = _encode_bass(f2 if rng.random() < 0.6 else t2)
    return toks


def _generate_lead_bar(
    style_id: int,
    c1: int,
    c2: int,
    bar_in_phrase: int,
    section_lift: int,
    rhythm: str,
    contour: Sequence[int],
    prev_midi: int,
    rng: random.Random,
) -> Tuple[List[int], int]:
    """Generate an 8-step melodic bar anchored to (c1, c2) with smooth voice-leading."""
    spec = STYLE_SPECS[style_id]
    lo, hi = STYLE_LEAD_RANGE[style_id]
    lo = max(LEAD_MIDI_MIN, min(LEAD_MIDI_MAX - 10, lo + section_lift))
    hi = max(lo + 10, min(LEAD_MIDI_MAX, hi + section_lift))

    ch1_p, sc1_p = _scale_pitches_in_range(spec.scale_pcs, c1, lo, hi)
    ch2_p, sc2_p = _scale_pitches_in_range(spec.scale_pcs, c2, lo, hi)

    cur_midi = max(lo, min(hi, prev_midi))
    toks: List[int] = []
    have_note = False

    for s in range(8):
        sym = rhythm[s]
        ch_p = ch1_p if s < 4 else ch2_p
        sc_p = sc1_p if s < 4 else sc2_p

        # Never start step 0 with HOLD unless we want tie; cleaner to always attack beat 1 (or rest)
        if s == 0 and sym == "H":
            sym = "N"
        if sym == "H" and not have_note:
            sym = "N"

        if sym == "R":
            toks.append(LEAD_REST)
            have_note = False
            continue
        if sym == "H":
            toks.append(LEAD_HOLD)
            continue

        # Choose target pitch guided by contour delta + chord anchors on strong beats (0, 4)
        delta = contour[s]
        target = max(lo, min(hi, cur_midi + delta))

        if s in (0, 4):
            # Strong beat: strongly prefer chord tone near target!
            pool = ch_p if (ch_p and rng.random() < 0.88) else sc_p
        elif s == 7 and bar_in_phrase == 3:
            # Cadential pickup at end of Bar 4: aim toward chord 3rd/5th
            pool = ch_p if ch_p else sc_p
        else:
            # Passing/neighbor tone: smooth stepwise in scale (prefer within 4 semitones of cur_midi)
            near = [p for p in sc_p if 1 <= abs(p - cur_midi) <= 4]
            if near and rng.random() < 0.72:
                pool = near
            else:
                pool = sc_p

        if not pool:
            pool = [cur_midi]

        # Pick from top-2 closest candidates to target for natural organic variation
        ranked = sorted(pool, key=lambda p: abs(p - target) + (0.6 if p == cur_midi and s not in (0, 4) else 0.0))
        pick_k = min(2, len(ranked))
        chosen = ranked[0] if (pick_k == 1 or rng.random() < 0.70) else ranked[1]

        toks.append(_encode_lead(chosen))
        cur_midi = chosen
        have_note = True

    return toks, cur_midi


def _make_motif_contour(rng: random.Random, style_id: int) -> List[int]:
    """Create an expressive 8-step melodic contour (semitone deltas) with real phrasing."""
    archetypes = [
        [0, 2, 2, -1, 3, -2, -2, 0],     # Arch (rise then fall)
        [0, 3, 2, 2, -2, -1, -2, -2],    # Soaring heroic crest
        [0, -2, -1, 2, 3, 2, -2, 0],     # Dip & rebound (classic Zelda/Chrono!)
        [0, 2, -2, 3, 2, -3, 2, 0],      # Playful bounce (Forest/Overworld)
        [0, 0, 3, -1, 4, -2, -2, -1],    # Fanfare leap & stepwise cascade
        [0, -2, 2, -2, -2, 2, 3, -1],    # Dramatic minor sigh (Dungeon/Boss)
        [0, 4, -2, 2, -3, 2, -2, 1],     # Shimmering arpeggio melody (Starlight/Water)
        [0, 2, 3, -2, 2, 3, -4, -1],     # Driving ascending riff (Boss/Cyber)
    ]
    base = list(rng.choice(archetypes))
    if style_id in (2, 3):  # Gentler intervals for Water/Starlight
        base = [max(-3, min(3, d)) for d in base]
    elif style_id in (1, 6, 7):  # Slightly bolder leaps for Boss/Cyber/Victory
        if rng.random() < 0.45:
            idx = rng.choice((1, 4))
            base[idx] = int(base[idx] * 1.5)
    # Slight jitter so motifs are richly varied
    return [d + rng.choice((-1, 0, 0, 1)) for d in base]


# =============================================================================
# Coherent 8-Bar Piece Composer (Single-Style + Smooth Mid-Piece Transitions!)
# =============================================================================


def compose_8bar_piece(
    style_a: int,
    style_b: int,
    rng: random.Random,
) -> Tuple[List[int], List[List[int]]]:
    """Compose an 8-bar coherent piece (bars 0..3 in style_a, bars 4..7 in style_b).

    Returns (styles_per_bar[8], bars[8][24]).
    """
    styles = [style_a] * 4 + [style_b] * 4

    # Pick contrasting 4-bar progressions for Phrase 1 (bars 0..3) and Phrase 2 (bars 4..7)
    prog1 = rng.choice(STYLE_PROGRESSIONS[style_a])
    prog2_pool = STYLE_PROGRESSIONS[style_b]
    if style_a == style_b and len(prog2_pool) > 1:
        # 75% contrasting B-section progression, 25% developed repeat of A
        if rng.random() < 0.75:
            alt = [p for p in prog2_pool if p != prog1]
            prog2 = rng.choice(alt)
        else:
            prog2 = prog1
    else:
        prog2 = rng.choice(prog2_pool)

    all_chords: List[Tuple[int, int]] = list(prog1) + list(prog2)

    # Arp modes (Phrase 1 & Phrase 2 can shift texture cleanly!)
    arp1 = rng.choice(STYLE_ARPS[style_a])
    arp2 = rng.choice(STYLE_ARPS[style_b])

    # Rhythmic motifs for call-and-response
    rhy_a = rng.choice(STYLE_LEAD_RHYTHMS[style_a])
    rhy_a2 = rng.choice(STYLE_LEAD_RHYTHMS[style_a])
    rhy_b = rng.choice(STYLE_LEAD_RHYTHMS[style_b])
    rhy_b2 = rng.choice(STYLE_LEAD_RHYTHMS[style_b])

    motif_1 = _make_motif_contour(rng, style_a)
    motif_2 = _make_motif_contour(rng, style_b)

    # Initial lead pitch anchored to Bar 0's chord
    lo0, hi0 = STYLE_LEAD_RANGE[style_a]
    ch0_p, _ = _scale_pitches_in_range(STYLE_SPECS[style_a].scale_pcs, all_chords[0][0], lo0, hi0)
    mid_target = (lo0 + hi0) // 2
    cur_lead = min(ch0_p, key=lambda p: abs(p - mid_target)) if ch0_p else mid_target

    # Dynamic arcs per style energy
    def pick_dyn(s_id: int, bar_i: int) -> int:
        if s_id in (2, 3):  # Water/Starlight: gentle MP..F
            arc = (0, 0, 1, 1, 1, 2, 1, 0)
        elif s_id in (1, 6, 7):  # Boss/Cyber/Victory: intense MF..FF
            arc = (2, 2, 3, 3, 2, 3, 3, 3)
        else:  # Overworld/Dungeon/Forest: balanced arc
            arc = (1, 1, 2, 2, 2, 3, 2, 2)
        d = arc[bar_i]
        if rng.random() < 0.20:
            d = max(0, min(3, d + rng.choice((-1, 1))))
        return d

    # Consistent drum groove per 4-bar phrase
    drm_norm_1, drm_fill_1 = STYLE_DRUMS[style_a]
    drm_norm_2, drm_fill_2 = STYLE_DRUMS[style_b]
    base_drm_1 = rng.choice(drm_norm_1)
    base_drm_2 = rng.choice(drm_norm_2)

    bars: List[List[int]] = []
    for bi in range(8):
        s_id = styles[bi]
        ppos = bi & 3
        c1, c2 = all_chords[bi]
        next_c1 = all_chords[(bi + 1) % 8][0]

        arp_mode = arp1 if bi < 4 else arp2
        # Occasional texture lift on Bar 2 or 6 (B phrase peak)
        if ppos == 2 and rng.random() < 0.25:
            arp_mode = rng.choice(STYLE_ARPS[s_id])

        dyn = pick_dyn(s_id, bi)

        # Drums: phrase-start crash on bar 0 / bar 4, fill on bar 3 / bar 7
        if ppos == 3:
            drm = list(rng.choice(drm_fill_1 if bi < 4 else drm_fill_2))
        else:
            drm = list(base_drm_1 if bi < 4 else base_drm_2)
            if ppos == 0 and s_id not in (2, 3) and rng.random() < 0.70:
                drm[0] = D["D_CRASH_KICK"]
            elif ppos == 0 and s_id in (2, 3) and bi == 4 and rng.random() < 0.35:
                drm[0] = D["D_CRASH_KICK"]

        bass_toks = _generate_bass_bar(s_id, c1, c2, next_c1, ppos, rng)

        # Melodic call-and-response contour & rhythm
        if bi < 4:
            rhy = rhy_a if ppos in (0, 2) else rhy_a2
            contour = motif_1 if ppos in (0, 1) else [(-d if ppos == 3 else d + 1) for d in motif_1]
            lift = 0 if ppos < 2 else (3 if ppos == 2 else 0)
        else:
            rhy = rhy_b if ppos in (0, 2) else rhy_b2
            contour = motif_2 if ppos in (0, 1) else [(-d if ppos == 3 else d + 1) for d in motif_2]
            lift = 2 if (style_a == style_b and ppos in (0, 2)) else (3 if ppos == 2 else 0)

        lead_toks, cur_lead = _generate_lead_bar(
            style_id=s_id,
            c1=c1,
            c2=c2,
            bar_in_phrase=ppos,
            section_lift=lift,
            rhythm=rhy,
            contour=contour,
            prev_midi=cur_lead,
            rng=rng,
        )

        bar = (
            [CHORD_BASE + c1, CHORD_BASE + c2, ARP_BASE + arp_mode, DYN_BASE + dyn]
            + [DRUM_BASE + d for d in drm]
            + bass_toks
            + lead_toks
        )
        assert len(bar) == TOKENS_PER_BAR
        bars.append(bar)

    return styles, bars


def generate_corpus(
    n_single_per_style: int = 1000,
    n_transitions: int = 2000,
    seed: int = 1993,
) -> Dict[str, object]:
    rng = random.Random(seed)
    records: List[Dict[str, object]] = []

    # 1. Single-style 8-bar pieces across all 8 styles
    for s_id in range(N_STYLES):
        for _ in range(n_single_per_style):
            styles, bars = compose_8bar_piece(s_id, s_id, rng)
            records.append({"styles": styles, "bars": bars, "kind": "single"})

    # 2. Smooth mid-piece style-transition 8-bar pieces across ALL 56 ordered pairs
    pairs = [(a, b) for a in range(N_STYLES) for b in range(N_STYLES) if a != b]
    for i in range(n_transitions):
        sa, sb = pairs[i % len(pairs)]
        styles, bars = compose_8bar_piece(sa, sb, rng)
        records.append({"styles": styles, "bars": bars, "kind": "transition"})

    rng.shuffle(records)

    # Audit corpus musicality on a 400-piece sample
    sample_bars: List[List[int]] = []
    sample_styles: List[int] = []
    for rec in records[:400]:
        sample_bars.extend(rec["bars"])     # type: ignore[arg-type]
        sample_styles.extend(rec["styles"]) # type: ignore[arg-type]
    audit = evaluate_stream(sample_bars, sample_styles)

    return {
        "meta": {
            "n_pieces": len(records),
            "bars_per_piece": 8,
            "total_bars": len(records) * 8,
            "n_single_per_style": n_single_per_style,
            "n_transitions": n_transitions,
            "seed": seed,
            "sample_audit": audit,
        },
        "records": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SMUS v1 4-track SNES music training corpus")
    parser.add_argument("--out", type=Path, default=Path("snes-ai-music/ml/out/corpus.json"))
    parser.add_argument("--single-per-style", type=int, default=1000)
    parser.add_argument("--transitions", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1993)
    args = parser.parse_args()

    corpus = generate_corpus(
        n_single_per_style=args.single_per_style,
        n_transitions=args.transitions,
        seed=args.seed,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(corpus))
    print(f"Wrote {corpus['meta']['n_pieces']} 8-bar pieces ({corpus['meta']['total_bars']} bars) to {args.out}")
    print("Sample musicality audit:")
    print(json.dumps(corpus["meta"]["sample_audit"], indent=2))


if __name__ == "__main__":
    main()
