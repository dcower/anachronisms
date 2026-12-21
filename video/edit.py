#!/usr/bin/env python3
"""Deterministic video editor for the Anachronistic Computing X launch video (v3).

- Authentic hardware frames around each platform (Dreamcast VMU shell, beige 386 CRT, SNES bezel)
- Crisp pixel-art platform icons next to the bottom-bar platform tag
- Exact integer nearest-neighbour scaling for all pixel footage
- Lush WATER soundtrack captured straight from snes_ai_music.sfc in bsnes
"""
from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
W = H = 1080
FPS = 60
BG = (12, 14, 18)
FG = (239, 242, 246)
FG2 = (154, 163, 178)
ACCENT = (226, 184, 87)
LINE = (239, 242, 246, 30)
PILL_BG = (25, 30, 40, 255)
PILL_BORDER = (239, 242, 246, 48)

# Lush Aquatic Ambience-style track captured straight from snes_ai_music.sfc (bsnes)
AUDIO = CLIPS / "music" / "water" / "audio.wav"
BPM = 91.60
BEAT0 = 0.1863
BEAT = 60.0 / BPM
BAR = 4 * BEAT

F_SANS_BOLD = ("/Library/Fonts/GoogleSans-Bold.ttf", 0)
F_SANS = ("/Library/Fonts/GoogleSans-Medium.ttf", 0)
F_MONO = ("/System/Library/Fonts/SFNSMono.ttf", 0)


@lru_cache(None)
def font(spec, size):
    path, idx = spec
    return ImageFont.truetype(path, size, index=idx)


@dataclass
class Shot:
    slug: str
    take: str
    src: float
    speed: float = 1.0
    hold: bool = False


_cache: dict = {}


def load_range(path: Path, start: float, dur: float) -> np.ndarray:
    key = (str(path), round(start, 3), round(dur, 3))
    if key in _cache:
        return _cache[key]
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)],
        capture_output=True, text=True).stdout)
    w, h = probe["streams"][0]["width"], probe["streams"][0]["height"]
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-ss", f"{start:.4f}", "-t", f"{dur + 0.1:.4f}", "-i", str(path),
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    arr = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    _cache[key] = arr
    return arr


def native_fps(path: Path) -> float:
    s = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
         "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True).stdout.strip()
    a, b = s.split("/")
    return float(a) / float(b)


def shot_frames(shot: Shot, dur: float) -> list[np.ndarray]:
    path = CLIPS / shot.slug / shot.take
    fps = native_fps(path)
    n_out = int(round(dur * FPS))
    need = dur * shot.speed if not shot.hold else 1.0 / fps
    arr = load_range(path, shot.src, need)
    return [arr[0 if shot.hold else min(int((i / FPS) * shot.speed * fps), len(arr) - 1)] for i in range(n_out)]


def platform_of(slug: str) -> str:
    if slug.startswith("vmu"):
        return "VMU"
    if slug == "persian386":
        return "386"
    return "SNES"


