#!/usr/bin/env python3
"""Synthesize and encode the SMUS v2 Multi-Cycle ~38 KB SNES S-DSP Soundfont.

Generates 30 authentic 16-bit SNES multi-cycle attack+loop instruments & studio
percussion encoded into real 9-byte Sony S-DSP BRR blocks (zero clicks, zero loop
drift verified by an exact S-DSP integer BRR decoder across attack + 2 loop passes):
  - SRCN  0.. 7: 8 Multi-Cycle Style Lead patches (F_native = 500 Hz, N_period = 64)
  - SRCN  8..15: 8 Multi-Cycle Style Bass patches (F_native = 500 Hz, N_period = 64)
  - SRCN 16..23: 8 Multi-Cycle Style Chord/Arp patches (F_native = 500 Hz, N_period = 64)
  - SRCN 24..29: 6 Studio One-Shot Percussion samples (Kick, Snare, CH_Hat, Crash, Tom, Rimshot)
  - SRCN 30..31: Reserved double-buffered 72 B slots (AI_CHOIR_A @ $1300, AI_CHOIR_B @ $1380)
                 for live SuperFX-synthesized 128-sample Vocal Formant / FM BRR patches!

Outputs:
  - out/spc_brr_dir.bin        : 128 B S-DSP sample directory (DIR=$10 -> ARAM $1000)
  - out/spc_brr_data.bin       : ~38 KB multi-cycle BRR Soundfont uploaded to ARAM $1400
  - out/spc_adsr_tbl.bin       : 64 B (32 x 2 B) ADSR1/ADSR2 envelope parameters per SRCN
  - out/spc_ai_init.bin        : 144 B initial CHOIR_AAH + CHOIR_OOH patches for SRCN 30/31
  - out/spc_soundfont_meta.json: Complete Soundfont metadata for Web Audio parity
"""

from __future__ import annotations

import argparse
import json
import math
import random
import struct
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

ROM_TOOLS_DIR = Path(__file__).resolve().parent
ML_DIR = ROM_TOOLS_DIR.parent.parent / "ml"
sys.path.insert(0, str(ML_DIR))
from ref_music import synth_ai_brr_patch  # noqa: E402

ARAM_AI_A = 0x1300      # SRCN 30: 72 B ($1300..$1347)
ARAM_AI_B = 0x1380      # SRCN 31: 72 B ($1380..$13C7)
ARAM_BRR_BASE = 0x1400  # SRCN 0..29 static Soundfont ($1400..$BFFF, echo safely at $D000!)
N_PERIOD = 64           # matches SPEC.md SDSP_PITCH[48] (F_native = 32000 / 64 = 500.0 Hz)
SAMPLE_RATE = 32000


def sdsp_filter_pred(flt: int, p1: int, p2: int) -> int:
    """Exact Sony S-DSP integer BRR filter predictor (matches bsnes/ares/snes9x)."""
    if flt == 0:
        return 0
    if flt == 1:
        return p1 + ((-p1) >> 4)
    if flt == 2:
        return (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4)
    return (p1 << 1) + ((-p1 * 13) >> 6) - p2 + ((p2 * 3) >> 4)


def sdsp_clamp15(s: int) -> int:
    """Exact S-DSP 16-bit clip followed by 15-bit signed wrap."""
    if s > 32767:
        s = 32767
    elif s < -32768:
        s = -32768
    s &= 0x7FFF
    if s >= 0x4000:
        s -= 0x8000
    return s


def encode_brr_block(
    samples16: Sequence[int],
    p1: int,
    p2: int,
    allow_filters: Sequence[int],
    is_end: bool,
    is_loop: bool,
) -> Tuple[bytes, int, int, float]:
    """Encode 16 signed PCM samples into one 9-byte Sony S-DSP BRR block."""
    best_err = float("inf")
    best_block = b"\x00" * 9
    best_p1, best_p2 = p1, p2

    for flt in allow_filters:
        for shift in range(13):
            cp1, cp2 = p1, p2
            nibbles = []
            err = 0.0
            overflow = False
            step = 1 << shift
            for target in samples16:
                pred = sdsp_filter_pred(flt, cp1, cp2)
                diff = target - pred
                if shift == 0:
                    n = 0
                    delta = 0
                else:
                    raw = round(diff / (step * 0.5))
                    n = max(-8, min(7, int(raw)))
                    delta = (n << shift) >> 1
                s_raw = pred + delta
                if s_raw > 16000 or s_raw < -16000:
                    overflow = True
                    break
                s = sdsp_clamp15(s_raw)
                d = target - s
                err += d * d
                nibbles.append(n & 0x0F)
                cp2 = cp1
                cp1 = s
            if overflow:
                continue
            if err < best_err:
                best_err = err
                hdr = (shift << 4) | (flt << 2) | (0x02 if is_loop else 0x00) | (0x01 if is_end else 0x00)
                blk = bytearray([hdr])
                for i in range(0, 16, 2):
                    blk.append((nibbles[i] << 4) | nibbles[i + 1])
                best_block = bytes(blk)
                best_p1, best_p2 = cp1, cp2

    return best_block, best_p1, best_p2, best_err


