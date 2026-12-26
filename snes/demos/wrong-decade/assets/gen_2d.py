#!/usr/bin/env python3
"""WRONG DECADE — 2D cracktro art generator (ASSET_ABI.md §0, §3 and the 2D line tables of §4).

Run (never bare python):
    uv run --with numpy --with pillow snes/demos/wrong-decade/assets/gen_2d.py

Writes into assets/out/:
    logo_tiles.bin logo_map.bin logo_pal.bin
    bg2_{stars,grid,blueprint}.bin  bg2_*_map.bin  bg2_*_pal.bin  bg2_blueprint_pal_dim.bin
    oam_odometer.bin oam_font16.bin font16_charmap.json oam_font8.bin font8_charmap.json
    oam_sparks.bin oam_band3.bin oam_band3_layout.json obj_pal.bin
    hdma_logo_copper.bin hdma_scroller_grad.bin hdma_trench_vofs.bin trench_skew_q88.bin
and QC contact sheets into _local/wrong-decade/renders/2d_*.png. Every QC image is decoded back
from the .bin files (round-trip check of the 4bpp/tilemap/BGR555 encoders).

Conventions:
  * 4bpp planar tiles (32 B), tilemap entry = tile(10) | pal<<10 | prio<<13 | hflip<<14 | vflip<<15.
  * 64x32 BG2 maps are written in SNES VRAM order (left 32x32 screen, then right 32x32 screen)
    so they can be DMA'd straight to $B000 with BG2SC size = 64x32.
  * Colors are BGR555 little-endian.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
REPO = HERE.parents[3]
RENDERS = REPO / "_local" / "wrong-decade" / "renders"

# =====================================================================================
# Palette (storyboard §2.2): COPPER & CHROME + semantic MINT (NO magenta/purple/pink/cyan)
# =====================================================================================
INK = ["#06070F", "#10152E"]
CHROME = ["#1B2140", "#2D3866", "#4A5A8C", "#7385B3", "#A3B3D6", "#D2DCF0", "#F4F8FF"]
COPPER = ["#3A1206", "#7A2A0A", "#C2470F", "#FF6A13", "#FF9A3C", "#FFC56E", "#FFE9B0"]
MINT = ["#0B3B33", "#138A6E", "#2FD6A3", "#8CFFD9"]
WHITE = "#FFFFFF"


def rgb(c):
    if isinstance(c, str):
        h = c.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return tuple(c)


def to555(c) -> int:
    r, g, b = (min(31, max(0, int(round(v * 31 / 255)))) for v in rgb(c))
    return (b << 10) | (g << 5) | r


def from555(v: int):
    r, g, b = v & 31, (v >> 5) & 31, (v >> 10) & 31
    return tuple((x << 3) | (x >> 2) for x in (r, g, b))


def ramp_at(ramp, u: float):
    cols = [rgb(h) for h in ramp]
    u = max(0.0, min(len(cols) - 1.0, u))
    i = min(len(cols) - 2, int(u))
    f = u - i
    return tuple(cols[i][k] * (1 - f) + cols[i + 1][k] * f for k in range(3))


def mix(a, b, f):
    a, b = rgb(a), rgb(b)
    return tuple(a[k] * (1 - f) + b[k] * f for k in range(3))


def pal_bin(entries) -> bytes:
    assert len(entries) in (16, 64)
    return b"".join(struct.pack("<H", to555(c)) for c in entries)


def pal_from_bin(data: bytes):
    return [from555(v) for v in struct.unpack(f"<{len(data)//2}H", data)]


# =====================================================================================
# SNES 4bpp tiles / tilemaps
# =====================================================================================
def enc4(t) -> bytes:
    t = np.asarray(t, dtype=np.uint8)
    assert t.shape == (8, 8) and t.max() < 16
    out = bytearray(32)
    for y in range(8):
        b = [0, 0, 0, 0]
        for x in range(8):
            c = int(t[y, x])
            for p in range(4):
                if (c >> p) & 1:
                    b[p] |= 0x80 >> x
        out[2 * y], out[2 * y + 1], out[16 + 2 * y], out[17 + 2 * y] = b
    return bytes(out)


def dec4(b: bytes) -> np.ndarray:
    t = np.zeros((8, 8), np.uint8)
    for y in range(8):
        for x in range(8):
            m = 0x80 >> x
            t[y, x] = ((b[2 * y] & m) > 0) | (((b[2 * y + 1] & m) > 0) << 1) | \
                      (((b[16 + 2 * y] & m) > 0) << 2) | (((b[17 + 2 * y] & m) > 0) << 3)
    return t


def dec_tiles(data: bytes):
    assert len(data) % 32 == 0
    return [dec4(data[i:i + 32]) for i in range(0, len(data), 32)]


def sheet_to_tiles(img: np.ndarray) -> bytes:
    """Row-major 8x8 tiles of an indexed sheet (OBJ char layout, no dedupe)."""
    H, W = img.shape
    return b"".join(enc4(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8])
                    for ty in range(H // 8) for tx in range(W // 8))


def tiles_to_sheet(data: bytes, cols: int = 16) -> np.ndarray:
    ts = dec_tiles(data)
    rows = (len(ts) + cols - 1) // cols
    img = np.zeros((rows * 8, cols * 8), np.uint8)
    for i, t in enumerate(ts):
        img[(i // cols) * 8:(i // cols) * 8 + 8, (i % cols) * 8:(i % cols) * 8 + 8] = t
    return img


class TileSet:
    def __init__(self, flips: bool = True):
        z = np.zeros((8, 8), np.uint8)
        self.tiles = [z]
        self.index = {z.tobytes(): 0}
        self.flips = flips

    def add(self, t):
        t = np.ascontiguousarray(t, dtype=np.uint8)
        variants = [(0, 0, t)]
        if self.flips:
            variants += [(1, 0, t[:, ::-1]), (0, 1, t[::-1, :]), (1, 1, t[::-1, ::-1])]
        for hf, vf, v in variants:
            k = np.ascontiguousarray(v).tobytes()
            if k in self.index:
                return self.index[k], hf, vf
        self.index[t.tobytes()] = len(self.tiles)
        self.tiles.append(t.copy())
        return len(self.tiles) - 1, 0, 0

    def map_image(self, img, base: int, pal: int, prio: int = 0):
        H, W = img.shape
        ents = []
        for ty in range(H // 8):
            for tx in range(W // 8):
                tid, hf, vf = self.add(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8])
                ents.append(((base + tid) & 0x3FF) | (pal << 10) | (prio << 13) | (hf << 14) | (vf << 15))
        return ents

    def data(self) -> bytes:
        return b"".join(enc4(t) for t in self.tiles)


def map_bin_rowmajor(ents) -> bytes:
    return struct.pack(f"<{len(ents)}H", *ents)


def map_bin_64x32(ents) -> bytes:
    """Row-major 64x32 entries -> SNES VRAM order (screen 0 = cols 0..31, screen 1 = cols 32..63)."""
    assert len(ents) == 64 * 32
    out = []
    for scr in range(2):
        for r in range(32):
            out += ents[r * 64 + scr * 32: r * 64 + scr * 32 + 32]
    return struct.pack("<2048H", *out)


def unmap_64x32(data: bytes):
    e = struct.unpack("<2048H", data)
    rows = []
    for r in range(32):
        rows += list(e[r * 32:r * 32 + 32]) + list(e[1024 + r * 32:1024 + r * 32 + 32])
    return rows


def render_map(ents, tiles, base: int, cols: int, rows: int):
    idx = np.zeros((rows * 8, cols * 8), np.uint8)
    pal = np.zeros_like(idx)
    for i, e in enumerate(ents):
        r, c = divmod(i, cols)
        t = tiles[(e & 0x3FF) - base]
        if (e >> 14) & 1:
            t = t[:, ::-1]
        if (e >> 15) & 1:
            t = t[::-1, :]
        idx[r * 8:r * 8 + 8, c * 8:c * 8 + 8] = t
        pal[r * 8:r * 8 + 8, c * 8:c * 8 + 8] = (e >> 10) & 7
    return idx, pal


# =====================================================================================
# Mask helpers
# =====================================================================================
def shift(m, dy, dx):
    H, W = m.shape
    out = np.zeros_like(m)
    ys = slice(max(0, dy), H + min(0, dy))
    yd = slice(max(0, -dy), H + min(0, -dy))
    xs = slice(max(0, dx), W + min(0, dx))
    xd = slice(max(0, -dx), W + min(0, -dx))
    out[ys, xs] = m[yd, xd]
    return out


def dil8(m):
    o = m.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            o |= shift(m, dy, dx)
    return o


def dil4(m):
    return m | shift(m, 1, 0) | shift(m, -1, 0) | shift(m, 0, 1) | shift(m, 0, -1)


# =====================================================================================
# Cell-grid letterforms: '#' full cell, '/' and '\' half cells (filled half auto-resolved
# toward the side with more solid neighbours), plus optional extra polygons in cell units.
# =====================================================================================
def parse_cells(rows):
    H = len(rows)
    W = max(len(r) for r in rows)
    g = [r.ljust(W, ".") for r in rows]

    def full(r, c):
        return 0 <= r < H and 0 <= c < W and g[r][c] == "#"

    polys = []
    for r in range(H):
        for c in range(W):
            ch = g[r][c]
            if ch == "#":
                polys.append([(c, r), (c + 1, r), (c + 1, r + 1), (c, r + 1)])
            elif ch == "/":
                tl = full(r, c - 1) + full(r - 1, c)
                br = full(r, c + 1) + full(r + 1, c)
                assert tl != br, f"ambiguous '/' at {r},{c} in {rows}"
                polys.append([(c, r), (c + 1, r), (c, r + 1)] if tl > br else [(c + 1, r), (c + 1, r + 1), (c, r + 1)])
            elif ch == "\\":
                tr = full(r, c + 1) + full(r - 1, c)
                bl = full(r, c - 1) + full(r + 1, c)
                assert tr != bl, f"ambiguous '\\' at {r},{c} in {rows}"
                polys.append([(c, r), (c + 1, r), (c + 1, r + 1)] if tr > bl else [(c, r), (c + 1, r + 1), (c, r + 1)])
    return W, H, polys


def R(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def raster_text(text, glyphs, cw, ch, shear, gap, space_w, canvas_w, canvas_h, top, x0=None, ss=8,
                right_pad=0.0):
    """Rasterise cell glyphs with italic shear. Returns (face mask, per-letter info)."""
    items = []
    x = 0.0
    for c in text:
        if c == " ":
            x += space_w
            continue
        W, H, polys, extra = glyphs[c]
        items.append((c, x, W, H, polys, extra))
        x += W * cw + gap
    width = x - gap
    Hc = items[0][3]
    total = width + shear * Hc * ch + right_pad
    if x0 is None:
        x0 = (canvas_w - total) / 2.0
    im = Image.new("L", (canvas_w * ss, canvas_h * ss), 0)
    d = ImageDraw.Draw(im)
    info = []
    for c, ox, W, H, polys, extra in items:
        def tf(px, py, ox=ox, H=H):
            X = x0 + ox + px * cw + (H - py) * ch * shear
            Y = top + py * ch
            return (X * ss, Y * ss)

        for p in polys:
            d.polygon([tf(a, b) for a, b in p], fill=255)
        for sign, p in extra:
            d.polygon([tf(a, b) for a, b in p], fill=255 if sign > 0 else 0)
        info.append(dict(ch=c, tf=tf, W=W, H=H))
    a = np.asarray(im, np.float32).reshape(canvas_h, ss, canvas_w, ss).mean(axis=(1, 3)) / 255.0
    return a >= 0.5, info, x0, total


def glyph(rows, extra=()):
    W, H, polys = parse_cells(rows)
    return (W, H, polys, list(extra))


def poly_glyph(W, H, extra):
    return (W, H, [], list(extra))


# ---- logo letterforms: 10 rows tall, hand-crafted chunky italic Amiga/SNES chrome ----
LOGO_GLYPHS = {
    "W": glyph([
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "\\#######/",
        ".\\##.##/.",
    ], [(+1, [(3.5, 2.8), (5.5, 2.8), (5.7, 9.0), (3.3, 9.0)]),
        (-1, [(4.1, 9.1), (4.9, 9.1), (4.5, 10.1)])]),
    "R": glyph([
        "#####\\",
        "######",
        "##.\\##",
        "##..##",
        "######",
        "#####/",
        "##....",
        "##....",
        "##....",
        "##....",
    ], [(+1, [(2.4, 5.2), (4.4, 5.2), (6.0, 10.0), (3.9, 10.0)])]),
    "O": glyph([
        "./##\\.",
        "/####\\",
        "##/\\##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##\\/##",
        "\\####/",
        ".\\##/.",
    ]),
    "N": glyph([
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
    ], [(+1, [(0.0, 0.0), (2.0, 0.0), (6.0, 10.0), (4.0, 10.0)])]),
    "G": glyph([
        "./###\\",
        "/#####",
        "##/...",
        "##....",
        "##....",
        "##.###",
        "##..##",
        "##\\/##",
        "\\####/",
        ".\\##/.",
    ]),
    "D": glyph([
        "####\\.",
        "#####\\",
        "##.\\##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##./##",
        "#####/",
        "####/.",
    ]),
    "E": glyph([
        "#####",
        "#####",
        "##...",
        "##...",
        "####.",
        "####.",
        "##...",
        "##...",
        "#####",
        "#####",
    ]),
    "C": glyph([
        "./###\\",
        "/#####",
        "##/...",
        "##....",
        "##....",
        "##....",
        "##....",
        "##\\...",
        "\\#####",
        ".\\###/",
    ]),
    # Sleek tapered angular A (distinct silhouette from O and D!)
    "A": poly_glyph(6.4, 10, [
        (+1, [(1.9, 0.0), (4.5, 0.0), (6.4, 10.0), (4.3, 10.0), (3.9, 7.6), (2.5, 7.6), (2.1, 10.0), (0.0, 10.0)]),
        (-1, [(2.9, 2.2), (3.5, 2.2), (3.9, 5.6), (2.5, 5.6)]),
    ]),
}

# ---- odometer digits (32x32 chrome numerals, same design language) ----
DIGIT_GLYPHS = {
    "0": glyph([
        "./##\\.",
        "/####\\",
        "##/\\##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##\\/##",
        "\\####/",
        ".\\##/.",
    ]),
    "1": glyph([
        "..##..",
        "./##..",
        "/###..",
        "..##..",
        "..##..",
        "..##..",
        "..##..",
        "..##..",
        "######",
        "######",
    ]),
    "2": glyph([
        "./##\\.",
        "/####\\",
        "##..##",
        "....##",
        "......",
        "......",
        "......",
        "......",
        "######",
        "######",
    ], [(+1, [(4.0, 2.9), (6.0, 2.9), (6.0, 4.1), (2.2, 8.3), (0.0, 8.3), (0.0, 7.4)])]),
    "3": glyph([
        "./##\\.",
        "/####\\",
        "##..##",
        "....##",
        "..###/",
        "..###\\",
        "....##",
        "##..##",
        "\\####/",
        ".\\##/.",
    ]),
    "4": glyph([
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "######",
        "######",
        "....##",
        "....##",
        "....##",
        "....##",
    ]),
    "5": glyph([
        "######",
        "######",
        "##....",
        "##....",
        "#####\\",
        "######",
        "....##",
        "....##",
        "#####/",
        "####/.",
    ]),
    "6": glyph([
        "./###.",
        "/####.",
        "##....",
        "##....",
        "#####\\",
        "######",
        "##..##",
        "##..##",
        "\\####/",
        ".\\##/.",
    ]),
    "7": glyph([
        "######",
        "######",
        "......",
        "......",
        "......",
        "......",
        "......",
        "......",
        "......",
        "......",
    ], [(+1, [(4.0, 1.5), (6.0, 1.5), (3.6, 10.0), (1.6, 10.0)])]),
    "8": glyph([
        "./##\\.",
        "/####\\",
        "##..##",
        "##..##",
        "\\####/",
        "/####\\",
        "##..##",
        "##..##",
        "\\####/",
        ".\\##/.",
    ]),
    "9": glyph([
        "./##\\.",
        "/####\\",
        "##..##",
        "##..##",
        "\\#####",
        ".\\####",
        "....##",
        "....##",
        ".####/",
        ".###/.",
    ]),
}


# =====================================================================================
# Chrome shading (shared by logo + odometer)
# =====================================================================================
def shade_chrome(F, top, capH, hz_frac, S):
    H, W = F.shape
    up, lf = shift(F, 1, 0), shift(F, 0, 1)
    dn, rt = shift(F, -1, 0), shift(F, 0, -1)
    hi_edge = F & (~up | ~lf)
    lo_edge = F & (~dn | ~rt) & up
    out = np.zeros((H, W), np.uint8)
    hz = top + int(round(capH * hz_frac))
    bot = top + capH
    for y in range(H):
        row = F[y]
        if not row.any():
            continue
        if y < hz:
            t = (y - top) / max(1, hz - top)
            sky = S["sky"]
            base = sky[min(len(sky) - 1, max(0, int(t * len(sky))))]
            hi, lo = S["hi_sky"], S["lo_sky"]
        elif y == hz:
            base = hi = lo = S["hz"]
        elif y == hz + 1:
            # Classic liquid-chrome horizon dip: razor-dark ground right under the white horizon!
            base = hi = lo = S["low"][0]
        else:
            t = (y - hz - 1) / max(1, bot - hz - 1)
            low = S["low"]
            base = low[min(len(low) - 1, max(0, int(t * len(low))))]
            hi, lo = S["hi_low"], S["lo_low"]
        out[y][row] = base
        out[y][hi_edge[y]] = hi
        out[y][lo_edge[y]] = lo
    return out


def compose_chrome(F, face_idx, outline_c, ext_cols, ink_c):
    """face > copper outline > 3D extrusion (down-right) > ink outer border."""
    H, W = F.shape
    img = np.zeros((H, W), np.uint8)
    outline = dil8(F) & ~F
    body = F | outline
    ext_layers = [shift(body, k, k) for k in range(1, len(ext_cols) + 1)]
    allm = body.copy()
    for e in ext_layers:
        allm |= e
    ink = dil8(allm) & ~allm
    img[ink] = ink_c
    for k in range(len(ext_cols) - 1, -1, -1):
        img[ext_layers[k]] = ext_cols[k]
    img[outline] = outline_c
    img[F] = face_idx[F]
    return img


def put_glint(img, x, y, core, arm, arm2, size=2):
    H, W = img.shape
    pts = [(0, 0, core)]
    for k in range(1, size + 1):
        c = arm if k == 1 else arm2
        pts += [(k, 0, c), (-k, 0, c), (0, k, c), (0, -k, c)]
    for dx, dy, c in pts:
        xx, yy = x + dx, y + dy
        if 0 <= xx < W and 0 <= yy < H:
            img[yy, xx] = c


# =====================================================================================
# LOGO  (BG2 pal 1 = CGRAM 16..31)
# =====================================================================================
LOGO_PAL = [
    INK[0],                                      # 16 transparent (don't care)
    COPPER[1], COPPER[2], COPPER[4], COPPER[5],  # 17..20 copper band dark->bright (HDMA)
    *CHROME,                                     # 21..27 steel dark->light
    COPPER[3],                                   # 28 copper outline
    INK[0],                                      # 29 shadow ink
    WHITE,                                       # 30 glint
    INK[1],                                      # 31 bevel dark
]
LOGO_W, LOGO_H = 256, 40
LOGO_TOP, LOGO_CAP = 3, 29
LOGO_HZ = 0.52


def build_logo():
    # cw=2.76, gap=2.9, space_w=9.5 -> clear word gap + 5-6 px margin on both sides for +-4 px flag-wave!
    F, info, x0, total = raster_text("WRONG DECADE", LOGO_GLYPHS, cw=2.76, ch=2.9, shear=0.17, gap=2.9,
                                     space_w=9.5, canvas_w=LOGO_W, canvas_h=LOGO_H, top=LOGO_TOP,
                                     right_pad=4.0)
    S = dict(sky=[23, 24, 25, 26, 27], hz=30, low=[17, 18, 19, 20],
             hi_sky=27, lo_sky=22, hi_low=20, lo_low=17)
    shade = shade_chrome(F, LOGO_TOP, LOGO_CAP, LOGO_HZ, S)
    img = compose_chrome(F, shade, 28, [22, 21, 31], 29)
    # 4 crisp star glints placed cleanly on upper chrome shoulders: W, O, D, final E
    for li, cx, cy, sz in [(0, 0.5, 0.4, 2), (2, 3.8, 0.4, 2), (5, 0.6, 0.4, 2), (10, 4.6, 0.4, 2)]:
        X, Y = info[li]["tf"](cx, cy)
        put_glint(img, int(round(X / 8)), int(round(Y / 8)), 30, 30, 27, sz)
    img = np.where(img > 0, img - 16, 0).astype(np.uint8)  # 0 = transparent, 1..15 = CGRAM 17..31
    ys, xs = np.nonzero(img)
    assert xs.min() >= 4 and xs.max() <= 251 and ys.min() >= 0 and ys.max() < LOGO_H, (xs.min(), xs.max(), ys.min(), ys.max())
    ts = TileSet(flips=True)
    ents = ts.map_image(img, base=0, pal=1)
    assert len(ts.tiles) <= 160, len(ts.tiles)
    return ts.data(), map_bin_rowmajor(ents), pal_bin(LOGO_PAL), len(ts.tiles), (int(xs.min()), int(xs.max()))


def build_logo_copper_hdma() -> bytes:
    """64 lines x 4 colours for CGRAM 17..20, cyclic index (line+frame)&63.
    2 lush rolling liquid-copper gleam waves per 64 lines (32-line period -> always visible inside the
    15-line lower chrome half of the logo, gliding smoothly like an Amiga copper bar!).
    """
    out = bytearray()
    for p in range(64):
        th = 2 * math.pi * p / 32.0
        wave = 0.5 + 0.5 * math.sin(th)
        # Sharp specular highlight ridge riding the crest of every 32-line cycle + secondary sub-glint
        d1 = min(abs((p % 32) - 8), 32 - abs((p % 32) - 8))
        gleam = math.exp(-(d1 / 3.2) ** 2)
        base = 1.7 + 2.2 * wave + 1.8 * gleam
        for off in (-1.75, -0.75, 0.25, 1.35):
            u = max(0.0, base + off)
            c = ramp_at(COPPER, min(6.0, u))
            if u > 5.7:
                c = mix(c, WHITE, min(0.85, (u - 5.7) * 0.55))
            out += struct.pack("<H", to555(c))
    assert len(out) == 512
    return bytes(out)


# =====================================================================================
# OBJ palettes (CGRAM 192..255)
# =====================================================================================
PAL4_SPARKS = [
    INK[0], (72, 64, 56), (36, 32, 28), MINT[0], MINT[1], MINT[2], MINT[3], WHITE,
    MINT[2], MINT[3], WHITE, MINT[1], MINT[0], MINT[2], MINT[3], WHITE,
]
PAL5_ODO = [
    INK[0], INK[0], CHROME[0], CHROME[1], CHROME[2], CHROME[3], CHROME[4], CHROME[5],
    CHROME[6], WHITE, COPPER[3], COPPER[0], COPPER[1], COPPER[2], COPPER[4], COPPER[5],
]


def scroller_line_colors(line: int):
    """7 colours (slots 1..7 = CGRAM 225..231) for scroll-band line 0..31.
    Indices 1..7 encode 3D bevel role so the HDMA copper->gold sweep visibly gleams across letters
    as they ride the sine wave!
      1 = solid dark ink outline (#06070F — crisp contrast against Act V copper sky!)
      2 = deep bronze bottom extrusion
      3 = dark copper bevel shadow
      4 = lower-body copper shade
      5 = main metallic face (sweeps burnt copper -> fiery orange -> blazing champagne-gold!)
      6 = bright upper bevel highlight
      7 = white-gold specular glint
    """
    t = line / 31.0
    # Smooth copper -> gold sweep top-to-bottom + specular metallic band near lower-mid!
    band = 2.0 + 3.4 * t + 0.55 * math.sin(math.pi * t)
    cols = [
        rgb(INK[0]),                                              # 1: ink outline
        ramp_at(COPPER, max(0.0, band - 2.6)),                    # 2: deep bronze extrusion
        ramp_at(COPPER, max(0.3, band - 1.6)),                    # 3: shaded bevel
        ramp_at(COPPER, max(0.8, band - 0.7)),                    # 4: lower body
        ramp_at(COPPER, min(6.0, band)),                          # 5: main metallic face
        mix(ramp_at(COPPER, min(6.0, band + 1.2)), WHITE, max(0.0, (band - 4.4) * 0.45)),  # 6: bright bevel
        mix(ramp_at(COPPER, min(6.0, band + 2.0)), WHITE, min(0.95, 0.25 + 0.65 * t)),     # 7: hot glint
    ]
    return cols


PAL6_SCROLL = (
    [INK[0]]
    + scroller_line_colors(18)
    + [INK[0], INK[1], CHROME[0], CHROME[1], CHROME[2], CHROME[3], CHROME[4], CHROME[5]]
)
PAL7_MINT = [
    INK[0], MINT[0], MINT[1], MINT[2], MINT[3], WHITE, INK[0], WHITE,
    INK[0], MINT[1], MINT[2], MINT[3], WHITE, MINT[1], MINT[2], MINT[3],
]


def build_scroller_hdma() -> bytes:
    out = bytearray()
    for l in range(32):
        for c in scroller_line_colors(l):
            out += struct.pack("<H", to555(c))
    assert len(out) == 32 * 7 * 2
    return bytes(out)


# =====================================================================================
# Odometer 32x32 chrome digits (OBJ pal 5)
# =====================================================================================
ODO_GLINTS = {
    0: (9, 3), 1: (16, 3), 2: (9, 3), 3: (9, 3), 4: (7, 3),
    5: (7, 3), 6: (10, 3), 7: (7, 3), 8: (9, 3), 9: (9, 3),
}


def build_odometer() -> bytes:
    sheet = np.zeros((96, 128), np.uint8)
    S = dict(sky=[4, 5, 6, 7, 8], hz=9, low=[12, 13, 14, 15], hi_sky=8, lo_sky=3, hi_low=15, lo_low=12)
    cw, ch, cap, top, shear = 3.3, 2.6, 26, 2, 0.08
    for d in range(11):
        cell = np.zeros((32, 32), np.uint8)
        if d < 10:
            face_w = 6 * cw + shear * cap
            F, info, _, _ = raster_text(str(d), DIGIT_GLYPHS, cw=cw, ch=ch, shear=shear, gap=0, space_w=0,
                                        canvas_w=32, canvas_h=32, top=top, x0=(32 - face_w - 4) / 2 + 1.0)
            shade = shade_chrome(F, top, cap, 0.5, S)
            cell = compose_chrome(F, shade, 10, [3, 2], 1)
            gx, gy = ODO_GLINTS[d]
            put_glint(cell, gx, gy, 9, 8, 7, size=1)
            ys, xs = np.nonzero(cell)
            assert xs.min() >= 0 and xs.max() <= 31 and ys.min() >= 0 and ys.max() <= 31
        r, c = d // 4, d % 4
        sheet[r * 32:r * 32 + 32, c * 32:c * 32 + 32] = cell
    data = sheet_to_tiles(sheet)
    assert len(data) == 192 * 32
    return data


# =====================================================================================
# Bespoke 16x16 chunky bold pixel sans for Act V sine scroller (hand-crafted 13px tall
# faces with 3px stems, chamfered corners & beveled metallic shading using indices 1..7)
# =====================================================================================
FONT16_FACES = {
    "A": [
        "...######...",
        "..########..",
        ".##########.",
        "###......###",
        "###......###",
        "############",
        "############",
        "############",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
    ],
    "B": [
        "##########..",
        "###########.",
        "###.....###.",
        "###......###",
        "###.....###.",
        "##########..",
        "##########..",
        "###########.",
        "###......###",
        "###......###",
        "###.....###.",
        "###########.",
        "##########..",
    ],
    "C": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "D": [
        "#########...",
        "##########..",
        "###########.",
        "###.....####",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###.....####",
        "###########.",
        "##########..",
        "#########...",
    ],
    "E": [
        "############",
        "############",
        "############",
        "###.........",
        "###.........",
        "#########...",
        "#########...",
        "#########...",
        "###.........",
        "###.........",
        "############",
        "############",
        "############",
    ],
    "F": [
        "############",
        "############",
        "############",
        "###.........",
        "###.........",
        "#########...",
        "#########...",
        "#########...",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
    ],
    "G": [
        "..########..",
        ".##########.",
        "############",
        "###.........",
        "###.........",
        "###...######",
        "###...######",
        "###...######",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "H": [
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "############",
        "############",
        "############",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
    ],
    "I": [
        ".##########.",
        ".##########.",
        ".##########.",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        ".##########.",
        ".##########.",
        ".##########.",
    ],
    "J": [
        "....########",
        "....########",
        "....########",
        ".........###",
        ".........###",
        ".........###",
        ".........###",
        ".........###",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "K": [
        "###......###",
        "###.....###.",
        "###....###..",
        "###...###...",
        "###..###....",
        "#######.....",
        "#######.....",
        "###..###....",
        "###...###...",
        "###....###..",
        "###.....###.",
        "###......###",
        "###......###",
    ],
    "L": [
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "############",
        "############",
        "############",
    ],
    "M": [
        "###.......###",
        "####.....####",
        "#####...#####",
        "######.######",
        "#############",
        "###.#####.###",
        "###..###..###",
        "###...#...###",
        "###.......###",
        "###.......###",
        "###.......###",
        "###.......###",
        "###.......###",
    ],
    "N": [
        "###......###",
        "####.....###",
        "#####....###",
        "######...###",
        "###.###..###",
        "###..###.###",
        "###...######",
        "###....#####",
        "###.....####",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
    ],
    "O": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "P": [
        "##########..",
        "###########.",
        "############",
        "###......###",
        "###......###",
        "############",
        "###########.",
        "##########..",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
        "###.........",
    ],
    "Q": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###..###.###",
        "###...######",
        "###....#####",
        "###########.",
        ".##########.",
        "..#######.##",
    ],
    "R": [
        "##########..",
        "###########.",
        "############",
        "###......###",
        "###......###",
        "############",
        "###########.",
        "##########..",
        "###...###...",
        "###....###..",
        "###.....###.",
        "###......###",
        "###......###",
    ],
    "S": [
        "..########..",
        ".##########.",
        "############",
        "###.........",
        "###.........",
        ".##########.",
        "..##########",
        "....########",
        ".........###",
        ".........###",
        "############",
        ".##########.",
        "..########..",
    ],
    "T": [
        "############",
        "############",
        "############",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
    ],
    "U": [
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "V": [
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        ".###....###.",
        ".###....###.",
        "..###..###..",
        "..########..",
        "...######...",
        "....####....",
        ".....##.....",
    ],
    "W": [
        "###.......###",
        "###.......###",
        "###.......###",
        "###.......###",
        "###.......###",
        "###...#...###",
        "###..###..###",
        "###.#####.###",
        "#############",
        "######.######",
        ".####...####.",
        "..###...###..",
        "...##...##...",
    ],
    "X": [
        "###......###",
        "###......###",
        ".###....###.",
        "..###..###..",
        "...######...",
        "....####....",
        "....####....",
        "...######...",
        "..###..###..",
        ".###....###.",
        "###......###",
        "###......###",
        "###......###",
    ],
    "Y": [
        "###......###",
        "###......###",
        "###......###",
        ".###....###.",
        "..###..###..",
        "...######...",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
    ],
    "Z": [
        "############",
        "############",
        "############",
        "........###.",
        ".......###..",
        "......###...",
        ".....###....",
        "....###.....",
        "...###......",
        "..###.......",
        "############",
        "############",
        "############",
    ],
    "0": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###.....####",
        "###....##.##",
        "###...##.###",
        "###..##..###",
        "####....####",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "1": [
        "....####....",
        "...#####....",
        "..######....",
        ".#######....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
        ".##########.",
        ".##########.",
        ".##########.",
    ],
    "2": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        ".........###",
        "........###.",
        ".....#####..",
        "...######...",
        "..#####.....",
        ".###........",
        "############",
        "############",
        "############",
    ],
    "3": [
        "..########..",
        ".##########.",
        "############",
        ".........###",
        ".........###",
        "....#######.",
        "....#######.",
        "....#######.",
        ".........###",
        ".........###",
        "############",
        ".##########.",
        "..########..",
    ],
    "4": [
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "############",
        "############",
        "############",
        ".........###",
        ".........###",
        ".........###",
        ".........###",
        ".........###",
    ],
    "5": [
        "############",
        "############",
        "############",
        "###.........",
        "###.........",
        "##########..",
        "###########.",
        "############",
        ".........###",
        ".........###",
        "############",
        ".##########.",
        "..########..",
    ],
    "6": [
        "..########..",
        ".##########.",
        "############",
        "###.........",
        "###.........",
        "###########.",
        "############",
        "############",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "7": [
        "############",
        "############",
        "############",
        "........###.",
        ".......###..",
        "......###...",
        ".....###....",
        "....###.....",
        "....###.....",
        "....###.....",
        "....###.....",
        "....###.....",
        "....###.....",
    ],
    "8": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###......###",
        ".##########.",
        ".##########.",
        ".##########.",
        "###......###",
        "###......###",
        "############",
        ".##########.",
        "..########..",
    ],
    "9": [
        "..########..",
        ".##########.",
        "############",
        "###......###",
        "###......###",
        "############",
        ".###########",
        "..##########",
        ".........###",
        ".........###",
        "############",
        ".##########.",
        "..########..",
    ],
    " ": ["............"] * 13,
    # Sparkling 8-point demoscene star separator!
    "*": [
        "......#......",
        ".....###.....",
        ".##..###..##.",
        ".###########.",
        "..#########..",
        ".###########.",
        "#############",
        ".###########.",
        "..#########..",
        ".###########.",
        ".##..###..##.",
        ".....###.....",
        "......#......",
    ],
    ".": [
        "............",
        "............",
        "............",
        "............",
        "............",
        "............",
        "............",
        "............",
        "............",
        "....####....",
        "....####....",
        "....####....",
        "....####....",
    ],
    "-": [
        "............",
        "............",
        "............",
        "............",
        "............",
        "..########..",
        "..########..",
        "..########..",
        "............",
        "............",
        "............",
        "............",
        "............",
    ],
}

FONT16_ORDER = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") + [" ", "*", ".", "-"]


def font16_glyph(c: str) -> np.ndarray:
    rows = FONT16_FACES[c]
    b = np.array([[ch == "#" for ch in r] for r in rows], bool)
    h, w = b.shape
    F = np.zeros((16, 16), bool)
    ox = (15 - w) // 2
    F[1:1 + h, ox:ox + w] = b
    out = np.zeros((16, 16), np.uint8)
    if not F.any():
        return out
    up, lf = shift(F, 1, 0), shift(F, 0, 1)
    dn, rt = shift(F, -1, 0), shift(F, 0, -1)
    # 1px crisp dark ink outline + 1px bottom-right extrusion drop shadow!
    outline = dil8(F) & ~F
    body = F | outline
    ext = shift(body, 1, 1) & ~body
    out[ext] = 1
    out[outline] = 1
    # Metallic 3D bevel inside face:
    #   5 = main face (swept copper->gold per scanline by HDMA!)
    #   6 = upper-left bright bevel
    #   7 = top-left corner specular glint
    #   4 = lower-right face shade
    #   3 = underside bevel shadow
    #   2 = deep bottom-right inner crease
    out[F] = 5
    out[F & (~up | ~lf)] = 6
    out[F & (~up & ~lf)] = 7
    out[F & (~dn | ~rt) & up & lf] = 3
    out[F & (~dn & ~rt)] = 2
    # Subtle lower-half face shading (keeps HDMA dominant while adding sculptural punch)
    inner_lo = F & shift(F, 1, 0) & ~shift(F, -2, 0) & (out == 5)
    out[inner_lo] = 4
    if c == "*":
        # Give the demoscene star a gleaming specular core!
        out[6:9, 6:9] = 6
        out[7, 7] = 7
    return out


def build_font16():
    sheet = np.zeros((80, 128), np.uint8)
    cmap = {}
    for g, c in enumerate(FONT16_ORDER):
        tile = (g // 8) * 32 + (g % 8) * 2
        r, col = tile // 16, tile % 16
        sheet[r * 8:r * 8 + 16, col * 8:col * 8 + 16] = font16_glyph(c)
        cmap[c] = {"glyph": g, "tile": tile}
    data = sheet_to_tiles(sheet)
    assert len(data) == 160 * 32
    return data, cmap


# =====================================================================================
# 8x8 Mint Tracker Font (6x7 Amiga Topaz/ProTracker bitmap + dark ink drop shadow)
# =====================================================================================
FONT8 = {
    "A": [".####.", "##..##", "##..##", "######", "##..##", "##..##", "##..##"],
    "B": ["#####.", "##..##", "##..##", "#####.", "##..##", "##..##", "#####."],
    "C": [".####.", "##..##", "##....", "##....", "##....", "##..##", ".####."],
    "D": ["####..", "##.##.", "##..##", "##..##", "##..##", "##.##.", "####.."],
    "E": ["######", "##....", "##....", "#####.", "##....", "##....", "######"],
    "F": ["######", "##....", "##....", "#####.", "##....", "##....", "##...."],
    "G": [".####.", "##..##", "##....", "##.###", "##..##", "##..##", ".#####"],
    "H": ["##..##", "##..##", "##..##", "######", "##..##", "##..##", "##..##"],
    "I": [".####.", "..##..", "..##..", "..##..", "..##..", "..##..", ".####."],
    "J": ["...###", "....##", "....##", "....##", "##..##", "##..##", ".####."],
    "K": ["##..##", "##.##.", "####..", "###...", "####..", "##.##.", "##..##"],
    "L": ["##....", "##....", "##....", "##....", "##....", "##....", "######"],
    "M": ["##...##", "###.###", "#######", "##.#.##", "##...##", "##...##", "##...##"],
    "N": ["##..##", "###.##", "######", "##.###", "##..##", "##..##", "##..##"],
    "O": [".####.", "##..##", "##..##", "##..##", "##..##", "##..##", ".####."],
    "P": ["#####.", "##..##", "##..##", "#####.", "##....", "##....", "##...."],
    "Q": [".####.", "##..##", "##..##", "##..##", "##.###", "##.##.", ".##.##"],
    "R": ["#####.", "##..##", "##..##", "#####.", "####..", "##.##.", "##..##"],
    "S": [".####.", "##..##", "##....", ".####.", "....##", "##..##", ".####."],
    "T": ["######", "..##..", "..##..", "..##..", "..##..", "..##..", "..##.."],
    "U": ["##..##", "##..##", "##..##", "##..##", "##..##", "##..##", ".####."],
    "V": ["##..##", "##..##", "##..##", "##..##", "##..##", ".####.", "..##.."],
    "W": ["##...##", "##...##", "##...##", "##.#.##", "#######", "###.###", ".##.##."],
    "X": ["##..##", "##..##", ".####.", "..##..", ".####.", "##..##", "##..##"],
    "Y": ["##..##", "##..##", "##..##", ".####.", "..##..", "..##..", "..##.."],
    "Z": ["######", "....##", "...##.", "..##..", ".##...", "##....", "######"],
    "0": [".####.", "##..##", "##..##", "##..##", "##..##", "##..##", ".####."],
    "1": ["..##..", ".###..", "..##..", "..##..", "..##..", "..##..", ".####."],
    "2": [".####.", "##..##", "....##", "..###.", ".##...", "##....", "######"],
    "3": [".####.", "##..##", "....##", "..###.", "....##", "##..##", ".####."],
    "4": ["...###", "..####", ".##.##", "##..##", "######", "....##", "....##"],
    "5": ["######", "##....", "#####.", "....##", "....##", "##..##", ".####."],
    "6": ["..###.", ".##...", "##....", "#####.", "##..##", "##..##", ".####."],
    "7": ["######", "....##", "...##.", "..##..", "..##..", "..##..", "..##.."],
    "8": [".####.", "##..##", "##..##", ".####.", "##..##", "##..##", ".####."],
    "9": [".####.", "##..##", "##..##", ".#####", "....##", "...##.", ".###.."],
    "-": ["......", "......", "......", ".####.", "......", "......", "......"],
    ".": ["......", "......", "......", "......", "......", ".##...", ".##..."],
    "+": ["......", "..##..", "..##..", "######", "..##..", "..##..", "......"],
    ":": ["......", "..##..", "..##..", "......", "..##..", "..##..", "......"],
    "/": ["....##", "...##.", "...##.", "..##..", ".##...", ".##...", "##...."],
    "*": ["......", "##..##", ".####.", "######", ".####.", "##..##", "......"],
}
FONT8_ORDER = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") + ["-", ".", "+", ":", "/", "*"]


def font8_glyph(c: str) -> np.ndarray:
    """8x8 mint tracker glyph with a bold full-tile #06070F dark backing box (pal index 6)
    so WRITING BARS captions stay 100% razor-sharp even directly over blazing mint/white Writing Bars!"""
    b = np.array([[ch == "#" for ch in r] for r in FONT8[c]], bool)
    h, w = b.shape
    F = np.zeros((8, 8), bool)
    if not b.any():
        return np.zeros((8, 8), np.uint8)
    # Center horizontally (x=1 for 6px glyphs, x=0 for 7px M/W), place at y=1..7?
    # Keep 7px crisp height at y=1..7? Actually y=0..6 leaves y=7 dark; to get a solid 1px dark
    # top AND bottom frame inside 8x8, compress 7-row glyphs cleanly to 6 rows (drop middle duplicate row)
    # OR place at y=1..6! Check: dropping row 4 on 7-row glyphs keeps every letter/digit unmistakable
    # while guaranteeing a full 1px #06070F top & bottom border!
    # Wait: let's inspect carefully: row 2 (upper stem) is uniform on almost all letters except E/F/K/M/N/Q/S/W/X/Z/2/3/5/6/8/9.
    # Better yet: keep all 7 rows intact (zero glyph distortion!) at y=1..7 with solid #06070F fill on ALL 8x8
    # pixels (row 0 = solid dark top cap, col 0 & 7 = solid dark left/right borders, internal holes = solid dark!),
    # plus brighten top-to-bottom mint gradient (#FFFFFF / #8CFFD9 / #2FD6A3)!
    x0 = 0 if w >= 7 else 1
    F[1:1 + h, x0:x0 + w] = b
    out = np.full((8, 8), 6, np.uint8)  # full 8x8 #06070F dark ink backing box!
    for y in range(8):
        tone = 5 if y == 1 else 4 if y <= 3 else 3 if y <= 5 else 2
        out[y][F[y]] = tone
    return out


# =====================================================================================
# Band 3 (OBJ tiles 192..255): shadow, sparks, underline, font8 (pal 4 / pal 7)
# =====================================================================================
BAYER4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0
SPARK0 = ["...3....", "...5....", "..565...", "3567653.", "..565...", "...5....", "...3....", "........"]
SPARK1 = ["........", ".4...4..", "..5.5...", "...7....", "..5.5...", ".4...4..", "........", "........"]


def build_band3():
    band = np.zeros((32, 128), np.uint8)   # local tile n -> OBJ tile 192+n, 16 per row
    # shadow ellipse 32x16 at local tiles 0..3 / 16..19
    sh = np.zeros((16, 32), np.uint8)
    for y in range(16):
        for x in range(32):
            rr = math.hypot((x - 15.5) / 15.5, (y - 7.5) / 7.0)
            if rr >= 1.0:
                continue
            v = 1.0 - rr
            thr = BAYER4[y % 4, x % 4]
            if v > 0.42:
                sh[y, x] = 1 if (v - 0.42) / 0.3 > thr * 0.9 else 2
            elif v / 0.42 > thr:
                sh[y, x] = 2
    band[0:16, 0:32] = sh

    def put(n, img):
        band[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8] = img

    def parse(rows):
        return np.array([[0 if ch == "." else int(ch) for ch in r] for r in rows], np.uint8)

    put(4, parse(SPARK0))
    put(5, parse(SPARK1))
    ul = np.zeros((8, 8), np.uint8)
    ul[0, :] = 6
    ul[1, :] = 5
    ul[2, :] = 3
    put(6, ul)
    free = list(range(7, 16)) + list(range(20, 32)) + list(range(32, 64))
    font_tiles = {}
    font8_imgs = []
    for i, c in enumerate(FONT8_ORDER):
        n = free[i]
        g = font8_glyph(c)
        put(n, g)
        font8_imgs.append(g)
        font_tiles[c] = 192 + n
    font_tiles[" "] = 0  # space = skipped OAM sprite (matches rom/build.py)

    # ---- v5 Live Piano-Roll + HUD Tiles (OBJ 245..255, local slots 53..63) ----
    # Harmonized for BOTH OBJ Pal 6 (playback: copper/cyan/gold/white, idx 8 = #06070F)
    # AND OBJ Pal 7 (generation over Writing Bars: mint/white, idx 7 = #FFFFFF, idx 8 = #06070F)!
    #
    # 245..247 (local 53..55): Crisp glowing Piano-Roll Note Bars (3 px tall x 4, 6, 8 px wide) w/ 1 px dark outline (idx 8)!
    for slot, (x0, x1, seamless_lr) in [
        (53, (1, 5, False)),  # 245: 4 px wide note pill (x=1..4, dark border at x=0,5)
        (54, (1, 7, False)),  # 246: 6 px wide note pill (x=1..6, dark border at x=0,7)
        (55, (0, 8, True)),   # 247: 8 px full-width seamless note bar (chains cleanly for sustained notes!)
    ]:
        t = np.zeros((8, 8), np.uint8)
        bx0 = 0 if seamless_lr else max(0, x0 - 1)
        bx1 = 8 if seamless_lr else min(8, x1 + 1)
        t[1:6, bx0:bx1] = 8              # crisp 1 px #06070F dark outline box!
        t[2, x0:x1] = 5                  # top bright specular edge (white/bright!)
        t[3, x0:x1] = 4                  # luminous neon core
        t[4, x0:x1] = 3                  # rich lower bevel
        if not seamless_lr:
            t[2, x0] = 4                 # soft rounded pill corner highlight
            t[4, x1 - 1] = 2             # subtle bottom-right bevel shade
        put(slot, t)

    # 248 (local 56): Bright White Vertical Playhead / Write-Head Laser Cursor (2 px white core x 8 px tall, stacks seamlessly!)
    ph = np.zeros((8, 8), np.uint8)
    ph[:, 1] = 8                         # subtle dark contrast edge L
    ph[:, 2] = 3                         # luminous neon halo L
    ph[:, 3:5] = 7                       # blinding 2 px pure-white laser core!
    ph[:, 5] = 3                         # luminous neon halo R
    ph[:, 6] = 8                         # subtle dark contrast edge R
    put(56, ph)

    # 249 (local 57): Subtle Vertical Bar-Divider / Staff Grid Tick (1 px dotted vertical bar line)
    dv = np.zeros((8, 8), np.uint8)
    for y in range(8):
        dv[y, 3] = 2 if (y & 1) == 0 else 8   # crisp dotted subtle measure divider
    put(57, dv)

    # 250 (local 58): Extra-Bright Active / Just-Generated Note Flash Bar (white-hot glowing pill w/ spark bloom!)
    fl = np.zeros((8, 8), np.uint8)
    fl[1, 1:7] = 4                       # upper glow bloom
    fl[5, 1:7] = 3                       # lower glow bloom
    fl[2:5, 1:7] = 7                     # blinding pure-white 6x3 core!
    fl[3, 0] = 5; fl[3, 7] = 5           # horizontal spark flare tips!
    fl[0, 3:5] = 2; fl[6, 3:5] = 2       # vertical bloom tips!
    put(58, fl)

    # 251 (local 59): 8 px continuous glowing neon stem (retained as spare)
    st8 = np.zeros((8, 8), np.uint8)
    for y in range(8):
        st8[y, 2] = 4; st8[y, 3] = 7; st8[y, 4] = 6; st8[y, 5] = 3
    put(59, st8)

    # 252 (local 60): Glowing Neon Oscilloscope Plasma-Orb / Note-Comet Head (soft 6x6 radial bloom, zero box!)
    orb = np.zeros((8, 8), np.uint8)
    for y in range(8):
        for x in range(8):
            r = math.hypot(x - 3.5, y - 3.5)
            if r <= 0.9:
                orb[y, x] = 7       # blinding white-hot 2x2 core
            elif r <= 1.7:
                orb[y, x] = 6       # intense inner plasma
            elif r <= 2.4:
                orb[y, x] = 4       # glowing neon ring
            elif r <= 3.15:
                orb[y, x] = 2       # soft radial aura
            elif r <= 3.65 and (x in (3, 4) or y in (3, 4)):
                orb[y, x] = 1       # delicate horizontal/vertical lens flare tips
    put(60, orb)

    # 253 (local 61): Tiny Trailing Phosphor Star-Spark / Peak-Comet (delicate 5x5 glowing 4-pt star!)
    spk = np.zeros((8, 8), np.uint8)
    for x, y, v in [
        (3, 3, 7), (4, 3, 6), (3, 4, 6), (4, 4, 5),   # tiny glowing center
        (3, 2, 5), (4, 2, 4), (3, 5, 4), (4, 5, 3),   # vertical star arms
        (2, 3, 5), (2, 4, 4), (5, 3, 4), (5, 4, 3),   # horizontal star arms
        (3, 1, 2), (3, 6, 2), (1, 3, 2), (6, 3, 2),   # faint phosphor tips
        (2, 2, 2), (5, 2, 1), (2, 5, 1), (5, 5, 1),   # soft diagonal glow
    ]:
        spk[y, x] = v
    put(61, spk)

    # 254 (local 62): T-800 HUD Corner Bracket (top-left ┌, mirrors via OAM H/V flip into ┌ ┐ └ ┘!)
    br = np.zeros((8, 8), np.uint8)
    br[0, 0:8] = 8; br[1:8, 0] = 8
    br[3, 3:8] = 8; br[3:8, 3] = 8
    br[1, 1:7] = 7; br[1:7, 1] = 7
    br[2, 2:7] = 4; br[2:7, 2] = 4
    br[1, 1] = 5
    br[1, 7] = 8; br[2, 7] = 8; br[7, 1] = 8; br[7, 2] = 8
    put(62, br)

    # 255 (local 63): T-800 Lock-On Crosshair Reticle / Pitch Spark (8x8)
    rt = np.zeros((8, 8), np.uint8)
    for x, y, v in [
        (3, 0, 8), (4, 0, 8), (3, 1, 7), (4, 1, 4), (3, 2, 8), (4, 2, 8),
        (3, 7, 8), (4, 7, 8), (3, 6, 7), (4, 6, 4), (3, 5, 8), (4, 5, 8),
        (0, 3, 8), (0, 4, 8), (1, 3, 7), (1, 4, 4), (2, 3, 8), (2, 4, 8),
        (7, 3, 8), (7, 4, 8), (6, 3, 7), (6, 4, 4), (5, 3, 8), (5, 4, 8),
        (3, 3, 5), (4, 3, 7), (3, 4, 7), (4, 4, 5),
    ]:
        rt[y, x] = v
    put(63, rt)

    band_bin = sheet_to_tiles(band)
    assert len(band_bin) == 64 * 32
    sparks_tiles = [192, 193, 194, 195, 208, 209, 210, 211, 196, 197, 198]
    sparks_bin = b"".join(band_bin[(t - 192) * 32:(t - 192 + 1) * 32] for t in sparks_tiles)
    font8_bin = b"".join(enc4(g) for g in font8_imgs)
    layout = {
        "obj_tile_range": [192, 255],
        "oam_band3.bin": "64 tiles = OBJ tiles 192..255 in order (DMA to OBJ char base + 192*16 words)",
        "shadow_32x16": {
            "tiles": [192, 193, 194, 195, 208, 209, 210, 211],
            "as_two_16x16_sprites": [192, 194], "pal": 4,
            "note": "indices 1 (strong) / 2 (light) are colour-math SUBTRACT amounts",
        },
        "spark_frames_8x8": [196, 197], "spark_pal": 4,
        "mint_underline_8x8": 198,
        "underline_note": "rows 0-1 = 2 px mint line, row 2 = dark mint lip; repeat under 32x32 odometer digits",
        "font8": {"pal": 7, "tiles": font_tiles},
        "v5_pianoroll_hud": {
            "note_bar_4px": 245,
            "note_bar_6px": 246,
            "note_bar_8px_seamless": 247,
            "playhead_cursor_2x8": 248,
            "bar_divider_tick": 249,
            "active_note_flash": 250,
            "plasma_orb": 252,
            "phosphor_star": 253,
            "t800_corner_bracket": 254,
            "t800_lockon_reticle": 255,
            "note": "Tiles 245..250 harmonized for BOTH OBJ Pal 6 (playback) & OBJ Pal 7 (generation over Writing Bars, idx 8=#06070F, idx 5/7=#FFFFFF)!",
        },
        "files": {
            "oam_sparks.bin": {"obj_tiles": sparks_tiles},
            "oam_font8.bin": {"obj_tiles": [font_tiles[c] for c in FONT8_ORDER], "chars": "".join(FONT8_ORDER)},
        },
    }
    charmap8 = {c: {"glyph": i, "tile": font_tiles[c]} for i, c in enumerate(FONT8_ORDER)}
    charmap8[" "] = {"glyph": -1, "tile": 0}
    return band_bin, sparks_bin, font8_bin, layout, charmap8


# =====================================================================================
# BG2 environments (pal 0 = CGRAM 1..15, chars from 160, <= 64 tiles for clean VRAM budget)
# =====================================================================================
ENV_BASE = 160
ENV_MAX_TILES = 64

STARS_PAL = [
    INK[0], CHROME[0], CHROME[1], CHROME[2], CHROME[3], CHROME[4], CHROME[5], CHROME[6], WHITE,
    COPPER[0], COPPER[1], COPPER[2], COPPER[3], COPPER[4], COPPER[5], COPPER[6],
]


def build_stars():
    rng = np.random.default_rng(1975)
    defs = {"far": [], "mid": [], "near": []}

    def tile_with(points):
        t = np.zeros((8, 8), np.uint8)
        for x, y, c in points:
            t[y, x] = c
        return t

    # Far (rows 0-9): dim, sparse steel-blue & faint copper distant stars (visible on dark ink)
    for (x, y, c) in [(1, 2, 3), (5, 6, 4), (3, 4, 3), (6, 1, 4), (2, 7, 3), (4, 0, 11), (0, 5, 4)]:
        defs["far"].append(tile_with([(x, y, c)]))
    # Mid (rows 10-19): crisp mid-bright steel & warm amber stars, a few 2px pairs/diamonds
    for pts in [
        [(2, 3, 6)], [(6, 5, 5)], [(4, 1, 6), (5, 1, 4)], [(1, 6, 14)],
        [(5, 3, 7)], [(3, 2, 13), (3, 3, 11)], [(0, 4, 6)],
    ]:
        defs["mid"].append(tile_with(pts))
    # Near (rows 20-31): bright gleaming twinklers + bright companion pinpoints
    for cx, cy, core, arm, tip in [
        (3, 3, 8, 6, 3), (4, 4, 8, 5, 2), (2, 5, 15, 13, 11), (5, 2, 8, 6, 0), (3, 5, 15, 14, 0),
    ]:
        pts = [(cx, cy, core), (cx - 1, cy, arm), (cx + 1, cy, arm), (cx, cy - 1, arm), (cx, cy + 1, arm)]
        if tip:
            pts += [(cx - 2, cy, tip), (cx + 2, cy, tip), (cx, cy - 2, tip), (cx, cy + 2, tip)]
        defs["near"].append(tile_with(pts))
    for pts in [[(6, 1, 8), (6, 2, 5)], [(1, 3, 15)]]:
        defs["near"].append(tile_with(pts))

    ts = TileSet(flips=False)
    ids = {k: [ts.add(t)[0] for t in v] for k, v in defs.items()}

    # Anti-clump placement (no two stars in orthogonally adjacent tiles, wrapping modulo 64!)
    grid = np.zeros((32, 64), np.int32)
    band_cfg = [
        (0, 10, "far", 62),    # sparse distant dust
        (10, 20, "mid", 74),   # crisp medium parallax field
        (20, 32, "near", 58),  # bright foreground twinklers
    ]
    for r0, r1, band, target in band_cfg:
        placed = 0
        attempts = 0
        while placed < target and attempts < 4000:
            attempts += 1
            r = int(rng.integers(r0, r1))
            c = int(rng.integers(0, 64))
            if grid[r, c] != 0:
                continue
            # Keep at least 1 tile clearance from existing stars (and 2 cols in near band)
            rad_c = 2 if band == "near" else 1
            bad = False
            for dr in (-1, 0, 1):
                rr = r + dr
                if not (0 <= rr < 32):
                    continue
                for dc in range(-rad_c, rad_c + 1):
                    if grid[rr, (c + dc) % 64] != 0:
                        bad = True
                        break
                if bad:
                    break
            if bad:
                continue
            grid[r, c] = ids[band][int(rng.integers(len(ids[band])))]
            placed += 1

    ents = [ENV_BASE + int(grid[r, c]) for r in range(32) for c in range(64)]
    assert len(ts.tiles) <= ENV_MAX_TILES, len(ts.tiles)
    return ts.data(), map_bin_64x32(ents), pal_bin(STARS_PAL), len(ts.tiles)


# ---- v12.9 Vaporwave 1994 Multi-Layer Parallax Skyline + Sliced Outrun Sun + Neon Cyan/Magenta Grid ----
# Strict CGRAM 1..15 separation for 60 FPS Pouet animation (ZERO conflict between sky/sun/windows/grid!):
#   0:     transparent (shows Vaporwave HDMA Twilight -> Electric Purple -> Hot Magenta sky!)
#   1:     midnight indigo-violet skyscraper body fill
#   2:     distant violet spire silhouette & far grid rail shadow
#   3..4:  electric-cyan converging perspective rails & cyan skyscraper edge trim (kick-pulseable!)
#   5:     HOT VAPORWAVE MAGENTA horizontal perspective bars & magenta skyscraper neon trim (kick-pulseable!)
#   6..9:  Sliced Outrun/Vaporwave Retro Sun gradient (6=gold, 7=orange, 8=coral-pink, 9=deep magenta)
#  10..12: 3 INDEPENDENT 60 FPS twinkling skyscraper window & rooftop beacon groups (10=cyan, 11=magenta, 12=gold)
#  13:     near hot-pink perspective speed bar glow (kick-pulseable!)
#  14:     blazing pale-cyan horizon core & runway spine highlight (kick-pulseable!)
#  15:     pure white stars & rooftop specular glints
GRID_PAL = [
    INK[0],             #  0: transparent
    rgb("#140B30"),     #  1: midnight indigo-violet foreground skyscraper body
    rgb("#361868"),     #  2: distant purple-violet spire silhouette & far grid shadow
    rgb("#14A8D8"),     #  3: mid electric-cyan perspective rail
    rgb("#28F0FF"),     #  4: bright electric-cyan rail & skyscraper edge trim (kick-pulse!)
    rgb("#FF38B8"),     #  5: hot vaporwave magenta horizon bar & neon edge trim (kick-pulse!)
    rgb("#FFE858"),     #  6: Outrun sun top — blazing golden-yellow
    rgb("#FF9838"),     #  7: Outrun sun upper-mid — rich sunset orange
    rgb("#FF4078"),     #  8: Outrun sun lower-mid — hot coral-pink
    rgb("#B81878"),     #  9: Outrun sun base & far magenta bar haze
    rgb("#38F0FF"),     # 10: TWINKLE_A — electric cyan skyscraper windows (60 FPS cycle!)
    rgb("#FF50C8"),     # 11: TWINKLE_B — hot magenta skyscraper windows (60 FPS cycle!)
    rgb("#FFD868"),     # 12: TWINKLE_C — vaporwave gold windows & rooftop beacons (60 FPS cycle!)
    rgb("#FF78DC"),     # 13: near blazing hot-pink speed bar core (kick-pulse!)
    rgb("#98FFFF"),     # 14: blazing pale-cyan horizon core & runway spine (kick-pulse!)
    WHITE,              # 15: pure white stars & glints
]
HZ_Y = 140              # vanishing line (screen y, incl. 16-line letterbox)
FLOOR_Y0 = 144          # first floor texture line (map row 18)
TABLE_Y0, TABLE_N = 140, 68
RAY_KMAX = 4            # integer slopes k=1..4 repeat cleanly per tile row -> <= 64 tiles!
GRID_K = 104.0          # perspective depth constant f*h (clean spacing all the way to horizon!)
# Row 17 (y=136..143): blazing vaporwave magenta-to-cyan horizon glow centered on y=140
HZ_ROW_LINES = [0, 9, 5, 13, 14, 4, 3, 2]
# Offscreen rows 26..28 (y=208..231): 6 glowing vaporwave magenta/pink/cyan speed-bar swatches!
BAR_SWATCHES = [
    (2, 9, 0, 0),    # 0: far thin deep-magenta bar
    (9, 5, 2, 0),    # 1: far-mid neon magenta bar
    (9, 5, 9, 0),    # 2: mid vivid magenta bar
    (5, 13, 5, 0),   # 3: mid-near bright hot-pink bar
    (5, 13, 13, 0),  # 4: near blazing pink-magenta bar
    (13, 14, 13, 0), # 5: foreground white-cyan/pink speed flash bar
]


def grid_floor_texture():
    """64 x 512 texture = screen lines 144..207: crisp analytic converging electric-cyan rays.
    Quantized into 3 smooth depth-fog bands so all rays + horizon + swatches fit in <= 64 tiles!
    """
    tex = np.zeros((64, 512), np.uint8)
    band_ramps = [
        (2, 3, 4),   # rows 0..15  (y=144..159, far: violet edge -> cyan core)
        (2, 3, 4),   # rows 16..39 (y=160..183, mid: vivid electric cyan)
        (3, 4, 14),  # rows 40..63 (y=184..207, near: blazing pale-cyan highlight)
    ]
    for row in range(64):
        y = FLOOR_Y0 + row
        dy = (y - HZ_Y) + 0.5
        band = 0 if row < 16 else 1 if row < 40 else 2
        c_dim, c_mid, c_hi = band_ramps[band]
        # Center runway spine (2px crisp glowing vertical core at x=127, 128 + soft 1px halo)
        tex[row, 127] = c_hi
        tex[row, 128] = c_hi
        if band >= 1:
            tex[row, 126] = c_dim
            tex[row, 129] = c_dim
        # Converging perspective diagonal rays k = 1..RAY_KMAX (x = 128 +/- k * dy)
        for i in range(1, 256):
            u = i + 0.5
            best_d = 999.0
            for k in range(1, RAY_KMAX + 1):
                # Perpendicular distance from pixel center (u, dy) to line u = k * dy
                d = abs(u - k * dy) / math.hypot(1.0, k)
                if d < best_d:
                    best_d = d
            if best_d <= 0.48:
                c = c_hi
            elif best_d <= 0.88:
                c = c_mid
            elif best_d <= 1.25 and band == 2:
                c = c_dim
            else:
                c = 0
            if c:
                tex[row, 128 + i] = c
                tex[row, (127 - i) % 512] = c
    return tex


def grid_vofs_tables():
    """8 phases x 68 lines (y=140..207) uint16 BG2VOFS.
    Every horizontal perspective bar is aligned to 2-line bands (2k, 2k+1) and points into the
    bar swatch bank at rows 26..28 (y=208..231). That way BOTH 1-line HDMA and wram_engine.asm's
    2-line-banded .h_trench loop (which reads even entries 0,2,4,...,66 and holds each for 2 lines!)
    render 100% identical, glitch-free, smoothly rushing perspective bars + converging rays!
    """
    out = []
    for ph in range(8):
        phi = ph / 8.0
        tbl = []
        # 34 bands of 2 lines each: b=0..33 -> sy_even = 140 + 2*b
        # Enforce at least 1 ray band (2px) between consecutive horizontal bars so converging
        # rays stay crisply visible all the way up to the horizon (no solid-wall aliasing!).
        prev_bar = False
        for b in range(34):
            sy = TABLE_Y0 + 2 * b
            if sy < FLOOR_Y0:
                # Horizon lines y=140..143: hold map lines 140..143 (VOFS = -1 in 9-bit = 0x1FF on SNES)
                tbl.extend([0x01FF, 0x01FF])
                prev_bar = False
                continue
            dy0, dy1 = sy - HZ_Y, sy - HZ_Y + 2
            z_far, z_near = GRID_K / dy0, GRID_K / dy1
            # Does a horizontal grid line z = n + phi (up to z <= 14) fall inside [z_near, z_far)?
            n_min = int(math.floor(z_near - phi))
            n_max = int(math.ceil(min(z_far, 14.0) - phi))
            hit = False
            if not prev_bar and dy0 >= 6:
                for n in range(n_min, n_max + 1):
                    zc = n + phi
                    if zc <= 0.2 or zc > 14.0:
                        continue
                    bar_dy = GRID_K / zc
                    if dy0 <= bar_dy < dy1:
                        hit = True
                        break
            if not hit:
                # Show converging perspective rays at map line sy!
                tbl.extend([0x01FF, 0x01FF])
                prev_bar = False
            else:
                prev_bar = True
                # Choose bar glow brightness by distance dy0 (6..64)
                frac = min(1.0, max(0.0, (dy0 - 6.0) / 58.0))
                lvl = min(len(BAR_SWATCHES) - 1, int(round(frac * (len(BAR_SWATCHES) - 1))))
                tex_y = 208 + lvl * 4 + 1
                v = (tex_y - (sy + 1)) & 0x01FF
                tbl.extend([v, v])
        assert len(tbl) == 68
        out.append(tbl)
    return out


def build_grid():
    """v12.9 Vaporwave 1994 Multi-Layer Parallax Skyline + Sliced Outrun Sun + Neon Perspective Grid!
    Strict scanline partitioning for 3-depth HDMA BG2HOFS parallax & HUD safety:
      - y =   0.. 47 (rows  0.. 5): 100% EMPTY (top Oscilloscope safety!)
      - y =  48.. 55 (row   6):     sparse twinkling vaporwave stars (1-2 tiles)
      - y =  56.. 95 (rows  7..11): UPPER DISTANT PARALLAX BAND (scrolls slow ~0.35x!):
          * Glowing scanline-sliced Vaporwave/Outrun Retro Sun (centered at x=128 & x=384, r=24, y=64..95)
          * Distant purple-violet silhouette spires flanking the sun (y=72..95)
      - y =  96..135 (rows 12..16): FOREGROUND NEON SKYSCRAPERS BAND (scrolls fast 1.0x + subtle kick breath!):
          * Art-Deco/cyber towers w/ alternating electric-cyan (4) & hot-magenta (5) neon trim
          * 3 independent 60 FPS twinkling window/beacon indices (10=cyan, 11=magenta, 12=gold)
      - y = 136..143 (row  17):     blazing magenta-to-cyan horizon glow
      - y = 144..207 (rows 18..25): vaporwave cyan-rail + hot-magenta-bar perspective grid floor
      - y = 208..231 (rows 26..28): offscreen horizontal speed-bar swatches (for hdma_trench_vofs)
    Fits strictly within <= 64 4bpp tiles (ENV_BASE=160, ZERO VRAM/ROM bloat)!
    """
    full = np.zeros((256, 512), np.uint8)

    # ---- 1. Sparse crisp vaporwave stars strictly in row 6 (y=48..55, y=0..47 stays 100% EMPTY!) ----
    # Reuse 1 single star tile (H/V flipped automatically by TileSet!) across 4 positions = only 1 tile!
    for rep in range(4):
        ox = rep * 128
        full[50, ox + 10] = 15   # (x%8=2, y%8=2)
        full[53, ox + 45] = 15   # (x%8=5, y%8=5) -> H+V flip of (2,2)!
        full[50, ox + 85] = 15   # (x%8=5, y%8=2) -> H flip of (2,2)!
        full[53, ox + 106] = 15  # (x%8=2, y%8=5) -> V flip of (2,2)!

    # ---- 2. UPPER DISTANT BAND (y=56..95, rows 7..11): Distant Purple Spires + Sliced Outrun Sun! ----
    # Distant purple silhouette spires flanking the sun (only 2 unique tiles: roof-rim + solid violet body!)
    for rep in range(2):
        for sc in range(32):
            x0 = (rep * 32 + sc) * 8
            if 13 <= sc <= 18:  # keep sun window x=104..151 cleanly open!
                continue
            ht = [1, 2, 3, 2, 1, 2, 3, 2, 1, 2, 1, 1, 1, 0, 0, 0,
                  0, 0, 0, 1, 1, 2, 1, 2, 3, 2, 1, 2, 3, 2, 1, 1][sc]
            if ht == 0:
                continue
            y_top = 96 - ht * 8
            full[y_top:96, x0:x0 + 8] = 2          # dark purple-violet distant silhouette
            full[y_top, x0:x0 + 8] = 9             # subtle magenta horizon rim highlight

    # Glowing Scanline-Sliced Outrun / Vaporwave Retro Sun at x=128 & x=384 (r=22.0, center y=88 -> y=66..95!)
    # H-symmetric around x=128 -> TileSet(flips=True) reuses left/right halves (~10 tiles total!)
    sun_slices = {79, 83, 84, 88, 89, 92, 93, 95}  # classic horizontal scanline cutouts showing HDMA sky!
    for cx in (128, 384):
        cy = 88.0
        rad = 22.0
        for y in range(64, 96):
            if y in sun_slices:
                continue
            dy = y - cy
            if abs(dy) >= rad:
                continue
            hw = int(math.floor(math.sqrt(rad * rad - dy * dy)))
            if y < 72:
                c = 6       # blazing golden-yellow top dome
            elif y < 80:
                c = 7       # rich sunset orange
            elif y < 88:
                c = 8       # hot coral-pink
            else:
                c = 9       # deep neon magenta lower slices
            full[y, cx - hw:cx + hw] = c

    # ---- 3. FOREGROUND NEON SKYSCRAPERS (y=96..135, rows 12..16): 128px repeat, 3 twinkle window groups! ----
    # Shared roof/spire/body tile grammar keeps total grid strictly <= 62/64 tiles while preserving
    # alternating electric-cyan (4) & hot-magenta (5) neon trim + ALL 3 twinkling indices (10, 11, 12)!
    fg_spec = [
        # (ht_tiles, edge_col, has_spire)
        (2, 4, False),
        (4, 5, False),
        (5, 4, True),
        (3, 4, False),
        (2, 5, False),
        (4, 4, False),
        (5, 5, True),
        (3, 5, False),
        (2, 4, False),
        (3, 5, False),
        (5, 4, True),
        (4, 5, False),
        (2, 4, False),
        (3, 4, False),
        (4, 5, False),
        (2, 5, False),
    ]
    for rep in range(4):
        for sc, (ht, ecol, spire) in enumerate(fg_spec):
            x0 = (rep * 16 + sc) * 8
            y_top = 136 - ht * 8
            full[y_top:136, x0:x0 + 8] = 1
            full[y_top:136, x0] = ecol
            full[y_top:136, x0 + 7] = ecol
            # Roof tile (1 per edge_col = 2 tiles; spire tile = 2 tiles!)
            roof_win = 10 if ecol == 4 else 11
            if spire and y_top >= 96:
                full[y_top:y_top + 4, x0:x0 + 8] = 0
                full[y_top:y_top + 4, x0 + 3:x0 + 5] = ecol
                full[y_top, x0 + 3:x0 + 5] = 12   # TWINKLE_C gold rooftop beacon!
                full[y_top + 4, x0:x0 + 8] = ecol
                full[y_top + 5, x0 + 1:x0 + 7] = roof_win
                win_start = y_top + 8
            else:
                full[y_top, x0:x0 + 8] = ecol
                full[y_top + 1, x0 + 1:x0 + 7] = roof_win
                win_start = y_top + 8
                # Top-tile window pair so roof tiles look lit too!
                full[y_top + 4:y_top + 6, x0 + 2:x0 + 6] = 12 if (ecol == 4) else 10
            # Body tiles: 2 window-row tile variants per edge_col -> cycles ALL 3 twinkle groups (10, 11, 12)!
            #   Cyan-edge towers (4): alternate TWINKLE_A (10) & TWINKLE_C (12)
            #   Magenta-edge towers (5): alternate TWINKLE_B (11) & TWINKLE_C (12)
            for row_i, wy in enumerate(range(win_start, 136, 8)):
                wc_l = (10 if ecol == 4 else 11) if ((sc + row_i) % 2 == 0) else 12
                wc_r = 12 if ((sc + row_i) % 2 == 0) else (10 if ecol == 4 else 11)
                full[wy + 2:wy + 4, x0 + 2:x0 + 4] = wc_l
                full[wy + 2:wy + 4, x0 + 5:x0 + 6] = wc_r
                full[wy + 5:wy + 7, x0 + 2:x0 + 3] = wc_r
                full[wy + 5:wy + 7, x0 + 4:x0 + 6] = wc_l

    assert full[:48, :].max() == 0, "bg2_grid leaked into y=0..47 (Oscilloscope area)!"

    for l, c in enumerate(HZ_ROW_LINES):
        full[136 + l, :] = c
    full[FLOOR_Y0:FLOOR_Y0 + 64] = grid_floor_texture()
    # Populate offscreen rows 26..28 (y=208..231) with vaporwave bar glow swatches!
    for lvl, quad in enumerate(BAR_SWATCHES):
        for k, c in enumerate(quad):
            full[208 + lvl * 4 + k, :] = c
    ts = TileSet(flips=True)
    ents = ts.map_image(full, base=ENV_BASE, pal=0)
    assert len(ts.tiles) <= ENV_MAX_TILES, f"grid tiles {len(ts.tiles)} > {ENV_MAX_TILES}"
    tables = grid_vofs_tables()
    vofs = b"".join(struct.pack("<68H", *t) for t in tables)
    assert len(vofs) == 8 * 68 * 2
    skew = [int(round(256 * max(0, y - HZ_Y) / 67.0)) for y in range(TABLE_Y0, TABLE_Y0 + TABLE_N)]
    skew_bin = struct.pack("<68h", *skew)
    return ts.data(), map_bin_64x32(ents), pal_bin(GRID_PAL), vofs, skew_bin, len(ts.tiles)


# ---- v4 NEW: Wireframe Cyber-Mountain Horizon Ridge (Act I b3-6 & Act V, <=42 tiles @ char base 144!) ----
RIDGE_BASE = 144
RIDGE_MAX_TILES = 42
RIDGE_PAL = [
    INK[0],
    "#180A14",  # 1: deep dark plum-copper mountain fill
    "#28100C",  # 2: shadowed mountain facet
    COPPER[0],  # 3: dark burnt-copper ridge shadow
    COPPER[1],  # 4: mid copper wireframe facet
    COPPER[2],  # 5: bright copper ridge contour
    COPPER[3],  # 6: glowing orange-copper peak rim
    COPPER[4],  # 7: bright amber-gold peak highlight
    COPPER[5],  # 8: blazing pale-gold ridge glint
    CHROME[1], CHROME[2], CHROME[3], CHROME[4], CHROME[5], COPPER[6], WHITE,
]


def build_horizon_ridge():
    """Scrolling 512px seamless wireframe cyber-mountain ridge spanning y=96..151 (rows 12..18 ONLY!),
    strictly ZERO in rows 19..31 (y >= 152) so Act V Winamp Spectrum (rows 19..21, y=152..175) has
    ZERO tile collision or scrolling flicker! Fits in <= 42 4bpp tiles at BG2 char base 144."""
    H, W = 256, 512
    img = np.zeros((H, W), np.uint8)
    # 128px repeating mountain silhouette (4x across 512px) -> clean tile reuse!
    # Shifted up -16 px from v4 so baseline sits cleanly at y=151 (row 18 bottom) above Winamp row 19 (y=152)!
    def ridge_y(x_mod):
        # Piecewise-linear 45-deg & 2:1 peaks repeating smoothly every 128 px (y in [104..144])
        pts = [(0, 144), (24, 104), (48, 136), (64, 120), (80, 136), (96, 112), (120, 136), (128, 144)]
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            if x0 <= x_mod <= x1:
                t = (x_mod - x0) / (x1 - x0)
                return int(round(y0 + t * (y1 - y0)))
        return 144

    ys_ridge = [ridge_y(x % 128) for x in range(W)]
    for x in range(W):
        ry = ys_ridge[x]
        # Fill mountain body from ry down to y=151 (row 18 bottom) with dark copper silhouette + wireframe strata!
        for y in range(ry, 152):
            if y == ry:
                c = 7 if ry <= 116 else 6
            elif y == ry + 1:
                c = 5
            elif (y % 8) == 0:
                c = 4 if y >= 136 else 3  # horizontal wireframe strata lines!
            elif (x % 16) == 0:
                c = 3  # vertical wireframe ribs!
            else:
                c = 1
            img[y, x] = c
        # Crisp bright peak highlight pixel on exact local maxima
        if ry <= ys_ridge[(x - 1) % W] and ry <= ys_ridge[(x + 1) % W] and ry <= 120:
            img[ry, x] = 8
    # Baseline horizon glow strip at y=151 (strictly above row 19 y=152!)
    img[151, :] = 6
    assert img[152:, :].max() == 0, "bg2_horizon_ridge leaked into y >= 152 (Act V Winamp rows 19..21)!"
    ts = TileSet(flips=True)
    ents = ts.map_image(img, base=RIDGE_BASE, pal=0)
    assert len(ts.tiles) <= RIDGE_MAX_TILES, f"ridge tiles {len(ts.tiles)} > {RIDGE_MAX_TILES}"
    return ts.data(), map_bin_64x32(ents), pal_bin(RIDGE_PAL), len(ts.tiles)


# ---- v5 NEW: Full-Width 32-Band Winamp Spectrum Analyzer + Connected-Pixel Oscilloscope Palette ----
# Permanently resident at BG2 chars 217..231 (15 tiles = 480 B, BG2 Pal 1 = CGRAM 16..31)
# Harmonized w/ logo_pal.bin (idx 13 = dark ink, idx 14 = $7FFF pure white, idx 4..12 = gold/chrome/copper)!
WINAMP_PAL = [
    INK[0],      #  0: transparent
    "#105870",   #  1: Connected-pixel oscilloscope soft neon cyan/mint bloom halo
    "#38E8FF",   #  2: Connected-pixel oscilloscope bright electric cyan beam
    "#FFFFFF",   #  3: Connected-pixel oscilloscope white-hot core
    "#009838",   #  4: Winamp Bottom Tier — Deep Emerald
    "#00E050",   #  5: Winamp Bottom Tier — Classic Winamp Green
    "#60FF90",   #  6: Winamp Bottom Tier — Bright Mint-Green
    "#C8FF28",   #  7: Winamp Mid Tier — Electric Yellow-Green
    "#FFD800",   #  8: Winamp Mid Tier — Blazing Gold
    "#FF8800",   #  9: Winamp Mid Tier — Hot Amber
    "#FF3020",   # 10: Winamp Top Tier — Blazing Red-Orange
    "#FF1048",   # 11: Winamp Top Tier — Hot Crimson
    "#FF40B0",   # 12: Winamp Top Tier — Neon Magenta Peak
    "#101828",   # 13: Dark recessed LED scanline lip (matches logo_pal[13] = #080810!)
    "#FFFFFF",   # 14: Pure white-hot floating peak-hold cap ($7FFF, matches logo_pal[14]!)
    "#305880",   # 15: Crisp tracker/scope frame accent
]


def build_winamp_eq():
    """Build bg2_winamp_eq.bin (480 B = 15 4bpp tiles for BG2 chars 217..231) + bg2_winamp_pal.bin (32 B).
      - 217..220 (Bottom Tier, heights 2, 4, 6, 8 px): indices 4, 5, 6 (Emerald -> Green -> Mint)
      - 221..224 (Mid Tier,    heights 2, 4, 6, 8 px): indices 7, 8, 9 (Lime -> Gold -> Amber)
      - 225..228 (Top Tier,    heights 2, 4, 6, 8 px): indices 10, 11, 12 (Red-Orange -> Crimson -> Magenta)
      - 229..231 (Floating White-Hot Peak-Hold Cap, index 14 w/ index 13 shadow): bottom y=6..7, mid y=3..4, top y=0..1!
    Each 2px LED segment = 1px gleaming horizontally-beveled LED bar + 1px dark recessed scanline (idx 13),
    6px wide centered at x=1..6 (2px crisp gap between the 32 full-width columns!)."""
    tiles = []
    tiers = [(4, 5, 6), (7, 8, 9), (10, 11, 12)]
    for c0, c1, c2 in tiers:
        for h_px in (2, 4, 6, 8):
            t = np.zeros((8, 8), np.uint8)
            y_top = 8 - h_px
            # Draw crisp 2px LED segments from y_top down to y=7 (each pair: y_hi=lit bar, y_lo=dark scanline)
            for y_hi in range(y_top, 8, 2):
                # Smooth vertical gradient within the tile (higher segment = brighter!)
                is_crest = (y_hi == y_top)
                if y_hi <= 2 or is_crest:
                    # Bright upper / crest LED slice with glowing center highlight
                    t[y_hi, 1] = c0
                    t[y_hi, 2] = c1
                    t[y_hi, 3:5] = c2
                    t[y_hi, 5] = c1
                    t[y_hi, 6] = c0
                else:
                    # Rich lower LED slice
                    t[y_hi, 1] = c0
                    t[y_hi, 2:6] = c1
                    t[y_hi, 6] = c0
                # Crisp dark recessed LED scanline lip directly underneath (reads cleanly over bright horizons!)
                t[y_hi + 1, 1:7] = 13
            tiles.append(enc4(t))

    # 3 floating white-hot peak-hold cap positions (tiles 229, 230, 231)
    for y_cap in (6, 3, 0):
        t = np.zeros((8, 8), np.uint8)
        t[y_cap, 1:7] = 14        # pure white-hot $7FFF cap
        t[y_cap + 1, 1:7] = 13    # crisp dark shadow lip underneath
        tiles.append(enc4(t))

    assert len(tiles) == 15
    eq_bin = b"".join(tiles)
    assert len(eq_bin) == 480
    pal_b = pal_bin(WINAMP_PAL)
    assert len(pal_b) == 32
    return eq_bin, pal_b


# ---- Cold Clinical Ice-Cyan Blueprint Grid (transparent index 0 so Bar 23 Writing Bars shine through!) ----
BP_LIT = [
    rgb("#0C2240"),  # 1: faint deep-navy sub-grid
    rgb("#144470"),  # 2: 8px minor dotted ice-blue grid
    rgb("#2070A8"),  # 3: minor intersections
    rgb("#2EA8E0"),  # 4: 32px crisp ice-cyan major lines
    rgb("#58D0FF"),  # 5: major ruler dashes
    rgb("#90EEFF"),  # 6: reticle circles & corner ticks
    rgb("#D8FCFF"),  # 7: blazing ice-white major intersections
]


def dimc(c, f=0.40):
    return mix(INK[0], c, f)


BP_PAL = [INK[0]] + BP_LIT + [INK[0]] + [dimc(c) for c in BP_LIT]
BP_PAL_DIM = [INK[0]] + [dimc(c) for c in BP_LIT] + [INK[0]] + [dimc(c) for c in BP_LIT]


def build_blueprint():
    H, W = 256, 512
    # Index 0 = TRANSPARENT so CGRAM 0 (#06070F ink in Bar 21-22; live mint Writing Bars in Bar 23!) shows through!
    img = np.zeros((H, W), np.uint8)
    for y in range(H):
        for x in range(W):
            major_x, major_y = x % 32 == 0, y % 32 == 0
            minor_x, minor_y = x % 8 == 0, y % 8 == 0
            c = 0
            if minor_x and (y % 2 == 0):
                c = 2
            if minor_y and (x % 2 == 0):
                c = 2
            if minor_x and minor_y:
                c = 3
            if major_x or major_y:
                c = 4
                if (major_x and y % 4 == 0 and not major_y) or (major_y and x % 4 == 0 and not major_x):
                    c = 5
            if major_x and major_y:
                c = 7
            elif (major_x and (y % 32 in (1, 31))) or (major_y and (x % 32 in (1, 31))):
                c = 6
            img[y, x] = c
    # v12 clean CAD blueprint grid (wandering circular crosshairs removed per #808 so T-800 HUD stays spotless!)
    ts = TileSet(flips=True)
    ents = ts.map_image(img, base=ENV_BASE, pal=0)
    assert len(ts.tiles) <= ENV_MAX_TILES, len(ts.tiles)
    return ts.data(), map_bin_64x32(ents), pal_bin(BP_PAL), pal_bin(BP_PAL_DIM), len(ts.tiles)


# =====================================================================================
# QC rendering (everything decoded back from out/*.bin — strict round-trip verification)
# =====================================================================================
def rgba_from_idx(idx, pal, transparent0=True):
    p = np.array(pal, np.uint8)
    rgbimg = p[idx]
    a = np.where((idx == 0) if transparent0 else np.zeros_like(idx, bool), 0, 255).astype(np.uint8)
    return np.dstack([rgbimg, a])


def over(bg, fg):
    a = fg[..., 3:4] / 255.0
    return (bg[..., :3] * (1 - a) + fg[..., :3] * a).astype(np.uint8)


def up(img, s):
    return np.repeat(np.repeat(img, s, axis=0), s, axis=1)


def solid(h, w, c):
    return np.tile(np.array(rgb(c), np.uint8), (h, w, 1))


def vgrad(h, w, stops):
    out = np.zeros((h, w, 3), np.uint8)
    for y in range(h):
        t = y / max(1, h - 1)
        for i in range(len(stops) - 1):
            if stops[i][0] <= t <= stops[i + 1][0]:
                f = (t - stops[i][0]) / max(1e-6, stops[i + 1][0] - stops[i][0])
                out[y, :] = np.array(mix(stops[i][1], stops[i + 1][1], f), np.uint8)
                break
    return out


def label(img, text, h=22, bg=(20, 20, 24)):
    W = img.shape[1]
    bar = Image.new("RGB", (W, h), bg)
    ImageDraw.Draw(bar).text((6, 5), text, fill=(230, 230, 230))
    return np.vstack([np.asarray(bar), img])


def vstack(imgs, pad=6, bg=(40, 40, 46)):
    W = max(i.shape[1] for i in imgs)
    parts = []
    for i in imgs:
        if i.shape[1] < W:
            i = np.hstack([i, np.tile(np.array(bg, np.uint8), (i.shape[0], W - i.shape[1], 1))])
        parts.append(i)
        parts.append(np.tile(np.array(bg, np.uint8), (pad, W, 1)))
    return np.vstack(parts[:-1])


def hstack(imgs, pad=6, bg=(40, 40, 46)):
    H = max(i.shape[0] for i in imgs)
    parts = []
    for i in imgs:
        if i.shape[0] < H:
            i = np.vstack([i, np.tile(np.array(bg, np.uint8), (H - i.shape[0], i.shape[1], 1))])
        parts.append(i)
        parts.append(np.tile(np.array(bg, np.uint8), (H, pad, 1)))
    return np.hstack(parts[:-1])


def save(img, name):
    RENDERS.mkdir(parents=True, exist_ok=True)
    p = RENDERS / name
    Image.fromarray(img).save(p)
    return p


def rd(name):
    return (OUT / name).read_bytes()


SKY_ACT1 = [(0.0, INK[0]), (0.45, INK[1]), (0.78, COPPER[0]), (0.97, COPPER[2]), (1.0, COPPER[3])]


def mock_writing_bars(h, w):
    """Simulated mint MinGRU Writing Bars backdrop (64 hidden units, 3 lines each)."""
    rng = np.random.default_rng(42)
    out = np.zeros((h, w, 3), np.uint8)
    for y in range(h):
        band = y // 3
        val = 0.5 + 0.5 * math.sin(band * 0.75) * math.cos(band * 0.31)
        if band == 12:
            c = rgb(WHITE)
        else:
            u = min(3.0, max(0.0, val * 3.2 + rng.uniform(-0.2, 0.2)))
            c = ramp_at([INK[0]] + MINT, u)
        out[y, :] = np.array(c, np.uint8)
    return out


def logo_layer():
    tiles = dec_tiles(rd("logo_tiles.bin"))
    ents = struct.unpack("<160H", rd("logo_map.bin"))
    idx, palsel = render_map(ents, tiles, 0, 32, 5)
    assert (palsel == 1).all()
    pal = pal_from_bin(rd("logo_pal.bin"))
    cop = struct.unpack("<256H", rd("hdma_logo_copper.bin"))
    return idx, pal, cop


def draw_logo_on(bg, y0, frame=None, wave_amp=0.0, wave_phase=0.0):
    idx, pal, cop = logo_layer()
    out = bg.copy()
    H, W = idx.shape
    for y in range(H):
        sy = y0 + y
        p = list(pal)
        if frame is not None:
            k = ((sy + frame) & 63) * 4
            for j in range(4):
                p[1 + j] = from555(cop[k + j])
        off = int(round(wave_amp * math.sin(2 * math.pi * (y / 40.0) + wave_phase)))
        row = np.roll(idx[y], off)
        rgba = rgba_from_idx(row[None, :], p)
        out[sy:sy + 1] = over(out[sy:sy + 1], rgba)
    return out


def qc_logo():
    idx, pal, cop = logo_layer()
    a = up(over(solid(40, 256, INK[0]), rgba_from_idx(idx, pal)), 4)
    strips = [label(a, "logo static palette over ink #06070F (x4)")]
    bg = vgrad(56, 256, SKY_ACT1[:3])
    b = draw_logo_on(bg, 8, frame=4)
    strips.append(label(up(b, 4), "copper HDMA over 17-20 (frame 4) on Act-I sky (x4)"))
    frames = []
    for f in (0, 6, 12, 18, 24):
        frames.append(up(draw_logo_on(solid(56, 256, INK[0]), 8, frame=f, wave_amp=0), 2))
    strips.append(label(vstack(frames, pad=2), "copper sweep frames 0/6/12/18/24 over ink (x2)"))
    w = draw_logo_on(vgrad(56, 256, SKY_ACT1[:3]), 8, frame=14, wave_amp=4, wave_phase=1.0)
    strips.append(label(up(w, 4), "flag-wave BG2HOFS +-4 + copper (x4)"))
    tiles = dec_tiles(rd("logo_tiles.bin"))
    sw = np.zeros((20, 16 * 20, 3), np.uint8)
    for i, c in enumerate(pal):
        sw[:, i * 20:i * 20 + 19] = c
    copv = np.zeros((64, 4 * 12, 3), np.uint8)
    for l in range(64):
        for j in range(4):
            copv[l, j * 12:j * 12 + 11] = from555(cop[l * 4 + j])
    strips.append(label(hstack([up(sw, 2), up(copv, 2)]),
                        f"logo_pal 16..31  |  hdma_logo_copper 64x4  |  {len(tiles)}/160 tiles"))
    return save(vstack(strips), "2d_logo.png")


def qc_odometer():
    data = rd("oam_odometer.bin")
    sheet = tiles_to_sheet(data)
    objpal = pal_from_bin(rd("obj_pal.bin"))
    p5 = objpal[16:32]
    p4 = objpal[0:16]
    band = tiles_to_sheet(rd("oam_band3.bin"))
    ul = band[0:8, 48:56]

    def digit(d):
        r, c = d // 4, d % 4
        return sheet[r * 32:r * 32 + 32, c * 32:c * 32 + 32]

    img = solid(32, 11 * 34, INK[1])
    for d in range(11):
        img[:, d * 34:d * 34 + 32] = over(img[:, d * 34:d * 34 + 32], rgba_from_idx(digit(d), p5))
    strips = [label(up(img, 4), "odometer digits 0-9 + blank (pal 5), decoded from oam_odometer.bin (x4)")]
    years = []
    for yr in ("1975", "1994", "1996", "1993", "2026"):
        im = vgrad(44, 4 * 32 + 8, [(0, COPPER[0]), (0.6, COPPER[2]), (1.0, INK[1])])
        for i, ch in enumerate(yr):
            x = 4 + i * 32
            im[2:34, x:x + 32] = over(im[2:34, x:x + 32], rgba_from_idx(digit(int(ch)), p5))
            for k in range(4):
                xx = x + k * 8
                im[35:43, xx:xx + 8] = over(im[35:43, xx:xx + 8], rgba_from_idx(ul, p4))
        years.append(up(im, 3))
    strips.append(label(hstack(years[:3]), "years in scroll band over copper horizon + mint underline tile 198 (x3)"))
    strips.append(label(hstack(years[3:]), "1993 / 2026"))
    rollim = []
    for off in (0, 8, 16, 24):
        im = solid(32, 32, INK[1])
        comb = np.vstack([digit(4), digit(5)])[off:off + 32]
        im = over(im, rgba_from_idx(comb, p5))
        rollim.append(up(im, 4))
    strips.append(label(hstack(rollim), "roll 4->5 (window clip) offsets 0/8/16/24 (x4)"))
    return save(vstack(strips), "2d_odometer.png")


GREETS = "GREETINGS TO NEWELL 75 * BAYER 73 * ARGONAUT 93 *"


def font16_sheet():
    return tiles_to_sheet(rd("oam_font16.bin"))


def draw_font16(text, sheet, cmap, img, x0, y0, pal_for_line, sine=None):
    for i, ch in enumerate(text):
        t = cmap[ch]["tile"]
        r, c = t // 16, t % 16
        g = sheet[r * 8:r * 8 + 16, c * 8:c * 8 + 16]
        x = x0 + i * 16
        yy = y0 + (int(round(sine(x))) if sine else 0)
        for ly in range(16):
            sy = yy + ly
            if not (0 <= sy < img.shape[0]):
                continue
            xs0, xs1 = max(0, x), min(img.shape[1], x + 16)
            if xs1 <= xs0:
                continue
            seg = g[ly:ly + 1, xs0 - x:xs1 - x]
            img[sy:sy + 1, xs0:xs1] = over(img[sy:sy + 1, xs0:xs1], rgba_from_idx(seg, pal_for_line(sy)))


def qc_fonts():
    sheet = font16_sheet()
    cmap = json.loads(rd("font16_charmap.json"))
    objpal = pal_from_bin(rd("obj_pal.bin"))
    p6 = objpal[32:48]
    grad = struct.unpack("<224H", rd("hdma_scroller_grad.bin"))

    def pal_line(sy, y_band0):
        l = sy - y_band0
        p = list(p6)
        if 0 <= l < 32:
            for j in range(7):
                p[1 + j] = from555(grad[l * 7 + j])
        return p

    strips = []
    cs = "".join(FONT16_ORDER)
    img = solid(20, 40 * 16 + 8, INK[1])
    draw_font16(cs, sheet, cmap, img, 4, 2, lambda sy: p6)
    strips.append(label(up(img, 2), "font16 full 40-glyph charset (static pal 6, x2)"))
    lines = [GREETS[i:i + 16] for i in range(0, len(GREETS), 16)]
    for ln in lines:
        im = vgrad(32, 256, [(0, COPPER[1]), (1, INK[1])])
        draw_font16(ln, sheet, cmap, im, 0, 8, lambda sy: pal_line(sy, 0))
        strips.append(label(up(im, 4), f"greets w/ hdma_scroller_grad: '{ln}' (x4)"))
    band = vgrad(32, 256, [(0, COPPER[2]), (0.4, COPPER[1]), (1, INK[1])])
    draw_font16(GREETS[:17], sheet, cmap, band, -5, 8, lambda sy: pal_line(sy, 0),
                sine=lambda x: 7 * math.sin(2 * math.pi * x / 160.0))
    strips.append(label(up(band, 4), "sine scroller frame (+-7 px) in scroll band y=176..207 (x4)"))
    # font8
    lay = json.loads(rd("oam_band3_layout.json"))
    bandt = tiles_to_sheet(rd("oam_band3.bin"))
    p7 = objpal[48:64]
    f8 = lay["font8"]["tiles"]

    def draw8(text, img, x0, y0):
        for i, ch in enumerate(text):
            if ch == " ":
                continue
            n = f8[ch] - 192
            g = bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]
            x = x0 + i * 8
            img[y0:y0 + 8, x:x + 8] = over(img[y0:y0 + 8, x:x + 8], rgba_from_idx(g, p7))

    rows8 = []
    for name, bgimg in [("ink #06070F", solid(52, 216, INK[0])), ("live mint Writing Bars", mock_writing_bars(52, 216))]:
        im = bgimg.copy()
        draw8("WRITING BARS 01-11", im, 4, 4)
        draw8("WRITING BARS 12-19", im, 4, 16)
        draw8("WRITING BARS 24-37", im, 4, 28)
        draw8("ABCDEFGHIJKLMNOPQRSTUVWXYZ", im, 4, 40)
        rows8.append(up(im, 4))
    strips.append(label(hstack(rows8), "font8 mint tracker captions (pal 7) over ink AND over live mint Writing Bars (x4)"))
    im = solid(12, 216, INK[0])
    draw8("0123456789 - . + : / *", im, 4, 2)
    strips.append(label(up(im, 4), "font8 digits & punctuation incl. '+' (x4)"))
    return save(vstack(strips), "2d_fonts.png")


def qc_sparks():
    bandt = tiles_to_sheet(rd("oam_band3.bin"))
    objpal = pal_from_bin(rd("obj_pal.bin"))
    p4 = objpal[0:16]
    p7 = objpal[48:64]
    sparks = tiles_to_sheet(rd("oam_sparks.bin"), cols=11)
    lay = json.loads(rd("oam_band3_layout.json"))
    for i, t in enumerate(lay["files"]["oam_sparks.bin"]["obj_tiles"]):
        n = t - 192
        assert (sparks[0:8, i * 8:i * 8 + 8] == bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]).all()
    strips = []
    # Render band3 using true per-tile palettes (pal 4 for shadow/sparks/underline, pal 7 for font8!)
    pal4_set = set(lay["files"]["oam_sparks.bin"]["obj_tiles"])
    whole = solid(32, 128, INK[1])
    for n in range(64):
        r, c = (n // 16) * 8, (n % 16) * 8
        g = bandt[r:r + 8, c:c + 8]
        p = p4 if (192 + n) in pal4_set else p7
        whole[r:r + 8, c:c + 8] = over(whole[r:r + 8, c:c + 8], rgba_from_idx(g, p))
    strips.append(label(up(whole, 4), "oam_band3.bin tiles 192..255 (shadow/sparks/underline w/ pal 4; font8 w/ pal 7) x4"))
    floor = vgrad(32, 64, [(0, COPPER[2]), (1, COPPER[1])])
    sh = bandt[0:16, 0:32]
    res = floor.astype(np.int16).copy()
    for y in range(16):
        for x in range(32):
            c = sh[y, x]
            if c:
                res[8 + y, 16 + x] -= np.array(p4[c], np.int16)
    res = np.clip(res, 0, 255).astype(np.uint8)
    sp = [up(over(solid(8, 8, INK[0]), rgba_from_idx(bandt[0:8, n * 8:n * 8 + 8], p4)), 8) for n in (4, 5, 6)]
    strips.append(label(hstack([up(res, 4)] + sp),
                        "shadow 32x16 (colour-math SUBTRACT on copper floor) | spark f0 | spark f1 | underline (x8)"))
    im = solid(48, 96, INK[0])
    rng = np.random.default_rng(3)
    for k in range(14):
        n = 4 + (k % 2)
        g = bandt[0:8, n * 8:n * 8 + 8]
        x, y = int(10 + k * 5 + rng.integers(-3, 4)), int(38 - k * 2.4 + rng.integers(-3, 3))
        im[y:y + 8, x:x + 8] = over(im[y:y + 8, x:x + 8], rgba_from_idx(g, p4))
    strips.append(label(up(im, 4), "mint note-spark trail mock (x4)"))
    return save(vstack(strips), "2d_sparks.png")


def env_layer(name):
    tiles = dec_tiles(rd(f"bg2_{name}.bin"))
    ents = unmap_64x32(rd(f"bg2_{name}_map.bin"))
    idx, pals = render_map(ents, tiles, ENV_BASE, 64, 32)
    assert (pals == 0).all()
    pal = pal_from_bin(rd(f"bg2_{name}_pal.bin"))
    return idx, pal, len(tiles)


def qc_stars():
    idx, pal, n = env_layer("stars")
    full = over(solid(256, 512, INK[0]), rgba_from_idx(idx, pal))
    full[80:81, :] = (60, 30, 30)
    full[160:161, :] = (60, 30, 30)
    strips = [label(up(full, 2), f"bg2_stars 64x32 map, {n} tiles (rows 0-9 far / 10-19 mid / 20-31 near) x2")]
    hofs = [0, 37, 90]
    views = []
    for title, bg in [("over ink #06070F", solid(192, 256, INK[0])),
                      ("over Act-I copper sky", vgrad(192, 256, SKY_ACT1))]:
        scr = bg.copy()
        for sy in range(16, 208):
            r = sy // 8
            b = 0 if r < 10 else 1 if r < 20 else 2
            row = np.roll(idx[sy], -hofs[b])[:256]
            scr[sy - 16:sy - 15] = over(scr[sy - 16:sy - 15], rgba_from_idx(row[None, :], pal))
        views.append(label(up(scr, 2), f"visible 256x192 {title} (x2)"))
    strips.append(hstack(views))
    return save(vstack(strips), "2d_bg2_stars.png")


def grid_screen(idx, pal, vofs_all, phase, skew=None, vel=0, snes_2line=True):
    """Simulate y=16..207 with BG2VOFS HDMA (y>=140) and colour-math ADD on the backdrop.
    snes_2line=True simulates the exact wram_engine.asm .h_trench loop (34 bands x 2 lines reading
    even indices, plus SNES PPU +1 scanline VOFS offset)!
    """
    sky = vgrad(124, 256, [(0, INK[0]), (0.55, INK[1]), (0.88, COPPER[0]), (1.0, COPPER[1])])
    flo = vgrad(68, 256, [(0, COPPER[0]), (0.25, INK[1]), (1.0, INK[0])])
    back = np.vstack([sky, flo])
    out = back.copy()
    for sy in range(16, 208):
        if sy < TABLE_Y0:
            v = 0x01FF if snes_2line else 0
            h = 0
        else:
            idx_i = ((sy - TABLE_Y0) & ~1) if snes_2line else (sy - TABLE_Y0)
            v = vofs_all[phase][idx_i]
            h = ((vel * skew[idx_i]) >> 8) if skew is not None else 0
        line = (sy + (1 if snes_2line else 0) + v) & 255
        row = np.roll(idx[line], -h)[:256]
        add = np.array(pal, np.int16)[row]
        add[row == 0] = 0
        out[sy - 16] = np.clip(back[sy - 16].astype(np.int16) + add, 0, 255).astype(np.uint8)
    return out


def qc_grid():
    idx, pal, n = env_layer("grid")
    vofs = rd("hdma_trench_vofs.bin")
    tables = [struct.unpack("<68H", vofs[p * 136:(p + 1) * 136]) for p in range(8)]
    skew = struct.unpack("<68h", rd("trench_skew_q88.bin"))
    strips = []
    raw = over(solid(120, 512, INK[0]), rgba_from_idx(idx[136:256], pal))
    strips.append(label(up(raw, 2), f"bg2_grid map rows 17-31 raw (incl. bar swatches rows 26-28), {n}/64 tiles (x2)"))
    frames = [up(grid_screen(idx, pal, tables, p, snes_2line=True)[110:], 2) for p in (0, 2, 4, 6)]
    strips.append(label(vstack([hstack(frames[:2]), hstack(frames[2:])], pad=4),
                        "SNES 2-line .h_trench sim: phases 0/2/4/6, colour-math add (y=126..207, x2)"))
    full_2l = label(up(grid_screen(idx, pal, tables, 3, snes_2line=True), 2), "SNES 2-line .h_trench full screen (ph 3, x2)")
    full_1l = label(up(grid_screen(idx, pal, tables, 3, snes_2line=False), 2), "1-line HDMA full screen (ph 3, x2)")
    strips.append(hstack([full_2l, full_1l]))
    bank = grid_screen(idx, pal, tables, 5, skew=skew, vel=60, snes_2line=True)
    strips.append(label(up(bank[110:], 3), "banking: HOFS = 60*trench_skew_q88>>8 (x3)"))
    return save(vstack(strips), "2d_bg2_grid.png")


def qc_blueprint():
    idx, pal, n = env_layer("blueprint")
    dim = pal_from_bin(rd("bg2_blueprint_pal_dim.bin"))
    # View 1: Bar 22 MRI scan laser (lit above / dim below, over #06070F ink)
    scr = solid(192, 256, INK[0])
    scan = 100
    for sy in range(192):
        p = pal if sy < scan else dim
        scr[sy:sy + 1] = over(scr[sy:sy + 1], rgba_from_idx(idx[(sy + 16) & 255, :256][None, :], p, transparent0=True))
    for k, c in zip((scan - 1, scan, scan + 1), (COPPER[5], WHITE, COPPER[5])):
        scr[k, :] = rgb(c)
    # View 2: Bar 23 Freeze-Beat #2 (dim blueprint OVER live mint Writing Bars — verifies transparent index 0!)
    wb = mock_writing_bars(192, 256)
    scr23 = over(wb, rgba_from_idx(idx[16:208, :256], dim, transparent0=True))
    raw = over(solid(256, 512, INK[0]), rgba_from_idx(idx, pal, transparent0=True))
    strips = [
        label(up(raw, 2), f"bg2_blueprint 64x32 over ink, {n} tiles (index 0 transparent!) x2"),
        hstack([
            label(up(scr, 2), "Bar 22 MRI scan: lit above / dim below laser (x2)"),
            label(up(scr23, 2), "Bar 23 Freeze-Beat #2: dim blueprint over Writing Bars (x2)"),
        ]),
    ]
    return save(vstack(strips), "2d_bg2_blueprint.png")


def qc_mockups():
    # Act I cracktro layout
    scr = np.zeros((224, 256, 3), np.uint8)
    scr[16:208] = vgrad(192, 256, [(0, INK[0]), (0.4, INK[1]), (0.8, COPPER[0]), (0.995, COPPER[2]), (1, COPPER[3])])
    scr = draw_logo_on(scr, 16, frame=4)
    scr[48:176, 48:208] = (scr[48:176, 48:208] * 0.55).astype(np.uint8)
    objpal = pal_from_bin(rd("obj_pal.bin"))
    sheet = tiles_to_sheet(rd("oam_odometer.bin"))
    bandt = tiles_to_sheet(rd("oam_band3.bin"))
    lay = json.loads(rd("oam_band3_layout.json"))
    x0 = 64
    for i, ch in enumerate("1975"):
        d = int(ch)
        g = sheet[(d // 4) * 32:(d // 4) * 32 + 32, (d % 4) * 32:(d % 4) * 32 + 32]
        x = x0 + i * 32
        scr[174:206, x:x + 32] = over(scr[174:206, x:x + 32], rgba_from_idx(g, objpal[16:32]))
        for k in range(4):
            scr[205:208, x + k * 8:x + k * 8 + 8] = over(scr[205:208, x + k * 8:x + k * 8 + 8],
                                                         rgba_from_idx(bandt[0:3, 48:56], objpal[0:16]))
    f8 = lay["font8"]["tiles"]
    for i, ch in enumerate("WRITING BARS 01-11"):
        if ch == " ":
            continue
        n = f8[ch] - 192
        g = bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]
        scr[162:170, 52 + i * 8:60 + i * 8] = over(scr[162:170, 52 + i * 8:60 + i * 8], rgba_from_idx(g, objpal[48:64]))
    a1 = label(up(scr, 3), "MOCK Act I: logo + copper, dimmed 3D window, 1975 odometer + underline, caption (x3)")
    # Act V greets layout
    scr5 = np.zeros((224, 256, 3), np.uint8)
    scr5[16:208] = vgrad(192, 256, [(0, INK[0]), (0.45, INK[1]), (0.8, COPPER[0]), (0.995, COPPER[2]), (1, COPPER[3])])
    scr5 = draw_logo_on(scr5, 16, frame=14, wave_amp=3, wave_phase=2.0)
    scr5[48:176, 48:208] = (scr5[48:176, 48:208] * 0.55).astype(np.uint8)
    fsheet = font16_sheet()
    cmap = json.loads(rd("font16_charmap.json"))
    grad = struct.unpack("<224H", rd("hdma_scroller_grad.bin"))

    def pl(sy):
        p = list(objpal[32:48])
        l = sy - 176
        if 0 <= l < 32:
            for j in range(7):
                p[1 + j] = from555(grad[l * 7 + j])
        return p

    draw_font16(GREETS[:17], fsheet, cmap, scr5, -9, 184, pl, sine=lambda x: 8 * math.sin(2 * math.pi * (x + 30) / 150.0))
    scr5[:16] = 0
    scr5[208:] = 0
    a5 = label(up(scr5, 3), "MOCK Act V: logo flag-wave + 16x16 sine scroller with HDMA copper->gold (x3)")
    return save(hstack([a1, a5]), "2d_mockups.png")


def qc_v4_visualizer():
    """Round-trip visual QC of v4.2 sleek borderless glowing laser-needle + plasma-orb visualizer!"""
    bandt = tiles_to_sheet(rd("oam_band3.bin"))

    def tile_at(obj_id):
        n = obj_id - 192
        return bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]

    # 1. Zoomed x8 strip of raw tiles 245..255 in Electric Cyan & Molten Gold
    p_cyan = [rgb(c) for c in [INK[0], "#0A2868", "#1068C8", "#18B4F0", "#30F0E8", "#98FFFF", "#DCFFFF", WHITE, INK[0]] + [INK[0]] * 7]
    strip = solid(12, 11 * 10 + 4, INK[0])
    for i, tid in enumerate(range(245, 256)):
        strip[2:10, 2 + i * 10:10 + i * 10] = over(strip[2:10, 2 + i * 10:10 + i * 10], rgba_from_idx(tile_at(tid), p_cyan))
    top_strip = label(up(strip, 6), "v4.2 Raw Tiles 245..255 (245-250 laser tips, 251 stem, 252 plasma orb, 253 star peak, 254-255 T-800 HUD) x6")

    # 2. Full 256x64 live visualizer band mock across all 4 Act palettes:
    #    - 18-orb glowing 60 Hz Sine-Wave Laser Oscilloscope + trailing Note-Comet across center!
    #    - Flanking Left (V0..V3) & Right (V4..V7) 24px tall Laser-Needle Spectrum Wings + floating Star-Spark Peaks!
    act_pals = [
        ("Act I Molten Gold/Cyan", [INK[0], "#4A1806", "#98340C", "#E86814", "#FFA838", "#FFE088", "#FFF4C8", WHITE, INK[0]] + [INK[0]] * 7),
        ("Act II Electric Cyan/Violet", [INK[0], "#141C68", "#2058D8", "#18B4F8", "#30F0E8", "#A0FFFF", "#E0FFFF", WHITE, INK[0]] + [INK[0]] * 7),
        ("Act III Cyberdyne Crimson/Ice", [INK[0], "#380818", "#981028", "#E82040", "#FF5868", "#FFA8B0", "#FFE4E8", WHITE, INK[0]] + [INK[0]] * 7),
        ("Act IV Prismatic Rainbow", [INK[0], "#281468", "#8828D8", "#E838B0", "#FF8838", "#FFE060", "#B0FFFF", WHITE, INK[0]] + [INK[0]] * 7),
    ]
    heights_l = [20, 14, 17, 22]
    heights_r = [23, 16, 11, 13]
    mocks = []
    for nm, pal_hex in act_pals:
        p = [rgb(c) for c in pal_hex]
        im = vgrad(56, 256, [(0, INK[0]), (0.7, "#0B1024"), (1.0, INK[0])])

        def draw_needle(x, h):
            # Stack full 8px stems (tile 251) from baseline y=52 upward + tapered spearhead tip (245..250)!
            rem = h
            y_bot = 52
            while rem >= 8:
                y0 = y_bot - 8
                im[y0:y_bot, x:x + 8] = over(im[y0:y_bot, x:x + 8], rgba_from_idx(tile_at(251), p))
                y_bot -= 8
                rem -= 8
            if rem >= 2:
                tip_tid = 245 + (rem - 2)
                y0 = y_bot - 8
                im[y0:y_bot, x:x + 8] = over(im[y0:y_bot, x:x + 8], rgba_from_idx(tile_at(tip_tid), p))
            # Floating gravity-eased phosphor star-spark peak above tip!
            py = max(2, 52 - h - 9)
            im[py:py + 8, x:x + 8] = over(im[py:py + 8, x:x + 8], rgba_from_idx(tile_at(253), p))

        for i, h in enumerate(heights_l):
            draw_needle(6 + i * 10, h)
        for i, h in enumerate(heights_r):
            draw_needle(210 + i * 10, h)

        # Flowing 18-orb glowing Sine-Wave Laser Oscilloscope across x=52..196!
        for k in range(18):
            ox = 52 + k * 8
            oy = int(round(26 + 11 * math.sin(k * 0.55) * math.sin(k * 0.18 + 0.4)))
            tid = 252 if (k % 2 == 0) else 253
            im[oy:oy + 8, ox:ox + 8] = over(im[oy:oy + 8, ox:ox + 8], rgba_from_idx(tile_at(tid), p))
        # Blazing pitch-tracked Note-Comet + trailing sparks at top!
        for cx, cy, tid in [(136, 6, 252), (129, 7, 253), (122, 8, 253)]:
            im[cy:cy + 8, cx:cx + 8] = over(im[cy:cy + 8, cx:cx + 8], rgba_from_idx(tile_at(tid), p))

        mocks.append(label(up(im, 2), f"v4.2 Live Visualizer Mock — {nm} (x2)"))

    grid2 = vstack([hstack(mocks[:2]), hstack(mocks[2:])])
    return save(vstack([top_strip, grid2]), "2d_v4_visualizer_preview.png")


def qc_v5_winamp_tracker():
    """Round-trip visual QC of v5 Full-Width 32-Band Winamp Spectrum + 96x16 Connected-Pixel
    Oscilloscope + Live 4-Ch ProTracker Tape — decoded from bg2_winamp_eq.bin & bg2_winamp_pal.bin!"""
    eq_raw = rd("bg2_winamp_eq.bin")
    eq_tiles = [dec4(eq_raw[i:i + 32]) for i in range(0, len(eq_raw), 32)]
    w_pal = pal_from_bin(rd("bg2_winamp_pal.bin"))
    l_pal = pal_from_bin(rd("logo_pal.bin"))
    bandt = tiles_to_sheet(rd("oam_band3.bin"))
    objpal = pal_from_bin(rd("obj_pal.bin"))
    lay = json.loads(rd("oam_band3_layout.json"))
    f8 = lay["font8"]["tiles"]

    # 1. Zoomed x6 strip of all 15 Winamp tiles in BOTH Winamp Classic & Logo Copper-Chrome palettes!
    strips = []
    for nm, pal in [("Classic Winamp Pal (bg2_winamp_pal.bin, Acts b7-31)", w_pal),
                    ("Logo Copper-Chrome Pal (logo_pal.bin, Acts b3-6 & b32-36)", l_pal)]:
        st = solid(12, 15 * 10 + 4, INK[0])
        for i, t in enumerate(eq_tiles):
            st[2:10, 2 + i * 10:10 + i * 10] = over(st[2:10, 2 + i * 10:10 + i * 10], rgba_from_idx(t, pal))
        strips.append(label(up(st, 4), f"bg2_winamp_eq.bin (15 tiles: 217..231) — {nm} x4"))

    # Helper to draw realistic 32-band pitch-tracked Winamp spectrum at bottom (y=168..191 of 192px visible)
    def draw_winamp_32(scr, pal, y0=168):
        # Realistic FFT-style 32-band profile: big sub-bass wall (0..5), warm bass/arp (6..11),
        # tall pitch-tracked Lead mountain around band 17 (12..22), crisp snare/hat sparkle (23..31)!
        heights = [
            22, 24, 20, 16, 14, 12,   # sub-bass kick+bass wall
            10, 12, 14, 12, 10, 8,    # bass harmonics + arp
            10, 12, 16, 20, 24, 22, 18, 14, 12, 10, 8,  # pitch-tracked Lead mountain!
            10, 14, 18, 16, 12, 14, 10, 8, 6,           # snare + hi-hat sizzle
        ]
        peaks = [min(24, h + (2 if i % 3 == 0 else 4 if i % 5 == 0 else 0)) for i, h in enumerate(heights)]
        for col_i, (h, pk) in enumerate(zip(heights, peaks)):
            x = col_i * 8
            # 3 stacked rows: row 2 (bottom, tier 0: 0..3), row 1 (mid, tier 1: 4..7), row 0 (top, tier 2: 8..11)
            for tier, row_idx in ((0, 2), (1, 1), (2, 0)):
                seg = h - tier * 8
                y = y0 + row_idx * 8
                if seg >= 2:
                    t_idx = tier * 4 + min(3, (seg - 2) // 2)
                    scr[y:y + 8, x:x + 8] = over(scr[y:y + 8, x:x + 8], rgba_from_idx(eq_tiles[t_idx], pal))
            # Floating white-hot peak cap if peak > h (or at crest)
            if pk > h and pk <= 24:
                p_tier = min(2, (pk - 1) // 8)
                p_rem = pk - p_tier * 8  # 1..8
                p_tile = 12 if p_rem <= 3 else 13 if p_rem <= 6 else 14
                py = y0 + (2 - p_tier) * 8
                scr[py:py + 8, x:x + 8] = over(scr[py:py + 8, x:x + 8], rgba_from_idx(eq_tiles[p_tile], pal))

    # Helper to simulate the 96x16 Connected-Pixel 60 Hz Winamp Oscilloscope (indices 1..3 of bg2_winamp_pal!)
    def draw_scope_96x16(scr, pal, x0=148, y0=4):
        sc_idx = np.zeros((16, 96), np.uint8)
        prev_y = 8
        for x in range(96):
            # Expressive multi-harmonic synth wave modulated by live lead_pitch + bass!
            val = 6.2 * math.sin(x * 0.24) * math.cos(x * 0.045) + 2.2 * math.sin(x * 0.58 + 0.8)
            cy = int(max(1, min(14, round(7.5 + val))))
            ya, yb = min(prev_y, cy), max(prev_y, cy)
            for yy in range(ya, yb + 1):
                if yy > 0 and sc_idx[yy - 1, x] == 0:
                    sc_idx[yy - 1, x] = 1
                if yy < 15 and sc_idx[yy + 1, x] == 0:
                    sc_idx[yy + 1, x] = 1
                sc_idx[yy, x] = 3 if (yy == cy) else 2
            prev_y = cy
        # Dark recessed oscilloscope glass backing + crisp frame border (idx 15)
        scr[y0:y0 + 16, x0:x0 + 96] = (scr[y0:y0 + 16, x0:x0 + 96] * 0.35).astype(np.uint8)
        scr[y0:y0 + 16, x0:x0 + 96] = over(scr[y0:y0 + 16, x0:x0 + 96], rgba_from_idx(sc_idx, pal))

    def draw_tracker_row(scr, txt, x0, y0, pal_16):
        for i, ch in enumerate(txt):
            if ch == " ":
                continue
            n = f8[ch] - 192
            g = bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]
            scr[y0:y0 + 8, x0 + i * 8:x0 + i * 8 + 8] = over(scr[y0:y0 + 8, x0 + i * 8:x0 + i * 8 + 8], rgba_from_idx(g, pal_16))

    # 2. Full 256x192 Mockup A: Non-Logo Act (Act III Cyberdyne / Act II Arcade) —
    #    Top-Left Live ProTracker Tape + Top-Right 96x16 Connected-Pixel Scope + Bottom Full-Width 32-Band Winamp!
    scr_a = vgrad(192, 256, [(0, "#060918"), (0.55, "#0B1638"), (0.85, "#102854"), (1.0, "#06070F")])
    # Dim prev tracker row at y=2, bright active playhead row at y=11
    dim_p7 = [(c[0] // 2, c[1] // 2, c[2] // 2) for c in objpal[48:64]]
    bright_p7 = list(objpal[48:64])
    bright_p7[4] = (255, 255, 255)
    draw_tracker_row(scr_a, "03 G-4 AM A-2 HH", 8, 2, dim_p7)
    draw_tracker_row(scr_a, "04 A-5 AM A-2 BD", 8, 11, bright_p7)
    draw_scope_96x16(scr_a, w_pal, x0=148, y0=3)
    draw_winamp_32(scr_a, w_pal, y0=168)
    # Clean iconic chrome 2029 sitting cleanly above/framing spectrum
    sheet = tiles_to_sheet(rd("oam_odometer.bin"))
    for i, ch in enumerate("2029"):
        d = int(ch)
        g = sheet[(d // 4) * 32:(d // 4) * 32 + 32, (d % 4) * 32:(d % 4) * 32 + 32]
        scr_a[134:166, 64 + i * 32:96 + i * 32] = over(scr_a[134:166, 64 + i * 32:96 + i * 32], rgba_from_idx(g, objpal[16:32]))
    ma = label(up(scr_a, 2), "v5 MOCK: Live 4-Ch ProTracker + 96x16 Connected Scope + 32-Band Winamp Spectrum (x2)")

    # 3. Full 256x192 Mockup B: Logo Act (Act I b3-6 / Act V) —
    #    WRONG DECADE Logo + Wireframe Mountains + 32-Band Copper-Chrome Winamp Spectrum (logo_pal.bin!)
    scr_b = np.zeros((224, 256, 3), np.uint8)
    scr_b[16:208] = vgrad(192, 256, [(0, INK[0]), (0.35, INK[1]), (0.72, COPPER[0]), (0.85, COPPER[2]), (0.92, COPPER[4]), (1.0, INK[1])])
    r_tiles = rd("bg2_horizon_ridge.bin")
    r_idx, _ = render_map(unmap_64x32(rd("bg2_horizon_ridge_map.bin")), [dec4(r_tiles[i:i + 32]) for i in range(0, len(r_tiles), 32)], RIDGE_BASE, 64, 32)
    r_pal = pal_from_bin(rd("bg2_horizon_ridge_pal.bin"))
    scr_b[16:208] = over(scr_b[16:208], rgba_from_idx(r_idx[16:208, 0:256], r_pal))
    scr_b = draw_logo_on(scr_b, 16, frame=6)
    vis_b = scr_b[16:208].copy()
    draw_winamp_32(vis_b, l_pal, y0=168)
    mb = label(up(vis_b, 2), "v5 MOCK Logo Act: WRONG DECADE + Ridge + 32-Band Copper-Chrome Winamp (logo_pal.bin, x2)")

    return save(vstack([vstack(strips), hstack([ma, mb])]), "2d_v5_winamp_tracker.png")


def qc_v5_pianoroll():
    """Round-trip visual QC of v5 Live Piano-Roll tiles 245..250 decoded from oam_band3.bin!"""
    bandt = tiles_to_sheet(rd("oam_band3.bin"))
    objpal = pal_from_bin(rd("obj_pal.bin"))
    p6 = objpal[32:48]
    p7 = objpal[48:64]

    def tile_at(obj_id):
        n = obj_id - 192
        return bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]

    # 1. Raw zoomed x6 tiles 245..250 in BOTH Pal 7 (Mint Generation) and Pal 6 (Gold Playback)
    st_m = solid(12, 6 * 10 + 4, INK[0])
    st_g = solid(12, 6 * 10 + 4, INK[0])
    for i, tid in enumerate(range(245, 251)):
        st_m[2:10, 2 + i * 10:10 + i * 10] = over(st_m[2:10, 2 + i * 10:10 + i * 10], rgba_from_idx(tile_at(tid), p7))
        st_g[2:10, 2 + i * 10:10 + i * 10] = over(st_g[2:10, 2 + i * 10:10 + i * 10], rgba_from_idx(tile_at(tid), p6))
    top = hstack([
        label(up(st_m, 5), "Tiles 245..250 Pal 7 Mint (Gen): 4px/6px/8px/Cursor/Grid/Flash (x5)"),
        label(up(st_g, 5), "Tiles 245..250 Pal 6 Gold (Play): 4px/6px/8px/Cursor/Grid/Flash (x5)"),
    ])

    # 2. Live Generation Mock over blazing Writing Bars (256x44): notes appearing left-to-right behind scanning write-head!
    gen_im = mock_writing_bars(44, 256)
    for bx in (16, 72, 128, 184, 240):
        for r in range(4):
            gen_im[6 + r * 8:14 + r * 8, bx:bx + 8] = over(gen_im[6 + r * 8:14 + r * 8, bx:bx + 8], rgba_from_idx(tile_at(249), p7))
    # Emitted MinGRU notes (bars 0..2.5) + freshly emitted flashing note right at write-head x=166!
    notes = [
        (20, 20, 246), (28, 14, 245), (36, 10, 247), (46, 14, 246), (56, 18, 246),
        (76, 16, 247), (86, 12, 246), (96, 8, 247), (108, 12, 245), (116, 16, 246),
        (132, 20, 246), (140, 14, 245), (148, 8, 247), (160, 6, 250),  # freshly generated flash!
    ]
    for nx, ny, tid in notes:
        gen_im[ny:ny + 8, nx:nx + 8] = over(gen_im[ny:ny + 8, nx:nx + 8], rgba_from_idx(tile_at(tid), p7))
    # Bright white scanning write-head cursor at x=166
    for r in range(4):
        gen_im[6 + r * 8:14 + r * 8, 166:174] = over(gen_im[6 + r * 8:14 + r * 8, 166:174], rgba_from_idx(tile_at(248), p7))
    p_gen = label(up(gen_im, 2), "v5 LIVE PROGRESSIVE GENERATION PIANO ROLL over Writing Bars (b1/b11/b23, x2)")

    # 3. Live Playback Top Deck Mock (256x32): Top-Left 128px Piano Roll + Top-Right 96x16 Connected Scope!
    w_pal = pal_from_bin(rd("bg2_winamp_pal.bin"))
    deck = solid(32, 256, "#070B1A")
    for bx in (12, 44, 76, 108, 136):
        for r in range(3):
            deck[4 + r * 8:12 + r * 8, bx:bx + 8] = over(deck[4 + r * 8:12 + r * 8, bx:bx + 8], rgba_from_idx(tile_at(249), p6))
    pnotes = [
        (14, 18, 245), (20, 14, 245), (26, 8, 246), (34, 12, 245),
        (46, 16, 246), (54, 10, 245), (62, 6, 250), (70, 10, 245),  # active note flashing at playhead x=64!
        (78, 18, 245), (84, 14, 245), (90, 8, 246), (98, 12, 245),
        (110, 14, 246), (118, 10, 246), (126, 16, 246),
    ]
    for nx, ny, tid in pnotes:
        deck[ny:ny + 8, nx:nx + 8] = over(deck[ny:ny + 8, nx:nx + 8], rgba_from_idx(tile_at(tid), p6))
    for r in range(3):
        deck[4 + r * 8:12 + r * 8, 63:71] = over(deck[4 + r * 8:12 + r * 8, 63:71], rgba_from_idx(tile_at(248), p6))
    # Connected-pixel 96x16 Winamp Oscilloscope on right (x=148..243)
    sc_idx = np.zeros((16, 96), np.uint8)
    prev_y = 8
    for x in range(96):
        val = 6.2 * math.sin(x * 0.24) * math.cos(x * 0.045) + 2.2 * math.sin(x * 0.58 + 0.8)
        cy = int(max(1, min(14, round(7.5 + val))))
        for yy in range(min(prev_y, cy), max(prev_y, cy) + 1):
            if yy > 0 and sc_idx[yy - 1, x] == 0:
                sc_idx[yy - 1, x] = 1
            if yy < 15 and sc_idx[yy + 1, x] == 0:
                sc_idx[yy + 1, x] = 1
            sc_idx[yy, x] = 3 if (yy == cy) else 2
        prev_y = cy
    deck[6:22, 148:244] = over(deck[6:22, 148:244], rgba_from_idx(sc_idx, w_pal))
    p_deck = label(up(deck, 2), "v5 LIVE PLAYBACK TOP DECK: Left 4-Bar Piano Roll (OAM) + Right 96x16 Connected Scope (BG2) x2")

    return save(vstack([top, p_gen, p_deck]), "2d_v5_pianoroll_preview.png")


def qc_v4_additions():
    """Round-trip visual QC of ALL v4 2D additions."""
    qc_v4_visualizer()
    bandt = tiles_to_sheet(rd("oam_band3.bin"))

    def tile_at(obj_id):
        n = obj_id - 192
        return bandt[(n // 16) * 8:(n // 16) * 8 + 8, (n % 16) * 8:(n % 16) * 8 + 8]

    # 1. Laser-needle EQ showcase (4 acts)
    act_pals = [
        ("Act I Copper", [INK[0], COPPER[0], COPPER[1], COPPER[2], COPPER[3], COPPER[4], COPPER[5], WHITE, INK[0]] + [INK[0]] * 7),
        ("Act II Cyan",  [INK[0], "#0A2868", "#1060B8", "#18A8E8", "#28E8D8", "#88FFF0", "#D0FFFF", WHITE, INK[0]] + [INK[0]] * 7),
        ("Act III Crim", [INK[0], "#380818", "#981028", "#E82040", "#FF5868", "#FFA8B0", "#FFE4E8", WHITE, INK[0]] + [INK[0]] * 7),
        ("Act IV Prism", [INK[0], "#281468", "#8828D8", "#E838B0", "#FF8838", "#FFE060", "#B0FFFF", WHITE, INK[0]] + [INK[0]] * 7),
    ]
    heights = [14, 10, 12, 15, 16, 11, 8, 6]
    peaks = [16, 13, 14, 16, 16, 14, 11, 9]
    eq_panels = []
    for nm, pal_hex in act_pals:
        p = [rgb(c) for c in pal_hex]
        im = solid(28, 104, INK[0])
        for ch_i, (h, pk) in enumerate(zip(heights, peaks)):
            x = 6 + ch_i * 12
            if h >= 8:
                im[18:26, x:x + 8] = over(im[18:26, x:x + 8], rgba_from_idx(tile_at(251), p))
                rem = h - 8
                if rem >= 2:
                    im[10:18, x:x + 8] = over(im[10:18, x:x + 8], rgba_from_idx(tile_at(245 + min(6, rem - 2)), p))
            elif h >= 2:
                im[18:26, x:x + 8] = over(im[18:26, x:x + 8], rgba_from_idx(tile_at(245 + (h - 2)), p))
            py = max(0, 26 - pk - 8)
            im[py:py + 8, x:x + 8] = over(im[py:py + 8, x:x + 8], rgba_from_idx(tile_at(253), p))
        eq_panels.append(label(up(im, 4), f"Laser-Needle EQ: {nm} (x4)"))

    # 2. T-800 HUD corner brackets + reticle
    p_hud = [rgb(c) for c in [INK[0], "#204070", "#3088C8", "#58D0FF", "#FF2038", "#FFFFFF", "#FF8888", "#90EEFF", INK[0]] + [INK[0]] * 7]
    hud_im = solid(48, 64, INK[0])
    br = tile_at(254)
    rt = tile_at(255)
    hud_im[4:12, 4:12] = over(hud_im[4:12, 4:12], rgba_from_idx(br, p_hud))
    hud_im[4:12, 52:60] = over(hud_im[4:12, 52:60], rgba_from_idx(br[:, ::-1], p_hud))
    hud_im[36:44, 4:12] = over(hud_im[36:44, 4:12], rgba_from_idx(br[::-1, :], p_hud))
    hud_im[36:44, 52:60] = over(hud_im[36:44, 52:60], rgba_from_idx(br[::-1, ::-1], p_hud))
    hud_im[16:24, 18:26] = over(hud_im[16:24, 18:26], rgba_from_idx(rt, p_hud))
    hud_im[16:24, 38:46] = over(hud_im[16:24, 38:46], rgba_from_idx(rt, p_hud))
    hud_panel = label(up(hud_im, 4), "T-800 HUD Brackets (254, 4 flips) + Eye Reticles (255)")

    # 3. Wireframe cyber-mountain ridge + WRONG DECADE logo on Act I sky!
    r_tiles = rd("bg2_horizon_ridge.bin")
    r_idx, _ = render_map(unmap_64x32(rd("bg2_horizon_ridge_map.bin")), [dec4(r_tiles[i:i + 32]) for i in range(0, len(r_tiles), 32)], RIDGE_BASE, 64, 32)
    r_pal = pal_from_bin(rd("bg2_horizon_ridge_pal.bin"))
    scr_r = vgrad(192, 256, [(0, INK[0]), (0.35, INK[1]), (0.72, COPPER[0]), (0.85, COPPER[2]), (0.90, COPPER[4]), (1.0, INK[1])])
    scr_r = over(scr_r, rgba_from_idx(r_idx[16:208, 0:256], r_pal))
    full224 = np.zeros((224, 256, 3), np.uint8)
    full224[16:208] = scr_r
    full224 = draw_logo_on(full224, 16, frame=6)
    ridge_panel = label(up(full224[16:208], 2), f"Act I/V BG2 Wireframe Mountain Ridge ({len(r_tiles)//32}/42 tiles @ 144) + Logo (x2)")

    # 4. Upgraded Act II neon arcade skyline + Axelay floor!
    g_tiles = rd("bg2_grid.bin")
    g_idx, _ = render_map(unmap_64x32(rd("bg2_grid_map.bin")), [dec4(g_tiles[i:i + 32]) for i in range(0, len(g_tiles), 32)], ENV_BASE, 64, 32)
    g_pal = pal_from_bin(rd("bg2_grid_pal.bin"))
    vofs = np.frombuffer(rd("hdma_trench_vofs.bin"), dtype="<u2").reshape(8, 68)
    sky2 = vgrad(192, 256, [(0, "#060B28"), (0.32, "#0A1658"), (0.58, "#1478B8"), (0.65, "#1CC8E8"), (0.67, "#8CF4FF"), (0.72, "#081844"), (1.0, INK[0])])
    scr2 = over(sky2, rgba_from_idx(g_idx[16:208, 0:256], g_pal))
    # Apply perspective floor below y=140
    for dy in range(68):
        sy_abs = 140 + dy
        ty = (sy_abs + int(vofs[3, dy])) & 255
        row = g_idx[ty, 0:256]
        m = row > 0
        scr2[sy_abs - 16, m] = np.clip(sky2[sy_abs - 16, m].astype(int) + np.array(g_pal, int)[row[m]], 0, 255).astype(np.uint8)
    skyline_panel = label(up(scr2, 2), f"Act II Upgraded BG2 Neon Arcade Skyline + Axelay Floor ({len(g_tiles)//32}/64 tiles, x2)")

    top = hstack(eq_panels)
    mid = hstack([ridge_panel, skyline_panel, hud_panel])
    return save(vstack([top, mid]), "2d_v4_additions.png")


# =====================================================================================
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    files = {}
    lt, lm, lp, nlogo, xr = build_logo()
    files.update({"logo_tiles.bin": lt, "logo_map.bin": lm, "logo_pal.bin": lp})
    files["hdma_logo_copper.bin"] = build_logo_copper_hdma()
    st, sm, sp, nst = build_stars()
    files.update({"bg2_stars.bin": st, "bg2_stars_map.bin": sm, "bg2_stars_pal.bin": sp})
    gt, gm, gp, vofs, skew, ngr = build_grid()
    files.update({"bg2_grid.bin": gt, "bg2_grid_map.bin": gm, "bg2_grid_pal.bin": gp,
                  "hdma_trench_vofs.bin": vofs, "trench_skew_q88.bin": skew})
    rt, rm, rp, nrg = build_horizon_ridge()
    files.update({"bg2_horizon_ridge.bin": rt, "bg2_horizon_ridge_map.bin": rm, "bg2_horizon_ridge_pal.bin": rp})
    weq, wpal = build_winamp_eq()
    files.update({"bg2_winamp_eq.bin": weq, "bg2_winamp_pal.bin": wpal})
    bt, bm, bp, bpd, nbp = build_blueprint()
    files.update({"bg2_blueprint.bin": bt, "bg2_blueprint_map.bin": bm, "bg2_blueprint_pal.bin": bp,
                  "bg2_blueprint_pal_dim.bin": bpd})
    files["oam_odometer.bin"] = build_odometer()
    f16, cmap16 = build_font16()
    files["oam_font16.bin"] = f16
    files["font16_charmap.json"] = json.dumps(cmap16, indent=1).encode()
    band, sparks, f8, layout, cmap8 = build_band3()
    files.update({"oam_band3.bin": band, "oam_sparks.bin": sparks, "oam_font8.bin": f8,
                  "oam_band3_layout.json": json.dumps(layout, indent=1).encode(),
                  "font8_charmap.json": json.dumps(cmap8, indent=1).encode()})
    files["obj_pal.bin"] = pal_bin(PAL4_SPARKS + PAL5_ODO + PAL6_SCROLL + PAL7_MINT)
    files["hdma_scroller_grad.bin"] = build_scroller_hdma()
    for k, v in files.items():
        (OUT / k).write_bytes(v)
    print(f"logo: {nlogo}/160 | ridge: {nrg}/42 | stars: {nst} | grid: {ngr}/64 | blueprint: {nbp} tiles")
    for k in sorted(files):
        print(f"  {k:28s} {len(files[k]):6d} B")
    shots = [qc_logo(), qc_odometer(), qc_fonts(), qc_sparks(), qc_stars(), qc_grid(), qc_blueprint(), qc_mockups(), qc_v5_winamp_tracker(), qc_v5_pianoroll()]
    for s in shots:
        print("Screenshot:", s)


if __name__ == "__main__":
    main()
