#!/usr/bin/env python3
"""Generate SNES 4bpp BG2 HUD font, beveled Star-Fox studio chrome, pixel-art SNES button caps,
upgraded Arwing emblem, and 8bpp BG1 recessed panel backdrops for SUPER FX2 // AI 3D CODER.

Output binary layout (hud_assets.bin = 8,704 bytes):
  1. Bytes 0..8,191 (256 x 32 B 4bpp tiles -> VRAM $6000..$6FFF):
     - Tiles   0..63  : ASCII 32..95 in color 1 (white on Pal 0, cyan on Pal 1)
     - Tiles  64..127 : ASCII 32..95 in color 2 (gold on Pal 0, emerald on Pal 1)
     - Tiles 128..191 : ASCII 32..95 in color 3 (steel-slate on Pal 0, coral on Pal 1)
     - Tiles 192..207 : 16 beveled metallic viewport rails, gold corner brackets,
                        vertical gauge segments, upgraded Star-Fox Arwing & AI Spark emblems
     - Tiles 208..255 : 48 studio chrome tiles: dev monitor frame, gauge caps,
                        pill brackets, architectural trim, and crisp pixel-art colored
                        SNES button cap glyphs (A/B/X/Y/L/R/DPAD/ST)!
  2. Bytes 8,192..8,703 (8 x 64 B 8bpp tiles -> VRAM $2820 & $5820, BG1 tiles 321..328):
     - Recessed dark studio header, warm amber subject pill, emerald/slate badges,
       dev monitor terminal interior, recessed footer, and control dock backdrops
       (using collision-free CGRAM indices 128..143!).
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


def encode_8bpp_grid(grid: list[list[int]]) -> bytes:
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


def build_bg1_panel_tiles() -> bytes:
    """Generate 8 8bpp BG1 recessed backdrop tiles (tiles 321..328, 512 bytes)
    using collision-free CGRAM indices 128..143 (zero overlap with 3D materials 32..127!).

    CGRAM 128..143 mapping:
      128 = deep obsidian
      129 = recessed chassis / control dock (#101A30)
      130 = elevated studio header & terminal footer (#182440)
      131 = header bright steel top highlight (#486490)
      132 = metallic steel trim line (#283A60)
      133 = recessed terminal interior (#0C1220)
      134 = warm amber subject pill fill (#382410)
      135 = warm gold pill rim (#A06E18)
      136 = deep emerald status badge fill (#103424)
      137 = deep slate status badge fill (#182438)
      138 = micro-instrument card fill (#121C30)
    """
    panels: list[list[int]] = [
        # 321 ($0141): Studio Top Header Bar
        [131, 130, 130, 130, 130, 130, 130, 129],
        # 322 ($0142): Header bottom bevel cap + clean dark breathing room
        [132, 129, 0, 0, 0, 0, 0, 0],
        # 323 ($0143): Highlighted Subject Pill (warm amber w/ gold rim)
        [135, 134, 134, 134, 134, 134, 134, 135],
        # 324 ($0144): Recessed Slate Badge Fill
        [132, 137, 137, 137, 137, 137, 137, 132],
        # 325 ($0145): Recessed Emerald Badge Fill
        [132, 136, 136, 136, 136, 136, 136, 132],
        # 326 ($0146): Dev Monitor Terminal Interior Fill (rows 21..23)
        [133, 133, 133, 133, 133, 133, 133, 133],
        # 327 ($0147): Dev Monitor Terminal Status Footer (row 24, clean elevated navy)
        [130, 130, 130, 130, 130, 130, 130, 129],
        # 328 ($0148): Bottom Control Dock Recessed Strip (row 25)
        [129, 129, 129, 129, 129, 129, 129, 129],
    ]
    out = bytearray()
    for row_colors in panels:
        grid = [[c] * 8 for c in row_colors]
        out.extend(encode_8bpp_grid(grid))
    assert len(out) == 8 * 64
    return bytes(out)


def generate_assets(out_path: Path) -> None:
    """Generate 256 4bpp BG2 tiles (8,192 B) + 8 8bpp BG1 panel tiles (512 B) = 8,704 B."""
    out = bytearray()
    # 0..191: ASCII 32..95 in colors 1, 2, 3
    for fg in (1, 2, 3):
        for code in range(32, 96):
            rows = FONT_8X8.get(chr(code), [0] * 8)
            out.extend(make_font_tile(rows, fg_color=fg))

    # 192..207: 16 beveled metallic viewport rails, gold corners, gauge segments & Arwing emblem
    # (Designed for BG2 Pal 1: 1=cyan, 2=emerald, 3=coral, 4=dark, 5=elevated,
    #  6=steel-dark, 7=steel-mid, 8=steel-bright, 9=chrome, A=gold, B=gold-dark,
    #  C=(A)crimson, D=(X)blue, E=(Y)emerald, F=white)
    chrome_192_207 = [
        # 192 ($C0): Beveled TOP viewport bezel (5px thick)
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
        # 193 ($C1): Beveled BOTTOM viewport bezel (5px thick)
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
        # 194 ($C2): Beveled LEFT viewport bezel
        ["...68764"] * 8,
        # 195 ($C3): Beveled RIGHT viewport bezel
        ["46785..."] * 8,
        # 196 ($C4): TOP-LEFT beveled gold-bracketed corner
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
        # 197 ($C5): TOP-RIGHT beveled gold-bracketed corner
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
        # 198 ($C6): BOTTOM-LEFT beveled gold-bracketed corner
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
        # 199 ($C7): BOTTOM-RIGHT beveled gold-bracketed corner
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
        # 203 ($CB): Vertical gauge segment LIT EMERALD (live 3D FPS meter)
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
        # 205 ($CD): Emerald play/active triangle (Pal 1)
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
        # 206 ($CE): Upgraded Star-Fox Arwing 3D Ship Emblem (Pal 1: white hull, cyan canopy, blue/crimson wing accent, gold thrusters!)
        [
            "...FF...",
            "...FF...",
            "..F11F..",
            ".FF11FF.",
            "DFFFFFFD",
            "C.F88F.C",
            "C..AA..C",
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

    # 208..215: Reserved padding (keeps tile indices 216..255 100% identical to Turtle!)
    for _ in range(8):
        out.extend(bytes(32))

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
        # 223 ($DF): Subtle horizontal micro-rule (for left-wing stat cards)
        [
            "........",
            "........",
            "........",
            ".677776.",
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

    # 226..235: Reserved / micro-icons (10 tiles)
    for _ in range(10):
        out.extend(bytes(32))

    # 236..255 ($EC..$FF): Pixel-Art Colored SNES Button Glyphs + Pill Caps + Brackets!
    # Note: In 3D, (L), (R), (B) use BG2 Pal 0 (1=white, 2=gold, 6=dark, 7=silver, 8=silver-shadow, 9=gold-dark)
    # while (A), (X), (Y), (+), (ST) use BG2 Pal 1 (exact match to Turtle!).
    chrome_236_255 = [
        # 236 ($EC): SNES (A) Crimson Button Cap (Pal 1)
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
        # 237 ($ED): SNES (X) Cobalt Blue Button Cap (Pal 1)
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
        # 238 ($EE): SNES (Y) Emerald Button Cap (Pal 1)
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
        # 239 ($EF): SNES (L) Brushed Silver Shoulder Cap (Pal 0: 1=top glint, 7=silver, 6=dark L, 8=shadow)
        [
            ".11111..",
            "7767777.",
            "7767777.",
            "7767777.",
            "7766667.",
            "8888888.",
            ".66666..",
            "........",
        ],
        # 240 ($F0): SNES (R) Brushed Silver Shoulder Cap (Pal 0)
        [
            "..11111.",
            ".7766677",
            ".7767677",
            ".7766677",
            ".7767677",
            ".8888888",
            "..66666.",
            "........",
        ],
        # 241 ($F1): SNES (+) D-Pad Cross Icon (Pal 1)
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
        # 242 ($F2): SNES (ST) Start Pill Icon (Pal 1)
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
        # 243 ($F3): SNES (B) Amber-Gold Button Cap (Pal 0: 2=gold, 9=gold-dark, 1=white)
        [
            "..2222..",
            ".211122.",
            "221..122",
            "22111222",
            "221..122",
            ".211122.",
            "..9999..",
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
        # 250..255: Reserved
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
        ["........"] * 8,
    ]
    for tile in chrome_236_255:
        out.extend(make_4bpp_tile(tile))

    assert len(out) == 256 * 32, f"Expected 8,192 bytes, got {len(out)}"
    out.extend(build_bg1_panel_tiles())
    assert len(out) == 8704, f"Expected 8,704 bytes, got {len(out)}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    print(f"Wrote {out_path} ({len(out):,} bytes = 256 4bpp BG2 tiles + 8 8bpp BG1 panels)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output hud_assets.bin path")
    args = ap.parse_args()
    generate_assets(Path(args.out))


if __name__ == "__main__":
    main()
