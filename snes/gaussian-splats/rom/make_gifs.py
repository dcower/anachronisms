#!/usr/bin/env python3
"""Record authentic animated GIFs directly from real SNES SuperFX execution.

Captures every frame by booting the real 4-scene SuperFX cartridge
(`out/snes_3dgs.sfc`) inside cycle-accurate `bsnes_libretro` via
`tools/snes_runner --raw-color`, driving real SNES joypad inputs
(`SELECT`, `B`, `RIGHT`, `X`), filtering out V-IRQ DMA blanking scanlines,
and encoding crisp nearest-neighbor pixel-art GIFs at exact real-time NTSC
SuperFX frame rates (~6.0-7.5 FPS in GAUS mode, ~15.0 FPS in live X PTS mode).

Outputs in `out/gifs/`:
  - vision_pro.gif         : Seamless 360° spin of 01: VISION PRO + live X PTS beat
  - iced_boba.gif          : Seamless 360° spin of 02: ICED BOBA
  - mario.gif              : Seamless 360° spin of 03: MARIO (1,532 splats)
  - link.gif               : Seamless 360° spin of 04: LINK (1,496 splats)
  - snes_3dgs_showcase.gif : Continuous real-cartridge 4-scene hero reel (SELECT + X)
"""

from __future__ import annotations

import argparse
import ctypes
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageSequence

ROM_DIR = Path(__file__).resolve().parent
TOOLS_DIR = ROM_DIR / "tools"
CORES_DIR = TOOLS_DIR / "cores"
RUNNER = TOOLS_DIR / "snes_runner"
NTSC_HZ = 60.0988

# Libretro constants matching tools/snes_runner.c
_RETRO_ENV_GET_CAN_DUPE = 3
_RETRO_ENV_GET_SYSTEM_DIR = 9
_RETRO_ENV_SET_PIXEL_FORMAT = 10
_RETRO_ENV_GET_VARIABLE = 15
_RETRO_ENV_GET_VARIABLE_UPDATE = 17
_RETRO_ENV_GET_SAVE_DIR = 31
_RETRO_PIX_XRGB8888 = 1
_RETRO_PIX_RGB565 = 2

_BTN_BITS = {
    "B": 0, "Y": 1, "SELECT": 2, "START": 3,
    "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7,
    "A": 8, "X": 9, "L": 10, "R": 11,
}

_RAW_COLOR_VARS = {
    b"bsnes_gamma": b"100",
    b"bsnes_luminance": b"100",
    b"bsnes_saturation": b"100",
    b"bsnes_video_gamma": b"100",
    b"bsnes_video_luminance": b"100",
    b"bsnes_video_saturation": b"100",
    b"bsnes_gamma_ramp": b"OFF",
}

# Size budgets (bytes)
MAX_SINGLE_GIF_BYTES = 600 * 1024
MAX_SHOWCASE_GIF_BYTES = 2500 * 1024


