#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 Demoscene HUD font, beveled CRT chrome, gauges & SNES keycaps.

Uses CGRAM indices 0..3 + vibe-harmonized dark metallic surfaces 12 & 15 (palette 0):
  0  = transparent (backdrop $1041 deep midnight indigo)
  1  = crisp white ($7FFF)
  2  = warm SuperFX gold ($273F)
  3  = cool steel slate ($45EE)
  12 = deep vibe-tinted bezel shadow (CGRAM 12, untouched shader dark floor)
  15 = rich vibe-tinted bezel casing (CGRAM 15, untouched shader dark accent)

Total: 256 SNES 4bpp tiles = 8,192 bytes (exact VRAM $6000..$6FFF fit).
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

PIXEL_CHAR_MAP: dict[str, int] = {
    ".": 0,
    "1": 1,   # crisp white
    "2": 2,   # warm SuperFX gold
    "3": 3,   # cool steel slate
    "C": 12,  # deep vibe-tinted bezel shadow
    "F": 15,  # rich vibe-tinted bezel casing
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
        bp01.append(p0)
        bp01.append(p1)
        bp23.append(p2)
        bp23.append(p3)
    return bytes(bp01) + bytes(bp23)


def make_4bpp_tile(pixel_rows: list[str]) -> bytes:
    assert len(pixel_rows) == 8 and all(len(r) == 8 for r in pixel_rows)
    grid = [[PIXEL_CHAR_MAP[ch] for ch in row] for row in pixel_rows]
    return encode_4bpp_grid(grid)


def make_font_tile(rows: list[int], fg_color: int) -> bytes:
    grid = [[0] * 8 for _ in range(8)]
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                grid[y][x] = fg_color
    return encode_4bpp_grid(grid)


def generate_hud_font(out_path: Path) -> None:
    """Generate 256 SNES 4bpp tiles (8,192 bytes, exact fit in VRAM $6000..$6FFF):
    - Tiles   0..63  ($00..$3F): ASCII 32..95 in color 1 (crisp white)
    - Tiles  64..127 ($40..$7F): ASCII 32..95 in color 2 (warm SuperFX gold)
    - Tiles 128..191 ($80..$BF): ASCII 32..95 in color 3 (cool steel slate)
    - Tiles 192..255 ($C0..$FF): 64 beveled CRT bezel, emblem, pill, gauge,
                                 cyberdeck terminal & SNES button-cap tiles
    """
    out = bytearray()
    for fg in (1, 2, 3):
        for code in range(32, 96):
            rows = FONT_8X8.get(chr(code), [0] * 8)
            out.extend(make_font_tile(rows, fg_color=fg))

    blank = ["........"] * 8

    # 64 bespoke 8x8 UI chrome tiles ($C0..$FF)
    chrome_tiles: dict[int, list[str]] = {
        # ---- Group 1: Beveled CRT Hardware Bezel ($C0..$C7) ----
        # $C0 (192): Top CRT bezel rail (V-flip $8000 -> Bottom CRT bezel rail)
        0xC0: [
            "........",
            "........",
            "33333333",
            "FFFFFFFF",
            "FFFFFFFF",
            "CCCCCCCC",
            "33333333",
            "........",
        ],
        # $C1 (193): Top CRT bezel center trim accent (gold pinstripe; V-flip -> bottom)
        0xC1: [
            "........",
            "........",
            "33333333",
            "FFFFFFFF",
            "22222222",
            "CCCCCCCC",
            "33333333",
            "........",
        ],
        # $C2 (194): Left CRT bezel rail (H-flip $4000 -> Right CRT bezel rail)
        0xC2: ["..3FFC3."] * 8,
        # $C3 (195): Left CRT bezel center rivet/grip accent (H-flip -> Right)
        0xC3: [
            "..3FFC3.",
            "..3FFC3.",
            "..32FC3.",
            "..312C3.",
            "..32FC3.",
            "..32FC3.",
            "..3FFC3.",
            "..3FFC3.",
        ],
        # $C4 (196): Top-Left beveled gold corner clasp (H->TR, V->BL, HV->BR)
        0xC4: [
            "........",
            "..222222",
            ".2122222",
            ".22FFFFF",
            ".22F3FFF",
            ".22FFCCC",
            ".22FFC33",
            ".22FFC3.",
        ],
        # $C5 (197): Top bezel corner clasp extension (H->TR, V->BL, HV->BR)
        0xC5: [
            "........",
            "2222....",
            "22223333",
            "FFFFFFFF",
            "FFFFFFFF",
            "CCCCCCCC",
            "33333333",
            "........",
        ],
        # $C6 (198): Left bezel corner clasp extension (H->Right, V->Bottom)
        0xC6: [
            ".22FFC3.",
            ".22FFC3.",
            ".22FFC3.",
            ".22FFC3.",
            "..3FFC3.",
            "..3FFC3.",
            "..3FFC3.",
            "..3FFC3.",
        ],
        # $C7 (199): Subtle architectural header hairline rule
        0xC7: [
            "........",
            "33333333",
            "CCCCCCCC",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # ---- Group 2: Emblems, Pills & Prompt Badges ($C8..$D3) ----
        # $C8 (200): SuperFX AI Chip + Spark Emblem (Demoscene)
        0xC8: [
            "..3..3..",
            ".222222.",
            "32C11C23",
            ".212212.",
            ".212212.",
            "32C11C23",
            ".222222.",
            "..3..3..",
        ],
        # $C9 (201): SuperFX Lightning-Silicon Emblem (Raw JIT)
        0xC9: [
            ".333333.",
            "3CC22CC3",
            "3C212CC3",
            "321122C3",
            "3CC21123",
            "3CCC2123",
            "3CC22CC3",
            ".333333.",
        ],
        # $CA (202): Rounded Gold Pill Left Bracket (H-flip $4000 -> Right)
        0xCA: [
            "....2222",
            "...21...",
            "..22....",
            "..22....",
            "..22....",
            "...22...",
            "....2222",
            "........",
        ],
        # $CB (203): Rounded Slate Pill Left Bracket (H-flip $4000 -> Right)
        0xCB: [
            "....3333",
            "...33...",
            "..33....",
            "..33....",
            "..33....",
            "...33...",
            "....3333",
            "........",
        ],
        # $CC (204): Live Play Indicator Triangle (gold + white glint)
        0xCC: [
            ".2......",
            ".21.....",
            ".212....",
            ".2122...",
            ".222....",
            ".22.....",
            ".2......",
            "........",
        ],
        # $CD (205): Pause Indicator Bars (slate)
        0xCD: [
            "........",
            ".33..33.",
            ".33..33.",
            ".33..33.",
            ".33..33.",
            ".33..33.",
            "........",
            "........",
        ],
        # $CE (206): Live Streaming Cursor Block (gold + white core)
        0xCE: [
            "........",
            ".22222..",
            ".21112..",
            ".21112..",
            ".21112..",
            ".22222..",
            "........",
            "........",
        ],
        # $CF (207): Crisp Terminal Prompt Chevron (>)
        0xCF: [
            "........",
            ".22.....",
            ".212....",
            ".2112...",
            ".212....",
            ".22.....",
            "........",
            "........",
        ],
        # $D0 (208): Subtle vertical header separator
        0xD0: [
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "........",
        ],
        # $D1 (209): Glowing gold bullet dot
        0xD1: [
            "........",
            "........",
            "...22...",
            "..2122..",
            "...22...",
            "........",
            "........",
            "........",
        ],
        # $D2 (210): Architectural divider left endcap (H-flip -> Right)
        0xD2: [
            "........",
            ".2233333",
            "..CCCCCC",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # ---- Group 3: Horizontal [GEN] Progress Bar ($D4..$D8) ----
        # $D4 (212): Horizontal progress track empty (mid)
        0xD4: [
            "........",
            "33333333",
            "CCCCCCCC",
            "........",
            "........",
            "CCCCCCCC",
            "33333333",
            "........",
        ],
        # $D5 (213): Horizontal progress track filled (gold, mid)
        0xD5: [
            "........",
            "33333333",
            "C222222C",
            ".211112.",
            ".222222.",
            "C222222C",
            "33333333",
            "........",
        ],
        # $D6 (214): Horizontal progress active head (white+gold pulse)
        0xD6: [
            "........",
            "22222222",
            "21111112",
            "11111111",
            "11111111",
            "21111112",
            "22222222",
            "........",
        ],
        # $D7 (215): Horizontal progress left cap empty (H-flip -> right empty)
        0xD7: [
            "........",
            "..333333",
            ".3CCCCCC",
            ".3......",
            ".3......",
            ".3CCCCCC",
            "..333333",
            "........",
        ],
        # $D8 (216): Horizontal progress left cap filled (H-flip -> right filled)
        0xD8: [
            "........",
            "..333333",
            ".322222C",
            ".321112.",
            ".322222.",
            ".322222C",
            "..333333",
            "........",
        ],
        # ---- Group 4: Vertical Hardware LED Meter ($DC..$DF) ----
        # $DC (220): Vertical gauge top cap (V-flip $8000 -> bottom cap)
        0xDC: [
            "........",
            "........",
            "........",
            "........",
            "..3333..",
            ".3FFFF3.",
            ".3CCCC3.",
            ".3....3.",
        ],
        # $DD (221): Vertical LED segment empty (dark recessed slot)
        0xDD: [
            ".3....3.",
            ".3CCCC3.",
            ".3C..C3.",
            ".3C..C3.",
            ".3C..C3.",
            ".3CCCC3.",
            ".3....3.",
            ".3....3.",
        ],
        # $DE (222): Vertical LED segment filled (warm gold glow)
        0xDE: [
            ".3....3.",
            ".322223.",
            ".321123.",
            ".322223.",
            ".322223.",
            ".3CCCC3.",
            ".3....3.",
            ".3....3.",
        ],
        # $DF (223): Vertical LED segment peak/active tip (bright white + gold)
        0xDF: [
            ".3....3.",
            ".211112.",
            ".211112.",
            ".211112.",
            ".221122.",
            ".322223.",
            ".3....3.",
            ".3....3.",
        ],
        # ---- Group 5: Framed Cyberdeck Terminal Dock ($E4..$E5) ----
        # $E4 (228): Terminal Top-Left corner bracket (H->TR, V->BL, HV->BR)
        0xE4: [
            "...22222",
            "..21....",
            "..2F....",
            "..3F....",
            "..3F....",
            "..3F....",
            "..3F....",
            "..3F....",
        ],
        # $E5 (229): Terminal Mid-Left vertical rail (H-flip -> Mid-Right)
        0xE5: ["..3F...."] * 8,
        # ---- Group 6: Crisp 8x8 Pixel-Art SNES Button Keycaps ($EA..$F0) ----
        # $EA (234): (A) primary action keycap (gold bezel, white A)
        0xEA: [
            ".222222.",
            "2..11..2",
            "2.1..1.2",
            "2.1111.2",
            "2.1..1.2",
            "2.1..1.2",
            ".222222.",
            "........",
        ],
        # $EB (235): (X) toggle keycap (slate bezel, white X)
        0xEB: [
            ".333333.",
            "3.1..1.3",
            "3.1..1.3",
            "3..11..3",
            "3.1..1.3",
            "3.1..1.3",
            ".333333.",
            "........",
        ],
        # $EC (236): (L) shoulder keycap (slate bezel, white L)
        0xEC: [
            ".333333.",
            "3.1....3",
            "3.1....3",
            "3.1....3",
            "3.1....3",
            "3.1111.3",
            ".333333.",
            "........",
        ],
        # $ED (237): (R) shoulder keycap (slate bezel, white R)
        0xED: [
            ".333333.",
            "3.111..3",
            "3.1..1.3",
            "3.111..3",
            "3.1.1..3",
            "3.1..1.3",
            ".333333.",
            "........",
        ],
        # $EE (238): (+) classic SNES D-Pad cross glyph
        0xEE: [
            "..3333..",
            "..3113..",
            "33311333",
            "31122113",
            "31122113",
            "33311333",
            "..3113..",
            "..3333..",
        ],
        # $EF (239): (ST left half of 2-tile Start pill
        0xEF: [
            ".3333333",
            "3..1111.",
            "3.1.....",
            "3..111..",
            "3.....1.",
            "3.1111..",
            ".3333333",
            "........",
        ],
        # $F0 (240): T) right half of 2-tile Start pill
        0xF0: [
            "3333333.",
            ".11111.3",
            "...1...3",
            "...1...3",
            "...1...3",
            "...1...3",
            "3333333.",
            "........",
        ],
    }

    for tile_id in range(0xC0, 0x100):
        out.extend(make_4bpp_tile(chrome_tiles.get(tile_id, blank)))

    assert len(out) == 256 * 32, f"Expected 8192 bytes, got {len(out)}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    print(f"Wrote {out_path} ({len(out)} bytes = 256 4bpp tiles)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output hud_font.bin path")
    args = ap.parse_args()
    generate_hud_font(Path(args.out))


if __name__ == "__main__":
    main()