def encode_brr_sample(pcm: Sequence[int], loop: bool, loop_sample: int = 0) -> bytes:
    """Encode PCM samples (length & loop_sample multiples of 16) into BRR bytes.

    Forces Filter 0 on block 0 AND on loop_block = loop_sample // 16 so that
    both initial playback and infinite hardware S-DSP looping have ZERO drift
    and ZERO filter-state discontinuities!
    """
    n = len(pcm)
    assert n >= 16 and n % 16 == 0, f"BRR length must be multiple of 16, got {n}"
    assert 0 <= loop_sample < n and loop_sample % 16 == 0, f"Invalid loop_sample={loop_sample}"
    n_blocks = n // 16
    loop_block = loop_sample // 16
    out = bytearray()
    p1 = 0
    p2 = 0
    for b in range(n_blocks):
        chunk = pcm[b * 16 : (b + 1) * 16]
        is_end = (b == n_blocks - 1)
        allowed = (0,) if (b == 0 or (loop and b == loop_block)) else (0, 1, 2, 3)
        blk, p1, p2, _ = encode_brr_block(chunk, p1, p2, allowed, is_end=is_end, is_loop=loop)
        out.extend(blk)
    return bytes(out)


def decode_brr_passes(brr: bytes, loop: bool, loop_off: int = 0, extra_loops: int = 1) -> List[int]:
    """Decode BRR bytes with exact S-DSP integer filter math across attack + loops."""
    assert len(brr) % 9 == 0 and loop_off % 9 == 0
    out: List[int] = []
    p1 = 0
    p2 = 0

    def decode_range(start_byte: int, end_byte: int) -> None:
        nonlocal p1, p2
        for off in range(start_byte, end_byte, 9):
            hdr = brr[off]
            shift = (hdr >> 4) & 0x0F
            flt = (hdr >> 2) & 0x03
            for bi in range(8):
                byte = brr[off + 1 + bi]
                for nib in ((byte >> 4) & 0x0F, byte & 0x0F):
                    sn = nib - 16 if nib >= 8 else nib
                    delta = (sn << shift) >> 1 if shift <= 12 else (-2048 if sn < 0 else 0)
                    pred = sdsp_filter_pred(flt, p1, p2)
                    s = sdsp_clamp15(pred + delta)
                    out.append(s)
                    p2 = p1
                    p1 = s

    decode_range(0, len(brr))
    if loop:
        for _ in range(extra_loops):
            decode_range(loop_off, len(brr))
    return out


# =============================================================================
# Multi-Cycle Attack + Seamless Loop Synthesis Primitives (N_period = 64 -> 500 Hz)
# =============================================================================

def _make_loop_tail(
    n_loop_cycles: int,
    harmonics: Sequence[Tuple[int, float, float]],
    chorus_depth: float = 0.0,
) -> List[float]:
    """Generate a mathematically seamless periodic loop of n_loop_cycles * 64 samples.

    Optionally adds subtle slow chorus animation completing exact integer cycles
    over the full loop length so strings/pads/choirs sound alive yet click-free.
    """
    n_loop = n_loop_cycles * N_PERIOD
    raw = []
    for i in range(n_loop):
        th = 2.0 * math.pi * i / N_PERIOD
        slow = 2.0 * math.pi * i / n_loop
        v = 0.0
        for k, w, ph in harmonics:
            # Subtle chorus detune sidebands that complete exact integer cycles over n_loop
            if chorus_depth > 0.0 and k >= 2:
                mod = 1.0 + chorus_depth * math.sin(slow + k * 0.9)
                v += w * mod * math.sin(k * th + ph + chorus_depth * 0.35 * math.sin(slow * 2.0 + k))
            else:
                v += w * math.sin(k * th + ph)
        raw.append(v)
    mean = sum(raw) / len(raw)
    return [v - mean for v in raw]


def _blend_attack_and_loop(
    atk_raw: List[float],
    loop_raw: List[float],
    target_amp: float = 11200.0,
    crossfade_samples: int = 192,
) -> Tuple[List[int], int]:
    """Join attack transient smoothly into loop tail with exact sample alignment."""
    n_atk = len(atk_raw)
    n_loop = len(loop_raw)
    assert n_atk % N_PERIOD == 0 and n_loop % N_PERIOD == 0
    cf = min(crossfade_samples, n_atk - 64)
    # Keep final 32 samples of attack identical to final 32 samples of loop for zero-click join
    hold_tail = 32
    cf_start = n_atk - hold_tail - cf
    cf_end = n_atk - hold_tail

    full: List[float] = []
    for i in range(n_atk):
        lv = loop_raw[i % n_loop]
        if i < cf_start:
            v = atk_raw[i]
        elif i < cf_end:
            u = (i - cf_start) / float(cf)
            w = 0.5 - 0.5 * math.cos(math.pi * u)
            v = (1.0 - w) * atk_raw[i] + w * lv
        else:
            v = lv
        full.append(v)
    full.extend(loop_raw)

    # Remove tiny residual DC on loop without breaking continuity
    loop_mean = sum(full[n_atk:]) / n_loop
    full = [v - loop_mean for v in full]

    # Gentle 8-sample fade-in at sample 0 so KON never pops
    for i in range(min(8, n_atk)):
        full[i] *= (i + 1) / 8.0

    peak = max(abs(v) for v in full) or 1.0
    scale = target_amp / peak
    pcm = [int(round(v * scale)) for v in full]
    return pcm, n_atk


