#!/usr/bin/env python3
"""v5 Art Direction, Hardware Shells, Dynamic Layouts & Industrial Spec-Plate UI.

Zero SaaS/Tailwind slop. Pre-cached tactile hardware shells, exact nearest-neighbor
pixel scaling, verified macOS DIN/Menlo typography, and 3-frame hardware transitions
for 1080x1080 @ 60 fps (948px stage + 132px industrial spec-plate).
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ------------------------------------------------------------------ Dimensions & Palette
W = 1080
H = 1080
STAGE_H = 948
BAR_H = H - STAGE_H  # 132 px

BG = (12, 14, 18)
FG = (244, 246, 250)
FG2 = (154, 163, 178)
FG_DIM = (104, 114, 130)
ACCENT = (226, 184, 87)  # SNES hardware gold

PLAT_COLORS: dict[str, tuple[int, int, int]] = {
    "SNES": (226, 184, 87),   # #E2B857 Hardware Gold
    "386": (74, 222, 128),    # #4ADE80 VGA Phosphor Green
    "VMU": (232, 93, 34),     # #E85D22 Sega Swirl Orange
    "MULTI": (226, 184, 87),
    "ALL": (226, 184, 87),
}

# Verified macOS system fonts (zero SFNSMono Light!)
F_DISPLAY = ("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 0)
F_TITLE = ("/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf", 0)
F_SANS_BOLD = ("/Library/Fonts/GoogleSansDisplay-Bold.ttf", 0)
F_MONO_BOLD = ("/System/Library/Fonts/Menlo.ttc", 1)
F_MONO = ("/System/Library/Fonts/Menlo.ttc", 0)
F_PTMONO = ("/System/Library/Fonts/Supplemental/PTMono.ttc", 0)

LCD_BG = np.array([158, 179, 147], dtype=np.float32)
LCD_INK = np.array([22, 36, 26], dtype=np.float32)


@lru_cache(None)
def font(spec: tuple[str, int], size: int) -> ImageFont.FreeTypeFont:
    path, idx = spec
    return ImageFont.truetype(path, size, index=idx)


def plat_accent(platform: str) -> tuple[int, int, int]:
    return PLAT_COLORS.get(platform.upper(), ACCENT)


def _ease_out_cubic(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return 1.0 - (1.0 - p) ** 3


def _to_rgb(arr: np.ndarray) -> np.ndarray:
    if arr.ndim == 2:
        return np.repeat(arr[..., None], 3, axis=2).astype(np.uint8)
    if arr.shape[2] == 4:
        return arr[..., :3].astype(np.uint8)
    return arr.astype(np.uint8)


def _paste_rgb(canvas: np.ndarray, img: np.ndarray, cx: int, cy: int) -> None:
    """Center-paste RGB image onto canvas with safe bounds clipping."""
    ch, cw = canvas.shape[:2]
    ih, iw = img.shape[:2]
    x0 = cx - iw // 2
    y0 = cy - ih // 2
    sx0 = max(0, -x0)
    sy0 = max(0, -y0)
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    w = min(iw - sx0, cw - dx0)
    h = min(ih - sy0, ch - dy0)
    if w > 0 and h > 0:
        canvas[dy0:dy0 + h, dx0:dx0 + w] = img[sy0:sy0 + h, sx0:sx0 + w]


def _blend_rgba_onto(canvas: np.ndarray, rgba: np.ndarray, x0: int, y0: int, alpha_scale: float = 1.0) -> None:
    """Fast clipped RGBA alpha-composite onto an RGB numpy canvas in-place."""
    ch, cw = canvas.shape[:2]
    ih, iw = rgba.shape[:2]
    sx0 = max(0, -x0)
    sy0 = max(0, -y0)
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    w = min(iw - sx0, cw - dx0)
    h = min(ih - sy0, ch - dy0)
    if w <= 0 or h <= 0:
        return
    src = rgba[sy0:sy0 + h, sx0:sx0 + w]
    dst = canvas[dy0:dy0 + h, dx0:dx0 + w]
    a = (src[..., 3:4].astype(np.float32) / 255.0) * alpha_scale
    out = dst.astype(np.float32) * (1.0 - a) + src[..., :3].astype(np.float32) * a
    canvas[dy0:dy0 + h, dx0:dx0 + w] = np.clip(out, 0, 255).astype(np.uint8)


def _fit_nearest(img: np.ndarray, max_w: int, max_h: int, allow_non_integer: bool = False) -> np.ndarray:
    """Nearest-neighbor scale to fit inside (max_w, max_h). Exact integer when upscaling by default."""
    img = _to_rgb(img)
    h, w = img.shape[:2]
    if w <= 0 or h <= 0:
        return np.zeros((max(1, max_h), max(1, max_w), 3), dtype=np.uint8)
    if not allow_non_integer and w <= max_w and h <= max_h:
        s = max(1, min(max_w // w, max_h // h))
        return img.repeat(s, axis=0).repeat(s, axis=1)
    scale = min(max_w / w, max_h / h)
    nw = max(2, int(round(w * scale)))
    nh = max(2, int(round(h * scale)))
    return np.array(Image.fromarray(img).resize((nw, nh), Image.NEAREST))


def _cover_nearest(img: np.ndarray, dst_w: int, dst_h: int) -> np.ndarray:
    """Nearest-neighbor cover-crop to fill (dst_w, dst_h) edge-to-edge without distortion."""
    img = _to_rgb(img)
    h, w = img.shape[:2]
    scale = max(dst_w / w, dst_h / h)
    nw = max(dst_w, int(math.ceil(w * scale)))
    nh = max(dst_h, int(math.ceil(h * scale)))
    scaled = np.array(Image.fromarray(img).resize((nw, nh), Image.NEAREST))
    x0 = (nw - dst_w) // 2
    y0 = (nh - dst_h) // 2
    return scaled[y0:y0 + dst_h, x0:x0 + dst_w]


def _measure_middot_w(d: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont) -> int:
    """Measure pixel width of text where middot '·' renders via Menlo Bold (never tofu in DIN Alternate!)."""
    norm = text.replace("•", "·").replace("→", "->")
    if "·" not in norm:
        return int(math.ceil(d.textlength(norm, font=fnt)))
    f_dot = font(F_MONO_BOLD, max(12, int(round(fnt.size * 0.90))))
    parts = [p.strip() for p in norm.split("·")]
    dot_bb = d.textbbox((0, 0), "·", font=f_dot)
    dot_w = dot_bb[2] - dot_bb[0]
    pad = max(7, int(round(fnt.size * 0.24)))
    w = 0
    for i, part in enumerate(parts):
        if part:
            w += int(math.ceil(d.textlength(part, font=fnt)))
        if i < len(parts) - 1:
            w += pad * 2 + dot_w
    return w


def _draw_middot_text(
    d: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    fnt: ImageFont.FreeTypeFont,
    fill: tuple[int, ...],
    anchor: str = "lm",
) -> None:
    """Draw DIN Alternate Bold text with symmetrically spaced crisp middot '·' (zero bullets, zero tofu!)."""
    norm = text.replace("•", "·").replace("→", "->")
    if "·" not in norm:
        d.text(xy, norm, font=fnt, fill=fill, anchor=anchor)
        return
    f_dot = font(F_MONO_BOLD, max(12, int(round(fnt.size * 0.90))))
    parts = [p.strip() for p in norm.split("·")]
    widths = [int(math.ceil(d.textlength(p, font=fnt))) if p else 0 for p in parts]
    dot_bb = d.textbbox((0, 0), "·", font=f_dot)
    dot_w = dot_bb[2] - dot_bb[0]
    pad = max(7, int(round(fnt.size * 0.24)))
    total_w = sum(widths) + (len(parts) - 1) * (pad * 2 + dot_w)
    x, y = xy
    if anchor.startswith("m"):
        cx = x - total_w // 2
    elif anchor.startswith("r"):
        cx = x - total_w
    else:
        cx = x
    v_anc = anchor[1] if len(anchor) > 1 else "m"
    for i, part in enumerate(parts):
        if part:
            d.text((cx, y), part, font=fnt, fill=fill, anchor="l" + v_anc)
            cx += widths[i]
        if i < len(parts) - 1:
            d.text((cx + pad + dot_w // 2, y), "·", font=f_dot, fill=fill, anchor="m" + v_anc)
            cx += pad * 2 + dot_w


# ------------------------------------------------------------------ Stage Backdrop (Pre-Cached)
@lru_cache(None)
def stage_bg(platform: str = "SNES", h: int = STAGE_H, w: int = W) -> np.ndarray:
    """Dark studio backdrop with 24px technical drafting dot-grid + era-tinted radial glow."""
    plat = platform.upper()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w * 0.5) / (w * 0.55)
    ny = (yy - h * 0.45) / (h * 0.58)
    r2 = nx * nx + ny * ny
    glow = np.exp(-r2 * 1.45)

    # Era-tinted studio ambient spill
    if plat == "SNES":
        tint = np.array([18.0, 16.0, 32.0], dtype=np.float32)
        warm = np.exp(-(((xx - w * 0.5) / (w * 0.45)) ** 2 + ((yy - h * 0.12) / (h * 0.35)) ** 2))
        tint_hi = np.array([14.0, 11.0, 4.0], dtype=np.float32)
    elif plat == "386":
        tint = np.array([12.0, 24.0, 16.0], dtype=np.float32)
        warm = np.exp(-(((xx - w * 0.5) / (w * 0.5)) ** 2 + ((yy - h * 0.80) / (h * 0.4)) ** 2))
        tint_hi = np.array([12.0, 10.0, 5.0], dtype=np.float32)
    elif plat == "VMU":
        tint = np.array([18.0, 23.0, 16.0], dtype=np.float32)
        warm = np.exp(-(((xx - w * 0.5) / (w * 0.4)) ** 2 + ((yy - h * 0.72) / (h * 0.4)) ** 2))
        tint_hi = np.array([18.0, 7.0, 3.0], dtype=np.float32)
    else:
        tint = np.array([15.0, 18.0, 25.0], dtype=np.float32)
        warm = np.zeros_like(glow)
        tint_hi = np.array([0.0, 0.0, 0.0], dtype=np.float32)

    base = np.empty((h, w, 3), dtype=np.float32)
    base[:] = BG
    base += glow[..., None] * tint[None, None, :]
    base += warm[..., None] * tint_hi[None, None, :]

    # Subtle 24px drafting dot-grid (matching hub/styles.css)
    dot_mask = ((np.arange(h)[:, None] % 24) == 12) & ((np.arange(w)[None, :] % 24) == 12)
    dot_atten = np.clip(1.0 - r2 * 0.35, 0.25, 1.0)
    base[dot_mask] += (11.0 * dot_atten[dot_mask])[..., None]

    # Gentle corner vignette
    vig = np.clip(1.0 - r2 * 0.14, 0.74, 1.0)
    base *= vig[..., None]
    return np.clip(base, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ Pixel-Art Platform Icons
@lru_cache(None)
def platform_icon(plat: str, scale: int = 2, inverted: bool = True) -> Image.Image:
    """Crisp 14x10 pixel-art platform icons.
    inverted=True draws dark-ink high-contrast icons meant for solid bright platform badges.
    """
    p = plat.upper()
    if inverted:
        ink = (12, 14, 18, 255)
        mid = (36, 40, 48, 255)
        hi = (244, 246, 250, 235)
        if p == "SNES":
            pal = {".": (0, 0, 0, 0), "O": ink, "M": mid, "H": hi}
            art = [
                "..............",
                "..OOOOOOOOOO..",
                ".OHHHHHHHHHHO.",
                ".OHMMMMMMMMHO.",
                ".OHOOHHHOOOH.",
                ".OHHHOOOOHHHO.",
                ".OHHHHHHHHHHO.",
                ".OOMMMMMMMMOO.",
                "..OOOOOOOOOO..",
                "..............",
            ]
            # Fix row 4 length to 14
            art[4] = ".OHOOHHHOOOHO."
        elif p == "VMU":
            pal = {".": (0, 0, 0, 0), "O": ink, "M": mid, "H": hi}
            art = [
                "....OOOOOO....",
                "...OHHHHHHO...",
                "...OHOOOOHO...",
                "...OHOMMOHO...",
                "...OHOOOOHO...",
                "...OHHHHHHO...",
                "...OHOHHMHO...",
                "...OOOHHHHO...",
                "...OHOHHMHO...",
                "....OOOOOO....",
            ]
        else:  # 386 CRT
            pal = {".": (0, 0, 0, 0), "O": ink, "M": mid, "H": hi}
            art = [
                "..OOOOOOOOOO..",
                ".OHHHHHHHHHHO.",
                ".OHOOOOOOOOHO.",
                ".OHOHHMMOOOHO.",
                ".OHOOOOOOOOHO.",
                ".OHHHHHHHHOHO.",
                "..OOOOOOOOOO..",
                "....OOOOOO....",
                "..OOOOOOOOOO..",
                "..............",
            ]
    else:
        if p == "SNES":
            pal = {".": (0, 0, 0, 0), "L": (204, 208, 218, 255), "M": (150, 156, 170, 255),
                   "D": (70, 76, 92, 255), "P": (124, 92, 184, 255), "l": (176, 154, 224, 255)}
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
        elif p == "VMU":
            pal = {".": (0, 0, 0, 0), "W": (228, 232, 238, 255), "G": (162, 172, 186, 255),
                   "L": (158, 179, 147, 255), "D": (24, 38, 28, 255), "B": (232, 93, 34, 255)}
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
        else:
            pal = {".": (0, 0, 0, 0), "B": (218, 208, 184, 255), "S": (166, 156, 134, 255),
                   "D": (34, 40, 44, 255), "C": (74, 222, 128, 255), "G": (74, 222, 128, 255)}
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


# ------------------------------------------------------------------ Photorealistic STN VMU LCD
def upscale_vmu_lcd(lcd_frame: np.ndarray, scale: int = 9, with_glass_optics: bool = True) -> np.ndarray:
    """Render crisp 48x32 reflective olive STN LCD with authentic +2px pixel drop shadow & grid."""
    src = _to_rgb(lcd_frame)
    # Normalize to native 48x32 if larger
    if src.shape[0] != 32 or src.shape[1] != 48:
        src = np.array(Image.fromarray(src).resize((48, 32), Image.NEAREST))

    # Extract 1-bit pixel mask (dark pixels = lit LCD segments)
    lum = src.mean(axis=2)
    ink_mask_48 = lum < 105.0

    lh, lw = 32 * scale, 48 * scale
    # Subtle olive reflector gradient (top-left bright, bottom-right warm muted)
    yy, xx = np.mgrid[0:lh, 0:lw].astype(np.float32)
    grad = 1.04 - 0.08 * (yy / lh * 0.65 + xx / lw * 0.35)
    out = np.clip(LCD_BG[None, None, :] * grad[..., None], 0, 255)

    # Upscale active pixel mask
    ink_up = ink_mask_48.repeat(scale, axis=0).repeat(scale, axis=1)

    # Apply subtle pixel grid gaps when scale >= 5
    if scale >= 5:
        gap = max(1, scale // 9)
        grid = np.ones((lh, lw), dtype=bool)
        for k in range(gap):
            grid[k::scale, :] = False
            grid[:, k::scale] = False
        pixel_cells = ink_up & grid
    else:
        pixel_cells = ink_up

    # THE MAGIC DETAIL: +2px offset dark-olive shadow cast onto the reflective backing!
    sh = max(1, min(3, round(scale * 0.22)))
    shadow_mask = np.zeros((lh, lw), dtype=bool)
    shadow_mask[sh:, sh:] = pixel_cells[:-sh, :-sh]
    shadow_only = shadow_mask & (~pixel_cells)
    out[shadow_only] = out[shadow_only] * 0.78 + LCD_INK * 0.22

    # Crisp dark LCD pixels on top (with subtle cell gap softness for realism)
    out[pixel_cells] = LCD_INK
    if scale >= 5:
        gap_ink = ink_up & (~pixel_cells)
        out[gap_ink] = out[gap_ink] * 0.74 + LCD_INK * 0.26

    if with_glass_optics:
        # Recessed bezel shadow along top & left edges
        top_sh = max(3, scale // 2 + 1)
        for r in range(top_sh):
            f = 0.80 + 0.20 * (r / top_sh)
            out[r, :] *= f
        left_sh = max(2, scale // 2)
        for c in range(left_sh):
            f = 0.84 + 0.16 * (c / left_sh)
            out[:, c] *= f
        # Faint 12-degree diagonal glass glare band
        diag = (xx / lw * 0.75 + yy / lh * 0.25)
        glare = np.exp(-((diag - 0.28) / 0.14) ** 2) * 8.5
        out += glare[..., None]

    return np.clip(out, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ SNES PVM / Super Famicom Shell
@lru_cache(None)
def _snes_pvm_cache() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, tuple[int, int, int, int]]:
    """Pre-render Sony PVM / Super Famicom gunmetal bezel + CRT scanline/vignette/corner masks."""
    # Viewport: full 1024x896 (exact 4x of 256x224) placed at x=28..1052, y=42..938
    vx0, vy0, vx1, vy1 = 28, 42, 1052, 938
    vw, vh = vx1 - vx0, vy1 - vy0  # 1024, 896

    bg = Image.fromarray(stage_bg("SNES", STAGE_H, W).copy()).convert("RGBA")

    # Soft studio drop shadow behind PVM rim
    sh = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([12, 8, W - 12, STAGE_H - 4], radius=18, fill=(0, 0, 0, 175))
    sh = sh.filter(ImageFilter.GaussianBlur(10))
    bg.alpha_composite(sh)

    # Brushed gunmetal PVM chassis with vertical metallic gradient
    shell = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shell)
    bx0, by0, bx1, by1 = 14, 8, W - 14, STAGE_H - 4
    sd.rounded_rectangle([bx0, by0, bx1, by1], radius=16, fill=(24, 28, 36, 255), outline=(62, 68, 84, 255), width=2)
    # Top bevel metallic specular catch
    sd.line([(bx0 + 18, by0 + 2), (bx1 - 18, by0 + 2)], fill=(122, 130, 148, 120), width=2)
    # Recessed top bezel strip (y=12..38)
    sd.rounded_rectangle([bx0 + 6, by0 + 4, bx1 - 6, vy0 - 4], radius=8, fill=(18, 21, 28, 255))

    # Iconic 4 slanted Super Famicom color pills (top-left of bezel)
    sfc_colors = [(217, 56, 58, 255), (229, 184, 34, 255), (43, 100, 196, 255), (40, 150, 82, 255)]
    sx = 34
    for col in sfc_colors:
        poly = [(sx + 5, 19), (sx + 15, 19), (sx + 10, 31), (sx, 31)]
        sd.polygon(poly, fill=col)
        sx += 15

    # Hardware silkscreen text
    sd.text((sx + 14, 25), "SNES SUPERFX  ·  21.4 MHz", font=font(F_MONO_BOLD, 14),
            fill=(152, 160, 178, 235), anchor="lm")
    sd.text((W - 64, 25), "PVM-14M · RGB", font=font(F_MONO_BOLD, 13),
            fill=(108, 116, 134, 220), anchor="rm")

    # Recessed dark tube lip around 1024x896 aperture
    sd.rounded_rectangle([vx0 - 4, vy0 - 4, vx1 + 4, vy1 + 4], radius=14,
                         fill=(8, 10, 14, 255), outline=(44, 50, 64, 255), width=2)
    bg.alpha_composite(shell)

    # Separate glowing red LED overlay (blended dynamically for subtle pulse)
    led_layer = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(led_layer)
    lx, ly = W - 40, 25
    ld.ellipse([lx - 11, ly - 11, lx + 11, ly + 11], fill=(238, 62, 54, 90))
    led_layer = led_layer.filter(ImageFilter.GaussianBlur(5))
    ld = ImageDraw.Draw(led_layer)
    ld.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=(248, 76, 66, 255))
    ld.ellipse([lx - 2, ly - 2, lx + 1, ly + 1], fill=(255, 196, 188, 255))

    # Rounded CRT aperture mask (smooth anti-aliased r=12 corners)
    cm = Image.new("L", (vw, vh), 0)
    ImageDraw.Draw(cm).rounded_rectangle([0, 0, vw - 1, vh - 1], radius=12, fill=255)
    corner_alpha = (np.array(cm, dtype=np.float32) / 255.0)[..., None]

    # Aperture grille (every 4th row = 0.88) + subtle corner vignette + inner tube lip shadow
    yy, xx = np.mgrid[0:vh, 0:vw].astype(np.float32)
    scan = np.ones((vh, vw), dtype=np.float32)
    scan[3::4, :] = 0.88
    nx = (xx - vw * 0.5) / (vw * 0.5)
    ny = (yy - vh * 0.5) / (vh * 0.5)
    vig = np.clip(1.0 - (nx * nx + ny * ny) * 0.055, 0.88, 1.0)
    # Soft 6px inner shadow along top/left lip
    edge_top = np.clip(yy / 7.0, 0.72, 1.0)
    edge_left = np.clip(xx / 6.0, 0.82, 1.0)
    optics_mul = (scan * vig * edge_top * edge_left)[..., None]

    # Faint curved glass reflection along top-left arc
    arc = np.exp(-(((xx / vw - 0.16) ** 2) / 0.08 + ((yy / vh - 0.09) ** 2) / 0.025)) * 7.5
    glare_add = arc[..., None].astype(np.float32)

    return np.array(bg.convert("RGB")), np.array(led_layer), corner_alpha, optics_mul, glare_add, (vx0, vy0, vx1, vy1)


def _clean_snes_overscan(frame: np.ndarray) -> np.ndarray:
    """Paint extended-VBlank forced-blank #000000 top/bottom scanlines in-place (ZERO vertical shift!)."""
    f = _to_rgb(frame)
    h, w = f.shape[:2]
    if h != 224 or w != 256:
        return f
    row_max = f.max(axis=(1, 2))
    top_blank = row_max[:21] < 6
    bot_blank = row_max[190:] < 6
    if not (top_blank.any() or bot_blank.any()):
        return f
    out = f.copy()
    # Top overscan band (rows 0..20): paint forced-blank rows in-place with matched dark edge backdrop
    if top_blank.any():
        act_top = np.where(row_max[:40] >= 6)[0]
        if len(act_top):
            r_ref = int(act_top[0])
            bg = np.median(np.vstack([f[r_ref, :24], f[r_ref, -24:]]), axis=0)
            if bg.max() < 45:
                bg_u8 = bg.astype(np.uint8)
                for y in range(21):
                    if row_max[y] < 6:
                        out[y] = bg_u8
    # Bottom overscan band (rows 190..223): paint forced-blank rows in-place (NEVER shift vertically!)
    if bot_blank.any():
        act_bot = np.where(row_max[175:] >= 6)[0]
        if len(act_bot):
            r_ref = 175 + int(act_bot[-1])
            bg = np.median(np.vstack([f[r_ref, :24], f[r_ref, -24:]]), axis=0)
            if bg.max() < 45:
                bg_u8 = bg.astype(np.uint8)
                for y in range(190, 224):
                    if row_max[y] < 6:
                        out[y] = bg_u8
    return out


