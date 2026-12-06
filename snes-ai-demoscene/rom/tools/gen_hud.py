#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 Demoscene HUD font, viewport chrome, and LLM indicator tiles.

Uses CGRAM indices 0..3 (shared across all 6 DSFX v1 vibe palettes):
  0 = transparent (backdrop $1041 deep midnight indigo)
  1 = crisp white ($7FFF)
  2 = warm gold ($273F)
  3 = cool steel slate ($45EE)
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
    """Encode an 8x8 color-index grid (values 0..3) into a 32-byte SNES 4bpp tile."""
    bp01 = bytearray()
    for y in range(8):
        p0 = 0
        p1 = 0
        for x in range(8):
            c = grid[y][x]
            bit = 0x80 >> x
            if c & 1:
                p0 |= bit
            if c & 2:
                p1 |= bit
        bp01.append(p0)
        bp01.append(p1)
    return bytes(bp01) + bytes(16)


def make_4bpp_tile(pixel_rows: list[str]) -> bytes:
    grid = [[0 if ch == "." else int(ch) for ch in row] for row in pixel_rows]
    return encode_4bpp_grid(grid)


def make_font_tile(rows: list[int], fg_color: int, shadow_color: int = 0) -> bytes:
    grid = [[0] * 8 for _ in range(8)]
    if shadow_color:
        for y in range(7):
            bits = rows[y]
            for x in range(7):
                if bits & (0x80 >> x):
                    grid[y + 1][x + 1] = shadow_color
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                grid[y][x] = fg_color
    return encode_4bpp_grid(grid)


def generate_hud_font(out_path: Path) -> None:
    """Generate 208 SNES 4bpp tiles (6656 bytes, fits inside VRAM $6000..$6FFF):
    - Tiles   0..63 : ASCII 32..95 in color 1 (white)
    - Tiles  64..127: ASCII 32..95 in color 2 (warm gold)
    - Tiles 128..191: ASCII 32..95 in color 3 (slate gray - subtle labels/controls)
    - Tiles 192..207: 16 chrome rails, corners, LLM token indicator blocks & emblems
    """
    out = bytearray()
    for fg in (1, 2, 3):
        for code in range(32, 96):
            rows = FONT_8X8.get(chr(code), [0] * 8)
            out.extend(make_font_tile(rows, fg_color=fg, shadow_color=0))

    extra_tiles = [
        # 192: top rail
        [
            "........",
            "........",
            "........",
            "........",
            "33333333",
            "........",
            "........",
            "........",
        ],
        # 193: bottom rail
        [
            "........",
            "........",
            "........",
            "33333333",
            "........",
            "........",
            "........",
            "........",
        ],
        # 194: left rail
        [
            "....3...",
            "....3...",
            "....3...",
            "....3...",
            "....3...",
            "....3...",
            "....3...",
            "....3...",
        ],
        # 195: right rail
        [
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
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
        # 200: subtle horizontal rule
        [
            "........",
            "........",
            "........",
            "33333333",
            "........",
            "........",
            "........",
            "........",
        ],
        # 201: LLM token slot empty
        [
            "........",
            ".333333.",
            ".3....3.",
            ".3....3.",
            ".3....3.",
            ".333333.",
            "........",
            "........",
        ],
        # 202: LLM token slot filled (gold)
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
        # 203: LLM token slot active pulse (white)
        [
            "........",
            ".111111.",
            ".112211.",
            ".112211.",
            ".111111.",
            ".111111.",
            "........",
            "........",
        ],
        # 204: solid slate bar
        ["33333333"] * 8,
        # 205: checkerboard dither slate tile
        [
            "3.3.3.3.",
            ".3.3.3.3",
            "3.3.3.3.",
            ".3.3.3.3",
            "3.3.3.3.",
            ".3.3.3.3",
            "3.3.3.3.",
            ".3.3.3.3",
        ],
        # 206: play indicator triangle (gold)
        [
            ".2......",
            ".22.....",
            ".222....",
            ".2222...",
            ".222....",
            ".22.....",
            ".2......",
            "........",
        ],
        # 207: spark / AI star emblem (gold + white core)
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
    for tile in extra_tiles:
        out.extend(make_4bpp_tile(tile))

    assert len(out) == 208 * 32, f"Expected 6656 bytes, got {len(out)}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    print(f"Wrote {out_path} ({len(out)} bytes = 208 4bpp tiles)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output hud_font.bin path")
    args = ap.parse_args()
    generate_hud_font(Path(args.out))


if __name__ == "__main__":
    main()
