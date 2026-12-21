#!/usr/bin/env python3
"""Interactive native macOS player for experiments/splatamari/out/splatamari.sfc using bsnes_libretro.

Usage:
    uv run --with pygame --with numpy experiments/splatamari/play.py

Controls:
    Arrow keys / WASD : Roll Katamari ball
    X                 : Toggle Point Cloud (PTS) vs Gaussian (GAUS)
    B or R            : Reset ball & arena
    Esc / Q           : Quit
"""

from __future__ import annotations

import ctypes
from pathlib import Path

import numpy as np
import pygame

ROOT = Path(__file__).resolve().parent
SFC = ROOT / "out" / "splatamari.sfc"
CORE = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"

BTN_B, BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_X = 0, 4, 5, 6, 7, 9


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [
        ("path", ctypes.c_char_p),
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
        ("meta", ctypes.c_char_p),
    ]


def main() -> None:
    lib = ctypes.CDLL(str(CORE))
    pix_fmt = [0]
    frame_rgb: list[np.ndarray | None] = [None]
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
            frame_rgb[0] = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2).copy()
        else:
            p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            frame_rgb[0] = np.stack(
                [((p16 >> 11) & 0x1F) << 3, ((p16 >> 5) & 0x3F) << 2, (p16 & 0x1F) << 3],
                axis=2,
            ).astype(np.uint8)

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
    assert lib.retro_load_game(ctypes.byref(gi)), "Failed to load splatamari.sfc"

    pygame.init()
    scale = 4
    screen = pygame.display.set_mode((256 * scale, 224 * scale), pygame.RESIZABLE)
    pygame.display.set_caption("SPLATAMARI (SNES SuperFX 3DGS) — WASD/Arrows: Roll | X: PTS | R: Reset")
    clock = pygame.time.Clock()

    running = True
    try:
        while running:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                elif ev.type == pygame.KEYDOWN and ev.key in (pygame.K_ESCAPE, pygame.K_q):
                    running = False
                elif ev.type == pygame.VIDEORESIZE:
                    screen = pygame.display.set_mode((ev.w, ev.h), pygame.RESIZABLE)

            keys = pygame.key.get_pressed()
            mask = 0
            if keys[pygame.K_UP] or keys[pygame.K_w]:    mask |= 1 << BTN_UP
            if keys[pygame.K_DOWN] or keys[pygame.K_s]:  mask |= 1 << BTN_DOWN
            if keys[pygame.K_LEFT] or keys[pygame.K_a]:  mask |= 1 << BTN_LEFT
            if keys[pygame.K_RIGHT] or keys[pygame.K_d]: mask |= 1 << BTN_RIGHT
            if keys[pygame.K_x]:                         mask |= 1 << BTN_X
            if keys[pygame.K_b] or keys[pygame.K_r]:     mask |= 1 << BTN_B
            btn_mask[0] = mask

            lib.retro_run()
            if frame_rgb[0] is not None:
                surf = pygame.surfarray.make_surface(frame_rgb[0].swapaxes(0, 1))
                win_w, win_h = screen.get_size()
                fit = min(win_w / 256.0, win_h / 224.0)
                dw, dh = max(256, int(round(256 * fit))), max(224, int(round(224 * fit)))
                screen.fill((12, 10, 16))
                scaled = pygame.transform.scale(surf, (dw, dh))
                screen.blit(scaled, ((win_w - dw) // 2, (win_h - dh) // 2))
                pygame.display.flip()
            clock.tick(60)
    finally:
        pygame.quit()
        lib.retro_unload_game()
        lib.retro_deinit()


if __name__ == "__main__":
    main()