class _RetroVariable(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class _RetroGameInfo(ctypes.Structure):
    _fields_ = [
        ("path", ctypes.c_char_p),
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
        ("meta", ctypes.c_char_p),
    ]


def _has_hud_banner(arr: np.ndarray) -> bool:
    """Return True iff the Mode 3 gold HUD banner (y=16..23) is visible (not boot/black)."""
    row2 = arr[16:24, 8:248]
    gold_px = int(((row2[:, :, 0] > 180) & (row2[:, :, 1] > 180) & (row2[:, :, 2] < 80)).sum())
    return gold_px > 200


def is_clean_frame(arr: np.ndarray) -> bool:
    """Return True iff the SNES frame is completely unblanked (no boot/V-IRQ DMA bars)."""
    if arr[0, 0].sum() == 0 or arr[8, 0].sum() == 0 or arr[223, 0].sum() == 0:
        return False
    return _has_hud_banner(arr)


def _parse_holds(holds: list[str]) -> list[tuple[int, int, int]]:
    parsed: list[tuple[int, int, int]] = []
    for h in holds:
        parts = h.split(":")
        start_f, end_f = int(parts[0]), int(parts[1])
        mask = 0
        for name in parts[2].split("+"):
            bit = _BTN_BITS.get(name.strip().upper())
            if bit is not None:
                mask |= 1 << bit
        parsed.append((start_f, end_f, mask))
    return parsed


def capture_bsnes_frames(
    core_path: Path,
    sfc_path: Path,
    holds: list[str],
    sample_frames: list[int],
    workers: int = 4,
) -> list[tuple[int, np.ndarray]]:
    """Run real SNES emulator in-process at 1-VBlank resolution and return every distinct GSU-2 frame.

    Scanning every single NTSC VBlank between min(sample_frames) and max(sample_frames) guarantees
    zero skipped GSU-2 frames even at 12.7 FPS GAUS, 20+ FPS Slice, and 26.7 FPS Point Cloud mode.
    """
    _ = workers  # Single-pass in-process libretro capture is ~10x faster than subprocess batches
    if not sample_frames:
        return []
    f_min = min(sample_frames)
    f_max = max(sample_frames)
    parsed_holds = _parse_holds(holds)

    lib = ctypes.CDLL(str(core_path))
    pix_fmt = [0]
    last_frame: list[np.ndarray | None] = [None]
    btn_mask = [0]
    tmp_dir_b = b"/tmp"

    ENV_CB = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
    VID_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
    AUD_CB = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
    AUDB_CB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
    POLL_CB = ctypes.CFUNCTYPE(None)
    INP_CB = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

    def on_env(cmd: int, data: int) -> bool:
        if cmd == _RETRO_ENV_SET_PIXEL_FORMAT and data:
            fmt = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]
            if fmt <= _RETRO_PIX_RGB565:
                pix_fmt[0] = fmt
                return True
            return False
        if cmd == _RETRO_ENV_GET_CAN_DUPE and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
            return True
        if cmd in (_RETRO_ENV_GET_SYSTEM_DIR, _RETRO_ENV_GET_SAVE_DIR) and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = tmp_dir_b
            return True
        if cmd == _RETRO_ENV_GET_VARIABLE and data:
            var = ctypes.cast(data, ctypes.POINTER(_RetroVariable)).contents
            if var.key in _RAW_COLOR_VARS:
                var.value = _RAW_COLOR_VARS[var.key]
                return True
            return False
        if cmd == _RETRO_ENV_GET_VARIABLE_UPDATE and data:
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = False
            return True
        return False

    def on_vid(data: int, w: int, h: int, pitch: int) -> None:
        if not data:
            return
        buf = np.ctypeslib.as_array(
            ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)), shape=(h, pitch)
        )
        if pix_fmt[0] == _RETRO_PIX_XRGB8888:
            row = buf[:, : w * 4].reshape(h, w, 4)
            last_frame[0] = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2).copy()
        elif pix_fmt[0] == _RETRO_PIX_RGB565:
            p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            r = ((p16 >> 11) & 0x1F) << 3
            g = ((p16 >> 5) & 0x3F) << 2
            b = (p16 & 0x1F) << 3
            last_frame[0] = np.stack([r, g, b], axis=2).astype(np.uint8)
        else:
            p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
            r = ((p16 >> 10) & 0x1F) << 3
            g = ((p16 >> 5) & 0x1F) << 3
            b = (p16 & 0x1F) << 3
            last_frame[0] = np.stack([r, g, b], axis=2).astype(np.uint8)

    cb_env = ENV_CB(on_env)
    cb_vid = VID_CB(on_vid)
    cb_aud = AUD_CB(lambda l, r: None)
    cb_audb = AUDB_CB(lambda d, n: n)
    cb_poll = POLL_CB(lambda: None)
    cb_inp = INP_CB(
        lambda port, dev, idx, bid: 1
        if (port == 0 and dev == 1 and idx == 0 and (btn_mask[0] & (1 << bid)))
        else 0
    )

    lib.retro_set_environment(cb_env)
    lib.retro_set_video_refresh(cb_vid)
    lib.retro_set_audio_sample(cb_aud)
    lib.retro_set_audio_sample_batch(cb_audb)
    lib.retro_set_input_poll(cb_poll)
    lib.retro_set_input_state(cb_inp)
    lib.retro_init()

    rom_bytes = sfc_path.read_bytes()
    rom_buf = ctypes.create_string_buffer(rom_bytes, len(rom_bytes))
    gi = _RetroGameInfo(
        str(sfc_path).encode(),
        ctypes.cast(rom_buf, ctypes.c_void_p),
        len(rom_bytes),
        None,
    )
    if not lib.retro_load_game(ctypes.byref(gi)):
        lib.retro_deinit()
        raise RuntimeError(f"retro_load_game failed for {sfc_path}")

    # Group consecutive NTSC frames by unique 160x128 viewport + stats row so every
    # GSU-2 rendered frame is captured once with its exact first NTSC VBlank index.
    groups: list[tuple[int, list[np.ndarray]]] = []
    prev_vp: np.ndarray | None = None
    try:
        for f in range(f_max + 1):
            mask = 0
            for s, e, m in parsed_holds:
                if s <= f <= e:
                    mask |= m
            btn_mask[0] = mask
            lib.retro_run()
            if f < f_min or last_frame[0] is None:
                continue
            arr = last_frame[0]
            if not _has_hud_banner(arr):
                continue
            vp = arr[48:176, 48:208]
            if prev_vp is None or not np.array_equal(vp, prev_vp):
                groups.append((f, [arr]))
                prev_vp = vp
            else:
                groups[-1][1].append(arr)
    finally:
        lib.retro_unload_game()
        lib.retro_deinit()

    distinct: list[tuple[int, np.ndarray]] = []
    for f_start, cands in groups:
        chosen: np.ndarray | None = None
        for c in cands:
            if is_clean_frame(c):
                chosen = c
                break
        if chosen is None:
            # 2-VBlank fast frame (e.g. 26.7 FPS PTS): first VBlank has y=15..223 100% intact
            # and only the solid-navy top border y=0..14 blanked. Restore pure-border rows only.
            for c in cands:
                if c[223, 0].sum() > 0:
                    fixed = c.copy()
                    bg = fixed[15, 0]
                    for y in range(16):
                        if fixed[y].sum() == 0:
                            fixed[y, :] = bg
                    chosen = fixed
                    break
        if chosen is not None:
            distinct.append((f_start, chosen))
    return distinct