def synth_voiced_instrument(
    kind: str,
    n_atk_cycles: int,
    n_loop_cycles: int,
    loop_harmonics: Sequence[Tuple[int, float, float]],
    *,
    amp: float = 11200.0,
    chorus: float = 0.0,
    seed: int = 1,
) -> Tuple[List[int], int]:
    """Synthesize an authentic 16-bit SNES multi-cycle attack+loop instrument."""
    rng = random.Random(seed)
    n_atk = n_atk_cycles * N_PERIOD
    loop_raw = _make_loop_tail(n_loop_cycles, loop_harmonics, chorus_depth=chorus)
    atk_raw: List[float] = []

    if kind == "pulse_lead":
        # Classic SNES heroic pulse lead with bright pick/duty-sweep attack
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            env_atk = 1.0 - math.exp(-i / 18.0)
            bright = math.exp(-t * 4.5)
            v = (
                1.00 * math.sin(th)
                + (0.58 + 0.35 * bright) * math.sin(2 * th)
                + (0.42 + 0.35 * bright) * math.sin(3 * th)
                + (0.12 + 0.28 * bright) * math.sin(4 * th)
                + (0.24 + 0.22 * bright) * math.sin(5 * th)
                + (0.14 + 0.18 * bright) * math.sin(7 * th)
                + 0.12 * bright * math.sin(9 * th)
            ) * env_atk
            atk_raw.append(v)

    elif kind == "saw_guitar":
        # Overdriven SNES boss rock guitar: plectrum scrape + saturated crunch
        prev_n = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            wn = rng.uniform(-1.0, 1.0)
            hp = wn - 0.72 * prev_n
            prev_n = wn
            pick = hp * 0.55 * math.exp(-i / 36.0)
            drive = 1.85 + 1.4 * math.exp(-t * 4.0)
            raw = sum((1.0 / k) * (0.94 ** (k - 1)) * math.sin(k * th) for k in range(1, 13))
            sat = math.tanh(raw * drive) * 1.18
            atk_raw.append(sat + pick)

    elif kind == "flute":
        # Concert flute: airy breath-chiff onset + gentle overblow bloom
        lp1 = 0.0
        lp2 = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            wn = rng.uniform(-1.0, 1.0)
            lp1 = 0.65 * lp1 + 0.35 * wn
            lp2 = 0.78 * lp2 + 0.22 * (wn - lp1)
            chiff = lp2 * 1.15 * math.exp(-t * 5.2) * (1.0 - math.exp(-i / 24.0))
            bloom = 1.0 - math.exp(-t * 4.2)
            overblow = 0.32 * math.exp(-t * 4.8) * math.sin(2.0 * th + 0.3)
            tone = (1.0 * math.sin(th) + 0.26 * math.sin(2 * th + 0.15) + 0.10 * math.sin(3 * th)) * bloom
            atk_raw.append(tone + overblow + chiff)

    elif kind == "fm_bell":
        # Shimmering celesta / DX7 FM crystal bell clang decaying into glassy tail
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            idx_fm = 2.8 * math.exp(-t * 4.5)
            fm_carrier = math.sin(th + idx_fm * math.sin(3.0 * th))
            sparkle = (0.48 * math.sin(2 * th) + 0.36 * math.sin(5 * th) + 0.25 * math.sin(7 * th)) * math.exp(-t * 3.2)
            env = (0.55 + 0.65 * math.exp(-t * 2.2)) * (1.0 - math.exp(-i / 8.0))
            atk_raw.append((fm_carrier * 0.92 + sparkle) * env)

    elif kind == "pipe_organ":
        # Cathedral pipe organ: airy speech chiff + staggered upper rank onset
        lp = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            wn = rng.uniform(-1.0, 1.0)
            lp = 0.7 * lp + 0.3 * wn
            chiff = (wn - lp) * 0.45 * math.exp(-t * 7.5)
            e1 = 1.0 - math.exp(-t * 7.0)
            e2 = 1.0 - math.exp(-t * 5.2)
            e3 = 1.0 - math.exp(-t * 3.8)
            v = (
                1.00 * e1 * math.sin(th)
                + 0.72 * e1 * math.sin(2 * th)
                + 0.46 * e2 * math.sin(3 * th)
                + 0.36 * e2 * math.sin(4 * th)
                + 0.24 * e3 * math.sin(6 * th)
                + 0.16 * e3 * math.sin(8 * th)
            )
            atk_raw.append(v + chiff)

    elif kind == "ocarina":
        # Zelda-style woody ocarina: soft puff + subtle pitch scoop into hollow pure tone
        lp = 0.0
        phase = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            wn = rng.uniform(-1.0, 1.0)
            lp = 0.80 * lp + 0.20 * wn
            puff = (wn - lp) * 0.55 * math.exp(-t * 8.0)
            # Subtle upward pitch scoop on first 200 samples, settling to exact N_PERIOD
            scoop = 1.0 - 0.025 * math.exp(-t * 9.0)
            phase += (2.0 * math.pi / N_PERIOD) * scoop
            env = 1.0 - math.exp(-t * 5.5)
            v = (1.0 * math.sin(phase) + 0.12 * math.sin(2 * phase) + 0.24 * math.sin(3 * phase) + 0.05 * math.sin(5 * phase)) * env
            atk_raw.append(v + puff)

    elif kind == "cyber_synth":
        # Resonant filter-sweep cyber lead / synth pad
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            cutoff = 3.6 + 6.5 * math.exp(-t * 3.6)
            v = 0.0
            for k in range(1, 12):
                # Resonant peak near cutoff
                dist = (k - cutoff) / 1.4
                res = 1.0 + 0.9 * math.exp(-dist * dist)
                roll = 1.0 / (1.0 + (k / max(1.0, cutoff)) ** 3)
                v += (1.0 / k) * res * roll * math.sin(k * th + 0.15 * k)
            atk_raw.append(v * 1.45)

    elif kind == "brass":
        # Heroic French horn / orchestral brass: lip-buzz onset + delayed harmonic bloom
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            e_fund = 1.0 - math.exp(-t * 6.5)
            e_mid = 1.0 - math.exp(-max(0.0, t - 0.04) * 4.8)
            e_hi = 1.0 - math.exp(-max(0.0, t - 0.10) * 3.8)
            buzz = 0.20 * math.exp(-t * 9.0) * math.sin(5 * th + 0.4)
            v = (
                1.00 * e_fund * math.sin(th)
                + 0.80 * e_mid * math.sin(2 * th)
                + 0.58 * e_mid * math.sin(3 * th)
                + 0.38 * e_hi * math.sin(4 * th)
                + 0.24 * e_hi * math.sin(5 * th)
                + 0.14 * e_hi * math.sin(6 * th)
                + buzz
            )
            atk_raw.append(v)

    elif kind == "pluck_string":
        # Authentic Karplus-Strong plucked Harp / Lute / Pizzicato Bass!
        # Start with bright rich pluck in a 64-sample delay line (exact F_native = 500 Hz!)
        buf = [0.0] * N_PERIOD
        for k in range(1, 14):
            w = (1.0 / (k ** 0.72)) * (0.9 if k % 2 == 1 else 0.7)
            ph = rng.uniform(-0.15, 0.15)
            for j in range(N_PERIOD):
                buf[j] += w * math.sin(2.0 * math.pi * k * j / N_PERIOD + ph)
        # Add subtle finger-pluck transient burst
        for j in range(N_PERIOD):
            buf[j] += rng.uniform(-0.22, 0.22)
        m0 = sum(buf) / N_PERIOD
        buf = [x - m0 for x in buf]

        # Run low-loss Karplus-Strong waveguide (period = 64 exact!)
        ring = list(buf)
        for i in range(n_atk):
            idx = i % N_PERIOD
            nxt = (idx + 1) % N_PERIOD
            s = ring[idx]
            atk_raw.append(s)
            # Gentle frequency-dependent damping preserving exact 64-sample pitch
            ring[idx] = 0.992 * (0.72 * ring[idx] + 0.28 * ring[nxt])

    elif kind == "finger_bass":
        # Warm electric finger bass / tuba / moog bass with snappy harmonic pluck onset
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            snap = math.exp(-t * 5.2)
            v = (
                1.00 * math.sin(th)
                + (0.36 + 0.48 * snap) * math.sin(2 * th)
                + (0.22 + 0.42 * snap) * math.sin(3 * th)
                + (0.10 + 0.28 * snap) * math.sin(4 * th)
                + 0.18 * snap * math.sin(5 * th)
            ) * (1.0 - math.exp(-i / 14.0))
            atk_raw.append(v)

    elif kind == "pick_bass":
        # Tight aggressive plectrum rock bass / acid saw bass
        prev_n = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            wn = rng.uniform(-1.0, 1.0)
            hp = wn - 0.6 * prev_n
            prev_n = wn
            click = hp * 0.45 * math.exp(-i / 28.0)
            bright = math.exp(-t * 4.0)
            v = (
                1.00 * math.sin(th)
                + (0.62 + 0.35 * bright) * math.sin(2 * th)
                + (0.38 + 0.42 * bright) * math.sin(3 * th)
                + (0.24 + 0.35 * bright) * math.sin(4 * th)
                + (0.14 + 0.26 * bright) * math.sin(5 * th)
                + 0.20 * bright * math.sin(6 * th)
                + 0.14 * bright * math.sin(7 * th)
            )
            atk_raw.append(v + click)

    elif kind == "bowed_strings":
        # Lush symphonic strings / contrabass / choir swell with bow rosin bite
        lp = 0.0
        for i in range(n_atk):
            t = i / float(n_atk)
            th = 2.0 * math.pi * i / N_PERIOD
            wn = rng.uniform(-1.0, 1.0)
            lp = 0.72 * lp + 0.28 * wn
            rosin = (wn - lp) * 0.28 * math.exp(-t * 4.5) * (1.0 - math.exp(-i / 32.0))
            swell = 0.25 + 0.75 * (1.0 - math.exp(-t * 3.4))
            v = 0.0
            for k, w, ph in loop_harmonics:
                v += w * math.sin(k * th + ph + 0.18 * math.sin(2.0 * math.pi * t + k))
            atk_raw.append(v * swell + rosin)

    else:
        raise ValueError(f"Unknown instrument kind: {kind}")

    return _blend_attack_and_loop(atk_raw, loop_raw, target_amp=amp)


