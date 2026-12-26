#!/usr/bin/env python3
"""Pure-Python FastTracker 2 (.xm) & ProTracker (.mod) Keygen Chiptune Corpus Parser.

Parses thousands of real cracktro/keygen .xm and .mod tracker modules from
`_local/wrong-decade/corpus/`, filters for authentic 4/4 fast chiptunes
(120-185 BPM, <=8 ch, chip waveforms <=512 frames), assigns roles (Lead, Counter,
Arp 0xy, Bass, Drums via sample ZCR + name heuristics), detects key/mode and
transposes to A minor / C major, mines real keygen bass & drum beat words,
extracts cohesive multi-section song training sequences matching `ml/SPEC.md` §5,
and writes:
  - `ml/out/corpus_manifest.json` (clean attribution + full corpus stats)
  - `ml/out/vocab_tables.bin` (with corpus-mined BASS_WORDS & DRUM_WORDS)
  - `_local/wrong-decade/corpus/parsed_dataset.json` (exact token sequences for training)
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import random
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ref_chiptune import (
    AMIN_HARM_PCS,
    AMIN_NAT_PCS,
    ARP_STYLE_BASE,
    BASS_WORD_BASE,
    CH,
    CHORD_BASE,
    CHORD_NAMES,
    CHORD_PCS,
    CHORD_TABLE,
    CR,
    DEFAULT_BASS_WORDS,
    DEFAULT_DRUM_WORDS,
    DRUM_FILL_BASE,
    DRUM_GROOVE_BASE,
    DUR_FX_TABLE,
    K,
    MEL_DUR_BASE,
    MEL_PITCH_BASE,
    MEL_REST_TOK,
    MIDI_TO_PITCH_TOK,
    N_BASS_WORDS,
    N_CHORDS,
    N_DRUM_FILL,
    N_DRUM_GROOVE,
    OH,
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
    S,
    TH,
    TL,
    TM,
    VocabTables,
)

# =============================================================================
# ProTracker Period Table & Drum Keyword Heuristics
# =============================================================================

# Standard ProTracker finetune-0 period table (C-1 .. B-3 = MIDI 36..71, extended up/down)
PT_PERIODS = [
    1712, 1616, 1525, 1440, 1357, 1281, 1209, 1141, 1077, 1017, 961, 907,   # C-0..B-0 (MIDI 24..35)
    856, 808, 762, 720, 678, 640, 604, 570, 538, 508, 480, 453,             # C-1..B-1 (MIDI 36..47)
    428, 404, 381, 360, 339, 320, 302, 285, 269, 254, 240, 226,             # C-2..B-2 (MIDI 48..59)
    214, 202, 190, 180, 170, 160, 151, 143, 135, 127, 120, 113,             # C-3..B-3 (MIDI 60..71)
    107, 101, 95, 90, 85, 80, 75, 71, 67, 63, 60, 56,                       # C-4..B-4 (MIDI 72..83)
]

MOD_MAGIC_CH: Dict[bytes, int] = {
    b"M.K.": 4, b"M!K!": 4, b"FLT4": 4, b"4CHN": 4, b"N.T.": 4,
    b"6CHN": 6, b"8CHN": 8, b"FLT8": 8, b"OCTA": 8, b"CD81": 8, b"OKTA": 8,
}

RE_KICK = re.compile(r"\b(bd|kick|kik|bassd|bdrum|bombo|909bd|808bd)\b|kick|bassdrum", re.I)
RE_SNARE = re.compile(r"\b(sd|snare|snr|clap|clp|rim|sdrum)\b|snare|clap", re.I)
RE_OHAT = re.compile(r"\b(oh|ohat|openhat|ohh)\b|open.?hat|hihat.?op", re.I)
RE_CHAT = re.compile(r"\b(hh|ch|hat|hihat|chh|closed|shaker|shk|tick)\b|hi.?hat|closed.?hat", re.I)
RE_CRASH = re.compile(r"\b(cr|cym|crash|ride|splash)\b|crash|cymbal", re.I)
RE_TOM = re.compile(r"\b(tom|timb|conga|bongo)\b|tom", re.I)
RE_DRUM_ANY = re.compile(r"drum|perc|kick|snare|clap|hat|cym|crash|tom|rim|shk|bd|sd|hh|noise|hit", re.I)
RE_CHIP_NAME = re.compile(r"chip|sq|sqr|square|pulse|pul|saw|tri|sid|nes|gb|c64|atari|ym|ay|arp|lead|bass|syn|wave|pwm", re.I)


def period_to_midi(period: int) -> int:
    if period <= 0:
        return 0
    # Amiga PAL clock 7093789.2 Hz, C-2 (period 428) = MIDI 48 (actually tracker C-2 ~ C3 in keygen octave)
    # Using exact table match: index 0 -> MIDI 24, index 24 (period 428) -> MIDI 48, index 36 (214) -> MIDI 60
    best_i = 0
    best_d = 999999
    for i, p in enumerate(PT_PERIODS):
        d = abs(p - period)
        if d < best_d:
            best_d = d
            best_i = i
    # Most Amiga MOD chip leads sit around period 214..113 (C-3..B-3), which sounds one octave higher in keygens
    return 36 + best_i  # shift +12 so C-2(428)->MIDI 60 (C4), C-1(856)->MIDI 48 (C3)


@dataclass
class SampleInfo:
    inst_id: int
    name: str
    length_frames: int
    loop_type: int
    loop_frames: int
    rel_note: int
    is_chip: bool
    is_drum: bool
    drum_bit: int  # 0 or SPC_ABI §5.1 bitmask (K, S, CH, OH, CR, TH, TM, TL)
    zcr: float


@dataclass
class ParsedModule:
    path: str
    fmt: str  # "xm" or "mod"
    title: str
    group: str
    n_channels: int
    default_speed: int
    default_bpm: int
    eff_bpm: float
    samples: Dict[int, SampleInfo]
    n_chip_samples: int
    # Unrolled song timeline: list of rows; each row is list[n_channels] of (midi, inst, fx_type, fx_param)
    # midi: 0=none, -1=keyoff, 1..127=MIDI note
    rows: List[List[Tuple[int, int, int, int]]]


def _compute_zcr_8bit(pcm: bytes) -> float:
    if len(pcm) < 8:
        return 0.0
    n = min(len(pcm), 4096)
    crossings = 0
    prev = pcm[0] if pcm[0] < 128 else pcm[0] - 256
    for b in pcm[1:n]:
        cur = b if b < 128 else b - 256
        if (prev >= 0 > cur) or (prev < 0 <= cur):
            crossings += 1
        prev = cur
    return crossings / max(1, n - 1)


def _compute_zcr_xm_delta(raw: bytes, is_16bit: bool) -> float:
    if len(raw) < 16:
        return 0.0
    crossings = 0
    acc = 0
    prev = 0
    if is_16bit:
        n = min(len(raw) // 2, 2048)
        for i in range(n):
            d = struct.unpack_from("<h", raw, i * 2)[0]
            acc = ((acc + d + 32768) & 0xFFFF) - 32768
            if i > 0 and ((prev >= 0 > acc) or (prev < 0 <= acc)):
                crossings += 1
            prev = acc
        return crossings / max(1, n - 1)
    else:
        n = min(len(raw), 4096)
        for i in range(n):
            b = raw[i]
            d = b - 256 if b >= 128 else b
            acc = ((acc + d + 128) & 0xFF) - 128
            if i > 0 and ((prev >= 0 > acc) or (prev < 0 <= acc)):
                crossings += 1
            prev = acc
        return crossings / max(1, n - 1)


def _classify_sample(
    inst_id: int,
    name: str,
    length_frames: int,
    loop_type: int,
    loop_frames: int,
    rel_note: int,
    zcr: float,
) -> SampleInfo:
    has_loop = loop_type > 0 and loop_frames > 1
    is_chip = (has_loop and loop_frames <= 512) or (has_loop and length_frames <= 1024 and loop_frames <= 600)

    drum_bit = 0
    name_drum = False
    if RE_KICK.search(name):
        drum_bit = K
        name_drum = True
    elif RE_SNARE.search(name):
        drum_bit = S
        name_drum = True
    elif RE_OHAT.search(name):
        drum_bit = OH
        name_drum = True
    elif RE_CHAT.search(name):
        drum_bit = CH
        name_drum = True
    elif RE_CRASH.search(name):
        drum_bit = CR
        name_drum = True
    elif RE_TOM.search(name):
        drum_bit = TM
        name_drum = True
    elif RE_DRUM_ANY.search(name) and not RE_CHIP_NAME.search(name):
        name_drum = True

    # Non-looping percussive heuristic (very reliable in chip .xm/.mod!)
    is_drum = False
    if name_drum and not is_chip:
        is_drum = True
    elif not has_loop and length_frames >= 128 and not RE_CHIP_NAME.search(name):
        is_drum = True

    if is_drum and drum_bit == 0:
        # Classify by ZCR + length
        if zcr < 0.065:
            drum_bit = K if length_frames < 12000 else TM
        elif zcr < 0.24:
            drum_bit = S if length_frames < 14000 else CR
        else:
            if length_frames > 9000:
                drum_bit = CR
            elif length_frames > 3200:
                drum_bit = OH
            else:
                drum_bit = CH

    return SampleInfo(
        inst_id=inst_id,
        name=name,
        length_frames=length_frames,
        loop_type=loop_type,
        loop_frames=loop_frames,
        rel_note=rel_note,
        is_chip=is_chip,
        is_drum=is_drum,
        drum_bit=drum_bit,
        zcr=zcr,
    )


def parse_xm(path: Path, group: str) -> Optional[ParsedModule]:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 336 or data[:17] != b"Extended Module: ":
        return None
    try:
        title = data[17:37].split(b"\x00", 1)[0].decode("latin1", errors="ignore").strip()
        hdr_size = struct.unpack_from("<I", data, 60)[0]
        song_len, restart_pos, n_ch, n_pat, n_inst, flags, def_spd, def_bpm = struct.unpack_from("<HHHHHHHH", data, 64)
        if not (1 <= n_ch <= 16 and 1 <= n_pat <= 256 and 1 <= song_len <= 256):
            return None
        order = list(data[80 : 80 + song_len])
        pos = 60 + hdr_size
        if pos >= len(data):
            return None

        # Parse patterns
        patterns: List[List[List[Tuple[int, int, int, int]]]] = []
        for _ in range(n_pat):
            if pos + 9 > len(data):
                return None
            p_hdr_len = struct.unpack_from("<I", data, pos)[0]
            n_rows = struct.unpack_from("<H", data, pos + 5)[0]
            packed_sz = struct.unpack_from("<H", data, pos + 7)[0]
            pos += p_hdr_len
            if n_rows <= 0 or n_rows > 256 or pos + packed_sz > len(data):
                return None
            end_p = pos + packed_sz
            pat_rows: List[List[Tuple[int, int, int, int]]] = []
            if packed_sz == 0:
                for _r in range(n_rows):
                    pat_rows.append([(0, 0, 0, 0)] * n_ch)
            else:
                cur = pos
                for _r in range(n_rows):
                    row_ev: List[Tuple[int, int, int, int]] = []
                    for _c in range(n_ch):
                        if cur >= end_p:
                            row_ev.append((0, 0, 0, 0))
                            continue
                        b = data[cur]
                        cur += 1
                        note = inst = vol = fxt = fxp = 0
                        if b & 0x80:
                            if b & 0x01 and cur < end_p:
                                note = data[cur]; cur += 1
                            if b & 0x02 and cur < end_p:
                                inst = data[cur]; cur += 1
                            if b & 0x04 and cur < end_p:
                                vol = data[cur]; cur += 1
                            if b & 0x08 and cur < end_p:
                                fxt = data[cur]; cur += 1
                            if b & 0x10 and cur < end_p:
                                fxp = data[cur]; cur += 1
                        else:
                            note = b
                            if cur + 4 <= end_p:
                                inst, vol, fxt, fxp = data[cur], data[cur + 1], data[cur + 2], data[cur + 3]
                                cur += 4
                        row_ev.append((note, inst, fxt, fxp))
                    pat_rows.append(row_ev)
            patterns.append(pat_rows)
            pos = end_p

        # Parse instruments & samples
        samples: Dict[int, SampleInfo] = {}
        for iid in range(1, n_inst + 1):
            if pos + 29 > len(data):
                break
            ih_size = struct.unpack_from("<I", data, pos)[0]
            iname = data[pos + 4 : pos + 26].split(b"\x00", 1)[0].decode("latin1", errors="ignore").strip()
            n_samp = struct.unpack_from("<H", data, pos + 27)[0]
            if ih_size < 29 or pos + ih_size > len(data):
                break
            sh_size = struct.unpack_from("<I", data, pos + 29)[0] if (n_samp > 0 and ih_size >= 33) else 40
            pos += ih_size
            if n_samp == 0:
                continue
            s_headers = []
            for _s in range(n_samp):
                if pos + sh_size > len(data):
                    break
                slen, lstart, llen = struct.unpack_from("<III", data, pos)
                stype = data[pos + 14]
                rel_note = struct.unpack_from("<b", data, pos + 16)[0]
                sname = data[pos + 18 : pos + 40].split(b"\x00", 1)[0].decode("latin1", errors="ignore").strip()
                s_headers.append((slen, lstart, llen, stype, rel_note, sname))
                pos += sh_size

            # Sample 0 represents primary timbre (or check if any sample is chip)
            best_si: Optional[SampleInfo] = None
            for si_idx, (slen, lstart, llen, stype, rel_note, sname) in enumerate(s_headers):
                raw = data[pos : pos + slen]
                pos += slen
                is_16 = bool(stype & 0x10)
                ltype = stype & 0x03
                frames = slen // 2 if is_16 else slen
                lframes = llen // 2 if is_16 else llen
                zcr = _compute_zcr_xm_delta(raw, is_16) if si_idx == 0 else 0.0
                if si_idx == 0:
                    comb_name = f"{iname} {sname}".strip()
                    best_si = _classify_sample(iid, comb_name, frames, ltype, lframes, rel_note, zcr)
            if best_si is not None:
                samples[iid] = best_si

        # Unroll song timeline, tracking dynamic speed/BPM and converting XM note -> true MIDI!
        cur_spd = max(1, def_spd)
        cur_bpm = max(32, def_bpm)
        bpm_samples: List[float] = []
        rows: List[List[Tuple[int, int, int, int]]] = []
        last_inst = [0] * n_ch

        for ord_p in order:
            if ord_p >= len(patterns):
                continue
            pat = patterns[ord_p]
            n_r = len(pat)
            if n_r % 16 != 0:
                continue
            for r_idx, row_ev in enumerate(pat):
                pat_break = False
                out_row: List[Tuple[int, int, int, int]] = []
                for c, (note, inst, fxt, fxp) in enumerate(row_ev):
                    if inst > 0:
                        last_inst[c] = inst
                    eff_inst = inst if inst > 0 else last_inst[c]
                    if fxt == 0x0F and fxp > 0:
                        if fxp < 32:
                            cur_spd = fxp
                        else:
                            cur_bpm = fxp
                    elif fxt == 0x0D:
                        pat_break = True

                    if note == 97:
                        midi = -1
                    elif 1 <= note <= 96:
                        rel = samples[eff_inst].rel_note if eff_inst in samples else 0
                        midi = max(12, min(115, note + 11 + rel))
                    else:
                        midi = 0
                    out_row.append((midi, eff_inst, fxt, fxp))
                rows.append(out_row)
                bpm_samples.append(cur_bpm * 6.0 / max(1, cur_spd))
                if pat_break and (r_idx + 1) % 16 == 0:
                    break
            if len(rows) >= 2048:  # cap at 128 bars per module
                break

        if len(rows) < 64:
            return None
        bpm_samples.sort()
        eff_bpm = bpm_samples[len(bpm_samples) // 2]
        n_chip = sum(1 for si in samples.values() if si.is_chip)
        return ParsedModule(
            path=str(path), fmt="xm", title=title or path.stem, group=group,
            n_channels=n_ch, default_speed=def_spd, default_bpm=def_bpm,
            eff_bpm=eff_bpm, samples=samples, n_chip_samples=n_chip, rows=rows,
        )
    except Exception:
        return None


def parse_mod(path: Path, group: str) -> Optional[ParsedModule]:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 2108:
        return None
    magic = data[1080:1084]
    n_ch = MOD_MAGIC_CH.get(magic)
    if n_ch is None:
        return None
    try:
        title = data[0:20].split(b"\x00", 1)[0].decode("latin1", errors="ignore").strip()
        s_meta = []
        for s in range(31):
            off = 20 + s * 30
            sname = data[off : off + 22].split(b"\x00", 1)[0].decode("latin1", errors="ignore").strip()
            len_w, ft, vol, rep_w, rlen_w = struct.unpack_from(">HBBHH", data, off + 22)
            s_meta.append((s + 1, sname, len_w * 2, rep_w * 2, rlen_w * 2))

        song_len = data[950]
        if song_len == 0 or song_len > 128:
            return None
        order = list(data[952 : 952 + song_len])
        n_pat = max(data[952 : 952 + 128]) + 1
        pat_start = 1084
        pat_bytes = n_pat * 64 * n_ch * 4
        if pat_start + pat_bytes > len(data):
            return None

        # Parse sample PCM for ZCR
        samples: Dict[int, SampleInfo] = {}
        spos = pat_start + pat_bytes
        for sid, sname, slen, rep_b, rlen_b in s_meta:
            raw = data[spos : spos + slen]
            spos += slen
            if slen == 0:
                continue
            ltype = 1 if rlen_b > 2 else 0
            zcr = _compute_zcr_8bit(raw)
            samples[sid] = _classify_sample(sid, sname, slen, ltype, rlen_b, 0, zcr)

        # Unroll patterns
        cur_spd = 6
        cur_bpm = 125
        bpm_samples: List[float] = []
        rows: List[List[Tuple[int, int, int, int]]] = []
        last_inst = [0] * n_ch

        for ord_p in order:
            if ord_p >= n_pat:
                continue
            base = pat_start + ord_p * 64 * n_ch * 4
            for r in range(64):
                pat_break = False
                row_ev: List[Tuple[int, int, int, int]] = []
                for c in range(n_ch):
                    off = base + (r * n_ch + c) * 4
                    b0, b1, b2, b3 = data[off], data[off + 1], data[off + 2], data[off + 3]
                    inst = (b0 & 0xF0) | (b2 >> 4)
                    period = ((b0 & 0x0F) << 8) | b1
                    fxt = b2 & 0x0F
                    fxp = b3
                    if inst > 0:
                        last_inst[c] = inst
                    eff_inst = inst if inst > 0 else last_inst[c]
                    if fxt == 0x0F and fxp > 0:
                        if fxp < 32:
                            cur_spd = fxp
                        else:
                            cur_bpm = fxp
                    elif fxt == 0x0D:
                        pat_break = True
                    midi = period_to_midi(period) if period > 0 else 0
                    row_ev.append((midi, eff_inst, fxt, fxp))
                rows.append(row_ev)
                bpm_samples.append(cur_bpm * 6.0 / max(1, cur_spd))
                if pat_break and (r + 1) % 16 == 0:
                    break
            if len(rows) >= 2048:
                break

        if len(rows) < 64:
            return None
        bpm_samples.sort()
        eff_bpm = bpm_samples[len(bpm_samples) // 2]
        n_chip = sum(1 for si in samples.values() if si.is_chip)
        return ParsedModule(
            path=str(path), fmt="mod", title=title or path.stem, group=group,
            n_channels=n_ch, default_speed=6, default_bpm=125,
            eff_bpm=eff_bpm, samples=samples, n_chip_samples=n_chip, rows=rows,
        )
    except Exception:
        return None


# =============================================================================
# Role Assignment, Key Detection, Transposition & Phrase Extraction
# =============================================================================

# Krumhansl-Schmuckler minor & major key profiles (normalized)
MINOR_PROF = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
MAJOR_PROF = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]


def detect_key_shift_to_amin(pc_hist: Sequence[float]) -> Tuple[int, float, bool]:
    """Return (semitone_shift_to_A_minor, in_key_ratio, is_minor)."""
    tot = sum(pc_hist)
    if tot <= 0:
        return 0, 0.0, True

    best_score = -1e9
    best_shift = 0
    best_minor = True
    mean_h = tot / 12.0

    for tonic in range(12):
        # Minor key with this tonic -> shift so tonic maps to A (9)
        num = sum((pc_hist[(tonic + i) % 12] - mean_h) * (MINOR_PROF[i] - 3.6) for i in range(12))
        if num > best_score:
            best_score = num
            sh = (9 - tonic) % 12
            best_shift = sh - 12 if sh > 6 else sh
            best_minor = True
        # Major key with this tonic -> shift so tonic maps to C (0) (relative of A minor!)
        num_m = sum((pc_hist[(tonic + i) % 12] - mean_h) * (MAJOR_PROF[i] - 3.6) for i in range(12))
        if num_m > best_score:
            best_score = num_m
            sh = (0 - tonic) % 12
            best_shift = sh - 12 if sh > 6 else sh
            best_minor = False

    in_key = sum(pc_hist[(pc - best_shift) % 12] for pc in AMIN_HARM_PCS) / tot
    return best_shift, in_key, best_minor


def snap_midi_to_pitch_tok(midi: int) -> int:
    """Snap MIDI pitch into our 23-note C4..E6 lead range (octave folding if needed)."""
    while midi < 60:
        midi += 12
    while midi > 88:
        midi -= 12
    if midi in MIDI_TO_PITCH_TOK:
        return MIDI_TO_PITCH_TOK[midi]
    # Snap to nearest available pitch in PITCH_TABLE[1:]
    best_i = 1
    best_d = 999
    for i in range(1, len(PITCH_TABLE)):
        d = abs(PITCH_TABLE[i] - midi)
        if d < best_d:
            best_d = d
            best_i = i
    return MEL_PITCH_BASE + best_i


def encode_dur_fx(dur_rows: int, fx_type: int, fx_param: int, is_rest: bool, stacc: bool = False) -> int:
    """Map (dur_rows, tracker fx) -> token 80..95."""
    # Quantize duration to {1, 2, 3, 4, 6, 8}
    d_choices = (1, 2, 3, 4, 6, 8)
    d_idx = min(range(6), key=lambda i: abs(d_choices[i] - dur_rows))
    dq = d_choices[d_idx]
    if is_rest:
        return MEL_DUR_BASE + d_idx

    # Expressive tracker FX mapping
    if fx_type == 0x03:  # 3xx tone portamento!
        if dq <= 2:
            return MEL_DUR_BASE + 12  # (2, $36)
        elif dq <= 4:
            return MEL_DUR_BASE + 13  # (4, $34)
        else:
            return MEL_DUR_BASE + 14  # (6, $33)
    if fx_type == 0x04 and fx_param > 0:  # 4xy vibrato!
        if dq == 3:
            return MEL_DUR_BASE + 8   # (3, $44)
        elif dq == 4:
            return MEL_DUR_BASE + 9   # (4, $45)
        elif dq == 6:
            return MEL_DUR_BASE + 10  # (6, $46)
        elif dq >= 8:
            return MEL_DUR_BASE + 11  # (8, $46)
    if fx_type == 0x0E and (fx_param >> 4) == 0x09:  # E9x retrigger!
        return MEL_DUR_BASE + 15  # (2, $93)
    if stacc and dq == 2:
        return MEL_DUR_BASE + 6   # (2, $E5)
    if stacc and dq == 1:
        return MEL_DUR_BASE + 7   # (1, $E3)
    return MEL_DUR_BASE + d_idx


def encode_melody_bar_events(
    bar_rows: Sequence[Tuple[int, int, int, int]],
    shift: int,
    max_events: int,
) -> Optional[List[Tuple[int, int]]]:
    """Convert 16 raw tracker rows -> <= max_events (pitch_tok, dur_tok) pairs."""
    # Extract raw note/rest spans across rows 0..15
    spans: List[Tuple[int, int, int, int, int, bool]] = []  # (start_r, dur, midi_or_0, fxt, fxp, stacc)
    r = 0
    while r < 16:
        midi, _, fxt, fxp = bar_rows[r]
        if midi > 0:
            # Find duration until next note or keyoff
            d = 1
            stacc = False
            while r + d < 16:
                nm, _, nfxt, nfxp = bar_rows[r + d]
                if nm != 0:
                    if nm == -1 and d <= 2:
                        stacc = True
                    break
                # Check ECx note cut on same row
                d += 1
            if fxt == 0x0E and (fxp >> 4) == 0x0C and (fxp & 0xF) <= 5:
                stacc = True
            # Check if followed by keyoff + rest rows that we should absorb or keep
            spans.append((r, d, midi + shift, fxt, fxp, stacc))
            r += d
        else:
            d = 1
            while r + d < 16 and bar_rows[r + d][0] <= 0:
                d += 1
            spans.append((r, d, 0, 0, 0, False))
            r += d

    # Reject non-melodic hyper-dense arp/trill spam (> 10 note onsets in a single bar)
    n_onsets = sum(1 for _, _, m, _, _, _ in spans if m > 0)
    if n_onsets > 10:
        return None

    # If more than max_events spans, merge EVENLY by smallest combined duration (pd + cd)
    # so we NEVER collapse the first half of the bar into a giant dur=8 + 16th spam!
    while len(spans) > max_events:
        best_idx = -1
        best_cost = 9999
        for i in range(1, len(spans)):
            _, pd, pm, _, _, _ = spans[i - 1]
            _, cd, cm, _, _, _ = spans[i]
            comb = pd + cd
            # Prefer merging short rests first, then repeated same-pitch notes, then smallest pair
            if cm == 0:
                cost = comb * 2
            elif pm == cm and pm > 0:
                cost = comb * 2 + 1
            else:
                cost = comb * 4 + (8 if comb > 4 else 0)
            if cost < best_cost:
                best_cost = cost
                best_idx = i
        if best_idx <= 0:
            break
        pr, pd, pm, pfxt, pfxp, pst = spans[best_idx - 1]
        _, cd, cm, _, _, _ = spans[best_idx]
        spans[best_idx - 1] = (pr, pd + cd, pm, pfxt, pfxp, pst or (cm == 0 and pd <= 2))
        spans.pop(best_idx)

    # Convert spans to exact (pitch_tok, dur_tok) events matching ml/SPEC.md §4.4 decoding!
    events: List[Tuple[int, int]] = []
    cur_r = 0
    for idx, (sr, dr, m, fxt, fxp, stacc) in enumerate(spans):
        if cur_r >= 16:
            break
        rem = 16 - cur_r
        eff_target = min(dr, rem)
        pt = MEL_REST_TOK if m <= 0 else snap_midi_to_pitch_tok(m)
        dt = encode_dur_fx(eff_target, fxt, fxp, is_rest=(m <= 0), stacc=stacc)
        d_actual = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
        if idx == len(spans) - 1 and cur_r + d_actual < 16 and len(events) < max_events - 1:
            for cand_i in range(5, -1, -1):
                if DUR_FX_TABLE[cand_i][0] <= rem:
                    if m <= 0 or (dt < MEL_DUR_BASE + 6):
                        dt = MEL_DUR_BASE + cand_i
                        d_actual = DUR_FX_TABLE[cand_i][0]
                    break
        events.append((pt, dt))
        eff = rem if (len(events) == max_events) else min(d_actual, rem)
        cur_r += eff

    # Pad if cur_r < 16
    while cur_r < 16 and len(events) < max_events:
        rem = 16 - cur_r
        dt = encode_dur_fx(rem, 0, 0, is_rest=True)
        events.append((MEL_REST_TOK, dt))
        d_actual = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
        cur_r += rem if (len(events) == max_events) else min(d_actual, rem)

    # Reject degenerate machine-gun bars (>= 4 consecutive 1-row 16ths in a single bar)
    consec_1 = 0
    for _, dt in events:
        if DUR_FX_TABLE[dt - MEL_DUR_BASE][0] == 1:
            consec_1 += 1
            if consec_1 >= 4:
                return None
        else:
            consec_1 = 0

    return events


def infer_bar_chord(
    bass_pcs: Sequence[int],
    arp_pcs: Sequence[int],
    mel_pcs: Sequence[int],
    has_oct_arp: bool,
    has_sus4_arp: bool,
) -> int:
    """Infer best chord token 0..11 for a 16-row bar."""
    best_c = 0
    best_sc = -1e9
    for cid in range(N_CHORDS):
        # Prefer standard triads 0..7 unless explicit 0x0C / sus4 detected
        if cid in (8, 9, 11) and not has_oct_arp:
            continue
        if cid in (7, 10) and not has_sus4_arp:
            continue
        pcs = CHORD_PCS[cid]
        root_pc = pcs[0]
        sc = 0.0
        if bass_pcs:
            for idx, bp in enumerate(bass_pcs):
                w = 4.5 if idx == 0 else 1.8
                if bp == root_pc:
                    sc += w
                elif bp in pcs:
                    sc += w * 0.45
                else:
                    sc -= w * 0.4
        for ap in arp_pcs:
            sc += 2.2 if ap in pcs else -0.8
        for mp in mel_pcs:
            sc += 1.0 if mp in pcs else (-0.3 if mp in AMIN_HARM_PCS else -1.2)
        # Mild prior favoring classic keygen progression chords Am, F, C, G, Dm, Em, E
        if cid in (0, 1, 2, 3):
            sc += 0.6
        elif cid in (4, 5, 6):
            sc += 0.3
        if sc > best_sc:
            best_sc = sc
            best_c = cid
    return best_c


def extract_bass_beat_pattern(
    beat_rows: Sequence[Tuple[int, int, int, int]],
    shift: int,
    bass_root: int,
    chord_third: int,
    bass_oct_shift: int = 0,
) -> Tuple[int, int, int, int]:
    """Convert 4 raw bass rows into chord-relative encoded 4-byte pattern."""
    out: List[int] = []
    for r_idx, (midi, _, fxt, fxp) in enumerate(beat_rows):
        if midi == -1:
            out.append(1)  # REST
        elif midi == 0:
            out.append(0)  # HOLD
        else:
            m = midi + shift - bass_oct_shift
            # Preserve true octave bounce relative to track's base octave!
            raw_diff = m - bass_root
            while raw_diff < -3:
                raw_diff += 12
            while raw_diff > 19:
                raw_diff -= 12
            diff = max(0, min(19, raw_diff))
            acc = 0x80 if (r_idx == 0 or diff == 12) else 0x00
            if diff == chord_third:
                out.append(26 | acc)
            else:
                out.append((2 + diff) | acc)
    return (out[0], out[1], out[2], out[3])


def nearest_word_idx(pat: Tuple[int, int, int, int], words: Sequence[Tuple[int, int, int, int]]) -> int:
    """Match a 4-row bass or drum beat pattern to closest word ID."""
    best_i = 0
    best_sc = -999
    for i, w in enumerate(words):
        sc = 0
        for a, b in zip(pat, w):
            if a == b:
                sc += 4
            elif (a & 0x7F) == (b & 0x7F):
                sc += 3
            elif (a > 1) == (b > 1):
                sc += 1
        if sc > best_sc:
            best_sc = sc
            best_i = i
    return best_i


def nearest_drum_idx(pat: Tuple[int, int, int, int], words: Sequence[Tuple[int, int, int, int]]) -> int:
    """Match a 4-row drum bitmask beat to closest word ID using bit-overlap F1."""
    best_i = 0
    best_sc = -999.0
    for i, w in enumerate(words):
        sc = 0.0
        for a, b in zip(pat, w):
            # Prioritize Kick (0x01) and Snare (0x02) alignment!
            if (a & K) == (b & K):
                sc += 3.0 if (a & K) else 0.8
            if (a & S) == (b & S):
                sc += 3.0 if (a & S) else 0.8
            if (a & (CH | OH)) == (b & (CH | OH)):
                sc += 1.0
            if (a & (TH | TM | TL | CR)) == (b & (TH | TM | TL | CR)):
                sc += 1.5 if (a & (TH | TM | TL | CR)) else 0.2
        if sc > best_sc:
            best_sc = sc
            best_i = i
    return best_i


def rhythm_identity(ev1: Sequence[Tuple[int, int]], ev2: Sequence[Tuple[int, int]]) -> float:
    """Compute onset-row Jaccard similarity between two melody bars (bars 0 <-> 2 hook score!)."""
    def onset_set(evs: Sequence[Tuple[int, int]]) -> set[int]:
        s = set()
        r = 0
        for pt, dt in evs:
            if r >= 16:
                break
            if pt != MEL_REST_TOK:
                s.add(r)
            r += DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
        return s

    s1, s2 = onset_set(ev1), onset_set(ev2)
    if not s1 or not s2:
        return 0.0
    return len(s1 & s2) / len(s1 | s2)


def analyze_module(mod: ParsedModule) -> Optional[Dict[str, Any]]:
    """Assign roles, detect key, extract 4-bar phrases & raw bass/drum beats from one module."""
    n_ch = mod.n_channels
    n_rows = (len(mod.rows) // 16) * 16
    n_bars = n_rows // 16
    if n_bars < 8:
        return None

    # Channel statistics
    ch_notes: List[List[int]] = [[] for _ in range(n_ch)]
    ch_drum_hits = [0] * n_ch
    ch_tot_hits = [0] * n_ch
    ch_arp_hits = [0] * n_ch
    ch_fx_hits = [0] * n_ch
    ch_chip_hits = [0] * n_ch

    for row in mod.rows[:n_rows]:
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
                    if si is not None and si.is_chip:
                        ch_chip_hits[c] += 1

    drum_chs = [c for c in range(n_ch) if ch_tot_hits[c] >= 8 and (ch_drum_hits[c] / ch_tot_hits[c]) >= 0.55]
    pitched_chs = [c for c in range(n_ch) if c not in drum_chs and len(ch_notes[c]) >= 16]
    if len(pitched_chs) < 2:
        return None

    # Median pitch per pitched channel
    med_pitch = {c: sorted(ch_notes[c])[len(ch_notes[c]) // 2] for c in pitched_chs}
    arp_rate = {c: ch_arp_hits[c] / max(1, n_rows) for c in pitched_chs}

    # Arp channel: highest 0xy density (> 3% of rows)
    arp_chs = [c for c in pitched_chs if arp_rate[c] >= 0.03]
    arp_ch = max(arp_chs, key=lambda c: arp_rate[c]) if arp_chs else None

    # Bass channel: lowest median pitch among non-arp pitched channels (or all pitched if needed)
    bass_cands = [c for c in pitched_chs if c != arp_ch] or pitched_chs
    bass_ch = min(bass_cands, key=lambda c: med_pitch[c])

    # Lead & Counter channels: highest melodic score among remaining pitched channels
    lead_cands = [c for c in pitched_chs if c != bass_ch]
    if not lead_cands:
        return None

    def lead_score(c: int) -> float:
        uniq = len(set(ch_notes[c]))
        density = len(ch_notes[c]) / max(1, n_bars)
        dens_pen = 1.0 if 2.0 <= density <= 11.0 else 0.5
        arp_pen = 0.45 if c == arp_ch else 1.0
        return (med_pitch[c] * 0.4 + uniq * 2.5 + min(30, ch_fx_hits[c]) * 0.4 + ch_chip_hits[c] * 0.02) * dens_pen * arp_pen

    lead_cands.sort(key=lead_score, reverse=True)
    lead_ch = lead_cands[0]
    counter_ch = lead_cands[1] if len(lead_cands) > 1 and lead_cands[1] != arp_ch else (
        lead_cands[1] if len(lead_cands) > 1 else None
    )

    # Key detection weighted by bass + arp + lead
    pc_hist = [0.0] * 12
    for c in pitched_chs:
        w = 2.0 if c == bass_ch else (1.5 if c == lead_ch else 1.0)
        for m in ch_notes[c]:
            pc_hist[m % 12] += w
    shift, in_key, is_minor = detect_key_shift_to_amin(pc_hist)
    if in_key < 0.84:
        return None

    # Compute bass track base octave shift so its low notes anchor cleanly at bass_root (~MIDI 40)
    bass_pitches_shifted = sorted([m + shift for m in ch_notes[bass_ch]])
    bass_p25 = bass_pitches_shifted[len(bass_pitches_shifted) // 4]
    bass_oct_shift = int(round((bass_p25 - 40.0) / 12.0)) * 12

    # Compute lead track octave centering toward A4..E6 (MIDI 69..88, median ~75)
    lead_pitches_shifted = sorted([m + shift for m in ch_notes[lead_ch]])
    lead_med = lead_pitches_shifted[len(lead_pitches_shifted) // 2]
    lead_oct_shift = 0
    while lead_med + lead_oct_shift < 69:
        lead_oct_shift += 12
    while lead_med + lead_oct_shift > 82:
        lead_oct_shift -= 12

    # Extract per-bar chords, bass beats, drum beats, lead/counter rows
    bar_chords: List[int] = []
    bar_bass_raw: List[List[Tuple[int, int, int, int]]] = []
    bar_drums_raw: List[List[Tuple[int, int, int, int]]] = []
    bar_lead_rows: List[List[Tuple[int, int, int, int]]] = []
    bar_counter_rows: List[List[Tuple[int, int, int, int]]] = []
    arp_trigger_density = 0.0
    arp_active_bars = 0

    for b in range(n_bars):
        brows = mod.rows[b * 16 : (b + 1) * 16]
        bass_pcs: List[int] = []
        arp_pcs: List[int] = []
        mel_pcs: List[int] = []
        has_oct = False
        has_sus4 = False
        arp_hits_bar = 0

        for r in range(16):
            bm, _, _, _ = brows[r][bass_ch]
            if bm > 0:
                bass_pcs.append((bm + shift) % 12)
            lm, _, _, _ = brows[r][lead_ch]
            if lm > 0:
                mel_pcs.append((lm + shift) % 12)
            if counter_ch is not None:
                cm, _, _, _ = brows[r][counter_ch]
                if cm > 0:
                    mel_pcs.append((cm + shift) % 12)
            if arp_ch is not None:
                am, _, afxt, afxp = brows[r][arp_ch]
                if am > 0:
                    arp_hits_bar += 1
                    arp_pcs.append((am + shift) % 12)
                if afxt == 0x00 and afxp > 0:
                    if afxp in (0x0C, 0xC0):
                        has_oct = True
                    elif afxp in (0x57, 0x75):
                        has_sus4 = True
                    if am > 0:
                        arp_pcs.append((am + shift + (afxp >> 4)) % 12)
                        arp_pcs.append((am + shift + (afxp & 0xF)) % 12)

        if arp_hits_bar > 0:
            arp_trigger_density += arp_hits_bar / 16.0
            arp_active_bars += 1

        cid = infer_bar_chord(bass_pcs, arp_pcs, mel_pcs, has_oct, has_sus4)
        bar_chords.append(cid)

        # Bass 4 beat patterns
        _, arp_xy, bass_r = CHORD_TABLE[cid]
        third = 3 if arp_xy == 0x0C and cid == 8 else ((arp_xy >> 4) & 0xF if arp_xy != 0x0C else 4)
        b_beats = [
            extract_bass_beat_pattern([brows[bt * 4 + s][bass_ch] for s in range(4)], shift, bass_r, third, bass_oct_shift)
            for bt in range(4)
        ]
        bar_bass_raw.append(b_beats)

        # Merged drums across all drum channels (4 beats x 4 sub-rows)
        d_rows = [0] * 16
        for r in range(16):
            mask = 0
            for dc in drum_chs:
                dm, dinst, _, _ = brows[r][dc]
                if dm > 0:
                    si = mod.samples.get(dinst)
                    if si is not None and si.drum_bit:
                        bit = si.drum_bit
                        # Refine tom pitch by note height
                        if bit == TM:
                            bit = TH if dm >= 64 else (TL if dm <= 52 else TM)
                        mask |= bit
            d_rows[r] = mask
        bar_drums_raw.append([
            (d_rows[0], d_rows[1], d_rows[2], d_rows[3]),
            (d_rows[4], d_rows[5], d_rows[6], d_rows[7]),
            (d_rows[8], d_rows[9], d_rows[10], d_rows[11]),
            (d_rows[12], d_rows[13], d_rows[14], d_rows[15]),
        ])

        bar_lead_rows.append([brows[r][lead_ch] for r in range(16)])
        if counter_ch is not None:
            bar_counter_rows.append([brows[r][counter_ch] for r in range(16)])

    mean_arp_dens = arp_trigger_density / max(1, arp_active_bars)
    arp_style = 0 if mean_arp_dens >= 0.55 else (1 if mean_arp_dens >= 0.25 else 2)

    # Deduplication signature from lead pitch contour
    sig_str = ",".join(
        str((r[0] + shift) if r[0] > 0 else 0)
        for br in bar_lead_rows[:16]
        for r in br
    )
    dedup_hash = hashlib.md5(sig_str.encode()).hexdigest()[:12]

    return {
        "path": mod.path,
        "fmt": mod.fmt,
        "title": mod.title,
        "group": mod.group,
        "n_channels": mod.n_channels,
        "eff_bpm": round(mod.eff_bpm, 1),
        "n_chip_samples": mod.n_chip_samples,
        "n_bars": n_bars,
        "shift": shift,
        "lead_shift": shift + lead_oct_shift,
        "in_key": round(in_key, 4),
        "is_minor": is_minor,
        "arp_style": arp_style,
        "has_drums": len(drum_chs) > 0,
        "has_arp_0xy": arp_ch is not None,
        "dedup_hash": dedup_hash,
        "bar_chords": bar_chords,
        "bar_bass_raw": bar_bass_raw,
        "bar_drums_raw": bar_drums_raw,
        "bar_lead_rows": bar_lead_rows,
        "bar_counter_rows": bar_counter_rows,
    }


def extract_4bar_phrases(song_info: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract ELITE, catchy, beat-1-driving, in-key 4-bar keygen hooks from a parsed song."""
    n_bars = song_info["n_bars"]
    shift = song_info["shift"]
    lead_shift = song_info.get("lead_shift", shift)
    chords = song_info["bar_chords"]
    lead_rows = song_info["bar_lead_rows"]
    counter_rows = song_info["bar_counter_rows"]
    bass_raw = song_info["bar_bass_raw"]
    drums_raw = song_info["bar_drums_raw"]

    phrases: List[Dict[str, Any]] = []
    seen_hashes = set()

    for start in range(0, n_bars - 3, 2):
        ch4 = chords[start : start + 4]
        n_uniq_ch = len(set(ch4))
        # Require real harmonic movement (>= 2 chords; strongly reward 3-4 chords!)
        if n_uniq_ch < 2:
            continue

        lead_bars_7: List[List[Tuple[int, int]]] = []
        lead_bars_6: List[List[Tuple[int, int]]] = []
        lead_bars_5: List[List[Tuple[int, int]]] = []
        lead_bars_4: List[List[Tuple[int, int]]] = []
        note_count = 0
        pitches_used = set()
        out_of_key = 0
        peak_leap = 0
        prev_m = None
        beat1_hits = 0
        chord_lock_hits = 0
        chord_lock_tot = 0
        stepwise_steps = 0
        total_steps = 0

        ok = True
        for i in range(4):
            ev7 = encode_melody_bar_events(lead_rows[start + i], lead_shift, max_events=7)
            ev6 = encode_melody_bar_events(lead_rows[start + i], lead_shift, max_events=6)
            ev5 = encode_melody_bar_events(lead_rows[start + i], lead_shift, max_events=5)
            ev4 = encode_melody_bar_events(lead_rows[start + i], lead_shift, max_events=4)
            if ev7 is None or ev6 is None or ev5 is None or ev4 is None:
                ok = False
                break
            # Check beat-1 punch (row 0 or 2 is a NOTE, not a giant dead rest!)
            if ev7 and ev7[0][0] != MEL_REST_TOK:
                beat1_hits += 1
            elif len(ev7) >= 2 and ev7[0][0] == MEL_REST_TOK and DUR_FX_TABLE[ev7[0][1] - MEL_DUR_BASE][0] <= 2 and ev7[1][0] != MEL_REST_TOK:
                beat1_hits += 1

            bar_notes = [PITCH_TABLE[pt - MEL_PITCH_BASE] for pt, _ in ev7 if pt != MEL_REST_TOK]
            if len(bar_notes) < 3:
                ok = False
                break
            note_count += len(bar_notes)

            # Chord-tone lock on beats 1 & 3 (rows 0, 8)
            ch_pcs = CHORD_PCS[ch4[i]]
            r_cur = 0
            for pt, dt in ev7:
                if r_cur >= 16:
                    break
                if pt != MEL_REST_TOK and r_cur in (0, 4, 8, 12):
                    chord_lock_tot += 1
                    if (PITCH_TABLE[pt - MEL_PITCH_BASE] % 12) in ch_pcs:
                        chord_lock_hits += 1
                r_cur += DUR_FX_TABLE[dt - MEL_DUR_BASE][0]

            for m in bar_notes:
                pitches_used.add(m)
                if (m % 12) not in AMIN_HARM_PCS:
                    out_of_key += 1
                if prev_m is not None:
                    diff = abs(m - prev_m)
                    peak_leap = max(peak_leap, diff)
                    total_steps += 1
                    if 1 <= diff <= 3:
                        stepwise_steps += 1
                prev_m = m
            lead_bars_7.append(ev7)
            lead_bars_6.append(ev6)
            lead_bars_5.append(ev5)
            lead_bars_4.append(ev4)

        if not ok or note_count < 14 or len(pitches_used) < 4 or out_of_key > 0:
            continue
        # Prune hesitant phrases that miss beat 1 on >1 bar!
        if beat1_hits < 3:
            continue
        chord_lock = chord_lock_hits / max(1, chord_lock_tot)
        if chord_lock < 0.50:
            continue

        # Dedup repeated chorus loops within the same song
        ph_sig = tuple(tuple(b) for b in lead_bars_7)
        if ph_sig in seen_hashes:
            continue
        seen_hashes.add(ph_sig)

        # Score hookiness: bar 0 <-> bar 2 rhythmic+motivic echo, chord drive, leaps + stepwise motion!
        r_id = rhythm_identity(lead_bars_7[0], lead_bars_7[2])
        p_span = max(pitches_used) - min(pitches_used)
        step_ratio = stepwise_steps / max(1, total_steps)
        # Check last note of bar 3 for clean tonic/5th cadence (great for OUTRO!)
        b3_notes = [PITCH_TABLE[pt - MEL_PITCH_BASE] for pt, _ in lead_bars_5[3] if pt != MEL_REST_TOK]
        last_pc = (b3_notes[-1] % 12) if b3_notes else -1
        cadence_ok = last_pc in (9, 4, 0, 7)  # A, E, C, G

        hook_score = (
            r_id * 2.8
            + chord_lock * 1.8
            + (1.4 if n_uniq_ch >= 3 else 0.2)
            + (0.8 if ch4[0] in (0, 8, 10) else 0.0)
            + (1.0 if 7 <= p_span <= 17 else 0.25)
            + (0.8 if 5 <= peak_leap <= 12 else 0.1)
            + (0.7 if 0.35 <= step_ratio <= 0.80 else 0.2)
            + (0.6 if 5 <= len(pitches_used) <= 8 else 0.2)
            + (0.5 if beat1_hits == 4 else 0.0)
            + (0.4 if cadence_ok else 0.0)
        )

        # Counter 2-bar (bars 2..3, cap 3 ev/bar for soaring harmonic support!)
        counter_2: Optional[List[List[Tuple[int, int]]]] = None
        if counter_rows and len(counter_rows) >= start + 4:
            c0 = encode_melody_bar_events(counter_rows[start + 2], shift, max_events=3)
            c1 = encode_melody_bar_events(counter_rows[start + 3], shift, max_events=3)
            if c0 and c1:
                cn = sum(1 for b in (c0, c1) for pt, _ in b if pt != MEL_REST_TOK)
                if cn >= 3:
                    counter_2 = [c0, c1]

        phrases.append({
            "start_bar": start,
            "chords": ch4,
            "lead_7": lead_bars_7,
            "lead_6": lead_bars_6,
            "lead_5": lead_bars_5,
            "lead_4": lead_bars_4,
            "counter_2": counter_2,
            "bass_bar0": bass_raw[start],
            "drum_bar0": drums_raw[start],
            "drum_bar3": drums_raw[start + 3],
            "rhythm_id_13": round(r_id, 3),
            "chord_lock": round(chord_lock, 3),
            "beat1_hits": beat1_hits,
            "cadence_ok": cadence_ok,
            "n_uniq_ch": n_uniq_ch,
            "hook_score": round(hook_score, 3),
        })

    return phrases


