#!/usr/bin/env python3
"""Generate Splatamari assets using REAL trained 3DGS models from snes-superfx-3dgs/ml/out/splats.bin
(read-only!), downsampled to 96 splats each and quantized into a single shared 112-color Mode 3
3DGS palette (CGRAM 16..127) alongside a 192-splat patterned Core Katamari sphere.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(parents=True, exist_ok=True)
SPLATS_BIN = ROOT.parents[1] / "snes/gaussian-splats" / "ml" / "out" / "splats.bin"

CORE_N = 192
PICKUP_N = 96


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def bgr555_to_rgb888(c: int) -> tuple[int, int, int]:
    r = (c & 0x1F) << 3
    g = ((c >> 5) & 0x1F) << 3
    b = ((c >> 10) & 0x1F) << 3
    return (r | (r >> 5), g | (g >> 5), b | (b >> 5))


def load_real_3dgs_scenes(path: Path) -> list[tuple[str, list[dict]]]:
    """Read the 4 real trained 3DGS scenes from splats.bin (read-only)."""
    data = path.read_bytes()
    magic, ver, n_scenes, w, h, focal, cam_dist = struct.unpack_from("<4sHHHHHH", data, 0)
    assert magic == b"3DGS" and ver == 1
    scenes = []
    for s in range(n_scenes):
        name_b, n_spl, bg, pal_off, spl_off, _ = struct.unpack_from("<16sHHIII", data, 16 + s * 32)
        name = name_b.split(b"\x00", 1)[0].decode("ascii", errors="replace")
        pal = struct.unpack_from("<256H", data, pal_off)
        splats = []
        for i in range(n_spl):
            x, y, z, rad, col_idx, op, _ = struct.unpack_from("<hhhHBBH", data, spl_off + i * 12)
            rgb = bgr555_to_rgb888(pal[col_idx])
            splats.append(dict(x=x, y=y, z=z, rad=rad, rgb=rgb, op=op))
        scenes.append((name, splats))
    return scenes


def downsample_fps(splats: list[dict], target_n: int, scale_xyz: float, scale_rad: float) -> list[dict]:
    """Importance-weighted farthest-point sampling to preserve recognizable 3DGS silhouette & colors."""
    pts = np.array([[s["x"], s["y"], s["z"]] for s in splats], dtype=np.float32)
    rads = np.array([s["rad"] for s in splats], dtype=np.float32)
    ops = np.array([s["op"] for s in splats], dtype=np.float32)
    weights = np.maximum(1.0, rads * ops)

    # Start with highest-importance splat
    chosen = [int(np.argmax(weights))]
    min_d2 = np.full(len(splats), np.inf, dtype=np.float32)

    for _ in range(1, target_n):
        last = pts[chosen[-1]]
        d2 = np.sum((pts - last) ** 2, axis=1)
        min_d2 = np.minimum(min_d2, d2)
        score = min_d2 * (weights ** 0.35)
        score[chosen] = -1.0
        chosen.append(int(np.argmax(score)))

    out = []
    for idx_i, ci in enumerate(chosen):
        s = splats[ci]
        # Compact miniature pickup with tight, crisp splat radii (r_px = 1..2 -> sharp & fast!)
        out.append(dict(
            x=int(round(s["x"] * scale_xyz)),
            y=int(round(s["y"] * scale_xyz)),
            z=int(round(s["z"] * scale_xyz)),
            rad=max(260, min(680, int(round(s["rad"] * scale_rad)))),
            rgb=s["rgb"],
            op=64,  # full opacity so miniature relics read solidly, not ghostly!
            idx=idx_i,
        ))
    return out


def gen_core_ball_rgb(n: int = CORE_N, radius: float = 1650.0) -> list[dict]:
    """Generate colorful patterned Fibonacci Katamari core sphere with crisp r=2..3 splats."""
    ga = math.pi * (3.0 - math.sqrt(5.0))
    out = []
    for i in range(n):
        t = (i + 0.5) / n
        y_u = 1.0 - 2.0 * t
        rr = math.sqrt(max(0.0, 1.0 - y_u * y_u))
        th = ga * i
        x_u, z_u = math.cos(th) * rr, math.sin(th) * rr

        if abs(y_u) > 0.70:
            base = (244, 204, 68)   # Katamari gold poles
        elif ((int((th / (2 * math.pi)) * 6) + (1 if y_u > 0 else 0)) % 3) == 0:
            base = (56, 178, 184)   # teal stripes
        else:
            base = (76, 186, 98)    # Katamari green body

        dot = (-0.35 * x_u + 0.70 * y_u - 0.60 * z_u) * 0.5 + 0.5
        s = 0.55 + dot * 0.60
        rgb = tuple(min(255, int(c * s)) for c in base)
        out.append(dict(
            x=int(round(x_u * radius)),
            y=int(round(y_u * radius)),
            z=int(round(z_u * radius)),
            rad=720,
            rgb=rgb,
            op=64,
            idx=i,
        ))
    return out


def build_shared_cgram_and_quantize(
    core: list[dict], pickups: list[list[dict]]
) -> tuple[list[int], list[dict], list[list[dict]]]:
    """Build 256-entry CGRAM: BG2 (0..15), shared median-cut 3DGS (16..127), OAM (128..159)."""
    cgram = [0] * 256

    # --- CGRAM 0..15: BG2 4bpp calm dark walnut/slate floor so 3DGS objects POP crisply! ---
    bg2_rgb = [
        (20, 18, 26), (62, 52, 46), (52, 44, 40), (38, 32, 30),
        (74, 62, 54), (68, 48, 56), (48, 54, 66), (40, 62, 68),
        (82, 70, 52), (248, 248, 248), (24, 20, 28), (104, 168, 96),
        (84, 136, 212), (236, 124, 88), (164, 148, 196), (244, 216, 84),
    ]
    for i, rgb in enumerate(bg2_rgb):
        cgram[i] = rgb888_to_bgr555(*rgb)

    # --- CGRAM 16..31: 15-color shared 4bpp 3DGS palette (BG1 Palette 1, idx 1..15) ---
    # Weight each of the 4 pickups + core ball equally so every relic keeps its iconic hues!
    pal_samples = [s["rgb"] for s in core]
    for p in pickups:
        pal_samples.extend(s["rgb"] for s in p)
        pal_samples.extend(s["rgb"] for s in p)  # 2x weight per 96-splat pickup == 192 core
    rgbs = np.array(pal_samples, dtype=np.uint8)
    img = Image.fromarray(rgbs.reshape(1, -1, 3), mode="RGB")
    qimg = img.quantize(colors=15, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal_flat = qimg.getpalette()[: 15 * 3]
    pal_rgb = np.array(pal_flat, dtype=np.uint8).reshape(15, 3)
    cgram[16] = 0
    for i in range(15):
        cgram[17 + i] = rgb888_to_bgr555(int(pal_rgb[i, 0]), int(pal_rgb[i, 1]), int(pal_rgb[i, 2]))

    # Map every splat to its nearest 4bpp color index in 1..15
    pal_f = pal_rgb.astype(np.int32)
    def remap_list(lst: list[dict]) -> list[dict]:
        out = []
        for s in lst:
            c = np.array(s["rgb"], dtype=np.int32)
            best = int(np.argmin(np.sum((pal_f - c) ** 2, axis=1)))
            ns = dict(s)
            ns["col"] = 1 + best
            out.append(ns)
        return out

    core_q = remap_list(core)
    pickups_q = [remap_list(p) for p in pickups]

    # --- CGRAM 128..143: OAM Pal 0 (Pusher + Shadow + Sparkle + HUD digits) ---
    oam0 = [
        (0, 0, 0), (24, 20, 28), (92, 196, 84), (148, 232, 112),
        (244, 214, 72), (228, 64, 56), (124, 72, 184), (248, 248, 248),
        (184, 184, 196), (112, 112, 128), (244, 168, 64), (80, 184, 232),
        (240, 224, 188), (188, 164, 124), (252, 236, 128), (48, 44, 56),
    ]
    for i, rgb in enumerate(oam0):
        cgram[128 + i] = rgb888_to_bgr555(*rgb)

    return cgram, core_q, pickups_q


def pack_splat_list(lst: list[dict]) -> bytes:
    buf = bytearray()
    for i, s in enumerate(lst):
        x = max(-16000, min(16000, int(s["x"])))
        y = max(-16000, min(16000, int(s["y"])))
        z = max(-16000, min(16000, int(s["z"])))
        rad = max(240, min(4000, int(s["rad"])))
        col_op = (max(1, min(64, int(s["op"]))) << 8) | (int(s["col"]) & 0xFF)
        buf += struct.pack("<hhhHHH", x, y, z, rad, col_op, i & 0xFFFF)
    return bytes(buf)


def encode_4bpp_tile(pixels_8x8: list[list[int]]) -> bytes:
    bp01 = bytearray(16)
    bp23 = bytearray(16)
    for y in range(8):
        p0 = p1 = p2 = p3 = 0
        for x in range(8):
            c = pixels_8x8[y][x] & 0x0F
            bit = 7 - x
            if c & 1: p0 |= 1 << bit
            if c & 2: p1 |= 1 << bit
            if c & 4: p2 |= 1 << bit
            if c & 8: p3 |= 1 << bit
        bp01[y * 2] = p0
        bp01[y * 2 + 1] = p1
        bp23[y * 2] = p2
        bp23[y * 2 + 1] = p3
    return bytes(bp01 + bp23)


def gen_bg2_floor_tiles() -> bytes:
    tiles = bytearray()
    t0 = [[1] * 8 for _ in range(8)]
    for x in range(8):
        t0[0][x] = 3
        t0[4][x] = 2
    t0[2][2] = t0[2][3] = 4
    t0[6][5] = t0[6][6] = 2
    tiles += encode_4bpp_tile(t0)

    t1 = [[2] * 8 for _ in range(8)]
    for x in range(8):
        t1[0][x] = 3
        t1[5][x] = 1
    t1[3][1] = t1[3][2] = 3
    t1[7][4] = t1[7][5] = 4
    tiles += encode_4bpp_tile(t1)

    t2 = [row[:] for row in t0]
    for y in range(8):
        t2[y][0] = 3
    tiles += encode_4bpp_tile(t2)

    t3 = [[6] * 8 for _ in range(8)]
    for y in range(8):
        for x in range(8):
            d = abs(x - 3.5) + abs(y - 3.5)
            if d < 1.5: t3[y][x] = 8
            elif d < 3.0: t3[y][x] = 5
            elif x == 0 or y == 0 or x == 7 or y == 7: t3[y][x] = 7
    tiles += encode_4bpp_tile(t3)

    while len(tiles) < 16 * 32:
        tiles += encode_4bpp_tile(t0)
    return bytes(tiles)


def sprite_16x16_to_4bpp_row(grid: list[str], cmap: dict[str, int]) -> list[bytes]:
    out = []
    for ty in (0, 8):
        for tx in (0, 8):
            sub = [[cmap[grid[ty + y][tx + x]] for x in range(8)] for y in range(8)]
            out.append(encode_4bpp_tile(sub))
    return out


def gen_oam_tiles() -> bytes:
    """Only Pusher ($08), Shadow ($0A), Sparkle ($0C), and 8x8 HUD digits ($20..$2F).
    Zero 2D pickup sprites — ALL pickups are rendered in 3DGS!
    """
    spr_pusher = [
        ".......151......", ".......141......", "...1111111111...", "..132222222241..",
        "..132222222241..", "..122222222241..", "...1111111111...", "....13222221....",
        "...1322222221...", "...1122222211...", ".....122221.....", ".....166661.....",
        ".....161161.....", "....16611661....", "....111..111....", "................",
    ]
    spr_shadow = [
        "................", "................", "................", "....1.1.1.1.....",
        "..1.1.1.1.1.1...", ".1.111111111.1..", "1.11111111111.1.", "111111111111111.",
        "1.11111111111.1.", ".1.111111111.1..", "..1.1.1.1.1.1...", "....1.1.1.1.....",
        "................", "................", "................", "................",
    ]
    spr_spark = [
        ".......7........", ".......E........", "..E....7....E...", "...E...E...E....",
        "....E..7..E.....", ".....77777......", "....7777777.....", "7E7E7777777E7E7.",
        "....7777777.....", ".....77777......", "....E..7..E.....", "...E...E...E....",
        "..E....7....E...", ".......E........", ".......7........", "................",
    ]
    cmap = {".": 0}
    for d in range(1, 16):
        cmap[f"{d:X}"] = d

    vram_tiles: list[bytes] = [bytes(32)] * 48
    for base, grid in ((8, spr_pusher), (10, spr_shadow), (12, spr_spark)):
        tl, tr, bl, br = sprite_16x16_to_4bpp_row(grid, cmap)
        vram_tiles[base] = tl
        vram_tiles[base + 1] = tr
        vram_tiles[base + 16] = bl
        vram_tiles[base + 17] = br

    glyphs = {
        0: [0x3C,0x66,0x6E,0x76,0x66,0x66,0x3C,0x00],
        1: [0x18,0x38,0x18,0x18,0x18,0x18,0x7E,0x00],
        2: [0x3C,0x66,0x06,0x1C,0x30,0x60,0x7E,0x00],
        3: [0x3C,0x66,0x06,0x1C,0x06,0x66,0x3C,0x00],
        4: [0x0C,0x1C,0x3C,0x6C,0x7E,0x0C,0x0C,0x00],
        5: [0x7E,0x60,0x7C,0x06,0x06,0x66,0x3C,0x00],
        6: [0x3C,0x60,0x7C,0x66,0x66,0x66,0x3C,0x00],
        7: [0x7E,0x66,0x0C,0x18,0x18,0x18,0x18,0x00],
        8: [0x3C,0x66,0x66,0x3C,0x66,0x66,0x3C,0x00],
        9: [0x3C,0x66,0x66,0x3E,0x06,0x0C,0x38,0x00],
        10:[0x3C,0x66,0x60,0x3C,0x06,0x66,0x3C,0x00], # S
        11:[0x7C,0x66,0x66,0x7C,0x60,0x60,0x60,0x00], # P
        12:[0x3C,0x18,0x18,0x18,0x18,0x18,0x3C,0x00], # I
        13:[0x7E,0x60,0x60,0x78,0x60,0x60,0x60,0x00], # F
        14:[0x02,0x04,0x08,0x10,0x20,0x40,0x00,0x00],
        15:[0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00],
    }
    for gi, rows in glyphs.items():
        px = [[0] * 8 for _ in range(8)]
        for y in range(8):
            for x in range(8):
                if rows[y] & (0x80 >> x):
                    px[y][x] = 7
                elif (y > 0 and (rows[y - 1] & (0x80 >> x))) or (x > 0 and (rows[y] & (0x80 >> (x - 1)))):
                    px[y][x] = 1
        vram_tiles[32 + gi] = encode_4bpp_tile(px)
    return b"".join(vram_tiles)


def gen_pickup_table() -> bytes:
    """24 real 3DGS relics placed around (256, 256):
    Types: 0=Vision Pro, 1=Iced Boba, 2=Mario, 3=Link.
    First 4 are right inside the 160x128 3D viewport at boot so you immediately see 3DGS pickups!
    """
    pts = [
        # Clearly separated around the Katamari ball at boot!
        (312, 252, 1),  # Iced Boba right (+56 px)
        (200, 252, 2),  # Mario left (-56 px)
        (256, 206, 3),  # Link behind/up (-50 px)
        (314, 206, 0),  # Vision Pro up-right
        # Second ring
        (198, 206, 1),  # Iced Boba up-left
        (200, 304, 0),  # Vision Pro down-left
        (312, 304, 2),  # Mario down-right
        (256, 306, 3),  # Link down
        # Mid ring
        (368, 254, 2),
        (364, 194, 1),
        (300, 154, 3),
        (212, 154, 0),
        (148, 194, 2),
        (144, 254, 1),
        (148, 316, 3),
        (212, 356, 0),
        (300, 356, 1),
        (364, 316, 2),
        # Outer ring
        (416, 228, 0),
        (412, 292, 3),
        (98,  228, 1),
        (102, 292, 2),
        (256, 108, 1),
        (256, 404, 2),
    ]
    assert len(pts) == 24
    buf = bytearray()
    for wx, wz, typ in pts:
        buf += struct.pack("<HHHH", wx, wz, typ, 1)
    return bytes(buf)


def main() -> None:
    raw_scenes = load_real_3dgs_scenes(SPLATS_BIN)
    assert len(raw_scenes) == 4
    # Scale each real 3DGS relic to miniature pickup size (~0.48x) with r_px in 2..4!
    pickups_rgb = []
    for name, spls in raw_scenes:
        ds = downsample_fps(spls, PICKUP_N, scale_xyz=0.25, scale_rad=0.28)
        pickups_rgb.append(ds)
        print(f"  Downsampled real 3DGS '{name}': {len(spls)} -> {len(ds)} splats")

    core_rgb = gen_core_ball_rgb(CORE_N, radius=1650.0)
    cgram, core_q, pickups_q = build_shared_cgram_and_quantize(core_rgb, pickups_rgb)

    (OUT / "palette.bin").write_bytes(struct.pack("<256H", *cgram))
    (OUT / "bg2_tiles.bin").write_bytes(gen_bg2_floor_tiles())
    (OUT / "oam_tiles.bin").write_bytes(gen_oam_tiles())
    (OUT / "pickups.bin").write_bytes(gen_pickup_table())

    # Bank $42 linear layout:
    #   $0000: Core ball (192 * 12 = 2,304 B)
    #   $0C00: Type 0 Vision Pro (96 * 12 = 1,152 B)
    #   $1080: Type 1 Iced Boba  (96 * 12 = 1,152 B)
    #   $1500: Type 2 Mario      (96 * 12 = 1,152 B)
    #   $1980: Type 3 Link       (96 * 12 = 1,152 B)
    bank42 = bytearray(0x2000)
    core_b = pack_splat_list(core_q)
    bank42[0x0000 : 0x0000 + len(core_b)] = core_b
    for i, pq in enumerate(pickups_q):
        pb = pack_splat_list(pq)
        off = 0x0C00 + i * (PICKUP_N * 12)
        bank42[off : off + len(pb)] = pb
    (OUT / "splatamari_bank42.bin").write_bytes(bank42)
    print(f"Wrote real-3DGS splatamari_bank42.bin ({len(bank42)} B, 112-color shared Mode 3 palette)")


if __name__ == "__main__":
    main()