def _draw_phase_pill(
    canvas: np.ndarray,
    phase_pill: tuple[str, tuple[int, int, int]] | None,
    seg_frame_idx: int = 10,
) -> None:
    """Draw a subtle matte hardware status indicator inside the PVM top bezel (y=8..38, ZERO ROM overlap)."""
    if not phase_pill:
        return
    txt_raw, pcol = phase_pill
    if not txt_raw:
        return
    # Preserve tasteful Sentence Case + unified crisp middot separator
    txt = txt_raw.replace("•", "·").replace("→", "->").strip()
    p_in = _ease_out_cubic(min(1.0, (seg_frame_idx + 1) / 6.0))

    ov = Image.new("RGBA", (W, 48), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    f_p = font(F_TITLE, 20)
    ph = 28
    py0, py1 = 10, 10 + ph
    cy_p = (py0 + py1) // 2

    tw = _measure_middot_w(d, txt, f_p) + 40  # LED dot + clean padding
    # Keep strictly between left SFC pills (x=112) and right red power LED (x=1018)
    cx_p = max(124 + tw // 2, min(1010 - tw // 2, W // 2 + 6))
    x0 = cx_p - tw // 2
    # Cleanly mask bezel silkscreen underneath the status bay (x=104..1016)
    d.rectangle([104, 9, 1016, 39], fill=(18, 21, 28, 255))

    a = int(round(255 * p_in))
    # Subtle matte recessed hardware status tag with crisp 1px hairline + tiny colored LED dot
    d.rounded_rectangle([x0, py0, x0 + tw, py1], radius=3,
                        fill=(13, 16, 22, a), outline=(66, 74, 90, int(210 * p_in)), width=1)
    d.ellipse([x0 + 11, cy_p - 4, x0 + 19, cy_p + 4], fill=pcol + (a,))
    _draw_middot_text(d, (x0 + 27, cy_p), txt, f_p, fill=FG + (a,), anchor="lm")

    _blend_rgba_onto(canvas, np.array(ov), 0, 0)


def render_snes_single(
    frame: np.ndarray,
    t_norm: float = 0.0,
    accent_led: bool = True,
    phase_pill: tuple[str, tuple[int, int, int]] | None = None,
    beat_pulse: float = 0.0,
) -> np.ndarray:
    """Render 256x224 SNES frame inside Sony PVM / Super Famicom gunmetal bezel (948x1080 RGB)."""
    base, led_rgba, corner_alpha, optics_mul, glare_add, (vx0, vy0, vx1, vy1) = _snes_pvm_cache()
    c = base.copy()

    clean = _clean_snes_overscan(frame)
    up = _fit_nearest(clean, vx1 - vx0, vy1 - vy0)
    vh, vw = vy1 - vy0, vx1 - vx0
    if up.shape[0] != vh or up.shape[1] != vw:
        # Center inside aperture if non-256x224
        vp = np.full((vh, vw, 3), (8, 10, 14), dtype=np.uint8)
        _paste_rgb(vp, up, vw // 2, vh // 2)
    else:
        vp = up

    bp = max(0.0, min(1.0, float(beat_pulse)))
    # Apply subtle aperture grille + tube optics + ultra-subtle beat phosphor breath
    lit = np.clip(vp.astype(np.float32) * (optics_mul * (1.0 + 0.025 * bp)) + glare_add, 0, 255)
    dst = c[vy0:vy1, vx0:vx1].astype(np.float32)
    c[vy0:vy1, vx0:vx1] = np.clip(dst * (1.0 - corner_alpha) + lit * corner_alpha, 0, 255).astype(np.uint8)

    if bp > 0.01:
        # Subtle metallic rim catch along the PVM top bevel on kick downbeats
        c[10:12, 32:W - 32] = np.clip(c[10:12, 32:W - 32].astype(np.float32) + 18.0 * bp, 0, 255).astype(np.uint8)

    if phase_pill is not None:
        _draw_phase_pill(c, phase_pill, seg_frame_idx=int(t_norm * 40))

    if accent_led:
        pulse = min(1.25, 0.84 + 0.12 * math.sin(t_norm * math.tau * 2.0) + 0.32 * bp)
        _blend_rgba_onto(c, led_rgba, 0, 0, alpha_scale=pulse)
    return c



@lru_cache(None)
def _speaker_icon(scale: int = 2, active_waves: int = 2) -> Image.Image:
    """Crisp 12x10 pixel-art speaker icon (dark ink for solid amber SOUND ON badge)."""
    ink = (11, 13, 18, 255)
    dim = (11, 13, 18, 95)
    w1 = ink if active_waves >= 1 else dim
    w2 = ink if active_waves >= 2 else dim
    pal = {".": (0, 0, 0, 0), "O": ink, "1": w1, "2": w2}
    art = [
        ".....O....2.",
        "....OO..1..2",
        ".OOOOO...1.2",
        ".OOOOO.1.1.2",
        ".OOOOO.1.1.2",
        ".OOOOO.1.1.2",
        ".OOOOO...1.2",
        "....OO..1..2",
        ".....O....2.",
        "............",
    ]
    im = Image.new("RGBA", (len(art[0]), len(art)), (0, 0, 0, 0))
    for y, row in enumerate(art):
        for x, ch in enumerate(row):
            im.putpixel((x, y), pal[ch])
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST)


@lru_cache(None)
def _snes_music_pvm_cache() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, tuple[int, int, int, int]]:
    """Pre-render elevated Sony PVM bezel (y=8..812) + machined analyzer bay housing (y=820..940)."""
    vx0, vy0, vx1, vy1 = 28, 40, 1052, 804
    vw, vh = vx1 - vx0, vy1 - vy0  # 1024 x 764

    bg = Image.fromarray(stage_bg("SNES", STAGE_H, W).copy()).convert("RGBA")

    # Drop shadow behind elevated PVM
    sh = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([12, 8, W - 12, 814], radius=16, fill=(0, 0, 0, 175))
    sh = sh.filter(ImageFilter.GaussianBlur(9))
    bg.alpha_composite(sh)

    shell = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shell)
    bx0, by0, bx1, by1 = 14, 8, W - 14, 812
    sd.rounded_rectangle([bx0, by0, bx1, by1], radius=14, fill=(24, 28, 36, 255), outline=(66, 74, 92, 255), width=2)
    sd.line([(bx0 + 16, by0 + 2), (bx1 - 16, by0 + 2)], fill=(122, 130, 148, 120), width=2)
    sd.rounded_rectangle([bx0 + 6, by0 + 4, bx1 - 6, vy0 - 4], radius=7, fill=(18, 21, 28, 255))

    # 4 slanted SFC color pills + hardware audio silkscreen
    sfc_colors = [(217, 56, 58, 255), (229, 184, 34, 255), (43, 100, 196, 255), (40, 150, 82, 255)]
    sx = 34
    for col in sfc_colors:
        sd.polygon([(sx + 5, 18), (sx + 15, 18), (sx + 10, 30), (sx, 30)], fill=col)
        sx += 15
    sd.text((sx + 14, 24), "SNES SUPERFX  ·  SPC700 + S-DSP  32 kHz", font=font(F_MONO_BOLD, 14),
            fill=(166, 174, 192, 238), anchor="lm")
    sd.text((W - 64, 24), "EMULATOR CAPTURE", font=font(F_MONO_BOLD, 13),
            fill=(226, 184, 87, 230), anchor="rm")

    # Recessed dark CRT aperture surround
    sd.rounded_rectangle([vx0 - 4, vy0 - 4, vx1 + 4, vy1 + 4], radius=12,
                         fill=(8, 10, 14, 255), outline=(46, 52, 68, 255), width=2)

    # Bottom machined stereo analyzer housing (y=820..940) — understated matte Tektronix/Braun restraint
    ay0, ay1 = 820, 940
    sd.rounded_rectangle([14, ay0, W - 14, ay1], radius=6, fill=(11, 14, 20, 248), outline=(54, 62, 78, 220), width=1)
    sd.line([(16, ay0 + 1), (W - 16, ay0 + 1)], fill=(96, 106, 124, 160), width=1)
    # Recessed spectrum & oscilloscope wells
    sd.rectangle([26, 862, 532, 932], fill=(7, 9, 13, 255), outline=(36, 42, 56, 255), width=1)
    sd.rectangle([548, 862, 1054, 932], fill=(7, 9, 13, 255), outline=(36, 42, 56, 255), width=1)
    # Oscilloscope faint center axis & vertical graticule
    sd.line([(550, 897), (1052, 897)], fill=(44, 52, 66, 180), width=1)
    for gx in range(612, 1050, 64):
        sd.line([(gx, 864), (gx, 930)], fill=(26, 32, 42, 160), width=1)
    bg.alpha_composite(shell)

    # Glowing red power LED overlay
    led_layer = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(led_layer)
    lx, ly = W - 40, 24
    ld.ellipse([lx - 11, ly - 11, lx + 11, ly + 11], fill=(238, 62, 54, 95))
    led_layer = led_layer.filter(ImageFilter.GaussianBlur(5))
    ld = ImageDraw.Draw(led_layer)
    ld.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=(248, 76, 66, 255))
    ld.ellipse([lx - 2, ly - 2, lx + 1, ly + 1], fill=(255, 196, 188, 255))

    cm = Image.new("L", (vw, vh), 0)
    ImageDraw.Draw(cm).rounded_rectangle([0, 0, vw - 1, vh - 1], radius=10, fill=255)
    corner_alpha = (np.array(cm, dtype=np.float32) / 255.0)[..., None]

    yy, xx = np.mgrid[0:vh, 0:vw].astype(np.float32)
    scan = np.ones((vh, vw), dtype=np.float32)
    scan[3::4, :] = 0.88
    nx = (xx - vw * 0.5) / (vw * 0.5)
    ny = (yy - vh * 0.5) / (vh * 0.5)
    vig = np.clip(1.0 - (nx * nx + ny * ny) * 0.055, 0.88, 1.0)
    optics_mul = (scan * vig)[..., None]
    arc = np.exp(-(((xx / vw - 0.16) ** 2) / 0.08 + ((yy / vh - 0.09) ** 2) / 0.025)) * 7.0
    glare_add = arc[..., None].astype(np.float32)

    return np.array(bg.convert("RGB")), np.array(led_layer), corner_alpha, optics_mul, glare_add, (vx0, vy0, vx1, vy1)