# =============================================================================
# Studio 16-Bit SNES Percussion (6 One-Shots @ 32 kHz, VxPITCH = $1000)
# =============================================================================

def gen_kick() -> List[int]:
    """Punchy acoustic SNES Kick drum (2,560 samples = 80 ms @ 32 kHz)."""
    n = 2560  # 160 blocks = 1,440 B
    out = []
    phase = 0.0
    rng = random.Random(101)
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        freq = 44.0 + 150.0 * math.exp(-t * 62.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = math.exp(-t * 28.0)
        beater = (
            rng.uniform(-1.0, 1.0) * 0.42
            + math.sin(2.0 * math.pi * 1450.0 * t) * 0.34
            + math.sin(2.0 * math.pi * 2900.0 * t) * 0.18
        ) * math.exp(-t * 480.0)
        v = (math.sin(phase) * 0.94 + math.sin(2.0 * phase) * 0.14) * env + beater
        if i > n - 192:
            v *= (n - i) / 192.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 12000.0)))
    return out


def gen_snare() -> List[int]:
    """Layered acoustic studio SNES Snare (3,200 samples = 100 ms @ 32 kHz)."""
    n = 3200  # 200 blocks = 1,800 B
    out = []
    phase1 = 0.0
    phase2 = 0.0
    rng = random.Random(202)
    lp = 0.0
    hp_prev = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        f1 = 172.0 + 105.0 * math.exp(-t * 76.0)
        f2 = 318.0 + 60.0 * math.exp(-t * 90.0)
        phase1 += 2.0 * math.pi * f1 / SAMPLE_RATE
        phase2 += 2.0 * math.pi * f2 / SAMPLE_RATE
        shell = (math.sin(phase1) * 0.62 + math.sin(phase2) * 0.24) * math.exp(-t * 42.0)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.68 * hp_prev
        hp_prev = wn
        lp = 0.52 * lp + 0.48 * hp
        wires = lp * math.exp(-t * 24.0) * 0.88
        snap = hp * math.exp(-t * 320.0) * 0.45
        v = shell + wires + snap
        if i > n - 256:
            v *= (n - i) / 256.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 11600.0)))
    return out