def compute_smooth_durations_ms(ntsc_frames: list[int], fallback_vbl: float) -> list[int]:
    """Compute GIF centisecond-quantized durations matching exact real NTSC VBlank cadence."""
    n = len(ntsc_frames)
    if n <= 1:
        ms = int(round((fallback_vbl * 1000.0 / NTSC_HZ) / 10.0)) * 10
        return [max(20, ms)] * n

    # Detect local mode cadence (GAUS ~8-10 VBlanks vs PTS ~4 VBlanks) without sampling jitter.
    raw_deltas = [ntsc_frames[i + 1] - ntsc_frames[i] for i in range(n - 1)]
    raw_deltas.append(raw_deltas[-1])

    # Classify each frame as fast (PTS <= 5.5 VBlanks local avg) or normal (GAUS)
    smoothed_vbl: list[float] = []
    for i in range(n):
        lo = max(0, i - 2)
        hi = min(n, i + 3)
        win = raw_deltas[lo:hi]
        # Exclude large gaps (e.g., during SELECT/B scene transitions)
        valid = [d for d in win if d <= 16]
        avg_vbl = sum(valid) / len(valid) if valid else fallback_vbl
        # Snap to clean integer VBlank cadence if within 0.35 of an integer
        nearest = round(avg_vbl)
        if abs(avg_vbl - nearest) < 0.45:
            avg_vbl = float(nearest)
        smoothed_vbl.append(avg_vbl)

    # Error-diffused centisecond quantization so wall-clock duration matches exact NTSC hardware
    durations: list[int] = []
    err = 0.0
    for vbl in smoothed_vbl:
        exact_ms = vbl * 1000.0 / NTSC_HZ + err
        q_ms = max(20, int(round(exact_ms / 10.0)) * 10)
        err = exact_ms - q_ms
        durations.append(q_ms)
    return durations


def scale_nearest(arr: np.ndarray, scale: int) -> np.ndarray:
    if scale <= 1:
        return arr
    return np.repeat(np.repeat(arr, scale, axis=0), scale, axis=1)


