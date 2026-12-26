#!/usr/bin/env python3
"""Generate the WRONG DECADE Pre-Emphasized Chip BRR Soundfont & Driver Tables.

Produces:
  - out/spc_brr_dir.bin        (256 B @ ARAM $1800, DIR=$18)
  - out/spc_tables.bin         (768 B @ ARAM $1900)
  - out/spc_brr_data.bin       (~10.3 KB @ ARAM $1C00)
  - out/spc_soundfont_pack.bin (contiguous $1800..$1C00+len(brr), padded to 3-byte multiple)
  - out/spc_order_default.bin  (306 B = 38 bars x 8 B + 2 B pad @ ARAM $1400)
  - out/spc_soundfont_meta.json (complete metadata & SNR audit)
"""

from __future__ import annotations

import json
import math
import random
import struct
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

OUT_DIR = Path(__file__).resolve().parent / "out"

ARAM_DIR_BASE = 0x1800
ARAM_TBL_BASE = 0x1900
ARAM_BRR_BASE = 0x1C00
SAMPLE_RATE = 32000

# Exact Sony S-DSP 512-entry 11-bit Gaussian interpolation table (anomie / bsnes)
SDSP_GAUSS = [
    0x000, 0x000, 0x000, 0x000, 0x000, 0x000, 0x000, 0x000,
    0x000, 0x000, 0x000, 0x000, 0x000, 0x000, 0x000, 0x000,
    0x001, 0x001, 0x001, 0x001, 0x001, 0x001, 0x001, 0x001,
    0x001, 0x001, 0x001, 0x002, 0x002, 0x002, 0x002, 0x002,
    0x002, 0x002, 0x003, 0x003, 0x003, 0x003, 0x003, 0x004,
    0x004, 0x004, 0x004, 0x004, 0x005, 0x005, 0x005, 0x005,
    0x006, 0x006, 0x006, 0x006, 0x007, 0x007, 0x007, 0x008,
    0x008, 0x008, 0x009, 0x009, 0x009, 0x00A, 0x00A, 0x00A,
    0x00B, 0x00B, 0x00B, 0x00C, 0x00C, 0x00D, 0x00D, 0x00E,
    0x00E, 0x00F, 0x00F, 0x00F, 0x010, 0x010, 0x011, 0x011,
    0x012, 0x013, 0x013, 0x014, 0x014, 0x015, 0x015, 0x016,
    0x017, 0x017, 0x018, 0x018, 0x019, 0x01A, 0x01B, 0x01B,
    0x01C, 0x01D, 0x01D, 0x01E, 0x01F, 0x020, 0x020, 0x021,
    0x022, 0x023, 0x024, 0x024, 0x025, 0x026, 0x027, 0x028,
    0x029, 0x02A, 0x02B, 0x02C, 0x02D, 0x02E, 0x02F, 0x030,
    0x031, 0x032, 0x033, 0x034, 0x035, 0x036, 0x037, 0x038,
    0x03A, 0x03B, 0x03C, 0x03D, 0x03E, 0x040, 0x041, 0x042,
    0x043, 0x045, 0x046, 0x047, 0x049, 0x04A, 0x04C, 0x04D,
    0x04E, 0x050, 0x051, 0x053, 0x054, 0x056, 0x057, 0x059,
    0x05A, 0x05C, 0x05E, 0x05F, 0x061, 0x063, 0x064, 0x066,
    0x068, 0x06A, 0x06B, 0x06D, 0x06F, 0x071, 0x073, 0x075,
    0x076, 0x078, 0x07A, 0x07C, 0x07E, 0x080, 0x082, 0x084,
    0x086, 0x089, 0x08B, 0x08D, 0x08F, 0x091, 0x093, 0x096,
    0x098, 0x09A, 0x09C, 0x09F, 0x0A1, 0x0A3, 0x0A6, 0x0A8,
    0x0AB, 0x0AD, 0x0AF, 0x0B2, 0x0B4, 0x0B7, 0x0BA, 0x0BC,
    0x0BF, 0x0C1, 0x0C4, 0x0C7, 0x0C9, 0x0CC, 0x0CF, 0x0D2,
    0x0D4, 0x0D7, 0x0DA, 0x0DD, 0x0E0, 0x0E3, 0x0E6, 0x0E9,
    0x0EC, 0x0EF, 0x0F2, 0x0F5, 0x0F8, 0x0FB, 0x0FE, 0x101,
    0x104, 0x107, 0x10B, 0x10E, 0x111, 0x114, 0x118, 0x11B,
    0x11E, 0x122, 0x125, 0x129, 0x12C, 0x130, 0x133, 0x137,
    0x13A, 0x13E, 0x141, 0x145, 0x148, 0x14C, 0x150, 0x153,
    0x157, 0x15B, 0x15F, 0x162, 0x166, 0x16A, 0x16E, 0x172,
    0x176, 0x17A, 0x17D, 0x181, 0x185, 0x189, 0x18D, 0x191,
    0x195, 0x19A, 0x19E, 0x1A2, 0x1A6, 0x1AA, 0x1AE, 0x1B2,
    0x1B7, 0x1BB, 0x1BF, 0x1C3, 0x1C8, 0x1CC, 0x1D0, 0x1D5,
    0x1D9, 0x1DD, 0x1E2, 0x1E6, 0x1EB, 0x1EF, 0x1F3, 0x1F8,
    0x1FC, 0x201, 0x205, 0x20A, 0x20F, 0x213, 0x218, 0x21C,
    0x221, 0x226, 0x22A, 0x22F, 0x233, 0x238, 0x23D, 0x241,
    0x246, 0x24B, 0x250, 0x254, 0x259, 0x25E, 0x263, 0x267,
    0x26C, 0x271, 0x276, 0x27B, 0x280, 0x284, 0x289, 0x28E,
    0x293, 0x298, 0x29D, 0x2A2, 0x2A6, 0x2AB, 0x2B0, 0x2B5,
    0x2BA, 0x2BF, 0x2C4, 0x2C9, 0x2CE, 0x2D3, 0x2D8, 0x2DC,
    0x2E1, 0x2E6, 0x2EB, 0x2F0, 0x2F5, 0x2FA, 0x2FF, 0x304,
    0x309, 0x30E, 0x313, 0x318, 0x31D, 0x322, 0x326, 0x32B,
    0x330, 0x335, 0x33A, 0x33F, 0x344, 0x349, 0x34E, 0x353,
    0x357, 0x35C, 0x361, 0x366, 0x36B, 0x370, 0x374, 0x379,
    0x37E, 0x383, 0x388, 0x38C, 0x391, 0x396, 0x39B, 0x39F,
    0x3A4, 0x3A9, 0x3AD, 0x3B2, 0x3B7, 0x3BB, 0x3C0, 0x3C5,
    0x3C9, 0x3CE, 0x3D2, 0x3D7, 0x3DC, 0x3E0, 0x3E5, 0x3E9,
    0x3ED, 0x3F2, 0x3F6, 0x3FB, 0x3FF, 0x403, 0x408, 0x40C,
    0x410, 0x415, 0x419, 0x41D, 0x421, 0x425, 0x42A, 0x42E,
    0x432, 0x436, 0x43A, 0x43E, 0x442, 0x446, 0x44A, 0x44E,
    0x452, 0x455, 0x459, 0x45D, 0x461, 0x465, 0x468, 0x46C,
    0x470, 0x473, 0x477, 0x47A, 0x47E, 0x481, 0x485, 0x488,
    0x48C, 0x48F, 0x492, 0x496, 0x499, 0x49C, 0x49F, 0x4A2,
    0x4A6, 0x4A9, 0x4AC, 0x4AF, 0x4B2, 0x4B5, 0x4B7, 0x4BA,
    0x4BD, 0x4C0, 0x4C3, 0x4C5, 0x4C8, 0x4CB, 0x4CD, 0x4D0,
    0x4D2, 0x4D5, 0x4D7, 0x4D9, 0x4DC, 0x4DE, 0x4E0, 0x4E3,
    0x4E5, 0x4E7, 0x4E9, 0x4EB, 0x4ED, 0x4EF, 0x4F1, 0x4F3,
    0x4F5, 0x4F6, 0x4F8, 0x4FA, 0x4FB, 0x4FD, 0x4FF, 0x500,
    0x502, 0x503, 0x504, 0x506, 0x507, 0x508, 0x50A, 0x50B,
    0x50C, 0x50D, 0x50E, 0x50F, 0x510, 0x511, 0x511, 0x512,
    0x513, 0x514, 0x514, 0x515, 0x516, 0x516, 0x517, 0x517,
    0x517, 0x518, 0x518, 0x518, 0x518, 0x518, 0x519, 0x519,
]
assert len(SDSP_GAUSS) == 512


