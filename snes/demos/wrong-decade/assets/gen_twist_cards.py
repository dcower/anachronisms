#!/usr/bin/env python3
"""WRONG DECADE v8 — Plot Twist Editorial Typography Cards on BG2 (Pal 0, chars 0..<=140).

Outputs in assets/out/:
  - bg2_twist_tiles.bin   (<= 140 4bpp planar tiles, <= 4,480 B; tile 0 = transparent; load @ BG2 char 0)
  - bg2_twist1_map.bin    (32x32 = 2,048 B, BG2 Pal 0, Prio 1): Card 1 "oh, by the way..."
  - bg2_twist2_map.bin    (32x32 = 2,048 B, BG2 Pal 0, Prio 1): Card 2
                            "what you're hearing / is being generated in real time / by a neural network"
  - bg2_twist_pal.bin     (32 B = 16 BGR555 -> CGRAM 0..15, skip entry 0 when DMAing to CGRAM 1..15):
                            warm-white #F4F6FF primary ink + subtle #8FA0C8 bottom bevel + #161B2E micro-halo
  - bg2_twist_pal_dim.bin (32 B = 16 BGR555 -> 70% cool-silver #9BA8C4 dim state for b23 r8..b25 r7 live proof!)

Visual QC (round-trip decoded from .bin files):
  - _local/wrong-decade/renders/bg2_twist_cards_preview.png
"""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from gen_2d import (
    OUT,
    RENDERS,
    TileSet,
    dec_tiles,
    map_bin_rowmajor,
    pal_bin,
    pal_from_bin,
    render_map,
    rgb,
    to555,
)

# =====================================================================================
# Hand-crafted proportional modernist sans-serif pixel font (14 rows tall:
#   rows 0..2: ascenders / i-dot
#   rows 3..9: x-height (7 px)
#   rows 10..12: descenders (3 px)
#   row 13: reserved for 1 px soft drop-shadow)
# Pixel codes: '#' = solid core ink, '+' = subtle anti-alias corner pixel
# =====================================================================================
FONT: dict[str, list[str]] = {
    "a": [
        "......",
        "......",
        "......",
        ".####.",
        "+...##",
        "....##",
        ".#####",
        "##..##",
        "##..##",
        ".#####",
        "......",
        "......",
        "......",
    ],
    "b": [
        "##....",
        "##....",
        "##....",
        "#####.",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "#####.",
        "......",
        "......",
        "......",
    ],
    "d": [
        "....##",
        "....##",
        "....##",
        ".#####",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        ".#####",
        "......",
        "......",
        "......",
    ],
    "e": [
        "......",
        "......",
        "......",
        ".####.",
        "##..##",
        "##..##",
        "######",
        "##....",
        "##...+",
        ".####.",
        "......",
        "......",
        "......",
    ],
    "g": [
        "......",
        "......",
        "......",
        ".#####",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        ".#####",
        "....##",
        "+...##",
        ".####.",
    ],
    "h": [
        "##....",
        "##....",
        "##....",
        "#####.",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "......",
        "......",
        "......",
    ],
    "i": [
        "##",
        "##",
        "..",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "..",
        "..",
        "..",
    ],
    "k": [
        "##....",
        "##....",
        "##....",
        "##..##",
        "##.##+",
        "####..",
        "####..",
        "##.##+",
        "##..##",
        "##..##",
        "......",
        "......",
        "......",
    ],
    "l": [
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "##",
        "..",
        "..",
        "..",
    ],
    "m": [
        "..........",
        "..........",
        "..........",
        "####.####.",
        "##..##..##",
        "##..##..##",
        "##..##..##",
        "##..##..##",
        "##..##..##",
        "##..##..##",
        "..........",
        "..........",
        "..........",
    ],
    "n": [
        "......",
        "......",
        "......",
        "#####.",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "......",
        "......",
        "......",
    ],
    "o": [
        "......",
        "......",
        "......",
        ".####.",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        ".####.",
        "......",
        "......",
        "......",
    ],
    "r": [
        "....",
        "....",
        "....",
        "###+",
        "##..",
        "##..",
        "##..",
        "##..",
        "##..",
        "##..",
        "....",
        "....",
        "....",
    ],
    "s": [
        ".....",
        ".....",
        ".....",
        ".####",
        "##...",
        "##...",
        ".###.",
        "...##",
        "...##",
        "####.",
        ".....",
        ".....",
        ".....",
    ],
    "t": [
        "....",
        ".##.",
        ".##.",
        "####",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        "..##",
        "....",
        "....",
        "....",
    ],
    "u": [
        "......",
        "......",
        "......",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        ".#####",
        "......",
        "......",
        "......",
    ],
    "w": [
        "..........",
        "..........",
        "..........",
        "##......##",
        "##......##",
        "##..##..##",
        "##..##..##",
        "##..##..##",
        ".###..###.",
        ".##....##.",
        "..........",
        "..........",
        "..........",
    ],
    "y": [
        "......",
        "......",
        "......",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        "##..##",
        ".#####",
        "....##",
        "+...##",
        ".####.",
    ],
    ",": [
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "##",
        "##",
        ".#",
        "#.",
        "..",
    ],
    ".": [
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "##",
        "##",
        "..",
        "..",
        "..",
    ],
    "'": [
        "##",
        "##",
        "#.",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
        "..",
    ],
    " ": [
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
        ".....",
    ],
}

