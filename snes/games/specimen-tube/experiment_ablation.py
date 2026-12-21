#!/usr/bin/env python3
"""4-Way Fundamental SNES SuperFX 3DGS Ablation Study (verified in snes9x + cycle-accurate bsnes!):
  A) Baseline              : Standard Gaussian Bayer exp(-2d^2/r^2), op=64, 480 splats, r<=3
  B) Translucent Glass     : Fresnel sheer glass dome (op=26 center -> op=58 rim) + solid-core heart/orbs, 480 splats
  C) Zero-Grain Clay Disks : Super-Gaussian flat-top disks exp(-2(d/r)^4) w/ 1-px soft edge, 380 splats, r<=3
  D) Fine Translucent r<=2 : High-density 580 fine r=2 micro-splats + Fresnel translucent bell + crisp solid core!
"""

from __future__ import annotations

import ctypes
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from gen_tube_assets import HUE_BASE_SLOTS

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
BASE_SFC = OUT / "specimen_tube.sfc"
CORE_BSNES = ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
CORE_SNES9X = ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "tools" / "cores" / "snes9x_libretro.dylib"

BAYER4 = [
     0,  8,  2, 10,
    12,  4, 14,  6,
     3, 11,  1,  9,
    15,  7, 13,  5,
]


def build_stamp_luts(mode: str) -> bytes:
    """Build custom 35,344 B stamp_luts.bin for Bank $41:$7000..$FA0F:
      - 'gauss'   : original exp(-2.0 * d^2 / r_eff^2) Bayer dither
      - 'super'   : flat-top Super-Gaussian solid core (zero interior Bayer grain!) + crisp soft rim
      - 'ordered' : tight solid-core center for op>=56, clean 2x2 airy glass translucency for op<48!
    """
    base_addr = 0x7000
    op_off = bytearray(4 * 256)
    data = bytearray()
    cur = base_addr + len(op_off)

    for r in range(1, 5):
        r_eff = r + 0.5
        r_eff2 = r_eff * r_eff
        stride = 2 * r + 1
        ggrid = []
        for dy in range(-r, r + 1):
            row = []
            for dx in range(-r, r + 1):
                d2 = dx * dx + dy * dy
                if d2 > r_eff2:
                    g = 0
                elif mode == "gauss":
                    g = max(0, min(64, int(round(64.0 * math.exp(-2.0 * d2 / r_eff2)))))
                elif mode == "super":
                    # Flat-top Super-Gaussian: 100% solid interior (g=64 out to 0.72*r), smooth 1px edge!
                    u2 = d2 / r_eff2
                    g = max(0, min(64, int(round(64.0 * math.exp(-2.8 * (u2 * u2))))))
                else:  # 'ordered': crisp solid disk at high op, silky uniform glass veil at low op!
                    u2 = d2 / r_eff2
                    g = max(0, min(64, int(round(64.0 * math.exp(-2.2 * (u2 ** 1.6))))))
                row.append(g)
            ggrid.append(row)

        for op in range(65):
            struct.pack_into("<H", op_off, (r - 1) * 256 + op * 2, cur)
            for phase in range(16):
                by, bx = (phase >> 2) & 3, phase & 3
                for dy_i in range(stride):
                    b_row = ((by + dy_i) & 3) * 4
                    mask = 0
                    for dx_i in range(stride):
                        g = ggrid[dy_i][dx_i]
                        b = BAYER4[b_row + ((bx + dx_i) & 3)]
                        if mode == "super" and op >= 60 and g >= 44:
                            hit = True  # 100% solid clay/metaball interior -> zero salt-and-pepper grain!
                        elif mode == "ordered" and op >= 60 and g >= 48:
                            hit = True  # crisp solid core & orbs, while op=24..44 stays sheer glass!
                        else:
                            hit = ((op * g) >> 8) > b
                        if hit:
                            mask |= (0x80 if r <= 3 else 0x8000) >> dx_i
                    if r <= 3:
                        data.append(mask)
                        cur += 1
                    else:
                        data.extend(struct.pack("<H", mask))
                        cur += 2

    blob = bytes(op_off) + bytes(data)
    assert len(blob) == 35344
    return blob


