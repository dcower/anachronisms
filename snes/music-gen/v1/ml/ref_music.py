"""Bit-exact pure-integer reference engine for SMUS v1 (SNES AI Music).

Implements EVERY equation, binary table, slot mask, S-DSP pitch mapping, and
persistent-state infinite streaming protocol in snes-ai-music/ml/SPEC.md:
- Engine A: 2-layer 1.58-bit MinGRU + ReLU FFN (L=2, D=64, D_ff=64, V=92,
  M_out=80, 24 tokens/bar, 4 Temperature EXP_LUTS, 20,198 B = 0x4EE6 single-bank).
- Persistent hidden state h[2][64] across infinite bars with 2-token bar prefix
  [STYLE_TOK, PHRASE_POS_TOK] and tail commit on LEAD_7.
- Exact 4-track bar decoder, musicality metrics evaluator, 16-bit SNES stereo
  WAV synthesizer (with style-specific BRR-like timbres & FIR stereo echo),
  piano-roll showcase PNG renderer, and golden manifest exporter.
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
# Constants matching SPEC.md verbatim (SMUS v1)
# =============================================================================

MAGIC = b"SMUS"
VERSION = 1

N_LAYERS = 2
D_MODEL = 64
D_FF = 64
M_OUT = 80
N_STYLES = 8
N_PHRASE_POS = 4
STYLE_TOK_BASE = M_OUT                       # 80..87
POS_TOK_BASE = STYLE_TOK_BASE + N_STYLES     # 88..91
VOCAB_SIZE = POS_TOK_BASE + N_PHRASE_POS     # 92

TOKENS_PER_BAR = 24
STEPS_PER_BAR = 8
TOP_K = 8
N_TEMPS = 4
TEMPERATURES: Tuple[float, ...] = (0.45, 0.70, 0.95, 1.25)
TEMP_NAMES: Tuple[str, ...] = ("PURE", "BALANCED", "CREATIVE", "WILD")

MIDI_BASE = 40  # E2
N_PITCHES = 48  # MIDI 40..87 (E2..Eb6)

# Token layout ranges (inclusive)
CHORD_BASE = 0     # 0..15 (16 chords)
ARP_BASE = 16      # 16..23 (8 arp modes)
DYN_BASE = 24      # 24..27 (4 bar dynamics)
DRUM_BASE = 28     # 28..35 (8 quarter-beat drum micro-patterns)
BASS_HOLD = 36
BASS_REST = 37
BASS_NOTE_BASE = 38  # 38..51 -> MIDI 40..53 (E2..F3)
BASS_MIDI_MIN = 40
BASS_N_NOTES = 14
LEAD_HOLD = 52
LEAD_REST = 53
LEAD_NOTE_BASE = 54  # 54..79 -> MIDI 59..84 (B3..C6)
LEAD_MIDI_MIN = 59
LEAD_N_NOTES = 26

# Fixed binary section offsets (20,198 B = 0x4EE6)
HEADER_SIZE = 64
OFF_MUSIC_TABLES = 0x0040
OFF_CHORD_NOTES = 0x0040   # 48 B: 16 x 3 uint8
OFF_ARP_PATTERNS = 0x0070  # 64 B: 8 x 8 uint8
OFF_DRUM_BEATS = 0x00B0    # 16 B: 8 x 2 uint8
OFF_SLOT_BOUNDS = 0x00C0   # 48 B: 24 x 2 uint8
OFF_LUTS = 0x0100
OFF_SIGMOID = 0x0100       # 256 B
OFF_TANH = 0x0200          # 256 B
OFF_EXP = 0x0300           # 1,024 B (4 x 256 B)
OFF_STYLE_META = 0x0700    # 128 B (8 x 16 B)
OFF_SDSP_PITCH = 0x0780    # 96 B (48 x uint16 LE)
OFF_DYN_VOL = 0x07E0       # 4 B
OFF_EMB = 0x0800           # 5,888 B (92 x 64 int8, ends 0x1F00)
OFF_LAYERS = 0x1F00        # 10,900 B (2 x 5,450 B, ends 0x4994)
OFF_LM_HEAD = 0x4994       # 1,362 B (80 x 64 ternary block, ends 0x4EE6)
TOTAL_BYTES = 0x4EE6       # 20,198 B

STYLE_NAMES: Tuple[str, ...] = (
    "OVERWORLD", "BOSS", "WATER", "STARLIGHT",
    "DUNGEON", "FOREST", "CYBER", "VICTORY",
)
STYLE_ID: Dict[str, int] = {name: i for i, name in enumerate(STYLE_NAMES)}

CHORD_NAMES: Tuple[str, ...] = (
    "C", "Dm", "Em", "F", "G", "Am", "Bb", "D",
    "E", "A", "Bm", "Fm", "Ab", "Cm", "Bdim", "Esus4",
)
CHORD_ID: Dict[str, int] = {name: i for i, name in enumerate(CHORD_NAMES)}

CHORD_NOTES: Tuple[Tuple[int, int, int], ...] = (
    (48, 52, 55),  # 0: C     (C3, E3, G3)
    (50, 53, 57),  # 1: Dm    (D3, F3, A3)
    (52, 55, 59),  # 2: Em    (E3, G3, B3)
    (53, 57, 60),  # 3: F     (F3, A3, C4)
    (55, 59, 62),  # 4: G     (G3, B3, D4)
    (57, 60, 64),  # 5: Am    (A3, C4, E4)
    (58, 62, 65),  # 6: Bb    (Bb3, D4, F4)
    (50, 54, 57),  # 7: D     (D3, F#3, A3)
    (52, 56, 59),  # 8: E     (E3, G#3, B3)
    (57, 61, 64),  # 9: A     (A3, C#4, E4)
    (59, 62, 66),  # 10: Bm   (B3, D4, F#4)
    (53, 56, 60),  # 11: Fm   (F3, Ab3, C4)
    (56, 60, 63),  # 12: Ab   (Ab3, C4, Eb4)
    (48, 51, 55),  # 13: Cm   (C3, Eb3, G3)
    (59, 62, 65),  # 14: Bdim (B3, D4, F4)
    (52, 57, 59),  # 15: Esus4(E3, A3, B3)
)

ARP_NAMES: Tuple[str, ...] = (
    "PAD_HOLD", "ARP_UP", "ARP_UPDOWN", "PULSE_OFF",
    "GALLOP", "SWAY", "STACCATO", "SHIMMER",
)
ARP_ID: Dict[str, int] = {name: i for i, name in enumerate(ARP_NAMES)}

ARP_PATTERNS: Tuple[Tuple[int, ...], ...] = (
    (0x07, 0x10, 0x10, 0x10, 0x07, 0x10, 0x10, 0x10),  # 0: PAD_HOLD
    (0x01, 0x02, 0x04, 0x09, 0x01, 0x02, 0x04, 0x09),  # 1: ARP_UP
    (0x01, 0x02, 0x04, 0x09, 0x04, 0x02, 0x04, 0x02),  # 2: ARP_UPDOWN
    (0x00, 0x07, 0x00, 0x07, 0x00, 0x07, 0x00, 0x07),  # 3: PULSE_OFF
    (0x01, 0x04, 0x09, 0x04, 0x01, 0x04, 0x09, 0x04),  # 4: GALLOP
    (0x01, 0x06, 0x10, 0x06, 0x01, 0x06, 0x10, 0x06),  # 5: SWAY
    (0x07, 0x00, 0x06, 0x00, 0x07, 0x00, 0x06, 0x00),  # 6: STACCATO
    (0x07, 0x10, 0x02, 0x04, 0x09, 0x10, 0x04, 0x02),  # 7: SHIMMER
)

DYN_NAMES: Tuple[str, ...] = ("MP", "MF", "F", "FF")
DYN_VOL_SCALE: Tuple[int, ...] = (96, 112, 124, 127)

DRUM_NAMES: Tuple[str, ...] = (
    "D_REST", "D_KICK_HAT", "D_SNARE_HAT", "D_KICK_DBL",
    "D_SNARE_TOM", "D_TOM_ROLL", "D_CRASH_KICK", "D_HAT_SYNC",
)
DRUM_ID: Dict[str, int] = {name: i for i, name in enumerate(DRUM_NAMES)}

# Bitmask: 0x01=KICK, 0x02=SNARE, 0x04=CH_HAT, 0x08=CRASH, 0x10=TOM
DRUM_BEATS: Tuple[Tuple[int, int], ...] = (
    (0x00, 0x00),  # 0: D_REST
    (0x05, 0x04),  # 1: D_KICK_HAT
    (0x06, 0x04),  # 2: D_SNARE_HAT
    (0x05, 0x05),  # 3: D_KICK_DBL
    (0x06, 0x10),  # 4: D_SNARE_TOM
    (0x10, 0x12),  # 5: D_TOM_ROLL
    (0x09, 0x04),  # 6: D_CRASH_KICK
    (0x04, 0x05),  # 7: D_HAT_SYNC
)

SLOT_BOUNDS: Tuple[Tuple[int, int], ...] = (
    (0, 15),   # 0: CHORD_H1
    (0, 15),   # 1: CHORD_H2
    (16, 23),  # 2: ARP_MODE
    (24, 27),  # 3: DYN
    (28, 35),  # 4: DRUM_B0
    (28, 35),  # 5: DRUM_B1
    (28, 35),  # 6: DRUM_B2
    (28, 35),  # 7: DRUM_B3
    (36, 51),  # 8: BASS_0
    (36, 51),  # 9: BASS_1
    (36, 51),  # 10: BASS_2
    (36, 51),  # 11: BASS_3
    (36, 51),  # 12: BASS_4
    (36, 51),  # 13: BASS_5
    (36, 51),  # 14: BASS_6
    (36, 51),  # 15: BASS_7
    (52, 79),  # 16: LEAD_0
    (52, 79),  # 17: LEAD_1
    (52, 79),  # 18: LEAD_2
    (52, 79),  # 19: LEAD_3
    (52, 79),  # 20: LEAD_4
    (52, 79),  # 21: LEAD_5
    (52, 79),  # 22: LEAD_6
    (52, 79),  # 23: LEAD_7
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
        style_id=0, name="OVERWORLD", bpm=124, ticks_250hz=60,
        lead_patch=0, bass_patch=0, chord_patch=0,
        echo_fb=32, echo_delay=3, echo_vol=28,
        lead_vol=116, bass_vol=108, chord_vol=72, drum_vol=92,
        accent_rgb=(72, 216, 112), bg_rgb=(16, 36, 56),
        scale_pcs=(0, 2, 4, 5, 7, 9, 11),  # C Major
        allowed_chords=(0, 1, 2, 3, 4, 5, 6),  # C, Dm, Em, F, G, Am, Bb
    ),
    StyleSpec(
        style_id=1, name="BOSS", bpm=140, ticks_250hz=54,
        lead_patch=1, bass_patch=1, chord_patch=1,
        echo_fb=28, echo_delay=2, echo_vol=24,
        lead_vol=120, bass_vol=114, chord_vol=78, drum_vol=108,
        accent_rgb=(248, 72, 72), bg_rgb=(40, 12, 18),
        scale_pcs=(9, 10, 11, 0, 2, 4, 5, 7, 8),  # A Min / Harm / Phryg
        allowed_chords=(5, 4, 3, 8, 6, 1, 14, 15),  # Am, G, F, E, Bb, Dm, Bdim, Esus4
    ),
    StyleSpec(
        style_id=2, name="WATER", bpm=96, ticks_250hz=78,
        lead_patch=2, bass_patch=2, chord_patch=2,
        echo_fb=72, echo_delay=5, echo_vol=52,
        lead_vol=108, bass_vol=104, chord_vol=84, drum_vol=56,
        accent_rgb=(64, 216, 248), bg_rgb=(10, 28, 52),
        scale_pcs=(2, 4, 5, 7, 9, 11, 0),  # D Dorian
        allowed_chords=(1, 0, 3, 4, 5, 2),  # Dm, C, F, G, Am, Em
    ),
    StyleSpec(
        style_id=3, name="STARLIGHT", bpm=104, ticks_250hz=72,
        lead_patch=3, bass_patch=3, chord_patch=3,
        echo_fb=68, echo_delay=5, echo_vol=48,
        lead_vol=110, bass_vol=100, chord_vol=86, drum_vol=62,
        accent_rgb=(208, 136, 248), bg_rgb=(20, 14, 48),
        scale_pcs=(5, 7, 9, 11, 0, 2, 4),  # F Lydian
        allowed_chords=(3, 4, 5, 0, 2, 1),  # F, G, Am, C, Em, Dm
    ),
    StyleSpec(
        style_id=4, name="DUNGEON", bpm=108, ticks_250hz=69,
        lead_patch=4, bass_patch=4, chord_patch=4,
        echo_fb=64, echo_delay=4, echo_vol=46,
        lead_vol=114, bass_vol=110, chord_vol=82, drum_vol=88,
        accent_rgb=(192, 96, 224), bg_rgb=(24, 12, 32),
        scale_pcs=(9, 10, 11, 0, 2, 3, 4, 5, 7, 8),  # A Harm Min / Dark modal
        allowed_chords=(5, 11, 8, 14, 1, 6, 13, 12, 4),  # Am, Fm, E, Bdim, Dm, Bb, Cm, Ab, G
    ),
    StyleSpec(
        style_id=5, name="FOREST", bpm=118, ticks_250hz=64,
        lead_patch=5, bass_patch=5, chord_patch=5,
        echo_fb=44, echo_delay=3, echo_vol=34,
        lead_vol=114, bass_vol=102, chord_vol=78, drum_vol=76,
        accent_rgb=(120, 232, 88), bg_rgb=(14, 38, 24),
        scale_pcs=(7, 9, 11, 0, 2, 4, 6),  # G Major
        allowed_chords=(4, 7, 2, 0, 10, 5),  # G, D, Em, C, Bm, Am
    ),
    StyleSpec(
        style_id=6, name="CYBER", bpm=132, ticks_250hz=57,
        lead_patch=6, bass_patch=6, chord_patch=6,
        echo_fb=48, echo_delay=3, echo_vol=38,
        lead_vol=118, bass_vol=114, chord_vol=80, drum_vol=104,
        accent_rgb=(48, 240, 224), bg_rgb=(12, 16, 40),
        scale_pcs=(4, 6, 7, 9, 11, 0, 2),  # E Minor
        allowed_chords=(2, 0, 7, 4, 10, 5, 15),  # Em, C, D, G, Bm, Am, Esus4
    ),
    StyleSpec(
        style_id=7, name="VICTORY", bpm=130, ticks_250hz=58,
        lead_patch=7, bass_patch=7, chord_patch=7,
        echo_fb=40, echo_delay=3, echo_vol=32,
        lead_vol=122, bass_vol=112, chord_vol=82, drum_vol=100,
        accent_rgb=(248, 216, 64), bg_rgb=(36, 24, 14),
        scale_pcs=(0, 2, 3, 4, 5, 7, 8, 9, 10, 11),  # C Major + Ab/Bb heroic fanfare
        allowed_chords=(0, 4, 5, 3, 1, 6, 12, 7),  # C, G, Am, F, Dm, Bb, Ab, D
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


def midi_name(midi: int) -> str:
    names = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
    return f"{names[midi % 12]}{(midi // 12) - 1}"


# =============================================================================
# Engine A: Pure-Integer 1.58-Bit MinGRU + SMUS v1 Binary Format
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
    emb: List[List[int]]           # [92][64] int8
    layers: List[LayerBlocks]      # [2]
    lm_head: TernaryBlock          # [80 x 64]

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
        # Header (64 B): <4s 12B 8H 2H 2B H  -> 4 + 12 + 16 + 4 + 2 + 2 = 40 B (0x28..0x3F zeros)
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHHHHBBH",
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
            N_PHRASE_POS,
            TOKENS_PER_BAR,
            STEPS_PER_BAR,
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
            MIDI_BASE,
            N_PITCHES,
            0,  # flags
        )

        # Music tables (0x0040..0x00EF)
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
        assert pos == 0x00F0

        # LUTs (0x0100..0x06FF)
        buf[OFF_SIGMOID : OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH : OFF_TANH + 256] = bytes(x & 0xFF for x in self.tanh_lut)
        assert len(self.exp_luts) == N_TEMPS
        for t_idx in range(N_TEMPS):
            off = OFF_EXP + t_idx * 256
            buf[off : off + 256] = bytes(self.exp_luts[t_idx])

        # Style metadata (0x0700..0x077F)
        pos = OFF_STYLE_META
        for spec in STYLE_SPECS:
            packed = spec.pack()
            assert len(packed) == 16
            buf[pos : pos + 16] = packed
            pos += 16
        assert pos == OFF_SDSP_PITCH

        # S-DSP pitch table (0x0780..0x07DF)
        for i, p in enumerate(SDSP_PITCH_TABLE):
            struct.pack_into("<H", buf, OFF_SDSP_PITCH + 2 * i, p & 0x3FFF)

        # Dynamics volume scale (0x07E0..0x07E3)
        buf[OFF_DYN_VOL : OFF_DYN_VOL + 4] = bytes(DYN_VOL_SCALE)

        # Embeddings (0x0800..0x1EFF)
        pos = OFF_EMB
        assert len(self.emb) == VOCAB_SIZE
        for row in self.emb:
            assert len(row) == D_MODEL
            buf[pos : pos + D_MODEL] = bytes(clamp_i8(v) & 0xFF for v in row)
            pos += D_MODEL
        assert pos == OFF_LAYERS

        # Layers (0x1F00..0x4993)
        for layer in self.layers:
            packed = layer.pack()
            buf[pos : pos + len(packed)] = packed
            pos += len(packed)
        assert pos == OFF_LM_HEAD

        # LM Head (0x4994..0x4EE5)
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
            n_ppos, tok_bar, stp_bar, top_k, n_temps,
            off_mt, off_luts, off_smeta, off_emb, off_layers, off_lm,
            crc_stored, total_b, off_pitch, off_sb, midi_base, n_pitches, flags,
        ) = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHHHBBH", data, 0)
        assert magic == MAGIC and ver == VERSION
        assert (n_layers, d_model, d_ff, vocab, m_out, n_styles, n_ppos) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_STYLES, N_PHRASE_POS
        )
        assert (tok_bar, stp_bar, top_k, n_temps, midi_base, n_pitches) == (
            TOKENS_PER_BAR, STEPS_PER_BAR, TOP_K, N_TEMPS, MIDI_BASE, N_PITCHES
        )
        assert (off_mt, off_luts, off_smeta, off_emb, off_layers, off_lm, total_b, off_pitch, off_sb) == (
            OFF_MUSIC_TABLES, OFF_LUTS, OFF_STYLE_META, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD,
            TOTAL_BYTES, OFF_SDSP_PITCH, OFF_SLOT_BOUNDS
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
    phrase_pos: int,
    temp_idx: int,
    h: List[List[int]],
    rng: int,
) -> Tuple[List[int], int]:
    """Generate one 24-token 4-track bar, updating persistent hidden state h in place.

    Matches SPEC.md §5.3 bit-for-bit.
    """
    assert 0 <= style_id < N_STYLES
    ppos = phrase_pos & 3
    exp_lut = model.exp_luts[temp_idx & 3]

    # Step 0: Bar Conditioning Prefix (<STYLE_id>, layers only, no LFSR advance)
    model.forward_layers(STYLE_TOK_BASE + style_id, h)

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

    # Step 25: Bar Tail State Commit (feed final LEAD_7 into h for Bar N+1 continuity)
    model.forward_layers(bar_tokens[TOKENS_PER_BAR - 1], h)
    return bar_tokens, rng


def generate_stream(
    model: SMUSModel,
    styles: Sequence[int],
    seed_u16: int = 0,
    temp_idx: int = 1,
) -> Tuple[List[List[int]], int, List[int]]:
    """Generate a multi-bar infinite stream with persistent hidden state h.

    Returns (bars, rng_after, per_bar_state_crcs).
    """
    h, rng = init_session(seed_u16)
    bars: List[List[int]] = []
    state_crcs: List[int] = []
    for bar_idx, s_id in enumerate(styles):
        bar, rng = generate_bar(model, s_id, bar_idx & 3, temp_idx, h, rng)
        bars.append(bar)
        state_crcs.append(state_crc16(h))
    return bars, rng, state_crcs


# =============================================================================
# 4-Track Bar Decoder & Musicality Evaluator
# =============================================================================


def decode_bar(bar: Sequence[int]) -> Dict[str, object]:
    """Decode a 24-token bar into structured 4-track musical events."""
    assert len(bar) == TOKENS_PER_BAR
    for pos, (lo, hi) in enumerate(SLOT_BOUNDS):
        assert lo <= bar[pos] <= hi, f"Slot {pos} token {bar[pos]} out of [{lo}, {hi}]"

    c1 = bar[0] - CHORD_BASE
    c2 = bar[1] - CHORD_BASE
    arp_mode = bar[2] - ARP_BASE
    dyn = bar[3] - DYN_BASE

    drum_steps: List[int] = []
    for b in range(4):
        d_id = bar[4 + b] - DRUM_BASE
        drum_steps.append(DRUM_BEATS[d_id][0])
        drum_steps.append(DRUM_BEATS[d_id][1])

    bass_steps: List[Tuple[str, Optional[int]]] = []
    for s in range(8):
        t = bar[8 + s]
        if t == BASS_HOLD:
            bass_steps.append(("hold", None))
        elif t == BASS_REST:
            bass_steps.append(("rest", None))
        else:
            bass_steps.append(("note", BASS_MIDI_MIN + (t - BASS_NOTE_BASE)))

    lead_steps: List[Tuple[str, Optional[int]]] = []
    for s in range(8):
        t = bar[16 + s]
        if t == LEAD_HOLD:
            lead_steps.append(("hold", None))
        elif t == LEAD_REST:
            lead_steps.append(("rest", None))
        else:
            lead_steps.append(("note", LEAD_MIDI_MIN + (t - LEAD_NOTE_BASE)))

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
            voiced: List[int] = []
            if cmd & 0x01:
                voiced.append(notes[0] + (12 if (cmd & 0x08) else 0))
            if cmd & 0x02:
                voiced.append(notes[1])
            if cmd & 0x04:
                voiced.append(notes[2])
            arp_events.append((cmd, voiced))

    return {
        "chord_h1": c1,
        "chord_h2": c2,
        "chord_h1_name": CHORD_NAMES[c1],
        "chord_h2_name": CHORD_NAMES[c2],
        "arp_mode": arp_mode,
        "arp_name": ARP_NAMES[arp_mode],
        "dyn": dyn,
        "dyn_name": DYN_NAMES[dyn],
        "drum_steps": drum_steps,
        "bass_steps": bass_steps,
        "lead_steps": lead_steps,
        "arp_events": arp_events,
    }


def evaluate_stream(bars: Sequence[Sequence[int]], styles: Sequence[int]) -> Dict[str, float]:
    """Evaluate musical consonance, harmonic lock, rhythmic diversity, and non-repetition."""
    assert len(bars) == len(styles) and len(bars) > 0
    n_bars = len(bars)

    total_lead_notes = 0
    scale_ok_lead = 0
    strong_lead_total = 0
    strong_lead_chord = 0
    total_bass_notes = 0
    bass_chord_ok = 0
    bass_root5_ok = 0
    chord_style_ok = 0
    non_silent_bars = 0
    bar4_fills = 0
    bar4_count = 0
    lead_pitches_per_bar: List[int] = []
    lead_holds = 0
    lead_rests = 0
    lead_attacks = 0

    for idx, (bar, s_id) in enumerate(zip(bars, styles)):
        dec = decode_bar(bar)
        spec = STYLE_SPECS[s_id]
        scale_set = set(spec.scale_pcs)
        allowed_chords = set(spec.allowed_chords)

        c1, c2 = int(dec["chord_h1"]), int(dec["chord_h2"])
        if c1 in allowed_chords:
            chord_style_ok += 1
        if c2 in allowed_chords:
            chord_style_ok += 1

        c1_pcs = {n % 12 for n in CHORD_NOTES[c1]}
        c2_pcs = {n % 12 for n in CHORD_NOTES[c2]}
        c1_r5 = {CHORD_NOTES[c1][0] % 12, CHORD_NOTES[c1][2] % 12}
        c2_r5 = {CHORD_NOTES[c2][0] % 12, CHORD_NOTES[c2][2] % 12}

        bar_lead_pitches = set()
        for s, (act, midi) in enumerate(dec["lead_steps"]):
            ch_pcs = c1_pcs if s < 4 else c2_pcs
            if act == "note" and midi is not None:
                lead_attacks += 1
                total_lead_notes += 1
                pc = midi % 12
                bar_lead_pitches.add(midi)
                if pc in scale_set or pc in ch_pcs:
                    scale_ok_lead += 1
                if s in (0, 4):
                    strong_lead_total += 1
                    # Chord tone or pleasant 9th/4th/6th color tone in scale
                    if pc in ch_pcs or pc in scale_set:
                        strong_lead_chord += 1
            elif act == "hold":
                lead_holds += 1
            else:
                lead_rests += 1

        for s, (act, midi) in enumerate(dec["bass_steps"]):
            ch_pcs = c1_pcs if s < 4 else c2_pcs
            r5_pcs = c1_r5 if s < 4 else c2_r5
            if act == "note" and midi is not None:
                total_bass_notes += 1
                pc = midi % 12
                if pc in ch_pcs or pc in scale_set:
                    bass_chord_ok += 1
                if pc in r5_pcs or pc in ch_pcs:
                    bass_root5_ok += 1

        if len(bar_lead_pitches) > 0:
            non_silent_bars += 1
        lead_pitches_per_bar.append(len(bar_lead_pitches))

        if (idx & 3) == 3:
            bar4_count += 1
            d_b3 = bar[7] - DRUM_BASE
            if d_b3 in (4, 5) or (bar[6] - DRUM_BASE) in (4, 5) or c1 != c2:
                bar4_fills += 1

    unique_bars = len({tuple(b) for b in bars})
    unique_lead_bars = len({tuple(b[16:24]) for b in bars})
    # Check adjacent bar exact repetition
    adj_repeats = sum(1 for i in range(1, n_bars) if tuple(bars[i]) == tuple(bars[i - 1]))

    scale_consonance = (scale_ok_lead + bass_chord_ok) / max(1, total_lead_notes + total_bass_notes)
    lead_scale_acc = scale_ok_lead / max(1, total_lead_notes)
    bass_harm_acc = bass_root5_ok / max(1, total_bass_notes)
    style_chord_acc = chord_style_ok / (2.0 * n_bars)

    return {
        "n_bars": n_bars,
        "scale_consonance": round(scale_consonance, 4),
        "lead_scale_acc": round(lead_scale_acc, 4),
        "bass_chord_acc": round(bass_harm_acc, 4),
        "style_chord_acc": round(style_chord_acc, 4),
        "unique_bar_ratio": round(unique_bars / n_bars, 4),
        "unique_lead_ratio": round(unique_lead_bars / n_bars, 4),
        "adjacent_repeat_rate": round(adj_repeats / max(1, n_bars - 1), 4),
        "non_silent_bar_rate": round(non_silent_bars / n_bars, 4),
        "avg_distinct_lead_pitches": round(sum(lead_pitches_per_bar) / n_bars, 2),
        "lead_attack_ratio": round(lead_attacks / (8.0 * n_bars), 4),
        "lead_hold_ratio": round(lead_holds / (8.0 * n_bars), 4),
        "lead_rest_ratio": round(lead_rests / (8.0 * n_bars), 4),
        "bar4_cadence_or_fill_rate": round(bar4_fills / max(1, bar4_count), 4),
    }


# =============================================================================
# Authentic 16-Bit SNES S-DSP Style Stereo WAV Renderer (32 kHz + FIR Echo)
# =============================================================================


def _midi_freq(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _synth_voice_wave(patch: int, freq: float, n_samp: int, sr: int, is_bass: bool = False) -> np.ndarray:
    t = np.arange(n_samp, dtype=np.float32) / float(sr)
    ph = 2.0 * np.pi * freq * t
    if is_bass:
        if patch in (0, 2, 3):  # TRI_BASS / SUB_SINE / MOOG_BASS
            sig = 0.72 * np.sin(ph) + 0.22 * np.sin(2.0 * ph) + 0.08 * np.sin(3.0 * ph)
            env = np.minimum(1.0, t / 0.006) * np.exp(-t * 2.2)
        elif patch in (1, 6):  # PICK_BASS / SAW_BASS
            sig = 0.55 * np.sin(ph) + 0.30 * np.sin(2.0 * ph) + 0.16 * np.sin(3.0 * ph) + 0.09 * np.sin(4.0 * ph)
            env = np.minimum(1.0, t / 0.003) * np.exp(-t * 3.8)
        elif patch == 5:  # PIZZ_BASS
            sig = 0.78 * np.sin(ph) + 0.20 * np.sin(2.0 * ph)
            env = np.minimum(1.0, t / 0.004) * np.exp(-t * 6.5)
        else:  # CONTRABASS / TUBA
            sig = 0.65 * np.sin(ph) + 0.28 * np.sin(2.0 * ph) + 0.14 * np.sin(3.0 * ph)
            env = np.minimum(1.0, t / 0.014) * np.exp(-t * 1.8)
        return (sig * env).astype(np.float32)

    # Lead / Chord patches (SNES BRR harmonic profiles + subtle vibrato)
    vib = 1.0 + 0.0045 * np.sin(2.0 * np.pi * 5.6 * t) * np.minimum(1.0, t / 0.12)
    ph_v = np.cumsum(2.0 * np.pi * (freq * vib) / float(sr), dtype=np.float64).astype(np.float32)

    if patch == 0:  # PULSE (Overworld square/25% pulse)
        sig = 0.55 * np.sin(ph_v) + 0.28 * np.sin(2.0 * ph_v) + 0.18 * np.sin(3.0 * ph_v) + 0.09 * np.sin(5.0 * ph_v)
        env = np.minimum(1.0, t / 0.008) * np.exp(-t * 1.4)
    elif patch == 1:  # SAW_GTR (Boss crunchy lead)
        sig = (
            0.48 * np.sin(ph_v) + 0.30 * np.sin(2.0 * ph_v) + 0.22 * np.sin(3.0 * ph_v)
            + 0.15 * np.sin(4.0 * ph_v) + 0.10 * np.sin(5.0 * ph_v)
        )
        sig = np.tanh(sig * 1.45)
        env = np.minimum(1.0, t / 0.005) * np.exp(-t * 1.6)
    elif patch == 2:  # FLUTE (Water airy sine+3rd)
        sig = 0.80 * np.sin(ph_v) + 0.16 * np.sin(2.0 * ph_v) + 0.06 * np.sin(3.0 * ph_v)
        env = np.minimum(1.0, t / 0.032) * np.exp(-t * 1.1)
    elif patch == 3:  # BELL (Starlight crystal celesta)
        sig = 0.68 * np.sin(ph) + 0.25 * np.sin(2.0 * ph) * np.exp(-t * 5.0) + 0.18 * np.sin(3.005 * ph) * np.exp(-t * 8.0)
        env = np.minimum(1.0, t / 0.004) * np.exp(-t * 2.8)
    elif patch == 4:  # ORGAN (Dungeon pipe organ)
        sig = 0.52 * np.sin(ph) + 0.30 * np.sin(2.0 * ph) + 0.18 * np.sin(3.0 * ph) + 0.16 * np.sin(4.0 * ph)
        env = np.minimum(1.0, t / 0.012) * np.exp(-t * 0.7)
    elif patch == 5:  # OCARINA (Forest warm hollow woodwind)
        sig = 0.82 * np.sin(ph_v) + 0.12 * np.sin(3.0 * ph_v)
        env = np.minimum(1.0, t / 0.020) * np.exp(-t * 1.4)
    elif patch == 6:  # SYNTH (Cyber bright supersaw-lite)
        sig = (
            0.46 * np.sin(ph_v) + 0.28 * np.sin(2.0 * ph_v + 0.4)
            + 0.20 * np.sin(3.0 * ph_v) + 0.14 * np.sin(4.0 * ph_v)
        )
        env = np.minimum(1.0, t / 0.006) * np.exp(-t * 1.8)
    else:  # 7: BRASS (Victory fanfare horn)
        bright = np.minimum(1.0, t / 0.035)
        sig = 0.50 * np.sin(ph_v) + (0.32 * bright) * np.sin(2.0 * ph_v) + (0.20 * bright) * np.sin(3.0 * ph_v) + (0.10 * bright) * np.sin(4.0 * ph_v)
        env = np.minimum(1.0, t / 0.016) * np.exp(-t * 1.0)
    return (sig * env).astype(np.float32)


def _synth_drum(mask: int, sr: int, rng_np: np.random.Generator) -> np.ndarray:
    n_samp = int(sr * 0.22)
    out = np.zeros(n_samp, dtype=np.float32)
    t = np.arange(n_samp, dtype=np.float32) / float(sr)
    if mask & 0x01:  # KICK
        f_inst = 48.0 + 130.0 * np.exp(-t * 36.0)
        ph = np.cumsum(2.0 * np.pi * f_inst / sr)
        out += 0.90 * np.sin(ph).astype(np.float32) * np.exp(-t * 16.0)
    if mask & 0x02:  # SNARE
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        body = np.sin(2.0 * np.pi * 185.0 * t) * np.exp(-t * 28.0)
        out += 0.48 * noise * np.exp(-t * 20.0) + 0.35 * body
    if mask & 0x04:  # CH_HAT
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        hp = np.diff(noise, prepend=0.0)
        out += 0.22 * hp * np.exp(-t * 58.0)
    if mask & 0x08:  # CRASH
        noise = rng_np.uniform(-1.0, 1.0, size=n_samp).astype(np.float32)
        hp = np.diff(noise, prepend=0.0)
        out += 0.32 * hp * np.exp(-t * 9.5)
    if mask & 0x10:  # TOM
        f_inst = 88.0 + 95.0 * np.exp(-t * 22.0)
        ph = np.cumsum(2.0 * np.pi * f_inst / sr)
        out += 0.62 * np.sin(ph).astype(np.float32) * np.exp(-t * 14.0)
    return out


def render_bars_to_wav(
    bars: Sequence[Sequence[int]],
    styles: Sequence[int],
    out_path: Path,
    sr: int = 32000,
) -> Path:
    """Render a multi-bar stream to 32 kHz 16-bit stereo SNES-style WAV with FIR echo."""
    assert len(bars) == len(styles) and len(bars) > 0
    rng_np = np.random.default_rng(1993)

    # Compute step boundaries (respecting each bar's BPM!)
    bar_step_samps: List[int] = [int(round(sr * 30.0 / STYLE_SPECS[s].bpm)) for s in styles]
    total_samps = sum(st * 8 for st in bar_step_samps) + int(sr * 1.2)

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

    # Flatten steps so held notes across barlines sustain cleanly
    lead_events: List[Tuple[int, int, int, float, int]] = []  # (start, dur, midi, gain, patch)
    bass_events: List[Tuple[int, int, int, float, int]] = []
    chord_events: List[Tuple[int, int, int, float, int, float]] = []  # (..., pan)

    cursor = 0
    cur_lead: Optional[List[int]] = None  # [start, dur, midi, gain_idx, patch]
    cur_bass: Optional[List[int]] = None

    for bar_i, (bar, s_id) in enumerate(zip(bars, styles)):
        spec = STYLE_SPECS[s_id]
        dec = decode_bar(bar)
        st_len = bar_step_samps[bar_i]
        dyn_scale = DYN_VOL_SCALE[int(dec["dyn"])] / 127.0

        lead_g = (spec.lead_vol / 127.0) * dyn_scale * 0.34
        bass_g = (spec.bass_vol / 127.0) * dyn_scale * 0.32
        chord_g = (spec.chord_vol / 127.0) * dyn_scale * 0.14
        drum_g = (spec.drum_vol / 127.0) * dyn_scale * 0.28

        for s in range(8):
            pos = cursor + s * st_len

            # Lead
            act, midi = dec["lead_steps"][s]
            if act == "note" and midi is not None:
                if cur_lead is not None:
                    lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
                cur_lead = [pos, st_len, midi, lead_g, spec.lead_patch]  # type: ignore[list-item]
            elif act == "hold" and cur_lead is not None:
                cur_lead[1] += st_len
            elif act == "rest":
                if cur_lead is not None:
                    lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
                    cur_lead = None

            # Bass
            b_act, b_midi = dec["bass_steps"][s]
            if b_act == "note" and b_midi is not None:
                if cur_bass is not None:
                    bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]
                cur_bass = [pos, st_len, b_midi, bass_g, spec.bass_patch]  # type: ignore[list-item]
            elif b_act == "hold" and cur_bass is not None:
                cur_bass[1] += st_len
            elif b_act == "rest":
                if cur_bass is not None:
                    bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]
                    cur_bass = None

            # Chord / Arp
            cmd, voiced = dec["arp_events"][s]
            if voiced:
                # Look ahead how many consecutive hold steps follow
                hold_steps = 1
                for k in range(s + 1, 8):
                    nxt_cmd, _ = dec["arp_events"][k]
                    if nxt_cmd == 0x10:
                        hold_steps += 1
                    else:
                        break
                dur = int(st_len * (hold_steps + 0.15))
                pans = (-0.35, 0.05, 0.35)
                for vi, nm in enumerate(voiced):
                    chord_events.append((pos, dur, nm, chord_g, spec.chord_patch, pans[vi % 3]))

            # Drums
            dmask = int(dec["drum_steps"][s])
            if dmask:
                dw = _synth_drum(dmask, sr, rng_np)
                add_stereo(dry_l, dry_r, pos, dw, drum_g, drum_g, echo_send=0.12)

        cursor += 8 * st_len

    if cur_lead is not None:
        lead_events.append(tuple(cur_lead))  # type: ignore[arg-type]
    if cur_bass is not None:
        bass_events.append(tuple(cur_bass))  # type: ignore[arg-type]

    for pos, dur, midi, gain, patch in lead_events:
        w = _synth_voice_wave(patch, _midi_freq(midi), dur + int(sr * 0.04), sr, is_bass=False)
        fade = min(int(sr * 0.025), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain * 0.94, gain * 1.06, echo_send=0.75)

    for pos, dur, midi, gain, patch in bass_events:
        w = _synth_voice_wave(patch, _midi_freq(midi), dur + int(sr * 0.02), sr, is_bass=True)
        fade = min(int(sr * 0.015), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        add_stereo(dry_l, dry_r, pos, w, gain, gain, echo_send=0.10)

    for pos, dur, midi, gain, patch, pan in chord_events:
        # Soft warm pad/harp voice (slightly gentler patch)
        cp = 3 if patch in (3, 5) else (2 if patch in (2, 4) else 0)
        w = _synth_voice_wave(cp, _midi_freq(midi), dur + int(sr * 0.05), sr, is_bass=False)
        fade = min(int(sr * 0.03), len(w))
        if fade > 0:
            w[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        gl = gain * (1.0 - pan)
        gr = gain * (1.0 + pan)
        add_stereo(dry_l, dry_r, pos, w, gl, gr, echo_send=0.85)

    # Authentic SNES S-DSP Stereo Feedback Echo (cross-fed subtle lowpass FIR!)
    ref_spec = STYLE_SPECS[styles[0]]
    delay_samps = max(512, int(sr * (ref_spec.echo_delay * 0.042)))  # lush SNES ping-pong echo
    fb = min(0.68, ref_spec.echo_fb / 100.0)
    evol = min(0.55, ref_spec.echo_vol / 95.0)
    echo_l = wet_in_l.copy()
    echo_r = wet_in_r.copy()
    # Simple 3-tap warm SNES lowpass + feedback taps (fast vectorized 5 repeats)
    tap_l = wet_in_l.copy()
    tap_r = wet_in_r.copy()
    for rep in range(1, 6):
        shift = delay_samps * rep
        if shift >= total_samps:
            break
        att = (fb ** rep)
        # Warm lowpass blur per bounce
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
# Piano-Roll Showcase PNG Renderer
# =============================================================================


def render_piano_roll_showcase(
    style_streams: Dict[int, List[List[int]]],
    morph_bars: List[List[int]],
    morph_styles: List[int],
    out_path: Path,
) -> Path:
    """Render a crisp 16-bit SNES studio piano-roll showcase across all 8 styles + live morph."""
    cols = 2
    rows = 4
    panel_w = 540
    panel_h = 175
    pad = 16
    header_h = 54
    morph_h = 185

    img_w = cols * panel_w + (cols + 1) * pad
    img_h = header_h + rows * panel_h + (rows + 1) * pad + morph_h + pad

    img = Image.new("RGB", (img_w, img_h), (10, 12, 22))
    draw = ImageDraw.Draw(img)

    # Top title banner
    draw.rectangle([0, 0, img_w, header_h], fill=(16, 20, 36))
    draw.line([0, header_h - 1, img_w, header_h - 1], fill=(56, 72, 112), width=2)
    draw.text(
        (pad, 10),
        "SNES AI MUSIC (SMUS v1) - INFINITE 4-TRACK 1.58-BIT MinGRU COMPOSER",
        fill=(248, 244, 220),
    )
    draw.text(
        (pad, 30),
        "L=2 D=64 (20.2 KB Single Bank) | 1.09M MACs/bar (~0.92s SuperFX) | Legend: BRIGHT=Lead  TEAL=Chord/Arp  GOLD=Bass  RED=Drums",
        fill=(152, 176, 212),
    )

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
    ) -> None:
        # Panel background + border
        draw.rectangle([x0, y0, x0 + pw, y0 + ph], fill=bg_rgb, outline=accent_rgb, width=1)
        draw.rectangle([x0 + 1, y0 + 1, x0 + pw - 1, y0 + 22], fill=(18, 22, 36))
        draw.text((x0 + 8, y0 + 5), title, fill=accent_rgb)

        n_bars = len(bars)
        total_steps = n_bars * 8
        gx0 = x0 + 8
        gy0 = y0 + 36
        gw = pw - 16
        gh_mel = ph - 66   # Pitch roll (MIDI 40..84)
        gh_drm = 20        # Drum lane at bottom
        gy_drm = gy0 + gh_mel + 4

        # Subtle grid & octave lines
        draw.rectangle([gx0, gy0, gx0 + gw, gy0 + gh_mel], fill=(8, 10, 18))
        draw.rectangle([gx0, gy_drm, gx0 + gw, gy_drm + gh_drm], fill=(14, 14, 24))
        for midi_ref in (48, 60, 72, 84):
            ny = gy0 + gh_mel - int((midi_ref - 39) / 47.0 * gh_mel)
            draw.line([gx0, ny, gx0 + gw, ny], fill=(28, 34, 52), width=1)

        step_w = gw / float(total_steps)
        midi_min, midi_max = 39, 86

        def midi_to_y(m: int) -> int:
            frac = (m - midi_min) / float(midi_max - midi_min)
            return gy0 + gh_mel - int(frac * gh_mel)

        prev_lead_midi: Optional[int] = None
        prev_bass_midi: Optional[int] = None

        for bi, (bar, s_id) in enumerate(zip(bars, styles)):
            bx = gx0 + int(bi * 8 * step_w)
            # Bar line + style boundary accent
            bar_col = (80, 96, 136) if bi > 0 else (40, 48, 72)
            if bi > 0 and styles[bi] != styles[bi - 1]:
                bar_col = STYLE_SPECS[s_id].accent_rgb
                draw.line([bx, gy0 - 12, bx, gy_drm + gh_drm], fill=bar_col, width=2)
            else:
                draw.line([bx, gy0, bx, gy_drm + gh_drm], fill=bar_col, width=1)

            dec = decode_bar(bar)
            c1n = str(dec["chord_h1_name"])
            c2n = str(dec["chord_h2_name"])
            clbl = c1n if c1n == c2n else f"{c1n}/{c2n}"
            draw.text((bx + 3, y0 + 24), clbl, fill=(184, 200, 224))

            for s in range(8):
                sx0 = gx0 + int((bi * 8 + s) * step_w)
                sx1 = max(sx0 + 2, gx0 + int((bi * 8 + s + 1) * step_w) - 1)

                # Chord / Arp notes (soft teal)
                _, voiced = dec["arp_events"][s]
                for vm in voiced:
                    cy = midi_to_y(vm)
                    draw.rectangle([sx0, cy - 1, sx1, cy + 1], fill=(56, 152, 168))

                # Bass notes (warm gold)
                b_act, b_m = dec["bass_steps"][s]
                if b_act == "note" and b_m is not None:
                    prev_bass_midi = b_m
                    by = midi_to_y(b_m)
                    draw.rectangle([sx0, by - 2, sx1, by + 2], fill=(240, 184, 64))
                elif b_act == "hold" and prev_bass_midi is not None:
                    by = midi_to_y(prev_bass_midi)
                    draw.rectangle([sx0, by - 1, sx1, by + 1], fill=(176, 132, 48))
                else:
                    prev_bass_midi = None

                # Lead notes (style bright accent + white core)
                l_act, l_m = dec["lead_steps"][s]
                if l_act == "note" and l_m is not None:
                    prev_lead_midi = l_m
                    ly = midi_to_y(l_m)
                    draw.rectangle([sx0, ly - 2, sx1, ly + 2], fill=accent_rgb)
                    draw.line([sx0 + 1, ly, sx1 - 1, ly], fill=(255, 255, 255), width=1)
                elif l_act == "hold" and prev_lead_midi is not None:
                    ly = midi_to_y(prev_lead_midi)
                    dim = tuple(max(40, int(c * 0.72)) for c in accent_rgb)
                    draw.rectangle([sx0, ly - 1, sx1, ly + 1], fill=dim)
                else:
                    prev_lead_midi = None

                # Drums (kick=red, snare=amber, hat/crash=cyan, tom=purple)
                dm = int(dec["drum_steps"][s])
                if dm & 0x01:
                    draw.rectangle([sx0, gy_drm + 13, sx1, gy_drm + 18], fill=(236, 76, 76))
                if dm & 0x02:
                    draw.rectangle([sx0, gy_drm + 7, sx1, gy_drm + 11], fill=(248, 192, 64))
                if dm & 0x10:
                    draw.rectangle([sx0, gy_drm + 7, sx1, gy_drm + 11], fill=(184, 108, 248))
                if dm & (0x04 | 0x08):
                    col_h = (255, 255, 255) if (dm & 0x08) else (96, 184, 224)
                    draw.rectangle([sx0, gy_drm + 2, sx1, gy_drm + 5], fill=col_h)

    for s_id in range(N_STYLES):
        r = s_id // cols
        c = s_id % cols
        x0 = pad + c * (panel_w + pad)
        y0 = header_h + pad + r * (panel_h + pad)
        spec = STYLE_SPECS[s_id]
        bars = style_streams[s_id][:8]
        title = f"[{s_id}] {spec.name} ({spec.bpm} BPM | EFB={spec.echo_fb} EDL={spec.echo_delay}) - 8-Bar Rollout"
        draw_roll_panel(x0, y0, panel_w, panel_h, title, bars, [s_id] * len(bars), spec.accent_rgb, spec.bg_rgb)

    # Bottom wide panel: Live Persistent-State Mid-Song Style Morph
    my0 = header_h + pad + rows * (panel_h + pad)
    mw = img_w - 2 * pad
    draw_roll_panel(
        pad,
        my0,
        mw,
        morph_h,
        "LIVE PERSISTENT-STATE STYLE MORPH (NO STATE RESET): OVERWORLD (Bars 1-4) -> BOSS (Bars 5-8) -> WATER (Bars 9-12)",
        morph_bars,
        morph_styles,
        (104, 240, 220),
        (14, 18, 30),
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
        bar, rng_after = generate_bar(model, style_id=0, phrase_pos=0, temp_idx=t_idx, h=h, rng=rng)
        temp_tests.append({
            "temp_idx": t_idx,
            "temp_name": TEMP_NAMES[t_idx],
            "temp": TEMPERATURES[t_idx],
            "seed_u16": 7,
            "style_id": 0,
            "phrase_pos": 0,
            "bar_tokens": bar,
            "rng_after": rng_after,
            "state_crc16": state_crc16(h),
        })

    # 2. 8-bar rollouts across ALL 8 styles (default temp_idx = 1 BALANCED)
    style_rollouts = []
    for s_id in range(N_STYLES):
        seed = 100 + s_id
        bars, rng_after, crcs = generate_stream(model, [s_id] * 8, seed_u16=seed, temp_idx=1)
        style_rollouts.append({
            "style_id": s_id,
            "style_name": STYLE_NAMES[s_id],
            "seed_u16": seed,
            "temp_idx": 1,
            "bars": bars,
            "rng_after": rng_after,
            "state_crc16_per_bar": crcs,
        })

    # 3. 12-bar live mid-song style-switch rollout (OVERWORLD -> BOSS -> WATER, NO state reset)
    morph_styles = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2]
    morph_bars, morph_rng, morph_crcs = generate_stream(model, morph_styles, seed_u16=42, temp_idx=1)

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
            "tokens_per_bar": TOKENS_PER_BAR,
            "steps_per_bar": STEPS_PER_BAR,
            "top_k": TOP_K,
            "n_temps": N_TEMPS,
            "macs_per_bar_sliced": 26 * (N_LAYERS * 5 * D_MODEL * D_MODEL) + sum((hi - lo + 1) * D_MODEL for lo, hi in SLOT_BOUNDS),
            "macs_per_bar_full": 26 * (N_LAYERS * 5 * D_MODEL * D_MODEL) + TOKENS_PER_BAR * M_OUT * D_MODEL,
        },
        "temp_unit_tests": temp_tests,
        "style_rollouts_8bar": style_rollouts,
        "morph_rollout_12bar": {
            "seed_u16": 42,
            "temp_idx": 1,
            "styles": morph_styles,
            "bars": morph_bars,
            "rng_after": morph_rng,
            "state_crc16_per_bar": morph_crcs,
        },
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
    parser = argparse.ArgumentParser(description="SMUS v1 Pure-Integer Reference & Verification CLI")
    parser.add_argument("--bin", type=Path, help="Path to music_llm.bin")
    parser.add_argument("--selftest", action="store_true", help="Run synthetic pack/unpack/stream self-test")
    parser.add_argument("--wav", type=Path, help="Optional WAV preview path")
    parser.add_argument("--style", type=int, default=0, help="Style ID (0..7) for preview")
    parser.add_argument("--bars", type=int, default=16, help="Number of bars to generate")
    parser.add_argument("--seed", type=int, default=100, help="Session seed")
    parser.add_argument("--temp", type=int, default=1, help="Temp index (0..3)")
    args = parser.parse_args()

    if args.selftest:
        m = make_synthetic_model(42)
        blob = m.pack()
        assert len(blob) == TOTAL_BYTES
        m2 = SMUSModel.unpack(blob)
        assert m2.pack() == blob
        bars, rng_a, crcs = generate_stream(m2, [0, 0, 1, 1], seed_u16=7, temp_idx=1)
        bars2, rng_b, crcs2 = generate_stream(m, [0, 0, 1, 1], seed_u16=7, temp_idx=1)
        assert bars == bars2 and rng_a == rng_b and crcs == crcs2
        print(f"SMUS v1 selftest PASSED! total_bytes={len(blob)} (0x{len(blob):04X}), crc16=0x{struct.unpack_from('<H', blob, 0x1C)[0]:04X}")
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
