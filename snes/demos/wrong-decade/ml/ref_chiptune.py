#!/usr/bin/env python3
"""Bit-exact pure-integer reference engine for WRONG DECADE Chiptune MinGRU (CHIP v1).

Implements every equation, lookup table, binary layout, 1-token-per-step GSU protocol,
4-window composition schedule, SPC_ABI.md §5 ARAM pattern unit detokenizer,
golden vector exporter, seed0_song.json exporter, and 32 kHz stereo keygen chip synth
renderer specified in `ml/SPEC.md` v1.0.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

# =============================================================================
# Architecture & Binary Layout Constants (ml/SPEC.md v1.0)
# =============================================================================

MAGIC = b"CHIP"
VERSION = 1

N_LAYERS = 2
D_MODEL = 64
D_FF = 32
VOCAB_SIZE = 112
M_OUT = 96
TOP_K = 8
N_TEMPS = 4
DEFAULT_TEMP = 1
TEMPERATURES: Tuple[float, ...] = (0.50, 0.72, 0.90, 1.15)
TEMP_NAMES: Tuple[str, ...] = ("TIGHT", "BALANCED", "LIVELY", "WILD")

N_CHORDS = 12
N_ARP_STYLES = 3
N_BASS_WORDS = 16
N_DRUM_GROOVE = 16
N_DRUM_FILL = 8
N_DRUM_WORDS = N_DRUM_GROOVE + N_DRUM_FILL  # 24
N_MEL_PITCHES = 24  # 56=REST, 57..79=23 MIDI pitches
N_MEL_DUR_FX = 16   # 80..95

# Token range bases
CHORD_BASE = 0          # 0..11
ARP_STYLE_BASE = 12     # 12..14 (15 reserved)
BASS_WORD_BASE = 16     # 16..31
DRUM_GROOVE_BASE = 32   # 32..47
DRUM_FILL_BASE = 48     # 48..55
MEL_PITCH_BASE = 56     # 56=REST, 57..79=23 MIDI notes
MEL_REST_TOK = 56
MEL_DUR_BASE = 80       # 80..95

# Input-only conditioning prefix tokens (96..111)
ROLE_CHORDS_A = 96
ROLE_CHORDS_B = 97
ROLE_ARP = 98
ROLE_BASS_A = 99
ROLE_BASS_B = 100
ROLE_DRUMS_A = 101
ROLE_DRUMS_B = 102
ROLE_DRUM_FILL = 103
ROLE_LEAD_A = 104
ROLE_LEAD_B = 105
ROLE_LEAD_AP = 106
ROLE_COUNTER = 107
ROLE_OUTRO = 108
TOK_BOS = 109

# chiptune_weights.bin exact section offsets (17,202 B = 0x4332)
HEADER_SIZE = 64
OFF_SIGMOID = 0x0100
OFF_TANH = 0x0200
OFF_EXP = 0x0300
OFF_EMB = 0x0700
OFF_LAYERS = 0x2300
LAYER_STRIDE = 3304  # 1090 + 1090 + 546 + 578
OFF_LM_HEAD = 0x3CD0
TOTAL_WEIGHT_BYTES = 0x4332  # 17,202 B

# vocab_tables.bin exact section offsets (1,024 B = 0x0400)
VOCAB_OFF_CHORDS = 0x0000      # 36 B: 12 x 3
VOCAB_OFF_PITCH = 0x0024       # 24 B: 24 x 1
VOCAB_OFF_DUR_FX = 0x003C      # 32 B: 16 x 2
VOCAB_OFF_BLIP = 0x005C        # 16 B: 16 x 1
VOCAB_OFF_BASS_WORDS = 0x0080  # 64 B: 16 x 4
VOCAB_OFF_DRUM_WORDS = 0x00C0  # 96 B: 24 x 4
VOCAB_OFF_BAR_ORDER = 0x0120   # 304 B: 38 x 8
VOCAB_OFF_CRC = 0x03FE         # 2 B
TOTAL_VOCAB_BYTES = 0x0400     # 1,024 B

# GSU Mailbox command IDs (ml/SPEC.md §3.2)
M_CMD_INIT = 0
M_CMD_STEP_PREFIX = 1
M_CMD_STEP_SAMPLE = 2

# =============================================================================
# Core Music Tables (ml/SPEC.md §4)
# =============================================================================

CHORD_NAMES: Tuple[str, ...] = (
    "Am", "F", "C", "G", "Dm", "Em", "E", "Esus4",
    "Am_oct", "G_oct", "Asus4", "C_oct",
)

# (arp_root_midi, arp_xy, bass_root_midi)
CHORD_TABLE: Tuple[Tuple[int, int, int], ...] = (
    (57, 0x37, 45),  # 0:  Am      (A3, 0x37 -> A,C,E; bass A2)
    (53, 0x47, 41),  # 1:  F       (F3, 0x47 -> F,A,C; bass F2)
    (60, 0x47, 36),  # 2:  C       (C4, 0x47 -> C,E,G; bass C2)
    (55, 0x47, 43),  # 3:  G       (G3, 0x47 -> G,B,D; bass G2)
    (50, 0x37, 38),  # 4:  Dm      (D3, 0x37 -> D,F,A; bass D2)
    (52, 0x37, 40),  # 5:  Em      (E3, 0x37 -> E,G,B; bass E2)
    (52, 0x47, 40),  # 6:  E       (E3, 0x47 -> E,G#,B; bass E2)
    (52, 0x57, 40),  # 7:  Esus4   (E3, 0x57 -> E,A,B; bass E2)
    (57, 0x0C, 45),  # 8:  Am_oct  (A3, 0x0C -> A3/A4; bass A2)
    (55, 0x0C, 43),  # 9:  G_oct   (G3, 0x0C -> G3/G4; bass G2)
    (57, 0x57, 45),  # 10: Asus4   (A3, 0x57 -> A,D,E; bass A2)
    (60, 0x0C, 36),  # 11: C_oct   (C4, 0x0C -> C4/C5; bass C2)
)

CHORD_PCS: Tuple[Tuple[int, ...], ...] = (
    (9, 0, 4),   # Am
    (5, 9, 0),   # F
    (0, 4, 7),   # C
    (7, 11, 2),  # G
    (2, 5, 9),   # Dm
    (4, 7, 11),  # Em
    (4, 8, 11),  # E
    (4, 9, 11),  # Esus4
    (9, 0, 4),   # Am_oct
    (7, 11, 2),  # G_oct
    (9, 2, 4),   # Asus4
    (0, 4, 7),   # C_oct
)

# A natural minor (+ G# leading tone for harmonic minor E)
AMIN_NAT_PCS = frozenset({9, 11, 0, 2, 4, 5, 7})
AMIN_HARM_PCS = frozenset({9, 11, 0, 2, 4, 5, 7, 8})

# Token 56 = REST ($01 in SPC_ABI.md §5.2), Tokens 57..79 = 23 MIDI notes C4..E6
PITCH_TABLE: Tuple[int, ...] = (
    0x01,  # 56: REST
    60, 62, 64, 65, 66, 67, 68,  # 57..63: C4 D4 E4 F4 F#4 G4 G#4
    69, 71, 72, 73, 74, 75, 76,  # 64..70: A4 B4 C5 C#5 D5 D#5 E5
    77, 78, 79, 80, 81, 83, 84,  # 71..77: F5 F#5 G5 G#5 A5 B5 C6
    86, 88,                      # 78..79: D6 E6
)
assert len(PITCH_TABLE) == N_MEL_PITCHES

MIDI_TO_PITCH_TOK: Dict[int, int] = {
    midi: MEL_PITCH_BASE + i for i, midi in enumerate(PITCH_TABLE) if i > 0
}

# Tokens 80..95: (dur_rows, spc_fx_byte) matching ml/SPEC.md §4.4 & SPC_ABI.md §5.2
DUR_FX_TABLE: Tuple[Tuple[int, int], ...] = (
    (1, 0x00),  # 80: 16th straight
    (2, 0x00),  # 81: 8th straight
    (3, 0x00),  # 82: dotted-8th straight
    (4, 0x00),  # 83: quarter straight
    (6, 0x00),  # 84: dotted-quarter straight
    (8, 0x00),  # 85: half straight
    (2, 0xE5),  # 86: staccato 8th (EC5)
    (1, 0xE3),  # 87: crisp 32nd chirp (EC3)
    (3, 0x44),  # 88: dotted-8th + vibrato
    (4, 0x45),  # 89: quarter + vibrato
    (6, 0x46),  # 90: dotted-quarter + vibrato
    (8, 0x46),  # 91: half + vibrato
    (2, 0x36),  # 92: fast 8th portamento (3xx)
    (4, 0x34),  # 93: smooth quarter portamento (3xx)
    (6, 0x33),  # 94: soaring dotted-quarter portamento (3xx)
    (2, 0x93),  # 95: 8th retrigger sparkle (E93)
)
assert len(DUR_FX_TABLE) == N_MEL_DUR_FX

# A-minor pentatonic/scale pitches for audible Bar 1 DECRUNCH blips
BLIP_SCALE_LUT: Tuple[int, ...] = (
    69, 72, 74, 76, 79, 81, 84, 86,
    88, 84, 81, 79, 76, 74, 72, 69,
)

# Default canonical 16 keygen bass beat words (overridden by corpus-mined words in vocab_tables.bin!)
# Byte encoding per sub-row: bit7=accent, bits0..6: 0=HOLD, 1=REST, 2..25=root+(v-2), 26=root+chord_3rd
def _b(code: int, acc: bool = False) -> int:
    return (code & 0x7F) | (0x80 if acc else 0x00)


DEFAULT_BASS_WORDS: Tuple[Tuple[int, int, int, int], ...] = (
    (_b(2, True), _b(14), _b(2), _b(14, True)),       # 0:  R, R+12, R, R+12 (classic 16th octave bounce)
    (_b(2, True), _b(1), _b(14, True), _b(2)),        # 1:  R, -, R+12, R (Euro syncopated bounce)
    (_b(2, True), _b(2), _b(14, True), _b(1)),        # 2:  R, R, R+12, - (punchy double root + oct)
    (_b(2, True), _b(1), _b(14, True), _b(1)),        # 3:  R, -, R+12, - (driving 8th octave)
    (_b(2, True), _b(14), _b(9), _b(14, True)),       # 4:  R, R+12, R+7, R+12 (oct + 5th arp)
    (_b(1), _b(14, True), _b(2), _b(14)),             # 5:  -, R+12, R, R+12 (funky offbeat pickup)
    (_b(2, True), _b(0), _b(14, True), _b(2)),        # 6:  R.., R+12, R (dotted-8th pump)
    (_b(2, True), _b(14), _b(1), _b(14, True)),       # 7:  R, R+12, -, R+12 (SID offbeat bounce)
    (_b(14, True), _b(2), _b(9), _b(2)),              # 8:  R+12, R, R+7, R (descending turnaround)
    (_b(2, True), _b(9), _b(14, True), _b(9)),        # 9:  R, R+7, R+12, R+7 (16th power-5th gallop)
    (_b(2, True), _b(1), _b(9), _b(12, True)),        # 10: R, -, R+7, R+10 (passing walkup)
    (_b(2, True), _b(26), _b(9), _b(14, True)),       # 11: R, R+3rd, R+7, R+12 (triad bass run)
    (_b(2, True), _b(0), _b(2), _b(0)),               # 12: R., R. (heavy 8th anchor)
    (_b(2, True), _b(2), _b(2), _b(14, True)),        # 13: R, R, R, R+12 (16th chug + oct kick)
    (_b(14, True), _b(12), _b(9), _b(7)),             # 14: R+12, R+10, R+7, R+5 (oct walkdown)
    (_b(2, True), _b(1), _b(2), _b(14, True)),        # 15: R, -, R, R+12 (stab + 16th pickup)
)

# Default canonical 24 keygen drum beat words (16 groove + 8 fill), native SPC_ABI.md §5.1 bitmask!
# 0x01=K, 0x02=S, 0x04=CH, 0x08=OH, 0x10=CR, 0x20=TH, 0x40=TM, 0x80=TL
K, S, CH, OH, CR, TH, TM, TL = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80

DEFAULT_DRUM_WORDS: Tuple[Tuple[int, int, int, int], ...] = (
    # 0..15: Groove beats (tokens 32..47)
    (K | CH, CH, OH, CH),           # 0:  K + 16th hats w/ offbeat OH
    (S | CH, CH, OH, CH),           # 1:  S + 16th hats w/ offbeat OH
    (K | CH, CH, K | CH, CH),       # 2:  Double-kick 8th + 16th hats
    (S | CH, CH, CH, K | CH),       # 3:  Snare + syncopated 16th kick anticipation!
    (K | CH, 0, CH, CH),            # 4:  Punchy kick + sparse hats
    (S | CH, 0, OH, 0),             # 5:  Snare + open hat offbeat
    (K | CH, CH, CH, K),            # 6:  Kick 1 & 4th 16th (classic keygen!)
    (CH, CH, K | OH, CH),           # 7:  Upbeat kick (& of beat) + OH!
    (K | OH, CH, CH, CH),           # 8:  Kick+OH + 16th hats
    (S, CH, K | CH, CH),            # 9:  Snare + kick on &
    (K | CH, 0, OH, 0),             # 10: 8th groove K + OH
    (S | CH, 0, CH, K),             # 11: Backbeat S + late kick pickup
    (K | CH, CH, S, CH),            # 12: Syncopated K..S ghost
    (CH, K, OH, CH),                # 13: Funky 2nd-16th kick syncopation
    (K | CH, CH, CH, CH),           # 14: Clean K + steady 16th hats
    (S | CH, CH, CH, CH),           # 15: Clean S + steady 16th hats
    # 16..23: Fill / Turnaround beats (tokens 48..55)
    (S, S, S, S),                   # 16: 16th snare machine-gun roll!
    (TH, TH, TM, TL),               # 17: Descending tom cascade!
    (S, 0, S, S),                   # 18: Snare gallop fill
    (S, TH, TM, TL),                # 19: Snare -> tom tumble
    (K | S, S, TH, TM),             # 20: Big flam + toms
    (S, 0, TH, TL),                 # 21: Punchy snare-tom break
    (K, S, K, S),                   # 22: Fast alternating K-S buildup
    (CR | K, S, S, S),              # 23: Crash accent + snare pickup!
)

# Exact 38-bar default arrangement matching spc/out/spc_order_default.bin verbatim
def build_default_bar_order() -> bytes:
    """Build exact 304-byte BAR_ORDER_DEFAULT[38][8] matching spc/gen_chip_brr.py."""
    LEAD_EN, ECHO_EN, ARP_EN, BASS_EN, DRUMS_EN, OCT_DBL, HALF_TIME, DBL_HATS = (
        0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80
    )
    CRASH_R0, STAB_R0, RISER_EN, REST_R15, STUTTER_FILL, FISSION_ROLL, DROP_B4, FINAL_STAB = (
        0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80
    )

    rows: List[Tuple[int, int, int, int, int, int, int, int]] = []

    def fx(fir: int = 0, echo: int = 0, bass_sr: int = 0, arp_oct: int = 0) -> int:
        return (fir & 7) | ((echo & 3) << 3) | ((bass_sr & 3) << 5) | ((arp_oct & 1) << 7)

    def add(f0: int, f1: int, ch_u: int, ch_b: int, bs_u: int, bs_b: int,
            dr_u: int, dr_b: int, ld_u: int, ld_b: int, trans: int, fxb: int) -> None:
        rows.append((
            f0, f1,
            ((ch_u & 0xF) << 4) | (ch_b & 0xF),
            ((bs_u & 0xF) << 4) | (bs_b & 0xF),
            ((dr_u & 0xF) << 4) | (dr_b & 0xF),
            ((ld_u & 0xF) << 4) | (ld_b & 0xF),
            trans & 0xFF,
            fxb,
        ))

    # Act 0: Bars 1..2
    add(0, RISER_EN, 0, 0, 0, 0, 0, 0, 0, 0, 0, fx(0, 0, 0))
    add(ARP_EN, FISSION_ROLL | REST_R15, 0, 0, 0, 0, 0, 0, 0, 0, 0, fx(0, 0, 0))
    # Act I: Bars 3..6 groove, 7..10 Hook A, 11 Freeze #1
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(ARP_EN | BASS_EN | DRUMS_EN, f1, 0, i, 0, i, dr_u, dr_b, 0, i, 0, fx(0, 0, 0))
    for i in range(4):
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, 0, 0, i, 0, i, dr_u, dr_b, 0, i, 0, fx(0, 0, 0))
    add(LEAD_EN | ARP_EN | BASS_EN | DRUMS_EN, STUTTER_FILL | RISER_EN | REST_R15,
        0, 3, 0, 3, 2, 0, 0, 3, 0, fx(0, 0, 0))
    # Act II: Bars 12..15 B section, 16..19 Hook A returns
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (1, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, f1, 1, i, 1, i, dr_u, dr_b, 1, i, 0, fx(0, 0, 0))
    for i in range(4):
        f1 = (CRASH_R0 if i == 0 else 0) | (DROP_B4 if i == 3 else 0)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, f1, 0, i, 0, i, 0, i, 0, i, 0, fx(0, 0, 0))
    # Act III: Bars 20..21 breakdown, 22 MRI slice, 23 Freeze #2
    for i in range(2):
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | HALF_TIME, 0, 0, i, 2, i, 0, 0, 0, i, 0, fx(1, 1, 3))
    add(ARP_EN | BASS_EN | HALF_TIME, RISER_EN, 0, 2, 2, 2, 0, 0, 0, 2, 0, fx(2, 1, 3))
    add(LEAD_EN | ARP_EN | DRUMS_EN, STUTTER_FILL | RISER_EN | REST_R15,
        0, 3, 2, 3, 2, 0, 0, 3, 0, fx(0, 0, 0))
    # Act IV: Bars 24..31 Big Bang + Key Change +2 (Bm)
    for i in range(4):
        f1 = (CRASH_R0 | STAB_R0) if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL | DBL_HATS, f1,
            0, i, 0, i, dr_u, dr_b, 2, i, +2, fx(0, 0, 0, arp_oct=0))
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL | DBL_HATS, f1,
            0, i, 0, i, dr_u, dr_b, 2, i, +2, fx(0, 0, 0, arp_oct=1))
    # Act V: Bars 32..35 Full 4-bar composed OUTRO (+2 Bm over CHORDS_A!), Bar 36 LEAD_AP b3 turnaround + DRUMS_FILL, Bar 37 stab, Bar 38 tail
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL, f1,
            0, i, 0, i, dr_u, dr_b, 4, i, +2, fx(0, 0, 0))
    add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL, 0,
        0, 3, 0, 3, 2, 0, 2, 3, +2, fx(0, 0, 0))
    add(BASS_EN | DRUMS_EN, FINAL_STAB | CRASH_R0 | STAB_R0,
        0, 0, 2, 0, 0, 0, 4, 3, +2, fx(0, 2, 0))
    add(0, FINAL_STAB, 0, 0, 0, 0, 0, 0, 0, 0, +2, fx(0, 2, 0))

    assert len(rows) == 38
    buf = bytearray()
    for r in rows:
        buf.extend(r)
    assert len(buf) == 304
    return bytes(buf)


BAR_ORDER_DEFAULT: bytes = build_default_bar_order()


# =============================================================================
# Integer Math & LUT Helpers (Bit-Exact with GSU-2)
# =============================================================================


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


def midi_name(midi: int) -> str:
    if midi == 0x00:
        return "..."
    if midi == 0x01:
        return "---"
    names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return f"{names[midi % 12]}{(midi // 12) - 1}"


# =============================================================================
# Vocab Tables Container (vocab_tables.bin, 1,024 B)
# =============================================================================


@dataclass
class VocabTables:
    bass_words: List[Tuple[int, int, int, int]] = field(default_factory=lambda: list(DEFAULT_BASS_WORDS))
    drum_words: List[Tuple[int, int, int, int]] = field(default_factory=lambda: list(DEFAULT_DRUM_WORDS))
    bar_order: bytes = BAR_ORDER_DEFAULT

    def pack(self) -> bytes:
        assert len(self.bass_words) == N_BASS_WORDS
        assert len(self.drum_words) == N_DRUM_WORDS
        assert len(self.bar_order) == 304
        buf = bytearray(TOTAL_VOCAB_BYTES)

        pos = VOCAB_OFF_CHORDS
        for arp_r, arp_xy, bass_r in CHORD_TABLE:
            buf[pos : pos + 3] = bytes((arp_r, arp_xy, bass_r))
            pos += 3
        assert pos == VOCAB_OFF_PITCH

        buf[VOCAB_OFF_PITCH : VOCAB_OFF_PITCH + N_MEL_PITCHES] = bytes(PITCH_TABLE)
        pos = VOCAB_OFF_DUR_FX
        for d, fx in DUR_FX_TABLE:
            buf[pos] = d
            buf[pos + 1] = fx
            pos += 2
        assert pos == VOCAB_OFF_BLIP
        buf[VOCAB_OFF_BLIP : VOCAB_OFF_BLIP + 16] = bytes(BLIP_SCALE_LUT)

        pos = VOCAB_OFF_BASS_WORDS
        for bw in self.bass_words:
            buf[pos : pos + 4] = bytes(bw)
            pos += 4
        assert pos == VOCAB_OFF_DRUM_WORDS

        for dw in self.drum_words:
            buf[pos : pos + 4] = bytes(dw)
            pos += 4
        assert pos == VOCAB_OFF_BAR_ORDER

        buf[VOCAB_OFF_BAR_ORDER : VOCAB_OFF_BAR_ORDER + 304] = self.bar_order
        crc = crc16_ccitt(bytes(buf[:VOCAB_OFF_CRC]))
        struct.pack_into("<H", buf, VOCAB_OFF_CRC, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "VocabTables":
        assert len(data) == TOTAL_VOCAB_BYTES
        crc_calc = crc16_ccitt(data[:VOCAB_OFF_CRC])
        crc_stored = struct.unpack_from("<H", data, VOCAB_OFF_CRC)[0]
        assert crc_calc == crc_stored, f"vocab_tables CRC mismatch: {crc_calc:04X} != {crc_stored:04X}"
        bass_words = [
            tuple(data[VOCAB_OFF_BASS_WORDS + 4 * i : VOCAB_OFF_BASS_WORDS + 4 * (i + 1)])
            for i in range(N_BASS_WORDS)
        ]
        drum_words = [
            tuple(data[VOCAB_OFF_DRUM_WORDS + 4 * i : VOCAB_OFF_DRUM_WORDS + 4 * (i + 1)])
            for i in range(N_DRUM_WORDS)
        ]
        bar_order = bytes(data[VOCAB_OFF_BAR_ORDER : VOCAB_OFF_BAR_ORDER + 304])
        return cls(bass_words=bass_words, drum_words=drum_words, bar_order=bar_order)


# =============================================================================
# Bit-Exact 1.58-Bit Ternary MinGRU Model (chiptune_weights.bin, 17,202 B)
# =============================================================================


@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]  # [rows][cols] in {-1, 0, +1}
    bias: List[int]           # [rows] int8 in [-127, 127]
    mult_q15: int             # uint16 in [1, 32767]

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
    w_z: TernaryBlock   # 64 x 64 (1,090 B)
    w_h: TernaryBlock   # 64 x 64 (1,090 B)
    w_up: TernaryBlock  # 32 x 64 (546 B)
    w_dn: TernaryBlock  # 64 x 32 (578 B)

    def pack(self) -> bytes:
        out = self.w_z.pack() + self.w_h.pack() + self.w_up.pack() + self.w_dn.pack()
        assert len(out) == LAYER_STRIDE
        return out

    @classmethod
    def unpack(cls, buf: bytes, offset: int) -> Tuple["LayerBlocks", int]:
        start = offset
        w_z, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_h, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_MODEL)
        w_up, offset = TernaryBlock.unpack(buf, offset, D_FF, D_MODEL)
        w_dn, offset = TernaryBlock.unpack(buf, offset, D_MODEL, D_FF)
        assert offset - start == LAYER_STRIDE
        return cls(w_z=w_z, w_h=w_h, w_up=w_up, w_dn=w_dn), offset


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
class ChipModel:
    sigmoid_lut: List[int]     # [256] uint8
    tanh_lut: List[int]        # [256] int8
    exp_luts: List[List[int]]  # [4][256] uint8
    emb: List[List[int]]       # [112][64] int8
    layers: List[LayerBlocks]  # [2]
    lm_head: TernaryBlock      # [96 x 64]

    def forward_layers(self, tok: int, h: List[List[int]]) -> List[int]:
        """Run 2 MinGRU (direct x += h) + ReLU FFN (64->32->64) layers on h[2][64] in place."""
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

            # Direct MinGRU residual: x = clamp_i8(x + h[l])
            for i in range(D_MODEL):
                x[i] = clamp_i8(x[i] + hl[i])

            # ReLU FFN: 64 -> 32 -> 64
            wu_w, wu_b, wu_m = layer.w_up.weights, layer.w_up.bias, layer.w_up.mult_q15
            tmp = [max(0, scaled_dot_row(wu_w[m], x, wu_m, wu_b[m])) for m in range(D_FF)]

            wd_w, wd_b, wd_m = layer.w_dn.weights, layer.w_dn.bias, layer.w_dn.mult_q15
            for j in range(D_MODEL):
                x[j] = clamp_i8(x[j] + scaled_dot_row(wd_w[j], tmp, wd_m, wd_b[j]))
        return x

    def step_logits(self, tok: int, h: List[List[int]], lo: int, hi: int) -> List[int]:
        """Forward 1 token and evaluate LM_HEAD strictly on [lo..hi] (all else -128)."""
        x = self.forward_layers(tok, h)
        lm_w, lm_b, lm_m = self.lm_head.weights, self.lm_head.bias, self.lm_head.mult_q15
        logits = [-128] * M_OUT
        for v in range(lo, hi + 1):
            logits[v] = scaled_dot_row(lm_w[v], x, lm_m, lm_b[v])
        return logits

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_WEIGHT_BYTES)
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHHH",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            TOP_K,
            N_TEMPS,
            DEFAULT_TEMP,
            N_CHORDS,
            N_BASS_WORDS,
            N_DRUM_WORDS,
            OFF_SIGMOID,
            OFF_TANH,
            OFF_EXP,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            0,  # crc16 placeholder
            TOTAL_WEIGHT_BYTES,
            0,  # flags
        )

        buf[OFF_SIGMOID : OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH : OFF_TANH + 256] = bytes(v & 0xFF for v in self.tanh_lut)
        assert len(self.exp_luts) == N_TEMPS
        for t in range(N_TEMPS):
            off = OFF_EXP + t * 256
            buf[off : off + 256] = bytes(self.exp_luts[t])

        pos = OFF_EMB
        assert len(self.emb) == VOCAB_SIZE
        for row in self.emb:
            assert len(row) == D_MODEL
            buf[pos : pos + D_MODEL] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += D_MODEL
        assert pos == OFF_LAYERS

        for lyr in self.layers:
            packed = lyr.pack()
            buf[pos : pos + len(packed)] = packed
            pos += len(packed)
        assert pos == OFF_LM_HEAD

        lm_packed = self.lm_head.pack()
        buf[pos : pos + len(lm_packed)] = lm_packed
        pos += len(lm_packed)
        assert pos == TOTAL_WEIGHT_BYTES

        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x1C, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "ChipModel":
        assert len(data) == TOTAL_WEIGHT_BYTES, f"Expected {TOTAL_WEIGHT_BYTES} B, got {len(data)} B"
        (
            magic, ver, n_layers, d_model, d_ff, vocab, m_out, top_k, n_temps,
            def_temp, n_ch, n_bw, n_dw,
            off_sig, off_tanh, off_exp, off_emb, off_layers, off_lm,
            crc_stored, total_b, flags,
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHH", data, 0)
        assert magic == MAGIC and ver == VERSION
        assert (n_layers, d_model, d_ff, vocab, m_out, top_k, n_temps) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, TOP_K, N_TEMPS
        )
        assert (off_sig, off_tanh, off_exp, off_emb, off_layers, off_lm, total_b) == (
            OFF_SIGMOID, OFF_TANH, OFF_EXP, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_WEIGHT_BYTES
        )

        verify = bytearray(data)
        verify[0x1C] = 0
        verify[0x1D] = 0
        crc_calc = crc16_ccitt(bytes(verify))
        assert crc_calc == crc_stored, f"CRC mismatch: {crc_calc:04X} != {crc_stored:04X}"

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
        assert pos == TOTAL_WEIGHT_BYTES

        return cls(
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_luts=exp_luts,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


# =============================================================================
# 1-Token-Per-Launch GSU State Machine & Galois LFSR
# =============================================================================


def init_session(seed_u16: int) -> Tuple[List[List[int]], int]:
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


def sample_top_k(logits: Sequence[int], lo: int, hi: int, exp_lut: Sequence[int], rng: int) -> Tuple[int, int]:
    """Exact GSU-2 Top-8 division-free Galois-LFSR sampler over [lo..hi]."""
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
    return chosen, rng


# =============================================================================
# Exact 4-Window Composition Engine & SPC_ABI.md §5 Detokenizer
# =============================================================================


@dataclass
class ComposedSong:
    seed_u16: int
    temp_idx: int
    # Raw emitted token units
    chords_a_toks: List[int]
    chords_b_toks: List[int]
    arp_toks: List[int]
    bass_a_toks: List[int]
    bass_b_toks: List[int]
    drums_a_toks: List[int]
    drums_b_toks: List[int]
    drums_fill_toks: List[int]
    lead_a_bars: List[List[Tuple[int, int]]]
    lead_b_bars: List[List[Tuple[int, int]]]
    lead_ap_b3: List[Tuple[int, int]]
    counter_bars: List[List[Tuple[int, int]]]
    outro_bars: List[List[Tuple[int, int]]]
    # Budget telemetry
    window_emitted: List[int]
    window_steps: List[int]
    total_emitted: int
    total_steps: int
    # Decoded SPC_ABI.md §5 ARAM buffers
    aram_units: Dict[str, bytes]
    # Decrunch blip pitches (W1 emitted tokens)
    decrunch_blips: List[int]
    # Final state
    rng_after: int
    final_state_crc16: int
    # Optional per-step golden trace
    trace: Optional[List[Dict[str, Any]]] = None


def decode_chords_aram(chord_toks: Sequence[int]) -> bytes:
    """4 chord tokens -> 16 B (8 half-bars x (arp_root_midi, arp_xy))."""
    assert len(chord_toks) == 4
    out = bytearray()
    for t in chord_toks:
        arp_r, arp_xy, _ = CHORD_TABLE[t - CHORD_BASE]
        out.extend((arp_r, arp_xy, arp_r, arp_xy))
    assert len(out) == 16
    return bytes(out)


def decode_bass_aram(bass_toks: Sequence[int], chord_toks: Sequence[int], vocab: VocabTables) -> bytes:
    """4 bass beat tokens + 4 bar chords -> 64 B (64 rows x 1 B matching SPC_ABI.md §5)."""
    assert len(bass_toks) == 4 and len(chord_toks) == 4
    out = bytearray()
    for ch_t in chord_toks:
        _, arp_xy, bass_r = CHORD_TABLE[ch_t - CHORD_BASE]
        if arp_xy == 0x0C:
            third = 3 if (ch_t - CHORD_BASE) == 8 else 4
        else:
            third = (arp_xy >> 4) & 0x0F
        for bt in bass_toks:
            word = vocab.bass_words[bt - BASS_WORD_BASE]
            for code in word:
                acc = code & 0x80
                v = code & 0x7F
                if v == 0:
                    out.append(0x00)  # HOLD
                elif v == 1:
                    out.append(0x01)  # REST
                elif v == 26:
                    out.append(((bass_r + third) & 0x7F) | acc)
                else:
                    out.append(((bass_r + (v - 2)) & 0x7F) | acc)
    assert len(out) == 64
    return bytes(out)


def decode_drums_1bar(beat_toks: Sequence[int], vocab: VocabTables) -> bytes:
    """4 drum beat tokens -> 16 B (16 rows x 1 B SPC_ABI.md §5.1 bitmask)."""
    assert len(beat_toks) == 4
    out = bytearray()
    for dt in beat_toks:
        out.extend(vocab.drum_words[dt - DRUM_GROOVE_BASE])
    assert len(out) == 16
    return bytes(out)


def decode_drums_4bar(groove_1bar: bytes, fill_1bar: bytes) -> bytes:
    """Expand 1-bar groove + 1-bar fill -> 64 B (crash on r0, fill on b3 r8..15)."""
    assert len(groove_1bar) == 16 and len(fill_1bar) == 16
    out = bytearray()
    b0 = bytearray(groove_1bar)
    b0[0] |= CR
    out.extend(b0)
    out.extend(groove_1bar)
    out.extend(groove_1bar)
    out.extend(groove_1bar[:8])
    out.extend(fill_1bar[8:16])
    assert len(out) == 64
    return bytes(out)


def decode_melody_bar(events: Sequence[Tuple[int, int]], max_events: int) -> bytes:
    """Decode list of (pitch_tok, dur_tok) pairs into 32 B (16 rows x (note, fx))."""
    out = bytearray(32)
    row = 0
    for ev_idx, (pt, dt) in enumerate(events):
        if row >= 16:
            break
        d, fx = DUR_FX_TABLE[dt - MEL_DUR_BASE]
        if ev_idx == max_events - 1 or ev_idx == len(events) - 1:
            eff = min(16 - row, d) if ev_idx < max_events - 1 else (16 - row)
        else:
            eff = min(16 - row, d)
        if ev_idx == len(events) - 1 and row + eff < 16:
            eff = 16 - row
        note_byte = PITCH_TABLE[pt - MEL_PITCH_BASE]
        fx_byte = 0x00 if pt == MEL_REST_TOK else fx
        out[2 * row] = note_byte
        out[2 * row + 1] = fx_byte
        # Continuation rows remain (0x00, 0x00) = HOLD
        row += eff
    assert len(out) == 32
    return bytes(out)


def token_to_blip_midi(tok: int) -> int:
    if MEL_PITCH_BASE < tok < MEL_PITCH_BASE + N_MEL_PITCHES:
        return PITCH_TABLE[tok - MEL_PITCH_BASE]
    return BLIP_SCALE_LUT[tok & 15]


def compose_full_song(
    model: ChipModel,
    vocab: VocabTables,
    seed_u16: int,
    temp_idx: int = DEFAULT_TEMP,
    record_trace: bool = False,
) -> ComposedSong:
    """Run the EXACT 4-window autoregressive MinGRU composition protocol (ml/SPEC.md §5)."""
    h, rng = init_session(seed_u16)
    exp_lut = model.exp_luts[temp_idx & 3]
    trace: Optional[List[Dict[str, Any]]] = [] if record_trace else None

    step_cnt = 0
    cur_tok: Optional[int] = None  # last token produced/queued, not yet fed into forward_layers
    cur_win = 0
    win_emitted = [0, 0, 0, 0]
    win_steps = [0, 0, 0, 0]
    decrunch_blips: List[int] = []

    def _feed_prefix(tok: int) -> None:
        """Execute M_CMD_STEP_PREFIX(tok) on GSU."""
        nonlocal step_cnt
        model.forward_layers(tok, h)
        step_cnt += 1
        win_steps[cur_win] += 1
        if trace is not None:
            trace.append({
                "step": step_cnt,
                "window": cur_win + 1,
                "cmd": M_CMD_STEP_PREFIX,
                "in_tok": tok,
                "lo": 0,
                "hi": 0,
                "out_tok": None,
                "rng_after": rng,
                "state_crc16": state_crc16(h),
                "h0": list(h[0]),
                "h1": list(h[1]),
            })

    def _step_sample(tok: int, lo: int, hi: int) -> int:
        """Execute M_CMD_STEP_SAMPLE(tok, lo, hi) on GSU."""
        nonlocal step_cnt, rng
        logits = model.step_logits(tok, h, lo=lo, hi=hi)
        chosen, rng = sample_top_k(logits, lo, hi, exp_lut, rng)
        step_cnt += 1
        win_steps[cur_win] += 1
        win_emitted[cur_win] += 1
        if cur_win == 0:
            decrunch_blips.append(token_to_blip_midi(chosen))
        if trace is not None:
            trace.append({
                "step": step_cnt,
                "window": cur_win + 1,
                "cmd": M_CMD_STEP_SAMPLE,
                "in_tok": tok,
                "lo": lo,
                "hi": hi,
                "out_tok": chosen,
                "rng_after": rng,
                "state_crc16": state_crc16(h),
                "h0": list(h[0]),
                "h1": list(h[1]),
            })
        return chosen

    def _push_cond(cond_tok: int) -> None:
        """Commit any pending cur_tok via STEP_PREFIX, then set cur_tok = cond_tok."""
        nonlocal cur_tok
        if cur_tok is not None:
            _feed_prefix(cur_tok)
        cur_tok = cond_tok

    def _emit_fixed(role_tok: int, count: int, lo: int, hi: int) -> List[int]:
        nonlocal cur_tok
        _push_cond(role_tok)
        out: List[int] = []
        for _ in range(count):
            assert cur_tok is not None
            nxt = _step_sample(cur_tok, lo, hi)
            out.append(nxt)
            cur_tok = nxt
        return out

    def _emit_melody_bar(chord_tok: int, max_events: int, role_tok: Optional[int] = None) -> List[Tuple[int, int]]:
        nonlocal cur_tok
        if role_tok is not None:
            _push_cond(role_tok)
        _push_cond(chord_tok)
        events: List[Tuple[int, int]] = []
        row = 0
        ev = 0
        while row < 16 and ev < max_events:
            assert cur_tok is not None
            pt = _step_sample(cur_tok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1)
            cur_tok = pt
            d_hi = MEL_DUR_BASE + 5 if pt == MEL_REST_TOK else MEL_DUR_BASE + N_MEL_DUR_FX - 1
            dt = _step_sample(cur_tok, MEL_DUR_BASE, d_hi)
            cur_tok = dt
            events.append((pt, dt))
            d_rows = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
            eff = (16 - row) if (ev == max_events - 1) else min(d_rows, 16 - row)
            row += eff
            ev += 1
        return events

    # -------------------------------------------------------------------------
    # WINDOW 1: Bar 1 DECRUNCH (96 GSU frames available)
    # -------------------------------------------------------------------------
    cur_win = 0
    chords_a_toks = _emit_fixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1)
    chords_b_toks = _emit_fixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1)
    arp_toks = _emit_fixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1)
    bass_a_toks = _emit_fixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1)
    drums_a_toks = _emit_fixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1)
    drums_fill_toks = _emit_fixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1)
    lead_a_b0 = _emit_melody_bar(chords_a_toks[0], max_events=7, role_tok=ROLE_LEAD_A)
    lead_a_b1 = _emit_melody_bar(chords_a_toks[1], max_events=7)

    # -------------------------------------------------------------------------
    # WINDOW 2: Bar 2 FISSION SLACK (~55 GSU frames available)
    # -------------------------------------------------------------------------
    cur_win = 1
    lead_a_b2 = _emit_melody_bar(chords_a_toks[2], max_events=7)
    lead_a_b3 = _emit_melody_bar(chords_a_toks[3], max_events=7)
    lead_a_bars = [lead_a_b0, lead_a_b1, lead_a_b2, lead_a_b3]

    # -------------------------------------------------------------------------
    # WINDOW 3: Bar 11 FREEZE-BEAT #1 (96 GSU frames available)
    # -------------------------------------------------------------------------
    cur_win = 2
    bass_b_toks = _emit_fixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1)
    drums_b_toks = _emit_fixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1)
    lead_b_bars = [
        _emit_melody_bar(chords_b_toks[0], max_events=6, role_tok=ROLE_LEAD_B),
        _emit_melody_bar(chords_b_toks[1], max_events=6),
        _emit_melody_bar(chords_b_toks[2], max_events=6),
        _emit_melody_bar(chords_b_toks[3], max_events=6),
    ]

    # -------------------------------------------------------------------------
    # WINDOW 4: Bar 23 FREEZE-BEAT #2 (96 GSU frames available)
    # 100% GSU-composed LEAD_AP b3 (5 ev) + COUNTER (3,3) + 4-bar OUTRO (4,4,4,5) over CHORDS_A!
    # Hard cap: 12 + 15 + 39 = 66 steps (~90.1 f <= 96 f @ 1.365 f/step, typ ~57 steps = 78 f!)
    # -------------------------------------------------------------------------
    cur_win = 3
    lead_ap_b3 = _emit_melody_bar(chords_a_toks[3], max_events=5, role_tok=ROLE_LEAD_AP)
    counter_bars = [
        _emit_melody_bar(chords_a_toks[2], max_events=3, role_tok=ROLE_COUNTER),
        _emit_melody_bar(chords_a_toks[3], max_events=3),
    ]
    outro_bars = [
        _emit_melody_bar(chords_a_toks[0], max_events=4, role_tok=ROLE_OUTRO),
        _emit_melody_bar(chords_a_toks[1], max_events=4),
        _emit_melody_bar(chords_a_toks[2], max_events=4),
        _emit_melody_bar(chords_a_toks[3], max_events=5),
    ]
    # Final commit so h reflects entire song
    assert cur_tok is not None
    _feed_prefix(cur_tok)

    # -------------------------------------------------------------------------
    # Detokenize all units into exact SPC_ABI.md §5 ARAM buffers
    # -------------------------------------------------------------------------
    chords_a_bin = decode_chords_aram(chords_a_toks)
    chords_b_bin = decode_chords_aram(chords_b_toks)
    arp_cfg_bin = bytes((arp_toks[0] - ARP_STYLE_BASE, arp_toks[1] - ARP_STYLE_BASE, 0))
    bass_a_bin = decode_bass_aram(bass_a_toks, chords_a_toks, vocab)
    bass_b_bin = decode_bass_aram(bass_b_toks, chords_b_toks, vocab)
    drums_fill_bin = decode_drums_1bar(drums_fill_toks, vocab)
    drums_a_1bar = decode_drums_1bar(drums_a_toks, vocab)
    drums_b_1bar = decode_drums_1bar(drums_b_toks, vocab)
    drums_a_bin = decode_drums_4bar(drums_a_1bar, drums_fill_bin)
    drums_b_bin = decode_drums_4bar(drums_b_1bar, drums_fill_bin)

    lead_a_bin = b"".join(decode_melody_bar(b, 7) for b in lead_a_bars)
    lead_b_bin = b"".join(decode_melody_bar(b, 6) for b in lead_b_bars)
    lead_ap_bin = lead_a_bin[:96] + decode_melody_bar(lead_ap_b3, 5)
    counter_bin = decode_melody_bar(counter_bars[0], 3) + decode_melody_bar(counter_bars[1], 3)
    outro_caps = (4, 4, 4, 5)
    outro_bin = b"".join(decode_melody_bar(b, cap) for b, cap in zip(outro_bars, outro_caps))

    aram_units: Dict[str, bytes] = {
        "CHORDS_A": chords_a_bin,      # $1000 (16 B)
        "CHORDS_B": chords_b_bin,      # $1012 (16 B)
        "ARP_CFG": arp_cfg_bin,        # $1024 (3 B)
        "BASS_A": bass_a_bin,          # $1040 (64 B)
        "BASS_B": bass_b_bin,          # $1084 (64 B)
        "DRUMS_A": drums_a_bin,        # $10C8 (64 B)
        "DRUMS_B": drums_b_bin,        # $110C (64 B)
        "DRUMS_FILL": drums_fill_bin,  # $1150 (16 B)
        "LEAD_A": lead_a_bin,          # $1180 (128 B)
        "LEAD_B": lead_b_bin,          # $1204 (128 B)
        "LEAD_AP": lead_ap_bin,        # $1288 (128 B)
        "COUNTER": counter_bin,        # $130C (64 B)
        "OUTRO": outro_bin,            # $1350 (128 B = 4 full bars!)
    }

    total_emitted = sum(win_emitted)
    total_steps = sum(win_steps)
    assert total_emitted <= 200, f"Emitted token budget exceeded: {total_emitted} > 200"

    return ComposedSong(
        seed_u16=seed_u16,
        temp_idx=temp_idx,
        chords_a_toks=chords_a_toks,
        chords_b_toks=chords_b_toks,
        arp_toks=arp_toks,
        bass_a_toks=bass_a_toks,
        bass_b_toks=bass_b_toks,
        drums_a_toks=drums_a_toks,
        drums_b_toks=drums_b_toks,
        drums_fill_toks=drums_fill_toks,
        lead_a_bars=lead_a_bars,
        lead_b_bars=lead_b_bars,
        lead_ap_b3=lead_ap_b3,
        counter_bars=counter_bars,
        outro_bars=outro_bars,
        window_emitted=win_emitted,
        window_steps=win_steps,
        total_emitted=total_emitted,
        total_steps=total_steps,
        aram_units=aram_units,
        decrunch_blips=decrunch_blips,
        rng_after=rng,
        final_state_crc16=state_crc16(h),
        trace=trace,
    )


# =============================================================================
# Exporters: golden_vectors.json & seed0_song.json
# =============================================================================

ARAM_SLOT_ADDRS: Dict[str, int] = {
    "CHORDS_A": 0x1000,
    "CHORDS_B": 0x1012,
    "ARP_CFG": 0x1024,
    "BASS_A": 0x1040,
    "BASS_B": 0x1084,
    "DRUMS_A": 0x10C8,
    "DRUMS_B": 0x110C,
    "DRUMS_FILL": 0x1150,
    "LEAD_A": 0x1180,
    "LEAD_B": 0x1204,
    "LEAD_AP": 0x1288,
    "COUNTER": 0x130C,
    "OUTRO": 0x1350,
}


def export_golden_vectors(
    model: ChipModel,
    vocab: VocabTables,
    weights_bytes: bytes,
    vocab_bytes: bytes,
    seeds: Sequence[int],
    out_path: Path,
) -> Dict[str, Any]:
    """Export bit-exact golden vectors (h[0][64], h[1][64], tokens, ARAM units) for @snes-engine."""
    runs: List[Dict[str, Any]] = []
    for sd in seeds:
        song = compose_full_song(model, vocab, seed_u16=sd, temp_idx=DEFAULT_TEMP, record_trace=True)
        assert song.trace is not None
        runs.append({
            "seed_u16": sd,
            "temp_idx": DEFAULT_TEMP,
            "window_emitted": song.window_emitted,
            "window_steps": song.window_steps,
            "total_emitted": song.total_emitted,
            "total_steps": song.total_steps,
            "rng_after": song.rng_after,
            "final_state_crc16": song.final_state_crc16,
            "decrunch_blips": song.decrunch_blips,
            "aram_units_hex": {k: v.hex() for k, v in song.aram_units.items()},
            "steps": song.trace,
        })

    manifest = {
        "format": "CHIP_v1",
        "weights_bytes": len(weights_bytes),
        "weights_crc16": struct.unpack_from("<H", weights_bytes, 0x1C)[0],
        "weights_sha256": hashlib.sha256(weights_bytes).hexdigest(),
        "vocab_bytes": len(vocab_bytes),
        "vocab_crc16": struct.unpack_from("<H", vocab_bytes, VOCAB_OFF_CRC)[0],
        "vocab_sha256": hashlib.sha256(vocab_bytes).hexdigest(),
        "arch": {
            "n_layers": N_LAYERS,
            "d_model": D_MODEL,
            "d_ff": D_FF,
            "vocab_size": VOCAB_SIZE,
            "m_out": M_OUT,
            "top_k": TOP_K,
            "macs_per_prefix": N_LAYERS * (D_MODEL * D_MODEL * 2 + D_FF * D_MODEL * 2),
            "macs_per_sample_avg": N_LAYERS * (D_MODEL * D_MODEL * 2 + D_FF * D_MODEL * 2) + 16 * D_MODEL,
        },
        "runs": runs,
    }
    out_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def format_melody_tracker(mel_bytes: bytes) -> List[str]:
    lines: List[str] = []
    n_bars = len(mel_bytes) // 32
    for b in range(n_bars):
        cells = []
        for r in range(16):
            n = mel_bytes[b * 32 + 2 * r]
            fx = mel_bytes[b * 32 + 2 * r + 1]
            s = midi_name(n)
            if fx:
                s += f"/{fx:02X}"
            cells.append(s)
        lines.append(f"b{b}: " + " ".join(cells))
    return lines


def export_seed0_song(song: ComposedSong, vocab: VocabTables, out_path: Path) -> Dict[str, Any]:
    """Export full decoded 37.5-bar song for seed 0 in exact SPC_ABI.md §5 format for @spc-sound."""
    units_out: Dict[str, Any] = {}
    for name, raw in song.aram_units.items():
        padded = bytearray(raw)
        while len(padded) % 3 != 0:
            padded.append(0)
        units_out[name] = {
            "aram_addr": ARAM_SLOT_ADDRS[name],
            "aram_addr_hex": f"0x{ARAM_SLOT_ADDRS[name]:04X}",
            "size_bytes": len(raw),
            "triplets": len(padded) // 3,
            "bytes": list(raw),
            "hex": raw.hex(),
        }

    doc = {
        "format": "WRONG_DECADE_SONG_v1",
        "spc_abi_version": "1.0",
        "bpm": 150,
        "bars_total": 37.5,
        "duration_sec": 60.0,
        "seed_u16": song.seed_u16,
        "temp_idx": song.temp_idx,
        "chords_a_names": [CHORD_NAMES[t] for t in song.chords_a_toks],
        "chords_b_names": [CHORD_NAMES[t] for t in song.chords_b_toks],
        "arp_styles": [t - ARP_STYLE_BASE for t in song.arp_toks],
        "window_emitted": song.window_emitted,
        "window_steps": song.window_steps,
        "total_emitted": song.total_emitted,
        "total_steps": song.total_steps,
        "decrunch_blips_midi": song.decrunch_blips,
        "bar_order_hex": vocab.bar_order.hex(),
        "aram_units": units_out,
        "tracker_preview": {
            "LEAD_A": format_melody_tracker(song.aram_units["LEAD_A"]),
            "LEAD_B": format_melody_tracker(song.aram_units["LEAD_B"]),
            "LEAD_AP_b3": format_melody_tracker(song.aram_units["LEAD_AP"][96:128]),
            "COUNTER": format_melody_tracker(song.aram_units["COUNTER"]),
            "OUTRO": format_melody_tracker(song.aram_units["OUTRO"]),
        },
    }
    out_path.write_text(json.dumps(doc, indent=2) + "\n")
    return doc


# =============================================================================
# Fast 32 kHz Stereo Keygen Chip Synth WAV Renderer (Exact 60.00 s Arrangement)
# =============================================================================


def _midi_hz(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def _render_pulse_note(
    n_samples: int,
    sr: int,
    f_start: float,
    f_end: float,
    duty_start: float,
    duty_end: float,
    amp: float,
    vib_depth_semi: float = 0.0,
    vib_delay_sec: float = 0.10,
    stacc_samples: Optional[int] = None,
    retrig_samples: Optional[int] = None,
) -> np.ndarray:
    t = np.arange(n_samples, dtype=np.float64) / sr
    if f_start != f_end:
        # Smooth slide over first 0.08 s
        alpha = np.minimum(1.0, t / 0.08)
        freq = f_start + (f_end - f_start) * alpha
    else:
        freq = np.full(n_samples, f_start, dtype=np.float64)

    if vib_depth_semi > 0.0:
        vib_env = np.clip((t - vib_delay_sec) / 0.08, 0.0, 1.0)
        freq = freq * (2.0 ** (vib_env * vib_depth_semi * np.sin(2.0 * math.pi * 6.0 * t) / 12.0))

    phase = np.cumsum(freq / sr) % 1.0
    duty = np.linspace(duty_start, duty_end, n_samples)
    sig = np.where(phase < duty, 1.0, -1.0)

    # Crisp chip envelope
    env = np.ones(n_samples, dtype=np.float64)
    atk = min(64, n_samples)
    env[:atk] = np.linspace(0.0, 1.0, atk)
    if stacc_samples is not None and stacc_samples < n_samples:
        rel = min(160, n_samples - stacc_samples)
        env[stacc_samples : stacc_samples + rel] = np.linspace(1.0, 0.0, rel)
        env[stacc_samples + rel :] = 0.0
    elif retrig_samples is not None and retrig_samples < n_samples:
        # E9x retrigger dip
        pos = retrig_samples
        while pos < n_samples:
            w = min(48, n_samples - pos)
            env[pos : pos + w] *= np.linspace(0.15, 1.0, w)
            pos += retrig_samples
    else:
        rel = min(220, n_samples)
        env[-rel:] *= np.linspace(1.0, 0.25, rel)
    return sig * env * amp


def _render_kick(sr: int) -> np.ndarray:
    n = int(0.14 * sr)
    t = np.arange(n, dtype=np.float64) / sr
    freq = 46.0 + 180.0 * np.exp(-t * 42.0)
    phase = 2.0 * math.pi * np.cumsum(freq / sr)
    body = np.sin(phase) * np.exp(-t * 22.0)
    click = np.sin(2.0 * math.pi * 1800.0 * t) * np.exp(-t * 260.0) * 0.45
    return np.tanh((body + click) * 1.4) * 0.52


def _render_snare(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.16 * sr)
    t = np.arange(n, dtype=np.float64) / sr
    body = np.sin(2.0 * math.pi * (195.0 - 45.0 * np.minimum(1.0, t * 25.0)) * t) * np.exp(-t * 32.0)
    noise = rng.uniform(-1.0, 1.0, n)
    # Crisp high-pass on snare noise
    noise[1:] = noise[1:] - 0.55 * noise[:-1]
    snap = noise * np.exp(-t * 24.0)
    return (body * 0.55 + snap * 0.65) * 0.44


def _render_hat(sr: int, rng: np.random.Generator, open_hat: bool = False) -> np.ndarray:
    dur = 0.16 if open_hat else 0.042
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr
    noise = rng.uniform(-1.0, 1.0, n)
    noise[1:] = noise[1:] - 0.85 * noise[:-1]
    decay = 16.0 if open_hat else 85.0
    return noise * np.exp(-t * decay) * (0.20 if open_hat else 0.16)


def _render_crash(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.90 * sr)
    t = np.arange(n, dtype=np.float64) / sr
    noise = rng.uniform(-1.0, 1.0, n)
    noise[1:] = noise[1:] - 0.82 * noise[:-1]
    return noise * np.exp(-t * 4.5) * 0.28


def _render_tom(sr: int, f0: float, f1: float) -> np.ndarray:
    n = int(0.15 * sr)
    t = np.arange(n, dtype=np.float64) / sr
    freq = f1 + (f0 - f1) * np.exp(-t * 28.0)
    phase = 2.0 * math.pi * np.cumsum(freq / sr)
    return np.sin(phase) * np.exp(-t * 18.0) * 0.36


def render_song_to_wav(song: ComposedSong, vocab: VocabTables, out_path: Path, sr: int = 32000) -> Dict[str, float]:
    """Render full 37.5-bar (60.00 s) WRONG DECADE keygen tune to 32 kHz stereo WAV."""
    row_samp = sr // 10  # exact 0.100 s/row at 150 BPM = 3,200 samples
    tick_samp = row_samp // 6  # ~533 samples/tick (60 Hz!)
    total_rows = 37 * 16 + 8  # 600 rows = 60.00 s exact!
    total_samp = total_rows * row_samp

    buf_l = np.zeros(total_samp + sr, dtype=np.float64)
    buf_r = np.zeros(total_samp + sr, dtype=np.float64)
    dry_echo_l = np.zeros(total_samp + sr, dtype=np.float64)
    dry_echo_r = np.zeros(total_samp + sr, dtype=np.float64)

    rng = np.random.default_rng(song.seed_u16 + 1993)
    kick_s = _render_kick(sr)
    snare_s = _render_snare(sr, rng)
    chat_s = _render_hat(sr, rng, False)
    ohat_s = _render_hat(sr, rng, True)
    crash_s = _render_crash(sr, rng)
    tom_hi = _render_tom(sr, 280.0, 140.0)
    tom_md = _render_tom(sr, 210.0, 105.0)
    tom_lo = _render_tom(sr, 155.0, 75.0)

    def mix(start: int, sig: np.ndarray, pan_l: float, pan_r: float, echo_send: float = 0.0) -> None:
        end = min(len(buf_l), start + len(sig))
        n = end - start
        if n <= 0:
            return
        s = sig[:n]
        buf_l[start:end] += s * pan_l
        buf_r[start:end] += s * pan_r
        if echo_send > 0.0:
            dry_echo_l[start:end] += s * pan_l * echo_send
            dry_echo_r[start:end] += s * pan_r * echo_send

    chords_a = song.aram_units["CHORDS_A"]
    chords_b = song.aram_units["CHORDS_B"]
    arp_cfg = song.aram_units["ARP_CFG"]
    bass_a = song.aram_units["BASS_A"]
    bass_b = song.aram_units["BASS_B"]
    drums_a = song.aram_units["DRUMS_A"]
    drums_b = song.aram_units["DRUMS_B"]
    drums_fill = song.aram_units["DRUMS_FILL"]
    lead_a = song.aram_units["LEAD_A"]
    lead_b = song.aram_units["LEAD_B"]
    lead_ap = song.aram_units["LEAD_AP"]
    counter_u = song.aram_units["COUNTER"]
    outro_u = song.aram_units["OUTRO"]

    lead_units = {0: lead_a, 1: lead_b, 2: lead_ap, 3: counter_u, 4: outro_u}
    bass_units = {0: bass_a, 1: bass_b}
    drum_units = {0: drums_a, 1: drums_b, 2: drums_fill}
    chord_units = {0: chords_a, 1: chords_b}

    # Pre-schedule Bar 1 DECRUNCH audible token blips (spread across rows 0..14!)
    if song.decrunch_blips:
        n_blips = min(46, len(song.decrunch_blips))
        for i in range(n_blips):
            pos = int((i / max(1, n_blips)) * (14.5 * row_samp))
            bm = song.decrunch_blips[i]
            blip = _render_pulse_note(tick_samp * 2, sr, _midi_hz(bm), _midi_hz(bm), 0.125, 0.125, 0.24)
            mix(pos, blip, 0.75, 0.75, echo_send=0.35)

    # Helper to extract note spans from a melody bar so sustained notes render smoothly!
    def bar_melody_events(mel_buf: bytes, bar_sub: int) -> List[Tuple[int, int, int, int]]:
        """Returns list of (start_row, dur_rows, midi, fx)."""
        base = (bar_sub * 32) % len(mel_buf)
        evs: List[Tuple[int, int, int, int]] = []
        r = 0
        while r < 16:
            n = mel_buf[base + 2 * r]
            fx = mel_buf[base + 2 * r + 1]
            if n >= 0x20:
                d = 1
                while r + d < 16 and mel_buf[base + 2 * (r + d)] == 0x00:
                    d += 1
                evs.append((r, d, n, fx))
                r += d
            else:
                r += 1
        return evs

    last_lead_midi = 69
    # Collect row-level lead events for 3-row fake echo
    fake_echo_queue: List[Tuple[int, int, float, int]] = []  # (start_samp, dur_samp, midi, fx)

    for bar_idx in range(38):
        order = vocab.bar_order[bar_idx * 8 : (bar_idx + 1) * 8]
        f0, f1, ch_sel, bs_sel, dr_sel, ld_sel, trans_u8, fx_byte = order
        trans = trans_u8 - 256 if trans_u8 >= 128 else trans_u8

        LEAD_EN = bool(f0 & 0x01)
        ECHO_EN = bool(f0 & 0x02)
        ARP_EN = bool(f0 & 0x04)
        BASS_EN = bool(f0 & 0x08)
        DRUMS_EN = bool(f0 & 0x10)
        OCT_DBL = bool(f0 & 0x20)
        HALF_TIME = bool(f0 & 0x40)
        DBL_HATS = bool(f0 & 0x80)

        CRASH_R0 = bool(f1 & 0x01)
        STAB_R0 = bool(f1 & 0x02)
        RISER_EN = bool(f1 & 0x04)
        REST_R15 = bool(f1 & 0x08)
        STUTTER_FILL = bool(f1 & 0x10)
        FISSION_ROLL = bool(f1 & 0x20)
        DROP_B4 = bool(f1 & 0x40)
        FINAL_STAB = bool(f1 & 0x80)

        arp_oct = 12 if (fx_byte & 0x80) else 0
        ch_u, ch_b = (ch_sel >> 4) & 0xF, ch_sel & 0xF
        bs_u, bs_b = (bs_sel >> 4) & 0xF, bs_sel & 0xF
        dr_u, dr_b = (dr_sel >> 4) & 0xF, dr_sel & 0xF
        ld_u, ld_b = (ld_sel >> 4) & 0xF, ld_sel & 0xF

        n_rows_bar = 8 if bar_idx == 37 else 16
        bar_start_row = bar_idx * 16

        # Track kick rows for sidechain ducking
        kick_rows = set()
        if DRUMS_EN and not FINAL_STAB:
            dbuf = drum_units.get(dr_u, drums_a)
            dbase = (dr_b * 16) % len(dbuf)
            for r in range(n_rows_bar):
                if (DROP_B4 and r >= 12) or (REST_R15 and r == 15):
                    continue
                dm = dbuf[dbase + r]
                if DBL_HATS and not (dm & S):
                    dm |= CH
                if STUTTER_FILL:
                    # Accelerating snare roll on Freeze bars 11 & 23
                    dm = (S if (r >= 8 or r % 2 == 0) else 0) | (K if r in (0, 4) else 0)
                pos = (bar_start_row + r) * row_samp
                if dm & K:
                    kick_rows.add(r)
                    mix(pos, kick_s, 0.90, 0.90)
                if dm & S:
                    mix(pos, snare_s, 0.85, 0.85, echo_send=0.18)
                    if STUTTER_FILL and r >= 12:
                        mix(pos + row_samp // 2, snare_s * 0.85, 0.85, 0.85, echo_send=0.15)
                elif dm & OH:
                    mix(pos, ohat_s, 0.72, 0.88)
                elif dm & CH:
                    mix(pos, chat_s, 0.85, 0.72)
                if dm & CR:
                    mix(pos, crash_s, 0.80, 0.95, echo_send=0.25)
                if dm & TH:
                    mix(pos, tom_hi, 0.95, 0.65, echo_send=0.20)
                if dm & TM:
                    mix(pos, tom_md, 0.80, 0.80, echo_send=0.20)
                if dm & TL:
                    mix(pos, tom_lo, 0.65, 0.95, echo_send=0.20)

        if FISSION_ROLL:
            # Bar 2: 16th snare roll crescendo + bass octave pickup r8..14
            for r in range(15):
                pos = (bar_start_row + r) * row_samp
                g = 0.25 + 0.75 * (r / 14.0)
                mix(pos, snare_s * g, 0.85, 0.85, echo_send=0.15)
            root_m = chords_a[0] - 12
            for r in range(8, 15):
                pos = (bar_start_row + r) * row_samp
                bm = root_m + (12 if r % 2 == 1 else 0)
                t_b = np.arange(int(row_samp * 0.75), dtype=np.float64) / sr
                saw = (2.0 * ((t_b * _midi_hz(bm)) % 1.0) - 1.0) * np.exp(-t_b * 10.0) * 0.30
                mix(pos, saw, 0.88, 0.88)

        if CRASH_R0:
            mix(bar_start_row * row_samp, crash_s, 0.85, 0.95, echo_send=0.30)

        if STAB_R0:
            # Key-change or final Bm chord stab
            root_m = chords_a[0] + trans
            for semi in (0, 3, 7, 12):
                stab = _render_pulse_note(int(row_samp * 4.5), sr, _midi_hz(root_m + semi),
                                          _midi_hz(root_m + semi), 0.25, 0.50, 0.14)
                mix(bar_start_row * row_samp, stab, 0.85, 0.85, echo_send=0.45)

        if FINAL_STAB and bar_idx == 36:
            mix(bar_start_row * row_samp, kick_s * 1.1, 0.95, 0.95)
            # Final echoing bass root
            f_sub = _midi_hz(45 + trans)
            t_f = np.arange(int(row_samp * 12), dtype=np.float64) / sr
            sub = np.sin(2.0 * math.pi * f_sub * t_f) * np.exp(-t_f * 2.5) * 0.35
            mix(bar_start_row * row_samp, sub, 0.90, 0.90, echo_send=0.30)

        if FINAL_STAB and bar_idx == 37:
            # Final echoing token blip on tail row 0
            blip = _render_pulse_note(tick_samp * 3, sr, _midi_hz(81 + trans), _midi_hz(81 + trans), 0.125, 0.25, 0.26)
            mix(bar_start_row * row_samp, blip, 0.80, 0.80, echo_send=0.65)

        if RISER_EN:
            # Reverse-noise riser on second half of bar
            r_start = (bar_start_row + 8) * row_samp
            r_len = 7 * row_samp if REST_R15 else 8 * row_samp
            t_r = np.arange(r_len, dtype=np.float64) / sr
            env_r = (t_r / (r_len / sr)) ** 2.0
            noise = rng.uniform(-1.0, 1.0, r_len)
            # Sweeping crisp filter
            riser = noise * env_r * 0.22
            mix(r_start, riser, 0.70, 0.90, echo_send=0.25)

        # V2: 60 Hz 0xy Arp (panned L, ducked on kick)
        if ARP_EN and not FINAL_STAB:
            cbuf = chord_units.get(ch_u, chords_a)
            arp_style = arp_cfg[0 if ch_u == 0 else 1]
            for r in range(n_rows_bar):
                if (DROP_B4 and r >= 12) or (REST_R15 and r == 15):
                    continue
                if FISSION_ROLL and r % 2 == 1:
                    continue
                if arp_style == 1 and r % 2 == 1:
                    continue
                hb = (ch_b * 2 + (1 if r >= 8 else 0)) % 8
                root_m = cbuf[hb * 2] + trans + arp_oct
                xy = cbuf[hb * 2 + 1]
                s1 = (xy >> 4) & 0xF
                s2 = xy & 0xF
                intervals = (0, s1, s2) if xy != 0x0C else (0, 12, 0)
                duck = 0.55 if r in kick_rows else 1.0
                dur_ticks = 4 if arp_style == 0 else (10 if arp_style == 1 else 6)
                pos = (bar_start_row + r) * row_samp
                for tk in range(dur_ticks):
                    semi = intervals[tk % 3]
                    f = _midi_hz(root_m + semi)
                    t_tk = np.arange(tick_samp, dtype=np.float64) / sr
                    p = np.where(((t_tk * f) % 1.0) < 0.125, 1.0, -1.0) * 0.16 * duck
                    if HALF_TIME:
                        p *= 0.72
                    mix(pos + tk * tick_samp, p, 0.95, 0.35, echo_send=0.32 if HALF_TIME else 0.18)

        # V3: Bass (16th octave bounce or sub-sine in breakdown, ducked on kick)
        if BASS_EN and not FINAL_STAB:
            if bs_u == 2:
                # Sub-sine root hold (Act III breakdown)
                cbuf = chord_units.get(ch_u, chords_a)
                root_m = cbuf[(ch_b * 2) % 8 * 2] - 12 + trans
                t_s = np.arange(n_rows_bar * row_samp, dtype=np.float64) / sr
                sub = np.sin(2.0 * math.pi * _midi_hz(root_m) * t_s) * 0.32
                mix(bar_start_row * row_samp, sub, 0.92, 0.92)
            else:
                bbuf = bass_units.get(bs_u, bass_a)
                bbase = (bs_b * 16) % len(bbuf)
                for r in range(n_rows_bar):
                    if (DROP_B4 and r >= 12) or (REST_R15 and r == 15) or (STUTTER_FILL and r >= 8):
                        continue
                    bval = bbuf[bbase + r]
                    if bval <= 0x01:
                        continue
                    acc = 1.18 if (bval & 0x80) else 0.92
                    bm = (bval & 0x7F) + trans
                    duck = 0.55 if r in kick_rows else 1.0
                    n_s = int(row_samp * 0.72)
                    t_b = np.arange(n_s, dtype=np.float64) / sr
                    freq = _midi_hz(bm)
                    # Punchy slap attack + bright chip saw
                    saw = 2.0 * ((t_b * freq) % 1.0) - 1.0
                    sub = np.sin(2.0 * math.pi * freq * t_b)
                    slap = np.exp(-t_b * 45.0) * 0.5 + 0.5
                    env = np.exp(-t_b * 6.5) * slap
                    sig = (saw * 0.55 + sub * 0.55) * env * 0.30 * acc * duck
                    mix((bar_start_row + r) * row_samp, sig, 0.92, 0.92)

        # V0: Lead (+ V1 Fake Echo or Octave Double / Counter)
        if LEAD_EN and not FINAL_STAB:
            lbuf = lead_units.get(ld_u, lead_a)
            evs = bar_melody_events(lbuf, ld_b)
            for start_r, dur_r, m_base, fx in evs:
                if (DROP_B4 and start_r >= 12) or (REST_R15 and start_r == 15):
                    continue
                if DROP_B4:
                    dur_r = min(dur_r, 12 - start_r)
                if REST_R15:
                    dur_r = min(dur_r, 15 - start_r)
                if HALF_TIME and start_r >= 8:
                    continue
                m = m_base + trans
                n_s = dur_r * row_samp * (2 if HALF_TIME else 1)
                f_end = _midi_hz(m)
                f_start = _midi_hz(last_lead_midi) if (0x31 <= fx <= 0x3F) else f_end
                vib = 0.22 if (0x41 <= fx <= 0x4F) else (0.14 if dur_r >= 4 else 0.0)
                v_del = 0.02 if (0x41 <= fx <= 0x4F) else 0.12
                stacc = (tick_samp * (fx & 0xF)) if (0xE1 <= fx <= 0xE5) else None
                retrig = (tick_samp * (fx & 0xF)) if (0x91 <= fx <= 0x9F) else None

                # PWM sweep 18% -> 46%
                lead_sig = _render_pulse_note(
                    n_s, sr, f_start, f_end, 0.18, 0.46, 0.27,
                    vib_depth_semi=vib, vib_delay_sec=v_del,
                    stacc_samples=stacc, retrig_samples=retrig,
                )
                pos = (bar_start_row + start_r) * row_samp
                mix(pos, lead_sig, 0.85, 0.95, echo_send=0.35 if HALF_TIME else 0.22)

                if ECHO_EN and not OCT_DBL:
                    fake_echo_queue.append((pos + 3 * row_samp, n_s, m, fx))
                elif OCT_DBL and not (29 <= bar_idx <= 30):
                    # Octave double on V1 panned R!
                    oct_sig = _render_pulse_note(
                        n_s, sr, f_start * 2.0, f_end * 2.0, 0.25, 0.125, 0.11,
                        vib_depth_semi=vib, vib_delay_sec=v_del, stacc_samples=stacc,
                    )
                    mix(pos, oct_sig, 0.35, 0.90, echo_send=0.22)

                last_lead_midi = m

        # Counter-melody on Bars 30..31 (bar_idx 29, 30) on V1!
        if bar_idx in (29, 30):
            cevs = bar_melody_events(counter_u, bar_idx - 29)
            for start_r, dur_r, m_base, fx in cevs:
                m = m_base + trans
                n_s = dur_r * row_samp
                csig = _render_pulse_note(n_s, sr, _midi_hz(m), _midi_hz(m), 0.375, 0.25, 0.18, vib_depth_semi=0.14)
                mix((bar_start_row + start_r) * row_samp, csig, 0.35, 0.95, echo_send=0.25)

    # Mix 3-row fake echo queue (-6 dB panned R)
    for pos, n_s, m, fx in fake_echo_queue:
        if pos < total_samp - 16 * row_samp:
            esig = _render_pulse_note(n_s, sr, _midi_hz(m), _midi_hz(m), 0.25, 0.25, 0.13)
            mix(pos, esig, 0.35, 0.95, echo_send=0.12)

    # 96 ms S-DSP stereo slapback echo (EDL=6 -> 3,072 samples @ 32 kHz)
    edl = int(0.096 * sr)
    efb = 0.34
    echo_l = np.zeros_like(dry_echo_l)
    echo_r = np.zeros_like(dry_echo_r)
    # 4 taps of stereo feedback approximation (fast & vectorized!)
    g = 0.42
    for tap in range(1, 7):
        sh = tap * edl
        if sh >= len(echo_l):
            break
        if tap % 2 == 1:
            echo_l[sh:] += dry_echo_r[:-sh] * g
            echo_r[sh:] += dry_echo_l[:-sh] * g
        else:
            echo_l[sh:] += dry_echo_l[:-sh] * g
            echo_r[sh:] += dry_echo_r[:-sh] * g
        g *= efb

    out_l = buf_l[:total_samp] + echo_l[:total_samp]
    out_r = buf_r[:total_samp] + echo_r[:total_samp]

    # Act III Bars 20..22 (bar_idx 19, 20, 21) S-DSP FIR low-pass + sweep!
    lp_start = 19 * 16 * row_samp
    lp_end = 22 * 16 * row_samp
    kernel = np.array([10, 20, 32, 36, 20, 8, 1], dtype=np.float64) / 127.0
    seg_l = np.convolve(out_l[lp_start:lp_end], kernel, mode="same")
    seg_r = np.convolve(out_r[lp_start:lp_end], kernel, mode="same")
    # Bars 20..21: full lowpass; Bar 22: linear sweep back to bright flat!
    n_hold = 2 * 16 * row_samp
    n_sweep = 16 * row_samp
    blend = np.concatenate([np.ones(n_hold), np.linspace(1.0, 0.0, n_sweep)])
    out_l[lp_start:lp_end] = out_l[lp_start:lp_end] * (1.0 - blend) + seg_l * blend
    out_r[lp_start:lp_end] = out_r[lp_start:lp_end] * (1.0 - blend) + seg_r * blend

    # Smooth final fadeout over tail rows 4..7 so 60.00 s ends dead clean
    fade_n = 4 * row_samp
    fade = np.linspace(1.0, 0.0, fade_n)
    out_l[-fade_n:] *= fade
    out_r[-fade_n:] *= fade

    # Soft-clip limiter & normalize to -1.5 dBFS
    peak = max(float(np.max(np.abs(out_l))), float(np.max(np.abs(out_r))), 1e-6)
    scale = 0.84 / peak
    out_l = np.tanh(out_l * scale * 1.05) * 0.90
    out_r = np.tanh(out_r * scale * 1.05) * 0.90

    pcm_l = np.clip(np.round(out_l * 32767.0), -32768, 32767).astype(np.int16)
    pcm_r = np.clip(np.round(out_r * 32767.0), -32768, 32767).astype(np.int16)
    interleaved = np.empty(total_samp * 2, dtype=np.int16)
    interleaved[0::2] = pcm_l
    interleaved[1::2] = pcm_r

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(interleaved.tobytes())

    rms = float(np.sqrt(np.mean((out_l ** 2 + out_r ** 2) * 0.5)))
    return {
        "duration_sec": round(total_samp / sr, 3),
        "peak_dbfs": round(20.0 * math.log10(max(1e-6, max(float(np.max(np.abs(out_l))), float(np.max(np.abs(out_r)))))), 2),
        "rms_dbfs": round(20.0 * math.log10(max(1e-6, rms)), 2),
    }


if __name__ == "__main__":
    # Quick self-test of packing/unpacking & binary sizes
    vt = VocabTables()
    vb = vt.pack()
    assert len(vb) == TOTAL_VOCAB_BYTES
    vt2 = VocabTables.unpack(vb)
    assert vt2.pack() == vb
    print(f"VocabTables OK: {len(vb)} B (0x{len(vb):04X}), BAR_ORDER={len(vt.bar_order)} B")