def build_bass_and_drum_codebooks(
    parsed_songs: Sequence[Dict[str, Any]],
) -> Tuple[List[Tuple[int, int, int, int]], List[Tuple[int, int, int, int]]]:
    """Blend top corpus-mined keygen bass & drum beat patterns with canonical essentials."""
    bass_counts: collections.Counter[Tuple[int, int, int, int]] = collections.Counter()
    drum_groove_counts: collections.Counter[Tuple[int, int, int, int]] = collections.Counter()
    drum_fill_counts: collections.Counter[Tuple[int, int, int, int]] = collections.Counter()

    for s in parsed_songs:
        for b_idx, b_beats in enumerate(s["bar_bass_raw"]):
            for pat in b_beats:
                # Must have at least 1 active note (not all HOLD/REST)
                n_act = sum(1 for v in pat if (v & 0x7F) >= 2)
                if n_act >= 2:
                    bass_counts[pat] += 1
        if s["has_drums"]:
            for b_idx, d_beats in enumerate(s["bar_drums_raw"]):
                is_fill_bar = (b_idx % 4 == 3)
                for bt_idx, pat in enumerate(d_beats):
                    if all(v == 0 for v in pat):
                        continue
                    has_fill_elem = any(v & (TH | TM | TL | CR) for v in pat) or sum(1 for v in pat if v & S) >= 3
                    if is_fill_bar and bt_idx >= 2 and has_fill_elem:
                        drum_fill_counts[pat] += 1
                    else:
                        drum_groove_counts[pat] += 1

    # Seed with 6 canonical punchy octave-bounce patterns + top-10 corpus-mined real bass patterns!
    bass_words: List[Tuple[int, int, int, int]] = list(DEFAULT_BASS_WORDS[:6])
    for pat, _ in bass_counts.most_common(200):
        if len(bass_words) >= N_BASS_WORDS:
            break
        if pat not in bass_words:
            # Prefer patterns with root or octave bounce (authentic keygen feel)
            vals = {v & 0x7F for v in pat}
            if 2 in vals or 14 in vals:
                bass_words.append(pat)
    for pat in DEFAULT_BASS_WORDS:
        if len(bass_words) >= N_BASS_WORDS:
            break
        if pat not in bass_words:
            bass_words.append(pat)

    # Seed with 8 canonical punchy groove beats + top-8 corpus-mined real keygen drum beats!
    drum_groove: List[Tuple[int, int, int, int]] = list(DEFAULT_DRUM_WORDS[:8])
    for pat, _ in drum_groove_counts.most_common(200):
        if len(drum_groove) >= N_DRUM_GROOVE:
            break
        if pat not in drum_groove and any(v & (K | S) for v in pat):
            drum_groove.append(pat)
    for pat in DEFAULT_DRUM_WORDS[:N_DRUM_GROOVE]:
        if len(drum_groove) >= N_DRUM_GROOVE:
            break
        if pat not in drum_groove:
            drum_groove.append(pat)

    # Seed with 4 canonical snare/tom fills + top-4 corpus-mined fills!
    drum_fill: List[Tuple[int, int, int, int]] = list(DEFAULT_DRUM_WORDS[N_DRUM_GROOVE : N_DRUM_GROOVE + 4])
    for pat, _ in drum_fill_counts.most_common(200):
        if len(drum_fill) >= N_DRUM_FILL:
            break
        if pat not in drum_fill and pat not in drum_groove:
            drum_fill.append(pat)
    for pat in DEFAULT_DRUM_WORDS[N_DRUM_GROOVE:]:
        if len(drum_fill) >= N_DRUM_FILL:
            break
        if pat not in drum_fill:
            drum_fill.append(pat)

    return bass_words[:N_BASS_WORDS], (drum_groove[:N_DRUM_GROOVE] + drum_fill[:N_DRUM_FILL])


