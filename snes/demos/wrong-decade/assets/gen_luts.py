"""Palettes, Trick-B shader tables, HDMA line tables, kaleidoscope maps, fission tables.

Outputs (assets/out/): master_palette.json, gbuf_nbin_lut.bin, gbuf_bin_normals.bin, shade_lut.bin,
gbuf_spec_bins.bin, env_{act1,act4,act5}.bin, env_gold_{act1,act4,act5}.bin,
{teapot,digits}_{pal,ramps,albedo_kind}.bin, hdma_sky_act{1,2,5}.bin, hdma_mint_ramp.bin,
hdma_copper_bars.bin, sine256.bin, laser_rgb.bin, kaleido_map.bin, bg1_window_map.bin,
fission_radius.bin, fission_infl_q88.bin, prefix_infl_q88.json
"""
from __future__ import annotations

import argparse
import json
import math
import struct

import numpy as np

from common import (BIN_N, CHROME, COPPER, INK, MINT, NBIN_LUT, OUT, RAW, env_table, hex_rgb,
                    knn_spacing, lerp_stops, pack_pal, ramp, rgb555, shade_lut, spec_bins,
                    unpack_splats)

SNAP_AZ = 6


def u16(vals) -> bytes:
    return b"".join(struct.pack("<H", int(v) & 0xFFFF) for v in vals)


def i16(vals) -> bytes:
    return b"".join(struct.pack("<h", int(v)) for v in vals)


def ramp555(stops, n=32):
    return [rgb555(*c) for c in ramp(stops, n)]


CHROME_RAMP = ["#06070F"] + CHROME            # 8 stops dark->light
COPPER_RAMP = ["#06070F"] + COPPER
GOLD_RAMP = ["#06070F", "#3A1206", "#7A2A0A", "#C2470F", "#FF9A3C", "#FFC56E", "#FFE9B0", "#FFFFFF"]


def gbuf_scene(name: str, kinds: list[int], ramps: list[list[str]], env_s, env_g, shade):
    """kinds: per-albedo 0 unused /1 ramp /2 chrome /3 gold chrome."""
    kinds = kinds + [0] * (10 - len(kinds))
    rampt = []
    for a in range(10):
        st = ramps[a] if a < len(ramps) else CHROME_RAMP
        rampt.append(ramp555(st, 32))
    pal = []
    for a in range(10):
        k = kinds[a]
        for b in range(16):
            if k == 2:
                pal.append(int(env_s[SNAP_AZ][b]))
            elif k == 3:
                pal.append(int(env_g[SNAP_AZ][b]))
            else:
                pal.append(rampt[a][int(shade[SNAP_AZ][b])])
    (OUT / f"{name}_pal.bin").write_bytes(pack_pal(pal))
    (OUT / f"{name}_ramps.bin").write_bytes(b"".join(u16(r) for r in rampt))
    (OUT / f"{name}_albedo_kind.bin").write_bytes(bytes(kinds))
    return pal


def sky_lines(stops):
    """192 visible lines (y=16..207); stops [(y, hex)]."""
    ys = np.arange(16, 208)
    cols = lerp_stops([(y, hex_rgb(h)) for y, h in stops], ys.astype(float))
    return [rgb555(*c) for c in cols]


def kaleido_map(fb_rows: int = 16) -> bytes:
    """32x32 BG1 map: rows 2..25 show 4-way mirror of 16x12 quadrant tiles (col-major FB)."""
    m = [0] * (32 * 32)
    for r in range(24):
        for c in range(32):
            sc, sr = c, r
            h = v = 0
            if sc >= 16:
                sc, h = 31 - sc, 1
            if sr >= 12:
                sr, v = 23 - sr, 1
            tile = sc * fb_rows + sr
            m[(r + 2) * 32 + c] = tile | (h << 14) | (v << 15)
    return u16(m)


def window_map(fb_rows: int = 16) -> bytes:
    m = [0] * (32 * 32)
    blank = 20 * fb_rows      # first tile after the 160x128 FB (engine keeps it zero) - 320
    for i in range(32 * 32):
        m[i] = blank
    for r in range(16):
        for c in range(20):
            m[(r + 6) * 32 + (c + 6)] = c * fb_rows + r
    return u16(m)


