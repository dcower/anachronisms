#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 HUD font, viewport chrome, and progress bar tiles."""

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


def encode_4bpp_tile(pixel_rows: list[str]) -> bytes:
    """Encode an 8x8 hex-char grid ('.'=0, '1'-'9','A'-'F'=1..15) into a 32-byte SNES 4bpp tile."""
    assert len(pixel_rows) == 8, f"Expected 8 rows, got {len(pixel_rows)}"
    bp01 = bytearray()
    bp23 = bytearray()
    for y in range(8):
        row = pixel_rows[y]
        assert len(row) == 8, f"Row {y} has len {len(row)} != 8: {row!r}"
        p0 = p1 = p2 = p3 = 0
        for x, ch in enumerate(row):
            c = 0 if ch == "." else int(ch, 16)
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


def make_font_tile_on_panel(rows: list[int], fg: int, bg: int = 4, shadow: int = 5) -> bytes:
    """Render an 8x8 glyph with crisp 1px bottom-right drop shadow on a solid panel color."""
    grid = [[bg] * 8 for _ in range(8)]
    for y in range(7):
        bits = rows[y]
        for x in range(7):
            if bits & (0x80 >> x):
                grid[y + 1][x + 1] = shadow
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                grid[y][x] = fg
    hex_rows = ["".join(f"{c:X}" if c else "." for c in r) for r in grid]
    return encode_4bpp_tile(hex_rows)


def make_pill_4tiles(
    text: str,
    fill: str,
    hi: str,
    lo: str,
    fg: str = "1",
    shadow: str = "5",
    panel: str = "4",
) -> list[bytes]:
    """Render a sleek 32x8 (4-tile) rounded illuminated hardware pill badge with centered mini-text."""
    MINI = {
        " ": ["...", "...", "...", "...", "..."],
        "A": [".1.", "1.1", "111", "1.1", "1.1"],
        "D": ["11.", "1.1", "1.1", "1.1", "11."],
        "H": ["1.1", "1.1", "111", "1.1", "1.1"],
        "L": ["1..", "1..", "1..", "1..", "111"],
        "O": ["111", "1.1", "1.1", "1.1", "111"],
        "T": ["111", ".1.", ".1.", ".1.", ".1."],
        "U": ["1.1", "1.1", "1.1", "1.1", "111"],
    }
    w = 32
    grid = [[panel] * w for _ in range(8)]
    for x in range(2, w - 2):
        grid[0][x] = hi
        grid[6][x] = lo
        grid[7][x] = shadow
    for y in range(1, 6):
        grid[y][1] = hi
        grid[y][w - 2] = lo
        for x in range(2, w - 2):
            grid[y][x] = fill
    grid[1][2] = hi
    grid[5][w - 3] = lo
    grid[6][w - 2] = shadow
    grid[7][w - 3] = shadow

    s = text.strip()
    pitch = 5 if len(s) <= 4 else 4
    total_w = len(s) * pitch - (pitch - 3)
    start_x = (w - total_w) // 2
    for i, ch in enumerate(s):
        glyph = MINI[ch]
        gx = start_x + i * pitch
        for ry in range(5):
            for rx in range(3):
                if glyph[ry][rx] == "1":
                    if ry + 2 < 7 and gx + rx + 1 < w - 1:
                        grid[ry + 2][gx + rx + 1] = shadow
        for ry in range(5):
            for rx in range(3):
                if glyph[ry][rx] == "1":
                    grid[ry + 1][gx + rx] = fg

    tiles = []
    for t in range(4):
        rows = ["".join(grid[y][t * 8 : (t + 1) * 8]) for y in range(8)]
        tiles.append(encode_4bpp_tile(rows))
    return tiles


