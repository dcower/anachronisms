#!/usr/bin/env python3
"""Hardware-manual animated explainers for the Anachronistic Computing X launch video (v5).

Every byte, register, opcode, memory address, and splat rendered here comes directly
from the real ROM / model binaries on disk — zero mocked numbers, zero generic AI clipart:
  1. render_explainer_3dgs(t_norm)            -> (948, 1080, 3) RGB  [real splats.bin]
  2. render_explainer_386_strip(t_norm, w, h) -> (h, w, 3) RGB       [real v23 + V3_NF4_Q12]
     render_explainer_386_panel(t_norm, w, h) -> (h, w, 3) RGB
  3. render_explainer_jit(t_norm)             -> (948, 1080, 3) RGB  [real jit_trace.npz]
  4. get_vmu_lcd_frame(t_norm)                -> (32, 48, 3) RGB     [real vmu_xray.npz]
     get_vmu_state(t_norm)                    -> dict
     render_vmu_xray_panel(t_norm, w, h)      -> (h, w, 3) RGB
     render_explainer_vmu(t_norm, vmu_shell_fn=None) -> (948, 1080, 3) RGB
  5. render_arc_strip(t_norm, w, h)           -> (h, w, 3) RGB       [real OOD-3OP#03 + 460-puzzle eval]
"""
from __future__ import annotations

import json
import math
import struct
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SPLATS_BIN = ROOT.parent / "snes/gaussian-splats/ml/out/splats.bin"

STAGE_W = 1080
STAGE_H = 948

# ---------------------------------------------------------------- palette & fonts (Analogue / Dieter Rams matte restraint)
BG = (11, 13, 17)
PANEL = (16, 19, 25)
PANEL_ALT = (21, 25, 33)
BORDER = (40, 46, 58)
BORDER_HI = (64, 73, 90)
FG = (236, 239, 244)
FG2 = (164, 173, 188)
FG3 = (106, 115, 132)

GOLD = (216, 178, 94)
GOLD_BRIGHT = (236, 202, 124)
GOLD_BG = (28, 24, 17)
INDIGO = (138, 132, 224)
CYAN = (108, 188, 224)
EMERALD = (94, 198, 152)
EMERALD_BG = (16, 29, 24)
CRIMSON = (216, 92, 88)
CRIMSON_BG = (36, 18, 19)
ORANGE = (224, 118, 66)
TEAL = (76, 176, 164)
PURPLE = (162, 116, 220)
AMBER = (222, 160, 68)

