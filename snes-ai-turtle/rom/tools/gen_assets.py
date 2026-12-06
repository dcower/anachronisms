#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 HUD font, chrome tiles, and 8-direction glowing OBJ turtle cursor sprites.

VRAM layout at $6000 (shared 4bpp base for BG2 & OBSEL=$03):
  - Tiles   0..63 : ASCII 32..95 in color 1 (white on BG2 pal 0, cyan on BG2 pal 1)
  - Tiles  64..127: ASCII 32..95 in color 2 (gold on BG2 pal 0, emerald on BG2 pal 1)
  - Tiles 128..191: ASCII 32..95 in color 3 (slate gray on BG2 pal 0, rose on BG2 pal 1)
  - Tiles 192..207: 16 HUD chrome rails, corners, LLM token slots & emblems
  - Tiles 208..215: 8 directional glowing Turtle/Pen OBJ cursor sprites (N, NE, E, SE, S, SW, W, NW)
                    using OBJ Palette 0 (CGRAM 128..143):
                      0 = transparent
                      1 = pure white glowing tip/core
                      2 = neon lime/cyan turtle glow
                      3 = emerald shell / body
                      4 = dark outline for crisp contrast on ANY canvas color!
"""

from __future__ import annotations

import argparse
from pathlib import Path

# Crisp 8x8 monochrome bitmap font (ASCII 32..95, 64 glyphs), 1 byte/row MSB-left
FONT_8X8: dict[str, list[int]] = {
    " ": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
    "!": [0x18, 0x18, 0x18, 0x18, 0x18, 0x00, 0x18, 0x00],
    '"': [0x6C, 0x6C, 0x24, 0x00, 0x00, 0x00, 0x00, 0x00],
    "#": [0x24, 0x7E, 0x24, 0x24, 0x7E, 0x24, 0x00, 0x00],
    "$": [0x18, 0x3E, 0x58, 0x3C, 0x1A, 0x7C, 0x18, 0x00],
    "%": [0x62, 0x64, 0x08, 0x10, 0x26, 0x46, 0x00, 0x00],
    "&": [0x38, 0x44, 0x38, 0x4A, 0x44, 0x3A, 0x00, 0x00],
    "'": [0x18, 0x18, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00],
    "(": [0x0C, 0x18, 0x30, 0x30, 0x30, 0x18, 0x0C, 0x00],
    ")": [0x30, 0x18, 0x0C, 0x0C, 0x0C, 0x18, 0x30, 0x00],
    "*": [0x00, 0x66, 0x3C, 0xFF, 0x3C, 0x66, 0x00, 0x00],
    "+": [0x00, 0x18, 0x18, 0x7E, 0x18, 0x18, 0x00, 0x00],
    ",": [0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18, 0x30],
    "-": [0x00, 0x00, 0x00, 0x7E, 0x00, 0x00, 0x00, 0x00],
    ".": [0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18, 0x00],
    "/": [0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x00, 0x00],
    "0": [0x3C, 0x66, 0x6E, 0x76, 0x66, 0x66, 0x3C, 0x00],
    "1": [0x18, 0x38, 0x18, 0x18, 0x18, 0x18, 0x7E, 0x00],
    "2": [0x3C, 0x66, 0x06, 0x1C, 0x30, 0x60, 0x7E, 0x00],
    "3": [0x3C, 0x66, 0x06, 0x1C, 0x06, 0x66, 0x3C, 0x00],
    "4": [0x0C, 0x1C, 0x3C, 0x6C, 0x7E, 0x0C, 0x0C, 0x00],
    "5": [0x7E, 0x60, 0x7C, 0x06, 0x06, 0x66, 0x3C, 0x00],
    "6": [0x3C, 0x60, 0x7C, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "7": [0x7E, 0x66, 0x0C, 0x18, 0x18, 0x18, 0x18, 0x00],
    "8": [0x3C, 0x66, 0x66, 0x3C, 0x66, 0x66, 0x3C, 0x00],
    "9": [0x3C, 0x66, 0x66, 0x3E, 0x06, 0x0C, 0x38, 0x00],
    ":": [0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x00, 0x00],
    ";": [0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x30, 0x00],
    "<": [0x06, 0x0C, 0x18, 0x30, 0x18, 0x0C, 0x06, 0x00],
    "=": [0x00, 0x00, 0x7E, 0x00, 0x7E, 0x00, 0x00, 0x00],
    ">": [0x60, 0x30, 0x18, 0x0C, 0x18, 0x30, 0x60, 0x00],
    "?": [0x3C, 0x66, 0x06, 0x0C, 0x18, 0x00, 0x18, 0x00],
    "@": [0x3C, 0x66, 0x6E, 0x6A, 0x6E, 0x60, 0x3C, 0x00],
    "A": [0x18, 0x3C, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x00],
    "B": [0x7C, 0x66, 0x66, 0x7C, 0x66, 0x66, 0x7C, 0x00],
    "C": [0x3C, 0x66, 0x60, 0x60, 0x60, 0x66, 0x3C, 0x00],
    "D": [0x78, 0x6C, 0x66, 0x66, 0x66, 0x6C, 0x78, 0x00],
    "E": [0x7E, 0x60, 0x60, 0x78, 0x60, 0x60, 0x7E, 0x00],
    "F": [0x7E, 0x60, 0x60, 0x78, 0x60, 0x60, 0x60, 0x00],
    "G": [0x3C, 0x66, 0x60, 0x6E, 0x66, 0x66, 0x3E, 0x00],
    "H": [0x66, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x66, 0x00],
    "I": [0x3C, 0x18, 0x18, 0x18, 0x18, 0x18, 0x3C, 0x00],
    "J": [0x1E, 0x0C, 0x0C, 0x0C, 0x6C, 0x6C, 0x38, 0x00],
    "K": [0x66, 0x6C, 0x78, 0x70, 0x78, 0x6C, 0x66, 0x00],
    "L": [0x60, 0x60, 0x60, 0x60, 0x60, 0x60, 0x7E, 0x00],
    "M": [0x63, 0x77, 0x7F, 0x6B, 0x63, 0x63, 0x63, 0x00],
    "N": [0x66, 0x76, 0x7E, 0x7E, 0x6E, 0x66, 0x66, 0x00],
    "O": [0x3C, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "P": [0x7C, 0x66, 0x66, 0x7C, 0x60, 0x60, 0x60, 0x00],
    "Q": [0x3C, 0x66, 0x66, 0x66, 0x6A, 0x6C, 0x36, 0x00],
    "R": [0x7C, 0x66, 0x66, 0x7C, 0x6C, 0x66, 0x66, 0x00],
    "S": [0x3C, 0x66, 0x60, 0x3C, 0x06, 0x66, 0x3C, 0x00],
    "T": [0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x18, 0x00],
    "U": [0x66, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "V": [0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x18, 0x00],
    "W": [0x63, 0x63, 0x63, 0x6B, 0x7F, 0x77, 0x63, 0x00],
    "X": [0x66, 0x66, 0x3C, 0x18, 0x3C, 0x66, 0x66, 0x00],
    "Y": [0x66, 0x66, 0x66, 0x3C, 0x18, 0x18, 0x18, 0x00],
    "Z": [0x7E, 0x06, 0x0C, 0x18, 0x30, 0x60, 0x7E, 0x00],
    "[": [0x3C, 0x30, 0x30, 0x30, 0x30, 0x30, 0x3C, 0x00],
    "\\": [0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x00, 0x00],
    "]": [0x3C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x3C, 0x00],
    "^": [0x18, 0x3C, 0x66, 0x00, 0x00, 0x00, 0x00, 0x00],
    "_": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x7E, 0x00],
}


def encode_4bpp_grid(grid: list[list[int]]) -> bytes:
    """Encode an 8x8 color-index grid (values 0..15) into a 32-byte SNES 4bpp tile."""
    bp01 = bytearray()
    bp23 = bytearray()
    for y in range(8):
        p0 = p1 = p2 = p3 = 0
        for x in range(8):
            c = grid[y][x]
            bit = 0x80 >> x
            if c & 1:
                p0 |= bit
            if c & 2:
                p1 |= bit
            if c & 4:
                p2 |= bit
            if c & 8:
                p3 |= bit
        bp01.extend((p0, p1))
        bp23.extend((p2, p3))
    return bytes(bp01) + bytes(bp23)


def make_4bpp_tile(pixel_rows: list[str]) -> bytes:
    grid = [[0 if ch == "." else int(ch, 16) for ch in row] for row in pixel_rows]
    return encode_4bpp_grid(grid)


def make_font_tile(rows: list[int], fg_color: int) -> bytes:
    grid = [[0] * 8 for _ in range(8)]
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                grid[y][x] = fg_color
    return encode_4bpp_grid(grid)


def rot90(rows: list[str]) -> list[str]:
    """Rotate 8x8 ASCII tile 90 degrees clockwise."""
    return ["".join(rows[7 - c][r] for c in range(8)) for r in range(8)]


def generate_assets(out_path: Path) -> None:
    """Generate 216 SNES 4bpp tiles (6,912 B, fits cleanly in VRAM $6000..$6DFF)."""
    out = bytearray()
    # 0..191: ASCII 32..95 in colors 1, 2, 3
    for fg in (1, 2, 3):
        for code in range(32, 96):
            rows = FONT_8X8.get(chr(code), [0] * 8)
            out.extend(make_font_tile(rows, fg_color=fg))

    # 192..207: 16 HUD chrome rails, corners, LLM slots & turtle emblem
    chrome_tiles = [
        # 192: top rail
        [
            "........",
            "........",
            "........",
            "........",
            "66666666",
            "........",
            "........",
            "........",
        ],
        # 193: bottom rail
        [
            "........",
            "........",
            "........",
            "66666666",
            "........",
            "........",
            "........",
            "........",
        ],
        # 194: left rail
        [
            "....6...",
            "....6...",
            "....6...",
            "....6...",
            "....6...",
            "....6...",
            "....6...",
            "....6...",
        ],
        # 195: right rail
        [
            "...6....",
            "...6....",
            "...6....",
            "...6....",
            "...6....",
            "...6....",
            "...6....",
            "...6....",
        ],
        # 196: top-left gold corner
        [
            "........",
            "........",
            "........",
            "........",
            "....2222",
            "....2...",
            "....2...",
            "....2...",
        ],
        # 197: top-right gold corner
        [
            "........",
            "........",
            "........",
            "........",
            "2222....",
            "...2....",
            "...2....",
            "...2....",
        ],
        # 198: bottom-left gold corner
        [
            "....2...",
            "....2...",
            "....2...",
            "....2222",
            "........",
            "........",
            "........",
            "........",
        ],
        # 199: bottom-right gold corner
        [
            "...2....",
            "...2....",
            "...2....",
            "2222....",
            "........",
            "........",
            "........",
            "........",
        ],
        # 200: subtle horizontal divider
        [
            "........",
            "........",
            "........",
            "66666666",
            "........",
            "........",
            "........",
            "........",
        ],
        # 201: token/progress empty
        [
            "........",
            ".666666.",
            ".6....6.",
            ".6....6.",
            ".6....6.",
            ".666666.",
            "........",
            "........",
        ],
        # 202: token/progress filled (gold)
        [
            "........",
            ".222222.",
            ".222222.",
            ".222222.",
            ".222222.",
            ".222222.",
            "........",
            "........",
        ],
        # 203: token/progress active pulse (cyan + white)
        [
            "........",
            ".444444.",
            ".411114.",
            ".411114.",
            ".444444.",
            ".444444.",
            "........",
            "........",
        ],
        # 204: solid border bar
        ["66666666"] * 8,
        # 205: emerald play/draw triangle
        [
            ".5......",
            ".55.....",
            ".555....",
            ".5555...",
            ".555....",
            ".55.....",
            ".5......",
            "........",
        ],
        # 206: mini turtle icon (emerald shell + gold head + cyan pattern)
        [
            "...22...",
            "..2552..",
            ".554455.",
            "25455452",
            ".554455.",
            "..5555..",
            ".5....5.",
            "........",
        ],
        # 207: AI spark emblem (gold + white core)
        [
            "...2....",
            "...2....",
            "..212...",
            "2211122.",
            "..212...",
            "...2....",
            "...2....",
            "........",
        ],
    ]
    for tile in chrome_tiles:
        out.extend(make_4bpp_tile(tile))

    # 208..215: 8 directional glowing Turtle/Pen OBJ sprites (N, NE, E, SE, S, SW, W, NW)
    # Center of sprite is pixel (3.5, 3.5); 4=dark outline, 3=emerald body, 2=neon glow, 1=white tip
    turtle_n = [
        "...44...",
        "..4114..",
        ".421124.",
        "42311324",
        "43322334",
        ".433334.",
        ".424424.",
        "..4..4..",
    ]
    turtle_ne = [
        "...4444.",
        "..421114",
        ".4231114",
        "42331124",
        "4333224.",
        "433334..",
        ".4244...",
        "..4.....",
    ]
    turtle_e = rot90(turtle_n)
    turtle_se = rot90(turtle_ne)
    turtle_s = rot90(turtle_e)
    turtle_sw = rot90(turtle_se)
    turtle_w = rot90(turtle_s)
    turtle_nw = rot90(turtle_sw)

    for spr in (turtle_n, turtle_ne, turtle_e, turtle_se, turtle_s, turtle_sw, turtle_w, turtle_nw):
        out.extend(make_4bpp_tile(spr))

    assert len(out) == 216 * 32, f"Expected 6,912 bytes, got {len(out)}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    print(f"Wrote {out_path} ({len(out):,} bytes = 216 4bpp tiles)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output hud_assets.bin path")
    args = ap.parse_args()
    generate_assets(Path(args.out))


if __name__ == "__main__":
    main()
