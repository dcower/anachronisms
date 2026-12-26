#!/usr/bin/env python3
"""Generate ABI-compliant stub assets/ML/SPC files in rom/out/stubs/ for immediate
WP3+WP4 bringup and bsnes benchmarking while @chip-ml, @spc-sound, and @splat-assets
produce final masters. Real files in assets/out/, ml/out/, spc/out/ ALWAYS take priority!"""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
from pathlib import Path

ROM_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = ROM_DIR.parent
REPO_ROOT = DEMO_DIR.parents[2]
STUBS = ROM_DIR / "out" / "stubs"


def bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def hex_bgr555(h: str) -> int:
    h = h.lstrip("#")
    return bgr555(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def crc16_ccitt(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def pack_nrm555(nx: float, ny: float, nz: float, face_bit: int = 0) -> int:
    l = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    ix = max(0, min(30, int(round((nx / l) * 15.0)) + 15))
    iy = max(0, min(30, int(round((ny / l) * 15.0)) + 15))
    iz = max(0, min(30, int(round((nz / l) * 15.0)) + 15))
    return (face_bit << 15) | (iz << 10) | (iy << 5) | ix


def encode_4bpp_tile(pixels_8x8: list[list[int]]) -> bytes:
    out = bytearray(32)
    for y in range(8):
        p0 = p1 = p2 = p3 = 0
        for x in range(8):
            c = pixels_8x8[y][x] & 15
            bit = 7 - x
            p0 |= ((c >> 0) & 1) << bit
            p1 |= ((c >> 1) & 1) << bit
            p2 |= ((c >> 2) & 1) << bit
            p3 |= ((c >> 3) & 1) << bit
        out[y * 2 + 0] = p0
        out[y * 2 + 1] = p1
        out[16 + y * 2 + 0] = p2
        out[16 + y * 2 + 1] = p3
    return bytes(out)


def gen_shared_luts() -> None:
    src = REPO_ROOT / "snes" / "gaussian-splats" / "rom" / "out"
    for name in ("luts.bin", "speed_luts.bin", "stamp_luts.bin"):
        shutil.copyfile(src / name, STUBS / name)

    # gbuf_nbin_lut.bin (256 B): exact ASSET_ABI §1.2 16x16 view-normal -> bin (0..15)
    nbin = bytearray(256)
    bin_nrms = []
    for qy in range(16):
        vy = (qy - 7.5) / 7.5
        for qx in range(16):
            vx = (qx - 7.5) / 7.5
            r = math.hypot(vx, vy)
            ang = math.atan2(vy, vx)
            if ang < 0:
                ang += 2.0 * math.pi
            if r < 0.36:
                b = 0
            elif r < 0.74:
                b = 1 + min(5, int(ang / (2.0 * math.pi) * 6.0))
            else:
                b = 7 + min(8, int(ang / (2.0 * math.pi) * 9.0))
            nbin[qy * 16 + qx] = b
    (STUBS / "gbuf_nbin_lut.bin").write_bytes(bytes(nbin))

    # Representative unit normals for bins 0..15
    rep = [(0.0, 0.0, -1.0)]
    for i in range(6):
        a = (i + 0.5) * 2.0 * math.pi / 6.0
        r = 0.55
        rep.append((r * math.cos(a), r * math.sin(a), -math.sqrt(max(0.0, 1.0 - r * r))))
    for i in range(9):
        a = (i + 0.5) * 2.0 * math.pi / 9.0
        r = 0.87
        rep.append((r * math.cos(a), r * math.sin(a), -math.sqrt(max(0.0, 1.0 - r * r))))
    (STUBS / "gbuf_bin_normals.bin").write_bytes(
        b"".join(struct.pack("<bbb", int(x * 127), int(y * 127), int(z * 127)) for x, y, z in rep)
    )

    # shade_lut.bin [32 azimuth][16 bin] & gbuf_spec_bins.bin [32][2] & env_act1/4/5
    shade = bytearray(32 * 16)
    spec_bins = bytearray(32 * 2)
    env_chrome = bytearray(32 * 16 * 2)
    env_gold = bytearray(32 * 16 * 2)

    chrome_stops = [
        (0x1B, 0x21, 0x40), (0x2D, 0x38, 0x66), (0x4A, 0x5A, 0x8C),
        (0x73, 0x85, 0xB3), (0xA3, 0xB3, 0xD6), (0xD2, 0xDC, 0xF0), (0xF4, 0xF8, 0xFF),
    ]
    copper_stops = [
        (0x3A, 0x12, 0x06), (0x7A, 0x2A, 0x0A), (0xC2, 0x47, 0x0F),
        (0xFF, 0x6A, 0x13), (0xFF, 0x9A, 0x3C), (0xFF, 0xC5, 0x6E), (0xFF, 0xE9, 0xB0),
    ]

    def sample_ramp(stops: list[tuple[int, int, int]], t: float) -> int:
        t = max(0.0, min(1.0, t)) * (len(stops) - 1)
        i = min(len(stops) - 2, int(t))
        f = t - i
        r = int(stops[i][0] * (1 - f) + stops[i + 1][0] * f)
        g = int(stops[i][1] * (1 - f) + stops[i + 1][1] * f)
        b = int(stops[i][2] * (1 - f) + stops[i + 1][2] * f)
        return bgr555(r, g, b)

    for a in range(32):
        th = a * 2.0 * math.pi / 32.0
        lx, ly, lz = math.cos(th) * 0.82, 0.57, -math.sin(th) * 0.82
        hx, hy, hz = lx, ly, lz - 1.0
        hl = math.sqrt(hx * hx + hy * hy + hz * hz) or 1.0
        hx, hy, hz = hx / hl, hy / hl, hz / hl
        specs = []
        for b, (nx, ny, nz) in enumerate(rep):
            ndotl = max(0.0, nx * lx + ny * ly + nz * lz)
            ndoth = max(0.0, nx * hx + ny * hy + nz * hz)
            spec = ndoth ** 10
            specs.append((spec, b))
            val = min(1.0, 0.14 + 0.68 * ndotl + 0.45 * spec)
            shade[a * 16 + b] = min(31, int(round(val * 31)))
            # Chrome env-map reflects steel sky (ny>0) & warm copper horizon (ny<0)!
            refl_y = ny * 0.75 + 0.25 * math.sin(th + nx)
            if refl_y >= 0.0:
                c_ch = sample_ramp(chrome_stops, min(1.0, 0.25 + 0.65 * ndotl + 0.5 * spec))
            else:
                c_ch = sample_ramp(copper_stops, min(1.0, 0.25 + 0.55 * (-refl_y) + 0.45 * spec))
            c_gd = sample_ramp(copper_stops, val)
            struct.pack_into("<H", env_chrome, (a * 16 + b) * 2, c_ch)
            struct.pack_into("<H", env_gold, (a * 16 + b) * 2, c_gd)
        specs.sort(reverse=True)
        spec_bins[a * 2 + 0] = specs[0][1]
        spec_bins[a * 2 + 1] = specs[1][1]

    (STUBS / "shade_lut.bin").write_bytes(bytes(shade))
    (STUBS / "gbuf_spec_bins.bin").write_bytes(bytes(spec_bins))
    for sky in ("act1", "act4", "act5"):
        (STUBS / f"env_{sky}.bin").write_bytes(bytes(env_chrome))
        (STUBS / f"env_gold_{sky}.bin").write_bytes(bytes(env_gold))

    # Ramps (10 x 32 u16) + albedo_kind (10 B) + snapshot pals (160 u16)
    ramps = bytearray(10 * 32 * 2)
    for s in range(32):
        t = s / 31.0
        struct.pack_into("<H", ramps, (0 * 32 + s) * 2, sample_ramp(chrome_stops, t))
        struct.pack_into("<H", ramps, (1 * 32 + s) * 2, sample_ramp(copper_stops, t))
        for a in range(2, 10):
            struct.pack_into("<H", ramps, (a * 32 + s) * 2, sample_ramp(chrome_stops if a % 2 == 0 else copper_stops, t))
    for name in ("teapot", "digits"):
        (STUBS / f"{name}_ramps.bin").write_bytes(bytes(ramps))
        (STUBS / f"{name}_albedo_kind.bin").write_bytes(bytes([2, 3, 2, 3, 2, 3, 2, 3, 1, 1]))
        pal = bytearray(160 * 2)
        for alb in range(10):
            for b in range(16):
                c = struct.unpack_from("<H", env_chrome if alb % 2 == 0 else env_gold, (6 * 16 + b) * 2)[0]
                struct.pack_into("<H", pal, (alb * 16 + b) * 2, c)
        (STUBS / f"{name}_pal.bin").write_bytes(bytes(pal))

    # Ramp palettes for bunny (32..111), dragon1024 (32..191), morph (bunny+dragon), family
    pal_b = bytearray(160 * 2)
    pal_d = bytearray(160 * 2)
    for g in range(10):
        for l in range(16):
            t = l / 15.0
            cb = sample_ramp(chrome_stops, 0.1 + 0.9 * t)
            cd = sample_ramp(copper_stops, 0.1 + 0.9 * t)
            struct.pack_into("<H", pal_b, (g * 16 + l) * 2, cb)
            struct.pack_into("<H", pal_d, (g * 16 + l) * 2, cd)
    (STUBS / "bunny_pal.bin").write_bytes(bytes(pal_b))
    (STUBS / "dragon1024_pal.bin").write_bytes(bytes(pal_d))
    (STUBS / "morph_pal.bin").write_bytes(bytes(pal_b[: 80 * 2]) + bytes(pal_d[: 80 * 2]))
    (STUBS / "family_pal.bin").write_bytes(bytes(pal_b[: 100 * 2]) + bytes(pal_d[: 60 * 2]))

    # Fission tables
    fis_rad = [2200, 1900, 1600, 1350, 1150, 960, 800, 680, 580, 490, 0]
    fis_q88 = [min(2048, int(round(256.0 * math.sqrt(1024.0 / (1 << k))))) for k in range(11)]
    (STUBS / "fission_radius.bin").write_bytes(struct.pack("<11H", *fis_rad))
    (STUBS / "fission_infl_q88.bin").write_bytes(struct.pack("<11H", *fis_q88))

    # Sine256, Mint ramp (64), Sky gradients (192), Copper bars (3x12), Logo copper (64x4), Scroller grad (32x7), Trench
    (STUBS / "sine256.bin").write_bytes(
        struct.pack("<256b", *[int(round(127.0 * math.sin(i * 2.0 * math.pi / 256.0))) for i in range(256)])
    )
    mint_stops = [(0x06, 0x07, 0x0F), (0x0B, 0x3B, 0x33), (0x13, 0x8A, 0x6E), (0x2F, 0xD6, 0xA3), (0x8C, 0xFF, 0xD9)]
    (STUBS / "hdma_mint_ramp.bin").write_bytes(
        struct.pack("<64H", *[sample_ramp(mint_stops, i / 63.0) for i in range(64)])
    )
    sky1 = []
    for y in range(192):
        t = y / 191.0
        if t < 0.65:
            u = t / 0.65
            sky1.append(bgr555(int(6 + 14 * u), int(7 + 18 * u), int(15 + 36 * u)))
        else:
            u = (t - 0.65) / 0.35
            sky1.append(sample_ramp([(0x10, 0x15, 0x2E), (0x7A, 0x2A, 0x0A), (0xFF, 0x6A, 0x13)], u))
    for sname in ("hdma_sky_act1.bin", "hdma_sky_act2.bin", "hdma_sky_act5.bin"):
        (STUBS / sname).write_bytes(struct.pack("<192H", *sky1))

    cop_bars = []
    for stops in (copper_stops, [(0x3A, 0x12, 0x06), (0xFF, 0x9A, 0x3C), (0xFF, 0xE9, 0xB0)], chrome_stops):
        for i in range(12):
            v = math.sin((i + 0.5) * math.pi / 12.0)
            cop_bars.append(sample_ramp(stops, v))
    (STUBS / "hdma_copper_bars.bin").write_bytes(struct.pack("<36H", *cop_bars))

    logo_cop = []
    for i in range(64):
        v = 0.5 + 0.5 * math.sin(i * 2.0 * math.pi / 64.0)
        for k in range(4):
            logo_cop.append(sample_ramp(copper_stops, min(1.0, v * 0.6 + k * 0.18)))
    (STUBS / "hdma_logo_copper.bin").write_bytes(struct.pack("<256H", *logo_cop))

    scr_grad = []
    for i in range(32):
        v = i / 31.0
        for k in range(7):
            scr_grad.append(sample_ramp(copper_stops, min(1.0, 0.2 + 0.5 * v + k * 0.08)))
    (STUBS / "hdma_scroller_grad.bin").write_bytes(struct.pack("<224H", *scr_grad))

    trench_vofs = []
    for ph in range(8):
        for i in range(68):
            z = 68.0 / (i + 6.0)
            v = int(z * 18.0 + ph * 8.0) & 63
            trench_vofs.append(144 + v - (140 + i))
    (STUBS / "hdma_trench_vofs.bin").write_bytes(struct.pack(f"<{8*68}H", *[x & 0xFFFF for x in trench_vofs]))
    (STUBS / "trench_skew_q88.bin").write_bytes(struct.pack("<68h", *[int(256.0 * (i + 1) / 34.0) for i in range(68)]))
    (STUBS / "laser_rgb.bin").write_bytes(struct.pack("<3H", hex_bgr555("#FFC56E"), 0x7FFF, hex_bgr555("#FFC56E")))

    # BG1 Window Map (2 KB: 160x128 @ col 6..25, row 6..21 -> tile 1023 = transparent blank!)
    wmap = [0x03FF] * 1024
    for r in range(16):
        for c in range(20):
            wmap[(r + 6) * 32 + (c + 6)] = (c * 16 + r) | 0x2000  # prio 1
    (STUBS / "bg1_window_map.bin").write_bytes(struct.pack("<1024H", *wmap))

    # BG1 Kaleidoscope Map (2 KB: 4-way H/V mirror of 128x96 quadrant at rows 2..25; row 31 = 0!)
    kmap = [0x03FF] * 1024
    for r in range(12):
        for c in range(16):
            tile = (c * 16 + r) | 0x2000
            kmap[(2 + r) * 32 + c] = tile                       # TL normal
            kmap[(2 + r) * 32 + (31 - c)] = tile | 0x4000       # TR H-flip
            kmap[(25 - r) * 32 + c] = tile | 0x8000             # BL V-flip
            kmap[(25 - r) * 32 + (31 - c)] = tile | 0xC000      # BR HV-flip
    for c in range(32):
        kmap[31 * 32 + c] = 0x0000  # Row 31 guaranteed 0 -> backs T=1023 blank tile in FB B!
    (STUBS / "kaleido_map.bin").write_bytes(struct.pack("<1024H", *kmap))


def gen_stub_splats() -> None:
    """Create procedural Fibonacci-sphere/torus/digits placeholder clouds (12 B/splat)."""
    def write_cloud(path: Path, pts: list[tuple[int, int, int, int, int, int, int]]) -> None:
        buf = bytearray()
        for x, y, z, rad, col, op, nrm in pts:
            assert 32 <= col <= 191
            buf.extend(struct.pack("<hhhHBBH", x, y, z, rad, col, op, nrm))
        path.write_bytes(bytes(buf))

    ga = math.pi * (3.0 - math.sqrt(5.0))

    # Teapot stub (1024, GBUF: col=32 chrome body, col=48 copper lid knob/spout)
    tp = []
    for i in range(1024):
        y = 1.0 - (i / 1023.0) * 2.0
        r = math.sqrt(max(0.0, 1.0 - y * y))
        th = ga * i
        x, z = math.cos(th) * r * 0.72, math.sin(th) * r * 0.72
        yy = y * 0.55
        col = 48 if (y > 0.78 or x > 0.58) else 32
        tp.append((int(x * 13000), int(yy * 13000), int(z * 13000), 760, col, 64, pack_nrm555(x, yy, z)))
    write_cloud(STUBS / "teapot_1024.bin", tp)

    # Bunny stub (768, RAMP 32..111)
    bn = []
    for i in range(768):
        y = 1.0 - (i / 767.0) * 2.0
        r = math.sqrt(max(0.0, 1.0 - y * y))
        th = ga * i
        x, z = math.cos(th) * r * 0.62, math.sin(th) * r * 0.65
        yy = y * 0.68
        lum = max(0, min(15, int((yy + 0.7) * 10)))
        bn.append((int(x * 13000), int(yy * 13000), int(z * 13000), 820, 32 + (i % 5) * 16 + lum, 64, pack_nrm555(x, yy, z)))
    write_cloud(STUBS / "bunny_768.bin", bn)

    # Dragon 1024 (RAMP 32..191) & Dragon 768 (RAMP 112..191)
    for n, base, groups, fn in ((1024, 32, 10, "dragon_1024.bin"), (768, 112, 5, "dragon_768.bin")):
        dr = []
        for i in range(n):
            u = (i / (n - 1)) * 2.0 * math.pi
            v = ga * i * 3.0
            R, rr = 0.55, 0.24
            x = (R + rr * math.cos(v)) * math.cos(u)
            y = rr * math.sin(v) + 0.15 * math.sin(2 * u)
            z = (R + rr * math.cos(v)) * math.sin(u)
            lum = max(0, min(15, int((y + 0.5) * 15)))
            dr.append((int(x * 13000), int(y * 13000), int(z * 13000), 760, base + (i % groups) * 16 + lum, 64, pack_nrm555(x, y, z)))
        write_cloud(STUBS / fn, dr)

    # Digits 1024 (GBUF + back-face normals: even=1993 -Z chrome, odd=2026 +Z copper)
    dg = []
    for i in range(1024):
        back = i & 1
        k = i >> 1
        gx = ((k % 32) - 15.5) / 16.0 * 0.78
        gy = ((k // 32) - 7.5) / 8.0 * 0.35
        gz = 0.08 if back else -0.08
        col = 48 if back else 32
        nrm = pack_nrm555(0.0, 0.0, 1.0 if back else -1.0, face_bit=back)
        dg.append((int(gx * 13000), int(gy * 13000), int(gz * 13000), 680, col, 64, nrm))
    write_cloud(STUBS / "digits_1024.bin", dg)

    # Family 924 (teapot 300 + bunny 300 + dragon 324 interleaved)
    fm = []
    for i in range(924):
        obj = i % 3
        ang = obj * 2.0 * math.pi / 3.0
        cx, cz = math.cos(ang) * 6500, math.sin(ang) * 6500
        y = 1.0 - ((i // 3) / 307.0) * 2.0
        r = math.sqrt(max(0.0, 1.0 - y * y))
        th = ga * i
        x, z = cx + math.cos(th) * r * 3200, cz + math.sin(th) * r * 3200
        yy = y * 3200
        col = 32 + obj * 50 + (i % 40)
        fm.append((int(x), int(yy), int(z), 520, col, 64, pack_nrm555(x - cx, yy, z - cz)))
    write_cloud(STUBS / "family_924.bin", fm)

    anchors = {
        "teapot_1024": {"spout_tip": [9500, 1800, 0]},
        "bunny_768": {"ear_tip_L": [-2800, 9200, -1200], "ear_tip_R": [2800, 9200, -1200]},
        "family_924": {"centers": {"teapot": [6500, 0, 0], "bunny": [-3250, 0, 5629], "dragon": [-3250, 0, -5629]}, "facing_yaw": {"teapot": 0, "bunny": 85, "dragon": 171}},
        "digits_1024": {"front_yaw": 0, "back_yaw": 128},
    }
    (STUBS / "anchors.json").write_text(json.dumps(anchors, indent=2))


def gen_stub_2d() -> None:
    blank = bytes(32)
    solid = encode_4bpp_tile([[2] * 8 for _ in range(8)])
    stripe = encode_4bpp_tile([[1 + (y & 3) for _ in range(8)] for y in range(8)])

    # Logo tiles (160 tiles) + map (32x5) + pal (16)
    logo_tiles = blank + stripe * 159
    (STUBS / "logo_tiles.bin").write_bytes(logo_tiles)
    lmap = [((1 if (2 <= c <= 29 and 1 <= r <= 3) else 0) | (1 << 10) | 0x2000) for r in range(5) for c in range(32)]
    (STUBS / "logo_map.bin").write_bytes(struct.pack("<160H", *lmap))
    lpal = [
        0, hex_bgr555("#7A2A0A"), hex_bgr555("#C2470F"), hex_bgr555("#FF6A13"), hex_bgr555("#FFC56E"),
        hex_bgr555("#1B2140"), hex_bgr555("#2D3866"), hex_bgr555("#4A5A8C"), hex_bgr555("#7385B3"),
        hex_bgr555("#A3B3D6"), hex_bgr555("#D2DCF0"), hex_bgr555("#F4F8FF"),
        hex_bgr555("#FF6A13"), hex_bgr555("#06070F"), 0x7FFF, hex_bgr555("#10152E"),
    ]
    (STUBS / "logo_pal.bin").write_bytes(struct.pack("<16H", *lpal))

    # BG2 envs: stars, grid, blueprint (char 160..223 = 64 tiles max!)
    star_tile = encode_4bpp_tile([[1 if (x == 3 and y == 3) else 0 for x in range(8)] for y in range(8)])
    grid_tile = encode_4bpp_tile([[3 if (y == 0 or x == 0) else 0 for x in range(8)] for y in range(8)])
    bp_tile = encode_4bpp_tile([[2 if (y == 0 or x == 0) else 0 for x in range(8)] for y in range(8)])
    for name, tile, pal_c in (
        ("stars", star_tile, [0, hex_bgr555("#4A5A8C"), hex_bgr555("#A3B3D6"), 0x7FFF] + [0] * 12),
        ("grid", grid_tile, [0, hex_bgr555("#7A2A0A"), hex_bgr555("#C2470F"), hex_bgr555("#FF9A3C")] + [0] * 12),
        ("blueprint", bp_tile, [0, hex_bgr555("#2D3866"), hex_bgr555("#4A5A8C"), hex_bgr555("#7385B3")] + [0] * 12),
    ):
        (STUBS / f"bg2_{name}.bin").write_bytes(blank + tile * 15)
        bmap = [(161 if ((r + c) % 3 == 0 and (name != "grid" or r >= 17)) else 0) for r in range(32) for c in range(64)]
        (STUBS / f"bg2_{name}_map.bin").write_bytes(struct.pack("<2048H", *bmap))
        (STUBS / f"bg2_{name}_pal.bin").write_bytes(struct.pack("<16H", *pal_c))
    (STUBS / "bg2_blueprint_pal_dim.bin").write_bytes(
        struct.pack("<16H", *([0, hex_bgr555("#10152E"), hex_bgr555("#1B2140"), hex_bgr555("#2D3866")] + [0] * 12))
    )

    # OBJ tiles (odometer 192 tiles, font16 160 tiles, band3 64 tiles) + obj_pal (64 u16)
    (STUBS / "oam_odometer.bin").write_bytes(solid * 192)
    (STUBS / "oam_font16.bin").write_bytes(solid * 160)
    (STUBS / "oam_band3.bin").write_bytes(solid * 64)
    charmap16 = {c: i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 *.-")}
    charmap8 = {c: 200 + i for i, c in enumerate("WRITING BARS0123456789-")}
    (STUBS / "font16_charmap.json").write_text(json.dumps(charmap16))
    (STUBS / "font8_charmap.json").write_text(json.dumps(charmap8))
    opal = []
    # Pal 4 sparks/shadow, Pal 5 odometer, Pal 6 scroller, Pal 7 mint captions
    for ramp in (
        [0, hex_bgr555("#0B3B33"), hex_bgr555("#138A6E"), hex_bgr555("#2FD6A3"), hex_bgr555("#8CFFD9"), 0x7FFF] + [hex_bgr555("#10152E")] * 10,
        [0, hex_bgr555("#1B2140"), hex_bgr555("#4A5A8C"), hex_bgr555("#A3B3D6"), hex_bgr555("#F4F8FF"), hex_bgr555("#2FD6A3")] + [hex_bgr555("#2D3866")] * 10,
        [0, hex_bgr555("#7A2A0A"), hex_bgr555("#C2470F"), hex_bgr555("#FF6A13"), hex_bgr555("#FF9A3C"), hex_bgr555("#FFC56E"), hex_bgr555("#FFE9B0"), 0x7FFF] + [hex_bgr555("#3A1206")] * 8,
        [0, hex_bgr555("#0B3B33"), hex_bgr555("#138A6E"), hex_bgr555("#2FD6A3"), hex_bgr555("#8CFFD9"), 0x7FFF] + [0] * 10,
    ):
        opal.extend(ramp)
    (STUBS / "obj_pal.bin").write_bytes(struct.pack("<64H", *opal))


def gen_stub_ml() -> None:
    """Exact ml/SPEC.md v1.0 chiptune_weights.bin (17,202 B) + vocab_tables.bin (1,024 B) + seed_table.bin (32 B)."""
    buf = bytearray(0x4332)
    # Header (64 B)
    struct.pack_into(
        "<4sBBBBBBBBBBBBHHHHHHHHH", buf, 0,
        b"CHIP", 1, 2, 64, 32, 112, 96, 8, 4, 1, 12, 16, 24,
        0x0100, 0x0200, 0x0300, 0x0700, 0x2300, 0x3CD0, 0, 0x4332, 0,
    )
    # SIGMOID, TANH, EXP_LUTS
    for u in range(256):
        buf[0x0100 + u] = int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0))))
        buf[0x0200 + u] = int(round(127.0 * math.tanh((u - 128) / 32.0))) & 0xFF
    for t_idx, T in enumerate((0.50, 0.72, 0.90, 1.15)):
        for d in range(256):
            buf[0x0300 + t_idx * 256 + d] = 31 if d == 0 else int(round(31.0 * math.exp(-d / (16.0 * T))))
    # Deterministic sparse ternary weights (~40% non-zero for realistic GSU speed benchmark!)
    rng = 0x1993
    def nxt() -> int:
        nonlocal rng
        rng = ((rng >> 1) ^ (0xB400 if (rng & 1) else 0)) & 0xFFFF
        return rng
    for i in range(0x0700, 0x2300):
        buf[i] = ((nxt() % 121) - 60) & 0xFF
    for l in range(2):
        base = 0x2300 + l * 3304
        for rel, wlen, blen in ((0, 1024, 64), (1090, 1024, 64), (2180, 512, 32), (2726, 512, 64)):
            for i in range(wlen):
                byte = 0
                for t in range(4):
                    r = nxt() % 5
                    trit = 1 if r == 0 else (2 if r == 1 else 0)
                    byte |= trit << (2 * t)
                buf[base + rel + i] = byte
            struct.pack_into("<H", buf, base + rel + wlen + blen, 4096)
    for i in range(1536):
        buf[0x3CD0 + i] = 0x14 if (i & 1) else 0x41
    struct.pack_into("<H", buf, 0x4330, 4096)
    crc = crc16_ccitt(bytes(buf))
    struct.pack_into("<H", buf, 0x1C, crc)
    (STUBS / "chiptune_weights.bin").write_bytes(bytes(buf))

    # vocab_tables.bin (1,024 B)
    vt = bytearray(1024)
    chords = [
        (57, 0x37, 45), (53, 0x47, 41), (60, 0x47, 36), (55, 0x47, 43),
        (50, 0x37, 38), (52, 0x37, 40), (52, 0x47, 40), (52, 0x57, 40),
        (57, 0x0C, 45), (55, 0x0C, 43), (57, 0x57, 45), (60, 0x0C, 36),
    ]
    for i, c in enumerate(chords):
        vt[i * 3 : i * 3 + 3] = bytes(c)
    pitches = [1, 60, 62, 64, 65, 66, 67, 68, 69, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 83, 84, 86, 88]
    vt[0x24:0x3C] = bytes(pitches)
    dur_fx = [
        (1, 0), (2, 0), (3, 0), (4, 0), (6, 0), (8, 0), (2, 0xE5), (1, 0xE3),
        (3, 0x44), (4, 0x45), (6, 0x46), (8, 0x46), (2, 0x36), (4, 0x34), (6, 0x33), (2, 0x93),
    ]
    for i, (d, fx) in enumerate(dur_fx):
        vt[0x3C + i * 2 : 0x3C + i * 2 + 2] = bytes([d, fx])
    blip = [69, 71, 72, 74, 76, 77, 79, 81, 83, 84, 86, 88, 76, 79, 81, 84]
    vt[0x5C:0x6C] = bytes(blip)
    # Bass words (16 x 4)
    for w in range(16):
        vt[0x80 + w * 4 : 0x80 + w * 4 + 4] = bytes([2, 14 | 0x80, 2, 14])
    # Drum words (24 x 4)
    for w in range(16):
        vt[0xC0 + w * 4 : 0xC0 + w * 4 + 4] = bytes([0x05, 0x04, 0x06, 0x04])
    for w in range(8):
        vt[0x100 + w * 4 : 0x100 + w * 4 + 4] = bytes([0x02, 0x22, 0x42, 0x82])
    crc_vt = crc16_ccitt(bytes(vt[:0x3FE]))
    struct.pack_into("<H", vt, 0x3FE, crc_vt)
    (STUBS / "vocab_tables.bin").write_bytes(bytes(vt))
    (STUBS / "seed_table.bin").write_bytes(struct.pack("<16H", *[0x1993 + i * 17 for i in range(16)]))


def gen_stub_spc() -> None:
    stub_asm = ROM_DIR / "tools" / "stub_spc.asm"
    spc_bin = STUBS / "spc_driver.bin"
    subprocess.run(["asar", str(stub_asm), str(spc_bin)], check=True)
    # Tiny 30-byte placeholder soundfont pack & 306-byte order table (multiples of 3)
    (STUBS / "spc_soundfont_pack.bin").write_bytes(bytes(30))
    (STUBS / "spc_order_default.bin").write_bytes(bytes(306))


def main() -> None:
    STUBS.mkdir(parents=True, exist_ok=True)
    gen_shared_luts()
    gen_stub_splats()
    gen_stub_2d()
    gen_stub_ml()
    gen_stub_spc()
    print(f"Generated all ABI-compliant stubs in {STUBS}")


if __name__ == "__main__":
    main()