F_DIN_ALT = ("/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf", 0)
F_DIN_COND = ("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 0)
F_MENLO_REG = ("/System/Library/Fonts/Menlo.ttc", 0)
F_MENLO_BOLD = ("/System/Library/Fonts/Menlo.ttc", 1)


@lru_cache(None)
def _font(spec: tuple[str, int], size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(spec[0], size, index=spec[1])


def _clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else float(x))


def _ease_out(x: float) -> float:
    x = _clamp01(x)
    return 1.0 - (1.0 - x) ** 3


def _ease_in_out(x: float) -> float:
    x = _clamp01(x)
    return 3 * x * x - 2 * x * x * x


@lru_cache(None)
def _stage_backdrop(w: int, h: int, tint_rgb: tuple[int, int, int] = (226, 184, 87)) -> np.ndarray:
    """Cached dark obsidian studio dot-grid + subtle top-center hardware tint."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = (xx - w * 0.5) / (w * 0.65)
    dy = (yy - h * 0.36) / (h * 0.72)
    rad = np.clip(1.0 - (dx * dx + dy * dy), 0.0, 1.0) ** 1.8
    base = np.empty((h, w, 3), dtype=np.float32)
    for c in range(3):
        base[..., c] = BG[c] + (tint_rgb[c] - BG[c]) * 0.055 * rad
    arr = np.clip(base, 0, 255).astype(np.uint8)
    # 24px architectural dot-grid matching shells.py
    arr[12::24, 12::24] = np.clip(arr[12::24, 12::24].astype(np.int16) + 16, 0, 255).astype(np.uint8)
    return arr


def _draw_panel(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
                fill=PANEL, outline=BORDER, accent_top: tuple[int, int, int] | None = None):
    x0, y0, x1, y1 = box
    d.rectangle([x0, y0, x1, y1], fill=fill, outline=outline, width=1)
    if accent_top is not None:
        d.rectangle([x0, y0, x1, y0 + 2], fill=accent_top)


def _draw_tag(d: ImageDraw.ImageDraw, x: int, y: int, text: str,
              bg: tuple[int, int, int], fg: tuple[int, int, int],
              size: int = 20, pad_x: int = 10, pad_y: int = 5, anchor: str = "lt",
              outline: tuple[int, int, int] | None = None) -> tuple[int, int]:
    f = _font(F_MENLO_BOLD, size)
    bb = d.textbbox((0, 0), text, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bw, bh = tw + 2 * pad_x, th + 2 * pad_y
    if anchor == "rt":
        x0, y0 = x - bw, y
    elif anchor == "mt":
        x0, y0 = x - bw // 2, y
    elif anchor == "lm":
        x0, y0 = x, y - bh // 2
    elif anchor == "rm":
        x0, y0 = x - bw, y - bh // 2
    elif anchor == "mm":
        x0, y0 = x - bw // 2, y - bh // 2
    else:
        x0, y0 = x, y
    d.rectangle([x0, y0, x0 + bw, y0 + bh], fill=bg, outline=outline, width=1 if outline else 0)
    d.text((x0 + bw // 2, y0 + bh // 2), text, font=f, fill=fg, anchor="mm")
    return bw, bh


# ==============================================================================
# EXPLAINER 1: SNES SUPERFX 3D GAUSSIAN SPLATTING (REAL splats.bin)
# ==============================================================================
BAYER4 = np.array([
    [0,  8,  2, 10],
    [12, 4, 14,  6],
    [3, 11,  1,  9],
    [15, 7, 13,  5],
], dtype=np.int16)

_GSU_W = 160
_GSU_H = 128
_GSU_FOCAL = 128
_GSU_CAM_DIST = 20480
_GSU_Z_NEAR = 8192
_GSU_MAX_R = 15


def _round_half_to_even(x: float) -> int:
    return int(round(x))


@lru_cache(1)
def _gsu_luts():
    sin_lut = np.array([_round_half_to_even(math.sin(i * 2.0 * math.pi / 256.0) * 32767.0) for i in range(256)], dtype=np.int32)
    cos_lut = np.roll(sin_lut, -64)
    inv_z = np.array([
        min(32767, _round_half_to_even((_GSU_FOCAL * 65536.0) / (_GSU_Z_NEAR + i * 128.0 + 64.0)))
        for i in range(256)
    ], dtype=np.int32)

    gauss_luts = [np.zeros((0, 0), dtype=np.int16)]
    for r in range(1, _GSU_MAX_R + 1):
        side = 2 * r + 1
        r_eff = r + 0.5
        r_eff2 = r_eff * r_eff
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        d2 = (xx * xx + yy * yy).astype(np.float64)
        g = np.where(d2 <= r_eff2, np.floor(np.exp(-2.0 * d2 / r_eff2) * 64.0 + 0.5), 0).astype(np.int16)
        gauss_luts.append(g)

    # Exact far-indigo -> violet -> amber -> near-gold depth ramp from web/explainer.js
    stops = [
        (0.00, (42, 38, 122)),
        (0.28, (88, 76, 214)),
        (0.52, (139, 128, 249)),
        (0.74, (217, 134, 58)),
        (0.90, (242, 193, 78)),
        (1.00, (255, 241, 176)),
    ]
    ramp = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        t = i / 255.0
        s0, s1 = stops[0], stops[-1]
        for k in range(len(stops) - 1):
            if stops[k][0] <= t <= stops[k + 1][0]:
                s0, s1 = stops[k], stops[k + 1]
                break
        u = (t - s0[0]) / max(1e-6, s1[0] - s0[0])
        ramp[i] = [int(round(s0[1][c] + (s1[1][c] - s0[1][c]) * u)) for c in range(3)]

    return sin_lut, cos_lut, inv_z, gauss_luts, ramp


def _bgr555_to_rgb(c: int) -> tuple[int, int, int]:
    r5 = c & 31
    g5 = (c >> 5) & 31
    b5 = (c >> 10) & 31
    return ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))


@lru_cache(1)
def _load_mario_scene() -> dict:
    raw = SPLATS_BIN.read_bytes()
    magic, ver, n_sc, w, h, fpx, cdist = struct.unpack_from("<4sHHHHHH", raw, 0)
    assert magic == b"3DGS", f"Unexpected splats.bin magic: {magic}"
    # Scene 2 = MARIO (1,532 splats)
    off = 16 + 2 * 32
    ns, bg555, poff, soff = struct.unpack_from("<HHII", raw, off + 16)
    pal = np.zeros((256, 3), dtype=np.uint8)
    for c in range(256):
        bgr = struct.unpack_from("<H", raw, poff + c * 2)[0] & 0x7FFF
        pal[c] = _bgr555_to_rgb(bgr)
    pal[0] = (14, 17, 25)  # crisp dark studio viewport floor matching SNES HUD

    splat_dtype = np.dtype([
        ("x", "<i2"), ("y", "<i2"), ("z", "<i2"), ("r", "<i2"),
        ("col", "u1"), ("op", "u1"), ("flags", "<u2"),
    ])
    arr = np.frombuffer(raw, dtype=splat_dtype, count=ns, offset=soff)
    return {
        "n": ns,
        "pal": pal,
        "xs": arr["x"].astype(np.int32),
        "ys": arr["y"].astype(np.int32),
        "zs": arr["z"].astype(np.int32),
        "radii": arr["r"].astype(np.int32),
        "colors": arr["col"].astype(np.int32),
        "opacities": arr["op"].astype(np.int32),
    }


def _project_mario(yaw_idx: int, pitch_idx: int = 0, cam_dist: int = 19200):
    sc = _load_mario_scene()
    sin_lut, cos_lut, inv_z, _, _ = _gsu_luts()
    sy = int(sin_lut[yaw_idx & 255])
    cy = int(cos_lut[yaw_idx & 255])
    sp = int(sin_lut[pitch_idx & 255])
    cp = int(cos_lut[pitch_idx & 255])
    r00, r01, r02 = cy, 0, sy
    r10, r11, r12 = (sp * sy) >> 15, cp, (-sp * cy) >> 15
    r20, r21, r22 = (-cp * sy) >> 15, sp, (cp * cy) >> 15

    xs, ys, zs = sc["xs"], sc["ys"], sc["zs"]
    vx = ((xs * r00) >> 16) + ((ys * r01) >> 16) + ((zs * r02) >> 16)
    vy = ((xs * r10) >> 16) + ((ys * r11) >> 16) + ((zs * r12) >> 16)
    vz = ((xs * r20) >> 16) + ((ys * r21) >> 16) + ((zs * r22) >> 16) + cam_dist

    valid = vz >= _GSU_Z_NEAR
    z_idx = (vz - _GSU_Z_NEAR) >> 7
    valid &= (z_idx >= 0) & (z_idx <= 255)

    idxs = np.nonzero(valid)[0]
    zv = z_idx[idxs]
    iz = inv_z[zv]
    sx = (_GSU_W >> 1) + ((vx[idxs].astype(np.int16).astype(np.int32) * iz) >> 16)
    sy_p = (_GSU_H >> 1) - ((vy[idxs].astype(np.int16).astype(np.int32) * iz) >> 16)
    rp = np.clip((sc["radii"][idxs] * iz) >> 16, 1, _GSU_MAX_R)

    # Back-to-front O(N) bucket order (zIdx 255 -> 0)
    order = np.argsort(-zv, kind="stable")
    return {
        "pal": sc["pal"],
        "orig_idx": idxs[order],
        "sx": sx[order],
        "sy": sy_p[order],
        "r": rp[order],
        "z": zv[order],
        "col": sc["colors"][idxs[order]],
        "op": sc["opacities"][idxs[order]],
        "min_z": int(zv.min()) if len(zv) else 0,
        "max_z": int(zv.max()) if len(zv) else 255,
    }


@lru_cache(maxsize=64)
def _render_mario_4stages_cached(yaw_idx: int, cam_dist: int = 19200) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Render all 4 bit-exact SuperFX 3DGS stages (128x160x3) for a given integer yaw."""
    proj = _project_mario(yaw_idx, 0, cam_dist)
    _, _, _, gauss_luts, ramp = _gsu_luts()
    pal = proj["pal"]
    bg_col = pal[0]

    s1 = np.empty((_GSU_H, _GSU_W, 3), dtype=np.uint8); s1[:] = bg_col
    s2 = np.empty((_GSU_H, _GSU_W, 3), dtype=np.uint8); s2[:] = bg_col
    s3 = np.empty((_GSU_H, _GSU_W, 3), dtype=np.uint8); s3[:] = bg_col
    s4 = np.empty((_GSU_H, _GSU_W, 3), dtype=np.uint8); s4[:] = bg_col

    sx_a = proj["sx"]
    sy_a = proj["sy"]
    r_a = proj["r"]
    z_a = proj["z"]
    col_a = proj["col"]
    op_a = proj["op"]
    orig_a = proj["orig_idx"]
    min_z, max_z = proj["min_z"], proj["max_z"]
    span = max(1, max_z - min_z)

    # Precompute depth color per splat
    lin = np.clip((max_z - z_a) / float(span), 0.0, 1.0)
    ramp_pos = np.clip(np.round((lin ** 2.15) * 255.0).astype(np.int32), 0, 255)
    dcols = ramp[ramp_pos]
    scols = pal[col_a]

    # Stage 1: Projected 2x2 splat centers
    ok1 = (sx_a >= 0) & (sx_a < _GSU_W - 1) & (sy_a >= 0) & (sy_a < _GSU_H - 1)
    for k in np.nonzero(ok1)[0]:
        x, y = int(sx_a[k]), int(sy_a[k])
        s1[y:y + 2, x:x + 2] = scols[k]

    # Stages 2, 3, 4: Exact back-to-front painter traversal
    # Precomputed Bayer tile grid covering full 160x128 for each (ox, oy) phase offset
    yy_full, xx_full = np.mgrid[0:_GSU_H, 0:_GSU_W]
    bayer_grid = np.empty((4, 4, _GSU_H, _GSU_W), dtype=np.int16)
    for oy in range(4):
        for ox in range(4):
            bayer_grid[oy, ox] = BAYER4[(yy_full + oy) & 3, (xx_full + ox) & 3]

    for k in range(len(orig_a)):
        sx = int(sx_a[k])
        sy = int(sy_a[k])
        r = int(r_a[k])
        x0 = max(0, sx - r)
        x1 = min(_GSU_W, sx + r + 1)
        y0 = max(0, sy - r)
        y1 = min(_GSU_H, sy + r + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        lut = gauss_luts[r][y0 - (sy - r):y1 - (sy - r), x0 - (sx - r):x1 - (sx - r)]
        disc_mask = lut > 0
        col = scols[k]
        s3[y0:y1, x0:x1][disc_mask] = col

        oid = int(orig_a[k])
        ox = oid & 3
        oy = (oid >> 2) & 3
        w = (int(op_a[k]) * lut) >> 8
        b_mask = disc_mask & (w > bayer_grid[oy, ox, y0:y1, x0:x1])
        s2[y0:y1, x0:x1][b_mask] = dcols[k]
        s4[y0:y1, x0:x1][b_mask] = col

    return s1, s2, s3, s4


@lru_cache(1)
def _smooth_gpu_splat_base(size: int = 210, r: int = 7) -> tuple[np.ndarray, np.ndarray]:
    """Precompute checkerboard bg + continuous exp(-2*d^2/r_eff^2) for single-splat GPU preview."""
    side = 2 * r + 1
    r_eff = r + 0.5
    r_eff2 = r_eff * r_eff
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    dx = ((xx + 0.5) / size - 0.5) * side
    dy = ((yy + 0.5) / size - 0.5) * side
    d2 = dx * dx + dy * dy
    gauss = np.where(d2 <= r_eff2, np.exp(-2.0 * d2 / r_eff2), 0.0).astype(np.float32)
    chk = (((xx.astype(np.int32) >> 3) + (yy.astype(np.int32) >> 3)) & 1) == 0
    bg = np.empty((size, size, 3), dtype=np.float32)
    bg[..., 0] = np.where(chk, 16.0, 24.0)
    bg[..., 1] = np.where(chk, 19.0, 28.0)
    bg[..., 2] = np.where(chk, 27.0, 38.0)
    return bg, gauss


def _render_explainer_3dgs_phase1(u: float) -> np.ndarray:
    """Explainer #1 Phase 1 (948x1080 RGB): Live 4-Pass Bayer Scanner Wipe over spinning Mario (real splats.bin)."""
    u = _clamp01(u)
    canvas = _stage_backdrop(STAGE_W, STAGE_H, GOLD).copy()
    im = Image.fromarray(canvas)
    d = ImageDraw.Draw(im)

    # Smooth ~18 FPS 3D rotation across Phase 1 (160 steps across 8.87s)
    yaw_idx = int(round(-28 + u * 160)) & 255
    s1, s2, s3, s4 = _render_mario_4stages_cached(yaw_idx, 18800)

    vw, vh = _GSU_W * 6, _GSU_H * 6  # 960 x 768
    vx0, vy0 = (STAGE_W - vw) // 2, 118

    # Slower, unhurried full-screen swipes (~1.33s each) + real full-screen holds (~1.24s each)!
    # u in [0, 1] maps across 0.00..0.64 of the 13.87s explainer (~8.87s total for Phase 1):
    #   0.00..0.14 (1.24s): Full-screen 1. 3D Points
    #   0.14..0.29 (1.33s): Slow smooth swipe -> 2. Depth Order
    #   0.29..0.43 (1.24s): Full-screen 2. Depth Order (dwell!)
    #   0.43..0.58 (1.33s): Slow smooth swipe -> 3. Solid Discs
    #   0.58..0.72 (1.24s): Full-screen 3. Solid Discs (dwell!)
    #   0.72..0.87 (1.33s): Slow smooth swipe -> 4. 4x4 Dot Dither
    #   0.87..1.00 (1.15s): Full-screen 4. 4x4 Dot Dither (dwell!)
    p_depth = _ease_in_out((u - 0.14) / 0.15)
    p_discs = _ease_in_out((u - 0.43) / 0.15)
    p_bayer = _ease_in_out((u - 0.72) / 0.15)

    x_depth = int(round(p_depth * vw))
    x_discs = int(round(p_discs * vw))
    x_bayer = int(round(p_bayer * vw))

    u1 = s1.repeat(6, 0).repeat(6, 1)
    u2 = s2.repeat(6, 0).repeat(6, 1)
    u3 = s3.repeat(6, 0).repeat(6, 1)
    u4 = s4.repeat(6, 0).repeat(6, 1)

    comp = u1.copy()
    if x_depth > 0:
        comp[:, :x_depth] = u2[:, :x_depth]
    if x_discs > 0:
        comp[:, :x_discs] = u3[:, :x_discs]
    if x_bayer > 0:
        comp[:, :x_bayer] = u4[:, :x_bayer]

    d.rectangle([vx0 - 1, vy0 - 1, vx0 + vw, vy0 + vh], outline=BORDER_HI, width=1)
    im.paste(Image.fromarray(comp), (vx0, vy0))
    d = ImageDraw.Draw(im)

    scanners = [
        (x_bayer, "4. Dither", GOLD),
        (x_discs, "3. Discs",  CYAN),
        (x_depth, "2. Depth",  INDIGO),
    ]
    swiping = False
    for sx, lbl, col in scanners:
        if 10 < sx < vw - 10:
            swiping = True
            gx = vx0 + sx
            d.line([(gx, vy0), (gx, vy0 + vh)], fill=col, width=2)
            if sx >= 132:
                _draw_tag(d, gx - 8, vy0 + 14, lbl, (13, 16, 21), col,
                          size=18, pad_x=9, pad_y=4, anchor="rt", outline=col)
    if not swiping:
        if x_bayer >= vw - 10:
            cur_lbl, cur_col = "4. 4×4 Dot Dither", GOLD
        elif x_discs >= vw - 10:
            cur_lbl, cur_col = "3. Solid Discs", CYAN
        elif x_depth >= vw - 10:
            cur_lbl, cur_col = "2. Depth Order", INDIGO
        else:
            cur_lbl, cur_col = "1. 3D Points", FG
        _draw_tag(d, vx0 + vw - 12, vy0 + 14, cur_lbl, (13, 16, 21), cur_col,
                  size=18, pad_x=9, pad_y=4, anchor="rt", outline=cur_col if cur_col != FG else BORDER_HI)

    # Top 4-stage matte hardware strip (y=24..100)
    stages = [
        ("1.", "3D Points",   "1,532 splats", x_depth < vw - 8, FG),
        ("2.", "Depth Order", "256 layers",   x_depth > 16 and x_discs < vw - 8, INDIGO),
        ("3.", "Solid Discs", "Flat color",   x_discs > 16 and x_bayer < vw - 8, CYAN),
        ("4.", "Dot Dither",  "4×4 Bayer",    x_bayer > 16, GOLD),
    ]
    sw = (vw - 18) // 4
    for idx, (num, title, sub, active, col) in enumerate(stages):
        bx0 = vx0 + idx * (sw + 6)
        bx1 = bx0 + sw
        bg = PANEL_ALT if active else PANEL
        bd = col if active else BORDER
        d.rectangle([bx0, 24, bx1, 100], fill=bg, outline=bd, width=1)
        if active:
            d.rectangle([bx0, 24, bx1, 26], fill=col)
        d.text((bx0 + 14, 38), f"{num} {title}", font=_font(F_DIN_COND, 29),
               fill=col if active else FG3, anchor="lt")
        d.text((bx0 + 14, 72), sub, font=_font(F_MENLO_BOLD, 16),
               fill=FG2 if active else FG3, anchor="lt")

    # Bottom quiet hardware-manual line (y=916)
    d.text((vx0, 916), "SuperFX (Star Fox chip) · 21.4 MHz · No per-pixel alpha",
           font=_font(F_MENLO_BOLD, 17), fill=FG2, anchor="lm")
    _draw_tag(d, vx0 + vw, 916, "1,532 splats", PANEL, GOLD, size=17, pad_x=10, pad_y=4, anchor="rm", outline=BORDER_HI)
    return np.array(im)


def _render_explainer_3dgs_phase2(v: float) -> np.ndarray:
    """Explainer #1 Phase 2 (948x1080 RGB): Mario Left + Calm Single-Splat Bayer Loupe & 3-Swatch Scale Right."""
    v = _clamp01(v)
    canvas = _stage_backdrop(STAGE_W, STAGE_H, GOLD).copy()
    im = Image.fromarray(canvas)
    d = ImageDraw.Draw(im)

    # Smooth ~18 FPS 3D rotation continuing seamlessly from Phase 1
    yaw_idx = int(round(132 + v * 84)) & 255
    _, _, _, s4 = _render_mario_4stages_cached(yaw_idx, 17600)

    # Header bar
    d.text((34, 48), "How the SNES simulates transparency",
           font=_font(F_DIN_COND, 44), fill=FG, anchor="lm")
    _draw_tag(d, STAGE_W - 34, 48, "12× Splat Zoom", PANEL, GOLD, size=18, pad_x=10, pad_y=5, anchor="rm", outline=GOLD)
    d.line([(34, 82), (STAGE_W - 34, 82)], fill=BORDER, width=1)

    # Left top: 3x Mario crop (444x384) + clean brass macro reticle on Mario's cap
    lx0, ly0, lw, lh = 34, 108, 444, 384
    u4 = s4.repeat(3, 0).repeat(3, 1)
    crop = u4[:, 18:18 + lw]
    d.rectangle([lx0 - 1, ly0 - 1, lx0 + lw, ly0 + lh], outline=BORDER_HI, width=1)
    im.paste(Image.fromarray(crop), (lx0, ly0))
    d = ImageDraw.Draw(im)

    rx, ry = lx0 + 206, ly0 + 80
    rbox = 20
    d.rectangle([rx - rbox, ry - rbox, rx + rbox, ry + rbox], outline=GOLD_BRIGHT, width=2)
    d.line([(rx + rbox, ry - rbox), (512, 112)], fill=GOLD, width=1)
    d.line([(rx + rbox, ry + rbox), (512, 488)], fill=GOLD, width=1)

    # Left bottom: 3 quiet, flat Dieter Rams spec rows separated by 1px hairlines (y=520..908)
    specs = [
        ("FOOTPRINT",  "12 bytes / splat",    "Position, size, color & opacity"),
        ("SORTING",    "256 depth layers",    "Single-pass back-to-front"),
        ("ARITHMETIC", "16-bit integer math", "No floating-point unit"),
    ]
    row_top = 524
    row_stride = 128
    for idx, (k, val, sub) in enumerate(specs):
        sy0 = row_top + idx * row_stride
        if idx > 0:
            d.line([(lx0, sy0 - 10), (lx0 + lw, sy0 - 10)], fill=BORDER, width=1)
        d.text((lx0 + 4, sy0 + 4), k, font=_font(F_MENLO_BOLD, 15), fill=GOLD if idx == 2 else FG3, anchor="lt")
        d.text((lx0 + 4, sy0 + 28), val, font=_font(F_DIN_COND, 40), fill=FG, anchor="lt")
        d.text((lx0 + 4, sy0 + 74), sub, font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lt")

    # Right panel: Calm Matte Single-Splat Comparison (x=512..1046, y=108..908)
    px0, py0, px1, py1 = 512, 108, 1046, 908
    _draw_panel(d, (px0, py0, px1, py1), fill=PANEL, outline=BORDER_HI, accent_top=GOLD)

    op_val = int(round(22 + _ease_in_out(v) * 40))
    op_pct = int(round((op_val / 64.0) * 100.0))
    splat_col = (226, 72, 60)
    r_splat = 7
    side = 2 * r_splat + 1  # 15x15 pixels

    box_sz = 225
    gx0, gy0 = px0 + 18, py0 + 88
    sx0, sy0_p = px1 - 18 - box_sz, py0 + 88

    d.text((gx0 + box_sz // 2, py0 + 34), "Smooth GPU Blend", font=_font(F_DIN_COND, 32), fill=FG2, anchor="mm")
    d.text((gx0 + box_sz // 2, py0 + 62), "Modern PC / GPU", font=_font(F_MENLO_BOLD, 15), fill=FG3, anchor="mm")
    d.text((sx0 + box_sz // 2, py0 + 34), "SNES Dot Pattern", font=_font(F_DIN_COND, 32), fill=GOLD_BRIGHT, anchor="mm")
    d.text((sx0 + box_sz // 2, py0 + 62), "SuperFX · Solid pixels", font=_font(F_MENLO_BOLD, 15), fill=GOLD, anchor="mm")

    chk_bg, gauss_f = _smooth_gpu_splat_base(box_sz, r_splat)
    alpha = gauss_f * (op_val / 64.0)
    gpu_rgb = np.empty((box_sz, box_sz, 3), dtype=np.uint8)
    for c in range(3):
        gpu_rgb[..., c] = np.clip(chk_bg[..., c] * (1.0 - alpha) + splat_col[c] * alpha, 0, 255).astype(np.uint8)
    im.paste(Image.fromarray(gpu_rgb), (gx0, gy0))

    _, _, _, gauss_luts, _ = _gsu_luts()
    lut7 = gauss_luts[r_splat]
    cell = box_sz // side  # 15px exact
    plot_img = Image.new("RGB", (box_sz, box_sz), (11, 13, 18))
    pd = ImageDraw.Draw(plot_img)
    plotted = 0
    for row in range(side):
        by = row & 3
        for col_i in range(side):
            gv = int(lut7[row, col_i])
            wv = (op_val * gv) >> 8
            th = int(BAYER4[by, col_i & 3])
            x_c, y_c = col_i * cell, row * cell
            if gv > 0 and wv > th:
                plotted += 1
                pd.rectangle([x_c, y_c, x_c + cell - 2, y_c + cell - 2], fill=splat_col)
            elif gv > 0:
                pd.rectangle([x_c, y_c, x_c + cell - 2, y_c + cell - 2], fill=(23, 27, 36))
    im.paste(plot_img, (sx0, sy0_p))
    d = ImageDraw.Draw(im)
    d.rectangle([gx0 - 1, gy0 - 1, gx0 + box_sz, gy0 + box_sz], outline=BORDER_HI, width=1)
    d.rectangle([sx0 - 1, sy0_p - 1, sx0 + box_sz, sy0_p + box_sz], outline=GOLD, width=1)

    ax = (gx0 + box_sz + sx0) // 2
    ay = gy0 + box_sz // 2
    d.line([(ax - 15, ay), (ax + 11, ay)], fill=GOLD, width=3)
    d.polygon([(ax + 18, ay), (ax + 8, ay - 7), (ax + 8, ay + 7)], fill=GOLD)

    # Clean matte opacity meter
    my0 = gy0 + box_sz + 32
    d.text((px0 + 22, my0), "SPLAT OPACITY", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lt")
    d.text((px1 - 22, my0), f"{op_pct}% · {plotted} solid dots",
           font=_font(F_MENLO_BOLD, 18), fill=FG, anchor="rt")
    bar_y0, bar_y1 = my0 + 28, my0 + 58
    d.rectangle([px0 + 22, bar_y0, px1 - 22, bar_y1], fill=(11, 13, 18), outline=BORDER_HI, width=1)
    fill_w = int((px1 - px0 - 48) * (op_val / 64.0))
    if fill_w > 0:
        d.rectangle([px0 + 24, bar_y0 + 2, px0 + 24 + fill_w, bar_y1 - 2], fill=GOLD)

    # Calm matte factual note + 3-swatch 25% / 50% / 75% real 4x4 Bayer density scale (zero dead void!)
    cb_y0, cb_y1 = bar_y1 + 28, py1 - 22
    d.rectangle([px0 + 22, cb_y0, px1 - 22, cb_y1], fill=(13, 16, 21), outline=BORDER, width=1)
    d.rectangle([px0 + 22, cb_y0, px0 + 26, cb_y1], fill=GOLD)
    d.text((px0 + 42, cb_y0 + 26), "4×4 BAYER DITHERING",
           font=_font(F_MENLO_BOLD, 15), fill=GOLD, anchor="lm")
    d.text((px0 + 42, cb_y0 + 68), "More dots = more opaque",
           font=_font(F_DIN_COND, 42), fill=FG, anchor="lm")
    d.text((px0 + 42, cb_y0 + 112), "No per-pixel alpha. Uses 4×4 dot dithering.",
           font=_font(F_MENLO_BOLD, 16), fill=(216, 224, 236), anchor="lm")
    d.text((px0 + 42, cb_y0 + 138), "Solid 15-bit pixels blend into soft edges.",
           font=_font(F_MENLO_BOLD, 16), fill=(188, 198, 216), anchor="lm")

    # Compact 3-swatch real 4x4 Bayer dot-density reference strip (25% · 50% · 75%)
    sw_y0 = cb_y0 + 166
    sw_y1 = cb_y1 - 16
    sw_gap = 10
    sw_w = (px1 - 38 - (px0 + 42) - 2 * sw_gap) // 3
    for s_idx, (pct_lbl, th_lvl, dots_lbl) in enumerate([("25%", 4, "4/16"), ("50%", 8, "8/16"), ("75%", 12, "12/16")]):
        sx_b = px0 + 42 + s_idx * (sw_w + sw_gap)
        d.rectangle([sx_b, sw_y0, sx_b + sw_w, sw_y1], fill=(10, 12, 17), outline=BORDER, width=1)
        g_cell = 11
        g_sz = 4 * g_cell
        gx_b = sx_b + 10
        gy_b = sw_y0 + (sw_y1 - sw_y0 - g_sz) // 2
        for r_b in range(4):
            for c_b in range(4):
                lit_b = int(BAYER4[r_b, c_b]) < th_lvl
                d.rectangle([gx_b + c_b * g_cell, gy_b + r_b * g_cell,
                             gx_b + (c_b + 1) * g_cell - 2, gy_b + (r_b + 1) * g_cell - 2],
                            fill=splat_col if lit_b else (26, 30, 40))
        tx_b = gx_b + g_sz + 10
        d.text((tx_b, (sw_y0 + sw_y1) // 2 - 11), pct_lbl, font=_font(F_DIN_COND, 28), fill=FG, anchor="lm")
        d.text((tx_b, (sw_y0 + sw_y1) // 2 + 14), f"{dots_lbl} px", font=_font(F_MENLO_BOLD, 13), fill=FG2, anchor="lm")

    return np.array(im)


def render_explainer_3dgs(t_norm: float) -> np.ndarray:
    """Explainer #1 (948x1080 RGB):
    - 0.00..0.64 (~8.87s): Slow sequential full-screen swipes & holds (Points -> Depth -> Discs -> 4x4 Dither)
    - 0.64..0.67 (~0.42s): Silky cross-dissolve into Phase 2
    - 0.67..1.00 (~4.58s): Mario left + 12x macro single-splat Bayer loupe & 25/50/75% swatch scale right.
    """
    t = _clamp01(t_norm)
    t_x0, t_x1 = 0.64, 0.67
    if t <= t_x0:
        return _render_explainer_3dgs_phase1(t / t_x0)
    if t >= t_x1:
        return _render_explainer_3dgs_phase2((t - t_x0) / (1.0 - t_x0))
    a = _ease_in_out((t - t_x0) / (t_x1 - t_x0))
    f1 = _render_explainer_3dgs_phase1(1.0).astype(np.float32)
    f2 = _render_explainer_3dgs_phase2((t - t_x0) / (1.0 - t_x0)).astype(np.float32)
    out = f1 * (1.0 - a) + f2 * a
    # Sequenced header cross-fade (y=0..104) prevents double-text overlap between the 4-stage strip and Phase 2 headline!
    hdr_y = 104
    bg_hdr = _stage_backdrop(STAGE_W, STAGE_H, GOLD)[:hdr_y].astype(np.float32)
    if a < 0.5:
        w1 = 1.0 - _ease_in_out(a * 2.0)
        out[:hdr_y] = bg_hdr * (1.0 - w1) + f1[:hdr_y] * w1
    else:
        w2 = _ease_in_out((a - 0.5) * 2.0)
        out[:hdr_y] = bg_hdr * (1.0 - w2) + f2[:hdr_y] * w2
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# ==============================================================================
# EXPLAINER 2: INTEL 386 ZERO-FPU DIFFUSION (8 MB DOS WALL + NF4-BLK36)
# ==============================================================================
V3_NF4_Q12 = [-4096, -2852, -2151, -1617, -1165, -757, -373, 0,
              326, 659, 1008, 1384, 1805, 2305, 2961, 4096]
_NF4_NIBS = [10, 4, 7, 13]        # 0xA4 0x7D (real example from diffusion/index.html Lab 02)
_NF4_ACTS = [1480, -920, 1840, 1120]
_NF4_SCALE = 24


def _kb_to_frac(kb: float, wall_kb: float = 8192.0, wall_frac: float = 0.48, max_kb: float = 40960.0) -> float:
    if kb <= wall_kb:
        return (kb / wall_kb) * wall_frac
    r = math.log2(kb / wall_kb) / math.log2(max_kb / wall_kb)
    return wall_frac + min(1.0, r) * (1.0 - wall_frac)


def render_explainer_386_strip(t_norm: float, width: int = 1024, height: int = 232) -> np.ndarray:
    """Compact horizontal strip for 386 Diffusion:
    - 0.00..0.48: Beat A — 8 MB MS-DOS Memory Wall (FP32 37.4M OOM / INT8 10.6M OOM / NF4 7.22M FITS)
    - 0.48..1.00: Beat B — Real NF4-blk36 Byte Unpack (0xA4 0x7D -> V3_NF4_Q12[16] -> 0 FPU OPS).
    """
    t = _clamp01(t_norm)
    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=2)
    d.rectangle([0, 0, width - 1, 3], fill=EMERALD if t < 0.48 else GOLD)

    if t < 0.48:
        u = t / 0.48
        # Header
        d.text((18, 22), "INTEL 80386 · 8 MB MS-DOS MEMORY WALL",
               font=_font(F_DIN_COND, 30), fill=FG, anchor="lm")
        _draw_tag(d, width - 16, 22, "9.37M PARAMS · NO 80387 FPU", EMERALD_BG, EMERALD, size=17, anchor="rm")
        d.line([(16, 44), (width - 16, 44)], fill=BORDER, width=1)

        label_w = 200
        stat_w = 226
        tx0 = label_w + 10
        tx1 = width - stat_w - 14
        tw = tx1 - tx0
        wall_frac = 0.48
        wx = tx0 + int(tw * wall_frac)

        # Vertical 8 MB DOS limit line + high-contrast inverted solid crimson pill (360px legible!)
        for y in range(52, height - 12, 8):
            d.line([(wx, y), (wx, min(height - 12, y + 4))], fill=CRIMSON, width=2)
        _draw_tag(d, wx, 49, "8 MB LIMIT", CRIMSON, FG, size=18, pad_x=9, pad_y=3, anchor="mt")

        rows = [
            ("PYTORCH FP32", 38320.0, _ease_out(u / 0.34), "37.4 MB", "OOM 4.7×", True),
            ("UNPACKED INT8", 10840.0, _ease_out((u - 0.16) / 0.34), "10.6 MB", "OOM 1.3×", True),
            ("386 NF4-BLK36", 7394.0,  _ease_out((u - 0.32) / 0.36), "7.22 MB", "FITS",     False),
        ]
        row_h = 41
        for idx, (lbl, kb, prog, mb_txt, pill_txt, is_oom) in enumerate(rows):
            ry = 80 + idx * (row_h + 6)
            cy = ry + row_h // 2
            d.text((18, cy), lbl, font=_font(F_MENLO_BOLD, 20), fill=FG if not is_oom else FG2, anchor="lm")
            # Track background
            d.rectangle([tx0, ry + 6, tx1, ry + row_h - 6], fill=(10, 12, 17), outline=BORDER, width=1)

            cur_kb = kb * prog
            if is_oom:
                frac = _kb_to_frac(cur_kb, 8192.0, wall_frac)
                bx = tx0 + int(tw * frac)
                safe_x = min(bx, wx)
                if safe_x > tx0 + 1:
                    d.rectangle([tx0 + 1, ry + 8, safe_x, ry + row_h - 8], fill=(82, 92, 112))
                if bx > wx + 1:
                    d.rectangle([wx + 1, ry + 8, bx, ry + row_h - 8], fill=CRIMSON)
            else:
                # Real segmented 386 layout: DOS 420K + EXE 294K + Pool 992K + PERSIAN.BIN 5688K = 7394 KiB (7.22 MiB)
                segs = [
                    (420.0,  (100, 116, 139)),
                    (294.0,  (59, 130, 246)),
                    (992.0,  (234, 88, 12)),
                    (5688.0, EMERALD),
                ]
                cx = tx0 + 1
                for skb, scol in segs:
                    sw = int(tw * ((skb * prog) / 8192.0) * wall_frac)
                    x_end = min(wx - 2, cx + sw)
                    if sw > 0 and x_end > cx:
                        d.rectangle([cx, ry + 8, x_end, ry + row_h - 8], fill=scol)
                        cx += sw

            # Right stat readout + crisp status stamp
            if prog > 0.15:
                d.text((tx1 + 12, cy), mb_txt, font=_font(F_MENLO_BOLD, 21),
                       fill=CRIMSON if is_oom else EMERALD, anchor="lm")
                _draw_tag(d, width - 16, cy, pill_txt,
                          CRIMSON if is_oom else EMERALD,
                          FG if is_oom else BG, size=17, pad_x=8, pad_y=4, anchor="rm")
        return np.array(im)

    # ---- Beat B (0.48..1.00): Real NF4-blk36 Byte Unpack -> 0 FPU OPS ----
    v = (t - 0.48) / 0.52
    d.text((18, 22), "NF4-BLK36 PACKING · 2 WEIGHTS / BYTE · ZERO FPU",
           font=_font(F_DIN_COND, 30), fill=GOLD, anchor="lm")
    _draw_tag(d, width - 16, 22, "4.22 BITS/WT · 0 FPU OPS", GOLD, BG, size=18, anchor="rm")
    d.line([(16, 44), (width - 16, 44)], fill=BORDER, width=1)

    # Left column: 2 packed bytes 0xA4 0x7D
    bx0, by0, bx1, by1 = 16, 56, 250, height - 14
    _draw_panel(d, (bx0, by0, bx1, by1), fill=(11, 14, 20), outline=BORDER_HI)
    d.text(((bx0 + bx1) // 2, by0 + 22), "PERSIAN.BIN BYTES", font=_font(F_MENLO_BOLD, 15), fill=FG3, anchor="mm")
    d.text(((bx0 + bx1) // 2, by0 + 62), "0xA4  0x7D", font=_font(F_MENLO_BOLD, 30), fill=GOLD_BRIGHT, anchor="mm")
    d.text(((bx0 + bx1) // 2, by0 + 104), "1010 0100 · 0111 1101", font=_font(F_MENLO_REG, 15), fill=FG2, anchor="mm")
    d.text(((bx0 + bx1) // 2, by0 + 138), "2 B = 4 WEIGHTS (7.6×)", font=_font(F_MENLO_BOLD, 15), fill=EMERALD, anchor="mm")

    # Middle: 4 nibble -> V3_NF4_Q12[16] cards lighting sequentially!
    active_nib = min(3, int(v * 5.0))
    nx0 = 266
    card_w = 122
    gap = 8
    acc = 0
    for i, nib in enumerate(_NF4_NIBS):
        q12 = V3_NF4_Q12[nib]
        w_eff = (q12 * _NF4_SCALE) >> 6
        prod = (w_eff * _NF4_ACTS[i]) >> 12
        done = i <= active_nib
        is_cur = i == active_nib
        if done:
            acc += prod
        cx0 = nx0 + i * (card_w + gap)
        cx1 = cx0 + card_w
        if q12 == 0:
            col_a = FG3
        elif q12 > 0:
            col_a = EMERALD
        else:
            col_a = CRIMSON
        bg_c = PANEL_ALT if is_cur else (13, 16, 23)
        bd_c = GOLD if is_cur else (col_a if done else BORDER)
        d.rectangle([cx0, by0, cx1, by1], fill=bg_c, outline=bd_c, width=2 if is_cur else 1)
        d.text((cx0 + 8, by0 + 14), f"NIB #{nib:02d}", font=_font(F_MENLO_BOLD, 15), fill=FG3, anchor="lt")
        d.text((cx0 + card_w // 2, by0 + 52), f"{nib:04b}", font=_font(F_MENLO_BOLD, 24),
               fill=GOLD_BRIGHT if is_cur else FG, anchor="mm")
        q_str = "0 (SKIP)" if q12 == 0 else f"{q12 / 4096.0:+.2f}"
        d.text((cx0 + card_w // 2, by0 + 92), q_str, font=_font(F_MENLO_BOLD, 18), fill=col_a, anchor="mm")
        p_str = "SKIP" if q12 == 0 else f"{prod:+d}"
        d.text((cx0 + card_w // 2, by0 + 134), f"IMUL {p_str}", font=_font(F_MENLO_BOLD, 15),
               fill=FG if done else FG3, anchor="mm")

    # Right column: Integer Accumulator -> Q4.11 SiLU LUT
    rx0, rx1 = nx0 + 4 * (card_w + gap) + 8, width - 16
    _draw_panel(d, (rx0, by0, rx1, by1), fill=EMERALD_BG if v > 0.72 else (11, 14, 20),
                outline=EMERALD if v > 0.72 else BORDER_HI)
    d.text(((rx0 + rx1) // 2, by0 + 24), "INT32 MAC ACC", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="mm")
    d.text(((rx0 + rx1) // 2, by0 + 66), f"{acc:+d}", font=_font(F_MENLO_BOLD, 34),
           fill=EMERALD if v > 0.72 else GOLD_BRIGHT, anchor="mm")
    xf = acc / 2048.0
    silu_q11 = int(round((xf / (1.0 + math.exp(-xf))) * 2048.0))
    d.text(((rx0 + rx1) // 2, by0 + 106), f"SiLU LUT → {silu_q11}", font=_font(F_MENLO_BOLD, 17),
           fill=FG if v > 0.72 else FG3, anchor="mm")
    d.text(((rx0 + rx1) // 2, by0 + 138), "100% INTEGER · NO FPU", font=_font(F_MENLO_BOLD, 15),
           fill=EMERALD, anchor="mm")

    return np.array(im)


def render_explainer_386_panel(t_norm: float, width: int = 500, height: int = 860) -> np.ndarray:
    """Vertical half-screen panel variant stacking Beat A (8 MB Wall) + Beat B (NF4-blk36 Unpack)."""
    t = _clamp01(t_norm)
    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=2)
    d.rectangle([0, 0, width - 1, 4], fill=EMERALD)

    # Top half: 8 MB Memory Wall
    d.text((20, 32), "8 MB MS-DOS MEMORY WALL", font=_font(F_DIN_COND, 34), fill=FG, anchor="lm")
    d.text((20, 62), "9.37M-PARAM RECTIFIED FLOW · NO 80387 FPU", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")

    u = _clamp01(t / 0.50)
    tx0, tx1 = 20, width - 20
    tw = tx1 - tx0
    wall_frac = 0.46
    wx = tx0 + int(tw * wall_frac)
    for y in range(88, 360, 8):
        d.line([(wx, y), (wx, min(360, y + 4))], fill=CRIMSON, width=2)
    d.text((wx + 6, 90), "8 MB LIMIT", font=_font(F_MENLO_BOLD, 16), fill=CRIMSON, anchor="lt")

    rows = [
        ("PYTORCH FP32", 38320.0, _ease_out(u / 0.45), "37.4 MB · OOM 4.7×", True),
        ("UNPACKED INT8", 10840.0, _ease_out((u - 0.18) / 0.45), "10.6 MB · OOM 1.3×", True),
        ("386 NF4-BLK36", 7394.0, _ease_out((u - 0.36) / 0.45), "7.22 / 8 MB · FITS", False),
    ]
    for idx, (lbl, kb, prog, stat, is_oom) in enumerate(rows):
        ry = 122 + idx * 80
        d.text((tx0, ry), lbl, font=_font(F_MENLO_BOLD, 18), fill=FG, anchor="lt")
        if prog > 0.15:
            d.text((tx1, ry), stat, font=_font(F_MENLO_BOLD, 18), fill=CRIMSON if is_oom else EMERALD, anchor="rt")
        d.rectangle([tx0, ry + 28, tx1, ry + 62], fill=(10, 12, 17), outline=BORDER, width=1)
        frac = _kb_to_frac(kb * prog, 8192.0, wall_frac)
        bx = tx0 + int(tw * frac)
        if is_oom:
            sx1 = min(bx, wx)
            if sx1 > tx0 + 1:
                d.rectangle([tx0 + 1, ry + 30, sx1, ry + 60], fill=(82, 92, 112))
            if bx > wx + 1:
                d.rectangle([wx + 1, ry + 30, bx, ry + 60], fill=CRIMSON)
        else:
            sx1 = min(wx - 2, bx)
            if sx1 > tx0 + 1:
                d.rectangle([tx0 + 1, ry + 30, sx1, ry + 60], fill=EMERALD)

    # Bottom half: NF4-blk36 Byte Unpack
    d.line([(20, 386), (width - 20, 386)], fill=BORDER_HI, width=1)
    d.text((20, 416), "NF4-BLK36 LIVE UNPACK", font=_font(F_DIN_COND, 34), fill=GOLD, anchor="lm")
    _draw_tag(d, width - 20, 416, "0 FPU OPS", GOLD, BG, size=18, anchor="rm")
    d.text((20, 456), "0xA4 0x7D  →  1010 0100 · 0111 1101", font=_font(F_MENLO_BOLD, 19), fill=GOLD_BRIGHT, anchor="lt")

    v = _clamp01((t - 0.42) / 0.58)
    active_nib = min(3, int(v * 5.0)) if t >= 0.42 else -1
    cw = (width - 52) // 2
    ch = 114
    acc = 0
    for i, nib in enumerate(_NF4_NIBS):
        q12 = V3_NF4_Q12[nib]
        w_eff = (q12 * _NF4_SCALE) >> 6
        prod = (w_eff * _NF4_ACTS[i]) >> 12
        done = i <= active_nib
        is_cur = i == active_nib
        if done:
            acc += prod
        col_i = i % 2
        row_i = i // 2
        cx0 = 20 + col_i * (cw + 12)
        cy0 = 496 + row_i * (ch + 12)
        col_a = FG3 if q12 == 0 else (EMERALD if q12 > 0 else CRIMSON)
        d.rectangle([cx0, cy0, cx0 + cw, cy0 + ch],
                    fill=PANEL_ALT if is_cur else (12, 15, 22),
                    outline=GOLD if is_cur else (col_a if done else BORDER),
                    width=2 if is_cur else 1)
        d.text((cx0 + 12, cy0 + 14), f"NIB #{nib:02d}  ({nib:04b})", font=_font(F_MENLO_BOLD, 17), fill=FG, anchor="lt")
        d.text((cx0 + 12, cy0 + 48), f"LUT {q12 / 4096.0:+.2f}", font=_font(F_MENLO_BOLD, 21), fill=col_a, anchor="lt")
        d.text((cx0 + 12, cy0 + 82), f"IMUL {prod:+d}" if q12 != 0 else "ZERO SKIP",
               font=_font(F_MENLO_BOLD, 17), fill=FG2 if done else FG3, anchor="lt")

    _draw_panel(d, (20, 756, width - 20, height - 20), fill=EMERALD_BG if v > 0.7 else (11, 14, 20),
                outline=EMERALD if v > 0.7 else BORDER_HI)
    d.text((width // 2, 786), f"INT32 ACC = {acc:+d}  →  Q4.11 SiLU LUT",
           font=_font(F_MENLO_BOLD, 20), fill=EMERALD if v > 0.7 else GOLD_BRIGHT, anchor="mm")
    d.text((width // 2, 818), "4.22 BITS/PARAM · PURE 386 INTEGER ALU",
           font=_font(F_MENLO_BOLD, 17), fill=FG2, anchor="mm")
    return np.array(im)


def render_386_wall_panel(t_norm: float, width: int = 520, height: int = 840) -> np.ndarray:
    """Calm Dieter Rams v18 Solo Intel 386 Right-Bay Panel (default 520x840; responsive to 548x900):
    - Top ~60%: Cascading 8 MB Memory Wall (Standard FP32 4.7x over / 8-bit INT8 1.3x over /
      4-bit NF4 Packed 7.22 / 8.00 MB · Fits · 798 KB free = DOS+EXE 0.70 MB + Scratch 0.97 MB + Weights 5.55 MB).
    - Bottom ~36%: 2 quiet, flat Dieter Rams spec rows separated by crisp 1px hairlines (zero neon cards, zero '!').
    """
    t = _clamp01(t_norm)
    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=1)
    d.rectangle([0, 0, width - 1, 2], fill=EMERALD)

    # ---- Top Header ----
    d.text((20, 30), "8 MB Memory Wall", font=_font(F_DIN_COND, 38), fill=FG, anchor="lm")
    _draw_tag(d, width - 18, 30, "MS-DOS RAM", (13, 17, 22), EMERALD, size=15, pad_x=9, pad_y=4, anchor="rm", outline=BORDER_HI)
    d.text((20, 62), "Fitting a 9.4M-parameter model into 8 MB", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    d.line([(18, 82), (width - 18, 82)], fill=BORDER, width=1)

    # ---- Top Half: Taller, Breathing 8 MB Memory Wall Bar Chart ----
    tx0, tx1 = 20, width - 20
    tw = tx1 - tx0
    wall_frac = 0.44
    wx = tx0 + int(tw * wall_frac)

    # Crisp matte-red hairline label (zero screaming filled crimson pill!)
    _draw_tag(d, wx, 94, "8 MB LIMIT", (22, 15, 17), CRIMSON, size=16, pad_x=10, pad_y=4, anchor="mt", outline=CRIMSON)

    extra_h = max(0, height - 840)
    bar_start_y = 140 + extra_h // 8
    bar_step = 106 + extra_h // 9
    track_h = 44

    # Crisp 3-stage cascading animation across t=0.04..0.68
    rows = [
        ("Standard FP32",    38320.0, _ease_out((t - 0.04) / 0.20), "37.4 MB",        "4.7× over",          True,  True),
        ("8-bit INT8",       10840.0, _ease_out((t - 0.24) / 0.20), "10.6 MB",        "1.3× over",          True,  False),
        ("4-bit NF4 Packed",  7394.0, _ease_out((t - 0.44) / 0.24), "7.22 / 8.00 MB", "Fits · 798 KB free", False, False),
    ]

    for idx, (lbl, kb, prog, stat_txt, badge_txt, is_oom, is_wide_oom) in enumerate(rows):
        ry = bar_start_y + idx * bar_step
        ty0 = ry + 28
        ty1 = ty0 + track_h
        mid_ty = (ty0 + ty1) // 2

        d.text((tx0, ry), lbl, font=_font(F_MENLO_BOLD, 18), fill=FG if prog > 0.02 else FG3, anchor="lt")
        if prog > 0.08:
            d.text((tx1, ry), stat_txt, font=_font(F_MENLO_BOLD, 18),
                   fill=CRIMSON if is_oom else EMERALD, anchor="rt")

        settled_fit = (not is_oom) and (prog >= 0.90)
        d.rectangle([tx0, ty0, tx1, ty1], fill=(11, 13, 18),
                    outline=EMERALD if settled_fit else (BORDER_HI if prog > 0.02 else BORDER),
                    width=1)

        if is_oom:
            if prog > 0.0:
                cur_kb = kb * prog
                frac = _kb_to_frac(cur_kb, 8192.0, wall_frac)
                bx = tx0 + int(tw * frac)
                safe_x = min(bx, wx)
                if safe_x > tx0 + 2:
                    d.rectangle([tx0 + 2, ty0 + 2, safe_x, ty1 - 2], fill=(74, 83, 98))
                over_x = min(tx1 - 2, bx)
                if over_x > wx + 1:
                    d.rectangle([wx + 1, ty0 + 2, over_x, ty1 - 2], fill=(176, 72, 70))
                if prog > 0.42:
                    if is_wide_oom:
                        _draw_tag(d, tx1 - 6, mid_ty, badge_txt, (18, 12, 14), FG,
                                  size=15, pad_x=8, pad_y=3, anchor="rm", outline=CRIMSON)
                    else:
                        bx_tag = min(tx1 - 122, max(wx + 10, over_x + 8))
                        _draw_tag(d, bx_tag, mid_ty, badge_txt, (18, 12, 14), FG,
                                  size=15, pad_x=8, pad_y=3, anchor="lm", outline=CRIMSON)
        else:
            # Honest 386 DOS RAM breakdown: DOS+EXE 714 KiB + Scratch 992 KiB + 4-Bit Weights 5688 KiB = 7394 KiB
            if prog > 0.0:
                segs = [
                    (714.0,  (82, 126, 192)),   # DOS + EXE (0.70 MB)
                    (992.0,  (204, 134, 62)),   # Scratch Pool (0.97 MB)
                    (5688.0, EMERALD),          # 4-Bit Weights (5.55 MB)
                ]
                cx = tx0 + 2
                for skb, scol in segs:
                    sw = int(tw * ((skb * prog) / 8192.0) * wall_frac)
                    x_end = min(wx - 2, cx + sw)
                    if sw > 0 and x_end > cx:
                        d.rectangle([cx, ty0 + 2, x_end, ty1 - 2], fill=scol)
                        cx = x_end
            if prog > 0.35:
                _draw_tag(d, wx + 12, mid_ty, badge_txt,
                          EMERALD_BG, EMERALD if settled_fit else FG2,
                          size=15, pad_x=8, pad_y=3, anchor="lm",
                          outline=EMERALD if settled_fit else BORDER_HI)

        d.line([(wx, ty0 - 2), (wx, ty1 + 2)], fill=CRIMSON, width=2)

    # Compact 3-swatch honest breakdown row directly under Bar 3 (dimmed until Bar 3 begins at t >= 0.44)
    leg_y = bar_start_y + 2 * bar_step + 28 + track_h + 22
    bar3_lit = t >= 0.44
    swatches = [
        ("DOS+EXE 0.70 MB", (82, 126, 192)),
        ("SCRATCH 0.97 MB", (204, 134, 62)),
        ("WEIGHTS 5.55 MB", EMERALD),
    ]
    sw_col_w = (width - 40) // 3
    for i, (slbl, scol) in enumerate(swatches):
        sx = 20 + i * sw_col_w
        sq_col = scol if bar3_lit else tuple(int(c * 0.34) for c in scol)
        d.rectangle([sx, leg_y - 5, sx + 10, leg_y + 5], fill=sq_col)
        d.text((sx + 15, leg_y), slbl, font=_font(F_MENLO_BOLD, 13), fill=FG if bar3_lit else FG3, anchor="lm")

    # ---- Bottom Half: 2 Quiet Flat Dieter Rams Spec Rows (zero neon-bordered SaaS boxes!) ----
    div_y = leg_y + 28
    d.line([(18, div_y), (width - 18, div_y)], fill=BORDER_HI, width=1)

    rows_spec = [
        ("WEIGHT COMPRESSION", "4-bit packed · 9.4M params", "32-bit to 4.22-bit · 7.6× denser",              EMERALD, 0.44),
        ("PURE INTEGER MATH",  "No math chip (no 387 FPU)",  "100% integer arithmetic · 8-step 128×128 VGA", GOLD,    0.64),
    ]

    spec_top = div_y + 22
    spec_bot = height - 20
    spec_h = (spec_bot - spec_top) // 2

    for idx, (kicker, headline, subline, accent, t_hi) in enumerate(rows_spec):
        cy0 = spec_top + idx * spec_h
        cy1 = cy0 + spec_h - 10
        lit = t >= t_hi
        if idx > 0:
            d.line([(20, cy0 - 6), (width - 20, cy0 - 6)], fill=BORDER, width=1)
        tick_col = accent if lit else BORDER
        d.rectangle([20, cy0 + 14, 24, cy1 - 12], fill=tick_col)

        d.text((38, cy0 + int((cy1 - cy0) * 0.22)), kicker,
               font=_font(F_MENLO_BOLD, 14), fill=accent if lit else FG3, anchor="lm")
        d.text((38, cy0 + int((cy1 - cy0) * 0.54)), headline,
               font=_font(F_DIN_COND, 38),
               fill=FG if lit else FG3, anchor="lm")
        d.text((38, cy0 + int((cy1 - cy0) * 0.84)), subline,
               font=_font(F_MENLO_BOLD, 15), fill=FG2 if lit else FG3, anchor="lm")

    return np.array(im)


# ==============================================================================
# EXPLAINER 3: SELF-MODIFYING SNES JIT ($70:0130 -> PBR=$70 -> ZERO-VM STEPPER)
# ==============================================================================
@lru_cache(1)
def _load_jit_trace() -> dict:
    z = np.load(DATA_DIR / "jit_trace.npz", allow_pickle=False)
    meta = json.loads(str(z["meta_json"]))
    return {
        "step_frames": z["step_frames"],      # (18, 128, 160, 3)
        "anim_frames": z["anim_frames"],      # (48, 128, 160, 3)
        "regs_after": z["regs_after"],        # (18, 15)
        "regs_changed": z["regs_changed"],    # (18, 15)
        "meta": meta,
    }


# Compact 10-row grouped view of the real 18-step, 43-byte VORTEX program at $70:0130..$70:015B
_JIT_DISPLAY_ROWS = [
    (0,  0,  "$70:0130", "F0 00 1B 1E 5B EF", "GETB ANG",     "LOAD ANGLE"),
    (1,  3,  "$70:0136", "50 50 63",          "SHL1·SHL1·SUB","ROTATE"),
    (4,  4,  "$70:0139", "20 17",             "MOVE R7,R0",   "SAVE A"),
    (5,  7,  "$70:013B", "F0 00 07 1E 5B EF", "GETB RAD+A",   "RADIUS + A"),
    (8,  8,  "$70:0143", "9E 1E 59 3F EF",    "SIN (R14)",    "SINE WAVE"),
    (9,  9,  "$70:0148", "20 18",             "MOVE R8,R0",   "SAVE B"),
    (10, 11, "$70:014A", "F0 00 07 .. 3E 83", "GETB R·MUL#3", "SPIRAL ×3"),
    (12, 14, "$70:0152", "57 53 53",          "ADD R7·R3·R3", "ANIMATE"),
    (15, 16, "$70:0155", "9E 1E 5A 3F EF 58", "COS+ADD R8",   "COS + MIX"),
    (17, 17, "$70:015B", "[87 B EPILOGUE]",   "PLOT + LOOP",  "DRAW PIXEL"),
]


def render_explainer_jit(t_norm: float) -> np.ndarray:
    """Explainer #3 (948x1080 RGB — calm Dieter Rams v18):
    - 0.00..0.34: Model emits 43 raw SuperFX machine-code bytes into Cart SRAM ($70:0130)
    - 0.34..0.48: Clean inline transition: Jump to SRAM ($70:0130) (zero flashing yellow alert banner!)
    - 0.48..0.85: Live step-by-step shader execution + ONE sleek minimal hardware readout
    - 0.85..1.00: Native 20 fps animated VORTEX silicon run.
    """
    t = _clamp01(t_norm)
    jt = _load_jit_trace()
    step_frames = jt["step_frames"]
    anim_frames = jt["anim_frames"]
    n_steps = step_frames.shape[0]

    canvas = _stage_backdrop(STAGE_W, STAGE_H, GOLD).copy()
    im = Image.fromarray(canvas)
    d = ImageDraw.Draw(im)

    # Top headline bar (eliminates triple title repetition across top-left, right panel, and bottom bar!)
    d.text((30, 46), "LLM Generates Raw Machine Code",
           font=_font(F_DIN_COND, 44), fill=FG, anchor="lm")
    if t < 0.34:
        _draw_tag(d, STAGE_W - 30, 46, "1. Writing 43 bytes", PANEL, INDIGO, size=17, pad_x=10, pad_y=5, anchor="rm", outline=INDIGO)
    elif t < 0.48:
        _draw_tag(d, STAGE_W - 30, 46, "Jump to SRAM ($70:0130)", GOLD_BG, GOLD_BRIGHT, size=17, pad_x=10, pad_y=5, anchor="rm", outline=GOLD)
    elif t < 0.85:
        _draw_tag(d, STAGE_W - 30, 46, "2. Executing live", PANEL, GOLD, size=17, pad_x=10, pad_y=5, anchor="rm", outline=GOLD)
    else:
        _draw_tag(d, STAGE_W - 30, 46, "3. Native 20 fps", EMERALD_BG, EMERALD, size=17, pad_x=10, pad_y=5, anchor="rm", outline=EMERALD)
    d.line([(30, 78), (STAGE_W - 30, 78)], fill=BORDER, width=1)

    # Determine active phase variables
    if t < 0.34:
        emit_u = t / 0.34
        emitted_rows = min(len(_JIT_DISPLAY_ROWS), int(emit_u * (len(_JIT_DISPLAY_ROWS) + 0.5)) + 1)
        emitted_bytes = min(43, int(round(emit_u * 43)))
        active_step = -1
        active_row = emitted_rows - 1
    elif t < 0.48:
        emitted_rows = len(_JIT_DISPLAY_ROWS)
        emitted_bytes = 43
        active_step = 0
        active_row = 0
    elif t < 0.85:
        step_u = (t - 0.48) / 0.37
        active_step = min(n_steps - 1, int(step_u * n_steps))
        emitted_rows = len(_JIT_DISPLAY_ROWS)
        emitted_bytes = 43
        active_row = 0
        for ri, (s0, s1, *_rest) in enumerate(_JIT_DISPLAY_ROWS):
            if s0 <= active_step <= s1:
                active_row = ri
                break
    else:
        emitted_rows = len(_JIT_DISPLAY_ROWS)
        emitted_bytes = 43
        active_step = n_steps - 1
        active_row = len(_JIT_DISPLAY_ROWS) - 1

    # ---- LEFT COLUMN (x=30..526): Live 3x Shader Viewport + ONE Sleek Hardware Readout ----
    lx0, ly0 = 30, 98
    vw, vh = 480, 384  # exact 3x of 160x128
    _draw_panel(d, (lx0, ly0, lx0 + vw + 16, ly0 + vh + 56), fill=PANEL,
                outline=GOLD if 0.34 <= t < 0.48 else BORDER_HI,
                accent_top=EMERALD if t >= 0.85 else GOLD)
    d.text((lx0 + 14, ly0 + 24), "LIVE SUPERFX OUTPUT",
           font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    step_lbl = "Writing..." if active_step < 0 else (f"Step {active_step + 1:02d}/{n_steps}" if t < 0.85 else "20 fps")
    d.text((lx0 + vw + 4, ly0 + 24), step_lbl, font=_font(F_MENLO_BOLD, 16),
           fill=EMERALD if t >= 0.85 else GOLD, anchor="rm")

    vx0, vy0 = lx0 + 8, ly0 + 44
    if active_step < 0:
        vp = np.full((vh, vw, 3), (11, 13, 18), dtype=np.uint8)
        vp[::24, :] = (17, 21, 29)
        vp[:, ::24] = (17, 21, 29)
        im.paste(Image.fromarray(vp), (vx0, vy0))
        d = ImageDraw.Draw(im)
        cx_v = vx0 + vw // 2
        d.text((cx_v, vy0 + 108), "148K parameter model", font=_font(F_DIN_COND, 46), fill=FG, anchor="mm")
        d.text((cx_v, vy0 + 158), "Writing SuperFX opcodes to Cart SRAM", font=_font(F_MENLO_BOLD, 17), fill=GOLD, anchor="mm")
        pb0, pb1 = vx0 + 52, vx0 + vw - 52
        pby0, pby1 = vy0 + 204, vy0 + 234
        d.rectangle([pb0, pby0, pb1, pby1], fill=(13, 16, 22), outline=BORDER_HI, width=1)
        pw_fill = int((pb1 - pb0 - 4) * (emitted_bytes / 43.0))
        if pw_fill > 0:
            d.rectangle([pb0 + 2, pby0 + 2, pb0 + 2 + pw_fill, pby1 - 2], fill=GOLD)
        d.text((cx_v, vy0 + 282), f"{emitted_bytes:02d} / 43 bytes",
               font=_font(F_DIN_COND, 40), fill=FG, anchor="mm")
        d.text((cx_v, vy0 + 324), "62 KB neural weights · 128 KB ROM",
               font=_font(F_MENLO_BOLD, 15), fill=FG2, anchor="mm")
    else:
        if t >= 0.85:
            anim_idx = int(((t - 0.85) / 0.15) * 28) % anim_frames.shape[0]
            src_rgb = anim_frames[anim_idx]
        else:
            src_rgb = step_frames[active_step]
        up = src_rgb.repeat(3, 0).repeat(3, 1)
        im.paste(Image.fromarray(up), (vx0, vy0))
        d = ImageDraw.Draw(im)

    # Left bottom (y=574..922): ONE sleek minimal Dieter Rams hardware readout (no redundant SaaS cards!)
    ry0 = 574
    _draw_panel(d, (lx0, ry0, lx0 + vw + 16, 922), fill=PANEL,
                outline=GOLD if 0.34 <= t < 0.48 else BORDER_HI,
                accent_top=EMERALD if t >= 0.85 else GOLD)
    d.text((lx0 + 22, ry0 + 30), "HARDWARE EXECUTION", font=_font(F_MENLO_BOLD, 15), fill=GOLD, anchor="lm")
    d.text((lx0 + 22, ry0 + 74), "43 B native kernel", font=_font(F_DIN_COND, 44), fill=FG, anchor="lm")
    d.line([(lx0 + 22, ry0 + 112), (lx0 + vw - 6, ry0 + 112)], fill=BORDER, width=1)

    spec_rows = [
        ("SRAM TARGET", "$70:0130 / 512 B I-cache",  GOLD if t >= 0.34 else FG2),
        ("EXECUTION",   "Direct to CPU · no interpreter", FG),
        ("SANDBOX",     "Locked registers prevent invalid writes", EMERALD),
    ]
    for idx, (sk, sv, scol) in enumerate(spec_rows):
        sy = ry0 + 132 + idx * 72
        if idx > 0:
            d.line([(lx0 + 22, sy - 14), (lx0 + vw - 6, sy - 14)], fill=BORDER, width=1)
        d.text((lx0 + 22, sy + 6), sk, font=_font(F_MENLO_BOLD, 15), fill=(148, 160, 180), anchor="lm")
        d.text((lx0 + 22, sy + 32), sv, font=_font(F_MENLO_BOLD, 17), fill=scol, anchor="lm")

    # ---- RIGHT COLUMN (x=548..1050): Generated Opcodes (43 bytes) ----
    rx0, rx1 = 548, STAGE_W - 30
    _draw_panel(d, (rx0, ly0, rx1, 922), fill=PANEL,
                outline=GOLD if 0.34 <= t < 0.48 else BORDER_HI,
                accent_top=GOLD)
    d.text((rx0 + 16, ly0 + 26), "Generated Opcodes", font=_font(F_DIN_COND, 32), fill=FG, anchor="lm")
    _draw_tag(d, rx1 - 14, ly0 + 26, f"{emitted_bytes:02d} / 43 B", (13, 16, 22), GOLD,
              size=17, pad_x=9, pad_y=4, anchor="rm", outline=BORDER_HI)
    d.line([(rx0 + 12, ly0 + 52), (rx1 - 12, ly0 + 52)], fill=BORDER, width=1)

    # Column headers (calm inline jump status during 0.34..0.48 instead of loud yellow alert flash!)
    if 0.34 <= t < 0.48:
        d.rectangle([rx0 + 12, ly0 + 56, rx1 - 12, ly0 + 82], fill=GOLD_BG, outline=GOLD, width=1)
        d.text(((rx0 + rx1) // 2, ly0 + 69), "Jumping CPU to $70:0130 · Executing raw opcodes",
               font=_font(F_MENLO_BOLD, 15), fill=GOLD_BRIGHT, anchor="mm")
    else:
        d.text((rx0 + 16, ly0 + 68), "ADDR", font=_font(F_MENLO_BOLD, 14), fill=FG3, anchor="lm")
        d.text((rx0 + 114, ly0 + 68), "RAW HEX OPCODES", font=_font(F_MENLO_BOLD, 14), fill=FG3, anchor="lm")
        d.text((rx1 - 16, ly0 + 68), "MEANING", font=_font(F_MENLO_BOLD, 14), fill=FG2, anchor="rm")

    row_h = 62
    for ri, (s0, s1, addr_s, hex_s, asm_s, note_s) in enumerate(_JIT_DISPLAY_ROWS):
        y_r = ly0 + 88 + ri * (row_h + 6)
        visible = ri < emitted_rows
        is_cur = visible and (ri == active_row)
        is_done = visible and (active_step >= 0 and s1 < active_step)
        is_epi = (ri == len(_JIT_DISPLAY_ROWS) - 1)

        if not visible:
            d.rectangle([rx0 + 12, y_r, rx1 - 12, y_r + row_h], fill=(12, 14, 19), outline=(28, 33, 42), width=1)
            d.text((rx0 + 20, y_r + row_h // 2), f"{addr_s}   .. .. ..",
                   font=_font(F_MENLO_REG, 17), fill=(48, 56, 70), anchor="lm")
            continue

        bg_r = (32, 28, 19) if is_cur else (13, 16, 22)
        bd_r = GOLD if is_cur else (BORDER_HI if (is_done or t >= 0.85) else BORDER)
        d.rectangle([rx0 + 12, y_r, rx1 - 12, y_r + row_h], fill=bg_r, outline=bd_r, width=2 if is_cur else 1)
        if is_cur:
            d.rectangle([rx0 + 12, y_r, rx0 + 18, y_r + row_h], fill=GOLD_BRIGHT)

        d.text((rx0 + 26, y_r + 20), addr_s, font=_font(F_MENLO_BOLD, 17),
               fill=GOLD_BRIGHT if is_cur else FG3, anchor="lm")
        d.text((rx0 + 120, y_r + 20), hex_s, font=_font(F_MENLO_BOLD, 18 if is_cur else 17),
               fill=FG if is_cur else (CYAN if not is_epi else EMERALD), anchor="lm")
        d.text((rx0 + 26, y_r + 45), f"▸ {asm_s}", font=_font(F_MENLO_BOLD, 17 if is_cur else 16),
               fill=GOLD_BRIGHT if is_cur else FG2, anchor="lm")
        note_col = (244, 238, 212) if is_cur else ((210, 232, 242) if (is_done or t >= 0.85) else (188, 198, 214))
        d.text((rx1 - 20, y_r + 45), note_s, font=_font(F_MENLO_BOLD, 17),
               fill=note_col, anchor="rm")

    # Quiet matte footer inside SRAM panel (exact 43 B + 87 B = 130 B cache math — 360px legible DIN Alt 18px!)
    d.text((rx0 + 16, 892), "43 B emitted + 87 B loop = 130 B (fits 512 B cache)",
           font=_font(F_DIN_ALT, 18), fill=(210, 220, 234) if t >= 0.34 else (142, 152, 170), anchor="lm")

    return np.array(im)


# ==============================================================================
# EXPLAINER 4: DREAMCAST VMU LIVE 512-BYTE WRAM X-RAY + TRANSFORMER OOM WALL
# ==============================================================================
_VMU_LCD_BG = np.array([158, 179, 147], dtype=np.uint8)
_VMU_LCD_FG = np.array([24, 38, 28], dtype=np.uint8)

_WRAM_COLORS = {
    "state": ((42, 24, 20), ORANGE),    # h[0..2] 192 B
    "act":   ((19, 32, 54), CYAN),      # x[64]    64 B
    "ffn":   ((17, 40, 41), TEAL),      # SiLU4    48 B
    "topk":  ((41, 33, 18), AMBER),     # Top-12   36 B
    "stack": ((31, 23, 51), PURPLE),    # Stack    32 B
    "ctrl":  ((26, 33, 46), (116, 130, 152)),  # Ctrl 140 B
}


def _classify_wram(bank: int, addr: int) -> tuple[str, bool]:
    if bank == 0:
        if addr >= 0xC0:
            return "state", True
        if 0xA8 <= addr <= 0xB3 or 0x40 <= addr <= 0x57:
            return "topk", (0x4C <= addr <= 0x57)
        if 0x80 <= addr <= 0x9F:
            return "stack", False
        return "ctrl", False
    # Bank 1
    if 0x10 <= addr <= 0x8F:
        return "state", True
    if 0x90 <= addr <= 0xCF:
        return "act", True
    if addr >= 0xD0:
        return "ffn", True
    return "ctrl", False


@lru_cache(1)
def _wram_meta_tables():
    base_rgb = np.zeros((512, 3), dtype=np.float32)
    acc_rgb = np.zeros((512, 3), dtype=np.float32)
    signed_vec = np.zeros(512, dtype=bool)
    for bank in range(2):
        for addr in range(256):
            idx = (bank << 8) | addr
            reg, sv = _classify_wram(bank, addr)
            b, a = _WRAM_COLORS[reg]
            base_rgb[idx] = b
            acc_rgb[idx] = a
            signed_vec[idx] = sv
    return base_rgb, acc_rgb, signed_vec


@lru_cache(1)
def _load_vmu_xray() -> dict:
    z = np.load(DATA_DIR / "vmu_xray.npz", allow_pickle=False)
    return {
        "lcd": z["lcd"],            # (286, 32, 48) uint8 0/1
        "ram": z["ram"],            # (286, 512) uint8
        "act": z["act"],            # (286, 512) uint8
        "sp": z["sp"],              # (286,) uint8
        "gen_step": z["gen_step"],  # (286,) uint8
        "cur_layer": z["cur_layer"],# (286,) uint8
        "phase": z["phase"],        # (286,) uint8 (0=splash, 1=gen, 2=done)
        "btn_a": z["btn_a"],        # (286,) uint8
        "n": z["lcd"].shape[0],
    }


def _vmu_frame_idx(t_norm: float) -> int:
    vx = _load_vmu_xray()
    return min(vx["n"] - 1, int(_clamp01(t_norm) * vx["n"]))


def get_vmu_lcd_frame(t_norm: float) -> np.ndarray:
    """Return real 32x48x3 uint8 olive STN LCD frame synced to vmu_xray.npz."""
    vx = _load_vmu_xray()
    px = vx["lcd"][_vmu_frame_idx(t_norm)]
    return np.where(px[..., None] == 1, _VMU_LCD_FG, _VMU_LCD_BG).astype(np.uint8)


def get_vmu_state(t_norm: float) -> dict:
    """Return synchronized hardware state (btn_a, phase, gen_step, sp, icons) for shells.py."""
    vx = _load_vmu_xray()
    fi = _vmu_frame_idx(t_norm)
    phase = int(vx["phase"][fi])
    icons = ("GAME", "FLSH") if phase == 1 else ("GAME",)
    return {
        "frame_idx": fi,
        "btn_a": bool(vx["btn_a"][fi]),
        "phase": phase,
        "gen_step": int(vx["gen_step"][fi]),
        "sp": int(vx["sp"][fi]),
        "icons": icons,
    }


def _render_wram_bank_grid(ram_256: np.ndarray, act_256: np.ndarray, bank: int,
                           sp_val: int, cell: int = 14, gap: int = 1) -> np.ndarray:
    """Fast NumPy renderer for one 16x16 LC8670 WRAM bank heatmap."""
    base_rgb, acc_rgb, signed_vec = _wram_meta_tables()
    off = bank << 8
    b_rgb = base_rgb[off:off + 256]
    a_rgb = acc_rgb[off:off + 256]
    sv = signed_vec[off:off + 256]

    # Signed int8 magnitude for vector regions, uint8 density for control bytes
    s8 = ram_256.astype(np.int8).astype(np.float32)
    mag_sv = np.clip(np.abs(s8) / 108.0, 0.0, 1.0)
    t_sv = np.clip(0.16 + mag_sv * 0.80, 0.0, 1.0)
    t_ctrl = np.where(ram_256 > 0, 0.34, 0.08).astype(np.float32)
    t_mix = np.where(sv, t_sv, t_ctrl)[:, None]

    col = b_rgb + (a_rgb - b_rgb) * t_mix
    # Blend crisp white-gold write-activity heat while preserving underlying region hues (h/x/FFN)!
    heat = np.clip(act_256.astype(np.float32) / 255.0, 0.0, 1.0)[:, None]
    flash = np.array([255.0, 248.0, 210.0], dtype=np.float32)
    col = col + (flash - col) * (heat * 0.62)
    col_u8 = np.clip(col, 0, 255).astype(np.uint8).reshape(16, 16, 3)

    step = cell + gap
    gsz = 16 * step - gap
    out = np.full((gsz, gsz, 3), (11, 15, 22), dtype=np.uint8)
    for r in range(16):
        y0 = r * step
        for c in range(16):
            x0 = c * step
            out[y0:y0 + cell, x0:x0 + cell] = col_u8[r, c]

    # Outline live hardware Stack Pointer in Bank 0 ($80..$9F)
    if bank == 0 and 0x80 <= sp_val <= 0x9F:
        sr, sc = sp_val >> 4, sp_val & 15
        sx0, sy0 = sc * step, sr * step
        out[sy0:sy0 + 2, sx0:sx0 + cell] = (216, 180, 254)
        out[sy0 + cell - 2:sy0 + cell, sx0:sx0 + cell] = (216, 180, 254)
        out[sy0:sy0 + cell, sx0:sx0 + 2] = (216, 180, 254)
        out[sy0:sy0 + cell, sx0 + cell - 2:sx0 + cell] = (216, 180, 254)
    return out


def render_vmu_xray_panel(t_norm: float, width: int = 544, height: int = 900) -> np.ndarray:
    """Right-half Dreamcast VMU Live 512-Byte WRAM X-Ray + Transformer OOM-at-Tok-2 Wall."""
    t = _clamp01(t_norm)
    vx = _load_vmu_xray()
    fi = _vmu_frame_idx(t)
    ram = vx["ram"][fi]
    act = vx["act"][fi]
    sp = int(vx["sp"][fi])
    gen_step = int(vx["gen_step"][fi])
    phase = int(vx["phase"][fi])

    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=1)
    d.rectangle([0, 0, width - 1, 2], fill=ORANGE)

    # Top header (calm Dieter Rams v19 — distinct from preceding '512 Bytes of RAM' chapter card)
    d.text((18, 30), "Live RAM Map", font=_font(F_DIN_COND, 38), fill=FG, anchor="lm")
    _draw_tag(d, width - 16, 30, "491 / 512 B RAM", (22, 17, 15), ORANGE,
              size=15, pad_x=9, pad_y=4, anchor="rm", outline=ORANGE)
    d.text((18, 62), "106K params · 491 B used · 21 B free",
           font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    d.line([(16, 80), (width - 16, 80)], fill=BORDER, width=1)

    # Side-by-side 16x16 live RAM Bank 0 & Bank 1 grids (each 239x239 at cell=14, gap=1)
    cell = 14 if width >= 520 else 12
    gap = 1
    gsz = 16 * (cell + gap) - gap
    b0_img = _render_wram_bank_grid(ram[:256], act[:256], 0, sp, cell=cell, gap=gap)
    b1_img = _render_wram_bank_grid(ram[256:], act[256:], 1, sp, cell=cell, gap=gap)

    pad_side = (width - (gsz * 2 + 16)) // 2
    gx0 = pad_side
    gx1 = pad_side + gsz + 16
    gy0 = 114

    d.text((gx0, 96), "RAM Bank 0 (256 B)", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    d.text((gx1, 96), "RAM Bank 1 (256 B)", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    d.rectangle([gx0 - 1, gy0 - 1, gx0 + gsz, gy0 + gsz], outline=BORDER_HI, width=1)
    d.rectangle([gx1 - 1, gy0 - 1, gx1 + gsz, gy0 + gsz], outline=BORDER_HI, width=1)
    im.paste(Image.fromarray(b0_img), (gx0, gy0))
    im.paste(Image.fromarray(b1_img), (gx1, gy0))
    d = ImageDraw.Draw(im)

    # Simplified 3-bucket matte legend summing cleanly to 491 B (192 + 112 + 187 = 491 B)
    leg_y = gy0 + gsz + 14
    buckets = [
        ("Model state",   "192 B", ORANGE),
        ("Math scratch",  "112 B", CYAN),
        ("System + text", "187 B", PURPLE),
    ]
    b_gap = 10
    bw_card = (width - 32 - 2 * b_gap) // 3
    bh_card = 54
    for i, (lbl, btxt, col) in enumerate(buckets):
        bx0 = 16 + i * (bw_card + b_gap)
        d.rectangle([bx0, leg_y, bx0 + bw_card, leg_y + bh_card], fill=(13, 16, 21), outline=BORDER, width=1)
        d.rectangle([bx0, leg_y, bx0 + 3, leg_y + bh_card], fill=col)
        d.text((bx0 + 12, leg_y + 17), lbl, font=_font(F_MENLO_BOLD, 14), fill=FG2, anchor="lm")
        d.text((bx0 + 12, leg_y + 39), btxt, font=_font(F_MENLO_BOLD, 18), fill=col, anchor="lm")

    # ---- Bottom Half: 512 B Memory Wall (Transformer exceeds 512 B at token 2) ----
    wall_top = leg_y + bh_card + 16
    d.line([(16, wall_top), (width - 16, wall_top)], fill=BORDER_HI, width=1)

    # Display bytes are ALWAYS exact integer 384 * tok_int while bar glides smoothly via kv_bar.
    if t < 0.27:
        tok_int = 1
        kv_bytes = 384
        kv_bar = 384.0 + _clamp01((t - 0.14) / 0.13) * 126.0
    else:
        tok_f = 2.0 + (_clamp01((t - 0.28) / 0.72) ** 1.25) * 22.0
        tok_int = max(2, min(24, int(round(tok_f))))
        kv_bytes = 384 * tok_int
        kv_bar = 384.0 * tok_f
    is_oom = kv_bytes > 512

    d.text((18, wall_top + 30), "Why not a Transformer?", font=_font(F_DIN_COND, 34), fill=FG, anchor="lm")
    _draw_tag(d, width - 16, wall_top + 30, f"Token {tok_int:02d} / 24",
              (24, 15, 16) if is_oom else PANEL_ALT, CRIMSON if is_oom else FG2,
              size=16, pad_x=9, pad_y=4, anchor="rm", outline=CRIMSON if is_oom else BORDER_HI)

    tx0, tx1 = 18, width - 18
    tw = tx1 - tx0
    wall_frac = 0.36
    wx = tx0 + int(tw * wall_frac)

    def bytes_to_x(b: float) -> int:
        if b <= 512.0:
            return tx0 + int(tw * (b / 512.0) * wall_frac)
        r = math.log2(b / 512.0) / math.log2(9216.0 / 512.0)
        return tx0 + int(tw * (wall_frac + min(1.0, r) * (1.0 - wall_frac)))

    b1y = wall_top + 106
    b2y = b1y + 102

    _draw_tag(d, wx, wall_top + 58, "512 B LIMIT", (22, 15, 16), CRIMSON,
              size=15, pad_x=9, pad_y=3, anchor="mt", outline=CRIMSON)

    # Bar 1: GPT-style AI (Transformer) — exact 384 B/token
    d.text((tx0, b1y), "Transformer (GPT-style)", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lt")
    kv_stat = f"{kv_bytes:,} B · Out of RAM" if is_oom else f"{kv_bytes} B"
    d.text((tx1, b1y), kv_stat, font=_font(F_MENLO_BOLD, 17),
           fill=CRIMSON if is_oom else AMBER, anchor="rt")
    d.rectangle([tx0, b1y + 26, tx1, b1y + 66], fill=(11, 13, 18),
                outline=CRIMSON if is_oom else BORDER, width=1)
    bx_kv = bytes_to_x(kv_bar)
    kv_safe_end = min(bx_kv, wx)
    if kv_safe_end > tx0 + 2:
        d.rectangle([tx0 + 2, b1y + 28, kv_safe_end, b1y + 64], fill=(74, 83, 98))
    if is_oom and min(tx1 - 2, bx_kv) > wx + 1:
        d.rectangle([wx + 1, b1y + 28, min(tx1 - 2, bx_kv), b1y + 64], fill=(176, 72, 70))
        mult = kv_bytes / 512.0
        oom_txt = "Exceeds 512 B at token 2" if tok_int <= 4 else f"{mult:.0f}× 512 B limit"
        _draw_tag(d, min(tx1 - 6, max(wx + 236, bx_kv - 4)), b1y + 46, oom_txt,
                  (18, 12, 14), FG, size=14, pad_x=7, pad_y=3, anchor="rm", outline=CRIMSON)
    d.line([(wx, b1y + 24), (wx, b1y + 68)], fill=CRIMSON, width=2)

    # Bar 2: This AI (MinGRU) — fixed 192 B state, constant RAM
    d.text((tx0, b2y), "MinGRU (fixed state)", font=_font(F_MENLO_BOLD, 16), fill=FG, anchor="lt")
    d.text((tx1, b2y), "192 B state · 491 B total", font=_font(F_MENLO_BOLD, 17), fill=EMERALD, anchor="rt")
    d.rectangle([tx0, b2y + 26, tx1, b2y + 66], fill=(11, 13, 18), outline=EMERALD, width=1)
    x_state = bytes_to_x(192.0)
    x_peak = bytes_to_x(491.0)
    d.rectangle([tx0 + 2, b2y + 28, x_state, b2y + 64], fill=ORANGE)
    d.rectangle([x_state + 1, b2y + 28, min(wx - 2, x_peak), b2y + 64], fill=EMERALD)
    d.line([(wx, b2y + 24), (wx, b2y + 68)], fill=CRIMSON, width=2)
    _draw_tag(d, wx + 12, b2y + 46, "Constant RAM · 21 B free", EMERALD_BG, EMERALD,
              size=15, pad_x=8, pad_y=3, anchor="lm", outline=EMERALD)

    # Calm matte editorial summary card (360px legible DIN Alt 18px, brighter green, zero 'KV cache' jargon!)
    ban_y0 = height - 92
    d.rectangle([18, ban_y0, width - 18, height - 16], fill=(13, 16, 21), outline=BORDER, width=1)
    d.rectangle([18, ban_y0, 22, height - 16], fill=EMERALD if is_oom else GOLD)
    if is_oom:
        d.text((34, ban_y0 + 25), "Transformers grow each token. Out of RAM by token 2.",
               font=_font(F_DIN_ALT, 18), fill=FG, anchor="lm")
        d.text((34, ban_y0 + 53), "MinGRU keeps a fixed 192 B state. Constant RAM.",
               font=_font(F_DIN_ALT, 18), fill=(122, 224, 176), anchor="lm")
    else:
        d.text((34, ban_y0 + 25), "106K-parameter language model.",
               font=_font(F_DIN_ALT, 18), fill=FG, anchor="lm")
        d.text((34, ban_y0 + 53), "Running live in 491 bytes of RAM.",
               font=_font(F_DIN_ALT, 18), fill=GOLD_BRIGHT, anchor="lm")

    return np.array(im)


def render_explainer_vmu(t_norm: float, vmu_shell_fn=None) -> np.ndarray:
    """Full 948x1080 RGB stage: VMU handheld shell left + Live 512-Byte WRAM X-Ray right.
    If `vmu_shell_fn` is provided (e.g., shells.render_vmu_single), delegates left shell rendering to it.
    """
    canvas = _stage_backdrop(STAGE_W, STAGE_H, ORANGE).copy()
    lcd_rgb = get_vmu_lcd_frame(t_norm)
    st = get_vmu_state(t_norm)

    if vmu_shell_fn is not None:
        vmu_shell_fn(
            lcd_rgb,
            cx=254,
            cy=474,
            scale=7,
            variant="smoke",
            btn_a_down=st["btn_a"],
            icons=st["icons"],
            canvas=canvas,
        )
    else:
        # Clean translucent-smoke fallback shell so standalone verification needs no external import
        im = Image.fromarray(canvas)
        d = ImageDraw.Draw(im)
        bx0, by0, bx1, by1 = 56, 48, 456, 898
        d.rounded_rectangle([bx0, by0, bx1, by1], radius=32, fill=(34, 40, 50), outline=(88, 98, 118), width=2)
        d.text(((bx0 + bx1) // 2, by0 + 36), "VISUAL MEMORY · 512 B", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="mm")
        up = lcd_rgb.repeat(7, 0).repeat(7, 1)  # 224 x 336
        lx0, ly0 = (bx0 + bx1 - 336) // 2, by0 + 76
        d.rectangle([lx0 - 12, ly0 - 12, lx0 + 336 + 12, ly0 + 224 + 12], fill=(22, 26, 32), outline=BORDER_HI, width=2)
        im.paste(Image.fromarray(up), (lx0, ly0))
        d = ImageDraw.Draw(im)
        # D-pad + A/B buttons (A highlights orange on press)
        d.rounded_rectangle([144, 520, 178, 636], radius=5, fill=(58, 64, 78))
        d.rounded_rectangle([104, 560, 218, 596], radius=5, fill=(58, 64, 78))
        a_col = ORANGE if st["btn_a"] else (68, 76, 92)
        d.ellipse([334, 514, 398, 578], fill=a_col, outline=FG2, width=2)
        d.text((366, 546), "A", font=_font(F_DIN_ALT, 24), fill=FG, anchor="mm")
        d.ellipse([292, 594, 356, 658], fill=(68, 76, 92), outline=FG2, width=2)
        d.text((324, 626), "B", font=_font(F_DIN_ALT, 24), fill=FG, anchor="mm")
        canvas = np.array(im)

    panel = render_vmu_xray_panel(t_norm, width=548, height=900)
    canvas[24:924, 504:1052] = panel
    return canvas


# ==============================================================================
# EXPLAINER 5 (OPTIONAL MICRO-STRIP): SNES MINI-ARC TEST-TIME COMPUTE
# ==============================================================================
def render_arc_strip(t_norm: float, width: int = 1024, height: int = 176) -> np.ndarray:
    """Compact bottom telemetry strip for bars 14.5-16.0 synced to arc/take1 @ 11.4s (OOD-3OP#03):
    Left: [TRY 1: 54/72 ✗] -> [TRY 2: 38/72 ✗] -> [TRY 3: 72/72 ✓ VERIFIED]
    Right: Test-Time Compute Lift gauge (GREEDY 45.7% -> BEST-OF-12 73.7%, +28.0% on 460 unseen puzzles).
    """
    t = _clamp01(t_norm)
    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=1)
    solved = t >= 0.56
    d.rectangle([0, 0, width - 1, 2], fill=EMERALD if solved else GOLD)

    mid = int(width * 0.50)
    d.line([(mid, 14), (mid, height - 14)], fill=BORDER, width=1)

    # Left: Real OOD-3OP#03 Execution-Verified Search Trace (calm Dieter Rams restraint)
    d.text((18, 28), "Generates & tests candidate programs",
           font=_font(F_DIN_COND, 30), fill=FG, anchor="lm")
    d.text((18, 56), "Executes candidates on SuperFX · exact match",
           font=_font(F_MENLO_BOLD, 15), fill=FG2, anchor="lm")

    tries = [
        ("Try 1", "54/72 ✗", 0.04, False),
        ("Try 2", "38/72 ✗", 0.30, False),
        ("Try 3", "72/72 ✓", 0.56, True),
    ]
    pw = (mid - 48) // 3
    for i, (tn, score, t_on, is_ok) in enumerate(tries):
        px0 = 18 + i * (pw + 10)
        py0, py1 = 74, height - 16
        lit = t >= t_on
        if not lit:
            bg_c, bd_c, tc = (12, 14, 19), BORDER, FG3
        elif is_ok:
            bg_c, bd_c, tc = EMERALD_BG, EMERALD, EMERALD
        else:
            bg_c, bd_c, tc = CRIMSON_BG, CRIMSON, CRIMSON
        d.rectangle([px0, py0, px0 + pw, py1], fill=bg_c, outline=bd_c, width=1)
        d.text((px0 + pw // 2, py0 + 23), tn, font=_font(F_MENLO_BOLD, 17), fill=FG if lit else FG3, anchor="mm")
        d.text((px0 + pw // 2, py0 + 57), score if lit else "Waiting", font=_font(F_MENLO_BOLD, 22), fill=tc, anchor="mm")

    # Right: 460 unseen puzzles — 1st try vs 12 tries
    rx0 = mid + 20
    rx1 = width - 18
    d.text((rx0, 28), "460 unseen puzzles",
           font=_font(F_DIN_COND, 30), fill=FG, anchor="lm")

    # Causal Mini-ARC bar: both 1st try AND 12 tries rest calmly at exact 45.7% while Try 1/Try 2 fail.
    # Right at t=0.56 (pivot=0.770 when Try 3 = 72/72 ✓ verifies), smoothly sweep 45.7% -> 73.7% (+28.0%)!
    p12_prog = _ease_out((t - 0.56) / 0.12) if solved else 0.0
    bar_x0 = rx0 + 114
    bar_x1 = rx1 - 92
    bw = bar_x1 - bar_x0

    # Row 1: 1st try 45.7% (constant baseline!)
    y1 = 68
    d.text((rx0, y1 + 16), "1st try", font=_font(F_MENLO_BOLD, 18), fill=FG2, anchor="lm")
    d.rectangle([bar_x0, y1 + 2, bar_x1, y1 + 30], fill=(11, 13, 18), outline=BORDER, width=1)
    w1 = int(bw * 0.457)
    d.rectangle([bar_x0 + 1, y1 + 4, bar_x0 + w1, y1 + 28], fill=(92, 104, 124))
    d.text((rx1, y1 + 16), "45.7%", font=_font(F_MENLO_BOLD, 21), fill=FG2, anchor="rm")

    # Row 2: 12 tries — rests at 45.7% during failed tries, sweeps cleanly to 73.7% on Try 3 verification!
    y2 = 114
    d.text((rx0, y2 + 16), "12 tries", font=_font(F_MENLO_BOLD, 18), fill=EMERALD if solved else FG2, anchor="lm")
    d.rectangle([bar_x0, y2 + 2, bar_x1, y2 + 30], fill=(11, 13, 18), outline=EMERALD if solved else BORDER, width=1)
    cur_p12 = 45.7 + 28.0 * p12_prog
    w12 = int(bw * (cur_p12 / 100.0))
    d.rectangle([bar_x0 + 1, y2 + 4, bar_x0 + min(w12, w1), y2 + 28], fill=(74, 86, 108))
    if w12 > w1:
        d.rectangle([bar_x0 + w1, y2 + 4, bar_x0 + w12, y2 + 28], fill=EMERALD)
    d.text((rx1, y2 + 16), f"{cur_p12:.1f}%", font=_font(F_MENLO_BOLD, 21), fill=EMERALD if solved else FG2, anchor="rm")

    if cur_p12 >= 73.65:
        _draw_tag(d, rx1, 28, "+28.0%", EMERALD_BG, EMERALD, size=18, pad_x=9, pad_y=4, anchor="rm", outline=EMERALD)

    return np.array(im)


# ==============================================================================
# EXPLAINER 6 (v8): DREAMCAST VMU AUTOREGRESSIVE 8x8 TILE GEN PANEL (466 B RAM)
# ==============================================================================
@lru_cache(1)
def _load_vmu_cat_tiles() -> np.ndarray:
    """Load real 24 x 8 x 8 1-bit Bayer cat tiles extracted from vmu-cats/take1/video.mkv."""
    p = DATA_DIR / "vmu_cat_tiles.npz"
    z = np.load(p, allow_pickle=False)
    return z["tiles"]  # (24, 8, 8) uint8 0/1


def render_vmu_tiles_panel(t_norm: float, width: int = 548, height: int = 900,
                           complete_t: float = 0.66, tiles=None) -> np.ndarray:
    """Right-hand telemetry panel (default 548x900, matching Seg 16 X-Ray grid 1:1) for Pearl White VMU:
    - Live 6x4 Tile Stream Grid (24 real 8x8 Bayer tiles streaming 1:1 from Tile 01 across 0.00..complete_t)
    - Calm Dieter Rams matte styling (no glowing billboard, no em-dash, no '!').
    """
    t = _clamp01(t_norm)
    if tiles is None:
        tiles = _load_vmu_cat_tiles()
    ct = max(0.10, min(0.95, float(complete_t)))

    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=BORDER_HI, width=1)
    complete = t >= ct
    d.rectangle([0, 0, width - 1, 2], fill=EMERALD if complete else AMBER)

    # Top header (calm Dieter Rams v18)
    d.text((18, 30), "Draws one 8×8 tile at a time", font=_font(F_DIN_COND, 34), fill=FG, anchor="lm")
    _draw_tag(d, width - 16, 30, "466 / 512 B RAM", (24, 19, 14), AMBER,
              size=15, pad_x=8, pad_y=4, anchor="rm", outline=AMBER)
    d.text((18, 62), "129K params · 45 KB weights · 46 B free",
           font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    d.line([(16, 80), (width - 16, 80)], fill=BORDER, width=1)

    if complete:
        n_done = 24
        active_idx = -1
    else:
        frac = _clamp01(t / ct)
        n_done = min(23, int(frac * 24.0))
        active_idx = n_done

    d.text((18, 102), "6×4 Tile Stream", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    if complete:
        _draw_tag(d, width - 16, 102, "24 / 24 tiles · Complete", EMERALD_BG, EMERALD,
                  size=15, pad_x=8, pad_y=3, anchor="rm", outline=EMERALD)
    else:
        _draw_tag(d, width - 16, 102, f"Tile {n_done + 1:02d} / 24", (24, 19, 14), AMBER,
                  size=15, pad_x=8, pad_y=3, anchor="rm", outline=AMBER)

    cols, rows = 6, 4
    gap_x, gap_y = 5, 8
    cw = (width - 36 - (cols - 1) * gap_x) // cols
    ch = 88 if height >= 890 else 82
    gx0 = (width - (cols * cw + (cols - 1) * gap_x)) // 2
    gy0 = 124

    t_bg = np.array([154, 188, 152], dtype=np.uint8)
    t_fg = np.array([18, 36, 30], dtype=np.uint8)
    t_bg_done = np.array([162, 196, 164], dtype=np.uint8)
    t_fg_done = np.array([16, 34, 28], dtype=np.uint8)

    sc = min(7, max(4, (cw - 12) // 8))
    bm_sz = 8 * sc

    for idx in range(24):
        r_i, c_i = divmod(idx, cols)
        x0 = gx0 + c_i * (cw + gap_x)
        y0 = gy0 + r_i * (ch + gap_y)
        x1, y1 = x0 + cw, y0 + ch

        if idx < n_done:
            bd = EMERALD if complete else BORDER_HI
            d.rectangle([x0, y0, x1, y1], fill=(14, 20, 22), outline=bd, width=1)
            d.text((x0 + 6, y0 + 11), f"{idx + 1:02d}", font=_font(F_MENLO_BOLD, 12),
                   fill=EMERALD if complete else TEAL, anchor="lm")
            d.text((x1 - 6, y0 + 11), "OK", font=_font(F_MENLO_BOLD, 11),
                   fill=EMERALD if complete else FG3, anchor="rm")
            tbits = tiles[idx]
            pal_bg = t_bg_done if complete else t_bg
            pal_fg = t_fg_done if complete else t_fg
            rgb8 = np.where(tbits[..., None] == 1, pal_fg, pal_bg).astype(np.uint8)
            up = rgb8.repeat(sc, 0).repeat(sc, 1)
            bx = x0 + (cw - bm_sz) // 2
            by = y0 + 23
            im.paste(Image.fromarray(up), (bx, by))
            d = ImageDraw.Draw(im)
        elif idx == active_idx:
            d.rectangle([x0, y0, x1, y1], fill=(32, 24, 15), outline=GOLD, width=1)
            d.text((x0 + 6, y0 + 11), f"{idx + 1:02d}", font=_font(F_MENLO_BOLD, 12), fill=GOLD_BRIGHT, anchor="lm")
            d.text((x1 - 6, y0 + 11), "GEN", font=_font(F_MENLO_BOLD, 11), fill=AMBER, anchor="rm")
            bx = x0 + (cw - bm_sz) // 2
            by = y0 + 23
            d.rectangle([bx, by, bx + bm_sz - 1, by + bm_sz - 1], fill=(20, 17, 13), outline=AMBER, width=1)
            scan_u = ((t / ct) * 24.0) % 1.0
            sy_cur = by + int(scan_u * (bm_sz - 6))
            d.rectangle([bx + 2, sy_cur, bx + bm_sz - 3, sy_cur + 5], fill=GOLD_BRIGHT)
        else:
            d.rectangle([x0, y0, x1, y1], fill=(12, 14, 19), outline=(30, 35, 45), width=1)
            d.text((x0 + 6, y0 + 11), f"{idx + 1:02d}", font=_font(F_MENLO_BOLD, 12), fill=(58, 66, 82), anchor="lm")
            cx_m, cy_m = (x0 + x1) // 2, y0 + 52
            d.line([(cx_m - 6, cy_m), (cx_m + 6, cy_m)], fill=(38, 44, 58), width=1)
            d.line([(cx_m, cy_m - 6), (cx_m, cy_m + 6)], fill=(38, 44, 58), width=1)

    # ---- RAM Budget Section ----
    ram_y = gy0 + rows * (ch + gap_y) + 14
    d.line([(16, ram_y), (width - 16, ram_y)], fill=BORDER_HI, width=1)

    d.text((18, ram_y + 30), "512-Byte RAM Budget", font=_font(F_DIN_COND, 34), fill=FG, anchor="lm")
    _draw_tag(d, width - 16, ram_y + 30, "466 / 512 B · 46 B free", EMERALD_BG, EMERALD,
              size=15, pad_x=8, pad_y=4, anchor="rm", outline=EMERALD)

    tx0, tx1 = 18, width - 18
    tw = tx1 - tx0
    by0, by1 = ram_y + 60, ram_y + 104
    d.rectangle([tx0, by0, tx1, by1], fill=(11, 13, 18), outline=BORDER_HI, width=1)

    ram_segs = [
        ("Model state",    192, ORANGE),
        ("Math scratch",   144, CYAN),
        ("One 8×8 tile",     8, GOLD_BRIGHT),
        ("System + stack", 122, PURPLE),
    ]
    cx = tx0 + 2
    inner_w = tw - 4
    for name, bsz, col in ram_segs:
        sw = max(4, int(round(inner_w * (bsz / 512.0))))
        d.rectangle([cx, by0 + 2, min(tx1 - 2, cx + sw - 1), by1 - 2], fill=col)
        if sw >= 72:
            d.text((cx + sw // 2, (by0 + by1) // 2), f"{bsz} B",
                   font=_font(F_MENLO_BOLD, 15), fill=BG if col in (CYAN, GOLD_BRIGHT) else FG, anchor="mm")
        cx += sw
    if tx1 - cx >= 36:
        d.text(((cx + tx1) // 2, (by0 + by1) // 2), "46 B", font=_font(F_MENLO_BOLD, 13), fill=EMERALD, anchor="mm")

    # 2x2 Quiet Matte Breakdown Cards
    card_y0 = by1 + 16
    card_w = (width - 46) // 2
    card_h = 58 if height >= 890 else 52
    for i, (name, bsz, col) in enumerate(ram_segs):
        ci, ri = i % 2, i // 2
        lx0 = 18 + ci * (card_w + 10)
        ly0 = card_y0 + ri * (card_h + 10)
        d.rectangle([lx0, ly0, lx0 + card_w, ly0 + card_h], fill=(13, 16, 21), outline=BORDER, width=1)
        d.rectangle([lx0, ly0, lx0 + 3, ly0 + card_h], fill=col)
        d.text((lx0 + 14, ly0 + 19), name, font=_font(F_MENLO_BOLD, 15), fill=FG2, anchor="lm")
        d.text((lx0 + 14, ly0 + 41), f"{bsz} bytes", font=_font(F_MENLO_BOLD, 17), fill=col, anchor="lm")
        if bsz == 8:
            d.text((lx0 + card_w - 10, ly0 + 41), "1 tile", font=_font(F_MENLO_BOLD, 13), fill=GOLD, anchor="rm")

    # Calm matte editorial caption (matched 1:1 to Smoke VMU: 360px legible DIN Alternate Bold 18px!)
    ban_y0 = height - 92
    d.rectangle([18, ban_y0, width - 18, height - 16], fill=(13, 16, 21), outline=BORDER, width=1)
    d.rectangle([18, ban_y0, 22, height - 16], fill=EMERALD if complete else GOLD)
    d.text((34, ban_y0 + 25), "No framebuffer.",
           font=_font(F_DIN_ALT, 18), fill=FG, anchor="lm")
    d.text((34, ban_y0 + 53), "Streams 8×8 tiles direct to LCD.",
           font=_font(F_DIN_ALT, 18), fill=(122, 224, 176) if complete else GOLD_BRIGHT, anchor="lm")

    return np.array(im)


# ==============================================================================
# EXPLAINER 7 (v8): DREAMCAST VMU AI SHADER CODEGEN + T1 PIEZO OSCILLOSCOPE
# ==============================================================================
# Exact real bytecode rendered on the Blue VMU LCD during Seg 17 (PLASMA #0001) — plain-English annotations
_VMU_CODE_ROWS = [
    ("+00", "X  SHL2  SHL1",  "scroll X"),
    ("+03", "T  SHL2  SUB",   "animate"),
    ("+06", "SIN  Y  SHL2",   "plasma wave"),
    ("+09", "SHL1  T  SHL2",  "send to speaker"),
]

# 14 authentic stepped LC8670 Timer-1 reload values ($50 -> $CA => 568 Hz -> 1,852 Hz)
_VMU_T1LR_STEPS = [int(round(0x50 + (0xCA - 0x50) * (k / 13.0))) for k in range(14)]


@lru_cache(1)
def _load_bytebeat_wav() -> tuple[int, np.ndarray]:
    """Load real LC8670 Timer-1 piezo Bytebeat stem for fallback oscilloscope rendering."""
    p = DATA_DIR / "vmu_bytebeat_riser.wav"
    with wave.open(str(p), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        n = wf.getnframes()
        raw = np.frombuffer(wf.readframes(n), dtype=np.int16)
    if ch > 1:
        raw = raw.reshape(-1, ch).mean(axis=1)
    return sr, (raw.astype(np.float32) / 32768.0)


def _normalize_audio_chunk(audio_chunk: np.ndarray | None, t_norm: float) -> np.ndarray:
    """Return a clean mono float32 waveform window (~480 samples = 10 ms) for the T1 scope."""
    win = 480
    if audio_chunk is None or (isinstance(audio_chunk, np.ndarray) and audio_chunk.size < 32):
        sr, wav = _load_bytebeat_wav()
        # Seg 17 = 1.0 bar @ 126 BPM = 1.904762 s starting at 0.0 s of vmu_bytebeat_riser.wav
        end_idx = int(round(_clamp01(t_norm) * 1.904762 * sr))
        end_idx = max(win, min(len(wav), end_idx))
        chunk = wav[end_idx - win:end_idx]
    else:
        arr = np.asarray(audio_chunk)
        if arr.ndim == 2:
            arr = arr.mean(axis=1)
        if np.issubdtype(arr.dtype, np.integer):
            arr = arr.astype(np.float32) / 32768.0
        else:
            arr = arr.astype(np.float32)
        chunk = arr[-win:] if len(arr) >= win else arr

    # Tektronix-style rising zero-crossing trigger lock on the first half of the window
    disp_n = min(320, len(chunk))
    if len(chunk) > disp_n + 8:
        search = chunk[:len(chunk) - disp_n]
        zc = np.nonzero((search[:-1] <= 0.0) & (search[1:] > 0.0))[0]
        start = int(zc[0]) if len(zc) > 0 else 0
        return chunk[start:start + disp_n]
    return chunk


def render_vmu_code_panel(t_norm: float, audio_chunk: np.ndarray | None = None,
                          width: int = 548, height: int = 900,
                          live_t0: float = 0.505) -> np.ndarray:
    """Right-hand telemetry panel (default 548x900) for Translucent Blue VMU:
    - `live_t0` controls the exact t_norm phase flip into live 1-bit piezo execution
      (default 0.505 for v10..v17 compatibility; pass live_t0=0.40 for v18's 1.28s compile -> 1.92s solo!).
    - Calm Dieter Rams matte typography + bright 360px-legible plain-English notes + real LC8670 568..1,852 Hz scope.
    """
    t = _clamp01(t_norm)
    lt0 = max(0.15, min(0.85, float(live_t0)))
    lock_t = lt0 * 0.68
    live = t >= lt0
    locked_code = (not live) and (t >= lock_t)

    im = Image.new("RGB", (width, height), PANEL)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width - 1, height - 1], outline=CYAN if live else BORDER_HI, width=1)
    d.rectangle([0, 0, width - 1, 2], fill=CYAN if live else (GOLD if locked_code else INDIGO))

    # Top title + unified Act III RAM pill (486 / 512 B RAM) — explains mechanism instead of echoing bottom bar!
    d.text((18, 30), "Bytecode + 1-Bit Piezo", font=_font(F_DIN_COND, 36), fill=FG, anchor="lm")
    _draw_tag(d, width - 16, 30, "486 / 512 B RAM", (14, 22, 30), CYAN,
              size=15, pad_x=8, pad_y=4, anchor="rm", outline=CYAN)

    # Matte Phase Status Bar (no blinding solid cyan neon block!)
    if live:
        d.rectangle([16, 56, width - 16, 88], fill=(14, 26, 34), outline=CYAN, width=1)
        d.rectangle([16, 56, 20, 88], fill=CYAN)
        d.text((width // 2, 72), "Phase 2 · Live shader & 1-bit piezo",
               font=_font(F_MENLO_BOLD, 16), fill=(214, 244, 255), anchor="mm")
    elif locked_code:
        d.rectangle([16, 56, width - 16, 88], fill=GOLD_BG, outline=GOLD, width=1)
        d.rectangle([16, 56, 20, 88], fill=GOLD)
        d.text((width // 2, 72), "14 bytes ready · Starting speaker",
               font=_font(F_MENLO_BOLD, 16), fill=GOLD_BRIGHT, anchor="mm")
    else:
        d.rectangle([16, 56, width - 16, 88], fill=(19, 19, 32), outline=INDIGO, width=1)
        d.rectangle([16, 56, 20, 88], fill=INDIGO)
        d.text((width // 2, 72), "Phase 1 · Writing 14-byte program",
               font=_font(F_MENLO_BOLD, 16), fill=FG, anchor="mm")

    # ---- TOP HALF: Real 14-Byte AI Program ----
    d.text((18, 110), "Generated bytecode", font=_font(F_MENLO_BOLD, 16), fill=FG2, anchor="lm")
    if live:
        emitted_b = 14
        right_hdr = "14 bytes · Running"
        right_col = CYAN
    elif locked_code:
        emitted_b = 14
        right_hdr = "14 bytes · Ready"
        right_col = GOLD_BRIGHT
    else:
        emitted_b = min(14, max(3, int(round((t / max(0.05, lock_t)) * 14))))
        right_hdr = f"{emitted_b:02d} / 14 bytes"
        right_col = GOLD
    d.text((width - 16, 110), right_hdr, font=_font(F_MENLO_BOLD, 15), fill=right_col, anchor="rm")

    if live:
        emit_rows = 4
        live_u = _clamp01((t - lt0) / max(0.01, 1.0 - lt0))
        active_row = int(live_u * 16.0) % 4
    elif locked_code:
        emit_rows = 4
        active_row = 3
    else:
        emit_rows = min(4, int((t / max(0.05, lock_t)) * 4.0) + 1)
        active_row = emit_rows - 1

    row_h = 60 if height >= 890 else 56
    ry_start = 130
    for ri, (off_s, code_s, note_s) in enumerate(_VMU_CODE_ROWS):
        y0 = ry_start + ri * (row_h + 9)
        y1 = y0 + row_h
        vis = ri < emit_rows
        is_cur = vis and (ri == active_row)

        if not vis:
            d.rectangle([18, y0, width - 18, y1], fill=(12, 14, 19), outline=(28, 33, 44), width=1)
            d.text((28, (y0 + y1) // 2), f"{off_s}   .. .. ..", font=_font(F_MENLO_REG, 18), fill=(48, 56, 72), anchor="lm")
            continue

        if live:
            bg_r = (16, 28, 38) if is_cur else (13, 17, 23)
            bd_r = CYAN if is_cur else BORDER_HI
            bar_c = CYAN if is_cur else TEAL
        elif locked_code:
            bg_r = (24, 21, 16)
            bd_r = GOLD
            bar_c = GOLD
        else:
            bg_r = GOLD_BG if is_cur else (13, 17, 23)
            bd_r = GOLD if is_cur else BORDER_HI
            bar_c = GOLD if is_cur else INDIGO

        d.rectangle([18, y0, width - 18, y1], fill=bg_r, outline=bd_r, width=1)
        d.rectangle([18, y0, 22, y1], fill=bar_c)
        d.text((32, (y0 + y1) // 2), off_s, font=_font(F_MENLO_BOLD, 16), fill=FG3, anchor="lm")
        d.text((76, (y0 + y1) // 2), code_s, font=_font(F_MENLO_BOLD, 20),
               fill=FG if is_cur else (CYAN if live else GOLD_BRIGHT), anchor="lm")
        note_col = (218, 242, 252) if live else (228, 234, 244)
        d.text((width - 26, (y0 + y1) // 2), note_s, font=_font(F_MENLO_BOLD, 18),
               fill=note_col, anchor="rm")

    # Clean matte summary line
    sy_spec = ry_start + 4 * (row_h + 9) + 4
    d.rectangle([18, sy_spec, width - 18, sy_spec + 36], fill=(13, 16, 21), outline=BORDER, width=1)
    d.text((width // 2, sy_spec + 18), "One 14-byte program drives both screen and speaker",
           font=_font(F_MENLO_BOLD, 15), fill=FG2, anchor="mm")

    # ---- BOTTOM HALF: Live 1-Bit Piezo Oscilloscope ----
    sc_top = sy_spec + 48
    d.line([(16, sc_top), (width - 16, sc_top)], fill=BORDER_HI, width=1)

    d.text((18, sc_top + 28), "Live 1-bit piezo audio", font=_font(F_DIN_COND, 34), fill=FG, anchor="lm")

    led_cx = width - 98 if live else width - 110
    led_cy = sc_top + 28
    if live:
        d.ellipse([led_cx - 5, led_cy - 5, led_cx + 5, led_cy + 5], fill=EMERALD)
        d.text((led_cx + 12, led_cy), "Active", font=_font(F_MENLO_BOLD, 15), fill=EMERALD, anchor="lm")
    else:
        d.ellipse([led_cx - 5, led_cy - 5, led_cx + 5, led_cy + 5], fill=(64, 72, 88))
        d.text((led_cx + 12, led_cy), "Standby", font=_font(F_MENLO_BOLD, 15), fill=FG3, anchor="lm")

    ox0, oy0, ox1, oy1 = 18, sc_top + 54, width - 18, height - 134
    ow, oh = ox1 - ox0, oy1 - oy0
    d.rectangle([ox0, oy0, ox1, oy1], fill=(10, 12, 17), outline=CYAN if live else BORDER_HI, width=1)

    mid_y = (oy0 + oy1) // 2
    for gx in range(ox0 + ow // 8, ox1, ow // 8):
        d.line([(gx, oy0 + 1), (gx, oy1 - 1)], fill=(18, 23, 32), width=1)
    for gy in (oy0 + oh // 4, mid_y, oy0 + (3 * oh) // 4):
        d.line([(ox0 + 1, gy), (ox1 - 1, gy)], fill=(22, 29, 40) if gy == mid_y else (16, 20, 28), width=1)

    if live:
        live_u = _clamp01((t - lt0) / max(0.01, 1.0 - lt0))
        fallback_t = 0.52 + live_u * 0.44
        wave_sig = _normalize_audio_chunk(audio_chunk, fallback_t)
        peak = float(np.max(np.abs(wave_sig))) if len(wave_sig) >= 2 else 0.0
        # Safety belt: never paint a flat cyan pre-frame if caller slice lands 1ms before burst start
        if peak < 0.04:
            wave_sig = _normalize_audio_chunk(None, fallback_t)
            peak = float(np.max(np.abs(wave_sig))) if len(wave_sig) >= 2 else 0.0
        n_pts = len(wave_sig)
        if n_pts >= 2:
            # Recover authentic binary 1-bit HIGH/LOW pin state via Schmitt hysteresis on real LC8670 audio!
            hi_th = 0.05 * peak
            lo_th = -0.05 * peak
            state = 1 if wave_sig[0] >= 0.0 else -1
            bits = np.empty(n_pts, dtype=np.int8)
            for k in range(n_pts):
                v_s = float(wave_sig[k])
                if state < 0 and v_s > hi_th:
                    state = 1
                elif state > 0 and v_s < lo_th:
                    state = -1
                bits[k] = state

            # Draw crisp orthogonal 90-degree 1-bit digital square/pulse transitions (no smooth analog sine!)
            y_hi = float(oy0 + int(oh * 0.22))
            y_lo = float(oy0 + int(oh * 0.78))
            xs = np.linspace(ox0 + 26, ox1 - 8, n_pts)
            pts: list[tuple[float, float]] = [(float(xs[0]), y_hi if bits[0] > 0 else y_lo)]
            for k in range(1, n_pts):
                yk = y_hi if bits[k] > 0 else y_lo
                if bits[k] != bits[k - 1]:
                    pts.append((float(xs[k]), pts[-1][1]))
                pts.append((float(xs[k]), yk))
            d.line(pts, fill=(32, 98, 132), width=4)
            d.line(pts, fill=CYAN, width=2)
            # Subtle logic-level 1 / 0 markers on left rail (duplicate '1-bit piezo audio' inner tag removed!)
            d.text((ox0 + 13, int(y_hi)), "1", font=_font(F_MENLO_BOLD, 12), fill=FG3, anchor="mm")
            d.text((ox0 + 13, int(y_lo)), "0", font=_font(F_MENLO_BOLD, 12), fill=FG3, anchor="mm")
    else:
        for gx in range(ox0 + 8, ox1 - 8, 12):
            d.line([(gx, mid_y), (min(ox1 - 8, gx + 6), mid_y)], fill=(46, 54, 70), width=1)
        n_pips = min(14, emitted_b)
        for pi in range(n_pips):
            px = ox0 + 28 + int((pi / 14.0) * (ow - 56))
            ph = 16 if (pi == n_pips - 1 and not locked_code) else 9
            pcol = GOLD if (pi == n_pips - 1 and not locked_code) else (68, 78, 102)
            d.line([(px, mid_y - ph), (px, mid_y + ph)], fill=pcol, width=2)
        badge_txt = "Armed · speaker next" if locked_code else "Standby · writing code"
        _draw_tag(d, ox0 + 10, oy0 + 10, badge_txt, (15, 17, 24), GOLD if locked_code else FG2,
                  size=14, pad_x=8, pad_y=3, anchor="lt", outline=BORDER)

    # ---- Bottom Telemetry Cards: Matte Hardware Pitch & 1-Bit Output ----
    cy0 = oy1 + 14
    cy1 = height - 16
    half_w = (width - 46) // 2

    if live:
        step_u = _clamp01((t - lt0) / max(0.01, 1.0 - lt0))
        step_i = min(13, int(step_u * 14.0))
        t1lr = _VMU_T1LR_STEPS[step_i]
        hz = int(round(100000.0 / max(8, 256 - t1lr)))
        freq_str = f"{hz:,} Hz"
        hw_str = "1-bit"
        step_str = "568–1,852 Hz sweep"
        hw_sub = "Same code drives audio"
    else:
        freq_str = "--- Hz"
        hw_str = "Standby"
        step_str = "Standby · writing code" if not locked_code else "Armed · speaker next"
        hw_sub = "Waiting for 14-byte code"

    _draw_panel(d, (18, cy0, 18 + half_w, cy1),
                fill=(13, 18, 24) if live else (12, 14, 19),
                outline=BORDER_HI if live else BORDER)
    d.text((30, cy0 + 18), "PIEZO PITCH", font=_font(F_MENLO_BOLD, 14), fill=CYAN if live else FG3, anchor="lm")
    d.text((30, cy0 + 56), freq_str, font=_font(F_DIN_COND, 44), fill=FG if live else FG3, anchor="lm")
    d.text((30, cy1 - 14), step_str, font=_font(F_MENLO_BOLD, 14), fill=FG2, anchor="lm")

    rx0 = 18 + half_w + 10
    _draw_panel(d, (rx0, cy0, width - 18, cy1),
                fill=(13, 18, 24) if live else (12, 14, 19),
                outline=BORDER_HI if live else BORDER)
    d.text((rx0 + 12, cy0 + 18), "AUDIO OUTPUT", font=_font(F_MENLO_BOLD, 14), fill=EMERALD if live else FG3, anchor="lm")
    d.text((rx0 + 12, cy0 + 56), hw_str, font=_font(F_DIN_COND, 44), fill=EMERALD if live else FG3, anchor="lm")
    d.text((rx0 + 12, cy1 - 14), hw_sub, font=_font(F_MENLO_BOLD, 14), fill=FG2, anchor="lm")

    return np.array(im)


if __name__ == "__main__":
    import time

    # Benchmark & write a dense visual verification contact sheet to scratch
    out_sheet = (ROOT / "critique/explainer_check.png")
    t0 = time.perf_counter()
    f_3dgs_a = render_explainer_3dgs(0.35)
    f_3dgs_b = render_explainer_3dgs(0.85)
    f_jit_a = render_explainer_jit(0.24)
    f_jit_b = render_explainer_jit(0.70)
    f_vmu_a = render_explainer_vmu(0.55)
    f_vmu_b = render_explainer_vmu(0.92)
    f_386_a = render_explainer_386_strip(0.36)
    f_386_b = render_explainer_386_strip(0.84)
    f_arc_a = render_arc_strip(0.40)
    f_arc_b = render_arc_strip(0.85)
    dt = (time.perf_counter() - t0) * 1000
    print(f"Rendered 10 verification frames in {dt:.1f} ms ({dt/10:.1f} ms/frame avg)")

    # Assemble clean verification sheet (2x3 full stages @ 540x474 + strips below)
    sw, sh = 540, 474
    sheet = Image.new("RGB", (sw * 2 + 24, sh * 3 + 240 + 190 + 48), (8, 10, 14))
    stages = [f_3dgs_a, f_3dgs_b, f_jit_a, f_jit_b, f_vmu_a, f_vmu_b]
    for i, arr in enumerate(stages):
        r, c = divmod(i, 2)
        thumb = Image.fromarray(arr).resize((sw, sh), Image.LANCZOS)
        sheet.paste(thumb, (8 + c * (sw + 8), 8 + r * (sh + 8)))

    y_st = 8 + 3 * (sh + 8)
    for idx, st_arr in enumerate([f_386_a, f_386_b]):
        t_im = Image.fromarray(st_arr).resize((sw, int(st_arr.shape[0] * sw / st_arr.shape[1])), Image.LANCZOS)
        sheet.paste(t_im, (8 + idx * (sw + 8), y_st))
    y_arc = y_st + 135
    for idx, ar_arr in enumerate([f_arc_a, f_arc_b]):
        t_im = Image.fromarray(ar_arr).resize((sw, int(ar_arr.shape[0] * sw / ar_arr.shape[1])), Image.LANCZOS)
        sheet.paste(t_im, (8 + idx * (sw + 8), y_arc))

    sheet.save(out_sheet)
    print("Wrote verification sheet:", out_sheet)