def _frame_to_lossless_p(sf: np.ndarray, prev_sf: np.ndarray | None = None) -> Image.Image:
    """Convert a single RGB frame with <=255 unique colors into an exact 0-loss Mode P image,
    optionally marking unchanged pixels transparent (idx 255) for massive LZW delta compression."""
    if prev_sf is not None:
        diff_mask = (sf != prev_sf).any(axis=2)
        changed_rgb = sf[diff_mask]
        uniq = np.unique(changed_rgb, axis=0) if len(changed_rgb) else np.zeros((0, 3), dtype=np.uint8)
        if len(uniq) <= 255:
            pal = np.zeros((256, 3), dtype=np.uint8)
            if len(uniq):
                pal[: len(uniq)] = uniq
            idx = np.full((sf.shape[0], sf.shape[1]), 255, dtype=np.uint8)
            if len(uniq):
                keys = (
                    (uniq[:, 0].astype(np.uint32) << 16)
                    | (uniq[:, 1].astype(np.uint32) << 8)
                    | uniq[:, 2].astype(np.uint32)
                )
                order = np.argsort(keys)
                skeys = keys[order]
                ck = (
                    (changed_rgb[:, 0].astype(np.uint32) << 16)
                    | (changed_rgb[:, 1].astype(np.uint32) << 8)
                    | changed_rgb[:, 2].astype(np.uint32)
                )
                idx[diff_mask] = order[np.searchsorted(skeys, ck)].astype(np.uint8)
            im = Image.fromarray(idx, mode="P")
            im.putpalette(pal.flatten().tolist())
            im.info["transparency"] = 255
            return im

    uniq = np.unique(sf.reshape(-1, 3), axis=0)
    if len(uniq) > 256:
        raise ValueError(f"Single frame has {len(uniq)} > 256 unique RGB colors")
    pal = np.zeros((256, 3), dtype=np.uint8)
    pal[: len(uniq)] = uniq
    keys = (
        (uniq[:, 0].astype(np.uint32) << 16)
        | (uniq[:, 1].astype(np.uint32) << 8)
        | uniq[:, 2].astype(np.uint32)
    )
    order = np.argsort(keys)
    skeys = keys[order]
    fk = (
        (sf[:, :, 0].astype(np.uint32) << 16)
        | (sf[:, :, 1].astype(np.uint32) << 8)
        | sf[:, :, 2].astype(np.uint32)
    )
    idx = order[np.searchsorted(skeys, fk)].astype(np.uint8)
    im = Image.fromarray(idx, mode="P")
    im.putpalette(pal.flatten().tolist())
    return im


def encode_lossless_scene_gif(
    frames: list[np.ndarray],
    durations_ms: list[int],
    out_path: Path,
    scale: int = 2,
) -> dict:
    """Encode a single-scene SNES Mode 3 GIF losslessly (global palette if <=256 total, else exact delta local)."""
    uniq = np.unique(np.concatenate([f.reshape(-1, 3) for f in frames], axis=0), axis=0)
    p_imgs: list[Image.Image] = []
    scaled_rgbs: list[np.ndarray] = []

    if len(uniq) <= 256:
        pal = np.zeros((256, 3), dtype=np.uint8)
        pal[: len(uniq)] = uniq
        flat_pal = pal.flatten().tolist()

        keys = (
            (uniq[:, 0].astype(np.uint32) << 16)
            | (uniq[:, 1].astype(np.uint32) << 8)
            | uniq[:, 2].astype(np.uint32)
        )
        order = np.argsort(keys)
        skeys = keys[order]

        for f in frames:
            sf = scale_nearest(f, scale)
            scaled_rgbs.append(sf)
            fk = (
                (sf[:, :, 0].astype(np.uint32) << 16)
                | (sf[:, :, 1].astype(np.uint32) << 8)
                | sf[:, :, 2].astype(np.uint32)
            )
            idx = order[np.searchsorted(skeys, fk)].astype(np.uint8)
            im = Image.fromarray(idx, mode="P")
            im.putpalette(flat_pal)
            p_imgs.append(im)
    else:
        prev_sf: np.ndarray | None = None
        for f in frames:
            sf = scale_nearest(f, scale)
            scaled_rgbs.append(sf)
            p_imgs.append(_frame_to_lossless_p(sf, prev_sf=prev_sf))
            prev_sf = sf

    out_path.parent.mkdir(parents=True, exist_ok=True)
    p_imgs[0].save(
        out_path,
        save_all=True,
        append_images=p_imgs[1:],
        duration=durations_ms,
        loop=0,
        optimize=True,
        disposal=1,
    )

    # Pixel-exact round-trip verification of the written GIF!
    max_diff = verify_gif_roundtrip(out_path, scaled_rgbs)
    assert max_diff == 0, f"Lossless GIF round-trip failed for {out_path.name}: max_diff={max_diff}"

    size_bytes = out_path.stat().st_size
    total_ms = sum(durations_ms)
    return {
        "path": str(out_path.relative_to(ROM_DIR)),
        "width": scaled_rgbs[0].shape[1],
        "height": scaled_rgbs[0].shape[0],
        "frames": len(frames),
        "unique_colors": int(len(uniq)),
        "duration_ms_min": min(durations_ms),
        "duration_ms_max": max(durations_ms),
        "total_duration_s": round(total_ms / 1000.0, 2),
        "avg_fps": round(len(frames) * 1000.0 / total_ms, 2),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "roundtrip_max_diff": max_diff,
    }


