#!/usr/bin/env python3
"""Deterministic v5 video integrator & renderer for the Anachronistic Computing X launch video.

Integrates:
- video/shells.py         (visual-craft: tactile hardware shells, layouts, industrial spec-plate, 3-frame transitions)
- video/explainers.py     (explainer-scout: 4 real-silicon hardware explainers + Mini-ARC micro-strip)
- video/out/soundtrack_v5.wav (sound-director: 126.0 BPM, 28-bar mastered score w/ diegetic SNES + VMU windows)
- video/timeline_v5.py    (28.0 bars @ 126.0 BPM = 53.3333 s = 3,200 frames @ 60 fps)
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CLIPS = ROOT / "clips"
W = H = 1080
STAGE_H = 948
FPS = 60

# Master Beat-Grid Contract (#514)
BPM = 126.0
BEAT = 60.0 / BPM          # 0.476190476 s
BAR = 4.0 * BEAT           # 1.904761905 s
TOTAL_BARS = 28.0
TOTAL_SEC = TOTAL_BARS * BAR  # 53.333333 s
TOTAL_FRAMES = int(round(TOTAL_SEC * FPS))  # 3200 exact frames

DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v5.wav"
DEFAULT_TIMELINE = ROOT / "timeline_v5.py"
DEFAULT_OUT = ROOT / "out" / "anachronistic_v5.mp4"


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
    caption: str = ""
    spec: str = ""
    platform: str = "SNES"
    top_stamp: str = ""
    trans_in: str = ""
    slam_lines: tuple[str, str] = ("", "")
    accent: tuple[int, int, int] = (226, 184, 87)


# ---------------------------------------------------------------- clip loading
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
    _range_cache[key] = arr
    return arr


@lru_cache(None)
def load_386_steps() -> list[np.ndarray]:
    """Load real 80386 progressive steps (step_00..step_08.bmp @ 64x64 + final.bmp @ 128x128)."""
    steps_dir = CLIPS / "persian386" / "steps"
    frames: list[np.ndarray] = []
    for k in range(9):
        im = Image.open(steps_dir / f"step_{k:02d}.bmp").convert("RGB")
        # Nearest-neighbor 2x to uniform 128x128 so all 10 frames share identical resolution
        im = im.resize((128, 128), Image.NEAREST)
        frames.append(np.array(im, dtype=np.uint8))
    final_im = Image.open(steps_dir / "final.bmp").convert("RGB")
    frames.append(np.array(final_im, dtype=np.uint8))
    return frames


def persian386_step_at(t_norm: float, hold_start: float = 0.825) -> tuple[np.ndarray, str, bool]:
    """Return (128x128 RGB frame, step_label, hdd_blink) for 386 progressive denoising."""
    steps = load_386_steps()
    t = max(0.0, min(1.0, t_norm))
    if t >= hold_start:
        return steps[9], "SR 128x128 · DONE", False
    frac = t / hold_start
    idx = min(8, int(frac * 9))
    # Flicker amber HDD LED rapidly during compute steps
    hdd_blink = (int(t * 48) % 2) == 0
    return steps[idx], f"STEP {idx:02d}/08", hdd_blink


def shot_frames(shot: Shot, n_out: int) -> list[np.ndarray]:
    """Extract exact n_out RGB frames for a Shot, respecting speed, hold, and optional end clamp."""
    if shot.slug == "persian386" and shot.take == "steps":
        steps = load_386_steps()
        out = []
        for i in range(n_out):
            t_norm = i / max(1, n_out - 1)
            # For triptych/outro wall, step smoothly from step_01..step_08 -> final
            idx = min(9, int(t_norm * 10))
            out.append(steps[idx])
        return out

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


# ---------------------------------------------------------------- rendering (wired to shells & explainers)
def apply_transition(shells, trans_name: str, prev_frame: np.ndarray, curr_frame: np.ndarray, k: int) -> np.ndarray:
    if trans_name == "crt_collapse":
        return shells.trans_crt_collapse(prev_frame, curr_frame, k)
    if trans_name == "lcd_wipe":
        return shells.trans_lcd_wipe(prev_frame, curr_frame, k)
    if trans_name == "snes_mosaic":
        return shells.trans_snes_mosaic(prev_frame, curr_frame, k)
    return curr_frame


def render_segment(seg: Seg, seg_f0: int, n: int, shells, explainers):
    """Yield exact n RGB (1080, 1080, 3) uint8 frames for seg."""
    dur = n / FPS

    # Full-frame 1080x1080 layouts (no bottom spec-plate)
    if seg.layout == "title_triptych":
        streams = [shot_frames(s, n) for s in seg.shots]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            frames_3 = [st[i] for st in streams]
            yield shells.render_title_triptych(frames_3, t_norm)
        return

    if seg.layout == "slam_card":
        card = shells.render_slam_card(seg.slam_lines[0], seg.slam_lines[1], accent=seg.accent)
        for _ in range(n):
            yield card
        return

    if seg.layout == "outro_wall":
        streams = [shot_frames(s, n) for s in seg.shots]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            frames_16 = [st[i] for st in streams]
            yield shells.render_outro_wall(frames_16, t_norm)
        return

    # 948x1080 stage layouts composed with industrial bottom spec-plate
    if seg.layout == "explainer_3dgs":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_3dgs(t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "explainer_jit":
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_jit(t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "explainer_vmu":
        # Left: Translucent Smoke VMU driven by real LC8670 LCD frames; Right: Live 512B WRAM X-Ray + OOM Wall
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = explainers.render_explainer_vmu(t_norm, vmu_shell_fn=shells.render_vmu_single)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "diffusion_duel":
        left_frames = shot_frames(seg.shots[0], n)
        for i in range(n):
            t_norm = i / max(1, n - 1)
            cat_386, step_lbl, hdd_blink = persian386_step_at(t_norm, hold_start=0.825)
            strip = explainers.render_explainer_386_strip(t_norm, width=1024, height=232)
            # Render authentic miniature 1991 putty-beige 386 VGA CRT right inside the 512x580 right panel!
            crt_canvas = np.full((552, 512, 3), (10, 12, 17), dtype=np.uint8)
            shells.render_386_crt(
                cat_386, step_label=step_lbl, hdd_blink=hdd_blink,
                cx=256, cy=276, box=296, canvas=crt_canvas,
            )
            left_tag = seg.tags[0] if len(seg.tags) > 0 else "SNES · 188 KB · 64x64"
            right_tag = f"INTEL 386 · 9.3M · {step_lbl}"
            stage = shells.render_split_2(
                left_frames[i], crt_canvas,
                left_tag=left_tag, right_tag=right_tag,
                bottom_strip=strip,
            )
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "split_2":
        left_frames = shot_frames(seg.shots[0], n)
        right_frames = shot_frames(seg.shots[1], n)
        ltag = seg.tags[0] if len(seg.tags) > 0 else ""
        rtag = seg.tags[1] if len(seg.tags) > 1 else ""
        for i in range(n):
            stage = shells.render_split_2(left_frames[i], right_frames[i], left_tag=ltag, right_tag=rtag)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "quad_2x2":
        # 1 quad ignites per beat (beat 0, 1, 2, 3), advancing from its own ignition frame!
        beat_frames = [int(round(b * BEAT * FPS)) for b in range(4)]
        streams = [shot_frames(seg.shots[q], max(1, n - beat_frames[q])) for q in range(4)]
        for i in range(n):
            active = sum(1 for bf in beat_frames if i >= bf)
            frames_4 = []
            for q in range(4):
                local_i = max(0, min(i - beat_frames[q], len(streams[q]) - 1))
                frames_4.append(streams[q][local_i])
            stage = shells.render_quad_2x2(frames_4, seg.tags, active_count=active)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "vmu_rack":
        streams = [shot_frames(s, n) for s in seg.shots[:3]]
        for i in range(n):
            t_norm = i / max(1, n - 1)
            stage = shells.render_vmu_rack([st[i] for st in streams], t_norm=t_norm)
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
        return

    if seg.layout == "arc_with_strip":
        # Exact 3x integer SNES ARC frame (768x672) framed cleanly above the 1024x176 ARC pass@1->12 strip
        # so VERIFIED 72/72! is 100% uncovered and locks on exact bar 15.65 (t_norm=0.7667) with audio chime!
        frames = shot_frames(seg.shots[0], n)
        bg_base = shells.stage_bg("SNES", STAGE_H, W).copy()
        # Machined gunmetal frame around 768x672 viewport centered at (540, 386) -> x: 156..924, y: 50..722
        from PIL import ImageDraw
        bg_im = Image.fromarray(bg_base)
        bd = ImageDraw.Draw(bg_im)
        bd.rounded_rectangle([140, 14, 940, 734], radius=14, fill=(24, 28, 36), outline=(84, 94, 114), width=2)
        bd.rectangle([152, 46, 928, 726], fill=(10, 12, 16), outline=(56, 64, 80), width=1)
        # Iconic 4 SFC color accent pills in top bezel
        sfc_cols = [(217, 56, 58), (229, 184, 34), (43, 100, 196), (40, 150, 82)]
        for ci, col in enumerate(sfc_cols):
            px = 160 + ci * 18
            bd.polygon([(px + 4, 24), (px + 16, 24), (px + 12, 38), (px, 38)], fill=col)
        bd.text((242, 31), "SUPER FX2 · EXECUTION-VERIFIED TEST-TIME SEARCH",
                font=shells.font(shells.F_MONO_BOLD, 16), fill=(176, 184, 200), anchor="lm")
        bg_arc = np.array(bg_im)

        for i in range(n):
            t_norm = i / max(1, n - 1)
            # Remap strip_t so TRY 3: 72/72 (strip_t=0.56) hits exact bar 15.65 (t_norm=0.7667)!
            if t_norm < 0.7667:
                strip_t = t_norm * (0.56 / 0.7667)
            else:
                strip_t = 0.56 + (t_norm - 0.7667) * (0.44 / 0.2333)
            strip = explainers.render_arc_strip(strip_t, width=1024, height=176)
            stage = bg_arc.copy()
            # 3x exact nearest-neighbor (256x224 -> 768x672) + subtle aperture grille
            up = frames[i].repeat(3, axis=0).repeat(3, axis=1).astype(np.float32)
            up[2::3, :] *= 0.90
            stage[50:722, 156:924] = np.clip(up, 0, 255).astype(np.uint8)
            # Paste 1024x176 ARC strip cleanly below with 18px gap (y=752..928)
            stage[752:928, 28:1052] = strip
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)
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
                stage = shells.render_macro(streams[j][local_i], shot.crop, lcd=False)
                stamp = seg.top_stamp
            else:
                stage = shells.render_snes_single(streams[j][local_i], t_norm=t_norm)
                stamp = ""
            prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
            yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, stamp)
        return

    # Default: "single" (supports multi-shot beat cuts + automatic VMU button-A press / FLSH detection!)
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
    btn_a_countdown = 6  # depress A button for first 6 frames of VMU shot
    for i in range(n):
        j = max(jj for jj in range(k) if bounds_f[jj] <= i)
        local_i = min(i - bounds_f[j], len(streams[j][0]) - 1)
        frame = streams[j][0][local_i]
        plat = streams[j][1]
        t_norm = i / max(1, n - 1)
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
            stage = shells.render_snes_single(frame, t_norm=t_norm)
        prog = (seg_f0 + i) / max(1, TOTAL_FRAMES - 1)
        yield shells.compose_frame(stage, seg.caption, seg.spec, seg.platform, prog, i, seg.top_stamp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", type=Path, default=DEFAULT_TIMELINE)
    ap.add_argument("--audio", type=Path, default=DEFAULT_AUDIO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--copy-latest", action="store_true", help="Copy rendered output to video/out/anachronistic.mp4")
    ap.add_argument("--crf", type=int, default=14)
    ap.add_argument("--preset", type=str, default="slow")
    args = ap.parse_args()

    if args.out.name == "anachronistic_v4.mp4":
        raise SystemExit("Refusing to overwrite anachronistic_v4.mp4!")

    import explainers
    import shells

    ns = {"Seg": Seg, "Shot": Shot, "BAR": BAR, "BEAT": BEAT, "W": W, "H": H}
    exec(args.timeline.read_text(), ns)
    segs: list[Seg] = ns["TIMELINE"]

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
        for local_i, frame in enumerate(render_segment(seg, f0, n, shells, explainers)):
            if seg.trans_in and prev_last_frame is not None and local_i < 3:
                out_frame = apply_transition(shells, seg.trans_in, prev_last_frame, frame, local_i)
            else:
                out_frame = frame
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

    # Mux video + mastered stereo WAV -> 48kHz stereo AAC 192k +faststart (no redundant fade/loudnorm!)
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