def render_snes_music_stage(
    frame: np.ndarray,
    audio_window_mono_or_stereo: np.ndarray | None = None,
    t_norm: float = 0.0,
    punch_zoom: bool = False,
) -> np.ndarray:
    """Diegetic SNES AI Music stage (948x1080 RGB): elevated PVM + live S-DSP spectrum/waveform + SOUND ON badge.

    - punch_zoom=False: full 256x224 tracker framed cleanly inside the elevated PVM.
    - punch_zoom=True (bar 17.0): ~1.4x punch-in onto STY/BPM morph + live playhead + bouncing L/V/C/B/D VU meters!
    - audio_window_mono_or_stereo: 1D mono (N,) or 2D stereo (N, 2) float32 [-1,1] or int16 slice from music/take1/audio.wav.
    """
    base, led_rgba, corner_alpha, optics_mul, glare_add, (vx0, vy0, vx1, vy1) = _snes_music_pvm_cache()
    c = base.copy()
    vw, vh = vx1 - vx0, vy1 - vy0  # 1024 x 764

    src = _clean_snes_overscan(frame)
    if punch_zoom and src.shape[0] >= 200 and src.shape[1] >= 240:
        # Tight ~1.4x punch-in cleanly framing STY:WATER, BAR:011 092BPM, 5 piano-roll tracks, AI BRR, and VU meters!
        roi = src[16:176, 8:248]
        up = _fit_nearest(roi, vw, vh, allow_non_integer=True)
    else:
        up = _fit_nearest(src, vw, vh, allow_non_integer=True)

    vp = np.full((vh, vw, 3), (8, 10, 14), dtype=np.uint8)
    _paste_rgb(vp, up, vw // 2, vh // 2)
    lit = np.clip(vp.astype(np.float32) * optics_mul + glare_add, 0, 255)
    dst = c[vy0:vy1, vx0:vx1].astype(np.float32)
    c[vy0:vy1, vx0:vx1] = np.clip(dst * (1.0 - corner_alpha) + lit * corner_alpha, 0, 255).astype(np.uint8)

    pulse = 0.85 + 0.15 * math.sin(t_norm * math.tau * 4.0)
    _blend_rgba_onto(c, led_rgba, 0, 0, alpha_scale=pulse)

    # Parse real audio samples (handles None, mono, stereo, float32, or int16 cleanly)
    if audio_window_mono_or_stereo is not None and len(audio_window_mono_or_stereo) >= 32:
        a = np.asarray(audio_window_mono_or_stereo, dtype=np.float32)
        if np.max(np.abs(a)) > 2.0:
            a = a / 32768.0
        if a.ndim == 2 and a.shape[1] >= 2:
            left_s, right_s = a[:, 0], a[:, 1]
            mono = 0.5 * (left_s + right_s)
        else:
            mono = a.reshape(-1)
            left_s = right_s = mono
    else:
        n_syn = 1024
        tt = np.linspace(0, 1, n_syn, dtype=np.float32)
        mono = 0.25 * np.sin(2 * np.pi * (8 + t_norm * 4) * tt) * np.hanning(n_syn)
        left_s = right_s = mono

    rms = float(np.sqrt(np.mean(mono * mono) + 1e-10))
    db = max(-42.0, min(0.0, 20.0 * math.log10(rms + 1e-6)))

    # Draw live SOUND ON badge + 32-band warm gold/amber FFT spectrum + stereo phosphor oscilloscope
    strip_ov = Image.new("RGBA", (W, 130), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip_ov)
    # Local y inside strip_ov maps to canvas y = 818 + ly
    y_off = 818

    # Header row (ly = 6..38 -> canvas y = 824..856): understated matte hardware LED indicator (NO stadium banner!)
    led_lit = rms > 0.015
    f_aud = font(F_TITLE, 23)
    aud_txt = "SNES audio"
    aud_bb = sd.textbbox((0, 0), aud_txt, font=f_aud)
    pill_w = 34 + (aud_bb[2] - aud_bb[0]) + 18
    sd.rounded_rectangle([26, 7, 26 + pill_w, 39], radius=3,
                         fill=(18, 22, 30, 255), outline=(66, 74, 92, 220), width=1)
    # Warm hardware amber LED dot (gently brightens when audio is active)
    led_c = ACCENT + (255,) if led_lit else (112, 94, 52, 220)
    if led_lit:
        sd.ellipse([36, 17, 48, 29], fill=(226, 184, 87, 72))
    sd.ellipse([38, 19, 46, 27], fill=led_c)
    sd.text((56, 23), aud_txt, font=f_aud, fill=FG + (255,), anchor="lm")

    # Quiet technical micro-tag right beside indicator + understated stereo chip spec on right
    sd.text((26 + pill_w + 16, 24), "Music generated by this cartridge", font=font(F_MONO_BOLD, 16),
            fill=(146, 156, 174, 230), anchor="lm")
    mode_txt = "Tracker zoom  ·  8-ch stereo" if punch_zoom else "SPC700  ·  8-ch stereo"
    sd.text((1052, 24), mode_txt, font=font(F_MONO_BOLD, 17),
            fill=(178, 188, 206, 235), anchor="rm")

    # Left Well: 32-Band S-DSP Passband Spectrum (80 Hz .. 4.2 kHz -> matches real SNES BRR harmonics!)
    n_fft = min(2048, len(mono))
    seg_w = mono[-n_fft:] * np.hanning(n_fft).astype(np.float32)
    spec = np.abs(np.fft.rfft(seg_w)) / (n_fft * 0.12 + 1e-6)
    n_bins = len(spec)
    n_bars = 32
    # Focus across active S-DSP 32kHz musical passband (~70 Hz..4.4 kHz = bins 3..188 at 48kHz/2048)
    max_bin = min(n_bins - 1, max(38, int(n_bins * 0.185)))
    edges = np.round(np.geomspace(2, max_bin, n_bars + 1)).astype(int)

    bar_x0 = 33
    bar_w = 12
    bar_step = 15
    well_top = 48
    well_bot = 111
    well_h = well_bot - well_top  # 63 px
    n_segs = 12
    seg_step = well_h / n_segs

    for b in range(n_bars):
        lo = min(n_bins - 1, int(edges[b]))
        hi = min(n_bins, max(lo + 1, int(edges[b + 1])))
        mag = float(np.sqrt(np.mean(spec[lo:hi] ** 2) + 1e-12))
        # Perceptual dB scale with gentle upper-harmonic tilt so BOSS vs WATER timbre contrast pops visually!
        db_bin = 20.0 * math.log10(mag + 1e-6) + 46.0 + 9.0 * (b / n_bars)
        val = max(0.0, min(1.0, db_bin / 42.0))
        lit_segs = int(round(val * n_segs))
        bx = bar_x0 + b * bar_step
        for s_idx in range(n_segs):
            sy1 = int(round(well_bot - s_idx * seg_step))
            sy0 = int(round(sy1 - seg_step + 2))
            if s_idx < lit_segs:
                frac = s_idx / (n_segs - 1)
                if frac < 0.55:
                    col = (218, 174, 76, 255)
                elif frac < 0.82:
                    col = (246, 200, 88, 255)
                else:
                    col = (242, 102, 56, 255)
                sd.rectangle([bx, sy0, bx + bar_w, sy1], fill=col)
            else:
                sd.rectangle([bx, sy0, bx + bar_w, sy1], fill=(24, 28, 36, 170))
        if lit_segs > 0:
            cap_y = int(round(well_bot - lit_segs * seg_step))
            sd.rectangle([bx, max(well_top, cap_y - 2), bx + bar_w, max(well_top, cap_y)], fill=(255, 244, 214, 255))

    # Right Well: Live Stereo Phosphor Oscilloscope Waveform (x=552..1050, ly=48..112)
    ow_x0, ow_w = 552, 498
    ow_cy = 79
    ow_amp = 29.0
    n_pts = 166
    # Use last ~22ms (~1024 samples) for readable waveform cycles
    win_len = min(len(left_s), 1024)
    idx_s = np.linspace(len(left_s) - win_len, len(left_s) - 1, n_pts).astype(int)
    l_pts = left_s[idx_s]
    r_pts = right_s[idx_s]
    # Gentle auto-gain so both loud BOSS & mellow WATER read crisply
    peak_w = max(0.22, float(np.max(np.abs(l_pts))), float(np.max(np.abs(r_pts))))
    gain = min(2.4, 0.90 / peak_w)

    pts_r = [(ow_x0 + int(k * ow_w / (n_pts - 1)), int(round(ow_cy - max(-1.0, min(1.0, float(r_pts[k]) * gain)) * ow_amp))) for k in range(n_pts)]
    pts_l = [(ow_x0 + int(k * ow_w / (n_pts - 1)), int(round(ow_cy - max(-1.0, min(1.0, float(l_pts[k]) * gain)) * ow_amp))) for k in range(n_pts)]
    sd.line(pts_r, fill=(96, 198, 232, 145), width=2)
    sd.line(pts_l, fill=(242, 198, 92, 245), width=2)

    _blend_rgba_onto(c, np.array(strip_ov), 0, y_off)
    return c



# ------------------------------------------------------------------ Dreamcast VMU Shell (Pre-Cached)
_VMU_PALETTES = {
    "smoke": {
        "body_top": (58, 66, 82),
        "body_bot": (23, 27, 36),
        "border": (118, 132, 156),
        "deck_fill": (32, 37, 48, 195),
        "deck_border": (82, 92, 112, 175),
        "btn_top": (74, 83, 100),
        "btn_bot": (44, 50, 62),
        "btn_border": (20, 23, 30),
        "btn_text": (228, 234, 244),
        "wordmark": (176, 188, 208),
        "translucent": True,
        "pcb_tint": (76, 148, 112),
    },
    "pearl": {
        "body_top": (244, 242, 236),
        "body_bot": (212, 209, 200),
        "border": (166, 162, 152),
        "deck_fill": (224, 221, 212, 235),
        "deck_border": (182, 178, 168, 220),
        "btn_top": (224, 221, 214),
        "btn_bot": (190, 186, 176),
        "btn_border": (146, 142, 132),
        "btn_text": (54, 60, 68),
        "wordmark": (94, 100, 112),
        "translucent": False,
        "pcb_tint": (0, 0, 0),
    },
    "blue": {
        "body_top": (48, 98, 164),
        "body_bot": (20, 44, 82),
        "border": (112, 164, 228),
        "deck_fill": (28, 60, 108, 185),
        "deck_border": (86, 134, 196, 175),
        "btn_top": (64, 112, 174),
        "btn_bot": (34, 66, 114),
        "btn_border": (16, 34, 64),
        "btn_text": (228, 240, 255),
        "wordmark": (182, 212, 246),
        "translucent": True,
        "pcb_tint": (88, 172, 196),
    },
    "orange": {
        "body_top": (196, 78, 36),
        "body_bot": (106, 36, 16),
        "border": (238, 132, 86),
        "deck_fill": (134, 50, 22, 185),
        "deck_border": (214, 106, 62, 175),
        "btn_top": (204, 92, 48),
        "btn_bot": (128, 46, 20),
        "btn_border": (74, 22, 10),
        "btn_text": (255, 242, 234),
        "wordmark": (250, 202, 176),
        "translucent": True,
        "pcb_tint": (228, 164, 84),
    },
}


def _draw_swirl(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: float, color: tuple[int, int, int, int]) -> None:
    """Draw a tiny Sega Dreamcast-inspired spiral glyph."""
    pts = []
    for k in range(28):
        ang = 0.4 + k * 0.44
        rad = r * (k / 27.0)
        pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    w = max(1, int(round(r * 0.22)))
    draw.line(pts, fill=color, width=w, joint="curve")


@lru_cache(None)
def _vmu_shell_sprite(scale: int = 9, variant: str = "smoke", btn_a_down: bool = False) -> tuple[np.ndarray, int, int, int, int, int]:
    """Pre-render tactile Dreamcast VMU shell RGBA sprite + LCD & hardware-icon coordinates.
    Returns (rgba, pad, lcd_x, lcd_y, icon_y, shell_w).
    """
    pal = _VMU_PALETTES.get(variant, _VMU_PALETTES["smoke"])
    lcd_w, lcd_h = 48 * scale, 32 * scale
    u = scale / 9.0  # unit scale relative to hero scale=9

    pad = max(14, int(round(24 * u)))
    sw = int(round(lcd_w + 88 * u))
    icon_band_h = max(16, int(round(28 * u)))
    bezel_pad = max(8, int(round(16 * u)))
    top_area = int(round(68 * u))
    deck_h = int(round(366 * u))
    sh = top_area + (lcd_h + icon_band_h + bezel_pad * 2) + deck_h + int(round(28 * u))

    cw, ch = sw + pad * 2, sh + pad * 2
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    bx0, by0, bx1, by1 = pad, pad, pad + sw, pad + sh
    rad_top = max(14, int(round(32 * u)))
    rad_bot = max(18, int(round(42 * u)))

    # 1. Soft studio drop shadow
    sh_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(sh_im).rounded_rectangle([bx0, by0 + int(6 * u), bx1, by1 + int(10 * u)],
                                            radius=rad_bot, fill=(0, 0, 0, 175))
    sh_im = sh_im.filter(ImageFilter.GaussianBlur(max(4, int(round(10 * u)))))
    img.alpha_composite(sh_im)

    # 2. Molded polycarbonate body gradient + optional translucent PCB traces!
    body_mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(body_mask).rounded_rectangle([bx0, by0, bx1, by1], radius=rad_top, fill=255)
    body_arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    t_grad = np.clip(((yy - by0) / max(1, sh)) * 0.78 + ((xx - bx0) / max(1, sw)) * 0.22, 0.0, 1.0)
    top_c = np.array(pal["body_top"], dtype=np.float32)
    bot_c = np.array(pal["body_bot"], dtype=np.float32)
    rgb = top_c[None, None, :] * (1.0 - t_grad[..., None]) + bot_c[None, None, :] * t_grad[..., None]

    # Subtle diagonal sheen across polycarbonate
    sheen = np.exp(-(((xx - bx0) / sw * 0.65 + (yy - by0) / sh * 0.35 - 0.24) / 0.16) ** 2) * 14.0
    rgb += sheen[..., None]

    if pal["translucent"]:
        # Faint vertical PCB trace lines + subtle LC8670 IC & CR2032 battery silhouettes
        trace_pitch = max(6, int(round(14 * u)))
        traces = ((np.arange(cw) - bx0) % trace_pitch) < max(1, int(round(2 * u)))
        pcb_c = np.array(pal["pcb_tint"], dtype=np.float32)
        rgb[:, :, :] = np.where(traces[None, :, None], rgb * 0.92 + pcb_c * 0.08, rgb)
        # Subtle battery circles in lower body (left/right CR2032 glow)
        for rx_f, ry_f in [(0.26, 0.72), (0.74, 0.74)]:
            d2 = ((xx - (bx0 + sw * rx_f)) / (sw * 0.18)) ** 2 + ((yy - (by0 + sh * ry_f)) / (sw * 0.18)) ** 2
            bat = np.exp(-d2 * 1.4) * 0.10
            rgb = rgb * (1.0 - bat[..., None]) + np.array([226, 178, 86], dtype=np.float32) * bat[..., None]

    body_arr[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    body_arr[..., 3] = np.array(body_mask)
    img.alpha_composite(Image.fromarray(body_arr, "RGBA"))

    d = ImageDraw.Draw(img)
    # Crisp polycarbonate outer edge + top rim highlight
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=rad_top, outline=pal["border"] + (210,), width=max(1, int(round(2 * u))))
    d.line([(bx0 + rad_top, by0 + 2), (bx1 - rad_top, by0 + 2)], fill=(255, 255, 255, 78), width=max(1, int(round(2 * u))))

    # 3. 7-pin top controller connector slot
    conn_w = int(round(170 * u))
    conn_h = max(8, int(round(14 * u)))
    cx_mid = bx0 + sw // 2
    cy_conn = by0 + int(round(16 * u))
    d.rounded_rectangle([cx_mid - conn_w // 2, cy_conn, cx_mid + conn_w // 2, cy_conn + conn_h],
                        radius=max(3, int(round(4 * u))), fill=(12, 14, 18, 130), outline=(255, 255, 255, 34), width=1)
    for k in range(7):
        px = cx_mid - conn_w // 2 + int(round((16 + k * 23) * u))
        d.rectangle([px, cy_conn + max(2, int(round(4 * u))),
                     px + max(3, int(round(10 * u))), cy_conn + conn_h - max(2, int(round(4 * u)))],
                    fill=(188, 176, 142, 110))

    # 4. Brand row: Sega swirl + VISUAL MEMORY
    brand_y = by0 + int(round(47 * u))
    _draw_swirl(d, bx0 + int(round(46 * u)), brand_y, max(5, int(round(9 * u))), (232, 93, 34, 235))
    wm_sz = max(9, int(round(15 * u)))
    d.text((cx_mid + int(round(4 * u)), brand_y), "VISUAL MEMORY", font=font(F_MONO_BOLD, wm_sz),
           fill=pal["wordmark"] + (215,), anchor="mm")

    # 5. Deep recessed LCD bezel + olive STN backing + bottom LCD icon strip
    bez_x0 = cx_mid - lcd_w // 2 - bezel_pad
    bez_y0 = by0 + top_area
    bez_x1 = cx_mid + lcd_w // 2 + bezel_pad
    bez_y1 = bez_y0 + lcd_h + icon_band_h + bezel_pad * 2
    d.rounded_rectangle([bez_x0, bez_y0, bez_x1, bez_y1], radius=max(8, int(round(14 * u))),
                        fill=(18, 22, 28, 255), outline=(92, 102, 118, 165), width=max(1, int(round(2 * u))))

    lcd_x = cx_mid - lcd_w // 2
    lcd_y = bez_y0 + bezel_pad
    glass_pad = max(3, int(round(5 * u)))
    # Olive glass well covering LCD + hardware status icon strip
    d.rounded_rectangle([lcd_x - glass_pad, lcd_y - glass_pad,
                         lcd_x + lcd_w + glass_pad, lcd_y + lcd_h + icon_band_h + glass_pad // 2],
                        radius=max(4, int(round(6 * u))), fill=(154, 175, 143, 255),
                        outline=(72, 86, 70, 255), width=max(1, int(round(2 * u))))
    # Thin dark-olive separator above icon strip
    icon_y = lcd_y + lcd_h + max(2, int(round(4 * u)))
    d.line([(lcd_x, icon_y), (lcd_x + lcd_w, icon_y)], fill=(24, 38, 28, 52), width=1)

    # 6. Lower tactile control deck
    deck_y0 = bez_y1 + int(round(18 * u))
    deck_y1 = by1 - int(round(36 * u))
    d.rounded_rectangle([bx0 + int(round(26 * u)), deck_y0, bx1 - int(round(26 * u)), deck_y1],
                        radius=max(12, int(round(24 * u))), fill=pal["deck_fill"],
                        outline=pal["deck_border"], width=max(1, int(round(2 * u))))

    # Speaker grille dots (top-left of deck)
    for i in range(3):
        sx = bx0 + int(round((54 + i * 15) * u))
        sy = deck_y0 + int(round(26 * u))
        r_dot = max(2, int(round(4 * u)))
        d.ellipse([sx - r_dot, sy - r_dot, sx + r_dot, sy + r_dot], fill=(12, 15, 20, 170))
        d.arc([sx - r_dot, sy - r_dot, sx + r_dot, sy + r_dot], 20, 160, fill=(255, 255, 255, 45), width=1)

    # Tactile 3D D-pad (left)
    dpx = bx0 + int(round(138 * u))
    dpy = deck_y0 + int(round(158 * u))
    r_well = int(round(70 * u))
    well_a = 32 if variant == "pearl" else 95
    d.ellipse([dpx - r_well, dpy - r_well, dpx + r_well, dpy + r_well],
              fill=(12, 15, 20, well_a), outline=(255, 255, 255, 28), width=1)
    arm_w = int(round(21 * u))
    arm_l = int(round(58 * u))
    # Cast shadow under cross
    dpad_sh_a = 48 if variant == "pearl" else 115
    d.rounded_rectangle([dpx - arm_w + 2, dpy - arm_l + 3, dpx + arm_w + 2, dpy + arm_l + 3],
                        radius=max(3, int(round(6 * u))), fill=(0, 0, 0, dpad_sh_a))
    d.rounded_rectangle([dpx - arm_l + 2, dpy - arm_w + 3, dpx + arm_l + 2, dpy + arm_w + 3],
                        radius=max(3, int(round(6 * u))), fill=(0, 0, 0, dpad_sh_a))
    # Cross body
    d.rounded_rectangle([dpx - arm_w, dpy - arm_l, dpx + arm_w, dpy + arm_l],
                        radius=max(3, int(round(6 * u))), fill=pal["btn_top"] + (255,), outline=pal["btn_border"] + (255,), width=max(1, int(round(2 * u))))
    d.rounded_rectangle([dpx - arm_l, dpy - arm_w, dpx + arm_l, dpy + arm_w],
                        radius=max(3, int(round(6 * u))), fill=pal["btn_top"] + (255,), outline=pal["btn_border"] + (255,), width=max(1, int(round(2 * u))))
    # Interior fill to remove cross seam lines
    d.rectangle([dpx - arm_w + 2, dpy - arm_w + 2, dpx + arm_w - 2, dpy + arm_w - 2], fill=pal["btn_top"] + (255,))
    # Center concave thumb dimple
    r_dim = max(6, int(round(13 * u)))
    d.ellipse([dpx - r_dim, dpy - r_dim, dpx + r_dim, dpy + r_dim],
              fill=pal["btn_bot"] + (255,), outline=(0, 0, 0, 75), width=1)

    # Staggered concave A & B buttons (authentic Sega smoked/charcoal buttons, orange ring on A!)
    ab_specs = [
        (bx1 - int(round(112 * u)), deck_y0 + int(round(126 * u)), "A", True),
        (bx1 - int(round(166 * u)), deck_y0 + int(round(202 * u)), "B", False),
    ]
    r_btn = max(14, int(round(36 * u)))
    for bx, by, lbl, is_a in ab_specs:
        pressed = is_a and btn_a_down
        ox = int(round(2 * u)) if pressed else 0
        oy = int(round(3 * u)) if pressed else 0
        # Recessed socket ring (softer on matte pearl plastic)
        sock_a = 40 if variant == "pearl" else 95
        d.ellipse([bx - r_btn - 3, by - r_btn - 3, bx + r_btn + 3, by + r_btn + 3], fill=(0, 0, 0, sock_a))
        if pressed:
            # Centered Sega-orange activation ring around depressed button!
            d.ellipse([bx - r_btn + ox - 5, by - r_btn + oy - 5, bx + r_btn + ox + 5, by + r_btn + oy + 5],
                      outline=(232, 93, 34, 235), width=max(2, int(round(3 * u))))
        else:
            # Cast drop shadow
            sh_a = 55 if variant == "pearl" else 125
            d.ellipse([bx - r_btn + 2, by - r_btn + 4, bx + r_btn + 2, by + r_btn + 4], fill=(0, 0, 0, sh_a))
        fill_c = pal["btn_bot"] if pressed else pal["btn_top"]
        out_c = (232, 93, 34, 230) if is_a else pal["btn_border"] + (255,)
        d.ellipse([bx - r_btn + ox, by - r_btn + oy, bx + r_btn + ox, by + r_btn + oy],
                  fill=fill_c + (255,), outline=out_c, width=max(1, int(round(2 * u))))
        # Inner bevel highlight arc
        if not pressed:
            d.arc([bx - r_btn + 3, by - r_btn + 3, bx + r_btn - 3, by + r_btn - 3],
                  200, 340, fill=(255, 255, 255, 70), width=max(1, int(round(2 * u))))
        lbl_col = (232, 93, 34, 255) if is_a else pal["btn_text"] + (255,)
        d.text((bx + ox, by + oy), lbl, font=font(F_TITLE, max(12, int(round(24 * u)))), fill=lbl_col, anchor="mm")

    # SLEEP / MODE pills
    pill_y = deck_y1 - int(round(46 * u))
    pw, ph = int(round(38 * u)), max(8, int(round(14 * u)))
    for px_off, lbl in [(-int(round(62 * u)), "SLEEP"), (int(round(62 * u)), "MODE")]:
        px = cx_mid + px_off
        d.rounded_rectangle([px - pw // 2, pill_y - ph // 2, px + pw // 2, pill_y + ph // 2],
                            radius=ph // 2, fill=pal["btn_top"] + (255,), outline=pal["btn_border"] + (220,), width=1)
        d.text((px, pill_y + int(round(18 * u))), lbl, font=font(F_MONO_BOLD, max(8, int(round(12 * u)))),
               fill=pal["wordmark"] + (200,), anchor="mm")

    # Subtle bottom hardware mark
    d.text((cx_mid, by1 - int(round(17 * u))), "SEGA  ·  HKT-7000",
           font=font(F_MONO_BOLD, max(8, int(round(11 * u)))), fill=pal["wordmark"] + (155,), anchor="mm")

    return np.array(img), pad, lcd_x, lcd_y, icon_y + max(6, int(round(13 * u))), sw


def render_vmu_single(
    lcd_frame: np.ndarray,
    cx: int = 540,
    cy: int = 474,
    scale: int = 9,
    variant: str = "smoke",
    btn_a_down: bool = False,
    icons: Sequence[str] = ("GAME",),
    canvas: np.ndarray | None = None,
    shell_color: str | None = None,
) -> np.ndarray:
    """Place a tactile Dreamcast VMU shell onto canvas (or fresh VMU stage_bg)."""
    c = stage_bg("VMU", STAGE_H, W).copy() if canvas is None else canvas
    v_use = shell_color if shell_color is not None else variant
    rgba, _pad, lcd_x, lcd_y, icon_cy, _sw = _vmu_shell_sprite(scale, v_use, btn_a_down)
    sh, sw = rgba.shape[:2]
    x0 = cx - sw // 2
    y0 = cy - sh // 2
    _blend_rgba_onto(c, rgba, x0, y0)

    # Paste photorealistic STN olive LCD (+2px pixel drop shadow!)
    lcd_rgb = upscale_vmu_lcd(lcd_frame, scale=scale, with_glass_optics=True)
    lh, lw = lcd_rgb.shape[:2]
    lx0, ly0 = x0 + lcd_x, y0 + lcd_y
    _paste_rgb(c, lcd_rgb, lx0 + lw // 2, ly0 + lh // 2)

    # Draw dynamic LCD status icons inside olive strip (FILE / GAME / CLK / FLSH)
    active = {s.upper() for s in icons}
    icon_names = ("FILE", "GAME", "CLK", "FLSH")
    u = scale / 9.0
    if scale >= 4:
        im_strip = Image.fromarray(c[max(0, y0 + icon_cy - int(12 * u)):min(c.shape[0], y0 + icon_cy + int(12 * u)),
                                     max(0, lx0):min(c.shape[1], lx0 + lw)])
        idraw = ImageDraw.Draw(im_strip)
        ih_s, iw_s = im_strip.size[1], im_strip.size[0]
        f_ic = font(F_MONO_BOLD, max(8, int(round(13 * u))))
        for idx, name in enumerate(icon_names):
            ix = int((idx + 0.5) * iw_s / 4.0)
            col = (22, 36, 26) if name in active else (112, 132, 104)
            idraw.text((ix, ih_s // 2), name, font=f_ic, fill=col, anchor="mm")
        ry0 = max(0, y0 + icon_cy - int(12 * u))
        rx0 = max(0, lx0)
        c[ry0:ry0 + ih_s, rx0:rx0 + iw_s] = np.array(im_strip)

    return c



@lru_cache(None)
def _vmu_split_bg(shell_color: str = "pearl") -> np.ndarray:
    """Subtle shell-tinted VMU studio backdrop for color-coded Act III continuity."""
    base = stage_bg("VMU", STAGE_H, W).astype(np.float32)
    yy, xx = np.mgrid[0:STAGE_H, 0:W].astype(np.float32)
    left_glow = np.exp(-(((xx - 254.0) / 280.0) ** 2 + ((yy - 474.0) / 380.0) ** 2))
    sc = shell_color.lower()
    if sc == "blue":
        base += left_glow[..., None] * np.array([4.0, 16.0, 38.0], dtype=np.float32)
    elif sc == "pearl":
        base += left_glow[..., None] * np.array([14.0, 16.0, 12.0], dtype=np.float32)
    elif sc == "orange":
        base += left_glow[..., None] * np.array([28.0, 11.0, 4.0], dtype=np.float32)
    else:  # smoke
        base += left_glow[..., None] * np.array([18.0, 9.0, 5.0], dtype=np.float32)
    return np.clip(base, 0, 255).astype(np.uint8)


def render_vmu_split_stage(
    vmu_frame: np.ndarray,
    right_panel: np.ndarray,
    shell_color: str = "pearl",
    btn_a_down: bool = False,
    icons: Sequence[str] = ("GAME", "FLSH"),
) -> np.ndarray:
    """Color-coded Act III VMU split stage (948x1080 RGB) with pixel-exact continuity to Seg 15 X-Ray.

    - Left: Tactile Dreamcast VMU (`smoke` / `pearl` / `blue` / `orange`) locked at (cx=254, cy=474, scale=7).
    - Right: Real-data telemetry panel cleanly centered inside x=504..1052, y=24..924 (accepts 542x842 or 548x900).
    """
    c = _vmu_split_bg(shell_color).copy()
    render_vmu_single(
        vmu_frame,
        cx=254,
        cy=474,
        scale=7,
        variant=shell_color,
        btn_a_down=btn_a_down,
        icons=icons,
        canvas=c,
    )
    if right_panel is not None:
        rp = _to_rgb(right_panel)
        rh, rw = rp.shape[:2]
        max_w, max_h = 548, 900
        if rw > max_w or rh > max_h:
            sc = min(max_w / rw, max_h / rh)
            rp = np.array(Image.fromarray(rp).resize((int(round(rw * sc)), int(round(rh * sc))), Image.LANCZOS))
        _paste_rgb(c, rp, 778, 474)
    return c



def render_vmu_rack(lcd_frames_3: Sequence[np.ndarray], t_norm: float = 0.0) -> np.ndarray:
    """Render 3 side-by-side Dreamcast VMUs in Smoke / Pearl / Sega Blue (948x1080 RGB)."""
    c = stage_bg("VMU", STAGE_H, W).copy()
    variants = ("smoke", "pearl", "blue")
    cxs = (194, 540, 886)
    cys = (526, 508, 526)
    labels = ("Text · 106K params", "Image gen · 129K params", "Code & sound · 79K params")
    specs = ("491 / 512 B RAM", "466 / 512 B RAM", "486 / 512 B RAM")

    # Calm matte studio bench header (harmonized with v18/v19/v20 Analogue typography — explicit units!)
    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.text((W // 2, 48), "Dreamcast VMU · 600 kHz 8-bit CPU · 512 B RAM",
           font=font(F_MONO_BOLD, 19), fill=(198, 208, 222, 240), anchor="mm")
    d.line([(40, 76), (W - 40, 76)], fill=(255, 255, 255, 28), width=1)

    vmu_matte_acc = (212, 108, 62)
    f_vmu_lbl = font(F_TITLE, 20)
    for i in range(3):
        cx = cxs[i]
        # Clean matte Dieter Rams channel card above each VMU (308x72px, explicit params units, crisp on 360px phones)
        d.rectangle([cx - 154, 94, cx + 154, 166], fill=(15, 18, 25, 238), outline=(56, 64, 78, 220), width=1)
        d.rectangle([cx - 154, 94, cx - 150, 166], fill=vmu_matte_acc + (235,))
        _draw_middot_text(d, (cx - 138, 117), labels[i], f_vmu_lbl, fill=FG + (255,), anchor="lm")
        d.text((cx - 138, 146), specs[i], font=font(F_MONO_BOLD, 16), fill=(224, 140, 96, 245), anchor="lm")

    _blend_rgba_onto(c, np.array(ov), 0, 0)

    blink_idx = int(t_norm * 12) % 3
    for i in range(3):
        f = lcd_frames_3[min(i, len(lcd_frames_3) - 1)]
        icons = ("GAME", "FLSH") if (i == blink_idx or int(t_norm * 18) % 2 == 0) else ("GAME",)
        btn_down = (i == blink_idx) and ((t_norm * 12) % 1.0 < 0.25)
        render_vmu_single(
            f,
            cx=cxs[i],
            cy=cys[i],
            scale=5,
            variant=variants[i],
            btn_a_down=btn_down,
            icons=icons,
            canvas=c,
        )
    return c



# ------------------------------------------------------------------ Intel 386 Textured VGA CRT Shell
@lru_cache(None)
def _pc386_crt_sprite(box: int = 512, hdd_blink: bool = False) -> tuple[np.ndarray, int, int, int, int, np.ndarray, np.ndarray]:
    """Pre-render 1991 putty-beige 4:3 VGA CRT monitor + desktop base with ABS plastic grain.
    box = target square cat display size inside the 4:3 tube.
    Returns (rgba, tube_x, tube_y, tube_w, tube_h, tube_corner_alpha, tube_optics_mul).
    """
    u = box / 512.0
    dos_bar_h = max(32, int(round(52 * u)))
    tube_pad_x = max(14, int(round(36 * u)))
    tube_pad_b = max(10, int(round(18 * u)))
    tube_w = box + tube_pad_x * 2
    tube_h = box + dos_bar_h + tube_pad_b
    # Ensure pleasant 4:3-ish CRT aperture proportions
    tube_w = max(tube_w, int(round(tube_h * 1.18)))

    bezel_side = max(24, int(round(56 * u)))
    bezel_top = max(22, int(round(48 * u)))
    bezel_bot = max(36, int(round(78 * u)))
    mon_w = tube_w + bezel_side * 2
    mon_h = tube_h + bezel_top + bezel_bot
    neck_h = max(14, int(round(26 * u)))
    base_h = max(36, int(round(68 * u)))
    pad = max(16, int(round(24 * u)))

    cw = mon_w + pad * 2
    ch = mon_h + neck_h + base_h + pad * 2
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    mx0, my0, mx1, my1 = pad, pad, pad + mon_w, pad + mon_h

    # 1. Soft drop shadow
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([mx0, my0 + 8, mx1, my1 + 10], radius=max(12, int(28 * u)), fill=(0, 0, 0, 185))
    sh = sh.filter(ImageFilter.GaussianBlur(max(5, int(11 * u))))
    img.alpha_composite(sh)

    # 2. Textured putty-beige ABS plastic chassis with deterministic mold grain
    mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([mx0, my0, mx1, my1], radius=max(12, int(26 * u)), fill=255)
    # Neck + desktop chassis stand
    neck_w = int(round(mon_w * 0.28))
    base_w = int(round(mon_w * 0.78))
    cx_mid = cw // 2
    md.rectangle([cx_mid - neck_w // 2, my1 - 4, cx_mid + neck_w // 2, my1 + neck_h + 4], fill=255)
    md.rounded_rectangle([cx_mid - base_w // 2, my1 + neck_h, cx_mid + base_w // 2, my1 + neck_h + base_h],
                         radius=max(6, int(12 * u)), fill=255)

    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    g_t = np.clip(((yy - my0) / max(1, mon_h)) * 0.75 + ((xx - mx0) / max(1, mon_w)) * 0.25, 0.0, 1.0)
    c_top = np.array([226.0, 217.0, 196.0], dtype=np.float32)
    c_bot = np.array([186.0, 176.0, 152.0], dtype=np.float32)
    plastic = c_top[None, None, :] * (1.0 - g_t[..., None]) + c_bot[None, None, :] * g_t[..., None]
    # Darken neck slightly for recess depth
    in_neck = (yy >= my1) & (yy <= my1 + neck_h)
    plastic[in_neck] *= 0.80
    # Deterministic fine ABS mold grain (1.5%)
    rng = np.random.default_rng(386)
    plastic += rng.normal(0.0, 2.6, size=(ch, cw, 1)).astype(np.float32)

    body = np.zeros((ch, cw, 4), dtype=np.uint8)
    body[..., :3] = np.clip(plastic, 0, 255).astype(np.uint8)
    body[..., 3] = np.array(mask)
    img.alpha_composite(Image.fromarray(body, "RGBA"))

    d = ImageDraw.Draw(img)
    # Outer monitor bezel edge & top highlight
    d.rounded_rectangle([mx0, my0, mx1, my1], radius=max(12, int(26 * u)),
                        outline=(140, 130, 108, 255), width=max(2, int(3 * u)))
    d.line([(mx0 + int(24 * u), my0 + 2), (mx1 - int(24 * u), my0 + 2)], fill=(252, 248, 236, 165), width=2)

    # 3. 4-face beveled inner CRT recess
    tx0 = mx0 + bezel_side
    ty0 = my0 + bezel_top
    tx1 = tx0 + tube_w
    ty1 = ty0 + tube_h
    bev = max(8, int(round(18 * u)))
    # Top overhang (darkest), left, right, bottom ledge (lightest catching key light)
    d.polygon([(tx0 - bev, ty0 - bev), (tx1 + bev, ty0 - bev), (tx1, ty0), (tx0, ty0)], fill=(122, 114, 98, 255))
    d.polygon([(tx0 - bev, ty0 - bev), (tx0, ty0), (tx0, ty1), (tx0 - bev, ty1 + bev)], fill=(148, 138, 118, 255))
    d.polygon([(tx1, ty0), (tx1 + bev, ty0 - bev), (tx1 + bev, ty1 + bev), (tx1, ty1)], fill=(168, 158, 136, 255))
    d.polygon([(tx0, ty1), (tx1, ty1), (tx1 + bev, ty1 + bev), (tx0 - bev, ty1 + bev)], fill=(232, 224, 206, 255))
    # Dark CRT tube surround
    d.rounded_rectangle([tx0 - 4, ty0 - 4, tx1 + 4, ty1 + 4], radius=max(8, int(16 * u)),
                        fill=(14, 16, 16, 255), outline=(56, 54, 50, 255), width=2)

    # 4. Metallic 386DX-33 case badge (bottom-left of monitor rim)
    badge_y = my1 - bezel_bot // 2
    bx_b = mx0 + bezel_side
    bw_b = max(72, int(round(138 * u)))
    bh_b = max(18, int(round(28 * u)))
    d.rounded_rectangle([bx_b, badge_y - bh_b // 2, bx_b + bw_b, badge_y + bh_b // 2],
                        radius=3, fill=(214, 218, 224, 255), outline=(120, 124, 132, 255), width=1)
    d.rectangle([bx_b + 2, badge_y - bh_b // 2 + 2, bx_b + max(5, int(9 * u)), badge_y + bh_b // 2 - 2],
                fill=(38, 116, 204, 255))
    d.text((bx_b + max(10, int(16 * u)), badge_y), "386DX-33 · VGA",
           font=font(F_MONO_BOLD, max(9, int(round(13 * u)))), fill=(32, 36, 44, 255), anchor="lm")

    # Contrast/brightness ridges + glowing green power LED (bottom-right)
    for k in range(3):
        rx = tx1 - int(round((72 + k * 14) * u))
        d.rectangle([rx, badge_y - int(8 * u), rx + max(3, int(6 * u)), badge_y + int(8 * u)],
                    fill=(152, 142, 122, 255), outline=(114, 106, 88, 255), width=1)
    # Green power LED with halo
    led_x = tx1 - int(round(20 * u))
    glow_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_im)
    r_g = max(8, int(round(14 * u)))
    gd.ellipse([led_x - r_g, badge_y - r_g, led_x + r_g, badge_y + r_g], fill=(74, 222, 128, 125))
    # Optional flickering amber HDD activity LED on the desktop base!
    by_base = my1 + neck_h + base_h // 2
    hdd_x = cx_mid + base_w // 2 - int(round(42 * u))
    if hdd_blink:
        gd.ellipse([hdd_x - r_g, by_base - r_g, hdd_x + r_g, by_base + r_g], fill=(255, 148, 38, 160))
    glow_im = glow_im.filter(ImageFilter.GaussianBlur(max(3, int(6 * u))))
    img.alpha_composite(glow_im)

    d = ImageDraw.Draw(img)
    pw_l = max(8, int(round(16 * u)))
    ph_l = max(5, int(round(10 * u)))
    d.rectangle([led_x - pw_l // 2, badge_y - ph_l // 2, led_x + pw_l // 2, badge_y + ph_l // 2],
                fill=(74, 222, 128, 255), outline=(28, 118, 56, 255), width=1)

    # Desktop PC base details: 3.5" floppy drive slit + ventilation grilles + HDD LED
    d.rounded_rectangle([cx_mid - base_w // 2, my1 + neck_h, cx_mid + base_w // 2, my1 + neck_h + base_h],
                        radius=max(6, int(12 * u)), outline=(136, 126, 104, 255), width=max(1, int(2 * u)))
    # Floppy slit (left-center)
    fx0 = cx_mid - base_w // 2 + int(round(36 * u))
    d.rectangle([fx0, by_base - max(3, int(4 * u)), fx0 + int(round(104 * u)), by_base + max(3, int(4 * u))],
                fill=(52, 48, 42, 255))
    d.rectangle([fx0 + int(round(78 * u)), by_base + max(5, int(7 * u)),
                 fx0 + int(round(102 * u)), by_base + max(10, int(14 * u))], fill=(142, 132, 112, 255))
    # Intake vents
    for i in range(6):
        vx = cx_mid + int(round((-10 + i * 18) * u))
        d.line([(vx, by_base - int(12 * u)), (vx, by_base + int(12 * u))], fill=(134, 124, 104, 255), width=max(2, int(3 * u)))
    # HDD LED indicator + label
    hdd_col = (255, 162, 48, 255) if hdd_blink else (92, 62, 34, 255)
    d.ellipse([hdd_x - max(3, int(5 * u)), by_base - max(3, int(5 * u)),
               hdd_x + max(3, int(5 * u)), by_base + max(3, int(5 * u))],
              fill=hdd_col, outline=(72, 64, 52, 255), width=1)
    d.text((hdd_x - max(10, int(16 * u)), by_base), "HDD", font=font(F_MONO_BOLD, max(8, int(11 * u))),
           fill=(98, 90, 76, 220), anchor="rm")

    # Tube rounded corner mask + CRT scanlines/vignette
    cm = Image.new("L", (tube_w, tube_h), 0)
    ImageDraw.Draw(cm).rounded_rectangle([0, 0, tube_w - 1, tube_h - 1], radius=max(8, int(14 * u)), fill=255)
    tube_corner = (np.array(cm, dtype=np.float32) / 255.0)[..., None]

    tyy, txx = np.mgrid[0:tube_h, 0:tube_w].astype(np.float32)
    scan = np.ones((tube_h, tube_w), dtype=np.float32)
    scan[2::3, :] = 0.90
    tnx = (txx - tube_w * 0.5) / (tube_w * 0.5)
    tny = (tyy - tube_h * 0.5) / (tube_h * 0.5)
    vig = np.clip(1.0 - (tnx * tnx + tny * tny) * 0.11, 0.80, 1.0)
    top_sh = np.clip(tyy / max(4.0, 10.0 * u), 0.72, 1.0)
    tube_mul = (scan * vig * top_sh)[..., None]

    return np.array(img), tx0, ty0, tube_w, tube_h, tube_corner, tube_mul


def render_386_crt(
    cat_frame: np.ndarray,
    step_label: str = "STEP 08/08",
    hdd_blink: bool = False,
    cx: int = 540,
    cy: int = 460,
    box: int = 512,
    canvas: np.ndarray | None = None,
) -> np.ndarray:
    """Render textured 1991 putty-beige 4:3 VGA CRT with live MS-DOS console header inside tube."""
    c = stage_bg("386", STAGE_H, W).copy() if canvas is None else canvas
    rgba, tx0, ty0, tw, th, corner_a, tube_mul = _pc386_crt_sprite(box, hdd_blink)
    sh, sw = rgba.shape[:2]
    x0 = cx - sw // 2
    y0 = cy - sh // 2
    _blend_rgba_onto(c, rgba, x0, y0)

    # Compose 4:3 VGA CRT tube interior: live MS-DOS console bar + crisp cat image
    u = box / 512.0
    dos_bar_h = max(32, int(round(52 * u)))
    tube = np.full((th, tw, 3), (11, 14, 12), dtype=np.uint8)

    # Draw authentic MS-DOS VGA text bar at top of tube
    dos_im = Image.fromarray(tube[:dos_bar_h, :])
    dd = ImageDraw.Draw(dos_im)
    f_dos = font(F_PTMONO, max(11, int(round(16 * u))))
    f_dos_sm = font(F_PTMONO, max(10, int(round(14 * u))))
    pad_t = max(10, int(round(16 * u)))
    dd.text((pad_t, int(round(16 * u))), "C:\\> PERSIAN.EXE", font=f_dos, fill=(92, 236, 138), anchor="lm")
    dd.text((tw - pad_t, int(round(16 * u))), step_label, font=f_dos, fill=(236, 244, 232), anchor="rm")
    dd.text((pad_t, int(round(37 * u))), "i386DX-33 · VGA MODE 13h · NO 387 FPU", font=f_dos_sm, fill=(138, 176, 148), anchor="lm")
    dd.line([(pad_t, dos_bar_h - 2), (tw - pad_t, dos_bar_h - 2)], fill=(42, 82, 54), width=1)
    tube[:dos_bar_h, :] = np.array(dos_im)

    # Place crisp cat frame below DOS bar
    cat_up = _fit_nearest(cat_frame, box, box, allow_non_integer=True)
    cat_cy = dos_bar_h + (th - dos_bar_h) // 2
    _paste_rgb(tube, cat_up, tw // 2, cat_cy)

    # Apply subtle VGA scanlines + corner vignette + glass specular arc
    tyy, txx = np.mgrid[0:th, 0:tw].astype(np.float32)
    glare = np.exp(-(((txx / tw - 0.16) ** 2) / 0.06 + ((tyy / th - 0.12) ** 2) / 0.03)) * 10.0
    lit = np.clip(tube.astype(np.float32) * tube_mul + glare[..., None], 0, 255)

    # Composite tube onto canvas safely with bounds clipping
    gx0, gy0 = x0 + tx0, y0 + ty0
    sx0, sy0 = max(0, -gx0), max(0, -gy0)
    dx0, dy0 = max(0, gx0), max(0, gy0)
    cw, ch = c.shape[1], c.shape[0]
    ww = min(tw - sx0, cw - dx0)
    hh = min(th - sy0, ch - dy0)
    if ww > 0 and hh > 0:
        ca = corner_a[sy0:sy0 + hh, sx0:sx0 + ww]
        dst = c[dy0:dy0 + hh, dx0:dx0 + ww].astype(np.float32)
        c[dy0:dy0 + hh, dx0:dx0 + ww] = np.clip(
            dst * (1.0 - ca) + lit[sy0:sy0 + hh, sx0:sx0 + ww] * ca, 0, 255
        ).astype(np.uint8)
    return c



@lru_cache(None)
def _pc386_solo_bg() -> np.ndarray:
    """Pre-cached Intel 386 solo stage backdrop: left hardware bench + right 520x840 telemetry bay."""
    c = stage_bg("386", STAGE_H, W).copy()
    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    acc = PLAT_COLORS["386"]

    # Crisp subtle vertical desk seam between left 386 CRT bench (x=0..522) and right Memory Wall bay (x=524..1080)
    d.line([(522, 36), (522, STAGE_H - 36)], fill=(74, 222, 128, 42), width=1)

    # Top-left hardware identification header (x=22..510, y=54..148 — top-aligned with right 520x840 panel!)
    d.rectangle([22, 54, 510, 148], fill=(14, 19, 17, 238), outline=(56, 86, 68, 220), width=1)
    d.rectangle([22, 54, 29, 148], fill=acc + (255,))
    d.text((44, 84), "INTEL 386 PC  ·  MS-DOS", font=font(F_DISPLAY, 35), fill=FG + (255,), anchor="lm")
    d.text((44, 124), "i386DX-33  ·  8 MB RAM  ·  VGA MODE 13h", font=font(F_MONO_BOLD, 16), fill=acc + (240,), anchor="lm")

    # Subtle recessed border frame around right 520x840 explainer bay (x=534..1054, y=54..894)
    d.rectangle([533, 53, 1055, 895], outline=(62, 82, 70, 180), width=1)

    _blend_rgba_onto(c, np.array(ov), 0, 0)
    return c



def render_386_solo_stage(
    pc_frame: np.ndarray,
    right_panel: np.ndarray | None = None,
    step_idx: int = 0,
    total_steps: int = 8,
    hdd_blink: bool = False,
) -> np.ndarray:
    """Dedicated Solo Intel 386 stage (948x1080 RGB):
    - Left: Putty-beige 1991 386DX-33 VGA CRT + live MS-DOS step progress gauge (x=22..510, y=54..894).
    - Right: Honest 8 MB MS-DOS Memory Wall explainer panel cleanly centered inside x=534..1054, y=54..894.
    """
    c = _pc386_solo_bg().copy()
    step_c = max(0, min(total_steps, int(step_idx)))
    is_done = step_c >= total_steps
    step_lbl = "DONE · 128×128" if is_done else f"STEP {step_c:02d}/{total_steps:02d}"
    blink = bool(hdd_blink) or (0 < step_c < total_steps and (step_c % 2 == 1))

    # Hero beige 1991 VGA CRT centered cleanly in left bench (box=312 -> ~486x490px monitor)
    render_386_crt(
        pc_frame,
        step_label=step_lbl,
        hdd_blink=blink,
        cx=266,
        cy=468,
        box=312,
        canvas=c,
    )

    # Bottom-left live DOS denoising step gauge (x=22..510, y=774..894 — bottom-aligned flush with y=894!)
    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    acc = PLAT_COLORS["386"]
    d.rectangle([22, 774, 510, 894], fill=(13, 18, 16, 238), outline=(54, 82, 66, 220), width=1)
    d.rectangle([22, 774, 29, 894], fill=acc + (255,))
    d.text((44, 804), "C:\\> PERSIAN.EXE", font=font(F_MONO_BOLD, 19), fill=acc + (255,), anchor="lm")
    st_txt = "DONE · 128×128 VGA" if is_done else f"DENOISING  {step_c:02d} / {total_steps:02d}"
    st_col = (74, 222, 128, 255) if is_done else (226, 184, 87, 255)
    d.text((494, 804), st_txt, font=font(F_MONO_BOLD, 18), fill=st_col, anchor="rm")

    # 8 chunky phosphor-green step LED blocks (x=44..494, y=832..874)
    n_seg = max(1, total_steps)
    gap_b = 7
    bx0 = 44
    bw = (450 - gap_b * (n_seg - 1)) // n_seg
    for i in range(n_seg):
        sx0 = bx0 + i * (bw + gap_b)
        lit = i < step_c
        cur = (not is_done) and (i == step_c)
        if lit:
            fill_b = (74, 222, 128, 245)
            out_b = (150, 255, 190, 255)
        elif cur:
            fill_b = (226, 184, 87, 220)
            out_b = (255, 220, 120, 255)
        else:
            fill_b = (22, 32, 26, 255)
            out_b = (48, 70, 58, 220)
        d.rectangle([sx0, 832, sx0 + bw, 874], fill=fill_b, outline=out_b, width=1)

    _blend_rgba_onto(c, np.array(ov), 0, 0)

    # Mount right telemetry panel cleanly inside x=534..1054, y=24..924 (520x840 pastes 1:1 exact at y=54..894!)
    if right_panel is not None:
        rp = _to_rgb(right_panel)
        rh, rw = rp.shape[:2]
        max_w, max_h = 528, 900
        if rw > max_w or rh > max_h:
            sc = min(max_w / rw, max_h / rh)
            rp = np.array(Image.fromarray(rp).resize((int(round(rw * sc)), int(round(rh * sc))), Image.LANCZOS))
        _paste_rgb(c, rp, 794, 474)
    return c



# ------------------------------------------------------------------ Dynamic Layouts
@lru_cache(None)
def _macro_overlay_cache() -> tuple[np.ndarray, np.ndarray]:
    """Pre-compute subtle CRT scanlines + edge vignette + microscope corner brackets for macro punch-ins."""
    yy, xx = np.mgrid[0:STAGE_H, 0:W].astype(np.float32)
    scan = np.ones((STAGE_H, W), dtype=np.float32)
    scan[3::4, :] = 0.90
    nx = (xx - W * 0.5) / (W * 0.5)
    ny = (yy - STAGE_H * 0.5) / (STAGE_H * 0.5)
    vig = np.clip(1.0 - (nx * nx + ny * ny) * 0.12, 0.78, 1.0)
    mul = (scan * vig)[..., None]

    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    b, L = 24, 22
    col = (244, 246, 250, 115)
    # 4 calibrated loupe corner brackets
    d.line([(b, b + L), (b, b), (b + L, b)], fill=col, width=2)
    d.line([(W - b - L, b), (W - b, b), (W - b, b + L)], fill=col, width=2)
    d.line([(b, STAGE_H - b - L), (b, STAGE_H - b), (b + L, STAGE_H - b)], fill=col, width=2)
    d.line([(W - b - L, STAGE_H - b), (W - b, STAGE_H - b), (W - b, STAGE_H - b - L)], fill=col, width=2)
    return mul, np.array(ov)


def render_macro(
    frame: np.ndarray,
    crop_box: tuple[int, int, int, int],
    zoom_pad: int = 0,
    lcd: bool = False,
    show_brackets: bool = False,
) -> np.ndarray:
    """Edge-to-edge macro punch-in on a native ROI (948x1080 RGB). Preserves razor-sharp pixels.
    show_brackets defaults False for clean Analogue Pocket borderless framing (zero stray viewfinder brackets!).
    """
    src = _to_rgb(frame)
    fh, fw = src.shape[:2]
    x0, y0, x1, y1 = crop_box
    x0 = max(0, min(fw - 2, x0 - zoom_pad))
    y0 = max(0, min(fh - 2, y0 - zoom_pad))
    x1 = max(x0 + 2, min(fw, x1 + zoom_pad))
    y1 = max(y0 + 2, min(fh, y1 + zoom_pad))
    roi = src[y0:y1, x0:x1]

    if lcd:
        # Render photorealistic macro STN LCD pixels!
        c = stage_bg("VMU", STAGE_H, W).copy()
        rh, rw = roi.shape[:2]
        scale = max(6, min(W // rw, STAGE_H // rh))
        # Use native STN shadow & pixel grid on the cropped ROI
        lum = roi.mean(axis=2)
        ink = lum < 105.0
        lh, lw = rh * scale, rw * scale
        out = np.empty((lh, lw, 3), dtype=np.float32)
        out[:] = LCD_BG
        ink_up = ink.repeat(scale, axis=0).repeat(scale, axis=1)
        gap = max(1, scale // 10)
        grid = np.ones((lh, lw), dtype=bool)
        for k in range(gap):
            grid[k::scale, :] = False
            grid[:, k::scale] = False
        cells = ink_up & grid
        sh = max(2, scale // 5)
        sh_mask = np.zeros((lh, lw), dtype=bool)
        sh_mask[sh:, sh:] = cells[:-sh, :-sh]
        sh_only = sh_mask & (~cells)
        out[sh_only] = out[sh_only] * 0.76 + LCD_INK * 0.24
        out[cells] = LCD_INK
        out[ink_up & (~cells)] = out[ink_up & (~cells)] * 0.76 + LCD_INK * 0.24
        _paste_rgb(c, np.clip(out, 0, 255).astype(np.uint8), W // 2, STAGE_H // 2)
        if show_brackets:
            _, brackets = _macro_overlay_cache()
            _blend_rgba_onto(c, brackets, 0, 0)
        return c

    roi_h, roi_w = roi.shape[:2]
    roi_aspect = roi_w / max(1, roi_h)
    mul, brackets = _macro_overlay_cache()
    if 0.65 <= roi_aspect <= 1.75:
        filled = _cover_nearest(roi, W, STAGE_H)
        c = np.clip(filled.astype(np.float32) * mul, 0, 255).astype(np.uint8)
    else:
        # Wide/tall strips (e.g. JIT $70:0130 hex bar) fit full-width cleanly so zero text clips!
        c = stage_bg("SNES", STAGE_H, W).copy()
        fitted = _fit_nearest(roi, W - 40, STAGE_H - 80, allow_non_integer=True)
        ff = fitted.astype(np.float32)
        ff[3::4, :] *= 0.90
        fitted = np.clip(ff, 0, 255).astype(np.uint8)
        _paste_rgb(c, fitted, W // 2, STAGE_H // 2)
        # Subtle machined frame around wide macro strip
        fh_m, fw_m = fitted.shape[:2]
        fx0, fy0 = W // 2 - fw_m // 2, STAGE_H // 2 - fh_m // 2
        fr_ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fr_ov)
        fd.rectangle([fx0 - 4, fy0 - 4, fx0 + fw_m + 3, fy0 + fh_m + 3], outline=ACCENT + (200,), width=2)
        _blend_rgba_onto(c, np.array(fr_ov), 0, 0)
    if show_brackets:
        _blend_rgba_onto(c, brackets, 0, 0)
    return c



def render_split_2(
    left_img: np.ndarray | Sequence[np.ndarray],
    right_img: np.ndarray | Sequence[str] | None = None,
    left_tag: str = "",
    right_tag: str = "",
    bottom_strip: np.ndarray | None = None,
    header_text: str = "SUPERFX 21.4 MHz · 64 KB SRAM",
    show_vs: bool = False,
    footers_2: Sequence[str] | None = None,
) -> np.ndarray:
    """Spacious side-by-side 2-SNES PVM layout (948x1080 RGB, 512x448 exact 2x pixels each).

    Supports both:
    - v18/v19 signature: render_split_2(frames_2, tags_2, header_text=..., footers_2=[...])
    - legacy signature: render_split_2(left_img, right_img, left_tag, right_tag, bottom_strip=None, header_text=...)
    Left/right viewports remain locked at x=20..532 & x=548..1060, y=270..718 (exact verify_stability.py ROIs!).
    """
    if isinstance(left_img, (list, tuple)):
        frames_2 = left_img
        tags_2 = right_img if isinstance(right_img, (list, tuple)) else ("", "")
        if isinstance(left_tag, str) and left_tag:
            header_text = left_tag
        l_img = frames_2[0]
        r_img = frames_2[min(1, len(frames_2) - 1)]
        l_tag = str(tags_2[0]) if len(tags_2) > 0 else ""
        r_tag = str(tags_2[1]) if len(tags_2) > 1 else ""
    else:
        l_img = left_img
        r_img = right_img if right_img is not None else left_img
        l_tag = left_tag
        r_tag = right_tag

    c = stage_bg("SNES", STAGE_H, W).copy()
    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    strip_h = bottom_strip.shape[0] if bottom_strip is not None else 0
    hdr_h = 70 if (l_tag or r_tag) else 0
    foot_h = 54 if (footers_2 is not None and bottom_strip is None) else 0
    col_w = 516  # 512px exact 2x integer SNES width + 2px matte border each side!
    gap = 12
    lx0 = (W - (col_w * 2 + gap)) // 2  # 18  -> inner image x=20..532
    rx0 = lx0 + col_w + gap             # 546 -> inner image x=548..1060
    inner_w = col_w - 4                 # 512 px

    avail_h_max = STAGE_H - 22 - (strip_h + 28 if bottom_strip is not None else 24)
    img_h_cap = avail_h_max - hdr_h - foot_h - 14
    fitted_pair: list[np.ndarray] = []
    for img in (l_img, r_img):
        clean = _clean_snes_overscan(img)
        fitted = _fit_nearest(clean, inner_w, img_h_cap, allow_non_integer=(clean.shape[1] > inner_w or clean.shape[0] > img_h_cap))
        if fitted.shape[0] >= 120:
            f_arr = fitted.astype(np.float32)
            f_arr[3::4, :] *= 0.93
            fitted = f_arr.astype(np.uint8)
        fitted_pair.append(fitted)

    if bottom_strip is not None:
        top_y = 22
        avail_h = avail_h_max
        img_cy = top_y + hdr_h + (avail_h - hdr_h) // 2
    else:
        # Lock exact viewport y=270..718 (img_cy=494) for 512x448 SNES pairs -> 100% inside verify_stability ROIs!
        max_fh = max(fp.shape[0] for fp in fitted_pair)
        pad_b = foot_h if foot_h else 18
        avail_h = min(avail_h_max, hdr_h + max_fh + pad_b)
        top_y = (270 - hdr_h) if (hdr_h == 70 and max_fh == 448) else (STAGE_H - avail_h) // 2
        img_cy = top_y + hdr_h + max_fh // 2

    # Calm Dieter Rams single-era matte accent (muted SuperFX brass)
    left_accent = (208, 174, 100)
    right_accent = PLAT_COLORS["386"] if "386" in r_tag.upper() else (208, 174, 100)
    f_list = list(footers_2) if footers_2 is not None else ["", ""]

    for idx_p, (x0, tag, acc) in enumerate([(lx0, l_tag, left_accent), (rx0, r_tag, right_accent)]):
        panel_y0 = top_y
        panel_y1 = top_y + avail_h
        d.rectangle([x0, panel_y0, x0 + col_w, panel_y1], fill=(11, 13, 18, 240), outline=(56, 64, 78, 225), width=1)
        if hdr_h:
            d.rectangle([x0 + 1, panel_y0 + 1, x0 + col_w - 1, panel_y0 + hdr_h - 1], fill=(16, 19, 26, 255))
            d.rectangle([x0 + 1, panel_y0 + 1, x0 + 5, panel_y0 + hdr_h - 1], fill=acc + (225,))
            if "·" in tag or "•" in tag:
                sep = "·" if "·" in tag else "•"
                t_main, t_sub = [s.strip() for s in tag.split(sep, 1)]
                _draw_middot_text(d, (x0 + 20, panel_y0 + 22), t_main, font(F_TITLE, 24), fill=FG + (255,), anchor="lm")
                d.text((x0 + 20, panel_y0 + 48), t_sub, font=font(F_MONO_BOLD, 15), fill=(172, 182, 200, 245), anchor="lm")
            else:
                _draw_middot_text(d, (x0 + 20, panel_y0 + hdr_h // 2), tag, font(F_TITLE, 24), fill=FG + (255,), anchor="lm")
            d.line([(x0 + 1, panel_y0 + hdr_h - 1), (x0 + col_w - 1, panel_y0 + hdr_h - 1)], fill=(52, 60, 76, 255), width=1)

        if foot_h and idx_p < len(f_list) and f_list[idx_p]:
            fy0 = panel_y1 - foot_h
            d.line([(x0 + 1, fy0), (x0 + col_w - 1, fy0)], fill=(42, 50, 64, 255), width=1)
            d.rectangle([x0 + 1, fy0 + 1, x0 + col_w - 1, panel_y1 - 1], fill=(15, 18, 25, 255))
            _draw_middot_text(d, (x0 + 20, fy0 + foot_h // 2 + 1), f_list[idx_p],
                              font(F_TITLE, 21), fill=(204, 214, 228, 245), anchor="lm")

    if bottom_strip is None and header_text:
        # Quiet matte hardware eyebrow above the two panes
        hdr_clean = header_text.replace("•", "·")
        d.text((W // 2, top_y - 42), hdr_clean,
               font=font(F_MONO_BOLD, 18), fill=(176, 186, 204, 235), anchor="mm")
        d.line([(lx0, top_y - 20), (rx0 + col_w, top_y - 20)], fill=(255, 255, 255, 22), width=1)

    _blend_rgba_onto(c, np.array(ov), 0, 0)

    # Paste left & right 2x SNES viewports cleanly inside their panels
    for x0, fitted in [(lx0, fitted_pair[0]), (rx0, fitted_pair[1])]:
        _paste_rgb(c, fitted, x0 + col_w // 2, img_cy)

    if bottom_strip is None and show_vs:
        vs_ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
        vd = ImageDraw.Draw(vs_ov)
        vd.rectangle([W // 2 - 22, img_cy - 18, W // 2 + 22, img_cy + 18],
                     fill=(12, 14, 20, 245), outline=(92, 102, 120, 220), width=1)
        vd.text((W // 2, img_cy + 1), "VS", font=font(F_MONO_BOLD, 16), fill=FG + (230,), anchor="mm")
        _blend_rgba_onto(c, np.array(vs_ov), 0, 0)

    # Optional bottom explainer strip
    if bottom_strip is not None:
        st = _to_rgb(bottom_strip)
        sh, sw = st.shape[:2]
        if sw > W - 44:
            st = np.array(Image.fromarray(st).resize((W - 44, int(round(sh * (W - 44) / sw))), Image.LANCZOS))
            sh, sw = st.shape[:2]
        sy0 = STAGE_H - sh - 12
        sx0 = (W - sw) // 2
        c[sy0:sy0 + sh, sx0:sx0 + sw] = st
        ov2 = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
        ImageDraw.Draw(ov2).rectangle([sx0 - 1, sy0 - 1, sx0 + sw, sy0 + sh], outline=(68, 78, 94, 210), width=1)
        _blend_rgba_onto(c, np.array(ov2), 0, 0)

    return c


def render_split_3(
    frames_3: Sequence[np.ndarray],
    tags_3: Sequence[str],
    header_text: str = "3 AI Image Models  ·  All on SNES",
    sub_stats_3: Sequence[str] | None = ("Fastest · 5.2 sec", "High detail · 16.3 sec", "6 steps · 33.4 sec"),
) -> np.ndarray:
    """3-up SNES AI Image Generation showcase (948x1080 RGB):
    - Top studio header + 3 crisp side-by-side SNES CRT viewports (matte steel-cyan -> dusty-lavender -> warm-brass)
    - Bottom compact Speed vs Quality comparison plate (readable at 360px phone scale).
    """
    c = stage_bg("SNES", STAGE_H, W).copy()
    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # Top machined studio header (y=36..118) — calm Title Case with crisp middot
    hdr_txt = header_text if header_text else "3 AI Image Models · All on SNES"
    if hdr_txt.isupper():
        hdr_txt = "3 AI Image Models · All on SNES"
    _draw_middot_text(d, (W // 2, 56), hdr_txt, font(F_TITLE, 34), fill=FG + (255,), anchor="mm")
    d.text((W // 2, 98), "SNES + SuperFX · 64 KB SRAM",
           font=font(F_MONO_BOLD, 17), fill=(168, 178, 196, 235), anchor="mm")
    d.line([(24, 122), (W - 24, 122)], fill=(255, 255, 255, 28), width=1)

    # 3 side-by-side hardware panels (x=24..1056 -> 3 x 336px + 2 x 12px gaps = 1032px)
    col_w = 336
    gap = 12
    x_start = (W - (col_w * 3 + gap * 2)) // 2  # 24
    panel_y0 = 140
    hdr_h = 68
    vp_h = 304
    foot_h = 46
    panel_y1 = panel_y0 + hdr_h + vp_h + foot_h  # 558
    # De-saturated ~20% matte Analogue palette (steel-cyan -> dusty-lavender -> warm-brass) matching bars below!
    m_cyan = (106, 186, 206)
    m_lav = (164, 144, 208)
    m_brass = (208, 174, 100)
    default_accents = [m_cyan, m_lav, m_brass]
    stats = list(sub_stats_3) if sub_stats_3 is not None else ["", "", ""]

    fitted_3: list[np.ndarray] = []
    for i in range(3):
        src = frames_3[min(i, len(frames_3) - 1)]
        clean = _clean_snes_overscan(src)
        fitted = _fit_nearest(clean, col_w - 8, vp_h - 14, allow_non_integer=True)
        if fitted.shape[0] >= 120:
            fa = fitted.astype(np.float32)
            fa[3::4, :] *= 0.93
            fitted = fa.astype(np.uint8)
        fitted_3.append(fitted)

        x0 = x_start + i * (col_w + gap)
        tag = tags_3[i] if i < len(tags_3) else f"Model {i + 1}"
        tu = tag.upper()
        if "TURBO" in tu:
            acc = m_cyan
        elif "HQ" in tu:
            acc = m_lav
        elif "DIFF" in tu:
            acc = m_brass
        else:
            acc = default_accents[i]
        d.rectangle([x0, panel_y0, x0 + col_w, panel_y1], fill=(11, 13, 18, 240), outline=(56, 64, 78, 225), width=1)
        # Header band
        d.rectangle([x0 + 1, panel_y0 + 1, x0 + col_w - 1, panel_y0 + hdr_h], fill=(16, 19, 26, 255))
        d.rectangle([x0 + 1, panel_y0 + 1, x0 + 6, panel_y0 + hdr_h], fill=acc + (235,))
        if "·" in tag or "•" in tag:
            sep = "·" if "·" in tag else "•"
            t_main, t_sub = [s.strip() for s in tag.split(sep, 1)]
            d.text((x0 + 20, panel_y0 + 24), t_main, font=font(F_DISPLAY, 28), fill=FG + (255,), anchor="lm")
            d.text((x0 + 20, panel_y0 + 52), t_sub, font=font(F_MONO_BOLD, 16), fill=acc + (245,), anchor="lm")
        else:
            d.text((x0 + 20, panel_y0 + hdr_h // 2 + 1), tag, font=font(F_DISPLAY, 27), fill=FG + (255,), anchor="lm")
        d.line([(x0 + 1, panel_y0 + hdr_h), (x0 + col_w - 1, panel_y0 + hdr_h)], fill=(44, 52, 66, 255), width=1)

        # Compact speed/detail footer inside each card
        fy0 = panel_y0 + hdr_h + vp_h
        d.line([(x0 + 1, fy0), (x0 + col_w - 1, fy0)], fill=(42, 50, 64, 255), width=1)
        d.rectangle([x0 + 1, fy0 + 1, x0 + col_w - 1, panel_y1 - 1], fill=(14, 18, 25, 255))
        if i < len(stats) and stats[i]:
            d.text((x0 + col_w // 2, fy0 + foot_h // 2 + 1), stats[i].replace("•", "·"),
                   font=font(F_MONO_BOLD, 16), fill=acc + (240,), anchor="mm")

    # Bottom compact speed vs quality comparison plate (y=586..910 — matte Dieter Rams restraint)
    by0, by1 = 586, 910
    bx0, bx1 = 24, W - 24
    d.rectangle([bx0, by0, bx1, by1], fill=(11, 14, 20, 242), outline=(56, 64, 78, 225), width=1)
    d.rectangle([bx0 + 1, by0 + 1, bx1 - 1, by0 + 54], fill=(16, 20, 28, 255))
    d.rectangle([bx0 + 1, by0 + 1, bx0 + 6, by0 + 54], fill=m_brass + (225,))
    _draw_middot_text(d, (bx0 + 22, by0 + 28), "Speed vs Quality  ·  On-Chip Generation",
                      font(F_TITLE, 24), fill=FG + (255,), anchor="lm")
    # Quiet matte hairline spec pill on right
    d.rounded_rectangle([bx1 - 224, by0 + 12, bx1 - 16, by0 + 42], radius=3,
                        fill=(14, 18, 25, 255), outline=(74, 86, 104, 220), width=1)
    d.text((bx1 - 120, by0 + 27), "64×64 · 8-bit int", font=font(F_MONO_BOLD, 16), fill=(196, 206, 222, 240), anchor="mm")
    d.line([(bx0 + 1, by0 + 54), (bx1 - 1, by0 + 54)], fill=(44, 52, 66, 255), width=1)

    rows = [
        ("TURBO GAN", 5.2 / 33.4, "5.2 SEC", "FASTEST", m_cyan),
        ("HQ GAN", 16.3 / 33.4, "16.3 SEC", "SHARPEST", m_lav),
        ("DIFFUSION", 1.00, "33.4 SEC", "6 STEPS", m_brass),
    ]
    tx0 = bx0 + 184   # 208
    tx1 = bx1 - 314   # 742 -> 534px bar track
    track_w = tx1 - tx0
    sec_rail_r = tx1 + 134  # 876 (decimal-locked right rail for 5.2 / 16.3 / 33.4 SEC)
    dot_x = sec_rail_r + 20 # 896
    tag_rail_l = dot_x + 18 # 914 (single crisp left rail for FASTEST / SHARPEST / 6 STEPS)
    ry_start = by0 + 96
    row_step = 76
    for idx, (r_lbl, frac, r_sec, r_tag, r_col) in enumerate(rows):
        ry = ry_start + idx * row_step
        d.text((bx0 + 24, ry), r_lbl, font=font(F_DISPLAY, 28), fill=FG + (255,), anchor="lm")
        # Track & solid bar
        d.rectangle([tx0, ry - 18, tx1, ry + 18], fill=(18, 23, 33, 255), outline=(48, 56, 72, 220), width=1)
        bw = max(24, int(round(track_w * frac)))
        d.rectangle([tx0 + 2, ry - 16, tx0 + bw, ry + 16], fill=r_col + (245,))
        # Single-rail Dieter Rams tabular duration + tag columns
        d.text((sec_rail_r, ry), r_sec, font=font(F_MONO_BOLD, 19), fill=FG + (255,), anchor="rm")
        d.text((dot_x, ry), "·", font=font(F_MONO_BOLD, 19), fill=(104, 116, 138, 230), anchor="mm")
        d.text((tag_rail_l, ry), r_tag, font=font(F_MONO_BOLD, 19), fill=r_col + (255,), anchor="lm")

    _blend_rgba_onto(c, np.array(ov), 0, 0)

    # Paste 3 crisp SNES viewports centered inside each card
    vp_cy = panel_y0 + hdr_h + vp_h // 2
    for i in range(3):
        x0 = x_start + i * (col_w + gap)
        _paste_rgb(c, fitted_3[i], x0 + col_w // 2, vp_cy)

    return c


def render_quad_2x2(
    frames_4: Sequence[np.ndarray],
    tags_4: Sequence[str],
    active_count: int = 4,
    ignite_frames: Sequence[int] | None = None,
) -> np.ndarray:
    """2x2 AI Coding Blitz (exact 512x448 SNES quads, igniting 1 per beat with 3-frame gold ignition flare)."""
    c = stage_bg("SNES", STAGE_H, W).copy()
    qw, qh = 512, 448
    gap = 12
    x0 = (W - (qw * 2 + gap)) // 2      # 22
    y0 = (STAGE_H - (qh * 2 + gap)) // 2  # 20

    ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    for i in range(4):
        r, col = divmod(i, 2)
        qx = x0 + col * (qw + gap)
        qy = y0 + r * (qh + gap)
        tag = tags_4[i] if i < len(tags_4) else f"0{i + 1}"

        if i < active_count:
            src = _clean_snes_overscan(frames_4[min(i, len(frames_4) - 1)])
            # Fit complete SNES frame cleanly BELOW the 30px machined header bar -> ZERO ROM header clipping!
            hdr_h = 30
            vp_h = qh - hdr_h
            up = _fit_nearest(src, qw - 4, vp_h - 4, allow_non_integer=True)
            q_arr = np.full((qh, qw, 3), (8, 10, 14), dtype=np.uint8)
            _paste_rgb(q_arr, up, qw // 2, hdr_h + vp_h // 2)
            # Subtle aperture grille + 3-frame beat ignition phosphor flare!
            qf = q_arr.astype(np.float32)
            qf[hdr_h + 3::4, :] *= 0.90
            flare = 0.0
            if ignite_frames is not None and i < len(ignite_frames):
                age = int(ignite_frames[i])
                if 0 <= age < 4:
                    flare = (4 - age) / 4.0
                    qf += np.array([46.0, 36.0, 14.0], dtype=np.float32) * flare
            c[qy:qy + qh, qx:qx + qw] = np.clip(qf, 0, 255).astype(np.uint8)

            # Active border (3-frame bright white-gold ignition flare on newly firing beat!)
            is_newest = (i == active_count - 1) and (active_count < 4)
            if flare > 0.0:
                bcol = (255, 240, 186, 255) if flare > 0.5 else ACCENT + (255,)
                bw = 4
                # Soft outer flare ring inside the margin
                d.rectangle([qx - 2, qy - 2, qx + qw + 1, qy + qh + 1], outline=ACCENT + (int(190 * flare),), width=2)
            else:
                bcol = ACCENT + (255,) if is_newest else (88, 98, 118, 220)
                bw = 3 if is_newest else 2
            d.rectangle([qx, qy, qx + qw - 1, qy + qh - 1], outline=bcol, width=bw)

            # Full-width solid opaque 30px machined header bar above the SNES viewport
            f_tag = font(F_MONO_BOLD, 17)
            hdr_bg = (38, 34, 22, 255) if flare > 0.35 else (11, 14, 20, 255)
            d.rectangle([qx + 1, qy + 1, qx + qw - 2, qy + hdr_h], fill=hdr_bg)
            d.rectangle([qx + 1, qy + 1, qx + 7, qy + hdr_h], fill=ACCENT + (255,))
            d.line([(qx + 1, qy + hdr_h), (qx + qw - 2, qy + hdr_h)],
                   fill=(ACCENT + (255,)) if flare > 0.0 else (66, 76, 94, 255), width=1)
            d.text((qx + 18, qy + hdr_h // 2), tag, font=f_tag, fill=FG + (255,), anchor="lm")
        else:
            # Sleek standby panel with crosshair & corner brackets
            c[qy:qy + qh, qx:qx + qw] = (13, 16, 22)
            d.rectangle([qx, qy, qx + qw - 1, qy + qh - 1], outline=(34, 40, 52, 255), width=1)
            cx_q, cy_q = qx + qw // 2, qy + qh // 2
            d.line([(cx_q - 18, cy_q), (cx_q + 18, cy_q)], fill=(48, 56, 72, 255), width=1)
            d.line([(cx_q, cy_q - 18), (cx_q, cy_q + 18)], fill=(48, 56, 72, 255), width=1)
            d.text((cx_q, cy_q + 34), f"STANDBY // 0{i + 1}", font=font(F_MONO_BOLD, 18),
                   fill=(64, 72, 90, 220), anchor="mm")

    _blend_rgba_onto(c, np.array(ov), 0, 0)
    return c



# ------------------------------------------------------------------ Title Triptych, Slam Cards & Outro Wall
def render_title_triptych(frames_3: Sequence[np.ndarray], t_norm: float) -> np.ndarray:
    """1080x1080 bright chronological 3-column hardware triptych (1989 386 | 1990 SNES | 1998 VMU) + obsidian ribbon."""
    c = stage_bg("MULTI", H, W).copy()
    col_w = W // 3  # 360

    # Chronological hardware eras (1989 386DX-33 | 1990 SNES | 1998 Dreamcast VMU)
    eras = [
        ("1989", "INTEL 80386", PLAT_COLORS["386"]),
        ("1990", "SUPER NINTENDO", PLAT_COLORS["SNES"]),
        ("1998", "DREAMCAST VMU", PLAT_COLORS["VMU"]),
    ]

    # Clean, calm 2-block hardware poster specs (1 + 15 + 3 = 19 exact live exhibits!)
    col_cards = [
        [("MEMORY", "8 MB RAM"), ("1 exhibit · MS-DOS", "9.4M params · 4-bit")],
        [("COPROCESSOR", "SuperFX · 21 MHz"), ("15 cartridges", "No 3D GPU · 64 KB SRAM")],
        [("TOTAL RAM", "512 Bytes"), ("Memory card · 3 models", "48×32 1-bit LCD")],
    ]

    # 3 vibrant live columns: tight in-place opacity stagger (0..4f, 1..5f, 2..6f @ 192f) — zero dark blink on cut!
    for i in range(3):
        p_raw = _ease_out_cubic((t_norm - i * 0.0052) / 0.0210)
        p_floor = 0.42 - i * 0.09  # 0.42 / 0.33 / 0.24 on f0 -> 1.00 by f4 / f5 / f6
        p = min(1.0, p_floor + (1.0 - p_floor) * p_raw)
        src = frames_3[min(i, len(frames_3) - 1)]
        col_buf = stage_bg(("386", "SNES", "VMU")[i], H, col_w).copy()
        if i == 0:
            # 1989 Intel 386: 264x264 framed symmetrically at exact midpoint y=225 with 2px phosphor-green bezel
            cat_top = _fit_nearest(src, 264, 264, allow_non_integer=True)
            ch_t, cw_t = cat_top.shape[:2]
            cx_t, cy_t = col_w // 2, 225
            bx0, by0 = cx_t - cw_t // 2 - 4, cy_t - ch_t // 2 - 4
            bx1, by1 = bx0 + cw_t + 8, by0 + ch_t + 8
            col_buf[by0:by1, bx0:bx1] = (20, 28, 24)
            _paste_rgb(col_buf, cat_top, cx_t, cy_t)
            col_buf[by0:by0 + 2, bx0:bx1] = (74, 222, 128)
            col_buf[by1 - 2:by1, bx0:bx1] = (56, 134, 86)
            col_buf[by0:by1, bx0:bx0 + 2] = (56, 134, 86)
            col_buf[by0:by1, bx1 - 2:bx1] = (56, 134, 86)
        elif i == 1:
            # 1990 Super Nintendo + SuperFX
            clean = _clean_snes_overscan(src)
            snes_top = _fit_nearest(clean, col_w - 20, 272, allow_non_integer=True)
            _paste_rgb(col_buf, snes_top, col_w // 2, 225)
        else:
            # 1998 Dreamcast VMU
            lcd = upscale_vmu_lcd(src, scale=7, with_glass_optics=True)  # 336x224
            _paste_rgb(col_buf, lcd, col_w // 2, 225)

        # Vibrant 90% footage + subtle CRT scanlines in upper half
        col_f = col_buf.astype(np.float32)
        col_f[:400] *= 0.90
        col_f[3:400:4, :] *= 0.90
        col_u8 = np.clip(col_f, 0, 255).astype(np.uint8)

        # Calm Dieter Rams poster specs in lower window (y=736..960 — zero ghost watermarks, unified middot!)
        spec_im = Image.fromarray(col_u8)
        sd = ImageDraw.Draw(spec_im)
        acc_c = eras[i][2]
        sd.rectangle([24, 738, col_w - 24, 740], fill=acc_c)

        k1, v1 = col_cards[i][0]
        sd.text((24, 774), k1, font=font(F_MONO_BOLD, 14), fill=(142, 152, 172), anchor="lm")
        _draw_middot_text(sd, (24, 818), v1, font(F_TITLE, 34), fill=FG, anchor="lm")
        sd.line([(24, 854), (col_w - 24, 854)], fill=(38, 44, 58), width=1)

        k2, v2 = col_cards[i][1]
        sd.text((24, 886), k2, font=font(F_MONO_BOLD, 16), fill=(198, 206, 220), anchor="lm")
        _draw_middot_text(sd, (24, 926), v2, font(F_TITLE, 25), fill=acc_c, anchor="lm")

        col_u8 = np.array(spec_im)

        x0 = i * col_w
        if p >= 0.999:
            c[:, x0:x0 + col_w] = col_u8
        else:
            bg_slice = c[:, x0:x0 + col_w].astype(np.float32)
            c[:, x0:x0 + col_w] = np.clip(bg_slice * (1.0 - p) + col_u8.astype(np.float32) * p, 0, 255).astype(np.uint8)

    # Dividers + top era stamps + 100% opaque central matte obsidian ribbon (zero ghost bleed, zero f0 dark dip!)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    for x_div in (col_w, col_w * 2):
        d.line([(x_div, 0), (x_div, H)], fill=(12, 14, 18, 255), width=4)
        d.line([(x_div, 0), (x_div, H)], fill=(255, 255, 255, 32), width=1)

    for i, (yr, name, col) in enumerate(eras):
        p_raw = _ease_out_cubic((t_norm - i * 0.0052) / 0.0210)
        p_floor = 0.42 - i * 0.09
        p = min(1.0, p_floor + (1.0 - p_floor) * p_raw)
        x0 = i * col_w
        # Top dark scrim + solid year chip + crisp hardware label fading smoothly in place
        d.rectangle([x0 + 16, 28, x0 + col_w - 16, 74], fill=(10, 12, 17, int(round(224 * p))),
                    outline=(255, 255, 255, int(round(28 * p))), width=1)
        d.rectangle([x0 + 16, 28, x0 + 90, 74], fill=col + (int(round(245 * p)),))
        d.text((x0 + 53, 51), yr, font=font(F_MONO_BOLD, 20), fill=(11, 13, 18, int(round(255 * p))), anchor="mm")
        d.text((x0 + 102, 51), name, font=font(F_MONO_BOLD, 18), fill=FG + (int(round(255 * p)),), anchor="lm")

    # Central 100% opaque matte obsidian ribbon — already open & steady from Frame 0 (zero blink, zero bleed!)
    rp_e = _ease_out_cubic(t_norm / 0.0262)  # 0..5f
    half_h = int(round(150 + 12 * rp_e))
    ry0, ry1 = H // 2 - half_h, H // 2 + half_h
    d.rectangle([0, ry0, W, ry1], fill=(10, 12, 17, 255))
    rule_a = int(round((0.60 + 0.40 * rp_e) * 190))
    d.line([(0, ry0), (W, ry0)], fill=(196, 162, 86, rule_a), width=1)
    d.line([(0, ry1), (W, ry1)], fill=(196, 162, 86, rule_a), width=1)

    _blend_rgba_onto(c, np.array(ov), 0, 0)

    # Calm editorial typography inside ribbon: alpha >= 0.58 on Frame 0 -> 1.00 by Frame 5 (zero f0 dark dip!)
    t_e = _ease_out_cubic(t_norm / 0.0262)
    tp = 0.58 + 0.42 * t_e
    tov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(tov)
    dy = int(round((1.0 - t_e) * 6))
    alpha = int(round(255 * tp))

    td.text((W // 2, 428 + dy), "ANACHRONISTIC COMPUTING",
            font=font(F_MONO_BOLD, 21), fill=(208, 176, 102, alpha), anchor="mm")
    td.text((W // 2, 526 + dy), "MODERN AI · 1990s SILICON",
            font=font(F_DISPLAY, 110), fill=FG + (alpha,), anchor="mm")
    td.text((W // 2, 622 + dy), "19 exhibits · 1989–1998 hardware",
            font=font(F_MONO_BOLD, 22), fill=(196, 206, 220, alpha), anchor="mm")
    _blend_rgba_onto(c, np.array(tov), 0, 0)

    return c



@lru_cache(None)
def _proto_blueprint_bg(accent: tuple[int, int, int] = ACCENT) -> np.ndarray:
    """Pre-render SuperFX Mode-3 Splat Coordinate Reticle + subtle 4x4 Bayer point-cloud halo."""
    c = stage_bg("MULTI", H, W).astype(np.float32) * 0.76
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W * 0.5, H * 0.49
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    glow = np.exp(-((dist / 360.0) ** 2)) * 0.16
    c += glow[..., None] * np.array(accent, dtype=np.float32)

    # Subtle 4x4 Bayer-dithered point-cloud halo around center (authentic SuperFX Mode 3 splat texture!)
    bayer4 = np.array(
        [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32
    ) / 16.0
    # 6px Bayer cells
    by = (np.arange(H) // 6) % 4
    bx = (np.arange(W) // 6) % 4
    bmat = bayer4[by[:, None], bx[None, :]]
    # Ring density peaking at r ~ 240..360 so it frames the text without muddying center letters
    ring = np.exp(-(((dist - 290.0) / 130.0) ** 2)) * 0.55
    dots = (ring > bmat) & (((np.arange(H)[:, None] % 6) < 4) & ((np.arange(W)[None, :] % 6) < 4))
    c[dots] = c[dots] * 0.72 + np.array([76.0, 178.0, 214.0], dtype=np.float32) * 0.28

    im = Image.fromarray(np.clip(c, 0, 255).astype(np.uint8)).convert("RGBA")
    d = ImageDraw.Draw(im)

    # Concentric SuperFX coordinate projection reticle circles & 3D perspective axes
    icx, icy = W // 2, int(H * 0.49)
    for rad, alpha in [(190, 42), (310, 52), (430, 34)]:
        d.ellipse([icx - rad, icy - rad, icx + rad, icy + rad], outline=accent + (alpha,), width=1)
    # Orthogonal + diagonal isometric projection rays
    d.line([(56, icy), (W - 56, icy)], fill=(255, 255, 255, 24), width=1)
    d.line([(icx, 88), (icx, H - 104)], fill=(255, 255, 255, 24), width=1)
    for deg in (30, 150, 210, 330):
        ang = math.radians(deg)
        d.line([(icx + int(math.cos(ang) * 190), icy + int(math.sin(ang) * 190)),
                (icx + int(math.cos(ang) * 440), icy + int(math.sin(ang) * 440))],
               fill=accent + (34,), width=1)
    # Degree / coordinate calibration ticks along outer ring
    for deg in range(0, 360, 15):
        ang = math.radians(deg)
        r0 = 422 if (deg % 45 == 0) else 426
        r1 = 438
        d.line([(icx + int(math.cos(ang) * r0), icy + int(math.sin(ang) * r0)),
                (icx + int(math.cos(ang) * r1), icy + int(math.sin(ang) * r1))],
               fill=accent + (88 if deg % 45 == 0 else 44,), width=2 if deg % 45 == 0 else 1)

    # Top & bottom SuperFX 3DGS hardware blueprint framing headers
    d.line([(48, 56), (W - 48, 56)], fill=(255, 255, 255, 42), width=1)
    d.rectangle([48, 52, 168, 60], fill=accent + (255,))
    d.text((52, 82), "SUPERFX 3D GAUSSIAN SPLATTING", font=font(F_MONO_BOLD, 18), fill=accent + (235,), anchor="lm")
    d.text((W - 52, 82), "PLAYABLE SNES ROMS", font=font(F_MONO_BOLD, 18), fill=(214, 224, 238, 230), anchor="rm")

    # Corner registration crosshairs
    for rx, ry in [(64, 134), (W - 64, 134), (64, H - 134), (W - 64, H - 134)]:
        d.line([(rx - 10, ry), (rx + 10, ry)], fill=accent + (140,), width=1)
        d.line([(rx, ry - 10), (rx, ry + 10)], fill=accent + (140,), width=1)

    # Bottom technical telemetry ribbon
    d.rectangle([48, H - 96, W - 48, H - 50], fill=(10, 12, 17, 232), outline=accent + (120,), width=1)
    d.rectangle([48, H - 96, 56, H - 50], fill=accent + (255,))
    d.text((W // 2, H - 73), "SUPERFX  ·  21.4 MHz  ·  15-BIT COLOR  ·  NO 3D GPU",
           font=font(F_MONO_BOLD, 20), fill=FG + (245,), anchor="mm")

    return np.array(im.convert("RGB"))


def _render_slam_ram_collapse(
    line1: str,
    line2: str,
    accent: tuple[int, int, int],
    t_norm: float,
    rung_ts: tuple[float, float, float, float] = (0.00, 0.20, 0.40, 0.60),
) -> np.ndarray:
    """Deadpan matte editorial 4-rung Memory Scale card (80 GB -> 8 MB -> 64 KB -> 512 B VMU, zero hype!)."""
    c = (stage_bg("MULTI", H, W).astype(np.float32) * 0.72).astype(np.uint8)

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # Quiet top editorial rule + tiny muted hardware index tick
    d.line([(64, 62), (W - 64, 62)], fill=(255, 255, 255, 26), width=1)
    d.rectangle([64, 60, 120, 64], fill=accent + (210,))

    # Clean, understated headline in Title Case (respects caller casing; zero shouting neon!)
    def wrap_t(txt: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
        words, lines, cur = txt.replace("•", "·").split(), [], ""
        for wt in words:
            cand = f"{cur} {wt}".strip()
            if _measure_middot_w(d, cand, fnt) <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = wt
        if cur:
            lines.append(cur)
        return lines

    f_big = font(F_TITLE, 86)
    lines1 = wrap_t(line1, f_big, 920)
    if len(lines1) > 2:
        f_big = font(F_TITLE, 74)
        lines1 = wrap_t(line1, f_big, 920)
    y_h = 178 if len(lines1) == 2 else 212
    for ln in lines1:
        _draw_middot_text(d, (W // 2, y_h), ln, f_big, fill=FG + (255,), anchor="mm")
        y_h += int(f_big.size * 1.12)

    if line2:
        d.text((W // 2, 316), line2.replace("•", "·"), font=font(F_MONO_BOLD, 22), fill=(164, 174, 192, 235), anchor="mm")

    # Lower zone: Quiet matte 4-rung log-scale hardware memory comparison (y=382..986)
    lx0, ly0, lx1, ly1 = 64, 382, W - 64, 986
    d.rectangle([lx0, ly0, lx1, ly1], fill=(12, 15, 21, 240), outline=(52, 60, 74, 220), width=1)
    d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly0 + 46], fill=(16, 20, 27, 255))
    d.line([(lx0 + 1, ly0 + 46), (lx1 - 1, ly0 + 46)], fill=(44, 52, 66, 255), width=1)
    d.text((lx0 + 26, ly0 + 24), "MEMORY SCALE · LOGARITHMIC",
           font=font(F_MONO_BOLD, 16), fill=(154, 164, 182, 235), anchor="lm")

    # 4 calm dry steps synced 1:1 to soundtrack_v18.wav (b22.25 / 22.50 / 22.75 / 23.00 -> 0.00 / 0.20 / 0.40 / 0.60)
    _t0, t1, t2, t3 = rung_ts
    t = max(0.0, min(1.0, float(t_norm)))
    if t < t1:
        active_rung = 0
    elif t < t2:
        active_rung = 1
    elif t < t3:
        active_rung = 2
    else:
        active_rung = 3

    locked = t >= t3

    rungs = [
        ("NVIDIA H100", "80 GB", 1.00, (162, 174, 194)),
        ("Intel 80386", "8 MB", 0.58, (96, 214, 142)),
        ("SNES SuperFX", "64 KB", 0.28, (226, 186, 98)),
        ("Dreamcast VMU", "512 B", 0.028, accent),
    ]

    bar_x0 = lx0 + 256
    bar_x1 = lx1 - 148
    bar_max_w = bar_x1 - bar_x0  # 548 px
    row_y0 = ly0 + 82
    row_step = 114

    for idx, (hw, cap, frac, rcol) in enumerate(rungs):
        ry = row_y0 + idx * row_step
        is_act = (idx == active_rung)
        is_past = (idx < active_rung)
        is_vmu = (idx == 3)

        if is_vmu and locked:
            # Subtle matte hairline frame around 512 B row (zero glowing neon box!)
            d.rectangle([lx0 + 18, ry - 14, lx1 - 18, ry + 78],
                        fill=(20, 22, 27, 235), outline=accent + (195,), width=1)
            d.rectangle([lx0 + 18, ry - 14, lx0 + 22, ry + 78], fill=accent + (235,))
        elif is_act:
            d.rectangle([lx0 + 18, ry - 10, lx1 - 18, ry + 66],
                        fill=(18, 22, 30, 215), outline=(66, 76, 92, 180), width=1)

        # Hardware label (left)
        lbl_col = FG if (is_act or (is_vmu and locked)) else ((164, 174, 192) if is_past else (118, 128, 146))
        d.text((lx0 + 36, ry + 28), hw, font=font(F_MONO_BOLD, 21), fill=lbl_col + (255,), anchor="lm")

        # Bar track + lifted +25% 360px OLED-legible matte fills
        tr_y0, tr_y1 = ry + 13, ry + 43
        d.rectangle([bar_x0, tr_y0, bar_x1, tr_y1], fill=(16, 20, 28, 255), outline=(48, 56, 72, 225), width=1)
        bw = max(12, int(round(bar_max_w * frac)))
        if is_vmu and locked:
            bcol = accent + (250,)
        elif is_act:
            bcol = rcol + (245,)
        elif is_past:
            bcol = (min(255, int(rcol[0] * 0.78 + 18)), min(255, int(rcol[1] * 0.78 + 18)), min(255, int(rcol[2] * 0.78 + 20)), 230)
        else:
            bcol = (68, 78, 94, 180)
        d.rectangle([bar_x0 + 2, tr_y0 + 2, bar_x0 + bw, tr_y1 - 2], fill=bcol)

        # Capacity readout (right)
        cap_col = accent if (is_vmu and locked) else (FG if is_act else (178, 188, 206))
        d.text((lx1 - 32, ry + 28), cap, font=font(F_MONO_BOLD, 24 if (is_vmu and locked) else 22),
               fill=cap_col + (255,), anchor="rm")

    # Deadpan high-legibility editorial caption when 512 B locks (lifted +2px & brighter for 360px phones)
    if locked:
        p_st = _ease_out_cubic(min(1.0, (t - t3) / 0.10))
        a_s = int(round(250 * p_st))
        d.text((bar_x0 + 28, row_y0 + 3 * row_step + 28), "156,000,000× less RAM than an H100",
               font=font(F_MONO_BOLD, 20), fill=(224, 232, 244, a_s), anchor="lm")

    _blend_rgba_onto(c, np.array(ov), 0, 0)
    return c



def render_slam_card(
    line1: str,
    line2: str = "",
    accent: tuple[int, int, int] = ACCENT,
    variant: str = "default",
    t_norm: float = 1.0,
    rung_ts: tuple[float, float, float, float] = (0.00, 0.20, 0.40, 0.60),
) -> np.ndarray:
    """Calm matte 1080x1080 editorial chapter card (Analogue Pocket / Teenage Engineering restraint).

    Variants:
    - "default": clean matte chapter card
    - "ram_collapse": quiet 4-rung log-scale Memory Scale card (80 GB -> 512 B)
    - "proto_blueprint": clean matte obsidian Act IV chapter card (NO sci-fi radar reticle!)
    """
    if variant == "ram_collapse":
        return _render_slam_ram_collapse(line1, line2, accent, t_norm, rung_ts=rung_ts)

    if variant == "proto_blueprint":
        # Clean matte obsidian chapter card with restrained 4-cell hardware spec strip (NO orphaned ACT IV, NO CAD radar!)
        c = (stage_bg("SNES", H, W).astype(np.float32) * 0.62).astype(np.uint8)
        t_cl = max(0.0, min(1.0, float(t_norm)))
        p_in = _ease_out_cubic(min(1.0, t_cl / 0.18))
        a = int(round(255 * p_in))

        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        # Quiet top editorial hairline + plain-English SuperFX 3D Gaussian Splatting anchor
        d.line([(64, 72), (W - 64, 72)], fill=(255, 255, 255, 26), width=1)
        d.rectangle([64, 70, 120, 74], fill=accent + (210,))
        d.text((64, 102), "SUPERFX CARTRIDGES · 3D GAUSSIAN SPLATTING",
               font=font(F_MONO_BOLD, 17), fill=(184, 194, 212, int(242 * p_in)), anchor="lm")

        def wrap_ed(txt: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
            words, lines, cur = txt.replace("•", "·").split(), [], ""
            for wt in words:
                cand = f"{cur} {wt}".strip()
                if _measure_middot_w(d, cand, fnt) <= max_w or not cur:
                    cur = cand
                else:
                    lines.append(cur)
                    cur = wt
            if cur:
                lines.append(cur)
            return lines

        f_big = font(F_TITLE, 86)
        lines1 = wrap_ed(line1, f_big, 920)
        if len(lines1) > 2:
            f_big = font(F_TITLE, 74)
            lines1 = wrap_ed(line1, f_big, 920)
        lh = int(f_big.size * 1.14)
        lines2 = wrap_ed(line2, font(F_MONO_BOLD, 23), 880) if line2 else []
        dy = int(round((1.0 - p_in) * 8))
        y_cur = (376 if len(lines1) == 1 else 334) + dy
        for ln in lines1:
            _draw_middot_text(d, (W // 2, y_cur), ln, f_big, fill=FG + (a,), anchor="mm")
            y_cur += lh
        if lines2:
            y_cur += 16
            f_sub = font(F_MONO_BOLD, 23)
            for ln in lines2:
                d.text((W // 2, y_cur), ln.replace("•", "·"), font=f_sub, fill=(184, 194, 212, a), anchor="mm")
                y_cur += 36

        # Restrained 4-cell matte hairline spec strip matching 512 Bytes of RAM's architectural weight (zero Boss spoilers!)
        sx0, sy0, sx1, sy1 = 64, 686, W - 64, 804
        d.rectangle([sx0, sy0, sx1, sy1], fill=(12, 15, 21, int(236 * p_in)),
                    outline=(54, 62, 78, int(220 * p_in)), width=1)
        d.rectangle([sx0, sy0, sx0 + 4, sy1], fill=accent + (int(220 * p_in),))
        specs_4 = [
            ("EXHIBITS", "2 live demos"),
            ("GEOMETRY", "576–580 splats"),
            ("PALETTE", "15-bit color"),
            ("GRAPHICS", "No 3D GPU"),
        ]
        cw_s = (sx1 - sx0) // 4
        for idx_s, (sk, sv) in enumerate(specs_4):
            cx_s = sx0 + idx_s * cw_s
            if idx_s > 0:
                d.line([(cx_s, sy0 + 18), (cx_s, sy1 - 18)], fill=(46, 54, 68, int(210 * p_in)), width=1)
            d.text((cx_s + 24, sy0 + 36), sk, font=font(F_MONO_BOLD, 15),
                   fill=(182, 192, 210, int(242 * p_in)), anchor="lm")
            d.text((cx_s + 24, sy0 + 78), sv, font=font(F_TITLE, 24),
                   fill=(FG if idx_s < 3 else accent) + (a,), anchor="lm")

        d.line([(64, H - 72), (W - 64, H - 72)], fill=(255, 255, 255, 26), width=1)
        d.text((W // 2, H - 102), "SuperFX 21.4 MHz · 64 KB Cart SRAM · 1990 Hardware",
               font=font(F_MONO_BOLD, 18), fill=(192, 202, 220, int(242 * p_in)), anchor="mm")

        _blend_rgba_onto(c, np.array(ov), 0, 0)
        return c


    c = stage_bg("MULTI", H, W).copy()
    # Subtle radial glow in custom accent
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r2 = ((xx - W * 0.5) / (W * 0.48)) ** 2 + ((yy - H * 0.5) / (H * 0.48)) ** 2
    glow = np.exp(-r2 * 1.8) * 0.14
    cf = c.astype(np.float32) * 0.72 + glow[..., None] * np.array(accent, dtype=np.float32)
    c = np.clip(cf, 0, 255).astype(np.uint8)

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # Industrial frame rules + corner brackets
    d.line([(48, 56), (W - 48, 56)], fill=(255, 255, 255, 38), width=1)
    d.line([(48, H - 56), (W - 48, H - 56)], fill=(255, 255, 255, 38), width=1)
    d.rectangle([48, 52, 168, 60], fill=accent + (255,))
    d.rectangle([W - 168, H - 60, W - 48, H - 52], fill=accent + (255,))

    # Wrap line1 cleanly to never clip horizontally (max width = 940px)
    def wrap_text(txt: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
        words = txt.upper().split()
        lines: list[str] = []
        cur = ""
        for w_tok in words:
            cand = f"{cur} {w_tok}".strip()
            bb = d.textbbox((0, 0), cand, font=fnt)
            if bb[2] - bb[0] <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w_tok
        if cur:
            lines.append(cur)
        return lines

    f_big = font(F_DISPLAY, 118)
    lines1 = wrap_text(line1, f_big, 930)
    if len(lines1) > 3:
        f_big = font(F_DISPLAY, 98)
        lines1 = wrap_text(line1, f_big, 930)

    lh = int(f_big.size * 1.06)
    lines2 = wrap_text(line2, font(F_MONO_BOLD, 28), 900) if line2 else []
    total_h = len(lines1) * lh + (len(lines2) * 40 + 36 if lines2 else 0)
    y_cur = (H - total_h) // 2 + lh // 2

    # Highlight the last line of line1 in accent color when multi-line for visual punch!
    for idx, ln in enumerate(lines1):
        col = accent if (len(lines1) >= 2 and idx == len(lines1) - 1) else FG
        d.text((W // 2, y_cur), ln, font=f_big, fill=col + (255,), anchor="mm")
        y_cur += lh

    if lines2:
        y_cur += 20
        f_sub = font(F_MONO_BOLD, 28)
        for ln in lines2:
            d.text((W // 2, y_cur), ln, font=f_sub, fill=(210, 218, 232, 245), anchor="mm")
            y_cur += 40

    _blend_rgba_onto(c, np.array(ov), 0, 0)
    return c



@lru_cache(None)
def _outro_vignette_mask() -> np.ndarray:
    """Smooth feathered radial darkening mask for outro (ZERO hard dark rectangle!)."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    nx = (xx - W * 0.5) / (W * 0.44)
    ny = (yy - H * 0.5) / (H * 0.34)
    # Smooth Gaussian center softening: 0.16 at center, softly rising to 0.44 around perimeter
    center_dip = np.exp(-(nx * nx + ny * ny) * 0.85)
    keep = 0.46 - 0.32 * center_dip
    return keep[..., None].astype(np.float32)


def render_outro_wall(
    frames_16: Sequence[np.ndarray],
    t_norm: float,
    sheen_t0: float = 0.665,
    sheen_dur: float = 0.060,
    closing_line: str = "Play all 19 in your browser",
) -> np.ndarray:
    """1080x1080 outro: bright 100% live 4x4 exhibit wall (ZERO edge-cropping on SNES or VMU!) -> URL plaque.
    Includes a subtle 6-10 frame gold specular light sweep across the plaque rim timed to b27.50 (t_norm ~ 0.667).
    """
    c = stage_bg("MULTI", H, W).copy()
    cell_w, cell_h = 264, 240
    gap = 6
    x_start = (W - (cell_w * 4 + gap * 3)) // 2  # 3
    y_start = (H - (cell_h * 4 + gap * 3)) // 2  # 51

    for i in range(16):
        r, col = divmod(i, 4)
        x0 = x_start + col * (cell_w + gap)
        y0 = y_start + r * (cell_h + gap)
        # Clean dark hardware cell well
        c[y0:y0 + cell_h, x0:x0 + cell_w] = (9, 11, 16)
        src = frames_16[min(i, len(frames_16) - 1)]
        if src.shape[0] == 32 and src.shape[1] == 48:
            # Exact 5x (240x160) photorealistic olive STN LCD centered uncropped inside cell!
            lcd = upscale_vmu_lcd(src, scale=5, with_glass_optics=True)
            # Subtle dark VMU bezel lip around olive screen
            by0 = y0 + (cell_h - 176) // 2
            bx0 = x0 + (cell_w - 256) // 2
            c[by0:by0 + 176, bx0:bx0 + 256] = (24, 28, 36)
            _paste_rgb(c, lcd, x0 + cell_w // 2, y0 + cell_h // 2)
        elif src.shape[0] == src.shape[1]:
            # Square 386 tile (e.g. 128x128 persian386): 220x220 framed in crisp 2px VGA bezel matching SNES/VMU heights!
            fitted = _fit_nearest(src, 220, 220, allow_non_integer=True)
            fh_s, fw_s = fitted.shape[:2]
            cx_c, cy_c = x0 + cell_w // 2, y0 + cell_h // 2
            bx0, by0 = cx_c - fw_s // 2 - 4, cy_c - fh_s // 2 - 4
            bx1, by1 = bx0 + fw_s + 8, by0 + fh_s + 8
            c[by0:by1, bx0:bx1] = (20, 26, 22)
            _paste_rgb(c, fitted, cx_c, cy_c)
            c[by0:by0 + 2, bx0:bx1] = (74, 178, 112)
            c[by1 - 2:by1, bx0:bx1] = (56, 124, 82)
            c[by0:by1, bx0:bx0 + 2] = (56, 124, 82)
            c[by0:by1, bx1 - 2:bx1] = (56, 124, 82)
        else:
            # Exact 1x (256x224) SNES uncropped inside 264x240 cell!
            clean = _clean_snes_overscan(src)
            fitted = _fit_nearest(clean, cell_w - 8, cell_h - 8, allow_non_integer=(clean.shape[1] > cell_w - 8 or clean.shape[0] > cell_h - 8))
            _paste_rgb(c, fitted, x0 + cell_w // 2, y0 + cell_h // 2)
        # Crisp 1px hardware cell border
        c[y0, x0:x0 + cell_w] = (34, 40, 52)
        c[y0 + cell_h - 1, x0:x0 + cell_w] = (34, 40, 52)
        c[y0:y0 + cell_h, x0] = (34, 40, 52)
        c[y0:y0 + cell_h, x0 + cell_w - 1] = (34, 40, 52)

    # First 14% (~0.67s): vibrant living 16-demo mosaic breath -> 0.14..0.25 (~0.53s) calm fade -> 3.60s rock-solid hold!
    if t_norm < 0.14:
        return c

    p = _ease_out_cubic(min(1.0, (t_norm - 0.14) / 0.11))
    vig = _outro_vignette_mask()
    mul = 1.0 * (1.0 - p) + vig * p
    c = np.clip(c.astype(np.float32) * mul, 0, 255).astype(np.uint8)

    # Calm matte anodized URL plaque (zero Disney specular sheen, zero blinking cursor, zero crosshairs!)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px0, py0, px1, py1 = 92, 392, W - 92, 688
    dy = int(round((1.0 - p) * 6))
    a_pl = int(round(246 * p))
    a_tx = int(round(255 * p))

    # Subtle ambient drop shadow
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle([px0, py0 + dy + 8, px1, py1 + dy + 12], fill=(0, 0, 0, int(175 * p)))
    sh = sh.filter(ImageFilter.GaussianBlur(14))
    ov.alpha_composite(sh)

    d = ImageDraw.Draw(ov)
    d.rectangle([px0, py0 + dy, px1, py1 + dy], fill=(11, 13, 18, a_pl), outline=(88, 98, 116, int(225 * p)), width=1)
    # Chronological 3px hardware era stripe across top edge (1989 386 green | 1990 SNES gold | 1998 VMU orange)
    pw = px1 - px0
    s1 = px0 + pw // 3
    s2 = px0 + (pw * 2) // 3
    d.rectangle([px0 + 1, py0 + dy + 1, s1, py0 + dy + 5], fill=PLAT_COLORS["386"] + (int(220 * p),))
    d.rectangle([s1, py0 + dy + 1, s2, py0 + dy + 5], fill=PLAT_COLORS["SNES"] + (int(220 * p),))
    d.rectangle([s2, py0 + dy + 1, px1 - 1, py0 + dy + 5], fill=PLAT_COLORS["VMU"] + (int(220 * p),))

    d.text((W // 2, py0 + dy + 62), "ANACHRONISTIC COMPUTING",
           font=font(F_MONO_BOLD, 20), fill=(208, 176, 102, a_tx), anchor="mm")

    # Rock-steady optically centered URL
    d.text((W // 2, py0 + dy + 148), "dcower.com/anachronisms",
           font=font(F_TITLE, 62), fill=FG + (a_tx,), anchor="mm")

    d.line([(px0 + 64, py0 + dy + 206), (px1 - 64, py0 + dy + 206)], fill=(255, 255, 255, int(34 * p)), width=1)
    d.text((W // 2, py0 + dy + 246), closing_line,
           font=font(F_TITLE, 27), fill=(198, 208, 222, a_tx), anchor="mm")

    _blend_rgba_onto(c, np.array(ov), 0, 0)
    return c



# ------------------------------------------------------------------ Industrial Spec-Plate Composer
def _scramble_spec(spec: str, frame_idx: int) -> str:
    """Kept for backwards-compatible imports: never mutates real telemetry specs."""
    return spec


def compose_frame(
    stage_948: np.ndarray,
    caption: str,
    spec_badge: str,
    platform: str,
    progress_01: float,
    seg_frame_idx: int = 0,
    top_stamp: str = "",
    stamp_y: int = 46,
    phase_pill: tuple[str, tuple[int, int, int]] | None = None,
) -> np.ndarray:
    """Compose 948x1080 stage + X-mobile-safe industrial spec-plate bottom bar (y=948..1080) + kinetic stamp."""
    c = np.empty((H, W, 3), dtype=np.uint8)
    if stage_948.shape[0] == STAGE_H and stage_948.shape[1] == W:
        c[:STAGE_H, :] = stage_948
    else:
        c[:STAGE_H, :] = _cover_nearest(stage_948, W, STAGE_H)

    # Bottom industrial housing background (y=948..1080; bottom ~58px kept clear for X mobile timer/mute/scrubber)
    c[STAGE_H:, :] = (11, 13, 18)

    acc = plat_accent(platform)
    p_in = _ease_out_cubic(min(1.0, (seg_frame_idx + 1) / 8.0))

    # Render bottom spec-plate onto RGBA strip (fast: only 132x1080!)
    bar = Image.new("RGBA", (W, BAR_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(bar)

    # 4px era-colored timeline progress ruler at TOP edge of bottom bar (canvas y=948..952, glowing hardware seam!)
    prog = max(0.0, min(1.0, float(progress_01)))
    d.rectangle([0, 0, W, 4], fill=(24, 29, 39, 255))
    fill_w = int(round(W * prog))
    if fill_w > 0:
        d.rectangle([0, 0, fill_w, 4], fill=acc + (255,))
        d.rectangle([max(0, fill_w - 4), 0, min(W, fill_w + 2), 4], fill=FG + (255,))
    d.line([(0, 4), (W, 4)], fill=(18, 22, 30, 255), width=1)

    # Shifted upward (bar_cy=47 -> canvas y=995, plates y=970..1020) leaving 60px clean bottom safe-zone for X mobile UI
    bar_cy = 47

    # Right Module FIRST so we know exact safe width for title!
    rx = W - 28
    nh = 50
    ny0, ny1 = bar_cy - nh // 2, bar_cy + nh // 2
    plat_lbl = platform.upper()

    if plat_lbl:
        f_plat = font(F_MONO_BOLD, 23)
        ico = platform_icon(plat_lbl, scale=2, inverted=True)  # 28x20
        bb = d.textbbox((0, 0), plat_lbl, font=f_plat)
        tw = bb[2] - bb[0]
        pw = 14 + ico.width + 10 + tw + 16
        px0 = rx - pw
        # Solid inverted platform-colored industrial tag (ZERO rounded SaaS outline!)
        d.rounded_rectangle([px0, ny0, rx, ny1], radius=3, fill=acc + (255,))
        bar.paste(ico, (px0 + 14, bar_cy - ico.height // 2), ico)
        d.text((px0 + 14 + ico.width + 10, bar_cy + 1), plat_lbl, font=f_plat, fill=(11, 13, 18, 255), anchor="lm")
        rx = px0 - 3  # tight 3px machined seam

    if spec_badge:
        # Always display 100% accurate telemetry with unified crisp middot '·' (5-frame shutter-wipe, never fake digits!)
        disp_spec = spec_badge.upper().replace("•", "·")
        f_spec = font(F_MONO_BOLD, 22)
        bb = d.textbbox((0, 0), disp_spec, font=f_spec)
        tw = bb[2] - bb[0]
        sw = tw + 28
        sx0 = rx - sw
        # Machined dark spec plate with platform left tick
        d.rounded_rectangle([sx0, ny0, rx, ny1], radius=3, fill=(23, 28, 38, 255),
                            outline=(58, 68, 86, 230), width=1)
        d.rectangle([sx0, ny0, sx0 + 4, ny1], fill=acc + (255,))
        d.text((sx0 + sw // 2 + 2, bar_cy + 1), disp_spec, font=f_spec, fill=FG + (255,), anchor="mm")
        if seg_frame_idx < 5:
            sp_wipe = _ease_out_cubic(min(1.0, (seg_frame_idx + 1) / 5.0))
            rev_x = sx0 + 4 + int(round((sw - 4) * sp_wipe))
            if rev_x < rx - 1:
                d.rectangle([rev_x, ny0 + 1, rx - 1, ny1 - 1], fill=(15, 19, 27, 255))
                d.rectangle([rev_x, ny0 + 1, min(rx - 1, rev_x + 2), ny1 - 1], fill=acc + (255,))
        rx = sx0 - 18

    # Left Module: animated 5px vertical accent wipe + bold DIN Alternate title with unified crisp middot '·'
    if caption:
        safe_caption = caption.replace("•", "·").replace("→", "->")
        bar_h_anim = max(4, int(round(54 * p_in)))
        d.rectangle([28, bar_cy + 27 - bar_h_anim, 34, bar_cy + 27], fill=acc + (255,))

        max_title_w = max(240, rx - 50)
        f_sz = 44
        while f_sz > 22:
            ft = font(F_TITLE, f_sz)
            if _measure_middot_w(d, safe_caption, ft) <= max_title_w:
                break
            f_sz -= 2
        ft = font(F_TITLE, f_sz)
        dy_t = int(round((1.0 - p_in) * 12))
        a_t = int(round(255 * p_in))
        _draw_middot_text(d, (48, bar_cy + dy_t), safe_caption, ft, fill=FG + (a_t,), anchor="lm")

    _blend_rgba_onto(c, np.array(bar), 0, STAGE_H)

    # Optional kinetic upper stamp (unified crisp middot '·')
    if top_stamp:
        tp = _ease_out_cubic(min(1.0, (seg_frame_idx + 1) / 5.0))
        ov_h = min(STAGE_H, stamp_y + 96)
        top_ov = Image.new("RGBA", (W, ov_h), (0, 0, 0, 0))
        td = ImageDraw.Draw(top_ov)
        txt = top_stamp.upper().replace("•", "·")
        f_sz = 48
        while f_sz > 30:
            f_st = font(F_DISPLAY, f_sz)
            bb = td.textbbox((0, 0), txt, font=f_st)
            if bb[2] - bb[0] <= W - 96:
                break
            f_sz -= 2
        f_st = font(F_DISPLAY, f_sz)
        bb = td.textbbox((0, 0), txt, font=f_st)
        tw = bb[2] - bb[0]
        bw = tw + 56
        bx0 = (W - bw) // 2
        dy_s = int(round((1.0 - tp) * -8))
        a_s = int(round(255 * tp))
        y0_s = stamp_y + dy_s
        td.rectangle([bx0, y0_s, bx0 + bw, y0_s + 58], fill=(10, 12, 17, int(236 * tp)),
                     outline=(76, 84, 100, int(195 * tp)), width=1)
        td.rectangle([bx0, y0_s, bx0 + 5, y0_s + 58], fill=acc + (a_s,))
        td.text((W // 2 + 2, y0_s + 30), txt, font=f_st, fill=FG + (a_s,), anchor="mm")
        _blend_rgba_onto(c, np.array(top_ov), 0, 0)

    if phase_pill is not None:
        _draw_phase_pill(c, phase_pill, seg_frame_idx=seg_frame_idx)

    return c



# ------------------------------------------------------------------ 3-Frame Hardware Transitions
def trans_crt_collapse(prev_1080: np.ndarray, next_1080: np.ndarray, k: int) -> np.ndarray:
    """3-frame (k in 0, 1, 2) authentic CRT vertical collapse + phosphor beam flash between eras."""
    out = np.full((H, W, 3), (8, 10, 14), dtype=np.uint8)
    cy = STAGE_H // 2
    if k == 0:
        sh = max(8, int(STAGE_H * 0.24))
        sq = np.array(Image.fromarray(prev_1080[:STAGE_H]).resize((W, sh), Image.BILINEAR), dtype=np.float32)
        sq = np.clip(sq * 1.25 + 24.0, 0, 255).astype(np.uint8)
        out[cy - sh // 2:cy - sh // 2 + sh] = sq
        out[STAGE_H:] = prev_1080[STAGE_H:]
    elif k == 1:
        # Bright horizontal phosphor beam + vertical Gaussian bloom
        yy = np.abs(np.arange(STAGE_H, dtype=np.float32) - cy)
        bloom = np.exp(-(yy / 28.0) ** 2)[:, None] * 0.85 + np.exp(-(yy / 4.5) ** 2)[:, None]
        xx = (np.arange(W, dtype=np.float32) - W * 0.5) / (W * 0.45)
        horiz = np.clip(1.0 - xx * xx * 0.65, 0.2, 1.0)[None, :]
        beam = np.clip(bloom * horiz, 0.0, 1.25)[..., None]
        col = np.array([218.0, 244.0, 255.0], dtype=np.float32)
        out[:STAGE_H] = np.clip(beam * col, 0, 255).astype(np.uint8)
        out[STAGE_H:] = next_1080[STAGE_H:]
    else:
        sh = max(8, int(STAGE_H * 0.42))
        sq = np.array(Image.fromarray(next_1080[:STAGE_H]).resize((W, sh), Image.BILINEAR), dtype=np.float32)
        sq = np.clip(sq * 1.18 + 18.0, 0, 255).astype(np.uint8)
        out[cy - sh // 2:cy - sh // 2 + sh] = sq
        out[STAGE_H:] = next_1080[STAGE_H:]
    return out


def trans_lcd_wipe(prev_1080: np.ndarray, next_1080: np.ndarray, k: int) -> np.ndarray:
    """3-frame (k in 0, 1, 2) STN LCD dark-olive row refresh wipe top-to-bottom."""
    out = prev_1080.copy()
    fracs = (0.32, 0.64, 0.90)
    cut = int(STAGE_H * fracs[max(0, min(2, k))])
    out[:cut] = next_1080[:cut]
    # Dark-olive LC8670 scan band + trailing olive contrast bar
    band = 26
    y0 = max(0, cut - band)
    y1 = min(STAGE_H, cut + 10)
    out[y0:cut] = (24, 38, 28)
    out[cut:y1] = (158, 179, 147)
    out[STAGE_H:] = next_1080[STAGE_H:] if k >= 1 else prev_1080[STAGE_H:]
    return out


def trans_snes_mosaic(prev_1080: np.ndarray, next_1080: np.ndarray, k: int) -> np.ndarray:
    """3-frame (k in 0, 1, 2) authentic SNES $2106 PPU mosaic register pulse."""
    def mosaic(img: np.ndarray, block: int) -> np.ndarray:
        h, w = img.shape[:2]
        small = Image.fromarray(img).resize((max(1, w // block), max(1, h // block)), Image.NEAREST)
        return np.array(small.resize((w, h), Image.NEAREST))

    out = np.empty((H, W, 3), dtype=np.uint8)
    if k == 0:
        out[:STAGE_H] = mosaic(prev_1080[:STAGE_H], 16)
        out[STAGE_H:] = prev_1080[STAGE_H:]
    elif k == 1:
        a = mosaic(prev_1080[:STAGE_H], 32).astype(np.float32)
        b = mosaic(next_1080[:STAGE_H], 32).astype(np.float32)
        out[:STAGE_H] = np.clip((a * 0.45 + b * 0.55) + 26.0, 0, 255).astype(np.uint8)
        out[STAGE_H:] = next_1080[STAGE_H:]
    else:
        out[:STAGE_H] = mosaic(next_1080[:STAGE_H], 12)
        out[STAGE_H:] = next_1080[STAGE_H:]
    return out


# ------------------------------------------------------------------ v9 Cinema Kinetics & Hardware Transitions
@lru_cache(None)
def _tube_edge_bloom_mask(h: int = 896, w: int = 1024) -> np.ndarray:
    """Pre-cached perimeter phosphor bloom mask hugging the inner Sony PVM CRT tube edge."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = np.minimum(xx, w - 1 - xx)
    dy = np.minimum(yy, h - 1 - yy)
    edge_d = np.minimum(dx, dy)
    return np.exp(-(edge_d / 34.0)).astype(np.float32)[..., None]


@lru_cache(None)
def _tube_laser_band_mask(h: int = 896, w: int = 1024, cy: float = 299.0, sigma: float = 22.0) -> np.ndarray:
    """Pre-cached smooth Gaussian horizontal cyan phosphor bloom locked to the proto-tube laser slice."""
    yy = np.arange(h, dtype=np.float32)[:, None]
    xx = np.arange(w, dtype=np.float32)[None, :]
    gy = np.exp(-((yy - cy) / sigma) ** 2)
    gx = 0.52 + 0.48 * np.exp(-((xx - w * 0.52) / (w * 0.40)) ** 2)
    return (gy * gx).astype(np.float32)[..., None]


@lru_cache(None)
def _bayer4_full_mask(h: int = H, w: int = W, cell: int = 8) -> np.ndarray:
    """Pre-cached 4x4 Bayer threshold grid scaled to 8px cells for SNES hardware dissolve bloom."""
    b4 = np.array(
        [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32
    ) / 16.0
    by = (np.arange(h) // cell) % 4
    bx = (np.arange(w) // cell) % 4
    return b4[by[:, None], bx[None, :]]


def apply_impact_punch(frame: np.ndarray, t_since_hit_s: float, mode: str) -> np.ndarray:
    """Apply tight beat-locked hardware cinema impact kinetics (returns uint8 (H, W, 3)).

    Modes:
    - "shatter"    (b0.50, ~4f / 0.070s): 1.022x->1.00x nearest optical recoil + warm gold phosphor kiss
    - "ram_thud"   (b18.18, ~3f / 0.055s): 5px vertical mechanical drop + orange 512 B lock flash
    - "mixer_go"   (b13.00, ~3f / 0.055s): bright emerald PVM tally flare + subtle top rim glow
    - "arc_pass"   (b15.65, ~4f / 0.072s): emerald verification border pulse around ARC viewport
    - "tube_laser" (b24.50, ~4f / 0.072s): cyan PVM tube-edge phosphor bloom synced to jellyfish slice
    - "boss_boom"  (b26.25, ~6f / 0.105s): decaying integer SNES BG-scroll shake (±6->±2px) + gold/white flash
    """
    if t_since_hit_s < 0.0:
        return frame
    m = mode.lower()

    if m == "shatter":
        dur = 0.072
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        out = frame.copy()
        scale = 1.0 + 0.022 * p
        nw, nh = int(round(W * scale)), int(round(STAGE_H * scale))
        zoomed = np.array(Image.fromarray(frame[:STAGE_H]).resize((nw, nh), Image.NEAREST))
        x0, y0 = (nw - W) // 2, (nh - STAGE_H) // 2
        st = zoomed[y0:y0 + STAGE_H, x0:x0 + W].astype(np.float32)
        st += np.array([26.0, 18.0, 6.0], dtype=np.float32) * p
        out[:STAGE_H] = np.clip(st, 0, 255).astype(np.uint8)
        return out

    if m == "ram_thud":
        dur = 0.058
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        dy = max(1, int(round(5.0 * p)))
        out = np.full_like(frame, (10, 12, 16))
        out[dy:, :] = frame[:-dy, :]
        # Exact lock bloom strictly inside the shifted DREAMCAST VMU highlighted box ([72, 810, 1008, 906] + dy)
        glow = np.array([72.0, 28.0, 10.0], dtype=np.float32) * p
        y0_b, y1_b = 810 + dy, min(H, 907 + dy)
        out[y0_b:y1_b, 72:W - 71] = np.clip(out[y0_b:y1_b, 72:W - 71].astype(np.float32) + glow, 0, 255).astype(np.uint8)
        return out

    if m == "mixer_go":
        dur = 0.058
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        out = frame.copy()
        # Emerald broadcast tally flare along top bezel + subtle PVM aperture rim
        out[6:44, 104:1018] = np.clip(
            out[6:44, 104:1018].astype(np.float32) + np.array([22.0, 82.0, 44.0], dtype=np.float32) * p,
            0, 255,
        ).astype(np.uint8)
        bloom = _tube_edge_bloom_mask(896, 1024) * (28.0 * p)
        vp = out[42:938, 28:1052].astype(np.float32)
        out[42:938, 28:1052] = np.clip(vp + bloom * np.array([0.30, 1.0, 0.56], dtype=np.float32), 0, 255).astype(np.uint8)
        return out

    if m == "arc_pass":
        dur = 0.075
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        out = frame.copy()
        ov = Image.new("RGBA", (W, STAGE_H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        a = int(round(235 * p))
        # Glowing emerald verification pulse around both the 3x ARC bezel and bottom ARC strip
        d.rounded_rectangle([138, 12, 942, 736], radius=14, outline=(74, 222, 128, a), width=4)
        d.rectangle([26, 750, 1054, 930], outline=(74, 222, 128, a), width=3)
        _blend_rgba_onto(out, np.array(ov), 0, 0)
        return out

    if m == "tube_laser":
        dur = 0.075
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        out = frame.copy()
        bloom = _tube_edge_bloom_mask(896, 1024) * (52.0 * p)
        laser_band = _tube_laser_band_mask(896, 1024, cy=299.0, sigma=22.0) * (46.0 * p)
        vp = out[42:938, 28:1052].astype(np.float32)
        vp += bloom * np.array([0.28, 0.92, 1.0], dtype=np.float32)
        vp += laser_band * np.array([0.16, 0.86, 1.0], dtype=np.float32)
        out[42:938, 28:1052] = np.clip(vp, 0, 255).astype(np.uint8)
        return out

    if m == "boss_boom":
        dur = 0.108
        if t_since_hit_s >= dur:
            return frame
        p = 1.0 - t_since_hit_s / dur
        fi = min(5, int(t_since_hit_s * 60.0))
        # Decaying integer SNES BG-scroll shake strictly inside the PVM viewport (bezel stays rock solid!)
        shakes = [(7, -5), (-6, 6), (5, 4), (-4, -3), (3, -2), (-1, 1)]
        dx, dy = shakes[fi]
        out = frame.copy()
        vp = frame[42:938, 28:1052]
        sh_vp = np.full_like(vp, (10, 8, 12))
        vh, vw = vp.shape[:2]
        sx0, dx0 = max(0, -dx), max(0, dx)
        sy0, dy0 = max(0, -dy), max(0, dy)
        cw_s, ch_s = vw - abs(dx), vh - abs(dy)
        sh_vp[dy0:dy0 + ch_s, dx0:dx0 + cw_s] = vp[sy0:sy0 + ch_s, sx0:sx0 + cw_s]
        # Warm white-gold detonation flash concentrated in first 3 frames
        fl = max(0.0, 1.0 - t_since_hit_s / 0.060)
        sh_f = sh_vp.astype(np.float32) + np.array([76.0, 56.0, 22.0], dtype=np.float32) * fl
        # Outer rim flare
        bloom = _tube_edge_bloom_mask(vh, vw) * (58.0 * p)
        sh_f += bloom * np.array([1.0, 0.78, 0.34], dtype=np.float32)
        out[42:938, 28:1052] = np.clip(sh_f, 0, 255).astype(np.uint8)
        return out

    return frame


def trans_fade_black(prev_frame: np.ndarray, next_frame: np.ndarray, p: float) -> np.ndarray:
    """Clean, dignified 4-frame fade-through-black chapter breath (p in [0, 1])."""
    p_c = max(0.0, min(1.0, float(p)))
    bg = np.array([9.0, 11.0, 15.0], dtype=np.float32)
    if p_c < 0.5:
        gain = max(0.0, 1.0 - p_c * 2.0)
        src = prev_frame.astype(np.float32)
    else:
        gain = max(0.0, (p_c - 0.5) * 2.0)
        src = next_frame.astype(np.float32)
    out = bg * (1.0 - gain) + src * gain
    return np.clip(out, 0, 255).astype(np.uint8)


def trans_vmu_swap(prev_frame: np.ndarray, next_frame: np.ndarray, p: float) -> np.ndarray:
    """Calm 6-frame physical Dreamcast VMU bench slide (left half) + silent matte cross-dissolve (right bay)."""
    p_c = max(0.0, min(1.0, float(p)))
    e = _ease_out_cubic(p_c)
    out = np.empty((H, W, 3), dtype=np.uint8)
    split_x = 500  # Exact boundary between left VMU bench (x=0..500) and right telemetry bay (x=500..1080)

    # Left half: calm physical bench tray slide — prev VMU glides left-out while next VMU glides cleanly in
    left_buf = stage_bg("VMU", STAGE_H, split_x).copy()
    shift = int(round(split_x * e))
    rem_prev = split_x - shift
    if rem_prev > 0:
        left_buf[:, :rem_prev] = prev_frame[:STAGE_H, shift:split_x]
    if shift > 0:
        left_buf[:, rem_prev:split_x] = next_frame[:STAGE_H, :shift]
    out[:STAGE_H, :split_x] = left_buf

    # Right half: clean silent matte cross-dissolve (zero neon cyan scanner bar!)
    right_mix = prev_frame[:STAGE_H, split_x:].astype(np.float32) * (1.0 - e) + next_frame[:STAGE_H, split_x:].astype(np.float32) * e
    out[:STAGE_H, split_x:] = np.clip(right_mix, 0, 255).astype(np.uint8)

    out[STAGE_H:] = next_frame[STAGE_H:] if p_c >= 0.50 else prev_frame[STAGE_H:]
    return out


def trans_sram_glint(prev_frame: np.ndarray, next_frame: np.ndarray, p: float) -> np.ndarray:
    """3-frame SuperFX SRAM bank-switch horizontal sync tear + $70:0130 gold phosphor glint (b8.00)."""
    p_c = max(0.0, min(1.0, float(p)))
    src = prev_frame if p_c < 0.45 else next_frame
    out = src.copy()
    stage = out[:STAGE_H].copy()

    # Horizontal sync tear across 3 crisp cartridge-ROM scan bands
    tear = int(round(30.0 * math.sin(p_c * math.pi)))
    if tear != 0:
        stage[120:320] = np.roll(stage[120:320], tear, axis=1)
        stage[420:640] = np.roll(stage[420:640], -tear, axis=1)
        stage[720:860] = np.roll(stage[720:860], tear // 2, axis=1)

    # Sweeping $70:0130 golden phosphor scan glint
    gy = int(round(80 + (STAGE_H - 160) * p_c))
    y0, y1 = max(0, gy - 18), min(STAGE_H, gy + 18)
    stage_f = stage.astype(np.float32)
    yy = np.abs(np.arange(y0, y1, dtype=np.float32) - gy)
    g_beam = np.exp(-(yy / 7.0) ** 2)[:, None, None]
    stage_f[y0:y1] += g_beam * np.array([232.0, 192.0, 88.0], dtype=np.float32)
    # Subtle overall amber SRAM switch strobe at peak
    stage_f += np.array([26.0, 20.0, 8.0], dtype=np.float32) * math.sin(p_c * math.pi)
    out[:STAGE_H] = np.clip(stage_f, 0, 255).astype(np.uint8)
    out[STAGE_H:] = next_frame[STAGE_H:] if p_c >= 0.45 else prev_frame[STAGE_H:]
    return out


def trans_audio_relay(prev_frame: np.ndarray, next_frame: np.ndarray, p: float) -> np.ndarray:
    """3-frame S-DSP audio-switch relay spike + gold analyzer bus flash into raw SNES Music (b16.00)."""
    p_c = max(0.0, min(1.0, float(p)))
    out = np.empty((H, W, 3), dtype=np.uint8)
    if p_c < 0.45:
        # Momentary hardware relay dip + crisp warm-gold S-DSP transient spike across center
        st = (prev_frame[:STAGE_H].astype(np.float32) * 0.58)
        cy = STAGE_H // 2
        st[cy - 3:cy + 3, 28:W - 28] = (242, 204, 102)
        out[:STAGE_H] = np.clip(st, 0, 255).astype(np.uint8)
        out[STAGE_H:] = prev_frame[STAGE_H:]
    else:
        st = next_frame[:STAGE_H].astype(np.float32)
        fl = max(0.0, 1.0 - (p_c - 0.45) / 0.55)
        # Bright gold phosphor flash across the live S-DSP spectrum analyzer header (y=816..862)
        st[816:862, 14:W - 14] += np.array([96.0, 76.0, 28.0], dtype=np.float32) * fl
        st += np.array([18.0, 14.0, 6.0], dtype=np.float32) * fl
        out[:STAGE_H] = np.clip(st, 0, 255).astype(np.uint8)
        out[STAGE_H:] = next_frame[STAGE_H:]
    return out


def trans_bayer_bloom(prev_frame: np.ndarray, next_frame: np.ndarray, p: float) -> np.ndarray:
    """3-frame white-gold 4x4 Bayer flash-bloom bursting from Boss explosion into bright 16-demo Outro (b26.50)."""
    p_c = max(0.0, min(1.0, float(p)))
    bayer = _bayer4_full_mask(H, W, cell=8)
    use_next = (bayer < p_c)[..., None]
    mixed = np.where(use_next, next_frame, prev_frame).astype(np.float32)
    # Peak warm white-gold flash-bloom at p=0.50 (matches Boss shatter explosion!)
    bloom = math.sin(p_c * math.pi)
    mixed += np.array([138.0, 114.0, 58.0], dtype=np.float32) * bloom
    return np.clip(mixed, 0, 255).astype(np.uint8)