def build_training_sequences(
    parsed_songs: Sequence[Dict[str, Any]],
    vocab: VocabTables,
    seed: int = 1993,
) -> Tuple[List[List[int]], Dict[str, Any]]:
    """Assemble exact 4-window continuous token sequences (ml/SPEC.md §5) from real corpus songs."""
    rng = random.Random(seed)
    sequences: List[List[int]] = []
    groove_words = vocab.drum_words[:N_DRUM_GROOVE]
    all_drum_words = vocab.drum_words

    # Collect global pools of good phrases/grooves for cross-section pairing when a short mod has only 1 section
    all_phrases: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    per_song_phrases: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
    for s in parsed_songs:
        phs = extract_4bar_phrases(s)
        if phs:
            per_song_phrases.append((s, phs))
            for ph in phs:
                all_phrases.append((s, ph))

    # Helper to synthesize a tight soaring harmonic countermelody (<=3 events/bar!) if song had no 2nd melodic ch
    def derive_counter_from_lead(lead_bars: Sequence[List[Tuple[int, int]]], chords: Sequence[int]) -> List[List[Tuple[int, int]]]:
        out_c: List[List[Tuple[int, int]]] = []
        for bi in (2, 3):
            cid = chords[bi]
            pcs = CHORD_PCS[cid]
            ev_in = lead_bars[bi]
            c_evs: List[Tuple[int, int]] = []
            row = 0
            for idx, (pt, dt) in enumerate(ev_in):
                if row >= 16 or len(c_evs) >= 3:
                    break
                d_r = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
                if pt == MEL_REST_TOK:
                    c_pt = MEL_REST_TOK
                    c_dt = dt
                else:
                    m = PITCH_TABLE[pt - MEL_PITCH_BASE]
                    cand = [m - off for off in (3, 4, 5, 7, 8, 9) if ((m - off) % 12) in pcs]
                    cm = cand[0] if cand else (m - 5)
                    c_pt = snap_midi_to_pitch_tok(cm)
                    c_dt = encode_dur_fx(min(8, max(4, d_r)), 0x04, 0x45, is_rest=False)
                c_evs.append((c_pt, c_dt))
                row += DUR_FX_TABLE[c_dt - MEL_DUR_BASE][0]
            while row < 16 and len(c_evs) < 3:
                rem = 16 - row
                c_dt = encode_dur_fx(rem, 0, 0, is_rest=True)
                c_evs.append((MEL_REST_TOK, c_dt))
                row += DUR_FX_TABLE[c_dt - MEL_DUR_BASE][0]
            out_c.append(c_evs[:3])
        return out_c

    def encode_song_example(
        song_meta: Dict[str, Any],
        ph_a: Dict[str, Any],
        ph_b: Dict[str, Any],
        ph_ap: Dict[str, Any],
        ph_outro: Dict[str, Any],
    ) -> List[int]:
        ch_a = list(ph_a["chords"])
        ch_b = list(ph_b["chords"])
        arp_a = ARP_STYLE_BASE + song_meta["arp_style"]
        arp_b = ARP_STYLE_BASE + ((song_meta["arp_style"] + rng.choice([0, 1])) % 3)

        bass_a = [BASS_WORD_BASE + nearest_word_idx(bt, vocab.bass_words) for bt in ph_a["bass_bar0"]]
        bass_b = [BASS_WORD_BASE + nearest_word_idx(bt, vocab.bass_words) for bt in ph_b["bass_bar0"]]

        if song_meta["has_drums"]:
            drums_a = [DRUM_GROOVE_BASE + nearest_drum_idx(bt, groove_words) for bt in ph_a["drum_bar0"]]
            drums_b = [DRUM_GROOVE_BASE + nearest_drum_idx(bt, groove_words) for bt in ph_b["drum_bar0"]]
            df0 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][0], groove_words)
            df1 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][1], groove_words)
            df2 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][2], all_drum_words)
            df3 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][3], all_drum_words)
            if df2 < DRUM_FILL_BASE and df3 < DRUM_FILL_BASE:
                df3 = DRUM_FILL_BASE + (rng.randrange(N_DRUM_FILL))
            drums_fill = [df0, df1, df2, df3]
        else:
            drums_a = [32 + 0, 32 + 1, 32 + 6, 32 + 1]
            drums_b = [32 + 2, 32 + 3, 32 + 7, 32 + 5]
            drums_fill = [32 + 0, 32 + 1, 48 + rng.randrange(4), 48 + rng.randrange(N_DRUM_FILL)]

        counter_2 = ph_a["counter_2"] if ph_a["counter_2"] is not None else derive_counter_from_lead(ph_a["lead_7"], ch_a)
        lead_ap_b3 = ph_ap["lead_5"][3]
        # Full 4-bar triumphant OUTRO (b0..b2 cap 4 ev, b3 climax cadence cap 5 ev) over CHORDS_A!
        outro_4 = [ph_outro["lead_4"][0], ph_outro["lead_4"][1], ph_outro["lead_4"][2], ph_outro["lead_5"][3]]

        seq: List[int] = []
        seq.extend([ROLE_CHORDS_A] + ch_a)
        seq.extend([ROLE_CHORDS_B] + ch_b)
        seq.extend([ROLE_ARP, arp_a, arp_b])
        seq.extend([ROLE_BASS_A] + bass_a)
        seq.extend([ROLE_DRUMS_A] + drums_a)
        seq.extend([ROLE_DRUM_FILL] + drums_fill)

        seq.append(ROLE_LEAD_A)
        for bi in range(4):
            seq.append(ch_a[bi])
            for pt, dt in ph_a["lead_7"][bi]:
                seq.extend((pt, dt))

        seq.extend([ROLE_BASS_B] + bass_b)
        seq.extend([ROLE_DRUMS_B] + drums_b)

        seq.append(ROLE_LEAD_B)
        for bi in range(4):
            seq.append(ch_b[bi])
            for pt, dt in ph_b["lead_6"][bi]:
                seq.extend((pt, dt))

        seq.extend([ROLE_LEAD_AP, ch_a[3]])
        for pt, dt in lead_ap_b3:
            seq.extend((pt, dt))

        seq.append(ROLE_COUNTER)
        for bi, ch_ctx in enumerate((ch_a[2], ch_a[3])):
            seq.append(ch_ctx)
            for pt, dt in counter_2[bi][:3]:
                seq.extend((pt, dt))

        seq.append(ROLE_OUTRO)
        for bi in range(4):
            seq.append(ch_a[bi])
            for pt, dt in outro_4[bi]:
                seq.extend((pt, dt))

        return seq

    # Ruthlessly select ELITE hooky phrases & dedicated tonic-resolving OUTROs!
    elite_sequences: List[List[int]] = []
    high_hook_count = 0
    for s_meta, phs in per_song_phrases:
        phs_sorted = sorted(phs, key=lambda x: x["hook_score"], reverse=True)
        # Keep only top catchy hooks from each song (hook_score >= 4.2)!
        top_a = [p for p in phs_sorted[:5] if p["hook_score"] >= 4.2]
        if not top_a:
            continue
        # Prefer cadence-resolving phrases for OUTRO (specifically matching CHORDS_A if available!)
        cadence_phs = [p for p in phs_sorted if p["cadence_ok"]] or phs_sorted
        for idx_a, ph_a in enumerate(top_a):
            other_same = [p for p in phs_sorted if p is not ph_a]
            if other_same:
                ph_b = other_same[idx_a % len(other_same)]
                ph_ap = other_same[(idx_a + 1) % len(other_same)] if len(other_same) > 1 else ph_a
                # Pick a cadence-resolving outro from same song (preferring same chord progression!)
                same_ch_cad = [p for p in cadence_phs if p["chords"] == ph_a["chords"] and p is not ph_a]
                ph_out = same_ch_cad[0] if same_ch_cad else (cadence_phs[0] if cadence_phs[0] is not ph_a else ph_a)
            else:
                _, ph_b = rng.choice(all_phrases)
                ph_ap = ph_a
                ph_out = ph_a

            seq = encode_song_example(s_meta, ph_a, ph_b, ph_ap, ph_out)
            sequences.append(seq)
            is_elite = (ph_a["rhythm_id_13"] >= 0.48 and ph_a["n_uniq_ch"] >= 3 and ph_a["beat1_hits"] == 4)
            if is_elite:
                high_hook_count += 1
                elite_sequences.append(seq)
                if len(other_same) > 1:
                    ph_b2 = rng.choice(other_same)
                    seq2 = encode_song_example(s_meta, ph_a, ph_b2, ph_ap, ph_out)
                    sequences.append(seq2)
                    elite_sequences.append(seq2)

    rng.shuffle(sequences)
    rng.shuffle(elite_sequences)
    stats = {
        "songs_with_clean_phrases": len(per_song_phrases),
        "total_unique_4bar_phrases": len(all_phrases),
        "high_hook_phrases_elite": high_hook_count,
        "total_training_sequences": len(sequences),
        "elite_finetune_sequences": len(elite_sequences),
        "mean_seq_len": round(sum(len(x) for x in sequences) / max(1, len(sequences)), 1),
        "max_seq_len": max((len(x) for x in sequences), default=0),
    }
    return sequences, stats, elite_sequences


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse real keygen .xm/.mod corpus for WRONG DECADE")
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/_local/wrong-decade/corpus"),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml/out"),
    )
    parser.add_argument("--max-channels", type=int, default=16)
    parser.add_argument("--min-bpm", type=float, default=115.0)
    parser.add_argument("--max-bpm", type=float, default=190.0)
    args = parser.parse_args()

    t0 = time.time()
    files: List[Tuple[Path, str]] = []
    for p in sorted(args.corpus_dir.rglob("*")):
        if not p.is_file() or ".git" in p.parts:
            continue
        ext = p.suffix.lower()
        if ext in (".xm", ".mod"):
            rel = p.relative_to(args.corpus_dir)
            group = rel.parts[2] if len(rel.parts) >= 3 else rel.parts[0]
            files.append((p, group))

    print(f"Found {len(files)} raw .xm/.mod tracker modules in {args.corpus_dir}", flush=True)

    counts = collections.Counter()
    parsed_songs: List[Dict[str, Any]] = []
    seen_dedup: set[str] = set()
    attribution: List[Dict[str, Any]] = []

    for idx, (fp, grp) in enumerate(files):
        ext = fp.suffix.lower()
        mod = parse_xm(fp, grp) if ext == ".xm" else parse_mod(fp, grp)
        if mod is None:
            counts["parse_fail"] += 1
            continue
        counts["parsed_ok"] += 1

        if mod.n_channels > args.max_channels:
            counts["reject_channels"] += 1
            continue
        if not (args.min_bpm <= mod.eff_bpm <= args.max_bpm):
            counts["reject_bpm"] += 1
            continue
        if mod.n_chip_samples < 1:
            counts["reject_no_chip_wave"] += 1
            continue

        info = analyze_module(mod)
        if info is None:
            counts["reject_role_or_key"] += 1
            continue
        if info["dedup_hash"] in seen_dedup:
            counts["reject_duplicate"] += 1
            continue
        seen_dedup.add(info["dedup_hash"])
        parsed_songs.append(info)
        counts[f"accepted_{mod.fmt}"] += 1
        attribution.append({
            "file": str(fp.relative_to(args.corpus_dir)),
            "format": mod.fmt,
            "group": grp,
            "title": mod.title,
            "channels": mod.n_channels,
            "eff_bpm": info["eff_bpm"],
            "n_bars": info["n_bars"],
            "in_key": info["in_key"],
            "has_drums": info["has_drums"],
            "has_arp_0xy": info["has_arp_0xy"],
        })

        if (idx + 1) % 1000 == 0:
            print(f"  ...scanned {idx+1}/{len(files)} ({len(parsed_songs)} accepted)", flush=True)

    print(f"\nScan complete in {time.time() - t0:.1f}s:")
    print(f"  Total raw .xm/.mod:  {len(files)}")
    print(f"  Parsed OK:           {counts['parsed_ok']} (parse_fail={counts['parse_fail']})")
    print(f"  Reject >{args.max_channels}ch:         {counts['reject_channels']}")
    print(f"  Reject BPM:          {counts['reject_bpm']}")
    print(f"  Reject non-chip:     {counts['reject_no_chip_wave']}")
    print(f"  Reject role/key:     {counts['reject_role_or_key']}")
    print(f"  Reject duplicate:    {counts['reject_duplicate']}")
    print(f"  ACCEPTED CHIPTUNES:  {len(parsed_songs)} (.xm={counts['accepted_xm']}, .mod={counts['accepted_mod']})")

    # Build data-driven bass & drum codebooks from real corpus
    bass_words, drum_words = build_bass_and_drum_codebooks(parsed_songs)
    vocab = VocabTables(bass_words=bass_words, drum_words=drum_words)

    # Extract exact 4-window training sequences (full + elite hook subset!)
    sequences, seq_stats, elite_sequences = build_training_sequences(parsed_songs, vocab)
    print("\nTraining dataset stats:")
    print(json.dumps(seq_stats, indent=2))

    # Write outputs
    args.out_dir.mkdir(parents=True, exist_ok=True)
    vocab_bytes = vocab.pack()
    vocab_path = args.out_dir / "vocab_tables.bin"
    vocab_path.write_bytes(vocab_bytes)
    print(f"\nWrote {vocab_path} ({len(vocab_bytes)} B)")

    groups_counter = collections.Counter(a["group"] for a in attribution)
    manifest = {
        "sources": [
            "https://github.com/sxiii/keygen-music (Keygen Music Opensource Radio Repository)",
            "https://github.com/liaminventions/keygenmusic (Classic Amiga/PC Keygen & Chiptune Collection)",
        ],
        "filters": {
            "max_channels": args.max_channels,
            "bpm_range": [args.min_bpm, args.max_bpm],
            "min_chip_samples_le_512_frames": 1,
            "min_in_key_ratio": 0.84,
            "time_signature": "4/4 (16 rows/bar)",
        },
        "counts": dict(counts),
        "accepted_total": len(parsed_songs),
        "dataset_stats": seq_stats,
        "top_groups": groups_counter.most_common(30),
        "bass_words_hex": [bytes(w).hex() for w in bass_words],
        "drum_words_hex": [bytes(w).hex() for w in drum_words],
        "modules": attribution,
    }
    manifest_path = args.out_dir / "corpus_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Wrote {manifest_path} ({len(attribution)} attributed modules)")

    ds_path = args.corpus_dir / "parsed_dataset.json"
    ds_path.write_text(json.dumps({
        "vocab_crc16": struct.unpack_from("<H", vocab_bytes, 0x3FE)[0],
        "stats": seq_stats,
        "sequences": sequences,
        "elite_sequences": elite_sequences,
    }))
    print(f"Wrote {ds_path} ({len(sequences)} sequences, {len(elite_sequences)} elite, {ds_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
