#!/usr/bin/env python3
"""Synthesize and encode the SNES S-DSP BRR instrument bank for SNES AI Music.

Generates 29 authentic 16-bit SNES instruments encoded into real 9-byte Sony S-DSP
BRR blocks (zero clicks, verified with an exact S-DSP integer BRR decoder):
  - SRCN  0.. 7: 8 style Lead patches (64-sample periodic loops, F_native = 500 Hz)
  - SRCN  8..15: 8 style Bass patches (64-sample periodic loops, F_native = 500 Hz)
  - SRCN 16..23: 8 style Chord/Arp patches (64-sample periodic loops, F_native = 500 Hz)
  - SRCN 24..28: 5 one-shot Percussion samples (Kick, Snare, CH_Hat, Crash/OH, Tom)

Outputs:
  - out/spc_brr_dir.bin  : 128 B S-DSP sample directory (DIR=$10 -> ARAM $1000)
  - out/spc_brr_data.bin : BRR sample blob uploaded to ARAM $2000
  - out/spc_adsr_tbl.bin : 64 B (32 x 2 B) ADSR1/ADSR2 envelope parameters per SRCN
"""

from __future__ import annotations

import argparse
import math
import random
import struct
from pathlib import Path
from typing import List, Sequence, Tuple

ARAM_BRR_BASE = 0x2000
N_LOOP = 64  # matches SPEC.md §3.6 SDSP_PITCH[48] (F_native = 32000 / 64 = 500 Hz)


def sdsp_filter_pred(flt: int, p1: int, p2: int) -> int:
    """Exact Sony S-DSP integer BRR filter predictor (matches bsnes/ares/snes9x)."""
    if flt == 0:
        return 0
    if flt == 1:
        return p1 + ((-p1) >> 4)
    if flt == 2:
        return (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4)
    # flt == 3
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
    """Encode 16 signed PCM samples (target range +-12000) into one 9-byte BRR block."""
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
            half = step >> 1
            for target in samples16:
                pred = sdsp_filter_pred(flt, cp1, cp2)
                diff = target - pred
                # Quantize diff to signed 4-bit nibble n where ((n << shift) >> 1) ~= diff
                # Scale factor is 2^(shift-1) for shift >= 1, or 0 for shift == 0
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


def encode_brr_sample(pcm: Sequence[int], loop: bool) -> bytes:
    """Encode PCM samples (length multiple of 16) into BRR bytes."""
    n = len(pcm)
    assert n >= 16 and n % 16 == 0, f"BRR length must be multiple of 16, got {n}"
    n_blocks = n // 16
    out = bytearray()
    p1 = 0
    p2 = 0
    for b in range(n_blocks):
        chunk = pcm[b * 16 : (b + 1) * 16]
        is_end = (b == n_blocks - 1)
        # Force filter 0 on block 0 so loop wraparound is 100% click-free!
        allowed = (0,) if b == 0 else (0, 1, 2, 3)
        blk, p1, p2, _ = encode_brr_block(chunk, p1, p2, allowed, is_end=is_end, is_loop=loop)
        out.extend(blk)
    return bytes(out)


def decode_brr_sample(brr: bytes) -> List[int]:
    """Decode BRR bytes with exact S-DSP integer filter math for verification."""
    assert len(brr) % 9 == 0
    out: List[int] = []
    p1 = 0
    p2 = 0
    for off in range(0, len(brr), 9):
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
    return out


def additive_wave(harmonics: Sequence[Tuple[int, float, float]], amp: float = 11000.0) -> List[int]:
    """Generate a zero-DC 64-sample periodic waveform from (harmonic_k, weight, phase_rad)."""
    raw = []
    for i in range(N_LOOP):
        th = 2.0 * math.pi * i / N_LOOP
        v = sum(w * math.sin(k * th + ph) for k, w, ph in harmonics)
        raw.append(v)
    mean = sum(raw) / len(raw)
    raw = [v - mean for v in raw]
    peak = max(abs(v) for v in raw) or 1.0
    return [int(round(v / peak * amp)) for v in raw]


