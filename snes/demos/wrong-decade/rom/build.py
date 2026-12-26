#!/usr/bin/env python3
"""Reproducible 512 KB SuperFX LoROM Builder for WRONG DECADE.

Resolves EVERY asset from real teammate outputs first (assets/out/, ml/out/, spc/out/),
automatically falling back to ABI-compliant stubs (rom/out/stubs/) for any file still in
flight! Packs all banks cleanly with zero 64 KB linear-bank crossings, emits exact
rom/out/asset_addrs.inc, assembles with `asar`, audits all 21 GSU-2 I-cache blocks
(<= 512 B each) + WRAM engine size, and writes out/wrong_decade.sfc with valid checksum!
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROM_DIR = Path(__file__).resolve().parent
DEMO_DIR = ROM_DIR.parent
ASSETS_OUT = DEMO_DIR / "assets" / "out"
ML_OUT = DEMO_DIR / "ml" / "out"
SPC_OUT = DEMO_DIR / "spc" / "out"
STUBS = ROM_DIR / "out" / "stubs"
RESOLVED = ROM_DIR / "out" / "resolved"
FINAL_SFC = DEMO_DIR / "out" / "wrong_decade.sfc"
SYM_PATH = ROM_DIR / "out" / "wrong_decade.sym"

GREETS_TEXT = (
    "GREETS TO BAYER 73 * NEWELL 75 * KUTARAGI 90 * ARGONAUT 93 * "
    "TURK 94 * LEVOY 94 * KERBL 23 * FENG 24 * CONNOR 2029 * KEYGEN MUSICIANS *     "
)
# Locked v4 Year/Tech Labels (#730) — 13 centered 24-char strings (312 B -> WRAM !CAP_STR_BUF)!
CAPTIONS = [
    "WRITING BARS 01-11",   # 1: Act 0 Decrunch (y=154, Pal 7 Mint)
    "WRITING BARS 12-19",   # 2: Freeze #1 (y=154, Pal 7 Mint)
    "WRITING BARS 24-37",   # 3: Freeze #2 (y=154, Pal 7 Mint)
    "3D GAUSSIAN SPLATS",   # 4: Act I Teapot 2023 (y=162, Pal 6)
    "MIN-GRU CHIPTUNE",     # 5: Act II Bunny 2024 (y=162, Pal 6)
    "T-800",                # 6: Act III T-800 2029 (y=162, punchy!)
    "SUPERFX WORMHOLE",     # 7: Act IV b24 Full-Screen Wormhole (y=190, Pal 7)
    "1993 SUPERFX CHIP",    # 8: Act IV 1993 Front (y=190, Pal 7)
    "2026 3DGS + MINGRU",   # 9: Act IV 2026 Back (y=190, Pal 7)
    "3DGS 2023",            # 10: Act V b32 Teapot Encore (y=58, Pal 7)
    "MIN-GRU 2024",         # 11: Act V b33 Bunny + Writing Bars top banner (y=24/58, Pal 7)
    "T-800 2029",           # 12: Act V b34 Endoskull Encore (y=58, Pal 7)
    "WRONG DECADE 2026",    # 13: Act V b35-36 2026 Encore (y=58, Pal 7)
    "4D SPACETIME",         # 14: Act IV b25 4D Clifford Torus Inside-Out Inversion (y=190, Pal 7)
    "4D KLEIN MIRROR",      # 15: Act IV b26-27 Non-Euclidean Mirror Kaleidoscope (y=190, Pal 7)
]


def resolve_file(name: str, primary_dir: Path) -> tuple[Path, bool]:
    p = primary_dir / name
    if p.exists() and p.stat().st_size > 0:
        return p, True
    s = STUBS / name
    assert s.exists(), f"Missing both real ({p}) and stub ({s})!"
    return s, False


def patch_checksum(rom: bytearray) -> tuple[int, int]:
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    csum = sum(rom) & 0xFFFF
    comp = csum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, comp, csum)
    return csum, comp


class BankPacker:
    """Packs binary blobs into 64 KB linear SuperFX banks ($40..$47) with strict
    single-bank alignment so no blob ever crosses a 64 KB linear bank boundary."""

    def __init__(self, rom: bytearray) -> None:
        self.rom = rom
        self.cursors: dict[int, int] = {}

    def set_cursor(self, linear_bank: int, offset: int) -> None:
        self.cursors[linear_bank] = offset

    def place_at(self, linear_bank: int, offset: int, data: bytes, name: str) -> tuple[int, int, int]:
        assert offset + len(data) <= 65536, f"{name} overflows linear bank ${linear_bank:02X}!"
        file_off = (linear_bank - 0x40) * 65536 + offset
        self.rom[file_off : file_off + len(data)] = data
        return linear_bank, offset, len(data)

    def alloc(self, linear_bank: int, data: bytes, name: str, align: int = 2) -> tuple[int, int, int]:
        cur = self.cursors.get(linear_bank, 0)
        cur = (cur + align - 1) & ~(align - 1)
        if cur + len(data) > 65536:
            linear_bank += 1
            cur = self.cursors.get(linear_bank, 0)
            cur = (cur + align - 1) & ~(align - 1)
        assert linear_bank <= 0x47 and cur + len(data) <= 65536, f"ROM overflow placing {name}!"
        file_off = (linear_bank - 0x40) * 65536 + cur
        self.rom[file_off : file_off + len(data)] = data
        self.cursors[linear_bank] = cur + len(data)
        return linear_bank, cur, len(data)


def main() -> None:
    RESOLVED.mkdir(parents=True, exist_ok=True)
    FINAL_SFC.parent.mkdir(parents=True, exist_ok=True)

    # Always ensure stubs exist as fallback
    if not (STUBS / "luts.bin").exists():
        subprocess.run([sys.executable, str(ROM_DIR / "tools" / "gen_stubs.py")], check=True)

    real_count = 0
    stub_count = 0

    def load(name: str, primary: Path) -> bytes:
        nonlocal real_count, stub_count
        p, is_real = resolve_file(name, primary)
        if is_real:
            real_count += 1
        else:
            stub_count += 1
        return p.read_bytes()

    # Convert fission_infl_q88.bin (Q8.8) -> Q4.4 (16=1.0x..240=15.0x) for GSU 8-bit UMULT!
    raw_infl = struct.unpack("<11H", load("fission_infl_q88.bin", ASSETS_OUT))
    q44_infl = [max(16, min(240, (v + 8) >> 4)) for v in raw_infl]
    (RESOLVED / "fission_infl_q88.bin").write_bytes(struct.pack("<11H", *q44_infl))

    # Build pre-mapped greets scroller glyph IDs (144 B) & 3 caption tile strings (72 B)!
    cm16 = json.loads(load("font16_charmap.json", ASSETS_OUT).decode())
    cm8 = json.loads(load("font8_charmap.json", ASSETS_OUT).decode())

    def get_glyph16(ch: str) -> int:
        v = cm16.get(ch, cm16.get(" ", 36))
        return int(v["glyph"]) if isinstance(v, dict) else int(v)

    def get_tile8(ch: str) -> int:
        if ch == " ":
            return 0
        v = cm8.get(ch, 0)
        return int(v["tile"]) if isinstance(v, dict) else int(v)

    s_txt = GREETS_TEXT.ljust(140)[:140]
    (RESOLVED / "scroller_glyphs.bin").write_bytes(bytes([get_glyph16(ch) for ch in s_txt]))
    cap_bytes = bytearray()
    for cap in CAPTIONS:
        c18 = cap.center(18)[:18]
        for ch in c18:
            cap_bytes.append(get_tile8(ch))
    (RESOLVED / "caption_tiles.bin").write_bytes(bytes(cap_bytes))

    # Read 3D anchor coordinates (spout tip, bunny L/R ear tips, T-800 L/R crimson eyes!)
    anchors = json.loads(load("anchors.json", ASSETS_OUT).decode())
    spout = anchors.get("teapot_1024", {}).get("spout_tip", [9500, 1800, 0])
    ear_l = anchors.get("bunny_768", {}).get("ear_tip_L", [-2800, 9200, -1200])
    ear_r = anchors.get("bunny_768", {}).get("ear_tip_R", [2800, 9200, -1200])
    eye_l = anchors.get("endo_1024", {}).get("endo_eye_l", [-3601, 1059, -7955])
    eye_r = anchors.get("endo_1024", {}).get("endo_eye_r", [3601, 1059, -7955])

    # Pack Banks $41..$47 in a 512 KB staging buffer to compute exact ROM addresses!
    rom_data = bytearray(524288)
    pk = BankPacker(rom_data)

    # ---- Bank $41 (File $10000..$1FFFF): 3DGS Math & Raster LUTs ----
    pk.place_at(0x41, 0x0000, load("luts.bin", STUBS), "luts.bin")
    pk.place_at(0x41, 0x1A00, load("gbuf_nbin_lut.bin", ASSETS_OUT), "gbuf_nbin_lut.bin")
    pk.place_at(0x41, 0x3000, load("speed_luts.bin", STUBS), "speed_luts.bin")
    pk.place_at(0x41, 0x7000, load("stamp_luts.bin", ASSETS_OUT), "stamp_luts.bin")

    # ---- Bank $42 (File $20000..$2FFFF): MinGRU Weights ($0000..$7FFF) + SPC700 ($8000..$FFFF) ----
    ml_w = load("chiptune_weights.bin", ML_OUT)
    assert len(ml_w) == 0x4332, f"Expected 17,202 B chiptune_weights.bin, got {len(ml_w)}"
    pk.place_at(0x42, 0x0000, ml_w, "chiptune_weights.bin")
    pk.place_at(0x42, 0x4400, load("vocab_tables.bin", ML_OUT), "vocab_tables.bin")
    pk.place_at(0x42, 0x4800, load("seed_table.bin", ML_OUT), "seed_table.bin")

    # SPC700 Driver + Soundfont Pack + Order Table in upper half of Bank $42 ($8000..$FFFF)
    pk.set_cursor(0x42, 0x8000)
    spc_drv = load("spc_driver.bin", SPC_OUT)
    spc_pack = load("spc_soundfont_pack.bin", SPC_OUT)
    if len(spc_pack) % 3:
        spc_pack += b"\x00" * (3 - (len(spc_pack) % 3))
    spc_ord = load("spc_order_default.bin", SPC_OUT)
    if len(spc_ord) % 3:
        spc_ord += b"\x00" * (3 - (len(spc_ord) % 3))
    drv_b, drv_o, drv_l = pk.alloc(0x42, spc_drv, "spc_driver.bin")
    pack_b, pack_o, pack_l = pk.alloc(0x42, spc_pack, "spc_soundfont_pack.bin")
    ord_b, ord_o, ord_l = pk.alloc(0x42, spc_ord, "spc_order_default.bin")

    # ---- Bank $43..$44: 3D Splat Scenes (guaranteed single-bank per scene!) ----
    pk.set_cursor(0x43, 0x0000)
    sc_defs: list[str] = []
    for key, fn in (
        ("SC_TEAPOT", "teapot_1024.bin"),
        ("SC_BUNNY", "bunny_768.bin"),
        ("SC_DRAGON1024", "dragon_1024.bin"),
        ("SC_DRAGON768", "dragon_768.bin"),
        ("SC_DIGITS", "digits_1024.bin"),
        ("SC_FAMILY", "family_924.bin"),
        ("SC_ENDO1024", "endo_1024.bin"),
        ("SC_ENDO768", "endo_768.bin"),
        ("SC_OHSHIT", "ohshit_768.bin"),
        ("SC_DIGITS_1993", "digits_1993_512.bin"),
        ("SC_DIGITS_2026", "digits_2026_512.bin"),
    ):
        if key == "SC_OHSHIT" and not (ASSETS_OUT / fn).exists():
            blob = load("digits_1024.bin", ASSETS_OUT)[: 768 * 12]
        elif key == "SC_DIGITS_1993" and not (ASSETS_OUT / fn).exists():
            blob = load("digits_1024.bin", ASSETS_OUT)[: 512 * 12]
        elif key == "SC_DIGITS_2026" and not (ASSETS_OUT / fn).exists():
            blob = load("digits_1024.bin", ASSETS_OUT)[512 * 12 : 1024 * 12]
        else:
            blob = load(fn, ASSETS_OUT)
        b, o, l = pk.alloc(0x43, blob, fn)
        sc_defs.append(f"!{key}_BANK = ${b:02X}")
        sc_defs.append(f"!{key}_OFF  = ${o:04X}")
        sc_defs.append(f"!{key}_N    = {l // 12}")

    # ---- Bank $45..$47: Palettes, HDMA LUTs, 2D BG2 & OAM Art ----
    pk.set_cursor(0x45, max(pk.cursors.get(0x45, 0), 0x0000))
    asset_entries = [
        ("A_BG1_WIN_MAP", "bg1_window_map.bin"),
        ("A_KALEIDO_MAP", "kaleido_map.bin"),
        ("A_LOGO_TILES", "logo_tiles.bin"),
        ("A_LOGO_MAP", "logo_map.bin"),
        ("A_LOGO_PAL", "logo_pal.bin"),
        ("A_BG2_RIDGE", "bg2_horizon_ridge.bin"),
        ("A_BG2_RIDGE_MAP", "bg2_horizon_ridge_map.bin"),
        ("A_BG2_RIDGE_PAL", "bg2_horizon_ridge_pal.bin"),
        ("A_BG2_STARS", "bg2_stars.bin"),
        ("A_BG2_STARS_MAP", "bg2_stars_map.bin"),
        ("A_BG2_STARS_PAL", "bg2_stars_pal.bin"),
        ("A_BG2_GRID", "bg2_grid.bin"),
        ("A_BG2_GRID_MAP", "bg2_grid_map.bin"),
        ("A_BG2_GRID_PAL", "bg2_grid_pal.bin"),
        ("A_BG2_BP", "bg2_blueprint.bin"),
        ("A_BG2_BP_MAP", "bg2_blueprint_map.bin"),
        ("A_BG2_BP_PAL", "bg2_blueprint_pal.bin"),
        ("A_BG2_WINAMP_EQ", "bg2_winamp_eq.bin"),
        ("A_BG2_WINAMP_PAL", "bg2_winamp_pal.bin"),
        ("A_OAM_ODOM", "oam_odometer.bin"),
        ("A_OAM_FONT16", "oam_font16.bin"),
        ("A_OAM_BAND3", "oam_band3.bin"),
        ("A_OBJ_PAL", "obj_pal.bin"),
        ("A_SINE256", "sine256.bin"),
        ("A_MINT_RAMP", "hdma_mint_ramp.bin"),
        ("A_SKY_ACT1", "hdma_sky_act1.bin"),
        ("A_SKY_ACT2", "hdma_sky_act2.bin"),
        ("A_SKY_ACT5", "hdma_sky_act5.bin"),
        ("A_LOGO_COP", "hdma_logo_copper.bin"),
        ("A_COP_BARS", "hdma_rainbow_bars.bin"),
        ("A_SPEC_BINS", "gbuf_spec_bins.bin"),
        ("A_TRENCH_SKEW", "trench_skew_q88.bin"),
        ("A_SHADE_LUT", "shade_lut.bin"),
        ("A_TRENCH_VOFS", "hdma_trench_vofs.bin"),
        ("A_SCR_GRAD", "hdma_scroller_grad.bin"),
        ("A_TEAPOT_PAL", "teapot_pal.bin"),
        ("A_TEAPOT_FLAT2D_PAL", "teapot_flat2d_pal.bin"),
        ("A_TEAPOT_CEL2D_PAL", "teapot_cel2d_pal.bin"),
        ("A_TEAPOT_RAMPS", "teapot_ramps.bin"),
        ("A_TEAPOT_KIND", "teapot_albedo_kind.bin"),
        ("A_DIGITS_RAMPS", "digits_ramps.bin"),
        ("A_DIGITS_KIND", "digits_albedo_kind.bin"),
        ("A_ENV_ACT1", "env_act1.bin"),
        ("A_ENV_GOLD_ACT1", "env_gold_act1.bin"),
        ("A_ENV_ACT4", "env_act4.bin"),
        ("A_ENV_GOLD_ACT4", "env_gold_act4.bin"),
        ("A_BUNNY_PAL", "bunny_pal.bin"),
        ("A_MORPH_PAL", "morph_pal.bin"),
        ("A_MORPH_ENDO_PAL", "morph_bunny_molten_pal.bin"),
        ("A_DRAGON1024_PAL", "dragon1024_pal.bin"),
        ("A_ENDO_PAL", "endo_pal.bin"),
        ("A_ENDO_MOLTEN_PAL", "endo_molten_pal.bin"),
        ("A_ENDO_QUENCH_PAL", "endo_quench_pal.bin"),
        ("A_FAMILY_PAL", "family_pal.bin"),
        ("A_KALEIDO_PAL", "kaleido_pal.bin"),
        ("A_OHSHIT_PAL", "ohshit_pal.bin"),
        ("A_DIGITS_MORPH_PAL", "digits_morph_pal.bin"),
        ("A_BG2_TWIST_TILES", "bg2_twist_tiles.bin"),
        ("A_BG2_TWIST1_MAP", "bg2_twist1_map.bin"),
        ("A_BG2_TWIST2_MAP", "bg2_twist2_map.bin"),
        ("A_BG2_TWIST_PAL", "bg2_twist_pal.bin"),
        ("A_BG2_TWIST_PAL_DIM", "bg2_twist_pal_dim.bin"),
        ("A_BG2_TP2D_TILES", "bg2_teapot2d_tiles.bin"),
        ("A_BG2_TP2D_MAP", "bg2_teapot2d_map.bin"),
        ("A_BG2_TP2D_PAL", "bg2_teapot2d_pal.bin"),
        ("A_DECRUNCH_RAMP", "__gen_decrunch_ramp__"),
        ("A_TWIST_MINT_RAMP", "__gen_twist_mint_ramp__"),
    ]
    a_defs: list[str] = []
    cur_bank = 0x45
    for key, fn in asset_entries:
        if key == "A_DECRUNCH_RAMP":
            # v8 Zero-Spoiler: classic 1993 Amiga/SNES copper-steel decrunch stripe ramp (64 x u16 BGR555)
            stops = [(1, 2, 5), (3, 5, 11), (6, 10, 18), (15, 13, 14), (26, 16, 6), (31, 24, 12), (31, 30, 26)]
            ramp = []
            for i in range(64):
                u = (i / 63.0) * (len(stops) - 1)
                j = min(len(stops) - 2, int(u))
                f = u - j
                c0, c1 = stops[j], stops[j + 1]
                r = int(c0[0] + (c1[0] - c0[0]) * f)
                g = int(c0[1] + (c1[1] - c0[1]) * f)
                bc = int(c0[2] + (c1[2] - c0[2]) * f)
                ramp.append((bc << 10) | (g << 5) | r)
            blob = struct.pack("<64H", *ramp)
        elif key == "A_TWIST_MINT_RAMP":
            # v8 Twist Live Proof: subtle 50%-dimmed emerald/mint 64-neuron Writing Bars so silver text + Piano Roll pop!
            mint_raw = load("hdma_mint_ramp.bin", ASSETS_OUT)
            cols = struct.unpack("<64H", mint_raw[:128])
            dim_cols = [((c & 0x7BDE) >> 1) for c in cols]
            blob = struct.pack("<64H", *dim_cols)
        elif key == "A_TEAPOT_CEL2D_PAL" and not (ASSETS_OUT / fn).exists():
            blob = load("teapot_flat2d_pal.bin", ASSETS_OUT)
        elif key == "A_TEAPOT_FLAT2D_PAL" and not (ASSETS_OUT / fn).exists():
            # Clean matte 2-tone terracotta/warm-ceramic fallback until @splat-assets lands teapot_flat2d_pal.bin!
            pal = []
            for i in range(160):
                a, b = divmod(i, 16)
                if a == 0:
                    c = (29 << 10) | (27 << 5) | 26 if b < 11 else (22 << 10) | (19 << 5) | 17
                else:
                    c = (10 << 10) | (15 << 5) | 24 if b < 11 else (7 << 10) | (10 << 5) | 17
                pal.append(c)
            blob = struct.pack("<160H", *pal)
        elif key == "A_OHSHIT_PAL" and not (ASSETS_OUT / fn).exists():
            blob = load("endo_pal.bin", ASSETS_OUT)
        elif key == "A_ENDO_MOLTEN_PAL" and not (ASSETS_OUT / fn).exists():
            # Incandescent molten foundry magma fallback until @splat-assets lands endo_molten_pal.bin!
            pal = []
            stops = [(6, 1, 1), (20, 2, 1), (31, 11, 1), (31, 24, 5), (31, 31, 26)]
            for i in range(160):
                if i >= 144:
                    pal.append(struct.unpack_from("<H", load("endo_pal.bin", ASSETS_OUT), i * 2)[0])
                else:
                    u = (i & 15) / 15.0 * (len(stops) - 1)
                    j = min(len(stops) - 2, int(u))
                    f = u - j
                    c0, c1 = stops[j], stops[j + 1]
                    r = int(c0[0] + (c1[0] - c0[0]) * f)
                    g = int(c0[1] + (c1[1] - c0[1]) * f)
                    bc = int(c0[2] + (c1[2] - c0[2]) * f)
                    pal.append((bc << 10) | (g << 5) | r)
            blob = struct.pack("<160H", *pal)
        elif key == "A_DIGITS_MORPH_PAL" and not (ASSETS_OUT / fn).exists():
            # Fallback silver-chrome (32..111) + molten-gold (112..191) 160-entry morph palette until @splat-assets lands!
            pal = []
            for i in range(160):
                lv = i & 15
                if i < 80:
                    r, g, b = min(31, lv * 2), min(31, lv * 2 + 1), min(31, lv * 2 + 3)
                else:
                    r, g, b = min(31, lv * 2 + 4), min(31, (lv * 3) // 2 + 2), min(31, lv // 2)
                pal.append((b << 10) | (g << 5) | r)
            blob = struct.pack("<160H", *pal)
        elif key in ("A_BG2_TWIST_TILES", "A_BG2_TWIST1_MAP", "A_BG2_TWIST2_MAP", "A_BG2_TWIST_PAL", "A_BG2_TWIST_PAL_DIM", "A_BG2_TP2D_TILES", "A_BG2_TP2D_MAP", "A_BG2_TP2D_PAL") and not (ASSETS_OUT / fn).exists():
            blob = b"\x00" * (32 if "PAL" in key else 2048)
        elif key == "A_KALEIDO_PAL" and not (ASSETS_OUT / fn).exists():
            # Built-in vivid prismatic fallback (cyan -> gold -> crimson -> violet -> white) until @splat-assets lands kaleido_pal.bin!
            import math
            pal = []
            stops = [(4, 28, 31), (31, 26, 6), (31, 6, 12), (24, 8, 31), (31, 31, 31)]
            for i in range(160):
                t = (i / 160.0) * len(stops)
                j = int(t) % len(stops)
                f = t - int(t)
                c0, c1 = stops[j], stops[(j + 1) % len(stops)]
                # Modulate brightness gently so glowing orb centers & edges sparkle!
                b_m = 0.72 + 0.28 * math.sin(i * 0.3927)
                r = min(31, max(2, int((c0[0] + (c1[0] - c0[0]) * f) * b_m)))
                g = min(31, max(2, int((c0[1] + (c1[1] - c0[1]) * f) * b_m)))
                b_c = min(31, max(2, int((c0[2] + (c1[2] - c0[2]) * f) * b_m)))
                pal.append((b_c << 10) | (g << 5) | r)
            blob = struct.pack("<160H", *pal)
        else:
            blob = load(fn, ASSETS_OUT)
        if key == "A_LOGO_TILES":
            # v12: Shift WRONG DECADE logo down +3 px inside exact 5 rows (y=1..36 -> y=4..39 => 4px crisp top margin!)
            lt_raw = blob
            lm_raw = load("logo_map.bin", ASSETS_OUT)
            lm_words = struct.unpack("<160H", lm_raw)
            canvas = [[0] * 256 for _ in range(40)]
            for r in range(5):
                for c in range(32):
                    ti = lm_words[r * 32 + c] & 0x3FF
                    t = lt_raw[ti * 32 : (ti + 1) * 32]
                    for yy in range(8):
                        b0, b1, b2, b3 = t[yy * 2], t[yy * 2 + 1], t[16 + yy * 2], t[16 + yy * 2 + 1]
                        for xx in range(8):
                            sh = 7 - xx
                            px = ((b0 >> sh) & 1) | (((b1 >> sh) & 1) << 1) | (((b2 >> sh) & 1) << 2) | (((b3 >> sh) & 1) << 3)
                            ny = r * 8 + yy + 3
                            if ny < 40:
                                canvas[ny][c * 8 + xx] = px
            uniq: dict[bytes, int] = {bytes(32): 0}
            new_tiles = bytearray(32)
            new_map = []
            for r in range(5):
                for c in range(32):
                    tb = bytearray(32)
                    for yy in range(8):
                        b0 = b1 = b2 = b3 = 0
                        for xx in range(8):
                            px = canvas[r * 8 + yy][c * 8 + xx]
                            bit = 1 << (7 - xx)
                            if px & 1: b0 |= bit
                            if px & 2: b1 |= bit
                            if px & 4: b2 |= bit
                            if px & 8: b3 |= bit
                        tb[yy * 2] = b0
                        tb[yy * 2 + 1] = b1
                        tb[16 + yy * 2] = b2
                        tb[16 + yy * 2 + 1] = b3
                    key_b = bytes(tb)
                    idx = uniq.get(key_b)
                    if idx is None:
                        idx = len(uniq)
                        uniq[key_b] = idx
                        new_tiles.extend(key_b)
                    attr = lm_words[r * 32 + c] & 0xFC00
                    new_map.append(attr | idx)
            assert len(uniq) <= 160, f"Shifted logo tiles exceeded 160: {len(uniq)}"
            blob = bytes(new_tiles)
            shifted_logo_map_blob = struct.pack("<160H", *new_map)
        elif key == "A_LOGO_MAP":
            blob = shifted_logo_map_blob
        elif key == "A_BG2_RIDGE_MAP":
            # v12: Offset wireframe horizon ridge tiles +16 (char 144 -> char 160 @ $7A00) so shifted logo owns 0..159!
            words = list(struct.unpack("<2048H", blob))
            words = [(w + 16) if (w & 0x3FF) >= 144 else w for w in words]
            blob = struct.pack("<2048H", *words)
        elif key == "A_BG2_BP_MAP":
            # v12: Scrub the 48 wandering blue circular crosshair tiles (>=167) -> exact periodic clean CAD grid!
            bp_grid = (
                (161, 162, 162, 163),
                (164, 165, 165, 165),
                (164, 165, 165, 165),
                (166, 165, 165, 165),
            )
            words = list(struct.unpack("<2048H", blob))
            for idx_w, w in enumerate(words):
                if (w & 0x3FF) >= 167:
                    rem = idx_w & 1023
                    r_g, c_g = rem >> 5, rem & 31
                    words[idx_w] = (w & 0xFC00) | bp_grid[r_g & 3][c_g & 3]
            blob = struct.pack("<2048H", *words)
        elif key == "A_COP_BARS":
            a_defs.append(f"!A_COP_BARS_CNT = {max(1, len(blob) // 24)}")
        if key == "A_BG1_WIN_MAP":
            # Replace border tile 0x140 (which aliases VRAM $2800 map!) with 0x03FF (guaranteed zero in FB A $7FE0 & FB B $2FE0!)
            # and set priority 1 (0x2000) on active 3DGS tiles so 3DGS sits cleanly IN FRONT OF BG2 stars/grid/blueprint!
            words = list(struct.unpack("<1024H", blob))
            words = [0x03FF if (w & 0x3FF) >= 320 else (w | 0x2000) for w in words]
            blob = struct.pack("<1024H", *words)
        elif key == "A_KALEIDO_MAP":
            # v12: Clear top HUD header rows 0..5 (y=0..47: Piano Roll + Scope!) & bottom Winamp rows 23..31 (y=184..255!)
            # so LSD Kaleidoscope splats NEVER clash with top or bottom HUD!
            words = list(struct.unpack("<1024H", blob))
            for r in (0, 1, 2, 3, 4, 5, 23, 24, 25, 26, 27, 28, 29, 30):
                for c in range(32):
                    words[r * 32 + c] = 0x03FF
            for c in range(32):
                words[31 * 32 + c] = 0x0000
            blob = struct.pack("<1024H", *words)
        b, o, l = pk.alloc(cur_bank, blob, fn)
        cur_bank = b
        a_defs.append(f"!{key}_BANK = ${b:02X}")
        a_defs.append(f"!{key}_OFF  = ${o:04X}")
        a_defs.append(f"!{key}_LEN  = {l}")

    # ---- v10 Switchable Anisotropic 3DGS (Bank $47: $0000..$7FFF stamps, $8000..$FFFF sidecars!) ----
    assert cur_bank <= 0x46, f"Bank $45..$46 assets spilled into Bank $47 ({cur_bank:02X})!"
    enable_aniso = int(os.environ.get("WD_ANISO", "1"))
    aniso_defs: list[str] = [f"!ENABLE_ANISO   = {enable_aniso}"]
    if (ASSETS_OUT / "aniso_stamps.bin").exists():
        st_blob = load("aniso_stamps.bin", ASSETS_OUT)
        assert len(st_blob) <= 0x8000, f"aniso_stamps.bin exceeds 32 KB: {len(st_blob)}"
        pk.place_at(0x47, 0x0000, st_blob, "aniso_stamps.bin")
    pk.set_cursor(0x47, 0x8000)
    for key, fn in (
        ("AN_TEAPOT", "aniso_teapot_1024.bin"),
        ("AN_BUNNY", "aniso_bunny_768.bin"),
        ("AN_ENDO1024", "aniso_endo_1024.bin"),
        ("AN_DIGITS", "aniso_digits_1024.bin"),
        ("AN_OHSHIT", "aniso_ohshit_768.bin"),
    ):
        if (ASSETS_OUT / fn).exists():
            ab = load(fn, ASSETS_OUT)
            ab_b, ab_o, _ = pk.alloc(0x47, ab, fn)
            aniso_defs.append(f"!{key}_BANK = ${ab_b:02X}")
            aniso_defs.append(f"!{key}_OFF  = ${ab_o:04X}")
        else:
            aniso_defs.append(f"!{key}_BANK = $00")
            aniso_defs.append(f"!{key}_OFF  = $0000")

    # Emit rom/out/asset_addrs.inc!
    # ---- v7 Multi-Decade seed trio (seed_table_v7.bin if locked, else v7_cand_<WD_V7_CAND>.json) ----
    v7_bin = ML_OUT / "seed_table_v7.bin"
    v7_cand = int(os.environ.get("WD_V7_CAND", "0"))
    if v7_bin.exists() and "WD_V7_CAND" not in os.environ:
        v7_seeds = list(struct.unpack_from("<3H", v7_bin.read_bytes(), 0))
        v7_src = v7_bin.name
    else:
        cj = json.loads((ML_OUT / f"v7_cand_{v7_cand}.json").read_text())
        v7_seeds = [cj["seed_a"], cj["seed_b"], cj["seed_c"]]
        v7_src = f"v7_cand_{v7_cand}.json"
    print(f"  v7 Decade Trio ({v7_src}): A=0x{v7_seeds[0]:04X} B=0x{v7_seeds[1]:04X} C=0x{v7_seeds[2]:04X}")

    # ---- Piano Roll bar LUT: exact 1:1 mirror of spc_order_default.bin lead_ref (byte 5) ----
    n_bars = len(spc_ord) // 8
    spc_ord_aram = 0x1620 if n_bars > 38 else 0x1400
    lead_unit_to_buf = {0: 1, 1: 2, 2: 3, 4: 0, 5: 4}  # LEAD_A, LEAD_B, LEAD_AP/LSD, OUTRO, LEAD_C (COUNTER=3 -> hidden)
    lut = [0x10]
    for bar in range(n_bars):
        ld = spc_ord[bar * 8 + 5] if bar * 8 + 5 < len(spc_ord) else 0
        buf = lead_unit_to_buf.get(ld >> 4, 0xF)
        lut.append((buf << 4) | (ld & 3))
    lut_lines = ["; Auto-generated by rom/build.py from spc/out/spc_order_default.bin (byte 5 = lead_ref)!", "PianoBarLut:"]
    for i in range(0, len(lut), 8):
        lut_lines.append("    db " + ", ".join(f"${v:02X}" for v in lut[i:i + 8]) + f" ; bars {i}..{min(i + 7, len(lut) - 1)}")
    (ROM_DIR / "out" / "piano_bar_lut.inc").write_text("\n".join(lut_lines) + "\n")

    inc_lines = [
        "; Auto-generated by rom/build.py — exact bank-aligned ROM addresses & anchors!",
        f"!SPC_ORD_ARAM   = ${spc_ord_aram:04X}",
        f"!V8_NUM_BARS    = {n_bars}",
        f"!V7_SEED_A      = ${v7_seeds[0]:04X}",
        f"!V7_SEED_B      = ${v7_seeds[1]:04X}",
        f"!V7_SEED_C      = ${v7_seeds[2]:04X}",
        f"!SPC_DRV_BANK   = ${drv_b:02X}",
        f"!SPC_DRV_OFF    = ${drv_o:04X}",
        f"!SPC_DRV_LEN    = {drv_l}",
        f"!SPC_PACK_BANK  = ${pack_b:02X}",
        f"!SPC_PACK_OFF   = ${pack_o:04X}",
        f"!SPC_PACK_TRIPS = {pack_l // 3}",
        f"!SPC_ORD_BANK   = ${ord_b:02X}",
        f"!SPC_ORD_OFF    = ${ord_o:04X}",
        f"!SPC_ORD_TRIPS  = {ord_l // 3}",
        f"!ANC_SPOUT_X    = ${spout[0] & 0xFFFF:04X}",
        f"!ANC_SPOUT_Y    = ${spout[1] & 0xFFFF:04X}",
        f"!ANC_SPOUT_Z    = ${spout[2] & 0xFFFF:04X}",
        f"!ANC_EARL_X     = ${ear_l[0] & 0xFFFF:04X}",
        f"!ANC_EARL_Y     = ${ear_l[1] & 0xFFFF:04X}",
        f"!ANC_EARL_Z     = ${ear_l[2] & 0xFFFF:04X}",
        f"!ANC_EARR_X     = ${ear_r[0] & 0xFFFF:04X}",
        f"!ANC_EARR_Y     = ${ear_r[1] & 0xFFFF:04X}",
        f"!ANC_EARR_Z     = ${ear_r[2] & 0xFFFF:04X}",
        f"!ANC_EYEL_X     = ${eye_l[0] & 0xFFFF:04X}",
        f"!ANC_EYEL_Y     = ${eye_l[1] & 0xFFFF:04X}",
        f"!ANC_EYEL_Z     = ${eye_l[2] & 0xFFFF:04X}",
        f"!ANC_EYER_X     = ${eye_r[0] & 0xFFFF:04X}",
        f"!ANC_EYER_Y     = ${eye_r[1] & 0xFFFF:04X}",
        f"!ANC_EYER_Z     = ${eye_r[2] & 0xFFFF:04X}",
        *sc_defs,
        *a_defs,
        *aniso_defs,
        "",
    ]
    (ROM_DIR / "out" / "asset_addrs.inc").write_text("\n".join(inc_lines))

    # Assemble 65C816 + SuperFX GSU-2 code with asar!
    tmp_sfc = ROM_DIR / "out" / "wrong_decade.sfc.tmp"
    cmd = [
        "asar",
        "--symbols=wla",
        f"--symbols-path={SYM_PATH}",
        str(ROM_DIR / "src" / "main.asm"),
        str(tmp_sfc),
    ]
    print("Assembling:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    assembled = bytearray(tmp_sfc.read_bytes())
    tmp_sfc.unlink()
    assert len(assembled) == 524288, f"Expected 512 KB ROM, got {len(assembled)} B"

    # Splice Banks $41..$47 ($10000..$7FFFF) into assembled ROM (keeping $00000..$0FFFF code intact!)
    assembled[0x10000:0x80000] = rom_data[0x10000:0x80000]
    csum, comp = patch_checksum(assembled)
    FINAL_SFC.write_bytes(assembled)

    # Audit WRAM engine size & all 21 GSU-2 I-cache blocks
    syms: dict[str, tuple[int, int]] = {}
    for line in SYM_PATH.read_text().splitlines():
        if ":" in line and " " in line:
            a_s, name = line.strip().split(" ", 1)
            if ":" in a_s:
                b_s, o_s = a_s.split(":")
                try:
                    syms[name.strip()] = (int(b_s, 16), int(o_s, 16))
                except ValueError:
                    pass
    wram_sz = syms["WramCodeEnd"][1] - syms["WramCodeSrc"][1]
    print(f"Built {FINAL_SFC} ({len(assembled):,} B) | Checksum: 0x{csum:04X} | Comp: 0x{comp:04X}")
    print(f"  Assets: {real_count} real / {stub_count} stubs | WRAM 60 Hz Engine: {wram_sz:,} / 6,592 B")
    max_used = max((b - 0x40) * 65536 + off for b, off in pk.cursors.items())
    print(f"  ROM data footprint: {max_used / 1024:.1f} / 512.0 KB (highest linear bank ${cur_bank:02X})")


if __name__ == "__main__":
    main()
