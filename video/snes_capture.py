#!/usr/bin/env python3
"""Headless bsnes capture: every frame (lossless) + S-DSP audio, with a scripted joypad.

Usage:
  uv run --offline -p 3.11 --with numpy video/snes_capture.py ROM.sfc OUT_DIR --frames 1800 \
      [--hold START:END:BUTTONS ...] [--skip N]

BUTTONS: any of B,Y,SELECT,START,UP,DOWN,LEFT,RIGHT,A,X,L,R joined with '+', e.g. 120:130:A+RIGHT
Frames before --skip are emulated but not recorded (boot logos etc).
Writes OUT_DIR/video.mkv (FFV1 lossless, native res, 60 fps), OUT_DIR/audio.wav, OUT_DIR/info.json.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
CORE = REPO / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
BTN = {"B": 0, "Y": 1, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7, "A": 8, "X": 9, "L": 10, "R": 11}


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class GameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


class AVInfo(ctypes.Structure):
    _fields_ = [("bw", ctypes.c_uint), ("bh", ctypes.c_uint), ("mw", ctypes.c_uint), ("mh", ctypes.c_uint),
                ("aspect", ctypes.c_float), ("fps", ctypes.c_double), ("sr", ctypes.c_double)]


def parse_holds(specs):
    out = []
    for s in specs or []:
        a, b, btns = s.split(":")
        mask = 0
        for k in btns.split("+"):
            mask |= 1 << BTN[k.strip().upper()]
        out.append((int(a), int(b), mask))
    return out


def capture(rom: Path, out_dir: Path, frames: int, holds=(), skip: int = 0, width: int = 256, height: int = 224):
    out_dir.mkdir(parents=True, exist_ok=True)
    lib = ctypes.CDLL(str(CORE))
    state = {"fmt": 0, "frame": None, "mask": 0, "audio": []}
    variables = {b"bsnes_gamma": b"100", b"bsnes_luminance": b"100", b"bsnes_saturation": b"100",
                 b"bsnes_video_gamma": b"100", b"bsnes_video_luminance": b"100", b"bsnes_video_saturation": b"100"}

    ENV = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
    VID = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
    AUD = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
    AUDB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t)
    POLL = ctypes.CFUNCTYPE(None)
    INP = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

    def env(cmd, data):
        if cmd == 10 and data:
            state["fmt"] = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]; return True
        if cmd == 3 and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True; return True
        if cmd in (9, 31) and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = b"/tmp"; return True
        if cmd == 15 and data:
            v = ctypes.cast(data, ctypes.POINTER(RetroVar)).contents
            if v.key in variables:
                v.value = variables[v.key]; return True
        if cmd == 17 and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = False; return True
        return False

    def vid(data, w, h, pitch):
        if not data:
            return  # dupe: keep previous frame
        buf = np.ctypeslib.as_array(ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)), shape=(h, pitch))
        if state["fmt"] == 1:
            px = buf[:, : w * 4].reshape(h, w, 4)
            rgb = px[:, :, [2, 1, 0]].copy()
        else:
            p = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            rgb = np.stack([((p >> 11) & 31) << 3, ((p >> 5) & 63) << 2, (p & 31) << 3], 2).astype(np.uint8)
        if (w, h) != (width, height):  # hi-res / interlace frames -> nearest resample to native
            ys = (np.arange(height) * h // height)
            xs = (np.arange(width) * w // width)
            rgb = rgb[ys][:, xs]
        state["frame"] = rgb

    def audb(ptr, n):
        state["audio"].append(np.ctypeslib.as_array(ptr, shape=(n * 2,)).copy())
        return n

    def inp(port, dev, idx, bid):
        return 1 if (port == 0 and dev == 1 and idx == 0 and (state["mask"] >> bid) & 1) else 0

    cbs = (ENV(env), VID(vid), AUD(lambda l, r: None), AUDB(audb), POLL(lambda: None), INP(inp))
    lib.retro_set_environment(cbs[0]); lib.retro_set_video_refresh(cbs[1])
    lib.retro_set_audio_sample(cbs[2]); lib.retro_set_audio_sample_batch(cbs[3])
    lib.retro_set_input_poll(cbs[4]); lib.retro_set_input_state(cbs[5])
    lib.retro_init()
    data = rom.read_bytes()
    buf = ctypes.create_string_buffer(data, len(data))
    gi = GameInfo(str(rom.resolve()).encode(), ctypes.cast(buf, ctypes.c_void_p), len(data), None)
    assert lib.retro_load_game(ctypes.byref(gi)), f"load failed: {rom}"
    av = AVInfo(); lib.retro_get_system_av_info(ctypes.byref(av))

    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
         "-r", "60", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "bgr0", str(out_dir / "video.mkv")],
        stdin=subprocess.PIPE)
    black = np.zeros((height, width, 3), np.uint8)
    holds = parse_holds(holds)
    for f in range(frames):
        state["mask"] = 0
        for a, b, m in holds:
            if a <= f < b:
                state["mask"] |= m
        if f == skip:
            state["audio"].clear()
        lib.retro_run()
        if f >= skip:
            fr = state["frame"] if state["frame"] is not None else black
            ff.stdin.write(fr.tobytes())
    ff.stdin.close(); ff.wait()
    pcm = np.concatenate(state["audio"]) if state["audio"] else np.zeros(2, np.int16)
    sr = int(round(av.sr)) or 32040
    with wave.open(str(out_dir / "audio.wav"), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.astype(np.int16).tobytes())
    info = {"rom": str(rom), "frames_recorded": frames - skip, "skip": skip, "fps_emulated": av.fps,
            "sample_rate": sr, "audio_seconds": len(pcm) / 2 / sr, "holds": [list(h) for h in holds]}
    (out_dir / "info.json").write_text(json.dumps(info, indent=2))
    lib.retro_unload_game(); lib.retro_deinit()
    return info


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("rom", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--hold", action="append", default=[])
    ap.add_argument("--skip", type=int, default=0)
    a = ap.parse_args()
    print(json.dumps(capture(a.rom, a.out, a.frames, a.hold, a.skip), indent=2))
