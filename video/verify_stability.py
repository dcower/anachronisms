#!/usr/bin/env python3
"""Automated motion-stability, shake, and forced-blank flicker verifier for Anachronistic Computing videos.

Runs as a hard PASS/FAIL gate across v11..v22 renders (exit code 0 = PASS, 1 = FAIL).
Also audits raw capture MKVs (--raw-clips) to catalog SNES extended-VBlank forced-blanking behavior.

Usage:
  uv run --offline -p 3.11 --with numpy --with pillow video/verify_stability.py
  uv run --offline -p 3.11 --with numpy --with pillow video/verify_stability.py video/out/anachronistic_v11.mp4
  uv run --offline -p 3.11 --with numpy --with pillow video/verify_stability.py video/out/anachronistic_v10.mp4 --raw-clips
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
CLIPS_DIR = ROOT / "clips"
DEFAULT_VIDEO = ROOT / "out" / "anachronistic.mp4"

BPM = 126.0
BEAT = 60.0 / BPM
BAR = 4.0 * BEAT
FPS = 60

TRANS_LEN = {
    "crt_collapse": 3,
    "lcd_wipe": 3,
    "snes_mosaic": 3,
    "sram_glint": 3,
    "audio_relay": 3,
    "bayer_bloom": 3,
    "vmu_swap": 6,
    "fade_black": 4,
}

# Impact pulse frame windows (start_offset_f, end_offset_f inclusive around impact frame)
IMPACT_WINDOWS = {
    "shatter": (-1, 6),
    "mixer_go": (-1, 5),
    "arc_pass": (-1, 6),
    "ram_thud": (-1, 5),
    "tube_laser": (-1, 6),
    "boss_boom": (-1, 8),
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
    shots: list = field(default_factory=list)
    cuts: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    phase_pills: list = field(default_factory=list)
    caption: str = ""
    spec: str = ""
    platform: str = "SNES"
    top_stamp: str = ""
    stamp_y: int = 46
    trans_in: str = ""
    slam_lines: tuple = ("", "")
    slam_variant: str = "default"
    accent: tuple = (226, 184, 87)

    def __init__(self, bars: float, **kwargs):
        # Future-proof for v11..v16 adding extra optional Seg kwargs!
        self.bars = bars
        self.layout = kwargs.get("layout", "single")
        self.shots = kwargs.get("shots", [])
        self.cuts = kwargs.get("cuts", [])
        self.tags = kwargs.get("tags", [])
        self.phase_pills = kwargs.get("phase_pills", [])
        self.caption = kwargs.get("caption", "")
        self.spec = kwargs.get("spec", "")
        self.platform = kwargs.get("platform", "SNES")
        self.top_stamp = kwargs.get("top_stamp", "")
        self.stamp_y = kwargs.get("stamp_y", 46)
        self.trans_in = kwargs.get("trans_in", "")
        self.slam_lines = kwargs.get("slam_lines", ("", ""))
        self.slam_variant = kwargs.get("slam_variant", "default")
        self.accent = kwargs.get("accent", (226, 184, 87))
        self.extra = kwargs


def probe_video(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,nb_frames:format=duration",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    info = json.loads(out)
    st = info["streams"][0]
    a, b = st["r_frame_rate"].split("/")
    fps = float(a) / float(b)
    dur = float(info.get("format", {}).get("duration", 0.0) or 0.0)
    return {"w": int(st["width"]), "h": int(st["height"]), "fps": fps, "dur": dur}


def decode_video_rgb(path: Path, max_frames: int | None = None) -> tuple[np.ndarray, dict]:
    meta = probe_video(path)
    cmd = ["ffmpeg", "-loglevel", "error", "-i", str(path)]
    if max_frames is not None:
        cmd += ["-vframes", str(max_frames)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    w, h = meta["w"], meta["h"]
    n = len(raw) // (w * h * 3)
    arr = np.frombuffer(raw[: n * w * h * 3], np.uint8).reshape(n, h, w, 3)
    return arr, meta


# ------------------------------------------------------------------ fast vectorized shift & flicker detectors
def detect_shift_fast(
    prev_gray: np.ndarray,
    curr_gray: np.ndarray,
    max_dy: int = 44,
    max_dx: int = 12,
) -> tuple[int, int, float, float]:
    """Fast 1D-profile pre-screened + exact 2D-verified rigid (dx, dy) displacement detector.

    Returns (best_dx, best_dy, err0, best_err).
    """
    h, w = prev_gray.shape
    my = min(max_dy, max(1, h // 5))
    mx = min(max_dx, max(1, w // 8))
    if h <= 2 * my + 8 or w <= 2 * mx + 8:
        return 0, 0, 0.0, 0.0

    y0, y1 = my, h - my
    x0, x1 = mx, w - mx
    # Quick coarse err0 check (skip near-identical frames immediately!)
    s = 2 if h >= 200 else 1
    ref_s = prev_gray[y0:y1:s, x0:x1:s]
    err0_s = float(np.mean(np.abs(curr_gray[y0:y1:s, x0:x1:s] - ref_s)))
    if err0_s < 1.2:
        return 0, 0, err0_s, err0_s

    # Vectorized 1D vertical projection pre-screen (row mean + row horizontal-gradient energy)
    p_rm = prev_gray[:, x0:x1].mean(axis=1)
    c_rm = curr_gray[:, x0:x1].mean(axis=1)
    p_rg = np.abs(np.diff(prev_gray[:, x0:x1], axis=1)).mean(axis=1)
    c_rg = np.abs(np.diff(curr_gray[:, x0:x1], axis=1)).mean(axis=1)

    p_ref_rm = p_rm[y0:y1]
    p_ref_rg = p_rg[y0:y1]
    base_1d = float(np.mean(np.abs(c_rm[y0:y1] - p_ref_rm)) + np.mean(np.abs(c_rg[y0:y1] - p_ref_rg)))

    dy_scores = []
    for dy in range(-my, my + 1):
        if dy == 0:
            continue
        sc = float(np.mean(np.abs(c_rm[y0 + dy:y1 + dy] - p_ref_rm)) + np.mean(np.abs(c_rg[y0 + dy:y1 + dy] - p_ref_rg)))
        if sc < base_1d * 0.78:
            dy_scores.append((sc, dy))

    # Vectorized 1D horizontal projection pre-screen
    p_cm = prev_gray[y0:y1, :].mean(axis=0)
    c_cm = curr_gray[y0:y1, :].mean(axis=0)
    p_ref_cm = p_cm[x0:x1]
    base_x1d = float(np.mean(np.abs(c_cm[x0:x1] - p_ref_cm)))
    dx_scores = []
    for dx in range(-mx, mx + 1):
        if dx == 0:
            continue
        sc = float(np.mean(np.abs(c_cm[x0 + dx:x1 + dx] - p_ref_cm)))
        if sc < base_x1d * 0.72:
            dx_scores.append((sc, dx))

    if not dy_scores and not dx_scores:
        return 0, 0, err0_s, err0_s

    # Verify top candidates at full 1px 2D accuracy!
    ref = prev_gray[y0:y1, x0:x1]
    err0 = float(np.mean(np.abs(curr_gray[y0:y1, x0:x1] - ref)))
    best_err = err0
    best_dx, best_dy = 0, 0

    dy_scores.sort()
    for _, dy in dy_scores[:4]:
        for ddy in (dy - 1, dy, dy + 1):
            if ddy == 0 or abs(ddy) > my:
                continue
            e = float(np.mean(np.abs(curr_gray[y0 + ddy:y1 + ddy, x0:x1] - ref)))
            if e < best_err:
                best_err = e
                best_dx, best_dy = 0, ddy

    dx_scores.sort()
    for _, dx in dx_scores[:3]:
        for ddx in (dx - 1, dx, dx + 1):
            if ddx == 0 or abs(ddx) > mx:
                continue
            e = float(np.mean(np.abs(curr_gray[y0:y1, x0 + ddx:x1 + ddx] - ref)))
            if e < best_err:
                best_err = e
                best_dx, best_dy = ddx, 0

    return best_dx, best_dy, err0, best_err


def count_black_bars(rgb_frame: np.ndarray, thresh: int = 8) -> tuple[int, int]:
    """Count consecutive pure/near-black scanlines from top and bottom of an RGB ROI."""
    w = rgb_frame.shape[1]
    sl = rgb_frame[:, 4:w - 4] if w > 24 else rgb_frame
    row_max = sl.max(axis=(1, 2))
    h = len(row_max)
    active = np.flatnonzero(row_max >= thresh)
    if len(active) == 0:
        return h, h
    top = int(active[0])
    bot = int(h - 1 - active[-1])
    return top, bot


# ------------------------------------------------------------------ raw clip audit
def audit_raw_clips(include_music_long: bool = False) -> list[dict]:
    """Audit all raw MKV captures under video/clips/ for forced-blank black-bar flicker, dropouts, and jitter."""
    skip_dirs = set() if include_music_long else {"boss", "forest", "overworld", "starlight", "water"}
    mkvs = []
    for p in sorted(CLIPS_DIR.rglob("*.mkv")):
        rel = p.relative_to(CLIPS_DIR)
        if rel.parts[0] == "music" and len(rel.parts) >= 2 and rel.parts[1] in skip_dirs:
            continue
        if "probe" in rel.parts:
            continue
        mkvs.append((rel, p))

    results = []
    print(f"\n{'=' * 98}")
    print(f"RAW CLIP STABILITY & FORCED-BLANK FLICKER AUDIT ({len(mkvs)} clips)")
    print(f"{'=' * 98}")
    print(f"{'Clip':34s} | {'Res':9s} | {'Frames':6s} | {'TopBlk range':12s} | {'BotBlk range':12s} | {'Toggles(T/B)':12s} | {'Jumps':5s} | {'Blacks':6s}")
    print("-" * 98)

    for rel, path in mkvs:
        arr, meta = decode_video_rgb(path)
        n, h, w, _ = arr.shape
        top_bars = np.zeros(n, dtype=np.int32)
        bot_bars = np.zeros(n, dtype=np.int32)
        full_black = np.zeros(n, dtype=bool)
        for i in range(n):
            tb, bb = count_black_bars(arr[i], thresh=8)
            if tb == h:
                full_black[i] = True
                top_bars[i] = -1
                bot_bars[i] = -1
            else:
                top_bars[i] = tb
                bot_bars[i] = bb

        valid_idx = np.where(~full_black)[0]
        if len(valid_idx) == 0:
            results.append({"clip": str(rel), "frames": n, "status": "ALL_BLACK"})
            continue
        f_start = int(valid_idx[0])
        post_blacks = [int(i) for i in range(f_start + 1, n) if full_black[i]]

        t_valid = top_bars[valid_idx]
        b_valid = bot_bars[valid_idx]
        t_min, t_max = int(t_valid.min()), int(t_valid.max())
        b_min, b_max = int(b_valid.min()), int(b_valid.max())

        t_toggles = 0
        b_toggles = 0
        b_modes: dict[int, int] = {}
        t_modes: dict[int, int] = {}
        prev_tb, prev_bb = None, None
        first_b_toggle_t = None
        for i in range(f_start, n):
            if full_black[i]:
                continue
            tb, bb = int(top_bars[i]), int(bot_bars[i])
            t_modes[tb] = t_modes.get(tb, 0) + 1
            b_modes[bb] = b_modes.get(bb, 0) + 1
            if prev_tb is not None and abs(tb - prev_tb) >= 4:
                t_toggles += 1
            if prev_bb is not None and abs(bb - prev_bb) >= 4:
                b_toggles += 1
                if first_b_toggle_t is None:
                    first_b_toggle_t = i / meta["fps"]
            prev_tb, prev_bb = tb, bb

        raw_jumps = []
        if h >= 128:
            gray = arr.mean(axis=3, dtype=np.float32)
            for i in range(f_start + 1, n):
                if full_black[i] or full_black[i - 1]:
                    continue
                dx, dy, e0, eb = detect_shift_fast(gray[i - 1], gray[i], max_dy=24, max_dx=8)
                if (abs(dy) >= 2 or abs(dx) >= 2) and eb < e0 * 0.45 and (e0 - eb) >= 3.0 and eb < 10.0:
                    raw_jumps.append((i, round(i / meta["fps"], 3), dx, dy, round(e0, 2), round(eb, 2)))

        top_b_modes = sorted(b_modes.items(), key=lambda kv: -kv[1])[:4]
        top_t_modes = sorted(t_modes.items(), key=lambda kv: -kv[1])[:4]
        flag = ""
        if b_toggles >= 4 or t_toggles >= 4:
            flag = " <-- FLICKER!"
        if len(raw_jumps) >= 2:
            flag += " <-- RAW_JUMP!"
        print(
            f"{str(rel):34s} | {w:3d}x{h:<4d} | {n:6d} | "
            f"{t_min:3d}..{t_max:<3d} ({len(t_modes):2d}) | "
            f"{b_min:3d}..{b_max:<3d} ({len(b_modes):2d}) | "
            f"{t_toggles:5d}/{b_toggles:<6d} | {len(raw_jumps):5d} | {len(post_blacks):6d}{flag}"
        )
        results.append({
            "clip": str(rel),
            "res": f"{w}x{h}",
            "fps": round(meta["fps"], 3),
            "frames": n,
            "boot_black_frames": f_start,
            "post_boot_blacks": len(post_blacks),
            "top_range": [t_min, t_max],
            "bot_range": [b_min, b_max],
            "top_modes": top_t_modes,
            "bot_modes": top_b_modes,
            "top_toggles": t_toggles,
            "bot_toggles": b_toggles,
            "first_bot_toggle_s": round(first_b_toggle_t, 2) if first_b_toggle_t is not None else None,
            "raw_jumps": raw_jumps[:10],
            "raw_jump_count": len(raw_jumps),
        })

    return results


# ------------------------------------------------------------------ rendered video audit
def auto_find_timeline(video_path: Path) -> Path | None:
    m = re.search(r"anachronistic_(v\d+)\.mp4$", video_path.name)
    if m:
        cand = ROOT / f"timeline_{m.group(1)}.py"
        if cand.exists():
            return cand
    cands = sorted(ROOT.glob("timeline_v*.py"), key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)))
    return cands[-1] if cands else None


def load_timeline(
    tl_path: Path,
    n_frames: int | None = None,
    fps: float = 60.0,
) -> tuple[list[Seg], list[tuple[float, str]], float]:
    src = tl_path.read_text()
    # Pre-scan timeline_v*.py (and sibling edit_v*.py if needed) for explicit BPM before exec
    m_bpm = re.search(r"(?m)^\s*BPM\s*=\s*([0-9]+(?:\.[0-9]+)?)\b", src)
    bpm_explicit = m_bpm is not None
    detected_bpm = float(m_bpm.group(1)) if m_bpm else BPM
    if not bpm_explicit:
        m_ver = re.search(r"timeline_(v\d+)\.py$", tl_path.name)
        if m_ver:
            edit_cand = tl_path.parent / f"edit_{m_ver.group(1)}.py"
            if edit_cand.exists():
                m_ebpm = re.search(r"(?m)^\s*BPM\s*=\s*([0-9]+(?:\.[0-9]+)?)\b", edit_cand.read_text())
                if m_ebpm:
                    detected_bpm = float(m_ebpm.group(1))
                    bpm_explicit = True

    beat_s = 60.0 / detected_bpm
    bar_s = 4.0 * beat_s
    ns = {"Seg": Seg, "Shot": Shot, "BAR": bar_s, "BEAT": beat_s, "W": 1080, "H": 1080}
    exec(src, ns)
    bpm = float(ns.get("BPM", detected_bpm))
    segs: list[Seg] = ns["TIMELINE"]

    # Safety fallback: if BPM wasn't explicitly declared and total duration disagrees with default 126 BPM, infer it
    if not bpm_explicit and n_frames and fps > 0 and segs:
        total_bars = sum(s.bars for s in segs)
        actual_dur = n_frames / fps
        expected_dur = total_bars * (240.0 / bpm)
        if total_bars > 0 and abs(expected_dur - actual_dur) > 0.5:
            bpm = round(total_bars * 240.0 / actual_dur, 4)

    return segs, ns.get("IMPACTS", []), bpm


def segment_rois(seg: Seg) -> list[tuple[str, tuple[int, int, int, int], bool]]:
    """Return list of (roi_name, (x0, y0, x1, y1), check_black_bars) for a segment layout."""
    lay = seg.layout
    if lay == "single":
        is_snes = (seg.platform == "SNES")
        return [("pvm_main", (40, 56, 1040, 922), is_snes)]
    if lay == "cold_open_3dgs":
        return [("macro_stage", (32, 92, 1048, 932), False)]
    if lay == "snes_music":
        return [("music_pvm", (72, 48, 1008, 798), True)]
    if lay == "arc_with_strip":
        return [("arc_vp", (162, 54, 918, 718), True)]
    if lay == "diffusion_duel":
        return [
            ("left_snes_diff", (24, 152, 528, 594), True),
            ("right_386_crt", (554, 110, 1054, 620), False),
        ]
    if lay == "split_2":
        s0 = seg.shots[0].slug if len(seg.shots) > 0 else "left"
        s1 = seg.shots[1].slug if len(seg.shots) > 1 else "right"
        l_snes = not (s0.startswith("vmu") or s0 == "persian386")
        r_snes = not (s1.startswith("vmu") or s1 == "persian386")
        return [
            (f"split2_L_{s0}", (24, 274, 528, 714), l_snes),
            (f"split2_R_{s1}", (552, 274, 1056, 714), r_snes),
        ]
    if lay in ("split_3", "snes_3up"):
        # 3 side-by-side SNES panels across 1080px width (~340px each)
        return [
            ("split3_left", (24, 260, 344, 680), True),
            ("split3_mid", (376, 260, 704, 680), True),
            ("split3_right", (736, 260, 1056, 680), True),
        ]
    if lay == "quad_2x2":
        qw, qh, gap = 512, 448, 12
        x0, y0 = 22, 20
        rois = []
        for q in range(4):
            r, col = divmod(q, 2)
            qx = x0 + col * (qw + gap)
            qy = y0 + r * (qh + gap)
            tag = seg.tags[q].split("·")[0].split("•")[0].strip() if q < len(seg.tags) else f"q{q}"
            rois.append((f"quad{q}_{tag[:16]}", (qx + 20, qy + 34, qx + qw - 20, qy + qh - 6), True))
        return rois
    if lay == "title_triptych":
        # Support both v10 [SNES | 386 | VMU] and v11+ chronological [386 | SNES | VMU]
        s0 = seg.shots[0].slug if len(seg.shots) > 0 else ""
        s1 = seg.shots[1].slug if len(seg.shots) > 1 else ""
        c0_snes = bool(s0 and not s0.startswith("vmu") and s0 != "persian386")
        c1_snes = bool(s1 and not s1.startswith("vmu") and s1 != "persian386")
        return [
            (f"trip_col0_{s0 or 'c0'}", (14, 92, 346, 358), c0_snes),
            (f"trip_col1_{s1 or 'c1'}", (374, 92, 706, 358), c1_snes),
            ("trip_col2_vmu", (736, 117, 1064, 333), False),
        ]
    if lay in ("solo_386", "pc386_solo"):
        return [
            ("solo_386_crt", (30, 120, 500, 760), False),
            ("solo_386_wall", (536, 56, 1052, 892), False),
        ]
    if lay == "outro_wall":
        cell_w, cell_h, gap = 264, 240, 6
        x_start, y_start = 3, 51
        rois = []
        for i in range(16):
            r, col = divmod(i, 4)
            cx0 = x_start + col * (cell_w + gap)
            cy0 = y_start + r * (cell_h + gap)
            slug = seg.shots[i].slug if i < len(seg.shots) else f"c{i:02d}"
            is_snes = not (slug.startswith("vmu") or slug == "persian386")
            rois.append((f"cell{i:02d}_{slug}", (cx0 + 6, cy0 + 8, cx0 + cell_w - 6, cy0 + cell_h - 8), is_snes))
        return rois
    if lay in ("explainer_vmu", "vmu_tiles_split", "vmu_code_split"):
        return [
            ("vmu_left", (80, 140, 428, 480), False),
            ("panel_right", (510, 30, 1046, 918), False),
        ]
    if lay == "vmu_rack":
        return [("vmu_rack_stage", (40, 260, 1040, 740), False)]
    if lay in ("explainer_3dgs", "explainer_jit", "explainer_386", "pc386_solo", "slam_card"):
        return [(lay, (30, 30, 1050, 920), False)]
    return [(lay or "full_stage", (30, 30, 1050, 920), seg.platform == "SNES")]


def build_whitelist(segs: list[Seg], impacts: list[tuple[float, str]], total_frames: int, bar_sec: float, beat_sec: float) -> set[int]:
    """Build set of frames where global/local motion is an intentional cut, transition, or impact punch."""
    wl: set[int] = set()

    def mark(f0: int, f1: int):
        for f in range(max(0, f0), min(total_frames, f1 + 1)):
            wl.add(f)

    t_bar = 0.0
    for seg in segs:
        f0 = int(round(t_bar * bar_sec * FPS))
        f1 = int(round((t_bar + seg.bars) * bar_sec * FPS))
        n = f1 - f0

        t_len = TRANS_LEN.get(seg.trans_in, 3) if seg.trans_in else 0
        if seg.trans_in == "fade_black":
            mark(f0 - 1, f0 + t_len + 2)
        else:
            mark(f0, f0 + max(1, t_len + 1))

        for b in seg.cuts:
            cf = f0 + int(round(b * beat_sec * FPS))
            mark(cf - 1, cf + 2)

        if seg.layout == "title_triptych":
            mark(f0, f0 + 14)
        elif seg.layout == "explainer_3dgs":
            hf = f0 + int(round(0.52 * n))
            mark(hf - 2, hf + 3)
        elif seg.layout == "explainer_jit":
            for tn in (0.34, 0.48, 0.85):
                hf = f0 + int(round(tn * n))
                mark(hf - 2, hf + 3)
        elif seg.layout == "quad_2x2":
            for b in range(4):
                bf = f0 + int(round(b * beat_sec * FPS))
                mark(bf - 1, bf + 4)
        elif seg.layout == "snes_music":
            zf = f0 + int(round(0.50 * n))
            mark(zf - 2, zf + 3)
        elif seg.layout == "slam_card":
            mark(f0, f1)
        elif seg.layout == "vmu_code_split":
            for tn in (0.40, 0.50):
                pf = f0 + int(round(tn * n))
                mark(pf - 2, pf + 3)

        t_bar += seg.bars

    for bar_pos, mode in impacts:
        imp_f = int(round(bar_pos * bar_sec * FPS))
        lo, hi = IMPACT_WINDOWS.get(mode, (-1, 6))
        mark(imp_f + lo, imp_f + hi)

    return wl


def audit_rendered_video(video_path: Path, tl_path: Path | None) -> dict:
    t0_wall = time.time()
    arr, meta = decode_video_rgb(video_path)
    n_frames, h, w, _ = arr.shape
    fps = meta["fps"]

    segs: list[Seg] = []
    impacts: list[tuple[float, str]] = []
    bpm = BPM
    if tl_path and tl_path.exists():
        segs, impacts, bpm = load_timeline(tl_path, n_frames=n_frames, fps=fps)
    else:
        segs = [Seg(bars=n_frames / (BAR * fps), layout="single", caption="FULL_VIDEO")]

    beat_sec = 60.0 / bpm
    bar_sec = 4.0 * beat_sec
    wl = build_whitelist(segs, impacts, n_frames, bar_sec, beat_sec)

    print(f"\n{'=' * 106}")
    print(f"RENDERED VIDEO STABILITY & FLICKER GATE: {video_path.name}")
    print(f"Stream: {w}x{h} @ {fps:.2f} fps | {n_frames} frames ({n_frames/fps:.3f}s) | {bpm:.2f} BPM | Timeline: {tl_path.name if tl_path else 'none'}")
    print(f"{'=' * 106}")

    all_shakes: list[dict] = []
    all_flickers: list[dict] = []
    all_blackouts: list[dict] = []
    seg_summaries: list[dict] = []

    t_bar = 0.0
    for si, seg in enumerate(segs):
        f0 = int(round(t_bar * bar_sec * FPS))
        f1 = min(n_frames, int(round((t_bar + seg.bars) * bar_sec * FPS)))
        if f0 >= n_frames:
            break
        rois = segment_rois(seg)
        seg_shakes = []
        seg_flickers = []
        seg_blacks = []
        max_dup_run = 0
        dup_run = 0
        unique_frames = 1

        for rname, (x0, y0, x1, y1), check_bars in rois:
            rf_end = f1
            if seg.layout == "outro_wall":
                cell_idx = int(rname[4:6])
                if 4 <= cell_idx <= 11:
                    rf_end = min(f1, f0 + int(round(0.13 * (f1 - f0))))
            if rf_end - f0 < 4:
                continue

            sub_rgb = arr[f0:rf_end, y0:y1, x0:x1]
            sub_gray = sub_rgb.mean(axis=3, dtype=np.float32)
            rn, rh, rw = sub_gray.shape

            if rname == rois[0][0]:
                for k in range(1, rn):
                    if float(np.mean(np.abs(sub_gray[k] - sub_gray[k - 1]))) < 0.08:
                        dup_run += 1
                        max_dup_run = max(max_dup_run, dup_run)
                    else:
                        dup_run = 0
                        unique_frames += 1

            max_dy = min(44, max(12, rh // 6))
            max_dx = min(14, max(6, rw // 12))
            hud_h = max(8, int(rh * 0.14))

            # 1) Unintended vertical/horizontal shake detection
            for k in range(1, rn):
                gf = f0 + k
                if gf in wl or (gf - 1) in wl:
                    continue
                if seg.layout == "quad_2x2":
                    q_idx = int(rname[4])
                    if gf <= f0 + int(round(q_idx * beat_sec * FPS)) + 4:
                        continue
                g_prev = sub_gray[k - 1]
                g_curr = sub_gray[k]
                if seg.layout == "outro_wall" and (k / max(1, f1 - f0)) >= 0.13:
                    m_p = float(g_prev.mean()) + 1e-3
                    m_c = float(g_curr.mean()) + 1e-3
                    if m_c < 8.0:
                        continue
                    g_curr = g_curr * (m_p / m_c)

                dx, dy, e0, eb = detect_shift_fast(g_prev, g_curr, max_dy=max_dy, max_dx=max_dx)
                if (abs(dy) >= 2 or abs(dx) >= 2) and eb < e0 * 0.62 and (e0 - eb) >= 2.0 and eb < 14.0:
                    y_pad = abs(dy)
                    x_pad = abs(dx)
                    hud_ok = False
                    if y_pad + hud_h < rh and x_pad + 8 < rw:
                        top_ref = g_prev[y_pad:y_pad + hud_h, x_pad:rw - x_pad]
                        top_c0 = g_curr[y_pad:y_pad + hud_h, x_pad:rw - x_pad]
                        top_cs = g_curr[y_pad + dy:y_pad + dy + hud_h, x_pad + dx:rw - x_pad + dx]
                        te0 = float(np.mean(np.abs(top_c0 - top_ref)))
                        tes = float(np.mean(np.abs(top_cs - top_ref)))
                        if te0 >= 2.0 and tes < te0 * 0.55:
                            hud_ok = True
                    if hud_ok or (eb < e0 * 0.40 and (e0 - eb) >= 3.5):
                        ev = {
                            "seg": si + 1,
                            "caption": seg.caption or seg.layout,
                            "layout": seg.layout,
                            "roi": rname,
                            "frame": gf,
                            "t_s": round(gf / fps, 3),
                            "bar": round(gf / (bar_sec * fps), 2),
                            "dx": int(dx),
                            "dy": int(dy),
                            "err0": round(e0, 2),
                            "err_shift": round(eb, 2),
                        }
                        seg_shakes.append(ev)
                        all_shakes.append(ev)

            # 2) Forced-blank black-bar flicker detection (top OR bottom rows toggling #000000)
            if check_bars:
                min_bar_px = max(4, int(round(rh * 0.025)))
                t_bars, b_bars = [], []
                prev_tb, prev_bb = None, None
                t_toggles, b_toggles = 0, 0
                t_events, b_events = [], []
                for k in range(rn):
                    gf = f0 + k
                    if gf in wl:
                        prev_tb, prev_bb = None, None
                        continue
                    if seg.layout == "quad_2x2":
                        q_idx = int(rname[4])
                        if gf <= f0 + int(round(q_idx * beat_sec * FPS)) + 4:
                            prev_tb, prev_bb = None, None
                            continue
                    if seg.layout == "outro_wall" and (k / max(1, f1 - f0)) >= 0.13:
                        break
                    tb, bb = count_black_bars(sub_rgb[k], thresh=6)
                    if tb == rh:
                        if seg.layout != "slam_card":
                            seg_blacks.append({"seg": si + 1, "roi": rname, "frame": gf, "t_s": round(gf / fps, 3)})
                        prev_tb, prev_bb = None, None
                        continue
                    t_bars.append(tb)
                    b_bars.append(bb)
                    if prev_tb is not None and abs(tb - prev_tb) >= min_bar_px:
                        t_toggles += 1
                        t_events.append((gf, round(gf / fps, 3), prev_tb, tb))
                    if prev_bb is not None and abs(bb - prev_bb) >= min_bar_px:
                        b_toggles += 1
                        b_events.append((gf, round(gf / fps, 3), prev_bb, bb))
                    prev_tb, prev_bb = tb, bb

                if t_toggles >= 2 or b_toggles >= 2:
                    fev = {
                        "seg": si + 1,
                        "caption": seg.caption or seg.layout,
                        "layout": seg.layout,
                        "roi": rname,
                        "top_range": [int(min(t_bars)), int(max(t_bars))] if t_bars else [0, 0],
                        "bot_range": [int(min(b_bars)), int(max(b_bars))] if b_bars else [0, 0],
                        "top_toggles": t_toggles,
                        "bot_toggles": b_toggles,
                        "sample_events": (b_events or t_events)[:6],
                    }
                    seg_flickers.append(fev)
                    all_flickers.append(fev)

        all_blackouts.extend(seg_blacks)
        status = "FAIL" if (seg_shakes or seg_flickers or seg_blacks) else "PASS"
        n_seg = f1 - f0
        dy_vals = sorted({abs(e["dy"]) for e in seg_shakes})
        roi_hits = sorted({e["roi"] for e in seg_shakes} | {e["roi"] for e in seg_flickers})
        print(
            f"Seg {si+1:2d} [{status:4s}] b{t_bar:4.1f}-{t_bar+seg.bars:4.1f} ({f0/fps:5.2f}-{f1/fps:5.2f}s) "
            f"| {seg.layout:15s} | {(seg.caption or seg.layout)[:28]:28s} "
            f"| shakes={len(seg_shakes):3d} (|dy|={dy_vals[:4]}) | flkr={len(seg_flickers):2d} | blk={len(seg_blacks):2d}"
            + (f" | ROIs: {', '.join(roi_hits[:4])}" if roi_hits else "")
        )
        seg_summaries.append({
            "seg": si + 1,
            "status": status,
            "bars": [round(t_bar, 2), round(t_bar + seg.bars, 2)],
            "time_s": [round(f0 / fps, 2), round(f1 / fps, 2)],
            "layout": seg.layout,
            "caption": seg.caption or seg.layout,
            "shake_count": len(seg_shakes),
            "flicker_rois": len(seg_flickers),
            "blackouts": len(seg_blacks),
            "unique_frames": unique_frames,
            "total_frames": n_seg,
            "max_dup_run": max_dup_run,
            "rois_affected": roi_hits,
        })
        t_bar += seg.bars

    passed = (len(all_shakes) == 0 and len(all_flickers) == 0 and len(all_blackouts) == 0)
    elapsed = time.time() - t0_wall
    print("-" * 106)
    print(
        f"VERDICT: {'PASS (0 shakes, 0 black-bar flickers, 0 blackouts)' if passed else 'FAIL'} "
        f"| total_shakes={len(all_shakes)} | flicker_rois={len(all_flickers)} | blackouts={len(all_blackouts)} "
        f"| scanned {n_frames} frames in {elapsed:.1f}s"
    )
    if all_shakes:
        print("\n--- SAMPLE SHAKE EVENTS (grouped by Seg + ROI) ---")
        by_key: dict[tuple[int, str], list[dict]] = {}
        for ev in all_shakes:
            by_key.setdefault((ev["seg"], ev["roi"]), []).append(ev)
        for (s_id, rname), evs in sorted(by_key.items()):
            dys = sorted({e["dy"] for e in evs})
            dxs = sorted({e["dx"] for e in evs})
            sample_ts = [f"{e['t_s']:.2f}s(dy={e['dy']:+d})" for e in evs[:6]]
            print(f"  Seg {s_id:2d} [{rname:22s}]: {len(evs):3d} jumps | dy={dys} dx={dxs} | first: {', '.join(sample_ts)}")
    if all_flickers:
        print("\n--- BLACK-BAR FLICKER ROIs ---")
        for fev in all_flickers:
            print(
                f"  Seg {fev['seg']:2d} [{fev['roi']:22s}]: top={fev['top_range']}({fev['top_toggles']}x) "
                f"bot={fev['bot_range']}({fev['bot_toggles']}x) | sample={fev['sample_events'][:3]}"
            )
    if all_blackouts:
        print(f"\n--- UNEXPECTED BLACKOUT FRAMES ({len(all_blackouts)}) ---")
        for b in all_blackouts[:10]:
            print(f"  Seg {b['seg']:2d} [{b['roi']}] f={b['frame']} ({b['t_s']:.2f}s)")

    return {
        "video": str(video_path),
        "timeline": str(tl_path) if tl_path else None,
        "bpm": bpm,
        "frames": n_frames,
        "passed": passed,
        "total_shakes": len(all_shakes),
        "total_flicker_rois": len(all_flickers),
        "total_blackouts": len(all_blackouts),
        "segments": seg_summaries,
        "shakes": all_shakes,
        "flickers": all_flickers,
        "blackouts": all_blackouts,
    }


def main():
    ap = argparse.ArgumentParser(description="Hard PASS/FAIL motion-stability & forced-blank flicker verifier.")
    ap.add_argument("video", nargs="?", type=Path, default=DEFAULT_VIDEO, help="Rendered MP4 to verify")
    ap.add_argument("--timeline", type=Path, default=None, help="Optional timeline_v*.py (auto-detected by default)")
    ap.add_argument("--raw-clips", action="store_true", help="Also scan all raw capture MKVs in video/clips/")
    ap.add_argument("--include-music-long", action="store_true", help="Include 67s music style captures in --raw-clips")
    ap.add_argument("--json", type=Path, default=None, help="Optional JSON report output path")
    args = ap.parse_args()

    report: dict = {}
    if args.raw_clips:
        report["raw_clips"] = audit_raw_clips(include_music_long=args.include_music_long)

    tl_path = args.timeline or auto_find_timeline(args.video)
    vid_report = audit_rendered_video(args.video, tl_path)
    report["rendered"] = vid_report

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2))
        print(f"Wrote JSON report -> {args.json}")

    sys.exit(0 if vid_report["passed"] else 1)


if __name__ == "__main__":
    main()