def gen_ch_hat() -> List[int]:
    """Sparkling metallic closed hi-hat (1,024 samples = 32 ms @ 32 kHz)."""
    n = 1024  # 64 blocks = 576 B
    out = []
    rng = random.Random(303)
    prev = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.86 * prev
        prev = wn
        metal = (
            math.sin(2.0 * math.pi * 4120.0 * t)
            + 0.78 * math.sin(2.0 * math.pi * 5890.0 * t)
            + 0.56 * math.sin(2.0 * math.pi * 7640.0 * t)
            + 0.42 * math.sin(2.0 * math.pi * 9810.0 * t)
        ) * 0.18
        v = (hp * 0.70 + metal) * math.exp(-t * 118.0)
        if i > n - 96:
            v *= (n - i) / 96.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 9600.0)))
    return out


def gen_crash() -> List[int]:
    """Long shimmering studio Crash / Open Hat (6,656 samples = 208 ms @ 32 kHz)."""
    n = 6656  # 416 blocks = 3,744 B
    out = []
    rng = random.Random(404)
    prev = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.80 * prev
        prev = wn
        shimmer = (
            math.sin(2.0 * math.pi * 2980.0 * t)
            + 0.85 * math.sin(2.0 * math.pi * 4370.0 * t)
            + 0.72 * math.sin(2.0 * math.pi * 5910.0 * t)
            + 0.55 * math.sin(2.0 * math.pi * 7480.0 * t)
            + 0.40 * math.sin(2.0 * math.pi * 9620.0 * t)
        ) * 0.15
        v = (hp * 0.64 + shimmer) * math.exp(-t * 11.5)
        if i > n - 512:
            v *= (n - i) / 512.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 10000.0)))
    return out


def gen_tom() -> List[int]:
    """Resonant concert SNES Tom drum (2,560 samples = 80 ms @ 32 kHz)."""
    n = 2560  # 160 blocks = 1,440 B
    out = []
    phase = 0.0
    rng = random.Random(505)
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        freq = 92.0 + 95.0 * math.exp(-t * 38.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        stick = rng.uniform(-1.0, 1.0) * 0.32 * math.exp(-t * 360.0)
        v = (math.sin(phase) * 0.88 + math.sin(2.0 * phase) * 0.18 + math.sin(3.0 * phase) * 0.06) * math.exp(-t * 24.0) + stick
        if i > n - 192:
            v *= (n - i) / 192.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 11400.0)))
    return out