def generate_hud_font(out_path: Path) -> None:
    """Generate 256 SNES 4bpp tiles (8,192 bytes) for the 1993 SuperFX Persian Cat Gen HUD:
      - Tile    0     : Transparent blank (viewport & outer navy margin)
      - Tiles   1..63 : ASCII 33..95 in Pure White (1) + drop-shadow (5) on Dark Panel (4)
      - Tile   64     : Solid Dark Slate Panel fill (4)
      - Tiles  65..127: ASCII 33..95 in Warm Gold (2) + drop-shadow (5) on Dark Panel (4)
      - Tile  128     : Solid Dark Slate Panel fill (4)
      - Tiles 129..191: ASCII 33..95 in Ice-Silver (15) + drop-shadow (5) on Dark Panel (4)
      - Tiles 192..255: Beveled CRT frame, side streaming meter, panel bevels, colored SNES
                        buttons, 4bpp Persian cat emblem, graphical progress bar & mode pills.
    """
    out = bytearray()

    # Bank 0 (Tiles 0..63): White on Panel (Tile 0 stays strictly transparent!)
    out.extend(bytes(32))
    for code in range(33, 96):
        out.extend(make_font_tile_on_panel(FONT_8X8.get(chr(code), [0] * 8), fg=1))

    # Bank 1 (Tiles 64..127): Warm Gold on Panel (Tile 64 = solid panel fill 4)
    out.extend(encode_4bpp_tile(["44444444"] * 8))
    for code in range(33, 96):
        out.extend(make_font_tile_on_panel(FONT_8X8.get(chr(code), [0] * 8), fg=2))

    # Bank 2 (Tiles 128..191): Ice-Silver (15) on Panel (Tile 128 = solid panel fill 4)
    out.extend(encode_4bpp_tile(["44444444"] * 8))
    for code in range(33, 96):
        out.extend(make_font_tile_on_panel(FONT_8X8.get(chr(code), [0] * 8), fg=15))

    assert len(out) == 192 * 32

    # ---- Tiles 192..210: CRT Viewport Bevel & Side Trim (SAFE COLORS 0, 1, 2, 3 ONLY!) ----
    safe_chrome = [
        # 192 ($C0): CRT Top Bevel Rail
        [
            "........",
            "........",
            "11111111",
            "33333333",
            "33333333",
            "3.3.3.3.",
            "........",
            "33333333",
        ],
        # 193 ($C1): CRT Bottom Bevel Rail
        [
            "11111111",
            "........",
            "3.3.3.3.",
            "33333333",
            "33333333",
            "33333333",
            "........",
            "........",
        ],
        # 194 ($C2): CRT Left Bevel Rail
        [
            "..1333.3",
            "..133..3",
            "..1333.3",
            "..133..3",
            "..1333.3",
            "..133..3",
            "..1333.3",
            "..133..3",
        ],
        # 195 ($C3): CRT Right Bevel Rail
        [
            "1.3333..",
            "1..333..",
            "1.3333..",
            "1..333..",
            "1.3333..",
            "1..333..",
            "1.3333..",
            "1..333..",
        ],
        # 196 ($C4): CRT Top-Left Riveted Gold/Steel Corner Bracket
        [
            "........",
            ".2222222",
            ".2111111",
            ".2131333",
            ".2133333",
            ".21333.3",
            ".2133...",
            ".2133..3",
        ],
        # 197 ($C5): CRT Top-Right Riveted Gold/Steel Corner Bracket
        [
            "........",
            "2222222.",
            "1111112.",
            "3331332.",
            "3333332.",
            "3.33332.",
            "...3332.",
            "3..3332.",
        ],
        # 198 ($C6): CRT Bottom-Left Riveted Gold/Steel Corner Bracket
        [
            ".2133..1",
            ".2133...",
            ".21333.3",
            ".2133333",
            ".2131333",
            ".2333333",
            ".2222222",
            "........",
        ],
        # 199 ($C7): CRT Bottom-Right Riveted Gold/Steel Corner Bracket
        [
            "1..3332.",
            "...3332.",
            "3.33332.",
            "3333332.",
            "3331332.",
            "3333332.",
            "2222222.",
            "........",
        ],
        # 200 ($C8): CRT Top Center Hardware Notch Left
        [
            "........",
            "......22",
            "11111112",
            "33333322",
            "33333333",
            "3.3.3.3.",
            "........",
            "33333333",
        ],
        # 201 ($C9): CRT Top Center Hardware Notch Right
        [
            "........",
            "22......",
            "21111111",
            "22333333",
            "33333333",
            "3.3.3.3.",
            "........",
            "33333333",
        ],
        # 202 ($CA): CRT Bottom Center Hardware Notch Left
        [
            "11111111",
            "........",
            "3.3.3.3.",
            "33333333",
            "33333322",
            "33333322",
            "......22",
            "........",
        ],
        # 203 ($CB): CRT Bottom Center Hardware Notch Right
        [
            "11111111",
            "........",
            "3.3.3.3.",
            "33333333",
            "22333333",
            "22333333",
            "22......",
            "........",
        ],
        # 204 ($CC): Side Hardware Trim Top Cap
        [
            "........",
            "........",
            "..133...",
            "..3.3...",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
        ],
        # 205 ($CD): Side Hardware Trim Vertical Rib
        [
            "...3....",
            "...3....",
            "...3....",
            "..33....",
            "...3....",
            "...3....",
            "...3....",
            "...3....",
        ],
        # 206 ($CE): Side Hardware Trim Gold Center Accent
        [
            "...3....",
            "...3....",
            "..222...",
            "..212...",
            "..222...",
            "...3....",
            "...3....",
            "...3....",
        ],
        # 207 ($CF): Side Hardware Trim Bottom Cap
        [
            "...3....",
            "...3....",
            "...3....",
            "...3....",
            "..3.3...",
            "..333...",
            "........",
            "........",
        ],
        # 208 ($D0): Vertical Strip Meter — Unfilled Slot
        [
            "...3....",
            "..3.3...",
            "..3.3...",
            "..3.3...",
            "..3.3...",
            "..3.3...",
            "...3....",
            "...3....",
        ],
        # 209 ($D1): Vertical Strip Meter — Completed Gold LED
        [
            "...3....",
            "..212...",
            "..222...",
            "..222...",
            "..222...",
            "..222...",
            "...3....",
            "...3....",
        ],
        # 210 ($D2): Vertical Strip Meter — Active Streaming White Pulse
        [
            "...3....",
            "..111...",
            "..111...",
            "..111...",
            "..111...",
            "..111...",
            "...3....",
            "...3....",
        ],
    ]
    for tile in safe_chrome:
        out.extend(encode_4bpp_tile(tile))

    # ---- Tiles 211..239: Panel Chrome, Colored SNES Buttons, 4bpp Cat Emblem, Progress Bar ----
    rich_chrome = [
        # 211 ($D3): Panel Top Bevel Edge
        [
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "77777777",
            "66666666",
        ],
        # 212 ($D4): Panel Top-Left Corner Cap (col 0)
        [
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "......77",
            ".....766",
        ],
        # 213 ($D5): Panel Top-Right Corner Cap (col 31)
        [
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "77......",
            "665.....",
        ],
        # 214 ($D6): Panel Left Edge Cap (col 0)
        [
            ".....764",
            ".....764",
            ".....764",
            ".....764",
            ".....764",
            ".....764",
            ".....764",
            ".....764",
        ],
        # 215 ($D7): Panel Right Edge Cap (col 31)
        [
            "465.....",
            "465.....",
            "465.....",
            "465.....",
            "465.....",
            "465.....",
            "465.....",
            "465.....",
        ],
        # 216 ($D8): Panel Bottom Bevel Edge
        [
            "66666666",
            "55555555",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 217 ($D9): Panel Bottom-Left Corner Cap (col 0)
        [
            ".....666",
            "......55",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 218 ($DA): Panel Bottom-Right Corner Cap (col 31)
        [
            "665.....",
            "55......",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 219 ($DB): Panel Vertical Engraved Divider
        [
            "44456444",
            "44456444",
            "44456444",
            "44456444",
            "44456444",
            "44456444",
            "44456444",
            "44444444",
        ],
        # 220 ($DC): Panel Gold Diamond Separator
        [
            "44444444",
            "44444444",
            "44424444",
            "4421E444",
            "444E5444",
            "44445444",
            "44444444",
            "44444444",
        ],
        # 221 ($DD): [D-PAD] Cross Icon (high-contrast silver/gunmetal + white specular!)
        [
            "441FF444",
            "44F76544",
            "1FF76FF4",
            "F7656775",
            "66677665",
            "45566555",
            "44466544",
            "44455544",
        ],
        # 222 ($DE): [A] Emerald Green SNES Button
        [
            "44888844",
            "48811884",
            "88188188",
            "88111188",
            "88188188",
            "49199195",
            "44999954",
            "44455544",
        ],
        # 223 ($DF): [B] Coral-Red SNES Button
        [
            "44CCCC44",
            "4C111CC4",
            "CC1CC1CC",
            "CC111CCC",
            "CC1CC1CC",
            "4E111EE5",
            "44EEEE54",
            "44455544",
        ],
        # 224 ($E0): [X] Sky-Blue SNES Button
        [
            "44AAAA44",
            "4A1AA1A4",
            "AA1AA1AA",
            "AAA11AAA",
            "AA1AA1AA",
            "4B1BB1B5",
            "44BBBB54",
            "44455544",
        ],
        # 225 ($E1): [L] SNES Lavender-Purple Shoulder Cap
        [
            "47777774",
            "7D1DDDD7",
            "DD1DDDDD",
            "DD1DDDDD",
            "DD1111DD",
            "66666666",
            "45555554",
            "44444444",
        ],
        # 226 ($E2): [R] SNES Lavender-Purple Shoulder Cap
        [
            "47777774",
            "7D111DD7",
            "DD1DD1DD",
            "DD111DDD",
            "DD1DD1DD",
            "66666666",
            "45555554",
            "44444444",
        ],
        # 227 ($E3): [SEL left half]
        [
            "44777777",
            "47DDDDDD",
            "7D111D11",
            "6D1DDD1D",
            "6D111D11",
            "6DDD1D1D",
            "46111D11",
            "44555555",
        ],
        # 228 ($E4): [SEL right half]
        [
            "77777744",
            "DDDDDD64",
            "1D1DDD65",
            "DD1DDD65",
            "1D1DDD65",
            "DD1DDD65",
            "1D111665",
            "55555544",
        ],
        # 229 ($E5): [ST left half]
        [
            "44777777",
            "47DDDDDD",
            "7DDD111D",
            "6DDD1DDD",
            "6DDD111D",
            "6DDDDD1D",
            "46DD111D",
            "44555555",
        ],
        # 230 ($E6): [ST right half]
        [
            "77777744",
            "DDDDDD64",
            "111DDD65",
            "D1DDDD65",
            "D1DDDD65",
            "D1DDDD65",
            "D1DDD665",
            "55555544",
        ],
        # 231 ($E7): 4bpp Multi-Color Persian Cat Emblem (gold fur, white cheeks, emerald eyes, coral nose!)
        [
            "42444424",
            "42244224",
            "42122124",
            "22822822",
            "122CC221",
            "41122115",
            "44EEEEE5",
            "44455554",
        ],
        # 232 ($E8): Live Status LED — Emerald Glow (READY)
        [
            "44444444",
            "44688644",
            "46818864",
            "46888865",
            "46988965",
            "44699654",
            "44455544",
            "44444444",
        ],
        # 233 ($E9): Live Status LED — Sky-Blue Glow (GEN/MAP)
        [
            "44444444",
            "446AA644",
            "46A1AA64",
            "46AAAA65",
            "46BAAB65",
            "446BB654",
            "44455544",
            "44444444",
        ],
        # 234 ($EA): Progress Bar Left Chrome Endcap
        [
            "44444777",
            "44447655",
            "44447655",
            "44447655",
            "44447655",
            "44447655",
            "44444666",
            "44444555",
        ],
        # 235 ($EB): Progress Bar Right Chrome Endcap
        [
            "77744444",
            "55664444",
            "55665444",
            "55665444",
            "55665444",
            "55665444",
            "66654444",
            "55544444",
        ],
        # 236 ($EC): Progress Bar Empty Recessed Slot
        [
            "77777777",
            "56666665",
            "56555565",
            "56555565",
            "56555565",
            "56666665",
            "66666666",
            "55555555",
        ],
        # 237 ($ED): Progress Bar Filled Beveled Gold/Emerald LED Slot
        [
            "77777777",
            "51222225",
            "52222225",
            "52222225",
            "522222E5",
            "5EEEEEE5",
            "66666666",
            "55555555",
        ],
        # 238 ($EE): Progress Bar Active Sky-Blue Pulse Slot
        [
            "77777777",
            "5111AAA5",
            "51AAAAA5",
            "5AAAAAA5",
            "5AAAAAB5",
            "5BBBBBB5",
            "66666666",
            "55555555",
        ],
        # 239 ($EF): Progress Bar Completed Emerald Slot (when READY!)
        [
            "77777777",
            "51888885",
            "58888885",
            "58888885",
            "58888895",
            "59999995",
            "66666666",
            "55555555",
        ],
    ]
    for tile in rich_chrome:
        out.extend(encode_4bpp_tile(tile))

    # ---- Tiles 240..247: 4-Tile Illuminated Hardware Mode Pills ----
    # 240..243 ($F0..$F3): AUTO (Emerald-lit hardware badge!)
    for t in make_pill_4tiles("AUTO", fill="9", hi="8", lo="5", fg="1", shadow="5"):
        out.extend(t)
    # 244..247 ($F4..$F7): HOLD (Recessed slate/silver hardware badge!)
    for t in make_pill_4tiles("HOLD", fill="5", hi="7", lo="6", fg="F", shadow="5"):
        out.extend(t)

    # ---- Tiles 248..250 ($F8..$FA): 32-Tick Smooth Sub-Tile Progress Bar Slots ----
    sub_bar_tiles = [
        # 248 ($F8): Progress Bar 1/4 Filled (Gold + Sky-Blue Active Head)
        [
            "77777777",
            "51A66665",
            "52A55565",
            "52A55565",
            "52B55565",
            "5EB66665",
            "66666666",
            "55555555",
        ],
        # 249 ($F9): Progress Bar 2/4 Filled (Gold + Sky-Blue Active Head)
        [
            "77777777",
            "5121A665",
            "522AA565",
            "522AA565",
            "522AB565",
            "5EEBB665",
            "66666666",
            "55555555",
        ],
        # 250 ($FA): Progress Bar 3/4 Filled (Gold + Sky-Blue Active Head)
        [
            "77777777",
            "51222165",
            "52222A65",
            "52222A65",
            "5222EB65",
            "5EEEEB65",
            "66666666",
            "55555555",
        ],
    ]
    for tile in sub_bar_tiles:
        out.extend(encode_4bpp_tile(tile))

    # ---- Tiles 251..254 ($FB..$FE): CRT Bezel 4px Scanline Cursor (SAFE COLORS 0..3 ONLY!) ----
    scanline_bezel_tiles = [
        # 251 ($FB): CRT Left Bevel Rail — Top 4px Active Scanline Marker
        [
            ".2122212",
            "21121112",
            "21121112",
            ".2122212",
            "..1333.3",
            "..133..3",
            "..1333.3",
            "..133..3",
        ],
        # 252 ($FC): CRT Left Bevel Rail — Bottom 4px Active Scanline Marker
        [
            "..1333.3",
            "..133..3",
            "..1333.3",
            "..133..3",
            ".2122212",
            "21121112",
            "21121112",
            ".2122212",
        ],
        # 253 ($FD): CRT Right Bevel Rail — Top 4px Active Scanline Marker
        [
            "2122212.",
            "21112112",
            "21112112",
            "2122212.",
            "1.3333..",
            "1..333..",
            "1.3333..",
            "1..333..",
        ],
        # 254 ($FE): CRT Right Bevel Rail — Bottom 4px Active Scanline Marker
        [
            "1.3333..",
            "1..333..",
            "1.3333..",
            "1..333..",
            "2122212.",
            "21112112",
            "21112112",
            "2122212.",
        ],
    ]
    for tile in scanline_bezel_tiles:
        out.extend(encode_4bpp_tile(tile))

    while len(out) < 256 * 32:
        out.extend(bytes(32))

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
