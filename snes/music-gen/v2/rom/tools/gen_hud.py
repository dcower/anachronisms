#!/usr/bin/env python3
"""Generate crisp 1993 SNES Mode 1 Tracker Visualizer 4bpp tile assets (hud_assets.bin).

Output binary layout (hud_assets.bin = 8,192 B = 256 x 32 B 4bpp tiles -> VRAM $0000..$0FFF,
shared by BG1, BG2, and OBJ via OBSEL=$00):
  - Tiles   0.. 63: Crisp 8x8 ASCII 32..95 in color 1 (white/bright per palette)
  - Tiles  64..127: Crisp 8x8 ASCII 32..95 in color 2 (gold/accent per palette)
  - Tiles 128..191: Crisp 8x8 ASCII 32..95 in color 3 (slate/muted per palette)
  - Tiles 192..207: 16 beveled metallic frame/divider/panel backdrop tiles (BG1 chrome!)
  - Tiles 208..215: 8 piano-roll note & sustain block tiles:
      208: empty grid cell (subtle dark beat line)
      209: empty grid cell (subtle bar-downbeat accent line)
      210: note ATTACK block (bright glossy 16-bit synth pill, beveled!)
      211: note SUSTAIN bar (sleek glowing horizontal tail!)
      212: chord/arp dot/block (compact harmonic gem)
      213: drum KICK/SNARE punch marker (diamond/impact block)
      214: drum HAT/CRASH tick marker (crisp upper spark)
      215: drum TOM/COMBO marker (dual hit block)
  - Tiles 216..223: 8 VU meter / progress bar & 3-CPU LED tiles:
      216: VU meter empty slot
      217..220: VU meter lit bar (green / lime / gold / coral)
      221: CPU LED OFF (dim recessed bezel)
      222: CPU LED ON (bright glowing indicator!)
      223: Eighth-note emblem (♪) for studio header!
  - Tiles 224..231: 8 glowing Playhead OAM sprite tiles & studio badges:
      224: Playhead vertical beam (translucent highlight rail!)
      225: Playhead top arrow cap
      226: Solid recessed dark panel fill (color 4)
      227: Solid recessed medium panel fill (color 5)
      228: Pill left rounded cap (color 6)
      229: Pill middle fill (color 6)
      230: Pill right rounded cap (color 6)
      231: Accent divider bar (color 2)
  - Tiles 232..255: Pixel-art colored SNES button caps & progress segments (24 tiles)
"""

from __future__ import annotations

import argparse
from pathlib import Path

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


def make_4bpp_tile(rows: list[str]) -> bytes:
    assert len(rows) == 8
    grid = [[0 if ch == "." else int(ch, 16) for ch in r] for r in rows]
    for r in grid:
        assert len(r) == 8
    return encode_4bpp_grid(grid)


def make_font_tile(rows: list[int], fg: int) -> bytes:
    grid = [[fg if (rows[y] & (0x80 >> x)) else 0 for x in range(8)] for y in range(8)]
    return encode_4bpp_grid(grid)


