#!/usr/bin/env python3
"""Generate SNES Mode 1 4bpp assets for SUPERFX SKETCH CODER:
  - hud_tiles.bin : 256 4bpp tiles (8,192 B) for BG2 sleek 16-bit HUD & chrome
  - obj_tiles.bin :  16 4bpp tiles (  512 B) for OBJ glowing cursor & sparks
  - palettes.bin  : 256 BGR555 colors (512 B) for full Mode 1 CGRAM

Palette architecture (Mode 1, 8x 16-color BG palettes + 8x 16-color OBJ palettes):
  BG Pal 0: Dual 16x16 canvases (deep CAD grid, beveled cyan sketch pixels,
            beveled SuperFX gold AI pixels, emerald missing / coral overdrawn diff)
  BG Pal 1: Crisp White text + multi-color SNES button keycaps + beveled chrome
  BG Pal 2: Warm SuperFX Gold text + gold LED meter / active highlights
  BG Pal 3: Glowing Emerald Green text + high-IoU LED meter / ADD ops
  BG Pal 4: Electric Cyan text + mid-IoU LED meter / coordinates
  BG Pal 5: Cool Steel Slate text + subtle labels / empty slots
  BG Pal 6: Vibrant Coral Red text + low-IoU LED meter / SUB erase ops
  BG Pal 7: Highlighted active bytecode row (amber/gold tint on dark slate)
  OBJ Pal 0: Glowing sketchpad cursor (gold / cyan / coral brackets + stylus spark)
"""

from __future__ import annotations

import argparse
import struct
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