# Subtle optical kerning adjustments (in pixels) for editorial polish
KERN: dict[tuple[str, str], int] = {
    ("r", "a"): -1, ("r", "e"): -1, ("r", "o"): -1,
    ("w", "a"): -1, ("y", "o"): -1,
    ("u", "'"): 0, ("'", "r"): 0,
    ("y", "."): 1, (".", "."): 1, ("h", ","): 0,
    ("t", "w"): -1, ("a", "y"): 0,
}

# BG2 Pal 0 (CGRAM 0..15): entry 0 transparent (don't-care, skip on DMA)
TWIST_PAL = [
    "#04050B",  # 0: transparent
    "#14192C",  # 1: subtle 1 px dark halo/drop-shadow (keeps text crisp over BG0 Mint Bars!)
    "#526084",  # 2: deep anti-alias / underside bevel
    "#8FA0C8",  # 3: subtle steel-blue bottom bevel (storyboard #782 spec!)
    "#C2CEE8",  # 4: soft anti-alias corner pixel
    "#E2EAF8",  # 5: lower body smooth step
    "#F4F6FF",  # 6: primary deadpan warm-white ink (storyboard #782 spec!)
    "#FFFFFF",  # 7: crisp upper crown highlight
    "#04050B", "#04050B", "#04050B", "#04050B",
    "#04050B", "#04050B", "#04050B", "#04050B",
]

# 70% cool-silver dimmed palette for b23 r8..b25 r7 when Live MinGRU Proof ignites beneath Card 2!
TWIST_PAL_DIM = [
    "#04050B",  # 0: transparent
    "#0E1322",  # 1: dark halo stays dark so text pops cleanly over glowing Mint Writing Bars!
    "#323C54",  # 2: dim AA
    "#5B6988",  # 3: dim steel bevel
    "#7E8BA8",  # 4: dim AA corner
    "#8E9BB8",  # 5: dim body step
    "#9BA8C4",  # 6: 70% cool silver (exact hex from storyboard §4!)
    "#AEBCD6",  # 7: subtle dim crown
    "#04050B", "#04050B", "#04050B", "#04050B",
    "#04050B", "#04050B", "#04050B", "#04050B",
]


def measure_line(text: str) -> int:
    x = 0
    for i, ch in enumerate(text):
        w = len(FONT[ch][0])
        if i > 0:
            prev = text[i - 1]
            sp = 1 if (prev != " " and ch != " ") else 0
            x += sp + KERN.get((prev, ch), 0)
        x += w
    return x