def sdsp_gauss_response(f_norm: float) -> float:
    """Exact magnitude response |H_G(f_norm)| of S-DSP 4-tap Gaussian interpolator.

    f_norm is cycles/sample in [0, 0.5].
    """
    # Build symmetric 1024-tap impulse response h(t) for t in [-2, +2) at 1/256 sample steps
    # For t in [-2, -1): GAUSS[m], m=0..255; [-1, 0): GAUSS[256+m]; [0, 1): GAUSS[511-m]; [1, 2): GAUSS[255-m]
    num = 0.0
    den = 0.0
    for m in range(512):
        # Symmetric around t=0: tap at t = (511.5 - m) / 256.0 has weight SDSP_GAUSS[m]
        w = float(SDSP_GAUSS[m])
        t = (511.5 - m) / 256.0
        num += w * math.cos(2.0 * math.pi * f_norm * t)
        den += w
    return max(0.05, num / den)


def preemphasis_gain(f_norm: float, max_boost: float = 2.8) -> float:
    """Inverse S-DSP Gaussian pre-emphasis gain, capped to avoid harsh BRR ringing."""
    h = sdsp_gauss_response(f_norm)
    return min(max_boost, 1.0 / h)


# =============================================================================
# Exact Sony S-DSP Integer BRR Encoder & Decoder
# =============================================================================

def sdsp_filter_pred(flt: int, p1: int, p2: int) -> int:
    if flt == 0:
        return 0
    if flt == 1:
        return p1 + ((-p1) >> 4)
    if flt == 2:
        return (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4)
    return (p1 << 1) + ((-p1 * 13) >> 6) - p2 + ((p2 * 3) >> 4)


def sdsp_clamp15(s: int) -> int:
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


def encode_brr_sample(
    pcm: Sequence[int],
    loop: bool,
    loop_sample: int = 0,
    force_filter0_all: bool = False,
) -> bytes:
    """Encode PCM into Sony S-DSP 9-byte BRR blocks.

    Block 0 and loop_block always use Filter 0 so hardware looping AND live
    SRCN-swap PWM have ZERO filter-state discontinuities or drift.
    """
    n = len(pcm)
    assert n >= 16 and n % 16 == 0
    assert 0 <= loop_sample < n and loop_sample % 16 == 0
    n_blocks = n // 16
    loop_block = loop_sample // 16
    out = bytearray()
    p1 = 0
    p2 = 0
    for b in range(n_blocks):
        chunk = pcm[b * 16 : (b + 1) * 16]
        is_end = (b == n_blocks - 1)
        if force_filter0_all or b == 0 or (loop and b == loop_block):
            allowed = (0,)
        else:
            allowed = (0, 1, 2, 3)
        blk, p1, p2, _ = encode_brr_block(chunk, p1, p2, allowed, is_end=is_end, is_loop=loop)
        out.extend(blk)
    return bytes(out)


def decode_brr_passes(brr: bytes, loop: bool, loop_off: int = 0, extra_loops: int = 1) -> List[int]:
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
# Pre-Emphasized Chip Waveform Synthesizers
# =============================================================================

def gen_pulse_32(duty: float, target_rms: float = 7200.0) -> List[int]:
    """Generate 32-sample single-cycle pulse wave with musical S-DSP Gaussian pre-emphasis.

    All 8 duty cycles share exact rising edge phase at n=0 for click-free SRCN-swap PWM.
    Warm fundamental + boosted harmonics 2..9 with smooth high-k taper (crisp, zero harsh buzz).
    """
    n = 32
    raw = [0.0] * n
    max_k = 15
    for k in range(1, max_k + 1):
        f_norm = k / float(n)
        # Musical Gibbs taper: crisp up to k=10, gentle rolloff k=11..15 to avoid thin aliasing fizz
        gibbs = math.sin(math.pi * k / (max_k + 1.5)) / (math.pi * k / (max_k + 1.5))
        taper = 1.0 if k <= 9 else max(0.30, 1.0 - 0.11 * (k - 9))
        boost = preemphasis_gain(f_norm, max_boost=2.35)
        # Slight warmth weight on fundamental so high keygen leads sing instead of sounding thin
        warm = 1.12 if k == 1 else (1.06 if k == 2 else 1.0)
        amp_k = (2.0 / (math.pi * k)) * math.sin(math.pi * k * duty) * boost * warm * taper * (0.40 + 0.60 * gibbs)
        for i in range(n):
            t = (i + 0.5) / float(n)
            raw[i] += amp_k * math.cos(2.0 * math.pi * k * (t - duty * 0.5))

    mean = sum(raw) / n
    raw = [v - mean for v in raw]
    rms = math.sqrt(sum(v * v for v in raw) / n) or 1.0
    scale = target_rms / rms
    peak = max(abs(v * scale) for v in raw)
    if peak > 12800.0:
        scale *= 12800.0 / peak
    return [int(round(v * scale)) for v in raw]


def gen_saw_64(target_amp: float = 11600.0) -> List[int]:
    """Generate 64-sample crisp pre-emphasized chip sawtooth."""
    n = 64
    raw = [0.0] * n
    max_k = 28
    for k in range(1, max_k + 1):
        f_norm = k / float(n)
        gibbs = math.sin(math.pi * k / (max_k + 2.0)) / (math.pi * k / (max_k + 2.0))
        boost = preemphasis_gain(f_norm, max_boost=2.6)
        amp_k = (1.0 / k) * boost * (0.50 + 0.50 * gibbs)
        for i in range(n):
            th = 2.0 * math.pi * k * (i + 0.5) / n
            raw[i] += amp_k * math.sin(th)
    mean = sum(raw) / n
    raw = [v - mean for v in raw]
    peak = max(abs(v) for v in raw) or 1.0
    scale = target_amp / peak
    return [int(round(v * scale)) for v in raw]