def gen_kick() -> List[int]:
    """Punchy 16-bit SNES Kick drum (~1,536 samples = 48 ms @ 32 kHz)."""
    n = 1536  # 96 BRR blocks = 864 B
    out = []
    phase = 0.0
    rng = random.Random(101)
    for i in range(n):
        t = i / 32000.0
        freq = 46.0 + 135.0 * math.exp(-t * 58.0)
        phase += 2.0 * math.pi * freq / 32000.0
        env = math.exp(-t * 36.0)
        click = (rng.uniform(-1.0, 1.0) * 0.45 + math.sin(2.0 * math.pi * 1200.0 * t) * 0.35) * math.exp(-t * 420.0)
        v = (math.sin(phase) * 0.92 + math.sin(2.0 * phase) * 0.12) * env + click
        # Fade tail cleanly to 0
        if i > n - 128:
            v *= (n - i) / 128.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 11500.0)))
    return out


def gen_snare() -> List[int]:
    """Crisp SNES Snare drum (~1,792 samples = 56 ms @ 32 kHz)."""
    n = 1792  # 112 blocks = 1,008 B
    out = []
    phase = 0.0
    rng = random.Random(202)
    lp = 0.0
    hp_prev = 0.0
    for i in range(n):
        t = i / 32000.0
        freq = 165.0 + 95.0 * math.exp(-t * 70.0)
        phase += 2.0 * math.pi * freq / 32000.0
        body = math.sin(phase) * math.exp(-t * 48.0) * 0.65
        wn = rng.uniform(-1.0, 1.0)
        # Bandpass-ish crisp snare wires
        hp = wn - 0.65 * hp_prev
        hp_prev = wn
        lp = 0.55 * lp + 0.45 * hp
        noise = lp * math.exp(-t * 34.0) * 0.85
        v = body + noise
        if i > n - 128:
            v *= (n - i) / 128.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 11200.0)))
    return out


def gen_ch_hat() -> List[int]:
    """Crisp closed hi-hat tick (~640 samples = 20 ms @ 32 kHz)."""
    n = 640  # 40 blocks = 360 B
    out = []
    rng = random.Random(303)
    prev = 0.0
    for i in range(n):
        t = i / 32000.0
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.85 * prev
        prev = wn
        metal = (
            math.sin(2.0 * math.pi * 4120.0 * t)
            + 0.7 * math.sin(2.0 * math.pi * 5890.0 * t)
            + 0.5 * math.sin(2.0 * math.pi * 7640.0 * t)
        ) * 0.18
        v = (hp * 0.72 + metal) * math.exp(-t * 145.0)
        if i > n - 64:
            v *= (n - i) / 64.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 9500.0)))
    return out


def gen_crash() -> List[int]:
    """Shimmering SNES Crash / Open Hat (~3,584 samples = 112 ms @ 32 kHz)."""
    n = 3584  # 224 blocks = 2,016 B
    out = []
    rng = random.Random(404)
    prev = 0.0
    for i in range(n):
        t = i / 32000.0
        wn = rng.uniform(-1.0, 1.0)
        hp = wn - 0.78 * prev
        prev = wn
        shimmer = (
            math.sin(2.0 * math.pi * 3260.0 * t)
            + 0.8 * math.sin(2.0 * math.pi * 4730.0 * t)
            + 0.6 * math.sin(2.0 * math.pi * 6310.0 * t)
            + 0.4 * math.sin(2.0 * math.pi * 8420.0 * t)
        ) * 0.15
        v = (hp * 0.65 + shimmer) * math.exp(-t * 18.0)
        if i > n - 256:
            v *= (n - i) / 256.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 9800.0)))
    return out


def gen_tom() -> List[int]:
    """Resonant SNES Tom drum (~1,536 samples = 48 ms @ 32 kHz)."""
    n = 1536  # 96 blocks = 864 B
    out = []
    phase = 0.0
    for i in range(n):
        t = i / 32000.0
        freq = 98.0 + 82.0 * math.exp(-t * 42.0)
        phase += 2.0 * math.pi * freq / 32000.0
        v = (math.sin(phase) * 0.88 + math.sin(2.0 * phase) * 0.16) * math.exp(-t * 32.0)
        if i > n - 128:
            v *= (n - i) / 128.0
        out.append(int(round(max(-1.0, min(1.0, v)) * 11000.0)))
    return out


def pack_adsr(ar: int, dr: int, sl: int, sr: int) -> Tuple[int, int]:
    """Pack S-DSP ADSR1 (bit7=1 | DR<<4 | AR) and ADSR2 (SL<<5 | SR)."""
    adsr1 = 0x80 | ((dr & 0x07) << 4) | (ar & 0x0F)
    adsr2 = ((sl & 0x07) << 5) | (sr & 0x1F)
    return adsr1, adsr2