def gen_variant_splats(variant: str) -> tuple[bytes, int, int]:
    """Return (packed_splats, specimen_count, orb_count) for variant B, C, or D."""
    out: list[dict] = []
    ga = math.pi * (3.0 - math.sqrt(5.0))

    if variant == "B":
        # B: Fresnel Translucent Glass Dome (sheer op=26..36 front dome so glowing solid inner heart shines THROUGH!)
        n_dome, n_rim, n_core, n_rib_sub, n_orb_sub = 212, 40, 64, 22, 20
        dome_rad, rim_rad, core_rad, rib_rad, orb_rad = 960, 860, 740, 660, 660
        fresnel_glass = True
    elif variant == "C":
        # C: Zero-Grain Clay / Metaball Disks (fewer splats = 380 total -> faster FPS + smooth painterly gradients!)
        n_dome, n_rim, n_core, n_rib_sub, n_orb_sub = 152, 32, 48, 18, 16
        dome_rad, rim_rad, core_rad, rib_rad, orb_rad = 960, 840, 720, 680, 660
        fresnel_glass = False
    elif variant == "E1":
        # E1: Zero-Grain Solid-Core 580 Micro-Disks (r<=2 -> silky smooth, zero scales, zero Bayer static!)
        n_dome, n_rim, n_core, n_rib_sub, n_orb_sub = 264, 48, 84, 28, 20
        dome_rad, rim_rad, core_rad, rib_rad, orb_rad = 680, 620, 620, 560, 580
        fresnel_glass = False
    else:  # "E2": Hybrid Crystal 580 (r<=2 -> solid zero-grain heart/rim/orbs/ribbons + sheer belly glass window!)
        n_dome, n_rim, n_core, n_rib_sub, n_orb_sub = 264, 48, 84, 28, 20
        dome_rad, rim_rad, core_rad, rib_rad, orb_rad = 680, 620, 640, 560, 580
        fresnel_glass = True

    # 1a. Outer Translucent Glass Dome
    for i in range(n_dome):
        u = (i + 0.5) / n_dome
        phi = math.acos(1.0 - 0.86 * u)
        th = ga * i
        rib = math.cos(8.0 * th)
        scallop = 1.0 + 0.08 * rib * math.sin(phi) + 0.08 * (u ** 3)
        r_ring = math.sin(phi) * 8600.0 * scallop
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.96
        y = 1900.0 + math.cos(phi) * 5600.0 - 240.0 * rib * (u ** 2)
        if u < 0.25:
            hue = 4
        elif u < 0.52:
            hue = 3 if rib > -0.2 else 2
        elif u < 0.78:
            hue = 2 if rib > -0.1 else 1
        elif u < 0.90:
            hue = 1 if rib > 0 else 5
        else:
            hue = 6 if rib > 0 else 5
        if fresnel_glass:
            # Hybrid Crystal: crisp solid crown/rim/meridian veins (op=64) + sheer translucent belly window (op=36)!
            op = 64 if (u < 0.28 or u > 0.80 or rib > 0.72) else 36
        else:
            op = 64
        qbit = (0x10 << (int(((math.atan2(z, x) / (2.0 * math.pi)) + 1.125) * 4.0) & 3)) if (i % 5 in (1, 3) and u > 0.28) else 0
        out.append(dict(x=x, y=y, z=z, rad=int(dome_rad - 60 * u), col=HUE_BASE_SLOTS[hue], op=op, part=0, sat=0, qbit=qbit))

    # 1b. Scalloped Orchid-Violet Rim Collar
    for i in range(n_rim):
        th = (i / n_rim) * 2.0 * math.pi
        rib = math.cos(8.0 * th)
        r_ring = 8700.0 * (1.05 + 0.08 * rib)
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.96
        y = 1850.0 - 300.0 * rib
        hue = 8 if rib > 0 else 7
        op = 56 if fresnel_glass else 64
        qbit = (0x10 << (int(((math.atan2(z, x) / (2.0 * math.pi)) + 1.125) * 4.0) & 3)) if (i % 3 == 1) else 0
        out.append(dict(x=x, y=y, z=z, rad=rim_rad, col=HUE_BASE_SLOTS[hue], op=op, part=0, sat=0, qbit=qbit))

    # 2. Solid Radiant Warm Magenta-Coral Bioluminescent Heart inside Hollow Bell (ALWAYS solid op=64!)
    for i in range(n_core):
        t = (i + 0.5) / n_core
        yu = 1.0 - 2.0 * t
        rr = math.sqrt(max(0.0, 1.0 - yu * yu))
        th = ga * i
        petal = 1.0 + 0.30 * math.sin(3.0 * th) * rr + 0.14 * math.cos(th) * rr
        layer = 0.42 + 0.58 * ((i % 4) / 3.0)
        cr = 4100.0 * layer * petal if fresnel_glass else 3800.0 * layer * petal
        x = math.cos(th) * rr * cr + 420.0
        y = 2750.0 + yu * 2550.0 * layer
        z = math.sin(th) * rr * cr * 0.92
        hue = 14 if layer < 0.62 else (13 if yu > -0.15 else 12)
        out.append(dict(x=x, y=y, z=z, rad=core_rad, col=HUE_BASE_SLOTS[hue], op=64, part=1, sat=0))

    # 3. Four Continuous Tapered Silk Ribbon Tentacles
    arm_lengths = [6800.0, 7600.0, 6400.0, 7200.0]
    arm_radii = [3800.0, 4700.0, 4100.0, 5000.0]
    for arm in range(4):
        base_th = (arm / 4.0) * 2.0 * math.pi + 0.4
        L, R0 = arm_lengths[arm], arm_radii[arm]
        for sub in range(n_rib_sub):
            s = sub / (n_rib_sub - 1)
            helix = base_th + s * 2.35
            ruffle = math.sin(s * 9.5 + arm * 1.6) * (420.0 + 500.0 * s)
            r_arm = R0 * (1.0 - 0.32 * s) + ruffle
            x = math.cos(helix) * r_arm
            z = math.sin(helix) * r_arm * 0.94
            y = 1700.0 - s * L
            rad = int(rib_rad - 180 * s)
            hue = (15 if s < 0.55 else 17) if (arm % 2 == 0) else (16 if s < 0.55 else 18)
            op = 56 if (fresnel_glass and s > 0.6) else 64
            out.append(dict(x=x, y=y, z=z, rad=rad, col=HUE_BASE_SLOTS[hue], op=op, part=2 + (arm & 1), sat=0))

    # 4. 16 Pulsing Bioluminescent Pearls
    for k in range(8):
        ang = (k / 8.0) * 2.0 * math.pi
        out.append(dict(x=math.cos(ang) * 2900.0 + 420.0, y=2600.0 + math.sin(ang * 2.0) * 420.0, z=math.sin(ang) * 2900.0, rad=460, col=224 + ((k * 2) & 15), op=64, part=1, sat=0))
    for arm in range(4):
        base_th = (arm / 4.0) * 2.0 * math.pi + 0.4
        L, R0 = arm_lengths[arm], arm_radii[arm]
        for tip_j, s in enumerate((0.88, 1.0)):
            helix = base_th + s * 2.35
            ruffle = math.sin(s * 9.5 + arm * 1.6) * (420.0 + 500.0 * s)
            r_arm = R0 * (1.0 - 0.32 * s) + ruffle
            out.append(dict(x=math.cos(helix) * r_arm, y=1700.0 - s * L, z=math.sin(helix) * r_arm * 0.94, rad=460, col=240 + ((arm * 4 + tip_j * 3) & 15), op=64, part=2 + (arm & 1), sat=0))

    spec_cnt = len(out)

    # 5. 3 Solid Glossy Golden-Amber Orbiting Volumetric Spheres
    for sat_idx in (1, 2, 3):
        for j in range(n_orb_sub):
            t = (j + 0.5) / n_orb_sub
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * j + sat_idx * 2.1
            r_o = 1400.0
            out.append(dict(x=math.cos(th) * rr * r_o, y=yu * r_o, z=math.sin(th) * rr * r_o, rad=orb_rad, col=HUE_BASE_SLOTS[19], op=64, part=0, sat=sat_idx))

    orb_cnt = 3 * n_orb_sub
    buf = bytearray()
    for i, s in enumerate(out):
        x = max(-16000, min(16000, int(round(s["x"]))))
        y = max(-16000, min(16000, int(round(s["y"]))))
        z = max(-16000, min(16000, int(round(s["z"]))))
        rad = max(200, min(1600, int(s["rad"])))
        col_op = (max(1, min(64, int(s["op"]))) << 8) | (int(s["col"]) & 0xFF)
        qbit = int(s.get("qbit", 0)) & 0xF0
        sidx = ((int(s["sat"]) & 3) << 10) | ((int(s["part"]) & 3) << 8) | qbit | (i & 0x0F)
        buf += struct.pack("<hhhHHH", x, y, z, rad, col_op, sidx)
    return bytes(buf), spec_cnt, orb_cnt