def encode_multiscene_showcase_gif(
    segments: list[tuple[list[np.ndarray], list[int]]],
    out_path: Path,
    scale: int = 2,
) -> dict:
    """Encode multi-scene hero showcase GIF preserving exact per-scene 256-color palettes."""
    p_imgs: list[Image.Image] = []
    all_durations: list[int] = []
    all_scaled: list[np.ndarray] = []

    for seg_frames, seg_durs in segments:
        uniq = np.unique(np.concatenate([f.reshape(-1, 3) for f in seg_frames], axis=0), axis=0)
        if len(uniq) <= 256:
            pal = np.zeros((256, 3), dtype=np.uint8)
            pal[: len(uniq)] = uniq
            flat_pal = pal.flatten().tolist()

            keys = (
                (uniq[:, 0].astype(np.uint32) << 16)
                | (uniq[:, 1].astype(np.uint32) << 8)
                | uniq[:, 2].astype(np.uint32)
            )
            order = np.argsort(keys)
            skeys = keys[order]

            for f, d in zip(seg_frames, seg_durs):
                sf = scale_nearest(f, scale)
                all_scaled.append(sf)
                all_durations.append(d)
                fk = (
                    (sf[:, :, 0].astype(np.uint32) << 16)
                    | (sf[:, :, 1].astype(np.uint32) << 8)
                    | sf[:, :, 2].astype(np.uint32)
                )
                idx = order[np.searchsorted(skeys, fk)].astype(np.uint8)
                im = Image.fromarray(idx, mode="P")
                im.putpalette(flat_pal)
                p_imgs.append(im)
        else:
            prev_sf: np.ndarray | None = None
            for f, d in zip(seg_frames, seg_durs):
                sf = scale_nearest(f, scale)
                all_scaled.append(sf)
                all_durations.append(d)
                p_imgs.append(_frame_to_lossless_p(sf, prev_sf=prev_sf))
                prev_sf = sf

    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Use disposal=1 so intra-scene delta transparency works; segment frame 0 overwrites all pixels!
    p_imgs[0].save(
        out_path,
        save_all=True,
        append_images=p_imgs[1:],
        duration=all_durations,
        loop=0,
        optimize=True,
        disposal=1,
    )

    max_diff = verify_gif_roundtrip(out_path, all_scaled)
    assert max_diff == 0, f"Showcase GIF round-trip failed: max_diff={max_diff}"

    size_bytes = out_path.stat().st_size
    total_ms = sum(all_durations)
    return {
        "path": str(out_path.relative_to(ROM_DIR)),
        "width": all_scaled[0].shape[1],
        "height": all_scaled[0].shape[0],
        "frames": len(all_scaled),
        "duration_ms_min": min(all_durations),
        "duration_ms_max": max(all_durations),
        "total_duration_s": round(total_ms / 1000.0, 2),
        "avg_fps": round(len(all_scaled) * 1000.0 / total_ms, 2),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "roundtrip_max_diff": max_diff,
    }


