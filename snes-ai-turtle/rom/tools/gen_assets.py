#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 HUD font, beveled studio chrome, pixel-art SNES button caps,
8-direction glowing OBJ turtle cursor sprites, and 8bpp BG1 recessed panel backdrops.

Output binary layout (hud_assets.bin = 8,704 bytes):
  1. Bytes 0..8,191 (256 x 32 B 4bpp tiles -> VRAM $6000..$6FFF, shared BG2 & OBSEL=$03):
     - Tiles   0..63  : ASCII 32..95 in color 1 (white on Pal 0, cyan on Pal 1, gold on Pal 2)
     - Tiles  64..127 : ASCII 32..95 in color 2 (gold on Pal 0, emerald on Pal 1)
     - Tiles 128..191 : ASCII 32..95 in color 3 (steel-slate on Pal 0, coral on Pal 1)
     - Tiles 192..207 : 16 beveled metallic viewport rails, gold corner brackets,
                        vertical gauge segments, upgraded Turtle & AI Spark emblems
     - Tiles 208..215 : 8 directional glowing Turtle/Pen OBJ cursor sprites (N..NW)
     - Tiles 216..255 : 40 studio chrome tiles: dev monitor frame, gauge caps,
                        8 live prompt palette jewel swatches (COL0..COL7), and
                        crisp pixel-art colored SNES button cap icons (A/B/X/Y/L/R/DPAD/ST)!
  2. Bytes 8,192..8,703 (8 x 64 B 8bpp tiles -> VRAM $2820 & $5820, BG1 tiles 321..328):
     - Recessed dark studio header, warm amber subject pill, emerald/cyan status badges,
       dev monitor terminal interior, recessed footer, and control dock backdrops!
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


def encode_8bpp_grid(grid: list[list[int]]) -> bytes:
    """Encode an 8x8 color-index grid (values 0..255) into a 64-byte SNES 8bpp tile."""
    planes = [bytearray() for _ in range(4)]
    for y in range(8):
        p = [0] * 8
        for x in range(8):
            c = grid[y][x]
            bit = 0x80 >> x
            for b in range(8):
                if c & (1 << b):
                    p[b] |= bit
        for pair in range(4):
            planes[pair].extend((p[pair * 2], p[pair * 2 + 1]))
    return b"".join(bytes(pl) for pl in planes)


def make_4bpp_tile(pixel_rows: list[str]) -> bytes:
    assert len(pixel_rows) == 8
    grid = [[0 if ch == "." else int(ch, 16) for ch in row] for row in pixel_rows]
    for r in grid:
        assert len(r) == 8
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


def make_swatch_tile(col_idx: int) -> bytes:
    """Tiny Mario-Paint-style framed artist color swatch for BG2 Pal 0 (col_idx 8..15)."""
    h = f"{col_idx:x}"
    # BG2 Pal 0: 6=steel frame, 1=white specular glint, h=prompt drawing color 8..15
    rows = [
        "........",
        ".666666.",
        f".61{h}{h}{h}6.",
        f".6{h}{h}{h}{h}6.",
        f".6{h}{h}{h}{h}6.",
        f".6{h}{h}{h}{h}6.",
        ".666666.",
        "........",
    ]
    return make_4bpp_tile(rows)


def build_bg1_panel_tiles() -> bytes:
    """Generate 8 8bpp BG1 recessed backdrop tiles (tiles 321..328, 512 bytes)
    using collision-free CGRAM indices 16..47 (BG2 Pal 1 & Pal 2 colors!).

    CGRAM palette reference:
      20 = #0E1526 (dark recessed chassis)
      21 = #162038 (elevated studio header navy)
      22 = #283A5C (metallic steel trim line)
      23 = #4C6690 (bright steel top highlight)
      27 = #A06E18 (warm gold trim)
      34 = #0C1424 (dev monitor terminal interior)
      35 = #152138 (terminal footer bar fill)
      36 = #2A2012 (warm amber subject pill fill)
      37 = #122C22 (deep emerald badge fill)
      38 = #122638 (deep cyan badge fill)
      39 = #141E32 (recessed slate badge fill)
    """
    panels: list[list[int]] = [
        # 321 ($0141): Studio Top Header Bar (bright bevel top + navy fill)
        [23, 21, 21, 21, 21, 21, 21, 20],
        # 322 ($0142): Header bottom bevel cap (sits on Row 1, top 2px bevel + dark obsidian)
        [22, 20, 0, 0, 0, 0, 0, 0],
        # 323 ($0143): Highlighted Subject Pill (warm amber recessed fill w/ subtle gold rim)
        [27, 36, 36, 36, 36, 36, 36, 27],
        # 324 ($0144): Status Badge Slate/Seed Recessed Fill
        [22, 39, 39, 39, 39, 39, 39, 22],
        # 325 ($0145): Glowing Cyan [OOD] Badge Fill (dark steel-cyan rim + deep cyan fill so bright cyan text pops!)
        [22, 38, 38, 38, 38, 38, 38, 22],
        # 326 ($0146): Dev Monitor Terminal Interior Fill (rows 21..23)
        [34, 34, 34, 34, 34, 34, 34, 34],
        # 327 ($0147): Dev Monitor Terminal Status Footer (row 24, clean elevated navy + dark bottom edge)
        [35, 35, 35, 35, 35, 35, 35, 20],
        # 328 ($0148): Bottom Control Dock Recessed Strip (row 25, clean dark chassis)
        [20, 20, 20, 20, 20, 20, 20, 20],
    ]
    out = bytearray()
    for row_colors in panels:
        grid = [[c] * 8 for c in row_colors]
        out.extend(encode_8bpp_grid(grid))
    assert len(out) == 8 * 64
    return bytes(out)


