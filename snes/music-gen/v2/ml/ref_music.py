"""Bit-exact pure-integer reference engine for SMUS v2 ("SNES AI Symphony").

Implements EVERY equation, binary table, slot mask, 16-bar macro song arc,
S-DSP pitch mapping, expressive 16th-note articulation, and live on-chip
SuperFX Vocal Formant / FM BRR Synthesizer in snes-ai-music/ml/SPEC.md:
- Engine A: 2-layer 1.58-bit MinGRU + ReLU FFN (L=2, D=64, D_ff=64, V=112,
  M_out=96, 30 tokens/bar, 4 Temperature EXP_LUTS, 22,006 B = 0x55F6 single-bank).
- Persistent hidden state h[2][64] across infinite bars with 3-token bar prefix
  [STYLE_TOK, SECTION_TOK, BAR_IN_PHRASE_TOK] and tail commit on LEAD_EXPR_B3.
- Engine B: Pure-integer 128-sample harmonic vocal formant / FM wave synthesis
  + click-free 8-block (72-byte) Sony S-DSP BRR encoder (Filter 0 on Block 0,
  Filter 1 L1-optimal on Blocks 1..7 -> >31 dB SNR, 0 loop drift!).
- Exact 5-track bar decoder, macro-arc musicality evaluator, lush 32 kHz 16-bit
  SNES stereo WAV renderer (actually wavetable-playing the live-synthesized
  72-byte BRR choir waveforms + 16th-note grace runs/vibrato/slides + FIR echo),
  16-bar macro-arc + BRR waveform showcase PNG renderer, and golden manifest exporter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

# =============================================================================
# Constants matching SPEC.md verbatim (SMUS v2)
# =============================================================================

MAGIC = b"SMUS"
VERSION = 2

N_LAYERS = 2
D_MODEL = 64
D_FF = 64
M_OUT = 96
N_STYLES = 8
N_SECTIONS = 4
N_PHRASE_POS = 4
STYLE_TOK_BASE = M_OUT                             # 96..103
SECTION_TOK_BASE = STYLE_TOK_BASE + N_STYLES       # 104..107
POS_TOK_BASE = SECTION_TOK_BASE + N_SECTIONS       # 108..111
VOCAB_SIZE = POS_TOK_BASE + N_PHRASE_POS           # 112

TOKENS_PER_BAR = 30
STEPS_PER_BAR = 8
TOP_K = 8
N_TEMPS = 4
N_AI_TIMBRES = 8
ARC_LEN = 16
TEMPERATURES: Tuple[float, ...] = (0.45, 0.70, 0.95, 1.25)
TEMP_NAMES: Tuple[str, ...] = ("PURE", "BALANCED", "CREATIVE", "WILD")

MIDI_BASE = 40  # E2
N_PITCHES = 48  # MIDI 40..87 (E2..Eb6)

# Token layout ranges (inclusive, M_OUT = 96)
CHORD_BASE = 0       # 0..15  (16 lush JRPG chords)
ARP_BASE = 16        # 16..23 (8 lush voicing/arpeggio modes)
DYN_BASE = 24        # 24..27 (4 dynamics/energy tiers: PP/MP/MF/FF)
TIMBRE_BASE = 28     # 28..35 (8 live SuperFX-synthesized BRR vocal/synth timbres)
VOICEROLE_BASE = 36  # 36..39 (4 live AI BRR voice arrangement roles)
DRUM_BASE = 40       # 40..47 (8 quarter-beat percussion micro-patterns)
BASS_HOLD = 48
BASS_REST = 49
BASS_NOTE_BASE = 50  # 50..63 -> MIDI 40..53 (E2..F3)
BASS_MIDI_MIN = 40
BASS_N_NOTES = 14
LEAD_HOLD = 64
LEAD_REST = 65
LEAD_NOTE_BASE = 66  # 66..91 -> MIDI 59..84 (B3..C6)
LEAD_MIDI_MIN = 59
LEAD_N_NOTES = 26
EXPR_BASE = 92       # 92..95 (4 expressive 16th-note lead articulations)

# Fixed binary section offsets (22,006 B = 0x55F6)
HEADER_SIZE = 64
OFF_MUSIC_TABLES = 0x0040
OFF_CHORD_NOTES = 0x0040     # 48 B: 16 x 3 uint8
OFF_ARP_PATTERNS = 0x0070    # 64 B: 8 x 8 uint8
OFF_DRUM_BEATS = 0x00B0      # 16 B: 8 x 2 uint8
OFF_SLOT_BOUNDS = 0x00C0     # 60 B: 30 x 2 uint8 (ends 0x00FC)
OFF_FORMANT_TABLES = 0x0100  # 64 B: AI_FORMANT_HARM[8][8] int8
OFF_BREATH_LFO = 0x0140      # 8 B:  BREATH_LFO[8] int8
OFF_SONG_ARC = 0x0148        # 32 B: SONG_ARC_SECTION[16] + SONG_ARC_POS[16]
OFF_CHORD_ROOT_PC = 0x0168   # 16 B: CHORD_ROOT_PC[16] uint8
OFF_SIN128 = 0x0180          # 128 B: SIN128[128] int8
OFF_LUTS = 0x0200
OFF_SIGMOID = 0x0200         # 256 B
OFF_TANH = 0x0300            # 256 B
OFF_EXP = 0x0400             # 1,024 B (4 x 256 B)
OFF_STYLE_META = 0x0800      # 128 B (8 x 16 B)
OFF_SDSP_PITCH = 0x0880      # 96 B (48 x uint16 LE)
OFF_DYN_VOL = 0x08E0         # 4 B
OFF_EMB = 0x0900             # 7,168 B (112 x 64 int8, ends 0x2500)
OFF_LAYERS = 0x2500          # 10,900 B (2 x 5,450 B, ends 0x4F94)
OFF_LM_HEAD = 0x4F94         # 1,634 B (96 x 64 ternary block, ends 0x55F6)
TOTAL_BYTES = 0x55F6         # 22,006 B

STYLE_NAMES: Tuple[str, ...] = (
    "OVERWORLD", "BOSS", "WATER", "STARLIGHT",
    "DUNGEON", "FOREST", "CYBER", "VICTORY",
)
STYLE_ID: Dict[str, int] = {name: i for i, name in enumerate(STYLE_NAMES)}

SECTION_NAMES: Tuple[str, ...] = ("INTRO", "VERSE", "CHORUS", "BRIDGE")
SECTION_SHORT: Tuple[str, ...] = ("INT", "VRS", "CHR", "BRG")
SECTION_ID: Dict[str, int] = {name: i for i, name in enumerate(SECTION_NAMES)}

# 16-bar macro song arc: INTRO(2) -> VERSE(4) -> CHORUS(4) -> VERSE(2) -> BRIDGE(2) -> CHORUS(2)
SONG_ARC_SECTION: Tuple[int, ...] = (0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 1, 1, 3, 3, 2, 2)
SONG_ARC_POS: Tuple[int, ...] =     (0, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 3, 0, 3, 2, 3)

CHORD_NAMES: Tuple[str, ...] = (
    "Cadd9", "Dm7", "Em7", "Fmaj7", "G", "Am7", "Bb", "D",
    "E", "A", "Bm7", "Fm", "Ab", "Cm", "G/B", "Esus4",
)
CHORD_ID: Dict[str, int] = {name: i for i, name in enumerate(CHORD_NAMES)}

# Warm middle-register voicings (D3..E4 = MIDI 50..64) for zero-mud SNES voice leading
CHORD_NOTES: Tuple[Tuple[int, int, int], ...] = (
    (52, 55, 62),  # 0:  Cadd9 (E3, G3, D4) over C bass
    (53, 57, 60),  # 1:  Dm7   (F3, A3, C4) over D bass
    (55, 59, 62),  # 2:  Em7   (G3, B3, D4) over E bass
    (53, 57, 64),  # 3:  Fmaj7 (F3, A3, E4) over F bass
    (55, 59, 62),  # 4:  G     (G3, B3, D4) over G bass
    (55, 60, 64),  # 5:  Am7   (G3, C4, E4) over A bass
    (53, 58, 62),  # 6:  Bb    (F3, Bb3, D4) over Bb bass
    (54, 57, 62),  # 7:  D     (F#3, A3, D4) over D bass
    (52, 56, 59),  # 8:  E     (E3, G#3, B3) over E bass
    (52, 57, 61),  # 9:  A     (E3, A3, C#4) over A bass
    (54, 59, 62),  # 10: Bm7   (F#3, B3, D4) over B bass
    (53, 56, 60),  # 11: Fm    (F3, Ab3, C4) over F bass
    (56, 60, 63),  # 12: Ab    (Ab3, C4, Eb4) over Ab bass
    (55, 60, 63),  # 13: Cm    (G3, C4, Eb4) over C bass
    (50, 55, 59),  # 14: G/B   (D3, G3, B3) over B bass
    (52, 57, 59),  # 15: Esus4 (E3, A3, B3) over E bass
)

CHORD_ROOT_PC: Tuple[int, ...] = (
    0, 2, 4, 5, 7, 9, 10, 2,
    4, 9, 11, 5, 8, 0, 11, 4,
)

# Full harmonic pitch-class sets (including root + 3rd + 5th + color tone) for evaluation & composition
CHORD_FULL_PCS: Tuple[Tuple[int, ...], ...] = (
    (0, 4, 7, 2),   # Cadd9: C, E, G, D
    (2, 5, 9, 0),   # Dm7:   D, F, A, C
    (4, 7, 11, 2),  # Em7:   E, G, B, D
    (5, 9, 0, 4),   # Fmaj7: F, A, C, E
    (7, 11, 2),     # G:     G, B, D
    (9, 0, 4, 7),   # Am7:   A, C, E, G
    (10, 2, 5),     # Bb:    Bb, D, F
    (2, 6, 9),      # D:     D, F#, A
    (4, 8, 11),     # E:     E, G#, B
    (9, 1, 4),      # A:     A, C#, E
    (11, 2, 6, 9),  # Bm7:   B, D, F#, A
    (5, 8, 0),      # Fm:    F, Ab, C
    (8, 0, 3),      # Ab:    Ab, C, Eb
    (0, 3, 7),      # Cm:    C, Eb, G
    (11, 2, 7),     # G/B:   B, D, G
    (4, 9, 11),     # Esus4: E, A, B
)

ARP_NAMES: Tuple[str, ...] = (
    "SWELL_PAD", "HARP_SWEEP", "WAVE_SHIMMER", "SHIMMER_16",
    "GALLOP", "WALTZ_SWAY", "COUNTER_PLUCK", "HERO_COMP",
)
ARP_ID: Dict[str, int] = {name: i for i, name in enumerate(ARP_NAMES)}

ARP_PATTERNS: Tuple[Tuple[int, ...], ...] = (
    (0x07, 0x10, 0x10, 0x10, 0x07, 0x10, 0x10, 0x10),  # 0: SWELL_PAD
    (0x01, 0x02, 0x04, 0x09, 0x01, 0x02, 0x04, 0x09),  # 1: HARP_SWEEP
    (0x01, 0x02, 0x04, 0x09, 0x04, 0x02, 0x04, 0x02),  # 2: WAVE_SHIMMER
    (0x01, 0x02, 0x04, 0x09, 0x0A, 0x0C, 0x04, 0x02),  # 3: SHIMMER_16
    (0x01, 0x04, 0x09, 0x04, 0x01, 0x04, 0x09, 0x04),  # 4: GALLOP
    (0x01, 0x06, 0x10, 0x06, 0x01, 0x06, 0x10, 0x06),  # 5: WALTZ_SWAY
    (0x00, 0x04, 0x02, 0x09, 0x00, 0x04, 0x02, 0x06),  # 6: COUNTER_PLUCK
    (0x07, 0x00, 0x06, 0x00, 0x07, 0x10, 0x06, 0x00),  # 7: HERO_COMP
)

DYN_NAMES: Tuple[str, ...] = ("PP", "MP", "MF", "FF")
DYN_VOL_SCALE: Tuple[int, ...] = (78, 98, 114, 127)

AI_TIMBRE_NAMES: Tuple[str, ...] = (
    "CHOIR_AAH", "CHOIR_OOH", "CHOIR_EEH", "CHOIR_OHH",
    "GLASS_FM", "WARM_BRASS_SYN", "HOLLOW_FLUTE", "CRYSTAL_ARP",
)
AI_TIMBRE_ID: Dict[str, int] = {name: i for i, name in enumerate(AI_TIMBRE_NAMES)}

AI_VOICE_ROLE_NAMES: Tuple[str, ...] = (
    "OFF", "SUSTAINED_HARMONY", "SOARING_COUNTER", "CHOIR_SWELL",
)
AI_VOICE_ROLE_ID: Dict[str, int] = {name: i for i, name in enumerate(AI_VOICE_ROLE_NAMES)}

EXPR_NAMES: Tuple[str, ...] = ("STRAIGHT", "VIBRATO", "GRACE_RUN", "SLIDE_SWELL")
EXPR_ID: Dict[str, int] = {name: i for i, name in enumerate(EXPR_NAMES)}

DRUM_NAMES: Tuple[str, ...] = (
    "D_REST", "D_SHAKER_RIM", "D_KICK_HAT", "D_SNARE_HAT",
    "D_KICK_DBL", "D_SNARE_TOM", "D_TOM_ROLL", "D_CRASH_KICK",
)
DRUM_ID: Dict[str, int] = {name: i for i, name in enumerate(DRUM_NAMES)}

# Bitmask: 0x01=KICK, 0x02=SNARE, 0x04=HAT/SHAKER, 0x08=CRASH, 0x10=TOM, 0x20=RIMSHOT
DRUM_BEATS: Tuple[Tuple[int, int], ...] = (
    (0x00, 0x00),  # 0: D_REST
    (0x24, 0x04),  # 1: D_SHAKER_RIM (Rimshot + Shaker)
    (0x05, 0x04),  # 2: D_KICK_HAT
    (0x06, 0x04),  # 3: D_SNARE_HAT
    (0x05, 0x05),  # 4: D_KICK_DBL
    (0x06, 0x10),  # 5: D_SNARE_TOM
    (0x10, 0x12),  # 6: D_TOM_ROLL
    (0x09, 0x04),  # 7: D_CRASH_KICK
)

# Phase-balanced signed int8 harmonic weights (k=1..8) for live SuperFX BRR synthesis
AI_FORMANT_HARM: Tuple[Tuple[int, ...], ...] = (
    (48, -72, 96, -54, 46, -18, 8, -4),      # 0: CHOIR_AAH    (F1~700Hz, F2~1200Hz)
    (112, -44, 54, -14, 6, -2, 0, 0),        # 1: CHOIR_OOH    (F1~320Hz, F2~750Hz)
    (104, -24, 12, -8, 14, -28, 52, -42),    # 2: CHOIR_EEH    (F1~300Hz, F2~2200Hz)
    (76, -98, 66, -34, 12, -4, 2, 0),        # 3: CHOIR_OHH    (F1~450Hz, F2~900Hz)
    (96, 14, -56, 8, 36, -6, -24, 16),       # 4: GLASS_FM     (shimmering FM bell/crystal)
    (74, -82, 60, -44, 28, -18, 10, -6),     # 5: WARM_BRASS_SYN (lush poly-synth brass)
    (112, -12, 46, -6, 16, -2, 6, 0),        # 6: HOLLOW_FLUTE (woody resonant wind)
    (82, -58, 40, -48, 16, -32, 14, -26),    # 7: CRYSTAL_ARP  (sparkling overtones)
)

BREATH_LFO: Tuple[int, ...] = (0, 2, 4, 2, 0, -2, -4, -2)

SLOT_BOUNDS: Tuple[Tuple[int, int], ...] = (
    (0, 15),    # 0:  CHORD_H1
    (0, 15),    # 1:  CHORD_H2
    (16, 23),   # 2:  ARP_MODE
    (24, 27),   # 3:  DYN_GROOVE
    (28, 35),   # 4:  AI_TIMBRE_VOWEL
    (36, 39),   # 5:  AI_VOICE_ROLE
    (40, 47),   # 6:  DRUM_B0
    (40, 47),   # 7:  DRUM_B1
    (40, 47),   # 8:  DRUM_B2
    (40, 47),   # 9:  DRUM_B3
    (48, 63),   # 10: BASS_0
    (48, 63),   # 11: BASS_1
    (48, 63),   # 12: BASS_2
    (48, 63),   # 13: BASS_3
    (48, 63),   # 14: BASS_4
    (48, 63),   # 15: BASS_5
    (48, 63),   # 16: BASS_6
    (48, 63),   # 17: BASS_7
    (64, 91),   # 18: LEAD_0
    (64, 91),   # 19: LEAD_1
    (64, 91),   # 20: LEAD_2
    (64, 91),   # 21: LEAD_3
    (64, 91),   # 22: LEAD_4
    (64, 91),   # 23: LEAD_5
    (64, 91),   # 24: LEAD_6
    (64, 91),   # 25: LEAD_7
    (92, 95),   # 26: LEAD_EXPR_B0
    (92, 95),   # 27: LEAD_EXPR_B1
    (92, 95),   # 28: LEAD_EXPR_B2
    (92, 95),   # 29: LEAD_EXPR_B3
)
assert len(SLOT_BOUNDS) == TOKENS_PER_BAR


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return (((b >> 3) & 0x1F) << 10) | (((g >> 3) & 0x1F) << 5) | ((r >> 3) & 0x1F)


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r5 = c & 0x1F
    g5 = (c >> 5) & 0x1F
    b5 = (c >> 10) & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))


@dataclass(frozen=True)
class StyleSpec:
    style_id: int
    name: str
    bpm: int
    ticks_250hz: int
    lead_patch: int
    bass_patch: int
    chord_patch: int
    echo_fb: int
    echo_delay: int
    echo_vol: int
    lead_vol: int
    bass_vol: int
    chord_vol: int
    drum_vol: int
    accent_rgb: Tuple[int, int, int]
    bg_rgb: Tuple[int, int, int]
    scale_pcs: Tuple[int, ...]
    allowed_chords: Tuple[int, ...]

    def pack(self) -> bytes:
        return struct.pack(
            "<BBBBBBBBBBBBHH",
            self.bpm,
            self.ticks_250hz,
            self.lead_patch,
            self.bass_patch,
            self.chord_patch,
            self.echo_fb,
            self.echo_delay,
            self.echo_vol,
            self.lead_vol,
            self.bass_vol,
            self.chord_vol,
            self.drum_vol,
            rgb888_to_bgr555(*self.accent_rgb),
            rgb888_to_bgr555(*self.bg_rgb),
        )


STYLE_SPECS: Tuple[StyleSpec, ...] = (
    StyleSpec(
        style_id=0, name="OVERWORLD", bpm=120, ticks_250hz=62,
        lead_patch=0, bass_patch=0, chord_patch=0,
        echo_fb=36, echo_delay=3, echo_vol=30,
        lead_vol=116, bass_vol=108, chord_vol=72, drum_vol=90,
        accent_rgb=(72, 224, 120), bg_rgb=(14, 34, 54),
        scale_pcs=(0, 2, 4, 5, 7, 9, 11),  # C Major
        allowed_chords=(0, 1, 2, 3, 4, 5, 6, 11, 14),  # Cadd9, Dm7, Em7, Fmaj7, G, Am7, Bb, Fm, G/B
    ),
    StyleSpec(
        style_id=1, name="BOSS", bpm=136, ticks_250hz=55,
        lead_patch=1, bass_patch=1, chord_patch=1,
        echo_fb=30, echo_delay=2, echo_vol=26,
        lead_vol=120, bass_vol=114, chord_vol=78, drum_vol=106,
        accent_rgb=(248, 76, 76), bg_rgb=(40, 12, 18),
        scale_pcs=(9, 10, 11, 0, 2, 4, 5, 7, 8),  # A Min / Harm / Phryg
        allowed_chords=(5, 4, 3, 8, 6, 1, 11, 15),  # Am7, G, Fmaj7, E, Bb, Dm7, Fm, Esus4
    ),
    StyleSpec(
        style_id=2, name="WATER", bpm=92, ticks_250hz=82,
        lead_patch=2, bass_patch=2, chord_patch=2,
        echo_fb=74, echo_delay=5, echo_vol=54,
        lead_vol=108, bass_vol=104, chord_vol=84, drum_vol=54,
        accent_rgb=(64, 218, 248), bg_rgb=(10, 26, 52),
        scale_pcs=(2, 4, 5, 7, 9, 11, 0),  # D Dorian
        allowed_chords=(1, 0, 3, 4, 5, 2, 14),  # Dm7, Cadd9, Fmaj7, G, Am7, Em7, G/B
    ),
    StyleSpec(
        style_id=3, name="STARLIGHT", bpm=100, ticks_250hz=75,
        lead_patch=3, bass_patch=3, chord_patch=3,
        echo_fb=70, echo_delay=5, echo_vol=50,
        lead_vol=110, bass_vol=100, chord_vol=86, drum_vol=60,
        accent_rgb=(212, 140, 248), bg_rgb=(20, 14, 48),
        scale_pcs=(5, 7, 9, 11, 0, 2, 4),  # F Lydian
        allowed_chords=(3, 4, 5, 0, 2, 1, 14),  # Fmaj7, G, Am7, Cadd9, Em7, Dm7, G/B
    ),
    StyleSpec(
        style_id=4, name="DUNGEON", bpm=104, ticks_250hz=72,
        lead_patch=4, bass_patch=4, chord_patch=4,
        echo_fb=66, echo_delay=4, echo_vol=48,
        lead_vol=114, bass_vol=110, chord_vol=82, drum_vol=86,
        accent_rgb=(196, 100, 228), bg_rgb=(24, 12, 34),
        scale_pcs=(9, 10, 11, 0, 2, 3, 4, 5, 7, 8),  # A Harm Min / Gothic
        allowed_chords=(5, 11, 8, 1, 6, 13, 12, 4, 15),  # Am7, Fm, E, Dm7, Bb, Cm, Ab, G, Esus4
    ),
    StyleSpec(
        style_id=5, name="FOREST", bpm=114, ticks_250hz=66,
        lead_patch=5, bass_patch=5, chord_patch=5,
        echo_fb=46, echo_delay=3, echo_vol=36,
        lead_vol=114, bass_vol=102, chord_vol=78, drum_vol=74,
        accent_rgb=(124, 234, 92), bg_rgb=(14, 38, 24),
        scale_pcs=(7, 9, 11, 0, 2, 4, 6),  # G Major
        allowed_chords=(4, 7, 2, 0, 10, 5, 14),  # G, D, Em7, Cadd9, Bm7, Am7, G/B
    ),
    StyleSpec(
        style_id=6, name="CYBER", bpm=128, ticks_250hz=59,
        lead_patch=6, bass_patch=6, chord_patch=6,
        echo_fb=50, echo_delay=3, echo_vol=40,
        lead_vol=118, bass_vol=114, chord_vol=80, drum_vol=102,
        accent_rgb=(48, 240, 224), bg_rgb=(12, 16, 40),
        scale_pcs=(4, 6, 7, 9, 11, 0, 2),  # E Minor
        allowed_chords=(2, 0, 7, 4, 10, 5, 15, 14),  # Em7, Cadd9, D, G, Bm7, Am7, Esus4, G/B
    ),
    StyleSpec(
        style_id=7, name="VICTORY", bpm=126, ticks_250hz=60,
        lead_patch=7, bass_patch=7, chord_patch=7,
        echo_fb=42, echo_delay=3, echo_vol=34,
        lead_vol=122, bass_vol=112, chord_vol=82, drum_vol=98,
        accent_rgb=(248, 218, 64), bg_rgb=(36, 24, 14),
        scale_pcs=(0, 2, 3, 4, 5, 7, 8, 9, 10, 11),  # C Major + Ab/Bb heroic fanfare
        allowed_chords=(0, 4, 5, 3, 1, 6, 12, 7, 14, 9),  # Cadd9, G, Am7, Fmaj7, Dm7, Bb, Ab, D, G/B, A
    ),
)
assert len(STYLE_SPECS) == N_STYLES

# =============================================================================
# Exact Integer Helpers & Lookup Tables
# =============================================================================


def to_i16(x: int) -> int:
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


def clamp_i8(x: int) -> int:
    if x < -127:
        return -127
    if x > 127:
        return 127
    return x


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float) -> List[int]:
    denom = 16.0 * temp
    lut = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    lut[0] = 31
    return lut


def build_exp_luts() -> List[List[int]]:
    return [build_exp_lut(t) for t in TEMPERATURES]


def build_sin128_lut() -> List[int]:
    return [clamp_i8(int(round(127.0 * math.sin(2.0 * math.pi * i / 128.0)))) for i in range(128)]


SIN128_LUT: Tuple[int, ...] = tuple(build_sin128_lut())


def build_sdsp_pitch_table() -> List[int]:
    """14-bit S-DSP VxPITCH for MIDI 40..87 (N_loop=64 samples/cycle, F_native=500 Hz)."""
    tbl = []
    for midi in range(MIDI_BASE, MIDI_BASE + N_PITCHES):
        freq_hz = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        pitch = int(round(freq_hz * 64.0 * 4096.0 / 32000.0))
        assert 0 < pitch <= 0x3FFF, f"S-DSP pitch overflow for MIDI {midi}: {pitch}"
        tbl.append(pitch)
    return tbl


SDSP_PITCH_TABLE: Tuple[int, ...] = tuple(build_sdsp_pitch_table())


def midi_to_sdsp_pitch(midi: int) -> int:
    idx = max(0, min(N_PITCHES - 1, midi - MIDI_BASE))
    return SDSP_PITCH_TABLE[idx]


def midi_to_ai_brr_pitch(midi: int) -> int:
    """14-bit S-DSP VxPITCH for 128-sample AI BRR voice (F_native=250 Hz, MIDI 52..79)."""
    m = max(52, min(79, midi))
    p = SDSP_PITCH_TABLE[m - MIDI_BASE] << 1
    assert p <= 0x3FFF
    return p


def to_choir_midi(midi: int) -> int:
    """Map any chord tone cleanly into sweet vocal choir register MIDI 60..76 (C4..E5)."""
    if midi < 60:
        return midi + 12
    if midi > 79:
        return midi - 12
    return midi


def midi_name(midi: int) -> str:
    names = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
    return f"{names[midi % 12]}{(midi // 12) - 1}"


# =============================================================================
# Engine B: Pure-Integer On-Chip SuperFX Formant/FM BRR Synthesizer (72 Bytes!)
# =============================================================================


def _brr_filter1_pred(old1: int) -> int:
    """Exact Sony S-DSP Filter 1 predictor: old1 + ((-old1) >> 4)."""
    return old1 + ((-old1) >> 4)


def synth_ai_pcm128(timbre_id: int, bar_idx: int) -> List[int]:
    """Synthesize a 128-sample breathing harmonic vocal/synth wave (pure 16-bit int)."""
    tid = timbre_id & 7
    base_w = AI_FORMANT_HARM[tid]
    w = [base_w[0]]
    for j in range(1, 8):
        bw = base_w[j]
        if bw != 0:
            w.append(clamp_i8(bw + BREATH_LFO[(bar_idx + j) & 7]))
        else:
            w.append(0)

    pcm: List[int] = []
    for i in range(128):
        acc = 0
        for j in range(8):
            acc += w[j] * SIN128_LUT[((j + 1) * i) & 127]
        s = acc >> 1
        if s < -14336:
            s = -14336
        elif s > 14336:
            s = 14336
        pcm.append(s)
    return pcm


def _pack_brr_block(header: int, nibs: Sequence[int]) -> bytes:
    assert len(nibs) == 16
    out = bytearray(9)
    out[0] = header & 0xFF
    for k in range(8):
        hi = nibs[2 * k] & 0x0F
        lo = nibs[2 * k + 1] & 0x0F
        out[1 + k] = (hi << 4) | lo
    return bytes(out)


def encode_brr_128(pcm: Sequence[int]) -> bytes:
    """Pure 16-bit integer 8-block (72 B) click-free looping Sony S-DSP BRR encoder.

    - Block 0 uses Filter 0 (stateless loop entry -> 0 loop drift, 0 clicks).
    - Blocks 1..7 use Filter 1 with 16-bit L1 shift search (shift 4..12 -> >31 dB SNR).
    - Block 7 sets END=1, LOOP=1 (0x03).
    """
    assert len(pcm) == 128
    out = bytearray()
    prev_old1 = 0

    for b in range(8):
        blk = pcm[b * 16 : (b + 1) * 16]
        if b == 0:
            peak = max(abs(x) for x in blk)
            shift = 0
            while shift < 12 and ((7 << shift) >> 1) < peak:
                shift += 1
            nibs: List[int] = []
            old1 = 0
            for x in blk:
                if shift == 0:
                    q = x << 1
                elif shift == 1:
                    q = x
                else:
                    q = (x + (1 << (shift - 2))) >> (shift - 1)
                if q < -8:
                    q = -8
                elif q > 7:
                    q = 7
                old1 = (q << shift) >> 1
                nibs.append(q)
            hdr = (shift << 4) | 0x02  # filter=0, loop=1, end=0
            out.extend(_pack_brr_block(hdr, nibs))
            prev_old1 = old1
        else:
            best_err = 0x7FFF
            best_shift = 12
            best_nibs = [0] * 16
            best_old1 = prev_old1
            for shift in range(4, 13):
                cur_old1 = prev_old1
                cand_nibs: List[int] = []
                err = 0
                ok = True
                half = 1 << (shift - 2)
                rsh = shift - 1
                for x in blk:
                    pred = _brr_filter1_pred(cur_old1)
                    diff = x - pred
                    q = (diff + half) >> rsh
                    if q < -8:
                        q = -8
                    elif q > 7:
                        q = 7
                    dec = pred + ((q << shift) >> 1)
                    if dec < -16384 or dec > 16383:
                        ok = False
                        break
                    err += abs(x - dec) >> 2
                    if err > 0x7FFF:
                        err = 0x7FFF
                    cand_nibs.append(q)
                    cur_old1 = dec
                if ok and err < best_err:
                    best_err = err
                    best_shift = shift
                    best_nibs = cand_nibs
                    best_old1 = cur_old1
            hdr = (best_shift << 4) | (1 << 2) | 0x02 | (0x01 if b == 7 else 0x00)
            out.extend(_pack_brr_block(hdr, best_nibs))
            prev_old1 = best_old1

    assert len(out) == 72
    return bytes(out)


def decode_brr_128(brr_bytes: bytes, n_loops: int = 1) -> List[int]:
    """Bit-exact Sony S-DSP BRR decoder (Filter 0 & Filter 1) for 72-byte 128-sample patch."""
    assert len(brr_bytes) == 72
    old1 = 0
    out: List[int] = []
    for _ in range(n_loops):
        for b in range(8):
            off = b * 9
            hdr = brr_bytes[off]
            shift = (hdr >> 4) & 0x0F
            filt = (hdr >> 2) & 0x03
            assert shift <= 12 and filt in (0, 1)
            for k in range(8):
                byte = brr_bytes[off + 1 + k]
                for nib_u in ((byte >> 4) & 0x0F, byte & 0x0F):
                    q = nib_u - 16 if nib_u >= 8 else nib_u
                    pred = _brr_filter1_pred(old1) if filt == 1 else 0
                    dec = pred + ((q << shift) >> 1)
                    # S-DSP 15-bit signed range check
                    if dec < -16384:
                        dec = -16384
                    elif dec > 16383:
                        dec = 16383
                    old1 = dec
                    out.append(dec)
    return out


def synth_ai_brr_patch(timbre_id: int, bar_idx: int) -> bytes:
    """Engine B entry point: synthesize 72-byte click-free looping Sony BRR patch."""
    pcm = synth_ai_pcm128(timbre_id, bar_idx)
    return encode_brr_128(pcm)


def verify_all_ai_brr_patches() -> Dict[str, Dict[str, float]]:
    """Verify all 8 timbres x 8 breathing phases achieve >28 dB SNR and 0 loop drift."""
    report: Dict[str, Dict[str, float]] = {}
    for tid in range(N_AI_TIMBRES):
        snrs: List[float] = []
        for bidx in range(8):
            pcm = synth_ai_pcm128(tid, bidx)
            brr = encode_brr_128(pcm)
            dec2 = decode_brr_128(brr, n_loops=2)
            assert dec2[:128] == dec2[128:], f"Loop drift on timbre {tid} bar {bidx}!"
            a = np.array(pcm, dtype=np.float64)
            d = np.array(dec2[:128], dtype=np.float64)
            snr = 10.0 * math.log10(float(np.sum(a * a)) / max(1e-9, float(np.sum((a - d) ** 2))))
            assert snr > 28.0, f"Low BRR SNR on {AI_TIMBRE_NAMES[tid]} bar {bidx}: {snr:.2f} dB"
            snrs.append(snr)
        report[AI_TIMBRE_NAMES[tid]] = {
            "min_snr_db": round(min(snrs), 2),
            "mean_snr_db": round(sum(snrs) / len(snrs), 2),
            "max_snr_db": round(max(snrs), 2),
            "loop_drift_samples": 0,
        }
    return report


# =============================================================================
# Engine A: Pure-Integer 1.58-Bit MinGRU + SMUS v2 Binary Format
# =============================================================================


@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]  # [rows][cols] in {-1, 0, +1}
    bias: List[int]           # [rows] int8 in [-127, 127]
    mult_q15: int             # uint16 in [0, 32767]

    def pack(self) -> bytes:
        assert self.cols % 4 == 0
        out = bytearray()
        for r in range(self.rows):
            row = self.weights[r]
            for c in range(0, self.cols, 4):
                byte = 0
                for k in range(4):
                    w = row[c + k]
                    code = 1 if w > 0 else (2 if w < 0 else 0)
                    byte |= code << (2 * k)
                out.append(byte)
        for b in self.bias:
            out.append(clamp_i8(b) & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15 & 0x7FFF))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, rows: int, cols: int) -> Tuple["TernaryBlock", int]:
        assert cols % 4 == 0
        stride = cols // 4
        weights: List[List[int]] = []
        pos = offset
        for _ in range(rows):
            row: List[int] = []
            for _ in range(stride):
                byte = buf[pos]
                pos += 1
                for k in range(4):
                    code = (byte >> (2 * k)) & 0x3
                    row.append(1 if code == 1 else (-1 if code == 2 else 0))
            weights.append(row)
        bias = [struct.unpack_from("<b", buf, pos + r)[0] for r in range(rows)]
        pos += rows
        mult_q15 = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        return cls(rows=rows, cols=cols, weights=weights, bias=bias, mult_q15=mult_q15), pos


@dataclass
class LayerBlocks:
    w_z: TernaryBlock
    w_h: TernaryBlock
    w_o: TernaryBlock
    w_up: TernaryBlock
    w_dn: TernaryBlock

    def pack(self) -> bytes:
        return self.w_z.pack() + self.w_h.pack() + self.w_o.pack() + self.w_up.pack() + self.w_dn.pack()

    @classmethod
    def unpack(cls, buf: bytes, offset: int) -> Tuple["LayerBlocks", int]:
        w_z, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_h, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_o, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_up, offset = TernaryBlock.unpack(buf, offset, D_FF, D_MODEL)
        w_dn, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_FF)
        return cls(w_z=w_z, w_h=w_h, w_o=w_o, w_up=w_up, w_dn=w_dn), offset


def scaled_dot_row(w_row: Sequence[int], vec: Sequence[int], mult_q15: int, bias_i8: int) -> int:
    acc = 0
    for w, v in zip(w_row, vec):
        if w == 1:
            acc += v
        elif w == -1:
            acc -= v
    val = (acc * mult_q15) >> 15
    return clamp_i8(val + bias_i8)


@dataclass
class SMUSModel:
    sigmoid_lut: List[int]
    tanh_lut: List[int]
    exp_luts: List[List[int]]      # [4][256] uint8
    emb: List[List[int]]           # [112][64] int8
    layers: List[LayerBlocks]      # [2]
    lm_head: TernaryBlock          # [96 x 64]

    def forward_layers(self, tok: int, h: List[List[int]]) -> List[int]:
        """Run 2 MinGRU + ReLU FFN layers in-place on persistent h[2][64]; returns x[64]."""
        x = list(self.emb[tok])
        sig = self.sigmoid_lut
        th = self.tanh_lut

        for l in range(N_LAYERS):
            layer = self.layers[l]
            hl = h[l]
            wz_w, wz_b, wz_m = layer.w_z.weights, layer.w_z.bias, layer.w_z.mult_q15
            wh_w, wh_b, wh_m = layer.w_h.weights, layer.w_h.bias, layer.w_h.mult_q15
            for i in range(D_MODEL):
                z_pre = scaled_dot_row(wz_w[i], x, wz_m, wz_b[i])
                h_pre = scaled_dot_row(wh_w[i], x, wh_m, wh_b[i])
                z_u8 = sig[z_pre + 128]
                ht_i8 = th[h_pre + 128]
                num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
                hl[i] = clamp_i8((num >> 8) - 128)

            wo_w, wo_b, wo_m = layer.w_o.weights, layer.w_o.bias, layer.w_o.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wo_w[j], hl, wo_m, wo_b[j]))

            wu_w, wu_b, wu_m = layer.w_up.weights, layer.w_up.bias, layer.w_up.mult_q15
            tmp = [max(0, scaled_dot_row(wu_w[m], x, wu_m, wu_b[m])) for m in range(D_FF)]

            wd_w, wd_b, wd_m = layer.w_dn.weights, layer.w_dn.bias, layer.w_dn.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wd_w[j], tmp, wd_m, wd_b[j]))
        return x

    def step_token(self, tok: int, h: List[List[int]], lo: int = 0, hi: int = M_OUT - 1) -> List[int]:
        """Single-token forward pass computing LM_HEAD strictly on [lo..hi] (all else -128)."""
        x = self.forward_layers(tok, h)
        lm_w, lm_b, lm_m = self.lm_head.weights, self.lm_head.bias, self.lm_head.mult_q15
        logits = [-128] * M_OUT
        for v in range(lo, hi + 1):
            logits[v] = scaled_dot_row(lm_w[v], x, lm_m, lm_b[v])
        return logits

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)
        # Header (64 B): <4s 12B 13H 4B H -> 4 + 12 + 26 + 4 + 2 = 48 B (0x30..0x3F zeros)
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHHHHHHHBBBBH",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_STYLES,
            N_SECTIONS,
            N_PHRASE_POS,
            TOKENS_PER_BAR,
            TOP_K,
            N_TEMPS,
            OFF_MUSIC_TABLES,
            OFF_LUTS,
            OFF_STYLE_META,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            0,  # crc16 placeholder
            TOTAL_BYTES,
            OFF_SDSP_PITCH,
            OFF_SLOT_BOUNDS,
            OFF_FORMANT_TABLES,
            OFF_SIN128,
            OFF_SONG_ARC,
            MIDI_BASE,
            N_PITCHES,
            N_AI_TIMBRES,
            ARC_LEN,
            0,  # flags
        )

        # Music tables (0x0040..0x00FB)
        pos = OFF_CHORD_NOTES
        for notes in CHORD_NOTES:
            buf[pos : pos + 3] = bytes(notes)
            pos += 3
        assert pos == OFF_ARP_PATTERNS

        for pat in ARP_PATTERNS:
            buf[pos : pos + 8] = bytes(pat)
            pos += 8
        assert pos == OFF_DRUM_BEATS

        for beat in DRUM_BEATS:
            buf[pos : pos + 2] = bytes(beat)
            pos += 2
        assert pos == OFF_SLOT_BOUNDS

        for lo, hi in SLOT_BOUNDS:
            buf[pos] = lo
            buf[pos + 1] = hi
            pos += 2
        assert pos == 0x00FC

        # Formant, Breathing LFO, Macro Song Arc, Chord Roots, SIN128 (0x0100..0x01FF)
        pos = OFF_FORMANT_TABLES
        for row in AI_FORMANT_HARM:
            buf[pos : pos + 8] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += 8
        assert pos == OFF_BREATH_LFO

        buf[OFF_BREATH_LFO : OFF_BREATH_LFO + 8] = bytes(v & 0xFF for v in BREATH_LFO)
        buf[OFF_SONG_ARC : OFF_SONG_ARC + 16] = bytes(SONG_ARC_SECTION)
        buf[OFF_SONG_ARC + 16 : OFF_SONG_ARC + 32] = bytes(SONG_ARC_POS)
        buf[OFF_CHORD_ROOT_PC : OFF_CHORD_ROOT_PC + 16] = bytes(CHORD_ROOT_PC)
        buf[OFF_SIN128 : OFF_SIN128 + 128] = bytes(v & 0xFF for v in SIN128_LUT)

        # LUTs (0x0200..0x07FF)
        buf[OFF_SIGMOID : OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH : OFF_TANH + 256] = bytes(x & 0xFF for x in self.tanh_lut)
        assert len(self.exp_luts) == N_TEMPS
        for t_idx in range(N_TEMPS):
            off = OFF_EXP + t_idx * 256
            buf[off : off + 256] = bytes(self.exp_luts[t_idx])

        # Style metadata (0x0800..0x087F)
        pos = OFF_STYLE_META
        for spec in STYLE_SPECS:
            packed = spec.pack()
            assert len(packed) == 16
            buf[pos : pos + 16] = packed
            pos += 16
        assert pos == OFF_SDSP_PITCH

        # S-DSP pitch table (0x0880..0x08DF)
        for i, p in enumerate(SDSP_PITCH_TABLE):
            struct.pack_into("<H", buf, OFF_SDSP_PITCH + 2 * i, p & 0x3FFF)

        # Dynamics volume scale (0x08E0..0x08E3)
        buf[OFF_DYN_VOL : OFF_DYN_VOL + 4] = bytes(DYN_VOL_SCALE)

        # Embeddings (0x0900..0x24FF)
        pos = OFF_EMB
        assert len(self.emb) == VOCAB_SIZE
        for row in self.emb:
            assert len(row) == D_MODEL
            buf[pos : pos + D_MODEL] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += D_MODEL
        assert pos == OFF_LAYERS

        # Layers (0x2500..0x4F93)
        for layer in self.layers:
            packed = layer.pack()
            buf[pos : pos + len(packed)] = packed
            pos += len(packed)
        assert pos == OFF_LM_HEAD

        # LM Head (0x4F94..0x55F5)
        lm_packed = self.lm_head.pack()
        buf[pos : pos + len(lm_packed)] = lm_packed
        pos += len(lm_packed)
        assert pos == TOTAL_BYTES

        # CRC-16/CCITT with 0x1C..0x1D zeroed
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x1C, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "SMUSModel":
        assert len(data) == TOTAL_BYTES, f"Expected {TOTAL_BYTES} B, got {len(data)} B"
        (
            magic, ver, n_layers, d_model, d_ff, vocab, m_out, n_styles,
            n_sec, n_ppos, tok_bar, top_k, n_temps,
            off_mt, off_luts, off_smeta, off_emb, off_layers, off_lm,
            crc_stored, total_b, off_pitch, off_sb, off_fmt, off_sin, off_arc,
            midi_base, n_pitches, n_ai, arc_len, flags,
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHHHHHHBBBBH", data, 0)
        assert magic == MAGIC and ver == VERSION
        assert (n_layers, d_model, d_ff, vocab, m_out, n_styles, n_sec, n_ppos) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_STYLES, N_SECTIONS, N_PHRASE_POS
        )
        assert (tok_bar, top_k, n_temps, midi_base, n_pitches, n_ai, arc_len) == (
            TOKENS_PER_BAR, TOP_K, N_TEMPS, MIDI_BASE, N_PITCHES, N_AI_TIMBRES, ARC_LEN
        )
        assert (off_mt, off_luts, off_smeta, off_emb, off_layers, off_lm, total_b, off_pitch, off_sb, off_fmt, off_sin, off_arc) == (
            OFF_MUSIC_TABLES, OFF_LUTS, OFF_STYLE_META, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD,
            TOTAL_BYTES, OFF_SDSP_PITCH, OFF_SLOT_BOUNDS, OFF_FORMANT_TABLES, OFF_SIN128, OFF_SONG_ARC
        )

        verify_buf = bytearray(data)
        verify_buf[0x1C] = 0
        verify_buf[0x1D] = 0
        crc_calc = crc16_ccitt(bytes(verify_buf))
        assert crc_calc == crc_stored, f"CRC mismatch: calc=0x{crc_calc:04X}, stored=0x{crc_stored:04X}"

        sigmoid_lut = list(data[OFF_SIGMOID : OFF_SIGMOID + 256])
        tanh_lut = [struct.unpack_from("<b", data, OFF_TANH + i)[0] for i in range(256)]
        exp_luts = [list(data[OFF_EXP + t * 256 : OFF_EXP + (t + 1) * 256]) for t in range(N_TEMPS)]

        emb = [
            [struct.unpack_from("<b", data, OFF_EMB + r * D_MODEL + c)[0] for c in range(D_MODEL)]
            for r in range(VOCAB_SIZE)
        ]
        layers: List[LayerBlocks] = []
        pos = OFF_LAYERS
        for _ in range(N_LAYERS):
            lb, pos = LayerBlocks.unpack(data, pos)
            layers.append(lb)
        assert pos == OFF_LM_HEAD
        lm_head, pos = TernaryBlock.unpack(data, pos, M_OUT, D_MODEL)
        assert pos == TOTAL_BYTES

        return cls(
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_luts=exp_luts,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def init_session(seed_u16: int) -> Tuple[List[List[int]], int]:
    """Initialize persistent hidden state h[2][64] and 16-bit Galois LFSR once per song."""
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = (seed_u16 ^ 0x9E37) & 0xFFFF
    if rng == 0:
        rng = 0xACE1
    return h, rng


def lfsr_next(rng: int) -> int:
    lsb = rng & 1
    rng >>= 1
    if lsb:
        rng ^= 0xB400
    return rng & 0xFFFF


def state_crc16(h: List[List[int]]) -> int:
    raw = bytes(v & 0xFF for layer in h for v in layer)
    return crc16_ccitt(raw)


def generate_bar(
    model: SMUSModel,
    style_id: int,
    section_id: int,
    phrase_pos: int,
    temp_idx: int,
    h: List[List[int]],
    rng: int,
) -> Tuple[List[int], int]:
    """Generate one 30-token 5-track bar, updating persistent hidden state h in place.

    Matches SPEC.md §6.3 bit-for-bit.
    """
    assert 0 <= style_id < N_STYLES
    sec = section_id & 3
    ppos = phrase_pos & 3
    exp_lut = model.exp_luts[temp_idx & 3]

    # Step 0 & Step 1: Bar Conditioning Prefixes (<STYLE_id>, <SECTION_id>, layers only, no LFSR)
    model.forward_layers(STYLE_TOK_BASE + style_id, h)
    model.forward_layers(SECTION_TOK_BASE + sec, h)

    tok = POS_TOK_BASE + ppos
    bar_tokens: List[int] = []

    for pos in range(TOKENS_PER_BAR):
        lo, hi = SLOT_BOUNDS[pos]
        logits = model.step_token(tok, h, lo=lo, hi=hi)

        # Top-K selection strictly over [lo..hi] ascending (lower token ID wins ties)
        k_lim = min(TOP_K, hi - lo + 1)
        top_vals: List[int] = []
        top_ids: List[int] = []
        for v in range(lo, hi + 1):
            val = logits[v]
            inserted = False
            for idx in range(len(top_vals)):
                if val > top_vals[idx]:
                    top_vals.insert(idx, val)
                    top_ids.insert(idx, v)
                    inserted = True
                    break
            if not inserted and len(top_vals) < k_lim:
                top_vals.append(val)
                top_ids.append(v)
            if len(top_vals) > k_lim:
                top_vals.pop()
                top_ids.pop()

        max_v = top_vals[0]
        weights = [exp_lut[min(255, max_v - tv)] for tv in top_vals]
        sum_w = sum(weights)

        rng = lfsr_next(rng)
        thresh = ((rng & 0xFF) * sum_w) >> 8
        acc = 0
        chosen = top_ids[-1]
        for idx, w in enumerate(weights):
            acc += w
            if acc > thresh:
                chosen = top_ids[idx]
                break

        bar_tokens.append(chosen)
        tok = chosen

    # Step 32: Bar Tail State Commit (commits final bar token into persistent h)
    model.forward_layers(bar_tokens[TOKENS_PER_BAR - 1], h)
    return bar_tokens, rng


def generate_stream(
    model: SMUSModel,
    styles: Sequence[int],
    seed_u16: int = 0,
    temp_idx: int = 1,
    sections: Optional[Sequence[int]] = None,
    phrase_positions: Optional[Sequence[int]] = None,
) -> Tuple[List[List[int]], int, List[int]]:
    """Generate a multi-bar infinite macro-arc stream with persistent hidden state h.

    Defaults to the 16-bar SONG_ARC_SECTION / SONG_ARC_POS cycle when sections/positions omitted.
    Returns (bars, rng_after, per_bar_state_crcs).
    """
    h, rng = init_session(seed_u16)
    bars: List[List[int]] = []
    state_crcs: List[int] = []
    for bar_idx, s_id in enumerate(styles):
        arc_i = bar_idx & 15
        sec = SONG_ARC_SECTION[arc_i] if sections is None else sections[bar_idx]
        ppos = SONG_ARC_POS[arc_i] if phrase_positions is None else phrase_positions[bar_idx]
        bar, rng = generate_bar(model, s_id, sec, ppos, temp_idx, h, rng)
        bars.append(bar)
        state_crcs.append(state_crc16(h))
    return bars, rng, state_crcs


# =============================================================================
# 5-Track Bar Decoder & Macro-Arc Musicality Evaluator
# =============================================================================


def decode_bar(bar: Sequence[int]) -> Dict[str, object]:
    """Decode a 30-token SMUS v2 bar into structured 5-track orchestral events."""
    assert len(bar) == TOKENS_PER_BAR
    for pos, (lo, hi) in enumerate(SLOT_BOUNDS):
        assert lo <= bar[pos] <= hi, f"Slot {pos} token {bar[pos]} out of [{lo}, {hi}]"

    c1 = bar[0] - CHORD_BASE
    c2 = bar[1] - CHORD_BASE
    arp_mode = bar[2] - ARP_BASE
    dyn = bar[3] - DYN_BASE
    ai_timbre = bar[4] - TIMBRE_BASE
    ai_role = bar[5] - VOICEROLE_BASE

    drum_steps: List[int] = []
    for b in range(4):
        d_id = bar[6 + b] - DRUM_BASE
        drum_steps.append(DRUM_BEATS[d_id][0])
        drum_steps.append(DRUM_BEATS[d_id][1])

    bass_steps: List[Tuple[str, Optional[int]]] = []
    for s in range(8):
        t = bar[10 + s]
        if t == BASS_HOLD:
            bass_steps.append(("hold", None))
        elif t == BASS_REST:
            bass_steps.append(("rest", None))
        else:
            bass_steps.append(("note", BASS_MIDI_MIN + (t - BASS_NOTE_BASE)))

    lead_steps: List[Tuple[str, Optional[int]]] = []
    for s in range(8):
        t = bar[18 + s]
        if t == LEAD_HOLD:
            lead_steps.append(("hold", None))
        elif t == LEAD_REST:
            lead_steps.append(("rest", None))
        else:
            lead_steps.append(("note", LEAD_MIDI_MIN + (t - LEAD_NOTE_BASE)))

    lead_expr: List[int] = [bar[26 + b] - EXPR_BASE for b in range(4)]

    arp_events: List[Tuple[int, List[int]]] = []
    pat = ARP_PATTERNS[arp_mode]
    for s in range(8):
        ch = c1 if s < 4 else c2
        notes = CHORD_NOTES[ch]
        cmd = pat[s]
        if s == 4 and cmd == 0x10 and c2 != c1:
            cmd = 0x07
        if cmd == 0x10:
            arp_events.append((0x10, []))
        elif cmd == 0x00:
            arp_events.append((0x00, []))
        else:
            oct_off = 12 if (cmd & 0x08) else 0
            voiced: List[int] = []
            if cmd & 0x01:
                voiced.append(notes[0] + oct_off)
            if cmd & 0x02:
                voiced.append(notes[1] + oct_off)
            if cmd & 0x04:
                voiced.append(notes[2] + oct_off)
            arp_events.append((cmd, voiced))

    # Deterministic Live AI BRR Vocal Choir / Counter-Voice events: 8 steps of (act, midi)
    n1 = CHORD_NOTES[c1]
    n2 = CHORD_NOTES[c2]
    choir_steps: List[Tuple[str, Optional[int]]] = [("rest", None)] * 8
    if ai_role == 1:  # SUSTAINED_HARMONY
        m1 = to_choir_midi(n1[2])
        m2 = to_choir_midi(n2[2])
        choir_steps = [
            ("note", m1), ("hold", None), ("hold", None), ("hold", None),
            ("note", m2) if c2 != c1 else ("hold", None), ("hold", None), ("hold", None), ("hold", None),
        ]
    elif ai_role == 2:  # SOARING_COUNTER
        choir_steps = [
            ("note", to_choir_midi(n1[1])), ("hold", None),
            ("note", to_choir_midi(n1[2])), ("hold", None),
            ("note", to_choir_midi(n2[0] + 12)), ("hold", None),
            ("note", to_choir_midi(n2[1])), ("hold", None),
        ]
    elif ai_role == 3:  # CHOIR_SWELL
        choir_steps = [
            ("swell", to_choir_midi(n1[2])), ("hold", None), ("hold", None), ("hold", None),
            ("swell", to_choir_midi(n2[1])), ("hold", None), ("hold", None), ("hold", None),
        ]

    return {
        "chord_h1": c1,
        "chord_h2": c2,
        "chord_h1_name": CHORD_NAMES[c1],
        "chord_h2_name": CHORD_NAMES[c2],
        "arp_mode": arp_mode,
        "arp_name": ARP_NAMES[arp_mode],
        "dyn": dyn,
        "dyn_name": DYN_NAMES[dyn],
        "ai_timbre": ai_timbre,
        "ai_timbre_name": AI_TIMBRE_NAMES[ai_timbre],
        "ai_role": ai_role,
        "ai_role_name": AI_VOICE_ROLE_NAMES[ai_role],
        "drum_steps": drum_steps,
        "bass_steps": bass_steps,
        "lead_steps": lead_steps,
        "lead_expr": lead_expr,
        "lead_expr_names": [EXPR_NAMES[e] for e in lead_expr],
        "arp_events": arp_events,
        "choir_steps": choir_steps,
    }


def evaluate_stream(
    bars: Sequence[Sequence[int]],
    styles: Sequence[int],
    sections: Optional[Sequence[int]] = None,
) -> Dict[str, float]:
    """Evaluate consonance, macro-arc section energy contrast, choir/expression craft & uniqueness."""
    assert len(bars) == len(styles) and len(bars) > 0
    n_bars = len(bars)
    secs = [SONG_ARC_SECTION[i & 15] for i in range(n_bars)] if sections is None else list(sections)

    total_lead_notes = 0
    scale_ok_lead = 0
    total_bass_notes = 0
    bass_scale_ok = 0
    bass_harm_ok = 0
    chord_style_ok = 0
    non_silent_bars = 0
    fill_count = 0
    fill_hits = 0
    lead_pitches_per_bar: List[int] = []
    lead_holds = 0
    lead_rests = 0
    lead_attacks = 0
    expr_non_straight = 0
    ai_active_bars = 0
    ai_timbres_used = set()

    # Macro-arc section energy tracking (compare INTRO/BRIDGE vs CHORUS!)
    sec_energy: Dict[int, List[float]] = {0: [], 1: [], 2: [], 3: []}
    sec_dyn: Dict[int, List[int]] = {0: [], 1: [], 2: [], 3: []}
    sec_choir: Dict[int, List[int]] = {0: [], 1: [], 2: [], 3: []}
    sec_lead_mean_pitch: Dict[int, List[float]] = {0: [], 1: [], 2: [], 3: []}

    for idx, (bar, s_id, sec_id) in enumerate(zip(bars, styles, secs)):
        dec = decode_bar(bar)
        spec = STYLE_SPECS[s_id]
        scale_set = set(spec.scale_pcs)
        allowed_chords = set(spec.allowed_chords)

        c1, c2 = int(dec["chord_h1"]), int(dec["chord_h2"])
        if c1 in allowed_chords:
            chord_style_ok += 1
        if c2 in allowed_chords:
            chord_style_ok += 1

        c1_pcs = set(CHORD_FULL_PCS[c1])
        c2_pcs = set(CHORD_FULL_PCS[c2])

        bar_lead_pitches: List[int] = []
        for s, (act, midi) in enumerate(dec["lead_steps"]):
            ch_pcs = c1_pcs if s < 4 else c2_pcs
            if act == "note" and midi is not None:
                lead_attacks += 1
                total_lead_notes += 1
                pc = midi % 12
                bar_lead_pitches.append(midi)
                if pc in scale_set or pc in ch_pcs:
                    scale_ok_lead += 1
            elif act == "hold":
                lead_holds += 1
            else:
                lead_rests += 1

        for s, (act, midi) in enumerate(dec["bass_steps"]):
            ch_pcs = c1_pcs if s < 4 else c2_pcs
            if act == "note" and midi is not None:
                total_bass_notes += 1
                pc = midi % 12
                if pc in ch_pcs or pc in scale_set:
                    bass_scale_ok += 1
                # Strong beats (0, 2, 4, 6) should be chord tones; passing tones allowed on offbeats (especially step 7)
                if pc in ch_pcs or (s in (3, 7) and pc in scale_set):
                    bass_harm_ok += 1

        if len(bar_lead_pitches) > 0:
            non_silent_bars += 1
            sec_lead_mean_pitch[sec_id].append(sum(bar_lead_pitches) / len(bar_lead_pitches))
        lead_pitches_per_bar.append(len(set(bar_lead_pitches)))

        expr_list: List[int] = dec["lead_expr"]  # type: ignore[assignment]
        expr_non_straight += sum(1 for e in expr_list if e != 0)

        ai_role = int(dec["ai_role"])
        ai_timbre = int(dec["ai_timbre"])
        if ai_role != 0:
            ai_active_bars += 1
            ai_timbres_used.add(ai_timbre)

        # Compute bar musical energy index (dynamics + drum density + choir presence)
        dyn = int(dec["dyn"])
        drum_hits = sum(1 for m in dec["drum_steps"] if m != 0)  # type: ignore[arg-type]
        kick_snare = sum(1 for m in dec["drum_steps"] if (m & 0x03) != 0)  # type: ignore[arg-type]
        bar_energy = dyn * 1.5 + (kick_snare / 4.0) + (0.6 if ai_role in (2, 3) else (0.3 if ai_role == 1 else 0.0)) + (drum_hits / 16.0)
        sec_energy[sec_id].append(bar_energy)
        sec_dyn[sec_id].append(dyn)
        sec_choir[sec_id].append(1 if ai_role != 0 else 0)

        if SONG_ARC_POS[idx & 15] == 3:
            fill_count += 1
            d_b2 = bar[8] - DRUM_BASE
            d_b3 = bar[9] - DRUM_BASE
            if d_b3 in (5, 6) or d_b2 in (5, 6) or c1 != c2:
                fill_hits += 1

    unique_bars = len({tuple(b) for b in bars})
    unique_lead_bars = len({tuple(b[18:26]) for b in bars})
    adj_repeats = sum(1 for i in range(1, n_bars) if tuple(bars[i]) == tuple(bars[i - 1]))

    scale_consonance = (scale_ok_lead + bass_scale_ok) / max(1, total_lead_notes + total_bass_notes)
    lead_scale_acc = scale_ok_lead / max(1, total_lead_notes)
    bass_harm_acc = bass_harm_ok / max(1, total_bass_notes)
    style_chord_acc = chord_style_ok / (2.0 * n_bars)

    # Section energy contrast: fraction of (quiet_bar in INTRO/BRIDGE, chorus_bar in CHORUS) where CHORUS > quiet!
    quiet_e = sec_energy[0] + sec_energy[3]
    chorus_e = sec_energy[2]
    if quiet_e and chorus_e:
        pairs_ok = sum(1 for ce in chorus_e for qe in quiet_e if ce > qe)
        section_contrast_rate = pairs_ok / float(len(chorus_e) * len(quiet_e))
        mean_quiet_e = sum(quiet_e) / len(quiet_e)
        mean_chorus_e = sum(chorus_e) / len(chorus_e)
    else:
        section_contrast_rate = 1.0
        mean_quiet_e = 0.0
        mean_chorus_e = 0.0

    mean_verse_dyn = sum(sec_dyn[1]) / max(1, len(sec_dyn[1]))
    mean_chorus_dyn = sum(sec_dyn[2]) / max(1, len(sec_dyn[2]))
    mean_intro_dyn = sum(sec_dyn[0]) / max(1, len(sec_dyn[0]))
    mean_bridge_dyn = sum(sec_dyn[3]) / max(1, len(sec_dyn[3]))

    return {
        "n_bars": n_bars,
        "scale_consonance": round(scale_consonance, 4),
        "lead_scale_acc": round(lead_scale_acc, 4),
        "bass_chord_acc": round(bass_harm_acc, 4),
        "style_chord_acc": round(style_chord_acc, 4),
        "section_energy_contrast": round(section_contrast_rate, 4),
        "mean_quiet_energy": round(mean_quiet_e, 2),
        "mean_chorus_energy": round(mean_chorus_e, 2),
        "mean_dyn_intro_verse_bridge_chorus": [
            round(mean_intro_dyn, 2),
            round(mean_verse_dyn, 2),
            round(mean_bridge_dyn, 2),
            round(mean_chorus_dyn, 2),
        ],
        "unique_bar_ratio": round(unique_bars / n_bars, 4),
        "unique_lead_ratio": round(unique_lead_bars / n_bars, 4),
        "adjacent_repeat_rate": round(adj_repeats / max(1, n_bars - 1), 4),
        "non_silent_bar_rate": round(non_silent_bars / n_bars, 4),
        "avg_distinct_lead_pitches": round(sum(lead_pitches_per_bar) / n_bars, 2),
        "lead_attack_ratio": round(lead_attacks / (8.0 * n_bars), 4),
        "lead_hold_ratio": round(lead_holds / (8.0 * n_bars), 4),
        "lead_rest_ratio": round(lead_rests / (8.0 * n_bars), 4),
        "lead_expr_rate": round(expr_non_straight / (4.0 * n_bars), 4),
        "ai_choir_active_rate": round(ai_active_bars / n_bars, 4),
        "ai_timbres_used_count": len(ai_timbres_used),
        "turnaround_fill_rate": round(fill_hits / max(1, fill_count), 4),
    }


# =============================================================================
# Lush 16-Bit SNES S-DSP Stereo WAV Renderer (32 kHz + Live AI BRR + 16th Expr)
# =============================================================================


def _midi_freq(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _synth_voice_wave(
    patch: int,
    freq: float,
    n_samp: int,
    sr: int,
    is_bass: bool = False,
    expr_mode: int = 0,
    slide_from_freq: Optional[float] = None,
) -> np.ndarray:
    t = np.arange(n_samp, dtype=np.float32) / float(sr)
    if is_bass:
        ph = 2.0 * np.pi * freq * t
        if patch in (0, 2, 3):  # TRI_BASS / SUB_SINE / MOOG_BASS
            sig = 0.74 * np.sin(ph) + 0.22 * np.sin(2.0 * ph) + 0.08 * np.sin(3.0 * ph)
            env = np.minimum(1.0, t / 0.006) * np.exp(-t * 2.0)
        elif patch in (1, 6):  # PICK_BASS / SAW_BASS
            sig = 0.55 * np.sin(ph) + 0.30 * np.sin(2.0 * ph) + 0.16 * np.sin(3.0 * ph) + 0.09 * np.sin(4.0 * ph)
            env = np.minimum(1.0, t / 0.003) * np.exp(-t * 3.5)
        elif patch == 5:  # PIZZ_BASS
            sig = 0.78 * np.sin(ph) + 0.20 * np.sin(2.0 * ph)
            env = np.minimum(1.0, t / 0.004) * np.exp(-t * 6.0)
        else:  # CONTRABASS / TUBA
            sig = 0.65 * np.sin(ph) + 0.28 * np.sin(2.0 * ph) + 0.14 * np.sin(3.0 * ph)
            env = np.minimum(1.0, t / 0.014) * np.exp(-t * 1.6)
        return (sig * env).astype(np.float32)

    # Expressive frequency trajectory for Lead (VIBRATO / SLIDE_SWELL!)
    f_arr = np.full(n_samp, freq, dtype=np.float32)
    if expr_mode == 3 and slide_from_freq is not None:  # SLIDE_SWELL: 55ms smooth portamento
        slide_n = min(n_samp, int(sr * 0.055))
        if slide_n > 1:
            f_arr[:slide_n] = np.linspace(slide_from_freq, freq, slide_n, dtype=np.float32)

    if expr_mode == 1:  # VIBRATO: lush delayed 6 Hz SNES LFO
        vib_depth = 0.0115 * np.minimum(1.0, np.maximum(0.0, (t - 0.055) / 0.09))
        f_arr = f_arr * (1.0 + vib_depth * np.sin(2.0 * np.pi * 6.0 * t))
    else:
        vib_depth = 0.0035 * np.minimum(1.0, t / 0.14)
        f_arr = f_arr * (1.0 + vib_depth * np.sin(2.0 * np.pi * 5.4 * t))

    ph_v = np.cumsum(2.0 * np.pi * f_arr / float(sr), dtype=np.float64).astype(np.float32)
    ph = 2.0 * np.pi * freq * t

    if patch == 0:  # PULSE (Overworld JRPG hero lead)
        sig = 0.54 * np.sin(ph_v) + 0.28 * np.sin(2.0 * ph_v) + 0.18 * np.sin(3.0 * ph_v) + 0.09 * np.sin(5.0 * ph_v)
        env = np.minimum(1.0, t / 0.008) * np.exp(-t * 1.15)
    elif patch == 1:  # SAW_GTR (Boss crunchy overdrive lead)
        sig = (
            0.48 * np.sin(ph_v) + 0.30 * np.sin(2.0 * ph_v) + 0.22 * np.sin(3.0 * ph_v)
            + 0.15 * np.sin(4.0 * ph_v) + 0.10 * np.sin(5.0 * ph_v)
        )
        sig = np.tanh(sig * 1.45)
        env = np.minimum(1.0, t / 0.005) * np.exp(-t * 1.35)
    elif patch == 2:  # FLUTE (Water airy breathy woodwind)
        sig = 0.80 * np.sin(ph_v) + 0.16 * np.sin(2.0 * ph_v) + 0.06 * np.sin(3.0 * ph_v)
        env = np.minimum(1.0, t / 0.030) * np.exp(-t * 0.95)
    elif patch == 3:  # BELL (Starlight crystal celesta)
        sig = 0.68 * np.sin(ph_v) + 0.24 * np.sin(2.0 * ph_v) * np.exp(-t * 4.5) + 0.16 * np.sin(3.004 * ph) * np.exp(-t * 7.5)
        env = np.minimum(1.0, t / 0.004) * np.exp(-t * 2.4)
    elif patch == 4:  # ORGAN (Dungeon gothic pipe organ)
        sig = 0.52 * np.sin(ph_v) + 0.30 * np.sin(2.0 * ph_v) + 0.18 * np.sin(3.0 * ph_v) + 0.16 * np.sin(4.0 * ph_v)
        env = np.minimum(1.0, t / 0.012) * np.exp(-t * 0.6)
    elif patch == 5:  # OCARINA (Forest warm hollow ocarina)
        sig = 0.82 * np.sin(ph_v) + 0.12 * np.sin(3.0 * ph_v)
        env = np.minimum(1.0, t / 0.018) * np.exp(-t * 1.2)
    elif patch == 6:  # SYNTH (Cyber bright supersaw-lite)
        sig = (
            0.46 * np.sin(ph_v) + 0.28 * np.sin(2.0 * ph_v + 0.4)
            + 0.20 * np.sin(3.0 * ph_v) + 0.14 * np.sin(4.0 * ph_v)
        )
        env = np.minimum(1.0, t / 0.006) * np.exp(-t * 1.5)
    else:  # 7: BRASS (Victory fanfare French horn / trumpet)
        bright = np.minimum(1.0, t / 0.032)
        sig = 0.50 * np.sin(ph_v) + (0.32 * bright) * np.sin(2.0 * ph_v) + (0.20 * bright) * np.sin(3.0 * ph_v) + (0.10 * bright) * np.sin(4.0 * ph_v)
        env = np.minimum(1.0, t / 0.015) * np.exp(-t * 0.9)

    if expr_mode == 3:  # SLIDE_SWELL: expressive dynamic swell
        env = env * (0.65 + 0.40 * np.minimum(1.0, t / 0.12))
    return (sig * env).astype(np.float32)


def _synth_ai_brr_voice(
    brr_bytes: bytes,
    midi: int,
    n_samp: int,
    sr: int,
    is_swell: bool = False,
) -> np.ndarray:
    """Render Voice 4 directly by wavetable-playing the live SuperFX-decoded 72-byte BRR!"""
    tbl = np.array(decode_brr_128(brr_bytes, n_loops=1), dtype=np.float32) / 14336.0
    freq = _midi_freq(midi)
    t = np.arange(n_samp, dtype=np.float32) / float(sr)
    # Lush choir vibrato (5.2 Hz subtle pitch shimmer)
    vib = 1.0 + 0.0055 * np.sin(2.0 * np.pi * 5.2 * t) * np.minimum(1.0, t / 0.16)
    phase = np.cumsum((freq * 128.0 * vib) / float(sr), dtype=np.float64) % 128.0
    idx0 = phase.astype(np.int32)
    frac = (phase - idx0).astype(np.float32)
    idx1 = (idx0 + 1) & 127
    sig = tbl[idx0] * (1.0 - frac) + tbl[idx1] * frac

    if is_swell:
        # Cathedral crescendo bloom
        attack = np.minimum(1.0, t / 0.22) ** 1.4
        env = attack * (0.95 - 0.15 * np.minimum(1.0, t / 1.2))
    else:
        attack = np.minimum(1.0, t / 0.065)
        env = attack * np.exp(-t * 0.55)
    return (sig * env).astype(np.float32)


def _synth_drum(mask: int, sr: int, rng_np: np.random.Generator) -> np.ndarray:
    n_samp = int(sr * 0.22)
    out = np.zeros(n_samp, dtype=np.float32)
    t = np.arange(n_samp, dtype=np.float32) / float(sr)
    if mask & 0x01:  # KICK
        f_inst = 46.0 + 132.0 * np.exp(-t * 36.0)
        ph = np.cumsum(2.0 * np.pi * f_inst / sr)
        out += 0.88 * np.sin(ph).astype(np.float32) * np.exp(-t * 15.0)
    if mask & 0x02:  # SNARE
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        body = np.sin(2.0 * np.pi * 185.0 * t) * np.exp(-t * 28.0)
        out += 0.44 * noise * np.exp(-t * 20.0) + 0.34 * body
    if mask & 0x04:  # HAT / SHAKER
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        hp = np.diff(noise, prepend=0.0)
        out += 0.19 * hp * np.exp(-t * 56.0)
    if mask & 0x08:  # CRASH
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        hp = np.diff(noise, prepend=0.0)
        out += 0.30 * hp * np.exp(-t * 9.0)
    if mask & 0x10:  # TOM
        f_inst = 88.0 + 95.0 * np.exp(-t * 22.0)
        ph = np.cumsum(2.0 * np.pi * f_inst / sr)
        out += 0.58 * np.sin(ph).astype(np.float32) * np.exp(-t * 14.0)
    if mask & 0x20:  # RIMSHOT / WOODBLOCK (delicate Intro/Water/Bridge)
        rim = np.sin(2.0 * np.pi * 760.0 * t) * np.exp(-t * 85.0) + 0.4 * np.sin(2.0 * np.pi * 1420.0 * t) * np.exp(-t * 110.0)
        out += 0.30 * rim.astype(np.float32)
    return out


def render_bars_to_wav(
    bars: Sequence[Sequence[int]],
    styles: Sequence[int],
    out_path: Path,
    sr: int = 32000,
) -> Path:
    """Render a multi-bar SMUS v2 stream to lush 32 kHz 16-bit stereo SNES WAV.

    Includes live SuperFX-synthesized 72-byte BRR vocal choir/formant Voice 4,
    16th-note lead GRACE_RUN / VIBRATO / SLIDE_SWELL, and cross-fed stereo FIR echo.
    """
    assert len(bars) == len(styles) and len(bars) > 0
    rng_np = np.random.default_rng(1993)

    bar_step_samps: List[int] = [int(round(sr * 30.0 / STYLE_SPECS[s].bpm)) for s in styles]
    total_samps = sum(st * 8 for st in bar_step_samps) + int(sr * 1.4)

    dry_l = np.zeros(total_samps, dtype=np.float32)
    dry_r = np.zeros(total_samps, dtype=np.float32)
    wet_in_l = np.zeros(total_samps, dtype=np.float32)
    wet_in_r = np.zeros(total_samps, dtype=np.float32)

    def add_stereo(buf_l, buf_r, pos, wave_arr, gain_l, gain_r, echo_send=0.0):
        end = min(total_samps, pos + len(wave_arr))
        ln = end - pos
        if ln <= 0:
            return
        seg = wave_arr[:ln]
        buf_l[pos:end] += seg * gain_l
        buf_r[pos:end] += seg * gain_r
        if echo_send > 0.0:
            wet_in_l[pos:end] += seg * (gain_l * echo_send)
            wet_in_r[pos:end] += seg * (gain_r * echo_send)

    # (start, dur, midi, gain, patch, expr_mode, slide_from_midi)
    lead_events: List[Tuple[int, int, int, float, int, int, Optional[int]]] = []
    bass_events: List[Tuple[int, int, int, float, int]] = []
    chord_events: List[Tuple[int, int, int, float, int, float]] = []
    # (start, dur, midi, gain, brr_bytes, is_swell)
    choir_events: List[Tuple[int, int, int, float, bytes, bool]] = []

    cursor = 0
    cur_lead: Optional[List[object]] = None
    cur_bass: Optional[List[object]] = None
    last_lead_midi: Optional[int] = None

    for bar_i, (bar, s_id) in enumerate(zip(bars, styles)):
        spec = STYLE_SPECS[s_id]
        dec = decode_bar(bar)
        st_len = bar_step_samps[bar_i]
        dyn_scale = DYN_VOL_SCALE[int(dec["dyn"])] / 127.0

        lead_g = (spec.lead_vol / 127.0) * dyn_scale * 0.34
        bass_g = (spec.bass_vol / 127.0) * dyn_scale * 0.31
        chord_g = (spec.chord_vol / 127.0) * dyn_scale * 0.13
        choir_g = (0.72 + 0.28 * dyn_scale) * dyn_scale * 0.22
        drum_g = (spec.drum_vol / 127.0) * dyn_scale * 0.26

        # Live SuperFX-synthesized 72-byte BRR vocal/timbre patch for this bar!
        ai_timbre = int(dec["ai_timbre"])
        ai_role = int(dec["ai_role"])
        brr_patch = synth_ai_brr_patch(ai_timbre, bar_i)
        expr_list: List[int] = dec["lead_expr"]  # type: ignore[assignment]
        lead_steps: List[Tuple[str, Optional[int]]] = dec["lead_steps"]  # type: ignore[assignment]

        # Choir track events for this bar (Voice 4)
        if ai_role != 0:
            csteps: List[Tuple[str, Optional[int]]] = dec["choir_steps"]  # type: ignore[assignment]
            for s in range(8):
                c_act, c_m = csteps[s]
                if c_act in ("note", "swell") and c_m is not None:
                    hold_s = 1
                    for k in range(s + 1, 8):
                        if csteps[k][0] == "hold":
                            hold_s += 1
                        else:
                            break
                    choir_events.append((cursor + s * st_len, int(st_len * (hold_s + 0.15)), c_m, choir_g, brr_patch, c_act == "swell"))

        for s in range(8):
            pos = cursor + s * st_len
            beat = s >> 1
            b_expr = expr_list[beat]

            # Lead with 16th-note GRACE_RUN / VIBRATO / SLIDE_SWELL
            act, midi = lead_steps[s]
            if act == "note" and midi is not None:
                if cur_lead is not None:
                    lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
                slide_from = last_lead_midi if (b_expr == 3 and (s & 1) == 0) else None
                if b_expr == 3 and (s & 1) == 0 and slide_from is None:
                    slide_from = midi - 2
                # GRACE_RUN on even 8th step: insert expressive 16th passing pickup at pos + st_len//2
                if b_expr == 2 and (s & 1) == 0 and s + 1 < 8:
                    nxt_act, nxt_m = lead_steps[s + 1]
                    half_st = st_len // 2
                    lead_events.append((pos, half_st, midi, lead_g, spec.lead_patch, 0, None))
                    if nxt_act == "note" and nxt_m is not None and abs(nxt_m - midi) >= 2:
                        grace_m = (midi + nxt_m) // 2
                    else:
                        grace_m = min(84, midi + 2)
                    cur_lead = [pos + half_st, st_len - half_st, grace_m, lead_g * 0.88, spec.lead_patch, 0, None]
                    last_lead_midi = grace_m
                else:
                    cur_lead = [pos, st_len, midi, lead_g, spec.lead_patch, b_expr, slide_from]
                    last_lead_midi = midi
            elif act == "hold" and cur_lead is not None:
                cur_lead[1] = int(cur_lead[1]) + st_len
                if b_expr == 1:  # Promote sustained note to VIBRATO!
                    cur_lead[5] = 1
            elif act == "rest":
                if cur_lead is not None:
                    lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
                    cur_lead = None

            # Bass
            b_act, b_midi = dec["bass_steps"][s]  # type: ignore[index]
            if b_act == "note" and b_midi is not None:
                if cur_bass is not None:
                    bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]
                cur_bass = [pos, st_len, b_midi, bass_g, spec.bass_patch]
            elif b_act == "hold" and cur_bass is not None:
                cur_bass[1] = int(cur_bass[1]) + st_len
            elif b_act == "rest":
                if cur_bass is not None:
                    bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]
                    cur_bass = None

            # Chord / Arp
            cmd, voiced = dec["arp_events"][s]  # type: ignore[index]
            if voiced:
                hold_steps = 1
                for k in range(s + 1, 8):
                    nxt_cmd, _ = dec["arp_events"][k]  # type: ignore[index]
                    if nxt_cmd == 0x10:
                        hold_steps += 1
                    else:
                        break
                dur = int(st_len * (hold_steps + 0.15))
                pans = (-0.38, 0.04, 0.38)
                for vi, nm in enumerate(voiced):
                    chord_events.append((pos, dur, nm, chord_g, spec.chord_patch, pans[vi % 3]))

            # Drums
            dmask = int(dec["drum_steps"][s])  # type: ignore[index]
            if dmask:
                dw = _synth_drum(dmask, sr, rng_np)
                add_stereo(dry_l, dry_r, pos, dw, drum_g, drum_g, echo_send=0.14)

        cursor += 8 * st_len

    if cur_lead is not None:
        lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
    if cur_bass is not None:
        bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]

    for pos, dur, midi, gain, patch, expr_m, slide_m in lead_events:
        sf = _midi_freq(slide_m) if slide_m is not None else None
        w = _synth_voice_wave(patch, _midi_freq(midi), dur + int(sr * 0.045), sr, is_bass=False, expr_mode=expr_m, slide_from_freq=sf)
        fade = min(int(sr * 0.025), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain * 0.94, gain * 1.06, echo_send=0.78)

    for pos, dur, midi, gain, patch in bass_events:
        w = _synth_voice_wave(patch, _midi_freq(midi), dur + int(sr * 0.02), sr, is_bass=True)
        fade = min(int(sr * 0.015), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain, gain, echo_send=0.10)

    for pos, dur, midi, gain, patch, pan in chord_events:
        cp = 3 if patch in (3, 5) else (2 if patch in (2, 4) else 0)
        w = _synth_voice_wave(cp, _midi_freq(midi), dur + int(sr * 0.05), sr, is_bass=False)
        fade = min(int(sr * 0.03), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain * (1.0 - pan), gain * (1.0 + pan), echo_send=0.82)

    # Render Live AI-Synthesized BRR Vocal Choir / Formant Voice (stereo wide halo!)
    for pos, dur, midi, gain, brr_b, is_sw in choir_events:
        w = _synth_ai_brr_voice(brr_b, midi, dur + int(sr * 0.08), sr, is_swell=is_sw)
        fade = min(int(sr * 0.055), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain * 1.12, gain * 0.88, echo_send=0.95)

    # Authentic SNES S-DSP Stereo Feedback FIR Echo
    ref_spec = STYLE_SPECS[styles[0]]
    delay_samps = max(512, int(sr * (ref_spec.echo_delay * 0.042)))
    fb = min(0.68, ref_spec.echo_fb / 100.0)
    evol = min(0.56, ref_spec.echo_vol / 92.0)
    echo_l = wet_in_l.copy()
    echo_r = wet_in_r.copy()
    tap_l = wet_in_l.copy()
    tap_r = wet_in_r.copy()
    for rep in range(1, 6):
        shift = delay_samps * rep
        if shift >= total_samps:
            break
        att = fb ** rep
        lp_l = 0.25 * np.roll(tap_l, 1) + 0.5 * tap_l + 0.25 * np.roll(tap_l, -1)
        lp_r = 0.25 * np.roll(tap_r, 1) + 0.5 * tap_r + 0.25 * np.roll(tap_r, -1)
        if rep % 2 == 1:
            echo_l[shift:] += lp_r[:-shift] * att
            echo_r[shift:] += lp_l[:-shift] * att
        else:
            echo_l[shift:] += lp_l[:-shift] * att
            echo_r[shift:] += lp_r[:-shift] * att
        tap_l, tap_r = lp_l, lp_r

    mix_l = np.tanh((dry_l + evol * echo_l) * 1.15) * 0.90
    mix_r = np.tanh((dry_r + evol * echo_r) * 1.15) * 0.90

    stereo = np.empty((total_samps, 2), dtype=np.int16)
    stereo[:, 0] = np.clip(mix_l * 32767.0, -32767, 32767).astype(np.int16)
    stereo[:, 1] = np.clip(mix_r * 32767.0, -32767, 32767).astype(np.int16)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())
    return out_path


# =============================================================================
# Piano-Roll + 16-Bar Macro Arc + Live AI-BRR Waveform Showcase PNG Renderer
# =============================================================================


def render_piano_roll_showcase(
    macro_arc_bars: List[List[int]],
    macro_arc_style: int,
    style_streams: Dict[int, List[List[int]]],
    morph_bars: List[List[int]],
    morph_styles: List[int],
    out_path: Path,
) -> Path:
    """Render SMUS v2 showcase: 16-bar macro arc + choir track, 8 live BRR waveforms, 8 styles & live morph."""
    cols = 2
    rows = 4
    panel_w = 560
    panel_h = 160
    pad = 14
    header_h = 56
    macro_h = 200
    brr_h = 112
    morph_h = 172

    img_w = cols * panel_w + (cols + 1) * pad
    img_h = header_h + pad + macro_h + pad + brr_h + pad + rows * (panel_h + pad) + morph_h + pad

    img = Image.new("RGB", (img_w, img_h), (9, 11, 20))
    draw = ImageDraw.Draw(img)

    # Top title banner
    draw.rectangle([0, 0, img_w, header_h], fill=(15, 20, 36))
    draw.line([0, header_h - 1, img_w, header_h - 1], fill=(64, 88, 136), width=2)
    draw.text(
        (pad, 10),
        "SNES AI SYMPHONY (SMUS v2) - 5-TRACK 1.58-BIT MinGRU + LIVE ON-CHIP SUPERFX FORMANT BRR SYNTH",
        fill=(252, 246, 220),
    )
    draw.text(
        (pad, 31),
        "22.0 KB Single Bank | 30 tok/bar | 16-Bar Macro Arc | BRIGHT=Lead  MAGENTA=Live AI BRR Choir  TEAL=Chord/Arp  GOLD=Bass  RED=Drums",
        fill=(154, 182, 220),
    )

    sec_colors = {
        0: (88, 160, 224),   # INTRO
        1: (88, 212, 136),   # VERSE
        2: (252, 196, 68),   # CHORUS
        3: (212, 116, 248),  # BRIDGE
    }

    def draw_roll_panel(
        x0: int,
        y0: int,
        pw: int,
        ph: int,
        title: str,
        bars: Sequence[Sequence[int]],
        styles: Sequence[int],
        accent_rgb: Tuple[int, int, int],
        bg_rgb: Tuple[int, int, int],
        show_sections: bool = False,
    ) -> None:
        draw.rectangle([x0, y0, x0 + pw, y0 + ph], fill=bg_rgb, outline=accent_rgb, width=1)
        draw.rectangle([x0 + 1, y0 + 1, x0 + pw - 1, y0 + 21], fill=(16, 20, 34))
        draw.text((x0 + 8, y0 + 5), title, fill=accent_rgb)

        n_bars = len(bars)
        total_steps = n_bars * 8
        gx0 = x0 + 8
        top_band = 36 if not show_sections else 48
        gy0 = y0 + top_band
        gw = pw - 16
        gh_drm = 18
        gh_mel = ph - top_band - gh_drm - 10
        gy_drm = gy0 + gh_mel + 4

        draw.rectangle([gx0, gy0, gx0 + gw, gy0 + gh_mel], fill=(8, 10, 18))
        draw.rectangle([gx0, gy_drm, gx0 + gw, gy_drm + gh_drm], fill=(14, 14, 24))
        for midi_ref in (48, 60, 72, 84):
            ny = gy0 + gh_mel - int((midi_ref - 39) / 47.0 * gh_mel)
            draw.line([gx0, ny, gx0 + gw, ny], fill=(26, 32, 50), width=1)

        step_w = gw / float(total_steps)
        midi_min, midi_max = 39, 86

        def midi_to_y(m: int) -> int:
            frac = (m - midi_min) / float(midi_max - midi_min)
            return gy0 + gh_mel - int(frac * gh_mel)

        prev_lead_midi: Optional[int] = None
        prev_bass_midi: Optional[int] = None
        prev_choir_midi: Optional[int] = None

        for bi, (bar, s_id) in enumerate(zip(bars, styles)):
            bx = gx0 + int(bi * 8 * step_w)
            bx_end = gx0 + int((bi + 1) * 8 * step_w) - 1
            sec_id = SONG_ARC_SECTION[bi & 15]

            if show_sections:
                sc = sec_colors[sec_id]
                draw.rectangle([bx + 1, y0 + 23, bx_end, y0 + 34], fill=tuple(c // 3 for c in sc), outline=sc, width=1)
                if bi == 0 or SONG_ARC_SECTION[(bi - 1) & 15] != sec_id:
                    draw.text((bx + 3, y0 + 24), SECTION_SHORT[sec_id], fill=sc)

            bar_col = (72, 88, 128) if bi > 0 else (40, 48, 72)
            if bi > 0 and styles[bi] != styles[bi - 1]:
                bar_col = STYLE_SPECS[s_id].accent_rgb
                draw.line([bx, gy0 - 10, bx, gy_drm + gh_drm], fill=bar_col, width=2)
            else:
                draw.line([bx, gy0, bx, gy_drm + gh_drm], fill=bar_col, width=1)

            dec = decode_bar(bar)
            c1n = str(dec["chord_h1_name"])
            c2n = str(dec["chord_h2_name"])
            clbl = c1n if c1n == c2n else f"{c1n}/{c2n}"
            cy_txt = y0 + (36 if show_sections else 23)
            draw.text((bx + 2, cy_txt), clbl[:9], fill=(184, 200, 224))

            # Subtle dynamics bar at very bottom of piano roll
            dyn = int(dec["dyn"])
            dyn_w = max(2, int((bx_end - bx - 2) * ((dyn + 1) / 4.0)))
            draw.line([bx + 2, gy0 + gh_mel - 1, bx + 2 + dyn_w, gy0 + gh_mel - 1], fill=(248, 212, 88), width=2)

            for s in range(8):
                sx0 = gx0 + int((bi * 8 + s) * step_w)
                sx1 = max(sx0 + 2, gx0 + int((bi * 8 + s + 1) * step_w) - 1)

                # Chord / Arp notes (soft teal)
                _, voiced = dec["arp_events"][s]  # type: ignore[index]
                for vm in voiced:
                    cy = midi_to_y(vm)
                    draw.rectangle([sx0, cy - 1, sx1, cy + 1], fill=(52, 146, 164))

                # Live AI BRR Vocal Choir Voice (glowing magenta!)
                ch_act, ch_m = dec["choir_steps"][s]  # type: ignore[index]
                if ch_act in ("note", "swell") and ch_m is not None:
                    prev_choir_midi = ch_m
                    chy = midi_to_y(ch_m)
                    col_ch = (248, 108, 224) if ch_act == "swell" else (220, 84, 196)
                    draw.rectangle([sx0, chy - 2, sx1, chy + 2], fill=col_ch)
                elif ch_act == "hold" and prev_choir_midi is not None:
                    chy = midi_to_y(prev_choir_midi)
                    draw.rectangle([sx0, chy - 1, sx1, chy + 1], fill=(156, 56, 144))
                else:
                    prev_choir_midi = None

                # Bass notes (warm gold)
                b_act, b_m = dec["bass_steps"][s]  # type: ignore[index]
                if b_act == "note" and b_m is not None:
                    prev_bass_midi = b_m
                    by = midi_to_y(b_m)
                    draw.rectangle([sx0, by - 2, sx1, by + 2], fill=(240, 184, 64))
                elif b_act == "hold" and prev_bass_midi is not None:
                    by = midi_to_y(prev_bass_midi)
                    draw.rectangle([sx0, by - 1, sx1, by + 1], fill=(176, 132, 48))
                else:
                    prev_bass_midi = None

                # Lead notes (style bright accent + white core + cyan tick for GRACE/VIB/SLIDE!)
                l_act, l_m = dec["lead_steps"][s]  # type: ignore[index]
                expr_v = int(dec["lead_expr"][s >> 1])  # type: ignore[index]
                if l_act == "note" and l_m is not None:
                    prev_lead_midi = l_m
                    ly = midi_to_y(l_m)
                    draw.rectangle([sx0, ly - 2, sx1, ly + 2], fill=accent_rgb)
                    core_col = (140, 255, 255) if expr_v != 0 else (255, 255, 255)
                    draw.line([sx0 + 1, ly, sx1 - 1, ly], fill=core_col, width=1)
                elif l_act == "hold" and prev_lead_midi is not None:
                    ly = midi_to_y(prev_lead_midi)
                    dim = tuple(max(40, int(c * 0.72)) for c in accent_rgb)
                    draw.rectangle([sx0, ly - 1, sx1, ly + 1], fill=dim)
                else:
                    prev_lead_midi = None

                # Drums
                dm = int(dec["drum_steps"][s])  # type: ignore[index]
                if dm & 0x01:
                    draw.rectangle([sx0, gy_drm + 12, sx1, gy_drm + 16], fill=(236, 76, 76))
                if dm & 0x02:
                    draw.rectangle([sx0, gy_drm + 6, sx1, gy_drm + 10], fill=(248, 192, 64))
                if dm & 0x10:
                    draw.rectangle([sx0, gy_drm + 6, sx1, gy_drm + 10], fill=(184, 108, 248))
                if dm & 0x20:
                    draw.rectangle([sx0, gy_drm + 6, sx1, gy_drm + 10], fill=(116, 224, 168))
                if dm & (0x04 | 0x08):
                    col_h = (255, 255, 255) if (dm & 0x08) else (96, 184, 224)
                    draw.rectangle([sx0, gy_drm + 1, sx1, gy_drm + 4], fill=col_h)

    # 1. Top Full-Width Panel: 16-Bar Macro Song Arc Showcase
    mw = img_w - 2 * pad
    my_macro = header_h + pad
    mspec = STYLE_SPECS[macro_arc_style]
    draw_roll_panel(
        pad,
        my_macro,
        mw,
        macro_h,
        f"16-BAR MACRO SONG ARC ({mspec.name}, {mspec.bpm} BPM): INTRO(2) -> VERSE(4) -> CHORUS(4) -> VERSE(2) -> BRIDGE(2) -> CHORUS(2) | VOICE 4 = LIVE AI BRR CHOIR",
        macro_arc_bars[:16],
        [macro_arc_style] * len(macro_arc_bars[:16]),
        mspec.accent_rgb,
        mspec.bg_rgb,
        show_sections=True,
    )

    # 2. Live On-Chip SuperFX Formant/FM BRR Waveforms Strip (all 8 timbres decoded from 72-byte BRR!)
    by0 = my_macro + macro_h + pad
    draw.rectangle([pad, by0, pad + mw, by0 + brr_h], fill=(14, 16, 28), outline=(216, 112, 232), width=1)
    draw.rectangle([pad + 1, by0 + 1, pad + mw - 1, by0 + 21], fill=(24, 16, 36))
    draw.text(
        (pad + 8, by0 + 5),
        "ENGINE B: LIVE ON-CHIP SUPERFX FORMANT / FM BRR SYNTHESIZER (128-SAMPLE -> 72-BYTE SONY BRR, >31 dB SNR, 0 LOOP DRIFT)",
        fill=(248, 160, 248),
    )
    cell_gap = 8
    cell_w = (mw - 16 - 7 * cell_gap) // 8
    brr_colors = [
        (248, 112, 184), (112, 212, 252), (188, 148, 252), (248, 176, 92),
        (96, 244, 212), (248, 218, 76), (132, 236, 128), (252, 136, 112),
    ]
    for tid in range(N_AI_TIMBRES):
        cx0 = pad + 8 + tid * (cell_w + cell_gap)
        cy0 = by0 + 26
        ch_box = brr_h - 34
        draw.rectangle([cx0, cy0, cx0 + cell_w, cy0 + ch_box], fill=(8, 10, 18), outline=(48, 56, 84), width=1)
        brr = synth_ai_brr_patch(tid, 0)
        dec = decode_brr_128(brr, n_loops=1)
        raw = synth_ai_pcm128(tid, 0)
        a_np = np.array(raw, dtype=np.float64)
        d_np = np.array(dec, dtype=np.float64)
        snr = 10.0 * math.log10(float(np.sum(a_np * a_np)) / max(1e-9, float(np.sum((a_np - d_np) ** 2))))
        draw.text((cx0 + 4, cy0 + 3), AI_TIMBRE_NAMES[tid], fill=brr_colors[tid])
        draw.text((cx0 + 4, cy0 + ch_box - 13), f"{snr:.1f} dB", fill=(160, 176, 204))
        mid_y = cy0 + 16 + (ch_box - 30) // 2
        amp_y = (ch_box - 34) / 2.0
        draw.line([cx0 + 2, mid_y, cx0 + cell_w - 2, mid_y], fill=(28, 34, 52), width=1)
        pts = []
        for i in range(128):
            px = cx0 + 3 + int(i * (cell_w - 6) / 127.0)
            py = mid_y - int((dec[i] / 14336.0) * amp_y)
            pts.append((px, py))
        draw.line(pts, fill=brr_colors[tid], width=2)

    # 3. 8-Style Grid (8-bar macro-arc rollouts: INTRO -> VERSE -> CHORUS!)
    grid_y0 = by0 + brr_h + pad
    for s_id in range(N_STYLES):
        r = s_id // cols
        c = s_id % cols
        x0 = pad + c * (panel_w + pad)
        y0 = grid_y0 + r * (panel_h + pad)
        spec = STYLE_SPECS[s_id]
        bars = style_streams[s_id][:8]
        title = f"[{s_id}] {spec.name} ({spec.bpm} BPM | EFB={spec.echo_fb}) - 8-Bar Arc (INT->VRS->CHR)"
        draw_roll_panel(x0, y0, panel_w, panel_h, title, bars, [s_id] * len(bars), spec.accent_rgb, spec.bg_rgb, show_sections=True)

    # 4. Bottom Wide Panel: Live Persistent-State Mid-Song Style Morph
    my_morph = grid_y0 + rows * (panel_h + pad)
    draw_roll_panel(
        pad,
        my_morph,
        mw,
        morph_h,
        "LIVE PERSISTENT-STATE STYLE MORPH (NO STATE RESET): OVERWORLD (1-4) -> BOSS (5-8) -> WATER (9-12)",
        morph_bars,
        morph_styles,
        (104, 240, 220),
        (14, 18, 30),
        show_sections=True,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


# =============================================================================
# Golden Manifest Exporter (Exact ROM + Web Bit-Parity Test Vectors)
# =============================================================================


def export_golden(model: SMUSModel, bin_bytes: bytes, out_path: Path) -> Dict[str, object]:
    crc_stored = struct.unpack_from("<H", bin_bytes, 0x1C)[0]
    bin_sha = hashlib.sha256(bin_bytes).hexdigest()

    # 1. Single-bar unit tests across all 4 temperature LUTs
    temp_tests = []
    for t_idx in range(N_TEMPS):
        h, rng = init_session(seed_u16=7)
        bar, rng_after = generate_bar(model, style_id=0, section_id=2, phrase_pos=0, temp_idx=t_idx, h=h, rng=rng)
        temp_tests.append({
            "temp_idx": t_idx,
            "temp_name": TEMP_NAMES[t_idx],
            "temp": TEMPERATURES[t_idx],
            "seed_u16": 7,
            "style_id": 0,
            "section_id": 2,
            "phrase_pos": 0,
            "bar_tokens": bar,
            "rng_after": rng_after,
            "state_crc16": state_crc16(h),
        })

    # 2. 8-bar macro-arc rollouts across ALL 8 styles (default temp_idx = 1 BALANCED)
    style_rollouts = []
    for s_id in range(N_STYLES):
        seed = 100 + s_id
        bars, rng_after, crcs = generate_stream(model, [s_id] * 8, seed_u16=seed, temp_idx=1)
        style_rollouts.append({
            "style_id": s_id,
            "style_name": STYLE_NAMES[s_id],
            "seed_u16": seed,
            "temp_idx": 1,
            "sections": list(SONG_ARC_SECTION[:8]),
            "phrase_positions": list(SONG_ARC_POS[:8]),
            "bars": bars,
            "rng_after": rng_after,
            "state_crc16_per_bar": crcs,
        })

    # 3. 12-bar live mid-song style-switch rollout (OVERWORLD -> BOSS -> WATER, NO state reset)
    morph_styles = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2]
    morph_bars, morph_rng, morph_crcs = generate_stream(model, morph_styles, seed_u16=42, temp_idx=1)

    # 4. Exact 72-byte BRR golden vectors for ALL 8 AI_TIMBRE_VOWEL patches (bar_idx=0 and bar_idx=3)!
    ai_brr_golden = []
    brr_audit = verify_all_ai_brr_patches()
    for tid in range(N_AI_TIMBRES):
        b0 = synth_ai_brr_patch(tid, 0)
        b3 = synth_ai_brr_patch(tid, 3)
        ai_brr_golden.append({
            "timbre_id": tid,
            "timbre_name": AI_TIMBRE_NAMES[tid],
            "bar0_brr_hex": b0.hex(),
            "bar0_brr_crc16": crc16_ccitt(b0),
            "bar3_brr_hex": b3.hex(),
            "bar3_brr_crc16": crc16_ccitt(b3),
            "snr_audit": brr_audit[AI_TIMBRE_NAMES[tid]],
        })

    macs_per_layer_pass = N_LAYERS * 5 * D_MODEL * D_MODEL
    macs_sliced = 33 * macs_per_layer_pass + sum((hi - lo + 1) * D_MODEL for lo, hi in SLOT_BOUNDS)
    macs_full = 33 * macs_per_layer_pass + TOKENS_PER_BAR * M_OUT * D_MODEL

    manifest: Dict[str, object] = {
        "format": "SMUS",
        "version": VERSION,
        "total_bytes": len(bin_bytes),
        "crc16": crc_stored,
        "bin_sha256": bin_sha,
        "hyperparams": {
            "n_layers": N_LAYERS,
            "d_model": D_MODEL,
            "d_ff": D_FF,
            "vocab_size": VOCAB_SIZE,
            "m_out": M_OUT,
            "n_styles": N_STYLES,
            "n_sections": N_SECTIONS,
            "n_phrase_pos": N_PHRASE_POS,
            "tokens_per_bar": TOKENS_PER_BAR,
            "steps_per_bar": STEPS_PER_BAR,
            "top_k": TOP_K,
            "n_temps": N_TEMPS,
            "n_ai_timbres": N_AI_TIMBRES,
            "arc_len": ARC_LEN,
            "macs_per_bar_sliced": macs_sliced,
            "macs_per_bar_full": macs_full,
        },
        "temp_unit_tests": temp_tests,
        "style_rollouts_8bar": style_rollouts,
        "morph_rollout_12bar": {
            "seed_u16": 42,
            "temp_idx": 1,
            "styles": morph_styles,
            "sections": list(SONG_ARC_SECTION[:12]),
            "phrase_positions": list(SONG_ARC_POS[:12]),
            "bars": morph_bars,
            "rng_after": morph_rng,
            "state_crc16_per_bar": morph_crcs,
        },
        "ai_brr_golden_patches": ai_brr_golden,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2))
    return manifest


def make_synthetic_model(seed: int = 1234) -> SMUSModel:
    """Create a valid random SMUSModel for binary pack/unpack & ROM bring-up tests."""
    rng = random.Random(seed)

    def rand_block(rows: int, cols: int) -> TernaryBlock:
        return TernaryBlock(
            rows=rows,
            cols=cols,
            weights=[[rng.choice((-1, 0, 1)) for _ in range(cols)] for _ in range(rows)],
            bias=[rng.randint(-12, 12) for _ in range(rows)],
            mult_q15=rng.randint(1800, 6000),
        )

    emb = [[rng.randint(-64, 64) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]
    layers = [
        LayerBlocks(
            w_z=rand_block(D_MODEL, D_MODEL),
            w_h=rand_block(D_MODEL, D_MODEL),
            w_o=rand_block(D_MODEL, D_MODEL),
            w_up=rand_block(D_FF, D_MODEL),
            w_dn=rand_block(D_MODEL, D_FF),
        )
        for _ in range(N_LAYERS)
    ]
    lm = rand_block(M_OUT, D_MODEL)
    return SMUSModel(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_luts=build_exp_luts(),
        emb=emb,
        layers=layers,
        lm_head=lm,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="SMUS v2 Pure-Integer Reference & Verification CLI")
    parser.add_argument("--bin", type=Path, help="Path to music_llm.bin")
    parser.add_argument("--selftest", action="store_true", help="Run synthetic pack/unpack/stream/BRR self-test")
    parser.add_argument("--wav", type=Path, help="Optional WAV preview path")
    parser.add_argument("--style", type=int, default=0, help="Style ID (0..7) for preview")
    parser.add_argument("--bars", type=int, default=16, help="Number of bars to generate")
    parser.add_argument("--seed", type=int, default=100, help="Session seed")
    parser.add_argument("--temp", type=int, default=1, help="Temp index (0..3)")
    args = parser.parse_args()

    if args.selftest:
        brr_audit = verify_all_ai_brr_patches()
        m = make_synthetic_model(42)
        blob = m.pack()
        assert len(blob) == TOTAL_BYTES
        m2 = SMUSModel.unpack(blob)
        assert m2.pack() == blob
        bars, rng_a, crcs = generate_stream(m2, [0, 0, 1, 1], seed_u16=7, temp_idx=1)
        bars2, rng_b, crcs2 = generate_stream(m, [0, 0, 1, 1], seed_u16=7, temp_idx=1)
        assert bars == bars2 and rng_a == rng_b and crcs == crcs2
        min_snr = min(v["min_snr_db"] for v in brr_audit.values())
        print(
            f"SMUS v2 selftest PASSED! total_bytes={len(blob)} (0x{len(blob):04X}), "
            f"crc16=0x{struct.unpack_from('<H', blob, 0x1C)[0]:04X}, min_BRR_SNR={min_snr:.2f} dB"
        )
        return

    if args.bin:
        m = SMUSModel.unpack(args.bin.read_bytes())
        styles = [args.style] * args.bars
        bars, _, _ = generate_stream(m, styles, seed_u16=args.seed, temp_idx=args.temp)
        metrics = evaluate_stream(bars, styles)
        print(f"Style={STYLE_NAMES[args.style]} ({args.bars} bars, seed={args.seed}, temp={TEMP_NAMES[args.temp]}):")
        print(json.dumps(metrics, indent=2))
        if args.wav:
            render_bars_to_wav(bars, styles, args.wav)
            print(f"Wrote WAV preview to {args.wav}")


if __name__ == "__main__":
    main()