def patch_rom(base_rom: bytes, stamp_mode: str, variant: str, max_r: int) -> bytes:
    rom = bytearray(base_rom)
    # 1. Replace stamp_luts.bin at 0x17000
    stamps = build_stamp_luts(stamp_mode)
    rom[0x17000 : 0x17000 + len(stamps)] = stamps

    # 2. Replace specimen splats & GSU loop counts if not A
    if variant != "A":
        splats, spec_cnt, orb_cnt = gen_variant_splats(variant)
        rom[0x20000 : 0x20000 + len(splats)] = splats
        # Patch `iwt r12, #420` ($FC $A4 $01) in Block 4 (0x8800..0x8830)
        b4_idx = rom.find(bytes([0xFC, 420 & 0xFF, 420 >> 8]), 0x8800, 0x8830)
        assert b4_idx != -1, "Could not locate Block 4 iwt r12, #420"
        rom[b4_idx + 1 : b4_idx + 3] = struct.pack("<H", spec_cnt)
        # Patch `iwt r12, #60` ($FC $3C $00) in Block 5 (0x8A00..0x8A20)
        b5_idx = rom.find(bytes([0xFC, 60, 0]), 0x8A00, 0x8A20)
        assert b5_idx != -1, "Could not locate Block 5 iwt r12, #60"
        rom[b5_idx + 1 : b5_idx + 3] = struct.pack("<H", orb_cnt)

    # 3. Patch max_r clamp (`ibt r3, #3` -> `ibt r3, #max_r` and `ibt r0, #3` -> `ibt r0, #max_r`) in Blocks 4 & 5
    if max_r != 3:
        pat = bytes([0xA3, 0x03, 0x3D, 0x63, 0x0A, 0x02, 0x01, 0xA0, 0x03])  # ibt r3,#3; cmp r3; blt +2; nop; ibt r0,#3
        for start, end in ((0x8800, 0x8A00), (0x8A00, 0x8C00)):
            idx = rom.find(bytes([0xA3, 0x03]), start, end)
            if idx != -1:
                rom[idx + 1] = max_r
                idx2 = rom.find(bytes([0xA0, 0x03]), idx, idx + 16)
                assert idx2 != -1
                rom[idx2 + 1] = max_r

    # Fix SNES checksum
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    csum = sum(rom) & 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, csum ^ 0xFFFF, csum)
    return bytes(rom)


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