def gen_tri_64(target_amp: float = 11400.0) -> List[int]:
    """Generate 64-sample NES-style crunchy quantized triangle with mild pre-emphasis."""
    n = 64
    # Ideal 16-level NES triangle wave for subtle authentic odd-harmonic crunch
    raw = []
    for i in range(n):
        phase = (i + 0.5) / n
        if phase < 0.25:
            tri = 4.0 * phase
        elif phase < 0.75:
            tri = 2.0 - 4.0 * phase
        else:
            tri = 4.0 * phase - 4.0
        # 16-level staircase quantization (like NES 4-bit DAC)
        q = round(tri * 7.5) / 7.5
        raw.append(q)
    # Apply subtle high-shelf pre-emphasis via DFT
    out = [0.0] * n
    for k in range(1, 24, 2):
        # Compute kth sine coefficient
        sk = (2.0 / n) * sum(raw[i] * math.sin(2.0 * math.pi * k * (i + 0.5) / n) for i in range(n))
        ck = (2.0 / n) * sum(raw[i] * math.cos(2.0 * math.pi * k * (i + 0.5) / n) for i in range(n))
        boost = preemphasis_gain(k / float(n), max_boost=2.2)
        for i in range(n):
            th = 2.0 * math.pi * k * (i + 0.5) / n
            out[i] += boost * (sk * math.sin(th) + ck * math.cos(th))
    mean = sum(out) / n
    out = [v - mean for v in out]
    peak = max(abs(v) for v in out) or 1.0
    return [int(round(v * (target_amp / peak))) for v in out]


def gen_sine_64(target_amp: float = 11600.0) -> List[int]:
    """Generate 64-sample warm sub-sine (tiny 2nd harmonic for small-speaker readability)."""
    n = 64
    raw = [
        math.sin(2.0 * math.pi * i / n) + 0.08 * math.sin(4.0 * math.pi * i / n)
        for i in range(n)
    ]
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (target_amp / peak))) for v in raw]


def gen_slap_bass() -> Tuple[List[int], int]:
    """Generate punchy slap/pluck chip bass: 576-sample attack + 64-sample pre-emphasized saw loop."""
    n_period = 64
    n_atk = 9 * n_period  # 576 samples (18 ms @ 500 Hz -> ~100 ms @ A2!)
    rng = random.Random(77)

    # Loop: chunky sub-fundamental + punchy mid-bite chip saw/pulse hybrid bass
    loop_f = [0.0] * n_period
    for k in range(1, 20):
        boost = preemphasis_gain(k / float(n_period), max_boost=2.3)
        sub_w = 1.32 if k == 1 else (1.15 if k in (2, 3) else (0.95 if k == 4 else 0.70))
        w = (1.0 / (k ** 0.85)) * sub_w * boost
        for i in range(n_period):
            loop_f[i] += w * math.sin(2.0 * math.pi * k * (i + 0.5) / n_period)
    lmean = sum(loop_f) / n_period
    loop_f = [v - lmean for v in loop_f]

    # Attack: snappy slap click + punchy resonant mid bloom crossfading cleanly into loop_f
    atk_f = []
    prev_n = 0.0
    for i in range(n_atk):
        t = i / float(n_atk)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.65 * prev_n
        prev_n = wn
        slap_click = hp * 1.10 * math.exp(-i / 24.0)
        bright = math.exp(-t * 4.2)
        v = 0.0
        for k in range(1, 24):
            boost = preemphasis_gain(k / float(n_period), max_boost=2.3)
            sub_w = 1.32 if k == 1 else (1.15 if k in (2, 3) else 1.0)
            w = (1.0 / (k ** 0.85)) * sub_w * (1.0 + 0.95 * bright * (1.0 if k >= 2 else 0.0)) * boost
            v += w * math.sin(2.0 * math.pi * k * (i + 0.5) / n_period)
        env = 1.0 - math.exp(-i / 5.0)
        atk_f.append(v * env + slap_click)

    # Smooth cosine crossfade over last 192 samples of attack -> exact loop_f on last 32 samples
    cf_start = n_atk - 224
    cf_end = n_atk - 32
    full = []
    for i in range(n_atk):
        lv = loop_f[i % n_period]
        if i < cf_start:
            full.append(atk_f[i])
        elif i < cf_end:
            u = (i - cf_start) / float(cf_end - cf_start)
            w = 0.5 - 0.5 * math.cos(math.pi * u)
            full.append((1.0 - w) * atk_f[i] + w * lv)
        else:
            full.append(lv)
    full.extend(loop_f)

    # Gentle 4-sample start ramp
    for i in range(4):
        full[i] *= (i + 1) / 4.0

    peak = max(abs(v) for v in full) or 1.0
    scale = 11800.0 / peak
    pcm = [int(round(v * scale)) for v in full]
    return pcm, n_atk


# =============================================================================
# Pre-Emphasized Chip Percussion & FX One-Shots
# =============================================================================

def apply_high_shelf_preemph(samples: List[float], alpha: float = 0.42) -> List[float]:
    """Simple first-order pre-emphasis y[n] = x[n] - alpha * x[n-1] to counter S-DSP Gaussian rolloff."""
    out = [0.0] * len(samples)
    prev = 0.0
    for i, x in enumerate(samples):
        out[i] = x - alpha * prev
        prev = x
    return out


def gen_kick_909() -> List[int]:
    """Huge punchy 909/C64 hybrid pitch-swept kick (2,304 samples = 72 ms @ 32 kHz, 1,296 B)."""
    n = 2304  # 144 blocks = 1,296 B
    rng = random.Random(909)
    raw = []
    phase = 0.0
    prev_n = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        # Ultra-snappy 909/C64 pitch drop: 325 Hz -> 50 Hz chest thump!
        freq = 50.0 + 275.0 * math.exp(-t * 105.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        body_env = math.exp(-t * 27.0) * (1.0 - math.exp(-t * 3400.0))
        body = math.tanh(1.68 * math.sin(phase) + 0.30 * math.sin(2.0 * phase)) * body_env
        # Razor-crisp 1.5 ms beater click for phone/laptop + headphone clarity
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.74 * prev_n
        prev_n = wn
        click = (
            hp * 0.62
            + math.sin(2.0 * math.pi * 2100.0 * t) * 0.44
            + math.sin(2.0 * math.pi * 4200.0 * t) * 0.24
        ) * math.exp(-t * 720.0)
        v = body * 0.96 + click * 0.56
        if i > n - 192:
            v *= (n - i) / 192.0
        raw.append(v)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (12900.0 / peak))) for v in raw]


def gen_snare_snap() -> List[int]:
    """Crisp punchy keygen snare snap (2,688 samples = 84 ms @ 32 kHz, 1,512 B)."""
    n = 2688  # 168 blocks = 1,512 B
    rng = random.Random(505)
    raw = []
    p1, p2 = 0.0, 0.0
    prev_n = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        f1 = 205.0 + 150.0 * math.exp(-t * 120.0)
        f2 = 360.0 + 100.0 * math.exp(-t * 130.0)
        p1 += 2.0 * math.pi * f1 / SAMPLE_RATE
        p2 += 2.0 * math.pi * f2 / SAMPLE_RATE
        shell = math.tanh(1.25 * (math.sin(p1) * 0.78 + math.sin(p2) * 0.28)) * math.exp(-t * 44.0)
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.78 * prev_n
        prev_n = wn
        snap = hp * (1.02 * math.exp(-t * 26.0) + 0.62 * math.exp(-t * 360.0))
        v = shell * 0.84 + snap * 0.88
        if i > n - 192:
            v *= (n - i) / 192.0
        raw.append(v)
    raw = apply_high_shelf_preemph(raw, alpha=0.38)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (12400.0 / peak))) for v in raw]


