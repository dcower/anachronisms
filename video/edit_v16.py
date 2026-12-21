#!/usr/bin/env python3
"""Deterministic v16 Final Grandmaster Ship Master integrator & renderer.

Integrates:
- video/shells.py                  (visual-craft v15/v16: Dieter Rams 3-Up cyan->purple->gold, bright Title count, b27.50 gold sheen)
- video/explainers.py              (explainer-scout v16: dimmed Bar-3 cascade, exact MB swatches, deduped JIT card, emerald Smoke hero)
- video/out/soundtrack_v16.wav     (sound-director v16: 3-stage Solo 386 bar-lock ticks + Outro b27.50 L->R gold shimmer)
- video/data/vmu_bytebeat_riser_v13.wav (matched Blue VMU oscilloscope waveform flipping live at b21.50)
- video/timeline_v16.py            (28.0 bars @ 126.0 BPM = 53.3333 s = 3,200 frames @ 60 fps)
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CLIPS = ROOT / "clips"
DATA_DIR = ROOT / "data"
W = H = 1080
STAGE_H = 948
FPS = 60

# Master Beat-Grid Contract (#514)
BPM = 126.0
BEAT = 60.0 / BPM           # 0.476190476 s
BAR = 4.0 * BEAT            # 1.904761905 s
TOTAL_BARS = 28.0
TOTAL_SEC = TOTAL_BARS * BAR  # 53.333333 s
TOTAL_FRAMES = int(round(TOTAL_SEC * FPS))  # 3200 exact frames

DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v16.wav"
DEFAULT_TIMELINE = ROOT / "timeline_v16.py"
DEFAULT_OUT = ROOT / "out" / "anachronistic_v16.mp4"
PROTECTED_OUTPUTS = {
    f"anachronistic_v{v}.mp4" for v in range(4, 16)
}

TRANS_LEN = {
    "crt_collapse": 3,
    "lcd_wipe": 3,
    "snes_mosaic": 3,
    "sram_glint": 3,
    "audio_relay": 3,
    "bayer_bloom": 3,
    "vmu_swap": 4,
}


@dataclass
class Shot:
    slug: str
    take: str
    src: float
    speed: float = 1.0
    hold: bool = False
    end: float | None = None
    crop: tuple[int, int, int, int] | None = None


@dataclass
class Seg:
    bars: float
    layout: str = "single"
    shots: list[Shot] = field(default_factory=list)
    cuts: list[float] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    header_text: str = ""
    phase_pills: list[tuple[str, tuple[int, int, int]]] = field(default_factory=list)
    caption: str = ""
    spec: str = ""
    platform: str = "SNES"
    top_stamp: str = ""
    stamp_y: int = 46
    trans_in: str = ""
    slam_lines: tuple[str, str] = ("", "")
    slam_variant: str = "default"
    accent: tuple[int, int, int] = (226, 184, 87)


# ---------------------------------------------------------------- clip & audio loading
_range_cache: dict = {}
_meta_cache: dict[str, tuple[int, int, float]] = {}


def probe_clip(path: Path) -> tuple[int, int, float]:
    key = str(path)
    if key in _meta_cache:
        return _meta_cache[key]
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    s = json.loads(out)["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    meta = (int(s["width"]), int(s["height"]), float(a) / float(b))
    _meta_cache[key] = meta
    return meta


def restore_snes_forced_blank(arr: np.ndarray) -> np.ndarray:
    """In-place temporal restoration of SNES extended-VBlank forced-blank (#000000) overscan scanlines.

    NEVER shifts any frame vertically (dy = 0 always!). Restores blinking top (0..20) and bottom (190..223)
    scanlines pixel-exact from the nearest non-blanked frame in the clip — zero vertical shake, zero flicker.
    """
    if arr.ndim != 4 or arr.shape[1] != 224 or arr.shape[2] != 256 or len(arr) < 2:
        return arr
    row_max = arr.max(axis=(2, 3))  # (N, 224)
    band_rows = list(range(0, 21)) + list(range(190, 224))
    band_max = row_max[:, band_rows]  # (N, 55)
    has_signal = band_max.max(axis=0) >= 6
    if not np.any(has_signal):
        return arr
    is_blank = (band_max < 6) & has_signal[None, :]
    if not np.any(is_blank):
        return arr

    out = arr.copy()
    for col_i, r in enumerate(band_rows):
        if not has_signal[col_i]:
            continue
        blank_mask = is_blank[:, col_i]
        if not np.any(blank_mask):
            continue
        valid_idxs = np.flatnonzero(~blank_mask)
        blank_idxs = np.flatnonzero(blank_mask)
        pos = np.searchsorted(valid_idxs, blank_idxs)
        left_idx = valid_idxs[np.clip(pos - 1, 0, len(valid_idxs) - 1)]
        right_idx = valid_idxs[np.clip(pos, 0, len(valid_idxs) - 1)]
        choose_right = np.abs(right_idx - blank_idxs) < np.abs(blank_idxs - left_idx)
        nearest = np.where(choose_right, right_idx, left_idx)
        out[blank_idxs, r, :, :] = arr[nearest, r, :, :]
    return out


def load_range(path: Path, start: float, dur: float) -> np.ndarray:
    key = (str(path), round(start, 3), round(dur, 3))
    if key in _range_cache:
        return _range_cache[key]
    w, h, _ = probe_clip(path)
    raw = subprocess.run(
        [
            "ffmpeg", "-loglevel", "error",
            "-ss", f"{start:.4f}", "-t", f"{dur + 0.15:.4f}",
            "-i", str(path),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True, check=True,
    ).stdout
    n_bytes = w * h * 3
    n_frames = len(raw) // n_bytes
    if n_frames == 0:
        raise RuntimeError(f"Decoded 0 frames from {path} at ss={start:.3f} dur={dur:.3f}")
    arr = np.frombuffer(raw[: n_frames * n_bytes], np.uint8).reshape(n_frames, h, w, 3)
    if w == 256 and h == 224:
        arr = restore_snes_forced_blank(arr)
    _range_cache[key] = arr
    return arr


@lru_cache(None)
def load_wav_stereo(path: str) -> tuple[np.ndarray, int]:
    """Load 16-bit PCM WAV into float32 (N, 2) array normalized to [-1, 1]."""
    with wave.open(path, "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch == 2:
        arr = arr.reshape(-1, 2)
    else:
        arr = np.repeat(arr[:, None], 2, axis=1)
    return arr, sr


@lru_cache(None)
def load_386_steps() -> list[np.ndarray]:
    """Load real 80386 progressive steps (step_00..step_08.bmp @ 64x64 + final.bmp @ 128x128)."""
    steps_dir = CLIPS / "persian386" / "steps"
    frames: list[np.ndarray] = []
    for k in range(9):
        im = Image.open(steps_dir / f"step_{k:02d}.bmp").convert("RGB")
        im = im.resize((128, 128), Image.NEAREST)
        frames.append(np.array(im, dtype=np.uint8))
    final_im = Image.open(steps_dir / "final.bmp").convert("RGB")
    frames.append(np.array(final_im, dtype=np.uint8))
    return frames


def persian386_step_at(t_norm: float, static_end: float = 0.14, hold_start: float = 0.78) -> tuple[np.ndarray, int, str, bool]:
    """Return (128x128 RGB frame, step_idx 0..8, step_label, hdd_blink) for 386 progressive denoising.

    Front-loads ~0.40s crisp RGB static (step_00 across 0.00..0.14) before stepping cleanly through
    step_01..step_08 (0.14..0.78) and holding crisp 128x128 final (0.78..1.00) in sync with cascading 8 MB bars!
    """
    steps = load_386_steps()
    t = max(0.0, min(1.0, t_norm))
    if t >= hold_start:
        return steps[9], 8, "SR 128x128 · DONE", False
    hdd_blink = (int(t * 48) % 2) == 0
    if t < static_end:
        return steps[0], 0, "STEP 00/08", hdd_blink
    frac = (t - static_end) / max(1e-6, hold_start - static_end)
    idx = 1 + min(7, int(frac * 8))
    return steps[idx], idx, f"STEP {idx:02d}/08", hdd_blink


def shot_frames(shot: Shot, n_out: int) -> list[np.ndarray]:
    """Extract exact n_out RGB frames for a Shot, respecting speed, hold, and optional end clamp."""
    if shot.slug == "persian386" and shot.take == "steps":
        steps = load_386_steps()
        s0 = max(0, min(9, int(round(shot.src))))
        span = max(1, 10 - s0)
        if s0 == 0:
            # Title Triptych post-slide-in RGB static (t <= 0.28 = ~0.53s clearly visible after 10f slide-in!),
            # then live denoise step_01..step_08 across 0.28..0.82 -> crisp 128x128 final cat across 0.82..1.00!
            out_steps: list[np.ndarray] = []
            for i in range(n_out):
                t = i / max(1, n_out - 1)
                if t <= 0.28:
                    out_steps.append(steps[0])
                elif t >= 0.82:
                    out_steps.append(steps[9])
                else:
                    idx = 1 + min(7, int(((t - 0.28) / (0.82 - 0.28)) * 8))
                    out_steps.append(steps[idx])
            return out_steps
        return [steps[min(9, s0 + int((i / max(1, n_out - 1)) * span))] for i in range(n_out)]

    path = CLIPS / shot.slug / shot.take
    _, _, fps = probe_clip(path)
    dur = n_out / FPS
    if shot.hold:
        need = max(0.05, 2.0 / fps)
        arr = load_range(path, shot.src, need)
        return [arr[0]] * n_out

    max_src_span = dur * shot.speed
    if shot.end is not None:
        max_src_span = min(max_src_span, max(0.05, shot.end - shot.src))
    arr = load_range(path, shot.src, max_src_span + 0.05)
    max_idx = len(arr) - 1
    if shot.end is not None:
        clamp_idx = int(round(max(0.0, shot.end - shot.src) * fps))
        max_idx = min(max_idx, clamp_idx)

    return [
        arr[min(int((i / FPS) * shot.speed * fps), max_idx)]
        for i in range(n_out)
    ]


def platform_of(slug: str) -> str:
    if slug.startswith("vmu"):
        return "VMU"
    if slug == "persian386":
        return "386"
    return "SNES"


def kick_beat_pulse(global_frame: int) -> float:
    """Subtle kick-locked pulse (0..1) active during driving electro acts (0..15 and 23.5..26.5 bars)."""
    t_sec = global_frame / FPS
    bar_pos = t_sec / BAR
    if not (bar_pos < 15.0 or (23.5 <= bar_pos < 26.5)):
        return 0.0
    beat_phase = (t_sec / BEAT) % 1.0
    if beat_phase >= 0.22:
        return 0.0
    return float((1.0 - beat_phase / 0.22) ** 2)


# ---------------------------------------------------------------- transitions & rendering
def apply_transition(shells, trans_name: str, prev_frame: np.ndarray, curr_frame: np.ndarray, k: int) -> np.ndarray:
    n_t = TRANS_LEN.get(trans_name, 3)
    p = (k + 0.5) / n_t
    if trans_name == "crt_collapse":
        return shells.trans_crt_collapse(prev_frame, curr_frame, k)
    if trans_name == "lcd_wipe":
        return shells.trans_lcd_wipe(prev_frame, curr_frame, k)
    if trans_name == "snes_mosaic":
        return shells.trans_snes_mosaic(prev_frame, curr_frame, k)
    if trans_name == "sram_glint":
        return shells.trans_sram_glint(prev_frame, curr_frame, p)
    if trans_name == "audio_relay":
        return shells.trans_audio_relay(prev_frame, curr_frame, p)
    if trans_name == "vmu_swap":
        return shells.trans_vmu_swap(prev_frame, curr_frame, p)
    if trans_name == "bayer_bloom":
        return shells.trans_bayer_bloom(prev_frame, curr_frame, p)
    return curr_frame


def render_segment(seg: Seg, seg_f0: int, n: int, shells, explainers):
    """Yield exact n RGB (1080, 1080, 3) uint8 frames for seg."""
    if seg.layout == "title_triptych":
        streams = [shot_frames(s, n) for s in seg.shots]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            yield shells.render_title_triptych([st[i] for st in streams], t_norm)
        return

    if seg.layout == "slam_card":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            yield shells.render_slam_card(
                seg.slam_lines[0], seg.slam_lines[1],
                accent=seg.accent, variant=seg.slam_variant, t_norm=t_norm,
            )
        return

    if seg.layout == "outro_wall":
        streams = [shot_frames(s, n) for s in seg.shots]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            yield shells.render_outro_wall([st[i] for st in streams], t_norm)
        return

    if seg.layout == "explainer_3dgs":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_3dgs(t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "explainer_jit":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_jit(t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "explainer_vmu":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_vmu(t_norm, vmu_shell_fn=shells.render_vmu_single)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "cold_open_vmu":
        frames = shot_frames(seg.shots[0], n)
        prev_f = None
        for i in range(n):
            flsh = prev_f is not None and not np.array_equal(frames[i], prev_f)
            prev_f = frames[i]
            icons = ("GAME", "FLSH") if flsh else ("GAME",)
            stage = shells.render_vmu_single(
                frames[i], cx=540, cy=518, scale=8,
                shell_color="smoke", btn_a_down=(i < 6), icons=icons,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "solo_386":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            cat_386, step_idx, _step_lbl, hdd_blink = persian386_step_at(t_norm, static_end=0.14, hold_start=0.78)
            panel = explainers.render_386_wall_panel(t_norm, width=520, height=840)
            stage = shells.render_386_solo_stage(
                cat_386, right_panel=panel,
                step_idx=step_idx, total_steps=8, hdd_blink=hdd_blink,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "vmu_tiles_split":
        frames = shot_frames(seg.shots[0], n)
        prev_f = None
        for i in range(n):
            t_norm = i / max(1, n - 1)
            flsh = prev_f is not None and not np.array_equal(frames[i], prev_f)
            prev_f = frames[i]
            icons = ("GAME", "FLSH") if flsh else ("GAME",)
            panel = explainers.render_vmu_tiles_panel(t_norm, width=548, height=900)
            stage = shells.render_vmu_split_stage(
                frames[i], panel, shell_color="pearl",
                btn_a_down=(i < 6), icons=icons,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "vmu_code_split":
        frames = shot_frames(seg.shots[0], n)
        wav_arr, wav_sr = load_wav_stereo(str(DATA_DIR / "vmu_bytebeat_riser_v13.wav"))
        win_len = 1024
        prev_f = None
        for i in range(n):
            t_norm = i / max(1, n - 1)
            flsh = prev_f is not None and not np.array_equal(frames[i], prev_f)
            prev_f = frames[i]
            icons = ("GAME", "FLSH") if (flsh or t_norm >= 0.505) else ("GAME",)
            s_end = min(len(wav_arr), int(round(((i + 1) / FPS) * wav_sr)))
            s_start = max(0, s_end - win_len)
            chunk = wav_arr[s_start:s_end]
            panel = explainers.render_vmu_code_panel(t_norm, audio_chunk=chunk, width=548, height=900)
            btn_a = (i < 6) or (55 <= i < 61)
            stage = shells.render_vmu_split_stage(
                frames[i], panel, shell_color="blue",
                btn_a_down=btn_a, icons=icons,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "split_3":
        streams = [shot_frames(s, n) for s in seg.shots[:3]]
        hdr = seg.header_text or "3 AI IMAGE MODELS  ·  ALL ON SNES"
        for i in range(n):
            stage = shells.render_split_3(
                [st[i] for st in streams],
                seg.tags[:3],
                header_text=hdr,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "split_2":
        left_frames = shot_frames(seg.shots[0], n)
        right_frames = shot_frames(seg.shots[1], n)
        ltag = seg.tags[0] if len(seg.tags) > 0 else ""
        rtag = seg.tags[1] if len(seg.tags) > 1 else ""
        hdr = seg.header_text or "DIFFUSION VS GAN  ·  BOTH ON SNES"
        for i in range(n):
            stage = shells.render_split_2(
                left_frames[i], right_frames[i],
                left_tag=ltag, right_tag=rtag,
                header_text=hdr,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "quad_2x2":
        beat_frames = [int(round(b * BEAT * FPS)) for b in range(4)]
        streams = [shot_frames(seg.shots[q], max(1, n - beat_frames[q])) for q in range(4)]
        for i in range(n):
            active = sum(1 for bf in beat_frames if i >= bf)
            frames_4 = [
                streams[q][max(0, min(i - beat_frames[q], len(streams[q]) - 1))]
                for q in range(4)
            ]
            ignite = [i - bf for bf in beat_frames]
            stage = shells.render_quad_2x2(frames_4, seg.tags, active_count=active, ignite_frames=ignite)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "vmu_rack":
        streams = [shot_frames(s, n) for s in seg.shots[:3]]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = shells.render_vmu_rack([st[i] for st in streams], t_norm=t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "snes_music":
        shot = seg.shots[0]
        frames = shot_frames(shot, n)
        wav_path = CLIPS / shot.slug / Path(shot.take).parent / "audio.wav"
        wav_arr, wav_sr = load_wav_stereo(str(wav_path))
        win_len = 2048
        for i in range(n):
            t_norm = i / max(1, n - 1)
            t_src = shot.src + (i / FPS) * shot.speed
            s_end = min(len(wav_arr), int(round(t_src * wav_sr)))
            s_start = max(0, s_end - win_len)
            win = wav_arr[s_start:s_end]
            stage = shells.render_snes_music_stage(
                frames[i], win, t_norm=t_norm, punch_zoom=(t_norm >= 0.50),
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "arc_with_strip":
        frames = shot_frames(seg.shots[0], n)
        bg_base = shells.stage_bg("SNES", STAGE_H, W).copy()
        bg_im = Image.fromarray(bg_base)
        bd = ImageDraw.Draw(bg_im)
        bd.rounded_rectangle([140, 14, 940, 734], radius=14, fill=(24, 28, 36), outline=(84, 94, 114), width=2)
        bd.rectangle([152, 46, 928, 726], fill=(10, 12, 16), outline=(56, 64, 80), width=1)
        sfc_cols = [(217, 56, 58), (229, 184, 34), (43, 100, 196), (40, 150, 82)]
        for ci, col in enumerate(sfc_cols):
            px = 160 + ci * 18
            bd.polygon([(px + 4, 24), (px + 16, 24), (px + 12, 38), (px, 38)], fill=col)
        bd.text((242, 31), "SNES SUPERFX · AI WRITES & TESTS PUZZLE CODE LIVE",
                font=shells.font(shells.F_MONO_BOLD, 16), fill=(176, 184, 200), anchor="lm")
        bg_arc = np.array(bg_im)

        for i in range(n):
            t_norm = i / max(1, n - 1)
            if t_norm < 0.7667:
                strip_t = t_norm * (0.56 / 0.7667)
            else:
                strip_t = 0.56 + (t_norm - 0.7667) * (0.44 / 0.2333)
            strip = explainers.render_arc_strip(strip_t, width=1024, height=176)
            stage = bg_arc.copy()
            up = frames[i].repeat(3, axis=0).repeat(3, axis=1).astype(np.float32)
            up[2::3, :] *= 0.90
            stage[50:722, 156:924] = np.clip(up, 0, 255).astype(np.uint8)
            stage[752:928, 28:1052] = strip
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)
        return

    if seg.layout == "cold_open_3dgs":
        k = len(seg.shots)
        bounds_f = [0] + [int(round(b * BEAT * FPS)) for b in seg.cuts] + [n]
        streams = [shot_frames(seg.shots[j], max(1, bounds_f[j + 1] - bounds_f[j])) for j in range(k)]
        for i in range(n):
            j = max(jj for jj in range(k) if bounds_f[jj] <= i)
            local_i = min(i - bounds_f[j], len(streams[j]) - 1)
            t_norm = i / max(1, n - 1)
            shot = seg.shots[j]
            if shot.crop is not None:
                # Identical clean backdrop framing (10, 2, 6) across BOTH Shot 0 (Active FX:LIGHT Hero Mario)
                # and Shot 1 (Sub-Pixel 0-Jump Frontal Shatter) -> zero scale pop + crisp cap headroom!
                src_f = streams[j][local_i]
                x0, y0, x1, y1 = shot.crop
                sub = src_f[y0:y1, x0:x1]
                sh, sw = sub.shape[:2]
                bg_rgb = np.median(sub[1:5, 1:9], axis=(0, 1)).astype(np.uint8)
                pad_t, pad_b, pad_lr = 10, 2, 6
                buf = np.empty((sh + pad_t + pad_b, sw + 2 * pad_lr, 3), dtype=np.uint8)
                buf[:, :] = bg_rgb
                buf[pad_t : pad_t + sh, pad_lr : pad_lr + sw] = sub
                stage = shells.render_macro(buf, (0, 0, buf.shape[1], buf.shape[0]), lcd=False)
            else:
                stage = shells.render_snes_single(streams[j][local_i], t_norm=t_norm, beat_pulse=kick_beat_pulse(seg_f0 + i))
            stamp = seg.top_stamp if j < 2 else ""
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i + 8, stamp, stamp_y=seg.stamp_y)
        return

    k = len(seg.shots)
    if seg.cuts:
        bounds_f = [0] + [int(round(b * BEAT * FPS)) for b in seg.cuts] + [n]
    else:
        bounds_f = [int(round(n * j / k)) for j in range(k + 1)]
    streams = [
        (shot_frames(seg.shots[j], max(1, bounds_f[j + 1] - bounds_f[j])), platform_of(seg.shots[j].slug))
        for j in range(k)
    ]
    prev_vmu_frame = None
    btn_a_countdown = 6
    for i in range(n):
        j = max(jj for jj in range(k) if bounds_f[jj] <= i)
        local_i = min(i - bounds_f[j], len(streams[j][0]) - 1)
        frame = streams[j][0][local_i]
        plat = streams[j][1]
        t_norm = i / max(1, n - 1)
        pill = seg.phase_pills[j] if j < len(seg.phase_pills) else None
        if plat == "VMU":
            flsh_active = prev_vmu_frame is not None and not np.array_equal(frame, prev_vmu_frame)
            prev_vmu_frame = frame
            icons = ("GAME", "FLSH") if flsh_active else ("GAME",)
            stage = shells.render_vmu_single(
                frame, cx=W // 2, cy=STAGE_H // 2, scale=9,
                variant="smoke", btn_a_down=(btn_a_countdown > 0), icons=icons,
            )
            if btn_a_countdown > 0:
                btn_a_countdown -= 1
        elif plat == "386":
            stage = shells.render_386_crt(frame)
        else:
            stage = shells.render_snes_single(frame, t_norm=t_norm, phase_pill=pill, beat_pulse=kick_beat_pulse(seg_f0 + i))
        prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
        yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp, stamp_y=seg.stamp_y)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", type=Path, default=DEFAULT_TIMELINE)
    ap.add_argument("--audio", type=Path, default=DEFAULT_AUDIO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--copy-latest", action="store_true", help="Copy rendered output to video/out/anachronistic.mp4")
    ap.add_argument("--crf", type=int, default=14)
    ap.add_argument("--preset", type=str, default="slow")
    args = ap.parse_args()

    if args.out.name in PROTECTED_OUTPUTS:
        raise SystemExit(f"Refusing to overwrite protected version {args.out.name}!")

    import explainers
    import shells

    ns = {"Seg": Seg, "Shot": Shot, "BAR": BAR, "BEAT": BEAT, "W": W, "H": H}
    exec(args.timeline.read_text(), ns)
    segs: list[Seg] = ns["TIMELINE"]
    impacts: list[tuple[float, str]] = ns.get("IMPACTS", [])
    impact_secs = [(b * BAR, mode) for b, mode in impacts]

    total_bars = sum(s.bars for s in segs)
    if abs(total_bars - TOTAL_BARS) > 1e-6:
        raise SystemExit(f"Timeline bars={total_bars} != required {TOTAL_BARS}!")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    silent = args.out.with_suffix(".video.mp4")

    ff = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
            "-r", str(FPS), "-i", "-",
            "-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf),
            "-pix_fmt", "yuv420p", "-tune", "animation",
            str(silent),
        ],
        stdin=subprocess.PIPE,
    )

    t0_wall = time.time()
    t_bar = 0.0
    prev_last_frame: np.ndarray | None = None
    total_written = 0

    for si, seg in enumerate(segs):
        f0 = int(round(t_bar * BAR * FPS))
        f1 = int(round((t_bar + seg.bars) * BAR * FPS))
        n = f1 - f0
        t_len = TRANS_LEN.get(seg.trans_in, 0) if seg.trans_in else 0
        for local_i, frame in enumerate(render_segment(seg, f0, n, shells, explainers)):
            if t_len > 0 and prev_last_frame is not None and local_i < t_len:
                out_frame = apply_transition(shells, seg.trans_in, prev_last_frame, frame, local_i)
            else:
                out_frame = frame

            t_global = total_written / FPS
            for hit_s, mode in impact_secs:
                dt = t_global - hit_s
                if 0.0 <= dt < 0.25:
                    out_frame = shells.apply_impact_punch(out_frame, dt, mode)

            if out_frame.shape != (H, W, 3) or out_frame.dtype != np.uint8:
                raise RuntimeError(f"Seg {si} frame {local_i} bad shape/dtype: {out_frame.shape} {out_frame.dtype}")
            ff.stdin.write(out_frame.tobytes())
            prev_last_frame = frame
            total_written += 1
        t_bar += seg.bars
        elapsed = time.time() - t0_wall
        print(f"seg {si + 1:02d}/{len(segs)} [{seg.layout:15s}] done ({t_bar:4.1f}/{TOTAL_BARS:.1f} bars, {total_written}f, {elapsed:.1f}s)", flush=True)

    ff.stdin.close()
    rc = ff.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg video encode failed with rc={rc}")
    if total_written != TOTAL_FRAMES:
        raise RuntimeError(f"Expected {TOTAL_FRAMES} frames, wrote {total_written}")

    if not args.audio.exists():
        raise SystemExit(f"Missing soundtrack: {args.audio}")

    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(silent), "-i", str(args.audio),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-shortest", "-movflags", "+faststart",
            str(args.out),
        ],
        check=True,
    )
    silent.unlink()
    print(f"Wrote {args.out} ({total_written / FPS:.3f}s, {total_written} frames) in {time.time() - t0_wall:.1f}s")

    if args.copy_latest:
        latest = ROOT / "out" / "anachronistic.mp4"
        shutil.copy2(args.out, latest)
        print(f"Copied latest -> {latest}")


if __name__ == "__main__":
    main()