def run_variant(rom_bytes: bytes, label: str) -> tuple[np.ndarray, float, int]:
    # 1. Measure exact avg_fps & vis in snes9x (220 frames)
    def exec_core(core_path: Path, need_frame: bool) -> tuple[np.ndarray | None, float, int]:
        lib = ctypes.CDLL(str(core_path))
        pix_fmt, last_fr = [0], [None]
        raw_vars = {
            b"bsnes_gamma": b"100", b"bsnes_luminance": b"100", b"bsnes_saturation": b"100",
            b"bsnes_video_gamma": b"100", b"bsnes_video_luminance": b"100",
            b"bsnes_video_saturation": b"100", b"bsnes_gamma_ramp": b"OFF",
        }
        ENV = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
        VID = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
        AUD = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
        AUDB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
        POLL = ctypes.CFUNCTYPE(None)
        INP = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

        def on_env(cmd: int, data: int) -> bool:
            if cmd == 10 and data:
                pix_fmt[0] = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]
                return True
            if cmd == 3 and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
                return True
            if cmd in (9, 31) and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = b"/tmp"
                return True
            if cmd == 15 and data:
                v = ctypes.cast(data, ctypes.POINTER(RetroVar)).contents
                if v.key in raw_vars:
                    v.value = raw_vars[v.key]
                    return True
            if cmd == 17 and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = False
                return True
            return False

        def on_vid(data: int, w: int, h: int, pitch: int) -> None:
            if not data or not need_frame:
                return
            buf = np.ctypeslib.as_array(ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)), shape=(h, pitch))
            if pix_fmt[0] == 1:
                row = buf[:, : w * 4].reshape(h, w, 4)
                last_fr[0] = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2).copy()
            else:
                p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
                last_fr[0] = np.stack([((p16 >> 11) & 0x1F) << 3, ((p16 >> 5) & 0x3F) << 2, (p16 & 0x1F) << 3], axis=2).astype(np.uint8)

        btn = [0]
        cb = (ENV(on_env), VID(on_vid), AUD(lambda l, r: None), AUDB(lambda d, n: n), POLL(lambda: None),
              INP(lambda p, d, i, b: 1 if (p == 0 and d == 1 and i == 0 and (btn[0] & (1 << b))) else 0))
        lib.retro_set_environment(cb[0]); lib.retro_set_video_refresh(cb[1])
        lib.retro_set_audio_sample(cb[2]); lib.retro_set_audio_sample_batch(cb[3])
        lib.retro_set_input_poll(cb[4]); lib.retro_set_input_state(cb[5])
        lib.retro_init()
        tmp_sfc = OUT / "_tmp_ablation.sfc"
        tmp_sfc.write_bytes(rom_bytes)
        buf = ctypes.create_string_buffer(rom_bytes, len(rom_bytes))
        gi = RetroGameInfo(str(tmp_sfc).encode(), ctypes.cast(buf, ctypes.c_void_p), len(rom_bytes), None)
        assert lib.retro_load_game(ctypes.byref(gi))
        lib.retro_get_memory_data.restype = ctypes.c_void_p
        wram = lib.retro_get_memory_data(2) if not need_frame else None

        snap = None
        for f in range(180):
            # Fire slow 3D beam at f=25 so f=44 shows live approaching beam + 3/4 side lighting!
            btn[0] = 1 if (25 <= f <= 29) else 0
            lib.retro_run()
            if need_frame and f == 44 and last_fr[0] is not None:
                snap = last_fr[0].copy()

        avg_fps, vis = 0.0, 0
        if wram:
            raw = ctypes.string_at(wram, 0x30)
            vbl, gsu_f, lvbl, yaw, pitch, light, scan_y, vis, fps = struct.unpack_from("<HHHHhHHHH", raw, 0x10)
            avg_fps = gsu_f * 60.0 / max(1, vbl)
        lib.retro_unload_game()
        lib.retro_deinit()
        return snap, avg_fps, vis

    _, avg_fps, vis = exec_core(CORE_SNES9X, need_frame=False)
    snap, _, _ = exec_core(CORE_BSNES, need_frame=True)
    assert snap is not None
    print(f"[{label}] vis={vis:3d} | avg_fps={avg_fps:.2f}")
    return snap, avg_fps, vis