def build_assets(out_path: Path) -> None:
    tiles: list[bytes] = []

    # 0..191: ASCII 32..95 in 3 foreground colors (1=bright, 2=accent/gold, 3=slate)
    for fg in (1, 2, 3):
        for code in range(32, 96):
            tiles.append(make_font_tile(FONT_8X8[chr(code)], fg))
    assert len(tiles) == 192

    # 192..207: 16 beveled metallic frame & divider chrome tiles
    # Palette conventions (BG1/BG2 Pal 0..7):
    #   0=transparent, 1=bright white, 2=style accent/gold, 3=muted slate,
    #   4=deep panel bg, 5=mid panel bg, 6=steel highlight, 7=steel shadow,
    #   8=cyan lead, 9=emerald chord, A=amber bass, B=coral drum,
    #   C=bright green VU, D=yellow VU, E=red VU, F=pure white specular
    tiles.extend([
        # 192: Top-left metallic corner
        make_4bpp_tile([
            "66666666",
            "62222222",
            "62777777",
            "62744444",
            "62744444",
            "62744444",
            "62744444",
            "62744444",
        ]),
        # 193: Top horizontal bezel
        make_4bpp_tile([
            "66666666",
            "22222222",
            "77777777",
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "44444444",
        ]),
        # 194: Top-right metallic corner
        make_4bpp_tile([
            "66666666",
            "22222227",
            "77777727",
            "44444727",
            "44444727",
            "44444727",
            "44444727",
            "44444727",
        ]),
        # 195: Left vertical bezel
        make_4bpp_tile([
            "66744444",
            "66744444",
            "66744444",
            "66744444",
            "66744444",
            "66744444",
            "66744444",
            "66744444",
        ]),
        # 196: Right vertical bezel
        make_4bpp_tile([
            "44444767",
            "44444767",
            "44444767",
            "44444767",
            "44444767",
            "44444767",
            "44444767",
            "44444767",
        ]),
        # 197: Bottom-left metallic corner
        make_4bpp_tile([
            "62744444",
            "62744444",
            "62744444",
            "62744444",
            "62744444",
            "62777777",
            "62222222",
            "77777777",
        ]),
        # 198: Bottom horizontal bezel
        make_4bpp_tile([
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "66666666",
            "22222222",
            "77777777",
        ]),
        # 199: Bottom-right metallic corner
        make_4bpp_tile([
            "44444727",
            "44444727",
            "44444727",
            "44444727",
            "44444727",
            "77777727",
            "22222227",
            "77777777",
        ]),
        # 200: Horizontal thin divider
        make_4bpp_tile([
            "44444444",
            "44444444",
            "44444444",
            "77777777",
            "66666666",
            "44444444",
            "44444444",
            "44444444",
        ]),
        # 201: Vertical thin divider (between NOW and NEXT bars)
        make_4bpp_tile([
            "44476444",
            "44476444",
            "44476444",
            "44476444",
            "44476444",
            "44476444",
            "44476444",
            "44476444",
        ]),
        # 202: Cross intersection divider
        make_4bpp_tile([
            "44476444",
            "44476444",
            "44476444",
            "77776777",
            "66676666",
            "44476444",
            "44476444",
            "44476444",
        ]),
        # 203: Header bar fill (recessed studio dark blue/slate)
        make_4bpp_tile([
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "77777777",
        ]),
        # 204: Accent highlight stripe (top strip of header)
        make_4bpp_tile([
            "22222222",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "77777777",
        ]),
        # 205: Track label badge backdrop
        make_4bpp_tile([
            "66666666",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "77777777",
            "44444444",
        ]),
        # 206: Recessed piano-roll dark cell (even beat)
        make_4bpp_tile([
            "44444447",
            "44444447",
            "44444447",
            "44444447",
            "44444447",
            "44444447",
            "44444447",
            "77777777",
        ]),
        # 207: Recessed piano-roll odd beat cell (beat separator)
        make_4bpp_tile([
            "54444447",
            "54444447",
            "54444447",
            "54444447",
            "54444447",
            "54444447",
            "54444447",
            "77777777",
        ]),
    ])
    assert len(tiles) == 208

    # 208..215: Piano-roll Note / Sustain / Chord / Drum tiles (using palette colors 1/2/3/8/9/A/B!)
    # Note: we pick per-track palette (Pal 1=Lead Cyan, Pal 2=Chord Emerald, Pal 3=Bass Amber, Pal 4=Drum Coral)
    # so color 1=highlight, color 2=body, color 3=deep shade inside each track palette!
    tiles.extend([
        # 208: Piano-roll empty cell (transparent on BG2, or subtle dot)
        make_4bpp_tile([
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ]),
        # 209: Subtle beat guide dot
        make_4bpp_tile([
            "........",
            "........",
            "........",
            "...3....",
            "........",
            "........",
            "........",
            "........",
        ]),
        # 210: Glossy 16-bit Note ATTACK block!
        make_4bpp_tile([
            "........",
            ".111111.",
            "11222222",
            "12222223",
            "12222223",
            "12222223",
            ".333333.",
            "........",
        ]),
        # 211: Glowing Note SUSTAIN bar!
        make_4bpp_tile([
            "........",
            "........",
            "11111111",
            "22222222",
            "22222222",
            "33333333",
            "........",
            "........",
        ]),
        # 212: Chord / Arp gem block
        make_4bpp_tile([
            "........",
            "..1111..",
            ".122223.",
            ".122223.",
            ".122223.",
            "..3333..",
            "........",
            "........",
        ]),
        # 213: Drum KICK / SNARE punch diamond!
        make_4bpp_tile([
            "........",
            "...11...",
            "..1221..",
            ".122223.",
            ".122223.",
            "..3223..",
            "...33...",
            "........",
        ]),
        # 214: Drum HI-HAT / CRASH spark!
        make_4bpp_tile([
            "........",
            "...11...",
            "..1111..",
            "...22...",
            "........",
            "........",
            "........",
            "........",
        ]),
        # 215: Drum TOM / DUAL hit marker!
        make_4bpp_tile([
            "........",
            ".11..11.",
            ".22..22.",
            ".33..33.",
            ".111111.",
            ".222222.",
            ".333333.",
            "........",
        ]),
    ])
    assert len(tiles) == 216

    # 216..223: VU Meter segments + 3-CPU LEDs + Musical Note Emblem
    tiles.extend([
        # 216: VU meter empty slot
        make_4bpp_tile([
            "........",
            ".777777.",
            ".744447.",
            ".744447.",
            ".744447.",
            ".744447.",
            ".777777.",
            "........",
        ]),
        # 217: VU meter lit LOW (emerald C)
        make_4bpp_tile([
            "........",
            ".1CCCCC.",
            ".CCCCCC.",
            ".CCCCCC.",
            ".CCCCCC.",
            ".777777.",
            "........",
            "........",
        ]),
        # 218: VU meter lit MID (gold D)
        make_4bpp_tile([
            "........",
            ".1DDDDD.",
            ".DDDDDD.",
            ".DDDDDD.",
            ".DDDDDD.",
            ".777777.",
            "........",
            "........",
        ]),
        # 219: VU meter lit PEAK (coral/red E)
        make_4bpp_tile([
            "........",
            ".1EEEEE.",
            ".EEEEEE.",
            ".EEEEEE.",
            ".EEEEEE.",
            ".777777.",
            "........",
            "........",
        ]),
        # 220: GSU progress fill bar (accent 2)
        make_4bpp_tile([
            "........",
            "........",
            "11111111",
            "22222222",
            "22222222",
            "77777777",
            "........",
            "........",
        ]),
        # 221: CPU LED OFF (recessed dark)
        make_4bpp_tile([
            "........",
            "..7777..",
            ".744447.",
            ".743347.",
            ".743347.",
            ".744447.",
            "..7777..",
            "........",
        ]),
        # 222: CPU LED ON (glowing bright!)
        make_4bpp_tile([
            "........",
            "..2222..",
            ".211112.",
            ".21FF12.",
            ".21FF12.",
            ".222222.",
            "..7777..",
            "........",
        ]),
        # 223: Eighth-note Music Emblem (♪)
        make_4bpp_tile([
            "...2222.",
            "...21122",
            "...2..2.",
            "...2....",
            ".222....",
            "2112....",
            "2222....",
            ".22.....",
        ]),
    ])
    assert len(tiles) == 224

    # 224..231: Glowing Playhead OAM Sprite + Studio Panels
    tiles.extend([
        # 224: Playhead vertical beam (OAM sprite — bright left rail + subtle glow!)
        make_4bpp_tile([
            "12......",
            "12......",
            "12......",
            "12......",
            "12......",
            "12......",
            "12......",
            "12......",
        ]),
        # 225: Playhead top arrow cap (OAM sprite!)
        make_4bpp_tile([
            "1111111.",
            ".12222..",
            "..122...",
            "...1....",
            "........",
            "........",
            "........",
            "........",
        ]),
        # 226: Solid deep panel fill (4)
        make_4bpp_tile(["44444444"] * 8),
        # 227: Solid mid panel fill (5)
        make_4bpp_tile(["55555555"] * 8),
        # 228: Pill left rounded cap (5 with 6 highlight)
        make_4bpp_tile([
            ".6666666",
            "65555555",
            "65555555",
            "65555555",
            "65555555",
            "65555555",
            "65555555",
            ".7777777",
        ]),
        # 229: Pill middle fill
        make_4bpp_tile([
            "66666666",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "55555555",
            "77777777",
        ]),
        # 230: Pill right rounded cap
        make_4bpp_tile([
            "6666666.",
            "55555557",
            "55555557",
            "55555557",
            "55555557",
            "55555557",
            "55555557",
            "7777777.",
        ]),
        # 231: Accent underline rule
        make_4bpp_tile([
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "44444444",
            "22222222",
            "77777777",
        ]),
    ])
    assert len(tiles) == 232

    # 232..255: SNES Controller Button Caps (A=coral E, X=cyan 8, Y=green C, L/R/DPAD=steel 6, ST/SEL=amber D)
    def make_btn(letter: str, col: str) -> bytes:
        rows_b = FONT_8X8[letter]
        grid = [[0] * 8 for _ in range(8)]
        c_val = int(col, 16)
        for y in range(8):
            for x in range(8):
                if (y in (0, 7) and x in (0, 7)):
                    grid[y][x] = 0
                elif y == 0 or x == 0:
                    grid[y][x] = 1
                elif y == 7 or x == 7:
                    grid[y][x] = 7
                else:
                    grid[y][x] = c_val
        # Overlay centered 5x5 mini-glyph or scaled letter
        for y in range(1, 7):
            bits = rows_b[y - 1]
            for x in range(1, 7):
                if bits & (0x80 >> x):
                    grid[y][x] = 15  # bright white
        return encode_4bpp_grid(grid)

    btn_defs = [
        ("L", "6"), ("R", "6"), ("A", "e"), ("B", "d"),
        ("X", "8"), ("Y", "c"), ("S", "6"), ("P", "d"),
    ]
    for ch, col in btn_defs:
        tiles.append(make_btn(ch, col))

    # Pad remaining to exact 256 tiles (8,192 B)
    while len(tiles) < 256:
        tiles.append(bytes(32))

    data = b"".join(tiles)
    assert len(data) == 8192
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    print(f"Generated Mode 1 Tracker HUD assets: {out_path} ({len(data):,} B = 256 4bpp tiles)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "out" / "hud_assets.bin"))
    args = ap.parse_args()
    build_assets(Path(args.out))


if __name__ == "__main__":
    main()
