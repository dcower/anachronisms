#!/usr/bin/env python3
"""Generate 16-bit SNES 4bpp pixel-art assets for SUPER FX2 // AI GAME MIXER.

Outputs (12,288 bytes total, fits cleanly in Bank $01 alongside GSU-2 Engine A):
  - obj_tiles.bin  : 4,096 B (128 4bpp 8x8 tiles in 16-wide OAM grid; slots $00/$02/$04/$06
                     are overwritten LIVE from SuperFX AI Art Forge SRAM!)
  - bg_tiles.bin   : 4,096 B (128 4bpp 8x8 tiles: 4 dual-palette fused BG1 arena themes)
  - hud_tiles.bin  : 3,584 B (112 4bpp 8x8 tiles: 64 drop-shadow ASCII + 48 retail HUD/mixer chrome)
  - base_cgram.bin :   512 B (256-entry Mode 1 CGRAM template; BG Pal 0 & OBJ Pal 0 fused live!)
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path


def rgb_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def hex_to_bgr555(h: str) -> int:
    h = h.lstrip("#")
    return rgb_to_bgr555(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def encode_4bpp_tile(grid: list[list[int]]) -> bytes:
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


def parse_art(rows: list[str], w: int, h: int) -> list[list[int]]:
    assert len(rows) == h, f"Expected {h} rows, got {len(rows)}"
    out: list[list[int]] = []
    for r in rows:
        assert len(r) == w, f"Expected width {w}, got {len(r)}: {r!r}"
        out.append([CHAR_MAP[ch] for ch in r])
    return out


# ---------------------------------------------------------------------------
# OBJ 4bpp Tiles (128 tiles = 8 rows x 16 cols = 4,096 B)
# Row 0-1 ($00..$07, $10..$17): Live SuperFX AI-Forged 16x16 sprites (HERO/ENEMY/HAZARD/PICKUP)
# Row 0-1 ($08..$0F, $18..$1F): Shield0, Shield1, PipeShaft, BigExplode
# Row 2-3 ($20..$2F, $30..$3F): PipeCap, Brick, Car, EnergyBall0, EnergyBall1, TrailNode0, TrailNode1, ForgeSpark
# Row 4   ($40..$4F)          : 8x8 bullets, lasers, particles, mini trail, UI sparkles
# ---------------------------------------------------------------------------
SPR_16: dict[str, list[str]] = {
    "SHIELD_0": [
        "....56666665....",
        "..56........65..",
        ".5..4......4..5.",
        ".6............6.",
        "5.4..........4.5",
        "6..............6",
        "6..............6",
        "6..............6",
        "6..............6",
        "6..............6",
        "6..............6",
        "5.4..........4.5",
        ".6............6.",
        ".5..4......4..5.",
        "..56........65..",
        "....56666665....",
    ],
    "SHIELD_1": [
        "....45555554....",
        "..45.6....6.54..",
        ".4............4.",
        ".5.6........6.5.",
        "4..............4",
        "5..............5",
        "5.6..........6.5",
        "5..............5",
        "5..............5",
        "5.6..........6.5",
        "5..............5",
        "4..............4",
        ".5.6........6.5.",
        ".4............4.",
        "..45.6....6.54..",
        "....45555554....",
    ],
    # Beveled metallic/emerald pipe shaft (tiles seamlessly vertically! uses OBJ Pal 0 or Pal 6)
    "PIPE_SHAFT": [
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
    ],
    "EXPLODE_BIG": [
        "......65........",
        "....65445.......",
        "..65433456..5...",
        ".653222345654...",
        ".54223322345....",
        "..42356532345...",
        ".6435666532356..",
        "653256666522356.",
        "543256665322345.",
        ".5433565322345..",
        "..542233223456..",
        "..65422223456...",
        "...654334565....",
        "....654456......",
        "......56........",
        "................",
    ],
    "PIPE_CAP": [
        "1111111111111111",
        "1477776655443321",
        "1477776655443321",
        "1366665544332221",
        "1366665544332221",
        "1244443322222221",
        "1111111111111111",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
        ".12477654332221.",
    ],
    "BRICK_16": [
        "................",
        "................",
        "1111111111111111",
        "1666666666666651",
        "1655555555555431",
        "1654444774444321",
        "1654447777444321",
        "1654447777444321",
        "1654444774444321",
        "1543333333333221",
        "1432222222222221",
        "1111111111111111",
        "................",
        "................",
        "................",
        "................",
    ],
    "CAR_16": [
        "................",
        "................",
        "....11111111....",
        "...1566666541...",
        "..154899984321..",
        ".15448999844321.",
        "1654444444444561",
        "1b544444444445c1",
        "1b433333333334c1",
        "1433222222223341",
        ".11111111111111.",
        "..1221....1221..",
        "..1221....1221..",
        "...11......11...",
        "................",
        "................",
    ],
    "BALL_0": [
        "................",
        "................",
        ".....111111.....",
        "....15666541....",
        "...1566654331...",
        "..156654433221..",
        "..156544332221..",
        "..155443322221..",
        "..144333222221..",
        "..143322222221..",
        "...1322222221...",
        "....12222221....",
        ".....111111.....",
        "................",
        "................",
        "................",
    ],
    "BALL_1": [
        "................",
        "................",
        ".....111111.....",
        "....16666651....",
        "...1666665441...",
        "..166665544331..",
        "..166554433221..",
        "..155443322221..",
        "..154433222221..",
        "..143322222221..",
        "...1332222221...",
        "....12222221....",
        ".....111111.....",
        "................",
        "................",
        "................",
    ],
    "TRAIL_0": [
        "................",
        "................",
        ".....111111.....",
        "....13455431....",
        "...1345665431...",
        "..134566665431..",
        "..145666666541..",
        "..145666666541..",
        "..134566665431..",
        "..134556655431..",
        "...1344554431...",
        "....12333321....",
        ".....111111.....",
        "................",
        "................",
        "................",
    ],
    "TRAIL_1": [
        "................",
        "................",
        "................",
        ".....111111.....",
        "....14566541....",
        "...1456666541...",
        "...1566666651...",
        "...1566666651...",
        "...1456666541...",
        "....14555541....",
        ".....133331.....",
        "......1111......",
        "................",
        "................",
        "................",
        "................",
    ],
    "FORGE_SPARK": [
        ".......6........",
        ".......6........",
        "......565.......",
        "......565.......",
        ".....45654......",
        "....4566654.....",
        "..55566666555...",
        "6666666666666666",
        "..55566666555...",
        "....4566654.....",
        ".....45654......",
        "......565.......",
        "......565.......",
        ".......6........",
        ".......6........",
        "................",
    ],
}

SPR_8: dict[int, list[str]] = {
    # $40: Player laser UP (electric cyan/white bolt)
    0x40: [
        "...66...",
        "..5665..",
        "..4664..",
        "..4664..",
        "..4554..",
        "..3443..",
        "..2332..",
        "...22...",
    ],
    # $41: Player laser FWD (horizontal plasma beam)
    0x41: [
        "........",
        "........",
        "..23456.",
        ".2346666",
        ".2346666",
        "..23456.",
        "........",
        "........",
    ],
    # $42: Player laser AIMED orb
    0x42: [
        "..1441..",
        ".146641.",
        "14666641",
        "14666641",
        "14666641",
        "14666641",
        ".146641.",
        "..1441..",
    ],
    # $43: Mini ball 8x8 fallback
    0x43: [
        "..1111..",
        ".156641.",
        "15665431",
        "15654321",
        "14543221",
        "13432221",
        ".122221.",
        "..1111..",
    ],
    # $44: Enemy bullet 0
    0x44: [
        "..1441..",
        ".145641.",
        "14566541",
        "15666651",
        "15666651",
        "14566541",
        ".145541.",
        "..1331..",
    ],
    # $45: Enemy bullet 1
    0x45: [
        "...11...",
        "..1561..",
        ".156651.",
        "15666651",
        "15666651",
        ".156651.",
        "..1451..",
        "...11...",
    ],
    # $46: Explosion 8x8 frame 0
    0x46: [
        "...65...",
        ".654456.",
        ".543345.",
        "64366346",
        "64366346",
        ".543345.",
        ".654456.",
        "...56...",
    ],
    # $47: Explosion 8x8 frame 1
    0x47: [
        ".5....5.",
        "..4334..",
        ".435534.",
        "..35653.",
        ".435534.",
        "..4334..",
        ".5....5.",
        "........",
    ],
    # $48: Explosion 8x8 frame 2
    0x48: [
        "........",
        "..4..4..",
        "........",
        ".4....4.",
        "........",
        "..4..4..",
        "........",
        "........",
    ],
    # $49: Score sparkle 0
    0x49: [
        "...6....",
        "...5....",
        "..464...",
        "6566656.",
        "..464...",
        "...5....",
        "...6....",
        "........",
    ],
    # $4A: Score sparkle 1
    0x4A: [
        "........",
        "...5....",
        "..565...",
        ".56665..",
        "..565...",
        "...5....",
        "........",
        "........",
    ],
    # $4B: Mixer / Inspector cursor diamond
    0x4B: [
        "...6....",
        "..565...",
        ".45654..",
        "4566654.",
        ".45654..",
        "..565...",
        "...6....",
        "........",
    ],
}


def build_obj_tiles() -> bytes:
    tiles = [bytes(32)] * 128

    def put_16(base_t: int, name: str) -> None:
        g = parse_art(SPR_16[name], 16, 16)
        tiles[base_t] = encode_4bpp_tile([row[0:8] for row in g[0:8]])
        tiles[base_t + 1] = encode_4bpp_tile([row[8:16] for row in g[0:8]])
        tiles[base_t + 16] = encode_4bpp_tile([row[0:8] for row in g[8:16]])
        tiles[base_t + 17] = encode_4bpp_tile([row[8:16] for row in g[8:16]])

    # Row 0-1 ($08..$0E)
    put_16(0x08, "SHIELD_0")
    put_16(0x0A, "SHIELD_1")
    put_16(0x0C, "PIPE_SHAFT")
    put_16(0x0E, "EXPLODE_BIG")

    # Row 2-3 ($20..$2E)
    put_16(0x20, "PIPE_CAP")
    put_16(0x22, "BRICK_16")
    put_16(0x24, "CAR_16")
    put_16(0x26, "BALL_0")
    put_16(0x28, "BALL_1")
    put_16(0x2A, "TRAIL_0")
    put_16(0x2C, "TRAIL_1")
    put_16(0x2E, "FORGE_SPARK")

    # Row 4 ($40..$4B)
    for tidx, art in SPR_8.items():
        tiles[tidx] = encode_4bpp_tile(parse_art(art, 8, 8))

    out = b"".join(tiles)
    assert len(out) == 4096
    return out


# ---------------------------------------------------------------------------
# BG1 4bpp Arena Tiles (128 tiles = 4,096 B, 4 Dual-Palette Fused Themes!)
# bg_pal[0..7] = BG_RAMP[pal_a], bg_pal[8..15] = BG_RAMP[pal_b]
#   Theme 0 (0..31):   BG_STARS   (deep space + dual-colored nebula & twinkling stars)
#   Theme 1 (32..63):  BG_SKY     (layered sky bands, fluffy clouds, distant skyline)
#   Theme 2 (64..95):  BG_GRID    (outrun cyber grid + glowing nodes)
#   Theme 3 (96..127): BG_HIGHWAY (Frogger multi-lane highway asphalt, curbs, lane dashes)
# ---------------------------------------------------------------------------
def build_bg_tiles() -> bytes:
    tiles: list[bytes] = []

    def add_grid(g: list[list[int]]) -> None:
        tiles.append(encode_4bpp_tile(g))

    def add_art(rows: list[str]) -> None:
        add_grid(parse_art(rows, 8, 8))

    # ---- Theme 0: BG_STARS (32 tiles: 0..31) ----
    # 0: pure deep space
    add_grid([[0] * 8 for _ in range(8)])
    # 1..15: varied starfield tiles (mix of Game A bright stars 5..7 & Game B accent stars 12..15!)
    star_specs = [
        [(2, 2, 5), (6, 5, 11)],
        [(5, 1, 6), (1, 6, 12)],
        [(3, 4, 14), (7, 2, 3)],
        [(1, 1, 7), (4, 6, 13)],
        [(6, 3, 15), (2, 7, 4)],
        [(4, 4, 6), (4, 3, 3), (4, 5, 3), (3, 4, 3), (5, 4, 3)],  # sparkle cross A
        [(3, 3, 15), (3, 2, 11), (3, 4, 11), (2, 3, 11), (4, 3, 11)],  # sparkle cross B
        [(0, 4, 10), (5, 6, 5)],
        [(7, 0, 12), (2, 3, 4)],
        [(1, 5, 14), (6, 1, 6)],
        [(3, 1, 5), (6, 6, 13)],
        [(2, 5, 11), (5, 2, 7)],
        [(0, 2, 4), (4, 7, 12)],
        [(6, 4, 6), (1, 0, 10)],
        [(3, 6, 13), (7, 5, 5)],
    ]
    for pts in star_specs:
        g = [[0] * 8 for _ in range(8)]
        for x, y, c in pts:
            g[y][x] = c
        add_grid(g)
    # 16..31: subtle nebula / cosmic dust wisps blending pal A (1,2) & pal B (8,9,10)
    for k in range(16):
        g = [[0] * 8 for _ in range(8)]
        for y in range(8):
            for x in range(8):
                v = (x * 3 + y * 5 + k * 7) & 15
                if v == 0:
                    g[y][x] = 1
                elif v == 1 and (k & 1):
                    g[y][x] = 9
                elif v == 7 and (k & 2):
                    g[y][x] = 2
                elif v == 13 and (x + y + k) % 5 == 0:
                    g[y][x] = 10
        add_grid(g)

    # ---- Theme 1: BG_SKY (32 tiles: 32..63) ----
    # 32..37: 6 smooth vertical sky gradient bands (A dark -> mid -> B warm horizon)
    sky_bands = [
        [0, 0, 0, 0, 1, 1, 1, 1],  # 32: high sky
        [1, 1, 1, 1, 2, 2, 2, 2],  # 33: upper-mid sky
        [2, 2, 2, 2, 3, 3, 3, 3],  # 34: mid sky
        [3, 3, 3, 8, 8, 9, 9, 9],  # 35: dusk transition into Game B!
        [9, 9, 10, 10, 10, 11, 11, 11],  # 36: lower glowing horizon
        [1, 1, 2, 2, 1, 1, 0, 0],  # 37: ground dark base
    ]
    for band in sky_bands:
        add_grid([[c] * 8 for c in band])
    # 38..41: fluffy 16-bit SNES pixel cloud (left, mid, right, tuft)
    add_art([
        "11111111",
        "11111666",
        "11166777",
        "11677777",
        "16777777",
        "16655555",
        "22444444",
        "22222222",
    ])
    add_art([
        "11666611",
        "16777761",
        "67777776",
        "77777777",
        "77777777",
        "55555555",
        "44444444",
        "22222222",
    ])
    add_art([
        "11111111",
        "66611111",
        "77766111",
        "77777611",
        "77777761",
        "55555661",
        "44444422",
        "22222222",
    ])
    add_art([
        "22222222",
        "222eee22",
        "22efff22",
        "2effffe2",
        "2ddddd22",
        "33333333",
        "33333333",
        "33333333",
    ])
    # 42..45: distant pixel skyline / mountain peaks (using Game B ramp 8..13)
    add_art([
        "aaaaaaaa",
        "aaaaabaa",
        "aaaabbba",
        "aaabbbba",
        "aab9999a",
        "ab999999",
        "b9998998",
        "99888888",
    ])
    add_art([
        "aaaaaaaa",
        "aaaaaaaa",
        "abbbbaaa",
        "ab99baaa",
        "ab99baab",
        "a9999aab",
        "99989999",
        "98888888",
    ])
    add_art([
        "aaaaaaaa",
        "aaabbbaa",
        "aab999ba",
        "ab9d999b",
        "a9999d99",
        "99899998",
        "98888888",
        "88888888",
    ])
    add_art([
        "88888888",
        "98988988",
        "88888888",
        "11111111",
        "12111211",
        "11111111",
        "00000000",
        "00000000",
    ])
    while len(tiles) < 64:
        # Sky subtle twinkling star/cloud fill
        k = len(tiles) - 32
        g = [[1 if y < 4 else 2] * 8 for y in range(8)]
        if k % 3 == 0:
            g[k % 7][(k * 3) % 7] = 6
        add_grid(g)

    # ---- Theme 2: BG_GRID (32 tiles: 64..95) ----
    # Outrun cyber grid with Game A grid lines (2,3,4) and Game B glowing nodes (10,11,13)!
    for k in range(32):
        g = [[0] * 8 for _ in range(8)]
        for y in range(8):
            for x in range(8):
                if x == 0 and y == 0:
                    g[y][x] = 13 if (k & 1) else 5
                elif x == 0 or y == 0:
                    g[y][x] = 9 if (k & 2) else 2
                elif (x == 4 and y == 4) and (k % 4 == 0):
                    g[y][x] = 11
                elif y == 4 and (k % 8 == 3):
                    g[y][x] = 1
        add_grid(g)

    # ---- Theme 3: BG_HIGHWAY (32 tiles: 96..127) ----
    # 96: dark asphalt
    add_art([
        "00000000",
        "01000000",
        "00000000",
        "00001000",
        "00000000",
        "00000010",
        "00000000",
        "00100000",
    ])
    # 97: asphalt with bright dashed yellow/Game-B lane divider on bottom row
    add_art([
        "00000000",
        "00000000",
        "00000000",
        "00000000",
        "00000000",
        "00000000",
        "0dddd000",
        "0bbbb000",
    ])
    # 98: solid curb top stripe (Game A + Game B alternating!)
    add_art([
        "22222222",
        "4444cccc",
        "5555dddd",
        "22222222",
        "11111111",
        "00000000",
        "00000000",
        "00000000",
    ])
    # 99: solid curb bottom stripe
    add_art([
        "00000000",
        "00000000",
        "00000000",
        "11111111",
        "22222222",
        "5555dddd",
        "4444cccc",
        "22222222",
    ])
    # 100: safe grass / neon cyber-median zone
    add_art([
        "11111111",
        "12211221",
        "12321232",
        "11211121",
        "11111111",
        "12219221",
        "12321232",
        "11211121",
    ])
    # 101: glowing finish/goal checkered band (top Frogger goal!)
    add_art([
        "cc11cc11",
        "cc11cc11",
        "11cc11cc",
        "11cc11cc",
        "cc11cc11",
        "cc11cc11",
        "11cc11cc",
        "11cc11cc",
    ])
    while len(tiles) < 128:
        add_grid([[0] * 8 for _ in range(8)])

    out = b"".join(tiles)
    assert len(out) == 4096
    return out


# ---------------------------------------------------------------------------
# BG2 HUD Font (64 ASCII 32..95) + 48 Retail Chrome/Mixer Icons = 112 tiles (3,584 B)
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


def build_hud_tiles() -> bytes:
    tiles: list[bytes] = []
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

    chrome: list[list[str]] = [
        # $40: solid dark HUD panel space
        ["33333333"] * 8,
        # $41: double-line beveled modal TOP border
        ["22222222", "aaaaaaaa", "99999999", "44444444", "22222222", "33333333", "33333333", "33333333"],
        # $42: double-line beveled modal BOTTOM border
        ["33333333", "33333333", "33333333", "22222222", "44444444", "99999999", "aaaaaaaa", "22222222"],
        # $43: double-line beveled modal LEFT border
        ["2a942333"] * 8,
        # $44: double-line beveled modal RIGHT border
        ["333249a2"] * 8,
        # $45: rounded beveled modal TL corner w/ gold rivet
        ["..222222", ".2baaaaa", "2ba99999", "2a974444", "2a942222", "2a942333", "2a942333", "2a942333"],
        # $46: rounded beveled modal TR corner
        ["222222..", "aaaaab2.", "99999ab2", "444479a2", "222249a2", "333249a2", "333249a2", "333249a2"],
        # $47: rounded beveled modal BL corner
        ["2a942333", "2a942333", "2a942333", "2a942222", "2a974444", "2ba99999", ".2baaaaa", "..222222"],
        # $48: rounded beveled modal BR corner
        ["333249a2", "333249a2", "333249a2", "222249a2", "444479a2", "99999ab2", "aaaaab2.", "222222.."],
        # $49: glossy 16-bit filled crimson heart
        ["33333333", "3cc33cc3", "cb55c552", "c5555552", "35555523", "33555233", "33352333", "33333333"],
        # $4A: recessed empty heart socket
        ["33333333", "36633663", "62266226", "62333326", "36233263", "33622633", "33366333", "33333333"],
        # $4B: gold trophy star
        ["33377333", "333fb333", "377bb773", "77f77f77", "33777733", "33722733", "37233273", "33333333"],
        # $4C: glowing emerald trigger arrow (▶)
        ["33333333", "31b33333", "31113333", "31111333", "31113333", "31133333", "31233333", "33333333"],
        # $4D: progress bar empty recessed cell
        ["33333333", "99999999", "28888882", "28333382", "28333382", "28888882", "99999999", "33333333"],
        # $4E: progress bar filled glowing cell
        ["33333333", "99999999", "2bbbbbb2", "2eeeeee2", "2eeeeee2", "2eeeeee2", "99999999", "33333333"],
        # $4F: 3px beveled metallic top HUD rail (rest transparent)
        ["aaaaaaaa", "44444444", "22222222", "........", "........", "........", "........", "........"],
        # $50: modal divider LEFT T-joint
        ["2a942333", "2a942333", "2a942333", "2a949999", "2a942222", "2a942333", "2a942333", "2a942333"],
        # $51: modal divider MIDDLE bar
        ["33333333", "33333333", "33333333", "99999999", "22222222", "33333333", "33333333", "33333333"],
        # $52: modal divider RIGHT T-joint
        ["333249a2", "333249a2", "333249a2", "999949a2", "222249a2", "333249a2", "333249a2", "333249a2"],
        # $53: elevated fill accent
        ["88888888"] * 8,
        # $54: SuperFX Mixer emblem (mini cartridge + twin spark)
        ["33777733", "37444473", "34b44b43", "34477443", "344ee443", "34444443", "33222233", "33333333"],
        # $55: mini clock icon
        ["33399333", "33aaaa33", "3a88b8a3", "3a88b8a3", "3a88bba3", "33aaaa33", "33222233", "33333333"],
        # $56: SuperFX AI Spark emblem
        ["33373333", "34373433", "337b7333", "77b4b773", "337b7333", "34373433", "33373333", "33333333"],
        # $57: SNES (A) Crimson Button Cap
        ["33cccc33", "3ccbbcc3", "ccb33bcc", "ccbbbbcc", "ccb33bcc", "3cccccc3", "33222233", "33333333"],
        # $58: SNES (B) Amber-Gold Button Cap
        ["33ffff33", "3fbbbbf3", "ffb33bff", "ffbbbff3", "ffb33bff", "3fbbbbf3", "33222233", "33333333"],
        # $59: SNES (X) Cobalt-Blue Button Cap
        ["33dddd33", "3ddb3bd3", "dddb3bdd", "ddddbbdd", "dddb3bdd", "3ddb3bd3", "33222233", "33333333"],
        # $5A: SNES (Y) Emerald-Green Button Cap
        ["33eeee33", "3eeb3be3", "eeeb3bee", "eeeebbee", "eeee3bee", "3eeebee3", "33222233", "33333333"],
        # $5B: SNES (L) Brushed Silver Shoulder Cap
        ["3bbbbb33", "aa2aaaa3", "aa2aaaa3", "aa2aaaa3", "aa2222a3", "99999993", "32222233", "33333333"],
        # $5C: SNES (R) Brushed Silver Shoulder Cap
        ["33bbbbb3", "3aa222aa", "3aa2a2aa", "3aa222aa", "3aa2a2aa", "39999999", "33222223", "33333333"],
        # $5D: SNES (ST) Start Pill Cap
        ["39aaaaa3", "9bbb8bbb", "9b8888b8", "9bbb88b8", "988b88b8", "9bbb88b8", "32222223", "33333333"],
        # $5E: SNES (SL) Select Pill Cap
        ["39aaaaa3", "9bbb8b88", "9b888b88", "9bbb8b88", "988b8b88", "9bbb8bbb", "32222223", "33333333"],
        # $5F: Mini Gold Coin score icon
        ["337ff733", "37fbff73", "3fb77ff3", "3fb77ff3", "37ffff73", "33777733", "33322333", "33333333"],
        # $60: Progress bar LEFT rounded cap
        ["33333333", "33333a99", "3333a928", "3333a928", "3333a928", "3333a928", "33333a99", "33333333"],
        # $61: Progress bar RIGHT rounded cap
        ["33333333", "99a33333", "829a3333", "829a3333", "829a3333", "829a3333", "99a33333", "33333333"],
        # $62..$69: Glowing Beveled Sprite Showcase Slot Frame (encloses 2x2 = 16x16 forged OAM sprite!)
        # $62: Slot TL corner (inside is transparent/dark-grid so OAM Priority 3 or Priority 2 shines!)
        ["33333333", "33333333", "33333333", "33333333", "33332444", "33334999", "33334988", "33334988"],
        # $63: Slot TOP bar
        ["33333333", "33333333", "33333333", "33333333", "44444444", "99999999", "88888888", "88888888"],
        # $64: Slot TR corner
        ["33333333", "33333333", "33333333", "33333333", "44423333", "99943333", "88943333", "88943333"],
        # $65: Slot LEFT bar
        ["33334988"] * 8,
        # $66: Slot RIGHT bar
        ["88943333"] * 8,
        # $67: Slot BL corner
        ["33334988", "33334988", "33334999", "33332444", "33333333", "33333333", "33333333", "33333333"],
        # $68: Slot BOTTOM bar
        ["88888888", "88888888", "99999999", "44444444", "33333333", "33333333", "33333333", "33333333"],
        # $69: Slot BR corner
        ["88943333", "88943333", "99943333", "44423333", "33333333", "33333333", "33333333", "33333333"],
        # $6A: Sprite Showcase dark blueprint interior (subtle 4px dot grid!)
        ["88888888", "88888888", "88888888", "88898888", "88888888", "88888888", "88888888", "88888889"],
        # $6B: Up arrow ▲ (selected mixer slot!)
        ["33333333", "33311333", "33111133", "31111113", "32222223", "33333333", "33333333", "33333333"],
        # $6C: Down arrow ▼ (selected mixer slot!)
        ["33333333", "33333333", "31111113", "33111133", "33311333", "33322333", "33333333", "33333333"],
        # $6D: Glowing '+' fusion badge
        ["33333333", "33377333", "333bb333", "377bb773", "377bb773", "333bb333", "33322333", "33333333"],
        # $6E: Bottom HUD beveled separator rail (top 3px)
        ["........", "........", "........", "........", "........", "22222222", "44444444", "aaaaaaaa"],
        # $6F: Glowing OOD badge star
        ["33313333", "331b1333", "31bbb133", "1bbbbb13", "31bbb133", "331b1333", "33323333", "33333333"],
    ]

    for c in chrome:
        tiles.append(encode_4bpp_tile(parse_art(c, 8, 8)))

    assert len(tiles) == 112, f"Expected 112 HUD tiles, got {len(tiles)}"
    return b"".join(tiles)


# ---------------------------------------------------------------------------
# Base 256-color Mode 1 CGRAM Template (512 B)
# BG Pal 0 (0..15) & OBJ Pal 0 (128..143) are overwritten LIVE from Bank $41 PAL_RAMPS!
# ---------------------------------------------------------------------------
def build_base_cgram() -> bytes:
    cgram = [0] * 256

    def put16(pal_idx: int, hex_colors: list[str]) -> None:
        base = pal_idx * 16
        for i, h in enumerate(hex_colors[:16]):
            cgram[base + i] = hex_to_bgr555(h)

    # BG Pal 0: Default space/neon (replaced dynamically at runtime from PAL_RAMPS!)
    put16(0, [
        "#080A1C", "#121638", "#202454", "#343880", "#5058A8", "#7888D0", "#B0C8F8", "#F0F8FF",
        "#100C28", "#221848", "#3C2870", "#643CA0", "#9850D0", "#D068F0", "#F8A0FF", "#FFFFFF",
    ])

    # BG Pal 1..7: Retail 1993 SNES HUD & RPG/Mixer Window Palettes
    hud_hi = ["#16223E", "#2E4470", "#88B8E8", "#F8F8F8", "#F04058", "#3878F8", "#30C858", "#F8C030"]
    put16(1, ["#000000", "#F8F8F8", "#060810", "#0C1224", "#3888C8", "#F83858", "#483850", "#F8D848"] + hud_hi)  # White
    put16(2, ["#000000", "#F8D848", "#060810", "#0C1224", "#D89828", "#F83858", "#483850", "#F8D848"] + hud_hi)  # Gold
    put16(3, ["#000000", "#48F878", "#04140C", "#0E2A1C", "#48F878", "#F83858", "#483850", "#F8D848"] + hud_hi)  # Emerald Green
    put16(4, ["#000000", "#48E8F8", "#060810", "#0C1224", "#48E8F8", "#F83858", "#483850", "#F8D848"] + hud_hi)  # Cyan
    put16(5, ["#000000", "#8898B4", "#060810", "#0C1224", "#385070", "#F83858", "#483850", "#F8D848"] + hud_hi)  # Slate
    put16(6, ["#000000", "#F85068", "#180408", "#2A0C14", "#F85068", "#F83858", "#483850", "#F8D848"] + hud_hi)  # Red alert
    # BG Pal 7: Glowing [OOD] Magenta-Gold Showcase Pill!
    put16(7, ["#000000", "#FFF068", "#280430", "#581468", "#F858D8", "#F83858", "#483850", "#F8D848"] + hud_hi)

    # OBJ Pal 0 (slot 8): AI-Forged Fused Sprite Palette (replaced dynamically from PAL_RAMPS!)
    put16(8, [
        "#000000", "#101018", "#2050A0", "#4090F0", "#80D8FF",
        "#208040", "#48C860", "#98F898", "#306870", "#44ACAA", "#8CE8CC",
        "#F86020", "#F8D840", "#FFF0A0", "#D8E0F0", "#FFFFFF",
    ])
    # OBJ Pal 1 (slot 9): Player Lasers & Energy Shield (electric cyan/white)
    put16(9, [
        "#000000", "#081828", "#105088", "#2098E0", "#50E0FF", "#B0F8FF", "#FFFFFF",
        "#1860A8", "#48D8FF", "#C0F8FF", "#F87820", "#F8E048", "#FFFFFF", "#406080", "#80A8C8", "#D0ECFF",
    ])
    # OBJ Pal 2 (slot 10): Breakout Bouncing Energy Ball (blazing gold/white/cyan!)
    put16(10, [
        "#000000", "#201008", "#A04810", "#E88818", "#F8C838", "#FFF088", "#FFFFFF",
        "#2880C0", "#58E0FF", "#D0F8FF", "#F85020", "#F8D848", "#FFFFFF", "#685848", "#A89888", "#E8E0D0",
    ])
    # OBJ Pal 3 (slot 11): Snake Neon Trail (electric lime-emerald!)
    put16(11, [
        "#000000", "#082010", "#187838", "#28C858", "#68F888", "#B8FFC8", "#FFFFFF",
        "#187068", "#48F0D8", "#B8FFF8", "#E8C820", "#F8F868", "#FFFFFF", "#386848", "#70A880", "#C0F0D0",
    ])
    # OBJ Pal 4 (slot 12): Enemy Bullets (blazing magenta-orange)
    put16(12, [
        "#000000", "#280814", "#881038", "#D82060", "#FF5890", "#FFB0D0", "#FFFFFF",
        "#982068", "#F848A8", "#FFC0E8", "#F84018", "#F8B828", "#FFFFFF", "#683048", "#A86078", "#E8A8C0",
    ])
    # OBJ Pal 5 (slot 13): Explosions & Score Sparkles (solar fire/gold)
    put16(13, [
        "#000000", "#280808", "#901810", "#D83818", "#F87820", "#F8C838", "#FFFFFF",
        "#A82818", "#F88828", "#FFF090", "#F83818", "#F8D030", "#FFFFFF", "#684030", "#A87050", "#F0C898",
    ])
    # OBJ Pal 6 (slot 14): Pipe Pillars / Secondary Emerald Steel
    put16(14, [
        "#000000", "#0C1C10", "#185828", "#288838", "#48C050", "#78E878", "#C8FFC8",
        "#98F898", "#206830", "#38A848", "#68D868", "#F87028", "#F8D848", "#384840", "#708878", "#B8D0C0",
    ])
    # OBJ Pal 7 (slot 15): Secondary Bricks / Highway Cars (ruby-amber + chrome)
    put16(15, [
        "#000000", "#1C0810", "#781828", "#C02838", "#F04858", "#FF8890", "#FFD8D8",
        "#F8D040", "#204878", "#58B8F8", "#F86020", "#F8D838", "#F83848", "#484858", "#888898", "#D0D0E0",
    ])

    return struct.pack("<256H", *cgram)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    obj = build_obj_tiles()
    bg = build_bg_tiles()
    hud = build_hud_tiles()
    cgram = build_base_cgram()

    (out_dir / "obj_tiles.bin").write_bytes(obj)
    (out_dir / "bg_tiles.bin").write_bytes(bg)
    (out_dir / "hud_tiles.bin").write_bytes(hud)
    (out_dir / "base_cgram.bin").write_bytes(cgram)
    print(f"Generated SNES Game Mixer assets: obj={len(obj)}B bg={len(bg)}B hud={len(hud)}B cgram={len(cgram)}B")


if __name__ == "__main__":
    main()