def gen_crash_cym() -> List[int]:
    """Bright shimmering crash cymbal (5,376 samples = 336 ms @ 16 kHz $0800, 3,024 B)."""
    n = 5376  # 336 blocks = 3,024 B
    sr_eff = 16000.0
    rng = random.Random(404)
    raw = []
    prev_n = 0.0
    # 6 classic 808/909 inharmonic metallic square/sine ratios
    freqs = [1910.0, 2630.0, 3490.0, 4420.0, 5670.0, 6810.0]
    for i in range(n):
        t = i / sr_eff
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.80 * prev_n
        prev_n = wn
        metal = sum(
            (1.0 if math.sin(2.0 * math.pi * f * t) >= 0 else -1.0) * (0.14 / (1.0 + 0.15 * idx))
            for idx, f in enumerate(freqs)
        )
        env = math.exp(-t * 8.5) * (1.0 - math.exp(-t * 1400.0))
        v = (hp * 0.62 + metal * 0.52) * env
        if i > n - 384:
            v *= (n - i) / 384.0
        raw.append(v)
    raw = apply_high_shelf_preemph(raw, alpha=0.45)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (10800.0 / peak))) for v in raw]


def gen_tom_sweep() -> List[int]:
    """Chunky resonant C64/Simmons pitch-swept tom (1,664 samples = 52 ms @ 32 kHz, 936 B)."""
    n = 1664  # 104 blocks = 936 B
    rng = random.Random(808)
    raw = []
    phase = 0.0
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        freq = 95.0 + 185.0 * math.exp(-t * 54.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        stick = rng.uniform(-1.0, 1.0) * 0.42 * math.exp(-t * 540.0)
        v = math.tanh(1.30 * (math.sin(phase) * 0.90 + math.sin(2.0 * phase) * 0.24)) * math.exp(-t * 30.0) + stick
        if i > n - 144:
            v *= (n - i) / 144.0
        raw.append(v)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (12200.0 / peak))) for v in raw]


def gen_key_stab() -> List[int]:
    """Massive retro Amiga/SNES minor-triad brassy chord stab tuned to Am (3,840 smp @ 24 kHz $0C00, 2,160 B).

    Play at $0C00 for A minor, or $0D74 (+2 semitones) for B minor key change & final stab!
    """
    n = 3840  # 240 blocks = 2,160 B
    sr_eff = 24000.0
    # Rich Am power+triad voicing: A2, E3, A3, C4, E4, A4, C5
    chord_freqs = [110.0, 164.8138, 220.0, 261.6256, 329.6276, 440.0, 523.2511]
    raw = []
    for i in range(n):
        t = i / sr_eff
        env = math.exp(-t * 11.5) * (1.0 - math.exp(-t * 1100.0))
        bright = math.exp(-t * 18.0)
        v = 0.0
        for fi, f in enumerate(chord_freqs):
            wt = 0.16 if fi < 2 else (0.20 if fi < 5 else 0.15)
            for det in (-0.0045, 0.0045):
                w = 2.0 * math.pi * f * (1.0 + det) * t
                note_v = (
                    1.0 * math.sin(w)
                    + (0.68 + 0.30 * bright) * math.sin(2.0 * w)
                    + (0.45 + 0.35 * bright) * math.sin(3.0 * w)
                    + (0.30 + 0.28 * bright) * math.sin(4.0 * w)
                    + 0.22 * bright * math.sin(5.0 * w)
                )
                v += note_v * wt
        v = math.tanh(v * 0.95) * env
        if i > n - 288:
            v *= (n - i) / 288.0
        raw.append(v)
    raw = apply_high_shelf_preemph(raw, alpha=0.40)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (12000.0 / peak))) for v in raw]


def gen_open_hat() -> List[int]:
    """Crisp metallic 909/chip open hi-hat (2,048 samples = 85 ms @ 24 kHz $0C00, 1,152 B)."""
    n = 2048  # 128 blocks = 1,152 B
    sr_eff = 24000.0
    rng = random.Random(606)
    raw = []
    prev_n = 0.0
    freqs = [3250.0, 4410.0, 5890.0, 7620.0, 9310.0]
    for i in range(n):
        t = i / sr_eff
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.85 * prev_n
        prev_n = wn
        metal = sum(
            (1.0 if math.sin(2.0 * math.pi * f * t) >= 0 else -1.0) * 0.15
            for f in freqs
        )
        env = math.exp(-t * 28.0) * (1.0 - math.exp(-t * 2000.0))
        v = (hp * 0.65 + metal * 0.45) * env
        if i > n - 192:
            v *= (n - i) / 192.0
        raw.append(v)
    raw = apply_high_shelf_preemph(raw, alpha=0.48)
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v * (10400.0 / peak))) for v in raw]


def pack_adsr(ar: int, dr: int, sl: int, sr: int) -> Tuple[int, int]:
    adsr1 = 0x80 | ((dr & 0x07) << 4) | (ar & 0x0F)
    adsr2 = ((sl & 0x07) << 5) | (sr & 0x1F)
    return adsr1, adsr2


# =============================================================================
# Driver Static Tables ($1900..$1BFF, 768 B) & Default 38-Bar Order List ($1400)
# =============================================================================

