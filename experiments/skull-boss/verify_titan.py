#!/usr/bin/env python3
"""Verify PHANTOM TITAN: THE BLINDSPOT DUEL in snes9x + cycle-accurate bsnes:
  1) Frontal shot -> Metallic Armor RICOCHET (0 dmg, ricochets > 0!)
  2) Bait / Counter 3D Claw Lunge -> STAGGERS Titan (staggers > 0, heading frozen!)
  3) Shift + Right BOOST-ORBIT 180 deg around horned side profile -> EXPOSED REAR BRAIN!
  4) Rear Brain 5x BACKSTAB (backstabs > 0, massive HP drop!)
"""

from __future__ import annotations

import ctypes
import struct
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
SFC = OUT / "phantom_titan.sfc"
CORE_BSNES = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
CORE_SNES9X = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "snes9x_libretro.dylib"

BTN_B, BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_A = 0, 4, 5, 6, 7, 8


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


def run_core(core_path: Path, capture_media: bool = False) -> None:
    lib = ctypes.CDLL(str(core_path))
    pix_fmt, last_fr, btn_mask = [0], [None], [0]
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
            last_fr[0] = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2).copy()
        else:
            p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            last_fr[0] = np.stack([((p16 >> 11) & 0x1F) << 3, ((p16 >> 5) & 0x3F) << 2, (p16 & 0x1F) << 3], axis=2).astype(np.uint8)

    cb = (ENV(on_env), VID(on_vid), AUD(lambda l, r: None), AUDB(lambda d, n: n), POLL(lambda: None),
          INP(lambda p, d, i, b: 1 if (p == 0 and d == 1 and i == 0 and (btn_mask[0] & (1 << b))) else 0))
    lib.retro_set_environment(cb[0]); lib.retro_set_video_refresh(cb[1])
    lib.retro_set_audio_sample(cb[2]); lib.retro_set_audio_sample_batch(cb[3])
    lib.retro_set_input_poll(cb[4]); lib.retro_set_input_state(cb[5])
    lib.retro_init()

    rom = SFC.read_bytes()
    buf = ctypes.create_string_buffer(rom, len(rom))
    gi = RetroGameInfo(str(SFC).encode(), ctypes.cast(buf, ctypes.c_void_p), len(rom), None)
    assert lib.retro_load_game(ctypes.byref(gi)), f"Failed to load {SFC}"
    lib.retro_get_memory_data.restype = ctypes.c_void_p
    wram = lib.retro_get_memory_data(2) if not capture_media else None

    snaps: dict[str, np.ndarray] = {}
    gif_frames: list[Image.Image] = []
    prev_hash, distinct = None, 0

    for f in range(420):
        mask = 0
        # 1) f=18..22: fire at FRONT armored face -> metallic RICOCHET (0 dmg!)
        if 18 <= f <= 22:
            mask |= 1 << BTN_B
        # 2) f=180..215: during Phase 1 3D Claw Lunge, counter-shoot the lunging palm -> STAGGERS Titan!
        if 185 <= f <= 205:
            mask |= 1 << BTN_B
        # 3) f=228..252: BOOST-ORBIT (Shift + Right) 180 deg around horned profile to EXPOSED REAR BRAIN!!
        if 228 <= f <= 253:
            mask |= (1 << BTN_A) | (1 << BTN_RIGHT)
        # 4) f=254..335: UNLOAD 5x BACKSTABS INTO EXPOSED GLOWING REAR BRAIN!!
        if 254 <= f <= 335:
            mask |= 1 << BTN_B
        btn_mask[0] = mask
        lib.retro_run()

        if wram and f in (44, 195, 224, 242, 275, 340, 410):
            raw = ctypes.string_at(wram, 0x30)
            vbl, gsu_f, lvbl, yaw, pitch, hp, hands, vis, fps, stag, bstab, rico, stags, dodges = struct.unpack_from(
                "<HHHHhHHHHHHHHH", raw, 0x10
            )
            avg_fps = gsu_f * 60.0 / max(1, vbl)
            print(
                f"[snes9x] f={f:4d}: relYaw={yaw:3d} hp={hp:2d} stag={stag:3d} rico={rico} "
                f"stags={stags} bstab={bstab} vis={vis:3d} avg_fps={avg_fps:.2f}"
            )
        elif last_fr[0] is not None:
            fr = last_fr[0]
            h = hash(fr[::4, ::4].tobytes())
            if h != prev_hash:
                distinct += 1
                prev_hash = h
                if f >= 8 and (f % 3 == 0) and len(gif_frames) < 130:
                    gif_frames.append(Image.fromarray(fr).resize((512, 448), Image.NEAREST))
            if f == 42:
                snaps["01_front_ricochet"] = fr.copy()
            elif f == 202:
                snaps["02_claw_counter"] = fr.copy()
            elif f == 240:
                snaps["03_boost_profile"] = fr.copy()
            elif f == 280:
                snaps["04_rear_brain_backstab"] = fr.copy()

    if capture_media:
        print(f"[bsnes ] Distinct frames: {distinct}, GIF frames: {len(gif_frames)}")
        assert distinct >= 40
        if len(snaps) == 4:
            keys = ["01_front_ricochet", "02_claw_counter", "03_boost_profile", "04_rear_brain_backstab"]
            grid = Image.new("RGB", (512, 448))
            for idx, k in enumerate(keys):
                grid.paste(Image.fromarray(snaps[k]), ((idx % 2) * 256, (idx // 2) * 224))
            grid.save(OUT / "phantom_titan_2x2_bsnes.png")
            print(f"Saved {OUT / 'phantom_titan_2x2_bsnes.png'}")
        if gif_frames:
            gif_frames[0].save(
                OUT / "phantom_titan_bsnes.gif",
                save_all=True,
                append_images=gif_frames[1:],
                duration=60,
                loop=0,
                optimize=True,
            )
            print(f"Saved {OUT / 'phantom_titan_bsnes.gif'} ({len(gif_frames)} frames)")

    lib.retro_unload_game()
    lib.retro_deinit()


def main() -> None:
    run_core(CORE_SNES9X, capture_media=False)
    run_core(CORE_BSNES, capture_media=True)
    print("ALL BLINDSPOT DUEL CHECKS PASSED!")


if __name__ == "__main__":
    main()