def gen_rimshot() -> List[int]:
    """Crisp wooden Rimshot + delicate Shaker accent (1,280 samples = 40 ms @ 32 kHz)."""
    n = 1280  # 80 blocks = 720 B
    out = []
    rng = random.Random(606)
    prev = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.84 * prev
        prev = wn
        wood = (
            math.sin(2.0 * math.pi * 820.0 * t) * 0.62
            + math.sin(2.0 * math.pi * 1690.0 * t) * 0.44
            + math.sin(2.0 * math.pi * 3140.0 * t) * 0.22
        ) * math.exp(-t * 145.0)
        shaker = hp * 0.42 * math.exp(-t * 68.0) * (1.0 - math.exp(-t * 420.0))
        v = wood + shaker
        if i > n - 128:
            v *= (n - i) / 128.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 10200.0)))
    return out


def pack_adsr(ar: int, dr: int, sl: int, sr: int) -> Tuple[int, int]:
    """Pack S-DSP ADSR1 (bit7=1 | DR<<4 | AR) and ADSR2 (SL<<5 | SR)."""
    adsr1 = 0x80 | ((dr & 0x07) << 4) | (ar & 0x0F)
    adsr2 = ((sl & 0x07) << 5) | (sr & 0x1F)
    return adsr1, adsr2