def build_tables(adsr_bytes: bytes) -> bytes:
    """Build 768-byte static lookup tables for ARAM $1900..$1BFF."""
    tbl = bytearray(768)

    # $1900..$198F (144 B): SDSP_PITCH[72] = P_64 for MIDI 24 (C1) .. MIDI 95 (B6)
    #   N=64 waves (SRCN 8..11) use index = midi - 24 (MIDI 24..95)
    #   N=32 pulses (SRCN 0..7) use index = midi - 36 (MIDI 36..107!)
    for idx in range(72):
        midi = 24 + idx
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        p64 = int(round(freq * 64.0 * 4096.0 / SAMPLE_RATE))
        p64 = max(1, min(0x3FFF, p64))
        struct.pack_into("<H", tbl, idx * 2, p64)

    # $1990..$19B3 (36 B): ADSR_TBL[18][2]
    assert len(adsr_bytes) == 36
    tbl[0x90 : 0x90 + 36] = adsr_bytes

    # $19B4..$19C3 (16 B): VIB_LUT[16] signed int8 sine (-24..+24)
    for i in range(16):
        val = int(round(24.0 * math.sin(2.0 * math.pi * i / 16.0)))
        tbl[0xB4 + i] = val & 0xFF

    # $19C4..$19D3 (16 B): PWM_SEQ[16] sweet-spot duty sweep across SRCN 2..7 (19%..50%, fuller & warmer!)
    pwm_seq = [2, 3, 4, 5, 6, 7, 7, 6, 5, 4, 3, 2, 3, 4, 5, 4]
    for i, s in enumerate(pwm_seq):
        tbl[0xC4 + i] = s

    # $19D4..$19D9 (6 B): TICK_LEN[6] = [7, 7, 6, 7, 7, 6] Timer-0 (400 Hz) ticks = 100.000 ms exact!
    for i, tl in enumerate([7, 7, 6, 7, 7, 6]):
        tbl[0xD4 + i] = tl

    # $19E0..$1A6F (144 B): FIR_SWEEP[18][8]
    #   0 = FIR_LOWPASS (muffled breakdown, sum=127)
    #   1..15 = smooth cosine sweep from LOWPASS -> FLAT (Bar 22 MRI slice!)
    #   16 = FIR_FLAT ([127, 0, 0, 0, 0, 0, 0, 0])
    #   17 = FIR_WARM ([104, 18, 5, 0, 0, 0, 0, 0])
    fir_lp = [10, 20, 32, 36, 20, 8, 1, 0]
    fir_flat = [127, 0, 0, 0, 0, 0, 0, 0]
    fir_warm = [104, 18, 5, 0, 0, 0, 0, 0]
    for step in range(17):
        u = step / 16.0
        # Smooth ease-in curve so filter opening feels dramatic!
        w = u * u * (3.0 - 2.0 * u)
        taps = [int(round((1.0 - w) * a + w * b)) for a, b in zip(fir_lp, fir_flat)]
        # Normalize tap sum to exact 127 (zero volume jump!)
        diff = 127 - sum(taps)
        taps[0] += diff
        for j, c in enumerate(taps):
            tbl[0xE0 + step * 8 + j] = c & 0xFF
    for j, c in enumerate(fir_warm):
        tbl[0xE0 + 17 * 8 + j] = c & 0xFF

    # $1A70..$1A7F (16 B): ECHO_PRESETS[4][4] = (EFB, EVOLL, EVOLR, EON)
    #   EON mask: V0(Lead) | V1(Echo/Dbl) | V2(Arp) | V5(Snare) | V7(FX) = $A7
    #   v8 headroom-trimmed EVOLs -> ~0.85-0.90 peak, 0 clipping across full ROM & standalone!
    echo_presets = [
        (46, 32, 30, 0xA7),   # 0: NORM slapback (crisp keygen space, never muddy!)
        (72, 48, 46, 0xAF),   # 1: DEEP cavern/velvet (Act III 2029 T-800 & Act IV-A Twist Break!)
        (88, 60, 58, 0xAF),   # 2: TAIL ring-out (Act V bar 40-41)
        (76, 42, -42, 0xA7),  # 3: LSD_SWIRL (Act IV-B b27-30 phase-wide psychedelic echo, dry kick/bass!)
    ]
    for idx, (efb, evl, evr, eon) in enumerate(echo_presets):
        tbl[0x70 + 0x100 + idx * 4 + 0] = efb & 0xFF
        tbl[0x70 + 0x100 + idx * 4 + 1] = evl & 0xFF
        tbl[0x70 + 0x100 + idx * 4 + 2] = evr & 0xFF
        tbl[0x70 + 0x100 + idx * 4 + 3] = eon & 0xFF

    # $1A80..$1A9F (32 B): UNIT_ADDR_TBL[16] (ARAM addresses for valid bits 0..15!)
    #   13=CHORDS_C($1540), 14=BASS_C($1554), 15=LEAD_C($1598) — locked #771 ABI!
    unit_addrs = [
        0x1000, 0x1012, 0x1040, 0x1084, 0x10C8, 0x110C, 0x1150,
        0x1180, 0x1204, 0x1288, 0x130C, 0x1350, 0x13D4,
        0x1540, 0x1554, 0x1598,
    ]
    for i, addr in enumerate(unit_addrs):
        struct.pack_into("<H", tbl, 0x180 + i * 2, addr)

    # $1AA0..$1AA3 (4 B): BASS_INST_TBL[4] (SLAP, SAW, TRI, SINE)
    tbl[0x1A0 : 0x1A4] = bytes([11, 8, 9, 10])
    # $1AA4..$1AA9 (6 B): LEAD_VALID_MASK[6] (UNIT_VALID_H bits for LEAD_A, B, LSD, CTR, OUTRO, LEAD_C)
    tbl[0x1A4 : 0x1AA] = bytes([0x00, 0x01, 0x02, 0x04, 0x08, 0x80])
    # $1AAA..$1AAF (6 B): LEAD_BAR_MASK[6] (4-bar for A/B/LSD/OUTRO/C, 2-bar for COUNTER)
    tbl[0x1AA : 0x1B0] = bytes([0x03, 0x03, 0x03, 0x01, 0x03, 0x03])
    # $1AB0..$1AB5 (6 B): LEAD_UNIT_SLOT[6] (UnitAddrTbl index for lead units 0..5 -> 7,8,9,10,11,15)
    tbl[0x1B0 : 0x1B6] = bytes([7, 8, 9, 10, 11, 15])

    # $1AC0..$1B0F (80 B): PWM_BANK[5][16] — 5 per-decade/section synth patches!
    #   Bank 0 ($00): 1975 Warm Analog (31%..50% lush PWM)
    #   Bank 1 ($10): 1994 Bright Arcade Rave (19%..31% snappy bright pulse)
    #   Bank 2 ($20): 2029 T-800 Cyber-Industrial (aggressive SAW_64 = SRCN 8!)
    #   Bank 3 ($30): Act IV-B LSD Wormhole (rapid full-range 6.25%..50% acid sweep!)
    #   Bank 4 ($40): Act IV-A Velvet Twist Break (warm dreamy TRI_64 = SRCN 9!)
    pwm_banks = [
        [4, 5, 6, 7, 7, 6, 5, 4, 5, 6, 7, 7, 6, 5, 4, 5],
        [2, 3, 3, 4, 3, 3, 2, 3, 2, 3, 4, 3, 2, 3, 3, 2],
        [8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8],
        [0, 1, 2, 3, 4, 5, 6, 7, 7, 6, 5, 4, 3, 2, 1, 0],
        [9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9],
    ]
    for b_idx, seq in enumerate(pwm_banks):
        tbl[0x1C0 + b_idx * 16 : 0x1C0 + (b_idx + 1) * 16] = bytes(seq)

    # $1B26..$1B3D (24 B): Compact unit-resolver tables for LoadChordPtr & FetchBassByte
    # CHORD (u=0..3: A, B, OUTRO, C)
    tbl[0x226 : 0x22A] = bytes([0x00, 0x02, 0x00, 0x00])  # CHORD_VAL_L
    tbl[0x22A : 0x22E] = bytes([0x00, 0x00, 0x10, 0x20])  # CHORD_VAL_H
    tbl[0x22E : 0x232] = bytes([0, 1, 12, 13])            # CHORD_SLOT
    # BASS (u=0..3: A, B, SUB, C)
    tbl[0x232 : 0x236] = bytes([0x00, 0x08, 0x00, 0x00])  # BASS_VAL_L
    tbl[0x236 : 0x23A] = bytes([0x00, 0x00, 0x00, 0x40])  # BASS_VAL_H
    tbl[0x23A : 0x23E] = bytes([2, 3, 2, 14])             # BASS_SLOT

    # $1B40..$1B6C (45 B): BAR_PATCH[45] (bank offset $00/$10/$20/$30/$40 for v9 Bars 1..45!)
    bar_patch = [0x00] * 45
    bar_patch[1] = 0x40       # Bar 2: flat 2D teapot resolve (soft TRI_64 glide!)
    bar_patch[2] = 0x40       # Bar 3: flat 2D stillness (soft TRI_64 + SINE_64!)
    for b in range(15, 19):   # Bars 15..18 (Act II 1994 Bright Arcade Rave)
        bar_patch[b - 1] = 0x10
    for b in range(19, 23):   # Bars 19..22 (Act III 2029 T-800 Cyber-Industrial SAW_64!)
        bar_patch[b - 1] = 0x20
    for b in range(23, 30):   # Bars 23..29 (Act IV-A Velvet Ambient Twist Break TRI_64!)
        bar_patch[b - 1] = 0x40
    for b in range(30, 35):   # Bars 30..34 (Act IV-B OH SHIT + LSD Wormhole Acid PWM!)
        bar_patch[b - 1] = 0x30
    tbl[0x240 : 0x240 + 45] = bytes(bar_patch)

    # $1B74..$1B77 (4 B): OHSHIT_ARP[4] (A2, A3, A4, A5 rising Am hyperspace arp for b30 r8,10,12,14!)
    tbl[0x274 : 0x278] = bytes([45, 57, 69, 81])

    # $1B78..$1B8C (21 B): Table-driven ApplyFirMode (0..4) & ComputeRowDrums (0..2)
    tbl[0x278 : 0x27D] = bytes([0, 0, 1, 0, 2])               # FIR_MODE_SWP
    tbl[0x27D : 0x282] = bytes([0x40, 0x20, 0x30, 0, 0x40])   # FIR_MODE_VOL
    tbl[0x282 : 0x287] = bytes([16, 0, 4, 0, 16])             # FIR_MODE_STP
    tbl[0x287 : 0x28A] = bytes([0x00, 0x20, 0x40])            # DRUM_VAL_L
    tbl[0x28A : 0x28D] = bytes([4, 5, 6])                     # DRUM_SLOT

    return bytes(tbl)