def verify_gif_roundtrip(gif_path: Path, expected_rgbs: list[np.ndarray]) -> int:
    """Decode every frame of the saved GIF and verify exact RGB match against bsnes source."""
    max_diff = 0
    with Image.open(gif_path) as im:
        decoded = [np.array(fr.convert("RGB"), dtype=np.uint8) for fr in ImageSequence.Iterator(im)]
    assert len(decoded) == len(expected_rgbs), (
        f"Frame count mismatch in {gif_path.name}: {len(decoded)} != {len(expected_rgbs)}"
    )
    for idx, (dec, exp) in enumerate(zip(decoded, expected_rgbs)):
        d = int(np.abs(dec.astype(np.int16) - exp.astype(np.int16)).max())
        if d > max_diff:
            max_diff = d
            if d > 0:
                print(f"  [warn] {gif_path.name} frame {idx}: max_diff={d}")
    return max_diff


def save_filmstrip(gif_path: Path, out_png: Path, num_cols: int = 4) -> None:
    """Extract evenly spaced frames from a GIF into a contact-sheet PNG for visual QA."""
    with Image.open(gif_path) as im:
        frames = [fr.convert("RGB") for fr in ImageSequence.Iterator(im)]
    n = len(frames)
    idxs = [int(round(i * (n - 1) / max(1, num_cols - 1))) for i in range(num_cols)]
    w, h = frames[0].size
    strip = Image.new("RGB", (w * num_cols, h))
    for col, idx in enumerate(idxs):
        strip.paste(frames[idx], (col * w, 0))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    strip.save(out_png)


def record_single_scene_360(
    core_path: Path,
    sfc_path: Path,
    scene_idx: int,
    vbl_est: int,
    with_pts_beat: bool = False,
) -> tuple[list[np.ndarray], list[int]]:
    """Capture a seamless 85-frame (360° @ yaw+=3/frame) real-time bsnes spin for one scene."""
    holds: list[str] = []
    t = 20
    for _ in range(scene_idx):
        holds.append(f"{t}:{t + 30}:SELECT")
        t += 62
    # Reset cleanly to (yaw=0, pitch=0, auto_orbit=0) so FPS is live and yaw starts at 000!
    holds.append(f"{t + 10}:{t + 38}:B")
    start_right = t + 60

    if not with_pts_beat:
        # Hold RIGHT for 85 GSU-2 frames (yaw = 0, 3, 6, ..., 252 -> loops seamlessly to 0!)
        end_f = start_right + 92 * vbl_est + 60
        holds.append(f"{start_right}:{end_f}:RIGHT")
        # Start sampling slightly before RIGHT so frame 0 is exact yaw=000!
        samples = [start_right - vbl_est, end_f]
        captured = capture_bsnes_frames(core_path, sfc_path, holds, samples)
        assert len(captured) >= 85, f"Scene {scene_idx}: expected >=85 frames, got {len(captured)}"
        sel = captured[:85]
        ntsc_f = [f for f, _ in sel]
        arrs = [a for _, a in sel]
        durs = compute_smooth_durations_ms(ntsc_f, float(vbl_est))
        return arrs, durs

    # Vision Pro special: seamless 360° spin with live X-button Point Cloud (PTS, ~26.7 FPS!) beat!
    # 40 frames GAUS (~6.4 VBl/f, yaw 0..117) -> press X -> 31 frames PTS (~2.25 VBl/f, yaw 120..210) ->
    # press X -> 14 frames GAUS (yaw 213..252 -> loops seamlessly back to yaw 000 GAUS!).
    x_on = start_right + int(round(40 * 6.38)) - 2
    x_off = x_on + int(round(31 * 2.25)) + 2
    end_f = x_off + 24 * vbl_est + 60
    holds.append(f"{start_right}:{end_f}:RIGHT")
    holds.append(f"{x_on}:{x_on + 12}:X")
    holds.append(f"{x_off}:{x_off + 6}:X")

    samples = [start_right - vbl_est, end_f]
    captured = capture_bsnes_frames(core_path, sfc_path, holds, samples)
    assert len(captured) >= 85, f"Vision Pro PTS: expected >=85 frames, got {len(captured)}"
    sel = captured[:85]
    ntsc_f = [f for f, _ in sel]
    arrs = [a for _, a in sel]
    durs = compute_smooth_durations_ms(ntsc_f, float(vbl_est))
    return arrs, durs