def main() -> None:
    base = BASE_SFC.read_bytes()
    specs = [
        ("A: Baseline (Gauss, 480, r<=3)",     "gauss",   "A",  3),
        ("C: Solid Disks (Super, 380, r<=3)",  "super",   "C",  3),
        ("E1: Solid Micro (Super, 580, r<=2)", "super",   "E1", 2),
        ("E2: Crystal Micro (Super, 580, r<=2)", "super", "E2", 2),
    ]
    grid = Image.new("RGB", (512, 448))
    draw = ImageDraw.Draw(grid)
    for idx, (label, smode, var, max_r) in enumerate(specs):
        rom = patch_rom(base, smode, var, max_r)
        snap, avg_fps, vis = run_variant(rom, label)
        ox, oy = (idx % 2) * 256, (idx // 2) * 224
        grid.paste(Image.fromarray(snap), (ox, oy))
        # Crisp dark banner at very bottom edge of each quadrant with variant label + exact FPS
        draw.rectangle([ox, oy + 210, ox + 255, oy + 223], fill=(8, 12, 20))
        draw.text((ox + 4, oy + 212), f"{label[:28]} | {avg_fps:.1f}fps", fill=(210, 245, 255))

    out_path = OUT / "ablation_2x2_bsnes.png"
    grid.save(out_path)
    tmp_sfc = OUT / "_tmp_ablation.sfc"
    if tmp_sfc.exists():
        tmp_sfc.unlink()
    print(f"Saved 4-way bsnes comparison -> {out_path}")


if __name__ == "__main__":
    main()