def build_default_order_list() -> bytes:
    """Build v9 45-bar master arrangement table (45 x 8 B = 360 B = 120 triplets exact @ ARAM $1620).

    Matches wrong_decade_v9_dolly_opening.md bar-for-bar (44.5 bars = 71.20 s @ 150 BPM):
      b1..2   : Act 0 Cold Open (disguised copper/steel decrunch -> flat 2D teapot resolve)
      b3..6   : Act I-A Reveal #1 (b3 flat 2D stillness -> b4 3D wake -> b5-6 Vertigo Dolly Zoom + FIR_SWEEP_UP + fill!)
      b7..14  : Act I-B 1975 Warm Analog (b7-10 WRONG DECADE Logo Drop + b11-14 Teapot Hook A!)
      b15..18 : Act II 1994 Bright Arcade Rave (4-bar hypermeter ending on Am!)
      b19..22 : Act III 2029 T-800 (immediate Am->Dm SAW_64 + FIR_SWEEP_UP -> unbroken chrome -> b22 FIR_SWEEP_DOWN!)
      b23..29 : Act IV-A Velvet Twist Break (b23-24 'oh, by the way...', b25-27r7 staggered reveal, b27r8-29r7 live W4 proof, b29r8..15 dead silence!)
      b30     : Act IV-B 'OH SHIT' Colossal Slam (r0..7) + Acid Riser/Snare Roll (r8..15)
      b31..34 : Act IV-B LSD 3DGS Meltdown (+2 Bm LEAD_LSD + phase-wide LSD_SWIRL echo!)
      b35..38 : Act IV-C 1993 <=> 2026 Climax (crystal-clear +2 Bm LEAD_A + OCT_DBL)
      b39..45 : Act V Hero Encore (4-bar GSU OUTRO + b43 turnaround + b44 FINAL_STAB + b45 2-beat tail!)
    """
    # flags0 bits
    LEAD_EN = 0x01
    ECHO_EN = 0x02
    ARP_EN = 0x04
    BASS_EN = 0x08
    DRUMS_EN = 0x10
    OCT_DBL = 0x20
    HALF_TIME = 0x40
    DBL_HATS = 0x80

    # flags1 bits
    CRASH_R0 = 0x01
    STAB_R0 = 0x02
    RISER_EN = 0x04
    REST_R15 = 0x08
    STUTTER_FILL = 0x10
    FISSION_ROLL = 0x20
    DROP_B4 = 0x40
    FINAL_STAB = 0x80

    def fx(fir: int, echo: int, bass_inst: int, arp_oct: int = 0) -> int:
        return (fir & 7) | ((echo & 3) << 3) | ((bass_inst & 3) << 5) | ((arp_oct & 1) << 7)

    # bass_inst: 0=SLAP_BASS, 1=SAW_64, 2=TRI_64, 3=SINE_64
    # fir: 0=FLAT, 1=LOWPASS, 2=SWEEP_UP, 3=KEEP, 4=SWEEP_DOWN
    # echo: 0=NORM, 1=DEEP, 2=TAIL, 3=LSD_SWIRL

    rows: List[Tuple[int, int, int, int, int, int, int, int]] = []

    def add(f0, f1, ch_u, ch_b, ba_u, ba_b, dr_u, dr_b, le_u, le_b, tr, fxc):
        rows.append((
            f0, f1,
            ((ch_u & 0xF) << 4) | (ch_b & 3),
            ((ba_u & 0xF) << 4) | (ba_b & 3),
            ((dr_u & 0xF) << 4) | (dr_b & 3),
            ((le_u & 0xF) << 4) | (le_b & 3),
            tr & 0xFF,
            fxc,
        ))

    # --- ACT 0: Bars 1..2 (0:00.0 - 0:03.2) ---
    # Bar 1: Disguised Cold-Open Decrunch (blips driven by CPU, noise riser b1.3-1.4)
    add(0, RISER_EN, 0, 0, 0, 0, 0, 0, 0, 0, 0, fx(0, 0, 0))
    # Bar 2: Flat 2D Teapot Pixel-Resolve (smooth FIR_SWEEP_DOWN easing cleanly into b3 stillness!)
    add(ARP_EN | BASS_EN | HALF_TIME, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, fx(4, 1, 3))

    # --- ACT I-A: Bars 3..6 — REVEAL #1: FLAT 2D -> VERTIGO DOLLY ZOOM (0:03.2 - 0:09.6) ---
    # Bar 3: Flat 2D Stillness (minimal drumless FIR_LOWPASS SINE_64 + soft TRI_64 arp on CHORDS_A[0])
    add(ARP_EN | BASS_EN | HALF_TIME, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, fx(1, 1, 3))
    # Bar 4: First 3D Wake (SLAP_BASS + crisp PULSE_12 arp wake up on CHORDS_A[1] as spout turns!)
    add(ARP_EN | BASS_EN, 0, 0, 1, 0, 1, 0, 0, 0, 1, 0, fx(1, 0, 0))
    # Bar 5: Vertigo Dolly Zoom Ignites! (FIR_SWEEP_UP + driving kick/hats + SLAP_BASS on CHORDS_A[2]!)
    add(ARP_EN | BASS_EN | DRUMS_EN, 0, 0, 2, 0, 2, 0, 2, 0, 2, 0, fx(2, 0, 0))
    # Bar 6: Vertigo Peak -> Whip-Snap! (DRUMS_FILL + RISER_EN + REST_R15 surging into b7 WRONG DECADE drop!)
    add(ARP_EN | BASS_EN | DRUMS_EN, RISER_EN | REST_R15, 0, 3, 0, 3, 2, 0, 0, 3, 0, fx(0, 0, 0))

    # --- ACT I-B: Bars 7..14 — 1975 WARM ANALOG (8 bars = 4+4, 0:09.6 - 0:22.4) ---
    # Bars 7..10: KABOOM! WRONG DECADE Logo + 1975 + Mountains Drop (Crash on b7, Drum Fill on b10)
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(ARP_EN | BASS_EN | DRUMS_EN, f1, 0, i, 0, i, dr_u, dr_b, 0, i, 0, fx(0, 0, 0))
    # Bars 11..14: Utah Teapot + HOOK A enters! Lead A + 3-row fake echo pan R, Drum Fill on b14
    for i in range(4):
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, 0, 0, i, 0, i, dr_u, dr_b, 0, i, 0, fx(0, 0, 0))

    # --- ACT II: Bars 15..18 — 1994 Bright Arcade Rave (4 bars [F, C, C, Am], 0:22.4 - 0:28.8) ---
    # Bars 15..17: Sparkling high arps + bright 19..31% pulse LEAD_B[0..2]
    for i in range(3):
        f1 = CRASH_R0 if i == 0 else 0
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, f1, 1, i, 1, i, 1, i, 1, i, 0, fx(0, 0, 0, arp_oct=1))
    # Bar 18: Smooth Bridge on Am (CHORDS_B[3]) — r0..7 high sparkle, r8..14 arp drops octave + DRUMS_FILL + REST_R15!
    add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, REST_R15, 1, 3, 1, 3, 2, 0, 1, 3, 0, fx(0, 0, 0, arp_oct=1))

    # --- ACT III: Bars 19..22 — 2029 T-800 Cyber-Industrial (4 bars [Dm, Am, Em, Em], 0:28.8 - 0:35.2) ---
    # Bar 19: IMMEDIATE Am->Dm V->i Terminator arrival! SAW_64 + ECHO_DEEP + FIR_SWEEP_UP + CRASH_R0!
    add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, CRASH_R0, 3, 0, 3, 0, 0, 0, 5, 0, 0, fx(2, 1, 1))
    # Bars 20..21: Unbroken Rotating Liquid-Chrome T-800 (full industrial SAW_64 drive, FIR_FLAT, ECHO_DEEP!)
    for i in (1, 2):
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, 0, 3, i, 3, i, 0, i, 5, i, 0, fx(0, 1, 1))
    # Bar 22: Molten Crimson MRI Laser Scan — LEAD_C[3] + FIR_SWEEP_DOWN (FLAT->LOWPASS) + smooth DROP_B4 drum exit!
    add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN, DROP_B4, 3, 3, 3, 3, 0, 3, 5, 3, 0, fx(4, 1, 1))

    # --- ACT IV-A: Bars 23..29 — THE PLOT TWIST (Velvet Ambient Break, 0:35.2 - 0:46.4) ---
    # Bars 23..24: "oh, by the way..." (drumless FIR_LOWPASS + ECHO_DEEP + SINE_64 sub + soft TRI_64 arp & half-time lead!)
    for i in (0, 1):
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | HALF_TIME, 0, 0, i, 2, i, 0, 0, 0, i, 0, fx(1, 1, 3))
    # Bars 25..26: Staggered 3-line reveal ("what you're hearing" -> "is being generated in real time" -> "by a neural network")
    for i in (2, 3):
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | HALF_TIME, 0, 0, i, 2, i, 0, 0, 0, i, 0, fx(1, 1, 3))
    # Bars 27..28: Soak-in + LIVE W4 PROOF (soft floating SINE_64 + TRI_64 bed under live echoing CMD_BLIP chimes!)
    for i in (0, 1):
        add(ARP_EN | BASS_EN | HALF_TIME, 0, 0, i, 2, i, 0, 0, 0, i, 0, fx(1, 1, 3))
    # Bar 29: r0..7 hold glowing proof Piano Roll -> r8..15 HARD ANECHOIC SILENCE VACUUM (0.8 s)!
    add(ARP_EN | BASS_EN | HALF_TIME, 0, 0, 2, 2, 2, 0, 0, 0, 2, 0, fx(1, 1, 3))

    # --- ACT IV-B: Bars 30..34 — OH SHIT -> SEAMLESS LSD MELTDOWN (0:46.4 - 0:54.4) ---
    # Bar 30: OH SHIT! r0..7 colossal slam (CRASH+STAB+KICK+TOM+SAW_DRONE) -> r8..14 acid arp/snare/noise riser -> r15 rest!
    add(ARP_EN | BASS_EN | DRUMS_EN, CRASH_R0 | STAB_R0 | RISER_EN | REST_R15,
        0, 3, 0, 3, 2, 0, 0, 3, 0, fx(0, 1, 1))
    # Bars 31..32: +2 Bm BIG BANG! LEAD_LSD[0..1] + phase-wide LSD_SWIRL echo + fast 30 Hz acid PWM + 3-row counter-echo!
    for i in (0, 1):
        f1 = (CRASH_R0 | STAB_R0) if i == 0 else 0
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | DBL_HATS, f1,
            0, i, 0, i, 0, i, 2, i, +2, fx(0, 3, 0, arp_oct=0))
    # Bars 33..34: DMT Kaleidoscope -> Supernova Collapse (LEAD_LSD[2..3] + LSD_SWIRL + OCT_DBL!, Fill b34)
    for i in (2, 3):
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL | DBL_HATS, 0,
            0, i, 0, i, dr_u, dr_b, 2, i, +2, fx(0, 3, 0, arp_oct=0))

    # --- ACT IV-C: Bars 35..38 — 1993 <=> 2026 EUPHORIC CLIMAX (0:54.4 - 1:00.8) ---
    # Crystal-clear positive-phase echo_cfg=0 snap + +2 Bm return of LEAD_A[0..3] + OCT_DBL + sparkling high arps!
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        dr_u, dr_b = (2, 0) if i == 3 else (0, i)
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL | DBL_HATS, f1,
            0, i, 0, i, dr_u, dr_b, 0, i, +2, fx(0, 0, 0, arp_oct=1))

    # --- ACT V: Bars 39..45 — HERO ENCORE + 100% GSU OUTRO FINALE (1:00.8 - 1:11.2) ---
    # Bars 39..42: CHORDS_OUTRO[0..3] (u=2) + BASS_OUTRO[0..3] (u=1 @ $1084) + DRUMS_A[0..3] + OUTRO[0..3] (u=4 @ $1350)
    for i in range(4):
        f1 = CRASH_R0 if i == 0 else 0
        add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL, f1,
            2, i, 1, i, 0, i, 4, i, +2, fx(0, 0, 0))
    # Bar 43: Climax Turnaround (OUTRO[3] + DRUMS_FILL slamming into Bar 44.1!)
    add(LEAD_EN | ECHO_EN | ARP_EN | BASS_EN | DRUMS_EN | OCT_DBL, 0,
        2, 3, 1, 3, 2, 0, 4, 3, +2, fx(0, 0, 0))
    # Bar 44: FINAL STAB (downbeat crash + kick + low tom + composed tonic bass + Bm stab, TAIL echo!)
    add(BASS_EN | DRUMS_EN, FINAL_STAB | CRASH_R0 | STAB_R0,
        0, 0, 2, 0, 0, 0, 4, 3, +2, fx(0, 2, 0))
    # Bar 45: 2-BEAT TAIL (rows 0..7 -> 71.200 s exact! Echoing composed tonic blip on r0, smooth fade!)
    add(0, FINAL_STAB, 0, 0, 0, 0, 0, 0, 0, 0, +2, fx(0, 2, 0))

    assert len(rows) == 45
    buf = bytearray()
    for r in rows:
        buf.extend(r)
    assert len(buf) == 360  # 45 x 8 B = 360 B = 120 triplets exact!
    return bytes(buf)