def draw_editorial_line(canvas: np.ndarray, text: str, y0: int):
    """Render a centered proportional editorial text line onto a (256, 256) indexed canvas."""
    w_tot = measure_line(text)
    x0 = (256 - w_tot) // 2
    print(f"  line {text!r:35s} width={w_tot:3d} px  x={x0:3d}..{x0 + w_tot:3d}  y={y0}..{y0 + 13}")

    H, W = canvas.shape
    core = np.zeros((H, W), dtype=bool)
    aa = np.zeros((H, W), dtype=bool)
    x = x0
    for i, ch in enumerate(text):
        if i > 0:
            prev = text[i - 1]
            sp = 1 if (prev != " " and ch != " ") else 0
            x += sp + KERN.get((prev, ch), 0)
        g = FONT[ch]
        for r, row in enumerate(g):
            for c, v in enumerate(row):
                yy, xx = y0 + r, x + c
                if 0 <= yy < H and 0 <= xx < W:
                    if v == "#":
                        core[yy, xx] = True
                    elif v == "+":
                        aa[yy, xx] = True
        x += len(g[0])

    # Shade each pixel cleanly:
    #   - top edge of glyph strokes -> subtle crisp highlight (7)
    #   - upper/mid body -> warm-white primary ink (6)
    #   - bottom-most 1 px of every stroke (core pixel with no core pixel below) -> #8FA0C8 bevel (3)
    #   - second-from-bottom pixel (for rounded 2-px depth) -> smooth #E2EAF8 step (5)
    #   - '+' AA pixels -> #C2CEE8 (4)
    #   - 1 px drop-shadow below core pixels -> #14192C (1)
    above = np.zeros_like(core); above[1:] = core[:-1]
    below = np.zeros_like(core); below[:-1] = core[1:]
    below2 = np.zeros_like(core); below2[:-2] = core[2:]

    # 1 px drop-shadow directly below (and soft 1px down-right)
    shad = np.zeros_like(core)
    shad[1:, :] |= core[:-1, :]
    shad[1:, 1:] |= core[:-1, :-1]
    canvas[shad & ~core & ~aa] = 1

    # Anti-alias corner pixels
    canvas[aa & ~core] = 4

    # Core glyph body
    canvas[core] = 6
    # Subtle top-edge highlight on ascenders / upper stroke edges
    canvas[core & ~above] = 7
    # Smooth step above bottom bevel
    canvas[core & below & ~below2] = 5
    # Crisp subtle #8FA0C8 bottom bevel
    canvas[core & ~below] = 3


