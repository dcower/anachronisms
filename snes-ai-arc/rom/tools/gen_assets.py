#!/usr/bin/env python3
"""Generate 16-bit SNES 4bpp Mode 1 art, beveled 6x6 ARC puzzle blocks,
cyberdeck HUD font/chrome, SNES button keycaps, animated OAM cursor sprites,
and 256-color CGRAM palette for SUPER FX2 // ARC SOLVER.

Outputs (total 8,704 B — tiny footprint in Bank $01 alongside GSU-2 code!):
  - bg1_tiles.bin : 1,024 B (32 4bpp 8x8 tiles: cyber-indigo circuit backdrop + recessed grid sockets)
  - bg2_tiles.bin : 4,096 B (128 4bpp 8x8 tiles: 64 drop-shadow ASCII + 32 HUD chrome/keycaps + 32 ARC cell tiles & badges)
  - obj_tiles.bin : 2,048 B (64 4bpp 8x8 tiles: animated glowing edit cursor, search spark, step pointer)
  - palette.bin   :   512 B (256-entry BGR555 Mode 1 CGRAM palette)
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore


def rgb_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def hex_to_bgr555(h: str) -> int:
    h = h.lstrip("#")
    return rgb_to_bgr555(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def bgr555_to_rgb(c: int) -> tuple[int, int, int]:
    r = c & 0x1F
    g = (c >> 5) & 0x1F
    b = (c >> 10) & 0x1F
    return ((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2))


def encode_4bpp_tile(grid: list[list[int]]) -> bytes:
    """Encode an 8x8 grid of 4-bit color indices (0..15) to 32-byte SNES 4bpp planar format."""
    bp01 = bytearray(16)
    bp23 = bytearray(16)
    for y in range(8):
        p0 = p1 = p2 = p3 = 0
        for x in range(8):
            c = grid[y][x] & 0x0F
            bit = 0x80 >> x
            if c & 1:
                p0 |= bit
            if c & 2:
                p1 |= bit
            if c & 4:
                p2 |= bit
            if c & 8:
                p3 |= bit
        bp01[y * 2] = p0
        bp01[y * 2 + 1] = p1
        bp23[y * 2] = p2
        bp23[y * 2 + 1] = p3
    return bytes(bp01) + bytes(bp23)


CHAR_MAP = {
    ".": 0, "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7,
    "8": 8, "9": 9, "a": 10, "b": 11, "c": 12, "d": 13, "e": 14, "f": 15,
    "A": 10, "B": 11, "C": 12, "D": 13, "E": 14, "F": 15,
}


def parse_art(rows: list[str], w: int = 8, h: int = 8) -> list[list[int]]:
    assert len(rows) == h, f"Expected {h} rows, got {len(rows)}"
    out = []
    for r in rows:
        assert len(r) == w, f"Expected width {w}, got {len(r)} in {r!r}"
        out.append([CHAR_MAP[ch] for ch in r])
    return out


# ---------------------------------------------------------------------------
# Crisp 8x8 Retail SNES Drop-Shadow Font (ASCII 32..95)
# ---------------------------------------------------------------------------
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
    "*": [0x00, 0x66, 0x3C, 0x7E, 0x3C, 0x66, 0x00, 0x00],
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


def build_bg1_tiles() -> bytes:
    """32 4bpp tiles (1,024 B) for BG1: deep midnight-indigo cyberdeck circuit backdrop
    and crisp 16-bit metallic puzzle card frames (uses BG Palette 0)."""
    tiles: list[bytes] = []

    def add(rows: list[str]) -> None:
        tiles.append(encode_4bpp_tile(parse_art(rows)))

    # 0: solid deep midnight navy (#070B18)
    add(["11111111"] * 8)
    # 1: subtle cyber-grid dot lattice (calm 16-bit puzzle backdrop!)
    add([
        "21111111",
        "11111111",
        "11111111",
        "11111111",
        "11113111",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 2: subtle diagonal micro-circuit trace A
    add([
        "11111111",
        "12221111",
        "11112111",
        "11111211",
        "11111122",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 3: subtle horizontal bus trace
    add([
        "11111111",
        "11111111",
        "11111111",
        "22232222",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 4: elevated slate card interior (#0E172E)
    add(["44444444"] * 8)
    # 5: recessed grid card TOP edge (2px steel rim at bottom of tile, navy above)
    add([
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "55555555",
        "66666666",
        "77777777",
    ])
    # 6: recessed grid card BOTTOM edge (2px steel rim at top of tile, navy below)
    add([
        "77777777",
        "66666666",
        "55555555",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 7: recessed grid card LEFT edge (steel rim on right 3px)
    add(["11111567"] * 8)
    # 8: recessed grid card RIGHT edge (steel rim on left 3px)
    add(["76511111"] * 8)
    # 9: recessed grid card TOP-LEFT corner
    add([
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111555",
        "11111586",
        "11111567",
    ])
    # 10: recessed grid card TOP-RIGHT corner
    add([
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "55511111",
        "68511111",
        "76511111",
    ])
    # 11: recessed grid card BOTTOM-LEFT corner
    add([
        "11111567",
        "11111586",
        "11111555",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 12: recessed grid card BOTTOM-RIGHT corner
    add([
        "76511111",
        "68511111",
        "55511111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
        "11111111",
    ])
    # 13: top header dark metallic gradient backing
    add([
        "44444444",
        "44444444",
        "44444444",
        "44444444",
        "44444444",
        "44444444",
        "55555555",
        "66666666",
    ])
    # 14: subtle vertical separator line
    add(["11123111"] * 8)
    # 15: subtle horizontal separator line
    add([
        "11111111",
        "11111111",
        "11111111",
        "22222222",
        "33333333",
        "11111111",
        "11111111",
        "11111111",
    ])
    while len(tiles) < 32:
        tiles.append(encode_4bpp_tile([[1] * 8 for _ in range(8)]))
    return b"".join(tiles)


def build_bg2_tiles() -> bytes:
    """128 4bpp tiles (4,096 B) for BG2:
      -   0..63 ($00..$3F): Opaque-panel ASCII 32..95 (tile 0 = transparent!)
      -  64..95 ($40..$5F): Retail 16-bit cyberdeck chrome, badges, arrows, SNES button keycaps!
      -  96..103 ($60..$67): Glossy 16-bit beveled 6x6 ARC Grid Cell Tiles (BG Palette 7!):
          $60 = Cell 0 (Empty recessed socket)
          $61 = Cell 1 (Electric Cyan beveled gem)
          $62 = Cell 2 (Solar Gold beveled gem)
          $63 = Cell 3 (Vibrant Coral beveled gem)
          $64 = Cell 0 dimmed / unknown '?' scanline tile (before AI solves!)
          $65 = Cell 1 mismatch / outline highlight
          $66 = Cell 2 mismatch / outline highlight
          $67 = Cell 3 mismatch / outline highlight
      - 104..127 ($68..$7F): Transparent-bg ASCII/status accents & extra icons
    """
    tiles: list[bytes] = []

    # ---- 0..63: Opaque-panel ASCII 32..95 (tile 0 is transparent!) ----
    for code in range(32, 96):
        ch = chr(code)
        rows = FONT_8X8.get(ch, [0] * 8)
        if code == 32:
            grid = [[0] * 8 for _ in range(8)]
        else:
            grid = [[3] * 8 for _ in range(8)]
            for y in range(7):
                bits = rows[y]
                for x in range(7):
                    if bits & (0x80 >> x):
                        grid[y + 1][x + 1] = 2
            for y in range(8):
                bits = rows[y]
                for x in range(8):
                    if bits & (0x80 >> x):
                        grid[y][x] = 1
        tiles.append(encode_4bpp_tile(grid))

    # ---- 64..95 ($40..$5F): Cyberdeck Chrome, Badges, Arrows & SNES Keycaps ----
    # Palette 1..6 indices:
    #   0=transparent, 1=fg text, 2=drop shadow (#050812), 3=panel bg (#0C1328),
    #   4=accent cyan/border, 5=coral, 6=muted slate, 7=gold,
    #   8=elevated header (#152240), 9=steel mid (#2E4878), A=silver bevel (#8AB8EA),
    #   B=white glint (#F8F8F8), C=(A)crimson, D=(X)cobalt, E=(Y)emerald, F=(B)gold
    chrome = [
        # 64 ($40): solid dark panel space
        ["33333333"] * 8,
        # 65 ($41): rounded cyberdeck TOP border
        ["..222222", ".2aaaaaa", "2a999999", "29444444", "22222222", "33333333", "33333333", "33333333"],
        # 66 ($42): rounded cyberdeck BOTTOM border
        ["33333333", "33333333", "33333333", "22222222", "29444444", "2a999999", ".2aaaaaa", "..222222"],
        # 67 ($43): cyberdeck LEFT border
        ["2a942333"] * 8,
        # 68 ($44): cyberdeck RIGHT border
        ["333249a2"] * 8,
        # 69 ($45): cyberdeck TOP-LEFT corner (white glint + gold rivet)
        [
            "..222222",
            ".2baaaaa",
            "2ba99999",
            "2a974444",
            "2a942222",
            "2a942333",
            "2a942333",
            "2a942333",
        ],
        # 70 ($46): cyberdeck TOP-RIGHT corner
        [
            "222222..",
            "aaaaab2.",
            "99999ab2",
            "444479a2",
            "222249a2",
            "333249a2",
            "333249a2",
            "333249a2",
        ],
        # 71 ($47): cyberdeck BOTTOM-LEFT corner
        [
            "2a942333",
            "2a942333",
            "2a942333",
            "2a942222",
            "2a974444",
            "2ba99999",
            ".2baaaaa",
            "..222222",
        ],
        # 72 ($48): cyberdeck BOTTOM-RIGHT corner
        [
            "333249a2",
            "333249a2",
            "333249a2",
            "222249a2",
            "444479a2",
            "99999ab2",
            "aaaaab2.",
            "222222..",
        ],
        # 73 ($49): cyberdeck TOP horizontal bar (seamless, no dots)
        ["22222222", "aaaaaaaa", "99999999", "44444444", "22222222", "33333333", "33333333", "33333333"],
        # 74 ($4A): cyberdeck BOTTOM horizontal bar (seamless)
        ["33333333", "33333333", "33333333", "22222222", "44444444", "99999999", "aaaaaaaa", "22222222"],
        # 75 ($4B): Glowing PASS checkmark badge (emerald 'e' pill + white check 'b'!)
        [
            "........",
            ".2eeee2.",
            "2eeeeeb2",
            "2eeebbb2",
            "2ebbbbe2",
            "2eebeee2",
            ".2eeee2.",
            "........",
        ],
        # 76 ($4C): Glowing FAIL cross badge (coral 'c' pill + white X 'b'!)
        [
            "........",
            ".2cccc2.",
            "2cbccbc2",
            "2ccbbcc2",
            "2ccbbcc2",
            "2cbccbc2",
            ".2cccc2.",
            "........",
        ],
        # 77 ($4D): Progress bar EMPTY recessed cell (on panel bg 3)
        [
            "33333333",
            "99999999",
            "28888882",
            "28333382",
            "28333382",
            "28888882",
            "99999999",
            "33333333",
        ],
        # 78 ($4E): Progress bar FILLED emerald cell (uses fg color 1 so palette selects emerald/gold/coral!)
        [
            "33333333",
            "99999999",
            "2bbbbbb2",
            "21111112",
            "21111112",
            "21111112",
            "99999999",
            "33333333",
        ],
        # 79 ($4F): 3px beveled metallic top HUD separator rail (rest transparent!)
        [
            "aaaaaaaa",
            "44444444",
            "22222222",
            "........",
            "........",
            "........",
            "........",
            "........",
        ],
        # 80 ($50): cyberdeck divider LEFT T-joint
        [
            "2a942333",
            "2a942333",
            "2a942333",
            "2a949999",
            "2a942222",
            "2a942333",
            "2a942333",
            "2a942333",
        ],
        # 81 ($51): cyberdeck divider MIDDLE bar
        [
            "33333333",
            "33333333",
            "33333333",
            "99999999",
            "22222222",
            "33333333",
            "33333333",
            "33333333",
        ],
        # 82 ($52): cyberdeck divider RIGHT T-joint
        [
            "333249a2",
            "333249a2",
            "333249a2",
            "999949a2",
            "222249a2",
            "333249a2",
            "333249a2",
            "333249a2",
        ],
        # 83 ($53): Glowing right arrow '->' (transparent bg, uses fg 1 + white glint b!)
        [
            "........",
            "....1...",
            "....1b..",
            ".11111b.",
            ".11111b.",
            "....1b..",
            "....1...",
            "........",
        ],
        # 84 ($54): Inline code arrow '>' (on panel bg 3, crisp glowing chevron!)
        [
            "33333333",
            "33133333",
            "331b3333",
            "3311b333",
            "331b3333",
            "33133333",
            "33333333",
            "33333333",
        ],
        # 85 ($55): Mini 4-color ARC grid emblem (top-left of Row 0!)
        [
            "32222223",
            "32442ff2",
            "32442ff2",
            "32222222",
            "32cc2ee2",
            "32cc2ee2",
            "32222223",
            "33333333",
        ],
        # 86 ($56): SuperFX AI Spark emblem
        [
            "33373333",
            "34373433",
            "337b7333",
            "77b4b773",
            "337b7333",
            "34373433",
            "33373333",
            "33333333",
        ],
        # 87 ($57): SNES (A) Crimson Button Cap (transparent outer edge for footer bar!)
        [
            "..cccc..",
            ".ccbbcc.",
            "ccb22bcc",
            "ccbbbbcc",
            "ccb22bcc",
            ".cccccc.",
            "..2222..",
            "........",
        ],
        # 88 ($58): SNES (B) Gold Button Cap
        [
            "..ffff..",
            ".fbbbbf.",
            "ffb22bff",
            "ffbbbff.",
            "ffb22bff",
            ".fbbbbf.",
            "..2222..",
            "........",
        ],
        # 89 ($59): SNES (X) Cobalt-Blue Button Cap
        [
            "..dddd..",
            ".ddb2bd.",
            "dddb2bdd",
            "ddddbbdd",
            "dddb2bdd",
            ".ddb2bd.",
            "..2222..",
            "........",
        ],
        # 90 ($5A): SNES (L) Brushed Silver Shoulder Cap
        [
            ".bbbbb..",
            "aa2aaaa.",
            "aa2aaaa.",
            "aa2aaaa.",
            "aa2222a.",
            "9999999.",
            ".22222..",
            "........",
        ],
        # 91 ($5B): SNES (R) Brushed Silver Shoulder Cap
        [
            "..bbbbb.",
            ".aa222aa",
            ".aa2a2aa",
            ".aa222aa",
            ".aa2a2aa",
            ".9999999",
            "..22222.",
            "........",
        ],
        # 92 ($5C): SNES (ST) Start Pill Cap
        [
            ".9aaaaa.",
            "9bbb8bbb",
            "9b8888b8",
            "9bbb88b8",
            "988b88b8",
            "9bbb88b8",
            ".222222.",
            "........",
        ],
        # 93 ($5D): SNES (Y) Emerald Button Cap (for Edit mode paint!)
        [
            "..eeee..",
            ".eb22be.",
            "eeb22bee",
            "eeebbee.",
            "eeeebeee",
            ".eeebee.",
            "..2222..",
            "........",
        ],
        # 94 ($5E): Progress bar LEFT rounded cap
        [
            "33333333",
            "33333a99",
            "3333a928",
            "3333a928",
            "3333a928",
            "3333a928",
            "33333a99",
            "33333333",
        ],
        # 95 ($5F): Progress bar RIGHT rounded cap
        [
            "33333333",
            "99a33333",
            "829a3333",
            "829a3333",
            "829a3333",
            "829a3333",
            "99a33333",
            "33333333",
        ],
    ]
    for c in chrome:
        tiles.append(encode_4bpp_tile(parse_art(c)))

    # ---- 96..103 ($60..$67): Glossy 16-Bit Beveled ARC Grid Cell Blocks (BG Palette 7!) ----
    # BG Palette 7 layout (15 rich colors + 0 transparent):
    #   Empty socket (Cell 0): 1=dark outer (#070B16), 2=recessed fill (#121B33), 3=subtle bevel (#203054)
    #   Cyan gem    (Cell 1):  4=deep outline (#082A40), 5=shade (#1088B8), 6=vivid (#28D8F8), 7=glint (#A8F8FF)
    #   Gold gem    (Cell 2):  8=deep outline (#382008), 9=shade (#B87810), A=vivid (#F8C828), B=glint (#FFF8A8)
    #   Coral gem   (Cell 3):  C=deep outline (#380814), D=shade (#B81838), E=vivid (#F84868), F=glint (#FFB0C0)
    arc_cells = [
        # 96 ($60): Cell 0 — Recessed dark puzzle socket with crisp hairline grid border
        [
            "11111111",
            "12222223",
            "12222223",
            "12222223",
            "12222223",
            "12222223",
            "12222223",
            "13333333",
        ],
        # 97 ($61): Cell 1 — Electric Cyan 16-bit beveled gemstone block
        [
            "44444444",
            "47777764",
            "47666654",
            "47666654",
            "47666654",
            "47666654",
            "46555554",
            "44444444",
        ],
        # 98 ($62): Cell 2 — Solar Gold 16-bit beveled gemstone block
        [
            "88888888",
            "8bbbbba8",
            "8baaaa98",
            "8baaaa98",
            "8baaaa98",
            "8baaaa98",
            "8a999998",
            "88888888",
        ],
        # 99 ($63): Cell 3 — Vibrant Coral 16-bit beveled gemstone block
        [
            "cccccccc",
            "cfffffec",
            "cfeeeedc",
            "cfeeeedc",
            "cfeeeedc",
            "cfeeeedc",
            "cedddddc",
            "cccccccc",
        ],
        # 100 ($64): Scanning / pending cell (subtle shimmer socket before AI finishes)
        [
            "11111111",
            "12322223",
            "13222223",
            "12223223",
            "12232223",
            "12222233",
            "12222323",
            "13333333",
        ],
        # 101 ($65): Active Edit Swatch Cyan (with bright specular corner!)
        [
            "77777777",
            "74444447",
            "74766647",
            "74666547",
            "74665547",
            "74655547",
            "74444447",
            "77777777",
        ],
        # 102 ($66): Active Edit Swatch Gold
        [
            "bbbbbbbb",
            "b888888b",
            "b8baaa8b",
            "b8aaa98b",
            "b8aa998b",
            "b8a9998b",
            "b888888b",
            "bbbbbbbb",
        ],
        # 103 ($67): Active Edit Swatch Coral
        [
            "ffffffff",
            "fccccccf",
            "fcfeeecf",
            "fceeetcf".replace("t", "d"),
            "fceeddcf",
            "fcedddcf",
            "fccccccf",
            "ffffffff",
        ],
    ]
    for c in arc_cells:
        tiles.append(encode_4bpp_tile(parse_art(c)))

    # ---- 104..127 ($68..$7F): Transparent-bg mini labels / footer text helpers ----
    # Make tiles 104..127 transparent-bg versions of keycap labels? No, we can put
    # transparent-bg ASCII? Wait: we only have 24 slots here, so instead let's put
    # solid footer pill caps, tiny color dots, and compact status icons!
    extras = [
        # 104 ($68): elevated dark header bar fill (#152240 = color 8)
        ["88888888"] * 8,
        # 105 ($69): recessed telemetry box TOP border (compact 1px cyan rail)
        ["........", "........", "........", "........", "22222222", "99999999", "44444444", "33333333"],
        # 106 ($6A): recessed telemetry box BOTTOM border
        ["33333333", "44444444", "99999999", "22222222", "........", "........", "........", "........"],
        # 107 ($6B): recessed telemetry box LEFT border
        ["....2943"] * 8,
        # 108 ($6C): recessed telemetry box RIGHT border
        ["3492...."] * 8,
        # 109 ($6D): small cyan status dot (on panel bg 3)
        ["33333333", "33444333", "34b44433", "34444433", "34444433", "33444333", "33333333", "33333333"],
        # 110 ($6E): small gold status dot (on panel bg 3)
        ["33333333", "33777333", "37b77733", "37777733", "37777733", "33777333", "33333333", "33333333"],
        # 111 ($6F): small coral status dot (on panel bg 3)
        ["33333333", "33ccc333", "3cbccc33", "3ccccc33", "3ccccc33", "33ccc333", "33333333", "33333333"],
        # 112 ($70): small emerald status dot (on panel bg 3)
        ["33333333", "33eee333", "3ebeee33", "3eeeee33", "3eeeee33", "33eee333", "33333333", "33333333"],
    ]
    for c in extras:
        tiles.append(encode_4bpp_tile(parse_art(c)))

    while len(tiles) < 128:
        tiles.append(bytes(32))
    assert len(tiles) == 128
    return b"".join(tiles)


def build_obj_tiles() -> bytes:
    """64 4bpp OBJ sprite tiles (2,048 B) for animated Edit Cursor, Search Spark, and Step Pointer.
    OBJ Palette 0 (CGRAM 8): glowing gold/white cursor
    OBJ Palette 1 (CGRAM 9): electric cyan search spark / active pointer
    """
    tiles: list[bytes] = []

    def add(rows: list[str]) -> None:
        tiles.append(encode_4bpp_tile(parse_art(rows)))

    # 0: 8x8 Glowing Edit Cursor Frame 0 (crisp white/gold outer brackets!)
    add([
        "655..556",
        "51....15",
        "5......5",
        "........",
        "........",
        "5......5",
        "51....15",
        "655..556",
    ])
    # 1: 8x8 Glowing Edit Cursor Frame 1 (pulsing bright inner highlight!)
    add([
        "664..466",
        "65....56",
        "4......4",
        "........",
        "........",
        "4......4",
        "65....56",
        "664..466",
    ])
    # 2: 8x8 Animated Search Spark Frame 0 (gliding along arrow!)
    add([
        "...6....",
        "...5....",
        "..565...",
        "6566656.",
        "..565...",
        "...5....",
        "...6....",
        "........",
    ])
    # 3: 8x8 Animated Search Spark Frame 1
    add([
        "........",
        "..4.4...",
        "...6....",
        ".46664..",
        "...6....",
        "..4.4...",
        "........",
        "........",
    ])
    # 4: 8x8 Step Pointer Triangle (highlights active instruction during X STEP CODE)
    add([
        ".1......",
        ".161....",
        ".1561...",
        ".14561..",
        ".1561...",
        ".161....",
        ".1......",
        "........",
    ])
    # 5: 8x8 Mismatch Pulsing X-overlay (optional highlight)
    add([
        "........",
        ".16..61.",
        "..1661..",
        "...66...",
        "...66...",
        "..1661..",
        ".16..61.",
        "........",
    ])
    while len(tiles) < 64:
        tiles.append(bytes(32))
    return b"".join(tiles)


def build_palette() -> bytes:
    """Complete 256-entry (512 B) SNES Mode 1 CGRAM palette."""
    cgram = [0] * 256

    def put16(pal_idx: int, hex_colors: list[str]) -> None:
        base = pal_idx * 16
        for i, h in enumerate(hex_colors[:16]):
            cgram[base + i] = hex_to_bgr555(h)

    # BG Pal 0: Midnight-Indigo Cyberdeck Backdrop & Recessed Grid Frames
    put16(0, [
        "#070B18", "#070B18", "#101933", "#1A2952", "#0E172E",
        "#1D2D54", "#3B5A94", "#6898D8", "#B8DCFF", "#283D6E",
        "#142040", "#1E305C", "#2C4880", "#4A74B8", "#88B8F0", "#E8F4FF",
    ])

    # Shared HUD indices 8..15 across BG Palettes 1..6:
    #   8=#152240 elevated, 9=#2E4878 steel, A=#8AB8EA silver, B=#F8F8F8 white glint,
    #   C=#F04058 (A)crimson, D=#3878F8 (X)cobalt, E=#30D060 (Y)emerald, F=#F8C030 (B)gold
    hud_hi = ["#152240", "#2E4878", "#8AB8EA", "#F8F8F8", "#F04058", "#3878F8", "#30D060", "#F8C030"]

    # BG Pal 1: Crisp White Text + Steel Cyberdeck Chrome
    put16(1, ["#000000", "#F8F8F8", "#050812", "#0C1328", "#3898E8", "#F84868", "#586888", "#F8D040"] + hud_hi)
    # BG Pal 2: Solar Gold Text (Headers, Tries, Active Step)
    put16(2, ["#000000", "#F8D848", "#050812", "#0C1328", "#E09828", "#F84868", "#586888", "#F8D040"] + hud_hi)
    # BG Pal 3: Glowing Emerald Green (PASS, SOLVED!, 72/72!)
    put16(3, ["#000000", "#48F880", "#04140C", "#0C1328", "#38D870", "#F84868", "#586888", "#F8D040"] + hud_hi)
    # BG Pal 4: Electric Cyan (SUPERFX, AI OUT, Arrows)
    put16(4, ["#000000", "#48E8FF", "#050812", "#0C1328", "#38C8F8", "#F84868", "#586888", "#F8D040"] + hud_hi)
    # BG Pal 5: Cool Slate Muted (Secondary Labels, Previous Try)
    put16(5, ["#000000", "#889EC0", "#050812", "#0C1328", "#385078", "#F84868", "#586888", "#F8D040"] + hud_hi)
    # BG Pal 6: Vibrant Coral Alert (FAIL, Mismatch)
    put16(6, ["#000000", "#FF5870", "#180408", "#0C1328", "#F84868", "#F84868", "#586888", "#F8D040"] + hud_hi)

    # BG Pal 7: Glossy 16-Bit Beveled ARC Cell Blocks (Empty, Cyan, Gold, Coral)
    put16(7, [
        "#000000",  # 0 transparent
        "#070B16", "#131D38", "#23345E",  # 1..3 Empty recessed socket
        "#06283E", "#1088BC", "#28DCFF", "#B0F8FF",  # 4..7 Electric Cyan gem
        "#382006", "#C07C10", "#F8CC28", "#FFF8A8",  # 8..B Solar Gold gem
        "#3A0816", "#B8183C", "#F8486C", "#FFB0C4",  # C..F Vibrant Coral gem
    ])

    # OBJ Pal 0 (CGRAM 8): Glowing Gold/White Edit Cursor
    put16(8, [
        "#000000", "#201404", "#905808", "#D89818", "#F8D038", "#FFF090", "#FFFFFF",
        "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000",
    ])
    # OBJ Pal 1 (CGRAM 9): Electric Cyan Search Spark / Step Pointer
    put16(9, [
        "#000000", "#081828", "#106098", "#20A8E8", "#48E0FF", "#B0F8FF", "#FFFFFF",
        "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000",
    ])
    # OBJ Pal 2 (CGRAM 10): Emerald Pass Spark
    put16(10, [
        "#000000", "#04180C", "#107838", "#28C060", "#58F888", "#B8FFC8", "#FFFFFF",
        "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000",
    ])
    # OBJ Pal 3 (CGRAM 11): Coral Alert
    put16(11, [
        "#000000", "#28040C", "#981028", "#D82848", "#FF5878", "#FFA8B8", "#FFFFFF",
        "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000",
    ])

    return struct.pack("<256H", *cgram)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, help="Output directory for .bin art assets")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    bg1 = build_bg1_tiles()
    bg2 = build_bg2_tiles()
    obj = build_obj_tiles()
    pal = build_palette()

    assert len(bg1) == 1024
    assert len(bg2) == 4096
    assert len(obj) == 2048
    assert len(pal) == 512

    (out_dir / "bg1_tiles.bin").write_bytes(bg1)
    (out_dir / "bg2_tiles.bin").write_bytes(bg2)
    (out_dir / "obj_tiles.bin").write_bytes(obj)
    (out_dir / "palette.bin").write_bytes(pal)

    print(
        f"Generated 16-bit SNES Mode 1 ARC assets in {out_dir}: "
        f"bg1={len(bg1)}B bg2={len(bg2)}B obj={len(obj)}B pal={len(pal)}B "
        f"(total={len(bg1)+len(bg2)+len(obj)+len(pal):,}B)"
    )


if __name__ == "__main__":
    main()