def generate_assets(out_path: Path) -> None:
    """Generate 256 4bpp BG2/OBJ tiles (8,192 B) + 8 8bpp BG1 panel tiles (512 B) = 8,704 B."""
    out = bytearray()
    # 0..191: ASCII 32..95 in colors 1, 2, 3
    for fg in (1, 2, 3):
        for code in range(32, 96):
            rows = FONT_8X8.get(chr(code), [0] * 8)
            out.extend(make_font_tile(rows, fg_color=fg))

    # 192..207: 16 beveled metallic viewport rails, gold corner brackets, gauge segments & emblems
    # (Designed for BG2 Pal 1: 1=cyan, 2=emerald, 3=coral, 4=dark, 5=slate-dark,
    #  6=steel-dark, 7=steel-mid, 8=steel-bright, 9=chrome, A=gold, B=gold-dark, F=white)
    chrome_192_207 = [
        # 192 ($C0): Beveled TOP viewport bezel (5px thick at bottom of tile, right above Y=32!)
        [
            "........",
            "........",
            "........",
            "66666666",
            "88888888",
            "77777777",
            "66666666",
            "44444444",
        ],
        # 193 ($C1): Beveled BOTTOM viewport bezel (5px thick at top of tile, right below Y=159!)
        [
            "44444444",
            "66666666",
            "77777777",
            "88888888",
            "55555555",
            "........",
            "........",
            "........",
        ],
        # 194 ($C2): Beveled LEFT viewport bezel (5px thick at right of tile, right left of X=48!)
        ["...68764"] * 8,
        # 195 ($C3): Beveled RIGHT viewport bezel (5px thick at left of tile, right of X=207!)
        ["46785..."] * 8,
        # 196 ($C4): TOP-LEFT beveled studio corner w/ gold bracket & chrome rivet!
        [
            "........",
            "........",
            "........",
            "...BAAAA",
            "...AFAA8",
            "...AA777",
            "...AA766",
            "...A8764",
        ],
        # 197 ($C5): TOP-RIGHT beveled studio corner w/ gold bracket!
        [
            "........",
            "........",
            "........",
            "AAAAB...",
            "8AAFB...",
            "777AA...",
            "667AA...",
            "4678A...",
        ],
        # 198 ($C6): BOTTOM-LEFT beveled studio corner w/ gold bracket!
        [
            "...A8764",
            "...AA766",
            "...AA777",
            "...AFAA8",
            "...BAAAA",
            "........",
            "........",
            "........",
        ],
        # 199 ($C7): BOTTOM-RIGHT beveled studio corner w/ gold bracket!
        [
            "4678A...",
            "667AA...",
            "777AA...",
            "8AAFB...",
            "AAAAB...",
            "........",
            "........",
            "........",
        ],
        # 200 ($C8): Subtle top horizontal studio accent trim
        [
            "77777777",
            "44444444",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 201 ($C9): Vertical gauge segment EMPTY (recessed dark slot)
        [
            ".677776.",
            ".644446.",
            ".645546.",
            ".645546.",
            ".645546.",
            ".644446.",
            ".666666.",
            ".644446.",
        ],
        # 202 ($CA): Vertical gauge segment LIT CYAN (LLM generating)
        [
            ".677776.",
            ".644446.",
            ".64F116.",
            ".641116.",
            ".641116.",
            ".644446.",
            ".666666.",
            ".644446.",
        ],
        # 203 ($CB): Vertical gauge segment LIT EMERALD (VM sketching / DONE)
        [
            ".677776.",
            ".644446.",
            ".64F226.",
            ".642226.",
            ".642226.",
            ".644446.",
            ".666666.",
            ".644446.",
        ],
        # 204 ($CC): Beveled LEFT viewport bezel mid-height machined notch
        [
            "...68764",
            "...68764",
            "..699764",
            "..69A764",
            "..69A764",
            "..699764",
            "...68764",
            "...68764",
        ],
        # 205 ($CD): Emerald play/active arrow (Pal 1: 2=emerald, F=white glint)
        [
            ".2......",
            ".2F.....",
            ".222....",
            ".2222...",
            ".222....",
            ".22.....",
            ".2......",
            "........",
        ],
        # 206 ($CE): Upgraded 16-bit Mini Turtle Emblem (Pal 1: emerald shell, cyan hex, gold head)
        [
            "...AA...",
            "..A22A..",
            ".221122.",
            "A21F212A",
            ".221122.",
            "..2222..",
            ".A2..2A.",
            "........",
        ],
        # 207 ($CF): Upgraded AI Spark Emblem (Pal 1: gold rays, white hot core, cyan glints)
        [
            "...A....",
            ".1.A.1..",
            "..AFA...",
            "AAF1FAA.",
            "..AFA...",
            ".1.A.1..",
            "...A....",
            "........",
        ],
    ]
    for tile in chrome_192_207:
        out.extend(make_4bpp_tile(tile))

    # 208..215: 8 directional glowing Turtle/Pen OBJ sprites (N, NE, E, SE, S, SW, W, NW)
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

    # 216..225: Extra Studio Chrome (bezel right notch, dev monitor terminal rails & gauge caps)
    chrome_216_225 = [
        # 216 ($D8): Beveled RIGHT viewport bezel mid-height machined notch
        [
            "46785...",
            "46785...",
            "467996..",
            "467A96..",
            "467A96..",
            "467996..",
            "46785...",
            "46785...",
        ],
        # 217 ($D9): Dev monitor LEFT vertical rail (Pal 1)
        ["..685..."] * 8,
        # 218 ($DA): Dev monitor RIGHT vertical rail (Pal 1)
        ["...586.."] * 8,
        # 219 ($DB): Dev monitor LEFT footer T-joint
        [
            "..687777",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..666666",
        ],
        # 220 ($DC): Dev monitor RIGHT footer T-joint
        [
            "777786..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "666666..",
        ],
        # 221 ($DD): Dev monitor LEFT top cap
        [
            "..688888",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
            "..685...",
        ],
        # 222 ($DE): Dev monitor RIGHT top cap
        [
            "888886..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
            "...586..",
        ],
        # 223 ($DF): Subtle terminal top hairline
        [
            "77777777",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 224 ($E0): Vertical gauge TOP bezel cap
        [
            "........",
            "........",
            "........",
            "..6886..",
            ".689986.",
            ".677776.",
            ".644446.",
            ".644446.",
        ],
        # 225 ($E1): Vertical gauge BOTTOM bezel cap
        [
            ".644446.",
            ".677776.",
            ".688886.",
            "..6666..",
            "........",
            "........",
            "........",
            "........",
        ],
    ]
    for tile in chrome_216_225:
        out.extend(make_4bpp_tile(tile))

    # 226..233 ($E2..$E9): 8 Live Prompt Palette Jewel Swatches (BG2 Pal 0 indices 8..15!)
    for col_idx in range(8, 16):
        out.extend(make_swatch_tile(col_idx))

    # 234..255 ($EA..$FF): Palette caps + Pixel-Art Colored SNES Button Glyphs + Pill Caps!
    chrome_234_255 = [
        # 234 ($EA): Palette strip TOP cap (Pal 1)
        [
            "........",
            "........",
            "........",
            "..6886..",
            ".689986.",
            ".677776.",
            ".644446.",
            "........",
        ],
        # 235 ($EB): Palette strip BOTTOM cap (Pal 1)
        [
            "........",
            ".644446.",
            ".677776.",
            ".688886.",
            "..6666..",
            "........",
            "........",
            "........",
        ],
        # 236 ($EC): SNES (A) Crimson Button Cap (Pal 1: C=crimson, F=white, 6=bevel)
        [
            "..CCCC..",
            ".CCFFCC.",
            "CCF..FCC",
            "CCFFFFCC",
            "CCF..FCC",
            ".CCCCCC.",
            "..6666..",
            "........",
        ],
        # 237 ($ED): SNES (X) Cobalt Blue Button Cap (Pal 1: D=blue, F=white, 6=bevel)
        [
            "..DDDD..",
            ".DDF.FD.",
            "DDDF.FDD",
            "DDDDFFDD",
            "DDDF.FDD",
            ".DDF.FD.",
            "..6666..",
            "........",
        ],
        # 238 ($EE): SNES (Y) Emerald Button Cap (Pal 1: E=emerald, F=white, 6=bevel)
        [
            "..EEEE..",
            ".EF..FE.",
            "EEF..FEE",
            "EEEFFEEE",
            "EEEFEEEE",
            ".EEFFEE.",
            "..6666..",
            "........",
        ],
        # 239 ($EF): SNES (L) Brushed Silver Shoulder Cap (Pal 2: crisp 7px cap w/ right gap!)
        [
            ".FFFFF..",
            "DD2DDDD.",
            "DD2DDDD.",
            "DD2DDDD.",
            "DD2222D.",
            "EEEEEEE.",
            ".22222..",
            "........",
        ],
        # 240 ($F0): SNES (R) Brushed Silver Shoulder Cap (Pal 2: crisp 7px cap w/ left gap!)
        [
            "..FFFFF.",
            ".DD222DD",
            ".DD2D2DD",
            ".DD222DD",
            ".DD2D2DD",
            ".EEEEEEE",
            "..22222.",
            "........",
        ],
        # 241 ($F1): SNES (+) D-Pad Cross Icon (Pal 1: 6=dark, 7=body, 8=highlight, 9=specular)
        [
            "..6886..",
            "..6976..",
            "68877786",
            "69766776",
            "67777766",
            "..6776..",
            "..6666..",
            "........",
        ],
        # 242 ($F2): SNES (ST) Start Pill Icon (Pal 1: crisp white ST inside dark steel pill!)
        [
            ".688888.",
            "6FFF5FFF",
            "6F5555F5",
            "6FFF55F5",
            "655F55F5",
            "6FFF55F5",
            ".666666.",
            "........",
        ],
        # 243 ($F3): SNES (B) Amber-Gold Button Cap (Pal 2: B=gold, C=dark gold, F=white)
        [
            "..BBBB..",
            ".BFFFBB.",
            "BBF..FBB",
            "BBFFFBBB",
            "BBF..FBB",
            ".BFFFBB.",
            "..CCCC..",
            "........",
        ],
        # 244 ($F4): Subject Pill Left Bracket (Pal 1: gold A/B cap)
        [
            ".....BAA",
            "....BA..",
            "....BA..",
            "....BA..",
            "....BA..",
            "....BA..",
            "....BA..",
            ".....BAA",
        ],
        # 245 ($F5): Subject Pill Right Bracket (Pal 1: gold A/B cap)
        [
            "AAB.....",
            "..AB....",
            "..AB....",
            "..AB....",
            "..AB....",
            "..AB....",
            "..AB....",
            "AAB.....",
        ],
        # 246 ($F6): Left Wing Architectural Corner Bracket Top (Pal 1)
        [
            "........",
            "........",
            ".67777..",
            ".68.....",
            ".67.....",
            ".66.....",
            "........",
            "........",
        ],
        # 247 ($F7): Right Wing Architectural Corner Bracket Top (Pal 1)
        [
            "........",
            "........",
            "..77776.",
            ".....86.",
            ".....76.",
            ".....66.",
            "........",
            "........",
        ],
        # 248 ($F8): Left Wing Architectural Corner Bracket Bottom (Pal 1)
        [
            "........",
            "........",
            ".66.....",
            ".67.....",
            ".68.....",
            ".67777..",
            "........",
            "........",
        ],
        # 249 ($F9): Right Wing Architectural Corner Bracket Bottom (Pal 1)
        [
            "........",
            "........",
            ".....66.",
            ".....76.",
            ".....86.",
            "..77776.",
            "........",
            "........",
        ],
        # 250 ($FA): Compact dot separator (Pal 1)
        [
            "........",
            "........",
            "........",
            "...78...",
            "...87...",
            "........",
            "........",
            "........",
        ],
        # 251 ($FB): SNES (SL) Select Pill Icon (Pal 1: crisp white SL inside dark steel pill!)
        [
            ".688888.",
            "6FFF5F55",
            "6F555F55",
            "6FFF5F55",
            "655F5F55",
            "6FFF5FFF",
            ".666666.",
            "........",
        ],
        # 252..255: Reserved clean empty tiles
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
    ]
    for tile in chrome_234_255:
        out.extend(make_4bpp_tile(tile))

    assert len(out) == 256 * 32, f"Expected 8,192 bytes for 256 4bpp tiles, got {len(out)}"

    # Append 8 8bpp BG1 recessed panel backdrop tiles (512 bytes)
    out.extend(build_bg1_panel_tiles())
    assert len(out) == 8704, f"Expected 8,704 bytes total, got {len(out)}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    print(f"Wrote {out_path} ({len(out):,} bytes = 256 4bpp BG2/OBJ tiles + 8 8bpp BG1 panels)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output hud_assets.bin path")
    args = ap.parse_args()
    generate_assets(Path(args.out))


if __name__ == "__main__":
    main()