def record_showcase_reel(
    core_path: Path,
    sfc_path: Path,
) -> list[tuple[list[np.ndarray], list[int]]]:
    """Capture all 4 scenes from a SINGLE real cartridge showcase script (SELECT + B + RIGHT + X)."""
    # Build each showcase beat by running the real unified cartridge `snes_3dgs.sfc`
    # with authentic SELECT transitions so HUD numbering reads 01..04 and every scene
    # opens cleanly at front hero pose (yaw=000) before orbiting smoothly.
    segments: list[tuple[list[np.ndarray], list[int]]] = []

    # Beat 1: 01: VISION PRO (26 GAUS frames -> live X -> 24 PTS frames @ ~26.7 FPS -> live X -> 8 GAUS frames)
    x_on = 70 + int(round(26 * 6.38)) - 2
    x_off = x_on + int(round(24 * 2.25)) + 2
    holds0 = [
        "20:48:B",
        "70:520:RIGHT",
        f"{x_on}:{x_on + 12}:X",   # toggle GAUS -> PTS live!
        f"{x_off}:{x_off + 6}:X",  # toggle PTS -> GAUS live!
    ]
    c0 = capture_bsnes_frames(core_path, sfc_path, holds0, [62, 460])
    assert len(c0) >= 58, f"Showcase Vision Pro: got {len(c0)} frames"
    sel0 = c0[:58]
    d0 = compute_smooth_durations_ms([f for f, _ in sel0], 6.4)
    # Give opening hero frame a crisp 350ms beat so viewer locks onto Vision Pro immediately
    d0[0] = 350
    segments.append(([a for _, a in sel0], d0))

    # Beats 2..4: SELECT -> B (hero front yaw=000) -> RIGHT smooth orbit (~135-150°)
    beat_specs = [
        (1, 6, 32),   # 02: ICED BOBA (32 frames @ ~5.9 VBlanks = ~3.1s, 96 yaw = 135°)
        (2, 6, 36),   # 03: MARIO     (36 frames @ ~6.2 VBlanks = ~3.7s, 108 yaw = 152°)
        (3, 5, 36),   # 04: LINK      (36 frames @ ~4.7 VBlanks = ~2.8s, 108 yaw = 152°)
    ]
    for sc_idx, vbl_est, n_frames in beat_specs:
        holds: list[str] = []
        t = 20
        for _ in range(sc_idx):
            holds.append(f"{t}:{t + 30}:SELECT")
            t += 62
        holds.append(f"{t + 10}:{t + 38}:B")
        sr = t + 60
        ef = sr + (n_frames + 8) * vbl_est + 40
        holds.append(f"{sr}:{ef}:RIGHT")
        cap = capture_bsnes_frames(core_path, sfc_path, holds, [sr - vbl_est, ef])
        assert len(cap) >= n_frames, f"Showcase scene {sc_idx}: got {len(cap)} < {n_frames}"
        sel = cap[:n_frames]
        durs = compute_smooth_durations_ms([f for f, _ in sel], float(vbl_est))
        durs[0] = 350
        segments.append(([a for _, a in sel], durs))

    return segments


