#!/usr/bin/env python3
"""Studio-grade 126.0 BPM Analog-Electro + Tactile Hardware Foley Soundtrack Engine (v9) for Anachronistic Computing.

Aesthetic: Sleek, wide, sidechained Daft Punk (TRON) / Kavinsky / Teenage Engineering analog-electro score
fused with 100% authentic emulated SNES S-DSP & Dreamcast VMU LC8670 diegetic audio + frame-locked tactile
retro-silicon hardware foley — zero cartoon swooshes, zero cheesy MIDI!

Generates:
  1. video/data/vmu_lm_audio.wav       (bars 18.5-21.0, synced to vmu_xray.npz + upvote @ +4.04s / b20.62)
  2. video/data/vmu_cats_audio.wav     (bars 21.0-22.0, 24 ascending LC8670 tile ticks + chime @ b21.66)
  3. video/data/vmu_bytebeat_riser.wav (bars 22.0-23.5, codegen 22.0-22.46 + live Bytebeat sweep @ b22.50!)
  4. video/out/soundtrack_v9.wav       (48000 Hz stereo, exact 53.333333 s = 28.0 bars @ 126.0 BPM, -14 LUFS)

NEVER overwrites soundtrack_v5.wav or soundtrack_v6.wav.

Run via:
  uv run --offline -p 3.11 --with numpy --with scipy video/audio_engine.py
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy import signal

# ---------------------------------------------------------------------------
# Master Contract (#514 / #527 / #550)
# ---------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[1]
VIDEO_DIR = REPO / "video"
DATA_DIR = VIDEO_DIR / "data"
OUT_DIR = VIDEO_DIR / "out"
SNES_TAKE1_WAV = VIDEO_DIR / "clips" / "music" / "take1" / "audio.wav"

SR = 48000
BPM = 126.0
BEAT = 60.0 / BPM                   # 0.47619047619047616 s
BAR = 4.0 * BEAT                    # 1.9047619047619047 s
STEP16 = BEAT / 4.0                 # 0.11904761904761904 s
TOTAL_BARS = 28.0
TOTAL_S = TOTAL_BARS * BAR          # 53.333333333333336 s
TOTAL_N = int(round(TOTAL_S * SR))  # 2,560,000 samples exact


def bar_to_s(b: float) -> float:
    return b * BAR


def bar_to_idx(b: float) -> int:
    return int(round(b * BAR * SR))


def sec_to_idx(s: float) -> int:
    return int(round(s * SR))


def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def write_wav_stereo(path: Path, stereo: np.ndarray, sr: int = SR) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    x = np.asarray(stereo, dtype=np.float64)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    x = np.clip(x, -1.0, 1.0)
    pcm = np.round(x * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def read_wav_stereo(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as wf:
        ch, sr, n = wf.getnchannels(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(n)
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    if ch == 1:
        x = np.stack([x, x], axis=1)
    else:
        x = x.reshape(-1, ch)[:, :2]
    return sr, x


def mix_add(buf: np.ndarray, sig: np.ndarray, start_idx: int, gain_l: float = 1.0, gain_r: float = 1.0) -> None:
    n_buf = len(buf)
    if sig.ndim == 1:
        sig_l = sig * gain_l
        sig_r = sig * gain_r
    else:
        sig_l = sig[:, 0] * gain_l
        sig_r = sig[:, 1] * gain_r
    n_sig = len(sig_l)
    s0 = max(0, start_idx)
    e0 = min(n_buf, start_idx + n_sig)
    if e0 <= s0:
        return
    a = s0 - start_idx
    b = a + (e0 - s0)
    buf[s0:e0, 0] += sig_l[a:b]
    buf[s0:e0, 1] += sig_r[a:b]


def pan_gains(pan: float) -> tuple[float, float]:
    angle = (np.clip(pan, -1.0, 1.0) + 1.0) * 0.25 * math.pi
    return math.cos(angle), math.sin(angle)


# ---------------------------------------------------------------------------
# DSP Core: Anti-Aliased PolyBLEP, Resonant Ladder/Biquad Sweeps, EQ, Reverb, Delay
# ---------------------------------------------------------------------------
def _polyblep(t: np.ndarray, dt: np.ndarray | float) -> np.ndarray:
    out = np.zeros_like(t)
    m1 = t < dt
    if np.any(m1):
        x = t[m1] / (dt[m1] if isinstance(dt, np.ndarray) else dt)
        out[m1] = x + x - x * x - 1.0
    m2 = t > (1.0 - dt)
    if np.any(m2):
        x = (t[m2] - 1.0) / (dt[m2] if isinstance(dt, np.ndarray) else dt)
        out[m2] = x * x + x + x + 1.0
    return out


def polyblep_saw(freq: np.ndarray | float, n: int, phase0: float = 0.0) -> np.ndarray:
    if np.isscalar(freq):
        dt = float(freq) / SR
        t = (phase0 + np.arange(n, dtype=np.float64) * dt) % 1.0
    else:
        dt = np.asarray(freq, dtype=np.float64) / SR
        t = (phase0 + np.cumsum(dt)) % 1.0
    return 2.0 * t - 1.0 - _polyblep(t, dt)


def polyblep_pulse(freq: np.ndarray | float, n: int, pw: float = 0.5, phase0: float = 0.0) -> np.ndarray:
    if np.isscalar(freq):
        dt = float(freq) / SR
        t = (phase0 + np.arange(n, dtype=np.float64) * dt) % 1.0
    else:
        dt = np.asarray(freq, dtype=np.float64) / SR
        t = (phase0 + np.cumsum(dt)) % 1.0
    y = np.where(t < pw, 1.0, -1.0)
    y += _polyblep(t, dt)
    y -= _polyblep((t - pw) % 1.0, dt)
    return y


def _biquad_lpf_sos(fc: float, q: float = 0.8) -> np.ndarray:
    fc = max(25.0, min(SR * 0.44, float(fc)))
    w0 = 2.0 * math.pi * fc / SR
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2.0 * max(0.3, q))
    b0 = (1.0 - cw) * 0.5
    b1 = 1.0 - cw
    b2 = (1.0 - cw) * 0.5
    a0 = 1.0 + alpha
    a1 = -2.0 * cw
    a2 = 1.0 - alpha
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


def _biquad_bpf_sos(fc: float, q: float = 1.2) -> np.ndarray:
    fc = max(40.0, min(SR * 0.44, float(fc)))
    w0 = 2.0 * math.pi * fc / SR
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2.0 * max(0.3, q))
    b0, b1, b2 = alpha, 0.0, -alpha
    a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


def _biquad_peaking_sos(fc: float, gain_db: float, q: float = 1.1) -> np.ndarray:
    """Parametric peaking EQ biquad for surgical spectral sculpting."""
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(25.0, min(SR * 0.44, fc)) / SR
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2.0 * max(0.25, q))
    b0 = 1.0 + alpha * A
    b1 = -2.0 * cw
    b2 = 1.0 - alpha * A
    a0 = 1.0 + alpha / A
    a1 = -2.0 * cw
    a2 = 1.0 - alpha / A
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


def peaking_eq(x: np.ndarray, fc: float, gain_db: float, q: float = 1.1) -> np.ndarray:
    sos = _biquad_peaking_sos(fc, gain_db, q)
    if x.ndim == 1:
        return signal.sosfilt(sos, x)
    return np.stack([signal.sosfilt(sos, x[:, 0]), signal.sosfilt(sos, x[:, 1])], axis=1)


def filter_lpf_env(x: np.ndarray, fc_curve: np.ndarray, q: float = 0.9, stages: int = 2, block: int = 48) -> np.ndarray:
    y = np.asarray(x, dtype=np.float64).copy()
    n = len(y)
    for _ in range(stages):
        out = np.empty(n, dtype=np.float64)
        zi = np.zeros((1, 2), dtype=np.float64)
        for i in range(0, n, block):
            j = min(n, i + block)
            fc = float(fc_curve[min(i + (j - i) // 2, len(fc_curve) - 1)])
            sos = _biquad_lpf_sos(fc, q=q)
            out[i:j], zi = signal.sosfilt(sos, y[i:j], zi=zi)
        y = out
    return y


def filter_bpf_env(x: np.ndarray, fc_curve: np.ndarray, q: float = 1.4, block: int = 64) -> np.ndarray:
    n = len(x)
    out = np.empty(n, dtype=np.float64)
    zi = np.zeros((1, 2), dtype=np.float64)
    for i in range(0, n, block):
        j = min(n, i + block)
        fc = float(fc_curve[min(i + (j - i) // 2, len(fc_curve) - 1)])
        sos = _biquad_bpf_sos(fc, q=q)
        out[i:j], zi = signal.sosfilt(sos, x[i:j], zi=zi)
    return out


def butter_filter(x: np.ndarray, kind: str, cutoff: float | tuple[float, float], order: int = 4) -> np.ndarray:
    sos = signal.butter(order, cutoff, btype=kind, fs=SR, output="sos")
    if x.ndim == 1:
        return signal.sosfilt(sos, x)
    return np.stack([signal.sosfilt(sos, x[:, 0]), signal.sosfilt(sos, x[:, 1])], axis=1)


def make_plate_ir(rt60: float = 1.35, predelay_ms: float = 16.0, seed: int = 1990) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(SR * (rt60 * 1.15 + predelay_ms / 1000.0))
    ir = np.zeros((n, 2), dtype=np.float64)
    pd = int(SR * predelay_ms / 1000.0)
    t = np.arange(n - pd, dtype=np.float64) / SR
    env_lo = np.exp(-6.91 * t / rt60)
    env_hi = np.exp(-6.91 * t / (rt60 * 0.44))
    for ch in range(2):
        n_lo = butter_filter(rng.standard_normal(len(t)), "band", (200.0, 2400.0), order=2)
        n_hi = butter_filter(rng.standard_normal(len(t)), "band", (2400.0, 8800.0), order=2)
        bloom = np.minimum(1.0, t / 0.022)
        ir[pd:, ch] = (n_lo * env_lo * 0.80 + n_hi * env_hi * 0.34) * bloom
    rms = math.sqrt(float(np.sum(ir ** 2)) / 2.0) + 1e-12
    return (ir / rms) * 0.68


def apply_plate_reverb(send_stereo: np.ndarray, rt60: float = 1.35, predelay_ms: float = 16.0) -> np.ndarray:
    ir = make_plate_ir(rt60=rt60, predelay_ms=predelay_ms)
    n = len(send_stereo)
    out = np.zeros((n, 2), dtype=np.float64)
    out[:, 0] = signal.fftconvolve(send_stereo[:, 0], ir[:, 0], mode="full")[:n]
    out[:, 1] = signal.fftconvolve(send_stereo[:, 1], ir[:, 1], mode="full")[:n]
    return butter_filter(out, "high", 240.0, order=2)


def apply_pingpong_delay(send_stereo: np.ndarray, delay_s: float, feedback: float = 0.36, taps: int = 6) -> np.ndarray:
    n = len(send_stereo)
    d = int(round(delay_s * SR))
    mono_in = 0.5 * (send_stereo[:, 0] + send_stereo[:, 1])
    tap_sig = butter_filter(mono_in, "band", (380.0, 3600.0), order=2)
    out = np.zeros((n, 2), dtype=np.float64)
    g = 1.0
    for k in range(1, taps + 1):
        g *= feedback
        off = k * d
        if off >= n:
            break
        if k >= 2:
            tap_sig = butter_filter(tap_sig, "low", max(1100.0, 3600.0 * (0.76 ** k)), order=2)
        ch = (k - 1) % 2
        other = 1 - ch
        out[off:, ch] += tap_sig[: n - off] * g * 0.88
        out[off:, other] += tap_sig[: n - off] * g * 0.24
    return out


def parallel_drum_glue(drum_bus: np.ndarray) -> np.ndarray:
    """Warm New-York parallel compression bus for unmistakable studio drum punch."""
    # Focus punch on 65 Hz - 9 kHz
    focused = butter_filter(drum_bus, "band", (65.0, 9500.0), order=2)
    # Fast RMS-like envelope follower for punchy squash
    abs_sig = np.max(np.abs(focused), axis=1)
    # 3 ms attack / 65 ms release envelope via fast IIR
    env = signal.lfilter([0.04], [1.0, -0.96], abs_sig)
    # Smooth soft-knee compression curve (threshold 0.14, ~4.5:1 ratio)
    thr = 0.14
    gain = np.where(env > thr, (thr / (env + 1e-9)) ** 0.72, 1.0)
    compressed = np.tanh(focused * gain[:, None] * 2.15) / math.tanh(2.15)
    return compressed


# ---------------------------------------------------------------------------
# 1. Authentic Dreamcast VMU Hardware Audio Extraction (Frame-Locked LC8670!)
# ---------------------------------------------------------------------------
def t1lr_to_hz(t1lr: int) -> float:
    period = max(8, 256 - (int(t1lr) & 0xFF))
    return max(360.0, min(4400.0, 100000.0 / period))


def ceramic_piezo_blip(freq_hz: float, dur_s: float = 0.030, amp: float = 0.72) -> np.ndarray:
    n = max(16, int(round(dur_s * SR)))
    sq = polyblep_pulse(freq_hz, n, pw=0.5)
    bp_fc = min(2800.0, max(620.0, freq_hz * 1.12))
    y = signal.sosfilt(_biquad_bpf_sos(bp_fc, q=1.15), sq)
    y = butter_filter(y, "band", (600.0, 2800.0), order=2)
    t = np.arange(n, dtype=np.float64) / SR
    atk = np.minimum(1.0, t / 0.0025)
    rel = np.minimum(1.0, (dur_s - t) / 0.005)
    dec = np.exp(-t * 18.0)
    y = y * atk * np.maximum(0.0, rel) * (0.35 + 0.65 * dec)
    pk = float(np.max(np.abs(y))) + 1e-12
    return (y / pk) * amp


def _load_vmu_emu(project_dir: Path):
    rom_dir = str(project_dir / "rom")
    for k in list(sys.modules.keys()):
        if k == "vmu_emu":
            del sys.modules[k]
    if rom_dir in sys.path:
        sys.path.remove(rom_dir)
    sys.path.insert(0, rom_dir)
    import vmu_emu  # type: ignore
    return vmu_emu


def generate_vmu_assets() -> dict[str, Path]:
    """Capture & render all 3 authentic LC8670 Timer-1 piezo streams (1:1 compatible with explainers.py)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # ---- A. vmu_lm_audio.wav (bars 18.5-21.0 = 4.7619 s) ----
    ssm_mod = _load_vmu_emu(REPO / "vmu/smol-language-model")
    rom_ssm = (REPO / "vmu/smol-language-model" / "rom" / "out" / "vmu_ssm.vms").read_bytes()
    emu1 = ssm_mod.VMUEmulator(rom_ssm)
    emu1.run(500_000)
    boot_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    r = emu1.state.ram[0]
    r[0x5E], r[0x5F], r[0x60], r[0x61], r[0x68] = 0xFE, 0xCA, 4, 1, 0
    emu1.set_buttons(ssm_mod.BTN_A)
    emu1.run(200_000_000)
    emu1.set_buttons(0)
    emu1.run(2000)
    gen_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    emu1.set_buttons(ssm_mod.BTN_UP)
    emu1.run(500_000)
    emu1.set_buttons(0)
    up_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]

    dur_lm = 2.5 * BAR
    buf_lm = np.zeros((int(round(dur_lm * SR)), 2), dtype=np.float64)
    for idx, t1lr in enumerate(boot_t1lr[:2]):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.042, amp=0.76)
        gl, gr = pan_gains(-0.18 if idx == 0 else 0.18)
        mix_add(buf_lm, blip, int((0.02 + idx * 0.065) * SR), gl, gr)
    tok_ticks = gen_t1lr[:-2] if len(gen_t1lr) > 2 else gen_t1lr
    n_tok = len(tok_ticks)
    for i, t1lr in enumerate(tok_ticks):
        ts = 0.43 + (i / max(1, n_tok)) * 3.53
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.028, amp=0.60)
        pan = -0.18 + 0.36 * (i / max(1, n_tok - 1))
        gl, gr = pan_gains(pan)
        mix_add(buf_lm, blip, int(ts * SR), gl, gr)
    # EXACT +4.04 s (bar 20.62, frame 243/286): Real 2-note VMU Upvote Chirp (+64 -> +65)!
    for idx, t1lr in enumerate(up_t1lr[:2]):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.058, amp=0.95)
        gl, gr = pan_gains(-0.14 if idx == 0 else 0.14)
        mix_add(buf_lm, blip, int((4.04 + idx * 0.082) * SR), gl, gr)

    p_lm = DATA_DIR / "vmu_lm_audio.wav"
    write_wav_stereo(p_lm, buf_lm * 0.85)
    paths["vmu_lm"] = p_lm

    # ---- B. vmu_cats_audio.wav (bars 21.0-22.0 = 1.9048 s) ----
    cat_mod = _load_vmu_emu(REPO / "vmu/image-gen")
    rom_cat = (REPO / "vmu/image-gen" / "rom" / "out" / "vmu_cats.vms").read_bytes()
    emu2 = cat_mod.VMUEmulator(rom_cat)
    emu2.run(500_000)
    emu2.state.buzz_count = 0
    emu2.set_buttons(cat_mod.BTN_A)
    emu2.run(200_000_000)
    cat_t1lr = [ev["t1lr"] for ev in emu2.buzz_events() if ev["on"]]
    tile_ticks = cat_t1lr[:24]
    cat_chime = cat_t1lr[24:26]

    dur_cats = 1.0 * BAR
    buf_cats = np.zeros((int(round(dur_cats * SR)), 2), dtype=np.float64)
    sweep_dur = 0.63 * BAR
    for i, t1lr in enumerate(tile_ticks):
        ts = 0.015 + (i / max(1, len(tile_ticks))) * sweep_dur
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.026, amp=0.60 + 0.01 * i)
        col = i % 6
        gl, gr = pan_gains(-0.38 + 0.76 * (col / 5.0))
        mix_add(buf_cats, blip, int(ts * SR), gl, gr)
    for idx, t1lr in enumerate(cat_chime):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.055, amp=0.90)
        gl, gr = pan_gains(-0.15 if idx == 0 else 0.15)
        mix_add(buf_cats, blip, int((0.66 * BAR + idx * 0.078) * SR), gl, gr)

    p_cats = DATA_DIR / "vmu_cats_audio.wav"
    write_wav_stereo(p_cats, buf_cats * 0.85)
    paths["vmu_cats"] = p_cats

    # ---- C. vmu_bytebeat_riser.wav (bars 22.0-23.5 = 2.8571 s) ----
    bb_mod = _load_vmu_emu(REPO / "vmu/code-gen")
    rom_bb = (REPO / "vmu/code-gen" / "rom" / "out" / "vmu_bytecode.vms").read_bytes()
    emu3 = bb_mod.VMUEmulator(rom_bb)
    emu3.run(500_000)
    emu3.set_buttons(bb_mod.BTN_A)
    emu3.run(80_000)
    emu3.set_buttons(0)
    emu3.state.buzz_count = 0
    emu3.run(37_000_000)
    n_ev = min(emu3.state.buzz_count, bb_mod.MAX_BUZZ_EVENTS)
    raw_evs = [
        (emu3.state.buzz_events[i].cycle, emu3.state.buzz_events[i].on, emu3.state.buzz_events[i].t1lr)
        for i in range(n_ev)
        if emu3.state.buzz_events[i].on
    ]
    dedup: list[tuple[int, int]] = []
    for cyc, _, t1lr in raw_evs:
        if not dedup or cyc - dedup[-1][0] > 1000:
            dedup.append((cyc, int(t1lr)))

    live_start = next((i for i, (_, t) in enumerate(dedup) if t <= 0x70), max(0, len(dedup) - 24))
    codegen_t1lrs = [t for _, t in dedup[: max(0, live_start - 2)]]
    bb_chime = [t for _, t in dedup[max(0, live_start - 2) : live_start]]
    if len(bb_chime) < 2:
        bb_chime = [0xA0, 0xC0]
    live_t1lrs = [t for _, t in dedup[live_start:]]
    peak_i = int(np.argmax([t1lr_to_hz(t) for t in live_t1lrs[:24]])) if live_t1lrs else 0
    upward_arc = live_t1lrs[: peak_i + 1]
    high_tail = [t for t in live_t1lrs[max(0, peak_i - 4) : peak_i + 1]]

    dur_bb = 1.5 * BAR
    n_bb = int(round(dur_bb * SR))
    buf_bb = np.zeros((n_bb, 2), dtype=np.float64)

    for i in range(7):
        t1lr = codegen_t1lrs[i % max(1, len(codegen_t1lrs))] if codegen_t1lrs else 0xB8
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.028, amp=0.68)
        gl, gr = pan_gains(-0.28 + 0.56 * (i / 6.0))
        mix_add(buf_bb, blip, int(round((0.02 + i * 0.112) * SR)), gl, gr)

    for idx, t1lr in enumerate(bb_chime[:2]):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.040, amp=0.82)
        gl, gr = pan_gains(-0.15 if idx == 0 else 0.15)
        mix_add(buf_bb, blip, int(round((0.43 * BAR + idx * 0.055) * SR)), gl, gr)

    riser_seq: list[float] = []
    for k in range(12):
        idx = min(len(upward_arc) - 1, int(round(k * (len(upward_arc) - 1) / 11.0)))
        riser_seq.append(t1lr_to_hz(upward_arc[idx]))
    top_hz = [t1lr_to_hz(t) for t in (high_tail if high_tail else [0xBE, 0xC3, 0xC7, 0xCA])]
    peak_hz = max(top_hz)
    riser_seq.extend([top_hz[-2], peak_hz, peak_hz * 1.06, peak_hz * 1.122])

    start_bb = int(round(0.5 * BAR * SR))  # EXACT bar 22.50!
    n_cont = n_bb - start_bb
    freq_arr = np.empty(n_cont, dtype=np.float64)
    amp_arr = np.empty(n_cont, dtype=np.float64)
    step_samples = n_cont / len(riser_seq)
    for s_idx, hz in enumerate(riser_seq):
        i0 = int(round(s_idx * step_samples))
        i1 = int(round((s_idx + 1) * step_samples))
        freq_arr[i0:i1] = hz
        frac = s_idx / max(1, len(riser_seq) - 1)
        loc_t = np.linspace(0.0, 1.0, max(1, i1 - i0))
        gate = np.minimum(1.0, loc_t / 0.05) * (0.76 + 0.24 * np.exp(-loc_t * 3.8))
        if s_idx >= 12:
            gate *= 0.62 + 0.38 * np.where((loc_t * 2.0) % 1.0 < 0.72, 1.0, 0.20)
        amp_arr[i0:i1] = gate * (0.52 + 0.48 * frac)

    alpha_g = 1.0 - math.exp(-1.0 / (0.004 * SR))
    freq_sm = signal.lfilter([alpha_g], [1.0, -(1.0 - alpha_g)], freq_arr, zi=[freq_arr[0] * (1.0 - alpha_g)])[0]
    sq_l = polyblep_pulse(freq_sm, n_cont, pw=0.50) * amp_arr
    detune_mask = np.clip((np.arange(n_cont) / SR - 0.92) / 0.25, 0.0, 1.0)
    sq_r = polyblep_pulse(freq_sm * (1.0 + 0.005 * detune_mask), n_cont, pw=0.47) * amp_arr
    bp_l = butter_filter(sq_l, "band", (540.0, 3200.0), order=2)
    bp_r = butter_filter(sq_r, "band", (540.0, 3200.0), order=2)
    f_end = int(0.012 * SR)
    bp_l[-f_end:] *= np.linspace(1.0, 0.0, f_end)
    bp_r[-f_end:] *= np.linspace(1.0, 0.0, f_end)
    pk_bb = max(float(np.max(np.abs(bp_l))), float(np.max(np.abs(bp_r))), 1e-12)
    buf_bb[start_bb:, 0] += (bp_l / pk_bb) * 0.88
    buf_bb[start_bb:, 1] += (bp_r / pk_bb) * 0.88

    p_bb = DATA_DIR / "vmu_bytebeat_riser.wav"
    write_wav_stereo(p_bb, buf_bb)
    paths["vmu_bytebeat"] = p_bb

    return paths


# ---------------------------------------------------------------------------
# 2. Studio Analog-Electro Drum Kit & Synth Instruments
# ---------------------------------------------------------------------------
def synth_kick_v6(dur_s: float = 0.28, punch: float = 1.0) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = 44.0 + 124.0 * np.exp(-t / 0.016) + 8.0 * np.exp(-t / 0.065)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    env = (1.0 - np.exp(-t / 0.0010)) * np.exp(-t / 0.095)
    body = np.sin(ph) * env
    knock = np.sin(2.0 * math.pi * 112.0 * t) * np.exp(-t / 0.019) * 0.36
    sub_drv = np.tanh((body + knock) * 1.48) / math.tanh(1.48)
    rng = np.random.default_rng(106)
    clk_n = butter_filter(rng.standard_normal(n), "band", (1800.0, 6800.0), order=2)
    clk = (clk_n * 0.98 + np.sin(2.0 * math.pi * 2450.0 * t) * 0.28) * np.exp(-t / 0.0038) * 0.50 * punch
    y = butter_filter(sub_drv + clk, "high", 28.0, order=2)
    y[-128:] *= np.linspace(1.0, 0.0, 128)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_snare_v6(dur_s: float = 0.28, gated_room: bool = True, seed: int = 206) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)

    f = 158.0 + 72.0 * np.exp(-t / 0.014)
    shell = np.sin(2.0 * math.pi * np.cumsum(f) / SR) * np.exp(-t / 0.056) * 0.84
    shell = np.tanh(shell * 1.55) / math.tanh(1.55)

    wl = butter_filter(rng.standard_normal(n), "band", (2200.0, 13800.0), order=2)
    wr = butter_filter(rng.standard_normal(n), "band", (2200.0, 13800.0), order=2)
    w_env = (1.0 - np.exp(-t / 0.0008)) * np.exp(-t / 0.068)
    wires = np.stack([wl * w_env, wr * w_env], axis=1) * 0.82

    clap = np.zeros((n, 2), dtype=np.float64)
    for k, (ms, pan, g) in enumerate([(0.0, -0.68, 0.52), (8.0, 0.68, 0.58), (16.0, -0.35, 0.64), (24.0, 0.25, 0.88)]):
        off = int(round(ms * 0.001 * SR))
        ln = n - off
        tt = np.arange(ln, dtype=np.float64) / SR
        cn = butter_filter(rng.standard_normal(ln), "band", (950.0, 5800.0), order=2)
        ce = np.exp(-tt / (0.016 if k < 3 else 0.062))
        gl, gr = pan_gains(pan)
        clap[off:, 0] += cn * ce * g * gl
        clap[off:, 1] += cn * ce * g * gr

    out = np.zeros((n, 2), dtype=np.float64)
    out[:, 0] = shell + wires[:, 0] + clap[:, 0] * 0.85
    out[:, 1] = shell + wires[:, 1] + clap[:, 1] * 0.85

    if gated_room:
        rm_l = butter_filter(rng.standard_normal(n), "band", (380.0, 6800.0), order=2)
        rm_r = butter_filter(rng.standard_normal(n), "band", (380.0, 6800.0), order=2)
        rm_env = np.minimum(1.0, t / 0.010) * np.where(
            t < 0.135, np.exp(-t / 0.35), np.exp(-0.135 / 0.35) * np.exp(-(t - 0.135) / 0.024)
        )
        out[:, 0] += rm_l * rm_env * 0.42
        out[:, 1] += rm_r * rm_env * 0.42

    out[-192:] *= np.linspace(1.0, 0.0, 192)[:, None]
    return out / (np.max(np.abs(out)) + 1e-12)


def synth_hat(open_hat: bool = False, seed: int = 306) -> np.ndarray:
    dur_s = 0.24 if open_hat else 0.048
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    metal = np.zeros(n, dtype=np.float64)
    for hz in (205.3, 304.4, 369.6, 522.7, 540.0, 800.0):
        metal += np.sign(np.sin(2.0 * math.pi * hz * 6.2 * t + rng.uniform(0, 6.28)))
    raw = (metal / 6.0) * 0.36 + rng.standard_normal(n) * 0.64
    y = butter_filter(raw, "band", (6800.0, 16000.0), order=3)
    tau = 0.082 if open_hat else 0.014
    env = (1.0 - np.exp(-t / 0.0007)) * np.exp(-t / tau)
    y = y * env
    y[-64:] *= np.linspace(1.0, 0.0, 64)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_perc_tick(pitch_hz: float = 1280.0, seed: int = 406) -> np.ndarray:
    n = int(round(0.032 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    mod = np.sin(2.0 * math.pi * pitch_hz * 2.41 * t) * np.exp(-t / 0.004) * 2.6
    tone = np.sin(2.0 * math.pi * pitch_hz * t + mod) * np.exp(-t / 0.007)
    snap = butter_filter(rng.standard_normal(n), "band", (2400.0, 7200.0), order=2) * np.exp(-t / 0.003) * 0.40
    y = tone + snap
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_tom(f0: float = 155.0, f1: float = 76.0, dur_s: float = 0.22) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = f1 + (f0 - f1) * np.exp(-t / 0.026)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    y = np.tanh((np.sin(ph) + 0.22 * np.sin(2 * ph)) * 1.45) * np.exp(-t / 0.078)
    y[-96:] *= np.linspace(1.0, 0.0, 96)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_crash(dur_s: float = 1.55, seed: int = 506) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    out = np.zeros((n, 2), dtype=np.float64)
    env = (1.0 - np.exp(-t / 0.006)) * np.exp(-t / 0.48)
    for ch in range(2):
        wn = butter_filter(rng.standard_normal(n), "band", (4200.0, 15800.0), order=3)
        shim = sum(np.sin(2.0 * math.pi * (f + ch * 11.0) * t) for f in (3120, 4680, 6510, 8920)) * 0.035
        out[:, ch] = (wn * 0.92 + shim) * env
    out[-512:] *= np.linspace(1.0, 0.0, 512)[:, None]
    return out / (np.max(np.abs(out)) + 1e-12)


def synth_sub_drop(dur_s: float = 0.78, f_start: float = 94.0, f_end: float = 36.0) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = f_end + (f_start - f_end) * np.exp(-t / 0.14)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    env = (1.0 - np.exp(-t / 0.004)) * np.exp(-t / 0.30)
    y = np.tanh(np.sin(ph) * 1.32) * env
    y[-256:] *= np.linspace(1.0, 0.0, 256)
    return butter_filter(y, "high", 28.0, order=2)


def synth_noise_riser(dur_s: float, f0: float = 420.0, f1: float = 8800.0, seed: int = 606) -> np.ndarray:
    n = int(round(dur_s * SR))
    t = np.linspace(0.0, 1.0, n)
    rng = np.random.default_rng(seed)
    fc = f0 * ((f1 / f0) ** (t ** 1.35))
    env = (t ** 1.65) * np.minimum(1.0, (1.0 - t) / 0.025)
    out = np.zeros((n, 2), dtype=np.float64)
    for ch in range(2):
        out[:, ch] = filter_bpf_env(rng.standard_normal(n), fc * (1.0 + 0.03 * (ch - 0.5)), q=2.1) * env
    return out / (np.max(np.abs(out)) + 1e-12)


def synth_moog_bass(midi: float, dur_s: float, accent: float = 0.75, sub_only: bool = False, mid_growl: float = 1.0) -> np.ndarray:
    """Heavy rolling Moog/Juno analog saw bass with optional extra 250-900 Hz growl for mobile translation."""
    n = int(round((dur_s + 0.038) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)

    atk = np.minimum(1.0, t / 0.0025)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.016))
    amp_env = atk * rel
    amp_env[-64:] *= np.linspace(1.0, 0.0, 64)

    sub = np.sin(2.0 * math.pi * hz * t) * amp_env
    if sub_only:
        return np.stack([sub, sub], axis=1) * 0.72

    hz_saw = hz if midi >= 41 else hz * 2.0
    s_l = (
        0.45 * polyblep_saw(hz_saw * 0.9955, n, phase0=0.11)
        + 0.35 * polyblep_saw(hz_saw, n, phase0=0.37)
        + 0.20 * polyblep_pulse(hz_saw * 0.5, n, pw=0.45, phase0=0.05)
    )
    s_r = (
        0.45 * polyblep_saw(hz_saw * 1.0045, n, phase0=0.59)
        + 0.35 * polyblep_saw(hz_saw, n, phase0=0.37)
        + 0.20 * polyblep_pulse(hz_saw * 0.5, n, pw=0.45, phase0=0.05)
    )

    fc_peak = (720.0 + 1850.0 * accent) * (0.95 + 0.15 * mid_growl)
    fc_base = (175.0 + 150.0 * accent) * (0.92 + 0.14 * mid_growl)
    fc_curve = fc_base + (fc_peak - fc_base) * np.exp(-t / 0.072)
    fl = filter_lpf_env(s_l, fc_curve, q=1.24, stages=2)
    fr = filter_lpf_env(s_r, fc_curve, q=1.24, stages=2)

    drv = 1.85 * mid_growl
    fl = np.tanh(fl * drv + 0.08) * amp_env * 0.78
    fr = np.tanh(fr * drv + 0.08) * amp_env * 0.78
    fl -= np.mean(fl)
    fr -= np.mean(fr)

    if mid_growl > 1.02:
        # Subtle +1.8 dB mid-growl (300-900 Hz) so Cold Open bass punches HUGE on iPhone speakers!
        g_l = butter_filter(fl, "band", (260.0, 950.0), order=2)
        g_r = butter_filter(fr, "band", (260.0, 950.0), order=2)
        fl = fl + g_l * 0.24
        fr = fr + g_r * 0.24

    return np.stack([sub * 0.29 + fl, sub * 0.29 + fr], axis=1)


def synth_supersaw_chord(
    midis: Sequence[float],
    dur_s: float,
    mode: str = "stab",
    bright: float = 1.0,
    seed: int = 700,
) -> np.ndarray:
    rel_s = 0.32 if mode == "stab" else 0.50
    n = int(round((dur_s + rel_s) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)

    acc = np.zeros((n, 2), dtype=np.float64)
    detunes = (-17.0, -10.5, -4.5, 0.0, 4.5, 10.5, 17.0)
    pans = (-0.92, -0.62, -0.28, 0.0, 0.28, 0.62, 0.92)
    weights = (0.58, 0.74, 0.88, 1.00, 0.88, 0.74, 0.58)
    for m in midis:
        base_hz = midi_to_hz(m)
        for dc, pan, w in zip(detunes, pans, weights):
            hz = base_hz * (2.0 ** (dc / 1200.0))
            v = polyblep_saw(hz, n, phase0=float(rng.uniform(0.0, 1.0))) * w
            gl, gr = pan_gains(pan)
            acc[:, 0] += v * gl
            acc[:, 1] += v * gr
    acc /= max(1.0, len(midis) * 3.2)

    if mode == "stab":
        fc = (360.0 + 320.0 * bright) + (2100.0 * bright) * np.exp(-t / 0.14)
        atk = np.minimum(1.0, t / 0.006)
        dec = 0.42 + 0.58 * np.exp(-t / 0.24)
        rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.10))
    elif mode == "climax":
        fc = (950.0 + 750.0 * bright) + (2600.0 * bright) * np.exp(-t / 0.22)
        atk = np.minimum(1.0, t / 0.008)
        dec = 0.72 + 0.28 * np.exp(-t / 0.35)
        rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.16))
    else:
        fc = (340.0 + 240.0 * bright) + (1400.0 * bright) * (1.0 - np.exp(-t / 0.42))
        atk = np.minimum(1.0, t / 0.12)
        dec = np.ones_like(t)
        rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.20))

    env = atk * dec * rel
    env[-128:] *= np.linspace(1.0, 0.0, 128)
    out = np.zeros((n, 2), dtype=np.float64)
    out[:, 0] = filter_lpf_env(acc[:, 0], fc, q=0.80, stages=2) * env
    out[:, 1] = filter_lpf_env(acc[:, 1], fc, q=0.80, stages=2) * env
    return butter_filter(out, "high", 190.0, order=2)


def synth_rhodes_poly(midis: Sequence[float], dur_s: float, bright: float = 1.0, seed: int = 800) -> np.ndarray:
    rel_s = 0.32
    n = int(round((dur_s + rel_s) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    acc = np.zeros((n, 2), dtype=np.float64)

    for idx, m in enumerate(midis):
        hz = midi_to_hz(m)
        ph = 2.0 * math.pi * hz * t + rng.uniform(0, 0.2)
        tine_idx = 1.35 * bright * np.exp(-t / 0.042)
        voice = (
            np.sin(ph + tine_idx * np.sin(2.0 * ph)) * 0.72
            + np.sin(2.0 * ph) * 0.18 * np.exp(-t / 0.11)
            + np.sin(3.0 * ph) * 0.06 * np.exp(-t / 0.05)
        )
        pan_base = -0.55 + 1.10 * (idx / max(1, len(midis) - 1))
        trem_l = 1.0 + 0.14 * np.sin(2.0 * math.pi * 4.2 * t)
        trem_r = 1.0 - 0.14 * np.sin(2.0 * math.pi * 4.2 * t)
        gl, gr = pan_gains(pan_base)
        acc[:, 0] += voice * gl * trem_l
        acc[:, 1] += voice * gr * trem_r

    acc /= max(1.0, len(midis) * 0.65)
    atk = np.minimum(1.0, t / 0.0035)
    dec = 0.34 + 0.66 * np.exp(-t / 0.24)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.11))
    env = atk * dec * rel
    env[-128:] *= np.linspace(1.0, 0.0, 128)
    out = acc * env[:, None]
    return butter_filter(out, "band", (220.0, 4400.0), order=2)


def synth_warm_analog_lead(
    midi: float,
    dur_s: float,
    bright: float = 1.0,
    glide_from: float | None = None,
    velvet_high: bool = False,
) -> np.ndarray:
    """Warm singing detuned analog saw lead (velvet_high=True for soaring TRON Finale counterpoint!)."""
    rel_s = 0.26 if velvet_high else 0.22
    n = int(round((dur_s + rel_s) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz_tgt = midi_to_hz(midi)
    if glide_from is not None:
        hz_src = midi_to_hz(glide_from)
        hz_curve = hz_tgt + (hz_src - hz_tgt) * np.exp(-t / (0.036 if velvet_high else 0.028))
    else:
        hz_curve = np.full(n, hz_tgt, dtype=np.float64)

    vib_depth = (0.0055 if velvet_high else 0.0045) * np.clip((t - 0.12) / 0.18, 0.0, 1.0)
    hz_vib = hz_curve * (1.0 + vib_depth * np.sin(2.0 * math.pi * 5.2 * t))

    s_l = (
        0.50 * polyblep_saw(hz_vib * 0.993, n, phase0=0.13)
        + 0.35 * polyblep_saw(hz_vib, n, phase0=0.41)
        + 0.34 * np.sin(2.0 * math.pi * np.cumsum(hz_vib) / SR)
    )
    s_r = (
        0.50 * polyblep_saw(hz_vib * 1.007, n, phase0=0.67)
        + 0.35 * polyblep_saw(hz_vib, n, phase0=0.41)
        + 0.34 * np.sin(2.0 * math.pi * np.cumsum(hz_vib) / SR)
    )

    if velvet_high:
        # Silky upper-octave analog string-lead envelope (warm 2.3 kHz ceiling -> ZERO shrillness!)
        fc_hi = 2400.0
        fc_lo = 1450.0
        atk = np.minimum(1.0, t / 0.028)
    else:
        fc_hi = 1850.0 + 750.0 * bright
        fc_lo = 1150.0 + 380.0 * bright
        atk = np.minimum(1.0, t / 0.012)

    fc = fc_lo + (fc_hi - fc_lo) * np.exp(-t / 0.16)
    dec = 0.74 + 0.26 * np.exp(-t / 0.25)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.095))
    env = atk * dec * rel
    env[-128:] *= np.linspace(1.0, 0.0, 128)

    out = np.zeros((n, 2), dtype=np.float64)
    out[:, 0] = filter_lpf_env(s_l, fc, q=0.90, stages=2) * env
    out[:, 1] = filter_lpf_env(s_r, fc, q=0.90, stages=2) * env
    return butter_filter(out, "high", 240.0, order=2)


def synth_warm_pluck(midi: float, dur_s: float = 0.16, pan: float = 0.0, bright: float = 0.9) -> np.ndarray:
    n = int(round((dur_s + 0.10) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    raw = 0.55 * polyblep_saw(hz * 0.996, n, phase0=0.17) + 0.45 * polyblep_saw(hz * 1.004, n, phase0=0.53)
    fc = 420.0 + (2200.0 * bright) * np.exp(-t / 0.055)
    y = filter_lpf_env(raw, fc, q=0.95, stages=2)
    env = np.minimum(1.0, t / 0.0025) * np.exp(-t / 0.085)
    env[-64:] *= np.linspace(1.0, 0.0, 64)
    y = butter_filter(y * env, "high", 280.0, order=2)
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


# ---------------------------------------------------------------------------
# 3. v9 Bespoke Tactile Hardware Foley Suite (100% Retro-Silicon, Zero Slop!)
# ---------------------------------------------------------------------------
def sfx_bayer_shatter() -> np.ndarray:
    """b0.50: Granular crystalline Bayer-splat scatter burst fanning wide L/R as Mario detonates!"""
    n = int(round(0.32 * SR))
    out = np.zeros((n, 2), dtype=np.float64)
    rng = np.random.default_rng(1532)
    # Tight crisp initial 140 Hz pop
    t0 = np.arange(int(0.045 * SR)) / SR
    pop = np.sin(2.0 * math.pi * (95.0 + 180.0 * np.exp(-t0 / 0.008)) * t0) * np.exp(-t0 / 0.014) * 0.60
    mix_add(out, pop, 0, 1.0, 1.0)
    # 28 crystalline Bayer-pixel scatter droplets fanning outward in stereo!
    for k in range(28):
        off = int((rng.exponential(0.058)) * SR)
        if off >= n - 256:
            continue
        gl_n = int(round(rng.uniform(0.006, 0.022) * SR))
        tt = np.arange(gl_n) / SR
        hz = rng.choice([1760.0, 2093.0, 2637.0, 3136.0, 3520.0, 4186.0, 5274.0]) * rng.uniform(0.98, 1.02)
        grain = (
            np.sin(2.0 * math.pi * hz * tt) * 0.65
            + butter_filter(rng.standard_normal(gl_n), "band", (2600.0, 10500.0), order=2) * 0.35
        ) * np.minimum(1.0, tt / 0.0012) * np.exp(-tt / 0.006)
        pan = float(rng.uniform(-0.92, 0.92))
        gl, gr = pan_gains(pan)
        amp = 0.24 * math.exp(-off / (0.14 * SR))
        mix_add(out, grain, off, gl * amp, gr * amp)
    pk = float(np.max(np.abs(out))) + 1e-12
    return out / pk


def sfx_morph_lock() -> np.ndarray:
    """b1.00: Quick reverse-envelope glassy A-minor shimmer imploding cleanly into Link!"""
    n = int(round(0.24 * SR))
    t = np.arange(n) / SR
    # Smooth rising reverse swell peaking at 140 ms then crisp lock decay
    env = np.where(t < 0.14, (t / 0.14) ** 2.2, np.exp(-(t - 0.14) / 0.032))
    out = np.zeros((n, 2), dtype=np.float64)
    for m, pan in [(69, -0.55), (76, 0.0), (81, 0.55), (88, -0.35)]:
        hz = midi_to_hz(m)
        s = np.sin(2.0 * math.pi * hz * t) * 0.65 + np.sin(2.0 * math.pi * hz * 2.0 * t) * 0.20
        gl, gr = pan_gains(pan)
        out[:, 0] += s * gl
        out[:, 1] += s * gr
    out *= env[:, None]
    out /= float(np.max(np.abs(out))) + 1e-12
    return out


def sfx_twin_lasers() -> np.ndarray:
    """b1.50: Two subtle Star-Fox-inspired retro FM laser zips panned L/R on Cold Open Boss."""
    n = int(round(0.48 * SR))
    out = np.zeros((n, 2), dtype=np.float64)
    for off_s, pan, f_hi in [(0.06, -0.45, 3100.0), (0.28, 0.45, 2850.0)]:
        ln = int(0.075 * SR)
        t = np.arange(ln) / SR
        f = 680.0 + (f_hi - 680.0) * np.exp(-t / 0.018)
        ph = 2.0 * math.pi * np.cumsum(f) / SR
        z = (np.sin(ph) * 0.65 + polyblep_pulse(f, ln, pw=0.30) * 0.35)
        z = butter_filter(z, "band", (900.0, 5200.0), order=2) * np.minimum(1.0, t / 0.002) * np.exp(-t / 0.022)
        gl, gr = pan_gains(pan)
        mix_add(out, z, int(off_s * SR), gl, gr)
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_optical_scan(dur_s: float = 1.486) -> np.ndarray:
    """b3.00-3.78: Ultra-clean pitchless optical brush sweep + 4 whisper pass ticks (zero out-of-key sine!)."""
    n = int(round(dur_s * SR))
    t = np.linspace(0.0, 1.0, n)
    rng = np.random.default_rng(3030)
    fc = 1400.0 * ((4800.0 / 1400.0) ** t)
    air = filter_bpf_env(rng.standard_normal(n), fc, q=2.6)
    env = np.minimum(1.0, t / 0.08) * np.minimum(1.0, (1.0 - t) / 0.08)
    raw = air * env * 0.42
    ang = ((t * 1.4 - 0.7) + 1.0) * 0.25 * math.pi
    out = np.stack([raw * np.cos(ang), raw * np.sin(ang)], axis=1)
    # 4 whisper-crisp optical pass ticks aligned to the 4 Bayer passes (01 FMULT -> 04 BAYER)
    for k in range(4):
        off = int(round((0.06 + k * 0.24) * dur_s * SR))
        tk = sfx_databus_tick(2600.0 + k * 240.0, pan=-0.45 + 0.30 * k, seed=3031 + k)
        mix_add(out, tk, off, 0.55, 0.55)
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_lens_detent() -> np.ndarray:
    """b3.78 (7.200 s): Crisp Leica-style optical loupe aperture detent click."""
    n = int(round(0.032 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(378)
    c1 = butter_filter(rng.standard_normal(n), "band", (2800.0, 9500.0), order=2) * np.exp(-t / 0.0020) * 0.90
    ring = np.sin(2.0 * math.pi * 4200.0 * t) * np.exp(-t / 0.0045) * 0.42
    body = np.sin(2.0 * math.pi * 620.0 * t) * np.exp(-t / 0.0035) * 0.35
    y = c1 + ring + body
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y * 0.92, y * 1.0], axis=1)


def sfx_crt_degauss_post(include_post: bool = True) -> np.ndarray:
    """b4.50 / b6.50: Authentic CRT horizontal-collapse flyback snap + degauss hum (+ optional 80ms 1kHz IBM POST beep @ +55ms)."""
    n_tot = int(round((0.20 if include_post else 0.16) * SR))
    out = np.zeros((n_tot, 2), dtype=np.float64)
    rng = np.random.default_rng(386 if include_post else 387)
    t = np.arange(n_tot) / SR
    # 0.000s: Sharp CRT flyback discharge snap (high-voltage crackle + 15.7 kHz horizontal sweep chirp!)
    snap = butter_filter(rng.standard_normal(n_tot), "band", (2200.0, 11500.0), order=2) * np.exp(-t / 0.0045) * 0.85
    fly = np.sin(2.0 * math.pi * (4200.0 + 7800.0 * np.exp(-t / 0.005)) * t) * np.exp(-t / 0.008) * 0.30
    # Warm damped 60/120 Hz CRT degauss coil thump/hum!
    degauss = (
        np.sin(2.0 * math.pi * 60.0 * t) * 0.45
        + np.sin(2.0 * math.pi * 120.0 * t) * 0.32
        + np.sin(2.0 * math.pi * 180.0 * t) * 0.16
    ) * np.minimum(1.0, t / 0.004) * np.exp(-t / 0.055)
    crt = snap + fly + degauss * (0.75 if include_post else 0.45)
    out[:, 0] += crt * 0.72
    out[:, 1] += crt * 0.72

    if include_post:
        # +55 ms .. +135 ms: Authentic 80 ms 1000 Hz IBM 386 internal PC speaker POST beep!
        i0 = int(round(0.055 * SR))
        n_bp = int(round(0.080 * SR))
        tb = np.arange(n_bp) / SR
        sq = polyblep_pulse(1000.0, n_bp, pw=0.50)
        bp = butter_filter(sq, "band", (680.0, 3400.0), order=2)
        env = np.minimum(1.0, tb / 0.002) * np.minimum(1.0, (0.080 - tb) / 0.004)
        bp = bp * env / (np.max(np.abs(bp)) + 1e-12) * 0.90
        out[i0 : i0 + n_bp, 0] += bp
        out[i0 : i0 + n_bp, 1] += bp
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_hdd_seek_tick(seed: int = 3860) -> np.ndarray:
    """Authentic tiny 1991 386 stepper-motor hard drive seek tick (18 ms)."""
    n = int(round(0.022 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    # Dual impulse stepper arm tap (0ms + 5.5ms bounce)
    thud = np.sin(2.0 * math.pi * rng.uniform(360.0, 440.0) * t) * np.exp(-t / 0.0032) * 0.68
    tap = butter_filter(rng.standard_normal(n), "band", (1800.0, 5600.0), order=2) * np.exp(-t / 0.0022) * 0.72
    y = thud + tap
    off2 = int(0.0055 * SR)
    t2 = np.arange(n - off2) / SR
    y[off2:] += np.sin(2.0 * math.pi * rng.uniform(480.0, 580.0) * t2) * np.exp(-t2 / 0.0024) * 0.45
    y /= np.max(np.abs(y)) + 1e-12
    # Slightly right-panned to match right-hand 386 CRT in Diffusion Showdown!
    gl, gr = pan_gains(0.32)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_sram_glint() -> np.ndarray:
    """b8.00: Crisp GSU-2 SRAM bank-switch horizontal sync glint + metallic latch."""
    n = int(round(0.065 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(800)
    tear = butter_filter(rng.standard_normal(n), "band", (3200.0, 11000.0), order=2) * np.exp(-t / 0.012) * 0.75
    glint = np.sin(2.0 * math.pi * 2640.0 * t) * np.exp(-t / 0.018) * 0.48 + np.sin(2.0 * math.pi * 3960.0 * t) * np.exp(-t / 0.014) * 0.30
    y = tear + glint
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y * 0.90, y * 1.0], axis=1)


def sfx_databus_tick(pitch_hz: float = 2400.0, pan: float = 0.0, seed: int = 801) -> np.ndarray:
    """Whisper-crisp 10 ms logic-analyzer tick as raw GSU-2 opcodes emit into $70:0130."""
    n = int(round(0.012 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    y = (
        np.sin(2.0 * math.pi * pitch_hz * t) * 0.55
        + butter_filter(rng.standard_normal(n), "band", (3000.0, 9000.0), order=2) * 0.45
    ) * np.exp(-t / 0.0025)
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_pbr_jump_latch() -> np.ndarray:
    """b8.51 (16.210 s): Metallic silicon relay latch + tight sub-pulse on 'PBR = $70 · JUMP!'."""
    n = int(round(0.11 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(851)
    # Crisp double-contact metallic silicon latch
    c1 = butter_filter(rng.standard_normal(n), "band", (2200.0, 9800.0), order=2) * np.exp(-t / 0.0035) * 0.90
    ping = (np.sin(2.0 * math.pi * 1760.0 * t) * 0.50 + np.sin(2.0 * math.pi * 3520.0 * t) * 0.28) * np.exp(-t / 0.022)
    sub = np.sin(2.0 * math.pi * (68.0 + 75.0 * np.exp(-t / 0.012)) * t) * np.exp(-t / 0.038) * 0.72
    y = c1 + ping + sub
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y, y], axis=1)


def sfx_mixer_phase2_launch() -> np.ndarray:
    """b13.00 (24.762 s): Broadcast tally toggle click + crisp 16-bit arcade power-on 2-note ping (E6->B6)!"""
    n = int(round(0.24 * SR))
    out = np.zeros((n, 2), dtype=np.float64)
    rng = np.random.default_rng(1300)
    # 0ms: tactile tally switch detent
    nc = int(0.016 * SR)
    tc = np.arange(nc) / SR
    clk = butter_filter(rng.standard_normal(nc), "band", (2000.0, 8200.0), order=2) * np.exp(-tc / 0.0025) * 0.85
    mix_add(out, clk, 0, 1.0, 1.0)
    # +14ms & +62ms: bright glassy 16-bit arcade power-on chime (E6 -> B6)
    for m, off_s, pan in [(88, 0.014, -0.22), (95, 0.062, 0.22)]:
        ln = int(0.15 * SR)
        tt = np.arange(ln) / SR
        hz = midi_to_hz(m)
        s = (np.sin(2.0 * math.pi * hz * tt) * 0.72 + polyblep_pulse(hz, ln, pw=0.25) * 0.16 * np.exp(-tt / 0.022))
        s *= np.minimum(1.0, tt / 0.002) * np.exp(-tt / 0.048)
        gl, gr = pan_gains(pan)
        mix_add(out, s, int(off_s * SR), gl * 0.78, gr * 0.78)
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_cartridge_switch() -> np.ndarray:
    n = int(round(0.042 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(1990)
    s1 = butter_filter(rng.standard_normal(n), "band", (1800.0, 7200.0), order=2) * np.exp(-t / 0.0028) * 0.88
    thump = np.sin(2.0 * math.pi * 240.0 * t) * np.exp(-t / 0.0065) * 0.62
    y = s1 + thump
    off2 = int(0.011 * SR)
    t2 = np.arange(n - off2) / SR
    y[off2:] += butter_filter(rng.standard_normal(n - off2), "band", (2600.0, 9000.0), order=2) * np.exp(-t2 / 0.0022) * 0.72
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y * 0.95, y * 1.0], axis=1)


def sfx_verified_chime() -> np.ndarray:
    n = int(round(0.36 * SR))
    out = np.zeros((n, 2), dtype=np.float64)
    for m, off, pan in [(88, 0.0, -0.25), (93, 0.062, 0.25)]:
        ln = int(0.28 * SR)
        tt = np.arange(ln) / SR
        hz = midi_to_hz(m)
        tone = np.sin(2 * math.pi * hz * tt) + 0.22 * np.sin(2 * math.pi * hz * 2.0 * tt) * np.exp(-tt / 0.04)
        tone *= np.minimum(1.0, tt / 0.002) * np.exp(-tt / 0.082)
        gl, gr = pan_gains(pan)
        mix_add(out, tone, int(off * SR), gl * 0.78, gr * 0.78)
    return out


def sfx_ram_collapse_cascade() -> np.ndarray:
    """b18.00-18.18 SHOWSTOPPER: 4 era-authentic hardware hits spaced EXACTLY 114.3ms apart in DEAD SILENCE!
      0.000s (34.286s): 80 GB H100 — heavy datacenter server relay thump
      0.114s (34.400s): 8 MB i386 — crisp beige PC chassis AT switch tick
      0.229s (34.514s): 128 KB SNES — tight plastic cartridge detent click
      0.343s (34.629s): 512 B VMU LOCK — sharp iconic Dreamcast VMU piezo beep + tight mechanical sub-thud!
    """
    step_s = 0.06 * BAR  # exact 0.1142857 s (t_norm 0.00, 0.12, 0.24, 0.36 of 0.5-bar Seg 14!)
    n_tot = int(round(0.68 * SR))
    out = np.zeros((n_tot, 2), dtype=np.float64)
    rng = np.random.default_rng(512)

    # Rung 0 (0.000 s): NVIDIA H100 80 GB — heavy datacenter breaker relay thump + crisp phone-audible contact edge (+1.8 dB)
    n0 = int(0.065 * SR)
    t0 = np.arange(n0) / SR
    r0 = (
        np.sin(2.0 * math.pi * (82.0 + 75.0 * np.exp(-t0 / 0.008)) * t0) * np.exp(-t0 / 0.022) * 0.82
        + np.sin(2.0 * math.pi * 245.0 * t0) * np.exp(-t0 / 0.009) * 0.44
        + butter_filter(rng.standard_normal(n0), "band", (900.0, 2800.0), order=2) * np.exp(-t0 / 0.0045) * 0.60
        + butter_filter(rng.standard_normal(n0), "band", (1800.0, 6500.0), order=2) * np.exp(-t0 / 0.0028) * 0.56
    )
    r0 /= np.max(np.abs(r0)) + 1e-12
    mix_add(out, r0, 0, 0.76, 0.76)

    # Rung 1 (0.114 s): INTEL 80386 8 MB — crisp hollow AT switch click + sharp transient edge (+1.8 dB)
    n1 = int(0.048 * SR)
    t1 = np.arange(n1) / SR
    r1 = (
        np.sin(2.0 * math.pi * 310.0 * t1) * np.exp(-t1 / 0.007) * 0.58
        + butter_filter(rng.standard_normal(n1), "band", (1600.0, 5200.0), order=2) * np.exp(-t1 / 0.0032) * 0.84
        + butter_filter(rng.standard_normal(n1), "band", (2400.0, 7800.0), order=2) * np.exp(-t1 / 0.0022) * 0.52
    )
    r1 /= np.max(np.abs(r1)) + 1e-12
    mix_add(out, r1, int(round(1 * step_s * SR)), 0.86, 0.86)

    # Rung 2 (0.229 s): SNES SUPER FX 128 KB — tight sharp plastic detent click
    r2 = sfx_cartridge_switch()
    mix_add(out, r2, int(round(2 * step_s * SR)), 0.84, 0.84)

    # Rung 3 (0.343 s = exact 34.629 s, b18.18 LOCK!): Sharp Dreamcast VMU piezo lock beep + tight visceral sub-thud!
    i_lock = int(round(3 * step_s * SR))
    vmu_beep = ceramic_piezo_blip(t1lr_to_hz(0xC4), dur_s=0.062, amp=1.0)  # 1667 Hz real VMU pitch!
    n_th = int(0.11 * SR)
    t_th = np.arange(n_th) / SR
    thud = np.sin(2.0 * math.pi * (44.0 + 52.0 * np.exp(-t_th / 0.014)) * t_th) * np.exp(-t_th / 0.036)
    thud = np.tanh(thud * 1.4) / math.tanh(1.4)
    mix_add(out, thud, i_lock, 0.76, 0.76)
    mix_add(out, vmu_beep, i_lock, 0.96, 0.96)
    return out


def sfx_lcd_wipe() -> np.ndarray:
    """b18.50: Crisp 58 ms STN LCD refresh static whisper + soft power tick."""
    n = int(round(0.062 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(1850)
    raw = butter_filter(rng.standard_normal(n), "band", (3200.0, 11500.0), order=2)
    env = np.minimum(1.0, t / 0.008) * np.exp(-t / 0.018)
    tick = np.sin(2.0 * math.pi * 2100.0 * t) * np.exp(-t / 0.004) * 0.35
    y = (raw * 0.85 + tick) * env
    y /= np.max(np.abs(y)) + 1e-12
    # Sweep softly top->bottom / L->R
    p = np.linspace(-0.4, 0.4, n)
    ang = (p + 1.0) * 0.25 * math.pi
    return np.stack([y * np.cos(ang), y * np.sin(ang)], axis=1)


def sfx_oom_buzz() -> np.ndarray:
    """b19.20 (36.571 s): Brief subtle 8-bit low-fi crash buzz/thud as Transformer KV smashes 512 B LIMIT!"""
    n = int(round(0.085 * SR))
    t = np.arange(n) / SR
    f = 72.0 + 95.0 * np.exp(-t / 0.025)
    raw = polyblep_pulse(f, n, pw=0.45) * 0.65 + np.sin(2.0 * math.pi * f * 0.5 * t) * 0.35
    # Subtle 8-bit decimation crunch (sample & hold every 12 samples -> 4 kHz!)
    raw = np.repeat(raw[::12], 12)[:n]
    y = butter_filter(raw, "band", (90.0, 1600.0), order=2) * np.minimum(1.0, t / 0.002) * np.exp(-t / 0.032)
    y /= np.max(np.abs(y)) + 1e-12
    # Slightly right-panned to match right-hand 512 B OOM memory wall!
    gl, gr = pan_gains(0.38)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_vmu_swap(seed: int = 2100) -> np.ndarray:
    """b21.00 & b22.00 (-25 ms pre-roll): Polycarbonate tray slide (-25..+35 ms) + dock snap @ +33 ms (frame 3 of trans_vmu_swap)!"""
    n = int(round(0.092 * SR))
    rng = np.random.default_rng(seed)
    # Matte polycarbonate bench slide (0..60 ms -> -25 ms..+35 ms across cut, panning R -> L)
    slide_n = int(0.060 * SR)
    ts = np.arange(slide_n) / SR
    fc_s = 1400.0 + 1900.0 * (ts / 0.060)
    slide = filter_bpf_env(rng.standard_normal(slide_n), fc_s, q=1.8)
    slide *= np.minimum(1.0, ts / 0.012) * np.minimum(1.0, (0.060 - ts) / 0.012) * 0.56
    p_s = np.linspace(0.55, -0.55, slide_n)
    ang = (p_s + 1.0) * 0.25 * math.pi
    out = np.zeros((n, 2), dtype=np.float64)
    out[:slide_n, 0] += slide * np.cos(ang)
    out[:slide_n, 1] += slide * np.sin(ang)
    # Crisp tactile polycarbonate dock snap at +58 ms inside clip (= +33 ms post-cut -> exact frame 3 of 4-frame trans_vmu_swap!)
    i_snap = int(0.058 * SR)
    ns = n - i_snap
    t2 = np.arange(ns) / SR
    snap = (
        butter_filter(rng.standard_normal(ns), "band", (1900.0, 7400.0), order=2) * np.exp(-t2 / 0.0028) * 0.85
        + np.sin(2.0 * math.pi * 460.0 * t2) * np.exp(-t2 / 0.0055) * 0.65
    )
    gl, gr = pan_gains(-0.34)
    out[i_snap:, 0] += snap * gl
    out[i_snap:, 1] += snap * gr
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_reticle_ping() -> np.ndarray:
    """b23.50: Classified GSU-2 blueprint radar/reticle harmonic lock ping."""
    n = int(round(0.20 * SR))
    t = np.arange(n) / SR
    y = (
        np.sin(2.0 * math.pi * 1760.0 * t) * 0.65
        + np.sin(2.0 * math.pi * 2637.0 * t) * 0.30 * np.exp(-t / 0.045)
    ) * np.minimum(1.0, t / 0.002) * np.exp(-t / 0.062)
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y * 0.92, y * 1.0], axis=1)


def sfx_mosaic_crunch() -> np.ndarray:
    """b24.00: Tactile SNES PPU $2106 mosaic digital crunch (48 ms 8 kHz S&H burst) into Finale Drop!"""
    n = int(round(0.055 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(2106)
    raw = rng.standard_normal(n) * 0.70 + np.sin(2.0 * math.pi * 520.0 * t) * 0.30
    # 6-sample S&H -> 8 kHz crisp retro mosaic quantization texture!
    crushed = np.repeat(raw[::6], 6)[:n]
    y = butter_filter(crushed, "band", (700.0, 7800.0), order=2) * np.minimum(1.0, t / 0.002) * np.exp(-t / 0.018)
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y, y * 0.94], axis=1)


def sfx_laser_slice() -> np.ndarray:
    n = int(round(0.40 * SR))
    t = np.arange(n) / SR
    f = 2200.0 * np.exp(-t / 0.14) + 380.0
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    raw = np.sin(ph) * 0.65 + polyblep_saw(f, n) * 0.35
    env = np.minimum(1.0, t / 0.012) * np.exp(-t / 0.12)
    y = butter_filter(raw * env, "band", (650.0, 5200.0), order=2)
    y /= np.max(np.abs(y)) + 1e-12
    p = np.linspace(-0.75, 0.75, n)
    ang = (p + 1.0) * 0.25 * math.pi
    return np.stack([y * np.cos(ang), y * np.sin(ang)], axis=1)


def sfx_boss_debris_crackle() -> np.ndarray:
    """b26.25 (50.000 s): Layered crispy 15-bit SNES splat explosion debris crackle bursting across 420 ms!"""
    n = int(round(0.45 * SR))
    t = np.arange(n) / SR
    rng = np.random.default_rng(2625)
    out = np.zeros((n, 2), dtype=np.float64)
    # 1. Quantized 12 kHz SNES explosion burst core (stereo)
    for ch in range(2):
        raw = rng.standard_normal(n)
        snes_q = np.repeat(raw[::4], 4)[:n]  # 12 kHz vintage S-DSP crunch!
        fc = 5200.0 * np.exp(-t / 0.16) + 650.0
        burst = filter_lpf_env(snes_q, fc, q=1.1, stages=1) * np.minimum(1.0, t / 0.003) * np.exp(-t / 0.14)
        out[:, ch] += burst * 0.72
    # 2. 22 sparkling 15-bit splat debris crackles scattering wide L/R into the b26.50 Outro flash!
    for _ in range(22):
        off = int(rng.uniform(0.01, 0.34) * SR)
        ln = int(rng.uniform(0.008, 0.024) * SR)
        if off + ln >= n:
            continue
        tt = np.arange(ln) / SR
        spk = butter_filter(rng.standard_normal(ln), "band", (2800.0, 11500.0), order=2) * np.exp(-tt / 0.005)
        gl, gr = pan_gains(float(rng.uniform(-0.95, 0.95)))
        amp = 0.55 * math.exp(-off / (0.22 * SR))
        mix_add(out, spk, off, gl * amp, gr * amp)
    return out / (np.max(np.abs(out)) + 1e-12)


# ---------------------------------------------------------------------------
# 4. Full 28-Bar v9 Arrangement (Analog-Electro + Soaring Finale Counterpoint + All Foley!)
# ---------------------------------------------------------------------------
PROG_BASS = [33, 31, 29, 26]
PROG_CHORDS = [
    [57, 60, 64, 67, 71],  # Am9
    [55, 59, 62, 64, 67],  # G6
    [53, 57, 60, 64, 67],  # Fmaj9
    [50, 53, 57, 60, 64],  # Dm9
]
PROG_CLIMAX_CHORDS = [
    [57, 64, 67, 71, 72, 76],
    [55, 62, 64, 67, 71, 74],
    [53, 60, 64, 67, 69, 72],
    [50, 57, 60, 64, 67, 71],
]
SINGING_PHRASES: dict[int, list[tuple[int, int, float, int | None]]] = {
    4: [(8, 69, 3.5, None), (12, 72, 3.2, 69)],
    5: [(0, 74, 5.5, 72), (8, 71, 4.5, 74)],
    6: [(0, 76, 5.0, 71), (6, 72, 3.0, None), (10, 74, 4.5, 72)],
    7: [(0, 72, 4.0, 74), (6, 71, 4.0, 72)],
    24: [(0, 76, 5.5, 72), (6, 79, 4.5, 76), (12, 76, 3.5, None)],
    25: [(0, 74, 5.5, 76), (8, 79, 5.5, 74)],
    26: [(0, 81, 6.0, 79), (6, 79, 3.5, 81), (10, 76, 5.0, 79)],
}
# NEW v9: Tasteful soaring upper-octave analog harmonic counterpoint across b25.0-26.5 (#550)!
FINALE_COUNTERPOINT: dict[int, list[tuple[int, int, float, int | None]]] = {
    25: [(0, 83, 6.0, 81), (8, 84, 7.0, 83)],                   # B5 (soaring 3rd over G6) -> C6 lifting smoothly!
    26: [(0, 88, 7.0, 84), (8, 86, 4.0, 88), (12, 84, 3.5, 86)],  # E6 heroic peak on Boss explosion -> D6 -> C6 -> A5 resolve!
}
ACT2_PLUCKS: list[list[tuple[int, int]]] = [
    [(0, 64), (3, 67), (6, 71), (10, 67), (14, 64)],
    [(0, 62), (3, 64), (6, 67), (10, 64), (14, 62)],
    [(0, 60), (3, 64), (6, 67), (10, 64), (14, 60)],
    [(0, 57), (3, 60), (6, 64), (10, 62), (14, 59)],
]


def render_soundtrack_v10(out_wav: Path | None = None) -> Path:
    if out_wav is None:
        out_wav = OUT_DIR / "soundtrack_v10.wav"

    print("[audio_engine v10] Step 1/5: Verifying/extracting frame-locked LC8670 Dreamcast VMU assets...")
    vmu_paths = generate_vmu_assets()
    for k, p in vmu_paths.items():
        print(f"  wrote {p} ({p.stat().st_size // 1024} KB)")

    print("[audio_engine v10] Step 2/5: Synthesizing 28-bar @ 126.0 BPM analog-electro score + Finale counterpoint...")
    drums = np.zeros((TOTAL_N, 2), dtype=np.float64)
    kick_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    bass_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    synth_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    lead_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    reverb_send = np.zeros((TOTAL_N, 2), dtype=np.float64)
    delay_send = np.zeros((TOTAL_N, 2), dtype=np.float64)
    fx_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)        # musical risers & sub-drops (gated at b16.0)
    foley_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)     # tactile hardware foley (always crisp, NEVER gated!)
    diegetic_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)  # raw SNES + real VMU piezo streams

    kick_main = synth_kick_v6(dur_s=0.28, punch=1.10)
    kick_soft = butter_filter(synth_kick_v6(dur_s=0.22, punch=0.20), "low", 155.0, order=3)
    snare_big = synth_snare_v6(dur_s=0.28, gated_room=True, seed=206)
    snare_tight = synth_snare_v6(dur_s=0.14, gated_room=False, seed=219)
    ch_hat = synth_hat(open_hat=False, seed=306)
    op_hat = synth_hat(open_hat=True, seed=312)
    perc_hi = synth_perc_tick(1420.0, seed=406)
    perc_lo = synth_perc_tick(960.0, seed=412)
    tom_hi = synth_tom(190.0, 112.0, 0.16)
    tom_lo = synth_tom(134.0, 68.0, 0.22)
    crash = synth_crash(1.50, seed=506)

    kick_hits: list[tuple[int, float]] = []

    def step_idx(bar: int, step16: int, swing: bool = False) -> int:
        s = bar * 16 + step16
        t_s = s * STEP16
        if swing and (step16 % 2 == 1):
            t_s += 0.036 * STEP16
        return int(round(t_s * SR))

    for bar in range(28):
        p_idx = bar % 4
        root_sub = PROG_BASS[p_idx]
        chord = PROG_CHORDS[p_idx]

        is_cold_open = bar in (0, 1)
        is_title_exp1 = bar in (2, 3, 4)
        is_act1_mel = bar in (5, 6, 7)
        is_act2 = bar in (8, 9, 10, 11, 12, 13, 14, 15)
        is_snes_window = bar in (16, 17)
        is_vmu_act = bar in (18, 19, 20, 21, 22, 23)
        is_final_drop = bar in (24, 25, 26)
        is_outro = bar == 27

        # ---- 1. DRUMS ----
        if is_snes_window:
            pass
        elif is_vmu_act:
            for s16 in range(16):
                bar_pos = bar + s16 / 16.0
                if bar_pos < 18.5 or (23.5 <= bar_pos < 23.75):
                    continue
                idx = step_idx(bar, s16, swing=(s16 % 2 == 1))
                if 18.5 <= bar_pos < 22.0 and s16 in (0, 8):
                    mix_add(kick_bus, kick_soft, idx, 0.36, 0.36)
                    kick_hits.append((idx, 0.35))
                if 22.0 <= bar_pos < 23.5 and s16 % 4 == 0:
                    gk = 0.44 + 0.36 * ((bar_pos - 22.0) / 1.5)
                    mix_add(kick_bus, kick_soft, idx, gk, gk)
                    kick_hits.append((idx, 0.55))
                if 19.0 <= bar_pos < 22.0 and s16 in (2, 6, 10, 14):
                    gl, gr = pan_gains(-0.24 if (s16 // 4) % 2 == 0 else 0.24)
                    mix_add(drums, ch_hat, idx, 0.22 * gl, 0.22 * gr)
                if 22.5 <= bar_pos < 23.0 and s16 % 2 == 0:
                    prog = (bar_pos - 22.5) / 1.0
                    gs = 0.24 + 0.44 * prog
                    mix_add(drums, snare_tight, idx, gs, gs)
                    mix_add(reverb_send, snare_tight, idx, gs * 0.32, gs * 0.32)
                elif 23.0 <= bar_pos < 23.5:
                    prog = (bar_pos - 22.5) / 1.0
                    gs = 0.36 + 0.56 * prog
                    mix_add(drums, snare_tight, idx, gs, gs)
                    mix_add(reverb_send, snare_tight, idx, gs * 0.36, gs * 0.36)
                    if bar_pos >= 23.25:
                        mix_add(drums, snare_tight, idx + int(0.5 * STEP16 * SR), gs * 0.85, gs * 0.85)
            if bar == 23:
                mix_add(drums, snare_big, step_idx(23, 12), 1.05, 1.05)
                mix_add(reverb_send, snare_big, step_idx(23, 12), 0.48, 0.48)
                mix_add(drums, tom_hi, step_idx(23, 14), 0.86, 0.68)
                mix_add(drums, tom_lo, step_idx(23, 15), 0.78, 0.96)
        elif is_outro:
            mix_add(kick_bus, kick_main, step_idx(27, 0), 0.82, 0.82)
            kick_hits.append((step_idx(27, 0), 0.90))
            mix_add(drums, snare_big, step_idx(27, 4), 1.12, 1.12)
            mix_add(reverb_send, snare_big, step_idx(27, 4), 0.42, 0.42)
            mix_add(drums, ch_hat, step_idx(27, 2), 0.44, 0.38)
            mix_add(drums, op_hat, step_idx(27, 6), 0.46, 0.52)
            idx_btn = step_idx(27, 8)
            mix_add(kick_bus, kick_main, idx_btn, 0.92, 0.92)
            kick_hits.append((idx_btn, 1.0))
            mix_add(drums, snare_big, idx_btn, 0.78, 0.78)
            mix_add(drums, crash, idx_btn, 0.76, 0.76)
            mix_add(reverb_send, crash, idx_btn, 0.48, 0.48)
        else:
            energy = 1.10 if is_final_drop else (1.02 if is_act2 else (0.98 if is_cold_open else 0.92))
            hat_vel_grid = [0.40, 0.24, 0.72, 0.28, 0.42, 0.24, 0.72, 0.32,
                            0.40, 0.24, 0.74, 0.28, 0.42, 0.24, 0.76, 0.34]
            for s16 in range(16):
                idx = step_idx(bar, s16, swing=(s16 % 2 == 1))
                is_kick = s16 in (0, 4, 8, 12)
                if (is_act2 or is_final_drop) and bar % 2 == 1 and s16 == 14 and bar not in (15, 26):
                    is_kick = True
                if bar == 15 and s16 >= 12:
                    is_kick = False
                if is_kick:
                    gk = (0.76 if s16 in (0, 8) else 0.70) * energy
                    if s16 == 14:
                        gk *= 0.68
                    mix_add(kick_bus, kick_main, idx, gk, gk)
                    kick_hits.append((idx, min(1.0, gk * 1.32)))

                if s16 in (4, 12) and not (bar == 15 and s16 == 12) and not (bar == 1 and s16 == 12):
                    gs = 1.18 * energy
                    mix_add(drums, snare_big, idx, gs, gs)
                    mix_add(reverb_send, snare_big, idx, gs * 0.36, gs * 0.36)

                if (is_act2 or is_final_drop) and s16 in (7, 9, 15) and not (bar == 15 and s16 >= 12):
                    gp = 0.32 * energy
                    gl, gr = pan_gains(-0.48 if s16 == 7 else 0.48)
                    mix_add(drums, perc_hi if s16 == 7 else perc_lo, idx, gp * gl, gp * gr)

                if bar == 15 and s16 >= 12:
                    continue
                if s16 in (2, 10) and (is_cold_open or is_act2 or is_final_drop or bar >= 5):
                    gh = 0.56 * energy
                    gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                    mix_add(drums, op_hat, idx, gh * gl, gh * gr)
                else:
                    if (s16 % 2 == 1) and bar in (2, 3):
                        continue
                    gh = hat_vel_grid[s16] * 0.66 * energy
                    gl, gr = pan_gains(-0.24 if s16 % 2 == 0 else 0.24)
                    mix_add(drums, ch_hat, idx, gh * gl, gh * gr)

            if bar == 1:
                for k, s16 in enumerate([10, 12, 13, 14, 15]):
                    g = 0.52 + 0.12 * k
                    mix_add(drums, snare_tight if k < 3 else tom_hi, step_idx(1, s16), g, g)
            if bar == 7:
                mix_add(drums, snare_tight, step_idx(7, 13), 0.78, 0.78)
                mix_add(drums, tom_hi, step_idx(7, 14), 0.88, 0.70)
                mix_add(drums, tom_lo, step_idx(7, 15), 0.74, 0.96)
            if bar == 10:
                for k, s16 in enumerate([4, 5, 6, 7]):
                    g = 0.36 + 0.14 * k
                    mix_add(drums, snare_tight, step_idx(10, s16), g, g)
            if bar == 12:
                for k, s16 in enumerate([4, 6, 7]):
                    g = 0.44 + 0.16 * k
                    mix_add(drums, snare_tight, step_idx(12, s16), g, g)
            if bar == 15:
                for k, s16 in enumerate([8, 10, 12, 13]):
                    g = 0.42 + 0.18 * k
                    mix_add(drums, snare_tight, step_idx(15, s16), g, g)
            if bar in (2, 8, 24):
                mix_add(drums, crash, step_idx(bar, 0), 0.70, 0.70)
                mix_add(reverb_send, crash, step_idx(bar, 0), 0.40, 0.40)
            if bar == 26:
                idx_exp = step_idx(26, 4)
                mix_add(drums, crash, idx_exp, 0.86, 0.86)
                mix_add(reverb_send, crash, idx_exp, 0.54, 0.54)
                mix_add(fx_bus, synth_sub_drop(0.64, 98.0, 36.0), idx_exp, 0.64, 0.64)

        # ---- 2. HEAVY ROLLING MOOG BASS (extra Cold Open mid-growl for iPhone speakers!) ----
        if is_snes_window:
            pass
        elif is_vmu_act:
            for s16 in (0, 8):
                bp = bar + s16 / 16.0
                if bp < 18.5 or bp >= 23.5:
                    continue
                note_m = 33 if bar < 21 else (31 if bar == 21 else (29 if bar == 22 else 28))
                is_riser_b = bp >= 22.0
                b_note = synth_moog_bass(note_m, dur_s=1.8 * BEAT, accent=0.35 if is_riser_b else 0.05, sub_only=not is_riser_b)
                g_sub = 0.28 if bp < 22.0 else (0.42 + 0.18 * ((bp - 22.0) / 1.5))
                mix_add(bass_bus, b_note, step_idx(bar, s16), g_sub, g_sub)
        elif is_outro:
            mix_add(bass_bus, synth_moog_bass(29, 0.95 * BEAT, accent=0.85), step_idx(27, 0), 0.84, 0.84)
            mix_add(bass_bus, synth_moog_bass(31, 0.95 * BEAT, accent=0.95), step_idx(27, 4), 0.88, 0.88)
            mix_add(bass_bus, synth_moog_bass(33, 1.55 * BEAT, accent=1.10), step_idx(27, 8), 0.96, 0.96)
        else:
            escalate_oct = is_act2 or is_final_drop or is_cold_open
            gain_b = 0.88 if is_final_drop else (0.86 if is_cold_open else (0.84 if is_act2 else 0.78))
            growl = 1.22 if is_cold_open else (1.10 if is_final_drop else 1.0)
            for s16 in range(16):
                if bar == 15 and s16 >= 12:
                    continue
                if bar == 2 and s16 < 8:
                    continue
                cur_root = 28 if (p_idx == 3 and s16 >= 8) else root_sub
                if escalate_oct and s16 in (3, 10, 14):
                    m_b = cur_root + 12
                    acc = 1.05 if is_final_drop else 0.92
                elif s16 == 15:
                    m_b = cur_root + (2 if p_idx != 3 else 3)
                    acc = 0.72
                else:
                    m_b = cur_root
                    acc = 0.86 if (s16 % 4 == 2) else (0.70 if s16 % 4 == 0 else 0.48)
                if bar in (2, 3, 4) and (s16 % 2 == 1) and s16 != 15:
                    continue
                dur_st = 1.55 if (bar in (2, 3, 4) and s16 % 2 == 0) else 0.92
                b_n = synth_moog_bass(m_b, dur_st * STEP16, accent=acc, mid_growl=growl)
                mix_add(bass_bus, b_n, step_idx(bar, s16), gain_b, gain_b)

        # ---- 3. WIDE ANALOG SUPERSAW CHORDS & EDITORIAL RHODES-FM POLY-SYNTH ----
        if is_cold_open:
            if bar == 0:
                for s16, d_b, br in [(0, 1.5, 0.88), (6, 1.8, 0.95), (14, 0.6, 1.05)]:
                    ch = synth_supersaw_chord(PROG_CHORDS[0], d_b * BEAT, mode="stab", bright=br, seed=700 + s16)
                    mix_add(synth_bus, ch, step_idx(0, s16), 0.72, 0.72)
                    mix_add(reverb_send, ch, step_idx(0, s16), 0.42, 0.42)
            else:
                ch0 = synth_supersaw_chord(PROG_CHORDS[1], 1.8 * BEAT, mode="stab", bright=0.95, seed=710)
                mix_add(synth_bus, ch0, step_idx(1, 0), 0.72, 0.72)
                mix_add(reverb_send, ch0, step_idx(1, 0), 0.42, 0.42)
                for k, s16 in enumerate([8, 11, 14]):
                    chb = synth_supersaw_chord(PROG_CHORDS[2], 0.55 * BEAT, mode="stab", bright=1.08 + 0.08 * k, seed=711 + k)
                    mix_add(synth_bus, chb, step_idx(1, s16), 0.64, 0.64)
                    mix_add(reverb_send, chb, step_idx(1, s16), 0.34, 0.34)
        elif is_title_exp1:
            if bar == 2:
                ch_sw = synth_supersaw_chord(PROG_CHORDS[0], 3.4 * BEAT, mode="climax", bright=0.92, seed=720)
                mix_add(synth_bus, ch_sw, step_idx(2, 0), 0.66, 0.66)
                mix_add(reverb_send, ch_sw, step_idx(2, 0), 0.48, 0.48)
                rh = synth_rhodes_poly(PROG_CHORDS[0], 2.2 * BEAT, bright=1.05, seed=820)
                mix_add(synth_bus, rh, step_idx(2, 0), 0.64, 0.64)
                mix_add(delay_send, rh, step_idx(2, 0), 0.34, 0.34)
            else:
                ch_m = PROG_CHORDS[1] if bar == 3 else PROG_CHORDS[2]
                for s16, d_b in [(0, 1.3), (6, 1.6), (12, 0.9)]:
                    rh = synth_rhodes_poly(ch_m, d_b * BEAT, bright=1.0, seed=830 + bar * 4 + s16)
                    mix_add(synth_bus, rh, step_idx(bar, s16), 0.64, 0.64)
                    mix_add(reverb_send, rh, step_idx(bar, s16), 0.34, 0.34)
                    mix_add(delay_send, rh, step_idx(bar, s16), 0.28, 0.28)
        elif is_act1_mel:
            ch = synth_supersaw_chord(chord, 3.6 * BEAT, mode="pad", bright=0.78 + 0.08 * (bar - 5), seed=740 + bar)
            mix_add(synth_bus, ch, step_idx(bar, 0), 0.56, 0.56)
            mix_add(reverb_send, ch, step_idx(bar, 0), 0.38, 0.38)
            rh = synth_rhodes_poly(chord, 1.8 * BEAT, bright=0.92, seed=840 + bar)
            mix_add(synth_bus, rh, step_idx(bar, 0), 0.38, 0.38)
        elif is_act2:
            if bar == 10:
                ch0 = synth_supersaw_chord(chord, 1.6 * BEAT, mode="stab", bright=0.95, seed=750)
                mix_add(synth_bus, ch0, step_idx(10, 0), 0.58, 0.58)
                for k, s16 in enumerate([8, 12]):
                    chq = synth_supersaw_chord(chord, 0.52 * BEAT, mode="stab", bright=1.18, seed=751 + k)
                    mix_add(synth_bus, chq, step_idx(10, s16), 0.66, 0.66)
                    mix_add(reverb_send, chq, step_idx(10, s16), 0.34, 0.34)
                    mix_add(fx_bus, perc_hi, step_idx(10, s16), 0.44, 0.44)
            elif bar == 11:
                for k, s16 in enumerate([0, 4]):
                    chq = synth_supersaw_chord(chord, 0.52 * BEAT, mode="stab", bright=1.24, seed=755 + k)
                    mix_add(synth_bus, chq, step_idx(11, s16), 0.70, 0.70)
                    mix_add(reverb_send, chq, step_idx(11, s16), 0.36, 0.36)
                    mix_add(fx_bus, perc_hi, step_idx(11, s16), 0.46, 0.46)
                ch_t = synth_supersaw_chord(chord, 1.8 * BEAT, mode="stab", bright=1.08, seed=759)
                mix_add(synth_bus, ch_t, step_idx(11, 8), 0.62, 0.62)
            else:
                stabs = [(0, 1.4), (6, 1.6)] if bar != 15 else [(0, 1.4), (6, 1.0)]
                for s16, d_b in stabs:
                    ch = synth_supersaw_chord(chord, d_b * BEAT, mode="stab", bright=1.04, seed=760 + bar * 4 + s16)
                    mix_add(synth_bus, ch, step_idx(bar, s16), 0.60, 0.60)
                    mix_add(reverb_send, ch, step_idx(bar, s16), 0.34, 0.34)
            if bar in (8, 9, 11, 12, 13, 14):
                for p_i, (s16, m_p) in enumerate(ACT2_PLUCKS[p_idx]):
                    if bar == 11 and s16 < 8:
                        continue
                    pan = -0.52 if (p_i % 2 == 0) else 0.52
                    plk = synth_warm_pluck(m_p, dur_s=0.16, pan=pan, bright=0.88)
                    idx = step_idx(bar, s16, swing=True)
                    mix_add(synth_bus, plk, idx, 0.46, 0.46)
                    mix_add(delay_send, plk, idx, 0.24, 0.24)
        elif bar == 22:
            ch_r = synth_supersaw_chord([52, 57, 59, 64, 69], 5.6 * BEAT, mode="pad", bright=1.20, seed=788)
            t_r = np.linspace(0.0, 1.0, len(ch_r))
            fc_r = 280.0 * ((4400.0 / 280.0) ** (t_r ** 1.45))
            ch_r[:, 0] = filter_lpf_env(ch_r[:, 0], fc_r, q=1.15, stages=1) * (0.22 + 0.78 * t_r)
            ch_r[:, 1] = filter_lpf_env(ch_r[:, 1], fc_r, q=1.15, stages=1) * (0.22 + 0.78 * t_r)
            max_len = bar_to_idx(23.5) - step_idx(22, 0)
            ch_r = ch_r[:max_len]
            ch_r[-256:] *= np.linspace(1.0, 0.0, 256)[:, None]
            mix_add(synth_bus, ch_r, step_idx(22, 0), 0.54, 0.54)
            mix_add(reverb_send, ch_r, step_idx(22, 0), 0.36, 0.36)
        elif is_final_drop:
            clx = PROG_CLIMAX_CHORDS[p_idx]
            for s16, d_b in [(0, 1.6), (6, 2.2)]:
                ch = synth_supersaw_chord(clx, d_b * BEAT, mode="climax", bright=1.18, seed=790 + bar * 4 + s16)
                mix_add(synth_bus, ch, step_idx(bar, s16), 0.74, 0.74)
                mix_add(reverb_send, ch, step_idx(bar, s16), 0.46, 0.46)
            rh = synth_rhodes_poly(clx[:5], 1.5 * BEAT, bright=1.08, seed=890 + bar)
            mix_add(synth_bus, rh, step_idx(bar, 0), 0.34, 0.34)
        elif is_outro:
            cf = synth_supersaw_chord(PROG_CLIMAX_CHORDS[2], 0.90 * BEAT, mode="climax", bright=1.05, seed=795)
            cg = synth_supersaw_chord(PROG_CLIMAX_CHORDS[1], 0.90 * BEAT, mode="climax", bright=1.15, seed=796)
            ca = synth_supersaw_chord([57, 64, 67, 71, 72, 76, 81], 1.35 * BEAT, mode="climax", bright=1.22, seed=797)
            mix_add(synth_bus, cf, step_idx(27, 0), 0.68, 0.68)
            mix_add(synth_bus, cg, step_idx(27, 4), 0.72, 0.72)
            mix_add(synth_bus, ca, step_idx(27, 8), 0.88, 0.88)
            mix_add(reverb_send, ca, step_idx(27, 8), 0.62, 0.62)
            rh_end = synth_rhodes_poly([69, 76, 81, 88], 1.55 * BEAT, bright=1.28, seed=899)
            mix_add(lead_bus, rh_end, step_idx(27, 8), 0.64, 0.64)
            mix_add(reverb_send, rh_end, step_idx(27, 8), 0.64, 0.64)

        # ---- 4. WARM SINGING ANALOG SAW MELODY + FINALE UPPER-OCTAVE COUNTERPOINT! ----
        if bar in SINGING_PHRASES:
            g_mel = 0.56 if is_final_drop else 0.48
            br_mel = 1.05 if is_final_drop else 0.88
            for s16, m_n, d_st, g_from in SINGING_PHRASES[bar]:
                ld = synth_warm_analog_lead(m_n, d_st * STEP16, bright=br_mel, glide_from=g_from)
                idx = step_idx(bar, s16)
                mix_add(lead_bus, ld, idx, g_mel, g_mel)
                mix_add(delay_send, ld, idx, g_mel * 0.44, g_mel * 0.44)
                mix_add(reverb_send, ld, idx, g_mel * 0.34, g_mel * 0.34)
        if bar in FINALE_COUNTERPOINT:
            # Soaring velvety upper-octave counterpoint across b25.0-26.5 (#550)!
            for s16, m_hi, d_st, g_from in FINALE_COUNTERPOINT[bar]:
                cp = synth_warm_analog_lead(m_hi, d_st * STEP16, bright=0.90, glide_from=g_from, velvet_high=True)
                idx = step_idx(bar, s16)
                mix_add(lead_bus, cp, idx, 0.36, 0.36)
                mix_add(reverb_send, cp, idx, 0.38, 0.38)
                mix_add(delay_send, cp, idx, 0.24, 0.24)

    # ------------------------------------------------------------------
    # 5. MUSICAL RISERS, SUB-IMPACTS & FULL v9 TACTILE HARDWARE FOLEY LAYER!
    # ------------------------------------------------------------------
    print("[audio_engine v10] Step 3/5: Spotting all 18 frame-locked tactile retro-silicon hardware foley cues (v10 pre-roll + cascade edge)...")

    # ---- Musical Risers & Impacts (fx_bus) ----
    mix_add(fx_bus, synth_noise_riser(0.5 * BAR, 550.0, 9200.0, seed=601), bar_to_idx(1.5), 0.38, 0.38)
    mix_add(fx_bus, synth_sub_drop(0.76, 98.0, 35.0), bar_to_idx(2.0), 0.68, 0.68)
    mix_add(fx_bus, synth_noise_riser(0.5 * BAR, 480.0, 8200.0, seed=602), bar_to_idx(7.5), 0.36, 0.36)
    mix_add(fx_bus, synth_sub_drop(0.55, 86.0, 38.0), bar_to_idx(8.0), 0.48, 0.48)
    mix_add(fx_bus, synth_noise_riser(1.5 * BAR, 480.0, 10800.0, seed=609), bar_to_idx(22.0), 0.44, 0.44)
    mix_add(fx_bus, synth_sub_drop(0.78, 98.0, 34.0), bar_to_idx(24.0), 0.68, 0.68)

    # ---- Tactile Hardware Foley (foley_bus — tucked cleanly -10 to -16 dB in the pocket!) ----
    # 1. Cold Open Macro Splat Chain: b0.50 Mario Detonation + b1.00 Link Implosion + b1.50 Boss Twin Lasers
    mix_add(foley_bus, sfx_bayer_shatter(), bar_to_idx(0.50), 0.44, 0.44)
    mix_add(reverb_send, sfx_bayer_shatter(), bar_to_idx(0.50), 0.16, 0.16)
    mix_add(foley_bus, sfx_morph_lock(), bar_to_idx(1.00), 0.30, 0.30)
    mix_add(foley_bus, sfx_twin_lasers(), bar_to_idx(1.50), 0.28, 0.28)

    # 2. Explainer #1 Optical Scanner (b3.00-3.78) -> 12x Bayer Loupe Detent (7.200 s / b3.78)
    mix_add(foley_bus, sfx_optical_scan(dur_s=0.78 * BAR), bar_to_idx(3.00), 0.18, 0.18)
    mix_add(foley_bus, sfx_lens_detent(), sec_to_idx(7.200), 0.42, 0.42)

    # 3. Intel 386 CRT Collapse + IBM POST Beep + 8 Stepper-Motor HDD Seek Ticks + Strip Flip + Sharp Lock!
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), bar_to_idx(4.50), 0.64, 0.64)
    # 8 subtle stepper-motor HDD seek ticks synced to STEP 01/08 .. 08/08 across 8.85..11.62 s
    for step_i in range(8):
        ts_hdd = 8.85 + step_i * ((11.55 - 8.85) / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=3860 + step_i), sec_to_idx(ts_hdd), 0.24, 0.24)
    # 10.400 s (b5.46): 8 MB WALL -> NF4-BLK36 byte-unpack strip flip tick
    mix_add(foley_bus, sfx_lens_detent(), sec_to_idx(10.400), 0.30, 0.30)
    # 11.714 s (b6.15): Dual-cat sharp lock subtle confirmation tick
    mix_add(foley_bus, sfx_databus_tick(2950.0, pan=0.0, seed=615), sec_to_idx(11.714), 0.28, 0.28)
    # 12.381 s (b6.50): Soft CRT collapse snap into GAN VS Duel
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=False), bar_to_idx(6.50), 0.40, 0.40)

    # 4. Act II Self-Modifying JIT: b8.00 SRAM Glint + $70:0130 Data-Bus Ticks + b8.51 PBR=$70 Jump Latch!
    mix_add(foley_bus, sfx_sram_glint(), bar_to_idx(8.00), 0.38, 0.38)
    for k in range(14):
        ts_bus = 15.26 + k * ((16.16 - 15.26) / 13.0)
        pan_bus = -0.35 + 0.70 * (k / 13.0)
        mix_add(foley_bus, sfx_databus_tick(2150.0 + k * 75.0, pan=pan_bus, seed=810 + k), sec_to_idx(ts_bus), 0.16, 0.16)
    mix_add(foley_bus, sfx_pbr_jump_latch(), sec_to_idx(16.210), 0.46, 0.46)

    # 5. Mixer Broadcast Tally Phase 1 -> Phase 2 60 FPS Launch (b13.00 = 24.762 s)
    mix_add(foley_bus, sfx_mixer_phase2_launch(), bar_to_idx(13.00), 0.38, 0.38)

    # 6. ARC VERIFIED 72/72! Chime (b15.65 = 29.810 s) + SNES Cartridge Relay Click (b16.00 = 30.476 s)
    mix_add(foley_bus, sfx_verified_chime(), bar_to_idx(15.65), 0.50, 0.50)
    mix_add(foley_bus, sfx_cartridge_switch(), bar_to_idx(16.00), 0.72, 0.72)

    # 7. SHOWSTOPPER — 4-Rung Memory Collapse Ladder Cascade in DEAD SILENCE (b18.00 -> b18.18 LOCK!)
    mix_add(foley_bus, sfx_ram_collapse_cascade(), bar_to_idx(18.00), 0.94, 0.94)

    # 8. Act III VMU Transitions & Telemetry Foley:
    # b18.50: STN LCD wipe static whisper
    mix_add(foley_bus, sfx_lcd_wipe(), bar_to_idx(18.50), 0.38, 0.38)
    # b19.20 (36.571 s): Subtle 8-bit OOM crash buzz/thud as Transformer KV smashes 512 B LIMIT!
    mix_add(foley_bus, sfx_oom_buzz(), sec_to_idx(36.571), 0.34, 0.34)
    # b21.00 (40.000 s) & b22.00 (41.905 s): -25 ms pre-rolled polycarbonate tray slide -> dock snap dead-on +33 ms (frame 3 of trans_vmu_swap)!
    vmu_preroll = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=2100), bar_to_idx(21.00) - vmu_preroll, 0.48, 0.48)
    mix_add(foley_bus, sfx_vmu_swap(seed=2200), bar_to_idx(22.00) - vmu_preroll, 0.48, 0.48)

    # 9. Act IV Blueprint Reticle, $2106 Mosaic Crunch, Cyan Laser Slice & Boss 15-Bit Debris Crackle!
    mix_add(foley_bus, sfx_reticle_ping(), bar_to_idx(23.50), 0.34, 0.34)
    mix_add(foley_bus, sfx_mosaic_crunch(), bar_to_idx(24.00), 0.44, 0.44)
    mix_add(foley_bus, sfx_laser_slice(), bar_to_idx(24.50), 0.38, 0.38)
    mix_add(foley_bus, sfx_boss_debris_crackle(), bar_to_idx(26.25), 0.56, 0.56)
    mix_add(reverb_send, sfx_boss_debris_crackle(), bar_to_idx(26.25), 0.24, 0.24)

    # ------------------------------------------------------------------
    # 6. DIEGETIC HARDWARE WINDOWS (100% UNEDITED REAL SILICON AUDIO!)
    # ------------------------------------------------------------------
    print("[audio_engine v10] Step 4/5: Splicing real SNES S-DSP & frame-locked Dreamcast VMU hardware streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = bar_to_idx(18.0) - bar_to_idx(16.0)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.36 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.018 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, bar_to_idx(16.0), 1.0, 1.0)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, bar_to_idx(18.5), 0.92, 0.92)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, bar_to_idx(21.0), 0.88, 0.88)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, bar_to_idx(22.0), 0.84, 0.84)
    mix_add(reverb_send, vmu_bb, bar_to_idx(22.0), 0.24, 0.24)

    # ------------------------------------------------------------------
    # 7. PARALLEL DRUM PUNCH + SIDECHAIN + SURGICAL LOW-MID EQ + MASTERING
    # ------------------------------------------------------------------
    print("[audio_engine v10] Step 5/5: Parallel drum punch, sidechain, 310 Hz headroom carve & EBU R128 master...")
    sc_env = np.ones(TOTAL_N, dtype=np.float64)
    sc_len = int(0.155 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.052)
    duck_shape[: int(0.0035 * SR)] = np.linspace(1.0, 0.0, int(0.0035 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.72 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(TOTAL_N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    # Parallel New-York drum compression glue (+22% punch blended cleanly back into drum bus!)
    drum_raw = kick_bus + drums * 1.08
    drum_bus_punch = drum_raw + parallel_drum_glue(drum_raw) * 0.22

    # Surgical -1.8 dB low-mid headroom carve at 310 Hz on synth & reverb buses so foley & vocals slice cleanly!
    bass_sc = bass_bus * sc_env[:, None]
    synth_sc = peaking_eq(synth_bus * (0.22 + 0.78 * sc_env[:, None]), 310.0, -1.8, q=1.1)
    rev_ret = peaking_eq(apply_plate_reverb(reverb_send, rt60=1.30, predelay_ms=16.0) * 0.30, 310.0, -2.0, q=1.0)
    del_ret = apply_pingpong_delay(delay_send, delay_s=3.0 * STEP16, feedback=0.35, taps=6) * 0.34

    main_dry = drum_bus_punch + bass_sc * 0.90 + synth_sc * 1.16 + lead_bus * 1.12 + fx_bus
    main_wet = rev_ret * (0.40 + 0.60 * sc_env[:, None]) + del_ret

    # Surgical gates on main score (foley_bus & diegetic_bus stay 100% crisp and un-gated!)
    gate_dry = np.ones(TOTAL_N, dtype=np.float64)
    gate_wet = np.ones(TOTAL_N, dtype=np.float64)
    g_a0 = bar_to_idx(16.0) + int(0.042 * SR)
    g_a1 = bar_to_idx(18.5)
    fd_d = int(0.018 * SR)
    fd_w = int(0.110 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.5
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    g_b0 = bar_to_idx(23.5) + int(0.014 * SR)
    g_b1 = bar_to_idx(23.73)
    fg2 = int(0.010 * SR)
    for g in (gate_dry, gate_wet):
        g[g_b0 : g_b0 + fg2] = np.linspace(1.0, 0.0, fg2)
        g[g_b0 + fg2 : g_b1 - fg2] = 0.0
        g[g_b1 - fg2 : g_b1] = np.linspace(0.0, 1.0, fg2)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    # ---- Master Bus Polish ----
    lo = butter_filter(mix, "low", 130.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    air = butter_filter(mix, "high", 5200.0, order=2)
    mix = mix + air * 0.36

    mix = butter_filter(mix, "high", 30.0, order=2)
    mix = np.tanh(mix * 0.90) / math.tanh(0.90)

    end_f = int(0.025 * SR)
    mix[-end_f:] *= np.linspace(1.0, 0.0, end_f)[:, None]

    # 2-pass transparent EBU R128 mastering (-14.0 LUFS, -1.5 dBTP ceiling)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anach_master_v10_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", "loudnorm=I=-14:TP=-1.5:LRA=8:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP=-1.5:LRA=8:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{TOTAL_S:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != TOTAL_N:
        fixed = np.zeros((TOTAL_N, 2), dtype=np.float64)
        n_copy = min(TOTAL_N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine v10] Wrote {out_wav} ({TOTAL_N} samples = {TOTAL_N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


render_soundtrack_v9 = render_soundtrack_v10


# ===========================================================================
# v13 GRANDMASTER SOUNDTRACK ENGINE (#581 / #582)
# - Locked to v13 28.0-bar (53.333333 s @ 126.0 BPM) editorial pacing map
# - Genuine Act II harmonic & rhythmic gear-shift @ b7.0 (Fmaj9->G6/9->Em9->Am9,
#   French-House bouncy octave bass + sparkling stereo electro pluck-arp + shaker)
# - Kills 10s piezo alarm desert: sleek Teenage-Engineering Pocket-Operator minimal
#   sub-pulse + wood-clock + Juno pad under Act III (b18.0-21.5) + piezo EQ warmth
# - Dramatic 1.43s NAKED 1-bit Bytebeat solo (b21.50-22.25) -> stadium riser
#   through doubled 3-VMU Rack (b22.25-23.00) -> Act IV Finale Drop @ b23.50!
# - Writes ONLY *_v13.wav data assets & soundtrack_v13.wav (v5/v6/v9/v10 UNTOUCHED!)
# ===========================================================================
def _smooth_piezo_eq(stereo: np.ndarray) -> np.ndarray:
    """Warmly soften harsh 3-5 kHz piezo ear-bite (-3.2 dB @ 3.2 kHz + 3.4 kHz LPF) so VMU blips groove musically!"""
    y = peaking_eq(stereo, 3200.0, -3.2, q=1.15)
    return butter_filter(y, "low", 3400.0, order=2)


def generate_vmu_assets_v13() -> tuple[dict[str, Path], list[int]]:
    """Capture & render v13 frame-locked LC8670 assets (writes ONLY *_v13.wav — leaves v12 assets untouched!)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # ---- A. vmu_lm_audio_v13.wav (b18.0-20.0 = 2.0 bars = 3.809524 s; upvote @ t_norm=0.85 = +3.238 s = b19.70!) ----
    ssm_mod = _load_vmu_emu(REPO / "vmu/smol-language-model")
    rom_ssm = (REPO / "vmu/smol-language-model" / "rom" / "out" / "vmu_ssm.vms").read_bytes()
    emu1 = ssm_mod.VMUEmulator(rom_ssm)
    emu1.run(500_000)
    boot_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    r = emu1.state.ram[0]
    r[0x5E], r[0x5F], r[0x60], r[0x61], r[0x68] = 0xFE, 0xCA, 4, 1, 0
    emu1.set_buttons(ssm_mod.BTN_A)
    emu1.run(200_000_000)
    emu1.set_buttons(0)
    emu1.run(2000)
    gen_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    emu1.set_buttons(ssm_mod.BTN_UP)
    emu1.run(500_000)
    emu1.set_buttons(0)
    up_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]

    dur_lm = 2.0 * BAR
    buf_lm = np.zeros((int(round(dur_lm * SR)), 2), dtype=np.float64)
    for idx, t1lr in enumerate(boot_t1lr[:2]):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.036, amp=0.66)
        gl, gr = pan_gains(-0.18 if idx == 0 else 0.18)
        mix_add(buf_lm, blip, int((0.02 + idx * 0.062) * SR), gl, gr)
    tok_ticks = gen_t1lr[:-2] if len(gen_t1lr) > 2 else gen_t1lr
    n_tok = len(tok_ticks)
    for i, t1lr in enumerate(tok_ticks):
        ts = 0.34 + (i / max(1, n_tok)) * 2.74
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.024, amp=0.52)
        pan = -0.22 + 0.44 * (i / max(1, n_tok - 1))
        gl, gr = pan_gains(pan)
        mix_add(buf_lm, blip, int(ts * SR), gl, gr)
    buf_lm = _smooth_piezo_eq(buf_lm)
    # EXACT +3.238 s (t_norm = 0.85 -> b19.70 = 37.524 s): Real 2-note VMU Upvote Chirp!
    up_s = 0.85 * dur_lm
    for idx, t1lr in enumerate(up_t1lr[:2]):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.056, amp=0.92))
        gl, gr = pan_gains(-0.14 if idx == 0 else 0.14)
        mix_add(buf_lm, blip, int((up_s + idx * 0.080) * SR), gl, gr)

    p_lm = DATA_DIR / "vmu_lm_audio_v13.wav"
    write_wav_stereo(p_lm, buf_lm * 0.85)
    paths["vmu_lm"] = p_lm

    # ---- B. vmu_cats_audio_v13.wav (b20.0-21.0 = 1.0 bar = 1.904762 s; chime @ b20.66!) ----
    cat_mod = _load_vmu_emu(REPO / "vmu/image-gen")
    rom_cat = (REPO / "vmu/image-gen" / "rom" / "out" / "vmu_cats.vms").read_bytes()
    emu2 = cat_mod.VMUEmulator(rom_cat)
    emu2.run(500_000)
    emu2.state.buzz_count = 0
    emu2.set_buttons(cat_mod.BTN_A)
    emu2.run(200_000_000)
    cat_t1lr = [ev["t1lr"] for ev in emu2.buzz_events() if ev["on"]]
    tile_ticks = cat_t1lr[:24]
    cat_chime = cat_t1lr[24:26]

    dur_cats = 1.0 * BAR
    buf_cats = np.zeros((int(round(dur_cats * SR)), 2), dtype=np.float64)
    sweep_dur = 0.63 * BAR
    for i, t1lr in enumerate(tile_ticks):
        ts = 0.015 + (i / max(1, len(tile_ticks))) * sweep_dur
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.023, amp=0.52 + 0.008 * i)
        col = i % 6
        gl, gr = pan_gains(-0.36 + 0.72 * (col / 5.0))
        mix_add(buf_cats, blip, int(ts * SR), gl, gr)
    buf_cats = _smooth_piezo_eq(buf_cats)
    for idx, t1lr in enumerate(cat_chime):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.054, amp=0.88))
        gl, gr = pan_gains(-0.15 if idx == 0 else 0.15)
        mix_add(buf_cats, blip, int((0.66 * BAR + idx * 0.078) * SR), gl, gr)

    p_cats = DATA_DIR / "vmu_cats_audio_v13.wav"
    write_wav_stereo(p_cats, buf_cats * 0.85)
    paths["vmu_cats"] = p_cats

    # ---- C. vmu_bytebeat_riser_v13.wav (b21.0-23.0 = 2.0 bars = 3.809524 s; live Bytebeat @ EXACT 0.50*BAR = b21.50!) ----
    bb_mod = _load_vmu_emu(REPO / "vmu/code-gen")
    rom_bb = (REPO / "vmu/code-gen" / "rom" / "out" / "vmu_bytecode.vms").read_bytes()
    emu3 = bb_mod.VMUEmulator(rom_bb)
    emu3.run(500_000)
    emu3.set_buttons(bb_mod.BTN_A)
    emu3.run(80_000)
    emu3.set_buttons(0)
    emu3.state.buzz_count = 0
    emu3.run(37_000_000)
    n_ev = min(emu3.state.buzz_count, bb_mod.MAX_BUZZ_EVENTS)
    raw_evs = [
        (emu3.state.buzz_events[i].cycle, emu3.state.buzz_events[i].on, emu3.state.buzz_events[i].t1lr)
        for i in range(n_ev)
        if emu3.state.buzz_events[i].on
    ]
    dedup: list[tuple[int, int]] = []
    for cyc, _, t1lr in raw_evs:
        if not dedup or cyc - dedup[-1][0] > 1000:
            dedup.append((cyc, int(t1lr)))

    live_start = next((i for i, (_, t) in enumerate(dedup) if t <= 0x70), max(0, len(dedup) - 24))
    codegen_t1lrs = [t for _, t in dedup[: max(0, live_start - 2)]]
    bb_chime = [t for _, t in dedup[max(0, live_start - 2) : live_start]]
    if len(bb_chime) < 2:
        bb_chime = [0xA0, 0xC0]
    live_t1lrs = [t for _, t in dedup[live_start:]]
    peak_i = int(np.argmax([t1lr_to_hz(t) for t in live_t1lrs[:24]])) if live_t1lrs else 0
    upward_arc = live_t1lrs[: peak_i + 1]
    high_tail = [t for t in live_t1lrs[max(0, peak_i - 4) : peak_i + 1]]

    dur_bb = 2.0 * BAR
    n_bb = int(round(dur_bb * SR))
    buf_bb = np.zeros((n_bb, 2), dtype=np.float64)

    for i in range(7):
        t1lr = codegen_t1lrs[i % max(1, len(codegen_t1lrs))] if codegen_t1lrs else 0xB8
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.026, amp=0.60))
        gl, gr = pan_gains(-0.28 + 0.56 * (i / 6.0))
        mix_add(buf_bb, blip, int(round((0.02 + i * 0.112) * SR)), gl, gr)

    for idx, t1lr in enumerate(bb_chime[:2]):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.038, amp=0.78))
        gl, gr = pan_gains(-0.15 if idx == 0 else 0.15)
        mix_add(buf_bb, blip, int(round((0.43 * BAR + idx * 0.055) * SR)), gl, gr)

    riser_seq: list[float] = []
    for k in range(16):
        idx = min(len(upward_arc) - 1, int(round(k * (len(upward_arc) - 1) / 15.0)))
        riser_seq.append(t1lr_to_hz(upward_arc[idx]))
    top_hz = [t1lr_to_hz(t) for t in (high_tail if high_tail else [0xBE, 0xC3, 0xC7, 0xCA])]
    peak_hz = max(top_hz)
    riser_seq.extend([
        top_hz[-3] if len(top_hz) >= 3 else peak_hz * 0.90,
        top_hz[-2] if len(top_hz) >= 2 else peak_hz * 0.95,
        peak_hz,
        peak_hz * 1.03,
        peak_hz * 1.06,
        peak_hz * 1.09,
        peak_hz * 1.122,
        peak_hz * 1.189,
    ])

    start_bb = int(round(0.5 * BAR * SR))  # EXACT b21.50!
    n_cont = n_bb - start_bb
    freq_arr = np.empty(n_cont, dtype=np.float64)
    amp_arr = np.empty(n_cont, dtype=np.float64)
    step_samples = n_cont / len(riser_seq)
    for s_idx, hz in enumerate(riser_seq):
        i0 = int(round(s_idx * step_samples))
        i1 = int(round((s_idx + 1) * step_samples))
        freq_arr[i0:i1] = hz
        frac = s_idx / max(1, len(riser_seq) - 1)
        loc_t = np.linspace(0.0, 1.0, max(1, i1 - i0))
        gate = np.minimum(1.0, loc_t / 0.05) * (0.76 + 0.24 * np.exp(-loc_t * 3.6))
        if s_idx >= 16:
            gate *= 0.58 + 0.42 * np.where((loc_t * 2.0) % 1.0 < 0.72, 1.0, 0.22)
        amp_arr[i0:i1] = gate * (0.56 + 0.44 * frac)

    alpha_g = 1.0 - math.exp(-1.0 / (0.004 * SR))
    freq_sm = signal.lfilter([alpha_g], [1.0, -(1.0 - alpha_g)], freq_arr, zi=[freq_arr[0] * (1.0 - alpha_g)])[0]
    sq_l = polyblep_pulse(freq_sm, n_cont, pw=0.50) * amp_arr
    detune_mask = np.clip((np.arange(n_cont) / SR - 1.35) / 0.35, 0.0, 1.0)
    sq_r = polyblep_pulse(freq_sm * (1.0 + 0.005 * detune_mask), n_cont, pw=0.47) * amp_arr
    bp_l = peaking_eq(butter_filter(sq_l, "band", (500.0, 3000.0), order=2), 3000.0, -2.5, q=1.1)
    bp_r = peaking_eq(butter_filter(sq_r, "band", (500.0, 3000.0), order=2), 3000.0, -2.5, q=1.1)
    f_end = int(0.014 * SR)
    bp_l[-f_end:] *= np.linspace(1.0, 0.0, f_end)
    bp_r[-f_end:] *= np.linspace(1.0, 0.0, f_end)
    pk_bb = max(float(np.max(np.abs(bp_l))), float(np.max(np.abs(bp_r))), 1e-12)
    buf_bb[start_bb:, 0] += (bp_l / pk_bb) * 0.86
    buf_bb[start_bb:, 1] += (bp_r / pk_bb) * 0.86

    p_bb = DATA_DIR / "vmu_bytebeat_riser_v13.wav"
    write_wav_stereo(p_bb, buf_bb)
    paths["vmu_bytebeat"] = p_bb
    return paths, boot_t1lr


def synth_funk_electro_bass(midi: float, dur_s: float, accent: float = 0.85, slap_oct: bool = False) -> np.ndarray:
    """Act II (b7-15) Daft-Punk French-House tight bouncy octave synth bass — breaks Act I's rolling saw grind!"""
    n = int(round((dur_s + 0.032) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    atk = np.minimum(1.0, t / 0.0020)
    dec = 0.45 + 0.55 * np.exp(-t / (0.055 if slap_oct else 0.080))
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.012))
    env = atk * dec * rel
    env[-48:] *= np.linspace(1.0, 0.0, 48)

    sub = np.sin(2.0 * math.pi * hz * t) * env * 0.40
    hz_osc = hz if midi >= 42 else hz * 2.0
    # Phase-coherent L/R oscillators (tiny detune + aligned start phase -> ZERO mono cancellation!)
    osc_l = (
        0.55 * polyblep_pulse(hz_osc * 0.997, n, pw=0.34 if slap_oct else 0.42, phase0=0.14)
        + 0.45 * polyblep_saw(hz_osc * 1.002, n, phase0=0.45)
    )
    osc_r = (
        0.55 * polyblep_pulse(hz_osc * 1.003, n, pw=0.34 if slap_oct else 0.42, phase0=0.17)
        + 0.45 * polyblep_saw(hz_osc * 0.998, n, phase0=0.48)
    )
    fc_hi = (1750.0 + 1750.0 * accent) * (1.28 if slap_oct else 1.0)
    fc_lo = 280.0 + 150.0 * accent
    fc = fc_lo + (fc_hi - fc_lo) * np.exp(-t / 0.046)
    fl = np.tanh(filter_lpf_env(osc_l, fc, q=1.38, stages=2) * 1.65) * env * 0.76
    fr = np.tanh(filter_lpf_env(osc_r, fc, q=1.38, stages=2) * 1.65) * env * 0.76
    fl -= np.mean(fl)
    fr -= np.mean(fr)
    # 72% solid mono center + 28% lush analog stereo width -> rock-solid on iPhone mono AND wide on headphones!
    fm = 0.5 * (fl + fr)
    fs = 0.5 * (fl - fr) * 0.35
    return np.stack([sub + fm + fs, sub + fm - fs], axis=1)


def synth_electro_arp_pluck(midi: float, dur_s: float = 0.115, pan: float = 0.0, bright: float = 1.0) -> np.ndarray:
    """Act II sparkling Teenage-Engineering / Discovery stereo filtered electro pluck-arp."""
    n = int(round((dur_s + 0.085) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    raw = (
        0.52 * polyblep_pulse(hz * 0.997, n, pw=0.28, phase0=0.11)
        + 0.34 * polyblep_saw(hz * 1.003, n, phase0=0.53)
        + 0.14 * np.sin(2.0 * math.pi * hz * 2.0 * t)
    )
    fc = 460.0 + (3400.0 * bright) * np.exp(-t / 0.042)
    y = filter_lpf_env(raw, fc, q=1.18, stages=2)
    env = np.minimum(1.0, t / 0.0020) * (0.28 + 0.72 * np.exp(-t / 0.055)) * np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.030))
    env[-64:] *= np.linspace(1.0, 0.0, 64)
    y = butter_filter(y * env, "high", 320.0, order=2)
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def synth_shaker_16(accent: float = 0.7, seed: int = 440) -> np.ndarray:
    """Silky analog 16th-note air shaker giving Act II crisp forward propulsion."""
    n = int(round(0.032 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    wn = butter_filter(rng.standard_normal(n), "band", (6400.0, 15200.0), order=2)
    env = np.minimum(1.0, t / 0.0035) * np.exp(-t / 0.0095)
    y = wn * env
    return y / (np.max(np.abs(y)) + 1e-12) * accent


def synth_po_sub_pulse(midi: float, dur_s: float = 0.24, accent: float = 0.85, phone_warm: bool = False) -> np.ndarray:
    """Act III Teenage-Engineering Pocket-Operator warm sub-pulse (audible on headphones AND 220Hz iPhone speakers!)."""
    n = int(round((dur_s + 0.055) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    atk = np.minimum(1.0, t / 0.004)
    dec = 0.42 + 0.58 * np.exp(-t / 0.11)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.030))
    env = atk * dec * rel
    env[-64:] *= np.linspace(1.0, 0.0, 64)
    # Deep velvet fundamental + warm plucky woody 2nd/3rd/4th/5th harmonics (220-780 Hz!) so tiny phone speakers groove clearly!
    w_boost = 1.48 if phone_warm else 1.0
    sig = (
        np.sin(2.0 * math.pi * hz * t) * (0.50 if phone_warm else 0.56)
        + np.sin(2.0 * math.pi * hz * 2.0 * t) * 0.34 * w_boost * np.exp(-t / 0.14)
        + np.sin(2.0 * math.pi * hz * 3.0 * t) * 0.22 * w_boost * accent * np.exp(-t / 0.090)
        + np.sin(2.0 * math.pi * hz * 4.0 * t) * 0.26 * w_boost * accent * np.exp(-t / 0.075)
        + np.sin(2.0 * math.pi * hz * 5.0 * t) * 0.16 * w_boost * accent * np.exp(-t / 0.055)
    )
    y = np.tanh(sig * 1.34) / math.tanh(1.34) * env
    y = butter_filter(y, "low", 860.0 if phone_warm else 680.0, order=2)
    return np.stack([y, y], axis=1)


def synth_po_kalimba_chord(midis: Sequence[float], dur_s: float = 0.42, seed: int = 910) -> np.ndarray:
    """Act III Teenage-Engineering OP-1 / Pocket-Operator soft wooden Rhodes-kalimba chord-tick on Beat 1."""
    n = int(round((dur_s + 0.24) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    acc = np.zeros((n, 2), dtype=np.float64)
    for idx, m in enumerate(midis):
        hz = midi_to_hz(m)
        ph = 2.0 * math.pi * hz * t + rng.uniform(0.0, 0.15)
        # Warm wooden kalimba mallet pluck + soft glassy FM tine
        tine = 0.95 * np.exp(-t / 0.026)
        v = (
            np.sin(ph + tine * np.sin(2.0 * ph)) * 0.74
            + np.sin(2.0 * ph) * 0.20 * np.exp(-t / 0.048)
        )
        pan = -0.34 + 0.68 * (idx / max(1, len(midis) - 1))
        gl, gr = pan_gains(pan)
        acc[:, 0] += v * gl
        acc[:, 1] += v * gr
    acc /= max(1.0, len(midis) * 0.68)
    env = np.minimum(1.0, t / 0.0025) * (0.20 + 0.80 * np.exp(-t / 0.11)) * np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.085))
    env[-128:] *= np.linspace(1.0, 0.0, 128)
    out = acc * env[:, None]
    return butter_filter(out, "band", (260.0, 2600.0), order=2)


def synth_po_wood_clock(pitch_hz: float = 780.0, pan: float = 0.0, seed: int = 480) -> np.ndarray:
    """Act III soft tactile Teenage-Engineering Pocket-Operator wooden clock micro-tick (zero harshness!)."""
    n = int(round(0.022 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    wood = np.sin(2.0 * math.pi * pitch_hz * t) * np.exp(-t / 0.0042) * 0.72
    body = np.sin(2.0 * math.pi * (pitch_hz * 0.54) * t) * np.exp(-t / 0.0055) * 0.40
    tap = butter_filter(rng.standard_normal(n), "band", (1100.0, 2800.0), order=2) * np.exp(-t / 0.0020) * 0.35
    y = wood + body + tap
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def synth_po_muted_kick() -> np.ndarray:
    """Act III velvety muted thumb-kick with warm 680 Hz woody knock so phones feel the groove without masking VMU audio."""
    n = int(round(0.20 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = 48.0 + 78.0 * np.exp(-t / 0.015)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    sub = np.sin(ph) * (1.0 - np.exp(-t / 0.002)) * np.exp(-t / 0.072) * 0.85
    knock = np.sin(2.0 * math.pi * 240.0 * t) * np.exp(-t / 0.012) * 0.36
    tap = np.sin(2.0 * math.pi * 680.0 * t) * np.exp(-t / 0.0045) * 0.22
    y = butter_filter(np.tanh((sub + knock + tap) * 1.25), "low", 950.0, order=2)
    y[-96:] *= np.linspace(1.0, 0.0, 96)
    return y / (np.max(np.abs(y)) + 1e-12)


def sfx_vmu_tease_chirp(boot_t1lr: Sequence[int]) -> np.ndarray:
    """b1.50 Cold Open 3-Era Shock-Tease: Crisp authentic 2-note Dreamcast VMU piezo chirp!"""
    n = int(round(0.24 * SR))
    out = np.zeros((n, 2), dtype=np.float64)
    pair = list(boot_t1lr[:2]) if len(boot_t1lr) >= 2 else [0xA8, 0xC4]
    for idx, t1lr in enumerate(pair):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.052, amp=0.95))
        gl, gr = pan_gains(-0.22 if idx == 0 else 0.22)
        mix_add(out, blip, int(round((0.008 + idx * 0.076) * SR)), gl, gr)
    return out / (np.max(np.abs(out)) + 1e-12)


def sfx_ram_collapse_cascade_v13() -> np.ndarray:
    """b17.00-18.00 (DOUBLED 1.905 s SLAM!): 4 dramatic descending era hardware hits spaced EXACTLY 342.9 ms (0.18 bar):
      0.000 s (32.381 s, t=0.00): 80 GB H100 — heavy datacenter server breaker relay thump
      0.343 s (32.724 s, t=0.18):  8 MB i386 — crisp hollow beige AT switch clack
      0.686 s (33.067 s, t=0.36): 64 KB SNES — sharp plastic cartridge detent click
      1.029 s (33.410 s, t=0.54 = b17.54 LOCK!): 512 B VMU — iconic Dreamcast piezo beep + massive chest sub-thud!
    """
    step_s = 0.18 * BAR
    n_tot = int(round(1.60 * SR))
    out = np.zeros((n_tot, 2), dtype=np.float64)
    rng = np.random.default_rng(513)

    n0 = int(0.085 * SR)
    t0 = np.arange(n0) / SR
    r0 = (
        np.sin(2.0 * math.pi * (76.0 + 78.0 * np.exp(-t0 / 0.009)) * t0) * np.exp(-t0 / 0.028) * 0.85
        + np.sin(2.0 * math.pi * 245.0 * t0) * np.exp(-t0 / 0.011) * 0.48
        + butter_filter(rng.standard_normal(n0), "band", (900.0, 2800.0), order=2) * np.exp(-t0 / 0.0050) * 0.62
        + butter_filter(rng.standard_normal(n0), "band", (1800.0, 6500.0), order=2) * np.exp(-t0 / 0.0030) * 0.58
    )
    r0 /= np.max(np.abs(r0)) + 1e-12
    mix_add(out, r0, 0, 0.86, 0.86)

    n1 = int(0.058 * SR)
    t1 = np.arange(n1) / SR
    r1 = (
        np.sin(2.0 * math.pi * 310.0 * t1) * np.exp(-t1 / 0.008) * 0.60
        + butter_filter(rng.standard_normal(n1), "band", (1600.0, 5200.0), order=2) * np.exp(-t1 / 0.0034) * 0.86
        + butter_filter(rng.standard_normal(n1), "band", (2400.0, 7800.0), order=2) * np.exp(-t1 / 0.0024) * 0.56
    )
    r1 /= np.max(np.abs(r1)) + 1e-12
    mix_add(out, r1, int(round(1 * step_s * SR)), 0.90, 0.90)

    r2 = sfx_cartridge_switch()
    mix_add(out, r2, int(round(2 * step_s * SR)), 0.88, 0.88)

    i_lock = int(round(3 * step_s * SR))
    vmu_beep = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(0xC4), dur_s=0.072, amp=1.0))
    n_th = int(0.24 * SR)
    t_th = np.arange(n_th) / SR
    thud = np.sin(2.0 * math.pi * (42.0 + 58.0 * np.exp(-t_th / 0.018)) * t_th) * np.exp(-t_th / 0.068)
    thud = np.tanh(thud * 1.48) / math.tanh(1.48)
    mix_add(out, thud, i_lock, 0.86, 0.86)
    mix_add(out, vmu_beep, i_lock, 0.96, 0.96)
    return out


def sfx_bar_wall_slam(pitch_hz: float = 185.0, seed: int = 3861) -> np.ndarray:
    """v16: Subtle tactile mechanical gauge-stop tick on Solo 386 Memory Wall red bar slams (t=0.24, t=0.44)."""
    n = int(round(0.036 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    thump = np.sin(2.0 * math.pi * (pitch_hz + 95.0 * np.exp(-t / 0.005)) * t) * np.exp(-t / 0.009) * 0.74
    click = butter_filter(rng.standard_normal(n), "band", (1700.0, 5800.0), order=2) * np.exp(-t / 0.0028) * 0.68
    y = thump + click
    y /= np.max(np.abs(y)) + 1e-12
    # Right-panned (+0.36) to match right-hand 8 MB MEMORY WALL bay!
    gl, gr = pan_gains(0.36)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_emerald_lock_ping() -> np.ndarray:
    """v16: Crisp glassy emerald lock ping on Solo 386 Bar 3 '4-BIT NF4 FITS! · 798 KB FREE' (t=0.68 = 10.514 s)."""
    n = int(round(0.14 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(3868)
    # In-key A5 (880 Hz) + E6 (1318.5 Hz) crisp glass confirmation + micro-detent
    bell = (
        np.sin(2.0 * math.pi * 880.0 * t) * 0.58 * np.exp(-t / 0.048)
        + np.sin(2.0 * math.pi * 1318.5 * t) * 0.42 * np.exp(-t / 0.036)
        + np.sin(2.0 * math.pi * 2637.0 * t) * 0.14 * np.exp(-t / 0.018)
    ) * np.minimum(1.0, t / 0.0018)
    detent = butter_filter(rng.standard_normal(n), "band", (2600.0, 8200.0), order=2) * np.exp(-t / 0.0022) * 0.48
    y = bell + detent
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(0.36)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_gold_sheen_glint() -> np.ndarray:
    """v16: Whisper-delicate 165 ms crystalline E6/A6/B6/E7 specular halo panning L->R across b27.50 Outro gold sheen!"""
    n = int(round(0.165 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    u = np.linspace(0.0, 1.0, n)
    rng = np.random.default_rng(2750)
    # In-key Am9 upper crystalline partials shimmering delicately across the specular glint
    shim = (
        np.sin(2.0 * math.pi * 1318.5 * t) * 0.36
        + np.sin(2.0 * math.pi * 1760.0 * t) * 0.32
        + np.sin(2.0 * math.pi * 1975.5 * t) * 0.22
        + np.sin(2.0 * math.pi * 2637.0 * t) * 0.16
    )
    air = butter_filter(rng.standard_normal(n), "band", (4800.0, 11800.0), order=2) * 0.16
    env = (np.sin(math.pi * u) ** 1.35) * np.exp(-t / 0.115)
    y = (shim + air) * env
    y /= np.max(np.abs(y)) + 1e-12
    # Sweep cleanly L -> R (-0.78 -> +0.78) in 1:1 lockstep with Outro top-border specular sweep!
    pan = -0.78 + 1.56 * u
    ang = (pan + 1.0) * 0.25 * math.pi
    return np.stack([y * np.cos(ang), y * np.sin(ang)], axis=1)


# Act II v13 bright lifting harmonic cycle (b7-14: Fmaj9 -> G6/9 -> Em9 -> Am9!)
ACT2_V13_BASS = [29, 31, 28, 33]
ACT2_V13_CHORDS = [
    [53, 57, 60, 64, 67],  # Fmaj9 (bright upward lift on b7.0!)
    [55, 59, 62, 64, 69],  # G6/9
    [52, 55, 59, 62, 67],  # Em9
    [57, 60, 64, 67, 71],  # Am9
]
ACT2_V13_ARPS: list[list[tuple[int, int]]] = [
    [(0, 64), (2, 67), (3, 72), (6, 69), (8, 67), (10, 72), (11, 76), (14, 72)],  # Fmaj9 sparkle
    [(0, 62), (2, 67), (3, 71), (6, 69), (8, 67), (10, 71), (11, 74), (14, 71)],  # G6/9 sparkle
    [(0, 64), (2, 67), (3, 71), (6, 74), (8, 71), (10, 67), (11, 71), (14, 67)],  # Em9 sparkle
    [(0, 64), (2, 69), (3, 72), (6, 71), (8, 69), (10, 72), (11, 76), (14, 74)],  # Am9 turnaround
]
ACT1_V13_LEAD: dict[int, list[tuple[int, int, float, int | None]]] = {
    4: [(8, 69, 3.5, None), (12, 72, 3.2, 69)],
    5: [(0, 74, 5.5, 72), (8, 71, 4.5, 74)],
    6: [(0, 76, 4.5, 71), (6, 74, 3.5, 76), (10, 76, 4.0, 74)],  # Lifts cleanly into b7 Fmaj9!
}
# NEW v15: Act II 2nd-Half Hero Counter-Hook (b11.5-14.5: Mixer 60 FPS -> Peak Arcade -> Mini-ARC 72/72 payoff!)
ACT2_V15_HERO_HOOK: dict[int, list[tuple[int, int, float, int | None]]] = {
    11: [(8, 72, 3.5, None), (12, 76, 3.5, 72)],                                  # C5 -> E5 entering Mixer!
    12: [(0, 79, 5.5, 76), (6, 81, 3.5, 79), (10, 79, 5.0, 81)],                  # G5 -> A5 -> G5 soaring on Mixer Phase 2 60 FPS!
    13: [(0, 83, 4.5, 79), (6, 79, 3.5, 83), (10, 76, 4.5, 79)],                  # B5 -> G5 -> E5 flying over Arcade & Mini-ARC!
    14: [(0, 81, 4.5, 76), (6, 79, 3.0, 81), (10, 76, 2.2, 79)],                  # A5 -> G5 -> E5 resolving into ARC 72/72 chime!
}


def render_soundtrack_v13(
    out_wav: Path | None = None,
    v14_polish: bool = False,
    v15_polish: bool = False,
    v16_polish: bool = False,
) -> Path:
    if v16_polish:
        v15_polish = True
    if v15_polish:
        v14_polish = True
    ver_tag = "v16" if v16_polish else ("v15" if v15_polish else ("v14" if v14_polish else "v13"))
    if out_wav is None:
        out_wav = OUT_DIR / f"soundtrack_{ver_tag}.wav"

    print(f"[audio_engine {ver_tag}] Step 1/5: Extracting/loading frame-locked v13 LC8670 Dreamcast VMU assets...")
    vmu_paths, boot_t1lr = generate_vmu_assets_v13()
    for k, p in vmu_paths.items():
        print(f"  ready {p} ({p.stat().st_size // 1024} KB)")

    print(f"[audio_engine {ver_tag}] Step 2/5: Composing 28-bar {ver_tag} score (Act II 2-stage arc + Pocket-Operator Act III + Finale)...")
    drums = np.zeros((TOTAL_N, 2), dtype=np.float64)
    kick_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    bass_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    synth_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    lead_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)
    reverb_send = np.zeros((TOTAL_N, 2), dtype=np.float64)
    delay_send = np.zeros((TOTAL_N, 2), dtype=np.float64)
    fx_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)        # musical risers & sub-drops (gated during windows)
    foley_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)     # crisp tactile hardware foley (NEVER gated!)
    diegetic_bus = np.zeros((TOTAL_N, 2), dtype=np.float64)  # real SNES + real VMU piezo audio

    kick_main = synth_kick_v6(dur_s=0.28, punch=1.10)
    kick_po = synth_po_muted_kick()
    snare_big = synth_snare_v6(dur_s=0.28, gated_room=True, seed=206)
    snare_tight = synth_snare_v6(dur_s=0.14, gated_room=False, seed=219)
    ch_hat = synth_hat(open_hat=False, seed=306)
    op_hat = synth_hat(open_hat=True, seed=312)
    shaker_hi = synth_shaker_16(0.75, seed=441)
    shaker_lo = synth_shaker_16(0.42, seed=442)
    perc_hi = synth_perc_tick(1420.0, seed=406)
    perc_lo = synth_perc_tick(960.0, seed=412)
    wood_hi = synth_po_wood_clock(840.0, pan=0.26, seed=481)
    wood_lo = synth_po_wood_clock(660.0, pan=-0.26, seed=482)
    tom_hi = synth_tom(190.0, 112.0, 0.16)
    tom_lo = synth_tom(134.0, 68.0, 0.22)
    crash = synth_crash(1.50, seed=506)

    kick_hits: list[tuple[int, float]] = []

    def step_idx(bar: float, step16: int, swing: bool = False) -> int:
        t_s = bar * BAR + step16 * STEP16
        if swing and (step16 % 2 == 1):
            t_s += 0.036 * STEP16
        return int(round(t_s * SR))

    # ------------------------------------------------------------------
    # BARS 0..22: Cold Open (0-2), Act I (2-7), Act II Gear-Shift (7-15),
    #             SNES Live (15-17), RAM Cascade (17-18), Act III VMU (18-23)
    # ------------------------------------------------------------------
    hat_vel_grid = [0.40, 0.24, 0.72, 0.28, 0.42, 0.24, 0.72, 0.32,
                    0.40, 0.24, 0.74, 0.28, 0.42, 0.24, 0.76, 0.34]

    for bar in range(23):
        is_cold_open = bar in (0, 1)
        is_act1 = bar in (2, 3, 4, 5, 6)
        is_act2 = bar in (7, 8, 9, 10, 11, 12, 13, 14)
        is_snes_or_ram = bar in (15, 16, 17)
        is_vmu_act = bar in (18, 19, 20, 21, 22)

        if is_snes_or_ram:
            continue

        # ==============================================================
        # COLD OPEN (b0-2) & ACT I (b2-7): Warm Moog Electro + Rhodes + Singing Lead
        # ==============================================================
        if is_cold_open or is_act1:
            act1_roots = {0: 33, 1: 31, 2: 33, 3: 31, 4: 29, 5: 26, 6: 28}
            act1_chords = {
                0: PROG_CHORDS[0],               # Am9
                1: PROG_CHORDS[1],               # G6 -> Fmaj9 on b1.5
                2: PROG_CHORDS[0],               # Am9
                3: PROG_CHORDS[1],               # G6
                4: PROG_CHORDS[2],               # Fmaj9
                5: PROG_CHORDS[3],               # Dm9
                6: [52, 55, 59, 62, 67],         # Em9 -> lifts stepwise into b7 Fmaj9!
            }
            root_sub = act1_roots[bar]
            chord = act1_chords[bar]
            energy = 1.00 if is_cold_open else (0.94 if bar in (2, 3, 4) else 0.99)

            # Drums
            for s16 in range(16):
                # Pull kick/snare back briefly at b1.50 (step 8-9) so VMU Shock-Tease chirp pops crystal clear!
                if bar == 1 and s16 in (8, 9):
                    continue
                idx = step_idx(bar, s16, swing=(s16 % 2 == 1))
                if s16 in (0, 4, 8, 12):
                    gk = (0.76 if s16 in (0, 8) else 0.70) * energy
                    mix_add(kick_bus, kick_main, idx, gk, gk)
                    kick_hits.append((idx, min(1.0, gk * 1.32)))
                if s16 in (4, 12) and not (bar == 1 and s16 == 12) and not (bar == 6 and s16 == 12):
                    gs = 1.16 * energy
                    mix_add(drums, snare_big, idx, gs, gs)
                    mix_add(reverb_send, snare_big, idx, gs * 0.36, gs * 0.36)
                if s16 in (2, 10) and (is_cold_open or bar >= 5):
                    gh = 0.56 * energy
                    gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                    mix_add(drums, op_hat, idx, gh * gl, gh * gr)
                else:
                    if (s16 % 2 == 1) and bar in (2, 3):
                        continue
                    gh = hat_vel_grid[s16] * 0.65 * energy
                    gl, gr = pan_gains(-0.24 if s16 % 2 == 0 else 0.24)
                    mix_add(drums, ch_hat, idx, gh * gl, gh * gr)

            if bar == 1:
                for k, s16 in enumerate([10, 12, 13, 14, 15]):
                    g = 0.50 + 0.13 * k
                    mix_add(drums, snare_tight if k < 3 else tom_hi, step_idx(1, s16), g, g)
            if bar == 6:
                # Exciting upward transition fill launching into Act II Gear-Shift @ b7.0!
                mix_add(drums, snare_tight, step_idx(6, 12), 0.74, 0.74)
                mix_add(drums, snare_tight, step_idx(6, 13), 0.82, 0.82)
                mix_add(drums, tom_hi, step_idx(6, 14), 0.90, 0.72)
                mix_add(drums, tom_lo, step_idx(6, 15), 0.76, 0.98)
            if bar == 2:
                mix_add(drums, crash, step_idx(2, 0), 0.72, 0.72)
                mix_add(reverb_send, crash, step_idx(2, 0), 0.42, 0.42)

            # Rolling Moog Bass (with Cold Open mobile mid-growl)
            gain_b = 0.86 if is_cold_open else 0.80
            growl = 1.24 if is_cold_open else 1.04
            for s16 in range(16):
                if bar == 1 and s16 in (8, 9):
                    continue
                if bar == 2 and s16 < 8:
                    continue
                cur_root = 29 if (bar == 1 and s16 >= 10) else root_sub
                if is_cold_open and s16 in (3, 10, 14):
                    m_b = cur_root + 12
                    acc = 0.94
                elif s16 == 15:
                    m_b = cur_root + 2
                    acc = 0.72
                else:
                    m_b = cur_root
                    acc = 0.86 if (s16 % 4 == 2) else (0.70 if s16 % 4 == 0 else 0.48)
                if bar in (2, 3, 4) and (s16 % 2 == 1) and s16 != 15:
                    continue
                dur_st = 1.55 if (bar in (2, 3, 4) and s16 % 2 == 0) else 0.92
                b_n = synth_moog_bass(m_b, dur_st * STEP16, accent=acc, mid_growl=growl)
                mix_add(bass_bus, b_n, step_idx(bar, s16), gain_b, gain_b)

            # Chords & Rhodes
            if bar == 0:
                for s16, d_b, br in [(0, 1.5, 0.88), (6, 1.8, 0.95), (14, 0.6, 1.05)]:
                    ch = synth_supersaw_chord(PROG_CHORDS[0], d_b * BEAT, mode="stab", bright=br, seed=700 + s16)
                    mix_add(synth_bus, ch, step_idx(0, s16), 0.72, 0.72)
                    mix_add(reverb_send, ch, step_idx(0, s16), 0.42, 0.42)
            elif bar == 1:
                ch0 = synth_supersaw_chord(PROG_CHORDS[1], 1.7 * BEAT, mode="stab", bright=0.96, seed=710)
                mix_add(synth_bus, ch0, step_idx(1, 0), 0.72, 0.72)
                mix_add(reverb_send, ch0, step_idx(1, 0), 0.42, 0.42)
                for k, s16 in enumerate([10, 12, 14]):
                    chb = synth_supersaw_chord(PROG_CHORDS[2], 0.45 * BEAT, mode="stab", bright=1.08 + 0.08 * k, seed=711 + k)
                    mix_add(synth_bus, chb, step_idx(1, s16), 0.60, 0.60)
                    mix_add(reverb_send, chb, step_idx(1, s16), 0.34, 0.34)
            elif bar == 2:
                ch_sw = synth_supersaw_chord(PROG_CHORDS[0], 3.4 * BEAT, mode="climax", bright=0.92, seed=720)
                mix_add(synth_bus, ch_sw, step_idx(2, 0), 0.66, 0.66)
                mix_add(reverb_send, ch_sw, step_idx(2, 0), 0.48, 0.48)
                rh = synth_rhodes_poly(PROG_CHORDS[0], 2.2 * BEAT, bright=1.05, seed=820)
                mix_add(synth_bus, rh, step_idx(2, 0), 0.64, 0.64)
                mix_add(delay_send, rh, step_idx(2, 0), 0.34, 0.34)
            elif bar in (3, 4):
                for s16, d_b in [(0, 1.3), (6, 1.6), (12, 0.9)]:
                    rh = synth_rhodes_poly(chord, d_b * BEAT, bright=1.0, seed=830 + bar * 4 + s16)
                    mix_add(synth_bus, rh, step_idx(bar, s16), 0.64, 0.64)
                    mix_add(reverb_send, rh, step_idx(bar, s16), 0.34, 0.34)
                    mix_add(delay_send, rh, step_idx(bar, s16), 0.28, 0.28)
            else:  # b5, b6
                ch = synth_supersaw_chord(chord, 3.5 * BEAT, mode="pad", bright=0.82 + 0.12 * (bar - 5), seed=740 + bar)
                mix_add(synth_bus, ch, step_idx(bar, 0), 0.56, 0.56)
                mix_add(reverb_send, ch, step_idx(bar, 0), 0.38, 0.38)
                rh = synth_rhodes_poly(chord, 1.8 * BEAT, bright=0.96, seed=840 + bar)
                mix_add(synth_bus, rh, step_idx(bar, 0), 0.40, 0.40)

            # Act I Singing Lead
            if bar in ACT1_V13_LEAD:
                for s16, m_n, d_st, g_from in ACT1_V13_LEAD[bar]:
                    ld = synth_warm_analog_lead(m_n, d_st * STEP16, bright=0.92, glide_from=g_from)
                    idx = step_idx(bar, s16)
                    mix_add(lead_bus, ld, idx, 0.48, 0.48)
                    mix_add(delay_send, ld, idx, 0.22, 0.22)
                    mix_add(reverb_send, ld, idx, 0.16, 0.16)

        # ==============================================================
        # ACT II (b7-14): GENUINE MUSICAL GEAR-SHIFT!
        # Bright Fmaj9->G6/9->Em9->Am9 lift + French-House Octave Bass +
        # Sparkling Stereo Electro Pluck-Arp + 16th Air Shaker + Rim Perc!
        # ==============================================================
        elif is_act2:
            a2_idx = (bar - 7) % 4
            root_sub = ACT2_V13_BASS[a2_idx]
            chord = ACT2_V13_CHORDS[a2_idx]
            second_half = bar >= 11
            energy = 1.06 if second_half else 1.00

            # Drums: Tighter, brighter, hyper-kinetic "AI writing live code" groove!
            for s16 in range(16):
                if bar == 14 and s16 >= 12:
                    continue
                idx = step_idx(bar, s16, swing=(s16 % 2 == 1))
                is_kick = s16 in (0, 4, 8, 12) or (bar % 2 == 0 and s16 == 14 and bar != 14)
                if is_kick:
                    gk = (0.76 if s16 in (0, 8) else 0.70) * energy
                    if s16 == 14:
                        gk *= 0.66
                    mix_add(kick_bus, kick_main, idx, gk, gk)
                    kick_hits.append((idx, min(1.0, gk * 1.32)))
                if s16 in (4, 12):
                    gs = 1.12 * energy
                    mix_add(drums, snare_big, idx, gs, gs)
                    mix_add(reverb_send, snare_big, idx, gs * 0.34, gs * 0.34)
                # Silky 16th-note air shaker (signature Act II rhythmic lift!)
                shk = shaker_hi if s16 in (2, 6, 10, 14) else shaker_lo
                gl_s, gr_s = pan_gains(0.38 if s16 % 2 == 0 else -0.38)
                mix_add(drums, shk, idx, 0.36 * energy * gl_s, 0.36 * energy * gr_s)
                # Open hats on offbeats + closed hats
                if s16 in (2, 10):
                    gh = 0.56 * energy
                    gl, gr = pan_gains(-0.34 if s16 == 2 else 0.34)
                    mix_add(drums, op_hat, idx, gh * gl, gh * gr)
                elif s16 in (0, 4, 6, 8, 12, 14):
                    gh = 0.42 * energy
                    gl, gr = pan_gains(0.24 if s16 % 4 == 0 else -0.24)
                    mix_add(drums, ch_hat, idx, gh * gl, gh * gr)
                # Syncopated rim/clav percussion accents (3, 7, 11, 15)
                if s16 in (3, 7, 11, 15):
                    gp = 0.30 * energy
                    gl, gr = pan_gains(-0.52 if s16 in (3, 11) else 0.52)
                    mix_add(drums, perc_hi if s16 in (7, 15) else perc_lo, idx, gp * gl, gp * gr)

            # Act II signature drum fills & crashes
            if bar in (7, 11):
                mix_add(drums, crash, step_idx(bar, 0), 0.72, 0.72)
                mix_add(reverb_send, crash, step_idx(bar, 0), 0.44, 0.44)
            if bar == 9:
                for k, s16 in enumerate([4, 5, 6, 7]):
                    g = 0.36 + 0.14 * k
                    mix_add(drums, snare_tight, step_idx(9, s16), g, g)
            if bar == 11:
                for k, s16 in enumerate([4, 6, 7]):
                    g = 0.44 + 0.16 * k
                    mix_add(drums, snare_tight, step_idx(11, s16), g, g)
            if bar == 14:
                # Crisp brake into Live SNES Music @ b15.0!
                for k, s16 in enumerate([8, 10, 12, 13]):
                    g = 0.42 + 0.18 * k
                    mix_add(drums, snare_tight, step_idx(14, s16), g, g)

            # Bouncy Daft-Punk French-House Octave Synth Bass (clean breathing pockets!)
            bass_pattern = [
                (0, 0, 1.35, 0.90, False),
                (2, 0, 0.75, 0.78, False),
                (3, 12, 0.95, 1.05, True),
                (6, 0, 1.15, 0.85, False),
                (8, 0, 1.25, 0.92, False),
                (10, 12, 0.95, 1.08, True),
                (12, 0, 0.90, 0.84, False),
                (14, 12, 0.85, 1.06, True),
                (15, 2 if a2_idx != 3 else -2, 0.75, 0.80, False),
            ]
            act2_bass_g = 0.99 if v14_polish else 0.86
            for s16, semi, d_st, acc, is_slap in bass_pattern:
                if bar == 14 and s16 >= 12:
                    continue
                cur_r = 31 if (a2_idx == 3 and s16 >= 12) else root_sub
                bn = synth_funk_electro_bass(cur_r + semi, d_st * STEP16, accent=acc, slap_oct=is_slap)
                mix_add(bass_bus, bn, step_idx(bar, s16, swing=True), act2_bass_g * energy, act2_bass_g * energy)

            # Bright Filtered Synthwave Chord Stabs (with 2x2 Blitz 4-quad stabs on b9.50..10.25!)
            ch_lift = 1.14 if v14_polish else 1.0
            if bar == 9:
                ch0 = synth_supersaw_chord(chord, 1.4 * BEAT, mode="stab", bright=1.08, seed=750)
                mix_add(synth_bus, ch0, step_idx(9, 0), 0.60 * ch_lift, 0.60 * ch_lift)
                for k, s16 in enumerate([8, 12]):
                    chq = synth_supersaw_chord(chord, 0.50 * BEAT, mode="stab", bright=1.22, seed=751 + k)
                    mix_add(synth_bus, chq, step_idx(9, s16), 0.68 * ch_lift, 0.68 * ch_lift)
                    mix_add(reverb_send, chq, step_idx(9, s16), 0.36, 0.36)
                    mix_add(fx_bus, perc_hi, step_idx(9, s16), 0.44, 0.44)
            elif bar == 10:
                for k, s16 in enumerate([0, 4]):
                    chq = synth_supersaw_chord(chord, 0.50 * BEAT, mode="stab", bright=1.26, seed=755 + k)
                    mix_add(synth_bus, chq, step_idx(10, s16), 0.72 * ch_lift, 0.72 * ch_lift)
                    mix_add(reverb_send, chq, step_idx(10, s16), 0.38, 0.38)
                    mix_add(fx_bus, perc_hi, step_idx(10, s16), 0.46, 0.46)
                ch_t = synth_supersaw_chord(chord, 1.7 * BEAT, mode="stab", bright=1.12, seed=759)
                mix_add(synth_bus, ch_t, step_idx(10, 8), 0.62 * ch_lift, 0.62 * ch_lift)
            else:
                stab_pts = [(0, 1.25), (6, 1.40), (12, 0.85)] if bar != 14 else [(0, 1.25), (6, 1.05)]
                for s16, d_b in stab_pts:
                    ch = synth_supersaw_chord(chord, d_b * BEAT, mode="stab", bright=1.14 if second_half else 1.04, seed=760 + bar * 4 + s16)
                    mix_add(synth_bus, ch, step_idx(bar, s16), 0.58 * ch_lift, 0.58 * ch_lift)
                    mix_add(reverb_send, ch, step_idx(bar, s16), 0.34, 0.34)
                if bar == 12:
                    # Extra glassy Rhodes lift on b12.00 Mixer Phase 2 60 FPS launch!
                    rh2 = synth_rhodes_poly(chord, 1.8 * BEAT, bright=1.16, seed=862)
                    mix_add(synth_bus, rh2, step_idx(12, 0), 0.56 * ch_lift, 0.56 * ch_lift)
                    mix_add(delay_send, rh2, step_idx(12, 0), 0.30, 0.30)

            # Sparkling Syncopated Stereo Electro Pluck-Arp (the undeniable Act II melodic hook!)
            arp_g = 0.72 if v15_polish else (0.60 if v14_polish else 0.56)
            for p_i, (s16, m_p) in enumerate(ACT2_V13_ARPS[a2_idx]):
                if bar == 14 and s16 >= 12:
                    continue
                if bar == 10 and s16 < 8:
                    continue
                pan = -0.46 if (p_i % 2 == 0) else 0.46
                arp_m = m_p + (12 if (second_half and p_i in (2, 6)) else 0)
                plk = synth_electro_arp_pluck(arp_m, dur_s=0.115, pan=pan, bright=1.16 if second_half else 1.00)
                idx = step_idx(bar, s16, swing=True)
                mix_add(lead_bus, plk, idx, arp_g, arp_g)
                mix_add(delay_send, plk, idx, 0.34 if v15_polish else 0.32, 0.34 if v15_polish else 0.32)
                mix_add(reverb_send, plk, idx, 0.16, 0.16)

            # NEW v15: Act II 2-Stage Emotional Arc — soaring bright analog counter-hook across b11.5-14.5!
            if v15_polish and bar in ACT2_V15_HERO_HOOK:
                for s16, m_h, d_st, g_from in ACT2_V15_HERO_HOOK[bar]:
                    hk = synth_warm_analog_lead(m_h, d_st * STEP16, bright=1.08, glide_from=g_from)
                    idx = step_idx(bar, s16)
                    mix_add(lead_bus, hk, idx, 0.44, 0.44)
                    mix_add(delay_send, hk, idx, 0.24, 0.24)
                    mix_add(reverb_send, hk, idx, 0.22, 0.22)

        # ==============================================================
        # ACT III (b18-22): SLEEK POCKET-OPERATOR MINIMAL BED (b18.0-21.5)
        # -> NAKED 1.43s 1-BIT BYTEBEAT SOLO (b21.50-22.25, gated below!)
        # -> STADIUM RISER THROUGH DOUBLED 3-VMU RACK (b22.25-23.00!)
        # ==============================================================
        elif is_vmu_act:
            # 1. Pocket-Operator Minimal Groove across b18.0..21.5 (killed cleanly at b21.50!)
            if bar in (18, 19, 20, 21):
                po_root = 33 if bar in (18, 19) else (31 if bar == 20 else 29)  # A1 -> G1 -> F1
                po_chord = PROG_CHORDS[0] if bar in (18, 19) else (PROG_CHORDS[1] if bar == 20 else PROG_CHORDS[2])
                # Warm atmospheric Juno pad underneath (lifted to 1250 Hz LPF in v15 for rich phone-speaker warmth!)
                pad_dur = (1.9 * BEAT) if bar == 21 else (3.7 * BEAT)
                pad_raw = synth_supersaw_chord(po_chord, pad_dur, mode="pad", bright=0.46 if v15_polish else 0.40, seed=780 + bar)
                pad_warm = butter_filter(pad_raw, "low", 1280.0 if v15_polish else 980.0, order=2)
                pad_g = 0.52 if v15_polish else 0.40
                mix_add(synth_bus, pad_warm, step_idx(bar, 0), pad_g, pad_g)
                mix_add(reverb_send, pad_warm, step_idx(bar, 0), 0.32 if v15_polish else 0.28, 0.32 if v15_polish else 0.28)

                # NEW v15: Sleek Pocket-Operator soft Rhodes-kalimba chord-tick on Beat 1 of each Act III bar!
                if v15_polish:
                    kal = synth_po_kalimba_chord(po_chord[:4], dur_s=0.42, seed=910 + bar)
                    mix_add(synth_bus, kal, step_idx(bar, 0), 0.48, 0.48)
                    mix_add(delay_send, kal, step_idx(bar, 0), 0.24, 0.24)
                    mix_add(reverb_send, kal, step_idx(bar, 0), 0.20, 0.20)
                    if bar != 21:
                        # Subtle upbeat kalimba echo on Beat 3.5 (step 10) for hypnotic groove continuity!
                        kal2 = synth_po_kalimba_chord(po_chord[1:4], dur_s=0.24, seed=920 + bar)
                        mix_add(synth_bus, kal2, step_idx(bar, 10), 0.28, 0.28)

                # Dotted-eighth / quarter warm Pocket-Operator sub-pulse (phone-warm harmonics in v15!)
                sub_steps = [(0, 1.7, 0.95), (3, 1.3, 0.72), (6, 1.4, 0.80), (8, 1.8, 0.92), (12, 1.5, 0.82)]
                po_sub_g = 0.78 if v15_polish else 0.70
                for s16, d_st, acc in sub_steps:
                    if bar == 21 and s16 >= 8:
                        continue
                    sp = synth_po_sub_pulse(po_root, dur_s=d_st * STEP16, accent=acc, phone_warm=v15_polish)
                    mix_add(bass_bus, sp, step_idx(bar, s16), po_sub_g, po_sub_g)

                # Soft muted thumb-kick + tactile wooden Pocket-Operator clock ticks
                wk_hi_g = 0.44 if v15_polish else 0.30
                wk_lo_g = 0.24 if v15_polish else 0.16
                for s16 in range(16):
                    if bar == 21 and s16 >= 8:
                        continue
                    idx = step_idx(bar, s16, swing=(s16 % 2 == 1))
                    if s16 in (0, 8) or (bar == 21 and s16 in (4,)):
                        mix_add(kick_bus, kick_po, idx, 0.60 if v15_polish else 0.56, 0.60 if v15_polish else 0.56)
                        kick_hits.append((idx, 0.42))
                    if s16 in (2, 6, 10, 14):
                        wk = wood_hi if s16 in (2, 10) else wood_lo
                        mix_add(drums, wk, idx, wk_hi_g, wk_hi_g)
                    elif s16 in (7, 15):
                        mix_add(drums, wood_lo, idx, wk_lo_g, wk_lo_g)

            # 2. STADIUM RISER through Doubled 3-VMU Rack (b22.25..23.00 -> after 1.43s naked Bytebeat solo!)
            if bar == 22:
                # Wide climbing supersaw filter sweep (b22.25..23.00)
                riser_len = bar_to_idx(23.00) - step_idx(22, 4)
                ch_r = synth_supersaw_chord([52, 57, 59, 64, 69], 3.2 * BEAT, mode="pad", bright=1.22, seed=789)
                ch_r = ch_r[:riser_len]
                t_r = np.linspace(0.0, 1.0, len(ch_r))
                fc_r = 320.0 * ((4800.0 / 320.0) ** (t_r ** 1.35))
                ch_r[:, 0] = filter_lpf_env(ch_r[:, 0], fc_r, q=1.18, stages=1) * (0.20 + 0.80 * t_r)
                ch_r[:, 1] = filter_lpf_env(ch_r[:, 1], fc_r, q=1.18, stages=1) * (0.20 + 0.80 * t_r)
                ch_r[-192:] *= np.linspace(1.0, 0.0, 192)[:, None]
                mix_add(synth_bus, ch_r, step_idx(22, 4), 0.62, 0.62)
                mix_add(reverb_send, ch_r, step_idx(22, 4), 0.40, 0.40)

                # Climbing E1 -> A1 sub-bass drive under the 3-VMU Rack riser
                for k, s16 in enumerate([4, 8, 12]):
                    bn = synth_moog_bass(28 if k < 2 else 33, 1.8 * STEP16, accent=0.55 + 0.22 * k, mid_growl=1.10)
                    mix_add(bass_bus, bn, step_idx(22, s16), 0.50 + 0.14 * k, 0.50 + 0.14 * k)

                # Escalating 8th -> 16th -> 32nd stadium snare roll + pumping 4-on-the-floor kick!
                for s16 in range(4, 16):
                    prog = (s16 - 4) / 11.0
                    idx = step_idx(22, s16)
                    if s16 % 4 == 0:
                        gk = 0.56 + 0.34 * prog
                        mix_add(kick_bus, kick_main, idx, gk, gk)
                        kick_hits.append((idx, 0.72))
                    if s16 < 8:
                        if s16 % 2 == 0:
                            gs = 0.30 + 0.32 * prog
                            mix_add(drums, snare_tight, idx, gs, gs)
                            mix_add(reverb_send, snare_tight, idx, gs * 0.34, gs * 0.34)
                    else:
                        gs = 0.44 + 0.56 * prog
                        mix_add(drums, snare_tight, idx, gs, gs)
                        mix_add(reverb_send, snare_tight, idx, gs * 0.38, gs * 0.38)
                        if s16 >= 12:
                            mix_add(drums, snare_tight, idx + int(0.5 * STEP16 * SR), gs * 0.88, gs * 0.88)

    # ------------------------------------------------------------------
    # BARS 23.0..28.0: Blueprint Suspension (23.0-23.5) + Phrase-Locked
    # Act IV Finale (b23.5-26.5) + Outro Wall & Button (b26.5-28.0)!
    # ------------------------------------------------------------------
    # b23.25-23.50: Monster 2-beat stadium snare + tom fill launching b23.50 Finale Drop!
    mix_add(drums, snare_big, step_idx(23.0, 4), 1.08, 1.08)
    mix_add(reverb_send, snare_big, step_idx(23.0, 4), 0.50, 0.50)
    mix_add(drums, tom_hi, step_idx(23.0, 6), 0.88, 0.70)
    mix_add(drums, tom_lo, step_idx(23.0, 7), 0.78, 0.98)

    # 3 Phrase-Locked Finale Bars starting on EXACT b23.50 (b23.5-24.5 Am9, b24.5-25.5 G6, b25.5-26.5 Fmaj9)!
    finale_bars = [
        (23.5, 33, PROG_CLIMAX_CHORDS[0], True),   # Seg 20: Specimen Tube (Am9!)
        (24.5, 31, PROG_CLIMAX_CHORDS[1], True),   # Seg 21 Pt1: Destructible Boss Phase 1 (G6!)
        (25.5, 29, PROG_CLIMAX_CHORDS[2], False),  # Seg 21 Pt2: Boss Phase 2 -> Explosion @ b26.25 (Fmaj9!)
    ]
    finale_lead_phrases = [
        [(0, 76, 5.5, 72), (6, 79, 4.5, 76), (12, 76, 3.5, None)],
        [(0, 74, 5.5, 76), (8, 79, 5.5, 74)],
        [(0, 81, 6.0, 79), (6, 79, 3.5, 81), (10, 76, 5.0, 79)],
    ]
    finale_cp_phrases = [
        [],
        [(0, 83, 6.0, 81), (8, 84, 7.0, 83)],                    # B5 -> C6 lifting smoothly on Boss Phase 1!
        [(0, 88, 7.0, 84), (8, 86, 4.0, 88), (12, 84, 3.5, 86)],  # E6 heroic peak on Boss explosion @ b26.25!
    ]

    for fb_i, (b_start, root_sub, clx, do_crash) in enumerate(finale_bars):
        energy = 1.12
        if do_crash:
            mix_add(drums, crash, step_idx(b_start, 0), 0.76, 0.76)
            mix_add(reverb_send, crash, step_idx(b_start, 0), 0.46, 0.46)
        for s16 in range(16):
            idx = step_idx(b_start, s16, swing=(s16 % 2 == 1))
            is_kick = s16 in (0, 4, 8, 12) or (fb_i == 1 and s16 == 14)
            if is_kick:
                gk = (0.78 if s16 in (0, 8) else 0.72) * energy
                if s16 == 14:
                    gk *= 0.68
                mix_add(kick_bus, kick_main, idx, gk, gk)
                kick_hits.append((idx, min(1.0, gk * 1.32)))
            if s16 in (4, 12):
                gs = 1.18 * energy
                mix_add(drums, snare_big, idx, gs, gs)
                mix_add(reverb_send, snare_big, idx, gs * 0.38, gs * 0.38)
            if s16 in (7, 9, 15):
                gp = 0.34 * energy
                gl, gr = pan_gains(-0.48 if s16 == 7 else 0.48)
                mix_add(drums, perc_hi if s16 == 7 else perc_lo, idx, gp * gl, gp * gr)
            if s16 in (2, 10):
                gh = 0.58 * energy
                gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                mix_add(drums, op_hat, idx, gh * gl, gh * gr)
            else:
                gh = hat_vel_grid[s16] * 0.68 * energy
                gl, gr = pan_gains(-0.24 if s16 % 2 == 0 else 0.24)
                mix_add(drums, ch_hat, idx, gh * gl, gh * gr)

            # Heavy rolling Finale Moog Bass
            if s16 in (3, 10, 14):
                m_b = root_sub + 12
                acc = 1.06
            elif s16 == 15:
                m_b = root_sub + 2
                acc = 0.76
            else:
                m_b = root_sub
                acc = 0.88 if (s16 % 4 == 2) else (0.72 if s16 % 4 == 0 else 0.52)
            b_n = synth_moog_bass(m_b, 0.92 * STEP16, accent=acc, mid_growl=1.12)
            mix_add(bass_bus, b_n, step_idx(b_start, s16), 0.90, 0.90)

        # Wide TRON climax supersaws + Rhodes
        for s16, d_b in [(0, 1.6), (6, 2.2)]:
            ch = synth_supersaw_chord(clx, d_b * BEAT, mode="climax", bright=1.20, seed=790 + fb_i * 4 + s16)
            mix_add(synth_bus, ch, step_idx(b_start, s16), 0.76, 0.76)
            mix_add(reverb_send, ch, step_idx(b_start, s16), 0.48, 0.48)
        rh = synth_rhodes_poly(clx[:5], 1.5 * BEAT, bright=1.10, seed=890 + fb_i)
        mix_add(synth_bus, rh, step_idx(b_start, 0), 0.36, 0.36)

        # Heroic singing analog lead + soaring velvety upper-octave counterpoint
        for s16, m_n, d_st, g_from in finale_lead_phrases[fb_i]:
            ld = synth_warm_analog_lead(m_n, d_st * STEP16, bright=1.06, glide_from=g_from)
            idx = step_idx(b_start, s16)
            mix_add(lead_bus, ld, idx, 0.56, 0.56)
            mix_add(delay_send, ld, idx, 0.25, 0.25)
            mix_add(reverb_send, ld, idx, 0.20, 0.20)
        for s16, m_hi, d_st, g_from in finale_cp_phrases[fb_i]:
            cp = synth_warm_analog_lead(m_hi, d_st * STEP16, bright=0.90, glide_from=g_from, velvet_high=True)
            idx = step_idx(b_start, s16)
            mix_add(lead_bus, cp, idx, 0.38, 0.38)
            mix_add(reverb_send, cp, idx, 0.40, 0.40)
            mix_add(delay_send, cp, idx, 0.24, 0.24)

    # b26.25 (50.000 s): MASSIVE BOSS SHATTER CRASH + SUB-DROP!
    idx_boss_exp = bar_to_idx(26.25)
    mix_add(drums, crash, idx_boss_exp, 0.90, 0.90)
    mix_add(reverb_send, crash, idx_boss_exp, 0.56, 0.56)
    mix_add(fx_bus, synth_sub_drop(0.64, 98.0, 36.0), idx_boss_exp, 0.68, 0.68)

    # b26.50-27.00 (0.5 bar): Outro Bayer Bloom bridge (Dm9 -> crash on bloom!)
    mix_add(drums, crash, bar_to_idx(26.50), 0.66, 0.66)
    mix_add(reverb_send, crash, bar_to_idx(26.50), 0.40, 0.40)
    for s16 in range(8):
        idx = step_idx(26.5, s16, swing=(s16 % 2 == 1))
        if s16 in (0, 4):
            mix_add(kick_bus, kick_main, idx, 0.84, 0.84)
            kick_hits.append((idx, 0.92))
        if s16 == 4:
            mix_add(drums, snare_big, idx, 1.14, 1.14)
            mix_add(reverb_send, snare_big, idx, 0.44, 0.44)
        if s16 == 2:
            mix_add(drums, ch_hat, idx, 0.46, 0.40)
        elif s16 == 6:
            mix_add(drums, op_hat, idx, 0.48, 0.54)
        bn = synth_moog_bass(26 + (12 if s16 == 3 else 0), 0.95 * STEP16, accent=0.88, mid_growl=1.08)
        mix_add(bass_bus, bn, idx, 0.86, 0.86)
    ch_dm = synth_supersaw_chord(PROG_CLIMAX_CHORDS[3], 1.8 * BEAT, mode="climax", bright=1.10, seed=794)
    mix_add(synth_bus, ch_dm, bar_to_idx(26.50), 0.72, 0.72)
    mix_add(reverb_send, ch_dm, bar_to_idx(26.50), 0.46, 0.46)

    # b27.00-28.00: Iconic Outro Cadence (Fmaj9 -> G6 -> Am9 TRIUMPHANT BUTTON @ b27.50!)
    mix_add(kick_bus, kick_main, step_idx(27.0, 0), 0.84, 0.84)
    kick_hits.append((step_idx(27.0, 0), 0.92))
    mix_add(drums, snare_big, step_idx(27.0, 4), 1.14, 1.14)
    mix_add(reverb_send, snare_big, step_idx(27.0, 4), 0.44, 0.44)
    mix_add(drums, ch_hat, step_idx(27.0, 2), 0.44, 0.38)
    mix_add(drums, op_hat, step_idx(27.0, 6), 0.48, 0.54)
    idx_btn = step_idx(27.0, 8)  # EXACT b27.50 = 52.381 s!
    mix_add(kick_bus, kick_main, idx_btn, 0.94, 0.94)
    kick_hits.append((idx_btn, 1.0))
    mix_add(drums, snare_big, idx_btn, 0.80, 0.80)
    mix_add(drums, crash, idx_btn, 0.78, 0.78)
    mix_add(reverb_send, crash, idx_btn, 0.50, 0.50)

    mix_add(bass_bus, synth_moog_bass(29, 0.95 * BEAT, accent=0.85), step_idx(27.0, 0), 0.84, 0.84)
    mix_add(bass_bus, synth_moog_bass(31, 0.95 * BEAT, accent=0.95), step_idx(27.0, 4), 0.88, 0.88)
    mix_add(bass_bus, synth_moog_bass(33, 1.55 * BEAT, accent=1.12), idx_btn, 0.96, 0.96)

    cf = synth_supersaw_chord(PROG_CLIMAX_CHORDS[2], 0.90 * BEAT, mode="climax", bright=1.08, seed=795)
    cg = synth_supersaw_chord(PROG_CLIMAX_CHORDS[1], 0.90 * BEAT, mode="climax", bright=1.16, seed=796)
    ca = synth_supersaw_chord([57, 64, 67, 71, 72, 76, 81], 1.38 * BEAT, mode="climax", bright=1.24, seed=797)
    mix_add(synth_bus, cf, step_idx(27.0, 0), 0.70, 0.70)
    mix_add(synth_bus, cg, step_idx(27.0, 4), 0.74, 0.74)
    mix_add(synth_bus, ca, idx_btn, 0.90, 0.90)
    mix_add(reverb_send, ca, idx_btn, 0.64, 0.64)
    rh_end = synth_rhodes_poly([69, 76, 81, 88], 1.58 * BEAT, bright=1.30, seed=899)
    mix_add(lead_bus, rh_end, idx_btn, 0.66, 0.66)
    mix_add(reverb_send, rh_end, idx_btn, 0.66, 0.66)

    # ------------------------------------------------------------------
    # 5. MUSICAL RISERS, SUB-IMPACTS & RE-LOCKED v13 HARDWARE FOLEY!
    # ------------------------------------------------------------------
    print("[audio_engine v13] Step 3/5: Spotting all re-locked v13 risers & tactile hardware foley cues...")
    mix_add(fx_bus, synth_noise_riser(0.5 * BAR, 550.0, 9200.0, seed=601), bar_to_idx(1.50), 0.38, 0.38)
    mix_add(fx_bus, synth_sub_drop(0.76, 98.0, 35.0), bar_to_idx(2.00), 0.68, 0.68)
    mix_add(fx_bus, synth_noise_riser(0.5 * BAR, 520.0, 9600.0, seed=602), bar_to_idx(6.50), 0.40, 0.40)
    mix_add(fx_bus, synth_sub_drop(0.55, 86.0, 38.0), bar_to_idx(7.00), 0.50, 0.50)
    mix_add(fx_bus, synth_noise_riser(0.75 * BAR, 520.0, 11400.0, seed=609), bar_to_idx(22.25), 0.48, 0.48)
    mix_add(fx_bus, synth_sub_drop(0.78, 98.0, 34.0), bar_to_idx(23.50), 0.70, 0.70)

    # 1. 3-Era Cold Open (b0.50 Mario Shatter -> b1.00 Boss Twin Lasers -> b1.50 VMU Shock-Tease Chirp!)
    mix_add(foley_bus, sfx_bayer_shatter(), bar_to_idx(0.50), 0.46, 0.46)
    mix_add(reverb_send, sfx_bayer_shatter(), bar_to_idx(0.50), 0.16, 0.16)
    mix_add(foley_bus, sfx_twin_lasers(), bar_to_idx(1.00), 0.38, 0.38)
    mix_add(foley_bus, sfx_vmu_tease_chirp(boot_t1lr), bar_to_idx(1.50), 0.72, 0.72)
    if v14_polish:
        # Crisp 35 ms LCD power-on micro-flicker under the b1.50 Boss -> 1998 Smoke VMU shock-cut!
        lcd_micro = sfx_lcd_wipe()[: int(0.035 * SR)].copy()
        f_m = int(0.006 * SR)
        lcd_micro[-f_m:] *= np.linspace(1.0, 0.0, f_m)[:, None]
        mix_add(foley_bus, lcd_micro, bar_to_idx(1.50), 0.42, 0.42)

    # 2. Explainer #1 Optical Scanner (b3.00-3.78) -> 12x Loupe Detent (7.200 s / b3.78)
    mix_add(foley_bus, sfx_optical_scan(dur_s=0.78 * BAR), bar_to_idx(3.00), 0.18, 0.18)
    mix_add(foley_bus, sfx_lens_detent(), sec_to_idx(7.200), 0.42, 0.42)

    # 3. Solo 1989 Intel 386 (b4.50-6.00) -> 3-Up SNES Image Gen (b6.00-7.00)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), bar_to_idx(4.50), 0.64, 0.64)
    for step_i in range(8):
        ts_hdd = 8.80 + step_i * ((11.00 - 8.80) / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=3860 + step_i), sec_to_idx(ts_hdd), 0.24, 0.24)
    if v16_polish:
        # 3-stage Solo 386 Memory Wall cascade bar-lock ticks (t=0.24 FP32 slam, t=0.44 INT8 slam, t=0.68 NF4 emerald lock!)
        mix_add(foley_bus, sfx_bar_wall_slam(185.0, seed=3861), sec_to_idx(9.257), 0.26, 0.26)
        mix_add(foley_bus, sfx_bar_wall_slam(230.0, seed=3862), sec_to_idx(9.829), 0.28, 0.28)
        mix_add(foley_bus, sfx_emerald_lock_ping(), sec_to_idx(10.514), 0.30, 0.30)
        mix_add(reverb_send, sfx_emerald_lock_ping(), sec_to_idx(10.514), 0.14, 0.14)
    mix_add(foley_bus, sfx_databus_tick(2950.0, pan=0.0, seed=615), sec_to_idx(11.120), 0.28, 0.28)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=False), bar_to_idx(6.00), 0.40, 0.40)

    # 4. Act II Self-Modifying JIT (b7.00 SRAM Glint + 14 Bus Ticks + b7.51 PBR/SRAM Latch!)
    mix_add(foley_bus, sfx_sram_glint(), bar_to_idx(7.00), 0.38, 0.38)
    for k in range(14):
        ts_bus = 13.36 + k * ((14.26 - 13.36) / 13.0)
        pan_bus = -0.35 + 0.70 * (k / 13.0)
        mix_add(foley_bus, sfx_databus_tick(2150.0 + k * 75.0, pan=pan_bus, seed=810 + k), sec_to_idx(ts_bus), 0.16, 0.16)
    mix_add(foley_bus, sfx_pbr_jump_latch(), sec_to_idx(14.305), 0.46, 0.46)

    # 5. Mixer Phase 2 60 FPS Launch (b12.00 = 22.857 s)
    mix_add(foley_bus, sfx_mixer_phase2_launch(), bar_to_idx(12.00), 0.40, 0.40)

    # 6. ARC VERIFIED 72/72! Chime (b14.65 = 27.905 s) + SNES Cartridge Click (b15.00 = 28.571 s)
    mix_add(foley_bus, sfx_verified_chime(), bar_to_idx(14.65), 0.50, 0.50)
    mix_add(foley_bus, sfx_cartridge_switch(), bar_to_idx(15.00), 0.72, 0.72)

    # 7. DOUBLED 1.905s MEMORY COLLAPSE CASCADE IN DEAD SILENCE (b17.00 -> b17.54 512 B LOCK!)
    mix_add(foley_bus, sfx_ram_collapse_cascade_v13(), bar_to_idx(17.00), 0.96, 0.96)

    # 8. Act III VMU Transitions & Telemetry Foley (b18.0-23.0)
    mix_add(foley_bus, sfx_lcd_wipe(), bar_to_idx(18.00), 0.38, 0.38)
    mix_add(foley_bus, sfx_oom_buzz(), sec_to_idx(35.352), 0.34, 0.34)  # b18.56 = t_norm 0.28 of Smoke VMU!
    vmu_preroll = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=2100), bar_to_idx(20.00) - vmu_preroll, 0.48, 0.48)
    mix_add(foley_bus, sfx_vmu_swap(seed=2200), bar_to_idx(21.00) - vmu_preroll, 0.48, 0.48)

    # 9. Act IV Blueprint Reticle (b23.00), $2106 Mosaic Crunch (b23.50), Tube Laser (b24.00) & Boss Debris (b26.25)!
    mix_add(foley_bus, sfx_reticle_ping(), bar_to_idx(23.00), 0.40, 0.40)
    mix_add(foley_bus, sfx_mosaic_crunch(), bar_to_idx(23.50), 0.44, 0.44)
    mix_add(foley_bus, sfx_laser_slice(), bar_to_idx(24.00), 0.40, 0.40)
    mix_add(foley_bus, sfx_boss_debris_crackle(), bar_to_idx(26.25), 0.58, 0.58)
    mix_add(reverb_send, sfx_boss_debris_crackle(), bar_to_idx(26.25), 0.26, 0.26)
    if v16_polish:
        # b27.50 (52.381 s): Whisper-delicate L->R crystalline specular sheen gliding across Outro URL gold bezel!
        sheen = sfx_gold_sheen_glint()
        mix_add(foley_bus, sheen, bar_to_idx(27.50), 0.28, 0.28)
        mix_add(reverb_send, sheen, bar_to_idx(27.50), 0.26, 0.26)

    # ------------------------------------------------------------------
    # 6. DIEGETIC HARDWARE STREAMS (Real SNES SPC700 + Real LC8670 VMU!)
    # ------------------------------------------------------------------
    print("[audio_engine v13] Step 4/5: Splicing real SNES S-DSP (b15-17) & smoothed LC8670 VMU streams (b18-23)...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = bar_to_idx(17.0) - bar_to_idx(15.0)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.36 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.018 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, bar_to_idx(15.0), 1.0, 1.0)

    # Smoothed VMU streams tucked musically OVER the Pocket-Operator bed (no alarm fatigue!)
    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, bar_to_idx(18.0), 0.64, 0.64)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, bar_to_idx(20.0), 0.62, 0.62)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    if v14_polish:
        # Smooth progressive -3.5 dB de-harshing bell @ 1.95 kHz across b21.9..23.0 + gentle -2.3 dB top taper
        # as the stadium snare roll & supersaw take over — silky on iPhone speakers with full 1-bit grit!
        n_b = len(vmu_bb)
        t_bars = np.arange(n_b, dtype=np.float64) / (BAR * SR)  # 0.0 .. 2.0 bars (b21.0 .. b23.0)
        w_deharsh = np.clip((t_bars - 0.85) / 0.55, 0.0, 1.0)
        vmu_bb_soft = peaking_eq(vmu_bb, 1950.0, -3.5, q=1.15)
        vmu_bb = vmu_bb * (1.0 - w_deharsh[:, None]) + vmu_bb_soft * w_deharsh[:, None]
        taper = 1.0 - 0.24 * np.clip((t_bars - 1.15) / 0.85, 0.0, 1.0)  # -2.4 dB gentle tuck on top 8 steps
        vmu_bb = vmu_bb * taper[:, None]
    bb_g = 0.72 if v15_polish else 0.84
    mix_add(diegetic_bus, vmu_bb, bar_to_idx(21.0), bb_g, bb_g)
    mix_add(reverb_send, vmu_bb, bar_to_idx(21.0), 0.18 if v15_polish else 0.22, 0.18 if v15_polish else 0.22)

    # ------------------------------------------------------------------
    # 7. PARALLEL DRUM PUNCH + SIDECHAIN + GATING + EBU R128 MASTER
    # ------------------------------------------------------------------
    print("[audio_engine v13] Step 5/5: Sidechain, surgical gates (b15-18 & b21.5-22.25 naked solo) & EBU R128 master...")
    sc_env = np.ones(TOTAL_N, dtype=np.float64)
    sc_len = int(0.155 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.052)
    duck_shape[: int(0.0035 * SR)] = np.linspace(1.0, 0.0, int(0.0035 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.72 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(TOTAL_N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_raw = kick_bus + drums * 1.08
    drum_bus_punch = drum_raw + parallel_drum_glue(drum_raw) * 0.22

    bass_sc = bass_bus * sc_env[:, None]
    synth_sc = peaking_eq(synth_bus * (0.22 + 0.78 * sc_env[:, None]), 310.0, -1.8, q=1.1)
    rev_ret = peaking_eq(apply_plate_reverb(reverb_send, rt60=1.30, predelay_ms=16.0) * 0.30, 310.0, -2.0, q=1.0)
    del_ret = apply_pingpong_delay(delay_send, delay_s=3.0 * STEP16, feedback=0.35, taps=6) * 0.34

    main_dry = drum_bus_punch + bass_sc * 0.90 + synth_sc * 1.16 + lead_bus * 1.12 + fx_bus
    main_wet = rev_ret * (0.40 + 0.60 * sc_env[:, None]) + del_ret

    # Surgical musical gates (foley_bus & diegetic_bus stay 100% crisp and un-gated!)
    gate_dry = np.ones(TOTAL_N, dtype=np.float64)
    gate_wet = np.ones(TOTAL_N, dtype=np.float64)

    # Gate A: Live SNES Music (b15.0-17.0) + Doubled Dead-Silent RAM Collapse Cascade (b17.0-18.0)!
    g_a0 = bar_to_idx(15.00) + int(0.042 * SR)
    g_a1 = bar_to_idx(18.00)
    fd_d = int(0.018 * SR)
    fd_w = int(0.110 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.5
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: DRAMATIC 1.43s NAKED 1-BIT BYTEBEAT SOLO (b21.50 -> b22.25) before Stadium Riser engages!
    g_solo0 = bar_to_idx(21.50)
    g_solo1 = bar_to_idx(22.25)
    fs = int(0.014 * SR)
    for g in (gate_dry, gate_wet):
        g[g_solo0 : g_solo0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_solo0 + fs : g_solo1 - fs] = 0.0
        g[g_solo1 - fs : g_solo1] = np.linspace(0.0, 1.0, fs)

    # Gate C: Dramatic 0.25-bar Blueprint Suspension (b23.00 -> b23.25) so reticle ping gleams before stadium fill!
    g_b0 = bar_to_idx(23.00) + int(0.012 * SR)
    g_b1 = bar_to_idx(23.23)
    fg2 = int(0.010 * SR)
    for g in (gate_dry, gate_wet):
        g[g_b0 : g_b0 + fg2] = np.linspace(1.0, 0.0, fg2)
        g[g_b0 + fg2 : g_b1 - fg2] = 0.0
        g[g_b1 - fg2 : g_b1] = np.linspace(0.0, 1.0, fg2)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    # Master Bus Polish
    lo = butter_filter(mix, "low", 130.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    air = butter_filter(mix, "high", 5200.0, order=2)
    mix = mix + air * 0.36
    mix = butter_filter(mix, "high", 30.0, order=2)
    mix = np.tanh(mix * 0.90) / math.tanh(0.90)

    end_f = int(0.025 * SR)
    mix[-end_f:] *= np.linspace(1.0, 0.0, end_f)[:, None]

    # 2-pass transparent EBU R128 mastering (-14.0 LUFS, -1.5 dBTP ceiling)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anach_master_v13_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", "loudnorm=I=-14:TP=-1.5:LRA=8:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP=-1.5:LRA=8:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{TOTAL_S:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != TOTAL_N:
        fixed = np.zeros((TOTAL_N, 2), dtype=np.float64)
        n_copy = min(TOTAL_N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine {ver_tag}] Wrote {out_wav} ({TOTAL_N} samples = {TOTAL_N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


def render_soundtrack_v14(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v13(out_wav or (OUT_DIR / "soundtrack_v14.wav"), v14_polish=True)


def render_soundtrack_v15(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v13(out_wav or (OUT_DIR / "soundtrack_v15.wav"), v14_polish=True, v15_polish=True)


def render_soundtrack_v16(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v13(
        out_wav or (OUT_DIR / "soundtrack_v16.wav"), v14_polish=True, v15_polish=True, v16_polish=True
    )


# ===========================================================================
# v18 ANTI-CHEESE HARDWARE-ELECTRONIC SOUNDTRACK ENGINE (#636)
# - 112.5 BPM | 36.0 bars = EXACT 76.800000 s (3,686,400 integer samples @ 48kHz)
#   1 beat = 0.533333 s (25,600 samples = 32 frames @ 60 fps)
#   1 bar  = 2.133333 s (102,400 samples = 128 frames @ 60 fps)
# - Aesthetic: Teenage Engineering Field / Analogue Pocket / Four Tet / Boards of Canada
#   Dry 808/Elektron kit, warm Rhodes & Juno-60 voicings, rubbery minimal dry bass,
#   tactile Buchla/Elektron modular plucks, 5.87s unedited SNES SPC700 music,
#   OP-1 Act III minimal groove, clean 1.92s naked 1-bit VMU Bytebeat solo,
#   natural dry Rhodes decay into silence on Outro.
# - ZERO EDM risers, ZERO gated snares, ZERO crash cymbals, ZERO vibrato saw leads,
#   ZERO supersaw hype walls, ZERO Disney sparkle chimes, ZERO cartoon UI foley!
# - Preserves ALL prior soundtrack_v5..v16.wav and *_v13.wav assets UNTOUCHED!
# ===========================================================================
BPM_V18 = 112.5
BEAT_V18 = 60.0 / BPM_V18                  # 0.5333333333333333 s (25,600 samples)
BAR_V18 = 4.0 * BEAT_V18                   # 2.1333333333333333 s (102,400 samples)
STEP16_V18 = BEAT_V18 / 4.0                # 0.1333333333333333 s (6,400 samples)
TOTAL_BARS_V18 = 36.0
TOTAL_S_V18 = TOTAL_BARS_V18 * BAR_V18     # 76.800000 s exact
TOTAL_N_V18 = int(round(TOTAL_S_V18 * SR)) # 3,686,400 samples exact


def b18_idx(b: float) -> int:
    return int(round(b * BAR_V18 * SR))


def synth_808_dry_kick() -> np.ndarray:
    """Dry, velvety Roland TR-808 / Elektron analog kick with warm phone-audible woody knock (zero EDM club click!)."""
    n = int(round(0.195 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = 47.0 + 74.0 * np.exp(-t / 0.014)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    body = np.sin(ph) * (1.0 - np.exp(-t / 0.0018)) * np.exp(-t / 0.072) * 0.90
    knock = np.sin(2.0 * math.pi * 245.0 * t) * np.exp(-t / 0.011) * 0.34
    tap = np.sin(2.0 * math.pi * 620.0 * t) * np.exp(-t / 0.0040) * 0.14
    y = butter_filter(np.tanh((body + knock + tap) * 1.28) / math.tanh(1.28), "low", 1100.0, order=2)
    y = butter_filter(y, "high", 28.0, order=2)
    y[-96:] *= np.linspace(1.0, 0.0, 96)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_dry_rim_snare(mode: str = "rim", seed: int = 1802) -> np.ndarray:
    """Dry, tactile Teenage-Engineering OP-1 / TR-808 woody rimshot or tight brushed studio snare (ZERO stadium reverb!)."""
    rng = np.random.default_rng(seed)
    if mode == "rim":
        n = int(round(0.042 * SR))
        t = np.arange(n, dtype=np.float64) / SR
        wood1 = np.sin(2.0 * math.pi * 455.0 * t) * np.exp(-t / 0.0062) * 0.65
        wood2 = np.sin(2.0 * math.pi * 1640.0 * t) * np.exp(-t / 0.0038) * 0.58
        snap = butter_filter(rng.standard_normal(n), "band", (1400.0, 6200.0), order=2) * np.exp(-t / 0.0030) * 0.64
        y = wood1 + wood2 + snap
        y /= np.max(np.abs(y)) + 1e-12
        return np.stack([y * 0.96, y * 1.0], axis=1)
    # Tight dry brushed analog snare (105 ms, crisp and intimate!)
    n = int(round(0.115 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = 168.0 + 52.0 * np.exp(-t / 0.012)
    shell = np.sin(2.0 * math.pi * np.cumsum(f) / SR) * np.exp(-t / 0.036) * 0.72
    wl = butter_filter(rng.standard_normal(n), "band", (1600.0, 9600.0), order=2) * np.exp(-t / 0.034) * 0.64
    wr = butter_filter(rng.standard_normal(n), "band", (1600.0, 9600.0), order=2) * np.exp(-t / 0.034) * 0.64
    out = np.stack([shell + wl, shell + wr], axis=1)
    out[-96:] *= np.linspace(1.0, 0.0, 96)[:, None]
    return out / (np.max(np.abs(out)) + 1e-12)


def synth_micro_hat(open_hat: bool = False, seed: int = 1803) -> np.ndarray:
    """Silky, intimate analog closed/half-open micro-hat (zero piercing sizzle!)."""
    dur_s = 0.095 if open_hat else 0.028
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    wn = butter_filter(rng.standard_normal(n), "band", (5800.0, 12800.0), order=2)
    env = np.minimum(1.0, t / 0.0012) * np.exp(-t / (0.036 if open_hat else 0.009))
    y = wn * env
    y[-48:] *= np.linspace(1.0, 0.0, 48)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_rubbery_dry_bass(midi: float, dur_s: float, accent: float = 0.80, filter_open: float = 1.0) -> np.ndarray:
    """Warm, rubbery dry SH-101 / OP-1 analog bass — lots of negative space, phone-audible warm 2nd/3rd harmonics!"""
    n = int(round((dur_s + 0.048) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    atk = np.minimum(1.0, t / 0.0035)
    dec = 0.44 + 0.56 * np.exp(-t / 0.105)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.022))
    env = atk * dec * rel
    env[-64:] *= np.linspace(1.0, 0.0, 64)

    sub = np.sin(2.0 * math.pi * hz * t) * 0.48
    hz_osc = hz if midi >= 41 else hz * 2.0
    # Warm dry triangle-leaning pulse + saw blend (phase-coherent center -> rock-solid mono translation!)
    raw = (
        0.55 * polyblep_pulse(hz_osc, n, pw=0.44, phase0=0.12)
        + 0.30 * polyblep_saw(hz_osc * 1.0015, n, phase0=0.15)
        + 0.25 * np.sin(2.0 * math.pi * hz_osc * t)
    )
    fc = ((220.0 + 140.0 * accent) + (560.0 + 480.0 * accent) * np.exp(-t / 0.058)) * filter_open
    filt = filter_lpf_env(raw, fc, q=1.18, stages=2)
    body = np.tanh(filt * 1.38) / math.tanh(1.38) * 0.68
    body -= np.mean(body)
    y = (sub + body) * env
    y = butter_filter(y, "high", 30.0, order=2)
    return np.stack([y, y], axis=1)


def synth_juno_warm_chord(midis: Sequence[float], dur_s: float, bright: float = 0.72, seed: int = 1810) -> np.ndarray:
    """Understated, tape-warm Prophet-5 / Juno-60 dry poly-synth (zero supersaw hype wall!)."""
    rel_s = 0.48
    n = int(round((dur_s + rel_s) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    acc = np.zeros((n, 2), dtype=np.float64)
    # Gentle organic tape-chorus pitch drift (Boards of Canada warmth!)
    drift_l = 1.0 + 0.0018 * np.sin(2.0 * math.pi * 0.55 * t + rng.uniform(0, 6.28))
    drift_r = 1.0 + 0.0018 * np.sin(2.0 * math.pi * 0.61 * t + rng.uniform(0, 6.28))
    for idx, m in enumerate(midis):
        hz = midi_to_hz(m)
        vl = 0.62 * polyblep_saw(hz * 0.9968 * drift_l, n, phase0=float(rng.uniform(0, 1))) + 0.38 * polyblep_pulse(hz * drift_l, n, pw=0.46, phase0=float(rng.uniform(0, 1)))
        vr = 0.62 * polyblep_saw(hz * 1.0032 * drift_r, n, phase0=float(rng.uniform(0, 1))) + 0.38 * polyblep_pulse(hz * drift_r, n, pw=0.54, phase0=float(rng.uniform(0, 1)))
        pan = -0.45 + 0.90 * (idx / max(1, len(midis) - 1))
        gl, gr = pan_gains(pan)
        acc[:, 0] += vl * gl
        acc[:, 1] += vr * gr
    acc /= max(1.0, len(midis) * 0.85)
    fc = (420.0 + 420.0 * bright) + (980.0 * bright) * np.exp(-t / 0.24)
    atk = np.minimum(1.0, t / 0.028)
    dec = 0.68 + 0.32 * np.exp(-t / 0.35)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.19))
    env = atk * dec * rel
    env[-192:] *= np.linspace(1.0, 0.0, 192)
    out = np.zeros((n, 2), dtype=np.float64)
    out[:, 0] = filter_lpf_env(acc[:, 0], fc, q=0.78, stages=2) * env
    out[:, 1] = filter_lpf_env(acc[:, 1], fc, q=0.78, stages=2) * env
    return butter_filter(out, "high", 200.0, order=2)


def synth_wurlitzer_rhodes(midis: Sequence[float], dur_s: float, bright: float = 0.85, rel_s: float = 0.55, seed: int = 1850) -> np.ndarray:
    """Intimate, warm studio Rhodes / Wurlitzer electric piano with organic key-bell bark."""
    n = int(round((dur_s + rel_s) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    acc = np.zeros((n, 2), dtype=np.float64)
    for idx, m in enumerate(midis):
        hz = midi_to_hz(m)
        ph = 2.0 * math.pi * hz * t + rng.uniform(0.0, 0.18)
        bark = 0.92 * bright * np.exp(-t / 0.038)
        v = (
            np.sin(ph + bark * np.sin(2.0 * ph)) * 0.74
            + np.sin(2.0 * ph) * 0.18 * np.exp(-t / 0.12)
            + np.sin(3.0 * ph) * 0.06 * np.exp(-t / 0.055)
        )
        pan = -0.44 + 0.88 * (idx / max(1, len(midis) - 1))
        gl, gr = pan_gains(pan)
        # Subtle vintage stereo vibrato-pan
        trem_l = 1.0 + 0.09 * np.sin(2.0 * math.pi * 3.4 * t)
        trem_r = 1.0 - 0.09 * np.sin(2.0 * math.pi * 3.4 * t)
        acc[:, 0] += v * gl * trem_l
        acc[:, 1] += v * gr * trem_r
    acc /= max(1.0, len(midis) * 0.68)
    atk = np.minimum(1.0, t / 0.0040)
    dec = 0.36 + 0.64 * np.exp(-t / 0.34)
    rel = np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / (rel_s * 0.42)))
    env = atk * dec * rel
    env[-256:] *= np.linspace(1.0, 0.0, 256)
    out = acc * env[:, None]
    return butter_filter(out, "band", (210.0, 3800.0), order=2)


def synth_modular_pluck(midi: float, dur_s: float = 0.14, pan: float = 0.0, bright: float = 0.82) -> np.ndarray:
    """Dry, tactile Four-Tet / Buchla / Elektron low-pass-gate wooden modular pluck (zero cheesy synth-lead!)."""
    n = int(round((dur_s + 0.095) * SR))
    t = np.arange(n, dtype=np.float64) / SR
    hz = midi_to_hz(midi)
    # Warm woody FM ping + muted triangle-pulse body
    fm = 0.72 * bright * np.exp(-t / 0.020)
    raw = (
        np.sin(2.0 * math.pi * hz * t + fm * np.sin(2.0 * math.pi * hz * 2.0 * t)) * 0.58
        + polyblep_pulse(hz, n, pw=0.36, phase0=0.14) * 0.42
    )
    fc = 340.0 + (2200.0 * bright) * np.exp(-t / 0.036)
    y = filter_lpf_env(raw, fc, q=1.08, stages=2)
    env = np.minimum(1.0, t / 0.0022) * (0.22 + 0.78 * np.exp(-t / 0.058)) * np.where(t < dur_s, 1.0, np.exp(-(t - dur_s) / 0.034))
    env[-64:] *= np.linspace(1.0, 0.0, 64)
    y = butter_filter(y * env, "high", 280.0, order=2)
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def sfx_ram_dry_clicks_v18() -> np.ndarray:
    """b22.25-23.50 (Quiet 512 B Scale Card): 4 dry, stark physical mechanical clicks @ exact 0.25-bar (533.3 ms) spacing!
      0.000 s (b22.25): 80 GB H100 — dry heavy server relay click
      0.533 s (b22.50):  8 MB i386 — dry beige AT chassis switch click
      1.067 s (b22.75): 64 KB SNES — dry SNES cartridge detent click
      1.600 s (b23.00): 512 B VMU — clean authentic LC8670 1667 Hz piezo blip + tight dry wooden low tap (NO trailer boom!)
    """
    step_s = 0.25 * BAR_V18  # exact 0.533333 s (1 beat @ 112.5 BPM)
    n_tot = int(round(2.40 * SR))
    out = np.zeros((n_tot, 2), dtype=np.float64)
    rng = np.random.default_rng(18512)

    # 0.000s: H100 heavy dry server relay click
    n0 = int(0.055 * SR)
    t0 = np.arange(n0) / SR
    r0 = (
        np.sin(2.0 * math.pi * (105.0 + 65.0 * np.exp(-t0 / 0.006)) * t0) * np.exp(-t0 / 0.018) * 0.75
        + butter_filter(rng.standard_normal(n0), "band", (1100.0, 4800.0), order=2) * np.exp(-t0 / 0.0032) * 0.68
    )
    r0 /= np.max(np.abs(r0)) + 1e-12
    mix_add(out, r0, 0, 0.72, 0.72)

    # 0.533s: i386 dry AT switch click
    n1 = int(0.044 * SR)
    t1 = np.arange(n1) / SR
    r1 = (
        np.sin(2.0 * math.pi * 320.0 * t1) * np.exp(-t1 / 0.0065) * 0.55
        + butter_filter(rng.standard_normal(n1), "band", (1800.0, 6200.0), order=2) * np.exp(-t1 / 0.0026) * 0.84
    )
    r1 /= np.max(np.abs(r1)) + 1e-12
    mix_add(out, r1, int(round(1 * step_s * SR)), 0.76, 0.76)

    # 1.067s: SNES dry cartridge detent
    r2 = sfx_cartridge_switch()
    mix_add(out, r2, int(round(2 * step_s * SR)), 0.78, 0.78)

    # 1.600s: Dreamcast VMU 512 B — single clean authentic LC8670 piezo blip + tight dry wooden tap (zero trailer boom!)
    i_lock = int(round(3 * step_s * SR))
    vmu_bp = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(0xC4), dur_s=0.056, amp=0.92))
    n_tap = int(0.065 * SR)
    t_tap = np.arange(n_tap) / SR
    tap = np.sin(2.0 * math.pi * (82.0 + 48.0 * np.exp(-t_tap / 0.008)) * t_tap) * np.exp(-t_tap / 0.022)
    mix_add(out, tap, i_lock, 0.56, 0.56)
    mix_add(out, vmu_bp, i_lock, 0.86, 0.86)
    return out


def generate_vmu_assets_v18() -> dict[str, Path]:
    """Capture & render v18 frame-locked LC8670 assets @ 112.5 BPM (writes ONLY *_v18.wav — prior assets untouched!)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # ---- A. vmu-ssm-512b: Cold Open ELI5 micro-ticks (1.25b) + Act III Smoke VMU r/AITA (2.00b) ----
    ssm_mod = _load_vmu_emu(REPO / "vmu/smol-language-model")
    rom_ssm = (REPO / "vmu/smol-language-model" / "rom" / "out" / "vmu_ssm.vms").read_bytes()
    emu1 = ssm_mod.VMUEmulator(rom_ssm)
    emu1.run(500_000)
    boot_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    r = emu1.state.ram[0]
    r[0x5E], r[0x5F], r[0x60], r[0x61], r[0x68] = 0xFE, 0xCA, 4, 1, 0
    emu1.set_buttons(ssm_mod.BTN_A)
    emu1.run(200_000_000)
    emu1.set_buttons(0)
    emu1.run(2000)
    gen_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    emu1.state.buzz_count = 0
    emu1.set_buttons(ssm_mod.BTN_UP)
    emu1.run(500_000)
    emu1.set_buttons(0)
    up_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    tok_ticks = gen_t1lr[:-2] if len(gen_t1lr) > 2 else gen_t1lr

    # A1: Cold Open ELI5 micro-ticks (1.25 bars = 2.6667 s; calm typing 0.08..1.72 s, silent deadpan pause 1.72..2.67 s!)
    dur_cold = 1.25 * BAR_V18
    buf_cold = np.zeros((int(round(dur_cold * SR)), 2), dtype=np.float64)
    n_eli = min(14, len(tok_ticks))
    for i in range(n_eli):
        ts = 0.08 + (i / max(1, n_eli - 1)) * 1.56
        blip = ceramic_piezo_blip(t1lr_to_hz(tok_ticks[i]), dur_s=0.020, amp=0.44)
        gl, gr = pan_gains(-0.18 + 0.36 * (i / max(1, n_eli - 1)))
        mix_add(buf_cold, blip, int(ts * SR), gl, gr)
    buf_cold = _smooth_piezo_eq(buf_cold)
    p_cold = DATA_DIR / "vmu_eli5_cold_v18.wav"
    write_wav_stereo(p_cold, buf_cold * 0.85)
    paths["vmu_eli5_cold"] = p_cold

    # A2: Act III Smoke VMU r/AITA (2.00 bars = 4.2667 s, b23.50-25.50; upvote @ t_norm=0.85 = +3.627 s!)
    dur_lm = 2.0 * BAR_V18
    buf_lm = np.zeros((int(round(dur_lm * SR)), 2), dtype=np.float64)
    for idx, t1lr in enumerate(boot_t1lr[:2]):
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.032, amp=0.58)
        gl, gr = pan_gains(-0.16 if idx == 0 else 0.16)
        mix_add(buf_lm, blip, int((0.03 + idx * 0.068) * SR), gl, gr)
    n_tok = len(tok_ticks)
    for i, t1lr in enumerate(tok_ticks):
        ts = 0.38 + (i / max(1, n_tok)) * 3.06
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.022, amp=0.46)
        gl, gr = pan_gains(-0.20 + 0.40 * (i / max(1, n_tok - 1)))
        mix_add(buf_lm, blip, int(ts * SR), gl, gr)
    buf_lm = _smooth_piezo_eq(buf_lm)
    up_s = 0.85 * dur_lm
    for idx, t1lr in enumerate(up_t1lr[:2]):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.052, amp=0.84))
        gl, gr = pan_gains(-0.12 if idx == 0 else 0.12)
        mix_add(buf_lm, blip, int((up_s + idx * 0.082) * SR), gl, gr)
    p_lm = DATA_DIR / "vmu_lm_audio_v18.wav"
    write_wav_stereo(p_lm, buf_lm * 0.85)
    paths["vmu_lm"] = p_lm

    # ---- B. vmu_cats_audio_v18.wav (1.25 bars = 2.6667 s, b25.50-26.75; calmer 24 tiles + 0.8s hold!) ----
    cat_mod = _load_vmu_emu(REPO / "vmu/image-gen")
    rom_cat = (REPO / "vmu/image-gen" / "rom" / "out" / "vmu_cats.vms").read_bytes()
    emu2 = cat_mod.VMUEmulator(rom_cat)
    emu2.run(500_000)
    emu2.state.buzz_count = 0
    emu2.set_buttons(cat_mod.BTN_A)
    emu2.run(200_000_000)
    cat_t1lr = [ev["t1lr"] for ev in emu2.buzz_events() if ev["on"]]
    tile_ticks = cat_t1lr[:24]
    cat_chime = cat_t1lr[24:26]

    dur_cats = 1.25 * BAR_V18
    buf_cats = np.zeros((int(round(dur_cats * SR)), 2), dtype=np.float64)
    sweep_dur = 0.68 * dur_cats  # 1.81 s calm tile sweep -> 0.85 s crisp hold!
    for i, t1lr in enumerate(tile_ticks):
        ts = 0.025 + (i / max(1, len(tile_ticks))) * sweep_dur
        blip = ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.022, amp=0.46 + 0.007 * i)
        col = i % 6
        gl, gr = pan_gains(-0.34 + 0.68 * (col / 5.0))
        mix_add(buf_cats, blip, int(ts * SR), gl, gr)
    buf_cats = _smooth_piezo_eq(buf_cats)
    for idx, t1lr in enumerate(cat_chime):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.050, amp=0.80))
        gl, gr = pan_gains(-0.14 if idx == 0 else 0.14)
        mix_add(buf_cats, blip, int((0.70 * dur_cats + idx * 0.080) * SR), gl, gr)
    p_cats = DATA_DIR / "vmu_cats_audio_v18.wav"
    write_wav_stereo(p_cats, buf_cats * 0.85)
    paths["vmu_cats"] = p_cats

    # ---- C. vmu_bytebeat_riser_v18.wav (1.50 bars = 3.2000 s, b26.75-28.25; EXACT t=0.40 = 1.280 s live solo!) ----
    bb_mod = _load_vmu_emu(REPO / "vmu/code-gen")
    rom_bb = (REPO / "vmu/code-gen" / "rom" / "out" / "vmu_bytecode.vms").read_bytes()
    emu3 = bb_mod.VMUEmulator(rom_bb)
    emu3.run(500_000)
    emu3.set_buttons(bb_mod.BTN_A)
    emu3.run(80_000)
    emu3.set_buttons(0)
    emu3.state.buzz_count = 0
    emu3.run(37_000_000)
    n_ev = min(emu3.state.buzz_count, bb_mod.MAX_BUZZ_EVENTS)
    raw_evs = [
        (emu3.state.buzz_events[i].cycle, emu3.state.buzz_events[i].on, emu3.state.buzz_events[i].t1lr)
        for i in range(n_ev)
        if emu3.state.buzz_events[i].on
    ]
    dedup: list[tuple[int, int]] = []
    for cyc, _, t1lr in raw_evs:
        if not dedup or cyc - dedup[-1][0] > 1000:
            dedup.append((cyc, int(t1lr)))

    live_start = next((i for i, (_, t) in enumerate(dedup) if t <= 0x70), max(0, len(dedup) - 24))
    codegen_t1lrs = [t for _, t in dedup[: max(0, live_start - 2)]]
    bb_chime = [t for _, t in dedup[max(0, live_start - 2) : live_start]]
    if len(bb_chime) < 2:
        bb_chime = [0xA0, 0xC0]
    live_t1lrs = [t for _, t in dedup[live_start:]]
    peak_i = int(np.argmax([t1lr_to_hz(t) for t in live_t1lrs[:24]])) if live_t1lrs else 0
    upward_arc = live_t1lrs[: peak_i + 1]
    if len(upward_arc) < 8:
        upward_arc = live_t1lrs[:16] if live_t1lrs else [0x50, 0x70, 0x90, 0xA8, 0xB8, 0xC4]

    dur_bb = 1.50 * BAR_V18  # exact 3.2000 s (b26.75 -> b28.25)
    n_bb = int(round(dur_bb * SR))
    buf_bb = np.zeros((n_bb, 2), dtype=np.float64)

    # Compile clicks across 0.00..1.16 s (b26.75..27.30)
    for i in range(8):
        t1lr = codegen_t1lrs[i % max(1, len(codegen_t1lrs))] if codegen_t1lrs else 0xB8
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.024, amp=0.56))
        gl, gr = pan_gains(-0.24 + 0.48 * (i / 7.0))
        mix_add(buf_bb, blip, int(round((0.03 + i * 0.140) * SR)), gl, gr)
    for idx, t1lr in enumerate(bb_chime[:2]):
        blip = _smooth_piezo_eq(ceramic_piezo_blip(t1lr_to_hz(t1lr), dur_s=0.036, amp=0.72))
        gl, gr = pan_gains(-0.12 if idx == 0 else 0.12)
        mix_add(buf_bb, blip, int(round((1.12 + idx * 0.062) * SR)), gl, gr)

    # EXACT t_norm = 0.40 -> 0.60 * BAR_V18 = 1.2800 s (b27.35): Clean 1.920 s musical LC8670 Bytebeat solo!
    start_bb = int(round(0.60 * BAR_V18 * SR))  # 61,440 samples = 1.280000 s exact!
    n_cont = n_bb - start_bb                    # 92,160 samples = 1.920000 s exact!
    # Authentic musical LC8670 pitch phrase (stays rich & clear, never piercingly screechy!)
    solo_seq = [t1lr_to_hz(upward_arc[min(len(upward_arc) - 1, int(round(k * (len(upward_arc) - 1) / 15.0)))]) for k in range(16)]
    freq_arr = np.empty(n_cont, dtype=np.float64)
    amp_arr = np.empty(n_cont, dtype=np.float64)
    step_samples = n_cont / len(solo_seq)
    for s_idx, hz in enumerate(solo_seq):
        i0 = int(round(s_idx * step_samples))
        i1 = int(round((s_idx + 1) * step_samples))
        freq_arr[i0:i1] = hz
        loc_t = np.linspace(0.0, 1.0, max(1, i1 - i0))
        gate = np.minimum(1.0, loc_t / 0.05) * (0.76 + 0.24 * np.exp(-loc_t * 3.4))
        # Subtle warm level taper on highest notes so phone speakers stay silky!
        hi_taper = 1.0 - 0.22 * max(0.0, (hz - 1200.0) / 1000.0)
        amp_arr[i0:i1] = gate * (0.64 + 0.28 * (s_idx / 15.0)) * hi_taper

    alpha_g = 1.0 - math.exp(-1.0 / (0.0045 * SR))
    freq_sm = signal.lfilter([alpha_g], [1.0, -(1.0 - alpha_g)], freq_arr, zi=[freq_arr[0] * (1.0 - alpha_g)])[0]
    sq_m = polyblep_pulse(freq_sm, n_cont, pw=0.50) * amp_arr
    # Authentic phase-coherent mono 1-bit VMU piezo speaker (L/R = +1.00 -> ZERO mono-phone phase wobble!)
    bp_m = peaking_eq(butter_filter(sq_m, "band", (480.0, 2900.0), order=2), 1950.0, -3.2, q=1.15)
    f_end = int(0.022 * SR)
    bp_m[-f_end:] *= np.linspace(1.0, 0.0, f_end)
    pk_bb = float(np.max(np.abs(bp_m))) + 1e-12
    buf_bb[start_bb:, 0] += (bp_m / pk_bb) * 0.82
    buf_bb[start_bb:, 1] += (bp_m / pk_bb) * 0.82

    p_bb = DATA_DIR / "vmu_bytebeat_riser_v18.wav"
    write_wav_stereo(p_bb, buf_bb)
    paths["vmu_bytebeat"] = p_bb
    return paths


def render_soundtrack_v18(out_wav: Path | None = None) -> Path:
    """Compose & master anti-cheese 112.5 BPM / 36.0-bar (76.8000 s) hardware-electronic score."""
    if out_wav is None:
        out_wav = OUT_DIR / "soundtrack_v18.wav"

    print("[audio_engine v18] Step 1/5: Extracting frame-locked 112.5 BPM LC8670 VMU assets (*_v18.wav)...")
    vmu_paths = generate_vmu_assets_v18()
    for k, p in vmu_paths.items():
        print(f"  wrote {p} ({p.stat().st_size // 1024} KB)")

    print("[audio_engine v18] Step 2/5: Composing 36-bar @ 112.5 BPM dry analog hardware-electronic score...")
    N = TOTAL_N_V18
    drums = np.zeros((N, 2), dtype=np.float64)
    kick_bus = np.zeros((N, 2), dtype=np.float64)
    bass_bus = np.zeros((N, 2), dtype=np.float64)
    chord_bus = np.zeros((N, 2), dtype=np.float64)
    pluck_bus = np.zeros((N, 2), dtype=np.float64)
    room_send = np.zeros((N, 2), dtype=np.float64)
    delay_send = np.zeros((N, 2), dtype=np.float64)
    foley_bus = np.zeros((N, 2), dtype=np.float64)     # ONLY authentic physical hardware sounds (NEVER gated!)
    diegetic_bus = np.zeros((N, 2), dtype=np.float64)  # 5.87s real SNES SPC700 + real VMU LC8670 audio

    kick_dry = synth_808_dry_kick()
    rim = synth_dry_rim_snare("rim", seed=1802)
    snare_dry = synth_dry_rim_snare("snare", seed=1804)
    hat_c = synth_micro_hat(False, seed=1805)
    hat_o = synth_micro_hat(True, seed=1806)
    shk_hi = synth_shaker_16(0.55, seed=1807)
    shk_lo = synth_shaker_16(0.30, seed=1808)
    wood_hi = synth_po_wood_clock(820.0, pan=0.24, seed=1811)
    wood_lo = synth_po_wood_clock(640.0, pan=-0.24, seed=1812)

    kick_hits: list[tuple[int, float]] = []

    def q_idx(bar_f: float, s16: int = 0, swing: bool = True) -> int:
        t_s = bar_f * BAR_V18 + s16 * STEP16_V18
        if swing and (s16 % 2 == 1):
            t_s += 0.044 * STEP16_V18  # Subtle human Four-Tet / J-Dilla micro-swing!
        return int(round(t_s * SR))

    # Chord palette — lush, warm, understated jazz-electronic voicings in A Dorian / A minor
    C_AM9 = [57, 60, 64, 67, 71]
    C_G69 = [55, 59, 62, 64, 69]
    C_FMAJ9 = [53, 57, 60, 64, 67]
    C_DM9 = [50, 53, 57, 60, 64]
    C_EM9 = [52, 55, 59, 62, 67]
    C_CMAJ9 = [48, 52, 55, 59, 62]

    # ------------------------------------------------------------------
    # 1. COLD OPEN (b0.00-2.50 = 0.00-5.333 s): Deadpan 2-Beat Contrast
    # ------------------------------------------------------------------
    # b0.00-1.25 (Mario 3DGS active light -> calm scatter): sparse dry analog pulse + lingering Am9 Rhodes!
    rh_open = synth_wurlitzer_rhodes(C_AM9, 4.6 * BEAT_V18, bright=0.88, rel_s=0.65, seed=1820)
    mix_add(chord_bus, rh_open, b18_idx(0.00), 0.72, 0.72)
    mix_add(room_send, rh_open, b18_idx(0.00), 0.24, 0.24)
    jn_open = synth_juno_warm_chord(C_AM9[:4], 4.4 * BEAT_V18, bright=0.55, seed=1821)
    mix_add(chord_bus, jn_open, b18_idx(0.00), 0.34, 0.34)
    for b_off, s_list in [(0.0, [0, 8]), (1.0, [0])]:
        for s16 in s_list:
            idx = q_idx(b_off, s16, swing=False)
            mix_add(kick_bus, kick_dry, idx, 0.64, 0.64)
            kick_hits.append((idx, 0.55))
    for s16 in [4, 12]:
        mix_add(drums, rim, q_idx(0.0, s16, swing=False), 0.56, 0.56)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.22 if (s16 // 2) % 2 == 0 else 0.22)
        mix_add(drums, hat_c, q_idx(0.0, s16), 0.26 * gl, 0.26 * gr)
    for s16, d_st in [(0, 2.2), (6, 1.8), (10, 1.5), (16, 2.0)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(33, d_st * STEP16_V18, accent=0.72), q_idx(0.0, s16), 0.68, 0.68)

    # b1.25-2.50 (Smoke VMU R/ELI5): quiet warm Fmaj9 Rhodes + sparse sub-pulse (room for real ELI5 ticks + smirk!)
    rh_eli = synth_wurlitzer_rhodes(C_FMAJ9, 3.6 * BEAT_V18, bright=0.76, rel_s=0.60, seed=1822)
    mix_add(chord_bus, rh_eli, b18_idx(1.25), 0.52, 0.52)
    mix_add(room_send, rh_eli, b18_idx(1.25), 0.18, 0.18)
    for b_pos, m_b in [(1.25, 29), (1.75, 29), (2.25, 31)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(m_b, 2.0 * STEP16_V18, accent=0.52), b18_idx(b_pos), 0.48, 0.48)
    mix_add(kick_bus, kick_dry, b18_idx(1.25), 0.44, 0.44)
    mix_add(kick_bus, kick_dry, b18_idx(2.00), 0.44, 0.44)
    mix_add(drums, wood_lo, b18_idx(1.50), 0.24, 0.24)
    mix_add(drums, wood_hi, b18_idx(2.25), 0.28, 0.28)

    # ------------------------------------------------------------------
    # 2. TITLE TRIPTYCH (b2.50-4.00) + ACT I (b4.00-9.50)
    #    Warm confident dry analog groove; 1-beat clean rest @ b5.75-6.00 -> Solo 386!
    # ------------------------------------------------------------------
    act1_blocks = [
        # (b_start, dur_bars, root_midi, chord_midis, is_title, is_386, is_3up)
        (2.50, 1.50, 33, C_AM9, True, False, False),       # Title (1.50b: Am9 -> G69 on last 0.5b!)
        (4.00, 1.00, 29, C_FMAJ9, False, False, False),    # 3DGS Exp Pt1
        (5.00, 1.00, 26, C_DM9, False, False, False),      # 3DGS Exp Pt2 (b5.75-6.00 CLEAN 1-BEAT REST!)
        (6.00, 1.00, 33, C_AM9, False, True, False),       # Solo 386 Pt1
        (7.00, 0.75, 31, C_G69, False, True, False),       # Solo 386 Pt2
        (7.75, 1.00, 29, C_FMAJ9, False, False, True),     # 3-Up SNES Pt1
        (8.75, 0.75, 31, C_G69, False, False, True),       # 3-Up SNES Pt2 -> lifts smoothly into Act II!
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, is_title, is_386, is_3up) in enumerate(act1_blocks):
        n_steps = int(round(dur_b * 16))
        # Chords: warm dry Rhodes + gentle Juno-60 halo
        if is_title:
            rh1 = synth_wurlitzer_rhodes(C_AM9, 3.6 * BEAT_V18, bright=0.90, seed=1830)
            mix_add(chord_bus, rh1, b18_idx(2.50), 0.74, 0.74)
            mix_add(room_send, rh1, b18_idx(2.50), 0.24, 0.24)
            jn1 = synth_juno_warm_chord(C_AM9, 3.6 * BEAT_V18, bright=0.72, seed=1831)
            mix_add(chord_bus, jn1, b18_idx(2.50), 0.50, 0.50)
            rh2 = synth_wurlitzer_rhodes(C_G69, 1.8 * BEAT_V18, bright=0.86, seed=1832)
            mix_add(chord_bus, rh2, b18_idx(3.50), 0.70, 0.70)
            mix_add(delay_send, rh2, b18_idx(3.50), 0.22, 0.22)
        else:
            ch_dur = (dur_b - (0.25 if b0 == 5.0 else 0.0)) * 3.6 * BEAT_V18
            jn = synth_juno_warm_chord(ch_m, ch_dur, bright=0.78 if is_3up else 0.66, seed=1835 + blk_i)
            mix_add(chord_bus, jn, b18_idx(b0), 0.48 if is_3up else 0.42, 0.48 if is_3up else 0.42)
            mix_add(room_send, jn, b18_idx(b0), 0.20, 0.20)
            rh = synth_wurlitzer_rhodes(ch_m, min(2.4, dur_b * 3.0) * BEAT_V18, bright=0.86 if is_3up else 0.80, seed=1845 + blk_i)
            mix_add(chord_bus, rh, b18_idx(b0), 0.62, 0.62)
            mix_add(delay_send, rh, b18_idx(b0), 0.20, 0.20)
            if dur_b >= 1.0 and b0 != 5.0:
                rh_b = synth_wurlitzer_rhodes(ch_m[1:], 1.3 * BEAT_V18, bright=0.82, seed=1855 + blk_i)
                mix_add(chord_bus, rh_b, q_idx(b0, 6), 0.44, 0.44)

        # Dry 808 + rim/snare + micro-hats + rubbery minimal bass (with CLEAN 1-BEAT REST at b5.75-6.00!)
        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if 5.75 <= abs_b < 6.00:
                continue  # Clean 1-beat dry rest right before Solo 1989 Intel 386!
            # Skip Beat 1 kick right on 6.00 so the 1989 IBM POST beep breathes cleanly!
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8) or (is_3up and loc == 14):
                if not (abs_b == 6.0):
                    gk = 0.72 if loc in (0, 8) else 0.52
                    mix_add(kick_bus, kick_dry, idx, gk, gk)
                    kick_hits.append((idx, gk * 0.90))
            if loc in (4, 12):
                mix_add(drums, rim, idx, 0.66, 0.66)
                if is_title or is_3up:
                    mix_add(drums, snare_dry, idx, 0.44, 0.44)
                    mix_add(room_send, snare_dry, idx, 0.14, 0.14)
            if loc in (2, 10) and (is_title or is_3up):
                gl, gr = pan_gains(0.26 if loc == 2 else -0.26)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            elif loc % 2 == 0 or (is_3up and loc in (7, 15)):
                gl, gr = pan_gains(-0.22 if loc % 4 == 0 else 0.22)
                mix_add(drums, hat_c, idx, (0.34 if loc % 4 == 2 else 0.22) * gl, (0.34 if loc % 4 == 2 else 0.22) * gr)

            # Rubbery dry minimal bass with generous breathing space between notes!
            cur_r = 31 if (is_title and s16 >= 16) else r_m
            if loc in (0, 6, 8, 14):
                if not (abs_b == 6.0):
                    m_note = cur_r + (12 if loc == 14 else 0)
                    d_st = 2.4 if loc in (0, 8) else 1.5
                    bn = synth_rubbery_dry_bass(m_note, d_st * STEP16_V18, accent=0.84 if loc in (0, 8) else 0.70)
                    mix_add(bass_bus, bn, idx, 0.78, 0.78)

    # ------------------------------------------------------------------
    # 3. ACT II (b9.50-19.50 = 10.00 bars = 21.333 s):
    #    Four-Tet / Teenage-Engineering Dry Modular Electro Pocket!
    #    (NO cheesy vibrato saw lead! Evolving modular pluck + Dorian chords + dry groove!)
    # ------------------------------------------------------------------
    act2_cycle_roots = [26, 31, 24, 33]  # D -> G -> C -> A (fresh cool A Dorian chapter!)
    act2_cycle_chords = [C_DM9, C_G69, C_CMAJ9, C_AM9]
    act2_pluck_patterns = [
        [(0, 64), (3, 69), (6, 72), (10, 69), (12, 67), (14, 64)],  # Dm9 wooden modular pattern
        [(0, 62), (3, 67), (6, 71), (10, 69), (12, 67), (14, 62)],  # G69
        [(0, 64), (3, 67), (6, 71), (10, 74), (12, 71), (14, 67)],  # Cmaj9
        [(0, 64), (3, 69), (6, 72), (10, 71), (12, 67), (14, 64)],  # Am9
    ]
    for bar_i in range(10):
        b0 = 9.50 + bar_i
        cy = bar_i % 4
        r_m = act2_cycle_roots[cy]
        ch_m = act2_cycle_chords[cy]
        is_second_half = bar_i >= 5  # Subtle harmonic richness across Mixer / Arcade / Mini-ARC (b14.5-19.5)

        # Warm dry Juno-60 + Rhodes voicings (with subtle lift on Mixer 60fps @ b15.625!)
        jn = synth_juno_warm_chord(ch_m, 3.3 * BEAT_V18, bright=0.76 if is_second_half else 0.66, seed=1860 + bar_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.44, 0.44)
        mix_add(room_send, jn, b18_idx(b0), 0.18, 0.18)
        if bar_i in (0, 2, 4, 6, 8) or is_second_half:
            rh = synth_wurlitzer_rhodes(ch_m, 2.2 * BEAT_V18, bright=0.84, seed=1870 + bar_i)
            mix_add(chord_bus, rh, q_idx(b0, 0 if bar_i % 2 == 0 else 6), 0.50, 0.50)
            mix_add(delay_send, rh, q_idx(b0, 0 if bar_i % 2 == 0 else 6), 0.20, 0.20)

        # Dry 808 + tight snare/rim + silky micro-shaker (final beat b19.25-19.50 pulls cleanly out into SNES Music!)
        for s16 in range(16):
            abs_b = b0 + s16 / 16.0
            if abs_b >= 19.25:
                continue  # Clean 1-beat breath right before physical SNES power switch @ b19.50!
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (bar_i % 2 == 1 and s16 == 14):
                gk = 0.74 if s16 in (0, 8) else 0.54
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.92))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.64, 0.64)
                mix_add(drums, snare_dry, idx, 0.48 if is_second_half else 0.36, 0.48 if is_second_half else 0.36)
                mix_add(room_send, snare_dry, idx, 0.14, 0.14)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.28 if s16 == 2 else -0.28)
                mix_add(drums, hat_o, idx, 0.28 * gl, 0.28 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.30 if s16 % 2 == 0 else 0.30)
                mix_add(drums, shk, idx, 0.32 * gl, 0.32 * gr)
                if s16 % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.22 * gr, 0.22 * gl)

        # Rubbery minimal dry analog bass (syncopated pocket with clean negative space!)
        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.88), (3, 12, 1.1, 0.76), (6, 0, 1.6, 0.80), (8, 0, 2.0, 0.86), (11, 12, 1.0, 0.74), (14, 0, 1.3, 0.78)]:
            if b0 + s16 / 16.0 >= 19.25:
                continue
            bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.80, 0.80)

        # Tactile wooden Buchla/Elektron modular pluck arpeggio (replaces ALL cheesy vibrato saw leads!)
        for p_i, (s16, m_p) in enumerate(act2_pluck_patterns[cy]):
            if b0 + s16 / 16.0 >= 19.25:
                continue
            pan = -0.42 if (p_i % 2 == 0) else 0.42
            # Subtle octave sparkle in second half (Mixer/Arcade/ARC) — restrained, tactile, never loud!
            note_m = m_p + (12 if (is_second_half and p_i == 2) else 0)
            plk = synth_modular_pluck(note_m, dur_s=0.145, pan=pan, bright=0.88 if is_second_half else 0.76)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.28, 0.28)
            mix_add(room_send, plk, idx, 0.14, 0.14)

    # ------------------------------------------------------------------
    # 4. ACT III (b23.50-29.50 = 6.00 bars = 12.800 s):
    #    OP-1 / Pocket-Operator Minimal Groove (Smoke b23.5-25.5, Pearl b25.5-26.75, Blue Compile b26.75-27.35)
    #    -> CLEAN 1.92 s NAKED 1-BIT BYTEBEAT SOLO (b27.35-28.25, gated below!)
    #    -> Warm OP-1 Pocket Returns for 3-VMU Bench Trio (b28.25-29.50)!
    # ------------------------------------------------------------------
    act3_bars = [
        (23.50, 1.00, 33, C_AM9),    # Smoke VMU Pt1
        (24.50, 1.00, 33, C_AM9),    # Smoke VMU Pt2
        (25.50, 1.25, 31, C_G69),    # Pearl VMU (1.25b)
        (26.75, 0.60, 29, C_FMAJ9),  # Blue VMU Compile (0.60b -> clean cut @ b27.35 for 1.92s naked solo!)
        (28.25, 1.25, 33, C_AM9),    # 3-VMU Bench Trio (warm OP-1 pocket returns cleanly!)
    ]
    for a3_i, (b0, dur_b, r_m, ch_m) in enumerate(act3_bars):
        n_steps = int(round(dur_b * 16))
        # Soft Rhodes-kalimba Beat 1 chord-tick + warm Juno halo (audible on phones & headphones!)
        kal = synth_po_kalimba_chord(ch_m[:4], dur_s=0.46, seed=1890 + a3_i)
        mix_add(chord_bus, kal, b18_idx(b0), 0.54, 0.54)
        mix_add(delay_send, kal, b18_idx(b0), 0.22, 0.22)
        mix_add(room_send, kal, b18_idx(b0), 0.18, 0.18)
        jn = synth_juno_warm_chord(ch_m[:4], dur_b * 3.4 * BEAT_V18, bright=0.42, seed=1895 + a3_i)
        mix_add(chord_bus, butter_filter(jn, "low", 1180.0, order=2), b18_idx(b0), 0.44, 0.44)
        if dur_b >= 1.0:
            kal2 = synth_po_kalimba_chord(ch_m[1:4], dur_s=0.26, seed=1905 + a3_i)
            mix_add(chord_bus, kal2, q_idx(b0, 10), 0.30, 0.30)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 8):
                mix_add(kick_bus, kick_dry, idx, 0.58, 0.58)
                kick_hits.append((idx, 0.42))
            if loc in (2, 6, 10, 14):
                wk = wood_hi if loc in (2, 10) else wood_lo
                mix_add(drums, wk, idx, 0.42, 0.42)
            elif loc in (4, 12) and a3_i == 4:
                # Subtle rim returns on 3-VMU Bench Trio!
                mix_add(drums, rim, idx, 0.46, 0.46)
            if loc in (0, 3, 6, 8, 12):
                sp = synth_po_sub_pulse(r_m, dur_s=1.5 * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.72, phone_warm=True)
                mix_add(bass_bus, sp, idx, 0.74, 0.74)

    # ------------------------------------------------------------------
    # 5. QUIET PLAYABLE 3DGS BREATH (b29.50-30.25 = 1.60 s)
    #    + ACT IV PLAYABLE SNES 3DGS GAMES (b30.25-33.75 = 7.47 s)
    #    + OUTRO NATURAL RHODES DECAY (b33.75-36.00 = 4.80 s)
    # ------------------------------------------------------------------
    # b29.50-30.25: Quiet 1.60s minimal bass breath + faint Juno pad (ZERO radar ping, ZERO EDM fill!)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=2.6 * BEAT_V18, accent=0.60, phone_warm=True), b18_idx(29.50), 0.52, 0.52)
    jn_br = synth_juno_warm_chord(C_AM9[:4], 2.6 * BEAT_V18, bright=0.34, seed=1910)
    mix_add(chord_bus, butter_filter(jn_br, "low", 920.0, order=2), b18_idx(29.50), 0.34, 0.34)

    # b30.25-33.75 (3.50 bars): Confident, sleek driving dry analog electro pulse (NO supersaw hype drop!)
    act4_blocks = [
        (30.25, 1.50, 33, C_AM9),    # Specimen Tube (1.50b: Am9 -> G69 on last 0.5b!)
        (31.75, 1.00, 29, C_FMAJ9),  # Unspoiled Boss Pt1 (Fmaj9)
        (32.75, 1.00, 28, C_EM9),    # Unspoiled Boss Pt2 (Em9 -> resolves cleanly into Outro F -> G -> Am9!)
    ]
    act4_plucks = [
        [(0, 69), (3, 72), (6, 76), (10, 72), (14, 69), (16, 67), (19, 71), (22, 74)],
        [(0, 69), (3, 72), (6, 76), (10, 72), (12, 69), (14, 67)],
        [(0, 67), (3, 71), (6, 74), (10, 71), (12, 67), (14, 64)],
    ]
    for a4_i, (b0, dur_b, r_m, ch_m) in enumerate(act4_blocks):
        n_steps = int(round(dur_b * 16))
        if a4_i == 0:
            # Specimen Tube: Am9 (1.0b) -> G69 (0.5b)
            jn1 = synth_juno_warm_chord(C_AM9, 3.6 * BEAT_V18, bright=0.84, seed=1920)
            mix_add(chord_bus, jn1, b18_idx(30.25), 0.56, 0.56)
            mix_add(room_send, jn1, b18_idx(30.25), 0.22, 0.22)
            rh1 = synth_wurlitzer_rhodes(C_AM9, 3.2 * BEAT_V18, bright=0.90, seed=1921)
            mix_add(chord_bus, rh1, b18_idx(30.25), 0.64, 0.64)
            jn2 = synth_juno_warm_chord(C_G69, 1.8 * BEAT_V18, bright=0.86, seed=1922)
            mix_add(chord_bus, jn2, b18_idx(31.25), 0.56, 0.56)
        else:
            jn = synth_juno_warm_chord(ch_m, 3.6 * BEAT_V18, bright=0.88, seed=1924 + a4_i)
            mix_add(chord_bus, jn, b18_idx(b0), 0.58, 0.58)
            mix_add(room_send, jn, b18_idx(b0), 0.22, 0.22)
            rh = synth_wurlitzer_rhodes(ch_m, 2.8 * BEAT_V18, bright=0.92, seed=1928 + a4_i)
            mix_add(chord_bus, rh, b18_idx(b0), 0.62, 0.62)
            mix_add(delay_send, rh, b18_idx(b0), 0.22, 0.22)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8, 14):
                gk = 0.80 if loc in (0, 8) else 0.58
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.95))
            if loc in (4, 12):
                mix_add(drums, rim, idx, 0.68, 0.68)
                mix_add(drums, snare_dry, idx, 0.58, 0.58)
                mix_add(room_send, snare_dry, idx, 0.16, 0.16)
            if loc in (2, 10):
                gl, gr = pan_gains(0.30 if loc == 2 else -0.30)
                mix_add(drums, hat_o, idx, 0.34 * gl, 0.34 * gr)
            else:
                shk = shk_hi if loc in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.28 if loc % 2 == 0 else 0.28)
                mix_add(drums, shk, idx, 0.34 * gl, 0.34 * gr)
                if loc % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.26 * gr, 0.26 * gl)

            cur_r = 31 if (a4_i == 0 and s16 >= 16) else r_m
            if loc in (0, 3, 6, 8, 11, 14):
                semi = 12 if loc in (3, 11) else 0
                d_st = 2.0 if loc in (0, 8) else 1.25
                bn = synth_rubbery_dry_bass(cur_r + semi, d_st * STEP16_V18, accent=0.92 if loc in (0, 8) else 0.78)
                mix_add(bass_bus, bn, idx, 0.86, 0.86)

        for p_i, (s16, m_p) in enumerate(act4_plucks[a4_i]):
            pan = -0.44 if (p_i % 2 == 0) else 0.44
            plk = synth_modular_pluck(m_p, dur_s=0.145, pan=pan, bright=0.90)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.26, 0.26)

    # b33.75-34.50 (1.60 s living 16-demo wall): Warm Fmaj9 -> G69 gliding effortlessly into Outro URL!
    for idx_o, (b_o, r_o, ch_o) in enumerate([(33.75, 29, C_FMAJ9), (34.125, 31, C_G69)]):
        jn_o = synth_juno_warm_chord(ch_o, 1.45 * BEAT_V18, bright=0.78, seed=1940 + idx_o)
        mix_add(chord_bus, jn_o, b18_idx(b_o), 0.52, 0.52)
        rh_o = synth_wurlitzer_rhodes(ch_o, 1.45 * BEAT_V18, bright=0.86, seed=1942 + idx_o)
        mix_add(chord_bus, rh_o, b18_idx(b_o), 0.62, 0.62)
        mix_add(bass_bus, synth_rubbery_dry_bass(r_o, 2.2 * STEP16_V18, accent=0.80), b18_idx(b_o), 0.78, 0.78)
        mix_add(kick_bus, kick_dry, b18_idx(b_o), 0.66, 0.66)
    mix_add(drums, rim, b18_idx(34.00), 0.58, 0.58)
    mix_add(drums, hat_c, b18_idx(33.875), 0.26, 0.22)
    mix_add(drums, hat_c, b18_idx(34.25), 0.22, 0.26)

    # b34.50-36.00 (73.600-76.800 s = 3.20 s steady dcower.com/anachronisms hold):
    # DRUMS STRIP COMPLETELY AWAY -> warm, dry, understated Am9 Rhodes + Juno-60 chord decaying naturally into silence!
    rh_final = synth_wurlitzer_rhodes([57, 64, 67, 71, 76], 4.2 * BEAT_V18, bright=0.84, rel_s=1.45, seed=1950)
    jn_final = synth_juno_warm_chord([45, 57, 60, 64, 71], 3.8 * BEAT_V18, bright=0.52, seed=1951)
    mix_add(chord_bus, rh_final, b18_idx(34.50), 0.76, 0.76)
    mix_add(room_send, rh_final, b18_idx(34.50), 0.24, 0.24)
    mix_add(chord_bus, jn_final, b18_idx(34.50), 0.44, 0.44)
    # Single soft velvet low A1 root note decaying cleanly alongside the chord (zero crash, zero Disney chime!)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=3.4 * BEAT_V18, accent=0.45, phone_warm=True), b18_idx(34.50), 0.50, 0.50)

    # ------------------------------------------------------------------
    # 6. STRICTLY PHYSICAL HARDWARE FOLEY ONLY (Pruned from 22 -> 7 Real Hardware Cues!)
    # ------------------------------------------------------------------
    print("[audio_engine v18] Step 3/5: Spotting ONLY authentic physical hardware sounds (zero cartoon UI foley)...")
    # 1. b1.25 (2.667 s): Subtle physical detent switching Mario -> Smoke VMU ELI5
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(1.25), 0.24, 0.24)

    # 2. b6.00 (12.800 s): Authentic 1989 IBM 386 CRT flyback + quiet POST beep + subtle stepper HDD ticks
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), b18_idx(6.00), 0.48, 0.48)
    for step_i in range(8):
        ts_hdd = 13.20 + step_i * ((15.35 - 13.20) / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=18386 + step_i), sec_to_idx(ts_hdd), 0.20, 0.20)

    # 3. b19.50 (41.600 s): Physical SNES power-switch detent into 5.87s untouched raw SPC700 music
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(19.50), 0.60, 0.60)

    # 4. b22.25-23.50 (47.467-50.133 s): 4 dry stark mechanical clicks in dead silence (NO trailer boom!)
    mix_add(foley_bus, sfx_ram_dry_clicks_v18(), b18_idx(22.25), 0.88, 0.88)

    # 5. b25.50 & b26.75 (-25 ms pre-roll): Gentle matte polycarbonate VMU bench-slide (Smoke -> Pearl -> Blue)
    vmu_pr = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=1825), b18_idx(25.50) - vmu_pr, 0.36, 0.36)
    mix_add(foley_bus, sfx_vmu_swap(seed=1826), b18_idx(26.75) - vmu_pr, 0.36, 0.36)

    # ------------------------------------------------------------------
    # 7. DIEGETIC REAL SILICON STREAMS (5.87s SNES SPC700 + Real LC8670 VMU!)
    # ------------------------------------------------------------------
    print("[audio_engine v18] Step 4/5: Splicing 5.87s unedited SNES SPC700 music & real LC8670 VMU streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = b18_idx(22.25) - b18_idx(19.50)  # EXACT 5.866667 s (2.75 bars @ 112.5 BPM!)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.23 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.024 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, b18_idx(19.50), 1.0, 1.0)

    _, vmu_cold = read_wav_stereo(vmu_paths["vmu_eli5_cold"])
    mix_add(diegetic_bus, vmu_cold, b18_idx(1.25), 0.56, 0.56)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, b18_idx(23.50), 0.58, 0.58)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, b18_idx(25.50), 0.56, 0.56)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, b18_idx(26.75), 0.68, 0.68)
    mix_add(room_send, vmu_bb, b18_idx(26.75), 0.12, 0.12)

    # ------------------------------------------------------------------
    # 8. GENTLE STUDIO DYNAMICS + INTIMATE ROOM + SURGICAL GATES + EBU R128 MASTER
    # ------------------------------------------------------------------
    print("[audio_engine v18] Step 5/5: Intimate studio mix, surgical clean gates & EBU R128 master (-14 LUFS)...")
    # Gentle, musical sidechain (much subtler than EDM pumping: 0.36 depth -> organic pocket!)
    sc_env = np.ones(N, dtype=np.float64)
    sc_len = int(0.145 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.048)
    duck_shape[: int(0.0035 * SR)] = np.linspace(1.0, 0.0, int(0.0035 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.36 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_bus = kick_bus + drums * 1.02
    bass_sc = bass_bus * sc_env[:, None]
    chord_sc = peaking_eq(chord_bus * (0.48 + 0.52 * sc_env[:, None]), 300.0, -1.2, q=1.0)
    # Tiny intimate studio room (0.52 s RT60, subtle 0.16 return — dry, close, zero stadium wash!)
    room_ret = peaking_eq(apply_plate_reverb(room_send, rt60=0.52, predelay_ms=10.0) * 0.16, 300.0, -1.5, q=1.0)
    del_ret = apply_pingpong_delay(delay_send, delay_s=3.0 * STEP16_V18, feedback=0.26, taps=4) * 0.24

    main_dry = drum_bus + bass_sc * 0.92 + chord_sc * 1.08 + pluck_bus * 1.04
    main_wet = room_ret + del_ret

    # Surgical clean gates (foley_bus & diegetic_bus stay 100% crisp and un-gated!)
    gate_dry = np.ones(N, dtype=np.float64)
    gate_wet = np.ones(N, dtype=np.float64)

    # Gate A: 5.87s Raw SNES SPC700 Music (b19.50-22.25) + 2.67s Stark Deadpan 512 B Scale Card (b22.25-23.50)!
    g_a0 = b18_idx(19.50) + int(0.028 * SR)
    g_a1 = b18_idx(23.50)
    fd_d = int(0.018 * SR)
    fd_w = int(0.075 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.4
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: Clean 1.92 s NAKED 1-BIT BYTEBEAT SOLO (b27.35 -> b28.25 = 58.347 -> 60.267 s)!
    g_s0 = b18_idx(27.35)
    g_s1 = b18_idx(28.25)
    fs = int(0.016 * SR)
    for g in (gate_dry, gate_wet):
        g[g_s0 : g_s0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_s0 + fs : g_s1 - fs] = 0.0
        g[g_s1 - fs : g_s1] = np.linspace(0.0, 1.0, fs)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    # Warm analog master polish (mono sub <120 Hz, subtle warm air, clean soft saturation, gentle Outro fade!)
    lo = butter_filter(mix, "low", 120.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    air = butter_filter(mix, "high", 5800.0, order=2)
    mix = mix + air * 0.22
    mix = butter_filter(mix, "high", 28.0, order=2)
    mix = np.tanh(mix * 0.88) / math.tanh(0.88)

    # Smooth natural decay into pure silence across final 0.55 s of Outro URL hold
    end_f = int(0.55 * SR)
    mix[-end_f:] *= (np.linspace(1.0, 0.0, end_f) ** 1.6)[:, None]

    # 2-pass transparent EBU R128 mastering (-14.0 LUFS, -1.5 dBTP ceiling)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anach_master_v18_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", "loudnorm=I=-14:TP=-1.5:LRA=9:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP=-1.5:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{TOTAL_S_V18:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != N:
        fixed = np.zeros((N, 2), dtype=np.float64)
        n_copy = min(N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine v18] Wrote {out_wav} ({N} samples = {N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


# ===========================================================================
# v19 EVOLUTION: "Authentic Silicon Physics, Musical Evolution & 360px Craft"
# - Keeps v18's exact 112.5 BPM / 36.0-bar (76.800000 s, 3,686,400 samples)
#   Analogue Pocket / Teenage Engineering dry studio palette & zero-cheese ethos!
# - Fixes ALL 4 musical/mix flaws caught in v18:
#   1. Kills 21.3s Act II loop fatigue via clean mid-act harmonic & timbral pivot
#      at EXACT b15.00 (Mixer, 32.00 s): Fmaj9 -> G6/9 -> Em9 -> Am9, warm Rhodes
#      comping + dry muted wooden clave + sparse answer-plucks + open SH-101 bass!
#   2. Fixes -14.8 dB phone-speaker cliff (BlueSolo -> 3VMU_Trio) & Cold Open ELI5
#      presence + re-times vmu_eli5_cold_v19.wav piezo ticks across 0.06..1.76 s
#      locking 1:1 with 0.92x ELI5 typing ("WORK?" @ 1.77 s -> 0.90 s pause)!
#   3. Act IV narrative lift: spacious half-time/syncopated Specimen Tube
#      (b30.25-31.75) -> full tight dry snare + swung 16th hats + moving bass
#      engaging dead-on b31.75 (Destructible 3D Splat Boss -> peak shrapnel)!
#   4. Outro (b33.75-36.00): smooth drum pull-out at b34.25 synced to faster
#      plaque fade (b34.07..34.31 -> 3.60 s steady hold) with organic Am9 Rhodes
#      + Juno-60 decay into pure silence!
# - Preserves ALL soundtrack_v5..v18.wav and *_v13/*_v18.wav assets UNTOUCHED!
# ===========================================================================
def synth_dry_clave(pitch_hz: float = 1180.0, pan: float = 0.0, seed: int = 1901) -> np.ndarray:
    """Dry, tactile Teenage-Engineering / Roland TR-808 muted wooden clave (zero piercing ping!)."""
    rng = np.random.default_rng(seed)
    n = int(round(0.036 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    body = (
        np.sin(2.0 * math.pi * pitch_hz * t) * np.exp(-t / 0.0052) * 0.70
        + np.sin(2.0 * math.pi * (pitch_hz * 1.48) * t) * np.exp(-t / 0.0028) * 0.34
        + butter_filter(rng.standard_normal(n), "band", (1600.0, 5400.0), order=2) * np.exp(-t / 0.0018) * 0.32
    )
    body = butter_filter(body, "band", (420.0, 4200.0), order=2)
    body[-32:] *= np.linspace(1.0, 0.0, 32)
    body /= np.max(np.abs(body)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([body * gl, body * gr], axis=1)


def generate_vmu_assets_v19() -> dict[str, Path]:
    """Generate ONLY vmu_eli5_cold_v19.wav (0.06..1.76 s ticks for 0.92x ELI5) & reuse untouched *_v18.wav assets."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    p_lm = DATA_DIR / "vmu_lm_audio_v18.wav"
    p_cats = DATA_DIR / "vmu_cats_audio_v18.wav"
    p_bb = DATA_DIR / "vmu_bytebeat_riser_v18.wav"
    if not (p_lm.exists() and p_cats.exists() and p_bb.exists()):
        generate_vmu_assets_v18()

    # Extract authentic LC8670 vmu-ssm-512b token tick T1LR sequence
    ssm_mod = _load_vmu_emu(REPO / "vmu/smol-language-model")
    rom_ssm = (REPO / "vmu/smol-language-model" / "rom" / "out" / "vmu_ssm.vms").read_bytes()
    emu1 = ssm_mod.VMUEmulator(rom_ssm)
    emu1.run(500_000)
    emu1.state.buzz_count = 0
    r = emu1.state.ram[0]
    r[0x5E], r[0x5F], r[0x60], r[0x61], r[0x68] = 0xFE, 0xCA, 4, 1, 0
    emu1.set_buttons(ssm_mod.BTN_A)
    emu1.run(200_000_000)
    emu1.set_buttons(0)
    emu1.run(2000)
    gen_t1lr = [ev["t1lr"] for ev in emu1.buzz_events() if ev["on"]]
    tok_ticks = gen_t1lr[:-2] if len(gen_t1lr) > 2 else gen_t1lr

    # Cold Open B ELI5 @ 0.92x (1.25 bars = 2.6667 s): typing spans 0.00..1.77 s ("WORK?" @ 1.77 s!),
    # followed by 0.90 s deadpan silent pause (1.77..2.667 s)!
    dur_cold = 1.25 * BAR_V18
    buf_cold = np.zeros((int(round(dur_cold * SR)), 2), dtype=np.float64)
    n_eli = min(16, len(tok_ticks))
    for i in range(n_eli):
        ts = 0.06 + (i / max(1, n_eli - 1)) * 1.70  # exact 0.060 s -> 1.760 s (locks last tick onto WORK?!)
        blip = ceramic_piezo_blip(t1lr_to_hz(tok_ticks[i]), dur_s=0.022, amp=0.52)
        gl, gr = pan_gains(-0.18 + 0.36 * (i / max(1, n_eli - 1)))
        mix_add(buf_cold, blip, int(round(ts * SR)), gl, gr)
    buf_cold = _smooth_piezo_eq(buf_cold)
    p_cold = DATA_DIR / "vmu_eli5_cold_v19.wav"
    write_wav_stereo(p_cold, buf_cold * 0.88)

    return {
        "vmu_eli5_cold": p_cold,
        "vmu_lm": p_lm,
        "vmu_cats": p_cats,
        "vmu_bytebeat": p_bb,
    }


def render_soundtrack_v19(out_wav: Path | None = None, v20_polish: bool = False, v21_polish: bool = False) -> Path:
    """Compose & master v19/v20/v21 112.5 BPM / 36.0-bar (76.8000 s) hardware-electronic score (zero-cheese, evolving arc)."""
    if v21_polish:
        v20_polish = True
    ver_tag = "v21" if v21_polish else ("v20" if v20_polish else "v19")
    if out_wav is None:
        out_wav = OUT_DIR / f"soundtrack_{ver_tag}.wav"

    print(f"[audio_engine {ver_tag}] Step 1/5: Preparing v19 ELI5 ticks (0.06..1.76 s) & loading untouched v18 VMU assets...")
    vmu_paths = generate_vmu_assets_v19()
    for k, p in vmu_paths.items():
        print(f"  ready {p} ({p.stat().st_size // 1024} KB)")

    print(f"[audio_engine {ver_tag}] Step 2/5: Composing 36-bar @ 112.5 BPM {ver_tag} dry analog score (mid-Act II pivot + Tube->Boss lift)...")
    N = TOTAL_N_V18
    drums = np.zeros((N, 2), dtype=np.float64)
    kick_bus = np.zeros((N, 2), dtype=np.float64)
    bass_bus = np.zeros((N, 2), dtype=np.float64)
    chord_bus = np.zeros((N, 2), dtype=np.float64)
    pluck_bus = np.zeros((N, 2), dtype=np.float64)
    room_send = np.zeros((N, 2), dtype=np.float64)
    delay_send = np.zeros((N, 2), dtype=np.float64)
    foley_bus = np.zeros((N, 2), dtype=np.float64)     # ONLY authentic physical hardware sounds (NEVER gated!)
    diegetic_bus = np.zeros((N, 2), dtype=np.float64)  # 5.87s real SNES SPC700 + real VMU LC8670 audio

    kick_dry = synth_808_dry_kick()
    rim = synth_dry_rim_snare("rim", seed=1802)
    snare_dry = synth_dry_rim_snare("snare", seed=1804)
    hat_c = synth_micro_hat(False, seed=1805)
    hat_o = synth_micro_hat(True, seed=1806)
    shk_hi = synth_shaker_16(0.55, seed=1807)
    shk_lo = synth_shaker_16(0.30, seed=1808)
    wood_hi = synth_po_wood_clock(820.0, pan=0.24, seed=1811)
    wood_lo = synth_po_wood_clock(640.0, pan=-0.24, seed=1812)
    clave_hi = synth_dry_clave(1240.0, pan=0.34, seed=1901)
    clave_lo = synth_dry_clave(940.0, pan=-0.34, seed=1902)

    kick_hits: list[tuple[int, float]] = []

    def q_idx(bar_f: float, s16: int = 0, swing: bool = True) -> int:
        t_s = bar_f * BAR_V18 + s16 * STEP16_V18
        if swing and (s16 % 2 == 1):
            t_s += 0.044 * STEP16_V18  # Subtle human Four-Tet / J-Dilla micro-swing!
        return int(round(t_s * SR))

    # Chord palette — warm, understated jazz-electronic voicings in A Dorian / A minor
    C_AM9 = [57, 60, 64, 67, 71]
    C_G69 = [55, 59, 62, 64, 69]
    C_FMAJ9 = [53, 57, 60, 64, 67]
    C_DM9 = [50, 53, 57, 60, 64]
    C_EM9 = [52, 55, 59, 62, 67]
    C_CMAJ9 = [48, 52, 55, 59, 62]

    # ------------------------------------------------------------------
    # 1. COLD OPEN (b0.00-2.50 = 0.00-5.333 s): Deadpan 2-Beat Contrast
    # ------------------------------------------------------------------
    # b0.00-1.25 (Mario 3DGS active light -> calm scatter): sparse dry analog pulse + lingering Am9 Rhodes!
    rh_open = synth_wurlitzer_rhodes(C_AM9, 4.6 * BEAT_V18, bright=0.90, rel_s=0.65, seed=1820)
    mix_add(chord_bus, rh_open, b18_idx(0.00), 0.74, 0.74)
    mix_add(room_send, rh_open, b18_idx(0.00), 0.24, 0.24)
    jn_open = synth_juno_warm_chord(C_AM9[:4], 4.4 * BEAT_V18, bright=0.58, seed=1821)
    mix_add(chord_bus, jn_open, b18_idx(0.00), 0.36, 0.36)
    for b_off, s_list in [(0.0, [0, 8]), (1.0, [0])]:
        for s16 in s_list:
            idx = q_idx(b_off, s16, swing=False)
            mix_add(kick_bus, kick_dry, idx, 0.64, 0.64)
            kick_hits.append((idx, 0.55))
    for s16 in [4, 12]:
        mix_add(drums, rim, q_idx(0.0, s16, swing=False), 0.56, 0.56)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.22 if (s16 // 2) % 2 == 0 else 0.22)
        mix_add(drums, hat_c, q_idx(0.0, s16), 0.26 * gl, 0.26 * gr)
    for s16, d_st in [(0, 2.2), (6, 1.8), (10, 1.5), (16, 2.0)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(33, d_st * STEP16_V18, accent=0.74, filter_open=1.10), q_idx(0.0, s16), 0.68, 0.68)

    # b1.25-2.50 (Smoke VMU R/ELI5 @ 0.92x): v19 lifted +2 dB phone presence (warm Fmaj9 Rhodes + Juno halo + soft pulse)
    rh_eli = synth_wurlitzer_rhodes(C_FMAJ9, 4.2 * BEAT_V18, bright=0.84, rel_s=0.62, seed=1822)
    mix_add(chord_bus, rh_eli, b18_idx(1.25), 0.68, 0.68)
    mix_add(room_send, rh_eli, b18_idx(1.25), 0.22, 0.22)
    jn_eli = synth_juno_warm_chord(C_FMAJ9[:4], 4.2 * BEAT_V18, bright=0.48, seed=1823)
    mix_add(chord_bus, butter_filter(jn_eli, "low", 1450.0, order=2), b18_idx(1.25), 0.34, 0.34)
    # Soft upper-register Rhodes answer on b2.00 as "WORK?" finishes typing into deadpan pause!
    rh_eli2 = synth_wurlitzer_rhodes([60, 64, 67, 71], 1.6 * BEAT_V18, bright=0.82, rel_s=0.50, seed=1824)
    mix_add(chord_bus, rh_eli2, b18_idx(2.00), 0.42, 0.42)
    mix_add(delay_send, rh_eli2, b18_idx(2.00), 0.16, 0.16)
    for b_pos, m_b in [(1.25, 29), (1.75, 29), (2.25, 31)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(m_b, 2.2 * STEP16_V18, accent=0.66, filter_open=1.18), b18_idx(b_pos), 0.60, 0.60)
    mix_add(kick_bus, kick_dry, b18_idx(1.25), 0.50, 0.50)
    mix_add(kick_bus, kick_dry, b18_idx(2.00), 0.50, 0.50)
    mix_add(drums, wood_lo, b18_idx(1.50), 0.28, 0.28)
    mix_add(drums, wood_hi, b18_idx(2.25), 0.32, 0.32)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.20 if (s16 // 2) % 2 == 0 else 0.20)
        mix_add(drums, hat_c, q_idx(1.25, s16), 0.18 * gl, 0.18 * gr)

    # ------------------------------------------------------------------
    # 2. TITLE TRIPTYCH (b2.50-4.00) + ACT I (b4.00-9.50)
    #    Warm confident dry analog groove; 1-beat clean rest @ b5.75-6.00 -> Solo 386!
    # ------------------------------------------------------------------
    act1_blocks = [
        (2.50, 1.50, 33, C_AM9, True, False, False),       # Title (1.50b: Am9 -> G69 on last 0.5b!)
        (4.00, 1.00, 29, C_FMAJ9, False, False, False),    # 3DGS Exp Pt1
        (5.00, 1.00, 26, C_DM9, False, False, False),      # 3DGS Exp Pt2 (b5.75-6.00 CLEAN 1-BEAT REST!)
        (6.00, 1.00, 33, C_AM9, False, True, False),       # Solo 386 Pt1
        (7.00, 0.75, 31, C_G69, False, True, False),       # Solo 386 Pt2
        (7.75, 1.00, 29, C_FMAJ9, False, False, True),     # 3-Up SNES Pt1
        (8.75, 0.75, 31, C_G69, False, False, True),       # 3-Up SNES Pt2 -> lifts smoothly into Act II!
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, is_title, is_386, is_3up) in enumerate(act1_blocks):
        n_steps = int(round(dur_b * 16))
        if is_title:
            rh1 = synth_wurlitzer_rhodes(C_AM9, 3.6 * BEAT_V18, bright=0.90, seed=1830)
            mix_add(chord_bus, rh1, b18_idx(2.50), 0.74, 0.74)
            mix_add(room_send, rh1, b18_idx(2.50), 0.24, 0.24)
            jn1 = synth_juno_warm_chord(C_AM9, 3.6 * BEAT_V18, bright=0.72, seed=1831)
            mix_add(chord_bus, jn1, b18_idx(2.50), 0.50, 0.50)
            rh2 = synth_wurlitzer_rhodes(C_G69, 1.8 * BEAT_V18, bright=0.86, seed=1832)
            mix_add(chord_bus, rh2, b18_idx(3.50), 0.70, 0.70)
            mix_add(delay_send, rh2, b18_idx(3.50), 0.22, 0.22)
        else:
            is_3dgs_exp = b0 in (4.00, 5.00)
            ch_dur = (dur_b - (0.25 if b0 == 5.0 else 0.0)) * 3.6 * BEAT_V18
            jn_br_a1 = 0.78 if is_3up else (0.72 if (v20_polish and is_3dgs_exp) else 0.66)
            jn_g_a1 = 0.48 if is_3up else (0.46 if (v20_polish and is_3dgs_exp) else 0.42)
            jn = synth_juno_warm_chord(ch_m, ch_dur, bright=jn_br_a1, seed=1835 + blk_i)
            mix_add(chord_bus, jn, b18_idx(b0), jn_g_a1, jn_g_a1)
            mix_add(room_send, jn, b18_idx(b0), 0.20, 0.20)
            rh_br_a1 = 0.86 if is_3up else (0.92 if (v20_polish and is_3dgs_exp) else 0.80)
            rh_g_a1 = 0.76 if (v20_polish and is_3dgs_exp) else 0.62
            rh = synth_wurlitzer_rhodes(ch_m, min(2.4, dur_b * 3.0) * BEAT_V18, bright=rh_br_a1, seed=1845 + blk_i)
            mix_add(chord_bus, rh, b18_idx(b0), rh_g_a1, rh_g_a1)
            mix_add(delay_send, rh, b18_idx(b0), 0.20, 0.20)
            if dur_b >= 1.0 and b0 != 5.0:
                rh_b_g = 0.56 if (v20_polish and is_3dgs_exp) else 0.44
                rh_b = synth_wurlitzer_rhodes(ch_m[1:], 1.3 * BEAT_V18, bright=0.90 if (v20_polish and is_3dgs_exp) else 0.82, seed=1855 + blk_i)
                mix_add(chord_bus, rh_b, q_idx(b0, 6), rh_b_g, rh_b_g)

        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if 5.75 <= abs_b < 6.00:
                continue  # Clean 1-beat dry rest right before Solo 1989 Intel 386!
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8) or (is_3up and loc == 14):
                if not (abs_b == 6.0):
                    gk = 0.72 if loc in (0, 8) else 0.52
                    mix_add(kick_bus, kick_dry, idx, gk, gk)
                    kick_hits.append((idx, gk * 0.90))
            if loc in (4, 12):
                mix_add(drums, rim, idx, 0.66, 0.66)
                if is_title or is_3up:
                    mix_add(drums, snare_dry, idx, 0.44, 0.44)
                    mix_add(room_send, snare_dry, idx, 0.14, 0.14)
            if loc in (2, 10) and (is_title or is_3up):
                gl, gr = pan_gains(0.26 if loc == 2 else -0.26)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            elif loc % 2 == 0 or (is_3up and loc in (7, 15)):
                gl, gr = pan_gains(-0.22 if loc % 4 == 0 else 0.22)
                mix_add(drums, hat_c, idx, (0.34 if loc % 4 == 2 else 0.22) * gl, (0.34 if loc % 4 == 2 else 0.22) * gr)
            if v20_polish and (b0 in (4.00, 5.00)) and loc in (2, 6, 10, 14):
                gl, gr = pan_gains(-0.26 if loc in (2, 10) else 0.26)
                mix_add(drums, shk_lo, idx, 0.22 * gl, 0.22 * gr)

            cur_r = 31 if (is_title and s16 >= 16) else r_m
            if loc in (0, 6, 8, 14):
                if not (abs_b == 6.0):
                    m_note = cur_r + (12 if loc == 14 else 0)
                    d_st = 2.4 if loc in (0, 8) else 1.5
                    bn = synth_rubbery_dry_bass(m_note, d_st * STEP16_V18, accent=0.84 if loc in (0, 8) else 0.70)
                    mix_add(bass_bus, bn, idx, 0.78, 0.78)

    # ------------------------------------------------------------------
    # 3. ACT II (b9.50-19.50 = 10.00 bars = 21.333 s) — TWO DISTINCT CHAPTERS!
    #    - II-A (b9.50-15.00, 5.50b: JIT -> Pair A -> Pair B "AI Writes Code"):
    #      Dm9 -> G6/9 -> Cmaj9 -> Am9 -> Dm9 -> G6/9 (0.5b turnaround!)
    #      Buchla/Elektron wooden modular pluck + tight dry pocket.
    #    - II-B (EXACT b15.00-19.50, 4.50b: Mixer -> Arcade -> Mini-ARC "Games & Reasoning"):
    #      HARMONIC + TIMBRAL PIVOT to Fmaj9 -> G6/9 -> Em9 -> Am9!
    #      Warm syncopated Rhodes comping + dry muted wooden clave + sparse breathing
    #      answer-plucks + subtly brighter open-filter SH-101 bass -> ZERO loop fatigue!
    # ------------------------------------------------------------------
    act2a_blocks = [
        # (b0, dur_b, root_midi, chord_midis, pluck_pat_idx)
        (9.50, 1.00, 26, C_DM9, 0),    # JIT Exp Pt1
        (10.50, 1.00, 31, C_G69, 1),   # JIT Exp Pt2
        (11.50, 1.00, 24, C_CMAJ9, 2), # Fullscreen JIT
        (12.50, 1.00, 33, C_AM9, 3),   # Pair A (demoscene | mesh)
        (13.50, 1.00, 26, C_DM9, 0),   # Pair A -> Pair B
        (14.50, 0.50, 31, C_G69, 1),   # Crisp 2-beat G6/9 turnaround launching b15.00 Mixer!
    ]
    act2a_pluck_patterns = [
        [(0, 64), (3, 69), (6, 72), (10, 69), (12, 67), (14, 64)],  # Dm9 wooden modular pattern
        [(0, 62), (3, 67), (6, 71), (10, 69), (12, 67), (14, 62)],  # G69
        [(0, 64), (3, 67), (6, 71), (10, 74), (12, 71), (14, 67)],  # Cmaj9
        [(0, 64), (3, 69), (6, 72), (10, 71), (12, 67), (14, 64)],  # Am9
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, pat_i) in enumerate(act2a_blocks):
        n_steps = int(round(dur_b * 16))
        jn = synth_juno_warm_chord(ch_m, dur_b * 3.3 * BEAT_V18, bright=0.66, seed=1860 + blk_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.44, 0.44)
        mix_add(room_send, jn, b18_idx(b0), 0.18, 0.18)
        if blk_i in (0, 2, 4):
            rh = synth_wurlitzer_rhodes(ch_m, 2.1 * BEAT_V18, bright=0.82, seed=1870 + blk_i)
            mix_add(chord_bus, rh, q_idx(b0, 0), 0.48, 0.48)
            mix_add(delay_send, rh, q_idx(b0, 0), 0.18, 0.18)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i % 2 == 1 and s16 == 14):
                gk = 0.74 if s16 in (0, 8) else 0.54
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.90))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.64, 0.64)
                mix_add(drums, snare_dry, idx, 0.34, 0.34)
                mix_add(room_send, snare_dry, idx, 0.12, 0.12)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.28 if s16 == 2 else -0.28)
                mix_add(drums, hat_o, idx, 0.27 * gl, 0.27 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.30 if s16 % 2 == 0 else 0.30)
                mix_add(drums, shk, idx, 0.30 * gl, 0.30 * gr)
                if s16 % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.21 * gr, 0.21 * gl)
        if v20_polish and blk_i == 5:
            # v20: Ultra-dry 2-tap live-drummer wood-rim pickup leading organically into b15.00 Mixer pivot (zero EDM roll!)
            mix_add(drums, rim, q_idx(b0, 6), 0.38, 0.38)
            mix_add(drums, rim, q_idx(b0, 7), 0.52, 0.52)

        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.88), (3, 12, 1.1, 0.76), (6, 0, 1.6, 0.80), (8, 0, 2.0, 0.86), (11, 12, 1.0, 0.74), (14, 0, 1.3, 0.78)]:
            if s16 >= n_steps:
                continue
            bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.00)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.78, 0.78)

        for p_i, (s16, m_p) in enumerate(act2a_pluck_patterns[pat_i]):
            if s16 >= n_steps:
                continue
            pan = -0.42 if (p_i % 2 == 0) else 0.42
            plk = synth_modular_pluck(m_p, dur_s=0.145, pan=pan, bright=0.78)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.26, 0.26)
            mix_add(room_send, plk, idx, 0.14, 0.14)

    # ACT II-B (EXACT b15.00-19.50 = 4.50 bars: Mixer -> Arcade -> Mini-ARC!)
    # Harmonic pivot: Fmaj9 -> G6/9 -> Em9 -> Am9 -> Am9 cadence!
    # Timbral pivot: Warm syncopated Rhodes + dry muted clave + sparse breathing answer-plucks + open-filter bass!
    act2b_blocks = [
        (15.00, 1.00, 29, C_FMAJ9, [(8, 72), (11, 76), (14, 72)]),  # Mixer opens!
        (16.00, 1.00, 31, C_G69,   [(8, 71), (11, 74), (14, 71)]),  # Mixer 60fps -> Arcade
        (17.00, 1.00, 28, C_EM9,   [(8, 71), (11, 74), (14, 76)]),  # Arcade -> Mini-ARC
        (18.00, 1.00, 33, C_AM9,   [(8, 72), (11, 76), (14, 72)]),  # Mini-ARC reasoning
        (19.00, 0.50, 33, C_AM9,   [(0, 76)]),                       # Resolves on VERIFIED 72/72! -> clean breath b19.25-19.50!
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, sparse_plk) in enumerate(act2b_blocks):
        n_steps = int(round(dur_b * 16))
        is_tail = blk_i == 4

        # Warm Juno-60 halo (trimmed cleanly before b19.25 breath!)
        jn_dur = (1.0 * BEAT_V18) if is_tail else (3.4 * BEAT_V18)
        jn = synth_juno_warm_chord(ch_m, jn_dur, bright=0.78, seed=1960 + blk_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.46, 0.46)
        mix_add(room_send, jn, b18_idx(b0), 0.18, 0.18)

        # Warm, live-feeling syncopated Rhodes comping (replaces the repetitive pluck arpeggio!)
        rh_comp_pts = [(0, 1.0, 0.66)] if is_tail else [(0, 1.35, 0.68), (6, 1.10, 0.54), (10, 1.40, 0.58)]
        for c_i, (s16_c, d_b, g_c) in enumerate(rh_comp_pts):
            voicing = ch_m if c_i == 0 else (ch_m[1:] + [ch_m[0] + 12])
            rh = synth_wurlitzer_rhodes(voicing, d_b * BEAT_V18, bright=0.90, rel_s=0.45, seed=1970 + blk_i * 4 + c_i)
            idx_c = q_idx(b0, s16_c)
            mix_add(chord_bus, rh, idx_c, g_c, g_c)
            mix_add(delay_send, rh, idx_c, 0.22, 0.22)
            mix_add(room_send, rh, idx_c, 0.16, 0.16)

        # Drums + signature dry muted wooden clave syncopation (b19.25-19.50 clean 1-beat breath into SNES Music!)
        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if abs_b >= 19.25:
                continue
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i in (1, 3) and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.92))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.62, 0.62)
                mix_add(drums, snare_dry, idx, 0.50, 0.50)
                mix_add(room_send, snare_dry, idx, 0.15, 0.15)
            # Signature dry muted clave syncopation (Four Tet / OP-1 tactile groove!)
            if s16 in (3, 6, 11, 14):
                clv = clave_hi if s16 in (3, 11) else clave_lo
                mix_add(drums, clv, idx, 0.36, 0.36)
                mix_add(delay_send, clv, idx, 0.12, 0.12)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.28 if s16 == 2 else -0.28)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.30 if s16 % 2 == 0 else 0.30)
                mix_add(drums, shk, idx, 0.33 * gl, 0.33 * gr)
                if s16 % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.24 * gr, 0.24 * gl)

        # Slightly opened SH-101 rubbery bass (filter_open=1.32 -> noticeably warmer, livelier pocket!)
        b2_pat = [(0, 0, 1.8, 0.90)] if is_tail else [
            (0, 0, 2.0, 0.90), (3, 12, 1.1, 0.80), (6, 7, 1.3, 0.78),
            (8, 0, 2.0, 0.88), (11, 12, 1.0, 0.78), (14, 0, 1.3, 0.82),
        ]
        for s16, semi, d_st, acc in b2_pat:
            if b0 + s16 / 16.0 >= 19.25:
                continue
            bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.32)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.82, 0.82)

        # Sparse, breathing high answer-plucks (ONLY 3 notes/bar — lets the warm Rhodes lead!)
        for p_i, (s16, m_p) in enumerate(sparse_plk):
            if b0 + s16 / 16.0 >= 19.25:
                continue
            pan = -0.38 if (p_i % 2 == 0) else 0.38
            plk = synth_modular_pluck(m_p, dur_s=0.16, pan=pan, bright=0.86)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.44, 0.44)
            mix_add(delay_send, plk, idx, 0.28, 0.28)
            mix_add(room_send, plk, idx, 0.14, 0.14)

    # ------------------------------------------------------------------
    # 4. ACT III (b23.50-29.50 = 6.00 bars = 12.800 s):
    #    OP-1 / Pocket-Operator Minimal Groove (Smoke b23.5-25.5, Pearl b25.5-26.75, Blue Compile b26.75-27.35)
    #    -> CLEAN 1.92 s NAKED 1-BIT BYTEBEAT SOLO (b27.35-28.25, gated below!)
    #    -> WARMED-UP 3-VMU Bench Trio (b28.25-29.50): fuller Rhodes + kalimba + soft brushed snare/hat
    #       cures v18's -14.8 dB phone-speaker cliff cleanly!
    # ------------------------------------------------------------------
    act3_bars = [
        (23.50, 1.00, 33, C_AM9),    # Smoke VMU Pt1
        (24.50, 1.00, 33, C_AM9),    # Smoke VMU Pt2
        (25.50, 1.25, 31, C_G69),    # Pearl VMU (1.25b)
        (26.75, 0.60, 29, C_FMAJ9),  # Blue VMU Compile (0.60b -> clean cut @ b27.35 for 1.92s naked solo!)
        (28.25, 1.25, 33, C_AM9),    # 3-VMU Bench Trio (warmed-up full OP-1 + Rhodes bench groove!)
    ]
    for a3_i, (b0, dur_b, r_m, ch_m) in enumerate(act3_bars):
        n_steps = int(round(dur_b * 16))
        is_trio = a3_i == 4

        kal = synth_po_kalimba_chord(ch_m[:4], dur_s=0.46, seed=1890 + a3_i)
        mix_add(chord_bus, kal, b18_idx(b0), 0.60 if is_trio else 0.54, 0.60 if is_trio else 0.54)
        mix_add(delay_send, kal, b18_idx(b0), 0.24, 0.24)
        mix_add(room_send, kal, b18_idx(b0), 0.18, 0.18)

        is_pearl = a3_i == 2
        jn_lpf = 1850.0 if is_trio else ((1660.0 if is_pearl else 1520.0) if v21_polish else (1520.0 if v20_polish else 1180.0))
        jn_br = 0.64 if is_trio else ((0.60 if is_pearl else 0.54) if v21_polish else (0.54 if v20_polish else 0.42))
        jn_g = 0.54 if is_trio else ((0.58 if is_pearl else 0.52) if v21_polish else (0.52 if v20_polish else 0.44))
        jn = synth_juno_warm_chord(ch_m[:4], dur_b * 3.4 * BEAT_V18, bright=jn_br, seed=1895 + a3_i)
        mix_add(chord_bus, butter_filter(jn, "low", jn_lpf, order=2), b18_idx(b0), jn_g, jn_g)

        if is_trio:
            # Fuller warm Rhodes voicings on 3-VMU Bench Trio (cures phone-speaker dip right after BlueSolo!)
            rh_t1 = synth_wurlitzer_rhodes(C_AM9, 2.8 * BEAT_V18, bright=0.90, rel_s=0.55, seed=1912)
            mix_add(chord_bus, rh_t1, b18_idx(b0), 0.68, 0.68)
            mix_add(room_send, rh_t1, b18_idx(b0), 0.20, 0.20)
            rh_t2 = synth_wurlitzer_rhodes(C_G69, 1.8 * BEAT_V18, bright=0.86, rel_s=0.45, seed=1913)
            mix_add(chord_bus, rh_t2, q_idx(b0, 10), 0.52, 0.52)
            mix_add(delay_send, rh_t2, q_idx(b0, 10), 0.20, 0.20)
        elif v20_polish:
            # v20/v21: Intimate Beat 1 soft Rhodes shimmer under kalimba closes leading Act III phone jump (+PearlVMU body lock!)
            rh_a3_g = 0.72 if (v21_polish and is_pearl) else 0.56
            rh_a3_br = 0.92 if (v21_polish and is_pearl) else 0.86
            rh_a3 = synth_wurlitzer_rhodes(ch_m[:4], min(2.6, dur_b * 3.2) * BEAT_V18, bright=rh_a3_br, rel_s=0.58, seed=1915 + a3_i)
            mix_add(chord_bus, rh_a3, b18_idx(b0), rh_a3_g, rh_a3_g)
            mix_add(room_send, rh_a3, b18_idx(b0), 0.16, 0.16)
            if dur_b >= 1.0:
                rh_a3b_g = 0.50 if (v21_polish and is_pearl) else 0.34
                rh_a3b = synth_wurlitzer_rhodes(ch_m[1:4] + [ch_m[0] + 12], 1.2 * BEAT_V18, bright=0.88, rel_s=0.45, seed=1919 + a3_i)
                mix_add(chord_bus, rh_a3b, q_idx(b0, 10), rh_a3b_g, rh_a3b_g)

        if dur_b >= 1.0:
            kal2 = synth_po_kalimba_chord(ch_m[1:4], dur_s=0.28, seed=1905 + a3_i)
            mix_add(chord_bus, kal2, q_idx(b0, 10), 0.38 if is_trio else 0.30, 0.38 if is_trio else 0.30)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 8) or (is_trio and loc == 6):
                gk = 0.66 if is_trio else 0.58
                if loc == 6:
                    gk = 0.48
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, 0.56 if is_trio else 0.42))
            if loc in (2, 6, 10, 14):
                wk = wood_hi if loc in (2, 10) else wood_lo
                mix_add(drums, wk, idx, 0.46 if is_trio else 0.42, 0.46 if is_trio else 0.42)
            if is_trio:
                if loc in (4, 12):
                    mix_add(drums, rim, idx, 0.58, 0.58)
                    mix_add(drums, snare_dry, idx, 0.42, 0.42)
                    mix_add(room_send, snare_dry, idx, 0.14, 0.14)
                if loc % 2 == 0:
                    gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                    mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
                if loc in (3, 11):
                    mix_add(drums, shk_lo, idx, 0.24, 0.24)
            elif v20_polish and loc in (2, 10):
                gl, gr = pan_gains(-0.22 if loc == 2 else 0.22)
                mix_add(drums, hat_c, idx, 0.14 * gl, 0.14 * gr)
            if loc in (0, 3, 6, 8, 12):
                if is_trio:
                    bn = synth_rubbery_dry_bass(r_m + (12 if loc == 3 else 0), 1.6 * STEP16_V18, accent=0.84, filter_open=1.24)
                    mix_add(bass_bus, bn, idx, 0.78, 0.78)
                else:
                    sp = synth_po_sub_pulse(r_m, dur_s=1.5 * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.72, phone_warm=True)
                    po_g = 0.78 if v20_polish else 0.74
                    mix_add(bass_bus, sp, idx, po_g, po_g)

    # ------------------------------------------------------------------
    # 5. QUIET PLAYABLE 3D SPLAT GAMES BREATH (b29.50-30.25 = 1.60 s)
    #    + ACT IV NARRATIVE LIFT:
    #      - Specimen Tube (b30.25-31.75): SPACIOUS HALF-TIME / SYNCOPATED PARALLAX GROOVE!
    #      - Destructible Boss (b31.75-33.75): FULL TIGHT DRY SNARE + SWUNG 16TH HATS + MOVING BASS!
    #    + OUTRO SYNCED TO FASTER PLAQUE LOCK (b33.75-36.00: drums strip cleanly @ b34.25!)
    # ------------------------------------------------------------------
    # b29.50-30.25: Warm minimal breath (audible on phones, calm architectural pause!)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=2.6 * BEAT_V18, accent=0.66, phone_warm=True), b18_idx(29.50), 0.58, 0.58)
    jn_br = synth_juno_warm_chord(C_AM9[:4], 2.6 * BEAT_V18, bright=0.44, seed=1910)
    mix_add(chord_bus, butter_filter(jn_br, "low", 1280.0, order=2), b18_idx(29.50), 0.44, 0.44)
    rh_br = synth_wurlitzer_rhodes([57, 64, 67, 71], 2.4 * BEAT_V18, bright=0.72, rel_s=0.55, seed=1911)
    mix_add(chord_bus, rh_br, b18_idx(29.50), 0.34, 0.34)
    mix_add(room_send, rh_br, b18_idx(29.50), 0.16, 0.16)

    # ACT IV-A: Specimen Tube (b30.25-31.75 = 1.50 bars = 3.20 s) — Spacious half-time / eerie underwater lab!
    jn_t1 = synth_juno_warm_chord(C_AM9, 3.8 * BEAT_V18, bright=0.76, seed=1920)
    mix_add(chord_bus, jn_t1, b18_idx(30.25), 0.56, 0.56)
    mix_add(room_send, jn_t1, b18_idx(30.25), 0.24, 0.24)
    rh_t = synth_wurlitzer_rhodes(C_AM9, 3.4 * BEAT_V18, bright=0.86, rel_s=0.60, seed=1921)
    mix_add(chord_bus, rh_t, b18_idx(30.25), 0.62, 0.62)
    mix_add(delay_send, rh_t, b18_idx(30.25), 0.22, 0.22)
    jn_t2 = synth_juno_warm_chord(C_G69, 1.85 * BEAT_V18, bright=0.82, seed=1922)
    mix_add(chord_bus, jn_t2, b18_idx(31.25), 0.56, 0.56)
    rh_t2b = synth_wurlitzer_rhodes(C_G69, 1.75 * BEAT_V18, bright=0.88, seed=1923)
    mix_add(chord_bus, rh_t2b, b18_idx(31.25), 0.54, 0.54)

    for s16 in range(24):  # 1.50 bars = 24 sixteenth steps
        idx = q_idx(30.25, s16)
        loc = s16 % 16
        # Spacious half-time/syncopated dry 808 kick (NO busy driving pattern yet!)
        if s16 in (0, 10, 16, 22):
            gk = 0.76 if s16 in (0, 16) else 0.54
            mix_add(kick_bus, kick_dry, idx, gk, gk)
            kick_hits.append((idx, gk * 0.85))
        # Dry woody rimshot ONLY (hold back the tight analog snare until Boss @ b31.75!)
        if loc in (4, 12):
            mix_add(drums, rim, idx, 0.64, 0.64)
            mix_add(room_send, rim, idx, 0.14, 0.14)
        # Subtle open-air micro-hats (hold back driving 16th shaker until Boss!)
        if s16 in (2, 6, 10, 14, 18, 22):
            gl, gr = pan_gains(-0.24 if (s16 // 2) % 2 == 0 else 0.24)
            mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
        elif s16 == 20:
            mix_add(drums, hat_o, idx, 0.26, 0.26)
        # Deep, unhurried floating bass pocket
        cur_r = 31 if s16 >= 16 else 33
        if s16 in (0, 6, 10, 16, 22):
            d_st = 2.8 if s16 in (0, 16) else 1.8
            bn = synth_rubbery_dry_bass(cur_r, d_st * STEP16_V18, accent=0.82, filter_open=1.05)
            mix_add(bass_bus, bn, idx, 0.80, 0.80)

    # Sparse floating high modular pings over Specimen Tube parallax
    for p_i, (s16, m_p) in enumerate([(0, 72), (6, 76), (14, 71), (19, 74)]):
        plk = synth_modular_pluck(m_p, dur_s=0.17, pan=-0.38 if p_i % 2 == 0 else 0.38, bright=0.82)
        idx = q_idx(30.25, s16)
        mix_add(pluck_bus, plk, idx, 0.46, 0.46)
        mix_add(delay_send, plk, idx, 0.30, 0.30)

    # ACT IV-B: Destructible 3D Splat Boss (EXACT b31.75-33.75 = 2.00 bars = 4.267 s -> peak golden shrapnel!)
    # FULL TIGHT DRY ANALOG SNARE + SWUNG 16TH HI-HATS/SHAKER + MOVING OPEN-FILTER BASSLINE ENGAGE HERE!
    boss_blocks = [
        (31.75, 1.00, 29, C_FMAJ9, [(0, 69), (3, 72), (6, 76), (10, 72), (12, 69), (14, 67)]),
        (32.75, 1.00, 28, C_EM9,   [(0, 67), (3, 71), (6, 74), (10, 71), (12, 74), (14, 76)]),
    ]
    for b_i, (b0, dur_b, r_m, ch_m, b_plucks) in enumerate(boss_blocks):
        n_steps = int(round(dur_b * 16))
        jn = synth_juno_warm_chord(ch_m, 3.6 * BEAT_V18, bright=0.92, seed=1925 + b_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.60, 0.60)
        mix_add(room_send, jn, b18_idx(b0), 0.22, 0.22)
        rh = synth_wurlitzer_rhodes(ch_m, 2.8 * BEAT_V18, bright=0.94, seed=1929 + b_i)
        mix_add(chord_bus, rh, b18_idx(b0), 0.66, 0.66)
        mix_add(delay_send, rh, b18_idx(b0), 0.22, 0.22)
        # Second syncopated Rhodes push on Beat 2.5 (step 6) for urgent playable-boss drive!
        rh2 = synth_wurlitzer_rhodes(ch_m[1:] + [ch_m[0] + 12], 1.4 * BEAT_V18, bright=0.92, seed=1933 + b_i)
        mix_add(chord_bus, rh2, q_idx(b0, 6), 0.48, 0.48)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8, 14):
                gk_hi = 0.74 if v21_polish else (0.78 if v20_polish else 0.84)
                gk_lo = 0.55 if v21_polish else (0.58 if v20_polish else 0.62)
                gk = gk_hi if s16 in (0, 8) else gk_lo
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.96))
            if s16 in (4, 12):
                g_rim = 0.60 if v21_polish else (0.64 if v20_polish else 0.68)
                g_snr = 0.56 if v21_polish else (0.60 if v20_polish else 0.66)
                mix_add(drums, rim, idx, g_rim, g_rim)
                mix_add(drums, snare_dry, idx, g_snr, g_snr)
                mix_add(room_send, snare_dry, idx, 0.18, 0.18)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                mix_add(drums, hat_o, idx, 0.36 * gl, 0.36 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, shk, idx, 0.38 * gl, 0.38 * gr)
                mix_add(drums, hat_c, idx, (0.30 if s16 % 2 == 0 else 0.18) * gr, (0.30 if s16 % 2 == 0 else 0.18) * gl)
            if s16 in (3, 11):
                mix_add(drums, clave_hi if s16 == 3 else clave_lo, idx, 0.30, 0.30)

            # Driving, moving SH-101 rubbery bassline (filter_open=1.38 -> clear punchy narrative lift!)
            if s16 in (0, 3, 6, 8, 11, 14, 15):
                if s16 in (3, 11):
                    semi, d_st, acc = 12, 1.15, 0.90
                elif s16 == 15:
                    semi, d_st, acc = (2 if b_i == 0 else 1), 0.90, 0.82
                else:
                    semi, d_st, acc = 0, (2.0 if s16 in (0, 8) else 1.25), (0.95 if s16 in (0, 8) else 0.82)
                bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.38)
                mix_add(bass_bus, bn, idx, 0.88, 0.88)

        for p_i, (s16, m_p) in enumerate(b_plucks):
            pan = -0.44 if (p_i % 2 == 0) else 0.44
            plk = synth_modular_pluck(m_p, dur_s=0.145, pan=pan, bright=0.94)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.26, 0.26)

    # OUTRO (b33.75-36.00 = 4.80 s):
    # b33.75-34.25 (0.50 bar = 1.067 s): Graceful Fmaj9 (b33.75) -> G6/9 (b34.00) 2-beat cadence
    #   as the 16-demo wall blossoms and plaque begins fading in (b34.07..34.31)!
    for idx_o, (b_o, r_o, ch_o) in enumerate([(33.75, 29, C_FMAJ9), (34.00, 31, C_G69)]):
        jn_o = synth_juno_warm_chord(ch_o, 1.15 * BEAT_V18, bright=0.76, seed=1940 + idx_o)
        mix_add(chord_bus, jn_o, b18_idx(b_o), 0.52, 0.52)
        rh_o = synth_wurlitzer_rhodes(ch_o, 1.15 * BEAT_V18, bright=0.86, seed=1942 + idx_o)
        mix_add(chord_bus, rh_o, b18_idx(b_o), 0.64, 0.64)
        mix_add(bass_bus, synth_rubbery_dry_bass(r_o, 1.8 * STEP16_V18, accent=0.80, filter_open=1.12), b18_idx(b_o), 0.76, 0.76)
    mix_add(kick_bus, kick_dry, b18_idx(33.75), 0.68, 0.68)
    mix_add(drums, hat_c, b18_idx(33.875), 0.26, 0.22)
    mix_add(drums, rim, b18_idx(34.00), 0.56, 0.56)
    mix_add(drums, hat_c, b18_idx(34.125), 0.20, 0.24)

    # EXACT b34.25-36.00 (73.067-76.800 s = 3.733 s -> locks cleanly onto dcower.com/anachronisms solid hold @ 73.20 s!):
    # ALL DRUMS STRIP COMPLETELY AWAY -> warm, dry, understated Am9 Rhodes + Juno-60 chord decaying naturally into silence!
    rh_final = synth_wurlitzer_rhodes([57, 64, 67, 71, 76], 5.0 * BEAT_V18, bright=0.84, rel_s=1.65, seed=1950)
    jn_final = synth_juno_warm_chord([45, 57, 60, 64, 71], 4.6 * BEAT_V18, bright=0.52, seed=1951)
    mix_add(chord_bus, rh_final, b18_idx(34.25), 0.78, 0.78)
    mix_add(room_send, rh_final, b18_idx(34.25), 0.24, 0.24)
    mix_add(chord_bus, jn_final, b18_idx(34.25), 0.46, 0.46)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=4.0 * BEAT_V18, accent=0.48, phone_warm=True), b18_idx(34.25), 0.52, 0.52)

    # ------------------------------------------------------------------
    # 6. STRICTLY PHYSICAL HARDWARE FOLEY ONLY (5 Real Hardware Cues — ZERO Cartoon UI Foley!)
    # ------------------------------------------------------------------
    print("[audio_engine v19] Step 3/5: Spotting ONLY authentic physical hardware sounds...")
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(1.25), 0.24, 0.24)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), b18_idx(6.00), 0.48, 0.48)
    for step_i in range(8):
        ts_hdd = 13.20 + step_i * ((15.35 - 13.20) / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=18386 + step_i), sec_to_idx(ts_hdd), 0.20, 0.20)
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(19.50), 0.60, 0.60)
    mix_add(foley_bus, sfx_ram_dry_clicks_v18(), b18_idx(22.25), 0.88, 0.88)
    vmu_pr = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=1825), b18_idx(25.50) - vmu_pr, 0.36, 0.36)
    mix_add(foley_bus, sfx_vmu_swap(seed=1826), b18_idx(26.75) - vmu_pr, 0.36, 0.36)

    # ------------------------------------------------------------------
    # 7. DIEGETIC REAL SILICON STREAMS (5.87s SNES SPC700 + Real LC8670 VMU!)
    # ------------------------------------------------------------------
    print("[audio_engine v19] Step 4/5: Splicing 5.87s unedited SNES SPC700 & real LC8670 VMU streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = b18_idx(22.25) - b18_idx(19.50)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.23 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.024 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, b18_idx(19.50), 1.0, 1.0)

    # v19: Re-timed Cold Open ELI5 ticks (0.06..1.76 s for 0.92x typing -> 0.90 s deadpan pause!), lifted cleanly
    _, vmu_cold = read_wav_stereo(vmu_paths["vmu_eli5_cold"])
    mix_add(diegetic_bus, vmu_cold, b18_idx(1.25), 0.66, 0.66)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    vmu_lm_g = 0.66 if v20_polish else 0.58
    mix_add(diegetic_bus, vmu_lm, b18_idx(23.50), vmu_lm_g, vmu_lm_g)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    vmu_cats_g = 0.59 if v21_polish else (0.64 if v20_polish else 0.56)
    mix_add(diegetic_bus, vmu_cats, b18_idx(25.50), vmu_cats_g, vmu_cats_g)

    # v19: Tuck BlueSolo (0.68 -> 0.56) so its phone-speaker level (~-16.5 dB) matches SNES_5.87s (-16.8 dB)!
    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, b18_idx(26.75), 0.56, 0.56)
    mix_add(room_send, vmu_bb, b18_idx(26.75), 0.10, 0.10)

    # ------------------------------------------------------------------
    # 8. GENTLE STUDIO DYNAMICS + INTIMATE ROOM + SURGICAL GATES + EBU R128 MASTER
    # ------------------------------------------------------------------
    print("[audio_engine v19] Step 5/5: Intimate studio mix, surgical clean gates & EBU R128 master (-14 LUFS)...")
    sc_env = np.ones(N, dtype=np.float64)
    sc_len = int(0.145 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.048)
    duck_shape[: int(0.0035 * SR)] = np.linspace(1.0, 0.0, int(0.0035 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.36 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_bus = kick_bus + drums * 1.02
    if v20_polish and not v21_polish:
        # v20 drum bus soft-clip (v21 keeps clean linear transients so AAC MDCT never Gibbs-rings!)
        drum_bus = np.tanh(drum_bus * 1.18) / math.tanh(1.18)
    bass_sc = bass_bus * sc_env[:, None]
    chord_sc = peaking_eq(chord_bus * (0.48 + 0.52 * sc_env[:, None]), 300.0, -1.2, q=1.0)
    room_ret = peaking_eq(apply_plate_reverb(room_send, rt60=0.52, predelay_ms=10.0) * 0.16, 300.0, -1.5, q=1.0)
    del_ret = apply_pingpong_delay(delay_send, delay_s=3.0 * STEP16_V18, feedback=0.26, taps=4) * 0.24

    main_dry = drum_bus + bass_sc * 0.92 + chord_sc * 1.08 + pluck_bus * 1.04
    main_wet = room_ret + del_ret

    gate_dry = np.ones(N, dtype=np.float64)
    gate_wet = np.ones(N, dtype=np.float64)

    # Gate A: 5.87s Raw SNES SPC700 Music (b19.50-22.25) + 2.67s Stark Deadpan 512 B Scale Card (b22.25-23.50)
    g_a0 = b18_idx(19.50) + int(0.028 * SR)
    g_a1 = b18_idx(23.50)
    fd_d = int(0.018 * SR)
    fd_w = int(0.075 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.4
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: Clean 1.92 s NAKED 1-BIT BYTEBEAT SOLO (b27.35 -> b28.25 = 58.347 -> 60.267 s)
    g_s0 = b18_idx(27.35)
    g_s1 = b18_idx(28.25)
    fs = int(0.016 * SR)
    for g in (gate_dry, gate_wet):
        g[g_s0 : g_s0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_s0 + fs : g_s1 - fs] = 0.0
        g[g_s1 - fs : g_s1] = np.linspace(0.0, 1.0, fs)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    lo = butter_filter(mix, "low", 120.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    air = butter_filter(mix, "high", 5800.0, order=2)
    mix = mix + air * 0.22
    mix = butter_filter(mix, "high", 28.0, order=2)
    if v21_polish:
        # Clean linear mastering + gentle 16.5 kHz ultrasonic rolloff eliminates AAC MDCT Gibbs overshoot!
        mix = butter_filter(mix, "low", 16500.0, order=2)
        mix = np.tanh(mix * 0.74) / math.tanh(0.74)
    else:
        sat_drv = 1.02 if v20_polish else 0.88
        mix = np.tanh(mix * sat_drv) / math.tanh(sat_drv)

    # Graceful organic Outro tail into pure silence across final 0.65 s of 3.60 s steady URL hold
    end_f = int(0.65 * SR)
    mix[-end_f:] *= (np.linspace(1.0, 0.0, end_f) ** 1.6)[:, None]

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tp_ceil = -2.4 if v21_polish else (-2.0 if v20_polish else -1.5)
    with tempfile.TemporaryDirectory(prefix=f"anach_master_{ver_tag}_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{TOTAL_S_V18:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != N:
        fixed = np.zeros((N, 2), dtype=np.float64)
        n_copy = min(N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine {ver_tag}] Wrote {out_wav} ({N} samples = {N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


def render_soundtrack_v20(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v19(out_wav or (OUT_DIR / "soundtrack_v20.wav"), v20_polish=True, v21_polish=False)


def render_soundtrack_v21(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v19(out_wav or (OUT_DIR / "soundtrack_v21.wav"), v20_polish=True, v21_polish=True)


def render_soundtrack_v23(out_wav: Path | None = None) -> Path:
    """Compose & master v23 112.5 BPM / 33.75-bar (EXACT 72.000000 s) dry hardware-electronic score.

    Same zero-cheese Analogue Pocket / OP-1 / Four Tet studio arrangement & linear EBU R128 mastering as v21
    (-14 LUFS / <= -1.7 dBTP post-AAC, 0 clipping), re-locked frame-exact to timeline_v23.py after cutting the
    two interstitial text slides (`title_triptych` 1.50b + `proto_blueprint` 0.75b):
      - Cold Open (b0.00-2.50): Mario 3DGS -> VMU ELI5 ("WHY DOES SLEEP BRAIN WORK?")
      - Act I     (b2.50-8.00): 3DGS Exp (Am9->Dm9, 1-beat rest b4.25-4.50) -> Solo 386 (b4.50) -> 3-Up SNES (b6.25)
      - Act II    (b8.00-18.00): II-A (b8.00-13.50, 2-tap rim pickup b13.00) -> II-B Rhodes/clave pivot (b13.50-18.00)
      - SNES Raw  (b18.00-20.75): 5.87s unedited SNES SPC700 music (Gate A b18.00..22.00)
      - Act III   (b20.75-28.00): 512 B scale (b20.75) -> Smoke (b22.00) -> Pearl (b24.00) -> Blue (b25.25, Gate B solo b25.85-26.75) -> 3-VMU Rack (b26.75)
      - Act IV    (b28.00-33.75): Specimen Tube half-time (b28.00) -> Destructible Boss driving lift (b29.50) -> Outro (b31.50, drum strip b32.00, Am9 decay)
    """
    if out_wav is None:
        out_wav = OUT_DIR / "soundtrack_v23.wav"

    total_bars = 33.75
    total_s = total_bars * BAR_V18          # EXACT 72.000000 s
    N = int(round(total_s * SR))            # EXACT 3,456,000 samples

    print("[audio_engine v23] Step 1/5: Loading v19 ELI5 ticks & v18 VMU diegetic assets...")
    vmu_paths = generate_vmu_assets_v19()

    print(f"[audio_engine v23] Step 2/5: Composing 33.75-bar ({total_s:.3f}s) @ 112.5 BPM dry analog score...")
    drums = np.zeros((N, 2), dtype=np.float64)
    kick_bus = np.zeros((N, 2), dtype=np.float64)
    bass_bus = np.zeros((N, 2), dtype=np.float64)
    chord_bus = np.zeros((N, 2), dtype=np.float64)
    pluck_bus = np.zeros((N, 2), dtype=np.float64)
    room_send = np.zeros((N, 2), dtype=np.float64)
    delay_send = np.zeros((N, 2), dtype=np.float64)
    foley_bus = np.zeros((N, 2), dtype=np.float64)
    diegetic_bus = np.zeros((N, 2), dtype=np.float64)

    kick_dry = synth_808_dry_kick()
    rim = synth_dry_rim_snare("rim", seed=1802)
    snare_dry = synth_dry_rim_snare("snare", seed=1804)
    hat_c = synth_micro_hat(False, seed=1805)
    hat_o = synth_micro_hat(True, seed=1806)
    shk_hi = synth_shaker_16(0.55, seed=1807)
    shk_lo = synth_shaker_16(0.30, seed=1808)
    wood_hi = synth_po_wood_clock(820.0, pan=0.24, seed=1811)
    wood_lo = synth_po_wood_clock(640.0, pan=-0.24, seed=1812)
    clave_hi = synth_dry_clave(1240.0, pan=0.34, seed=1901)
    clave_lo = synth_dry_clave(940.0, pan=-0.34, seed=1902)

    kick_hits: list[tuple[int, float]] = []

    def q_idx(bar_f: float, s16: int = 0, swing: bool = True) -> int:
        t_s = bar_f * BAR_V18 + s16 * STEP16_V18
        if swing and (s16 % 2 == 1):
            t_s += 0.044 * STEP16_V18
        return int(round(t_s * SR))

    C_AM9 = [57, 60, 64, 67, 71]
    C_G69 = [55, 59, 62, 64, 69]
    C_FMAJ9 = [53, 57, 60, 64, 67]
    C_DM9 = [50, 53, 57, 60, 64]
    C_EM9 = [52, 55, 59, 62, 67]
    C_CMAJ9 = [48, 52, 55, 59, 62]

    # 1. COLD OPEN (b0.00-2.50 = 0.000-5.333 s)
    rh_open = synth_wurlitzer_rhodes(C_AM9, 4.6 * BEAT_V18, bright=0.90, rel_s=0.65, seed=1820)
    mix_add(chord_bus, rh_open, b18_idx(0.00), 0.74, 0.74)
    mix_add(room_send, rh_open, b18_idx(0.00), 0.24, 0.24)
    jn_open = synth_juno_warm_chord(C_AM9[:4], 4.4 * BEAT_V18, bright=0.58, seed=1821)
    mix_add(chord_bus, jn_open, b18_idx(0.00), 0.36, 0.36)
    for b_off, s_list in [(0.0, [0, 8]), (1.0, [0])]:
        for s16 in s_list:
            idx = q_idx(b_off, s16, swing=False)
            mix_add(kick_bus, kick_dry, idx, 0.64, 0.64)
            kick_hits.append((idx, 0.55))
    for s16 in [4, 12]:
        mix_add(drums, rim, q_idx(0.0, s16, swing=False), 0.56, 0.56)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.22 if (s16 // 2) % 2 == 0 else 0.22)
        mix_add(drums, hat_c, q_idx(0.0, s16), 0.26 * gl, 0.26 * gr)
    for s16, d_st in [(0, 2.2), (6, 1.8), (10, 1.5), (16, 2.0)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(33, d_st * STEP16_V18, accent=0.74, filter_open=1.10), q_idx(0.0, s16), 0.68, 0.68)

    rh_eli = synth_wurlitzer_rhodes(C_FMAJ9, 4.2 * BEAT_V18, bright=0.84, rel_s=0.62, seed=1822)
    mix_add(chord_bus, rh_eli, b18_idx(1.25), 0.68, 0.68)
    mix_add(room_send, rh_eli, b18_idx(1.25), 0.22, 0.22)
    jn_eli = synth_juno_warm_chord(C_FMAJ9[:4], 4.2 * BEAT_V18, bright=0.48, seed=1823)
    mix_add(chord_bus, butter_filter(jn_eli, "low", 1450.0, order=2), b18_idx(1.25), 0.34, 0.34)
    rh_eli2 = synth_wurlitzer_rhodes([60, 64, 67, 71], 1.6 * BEAT_V18, bright=0.82, rel_s=0.50, seed=1824)
    mix_add(chord_bus, rh_eli2, b18_idx(2.00), 0.42, 0.42)
    mix_add(delay_send, rh_eli2, b18_idx(2.00), 0.16, 0.16)
    for b_pos, m_b in [(1.25, 29), (1.75, 29), (2.25, 31)]:
        mix_add(bass_bus, synth_rubbery_dry_bass(m_b, 2.2 * STEP16_V18, accent=0.66, filter_open=1.18), b18_idx(b_pos), 0.60, 0.60)
    mix_add(kick_bus, kick_dry, b18_idx(1.25), 0.50, 0.50)
    mix_add(kick_bus, kick_dry, b18_idx(2.00), 0.50, 0.50)
    mix_add(drums, wood_lo, b18_idx(1.50), 0.28, 0.28)
    mix_add(drums, wood_hi, b18_idx(2.25), 0.32, 0.32)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.20 if (s16 // 2) % 2 == 0 else 0.20)
        mix_add(drums, hat_c, q_idx(1.25, s16), 0.18 * gl, 0.18 * gr)

    # 2. ACT I (b2.50-8.00 = 5.50 bars — straight from Cold Open G pickup into Am9 groove!)
    act1_blocks = [
        (2.50, 1.00, 33, C_AM9, True, False, False),       # 3DGS Exp Pt1 (Am9 resolves Cold Open G pickup!)
        (3.50, 1.00, 26, C_DM9, False, False, False),      # 3DGS Exp Pt2 (b4.25-4.50 CLEAN 1-BEAT REST!)
        (4.50, 1.00, 33, C_AM9, False, True, False),       # Solo 386 Pt1 (CRT degauss + POST @ b4.50)
        (5.50, 0.75, 31, C_G69, False, True, False),       # Solo 386 Pt2
        (6.25, 1.00, 29, C_FMAJ9, False, False, True),     # 3-Up SNES Pt1
        (7.25, 0.75, 31, C_G69, False, False, True),       # 3-Up SNES Pt2 -> lifts smoothly into Act II!
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, is_entry, is_386, is_3up) in enumerate(act1_blocks):
        n_steps = int(round(dur_b * 16))
        is_3dgs_exp = b0 in (2.50, 3.50)
        ch_dur = (dur_b - (0.25 if b0 == 3.50 else 0.0)) * 3.6 * BEAT_V18
        jn_br_a1 = 0.78 if is_3up else (0.72 if is_3dgs_exp else 0.66)
        jn_g_a1 = 0.48 if is_3up else (0.46 if is_3dgs_exp else 0.42)
        jn = synth_juno_warm_chord(ch_m, ch_dur, bright=jn_br_a1, seed=1835 + blk_i)
        mix_add(chord_bus, jn, b18_idx(b0), jn_g_a1, jn_g_a1)
        mix_add(room_send, jn, b18_idx(b0), 0.20, 0.20)
        rh_br_a1 = 0.86 if is_3up else (0.92 if is_3dgs_exp else 0.80)
        rh_g_a1 = 0.76 if is_3dgs_exp else 0.62
        rh = synth_wurlitzer_rhodes(ch_m, min(2.4, dur_b * 3.0) * BEAT_V18, bright=rh_br_a1, seed=1845 + blk_i)
        mix_add(chord_bus, rh, b18_idx(b0), rh_g_a1, rh_g_a1)
        mix_add(delay_send, rh, b18_idx(b0), 0.20, 0.20)
        if dur_b >= 1.0 and b0 != 3.50:
            rh_b_g = 0.56 if is_3dgs_exp else 0.44
            rh_b = synth_wurlitzer_rhodes(ch_m[1:], 1.3 * BEAT_V18, bright=0.90 if is_3dgs_exp else 0.82, seed=1855 + blk_i)
            mix_add(chord_bus, rh_b, q_idx(b0, 6), rh_b_g, rh_b_g)

        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if 4.25 <= abs_b < 4.50:
                continue  # Clean 1-beat dry rest right before Solo 1989 Intel 386!
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8) or (is_3up and loc == 14):
                if not (abs_b == 4.50):
                    gk = 0.72 if loc in (0, 8) else 0.52
                    mix_add(kick_bus, kick_dry, idx, gk, gk)
                    kick_hits.append((idx, gk * 0.90))
            if loc in (4, 12):
                mix_add(drums, rim, idx, 0.66, 0.66)
                if is_entry or is_3up:
                    mix_add(drums, snare_dry, idx, 0.42, 0.42)
                    mix_add(room_send, snare_dry, idx, 0.14, 0.14)
            if loc in (2, 10) and (is_entry or is_3up):
                gl, gr = pan_gains(0.26 if loc == 2 else -0.26)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            elif loc % 2 == 0 or (is_3up and loc in (7, 15)):
                gl, gr = pan_gains(-0.22 if loc % 4 == 0 else 0.22)
                mix_add(drums, hat_c, idx, (0.34 if loc % 4 == 2 else 0.22) * gl, (0.34 if loc % 4 == 2 else 0.22) * gr)
            if is_3dgs_exp and loc in (2, 6, 10, 14):
                gl, gr = pan_gains(-0.26 if loc in (2, 10) else 0.26)
                mix_add(drums, shk_lo, idx, 0.22 * gl, 0.22 * gr)

            if loc in (0, 6, 8, 14):
                if not (abs_b == 4.50):
                    m_note = r_m + (12 if loc == 14 else 0)
                    d_st = 2.4 if loc in (0, 8) else 1.5
                    bn = synth_rubbery_dry_bass(m_note, d_st * STEP16_V18, accent=0.84 if loc in (0, 8) else 0.70)
                    mix_add(bass_bus, bn, idx, 0.78, 0.78)

    # 3. ACT II (b8.00-18.00 = 10.00 bars): II-A (b8.00-13.50) + II-B Rhodes/clave pivot (b13.50-18.00)
    act2a_blocks = [
        (8.00, 1.00, 26, C_DM9, 0),
        (9.00, 1.00, 31, C_G69, 1),
        (10.00, 1.00, 24, C_CMAJ9, 2),
        (11.00, 1.00, 33, C_AM9, 3),
        (12.00, 1.00, 26, C_DM9, 0),
        (13.00, 0.50, 31, C_G69, 1),
    ]
    act2a_pluck_patterns = [
        [(0, 64), (3, 69), (6, 72), (10, 69), (12, 67), (14, 64)],
        [(0, 62), (3, 67), (6, 71), (10, 69), (12, 67), (14, 62)],
        [(0, 64), (3, 67), (6, 71), (10, 74), (12, 71), (14, 67)],
        [(0, 64), (3, 69), (6, 72), (10, 71), (12, 67), (14, 64)],
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, pat_i) in enumerate(act2a_blocks):
        n_steps = int(round(dur_b * 16))
        jn = synth_juno_warm_chord(ch_m, dur_b * 3.3 * BEAT_V18, bright=0.66, seed=1860 + blk_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.44, 0.44)
        mix_add(room_send, jn, b18_idx(b0), 0.18, 0.18)
        if blk_i in (0, 2, 4):
            rh = synth_wurlitzer_rhodes(ch_m, 2.1 * BEAT_V18, bright=0.82, seed=1870 + blk_i)
            mix_add(chord_bus, rh, q_idx(b0, 0), 0.48, 0.48)
            mix_add(delay_send, rh, q_idx(b0, 0), 0.18, 0.18)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i % 2 == 1 and s16 == 14):
                gk = 0.74 if s16 in (0, 8) else 0.54
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.90))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.64, 0.64)
                mix_add(drums, snare_dry, idx, 0.34, 0.34)
                mix_add(room_send, snare_dry, idx, 0.12, 0.12)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.28 if s16 == 2 else -0.28)
                mix_add(drums, hat_o, idx, 0.27 * gl, 0.27 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.30 if s16 % 2 == 0 else 0.30)
                mix_add(drums, shk, idx, 0.30 * gl, 0.30 * gr)
                if s16 % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.21 * gr, 0.21 * gl)
        if blk_i == 5:
            mix_add(drums, rim, q_idx(b0, 6), 0.38, 0.38)
            mix_add(drums, rim, q_idx(b0, 7), 0.52, 0.52)

        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.88), (3, 12, 1.1, 0.76), (6, 0, 1.6, 0.80), (8, 0, 2.0, 0.86), (11, 12, 1.0, 0.74), (14, 0, 1.3, 0.78)]:
            if s16 >= n_steps:
                continue
            bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.00)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.78, 0.78)

        for p_i, (s16, m_p) in enumerate(act2a_pluck_patterns[pat_i]):
            if s16 >= n_steps:
                continue
            pan = -0.42 if (p_i % 2 == 0) else 0.42
            plk = synth_modular_pluck(m_p, dur_s=0.145, pan=pan, bright=0.78)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.26, 0.26)
            mix_add(room_send, plk, idx, 0.14, 0.14)

    act2b_blocks = [
        (13.50, 1.00, 29, C_FMAJ9, [(8, 72), (11, 76), (14, 72)]),
        (14.50, 1.00, 31, C_G69,   [(8, 71), (11, 74), (14, 71)]),
        (15.50, 1.00, 28, C_EM9,   [(8, 71), (11, 74), (14, 76)]),
        (16.50, 1.00, 33, C_AM9,   [(8, 72), (11, 76), (14, 72)]),
        (17.50, 0.50, 33, C_AM9,   [(0, 76)]),
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, sparse_plk) in enumerate(act2b_blocks):
        n_steps = int(round(dur_b * 16))
        is_tail = blk_i == 4

        jn_dur = (1.0 * BEAT_V18) if is_tail else (3.4 * BEAT_V18)
        jn = synth_juno_warm_chord(ch_m, jn_dur, bright=0.78, seed=1960 + blk_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.46, 0.46)
        mix_add(room_send, jn, b18_idx(b0), 0.18, 0.18)

        rh_comp_pts = [(0, 1.0, 0.66)] if is_tail else [(0, 1.35, 0.68), (6, 1.10, 0.54), (10, 1.40, 0.58)]
        for c_i, (s16_c, d_b, g_c) in enumerate(rh_comp_pts):
            voicing = ch_m if c_i == 0 else (ch_m[1:] + [ch_m[0] + 12])
            rh = synth_wurlitzer_rhodes(voicing, d_b * BEAT_V18, bright=0.90, rel_s=0.45, seed=1970 + blk_i * 4 + c_i)
            idx_c = q_idx(b0, s16_c)
            mix_add(chord_bus, rh, idx_c, g_c, g_c)
            mix_add(delay_send, rh, idx_c, 0.22, 0.22)
            mix_add(room_send, rh, idx_c, 0.16, 0.16)

        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if abs_b >= 17.75:
                continue  # Clean 1-beat breath into raw SNES SPC700 music @ b18.00!
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i in (1, 3) and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.92))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.62, 0.62)
                mix_add(drums, snare_dry, idx, 0.50, 0.50)
                mix_add(room_send, snare_dry, idx, 0.15, 0.15)
            if s16 in (3, 6, 11, 14):
                clv = clave_hi if s16 in (3, 11) else clave_lo
                mix_add(drums, clv, idx, 0.36, 0.36)
                mix_add(delay_send, clv, idx, 0.12, 0.12)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.28 if s16 == 2 else -0.28)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.30 if s16 % 2 == 0 else 0.30)
                mix_add(drums, shk, idx, 0.33 * gl, 0.33 * gr)
                if s16 % 2 == 0:
                    mix_add(drums, hat_c, idx, 0.24 * gr, 0.24 * gl)

        b2_pat = [(0, 0, 1.8, 0.90)] if is_tail else [
            (0, 0, 2.0, 0.90), (3, 12, 1.1, 0.80), (6, 7, 1.3, 0.78),
            (8, 0, 2.0, 0.88), (11, 12, 1.0, 0.78), (14, 0, 1.3, 0.82),
        ]
        for s16, semi, d_st, acc in b2_pat:
            if b0 + s16 / 16.0 >= 17.75:
                continue
            bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.32)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.82, 0.82)

        for p_i, (s16, m_p) in enumerate(sparse_plk):
            if b0 + s16 / 16.0 >= 17.75:
                continue
            pan = -0.38 if (p_i % 2 == 0) else 0.38
            plk = synth_modular_pluck(m_p, dur_s=0.16, pan=pan, bright=0.86)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.44, 0.44)
            mix_add(delay_send, plk, idx, 0.28, 0.28)
            mix_add(room_send, plk, idx, 0.14, 0.14)

    # 4. ACT III (b22.00-28.00 = 6.00 bars): Smoke -> Pearl -> Blue (naked solo b25.85-26.75) -> 3-VMU Bench Trio
    act3_bars = [
        (22.00, 1.00, 33, C_AM9),
        (23.00, 1.00, 33, C_AM9),
        (24.00, 1.25, 31, C_G69),
        (25.25, 0.60, 29, C_FMAJ9),
        (26.75, 1.25, 33, C_AM9),
    ]
    for a3_i, (b0, dur_b, r_m, ch_m) in enumerate(act3_bars):
        n_steps = int(round(dur_b * 16))
        is_trio = a3_i == 4
        is_pearl = a3_i == 2

        kal = synth_po_kalimba_chord(ch_m[:4], dur_s=0.46, seed=1890 + a3_i)
        mix_add(chord_bus, kal, b18_idx(b0), 0.60 if is_trio else 0.54, 0.60 if is_trio else 0.54)
        mix_add(delay_send, kal, b18_idx(b0), 0.24, 0.24)
        mix_add(room_send, kal, b18_idx(b0), 0.18, 0.18)

        jn_lpf = 1850.0 if is_trio else (1660.0 if is_pearl else 1520.0)
        jn_br = 0.64 if is_trio else (0.60 if is_pearl else 0.54)
        jn_g = 0.54 if is_trio else (0.58 if is_pearl else 0.52)
        jn = synth_juno_warm_chord(ch_m[:4], dur_b * 3.4 * BEAT_V18, bright=jn_br, seed=1895 + a3_i)
        mix_add(chord_bus, butter_filter(jn, "low", jn_lpf, order=2), b18_idx(b0), jn_g, jn_g)

        if is_trio:
            rh_t1 = synth_wurlitzer_rhodes(C_AM9, 2.8 * BEAT_V18, bright=0.90, rel_s=0.55, seed=1912)
            mix_add(chord_bus, rh_t1, b18_idx(b0), 0.68, 0.68)
            mix_add(room_send, rh_t1, b18_idx(b0), 0.20, 0.20)
            rh_t2 = synth_wurlitzer_rhodes(C_G69, 1.8 * BEAT_V18, bright=0.86, rel_s=0.45, seed=1913)
            mix_add(chord_bus, rh_t2, q_idx(b0, 10), 0.52, 0.52)
            mix_add(delay_send, rh_t2, q_idx(b0, 10), 0.20, 0.20)
        else:
            rh_a3_g = 0.72 if is_pearl else 0.56
            rh_a3_br = 0.92 if is_pearl else 0.86
            rh_a3 = synth_wurlitzer_rhodes(ch_m[:4], min(2.6, dur_b * 3.2) * BEAT_V18, bright=rh_a3_br, rel_s=0.58, seed=1915 + a3_i)
            mix_add(chord_bus, rh_a3, b18_idx(b0), rh_a3_g, rh_a3_g)
            mix_add(room_send, rh_a3, b18_idx(b0), 0.16, 0.16)
            if dur_b >= 1.0:
                rh_a3b_g = 0.50 if is_pearl else 0.34
                rh_a3b = synth_wurlitzer_rhodes(ch_m[1:4] + [ch_m[0] + 12], 1.2 * BEAT_V18, bright=0.88, rel_s=0.45, seed=1919 + a3_i)
                mix_add(chord_bus, rh_a3b, q_idx(b0, 10), rh_a3b_g, rh_a3b_g)

        if dur_b >= 1.0:
            kal2 = synth_po_kalimba_chord(ch_m[1:4], dur_s=0.28, seed=1905 + a3_i)
            mix_add(chord_bus, kal2, q_idx(b0, 10), 0.38 if is_trio else 0.30, 0.38 if is_trio else 0.30)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 8) or (is_trio and loc == 6):
                gk = 0.66 if is_trio else 0.58
                if loc == 6:
                    gk = 0.48
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, 0.56 if is_trio else 0.42))
            if loc in (2, 6, 10, 14):
                wk = wood_hi if loc in (2, 10) else wood_lo
                mix_add(drums, wk, idx, 0.46 if is_trio else 0.42, 0.46 if is_trio else 0.42)
            if is_trio:
                if loc in (4, 12):
                    mix_add(drums, rim, idx, 0.58, 0.58)
                    mix_add(drums, snare_dry, idx, 0.42, 0.42)
                    mix_add(room_send, snare_dry, idx, 0.14, 0.14)
                if loc % 2 == 0:
                    gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                    mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
                if loc in (3, 11):
                    mix_add(drums, shk_lo, idx, 0.24, 0.24)
            elif loc in (2, 10):
                gl, gr = pan_gains(-0.22 if loc == 2 else 0.22)
                mix_add(drums, hat_c, idx, 0.14 * gl, 0.14 * gr)
            if loc in (0, 3, 6, 8, 12):
                if is_trio:
                    bn = synth_rubbery_dry_bass(r_m + (12 if loc == 3 else 0), 1.6 * STEP16_V18, accent=0.84, filter_open=1.24)
                    mix_add(bass_bus, bn, idx, 0.78, 0.78)
                else:
                    sp = synth_po_sub_pulse(r_m, dur_s=1.5 * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.72, phone_warm=True)
                    mix_add(bass_bus, sp, idx, 0.78, 0.78)

    # 5. ACT IV (b28.00-33.75 = 5.75 bars): Straight from 3-VMU Rack (G6/9) into Specimen Tube (Am9 half-time)!
    jn_t1 = synth_juno_warm_chord(C_AM9, 3.8 * BEAT_V18, bright=0.76, seed=1920)
    mix_add(chord_bus, jn_t1, b18_idx(28.00), 0.56, 0.56)
    mix_add(room_send, jn_t1, b18_idx(28.00), 0.24, 0.24)
    rh_t = synth_wurlitzer_rhodes(C_AM9, 3.4 * BEAT_V18, bright=0.86, rel_s=0.60, seed=1921)
    mix_add(chord_bus, rh_t, b18_idx(28.00), 0.62, 0.62)
    mix_add(delay_send, rh_t, b18_idx(28.00), 0.22, 0.22)
    jn_t2 = synth_juno_warm_chord(C_G69, 1.85 * BEAT_V18, bright=0.82, seed=1922)
    mix_add(chord_bus, jn_t2, b18_idx(29.00), 0.56, 0.56)
    rh_t2b = synth_wurlitzer_rhodes(C_G69, 1.75 * BEAT_V18, bright=0.88, seed=1923)
    mix_add(chord_bus, rh_t2b, b18_idx(29.00), 0.54, 0.54)

    for s16 in range(24):
        idx = q_idx(28.00, s16)
        loc = s16 % 16
        if s16 in (0, 10, 16, 22):
            gk = 0.76 if s16 in (0, 16) else 0.54
            mix_add(kick_bus, kick_dry, idx, gk, gk)
            kick_hits.append((idx, gk * 0.85))
        if loc in (4, 12):
            mix_add(drums, rim, idx, 0.64, 0.64)
            mix_add(room_send, rim, idx, 0.14, 0.14)
        if s16 in (2, 6, 10, 14, 18, 22):
            gl, gr = pan_gains(-0.24 if (s16 // 2) % 2 == 0 else 0.24)
            mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
        elif s16 == 20:
            mix_add(drums, hat_o, idx, 0.26, 0.26)
        cur_r = 31 if s16 >= 16 else 33
        if s16 in (0, 6, 10, 16, 22):
            d_st = 2.8 if s16 in (0, 16) else 1.8
            bn = synth_rubbery_dry_bass(cur_r, d_st * STEP16_V18, accent=0.82, filter_open=1.05)
            mix_add(bass_bus, bn, idx, 0.80, 0.80)

    for p_i, (s16, m_p) in enumerate([(0, 72), (6, 76), (14, 71), (19, 74)]):
        plk = synth_modular_pluck(m_p, dur_s=0.17, pan=-0.38 if p_i % 2 == 0 else 0.38, bright=0.82)
        idx = q_idx(28.00, s16)
        mix_add(pluck_bus, plk, idx, 0.46, 0.46)
        mix_add(delay_send, plk, idx, 0.30, 0.30)

    # Destructible 3D Splat Boss (b29.50-31.50 = 2.00 bars)
    boss_blocks = [
        (29.50, 1.00, 29, C_FMAJ9, [(0, 69), (3, 72), (6, 76), (10, 72), (12, 69), (14, 67)]),
        (30.50, 1.00, 28, C_EM9,   [(0, 67), (3, 71), (6, 74), (10, 71), (12, 74), (14, 76)]),
    ]
    for b_i, (b0, dur_b, r_m, ch_m, b_plucks) in enumerate(boss_blocks):
        n_steps = int(round(dur_b * 16))
        jn = synth_juno_warm_chord(ch_m, 3.6 * BEAT_V18, bright=0.92, seed=1925 + b_i)
        mix_add(chord_bus, jn, b18_idx(b0), 0.60, 0.60)
        mix_add(room_send, jn, b18_idx(b0), 0.22, 0.22)
        rh = synth_wurlitzer_rhodes(ch_m, 2.8 * BEAT_V18, bright=0.94, seed=1929 + b_i)
        mix_add(chord_bus, rh, b18_idx(b0), 0.66, 0.66)
        mix_add(delay_send, rh, b18_idx(b0), 0.22, 0.22)
        rh2 = synth_wurlitzer_rhodes(ch_m[1:] + [ch_m[0] + 12], 1.4 * BEAT_V18, bright=0.92, seed=1933 + b_i)
        mix_add(chord_bus, rh2, q_idx(b0, 6), 0.48, 0.48)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8, 14):
                gk = 0.74 if s16 in (0, 8) else 0.55
                mix_add(kick_bus, kick_dry, idx, gk, gk)
                kick_hits.append((idx, gk * 0.96))
            if s16 in (4, 12):
                mix_add(drums, rim, idx, 0.60, 0.60)
                mix_add(drums, snare_dry, idx, 0.56, 0.56)
                mix_add(room_send, snare_dry, idx, 0.18, 0.18)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                mix_add(drums, hat_o, idx, 0.36 * gl, 0.36 * gr)
            else:
                shk = shk_hi if s16 in (6, 14) else shk_lo
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, shk, idx, 0.38 * gl, 0.38 * gr)
                mix_add(drums, hat_c, idx, (0.30 if s16 % 2 == 0 else 0.18) * gr, (0.30 if s16 % 2 == 0 else 0.18) * gl)
            if s16 in (3, 11):
                mix_add(drums, clave_hi if s16 == 3 else clave_lo, idx, 0.30, 0.30)

            if s16 in (0, 3, 6, 8, 11, 14, 15):
                if s16 in (3, 11):
                    semi, d_st, acc = 12, 1.15, 0.90
                elif s16 == 15:
                    semi, d_st, acc = (2 if b_i == 0 else 1), 0.90, 0.82
                else:
                    semi, d_st, acc = 0, (2.0 if s16 in (0, 8) else 1.25), (0.95 if s16 in (0, 8) else 0.82)
                bn = synth_rubbery_dry_bass(r_m + semi, d_st * STEP16_V18, accent=acc, filter_open=1.38)
                mix_add(bass_bus, bn, idx, 0.88, 0.88)

        for p_i, (s16, m_p) in enumerate(b_plucks):
            pan = -0.44 if (p_i % 2 == 0) else 0.44
            plk = synth_modular_pluck(m_p, dur_s=0.145, pan=pan, bright=0.94)
            idx = q_idx(b0, s16)
            mix_add(pluck_bus, plk, idx, 0.56, 0.56)
            mix_add(delay_send, plk, idx, 0.26, 0.26)

    # OUTRO (b31.50-33.75 = 4.80 s; drum strip @ b32.00; natural Am9 Rhodes decay into silence!)
    for idx_o, (b_o, r_o, ch_o) in enumerate([(31.50, 29, C_FMAJ9), (31.75, 31, C_G69)]):
        jn_o = synth_juno_warm_chord(ch_o, 1.15 * BEAT_V18, bright=0.76, seed=1940 + idx_o)
        mix_add(chord_bus, jn_o, b18_idx(b_o), 0.52, 0.52)
        rh_o = synth_wurlitzer_rhodes(ch_o, 1.15 * BEAT_V18, bright=0.86, seed=1942 + idx_o)
        mix_add(chord_bus, rh_o, b18_idx(b_o), 0.64, 0.64)
        mix_add(bass_bus, synth_rubbery_dry_bass(r_o, 1.8 * STEP16_V18, accent=0.80, filter_open=1.12), b18_idx(b_o), 0.76, 0.76)
    mix_add(kick_bus, kick_dry, b18_idx(31.50), 0.68, 0.68)
    mix_add(drums, hat_c, b18_idx(31.625), 0.26, 0.22)
    mix_add(drums, rim, b18_idx(31.75), 0.56, 0.56)
    mix_add(drums, hat_c, b18_idx(31.875), 0.20, 0.24)

    rh_final = synth_wurlitzer_rhodes([57, 64, 67, 71, 76], 5.0 * BEAT_V18, bright=0.84, rel_s=1.65, seed=1950)
    jn_final = synth_juno_warm_chord([45, 57, 60, 64, 71], 4.6 * BEAT_V18, bright=0.52, seed=1951)
    mix_add(chord_bus, rh_final, b18_idx(32.00), 0.78, 0.78)
    mix_add(room_send, rh_final, b18_idx(32.00), 0.24, 0.24)
    mix_add(chord_bus, jn_final, b18_idx(32.00), 0.46, 0.46)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=4.0 * BEAT_V18, accent=0.48, phone_warm=True), b18_idx(32.00), 0.52, 0.52)

    # 6. PHYSICAL HARDWARE FOLEY ONLY (re-locked exact to v23 bar positions!)
    print("[audio_engine v23] Step 3/5: Spotting physical hardware foley...")
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(1.25), 0.24, 0.24)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), b18_idx(4.50), 0.48, 0.48)
    t0_386 = 4.50 * BAR_V18  # 9.600 s
    for step_i in range(8):
        ts_hdd = (t0_386 + 0.40) + step_i * (2.15 / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=18386 + step_i), sec_to_idx(ts_hdd), 0.20, 0.20)
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(18.00), 0.60, 0.60)
    mix_add(foley_bus, sfx_ram_dry_clicks_v18(), b18_idx(20.75), 0.88, 0.88)
    vmu_pr = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=1825), b18_idx(24.00) - vmu_pr, 0.36, 0.36)
    mix_add(foley_bus, sfx_vmu_swap(seed=1826), b18_idx(25.25) - vmu_pr, 0.36, 0.36)

    # 7. DIEGETIC REAL SILICON STREAMS (5.87s SNES SPC700 + Real LC8670 VMU!)
    print("[audio_engine v23] Step 4/5: Splicing 5.87s unedited SNES SPC700 & real LC8670 VMU streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = b18_idx(20.75) - b18_idx(18.00)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.23 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.024 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, b18_idx(18.00), 1.0, 1.0)

    _, vmu_cold = read_wav_stereo(vmu_paths["vmu_eli5_cold"])
    mix_add(diegetic_bus, vmu_cold, b18_idx(1.25), 0.66, 0.66)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, b18_idx(22.00), 0.66, 0.66)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, b18_idx(24.00), 0.59, 0.59)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, b18_idx(25.25), 0.56, 0.56)
    mix_add(room_send, vmu_bb, b18_idx(25.25), 0.10, 0.10)

    # 8. STUDIO DYNAMICS + GATES + LINEAR EBU R128 MASTER
    print("[audio_engine v23] Step 5/5: Intimate studio mix, surgical gates & linear EBU R128 master (-14 LUFS)...")
    sc_env = np.ones(N, dtype=np.float64)
    sc_len = int(0.145 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.048)
    duck_shape[: int(0.0035 * SR)] = np.linspace(1.0, 0.0, int(0.0035 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.36 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_bus = kick_bus + drums * 1.02
    bass_sc = bass_bus * sc_env[:, None]
    chord_sc = peaking_eq(chord_bus * (0.48 + 0.52 * sc_env[:, None]), 300.0, -1.2, q=1.0)
    room_ret = peaking_eq(apply_plate_reverb(room_send, rt60=0.52, predelay_ms=10.0) * 0.16, 300.0, -1.5, q=1.0)
    del_ret = apply_pingpong_delay(delay_send, delay_s=3.0 * STEP16_V18, feedback=0.26, taps=4) * 0.24

    main_dry = drum_bus + bass_sc * 0.92 + chord_sc * 1.08 + pluck_bus * 1.04
    main_wet = room_ret + del_ret

    gate_dry = np.ones(N, dtype=np.float64)
    gate_wet = np.ones(N, dtype=np.float64)

    # Gate A: 5.87s Raw SNES SPC700 Music (b18.00-20.75) + 2.67s Stark 512 B Scale Card (b20.75-22.00)
    g_a0 = b18_idx(18.00) + int(0.028 * SR)
    g_a1 = b18_idx(22.00)
    fd_d = int(0.018 * SR)
    fd_w = int(0.075 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.4
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: Clean 1.92 s NAKED 1-BIT BYTEBEAT SOLO (b25.85 -> b26.75 = 55.147 -> 57.067 s)
    g_s0 = b18_idx(25.85)
    g_s1 = b18_idx(26.75)
    fs = int(0.016 * SR)
    for g in (gate_dry, gate_wet):
        g[g_s0 : g_s0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_s0 + fs : g_s1 - fs] = 0.0
        g[g_s1 - fs : g_s1] = np.linspace(0.0, 1.0, fs)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    lo = butter_filter(mix, "low", 120.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    air = butter_filter(mix, "high", 5800.0, order=2)
    mix = mix + air * 0.22
    mix = butter_filter(mix, "high", 28.0, order=2)
    mix = butter_filter(mix, "low", 16500.0, order=2)
    mix = np.tanh(mix * 0.74) / math.tanh(0.74)

    end_f = int(0.65 * SR)
    mix[-end_f:] *= (np.linspace(1.0, 0.0, end_f) ** 1.6)[:, None]

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tp_ceil = -2.4
    with tempfile.TemporaryDirectory(prefix="anach_master_v23_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{total_s:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != N:
        fixed = np.zeros((N, 2), dtype=np.float64)
        n_copy = min(N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine v23] Wrote {out_wav} ({N} samples = {N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


# ===========================================================================
# v24 SNES SPC700 / S-DSP CHIPTUNE SOUNDTRACK ENGINE
# - 112.5 BPM | 33.75 bars = EXACT 72.000000 s (3,456,000 samples @ 48 kHz)
# - Authentic SNES S-DSP palette: 12-bit BRR/32kHz Gaussian warmth, 25%/12.5%
#   pulse leads, rapid chip-arp sparkles, punchy 16-bit slap/synth bass,
#   SPC700 crystal harp/bell & warm string pads, crunchy 12-bit S-DSP drums,
#   and signature lowpassed stereo S-DSP echo!
# - Preserves ALL v23 hardware foley, 5.87s real SNES music, VMU diegetic
#   audio, surgical gates, and exact 33.75-bar sync with anachronistic_v23.mp4.
# ===========================================================================
def _snes_brr_color(x: np.ndarray, bits: int = 11, lpf_hz: float = 11800.0) -> np.ndarray:
    """Apply subtle SNES S-DSP 32 kHz Gaussian-interpolation warmth + light BRR quantization grit."""
    if x.ndim == 1:
        y = butter_filter(x, "low", lpf_hz, order=2)
    else:
        y = np.stack([butter_filter(x[:, 0], "low", lpf_hz, order=2),
                      butter_filter(x[:, 1], "low", lpf_hz, order=2)], axis=1)
    # 2-sample staircase blend (emulates 32 kHz S-DSP sample rate on 48 kHz bus subtly without harsh aliasing)
    q_levels = float(2 ** (bits - 1))
    y_q = np.round(y * q_levels) / q_levels
    return 0.72 * y_q + 0.28 * y


def synth_snes_kick() -> np.ndarray:
    """Punchy 16-bit SNES S-DSP sampled kick (Mega Man X / Star Fox / DKC style)."""
    n = int(round(0.165 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f = 54.0 + 135.0 * np.exp(-t / 0.011)
    ph = 2.0 * math.pi * np.cumsum(f) / SR
    body = np.sin(ph) * (1.0 - np.exp(-t / 0.0012)) * np.exp(-t / 0.056) * 0.92
    rng = np.random.default_rng(2401)
    click = butter_filter(rng.standard_normal(n), "band", (900.0, 4200.0), order=2) * np.exp(-t / 0.0035) * 0.36
    knock = np.sin(2.0 * math.pi * 290.0 * t) * np.exp(-t / 0.009) * 0.30
    y = np.tanh((body + click + knock) * 1.45) / math.tanh(1.45)
    y = _snes_brr_color(butter_filter(y, "high", 34.0, order=2), bits=10, lpf_hz=8200.0)
    y[-64:] *= np.linspace(1.0, 0.0, 64)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_snes_snare(seed: int = 2402) -> np.ndarray:
    """Crisp 12-bit SNES S-DSP noise + pitched-shell snare (Chrono Trigger / DKC punch)."""
    rng = np.random.default_rng(seed)
    n = int(round(0.135 * SR))
    t = np.arange(n, dtype=np.float64) / SR
    f_body = 195.0 + 90.0 * np.exp(-t / 0.008)
    body = np.sin(2.0 * math.pi * np.cumsum(f_body) / SR) * np.exp(-t / 0.028) * 0.62
    # Stepped LFSR-ish crunchy noise (hold every 2 samples for 24 kHz S-DSP snare sheen)
    raw_n = rng.standard_normal((n + 1) // 2)
    stepped_n = np.repeat(raw_n, 2)[:n]
    noise = butter_filter(stepped_n, "band", (1100.0, 8800.0), order=2) * np.exp(-t / 0.044) * 0.82
    y = np.tanh((body + noise) * 1.35) / math.tanh(1.35)
    y = _snes_brr_color(y, bits=10, lpf_hz=9600.0)
    y /= np.max(np.abs(y)) + 1e-12
    return np.stack([y * 0.98, y * 1.0], axis=1)


def synth_snes_hat(open_hat: bool = False, seed: int = 2403) -> np.ndarray:
    """12-bit stepped metallic S-DSP hi-hat."""
    rng = np.random.default_rng(seed)
    dur = 0.145 if open_hat else 0.038
    n = int(round(dur * SR))
    t = np.arange(n, dtype=np.float64) / SR
    raw_n = rng.standard_normal((n + 1) // 2)
    stepped_n = np.repeat(raw_n, 2)[:n]
    # Metallic square partials mixed with stepped noise
    metal = (
        np.sign(np.sin(2.0 * math.pi * 3420.0 * t)) * 0.18
        + np.sign(np.sin(2.0 * math.pi * 5180.0 * t)) * 0.14
    )
    y = butter_filter(stepped_n * 0.85 + metal, "band", (4600.0, 12800.0), order=2)
    env = np.exp(-t / (0.048 if open_hat else 0.011))
    y = _snes_brr_color(y * env, bits=10, lpf_hz=12200.0)
    return y / (np.max(np.abs(y)) + 1e-12)


def synth_snes_bass(midi: float, dur_s: float, accent: float = 0.85, slap: float = 1.0) -> np.ndarray:
    """Iconic SNES S-DSP slap/synth bass (F-Zero / Star Fox / Chrono Trigger growl)."""
    n = max(64, int(round((dur_s + 0.04) * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    f0 = 440.0 * (2.0 ** ((midi - 69.0) / 12.0))
    # Subtle pitch-drop pluck on attack for authentic sampled slap bite
    f_inst = f0 * (1.0 + 0.035 * slap * np.exp(-t / 0.008))
    ph = 2.0 * math.pi * np.cumsum(f_inst) / SR
    # FM-style slap harmonic + warm saw/pulse body
    fm = np.sin(ph + (1.6 * slap * np.exp(-t / 0.032)) * np.sin(2.0 * ph))
    saw = 2.0 * ((ph / (2.0 * math.pi)) % 1.0) - 1.0
    sub = np.sin(ph)
    raw = 0.45 * fm + 0.35 * saw + 0.42 * sub
    env = (1.0 - np.exp(-t / 0.0025)) * np.exp(-t / max(0.055, dur_s * 0.72))
    rel_n = min(n, int(0.024 * SR))
    env[-rel_n:] *= np.linspace(1.0, 0.0, rel_n)
    cutoff = 720.0 + 1450.0 * accent * slap
    y = butter_filter(raw * env, "low", min(3800.0, cutoff), order=2)
    y = _snes_brr_color(np.tanh(y * 1.25) / math.tanh(1.25), bits=11, lpf_hz=4200.0)
    y = butter_filter(y, "high", 32.0, order=2)
    return y / (np.max(np.abs(y)) + 1e-12) * (0.72 + 0.28 * accent)


def synth_snes_chip_lead(
    midi: float,
    dur_s: float,
    duty: float = 0.25,
    vib_hz: float = 5.6,
    vib_depth: float = 0.006,
    pan: float = 0.0,
    bright: float = 0.85,
) -> np.ndarray:
    """Warm SNES 16-bit chiptune lead (band-limited pulse + triangle overtone + delayed vibrato)."""
    rel_s = 0.055
    n = max(64, int(round((dur_s + rel_s) * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    f0 = 440.0 * (2.0 ** ((midi - 69.0) / 12.0))
    # Authentic console vibrato swells in gently after 80 ms
    vib_env = np.clip((t - 0.075) / 0.14, 0.0, 1.0)
    f_inst = f0 * (1.0 + vib_depth * vib_env * np.sin(2.0 * math.pi * vib_hz * t))
    ph = np.cumsum(f_inst) / SR
    frac = ph % 1.0
    pulse = np.where(frac < duty, 1.0, -1.0)
    tri = 2.0 * np.abs(2.0 * frac - 1.0) - 1.0
    # Slight 2x octave sparkle for classic 16-bit lead cut
    oct2 = np.sin(2.0 * math.pi * 2.0 * ph) * 0.22
    raw = 0.62 * pulse + 0.28 * tri + oct2

    att = 1.0 - np.exp(-t / 0.004)
    sus_n = min(n, int(round(dur_s * SR)))
    env = np.ones(n, dtype=np.float64)
    env[:sus_n] = att[:sus_n] * (0.76 + 0.24 * np.exp(-t[:sus_n] / 0.095))
    if sus_n < n:
        env[sus_n:] = env[max(0, sus_n - 1)] * np.linspace(1.0, 0.0, n - sus_n) ** 1.4

    lpf = 2600.0 + 4200.0 * bright
    y = butter_filter(raw * env, "low", lpf, order=2)
    y = _snes_brr_color(y, bits=11, lpf_hz=min(10500.0, lpf + 1200.0))
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def synth_snes_arp_chord(
    midis: Sequence[float],
    dur_s: float,
    step_s: float = 0.044,
    duty: float = 0.25,
    pan: float = 0.0,
    bright: float = 0.80,
) -> np.ndarray:
    """Classic fast chiptune/SNES arpeggiated chord sparkle (cycles chord tones cleanly at ~22 Hz)."""
    n = max(64, int(round((dur_s + 0.05) * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    notes = list(midis)
    note_idx = (np.floor(t / step_s).astype(np.int64)) % len(notes)
    midi_arr = np.array([notes[i] for i in note_idx], dtype=np.float64)
    f_inst = 440.0 * (2.0 ** ((midi_arr - 69.0) / 12.0))
    ph = np.cumsum(f_inst) / SR
    frac = ph % 1.0
    pulse = np.where(frac < duty, 1.0, -1.0)
    tri = 2.0 * np.abs(2.0 * frac - 1.0) - 1.0
    raw = 0.65 * pulse + 0.35 * tri
    env = (1.0 - np.exp(-t / 0.004)) * np.exp(-t / max(0.08, dur_s * 0.85))
    rel_n = min(n, int(0.03 * SR))
    env[-rel_n:] *= np.linspace(1.0, 0.0, rel_n)
    y = butter_filter(raw * env, "low", 2400.0 + 3600.0 * bright, order=2)
    y = _snes_brr_color(y, bits=11, lpf_hz=9200.0)
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def synth_snes_crystal_harp(
    midis: Sequence[float],
    dur_s: float,
    strum_s: float = 0.028,
    bright: float = 0.85,
) -> np.ndarray:
    """Warm SNES SPC700 crystal harp / marimba-bell chord (Chrono Trigger / Donkey Kong Country style)."""
    n = max(64, int(round((dur_s + 0.35) * SR)))
    out = np.zeros((n, 2), dtype=np.float64)
    for k, m in enumerate(midis):
        off = int(round(k * strum_s * SR))
        if off >= n:
            continue
        ln = n - off
        t = np.arange(ln, dtype=np.float64) / SR
        f0 = 440.0 * (2.0 ** ((m - 69.0) / 12.0))
        # Bell/harp FM + warm triangle fundamental
        mod = 1.15 * np.exp(-t / 0.085) * np.sin(2.0 * math.pi * 2.0 * f0 * t)
        sig = 0.65 * np.sin(2.0 * math.pi * f0 * t + mod) + 0.25 * np.sin(2.0 * math.pi * 3.0 * f0 * t) * np.exp(-t / 0.05)
        env = (1.0 - np.exp(-t / 0.0022)) * np.exp(-t / max(0.18, dur_s * 0.65))
        rel_n = min(ln, int(0.08 * SR))
        env[-rel_n:] *= np.linspace(1.0, 0.0, rel_n)
        voice = sig * env
        pan = -0.36 + 0.72 * (k / max(1, len(midis) - 1))
        gl, gr = pan_gains(pan)
        out[off:, 0] += voice * gl
        out[off:, 1] += voice * gr
    out = _snes_brr_color(out, bits=11, lpf_hz=3600.0 + 4600.0 * bright)
    pk = np.max(np.abs(out)) + 1e-12
    return out / pk


def synth_snes_string_pad(midis: Sequence[float], dur_s: float, bright: float = 0.65) -> np.ndarray:
    """Velvety SNES SPC700 string/brass ensemble pad (lowpassed detuned pulse/saw chorus)."""
    rel_s = 0.28
    n = max(64, int(round((dur_s + rel_s) * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    out = np.zeros((n, 2), dtype=np.float64)
    for k, m in enumerate(midis):
        f0 = 440.0 * (2.0 ** ((m - 69.0) / 12.0))
        for det, pan in [(-0.0045, -0.35), (0.0045, 0.35)]:
            ph = (f0 * (1.0 + det) * t) % 1.0
            saw = 2.0 * ph - 1.0
            gl, gr = pan_gains(pan)
            out[:, 0] += saw * gl
            out[:, 1] += saw * gr
    att = 1.0 - np.exp(-t / 0.065)
    sus_n = min(n, int(round(dur_s * SR)))
    env = np.ones(n, dtype=np.float64)
    env[:sus_n] = att[:sus_n]
    if sus_n < n:
        env[sus_n:] = env[max(0, sus_n - 1)] * np.linspace(1.0, 0.0, n - sus_n) ** 1.5
    out *= env[:, None]
    lpf = 1400.0 + 2100.0 * bright
    out = _snes_brr_color(out, bits=11, lpf_hz=lpf)
    return out / (np.max(np.abs(out)) + 1e-12)


def synth_8bit_pocket_pulse(midi: float, dur_s: float, duty: float = 0.50, pan: float = 0.0) -> np.ndarray:
    """Clean, warm 8-bit/1-bit pocket-chiptune voice for Act III Dreamcast VMU section."""
    n = max(64, int(round((dur_s + 0.02) * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    f0 = 440.0 * (2.0 ** ((midi - 69.0) / 12.0))
    frac = (f0 * t) % 1.0
    sq = np.where(frac < duty, 1.0, -1.0)
    env = (1.0 - np.exp(-t / 0.002)) * np.exp(-t / max(0.04, dur_s * 0.70))
    rel_n = min(n, int(0.015 * SR))
    env[-rel_n:] *= np.linspace(1.0, 0.0, rel_n)
    y = butter_filter(sq * env, "low", 3400.0, order=2)
    y /= np.max(np.abs(y)) + 1e-12
    gl, gr = pan_gains(pan)
    return np.stack([y * gl, y * gr], axis=1)


def render_soundtrack_v24(out_wav: Path | None = None, skip_ram_card: bool = False) -> Path:
    """Compose & master v24/v27 SNES SPC700 / Chiptune score (112.5 BPM).

    - v24 (`skip_ram_card=False`): 33.75 bars = EXACT 72.000000 s (3,456,000 samples)
    - v27 (`skip_ram_card=True`):  32.50 bars = EXACT 69.333333 s (3,328,000 samples) — cuts the 1.25b 512 B
      RAM slide so 5.87s raw SNES SPC700 music transitions directly via a crisp VMU click into Smoke VMU @ b20.75!
    """
    ver_tag = "v27" if skip_ram_card else "v24"
    if out_wav is None:
        out_wav = OUT_DIR / f"soundtrack_{ver_tag}.wav"

    sh = -1.25 if skip_ram_card else 0.0
    total_bars = 32.50 if skip_ram_card else 33.75
    total_s = total_bars * BAR_V18
    N = int(round(total_s * SR))

    print(f"[audio_engine {ver_tag}] Step 1/5: Loading v19 ELI5 ticks & v18 VMU diegetic assets...")
    vmu_paths = generate_vmu_assets_v19()

    print(f"[audio_engine {ver_tag}] Step 2/5: Composing {total_bars:.2f}-bar ({total_s:.3f}s) @ 112.5 BPM SNES SPC700 chiptune score...")
    drums = np.zeros((N, 2), dtype=np.float64)
    kick_bus = np.zeros((N, 2), dtype=np.float64)
    bass_bus = np.zeros((N, 2), dtype=np.float64)
    chord_bus = np.zeros((N, 2), dtype=np.float64)
    lead_bus = np.zeros((N, 2), dtype=np.float64)
    echo_send = np.zeros((N, 2), dtype=np.float64)   # Signature SNES S-DSP lowpassed stereo echo!
    room_send = np.zeros((N, 2), dtype=np.float64)
    foley_bus = np.zeros((N, 2), dtype=np.float64)
    diegetic_bus = np.zeros((N, 2), dtype=np.float64)

    kick = synth_snes_kick()
    snare = synth_snes_snare(seed=2402)
    rim = synth_dry_rim_snare("rim", seed=2404)
    hat_c = synth_snes_hat(False, seed=2405)
    hat_o = synth_snes_hat(True, seed=2406)
    wood_hi = synth_po_wood_clock(860.0, pan=0.26, seed=2407)
    wood_lo = synth_po_wood_clock(660.0, pan=-0.26, seed=2408)
    clave_hi = synth_dry_clave(1320.0, pan=0.34, seed=2409)
    clave_lo = synth_dry_clave(980.0, pan=-0.34, seed=2410)

    kick_hits: list[tuple[int, float]] = []

    def q_idx(bar_f: float, s16: int = 0, swing: bool = False) -> int:
        t_s = bar_f * BAR_V18 + s16 * STEP16_V18
        if swing and (s16 % 2 == 1):
            t_s += 0.025 * STEP16_V18  # Tight SNES tracker-grid groove (crisper than neo-soul swing!)
        return int(round(t_s * SR))

    C_AM9 = [57, 60, 64, 67, 71]
    C_G69 = [55, 59, 62, 64, 69]
    C_FMAJ9 = [53, 57, 60, 64, 67]
    C_DM9 = [50, 53, 57, 60, 64]
    C_EM9 = [52, 55, 59, 62, 67]
    C_CMAJ9 = [48, 52, 55, 59, 62]

    # ------------------------------------------------------------------
    # 1. COLD OPEN (b0.00-2.50): SNES Crystal Harp + 16-bit Pulse -> VMU Contrast
    # ------------------------------------------------------------------
    hp_open = synth_snes_crystal_harp([57, 64, 67, 71, 76], 4.4 * BEAT_V18, strum_s=0.032, bright=0.90)
    mix_add(chord_bus, hp_open, b18_idx(0.00), 0.72, 0.72)
    mix_add(echo_send, hp_open, b18_idx(0.00), 0.36, 0.36)
    pad_open = synth_snes_string_pad(C_AM9[:4], 4.2 * BEAT_V18, bright=0.62)
    mix_add(chord_bus, pad_open, b18_idx(0.00), 0.34, 0.34)
    # Iconic 4-note SNES opening motif over Mario 3DGS
    for s16, m_n, d_st in [(0, 76, 2.5), (4, 79, 2.0), (8, 76, 1.8), (12, 71, 2.5), (16, 72, 3.0)]:
        ld = synth_snes_chip_lead(m_n, d_st * STEP16_V18, duty=0.25, pan=-0.12 if s16 % 8 == 0 else 0.12, bright=0.88)
        idx = q_idx(0.0, s16)
        mix_add(lead_bus, ld, idx, 0.42, 0.42)
        mix_add(echo_send, ld, idx, 0.34, 0.34)
    for b_off, s_list in [(0.0, [0, 8]), (1.0, [0])]:
        for s16 in s_list:
            idx = q_idx(b_off, s16)
            mix_add(kick_bus, kick, idx, 0.64, 0.64)
            kick_hits.append((idx, 0.55))
    for s16 in [4, 12]:
        mix_add(drums, snare, q_idx(0.0, s16), 0.50, 0.50)
        mix_add(echo_send, snare, q_idx(0.0, s16), 0.14, 0.14)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.24 if (s16 // 2) % 2 == 0 else 0.24)
        mix_add(drums, hat_c, q_idx(0.0, s16), 0.28 * gl, 0.28 * gr)
    for s16, d_st in [(0, 2.2), (6, 1.8), (10, 1.5), (16, 2.0)]:
        mix_add(bass_bus, synth_snes_bass(33, d_st * STEP16_V18, accent=0.78, slap=0.90), q_idx(0.0, s16), 0.72, 0.72)

    # b1.25-2.50 (Smoke VMU R/ELI5): Sparse 8-bit/SPC700 crystal contrast
    hp_eli = synth_snes_crystal_harp(C_FMAJ9[:4], 4.0 * BEAT_V18, strum_s=0.036, bright=0.78)
    mix_add(chord_bus, hp_eli, b18_idx(1.25), 0.62, 0.62)
    mix_add(echo_send, hp_eli, b18_idx(1.25), 0.28, 0.28)
    pad_eli = synth_snes_string_pad(C_FMAJ9[:4], 4.0 * BEAT_V18, bright=0.45)
    mix_add(chord_bus, pad_eli, b18_idx(1.25), 0.28, 0.28)
    # Soft 8-bit square answer on b2.00 as "WORK?" finishes
    for s16, m_n in [(12, 72), (14, 76), (16, 79)]:
        p8 = synth_8bit_pocket_pulse(m_n, 1.6 * STEP16_V18, duty=0.25, pan=0.18 if s16 == 14 else -0.18)
        mix_add(lead_bus, p8, q_idx(1.25, s16), 0.30, 0.30)
        mix_add(echo_send, p8, q_idx(1.25, s16), 0.22, 0.22)
    for b_pos, m_b in [(1.25, 29), (1.75, 29), (2.25, 31)]:
        mix_add(bass_bus, synth_snes_bass(m_b, 2.2 * STEP16_V18, accent=0.68, slap=0.72), b18_idx(b_pos), 0.64, 0.64)
    mix_add(kick_bus, kick, b18_idx(1.25), 0.50, 0.50)
    mix_add(kick_bus, kick, b18_idx(2.00), 0.50, 0.50)
    mix_add(drums, wood_lo, b18_idx(1.50), 0.28, 0.28)
    mix_add(drums, wood_hi, b18_idx(2.25), 0.34, 0.34)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.20 if (s16 // 2) % 2 == 0 else 0.20)
        mix_add(drums, hat_c, q_idx(1.25, s16), 0.18 * gl, 0.18 * gr)

    # ------------------------------------------------------------------
    # 2. ACT I (b2.50-8.00 = 5.50 bars): Upbeat Star Fox / F-Zero 16-bit Chiptune Groove!
    # ------------------------------------------------------------------
    act1_blocks = [
        # (b0, dur_b, root_m, chord_m, lead_notes, is_3up)
        (2.50, 1.00, 33, C_AM9,   [(0, 76, 2.5), (3, 79, 1.8), (6, 81, 2.5), (10, 79, 2.0), (14, 76, 1.8)], False),
        (3.50, 1.00, 26, C_DM9,   [(0, 74, 2.5), (3, 76, 1.8), (6, 79, 2.2), (10, 76, 1.6)], False),  # b4.25-4.50 1-beat rest!
        (4.50, 1.00, 33, C_AM9,   [(2, 76, 2.0), (6, 72, 2.0), (8, 74, 2.0), (12, 76, 2.8)], False),  # Solo 386
        (5.50, 0.75, 31, C_G69,   [(0, 79, 2.2), (4, 76, 1.8), (8, 74, 2.5)], False),
        (6.25, 1.00, 29, C_FMAJ9, [(0, 76, 2.0), (3, 79, 1.8), (6, 81, 2.2), (10, 84, 2.0), (14, 81, 1.8)], True),
        (7.25, 0.75, 31, C_G69,   [(0, 79, 2.0), (4, 81, 1.8), (8, 83, 2.8)], True),
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, lead_pts, is_3up) in enumerate(act1_blocks):
        n_steps = int(round(dur_b * 16))
        ch_dur = (dur_b - (0.25 if b0 == 3.50 else 0.0)) * 3.5 * BEAT_V18
        pad = synth_snes_string_pad(ch_m[:4], ch_dur, bright=0.72 if is_3up else 0.58)
        mix_add(chord_bus, pad, b18_idx(b0), 0.36 if is_3up else 0.30, 0.36 if is_3up else 0.30)
        hp = synth_snes_crystal_harp(ch_m, min(2.4, dur_b * 3.0) * BEAT_V18, strum_s=0.022, bright=0.88)
        mix_add(chord_bus, hp, b18_idx(b0), 0.56, 0.56)
        mix_add(echo_send, hp, b18_idx(b0), 0.28, 0.28)
        # Sparkling fast chip-arp chord accent on beat 2.5!
        if dur_b >= 1.0 and b0 != 3.50:
            arp = synth_snes_arp_chord(ch_m[1:4] + [ch_m[0] + 12], 1.1 * BEAT_V18, step_s=0.042, duty=0.25, pan=0.28 if blk_i % 2 == 0 else -0.28)
            mix_add(chord_bus, arp, q_idx(b0, 6), 0.38, 0.38)
            mix_add(echo_send, arp, q_idx(b0, 6), 0.24, 0.24)

        for s16, m_n, d_st in lead_pts:
            if b0 + s16 / 16.0 >= 4.25 and b0 == 3.50:
                continue
            ld = synth_snes_chip_lead(m_n, d_st * STEP16_V18, duty=0.25, pan=-0.16 if (s16 % 4 == 0) else 0.16, bright=0.90)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44 if is_3up else 0.38, 0.44 if is_3up else 0.38)
            mix_add(echo_send, ld, idx, 0.30, 0.30)

        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if 4.25 <= abs_b < 4.50:
                continue
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8) or (is_3up and loc == 14):
                if not (abs_b == 4.50):
                    gk = 0.74 if loc in (0, 8) else 0.52
                    mix_add(kick_bus, kick, idx, gk, gk)
                    kick_hits.append((idx, gk * 0.88))
            if loc in (4, 12):
                mix_add(drums, snare, idx, 0.64 if (blk_i == 0 or is_3up) else 0.56, 0.64 if (blk_i == 0 or is_3up) else 0.56)
                mix_add(echo_send, snare, idx, 0.14, 0.14)
            if loc in (2, 10):
                gl, gr = pan_gains(0.28 if loc == 2 else -0.28)
                mix_add(drums, hat_o if (blk_i == 0 or is_3up) else hat_c, idx, 0.30 * gl, 0.30 * gr)
            elif loc % 2 == 0 or (is_3up and loc in (7, 15)):
                gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                mix_add(drums, hat_c, idx, (0.32 if loc % 4 == 2 else 0.22) * gl, (0.32 if loc % 4 == 2 else 0.22) * gr)

            if loc in (0, 3, 6, 8, 11, 14):
                if not (abs_b == 4.50):
                    m_note = r_m + (12 if loc in (3, 14) else 0)
                    d_st = 2.0 if loc in (0, 8) else 1.25
                    bn = synth_snes_bass(m_note, d_st * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.74, slap=1.05)
                    mix_add(bass_bus, bn, idx, 0.80, 0.80)

    # ------------------------------------------------------------------
    # 3. ACT II (b8.00-18.00 = 10.00 bars):
    #    - II-A (b8.00-13.50): Mega Man X / DKC Tech-Chiptune Pocket (fast chip-arps + tight 16-bit lead!)
    #    - II-B (b13.50-18.00): Super Mario World / EarthBound Joyful Lift (crystal harp + bouncy melody + clave!)
    # ------------------------------------------------------------------
    act2a_blocks = [
        (8.00,  1.00, 26, C_DM9,   [(0, 74, 1.6), (3, 77, 1.5), (6, 81, 2.0), (10, 79, 1.5), (12, 77, 1.5), (14, 74, 1.4)]),
        (9.00,  1.00, 31, C_G69,   [(0, 74, 1.6), (3, 79, 1.5), (6, 83, 2.0), (10, 81, 1.5), (12, 79, 1.5), (14, 74, 1.4)]),
        (10.00, 1.00, 24, C_CMAJ9, [(0, 76, 1.6), (3, 79, 1.5), (6, 83, 2.0), (10, 86, 1.5), (12, 83, 1.5), (14, 79, 1.4)]),
        (11.00, 1.00, 33, C_AM9,   [(0, 76, 1.6), (3, 81, 1.5), (6, 84, 2.0), (10, 83, 1.5), (12, 79, 1.5), (14, 76, 1.4)]),
        (12.00, 1.00, 26, C_DM9,   [(0, 74, 1.6), (3, 77, 1.5), (6, 81, 2.0), (10, 79, 1.5), (12, 81, 1.5), (14, 77, 1.4)]),
        (13.00, 0.50, 31, C_G69,   [(0, 79, 1.8), (3, 81, 1.5), (6, 83, 1.8)]),
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, ld_pat) in enumerate(act2a_blocks):
        n_steps = int(round(dur_b * 16))
        pad = synth_snes_string_pad(ch_m[:4], dur_b * 3.2 * BEAT_V18, bright=0.64)
        mix_add(chord_bus, pad, b18_idx(b0), 0.30, 0.30)
        # Signature rapid 16-bit chip-arp chord stabs on beats 1 & 3!
        for s_arp in (0, 8):
            if s_arp >= n_steps:
                continue
            arp = synth_snes_arp_chord(ch_m[:4], 1.45 * BEAT_V18, step_s=0.044, duty=0.125, pan=-0.34 if s_arp == 0 else 0.34, bright=0.84)
            mix_add(chord_bus, arp, q_idx(b0, s_arp), 0.42, 0.42)
            mix_add(echo_send, arp, q_idx(b0, s_arp), 0.24, 0.24)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i % 2 == 1 and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.54
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.90))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.64, 0.64)
                mix_add(echo_send, snare, idx, 0.14, 0.14)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.30 if s16 == 2 else -0.30)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            elif s16 % 2 == 0 or s16 in (3, 11, 15):
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, (0.28 if s16 % 2 == 0 else 0.18) * gl, (0.28 if s16 % 2 == 0 else 0.18) * gr)
        if blk_i == 5:
            # Crisp 2-tap SNES snare/rim pickup launching Act II-B Mixer @ b13.50!
            mix_add(drums, rim, q_idx(b0, 6), 0.44, 0.44)
            mix_add(drums, snare, q_idx(b0, 7), 0.54, 0.54)

        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.90), (3, 12, 1.1, 0.80), (6, 0, 1.6, 0.82), (8, 0, 2.0, 0.88), (11, 12, 1.0, 0.78), (14, 0, 1.3, 0.80)]:
            if s16 >= n_steps:
                continue
            bn = synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.12)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.82, 0.82)

        for p_i, (s16, m_p, d_st) in enumerate(ld_pat):
            if s16 >= n_steps:
                continue
            pan = -0.32 if (p_i % 2 == 0) else 0.32
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.25, pan=pan, bright=0.88)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44, 0.44)
            mix_add(echo_send, ld, idx, 0.32, 0.32)

    # ACT II-B (b13.50-18.00): Bright Super Mario World / Chrono Trigger harmonic pivot!
    act2b_blocks = [
        (13.50, 1.00, 29, C_FMAJ9, [(0, 81, 2.2), (4, 79, 1.6), (6, 76, 1.8), (10, 79, 1.8), (14, 81, 1.6)]),
        (14.50, 1.00, 31, C_G69,   [(0, 83, 2.2), (4, 81, 1.6), (6, 79, 1.8), (10, 81, 1.8), (14, 83, 1.6)]),
        (15.50, 1.00, 28, C_EM9,   [(0, 83, 2.0), (4, 86, 1.8), (8, 83, 2.0), (12, 81, 1.8), (14, 79, 1.6)]),
        (16.50, 1.00, 33, C_AM9,   [(0, 81, 2.4), (4, 79, 1.6), (6, 76, 1.8), (10, 79, 1.8), (14, 81, 1.6)]),
        (17.50, 0.50, 33, C_AM9,   [(0, 84, 2.6)]),  # Resolves on VERIFIED 72/72! -> clean breath b17.75-18.00!
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, ld_pat) in enumerate(act2b_blocks):
        n_steps = int(round(dur_b * 16))
        is_tail = blk_i == 4

        pad = synth_snes_string_pad(ch_m[:4], (1.0 if is_tail else 3.4) * BEAT_V18, bright=0.78)
        mix_add(chord_bus, pad, b18_idx(b0), 0.34, 0.34)
        hp_pts = [(0, 1.2, 0.64)] if is_tail else [(0, 1.6, 0.64), (6, 1.2, 0.50), (10, 1.4, 0.54)]
        for c_i, (s16_c, d_b, g_c) in enumerate(hp_pts):
            voicing = ch_m if c_i == 0 else (ch_m[1:] + [ch_m[0] + 12])
            hp = synth_snes_crystal_harp(voicing, d_b * BEAT_V18, strum_s=0.018, bright=0.92)
            idx_c = q_idx(b0, s16_c)
            mix_add(chord_bus, hp, idx_c, g_c, g_c)
            mix_add(echo_send, hp, idx_c, 0.28, 0.28)

        for s16 in range(n_steps):
            if b0 + s16 / 16.0 >= 17.75:
                continue
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i in (1, 3) and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.92))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.68, 0.68)
                mix_add(echo_send, snare, idx, 0.16, 0.16)
            if s16 in (3, 6, 11, 14):
                clv = clave_hi if s16 in (3, 11) else clave_lo
                mix_add(drums, clv, idx, 0.34, 0.34)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.30 if s16 == 2 else -0.30)
                mix_add(drums, hat_o, idx, 0.32 * gl, 0.32 * gr)
            elif s16 % 2 == 0 or s16 in (7, 15):
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, 0.28 * gl, 0.28 * gr)

        b2_pat = [(0, 0, 1.8, 0.90)] if is_tail else [
            (0, 0, 2.0, 0.92), (3, 12, 1.1, 0.82), (6, 7, 1.3, 0.80),
            (8, 0, 2.0, 0.90), (11, 12, 1.0, 0.80), (14, 0, 1.3, 0.84),
        ]
        for s16, semi, d_st, acc in b2_pat:
            if b0 + s16 / 16.0 >= 17.75:
                continue
            bn = synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.22)
            mix_add(bass_bus, bn, q_idx(b0, s16), 0.84, 0.84)

        for p_i, (s16, m_p, d_st) in enumerate(ld_pat):
            if b0 + s16 / 16.0 >= 17.75:
                continue
            pan = -0.26 if (p_i % 2 == 0) else 0.26
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.50 if p_i % 2 == 1 else 0.25, pan=pan, bright=0.92)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44, 0.44)
            mix_add(echo_send, ld, idx, 0.32, 0.32)

    # ------------------------------------------------------------------
    # 4. ACT III (b22.00-28.00): Charming 8-bit/Pocket-Chiptune Groove for Dreamcast VMU!
    # ------------------------------------------------------------------
    act3_bars = [
        (22.00 + sh, 1.00, 33, C_AM9),
        (23.00 + sh, 1.00, 33, C_AM9),
        (24.00 + sh, 1.25, 31, C_G69),
        (25.25 + sh, 0.60, 29, C_FMAJ9),
        (26.75 + sh, 1.25, 33, C_AM9),  # 3-VMU Bench Trio
    ]
    for a3_i, (b0, dur_b, r_m, ch_m) in enumerate(act3_bars):
        n_steps = int(round(dur_b * 16))
        is_trio = a3_i == 4

        hp = synth_snes_crystal_harp(ch_m[:4], dur_b * 2.8 * BEAT_V18, strum_s=0.024, bright=0.84 if is_trio else 0.76)
        mix_add(chord_bus, hp, b18_idx(b0), 0.58 if is_trio else 0.50, 0.58 if is_trio else 0.50)
        mix_add(echo_send, hp, b18_idx(b0), 0.24, 0.24)

        arp_a3 = synth_snes_arp_chord(ch_m[:4], min(2.4, dur_b * 3.0) * BEAT_V18, step_s=0.055, duty=0.50, pan=-0.24 if a3_i % 2 == 0 else 0.24, bright=0.72)
        mix_add(chord_bus, arp_a3, b18_idx(b0), 0.34 if is_trio else 0.26, 0.34 if is_trio else 0.26)
        mix_add(echo_send, arp_a3, b18_idx(b0), 0.20, 0.20)

        if is_trio:
            hp2 = synth_snes_crystal_harp(C_G69[:4], 1.8 * BEAT_V18, strum_s=0.020, bright=0.88)
            mix_add(chord_bus, hp2, q_idx(b0, 10), 0.54, 0.54)
            mix_add(echo_send, hp2, q_idx(b0, 10), 0.24, 0.24)
            for s16_l, m_l in [(0, 76), (4, 79), (8, 81), (10, 79), (14, 74), (18, 79)]:
                if s16_l < n_steps:
                    p8 = synth_8bit_pocket_pulse(m_l, 1.6 * STEP16_V18, duty=0.25, pan=0.22 if s16_l % 4 == 0 else -0.22)
                    mix_add(lead_bus, p8, q_idx(b0, s16_l), 0.36, 0.36)
                    mix_add(echo_send, p8, q_idx(b0, s16_l), 0.22, 0.22)
        elif dur_b >= 1.0:
            for s16_l, m_l in [(4, ch_m[2] + 12), (10, ch_m[3] + 12), (14, ch_m[1] + 12)]:
                if s16_l < n_steps:
                    p8 = synth_8bit_pocket_pulse(m_l, 1.4 * STEP16_V18, duty=0.50, pan=-0.22 if s16_l == 10 else 0.22)
                    mix_add(lead_bus, p8, q_idx(b0, s16_l), 0.26, 0.26)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 8) or (is_trio and loc == 6):
                gk = 0.66 if is_trio else 0.56
                if loc == 6:
                    gk = 0.48
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, 0.56 if is_trio else 0.42))
            if loc in (2, 6, 10, 14):
                wk = wood_hi if loc in (2, 10) else wood_lo
                mix_add(drums, wk, idx, 0.44 if is_trio else 0.40, 0.44 if is_trio else 0.40)
            if is_trio:
                if loc in (4, 12):
                    mix_add(drums, snare, idx, 0.58, 0.58)
                    mix_add(echo_send, snare, idx, 0.14, 0.14)
                if loc % 2 == 0:
                    gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                    mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
            elif loc in (2, 10):
                gl, gr = pan_gains(-0.22 if loc == 2 else 0.22)
                mix_add(drums, hat_c, idx, 0.16 * gl, 0.16 * gr)
            if loc in (0, 3, 6, 8, 12):
                if is_trio:
                    bn = synth_snes_bass(r_m + (12 if loc == 3 else 0), 1.6 * STEP16_V18, accent=0.84, slap=1.05)
                    mix_add(bass_bus, bn, idx, 0.80, 0.80)
                else:
                    sp = synth_po_sub_pulse(r_m, dur_s=1.5 * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.72, phone_warm=True)
                    mix_add(bass_bus, sp, idx, 0.78, 0.78)

    # ------------------------------------------------------------------
    # 5. ACT IV (b28.00-33.75):
    #    - Specimen Tube (b28.00-29.50): Super Metroid Underwater SPC700 Atmosphere!
    #    - Destructible Boss (b29.50-31.50): Full Heroic SNES Boss Battle Theme!
    #    - Outro (b31.50-33.75): Warm SNES "Stage Clear / Ending" Crystal Harp Resolution!
    # ------------------------------------------------------------------
    pad_t1 = synth_snes_string_pad(C_AM9, 3.8 * BEAT_V18, bright=0.68)
    mix_add(chord_bus, pad_t1, b18_idx(28.00 + sh), 0.44, 0.44)
    hp_t1 = synth_snes_crystal_harp([57, 64, 67, 71, 76], 3.6 * BEAT_V18, strum_s=0.036, bright=0.90)
    mix_add(chord_bus, hp_t1, b18_idx(28.00 + sh), 0.60, 0.60)
    mix_add(echo_send, hp_t1, b18_idx(28.00 + sh), 0.38, 0.38)
    pad_t2 = synth_snes_string_pad(C_G69, 1.85 * BEAT_V18, bright=0.76)
    mix_add(chord_bus, pad_t2, b18_idx(29.00 + sh), 0.46, 0.46)
    hp_t2 = synth_snes_crystal_harp([55, 62, 64, 69, 74], 1.80 * BEAT_V18, strum_s=0.030, bright=0.90)
    mix_add(chord_bus, hp_t2, b18_idx(29.00 + sh), 0.56, 0.56)
    mix_add(echo_send, hp_t2, b18_idx(29.00 + sh), 0.34, 0.34)

    for s16 in range(24):
        idx = q_idx(28.00 + sh, s16)
        loc = s16 % 16
        if s16 in (0, 10, 16, 22):
            gk = 0.76 if s16 in (0, 16) else 0.54
            mix_add(kick_bus, kick, idx, gk, gk)
            kick_hits.append((idx, gk * 0.85))
        if loc in (4, 12):
            mix_add(drums, rim, idx, 0.62, 0.62)
            mix_add(echo_send, rim, idx, 0.22, 0.22)
        if s16 in (2, 6, 10, 14, 18, 22):
            gl, gr = pan_gains(-0.24 if (s16 // 2) % 2 == 0 else 0.24)
            mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
        elif s16 == 20:
            mix_add(drums, hat_o, idx, 0.28, 0.28)
        cur_r = 31 if s16 >= 16 else 33
        if s16 in (0, 6, 10, 16, 22):
            d_st = 2.8 if s16 in (0, 16) else 1.8
            bn = synth_snes_bass(cur_r, d_st * STEP16_V18, accent=0.84, slap=0.95)
            mix_add(bass_bus, bn, idx, 0.80, 0.80)

    # Eerie echoing Metroid-style crystal pings over Specimen Tube
    for p_i, (s16, m_p) in enumerate([(0, 76), (6, 79), (12, 83), (18, 81), (22, 79)]):
        ld = synth_snes_chip_lead(m_p, 2.2 * STEP16_V18, duty=0.50, pan=-0.34 if p_i % 2 == 0 else 0.34, bright=0.82)
        idx = q_idx(28.00 + sh, s16)
        mix_add(lead_bus, ld, idx, 0.38, 0.38)
        mix_add(echo_send, ld, idx, 0.40, 0.40)

    # DESTRUCTIBLE 3D SPLAT BOSS (2.00 bars): Full Heroic SNES Boss Battle Lift!
    boss_blocks = [
        (29.50 + sh, 1.00, 29, C_FMAJ9, [(0, 81, 2.2), (3, 84, 1.5), (6, 88, 2.5), (10, 84, 1.5), (12, 81, 1.8), (14, 79, 1.6)]),
        (30.50 + sh, 1.00, 28, C_EM9,   [(0, 79, 2.2), (3, 83, 1.5), (6, 86, 2.5), (10, 83, 1.5), (12, 86, 1.8), (14, 88, 2.0)]),
    ]
    for b_i, (b0, dur_b, r_m, ch_m, b_leads) in enumerate(boss_blocks):
        n_steps = int(round(dur_b * 16))
        pad = synth_snes_string_pad(ch_m, 3.6 * BEAT_V18, bright=0.94)
        mix_add(chord_bus, pad, b18_idx(b0), 0.46, 0.46)
        for s_arp in (0, 6, 12):
            arp = synth_snes_arp_chord(ch_m, 1.3 * BEAT_V18, step_s=0.038, duty=0.25, pan=-0.36 if s_arp == 0 else 0.36, bright=0.94)
            mix_add(chord_bus, arp, q_idx(b0, s_arp), 0.44, 0.44)
            mix_add(echo_send, arp, q_idx(b0, s_arp), 0.24, 0.24)

        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8, 14):
                gk = 0.78 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.96))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.72, 0.72)
                mix_add(echo_send, snare, idx, 0.18, 0.18)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                mix_add(drums, hat_o, idx, 0.36 * gl, 0.36 * gr)
            else:
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, (0.32 if s16 % 2 == 0 else 0.20) * gl, (0.32 if s16 % 2 == 0 else 0.20) * gr)

            if s16 in (0, 2, 3, 6, 8, 10, 11, 14, 15):
                if s16 in (3, 11):
                    semi, d_st, acc = 12, 1.15, 0.92
                elif s16 == 15:
                    semi, d_st, acc = (2 if b_i == 0 else 1), 0.90, 0.84
                else:
                    semi, d_st, acc = 0, (1.8 if s16 in (0, 8) else 1.1), (0.95 if s16 in (0, 8) else 0.80)
                bn = synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.30)
                mix_add(bass_bus, bn, idx, 0.86, 0.86)

        for p_i, (s16, m_p, d_st) in enumerate(b_leads):
            pan = -0.22 if (p_i % 2 == 0) else 0.22
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.25, vib_hz=6.0, vib_depth=0.008, pan=pan, bright=0.96)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.54, 0.54)
            mix_add(echo_send, ld, idx, 0.36, 0.36)

    # OUTRO (4.80 s): Warm SNES Stage-Clear / Ending Resolution!
    for idx_o, (b_o, r_o, ch_o) in enumerate([(31.50 + sh, 29, C_FMAJ9), (31.75 + sh, 31, C_G69)]):
        pad_o = synth_snes_string_pad(ch_o, 1.15 * BEAT_V18, bright=0.80)
        mix_add(chord_bus, pad_o, b18_idx(b_o), 0.42, 0.42)
        hp_o = synth_snes_crystal_harp(ch_o, 1.25 * BEAT_V18, strum_s=0.020, bright=0.92)
        mix_add(chord_bus, hp_o, b18_idx(b_o), 0.62, 0.62)
        mix_add(echo_send, hp_o, b18_idx(b_o), 0.30, 0.30)
        mix_add(bass_bus, synth_snes_bass(r_o, 1.8 * STEP16_V18, accent=0.82, slap=1.0), b18_idx(b_o), 0.78, 0.78)
    mix_add(kick_bus, kick, b18_idx(31.50 + sh), 0.68, 0.68)
    mix_add(drums, hat_c, b18_idx(31.625 + sh), 0.26, 0.22)
    mix_add(drums, snare, b18_idx(31.75 + sh), 0.54, 0.54)
    mix_add(drums, hat_c, b18_idx(31.875 + sh), 0.20, 0.24)

    hp_fin = synth_snes_crystal_harp([57, 64, 67, 71, 76, 81], 5.2 * BEAT_V18, strum_s=0.042, bright=0.88)
    pad_fin = synth_snes_string_pad([45, 57, 60, 64, 71], 4.6 * BEAT_V18, bright=0.52)
    mix_add(chord_bus, hp_fin, b18_idx(32.00 + sh), 0.78, 0.78)
    mix_add(echo_send, hp_fin, b18_idx(32.00 + sh), 0.42, 0.42)
    mix_add(chord_bus, pad_fin, b18_idx(32.00 + sh), 0.42, 0.42)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=4.0 * BEAT_V18, accent=0.48, phone_warm=True), b18_idx(32.00 + sh), 0.50, 0.50)

    # ------------------------------------------------------------------
    # 6. PHYSICAL HARDWARE FOLEY ONLY
    # ------------------------------------------------------------------
    print(f"[audio_engine {ver_tag}] Step 3/5: Spotting physical hardware foley...")
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(1.25), 0.24, 0.24)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), b18_idx(4.50), 0.48, 0.48)
    t0_386 = 4.50 * BAR_V18
    for step_i in range(8):
        ts_hdd = (t0_386 + 0.40) + step_i * (2.15 / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=18386 + step_i), sec_to_idx(ts_hdd), 0.20, 0.20)
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(18.00), 0.60, 0.60)
    vmu_pr = sec_to_idx(0.025)
    if skip_ram_card:
        # Clean VMU cartridge snap directly into Smoke VMU @ b20.75 (no PowerPoint RAM card!)
        mix_add(foley_bus, sfx_vmu_swap(seed=1824), b18_idx(20.75) - vmu_pr, 0.44, 0.44)
    else:
        mix_add(foley_bus, sfx_ram_dry_clicks_v18(), b18_idx(20.75), 0.88, 0.88)
    mix_add(foley_bus, sfx_vmu_swap(seed=1825), b18_idx(24.00 + sh) - vmu_pr, 0.36, 0.36)
    mix_add(foley_bus, sfx_vmu_swap(seed=1826), b18_idx(25.25 + sh) - vmu_pr, 0.36, 0.36)

    # ------------------------------------------------------------------
    # 7. DIEGETIC REAL SILICON STREAMS (5.87s SNES SPC700 + Real LC8670 VMU!)
    # ------------------------------------------------------------------
    print(f"[audio_engine {ver_tag}] Step 4/5: Splicing 5.87s unedited SNES SPC700 & real LC8670 VMU streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = b18_idx(20.75) - b18_idx(18.00)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.23 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.024 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, b18_idx(18.00), 1.0, 1.0)

    _, vmu_cold = read_wav_stereo(vmu_paths["vmu_eli5_cold"])
    mix_add(diegetic_bus, vmu_cold, b18_idx(1.25), 0.66, 0.66)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, b18_idx(22.00 + sh), 0.66, 0.66)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, b18_idx(24.00 + sh), 0.59, 0.59)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, b18_idx(25.25 + sh), 0.56, 0.56)
    mix_add(room_send, vmu_bb, b18_idx(25.25 + sh), 0.10, 0.10)

    # ------------------------------------------------------------------
    # 8. S-DSP STEREO ECHO + MIX + SURGICAL GATES + LINEAR EBU R128 MASTER
    # ------------------------------------------------------------------
    print("[audio_engine v24] Step 5/5: S-DSP stereo echo, surgical gates & linear EBU R128 master (-14 LUFS)...")
    sc_env = np.ones(N, dtype=np.float64)
    sc_len = int(0.130 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.042)
    duck_shape[: int(0.003 * SR)] = np.linspace(1.0, 0.0, int(0.003 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.28 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_bus = kick_bus + drums * 1.00
    bass_sc = bass_bus * sc_env[:, None]
    chord_sc = peaking_eq(chord_bus * (0.58 + 0.42 * sc_env[:, None]), 320.0, -1.0, q=1.0)
    # Signature SNES S-DSP warm lowpassed stereo echo (3/16 dotted eighth ping-pong, warm 3.8 kHz FIR rolloff!)
    snes_echo = apply_pingpong_delay(echo_send, delay_s=3.0 * STEP16_V18, feedback=0.34, taps=5) * 0.30
    snes_echo = np.stack([butter_filter(snes_echo[:, 0], "low", 3800.0, order=2),
                          butter_filter(snes_echo[:, 1], "low", 3800.0, order=2)], axis=1)
    room_ret = apply_plate_reverb(room_send + echo_send * 0.18, rt60=0.45, predelay_ms=10.0) * 0.14

    main_dry = drum_bus + bass_sc * 0.94 + chord_sc * 1.02 + lead_bus * 1.05
    main_wet = snes_echo + room_ret

    gate_dry = np.ones(N, dtype=np.float64)
    gate_wet = np.ones(N, dtype=np.float64)

    # Gate A: 5.87s Raw SNES SPC700 Music (b18.00-20.75) [+ 2.67s 512 B card in v24 only]
    g_a0 = b18_idx(18.00) + int(0.028 * SR)
    g_a1 = b18_idx(22.00 + sh)
    fd_d = int(0.018 * SR)
    fd_w = int(0.075 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.4
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: Clean 1.92 s NAKED 1-BIT BYTEBEAT SOLO
    g_s0 = b18_idx(25.85 + sh)
    g_s1 = b18_idx(26.75 + sh)
    fs = int(0.016 * SR)
    for g in (gate_dry, gate_wet):
        g[g_s0 : g_s0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_s0 + fs : g_s1 - fs] = 0.0
        g[g_s1 - fs : g_s1] = np.linspace(0.0, 1.0, fs)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    lo = butter_filter(mix, "low", 120.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)

    mix = butter_filter(mix, "high", 28.0, order=2)
    mix = butter_filter(mix, "low", 14800.0, order=2)  # Classic warm 16-bit console top end, zero AAC harshness
    mix = np.tanh(mix * 0.76) / math.tanh(0.76)

    end_f = int(0.65 * SR)
    mix[-end_f:] *= (np.linspace(1.0, 0.0, end_f) ** 1.6)[:, None]

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tp_ceil = -2.4
    with tempfile.TemporaryDirectory(prefix="anach_master_v24_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)

        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{total_s:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != N:
        fixed = np.zeros((N, 2), dtype=np.float64)
        n_copy = min(N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine {ver_tag}] Wrote {out_wav} ({N} samples = {N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


def render_soundtrack_v27(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v24(out_wav or (OUT_DIR / "soundtrack_v27.wav"), skip_ram_card=True)


def render_soundtrack_v29(out_wav: Path | None = None, v30_extended: bool = False, v31_extended: bool = False) -> Path:
    """Compose & master v29 (38.50b), v30 (41.50b), or v31 (44.75b = 95.467s) SNES SPC700 chiptune score."""
    if v31_extended:
        v30_extended = True
    ver_tag = "v31" if v31_extended else ("v30" if v30_extended else "v29")
    if out_wav is None:
        out_wav = OUT_DIR / f"soundtrack_{ver_tag}.wav"

    co_ext = 1.50 if v30_extended else 0.0
    ex_ext = 3.00 if v31_extended else (1.50 if v30_extended else 0.0)   # 3DGS Exp: 3.5b -> 5.0b -> 6.5b
    s_386_ext = 0.75 if v31_extended else 0.0                            # Solo 386: 2.5b -> 3.25b
    s_3up_ext = 1.00 if v31_extended else 0.0                            # 3-Up SNES: 1.75b -> 2.75b
    s_a1 = co_ext + ex_ext                                               # shift into Solo 386
    s_post = s_a1 + s_386_ext + s_3up_ext                                # shift into Act II onward (+6.25b in v31!)
    total_bars = 38.50 + s_post
    total_s = total_bars * BAR_V18
    N = int(round(total_s * SR))

    print(f"[audio_engine {ver_tag}] Step 1/5: Loading v19 ELI5 ticks & v18 VMU diegetic assets...")
    vmu_paths = generate_vmu_assets_v19()

    print(f"[audio_engine {ver_tag}] Step 2/5: Composing {total_bars:.2f}-bar ({total_s:.3f}s) @ 112.5 BPM SNES SPC700 chiptune score...")
    drums = np.zeros((N, 2), dtype=np.float64)
    kick_bus = np.zeros((N, 2), dtype=np.float64)
    bass_bus = np.zeros((N, 2), dtype=np.float64)
    chord_bus = np.zeros((N, 2), dtype=np.float64)
    lead_bus = np.zeros((N, 2), dtype=np.float64)
    echo_send = np.zeros((N, 2), dtype=np.float64)
    room_send = np.zeros((N, 2), dtype=np.float64)
    foley_bus = np.zeros((N, 2), dtype=np.float64)
    diegetic_bus = np.zeros((N, 2), dtype=np.float64)

    kick = synth_snes_kick()
    snare = synth_snes_snare(seed=2402)
    rim = synth_dry_rim_snare("rim", seed=2404)
    hat_c = synth_snes_hat(False, seed=2405)
    hat_o = synth_snes_hat(True, seed=2406)
    wood_hi = synth_po_wood_clock(860.0, pan=0.26, seed=2407)
    wood_lo = synth_po_wood_clock(660.0, pan=-0.26, seed=2408)
    clave_hi = synth_dry_clave(1320.0, pan=0.34, seed=2409)
    clave_lo = synth_dry_clave(980.0, pan=-0.34, seed=2410)

    kick_hits: list[tuple[int, float]] = []

    def q_idx(bar_f: float, s16: int = 0, swing: bool = False) -> int:
        t_s = bar_f * BAR_V18 + s16 * STEP16_V18
        if swing and (s16 % 2 == 1):
            t_s += 0.025 * STEP16_V18
        return int(round(t_s * SR))

    C_AM9 = [57, 60, 64, 67, 71]
    C_G69 = [55, 59, 62, 64, 69]
    C_FMAJ9 = [53, 57, 60, 64, 67]
    C_DM9 = [50, 53, 57, 60, 64]
    C_EM9 = [52, 55, 59, 62, 67]
    C_CMAJ9 = [48, 52, 55, 59, 62]

    # 1. COLD OPEN (b0.00..2.50 in v29 | b0.00..4.00 in v30)
    open_blocks = [(0.00, 1.25, 33, C_AM9)] if not v30_extended else [
        (0.00, 1.25, 33, C_AM9),    # Vision Pro -> Mario FX:LIGHT
        (1.25, 0.75, 31, C_G69),    # Mario FX:LIGHT -> FX:SLICE
        (2.00, 0.75, 29, C_FMAJ9),  # Mario FX:SLICE -> Mario->Link FX:MORPH!
    ]
    for ob_i, (ob0, odur, or_m, och_m) in enumerate(open_blocks):
        hp_o = synth_snes_crystal_harp([och_m[0], och_m[2], och_m[3], och_m[4], och_m[0] + 19], odur * 3.5 * BEAT_V18, strum_s=0.030, bright=0.90)
        mix_add(chord_bus, hp_o, b18_idx(ob0), 0.70, 0.70)
        mix_add(echo_send, hp_o, b18_idx(ob0), 0.36, 0.36)
        mix_add(chord_bus, synth_snes_string_pad(och_m[:4], odur * 3.4 * BEAT_V18, bright=0.64), b18_idx(ob0), 0.34, 0.34)
        o_steps = int(round(odur * 16))
        o_mel = [(0, 76, 2.5), (4, 79, 2.0), (8, 76, 1.8), (12, 71, 2.5), (16, 72, 3.0)] if ob_i == 0 else (
            [(0, 79, 2.2), (4, 83, 1.8), (8, 81, 2.4)] if ob_i == 1 else [(0, 81, 2.2), (4, 84, 1.8), (8, 81, 2.6)]
        )
        for s16, m_n, d_st in o_mel:
            if s16 >= o_steps:
                continue
            ld = synth_snes_chip_lead(m_n, d_st * STEP16_V18, duty=0.25, pan=-0.14 if s16 % 8 == 0 else 0.14, bright=0.88)
            idx = q_idx(ob0, s16)
            mix_add(lead_bus, ld, idx, 0.42, 0.42)
            mix_add(echo_send, ld, idx, 0.34, 0.34)
        for s16 in range(o_steps):
            idx = q_idx(ob0, s16)
            loc = s16 % 16
            if loc in (0, 8):
                mix_add(kick_bus, kick, idx, 0.64, 0.64)
                kick_hits.append((idx, 0.55))
            if loc in (4, 12):
                mix_add(drums, snare, idx, 0.50, 0.50)
                mix_add(echo_send, snare, idx, 0.14, 0.14)
            if loc in (2, 6, 10, 14):
                gl, gr = pan_gains(-0.24 if (loc // 2) % 2 == 0 else 0.24)
                mix_add(drums, hat_c, idx, 0.28 * gl, 0.28 * gr)
            if loc in (0, 6, 10):
                mix_add(bass_bus, synth_snes_bass(or_m, 2.0 * STEP16_V18, accent=0.78, slap=0.90), idx, 0.72, 0.72)

    b_vmu_co = 1.25 + co_ext
    hp_eli = synth_snes_crystal_harp(C_FMAJ9[:4], 4.0 * BEAT_V18, strum_s=0.036, bright=0.78)
    mix_add(chord_bus, hp_eli, b18_idx(b_vmu_co), 0.62, 0.62)
    mix_add(echo_send, hp_eli, b18_idx(b_vmu_co), 0.28, 0.28)
    mix_add(chord_bus, synth_snes_string_pad(C_FMAJ9[:4], 4.0 * BEAT_V18, bright=0.45), b18_idx(b_vmu_co), 0.28, 0.28)
    for s16, m_n in [(12, 72), (14, 76), (16, 79)]:
        p8 = synth_8bit_pocket_pulse(m_n, 1.6 * STEP16_V18, duty=0.25, pan=0.18 if s16 == 14 else -0.18)
        mix_add(lead_bus, p8, q_idx(b_vmu_co, s16), 0.30, 0.30)
        mix_add(echo_send, p8, q_idx(b_vmu_co, s16), 0.22, 0.22)
    for b_pos, m_b in [(b_vmu_co, 29), (b_vmu_co + 0.50, 29), (b_vmu_co + 1.00, 31)]:
        mix_add(bass_bus, synth_snes_bass(m_b, 2.2 * STEP16_V18, accent=0.68, slap=0.72), b18_idx(b_pos), 0.64, 0.64)
    mix_add(kick_bus, kick, b18_idx(b_vmu_co), 0.50, 0.50)
    mix_add(kick_bus, kick, b18_idx(b_vmu_co + 0.75), 0.50, 0.50)
    mix_add(drums, wood_lo, b18_idx(b_vmu_co + 0.25), 0.28, 0.28)
    mix_add(drums, wood_hi, b18_idx(b_vmu_co + 1.00), 0.34, 0.34)
    for s16 in [2, 6, 10, 14, 18]:
        gl, gr = pan_gains(-0.20 if (s16 // 2) % 2 == 0 else 0.20)
        mix_add(drums, hat_c, q_idx(b_vmu_co, s16), 0.18 * gl, 0.18 * gr)

    # 2. ACT I: 3DGS Exp (3.5/5.0/6.5b) -> Solo 386 (2.5/3.25b) -> 3-Up SNES (1.75/2.75b)
    b_rest0 = 5.75 + s_a1
    b_386 = 6.00 + s_a1
    act1_blocks = [
        (2.50 + co_ext, 1.00, 33, C_AM9,   [(0, 76, 2.5), (3, 79, 1.8), (6, 81, 2.5), (10, 79, 2.0), (14, 76, 1.8)], False),
        (3.50 + co_ext, 0.75, 31, C_G69,   [(0, 79, 2.2), (4, 76, 1.8), (8, 74, 2.2)], False),
        (4.25 + co_ext, 0.75, 29, C_FMAJ9, [(0, 76, 2.0), (4, 79, 1.8), (8, 81, 2.2)], False),
    ]
    if v30_extended:
        act1_blocks += [
            (5.00 + co_ext, 0.75, 28, C_EM9,   [(0, 79, 2.0), (4, 83, 1.8), (8, 81, 2.2)], False),
            (5.75 + co_ext, 0.75, 33, C_AM9,   [(0, 81, 2.0), (4, 79, 1.8), (8, 76, 2.2)], False),
        ]
    if v31_extended:
        act1_blocks += [
            (6.50 + co_ext, 0.75, 29, C_FMAJ9, [(0, 76, 2.0), (4, 81, 1.8), (8, 79, 2.2)], False),
            (7.25 + co_ext, 0.75, 31, C_G69,   [(0, 79, 2.0), (4, 76, 1.8), (8, 74, 2.2)], False),
        ]
    act1_blocks += [
        (5.00 + s_a1, 1.00, 26, C_DM9,   [(0, 74, 2.5), (3, 76, 1.8), (6, 79, 2.2), (10, 76, 1.6)], False),  # 1-beat rest before Solo 386!
        (6.00 + s_a1, 1.00, 33, C_AM9,   [(2, 76, 2.0), (6, 72, 2.0), (8, 74, 2.0), (12, 76, 2.8)], False),
        (7.00 + s_a1, 0.75, 31, C_G69,   [(0, 79, 2.2), (4, 76, 1.8), (8, 74, 2.2)], False),
        (7.75 + s_a1, 0.75, 28, C_EM9,   [(0, 76, 2.0), (4, 79, 1.8), (8, 83, 2.2)], False),
    ]
    if v31_extended:
        act1_blocks += [
            (8.50 + s_a1, 0.75, 33, C_AM9,   [(0, 76, 2.0), (4, 81, 1.8), (8, 79, 2.2)], False),  # Solo 386 Pt4
            (9.25 + s_a1, 1.00, 29, C_FMAJ9, [(0, 76, 2.0), (3, 79, 1.8), (6, 81, 2.2), (10, 84, 2.0), (14, 81, 1.8)], True),
            (10.25 + s_a1, 1.00, 33, C_AM9,  [(0, 81, 2.0), (3, 84, 1.8), (6, 81, 2.2), (10, 79, 2.0), (14, 76, 1.8)], True),
            (11.25 + s_a1, 0.75, 31, C_G69,  [(0, 79, 2.0), (4, 81, 1.8), (8, 83, 2.8)], True),
        ]
    else:
        act1_blocks += [
            (8.50 + s_a1, 1.00, 29, C_FMAJ9, [(0, 76, 2.0), (3, 79, 1.8), (6, 81, 2.2), (10, 84, 2.0), (14, 81, 1.8)], True),
            (9.50 + s_a1, 0.75, 31, C_G69,   [(0, 79, 2.0), (4, 81, 1.8), (8, 83, 2.8)], True),
        ]
    for blk_i, (b0, dur_b, r_m, ch_m, lead_pts, is_3up) in enumerate(act1_blocks):
        n_steps = int(round(dur_b * 16))
        is_rest_bar = abs(b0 - (5.00 + s_a1)) < 1e-6
        ch_dur = (dur_b - (0.25 if is_rest_bar else 0.0)) * 3.5 * BEAT_V18
        mix_add(chord_bus, synth_snes_string_pad(ch_m[:4], ch_dur, bright=0.72 if is_3up else 0.58), b18_idx(b0), 0.36 if is_3up else 0.30, 0.36 if is_3up else 0.30)
        hp = synth_snes_crystal_harp(ch_m, min(2.4, dur_b * 3.0) * BEAT_V18, strum_s=0.022, bright=0.88)
        mix_add(chord_bus, hp, b18_idx(b0), 0.56, 0.56)
        mix_add(echo_send, hp, b18_idx(b0), 0.28, 0.28)
        if dur_b >= 1.0 and not is_rest_bar:
            arp = synth_snes_arp_chord(ch_m[1:4] + [ch_m[0] + 12], 1.1 * BEAT_V18, step_s=0.042, duty=0.25, pan=0.28 if blk_i % 2 == 0 else -0.28)
            mix_add(chord_bus, arp, q_idx(b0, 6), 0.38, 0.38)
            mix_add(echo_send, arp, q_idx(b0, 6), 0.24, 0.24)
        for s16, m_n, d_st in lead_pts:
            if is_rest_bar and b0 + s16 / 16.0 >= b_rest0:
                continue
            ld = synth_snes_chip_lead(m_n, d_st * STEP16_V18, duty=0.25, pan=-0.16 if (s16 % 4 == 0) else 0.16, bright=0.90)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44 if is_3up else 0.38, 0.44 if is_3up else 0.38)
            mix_add(echo_send, ld, idx, 0.30, 0.30)
        for s16 in range(n_steps):
            abs_b = b0 + s16 / 16.0
            if b_rest0 <= abs_b < b_386:
                continue
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 6, 8) or (is_3up and loc == 14):
                if abs(abs_b - b_386) > 1e-6:
                    gk = 0.74 if loc in (0, 8) else 0.52
                    mix_add(kick_bus, kick, idx, gk, gk)
                    kick_hits.append((idx, gk * 0.88))
            if loc in (4, 12):
                mix_add(drums, snare, idx, 0.64 if (blk_i == 0 or is_3up) else 0.56, 0.64 if (blk_i == 0 or is_3up) else 0.56)
                mix_add(echo_send, snare, idx, 0.14, 0.14)
            if loc in (2, 10):
                gl, gr = pan_gains(0.28 if loc == 2 else -0.28)
                mix_add(drums, hat_o if (blk_i == 0 or is_3up) else hat_c, idx, 0.30 * gl, 0.30 * gr)
            elif loc % 2 == 0 or (is_3up and loc in (7, 15)):
                gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                mix_add(drums, hat_c, idx, (0.32 if loc % 4 == 2 else 0.22) * gl, (0.32 if loc % 4 == 2 else 0.22) * gr)
            if loc in (0, 3, 6, 8, 11, 14):
                if abs(abs_b - b_386) > 1e-6:
                    m_note = r_m + (12 if loc in (3, 14) else 0)
                    d_st = 2.0 if loc in (0, 8) else 1.25
                    mix_add(bass_bus, synth_snes_bass(m_note, d_st * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.74, slap=1.05), idx, 0.80, 0.80)

    # 3. ACT II (shifted by s_post)
    act2a_blocks = [
        (10.25 + s_post, 1.00, 26, C_DM9,   [(0, 74, 1.6), (3, 77, 1.5), (6, 81, 2.0), (10, 79, 1.5), (12, 77, 1.5), (14, 74, 1.4)]),
        (11.25 + s_post, 1.00, 31, C_G69,   [(0, 74, 1.6), (3, 79, 1.5), (6, 83, 2.0), (10, 81, 1.5), (12, 79, 1.5), (14, 74, 1.4)]),
        (12.25 + s_post, 1.00, 24, C_CMAJ9, [(0, 76, 1.6), (3, 79, 1.5), (6, 83, 2.0), (10, 86, 1.5), (12, 83, 1.5), (14, 79, 1.4)]),
        (13.25 + s_post, 1.00, 33, C_AM9,   [(0, 76, 1.6), (3, 81, 1.5), (6, 84, 2.0), (10, 83, 1.5), (12, 79, 1.5), (14, 76, 1.4)]),
        (14.25 + s_post, 1.00, 26, C_DM9,   [(0, 74, 1.6), (3, 77, 1.5), (6, 81, 2.0), (10, 79, 1.5), (12, 81, 1.5), (14, 77, 1.4)]),
        (15.25 + s_post, 1.00, 28, C_EM9,   [(0, 76, 1.6), (3, 79, 1.5), (6, 83, 2.0), (10, 81, 1.5), (12, 79, 1.5), (14, 76, 1.4)]),
        (16.25 + s_post, 0.50, 31, C_G69,   [(0, 79, 1.8), (3, 81, 1.5), (6, 83, 1.8)]),
    ]
    for blk_i, (b0, dur_b, r_m, ch_m, ld_pat) in enumerate(act2a_blocks):
        n_steps = int(round(dur_b * 16))
        mix_add(chord_bus, synth_snes_string_pad(ch_m[:4], dur_b * 3.2 * BEAT_V18, bright=0.64), b18_idx(b0), 0.30, 0.30)
        for s_arp in (0, 8):
            if s_arp >= n_steps:
                continue
            arp = synth_snes_arp_chord(ch_m[:4], 1.45 * BEAT_V18, step_s=0.044, duty=0.125, pan=-0.34 if s_arp == 0 else 0.34, bright=0.84)
            mix_add(chord_bus, arp, q_idx(b0, s_arp), 0.42, 0.42)
            mix_add(echo_send, arp, q_idx(b0, s_arp), 0.24, 0.24)
        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i % 2 == 1 and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.54
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.90))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.64, 0.64)
                mix_add(echo_send, snare, idx, 0.14, 0.14)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.30 if s16 == 2 else -0.30)
                mix_add(drums, hat_o, idx, 0.30 * gl, 0.30 * gr)
            elif s16 % 2 == 0 or s16 in (3, 11, 15):
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, (0.28 if s16 % 2 == 0 else 0.18) * gl, (0.28 if s16 % 2 == 0 else 0.18) * gr)
        if blk_i == 6:
            mix_add(drums, rim, q_idx(b0, 6), 0.44, 0.44)
            mix_add(drums, snare, q_idx(b0, 7), 0.54, 0.54)
        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.90), (3, 12, 1.1, 0.80), (6, 0, 1.6, 0.82), (8, 0, 2.0, 0.88), (11, 12, 1.0, 0.78), (14, 0, 1.3, 0.80)]:
            if s16 >= n_steps:
                continue
            mix_add(bass_bus, synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.12), q_idx(b0, s16), 0.82, 0.82)
        for p_i, (s16, m_p, d_st) in enumerate(ld_pat):
            if s16 >= n_steps:
                continue
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.25, pan=-0.32 if (p_i % 2 == 0) else 0.32, bright=0.88)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44, 0.44)
            mix_add(echo_send, ld, idx, 0.32, 0.32)

    act2b_blocks = [
        (16.75 + s_post, 1.00, 29, C_FMAJ9, [(0, 81, 2.2), (4, 79, 1.6), (6, 76, 1.8), (10, 79, 1.8), (14, 81, 1.6)]),
        (17.75 + s_post, 1.00, 31, C_G69,   [(0, 83, 2.2), (4, 81, 1.6), (6, 79, 1.8), (10, 81, 1.8), (14, 83, 1.6)]),
        (18.75 + s_post, 1.00, 28, C_EM9,   [(0, 83, 2.0), (4, 86, 1.8), (8, 83, 2.0), (12, 81, 1.8), (14, 79, 1.6)]),
        (19.75 + s_post, 1.00, 33, C_AM9,   [(0, 81, 2.4), (4, 79, 1.6), (6, 76, 1.8), (10, 79, 1.8), (14, 81, 1.6)]),
        (20.75 + s_post, 1.00, 33, C_AM9,   [(0, 84, 2.4), (6, 81, 1.8), (10, 84, 1.8)]),
    ]
    b_a2_cut = 21.50 + s_post
    for blk_i, (b0, dur_b, r_m, ch_m, ld_pat) in enumerate(act2b_blocks):
        n_steps = int(round(dur_b * 16))
        is_tail = blk_i == 4
        mix_add(chord_bus, synth_snes_string_pad(ch_m[:4], (2.6 if is_tail else 3.4) * BEAT_V18, bright=0.78), b18_idx(b0), 0.34, 0.34)
        hp_pts = [(0, 1.4, 0.64), (6, 1.2, 0.52)] if is_tail else [(0, 1.6, 0.64), (6, 1.2, 0.50), (10, 1.4, 0.54)]
        for c_i, (s16_c, d_b, g_c) in enumerate(hp_pts):
            voicing = ch_m if c_i == 0 else (ch_m[1:] + [ch_m[0] + 12])
            hp = synth_snes_crystal_harp(voicing, d_b * BEAT_V18, strum_s=0.018, bright=0.92)
            idx_c = q_idx(b0, s16_c)
            mix_add(chord_bus, hp, idx_c, g_c, g_c)
            mix_add(echo_send, hp, idx_c, 0.28, 0.28)
        for s16 in range(n_steps):
            if b0 + s16 / 16.0 >= b_a2_cut:
                continue
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8) or (blk_i in (1, 3) and s16 == 14):
                gk = 0.76 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.92))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.68, 0.68)
                mix_add(echo_send, snare, idx, 0.16, 0.16)
            if s16 in (3, 6, 11, 14):
                mix_add(drums, clave_hi if s16 in (3, 11) else clave_lo, idx, 0.34, 0.34)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.30 if s16 == 2 else -0.30)
                mix_add(drums, hat_o, idx, 0.32 * gl, 0.32 * gr)
            elif s16 % 2 == 0 or s16 in (7, 15):
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, 0.28 * gl, 0.28 * gr)
        for s16, semi, d_st, acc in [(0, 0, 2.0, 0.92), (3, 12, 1.1, 0.82), (6, 7, 1.3, 0.80), (8, 0, 2.0, 0.90), (11, 12, 1.0, 0.80), (14, 0, 1.3, 0.84)]:
            if b0 + s16 / 16.0 >= b_a2_cut:
                continue
            mix_add(bass_bus, synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.22), q_idx(b0, s16), 0.84, 0.84)
        for p_i, (s16, m_p, d_st) in enumerate(ld_pat):
            if b0 + s16 / 16.0 >= b_a2_cut:
                continue
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.50 if p_i % 2 == 1 else 0.25, pan=-0.26 if (p_i % 2 == 0) else 0.26, bright=0.92)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.44, 0.44)
            mix_add(echo_send, ld, idx, 0.32, 0.32)

    # 4. ACT III (shifted by s_post)
    act3_bars = [
        (24.50 + s_post, 1.00, 33, C_AM9),
        (25.50 + s_post, 1.00, 31, C_G69),
        (26.50 + s_post, 1.00, 33, C_AM9),
        (27.50 + s_post, 1.00, 31, C_G69),
        (28.50 + s_post, 1.00, 29, C_FMAJ9),
        (29.50 + s_post, 1.10, 29, C_FMAJ9),
        (31.50 + s_post, 1.25, 33, C_AM9),
    ]
    for a3_i, (b0, dur_b, r_m, ch_m) in enumerate(act3_bars):
        n_steps = int(round(dur_b * 16))
        is_trio = a3_i == 6
        hp = synth_snes_crystal_harp(ch_m[:4], dur_b * 2.8 * BEAT_V18, strum_s=0.024, bright=0.84 if is_trio else 0.76)
        mix_add(chord_bus, hp, b18_idx(b0), 0.58 if is_trio else 0.50, 0.58 if is_trio else 0.50)
        mix_add(echo_send, hp, b18_idx(b0), 0.24, 0.24)
        arp_a3 = synth_snes_arp_chord(ch_m[:4], min(2.4, dur_b * 3.0) * BEAT_V18, step_s=0.055, duty=0.50, pan=-0.24 if a3_i % 2 == 0 else 0.24, bright=0.72)
        mix_add(chord_bus, arp_a3, b18_idx(b0), 0.34 if is_trio else 0.26, 0.34 if is_trio else 0.26)
        mix_add(echo_send, arp_a3, b18_idx(b0), 0.20, 0.20)
        if is_trio:
            hp2 = synth_snes_crystal_harp(C_G69[:4], 1.8 * BEAT_V18, strum_s=0.020, bright=0.88)
            mix_add(chord_bus, hp2, q_idx(b0, 10), 0.54, 0.54)
            mix_add(echo_send, hp2, q_idx(b0, 10), 0.24, 0.24)
            for s16_l, m_l in [(0, 76), (4, 79), (8, 81), (10, 79), (14, 74), (18, 79)]:
                if s16_l < n_steps:
                    p8 = synth_8bit_pocket_pulse(m_l, 1.6 * STEP16_V18, duty=0.25, pan=0.22 if s16_l % 4 == 0 else -0.22)
                    mix_add(lead_bus, p8, q_idx(b0, s16_l), 0.36, 0.36)
                    mix_add(echo_send, p8, q_idx(b0, s16_l), 0.22, 0.22)
        elif dur_b >= 1.0:
            for s16_l, m_l in [(4, ch_m[2] + 12), (10, ch_m[3] + 12), (14, ch_m[1] + 12)]:
                if s16_l < n_steps:
                    p8 = synth_8bit_pocket_pulse(m_l, 1.4 * STEP16_V18, duty=0.50, pan=-0.22 if s16_l == 10 else 0.22)
                    mix_add(lead_bus, p8, q_idx(b0, s16_l), 0.26, 0.26)
        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            loc = s16 % 16
            if loc in (0, 8) or (is_trio and loc == 6):
                gk = 0.66 if is_trio else 0.56
                if loc == 6:
                    gk = 0.48
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, 0.56 if is_trio else 0.42))
            if loc in (2, 6, 10, 14):
                mix_add(drums, wood_hi if loc in (2, 10) else wood_lo, idx, 0.44 if is_trio else 0.40, 0.44 if is_trio else 0.40)
            if is_trio:
                if loc in (4, 12):
                    mix_add(drums, snare, idx, 0.58, 0.58)
                    mix_add(echo_send, snare, idx, 0.14, 0.14)
                if loc % 2 == 0:
                    gl, gr = pan_gains(-0.24 if loc % 4 == 0 else 0.24)
                    mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
            elif loc in (2, 10):
                gl, gr = pan_gains(-0.22 if loc == 2 else 0.22)
                mix_add(drums, hat_c, idx, 0.16 * gl, 0.16 * gr)
            if loc in (0, 3, 6, 8, 12):
                if is_trio:
                    mix_add(bass_bus, synth_snes_bass(r_m + (12 if loc == 3 else 0), 1.6 * STEP16_V18, accent=0.84, slap=1.05), idx, 0.80, 0.80)
                else:
                    mix_add(bass_bus, synth_po_sub_pulse(r_m, dur_s=1.5 * STEP16_V18, accent=0.88 if loc in (0, 8) else 0.72, phone_warm=True), idx, 0.78, 0.78)

    # 5. ACT IV (shifted by s_post)
    mix_add(chord_bus, synth_snes_string_pad(C_AM9, 3.8 * BEAT_V18, bright=0.68), b18_idx(32.75 + s_post), 0.44, 0.44)
    hp_t1 = synth_snes_crystal_harp([57, 64, 67, 71, 76], 3.6 * BEAT_V18, strum_s=0.036, bright=0.90)
    mix_add(chord_bus, hp_t1, b18_idx(32.75 + s_post), 0.60, 0.60)
    mix_add(echo_send, hp_t1, b18_idx(32.75 + s_post), 0.38, 0.38)
    mix_add(chord_bus, synth_snes_string_pad(C_G69, 1.85 * BEAT_V18, bright=0.76), b18_idx(33.75 + s_post), 0.46, 0.46)
    hp_t2 = synth_snes_crystal_harp([55, 62, 64, 69, 74], 1.80 * BEAT_V18, strum_s=0.030, bright=0.90)
    mix_add(chord_bus, hp_t2, b18_idx(33.75 + s_post), 0.56, 0.56)
    mix_add(echo_send, hp_t2, b18_idx(33.75 + s_post), 0.34, 0.34)
    for s16 in range(24):
        idx = q_idx(32.75 + s_post, s16)
        loc = s16 % 16
        if s16 in (0, 10, 16, 22):
            gk = 0.76 if s16 in (0, 16) else 0.54
            mix_add(kick_bus, kick, idx, gk, gk)
            kick_hits.append((idx, gk * 0.85))
        if loc in (4, 12):
            mix_add(drums, rim, idx, 0.62, 0.62)
            mix_add(echo_send, rim, idx, 0.22, 0.22)
        if s16 in (2, 6, 10, 14, 18, 22):
            gl, gr = pan_gains(-0.24 if (s16 // 2) % 2 == 0 else 0.24)
            mix_add(drums, hat_c, idx, 0.26 * gl, 0.26 * gr)
        elif s16 == 20:
            mix_add(drums, hat_o, idx, 0.28, 0.28)
        cur_r = 31 if s16 >= 16 else 33
        if s16 in (0, 6, 10, 16, 22):
            mix_add(bass_bus, synth_snes_bass(cur_r, (2.8 if s16 in (0, 16) else 1.8) * STEP16_V18, accent=0.84, slap=0.95), idx, 0.80, 0.80)
    for p_i, (s16, m_p) in enumerate([(0, 76), (6, 79), (12, 83), (18, 81), (22, 79)]):
        ld = synth_snes_chip_lead(m_p, 2.2 * STEP16_V18, duty=0.50, pan=-0.34 if p_i % 2 == 0 else 0.34, bright=0.82)
        idx = q_idx(32.75 + s_post, s16)
        mix_add(lead_bus, ld, idx, 0.38, 0.38)
        mix_add(echo_send, ld, idx, 0.40, 0.40)

    boss_blocks = [
        (34.25 + s_post, 1.00, 29, C_FMAJ9, [(0, 81, 2.2), (3, 84, 1.5), (6, 88, 2.5), (10, 84, 1.5), (12, 81, 1.8), (14, 79, 1.6)]),
        (35.25 + s_post, 1.00, 28, C_EM9,   [(0, 79, 2.2), (3, 83, 1.5), (6, 86, 2.5), (10, 83, 1.5), (12, 86, 1.8), (14, 88, 2.0)]),
    ]
    for b_i, (b0, dur_b, r_m, ch_m, b_leads) in enumerate(boss_blocks):
        n_steps = int(round(dur_b * 16))
        mix_add(chord_bus, synth_snes_string_pad(ch_m, 3.6 * BEAT_V18, bright=0.94), b18_idx(b0), 0.46, 0.46)
        for s_arp in (0, 6, 12):
            arp = synth_snes_arp_chord(ch_m, 1.3 * BEAT_V18, step_s=0.038, duty=0.25, pan=-0.36 if s_arp == 0 else 0.36, bright=0.94)
            mix_add(chord_bus, arp, q_idx(b0, s_arp), 0.44, 0.44)
            mix_add(echo_send, arp, q_idx(b0, s_arp), 0.24, 0.24)
        for s16 in range(n_steps):
            idx = q_idx(b0, s16)
            if s16 in (0, 6, 8, 14):
                gk = 0.78 if s16 in (0, 8) else 0.56
                mix_add(kick_bus, kick, idx, gk, gk)
                kick_hits.append((idx, gk * 0.96))
            if s16 in (4, 12):
                mix_add(drums, snare, idx, 0.72, 0.72)
                mix_add(echo_send, snare, idx, 0.18, 0.18)
            if s16 in (2, 10):
                gl, gr = pan_gains(0.32 if s16 == 2 else -0.32)
                mix_add(drums, hat_o, idx, 0.36 * gl, 0.36 * gr)
            else:
                gl, gr = pan_gains(-0.28 if s16 % 2 == 0 else 0.28)
                mix_add(drums, hat_c, idx, (0.32 if s16 % 2 == 0 else 0.20) * gl, (0.32 if s16 % 2 == 0 else 0.20) * gr)
            if s16 in (0, 2, 3, 6, 8, 10, 11, 14, 15):
                if s16 in (3, 11):
                    semi, d_st, acc = 12, 1.15, 0.92
                elif s16 == 15:
                    semi, d_st, acc = (2 if b_i == 0 else 1), 0.90, 0.84
                else:
                    semi, d_st, acc = 0, (1.8 if s16 in (0, 8) else 1.1), (0.95 if s16 in (0, 8) else 0.80)
                mix_add(bass_bus, synth_snes_bass(r_m + semi, d_st * STEP16_V18, accent=acc, slap=1.30), idx, 0.86, 0.86)
        for p_i, (s16, m_p, d_st) in enumerate(b_leads):
            ld = synth_snes_chip_lead(m_p, d_st * STEP16_V18, duty=0.25, vib_hz=6.0, vib_depth=0.008, pan=-0.22 if (p_i % 2 == 0) else 0.22, bright=0.96)
            idx = q_idx(b0, s16)
            mix_add(lead_bus, ld, idx, 0.54, 0.54)
            mix_add(echo_send, ld, idx, 0.36, 0.36)

    for idx_o, (b_o, r_o, ch_o) in enumerate([(36.25 + s_post, 29, C_FMAJ9), (36.50 + s_post, 31, C_G69)]):
        mix_add(chord_bus, synth_snes_string_pad(ch_o, 1.15 * BEAT_V18, bright=0.80), b18_idx(b_o), 0.42, 0.42)
        hp_o = synth_snes_crystal_harp(ch_o, 1.25 * BEAT_V18, strum_s=0.020, bright=0.92)
        mix_add(chord_bus, hp_o, b18_idx(b_o), 0.62, 0.62)
        mix_add(echo_send, hp_o, b18_idx(b_o), 0.30, 0.30)
        mix_add(bass_bus, synth_snes_bass(r_o, 1.8 * STEP16_V18, accent=0.82, slap=1.0), b18_idx(b_o), 0.78, 0.78)
    mix_add(kick_bus, kick, b18_idx(36.25 + s_post), 0.68, 0.68)
    mix_add(drums, hat_c, b18_idx(36.375 + s_post), 0.26, 0.22)
    mix_add(drums, snare, b18_idx(36.50 + s_post), 0.54, 0.54)
    mix_add(drums, hat_c, b18_idx(36.625 + s_post), 0.20, 0.24)

    hp_fin = synth_snes_crystal_harp([57, 64, 67, 71, 76, 81], 5.2 * BEAT_V18, strum_s=0.042, bright=0.88)
    mix_add(chord_bus, hp_fin, b18_idx(36.75 + s_post), 0.78, 0.78)
    mix_add(echo_send, hp_fin, b18_idx(36.75 + s_post), 0.42, 0.42)
    mix_add(chord_bus, synth_snes_string_pad([45, 57, 60, 64, 71], 4.6 * BEAT_V18, bright=0.52), b18_idx(36.75 + s_post), 0.42, 0.42)
    mix_add(bass_bus, synth_po_sub_pulse(33, dur_s=4.0 * BEAT_V18, accent=0.48, phone_warm=True), b18_idx(36.75 + s_post), 0.50, 0.50)

    # 6. PHYSICAL HARDWARE FOLEY ONLY
    print(f"[audio_engine {ver_tag}] Step 3/5: Spotting physical hardware foley...")
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(b_vmu_co), 0.24, 0.24)
    mix_add(foley_bus, sfx_crt_degauss_post(include_post=True), b18_idx(b_386), 0.48, 0.48)
    t0_386 = b_386 * BAR_V18
    for step_i in range(8):
        ts_hdd = (t0_386 + 0.65) + step_i * (3.20 / 7.0)
        mix_add(foley_bus, sfx_hdd_seek_tick(seed=18386 + step_i), sec_to_idx(ts_hdd), 0.20, 0.20)
    mix_add(foley_bus, sfx_cartridge_switch(), b18_idx(21.75 + s_post), 0.60, 0.60)
    vmu_pr = sec_to_idx(0.025)
    mix_add(foley_bus, sfx_vmu_swap(seed=1824), b18_idx(24.50 + s_post) - vmu_pr, 0.44, 0.44)
    mix_add(foley_bus, sfx_vmu_swap(seed=1825), b18_idx(27.50 + s_post) - vmu_pr, 0.36, 0.36)
    mix_add(foley_bus, sfx_vmu_swap(seed=1826), b18_idx(29.50 + s_post) - vmu_pr, 0.36, 0.36)

    # 7. DIEGETIC REAL SILICON STREAMS
    print(f"[audio_engine {ver_tag}] Step 4/5: Splicing 5.87s unedited SNES SPC700 & real LC8670 VMU streams...")
    sr_snes, snes_raw = read_wav_stereo(SNES_TAKE1_WAV)
    assert sr_snes == SR
    snes_i0 = int(round(17.50 * SR))
    snes_len = b18_idx(24.50 + s_post) - b18_idx(21.75 + s_post)
    snes_clip = snes_raw[snes_i0 : snes_i0 + snes_len].copy()
    snes_rms = math.sqrt(float(np.mean(snes_clip ** 2))) + 1e-12
    snes_clip *= (0.23 / snes_rms)
    snes_clip = np.clip(snes_clip, -0.95, 0.95)
    fade_n = int(0.024 * SR)
    snes_clip[:fade_n] *= np.linspace(0.0, 1.0, fade_n)[:, None]
    snes_clip[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]
    mix_add(diegetic_bus, snes_clip, b18_idx(21.75 + s_post), 1.0, 1.0)

    _, vmu_cold = read_wav_stereo(vmu_paths["vmu_eli5_cold"])
    mix_add(diegetic_bus, vmu_cold, b18_idx(b_vmu_co), 0.66, 0.66)

    _, vmu_lm = read_wav_stereo(vmu_paths["vmu_lm"])
    mix_add(diegetic_bus, vmu_lm, b18_idx(24.50 + s_post), 0.66, 0.66)

    _, vmu_cats = read_wav_stereo(vmu_paths["vmu_cats"])
    mix_add(diegetic_bus, vmu_cats, b18_idx(27.50 + s_post), 0.59, 0.59)

    _, vmu_bb = read_wav_stereo(vmu_paths["vmu_bytebeat"])
    mix_add(diegetic_bus, vmu_bb, b18_idx(30.00 + s_post), 0.56, 0.56)
    mix_add(room_send, vmu_bb, b18_idx(30.00 + s_post), 0.10, 0.10)

    # 8. S-DSP ECHO + SURGICAL GATES + LINEAR EBU R128 MASTER
    print("[audio_engine v29] Step 5/5: S-DSP stereo echo, surgical gates & linear EBU R128 master (-14 LUFS)...")
    sc_env = np.ones(N, dtype=np.float64)
    sc_len = int(0.130 * SR)
    sc_t = np.arange(sc_len, dtype=np.float64) / SR
    duck_shape = 1.0 - np.exp(-sc_t / 0.042)
    duck_shape[: int(0.003 * SR)] = np.linspace(1.0, 0.0, int(0.003 * SR))
    for k_idx, k_strength in kick_hits:
        depth = 0.28 * min(1.0, k_strength)
        curve = 1.0 - depth * (1.0 - duck_shape)
        e = min(N, k_idx + sc_len)
        ln = e - k_idx
        if ln > 0:
            sc_env[k_idx:e] = np.minimum(sc_env[k_idx:e], curve[:ln])

    drum_bus = kick_bus + drums * 1.00
    bass_sc = bass_bus * sc_env[:, None]
    chord_sc = peaking_eq(chord_bus * (0.58 + 0.42 * sc_env[:, None]), 320.0, -1.0, q=1.0)
    snes_echo = apply_pingpong_delay(echo_send, delay_s=3.0 * STEP16_V18, feedback=0.34, taps=5) * 0.30
    snes_echo = np.stack([butter_filter(snes_echo[:, 0], "low", 3800.0, order=2),
                          butter_filter(snes_echo[:, 1], "low", 3800.0, order=2)], axis=1)
    room_ret = apply_plate_reverb(room_send + echo_send * 0.18, rt60=0.45, predelay_ms=10.0) * 0.14

    main_dry = drum_bus + bass_sc * 0.94 + chord_sc * 1.02 + lead_bus * 1.05
    main_wet = snes_echo + room_ret

    gate_dry = np.ones(N, dtype=np.float64)
    gate_wet = np.ones(N, dtype=np.float64)

    # Gate A: 5.87s Raw SNES SPC700 Music
    g_a0 = b18_idx(21.75 + s_post) + int(0.028 * SR)
    g_a1 = b18_idx(24.50 + s_post)
    fd_d = int(0.018 * SR)
    fd_w = int(0.075 * SR)
    gate_dry[g_a0 : g_a0 + fd_d] = np.linspace(1.0, 0.0, fd_d)
    gate_dry[g_a0 + fd_d : g_a1 - fd_d] = 0.0
    gate_dry[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)
    gate_wet[g_a0 : g_a0 + fd_w] = np.linspace(1.0, 0.0, fd_w) ** 1.4
    gate_wet[g_a0 + fd_w : g_a1 - fd_d] = 0.0
    gate_wet[g_a1 - fd_d : g_a1] = np.linspace(0.0, 1.0, fd_d)

    # Gate B: Clean 1.92 s NAKED 1-BIT BYTEBEAT SOLO
    g_s0 = b18_idx(30.60 + s_post)
    g_s1 = b18_idx(31.50 + s_post)
    fs = int(0.016 * SR)
    for g in (gate_dry, gate_wet):
        g[g_s0 : g_s0 + fs] = np.linspace(1.0, 0.0, fs)
        g[g_s0 + fs : g_s1 - fs] = 0.0
        g[g_s1 - fs : g_s1] = np.linspace(0.0, 1.0, fs)

    mix = main_dry * gate_dry[:, None] + main_wet * gate_wet[:, None] + foley_bus + diegetic_bus

    lo = butter_filter(mix, "low", 120.0, order=3)
    hi = mix - lo
    lo_mono = 0.5 * (lo[:, 0] + lo[:, 1])
    mix = np.stack([lo_mono + hi[:, 0], lo_mono + hi[:, 1]], axis=1)
    mix = butter_filter(mix, "high", 28.0, order=2)
    mix = butter_filter(mix, "low", 14800.0, order=2)
    mix = np.tanh(mix * 0.76) / math.tanh(0.76)
    end_f = int(0.65 * SR)
    mix[-end_f:] *= (np.linspace(1.0, 0.0, end_f) ** 1.6)[:, None]

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tp_ceil = -2.4
    with tempfile.TemporaryDirectory(prefix="anach_master_v29_") as td:
        raw_wav = Path(td) / "premaster.wav"
        write_wav_stereo(raw_wav, mix * 0.85, sr=SR)
        p1 = subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_wav), "-af", f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        )
        stderr = p1.stderr
        stats = json.loads(stderr[stderr.rfind("{") : stderr.rfind("}") + 1])
        af = (
            f"loudnorm=I=-14:TP={tp_ceil}:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_LRA={stats['input_lra']}:"
            f"measured_TP={stats['input_tp']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_wav), "-af", af,
             "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{total_s:.6f}", str(out_wav)],
            check=True,
        )

    sr_out, x_out = read_wav_stereo(out_wav)
    if len(x_out) != N:
        fixed = np.zeros((N, 2), dtype=np.float64)
        n_copy = min(N, len(x_out))
        fixed[:n_copy] = x_out[:n_copy]
        write_wav_stereo(out_wav, fixed, sr=SR)

    print(f"[audio_engine {ver_tag}] Wrote {out_wav} ({N} samples = {N / SR:.6f} s @ {SR} Hz stereo)")
    return out_wav


def render_soundtrack_v30(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v29(out_wav or (OUT_DIR / "soundtrack_v30.wav"), v30_extended=True, v31_extended=False)


def render_soundtrack_v31(out_wav: Path | None = None) -> Path:
    return render_soundtrack_v29(out_wav or (OUT_DIR / "soundtrack_v31.wav"), v30_extended=True, v31_extended=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", type=int, choices=[10, 13, 14, 15, 16, 18, 19, 20, 21, 23, 24, 27, 29, 30, 31], default=31)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    if args.version == 10:
        render_soundtrack_v10(args.out or (OUT_DIR / "soundtrack_v10.wav"))
    elif args.version == 13:
        render_soundtrack_v13(args.out or (OUT_DIR / "soundtrack_v13.wav"), v14_polish=False)
    elif args.version == 14:
        render_soundtrack_v14(args.out or (OUT_DIR / "soundtrack_v14.wav"))
    elif args.version == 15:
        render_soundtrack_v15(args.out or (OUT_DIR / "soundtrack_v15.wav"))
    elif args.version == 16:
        render_soundtrack_v16(args.out or (OUT_DIR / "soundtrack_v16.wav"))
    elif args.version == 18:
        render_soundtrack_v18(args.out or (OUT_DIR / "soundtrack_v18.wav"))
    elif args.version == 19:
        render_soundtrack_v19(args.out or (OUT_DIR / "soundtrack_v19.wav"), v20_polish=False, v21_polish=False)
    elif args.version == 20:
        render_soundtrack_v20(args.out or (OUT_DIR / "soundtrack_v20.wav"))
    elif args.version == 21:
        render_soundtrack_v21(args.out or (OUT_DIR / "soundtrack_v21.wav"))
    elif args.version == 23:
        render_soundtrack_v23(args.out or (OUT_DIR / "soundtrack_v23.wav"))
    elif args.version == 24:
        render_soundtrack_v24(args.out or (OUT_DIR / "soundtrack_v24.wav"), skip_ram_card=False)
    elif args.version == 27:
        render_soundtrack_v27(args.out or (OUT_DIR / "soundtrack_v27.wav"))
    elif args.version == 29:
        render_soundtrack_v29(args.out or (OUT_DIR / "soundtrack_v29.wav"), v30_extended=False)
    elif args.version == 30:
        render_soundtrack_v30(args.out or (OUT_DIR / "soundtrack_v30.wav"))
    else:
        render_soundtrack_v31(args.out or (OUT_DIR / "soundtrack_v31.wav"))


if __name__ == "__main__":
    main()