def upscale(img: np.ndarray, box_w: int, box_h: int, lcd: bool = False) -> np.ndarray:
    h, w = img.shape[:2]
    if w > box_w or h > box_h:
        fit = min(box_w / w, box_h / h)
        nw, nh = max(1, int(w * fit)), max(1, int(h * fit))
        nw -= nw % 2; nh -= nh % 2
        return np.array(Image.fromarray(img).resize((nw, nh), Image.NEAREST))
    s = max(1, min(box_w // w, box_h // h))
    up = img.repeat(s, 0).repeat(s, 1)
    if lcd and s >= 6:
        gap = max(1, s // 10)
        mask = np.ones((h * s, w * s), bool)
        for k in range(gap):
            mask[k::s, :] = False
            mask[:, k::s] = False
        bgcol = np.array(img.reshape(-1, 3).max(0), np.uint8)
        up = np.where(mask[..., None], up, (up * 0.80 + bgcol * 0.20).astype(np.uint8))
    return up


def paste(canvas: np.ndarray, img: np.ndarray, cx: int, cy: int):
    h, w = img.shape[:2]
    x0, y0 = cx - w // 2, cy - h // 2
    x0 -= x0 % 2; y0 -= y0 % 2
    canvas[y0:y0 + h, x0:x0 + w] = img


# ---------------------------------------------------------------- pixel-art icons
@lru_cache(None)
def platform_icon(plat: str, scale: int = 2) -> Image.Image:
    """Crisp 14x10 pixel-art platform icons scaled nearest-neighbour."""
    if plat == "SNES":
        pal = {".": (0, 0, 0, 0), "L": (196, 198, 206, 255), "M": (152, 155, 168, 255),
               "D": (76, 80, 94, 255), "P": (124, 92, 184, 255), "l": (176, 154, 224, 255)}
        art = [
            "..............",
            "..LLLLLLLLLL..",
            ".LMMMMMMMMMML.",
            ".LMDDDDDDDDML.",
            ".LMMllllPPMML.",
            ".LMMPPPPMMMML.",
            ".LMMMMMMMMMML.",
            ".LDDDDDDDDDDL.",
            "..DDDDDDDDDD..",
            "..............",
        ]
    elif plat == "VMU":
        pal = {".": (0, 0, 0, 0), "W": (232, 236, 240, 255), "G": (172, 182, 194, 255),
               "L": (158, 179, 147, 255), "D": (24, 38, 28, 255), "B": (62, 128, 208, 255)}
        art = [
            "....WWWWWW....",
            "...WGGGGGGW...",
            "...WLLLLLLW...",
            "...WLDDDLLW...",
            "...WLLLLLLW...",
            "...WGGGGGGW...",
            "...WGDGGBGW...",
            "...WDDGGWGW...",
            "...WGDGGBGW...",
            "....WWWWWW....",
        ]
    else:  # 386 beige CRT PC
        pal = {".": (0, 0, 0, 0), "B": (218, 208, 184, 255), "S": (166, 156, 134, 255),
               "D": (42, 48, 52, 255), "C": (92, 196, 144, 255), "G": (72, 224, 96, 255)}
        art = [
            "..BBBBBBBBBB..",
            ".BDDDDDDDDDDB.",
            ".BDCCCCCCCCDB.",
            ".BDCCDDCCCCDB.",
            ".BDDDDDDDDDDB.",
            ".BBBBBBBBBGGB.",
            "..SSSSSSSSSS..",
            "...SSSSSSSS...",
            "..BBBBBBBBBB..",
            "..............",
        ]
    h, w = len(art), len(art[0])
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for y, row in enumerate(art):
        for x, ch in enumerate(row):
            im.putpixel((x, y), pal[ch])
    return im.resize((w * scale, h * scale), Image.NEAREST)


# ---------------------------------------------------------------- hardware shells
@lru_cache(None)
def vmu_shell_bg() -> tuple[np.ndarray, int, int]:
    """Authentic Dreamcast VMU handheld shell inside the 1080x920 stage. Returns (canvas, lcd_cx, lcd_cy)."""
    im = Image.new("RGB", (H, W), BG)
    d = ImageDraw.Draw(im)
    # Body centered inside x=0..1080, y=30..916 (tall vertical VMU silhouette)
    bx0, by0, bx1, by1 = 278, 36, 802, 910
    # Outer soft drop frame
    d.rounded_rectangle([bx0 - 6, by0 - 6, bx1 + 6, by1 + 6], radius=44, fill=(22, 26, 34))
    # Pearl-white/cool-gray VMU casing
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=40, fill=(224, 228, 234), outline=(146, 152, 166), width=3)
    # Top connector lip (like the real VMU edge that plugs into the controller)
    d.rounded_rectangle([bx0 + 40, by0 - 10, bx1 - 40, by0 + 26], radius=10, fill=(198, 204, 214), outline=(146, 152, 166), width=2)
    # Dreamcast swirl accent dot
    d.text((W // 2, by0 + 44), "VISUAL MEMORY", font=font(F_MONO, 16), fill=(116, 124, 140), anchor="mm")

    # Recessed dark screen bezel around the 48x32 olive LCD (9x = 432x288)
    lcd_w, lcd_h = 48 * 9, 32 * 9  # 432 x 288
    lcx, lcy = W // 2, 258
    d.rounded_rectangle([lcx - lcd_w // 2 - 22, lcy - lcd_h // 2 - 22, lcx + lcd_w // 2 + 22, lcy + lcd_h // 2 + 22],
                        radius=18, fill=(32, 38, 44), outline=(120, 128, 142), width=3)
    d.rectangle([lcx - lcd_w // 2 - 4, lcy - lcd_h // 2 - 4, lcx + lcd_w // 2 + 4, lcy + lcd_h // 2 + 4],
                fill=(158, 179, 147))

    # Subtle bottom LCD icon strip label
    d.text((lcx - 140, lcy + lcd_h // 2 + 42), "FILE", font=font(F_MONO, 14), fill=(120, 128, 142), anchor="mm")
    d.text((lcx - 45, lcy + lcd_h // 2 + 42), "GAME", font=font(F_MONO, 14), fill=(52, 62, 56), anchor="mm")
    d.text((lcx + 50, lcy + lcd_h // 2 + 42), "CLK", font=font(F_MONO, 14), fill=(120, 128, 142), anchor="mm")
    d.text((lcx + 140, lcy + lcd_h // 2 + 42), "FLSH", font=font(F_MONO, 14), fill=(120, 128, 142), anchor="mm")

    # Lower recessed control deck
    d.rounded_rectangle([bx0 + 34, 496, bx1 - 34, by1 - 34], radius=26, fill=(208, 214, 224), outline=(170, 176, 188), width=2)

    # D-pad (left)
    dpx, dpy = 408, 668
    d.ellipse([dpx - 76, dpy - 76, dpx + 76, dpy + 76], fill=(192, 198, 210))
    d.rounded_rectangle([dpx - 22, dpy - 64, dpx + 22, dpy + 64], radius=6, fill=(58, 64, 78))
    d.rounded_rectangle([dpx - 64, dpy - 22, dpx + 64, dpy + 22], radius=6, fill=(58, 64, 78))
    d.ellipse([dpx - 14, dpy - 14, dpx + 14, dpy + 14], fill=(44, 48, 60))

    # A & B buttons (right, iconic VMU blue-gray concave buttons)
    for cx, cy, lbl in [(672, 632, "A"), (626, 720, "B")]:
        d.ellipse([cx - 38, cy - 38, cx + 38, cy + 38], fill=(78, 118, 176), outline=(52, 82, 128), width=3)
        d.text((cx, cy), lbl, font=font(F_SANS_BOLD, 24), fill=(236, 242, 252), anchor="mm")

    # MODE / SLEEP pills
    for cx, lbl in [(468, "SLEEP"), (612, "MODE")]:
        d.rounded_rectangle([cx - 46, 818, cx + 46, 846], radius=14, fill=(142, 150, 166), outline=(108, 116, 132), width=2)
        d.text((cx, 832), lbl, font=font(F_MONO, 13), fill=(242, 246, 250), anchor="mm")

    # Top-right subtle tiny lanyard holes + speaker dots
    for i in range(3):
        d.ellipse([bx0 + 62 + i * 16, 536, bx0 + 70 + i * 16, 544], fill=(116, 122, 136))

    return np.array(im), lcx, lcy


@lru_cache(None)
def pc386_shell_bg() -> tuple[np.ndarray, int, int]:
    """Classic beige Intel 80386 / VGA CRT monitor frame."""
    im = Image.new("RGB", (H, W), BG)
    d = ImageDraw.Draw(im)
    # Monitor outer beige housing
    mx0, my0, mx1, my1 = 176, 48, 904, 790
    d.rounded_rectangle([mx0 - 6, my0 - 6, mx1 + 6, my1 + 6], radius=34, fill=(24, 24, 28))
    d.rounded_rectangle([mx0, my0, mx1, my1], radius=28, fill=(214, 204, 180), outline=(156, 146, 124), width=4)
    # Recessed dark CRT bezel (houses 512x512 = 4x 128x128 cat!)
    scx, scy = W // 2, 404
    d.rounded_rectangle([scx - 284, scy - 284, scx + 284, scy + 284], radius=22, fill=(38, 40, 42), outline=(136, 126, 108), width=4)
    d.rectangle([scx - 258, scy - 258, scx + 258, scy + 258], fill=(16, 18, 20))
    # Badge & green power LED
    d.text((mx0 + 44, my1 - 44), "80386 · MS-DOS · 8 MB RAM", font=font(F_MONO, 19), fill=(94, 86, 72), anchor="lm")
    d.rectangle([mx1 - 74, my1 - 52, mx1 - 50, my1 - 36], fill=(56, 214, 92), outline=(32, 128, 56), width=2)
    # Neck + beige base stand
    d.rectangle([W // 2 - 90, my1, W // 2 + 90, my1 + 36], fill=(176, 166, 144))
    d.rounded_rectangle([W // 2 - 210, my1 + 32, W // 2 + 210, my1 + 88], radius=14, fill=(208, 198, 174), outline=(152, 142, 120), width=3)
    # Desktop grill lines
    for i in range(6):
        x = W // 2 - 140 + i * 24
        d.line([(x, my1 + 52), (x, my1 + 70)], fill=(144, 134, 114), width=3)
    return np.array(im), scx, scy


@lru_cache(None)
def snes_shell_bg() -> np.ndarray:
    """Clean dark-slate Super Nintendo CRT bezel wrapping the 1024x896 (4x) SNES frame."""
    im = Image.new("RGB", (H, W), BG)
    d = ImageDraw.Draw(im)
    # Subtle outer frame around 1024x896 centered at (540, 472) -> x: 28..1052, y: 24..920
    d.rounded_rectangle([20, 16, W - 20, 928], radius=16, fill=(22, 26, 34), outline=(66, 72, 88), width=2)
    return np.array(im)


def text_layer(lines: list[tuple], size=(W, H)) -> Image.Image:
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for t, spec, px, col, x, y, anchor in lines:
        d.text((x, y), t, font=font(spec, px), fill=col + (255,), anchor=anchor)
    return im


@lru_cache(None)
def placard(caption: str, detail: str, kicker: str) -> np.ndarray:
    """Clean bottom bar: hairline rule, project name (left), separate params pill + platform icon pill (right)."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if not caption and not kicker:
        return np.array(im)

    d.line([(28, 948), (W - 28, 948)], fill=LINE, width=1)
    bar_cy = 1012
    if caption:
        # Shrink slightly only if title is long so it never collides with right pills
        fsize = 38 if len(caption) <= 28 else (34 if len(caption) <= 34 else 30)
        d.text((28, bar_cy), caption, font=font(F_SANS, fsize), fill=FG + (255,), anchor="lm")

    rx = W - 28
    ph = 44
    py0, py1 = bar_cy - ph // 2, bar_cy + ph // 2
    kf = font(F_MONO, 20)

    if kicker:
        icon = platform_icon(kicker, scale=2)  # 28x20
        bb = d.textbbox((0, 0), kicker, font=kf)
        tw = bb[2] - bb[0]
        pw = 14 + icon.width + 10 + tw + 16
        px0 = rx - pw
        d.rounded_rectangle([px0, py0, rx, py1], radius=9, fill=PILL_BG, outline=PILL_BORDER, width=1)
        im.paste(icon, (px0 + 14, bar_cy - icon.height // 2), icon)
        d.text((px0 + 14 + icon.width + 10, bar_cy + 1), kicker, font=kf, fill=FG2 + (255,), anchor="lm")
        rx = px0 - 10

    if detail:
        df = font(F_MONO, 19)
        bb = d.textbbox((0, 0), detail, font=df)
        tw = bb[2] - bb[0]
        pw = tw + 26
        px0 = rx - pw
        d.rounded_rectangle([px0, py0, rx, py1], radius=9, fill=(28, 26, 22, 255), outline=(226, 184, 87, 96), width=1)
        d.text((px0 + pw // 2, bar_cy + 1), detail, font=df, fill=ACCENT + (255,), anchor="mm")

    return np.array(im)


def over(canvas: np.ndarray, rgba: np.ndarray, alpha: float = 1.0):
    a = rgba[..., 3:4].astype(np.float32) / 255.0 * alpha
    canvas[:] = (canvas * (1 - a) + rgba[..., :3] * a).astype(np.uint8)


@dataclass
class Seg:
    bars: float
    shots: list
    caption: str = ""
    detail: str = ""
    kicker: str = ""
    layout: str = "single"
    cuts: list = field(default_factory=list)
    card_text: list = field(default_factory=list)


def render_single(frame: np.ndarray, plat: str) -> np.ndarray:
    if plat == "VMU":
        bg, lcx, lcy = vmu_shell_bg()
        c = bg.copy()
        paste(c, upscale(frame, 48 * 9, 32 * 9, lcd=True), lcx, lcy)
        return c
    if plat == "386":
        bg, scx, scy = pc386_shell_bg()
        c = bg.copy()
        paste(c, upscale(frame, 512, 512, lcd=False), scx, scy)
        return c
    c = snes_shell_bg().copy()
    paste(c, upscale(frame, 1024, 896, lcd=False), W // 2, 24 + 448)
    return c


def render_grid(frames: list[np.ndarray], plats: list[str], cols=4, cell=(256, 224), gap=8) -> np.ndarray:
    c = np.empty((H, W, 3), np.uint8); c[:] = BG
    rows = (len(frames) + cols - 1) // cols
    gw = cols * cell[0] + (cols - 1) * gap
    gh = rows * cell[1] + (rows - 1) * gap
    x0, y0 = (W - gw) // 2, (H - gh) // 2
    for i, (f, plat) in enumerate(zip(frames, plats)):
        r, q = divmod(i, cols)
        cx = x0 + q * (cell[0] + gap) + cell[0] // 2
        cy = y0 + r * (cell[1] + gap) + cell[1] // 2
        cell_img = np.empty((cell[1], cell[0], 3), np.uint8); cell_img[:] = (7, 9, 13)
        paste(cell_img, upscale(f, cell[0], cell[1], lcd=(plat == "VMU")), cell[0] // 2, cell[1] // 2)
        paste(c, cell_img, cx, cy)
    return c


def render_segment(seg: Seg, t0_bar: float):
    dur = seg.bars * BAR
    n = int(round((t0_bar + seg.bars) * BAR * FPS)) - int(round(t0_bar * BAR * FPS))
    pl = placard(seg.caption, seg.detail, seg.kicker)
    if seg.layout == "grid":
        streams = [shot_frames(s, dur) for s in seg.shots]
        plats = [platform_of(s.slug) for s in seg.shots]
        for i in range(n):
            c = render_grid([st[min(i, len(st) - 1)] for st in streams], plats)
            over(c, pl)
            yield c
        return
    if seg.layout == "card":
        streams = [shot_frames(s, dur) for s in seg.shots] if seg.shots else []
        txt = np.array(text_layer(seg.card_text))
        for i in range(n):
            if streams:
                c = render_grid([st[min(i, len(st) - 1)] for st in streams], [platform_of(s.slug) for s in seg.shots])
                c = (c * 0.14 + np.array(BG) * 0.86).astype(np.uint8)
                c[360:720, 90:W - 90] = (c[360:720, 90:W - 90] * 0.25 + np.array(BG) * 0.75).astype(np.uint8)
            else:
                c = np.empty((H, W, 3), np.uint8); c[:] = BG
            over(c, txt)
            yield c
        return
    k = len(seg.shots)
    bounds = [0.0] + [b * BEAT for b in seg.cuts] + [dur] if seg.cuts else [dur * j / k for j in range(k + 1)]
    streams = [(bounds[j], shot_frames(s, bounds[j + 1] - bounds[j] + 0.05), platform_of(s.slug)) for j, s in enumerate(seg.shots)]
    for i in range(n):
        t = i / FPS
        j = max(jj for jj in range(k) if bounds[jj] <= t + 1e-9)
        st0, frames, plat = streams[j]
        c = render_single(frames[min(int(round((t - st0) * FPS)), len(frames) - 1)], plat)
        over(c, pl)
        yield c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", type=Path, default=ROOT / "timeline.py")
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "anachronistic.mp4")
    ap.add_argument("--audio-offset", type=float, default=0.0)
    args = ap.parse_args()
    ns = {"Seg": Seg, "Shot": Shot, "BAR": BAR, "BEAT": BEAT, "F_SANS_BOLD": F_SANS_BOLD, "F_SANS": F_SANS,
          "F_MONO": F_MONO, "FG": FG, "FG2": FG2, "ACCENT": ACCENT, "W": W, "H": H}
    exec(args.timeline.read_text(), ns)
    segs = ns["TIMELINE"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    total_bars = sum(s.bars for s in segs)
    total = total_bars * BAR
    a_start = BEAT0 + args.audio_offset
    silent = args.out.with_suffix(".video.mp4")
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "14",
         "-pix_fmt", "yuv420p", "-tune", "animation", str(silent)], stdin=subprocess.PIPE)
    t_bar = 0.0
    for si, seg in enumerate(segs):
        for c in render_segment(seg, t_bar):
            ff.stdin.write(c.tobytes())
        t_bar += seg.bars
        print(f"seg {si + 1}/{len(segs)} done ({t_bar:.1f}/{total_bars} bars)", flush=True)
    ff.stdin.close(); ff.wait()
    fade = 1.6
    af = f"afade=t=out:st={total - fade:.3f}:d={fade},loudnorm=I=-14:TP=-1.5:LRA=11"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-ss", f"{a_start:.4f}", "-t", f"{total:.4f}",
         "-i", str(AUDIO), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", af,
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(args.out)],
        check=True)
    silent.unlink()
    print(f"wrote {args.out} ({total:.1f}s)")


if __name__ == "__main__":
    main()
