"""Capture raw 48x32 VMU LCD footage of r/VMU (vmu-ssm-512b) via the project's LC8670 emulator.

Mode "clock": cycle-accurate timeline sampled at FPS, at an effective CPU clock (Hz).
Each video frame = clock/FPS emulated cycles. Halted (idle) time is padded as real time.
Buttons are pressed at scripted moments; seed/temp/sub are poked into WRAM before each A press
(same approach as the project's make_gifs.py).

Mode "token": GIF-style pacing (cursor frame + post-render frame per token) like make_gifs.py,
held for fixed frame counts at FPS.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROM_DIR = (Path(__file__).resolve().parents[3] / "vmu/smol-language-model/rom")
sys.path.insert(0, str(ROM_DIR))
sys.dont_write_bytecode = True
from vmu_emu import BTN_A, BTN_UP, VMUEmulator  # noqa: E402

BG = np.array([158, 179, 147], np.uint8)
FG = np.array([24, 38, 28], np.uint8)
VMS = ROM_DIR / "out" / "vmu_ssm.vms"
SR = 44100

SPECS = [  # sub_idx, seed, temp  (from make_gifs.py defaults)
    (0, 0x295C, 2),
    (1, 0xCAFE, 4),
    (2, 0x1998, 2),
    (3, 0x730D, 2),
]


def lcd_rgb(emu: VMUEmulator) -> np.ndarray:
    px = np.array(emu.get_lcd_pixels(), np.uint8)
    return np.where(px[..., None] == 1, FG, BG).astype(np.uint8)


def poke(emu, sub, seed, temp):
    r = emu.state.ram[0]
    r[0x5E] = seed & 0xFF
    r[0x5F] = (seed >> 8) & 0xFF
    r[0x60] = temp & 0xFF
    r[0x61] = sub & 0xFF
    r[0x68] = 0  # ROM_STATUS=0 so A generates with our seed (no seed++)


def write_video(frames, out: Path, fps: int):
    out.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "48x32", "-r", str(fps), "-i", "-", "-c:v", "ffv1", "-pix_fmt", "rgb24", str(out)],
        stdin=subprocess.PIPE)
    for f in frames:
        p.stdin.write(f.tobytes())
    p.stdin.close()
    assert p.wait() == 0


def write_audio(blips, total_s, out: Path, blip_ms=30.0):
    """blips: list of (time_s, freq_hz). Square wave, each blip stretched to blip_ms for audibility."""
    n = int(total_s * SR)
    a = np.zeros(n, np.float32)
    L = int(blip_ms / 1000 * SR)
    t = np.arange(L) / SR
    env = np.minimum(1, np.minimum(t / 0.002, (L / SR - t) / 0.004))
    for ts, f in blips:
        i = int(ts * SR)
        if i >= n or f <= 0:
            continue
        sq = np.sign(np.sin(2 * np.pi * f * t)) * 0.25 * env
        j = min(n, i + L)
        a[i:j] += sq[: j - i]
    a = np.clip(a, -1, 1)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((a * 32767).astype(np.int16).tobytes())


def buzz_on_events(emu, start_idx):
    evs = emu.buzz_events()
    return [(e["cycle"], e["freq_hz"]) for e in evs[start_idx:] if e["on"]], len(evs)


def clock_mode(clock, fps, idle_s, splash_s, posts, max_s):
    rom = VMS.read_bytes()
    emu = VMUEmulator(rom)
    cyc_per_frame = int(clock / fps)
    frames, blips = [], []
    ev_idx = 0
    t_frame = 0  # video frame index

    def sample_until_halt(max_frames):
        nonlocal t_frame, ev_idx
        base_cycles = emu.cycles
        base_t = t_frame / fps
        while t_frame < max_frames:
            st = emu.run(cyc_per_frame)
            frames.append(lcd_rgb(emu)); t_frame += 1
            if st == 2:
                break
        ons, ev_idx2 = buzz_on_events(emu, ev_idx)
        for c, f in ons:
            blips.append((base_t + (c - base_cycles) / clock, f))
        ev_idx = ev_idx2

    def hold(seconds):
        nonlocal t_frame
        img = lcd_rgb(emu)
        for _ in range(int(round(seconds * fps))):
            frames.append(img); t_frame += 1

    max_frames = int(max_s * fps)
    # Boot (splash + chime) then idle on splash
    sample_until_halt(max_frames)
    hold(splash_s)
    for sub, seed, temp in posts:
        if t_frame >= max_frames:
            break
        poke(emu, sub, seed, temp)
        emu.set_buttons(BTN_A)
        sample_until_halt(max_frames)
        emu.set_buttons(0)
        emu.run(2000)
        hold(idle_s)
    return frames, blips


def find_hooks(rom):
    sys.path.insert(0, str(ROM_DIR))
    import make_gifs  # noqa
    return make_gifs.find_stream_hooks(rom)


def token_mode(fps, cur_frames, tok_frames, idle_s, splash_s, posts):
    rom = VMS.read_bytes()
    pre_pc, post_pc, _ = find_hooks(rom)
    frames = []
    emu = VMUEmulator(rom)
    assert emu.run(500_000) == 2
    frames += [lcd_rgb(emu)] * int(splash_s * fps)
    for sub, seed, temp in posts:
        emu = VMUEmulator(rom)
        assert emu.run(500_000) == 2
        poke(emu, sub, seed, temp)
        emu.set_buttons(BTN_A)
        for _ in range(60):
            st = emu.run(12_000_000, stop_pc=pre_pc)
            if st == 2:
                break
            frames += [lcd_rgb(emu)] * cur_frames
            emu.step()
            st = emu.run(12_000_000, stop_pc=post_pc)
            if st == 2:
                break
            frames += [lcd_rgb(emu)] * tok_frames
            emu.step()
        if not emu.state.halted:
            assert emu.run(20_000_000) == 2
        frames += [lcd_rgb(emu)] * int(idle_s * fps)
    return frames


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["clock", "token"])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--clock", type=float, default=6_000_000)
    ap.add_argument("--max-s", type=float, default=60)
    a = ap.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    if a.mode == "clock":
        frames, blips = clock_mode(a.clock, a.fps, idle_s=1.5, splash_s=1.0, posts=SPECS, max_s=a.max_s)
        write_audio(blips, len(frames) / a.fps, a.out_dir / "audio.wav")
        print(f"blips: {len(blips)}")
    else:
        frames = token_mode(a.fps, cur_frames=2, tok_frames=3, idle_s=1.5, splash_s=1.0, posts=SPECS)
    write_video(frames, a.out_dir / "video.mkv", a.fps)
    print(f"{len(frames)} frames = {len(frames)/a.fps:.2f}s @ {a.fps}fps")


if __name__ == "__main__":
    main()