def build_bank(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- 29 Instruments: (name, pcm_samples, loop, (AR, DR, SL, SR)) ----
    # S-DSP ADSR rates: AR=15 instant attack, AR=12 soft swell; DR=0..7; SL=0..7 (level=(SL+1)/8); SR=0..31 (0=infinite sustain, 10=gentle decay, 18=pluck)
    instruments: List[Tuple[str, List[int], bool, Tuple[int, int, int, int]]] = [
        # ---- 0..7: LEAD PATCHES ----
        ("00_PULSE", additive_wave([(1, 1.0, 0), (2, 0.55, 0), (3, 0.35, 0), (5, 0.20, 0), (6, 0.12, 0)], 10800), True, (15, 3, 5, 5)),
        ("01_SAW_GTR", additive_wave([(k, (1.0 / k) * (0.95 ** (k - 1)), 0) for k in range(1, 11)], 10800), True, (15, 2, 6, 4)),
        ("02_FLUTE", additive_wave([(1, 1.0, 0), (2, 0.28, 0.2), (3, 0.10, 0)], 10500), True, (11, 2, 6, 3)),
        ("03_BELL", additive_wave([(1, 1.0, 0), (2, 0.45, 0), (3, 0.32, 0.4), (5, 0.25, 0), (7, 0.18, 0)], 10600), True, (15, 5, 2, 12)),
        ("04_ORGAN", additive_wave([(1, 1.0, 0), (2, 0.72, 0), (3, 0.45, 0), (4, 0.35, 0), (6, 0.22, 0), (8, 0.15, 0)], 10600), True, (14, 1, 7, 2)),
        ("05_OCARINA", additive_wave([(1, 1.0, 0), (2, 0.12, 0), (3, 0.22, 0), (5, 0.06, 0)], 10600), True, (13, 2, 6, 4)),
        ("06_SYNTH", additive_wave([(1, 1.0, 0), (2, 0.40, 0.3), (3, 0.52, 0), (4, 0.25, 0.2), (5, 0.30, 0), (7, 0.18, 0)], 10800), True, (15, 3, 5, 5)),
        ("07_BRASS", additive_wave([(1, 1.0, 0), (2, 0.78, 0), (3, 0.56, 0), (4, 0.36, 0), (5, 0.22, 0), (6, 0.12, 0)], 10800), True, (13, 2, 6, 3)),

        # ---- 8..15: BASS PATCHES ----
        ("08_TRI_BASS", additive_wave([(1, 1.0, 0), (2, 0.24, 0), (3, 0.16, 0)], 11200), True, (15, 3, 5, 6)),
        ("09_PICK_BASS", additive_wave([(1, 1.0, 0), (2, 0.62, 0), (3, 0.38, 0), (4, 0.24, 0), (5, 0.14, 0)], 11200), True, (15, 4, 4, 8)),
        ("10_SUB_SINE", additive_wave([(1, 1.0, 0), (2, 0.18, 0)], 11200), True, (14, 2, 6, 4)),
        ("11_MOOG_BASS", additive_wave([(1, 1.0, 0), (2, 0.55, 0), (3, 0.35, 0), (4, 0.18, 0)], 11200), True, (15, 3, 5, 7)),
        ("12_CONTRABASS", additive_wave([(1, 1.0, 0), (2, 0.48, 0), (3, 0.28, 0), (4, 0.12, 0)], 11200), True, (13, 3, 5, 5)),
        ("13_PIZZ_BASS", additive_wave([(1, 1.0, 0), (2, 0.42, 0), (3, 0.22, 0)], 11200), True, (15, 5, 2, 14)),
        ("14_SAW_BASS", additive_wave([(k, (1.0 / k) * (0.88 ** (k - 1)), 0) for k in range(1, 8)], 11200), True, (15, 4, 4, 9)),
        ("15_TUBA", additive_wave([(1, 1.0, 0), (2, 0.60, 0), (3, 0.32, 0), (4, 0.14, 0)], 11200), True, (14, 2, 6, 5)),

        # ---- 16..23: CHORD / ARP PATCHES ----
        ("16_STRINGS", additive_wave([(1, 1.0, 0), (2, 0.58, 0.2), (3, 0.38, 0.5), (4, 0.24, 0.1), (5, 0.16, 0.4)], 9600), True, (12, 2, 6, 4)),
        ("17_PWR_STR", additive_wave([(1, 1.0, 0), (2, 0.68, 0), (3, 0.48, 0), (4, 0.30, 0), (5, 0.20, 0)], 9800), True, (15, 3, 5, 7)),
        ("18_WET_PAD", additive_wave([(1, 1.0, 0), (2, 0.30, 0.4), (3, 0.14, 0.8), (4, 0.08, 0)], 9400), True, (11, 2, 6, 3)),
        ("19_HARP", additive_wave([(1, 1.0, 0), (2, 0.52, 0), (3, 0.30, 0), (4, 0.18, 0), (5, 0.10, 0)], 9800), True, (15, 5, 2, 13)),
        ("20_CHOIR", additive_wave([(1, 1.0, 0), (2, 0.42, 0.3), (3, 0.34, 0.1), (4, 0.15, 0.5)], 9400), True, (11, 2, 6, 3)),
        ("21_LUTE", additive_wave([(1, 1.0, 0), (2, 0.60, 0), (3, 0.36, 0), (5, 0.16, 0)], 9800), True, (15, 5, 2, 14)),
        ("22_SYNTH_PAD", additive_wave([(1, 1.0, 0), (2, 0.45, 0.2), (3, 0.38, 0), (5, 0.22, 0.3)], 9600), True, (14, 3, 5, 6)),
        ("23_FANFARE", additive_wave([(1, 1.0, 0), (2, 0.68, 0), (3, 0.44, 0), (4, 0.28, 0), (5, 0.16, 0)], 9800), True, (14, 2, 6, 5)),

        # ---- 24..28: ONE-SHOT PERCUSSION ----
        ("24_KICK", gen_kick(), False, (15, 7, 7, 0)),
        ("25_SNARE", gen_snare(), False, (15, 7, 7, 0)),
        ("26_CH_HAT", gen_ch_hat(), False, (15, 7, 7, 0)),
        ("27_CRASH", gen_crash(), False, (15, 7, 7, 0)),
        ("28_TOM", gen_tom(), False, (15, 7, 7, 0)),
    ]

    brr_blob = bytearray()
    dir_entries = bytearray(32 * 4)  # 128 B
    adsr_tbl = bytearray(32 * 2)     # 64 B

    min_snr = 999.0
    for idx, (name, pcm, loop, adsr) in enumerate(instruments):
        brr = encode_brr_sample(pcm, loop=loop)
        dec = decode_brr_sample(brr)
        sig_p = sum(x * x for x in pcm) / len(pcm)
        err_p = sum((a - b) ** 2 for a, b in zip(pcm, dec)) / len(pcm)
        snr = 10.0 * math.log10(sig_p / max(err_p, 1e-6))
        min_snr = min(min_snr, snr)
        min_req = 24.0 if loop else 17.0
        assert snr > min_req, f"Low BRR SNR for {name}: {snr:.1f} dB (min {min_req})"

        start_addr = ARAM_BRR_BASE + len(brr_blob)
        loop_addr = start_addr if loop else (start_addr + len(brr) - 9)
        struct.pack_into("<HH", dir_entries, idx * 4, start_addr, loop_addr)
        a1, a2 = pack_adsr(*adsr)
        adsr_tbl[idx * 2] = a1
        adsr_tbl[idx * 2 + 1] = a2
        brr_blob.extend(brr)

    assert ARAM_BRR_BASE + len(brr_blob) < 0xC800, f"BRR bank overflowed ARAM echo region: {len(brr_blob)} B"

    (out_dir / "spc_brr_dir.bin").write_bytes(dir_entries)
    (out_dir / "spc_brr_data.bin").write_bytes(brr_blob)
    (out_dir / "spc_adsr_tbl.bin").write_bytes(adsr_tbl)
    print(
        f"Generated 29 BRR instruments: {len(brr_blob):,} B "
        f"(ARAM ${ARAM_BRR_BASE:04X}..${ARAM_BRR_BASE + len(brr_blob) - 1:04X}, min SNR={min_snr:.1f} dB)"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parent.parent / "out"))
    args = ap.parse_args()
    build_bank(Path(args.out_dir))


if __name__ == "__main__":
    main()