def rgb_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def hex_to_bgr555(h: str) -> int:
    h = h.lstrip("#")
    return rgb_to_bgr555(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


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
        bp01.append(p0)
        bp01.append(p1)
        bp23.append(p2)
        bp23.append(p3)
    return bytes(bp01) + bytes(bp23)


# Shared chrome pixel map (indices 0..15 work harmoniously across BG Pal 1..7)
# Palette slot conventions for BG Pal 1..7:
#   0  = transparent
#   1  = primary text / LED bright core (varies per palette: White/Gold/Emerald/Cyan/Slate/Coral)
#   2  = text drop shadow / LED outer edge (deep shade of pal color)
#   3  = cool steel bezel outer rim
#   4  = metallic bezel mid casing
#   5  = dark bezel shadow
#   6  = warm SuperFX gold accent (rivets, clasps, emblem)
#   7  = bright white specular glint
#   8  = SNES (A) crimson red button fill
#   9  = SNES (B) warm amber-gold button fill
#   10 = SNES (Y) emerald green button fill
#   11 = SNES (X) cobalt blue button fill
#   12 = recessed dark panel surface (header/terminal fill)
#   13 = elevated panel highlight strip
#   14 = silver shoulder/pill button fill
#   15 = deep midnight panel recessed slot
CHROME_MAP: dict[str, int] = {
    ".": 0,
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "R": 8,
    "G": 10,
    "B": 11,
    "Y": 9,
    "C": 12,
    "E": 13,
    "S": 14,
    "D": 15,
}


def make_tile(rows: list[str], cmap: dict[str, int] = CHROME_MAP) -> bytes:
    assert len(rows) == 8 and all(len(r) == 8 for r in rows), f"Bad tile: {rows}"
    return encode_4bpp_grid([[cmap[ch] for ch in r] for r in rows])


def make_font_tile(rows: list[int], bg_idx: int) -> bytes:
    """Crisp 8x8 font with subtle 1px bottom-right shadow (color 2) and foreground (color 1)."""
    grid = [[bg_idx] * 8 for _ in range(8)]
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                if y + 1 < 8 and x + 1 < 8:
                    grid[y + 1][x + 1] = 2
    for y in range(8):
        bits = rows[y]
        for x in range(8):
            if bits & (0x80 >> x):
                grid[y][x] = 1
    return encode_4bpp_grid(grid)


def build_palettes() -> bytes:
    """Build 256-color Mode 1 CGRAM (512 bytes)."""
    cgram = [0] * 256

    # BG Pal 0 (0..15): Dual 16x16 canvases (rendered via GSU-2 4bpp PLOT!)
    pal0 = [
        "#080C18",  # 0  backdrop deep midnight studio indigo
        "#10172A",  # 1  empty cell dark interior
        "#192440",  # 2  subtle 1px pixel gridline
        "#293B62",  # 3  4x4 quadrant CAD guide line
        "#24D8F8",  # 4  Left Sketchpad fill (electric cyan)
        "#C8FFFF",  # 5  Left Sketchpad bevel highlight (ice white)
        "#0E88B0",  # 6  Left Sketchpad bevel shadow (deep cyan)
        "#FFB828",  # 7  Right AI clean fill (SuperFX gold)
        "#FFF0A8",  # 8  Right AI clean bevel highlight (pale gold)
        "#C07010",  # 9  Right AI clean bevel shadow (rich amber)
        "#48ECFF",  # 10 Diff MATCHED fill (luminous cyan)
        "#FFFFFF",  # 11 Diff MATCHED highlight (pure white)
        "#24E068",  # 12 Diff MISSING fill (glowing emerald green)
        "#B4FFD0",  # 13 Diff MISSING highlight (bright mint)
        "#FF4058",  # 14 Diff OVERDRAWN fill (glowing coral red)
        "#FFB4C0",  # 15 Diff OVERDRAWN highlight (soft rose)
    ]
    for i, hx in enumerate(pal0):
        cgram[i] = hex_to_bgr555(hx)

    # Shared metallic/keycap base for BG Pal 1..7 (indices 3..15)
    base_chrome = {
        3: "#587098",   # steel bezel outer rim
        4: "#324468",   # metallic bezel mid casing
        5: "#182238",   # dark bezel shadow
        6: "#F8BC28",   # warm SuperFX gold accent
        7: "#FFFFFF",   # pure white glint
        8: "#E83448",   # SNES (A) crimson red
        9: "#F0A820",   # SNES (B) warm amber-gold
        10: "#28C864",  # SNES (Y) emerald green
        11: "#3478F0",  # SNES (X) cobalt blue
        12: "#10182C",  # recessed dark panel surface
        13: "#1B2846",  # elevated panel header strip
        14: "#94A8C8",  # brushed silver shoulder/pill cap
        15: "#0A1020",  # deep recessed slot
    }

    # (pal_idx, fg_color, shadow_color, panel_override_12)
    hud_pals = [
        (1, "#F4F8FF", "#0A1020", None),       # BG Pal 1: Crisp White + Keycaps + Chrome
        (2, "#FFD048", "#301C08", None),       # BG Pal 2: Warm SuperFX Gold
        (3, "#38F078", "#0A2C18", None),       # BG Pal 3: Glowing Emerald Green
        (4, "#40ECFF", "#0A2838", None),       # BG Pal 4: Electric Cyan
        (5, "#8098B8", "#0C1424", None),       # BG Pal 5: Cool Steel Slate
        (6, "#FF586C", "#300C14", None),       # BG Pal 6: Vibrant Coral Red
        (7, "#FFF0A0", "#281C08", "#203054"),  # BG Pal 7: Active Highlighted Bytecode Row
    ]
    for p_idx, fg_hex, sh_hex, ov12 in hud_pals:
        off = p_idx * 16
        cgram[off + 0] = hex_to_bgr555("#080C18")
        cgram[off + 1] = hex_to_bgr555(fg_hex)
        cgram[off + 2] = hex_to_bgr555(sh_hex)
        for k, hx in base_chrome.items():
            cgram[off + k] = hex_to_bgr555(ov12 if (k == 12 and ov12) else hx)

    # OBJ Pal 0 (128..143): Glowing Sketchpad Cursor & Spark Sprites
    obj0 = [
        "#000000",  # 0 transparent
        "#FFFFFF",  # 1 pure white hot corner glint
        "#FFD438",  # 2 gold cursor primary
        "#C87C10",  # 3 gold cursor shadow
        "#38F0FF",  # 4 cyan pulse cursor primary
        "#1088B8",  # 5 cyan pulse cursor shadow
        "#FF4860",  # 6 coral erase cursor primary
        "#981828",  # 7 coral erase cursor shadow
        "#38F078",  # 8 emerald AI spark
        "#B8FFD0",  # 9 bright mint spark core
        "#F8BC28",  # 10 stylus body gold
        "#587098",  # 11 stylus ferrule silver
        "#FF586C",  # 12 stylus eraser coral
        "#10182C",  # 13 dark outline
        "#94A8C8",  # 14 light silver
        "#FFF0A8",  # 15 pale gold
    ]
    for i, hx in enumerate(obj0):
        cgram[128 + i] = hex_to_bgr555(hx)

    return b"".join(struct.pack("<H", c) for c in cgram)


def build_hud_tiles() -> bytes:
    """Build 256 4bpp BG2 HUD tiles (8,192 B):
      $00..$3F (0..63)    : Transparent-bg ASCII 32..95 (fg=1, shadow=2)
      $40..$7F (64..127)  : Dark-panel-bg ASCII 32..95 (bg=12, fg=1, shadow=2)
      $80..$FF (128..255) : 128 sleek 16-bit chrome, bezel, gauge, emblem & SNES keycaps
    """
    out = bytearray()

    # 1. Transparent ASCII ($00..$3F)
    for code in range(32, 96):
        out.extend(make_font_tile(FONT_8X8.get(chr(code), [0] * 8), bg_idx=0))

    # 2. Panel-backed ASCII ($40..$7F)
    for code in range(32, 96):
        out.extend(make_font_tile(FONT_8X8.get(chr(code), [0] * 8), bg_idx=12))

    blank = ["........"] * 8

    # 3. 16-bit Chrome, Beveled Canvas Frames, LED Gauge, Emblems & SNES Keycaps ($80..$FF)
    chrome: dict[int, list[str]] = {
        # ---- Panel fills & dividers ($80..$87) ----
        0x80: ["CCCCCCCC"] * 8,  # Solid dark panel fill
        0x81: [                  # Elevated header strip (subtle top highlight)
            "33333333",
            "EEEEEEEE",
            "EEEEEEEE",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "55555555",
        ],
        0x82: [                  # Subtle hairline rule
            "........",
            "........",
            "........",
            "33333333",
            "55555555",
            "........",
            "........",
            "........",
        ],
        0x83: [                  # Vertical hairline separator
            "...35...",
            "...35...",
            "...35...",
            "...35...",
            "...35...",
            "...35...",
            "...35...",
            "...35...",
        ],
        0x84: [                  # Header bottom accent bar (gold pinstripe on dark)
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "55555555",
            "33333333",
            "........",
        ],
        0x85: [                  # Solid recessed dark slot fill
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
            "DDDDDDDD",
        ],

        # ---- Beveled Canvas Bezel ($88..$8F) — H/V flippable! ----
        # $88: Top bezel rail (V-flip $8000 -> Bottom bezel rail)
        0x88: [
            "........",
            "........",
            "33333333",
            "44444444",
            "44444444",
            "55555555",
            "33333333",
            "DDDDDDDD",
        ],
        # $89: Top bezel gold pinstripe center trim (V-flip -> Bottom trim)
        0x89: [
            "........",
            "........",
            "33333333",
            "44444444",
            "66666666",
            "55555555",
            "33333333",
            "DDDDDDDD",
        ],
        # $8A: Left bezel rail (H-flip $4000 -> Right bezel rail)
        0x8A: ["..34453D"] * 8,
        # $8B: Left bezel center rivet grip (H-flip -> Right)
        0x8B: [
            "..34453D",
            "..34453D",
            "..36453D",
            "..37653D",
            "..36453D",
            "..36453D",
            "..34453D",
            "..34453D",
        ],
        # $8C: Top-Left beveled gold corner clasp (H->TR, V->BL, HV->BR)
        0x8C: [
            "........",
            "..666666",
            ".6766666",
            ".6644444",
            ".6643444",
            ".6644555",
            ".6644533",
            ".664453D",
        ],
        # $8D: Top bezel corner extension (H->TR, V->BL, HV->BR)
        0x8D: [
            "........",
            "6666....",
            "66663333",
            "44444444",
            "44444444",
            "55555555",
            "33333333",
            "DDDDDDDD",
        ],
        # $8E: Left bezel corner extension (H->Right, V->Bottom)
        0x8E: [
            ".664453D",
            ".664453D",
            ".664453D",
            ".664453D",
            "..34453D",
            "..34453D",
            "..34453D",
            "..34453D",
        ],

        # ---- Cyberdeck Bytecode Terminal Frame ($90..$97) ----
        # $90: Terminal Top-Left rounded metallic corner (H->TR, V->BL, HV->BR)
        0x90: [
            "........",
            "..666666",
            ".6733333",
            ".6344444",
            ".634CCCC",
            ".634CCCC",
            ".634CCCC",
            ".634CCCC",
        ],
        # $91: Terminal Top horizontal border (V-flip -> Bottom border)
        0x91: [
            "........",
            "33333333",
            "44444444",
            "55555555",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
        ],
        # $92: Terminal Left vertical border (H-flip -> Right border)
        0x92: [".345CCCC"] * 8,
        # $93: Terminal center column divider
        0x93: ["CCC35CCC"] * 8,
        # $94: Terminal top T-junction (V-flip -> bottom T-junction)
        0x94: [
            "........",
            "33333333",
            "44444444",
            "55535555",
            "CCC35CCC",
            "CCC35CCC",
            "CCC35CCC",
            "CCC35CCC",
        ],

        # ---- Live Horizontal IoU % LED Gauge ($98..$9F) ----
        # $98: Left rounded cap empty (H-flip -> Right cap empty)
        0x98: [
            "........",
            "..333333",
            ".3555555",
            ".35DDDDD",
            ".35DDDDD",
            ".3555555",
            "..333333",
            "........",
        ],
        # $99: Left rounded cap filled (uses pal fg color 1 + glint 7; H-flip -> Right filled)
        0x99: [
            "........",
            "..333333",
            ".3111111",
            ".3177771",
            ".3111111",
            ".3222222",
            "..333333",
            "........",
        ],
        # $9A: Middle track empty LED slot
        0x9A: [
            "........",
            "33333333",
            "55555555",
            "DDDDDD5D",
            "DDDDDD5D",
            "55555555",
            "33333333",
            "........",
        ],
        # $9B: Middle track filled LED bar (colored by palette!)
        0x9B: [
            "........",
            "33333333",
            "11111155",
            "7777715D",
            "1111115D",
            "22222255",
            "33333333",
            "........",
        ],
        # $9C: Middle track half-filled LED bar
        0x9C: [
            "........",
            "33333333",
            "11155555",
            "7715DD5D",
            "1115DD5D",
            "22255555",
            "33333333",
            "........",
        ],
        # $9D: Active glowing LED tip
        0x9D: [
            "........",
            "66666633",
            "77777155",
            "7777775D",
            "7777715D",
            "66666655",
            "33333333",
            "........",
        ],

        # ---- Emblems, Badges, Pills & Flow Arrows ($A0..$AF) ----
        # $A0: SuperFX Stylus/Sketch Emblem
        0xA0: [
            ".....RR.",
            "....R76R",
            "...6766.",
            "..6766..",
            ".6766...",
            ".S66....",
            "7S......",
            "........",
        ],
        # $A1: SuperFX AI Neural Chip Emblem
        0xA1: [
            "..3..3..",
            ".666666.",
            "36577563",
            ".671176.",
            ".671176.",
            "36577563",
            ".666666.",
            "..3..3..",
        ],
        # $A2: Rounded Gold Pill Left Cap (H-flip -> Right Cap)
        0xA2: [
            "....6666",
            "...67CCC",
            "..66CCCC",
            "..66CCCC",
            "..66CCCC",
            "...66CCC",
            "....6666",
            "........",
        ],
        # $A3: Rounded Slate Pill Left Cap (H-flip -> Right Cap)
        0xA3: [
            "....3333",
            "...34CCC",
            "..34CCCC",
            "..34CCCC",
            "..34CCCC",
            "...34CCC",
            "....3333",
            "........",
        ],
        # $A4: Glowing Flow Arrow Right (>> in center gap between canvases)
        0xA4: [
            "........",
            ".6..6...",
            ".67.67..",
            ".671671.",
            ".671671.",
            ".67.67..",
            ".6..6...",
            "........",
        ],
        # $A5: Dim Flow Arrow Right (idle state)
        0xA5: [
            "........",
            ".3..3...",
            ".34.34..",
            ".343343.",
            ".343343.",
            ".34.34..",
            ".3..3...",
            "........",
        ],
        # $A6: Active Step Chevron (>) on dark panel
        0xA6: [
            "CCCCCCCC",
            "C66CCCCC",
            "C676CCCC",
            "C6776CCC",
            "C676CCCC",
            "C66CCCCC",
            "CCCCCCCC",
            "CCCCCCCC",
        ],
        # $A7: Glowing status dot (colored by palette fg=1, glint=7)
        0xA7: [
            "........",
            "........",
            "..1111..",
            ".171111.",
            ".111111.",
            "..1221..",
            "........",
            "........",
        ],
        # $A8: Vertical mini progress slot empty (center gap)
        0xA8: [
            "..3443..",
            "..3DD3..",
            "..3DD3..",
            "..3DD3..",
            "..3DD3..",
            "..3553..",
            "..3443..",
            "........",
        ],
        # $A9: Vertical mini progress slot lit (uses palette fg=1)
        0xA9: [
            "..3443..",
            "..3113..",
            "..3713..",
            "..3113..",
            "..3223..",
            "..3553..",
            "..3443..",
            "........",
        ],
        # $AA: Checkmark / Done badge glyph
        0xAA: [
            "........",
            "......71",
            ".....71.",
            ".1..71..",
            ".1771...",
            "..11....",
            "........",
            "........",
        ],

        # ---- Multi-Color 8x8 Pixel-Art SNES Button Keycaps ($B0..$BA) ----
        # $B0: (A) Crimson Red SNES button
        0xB0: [
            ".RRRRRR.",
            "RR.77.RR",
            "R.7..7.R",
            "R.7777.R",
            "R.7..7.R",
            "R.7..7.R",
            ".RRRRRR.",
            "........",
        ],
        # $B1: (B) Warm Gold/Amber SNES button
        0xB1: [
            ".YYYYYY.",
            "Y.777..Y",
            "Y.7..7.Y",
            "Y.777..Y",
            "Y.7..7.Y",
            "Y.777..Y",
            ".YYYYYY.",
            "........",
        ],
        # $B2: (Y) Emerald Green SNES button
        0xB2: [
            ".GGGGGG.",
            "G.7..7.G",
            "G.7..7.G",
            "G..77..G",
            "G..77..G",
            "G..77..G",
            ".GGGGGG.",
            "........",
        ],
        # $B3: (X) Cobalt Blue SNES button
        0xB3: [
            ".BBBBBB.",
            "B.7..7.B",
            "B.7..7.B",
            "B..77..B",
            "B.7..7.B",
            "B.7..7.B",
            ".BBBBBB.",
            "........",
        ],
        # $B4: (L) Brushed Silver shoulder cap
        0xB4: [
            ".SSSSSS.",
            "S.7....S",
            "S.7....S",
            "S.7....S",
            "S.7....S",
            "S.7777.S",
            ".SSSSSS.",
            "........",
        ],
        # $B5: (R) Brushed Silver shoulder cap
        0xB5: [
            ".SSSSSS.",
            "S.777..S",
            "S.7..7.S",
            "S.777..S",
            "S.7.7..S",
            "S.7..7.S",
            ".SSSSSS.",
            "........",
        ],
        # $B6: (ST left half of 2-tile START pill
        0xB6: [
            ".SSSSSSS",
            "S..7777.",
            "S.7.....",
            "S..777..",
            "S.....7.",
            "S.7777..",
            ".SSSSSSS",
            "........",
        ],
        # $B7: T) right half of 2-tile START pill
        0xB7: [
            "SSSSSSS.",
            ".77777.S",
            "...7...S",
            "...7...S",
            "...7...S",
            "...7...S",
            "SSSSSSS.",
            "........",
        ],
        # $B8: (SL left half of 2-tile SELECT pill
        0xB8: [
            ".SSSSSSS",
            "S..7777.",
            "S.7.....",
            "S..777..",
            "S.....7.",
            "S.7777..",
            ".SSSSSSS",
            "........",
        ],
        # $B9: L) right half of 2-tile SELECT pill
        0xB9: [
            "SSSSSSS.",
            ".7.....S",
            ".7.....S",
            ".7.....S",
            ".7.....S",
            ".77777.S",
            "SSSSSSS.",
            "........",
        ],
        # $BA: (+) Classic SNES D-Pad cross
        0xBA: [
            "..SSSS..",
            "..S77S..",
            "SSS77SSS",
            "S776677S",
            "S776677S",
            "SSS77SSS",
            "..S77S..",
            "..SSSS..",
        ],
    }

    for tid in range(0x80, 0x100):
        out.extend(make_tile(chrome.get(tid, blank)))

    assert len(out) == 256 * 32, f"Expected 8192 bytes, got {len(out)}"
    return bytes(out)


def build_obj_tiles() -> bytes:
    """Build 16 4bpp OBJ tiles (512 B) for glowing 8x8 sketchpad cursor & sparks."""
    omap = {
        ".": 0,
        "W": 1,  # white corner glint
        "G": 2,  # gold cursor
        "g": 3,  # gold shadow
        "C": 4,  # cyan pulse cursor
        "c": 5,  # cyan shadow
        "R": 6,  # coral erase cursor
        "r": 7,  # coral shadow
        "E": 8,  # emerald AI spark
        "e": 9,  # mint spark core
        "P": 10, # stylus gold
        "S": 11, # stylus silver
        "K": 12, # stylus eraser
        "D": 13, # dark outline
    }
    blank = ["........"] * 8
    objs: dict[int, list[str]] = {
        # Tile 0: Gold hollow 8x8 bracket cursor (frames exact 6x6 sketch cell!)
        0: [
            "WGG..GGW",
            "G......G",
            "G......G",
            "........",
            "........",
            "G......G",
            "G......G",
            "WGG..GGW",
        ],
        # Tile 1: Cyan pulsing hollow 8x8 bracket cursor
        1: [
            "WCC..CCW",
            "C......C",
            "C......C",
            "........",
            "........",
            "C......C",
            "C......C",
            "WCC..CCW",
        ],
        # Tile 2: Coral Erase-mode hollow 8x8 bracket cursor
        2: [
            "WRR..RRW",
            "R......R",
            "R......R",
            "........",
            "........",
            "R......R",
            "R......R",
            "WRR..RRW",
        ],
        # Tile 3: Glowing Emerald AI synthesis spark (floats on active step!)
        3: [
            "...EE...",
            "...Ee...",
            "..EeWE..",
            "EEeWWeeE",
            "EEeWWeeE",
            "..EeWE..",
            "...Ee...",
            "...EE...",
        ],
        # Tile 4: Mini 8x8 pixel-art stylus cursor icon
        4: [
            ".....KK.",
            "....KWSK",
            "...PPPD.",
            "..PPPD..",
            ".PPPD...",
            ".SPD....",
            "WS......",
            "........",
        ],
    }
    out = bytearray()
    for tid in range(16):
        out.extend(make_tile(objs.get(tid, blank), omap))
    assert len(out) == 16 * 32
    return bytes(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, help="Output directory for .bin assets")
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    hud = build_hud_tiles()
    obj = build_obj_tiles()
    pal = build_palettes()

    (out_dir / "hud_tiles.bin").write_bytes(hud)
    (out_dir / "obj_tiles.bin").write_bytes(obj)
    (out_dir / "palettes.bin").write_bytes(pal)
    print(f"Generated HUD ({len(hud)} B), OBJ ({len(obj)} B), PAL ({len(pal)} B) -> {out_dir}")


if __name__ == "__main__":
    main()