def fission_tables():
    s = unpack_splats((OUT / "teapot_1024.bin").read_bytes())
    pos = np.stack([s["x"], s["y"], s["z"]], 1) / 16384.0
    rads, infl = [], []
    for k in range(11):
        n = 1 << k
        if k == 10:
            rads.append(0)
        elif n == 1:
            rads.append(int(round(0.62 * 8192)))      # one big soft blob (~32 px)
        else:
            sp = knn_spacing(pos[:n], k=min(3, n - 1)).mean()
            rads.append(int(min(2400, round(sp * 1.7 * 8192))))
        infl.append(int(round(256 * math.sqrt(1024 / n))))
    (OUT / "fission_radius.bin").write_bytes(u16(rads))
    (OUT / "fission_infl_q88.bin").write_bytes(u16(infl))
    pre = {str(n): int(round(256 * math.sqrt(1024 / n))) for n in range(128, 1025, 128)}
    pre.update({f"768_of_768": 256, "300": int(round(256 * math.sqrt(1024 / 300)))})
    (OUT / "prefix_infl_q88.json").write_text(json.dumps(pre, indent=1))
    return rads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fb-rows", type=int, default=16)
    args = ap.parse_args()

    # master palette
    mp = {}
    for nm, lst in (("ink", INK), ("chrome", CHROME), ("copper", COPPER), ("mint", MINT),
                    ("flash", ["#FFFFFF"])):
        mp[nm] = [{"hex": h, "bgr555": f"0x{rgb555(*hex_rgb(h)):04X}"} for h in lst]
    (OUT / "master_palette.json").write_text(json.dumps(mp, indent=1))

    # G-buffer tables
    (OUT / "gbuf_nbin_lut.bin").write_bytes(NBIN_LUT)
    (OUT / "gbuf_bin_normals.bin").write_bytes(
        bytes((int(round(v * 127)) & 0xFF) for v in BIN_N.ravel()))
    sh = shade_lut()
    (OUT / "shade_lut.bin").write_bytes(bytes(int(v) for v in sh.ravel()))
    (OUT / "gbuf_spec_bins.bin").write_bytes(bytes(int(v) for v in spec_bins().ravel()))
    envs = {}
    for sky in ("act1", "act4", "act5"):
        es = env_table(sky, "steel")
        eg = env_table(sky, "gold")
        envs[sky] = (es, eg)
        (OUT / f"env_{sky}.bin").write_bytes(u16(es.ravel()))
        (OUT / f"env_gold_{sky}.bin").write_bytes(u16(eg.ravel()))

    es, eg = envs["act1"]
    # Keep legacy teapot_ramps.bin / teapot_albedo_kind.bin for any static table readers,
    # WITHOUT overwriting gen_teapot.py's v12.6 144-color teapot_pal.bin / teapot_cel2d_pal.bin / teapot_flat2d_pal.bin!
    rampt = [ramp555(COPPER_RAMP if a == 1 else CHROME_RAMP, 32) for a in range(10)]
    kinds = ([2, 3] + [0] * 10)[:10]
    (OUT / "teapot_ramps.bin").write_bytes(b"".join(u16(r) for r in rampt))
    (OUT / "teapot_albedo_kind.bin").write_bytes(bytes(kinds))

    es4, eg4 = envs["act4"]
    gbuf_scene("digits", [2, 3, 2, 3], [CHROME_RAMP, GOLD_RAMP, CHROME_RAMP, GOLD_RAMP], es4, eg4, sh)

    # HDMA line tables (backdrop CGRAM 0, y = 16..207)
    # Act I: Warm Copper & Chrome
    act1 = sky_lines([(16, "#06070F"), (60, "#10152E"), (120, "#3A1206"), (160, "#7A2A0A"),
                      (175, "#C2470F"), (178, "#FF9A3C"), (182, "#7A2A0A"), (207, "#10152E")])
    # Act II: Electric 90s Arcade Pop — sapphire-blue (#0A1658) -> electric-turquoise (#1CC8E8) horizon
    act2 = sky_lines([(16, "#060B28"), (52, "#0A1658"), (96, "#103488"), (126, "#1478B8"),
                      (137, "#1CC8E8"), (140, "#8CF4FF"), (143, "#0E4878"), (152, "#081844"),
                      (207, "#06070F")])
    # Act V: Golden-Hour Triumph
    act5 = sky_lines([(16, "#06070F"), (48, "#10152E"), (116, "#2D3866"), (154, "#7A2A0A"),
                      (173, "#FF6A13"), (177, "#FFC56E"), (182, "#7A2A0A"), (207, "#10152E")])
    for nm, t in (("act1", act1), ("act2", act2), ("act5", act5)):
        assert len(t) == 192
        (OUT / f"hdma_sky_{nm}.bin").write_bytes(u16(t))
    mint = [rgb555(*c) for c in lerp_stops(
        [(0, hex_rgb("#06070F")), (16, hex_rgb("#0B3B33")), (36, hex_rgb("#138A6E")),
         (52, hex_rgb("#2FD6A3")), (63, hex_rgb("#8CFFD9"))], np.arange(64).astype(float))]
    (OUT / "hdma_mint_ramp.bin").write_bytes(u16(mint))

    # Act IV: Vivid Amiga/SNES Rainbow Raster Bars!
    # hdma_copper_bars.bin (72 B = 3 x 12 x u16) drop-in for wram_engine.asm (samples indices 1,4,7,10)
    # hdma_rainbow_bars.bin (144 B = 6 x 12 x u16) full 6-color rainbow (crimson/amber/gold/emerald/cyan/violet)
    def make_bar_profiles(pal_list):
        out = []
        for stops in pal_list:
            r64 = ramp(stops, 64)
            for i in range(12):
                t = 1.0 - abs((i - 5.5) / 5.5)
                out.append(rgb555(*r64[int(round((t ** 0.65) * 63))]))
        return out

    # Rich saturated rainbow raster bars (~75-82% peak lum so foreground 1993 <-> 2026 always owns the screen!)
    bars3 = make_bar_profiles([
        ["#3A0614", "#A81238", "#E03828", "#E89830", "#F0D098"],   # 0: rich crimson -> amber -> warm gold
        ["#062E28", "#0A9068", "#14B8C8", "#68D8E0", "#B8F0F4"],   # 1: rich emerald -> electric cyan
        ["#1C0848", "#581EB8", "#A838C8", "#D880E0", "#ECC0F4"],   # 2: rich royal violet -> orchid
    ])
    (OUT / "hdma_copper_bars.bin").write_bytes(u16(bars3))
    bars6 = make_bar_profiles([
        ["#3A0610", "#A81030", "#E02848", "#E87888", "#F0B8C0"],   # 0: crimson
        ["#3A1404", "#A83C08", "#E06818", "#E8A448", "#F0D498"],   # 1: amber
        ["#3A2604", "#A87408", "#E0B41C", "#ECD464", "#F4E8A8"],   # 2: gold
        ["#042E1A", "#0A8C48", "#18C46C", "#6CE09C", "#B4F0CC"],   # 3: emerald
        ["#04203C", "#0A70A8", "#18BCE0", "#70DCF0", "#B8ECF8"],   # 4: cyan
        ["#1C0848", "#5C1CB8", "#9C3CE0", "#CE84EC", "#E6C0F4"],   # 5: violet
    ])
    (OUT / "hdma_rainbow_bars.bin").write_bytes(u16(bars6))

    # Act IV Silky Cyclic Laser-Crystal Palette (160 BGR555 for CGRAM 32..191):
    # Smooth luminous curve gradient for 3D Hyperspace Warp Tunnel (b24-25) & Lissajous Ribbon Kaleidoscope (b26-27)!
    # Zero muddy jumps: deep sapphire -> electric cyan -> crystal white -> molten gold -> orchid violet -> sapphire!
    prism_stops = [
        "#103088", "#1868D8", "#20B8FF", "#70F0FF", "#E8FFFF", "#FFFFFF",
        "#FFF0A8", "#FFC048", "#FF7830", "#E83898", "#A838F0", "#5848E8",
        "#1868D8", "#103088",
    ]
    kpal = [rgb555(*c) for c in ramp(prism_stops, 160)]
    (OUT / "kaleido_pal.bin").write_bytes(pack_pal(kpal))

    (OUT / "sine256.bin").write_bytes(
        bytes((int(round(127 * math.sin(i * 2 * math.pi / 256))) & 0xFF) for i in range(256)))
    # Act III Cold Clinical Danger: blazing white-core + crimson-red halo scanline!
    (OUT / "laser_rgb.bin").write_bytes(u16([rgb555(*hex_rgb("#FF2038")), rgb555(255, 255, 255),
                                             rgb555(*hex_rgb("#FF2038"))]))
    (OUT / "kaleido_map.bin").write_bytes(kaleido_map(args.fb_rows))
    (OUT / "bg1_window_map.bin").write_bytes(window_map(args.fb_rows))
    if (OUT / "teapot_1024.bin").exists():
        print("fission radius q13:", fission_tables())
    print("LUTs written")


if __name__ == "__main__":
    main()