def main() -> None:
    ap = argparse.ArgumentParser(description="Capture authentic SNES SuperFX 3DGS GIFs from bsnes.")
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_3dgs.sfc"))
    ap.add_argument("--core", default="bsnes", choices=("bsnes", "snes9x"))
    ap.add_argument("--out-dir", default=str(ROM_DIR / "out" / "gifs"))
    ap.add_argument("--scale", type=int, default=2, help="Integer nearest-neighbor scale (1=256x224, 2=512x448)")
    ap.add_argument("--filmstrip-dir", default=None, help="Optional directory to write 4-frame QA filmstrips")
    ap.add_argument("--only", default=None, help="Comma-separated subset: vision_pro,iced_boba,mario,link,showcase")
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    core_path = CORES_DIR / f"{args.core}_libretro.dylib"
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    film_dir = Path(args.filmstrip_dir) if args.filmstrip_dir else None

    if not sfc_path.exists():
        raise FileNotFoundError(f"Missing ROM: {sfc_path}")
    if not core_path.exists():
        raise FileNotFoundError(f"Missing libretro core: {core_path}")
    if not RUNNER.exists():
        raise FileNotFoundError(f"Missing snes_runner binary: {RUNNER}")

    targets = (
        {s.strip() for s in args.only.split(",") if s.strip()}
        if args.only
        else {"vision_pro", "iced_boba", "mario", "link", "showcase"}
    )

    manifest: dict[str, dict] = {}

    single_specs = [
        ("vision_pro", 0, 7, True),
        ("iced_boba", 1, 6, False),
        ("mario", 2, 7, False),
        ("link", 3, 5, False),
    ]

    for slug, sc_idx, vbl_est, pts_beat in single_specs:
        if slug not in targets:
            continue
        print(f"[{args.core}] Capturing {slug}.gif (scene {sc_idx}, pts_beat={pts_beat})...")
        frames, durs = record_single_scene_360(core_path, sfc_path, sc_idx, vbl_est, with_pts_beat=pts_beat)
        out_gif = out_dir / f"{slug}.gif"
        meta = encode_lossless_scene_gif(frames, durs, out_gif, scale=args.scale)
        # If 2x exceeds 600 KB budget, automatically encode at crisp 1x (256x224)
        if meta["size_bytes"] > MAX_SINGLE_GIF_BYTES and args.scale > 1:
            print(f"  {slug}.gif at {args.scale}x was {meta['size_kb']} KB > 600 KB; re-encoding at 1x (256x224)...")
            meta = encode_lossless_scene_gif(frames, durs, out_gif, scale=1)
        assert meta["size_bytes"] <= MAX_SINGLE_GIF_BYTES, (
            f"{slug}.gif ({meta['size_kb']} KB) exceeds 600 KB limit!"
        )
        print(
            f"  -> {out_gif.name}: {meta['width']}x{meta['height']}, {meta['frames']} frames, "
            f"{meta['duration_ms_min']}-{meta['duration_ms_max']} ms ({meta['avg_fps']} FPS), "
            f"{meta['total_duration_s']}s, {meta['size_kb']} KB, {meta['unique_colors']} colors, "
            f"roundtrip_diff={meta['roundtrip_max_diff']}"
        )
        manifest[slug] = meta
        if film_dir:
            save_filmstrip(out_gif, film_dir / f"{slug}_strip.png", num_cols=4)

    if "showcase" in targets:
        print(f"[{args.core}] Capturing snes_3dgs_showcase.gif (all 4 scenes + live X PTS)...")
        segs = record_showcase_reel(core_path, sfc_path)
        out_gif = out_dir / "snes_3dgs_showcase.gif"
        meta = encode_multiscene_showcase_gif(segs, out_gif, scale=args.scale)
        if meta["size_bytes"] > MAX_SHOWCASE_GIF_BYTES and args.scale > 1:
            print(f"  showcase at {args.scale}x was {meta['size_kb']} KB > 2500 KB; re-encoding at 1x...")
            meta = encode_multiscene_showcase_gif(segs, out_gif, scale=1)
        assert meta["size_bytes"] <= MAX_SHOWCASE_GIF_BYTES, (
            f"snes_3dgs_showcase.gif ({meta['size_kb']} KB) exceeds 2500 KB limit!"
        )
        print(
            f"  -> {out_gif.name}: {meta['width']}x{meta['height']}, {meta['frames']} frames, "
            f"{meta['duration_ms_min']}-{meta['duration_ms_max']} ms ({meta['avg_fps']} FPS), "
            f"{meta['total_duration_s']}s, {meta['size_kb']} KB, "
            f"roundtrip_diff={meta['roundtrip_max_diff']}"
        )
        manifest["snes_3dgs_showcase"] = meta
        if film_dir:
            save_filmstrip(out_gif, film_dir / "snes_3dgs_showcase_strip.png", num_cols=6)

    print("Summary:\n" + json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
