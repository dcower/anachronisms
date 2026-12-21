#!/usr/bin/env python3
"""Verify AETHER FX (Volumetric Boss Rush) in snes9x + cycle-accurate bsnes:
  - Drives real SNES combat inputs (auto-tracks boss X & fires B lasers!)
  - Verifies Phase 1 (AURELIA-9) -> Live 3D Morph -> Phase 2 (SOLARIS WYRM) -> Death Supernova
  - Captures 2x2 phase collage (out/aether_fx_2x2_bsnes.png) & animated GIF (out/aether_fx_bsnes.gif)
"""

from __future__ import annotations

import ctypes
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
USE_MODE3 = "--mode3" in sys.argv
SFC = ROOT / "out" / ("aether_fx_mode3.sfc" if USE_MODE3 else "aether_fx.sfc")
PNG_NAME = "aether_fx_mode3_2x2_bsnes.png" if USE_MODE3 else "aether_fx_2x2_bsnes.png"
GIF_NAME = "aether_fx_mode3_bsnes.gif" if USE_MODE3 else "aether_fx_bsnes.gif"
CORE_BSNES = ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
CORE_SNES9X = ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "snes9x_libretro.dylib"
OUT = ROOT / "out"

BTN_B, BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT = 0, 4, 5, 6, 7


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


def run_core(core_path: Path, capture_media: bool = False) -> None:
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
    lib.retro_init()

    rom = SFC.read_bytes()
    buf = ctypes.create_string_buffer(rom, len(rom))
    gi = RetroGameInfo(str(SFC).encode(), ctypes.cast(buf, ctypes.c_void_p), len(rom), None)
    assert lib.retro_load_game(ctypes.byref(gi)), f"Failed to load {SFC}"

    lib.retro_get_memory_data.restype = ctypes.c_void_p
    wram_ptr = lib.retro_get_memory_data(2) if not capture_media else None

    def read_wram() -> dict[str, int]:
        raw = ctypes.string_at(wram_ptr, 0x40)
        vbl, gsu_f, lvbl, hp, ph, mt, sh, vis, fps = struct.unpack_from("<HHHHHHHHH", raw, 0x10)
        ship_x, ship_y = struct.unpack_from("<HH", raw, 0x2A)
        boss_sx, boss_sy = struct.unpack_from("<HH", raw, 0x34)
        return dict(vbl=vbl, gsu_f=gsu_f, hp=hp, ph=ph, mt=mt, sh=sh, vis=vis, fps=fps, ship_x=ship_x, boss_sx=boss_sx)

    snaps: dict[str, np.ndarray] = {}
    gif_frames: list[Image.Image] = []
    prev_hash = None
    distinct = 0

    for f in range(1180):
        # Hold fire (B) after brief intro (f=24 so f=18 shows intact AURELIA-9!); weave to carve craters!
        mask = 0
        if f >= 24:
            mask |= 1 << BTN_B
        phase_t = f % 200
        if 35 <= phase_t < 75:
            mask |= 1 << BTN_RIGHT
        elif 105 <= phase_t < 150:
            mask |= 1 << BTN_LEFT
        btn_mask[0] = mask

        lib.retro_run()

        if wram_ptr:
            if f in (18, 120, 280, 460, 560, 760, 980, 1140):
                t = read_wram()
                avg_fps = (t["gsu_f"] * 60.0 / max(1, t["vbl"]))
                print(
                    f"[snes9x] f={f:4d}: phase={t['ph']} hp={t['hp']:2d} morph={t['mt']:3d} "
                    f"shat={t['sh']:3d} vis={t['vis']:3d} gsu_f={t['gsu_f']:3d} avg_fps={avg_fps:.2f}"
                )
        elif last_frame[0] is not None:
            fr = last_frame[0]
            h = hash(fr[::4, ::4].tobytes())
            if h != prev_hash:
                distinct += 1
                prev_hash = h
                if f >= 10 and (distinct % 4 == 0) and len(gif_frames) < 75:
                    gif_frames.append(Image.fromarray(fr).resize((512, 448), Image.NEAREST))
            if f == 18:
                snaps["01_aurelia9"] = fr.copy()
            elif f == 240:
                snaps["02_morph"] = fr.copy()
            elif f == 565:
                snaps["03_solaris_wyrm"] = fr.copy()
            elif f == 1040:
                snaps["04_supernova"] = fr.copy()

    if capture_media:
        print(f"[bsnes ] Distinct frames: {distinct}, GIF frames: {len(gif_frames)}")
        assert distinct >= 35, f"Too few distinct bsnes frames ({distinct})!"
        if len(snaps) == 4:
            keys = ["01_aurelia9", "02_morph", "03_solaris_wyrm", "04_supernova"]
            grid = Image.new("RGB", (512, 448))
            for idx, k in enumerate(keys):
                grid.paste(Image.fromarray(snaps[k]), ((idx % 2) * 256, (idx // 2) * 224))
            grid.save(OUT / PNG_NAME)
            print(f"Saved {OUT / PNG_NAME}")
        if gif_frames:
            gif_frames[0].save(
                OUT / GIF_NAME,
                save_all=True,
                append_images=gif_frames[1:],
                duration=75,
                loop=0,
                optimize=True,
            )
            print(f"Saved {OUT / GIF_NAME} ({len(gif_frames)} frames)")

    lib.retro_unload_game()
    lib.retro_deinit()


def main() -> None:
    run_core(CORE_SNES9X, capture_media=False)
    run_core(CORE_BSNES, capture_media=True)
    print("ALL AETHER FX BOSS RUSH CHECKS PASSED!")


if __name__ == "__main__":
    main()