def main():
    # Build Card 1 (32x32 tiles = 256x256 px) & Card 2 (256x256 px)
    c1 = np.zeros((256, 256), dtype=np.uint8)
    c2 = np.zeros((256, 256), dtype=np.uint8)

    print("Card 1 (rows 12..13, y=96..111):")
    draw_editorial_line(c1, "oh, by the way...", y0=97)

    print("Card 2 (rows 7..12, y=56..103 — leaving y=128..172 wide open for live MinGRU Piano Roll!):")
    draw_editorial_line(c2, "what you're hearing", y0=57)
    draw_editorial_line(c2, "is being generated in real time", y0=73)
    draw_editorial_line(c2, "by a neural network", y0=89)

    # Deduplicate BOTH cards into a single shared BG2 tileset (chars 0..<=140, tile 0 = transparent)!
    ts = TileSet(flips=True)
    map1_ents = ts.map_image(c1, base=0, pal=0, prio=1)
    map2_ents = ts.map_image(c2, base=0, pal=0, prio=1)

    # v9 (#791): Assign Card 2's 3 disjoint 2-tile-row bands to 3 independent BG2 palettes
    # so @snes-engine can fade each line in smoothly at 60 FPS via CGRAM (Pal 1 stays Winamp!):
    #   Line 1 (rows  7.. 8, y=56.. 71): BG2 Pal 0 (CGRAM  1..15)
    #   Line 2 (rows  9..10, y=72.. 87): BG2 Pal 2 (CGRAM 32..47)
    #   Line 3 (rows 11..12, y=88..103): BG2 Pal 3 (CGRAM 48..63)
    for row in range(32):
        row_pal = 0
        if row in (9, 10):
            row_pal = 2
        elif row in (11, 12):
            row_pal = 3
        for col in range(32):
            idx_e = row * 32 + col
            e = map2_ents[idx_e]
            tid = e & 0x3FF
            if tid != 0:
                assert row in (7, 8, 9, 10, 11, 12), f"Unexpected Card 2 tile at row {row}, col {col}"
                map2_ents[idx_e] = (e & ~(7 << 10)) | (row_pal << 10)

    n_tiles = len(ts.tiles)
    print(f"bg2_twist_tiles.bin: {n_tiles} unique 4bpp tiles ({n_tiles * 32} B) <= 140 max!")
    assert n_tiles <= 140, f"Too many twist tiles: {n_tiles} > 140!"

    tiles_bytes = ts.data()
    map1_bytes = map_bin_rowmajor(map1_ents)
    map2_bytes = map_bin_rowmajor(map2_ents)
    pal_bytes = pal_bin(TWIST_PAL)
    pal_dim_bytes = pal_bin(TWIST_PAL_DIM)

    assert len(map1_bytes) == 2048 and len(map2_bytes) == 2048
    assert len(pal_bytes) == 32 and len(pal_dim_bytes) == 32

    (OUT / "bg2_twist_tiles.bin").write_bytes(tiles_bytes)
    (OUT / "bg2_twist1_map.bin").write_bytes(map1_bytes)
    (OUT / "bg2_twist2_map.bin").write_bytes(map2_bytes)
    (OUT / "bg2_twist_pal.bin").write_bytes(pal_bytes)
    (OUT / "bg2_twist_pal_dim.bin").write_bytes(pal_dim_bytes)

    # ---- Mandatory Round-Trip Decoded Visual QC Preview (256x224 full SNES frames!) ----
    dec_t = dec_tiles((OUT / "bg2_twist_tiles.bin").read_bytes())
    e1 = struct.unpack("<1024H", (OUT / "bg2_twist1_map.bin").read_bytes())
    e2 = struct.unpack("<1024H", (OUT / "bg2_twist2_map.bin").read_bytes())
    p_lit = pal_from_bin((OUT / "bg2_twist_pal.bin").read_bytes())
    p_dim = pal_from_bin((OUT / "bg2_twist_pal_dim.bin").read_bytes())

    idx1, pal1 = render_map(e1, dec_t, base=0, cols=32, rows=32)
    idx2, pal2 = render_map(e2, dec_t, base=0, cols=32, rows=32)
    # Verify exact pixel-for-pixel round-trip fidelity + strict 3-palette line separation!
    assert np.array_equal(idx1, c1), "Card 1 round-trip mismatch!"
    assert np.array_equal(idx2, c2), "Card 2 round-trip mismatch!"
    assert set(pal2[56:72][idx2[56:72] > 0].tolist()) == {0}
    assert set(pal2[72:88][idx2[72:88] > 0].tolist()) == {2}
    assert set(pal2[88:104][idx2[88:104] > 0].tolist()) == {3}

    def scale_pal(pal, f, bg=(4, 5, 11)):
        return [tuple(int(round(bg[k] + (c[k] - bg[k]) * f)) for k in range(3)) for c in pal]

    def make_screen(idx, pal_map, pal_by_slot, bg_rgb=(4, 5, 11), mint_bars=False, piano_mock=False, winamp_mock=True):
        scr = np.full((224, 256, 3), bg_rgb, dtype=np.uint8)
        # Optional BG0 Mint Writing Bars preview (subtle low-contrast emerald luminance behind dimmed Card 2)
        if mint_bars:
            rng = np.random.default_rng(7)
            for b in range(64):
                y = 16 + b * 3
                val = int(rng.integers(0, 6))
                if val > 2:
                    c = (6, 22 + val * 5, 18 + val * 4)
                    scr[y:y + 2, :] = c
        # Composite BG2 editorial text per BG2 palette slot (0, 2, 3)!
        for slot, pal in pal_by_slot.items():
            lut = np.array(pal, dtype=np.uint8)
            m = (idx[:224, :] > 0) & (pal_map[:224, :] == slot)
            scr[m] = lut[idx[:224, :]][m]
        # Optional low-height warm Winamp spectrum mockup @ y=192..216
        if winamp_mock:
            for col in range(32):
                h = int(4 + 4 * abs(np.sin(col * 0.31 + 0.5)))
                for dy in range(h):
                    yy = 215 - dy
                    if dy % 2 == 0:
                        scr[yy, col * 8 + 1:col * 8 + 7] = (32, 96, 132) if dy < 5 else (112, 168, 210)
        # Optional Live MinGRU Progressive Piano Roll mockup @ y=132..168 (x=24..232)
        if piano_mock:
            for bx in (76, 128, 180):
                for yy in range(132, 168, 3):
                    scr[yy, bx] = (40, 120, 96)
            notes = [
                (28, 152, 8), (38, 146, 6), (48, 140, 8), (60, 146, 6),
                (80, 138, 8), (92, 144, 6), (102, 150, 8), (114, 142, 8),
                (132, 148, 8), (144, 136, 8), (156, 142, 6), (166, 146, 8),
            ]
            for nx, ny, nw in notes:
                scr[ny - 1:ny + 4, nx - 1:nx + nw + 1] = (6, 7, 15)
                scr[ny:ny + 3, nx:nx + nw] = (47, 214, 163)
                scr[ny, nx:nx + nw] = (140, 255, 217)
            # Active write-head laser + white-hot newest note flash!
            scr[132:168, 178:180] = (255, 255, 255)
            scr[140:143, 170:178] = (255, 255, 255)
        return scr

    s1 = make_screen(idx1, pal1, {0: p_lit})
    s_stag = make_screen(idx2, pal2, {0: p_lit, 2: scale_pal(p_lit, 0.55), 3: scale_pal(p_lit, 0.0)})
    s2 = make_screen(idx2, pal2, {0: p_lit, 2: p_lit, 3: p_lit})
    s3 = make_screen(idx2, pal2, {0: p_dim, 2: p_dim, 3: p_dim}, mint_bars=True, piano_mock=True)

    # Assemble 2x2 scaled preview sheet verifying Pal 0 / Pal 2 / Pal 3 independent staggered fades!
    scale = 2
    pad = 8
    lab_h = 18
    W = 2 * (256 * scale + pad) + pad
    H = 2 * (224 * scale + lab_h + pad) + pad
    sheet = Image.new("RGB", (W, H), (14, 16, 26))
    dr = ImageDraw.Draw(sheet)
    panels = [
        (s1, f"b23-24 CARD 1 (Pal 0 lit, {n_tiles}/140 tiles shared)"),
        (s_stag, "b25.14 STAGGERED FADE (Pal0=100%, Pal2=55%, Pal3=0%)"),
        (s2, "b26.10 CARD 2 FULL (Pal 0 / Pal 2 / Pal 3 all 100%)"),
        (s3, "b27.8-29.7 CARD 2 DIM (70% silver + Mint Bars + Piano Roll)"),
    ]
    for k, (arr, title) in enumerate(panels):
        r, c = divmod(k, 2)
        X = pad + c * (256 * scale + pad)
        Y = pad + r * (224 * scale + lab_h + pad)
        im = Image.fromarray(arr).resize((256 * scale, 224 * scale), Image.Resampling.NEAREST)
        sheet.paste(im, (X, Y + lab_h))
        dr.text((X + 4, Y + 2), title, fill=(220, 230, 248))
    out_png = RENDERS / "bg2_twist_cards_preview.png"
    sheet.save(out_png)
    print("Saved", out_png)


if __name__ == "__main__":
    main()
