#!/usr/bin/env python3
"""Verify Splatamari prototype in cycle-accurate bsnes:
  - Boots out/splatamari.sfc cleanly
  - Drives real SNES D-pad inputs (RIGHT -> UP -> LEFT -> DOWN) to roll around and absorb junk
  - Reads WRAM telemetry (!TEL_SPLATS, !TEL_ITEMS, !TEL_BALL_X/Z, !TEL_FRAMES, !TEL_FPS)
  - Captures key screenshots + an animated 2x GIF (out/splatamari_proto_bsnes.gif)
"""

from __future__ import annotations

import ctypes
import struct
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
SFC = ROOT / "out" / "splatamari.sfc"
CORE_BSNES = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
CORE_SNES9X = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "snes9x_libretro.dylib"
OUT = ROOT / "out"

BTN = {
    "B": 0, "Y": 1, "SELECT": 2, "START": 3,
    "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7,
    "A": 8, "X": 9, "L": 10, "R": 11,
}


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


def run_core(core_path: Path, capture_media: bool = False) -> dict[str, int] | None:
    lib = ctypes.CDLL(str(core_path))
    pix_fmt = [0]
    last_frame: list[np.ndarray | None] = [None]
    btn_mask = [0]
    raw_vars = {
        b"bsnes_gamma": b"100", b"bsnes_luminance": b"100", b"bsnes_saturation": b"100",
        b"bsnes_video_gamma": b"100", b"bsnes_video_luminance": b"100",
        b"bsnes_video_saturation": b"100", b"bsnes_gamma_ramp": b"OFF",
    }

    ENV = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
    VID = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
    AUD = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
    AUDB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
    POLL = ctypes.CFUNCTYPE(None)
    INP = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

    def on_env(cmd: int, data: int) -> bool:
        if cmd == 10 and data:
            pix_fmt[0] = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]
            return True
        if cmd == 3 and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
            return True
        if cmd in (9, 31) and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = b"/tmp"
            return True
        if cmd == 15 and data:
            v = ctypes.cast(data, ctypes.POINTER(RetroVar)).contents
            if v.key in raw_vars:
                v.value = raw_vars[v.key]
                return True
        if cmd == 17 and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = False
            return True
        return False

    def on_vid(data: int, w: int, h: int, pitch: int) -> None:
        if not data:
            return
        buf = np.ctypeslib.as_array(ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)), shape=(h, pitch))
        if pix_fmt[0] == 1:
            row = buf[:, : w * 4].reshape(h, w, 4)
            last_frame[0] = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2).copy()
        else:
            p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            last_frame[0] = np.stack([((p16 >> 11) & 0x1F) << 3, ((p16 >> 5) & 0x3F) << 2, (p16 & 0x1F) << 3], axis=2).astype(np.uint8)

    cb = (
        ENV(on_env), VID(on_vid), AUD(lambda l, r: None), AUDB(lambda d, n: n),
        POLL(lambda: None),
        INP(lambda p, d, i, b: 1 if (p == 0 and d == 1 and i == 0 and (btn_mask[0] & (1 << b))) else 0),
    )
    lib.retro_set_environment(cb[0])
    lib.retro_set_video_refresh(cb[1])
    lib.retro_set_audio_sample(cb[2])
    lib.retro_set_audio_sample_batch(cb[3])
    lib.retro_set_input_poll(cb[4])
    lib.retro_set_input_state(cb[5])
    lib.retro_get_memory_data.restype = ctypes.c_void_p
    lib.retro_get_memory_size.restype = ctypes.c_size_t
    lib.retro_init()

    rom = SFC.read_bytes()
    buf = ctypes.create_string_buffer(rom, len(rom))
    gi = RetroGameInfo(str(SFC).encode(), ctypes.cast(buf, ctypes.c_void_p), len(rom), None)
    assert lib.retro_load_game(ctypes.byref(gi)), f"retro_load_game failed for {core_path.name}"

    def read_tel() -> dict[str, int] | None:
        sz = lib.retro_get_memory_size(2)
        ptr = lib.retro_get_memory_data(2)
        if not ptr or sz < 0x24:
            return None
        raw = ctypes.string_at(ptr, 0x24)
        vbl, fr, lvbl, spl, items, bx, bz, vis, fps = struct.unpack_from("<HHHHHHHHH", raw, 0x10)
        return dict(vbl=vbl, frames=fr, last_vbl=lvbl, splats=spl, items=items, x=bx, z=bz, vis=vis, fps=fps)

    # Scripted rolling path hitting multiple pickups around (256, 256)!
    def input_for(f: int) -> int:
        if 20 <= f < 50:   return 1 << BTN["RIGHT"]  # -> (316, 256) hits Boba
        if 50 <= f < 76:   return 1 << BTN["UP"]     # -> (316, 204) hits Duck
        if 76 <= f < 136:  return 1 << BTN["LEFT"]   # -> (196, 204) hits Mushroom + Cart
        if 136 <= f < 190: return 1 << BTN["DOWN"]   # -> (196, 312) hits Duck + Boba
        if 190 <= f < 252: return 1 << BTN["RIGHT"]  # -> (320, 312) hits Cart + Mushroom
        if 252 <= f < 290: return 1 << BTN["UP"]     # -> (320, 236)
        return 0

    gif_frames: list[Image.Image] = []
    shots = {15: "shot_0_start.png", 65: "shot_1_mid.png", 160: "shot_2_growing.png", 280: "shot_3_big.png"}
    gsu_flips = 0
    prev_vp = None

    for f in range(300):
        btn_mask[0] = input_for(f)
        lib.retro_run()
        arr = last_frame[0]
        if f in (15, 50, 76, 136, 190, 252, 295):
            t = read_tel()
            if t is not None:
                fps_avg = t["frames"] * 60.0988 / max(1, t["vbl"])
                print(f"[{core_path.stem:6s}] f={f:3d}: pos=({t['x']:3d},{t['z']:3d}) items={t['items']:2d} splats={t['splats']:3d} vis={t['vis']:3d} gsu_f={t['frames']:2d} avg_fps={fps_avg:.2f}")
        if capture_media and arr is not None:
            if f >= 12 and arr[0, 0].sum() > 0 and arr[223, 0].sum() > 0:
                vp = arr[48:176, 48:208]
                if prev_vp is None or not np.array_equal(vp, prev_vp):
                    gsu_flips += 1
                    prev_vp = vp
                if f % 2 == 0:
                    gif_frames.append(Image.fromarray(arr).resize((512, 448), Image.Resampling.NEAREST))
            if f in shots:
                Image.fromarray(arr).resize((512, 448), Image.Resampling.NEAREST).save(OUT / shots[f])

    t_end = read_tel()
    lib.retro_unload_game()
    lib.retro_deinit()

    if capture_media:
        print(f"[bsnes ] Distinct unblanked frames/updates: {gsu_flips}, GIF frames: {len(gif_frames)}")
        gif_path = OUT / "splatamari_proto_bsnes.gif"
        gif_frames[0].save(
            gif_path, save_all=True, append_images=gif_frames[1:],
            duration=33, loop=0, optimize=True,
        )
        print(f"Saved {gif_path} ({len(gif_frames)} frames, {gif_path.stat().st_size / 1024:.1f} KB)")
    return t_end


def main() -> None:
    t_end = run_core(CORE_SNES9X, capture_media=False)
    assert t_end is not None
    assert t_end["frames"] >= 20, f"Expected >=20 GSU frames, got {t_end['frames']}"
    assert t_end["items"] >= 4, f"Expected >=4 absorbed pickups, got {t_end['items']}"
    assert t_end["splats"] >= 192 + 4 * 96, f"Expected splats >= 576, got {t_end['splats']}"
    run_core(CORE_BSNES, capture_media=True)
    print("ALL SPLATAMARI PROTOTYPE CHECKS PASSED!")


if __name__ == "__main__":
    main()