def build_bank(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- 30 Static Multi-Cycle Instruments: (name, category, pcm, loop, loop_sample, (AR, DR, SL, SR)) ----
    specs: List[Tuple[str, str, List[int], bool, int, Tuple[int, int, int, int]]] = []

    def add_pitched(
        name: str,
        cat: str,
        kind: str,
        atk_c: int,
        loop_c: int,
        harms: Sequence[Tuple[int, float, float]],
        adsr: Tuple[int, int, int, int],
        amp: float = 11000.0,
        chorus: float = 0.0,
        seed: int = 1,
    ) -> None:
        pcm, loop_samp = synth_voiced_instrument(
            kind, atk_c, loop_c, harms, amp=amp, chorus=chorus, seed=seed
        )
        specs.append((name, cat, pcm, True, loop_samp, adsr))

    # ---- 0..7: MULTI-CYCLE LEAD PATCHES ----
    add_pitched("00_PULSE", "lead", "pulse_lead", 18, 8,
                [(1, 1.0, 0), (2, 0.56, 0), (3, 0.38, 0), (5, 0.22, 0), (6, 0.12, 0)],
                (15, 2, 6, 4), amp=10900, chorus=0.05, seed=10)
    add_pitched("01_SAW_GTR", "lead", "saw_guitar", 22, 8,
                [(k, (1.0 / k) * (0.94 ** (k - 1)), 0) for k in range(1, 11)],
                (15, 2, 6, 3), amp=11000, chorus=0.06, seed=11)
    add_pitched("02_FLUTE", "lead", "flute", 26, 8,
                [(1, 1.0, 0), (2, 0.26, 0.15), (3, 0.10, 0)],
                (13, 2, 6, 3), amp=10800, chorus=0.04, seed=12)
    add_pitched("03_BELL", "lead", "fm_bell", 30, 8,
                [(1, 1.0, 0), (2, 0.42, 0), (3, 0.30, 0.35), (5, 0.20, 0), (7, 0.12, 0)],
                (15, 4, 3, 10), amp=10800, chorus=0.05, seed=13)
    add_pitched("04_ORGAN", "lead", "pipe_organ", 20, 8,
                [(1, 1.0, 0), (2, 0.72, 0), (3, 0.45, 0), (4, 0.35, 0), (6, 0.22, 0), (8, 0.14, 0)],
                (14, 1, 7, 2), amp=10600, chorus=0.06, seed=14)
    add_pitched("05_OCARINA", "lead", "ocarina", 22, 8,
                [(1, 1.0, 0), (2, 0.12, 0), (3, 0.22, 0), (5, 0.05, 0)],
                (13, 2, 6, 3), amp=10800, chorus=0.03, seed=15)
    add_pitched("06_SYNTH", "lead", "cyber_synth", 22, 8,
                [(1, 1.0, 0), (2, 0.44, 0.2), (3, 0.52, 0), (4, 0.26, 0.15), (5, 0.28, 0), (7, 0.16, 0)],
                (15, 2, 6, 4), amp=10900, chorus=0.08, seed=16)
    add_pitched("07_BRASS", "lead", "brass", 26, 8,
                [(1, 1.0, 0), (2, 0.78, 0), (3, 0.56, 0), (4, 0.36, 0), (5, 0.22, 0), (6, 0.12, 0)],
                (14, 2, 6, 3), amp=10900, chorus=0.05, seed=17)

    # ---- 8..15: MULTI-CYCLE BASS PATCHES ----
    add_pitched("08_TRI_BASS", "bass", "finger_bass", 18, 8,
                [(1, 1.0, 0), (2, 0.26, 0), (3, 0.15, 0)],
                (15, 3, 5, 5), amp=11400, seed=20)
    add_pitched("09_PICK_BASS", "bass", "pick_bass", 22, 8,
                [(1, 1.0, 0), (2, 0.62, 0), (3, 0.38, 0), (4, 0.22, 0), (5, 0.12, 0)],
                (15, 3, 5, 6), amp=11400, seed=21)
    add_pitched("10_SUB_SINE", "bass", "finger_bass", 18, 8,
                [(1, 1.0, 0), (2, 0.18, 0)],
                (14, 2, 6, 4), amp=11400, seed=22)
    add_pitched("11_MOOG_BASS", "bass", "cyber_synth", 22, 8,
                [(1, 1.0, 0), (2, 0.55, 0), (3, 0.34, 0), (4, 0.18, 0)],
                (15, 3, 5, 6), amp=11400, seed=23)
    add_pitched("12_CONTRABASS", "bass", "bowed_strings", 24, 8,
                [(1, 1.0, 0), (2, 0.48, 0), (3, 0.26, 0), (4, 0.12, 0)],
                (14, 2, 6, 4), amp=11300, chorus=0.04, seed=24)
    add_pitched("13_PIZZ_BASS", "bass", "pluck_string", 24, 8,
                [(1, 1.0, 0), (2, 0.38, 0), (3, 0.18, 0)],
                (15, 4, 3, 12), amp=11400, seed=25)
    add_pitched("14_SAW_BASS", "bass", "pick_bass", 22, 8,
                [(k, (1.0 / k) * (0.88 ** (k - 1)), 0) for k in range(1, 8)],
                (15, 3, 5, 7), amp=11400, seed=26)
    add_pitched("15_TUBA", "bass", "brass", 22, 8,
                [(1, 1.0, 0), (2, 0.58, 0), (3, 0.30, 0), (4, 0.14, 0)],
                (14, 2, 6, 4), amp=11300, seed=27)

    # ---- 16..23: MULTI-CYCLE CHORD / ARP PATCHES ----
    add_pitched("16_STRINGS", "chord", "bowed_strings", 28, 12,
                [(1, 1.0, 0), (2, 0.58, 0.2), (3, 0.38, 0.5), (4, 0.24, 0.1), (5, 0.15, 0.4)],
                (12, 2, 6, 3), amp=9800, chorus=0.10, seed=30)
    add_pitched("17_PWR_STR", "chord", "bowed_strings", 24, 8,
                [(1, 1.0, 0), (2, 0.68, 0), (3, 0.48, 0), (4, 0.30, 0), (5, 0.18, 0)],
                (15, 3, 5, 6), amp=10000, chorus=0.07, seed=31)
    add_pitched("18_WET_PAD", "chord", "bowed_strings", 28, 12,
                [(1, 1.0, 0), (2, 0.30, 0.35), (3, 0.14, 0.7), (4, 0.08, 0)],
                (11, 2, 6, 3), amp=9600, chorus=0.11, seed=32)
    add_pitched("19_HARP", "chord", "pluck_string", 28, 8,
                [(1, 1.0, 0), (2, 0.48, 0), (3, 0.26, 0), (4, 0.14, 0), (5, 0.08, 0)],
                (15, 5, 2, 12), amp=10200, seed=33)
    add_pitched("20_CHOIR", "chord", "bowed_strings", 28, 12,
                [(1, 1.0, 0), (2, 0.44, 0.25), (3, 0.34, 0.1), (4, 0.16, 0.45)],
                (11, 2, 6, 3), amp=9600, chorus=0.10, seed=34)
    add_pitched("21_LUTE", "chord", "pluck_string", 28, 8,
                [(1, 1.0, 0), (2, 0.56, 0), (3, 0.32, 0), (5, 0.14, 0)],
                (15, 5, 2, 13), amp=10200, seed=35)
    add_pitched("22_SYNTH_PAD", "chord", "cyber_synth", 24, 12,
                [(1, 1.0, 0), (2, 0.45, 0.2), (3, 0.36, 0), (5, 0.20, 0.3)],
                (14, 2, 6, 5), amp=9800, chorus=0.09, seed=36)
    add_pitched("23_FANFARE", "chord", "brass", 24, 8,
                [(1, 1.0, 0), (2, 0.68, 0), (3, 0.44, 0), (4, 0.28, 0), (5, 0.16, 0)],
                (14, 2, 6, 4), amp=10000, chorus=0.06, seed=37)

    # ---- 24..29: 6 STUDIO ONE-SHOT PERCUSSION ----
    specs.extend([
        ("24_KICK", "drum", gen_kick(), False, 0, (15, 7, 7, 0)),
        ("25_SNARE", "drum", gen_snare(), False, 0, (15, 7, 7, 0)),
        ("26_CH_HAT", "drum", gen_ch_hat(), False, 0, (15, 7, 7, 0)),
        ("27_CRASH", "drum", gen_crash(), False, 0, (15, 7, 7, 0)),
        ("28_TOM", "drum", gen_tom(), False, 0, (15, 7, 7, 0)),
        ("29_RIMSHOT", "drum", gen_rimshot(), False, 0, (15, 7, 7, 0)),
    ])
    assert len(specs) == 30

    brr_blob = bytearray()
    dir_entries = bytearray(32 * 4)  # 128 B
    adsr_tbl = bytearray(32 * 2)     # 64 B
    meta_insts: List[Dict[str, object]] = []

    min_snr = 999.0
    for idx, (name, cat, pcm, loop, loop_samp, adsr) in enumerate(specs):
        brr = encode_brr_sample(pcm, loop=loop, loop_sample=loop_samp)
        loop_byte_rel = (loop_samp // 16) * 9 if loop else (len(brr) - 9)

        # Verify exact S-DSP decoding across attack + 2 loop passes!
        dec_all = decode_brr_passes(brr, loop=loop, loop_off=loop_byte_rel, extra_loops=1)
        dec_first = dec_all[: len(pcm)]
        if loop:
            n_loop_samps = len(pcm) - loop_samp
            pass1 = dec_all[loop_samp : len(pcm)]
            pass2 = dec_all[len(pcm) : len(pcm) + n_loop_samps]
            assert pass1 == pass2, f"Loop drift detected in {name}!"

        sig_p = sum(x * x for x in pcm) / len(pcm)
        err_p = sum((a - b) ** 2 for a, b in zip(pcm, dec_first)) / len(pcm)
        snr = 10.0 * math.log10(sig_p / max(err_p, 1e-6))
        min_snr = min(min_snr, snr)
        min_req = 26.0 if loop else 18.0
        assert snr > min_req, f"Low BRR SNR for {name}: {snr:.1f} dB (min {min_req})"

        start_off = len(brr_blob)
        end_off = start_off + len(brr)
        loop_off = start_off + loop_byte_rel

        start_addr = ARAM_BRR_BASE + start_off
        loop_addr = ARAM_BRR_BASE + loop_off
        struct.pack_into("<HH", dir_entries, idx * 4, start_addr, loop_addr)
        a1, a2 = pack_adsr(*adsr)
        adsr_tbl[idx * 2] = a1
        adsr_tbl[idx * 2 + 1] = a2
        brr_blob.extend(brr)

        meta_insts.append({
            "srcn": idx,
            "name": name,
            "category": cat,
            "loop": loop,
            "start_off": start_off,
            "loop_off": loop_off,
            "end_off": end_off,
            "aram_start": start_addr,
            "aram_loop": loop_addr,
            "attack_samples": loop_samp if loop else len(pcm),
            "loop_samples": (len(pcm) - loop_samp) if loop else 0,
            "total_samples": len(pcm),
            "native_hz": float(SAMPLE_RATE / N_PERIOD) if loop else float(SAMPLE_RATE),
            "adsr1": a1,
            "adsr2": a2,
            "snr_db": round(snr, 2),
        })

    # ---- SRCN 30 & 31: Double-Buffered Live SuperFX AI Choir / Formant BRR Slots ----
    # Smooth lush choral ADSR: AR=11 (~64ms swell), DR=1, SL=6, SR=2 (silky cathedral sustain!)
    ai_a1, ai_a2 = pack_adsr(11, 1, 6, 2)
    struct.pack_into("<HH", dir_entries, 30 * 4, ARAM_AI_A, ARAM_AI_A)
    struct.pack_into("<HH", dir_entries, 31 * 4, ARAM_AI_B, ARAM_AI_B)
    adsr_tbl[30 * 2] = ai_a1
    adsr_tbl[30 * 2 + 1] = ai_a2
    adsr_tbl[31 * 2] = ai_a1
    adsr_tbl[31 * 2 + 1] = ai_a2

    # Pre-seed SRCN 30 & 31 with authentic CHOIR_AAH and CHOIR_OOH at boot
    ai_init = synth_ai_brr_patch(0, 0) + synth_ai_brr_patch(1, 0)
    assert len(ai_init) == 144

    # Check ARAM headroom before Echo Ring Buffer ($D000)
    end_aram = ARAM_BRR_BASE + len(brr_blob)
    assert end_aram <= 0xCC00, f"BRR Soundfont overflowed ARAM echo headroom: ${end_aram:04X} > $CC00"

    (out_dir / "spc_brr_dir.bin").write_bytes(dir_entries)
    (out_dir / "spc_brr_data.bin").write_bytes(brr_blob)
    (out_dir / "spc_adsr_tbl.bin").write_bytes(adsr_tbl)
    (out_dir / "spc_ai_init.bin").write_bytes(ai_init)

    meta = {
        "format": "SMUS_V2_SOUNDFONT",
        "aram_brr_base": ARAM_BRR_BASE,
        "aram_brr_base_hex": f"0x{ARAM_BRR_BASE:04X}",
        "brr_data_bytes": len(brr_blob),
        "sample_rate_hz": SAMPLE_RATE,
        "n_loop_period": N_PERIOD,
        "min_snr_db": round(min_snr, 2),
        "ai_choir_slots": {
            "srcn_a": 30,
            "aram_a": ARAM_AI_A,
            "srcn_b": 31,
            "aram_b": ARAM_AI_B,
            "bytes": 72,
            "native_hz": 250.0,
            "adsr1": ai_a1,
            "adsr2": ai_a2,
        },
        "instruments": meta_insts,
    }
    (out_dir / "spc_soundfont_meta.json").write_text(json.dumps(meta, indent=2) + "\n")

    print(
        f"Generated 30 Multi-Cycle BRR Soundfont instruments + 2 AI Choir slots: "
        f"{len(brr_blob):,} B ({len(brr_blob) / 1024:.1f} KB, "
        f"ARAM ${ARAM_BRR_BASE:04X}..${end_aram - 1:04X}, min SNR={min_snr:.1f} dB, 0 loop drift!)"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parent.parent / "out"))
    args = ap.parse_args()
    build_bank(Path(args.out_dir))


if __name__ == "__main__":
    main()
