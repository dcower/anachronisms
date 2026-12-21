#!/usr/bin/env python3
"""Interactive native macOS player for snes/games/specimen-tube/out/specimen_tube.sfc using bsnes_libretro.

Usage:
    uv run --offline --with pygame --with numpy snes/games/specimen-tube/play.py

Controls:
    Left / Right (A / D) : Orbit 360 deg around glass cylinder (flank weakpoints & sidestep 3D fireballs!)
    Up / Down    (W / S) : Tilt camera & aim 3D targeting reticle
    Space / Z            : Fire slow 3D Point-Light Plasma Beam (lights the jellyfish as it approaches!)
    Shift / V            : Front-to-Back 3D Z-Depth "CT-Scan" Slice (sweeps glowing cross-section through depth!)
    Q / E                : Manually orbit the 3D directional lab spotlight
    C                    : Toggle smooth Auto-Orbit ON / OFF
    G                    : Toggle Solid Liquid-Glass / Translucent Ghost-Glass
    X                    : Toggle 3D Gaussian Splats (GAUS) vs Raw 3D Point Cloud (PTS)
    R / Enter            : Reset specimen & full fight
    F                    : Toggle Fullscreen
    Esc                  : Quit
"""

from __future__ import annotations

import ctypes
from pathlib import Path

import numpy as np
import pygame

ROOT = Path(__file__).resolve().parent
SFC = ROOT / "out" / "specimen_tube.sfc"
CORE = ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"

BTN_B, BTN_Y, BTN_SELECT, BTN_START, BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_A, BTN_X, BTN_L, BTN_R = (
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11
)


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
    assert lib.retro_load_game(ctypes.byref(gi)), f"Failed to load {SFC}"

    pygame.init()
    scale = 4
    fullscreen = False
    screen = pygame.display.set_mode((256 * scale, 224 * scale), pygame.RESIZABLE)
    pygame.display.set_caption(
        "SPECIMEN 09 (SNES SuperFX 3DGS) — A/D: 360 Orbit/Dodge | W/S: Tilt | Space: 3D Light Beam | Shift: Z-Depth CT Scan | G: Glass"
    )
    clock = pygame.time.Clock()

    running = True
    try:
        while running:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                    running = False
                elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_f:
                    fullscreen = not fullscreen
                    if fullscreen:
                        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
                    else:
                        screen = pygame.display.set_mode((256 * scale, 224 * scale), pygame.RESIZABLE)
                elif ev.type == pygame.VIDEORESIZE and not fullscreen:
                    screen = pygame.display.set_mode((ev.w, ev.h), pygame.RESIZABLE)

            keys = pygame.key.get_pressed()
            mask = 0
            if keys[pygame.K_UP] or keys[pygame.K_w]:    mask |= 1 << BTN_UP
            if keys[pygame.K_DOWN] or keys[pygame.K_s]:  mask |= 1 << BTN_DOWN
            if keys[pygame.K_LEFT] or keys[pygame.K_a]:  mask |= 1 << BTN_LEFT
            if keys[pygame.K_RIGHT] or keys[pygame.K_d]: mask |= 1 << BTN_RIGHT
            if keys[pygame.K_SPACE] or keys[pygame.K_z]: mask |= 1 << BTN_B
            if keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT] or keys[pygame.K_v]: mask |= 1 << BTN_A
            if keys[pygame.K_c]:                         mask |= 1 << BTN_Y
            if keys[pygame.K_q]:                         mask |= 1 << BTN_L
            if keys[pygame.K_e]:                         mask |= 1 << BTN_R
            if keys[pygame.K_x]:                         mask |= 1 << BTN_X
            if keys[pygame.K_g]:                         mask |= 1 << BTN_SELECT
            if keys[pygame.K_r] or keys[pygame.K_RETURN]: mask |= 1 << BTN_START
            btn_mask[0] = mask

            lib.retro_run()
            if frame_rgb[0] is not None:
                surf = pygame.surfarray.make_surface(frame_rgb[0].swapaxes(0, 1))
                win_w, win_h = screen.get_size()
                fit = min(win_w / 256.0, win_h / 224.0)
                dw, dh = max(256, int(round(256 * fit))), max(224, int(round(224 * fit)))
                screen.fill((4, 8, 14))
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