def build_all() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # (name, category, pcm, loop, loop_sample, (AR, DR, SL, SR), force_f0_all)
    specs: List[Tuple[str, str, List[int], bool, int, Tuple[int, int, int, int], bool]] = []

    # SRCN 0..7: 8 pre-emphasized 32-sample single-cycle pulse waves (6.25% .. 50%)
    for i in range(8):
        duty = (i + 1) * 0.0625
        pct = int(round(duty * 100))
        pcm = gen_pulse_32(duty, target_rms=7200.0)
        # Expressive pluck-then-sing ADSR on Lead pulses (2..7), crisp snappy ADSR on Arp/Blip (0..1)
        adsr = (15, 4, 5, 6) if i <= 1 else (15, 5, 5, 4)
        specs.append((f"{i:02d}_PULSE_{pct:02d}", "pulse", pcm, True, 0, adsr, False))

    # SRCN 8..11: Saw, Tri, Sub-Sine, Slap Bass (N_period = 64)
    specs.append(("08_SAW_64", "wave", gen_saw_64(), True, 0, (15, 4, 6, 5), False))
    specs.append(("09_TRI_64", "wave", gen_tri_64(), True, 0, (15, 2, 7, 3), False))
    specs.append(("10_SINE_64", "wave", gen_sine_64(), True, 0, (14, 1, 7, 2), False))
    slap_pcm, slap_loop = gen_slap_bass()
    specs.append(("11_SLAP_BASS", "bass", slap_pcm, True, slap_loop, (15, 5, 5, 7), False))

    # SRCN 12..17: Chip Percussion & FX One-Shots
    specs.append(("12_KICK_909", "drum", gen_kick_909(), False, 0, (15, 7, 7, 0), False))
    specs.append(("13_SNARE_SNAP", "drum", gen_snare_snap(), False, 0, (15, 7, 7, 0), False))
    specs.append(("14_CRASH_CYM", "drum", gen_crash_cym(), False, 0, (15, 7, 7, 0), False))
    specs.append(("15_TOM_SWEEP", "drum", gen_tom_sweep(), False, 0, (15, 7, 7, 0), False))
    specs.append(("16_KEY_STAB", "fx", gen_key_stab(), False, 0, (15, 5, 5, 8), False))
    specs.append(("17_OPEN_HAT", "drum", gen_open_hat(), False, 0, (15, 7, 7, 0), False))

    assert len(specs) == 18

    brr_blob = bytearray()
    dir_entries = bytearray(256)  # 64 x 4 B @ $1800
    adsr_tbl = bytearray(len(specs) * 2)
    meta_insts: List[Dict[str, object]] = []

    print("=== WRONG DECADE Pre-Emphasized Chip BRR Soundfont ===")
    for idx, (name, cat, pcm, loop, loop_samp, adsr, f0_all) in enumerate(specs):
        brr = encode_brr_sample(pcm, loop=loop, loop_sample=loop_samp, force_filter0_all=f0_all)
        loop_byte_rel = (loop_samp // 16) * 9 if loop else (len(brr) - 9)

        # Verify bit-exact S-DSP decode & zero loop drift!
        dec_all = decode_brr_passes(brr, loop=loop, loop_off=loop_byte_rel, extra_loops=2)
        dec_first = dec_all[: len(pcm)]
        if loop:
            n_ls = len(pcm) - loop_samp
            p1 = dec_all[loop_samp : len(pcm)]
            p2 = dec_all[len(pcm) : len(pcm) + n_ls]
            p3 = dec_all[len(pcm) + n_ls : len(pcm) + 2 * n_ls]
            assert p1 == p2 == p3, f"Loop drift in {name}!"
            # Also verify block 0 uses Filter 0 (crucial for glitch-free SRCN-swap PWM!)
            assert ((brr[0] >> 2) & 3) == 0, f"Block 0 of {name} is not Filter 0!"

        sig_p = sum(x * x for x in pcm) / len(pcm)
        err_p = sum((a - b) ** 2 for a, b in zip(pcm, dec_first)) / len(pcm)
        snr = 10.0 * math.log10(sig_p / max(err_p, 1e-6))

        start_off = len(brr_blob)
        start_addr = ARAM_BRR_BASE + start_off
        loop_addr = ARAM_BRR_BASE + start_off + loop_byte_rel
        struct.pack_into("<HH", dir_entries, idx * 4, start_addr, loop_addr)
        a1, a2 = pack_adsr(*adsr)
        adsr_tbl[idx * 2] = a1
        adsr_tbl[idx * 2 + 1] = a2
        brr_blob.extend(brr)

        print(f"  SRCN {idx:2d} {name:14s}: {len(pcm):5d} smp -> {len(brr):5d} B @ ${start_addr:04X} (loop ${loop_addr:04X}) | SNR={snr:5.1f} dB")
        meta_insts.append({
            "srcn": idx,
            "name": name,
            "category": cat,
            "samples": len(pcm),
            "loop": loop,
            "loop_sample": loop_samp,
            "brr_bytes": len(brr),
            "aram_start": start_addr,
            "aram_loop": loop_addr,
            "adsr1": a1,
            "adsr2": a2,
            "snr_db": round(snr, 2),
        })

    # Pad BRR blob so full soundfont pack is exact multiple of 3 bytes (for 3-byte bulk upload!)
    tables_bin = build_tables(bytes(adsr_tbl))
    pack = bytearray()
    pack.extend(dir_entries)   # $1800..$18FF (256 B)
    pack.extend(tables_bin)    # $1900..$1BFF (768 B)
    pack.extend(brr_blob)      # $1C00..
    while len(pack) % 3 != 0:
        pack.append(0)

    order_bin = build_default_order_list()

    (OUT_DIR / "spc_brr_dir.bin").write_bytes(dir_entries)
    (OUT_DIR / "spc_tables.bin").write_bytes(tables_bin)
    (OUT_DIR / "spc_brr_data.bin").write_bytes(brr_blob)
    (OUT_DIR / "spc_soundfont_pack.bin").write_bytes(pack)
    (OUT_DIR / "spc_order_default.bin").write_bytes(order_bin)

    meta = {
        "aram_dir": ARAM_DIR_BASE,
        "aram_tables": ARAM_TBL_BASE,
        "aram_brr": ARAM_BRR_BASE,
        "brr_total_bytes": len(brr_blob),
        "pack_total_bytes": len(pack),
        "pack_triplets": len(pack) // 3,
        "order_bytes": len(order_bin),
        "order_triplets": len(order_bin) // 3,
        "instruments": meta_insts,
    }
    (OUT_DIR / "spc_soundfont_meta.json").write_text(json.dumps(meta, indent=2) + "\n")

    print(f"\nTotal BRR: {len(brr_blob)} B ({len(brr_blob)/1024:.2f} KB) | End ARAM: ${ARAM_BRR_BASE + len(brr_blob):04X} (echo at $D000)")
    print(f"Soundfont pack ($1800+): {len(pack)} B ({len(pack)//3} triplets)")
    print(f"Default order list ($1620+): {len(order_bin)} B ({len(order_bin)//3} triplets)")


if __name__ == "__main__":
    build_all()
