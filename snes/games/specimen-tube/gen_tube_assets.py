#!/usr/bin/env python3
"""Generate SNES SuperFX 3DGS Specimen Containment Tube assets (Metroid-inspired Ceres Research Lab!):
  - Mode 3 8bpp (184x128 centered inside glass cylinder):
      * 20 hues x 8 REAL-TIME 3D directional lighting shades (160 CGRAM slots)
      * 48 live 60 FPS cyclic bioluminescent colors (meridian veins, scalloped rim, filament beads!)
      * 576 curated splats: 492-splat sculpted AURELIA-9 specimen + 84-splat 3 orbiting volumetric bio-orbs!
  - BG2 4bpp seamless 360-deg panoramic Ceres Research Lab room (scrolls 1:1 with 3D camera orbit!):
      * Unmistakable blazing Lab Skylight Floodlight Window at world_x=128 (synced 1:1 with real-time 3D light!)
      * Dark ribbed steel lab bulkheads, vertical pillars, warm amber/emerald diagnostic consoles, floor deck
  - OAM 4bpp Containment Cylinder hardware frame + Hardware Additive (Pal 4) curved glass reflections & scanner!
  - HDMA moody teal-slate laboratory ambient lighting gradient + biological jet-stroke & sine LUTs!
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(parents=True, exist_ok=True)

SPECIMEN_N = 580

BAYER4 = [
     0,  8,  2, 10,
    12,  4, 14,  6,
     3, 11,  1,  9,
    15,  7, 13,  5,
]


def build_super_stamp_luts() -> bytes:
    """Build custom 35,344 B flat-top Super-Gaussian stamp_luts.bin ($41:$7000..$FA0F):
      - Zero interior Bayer grain at op>=60 (crisp pixel-art-clean 3D shaded core, ribbons, rim, & golden spheres!)
      - Silky ordered glass veil at op=36..48 (translucent belly window letting the glowing inner heart shine through!)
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
                else:
                    u2 = d2 / r_eff2
                    g = max(0, min(64, int(round(64.0 * math.exp(-2.8 * (u2 * u2))))))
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
                        hit = True if (op >= 60 and g >= 44) else (((op * g) >> 8) > b)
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


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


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


# 20 Hue Bases -> 8 contiguous real-time 3D directional lighting shades each (shade 0=dark shadow -> 7=blazing specular!)
HUE_BASE_SLOTS = [16 + h * 8 for h in range(14)] + [144 + h * 8 for h in range(6)]
assert len(HUE_BASE_SLOTS) == 20

SPECIMEN_20_HUES = [
    # 0..5: Cohesive Translucent Liquid-Glass Dome (rich ocean-navy shadow -> lush ocean cyan -> creamy aqua highlight!)
    ((10, 22, 54),  (22, 74, 160),  (124, 212, 248)),  # 0: deep sapphire glass
    ((12, 28, 64),  (26, 102, 192), (148, 228, 252)),  # 1: cerulean glass
    ((14, 36, 72),  (32, 138, 216), (176, 242, 255)),  # 2: luminous aqua-teal glass
    ((18, 44, 80),  (48, 178, 236), (204, 248, 255)),  # 3: electric cyan glass
    ((22, 52, 88),  (74, 206, 248), (228, 252, 255)),  # 4: glossy crown highlight
    ((18, 22, 60),  (60, 78, 180),  (164, 198, 248)),  # 5: cool cobalt contour
    # 6..9: Translucent Scalloped Violet-Orchid Bell Margin (smoothly shaded from deep plum -> bright orchid!)
    ((22, 12, 48),  (80, 32, 144),  (188, 136, 248)),  # 6: deep violet margin
    ((28, 14, 56),  (116, 40, 176), (216, 158, 252)),  # 7: luminous orchid margin
    ((34, 16, 62),  (154, 46, 196), (236, 180, 255)),  # 8: rose-violet lip
    ((40, 20, 68),  (188, 64, 214), (248, 212, 255)),  # 9: pearl-orchid rim
    # 10..11: Deep Recessed Sub-Umbrella Inner Hollow Cavity (sells transparent 3D interior!)
    ((8, 10, 28),   (16, 14, 48),   (44, 34, 96)),     # 10: inner cavity deep shadow
    ((12, 14, 38),  (28, 22, 72),   (72, 54, 136)),    # 11: inner cavity rim
    # 12..14: Sculpted Warm Bioluminescent Metroid-Style Core/Nucleus floating inside dome!
    ((44, 12, 36),  (176, 32, 120), (252, 124, 200)),  # 12: deep crimson-rose lobe
    ((58, 18, 48),  (232, 64, 168), (255, 184, 232)),  # 13: glowing coral-magenta heart
    ((80, 36, 68),  (252, 148, 220),(255, 240, 252)),  # 14: blazing rose-white core
    # 15..16: Lush Continuous Silk Oral Ribbons (smoothly shaded translucent cyan-lavender!)
    ((18, 26, 58),  (74, 128, 214), (196, 236, 255)),  # 15: luminous ice-blue ribbon
    ((28, 20, 62),  (136, 88, 208), (224, 196, 252)),  # 16: orchid-pearl ribbon
    # 17..18: Tapered Glowing Ribbon Edges
    ((16, 32, 64),  (54, 164, 228), (192, 244, 255)),  # 17: aqua ribbon edge
    ((32, 22, 68),  (164, 100, 228),(236, 212, 255)),  # 18: lilac ribbon edge
    # 19: Solid Glossy Golden-Amber Orbiting Volumetric Spheres (warm bronze shadow -> blazing gold specular!)
    ((68, 42, 12),  (224, 156, 32), (255, 248, 196)),  # 19: golden-amber bio-orbs!
]


def build_20x8_palette() -> np.ndarray:
    """High-contrast sculptural Phong-like 8-level ramp: deep dramatic shadow (0-1), lush midtone (2-4), wet specular (5-7)!"""
    pal160 = np.zeros((160, 3), dtype=np.uint8)
    for h, (c_dark, c_mid, c_hi) in enumerate(SPECIMEN_20_HUES):
        d = np.array(c_dark, dtype=np.float32)
        m = np.array(c_mid, dtype=np.float32)
        hi = np.array(c_hi, dtype=np.float32)
        for s in range(8):
            t = s / 7.0
            if t < 0.57:
                u = (t / 0.57) ** 1.15
                col = d * (1.0 - u) + m * u
            else:
                u = ((t - 0.57) / 0.43) ** 1.25
                col = m * (1.0 - u) + hi * u
            pal160[h * 8 + s] = np.clip(np.round(col), 0, 255).astype(np.uint8)
    return pal160


def build_cyc_rings() -> tuple[list[tuple[int, int, int]], bytes]:
    """3 x 16-entry 60 FPS cyclic bioluminescent rings (CGRAM 208..255) + 192B doubled WRAM DMA table."""
    def make_ring(stops: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
        out = []
        n = len(stops)
        for i in range(16):
            u = (i / 16.0) * n
            k = int(u) % n
            f = u - int(u)
            c0, c1 = stops[k], stops[(k + 1) % n]
            out.append((
                int(round(c0[0] + (c1[0] - c0[0]) * f)),
                int(round(c0[1] + (c1[1] - c0[1]) * f)),
                int(round(c0[2] + (c1[2] - c0[2]) * f)),
            ))
        return out

    # Ring 1 (208..223): Electric aqua-white plasma streaming DOWN 8 curved meridian veins!
    r1 = make_ring([
        (28, 128, 212), (56, 208, 255), (188, 252, 255), (255, 255, 255),
        (132, 248, 255), (44, 180, 244), (24, 96, 188), (24, 96, 188),
    ])
    # Ring 2 (224..239): Ctenophore neon magenta-cyan shimmer circling 360-deg scalloped rim & heart!
    r2 = make_ring([
        (128, 28, 176), (228, 64, 224), (255, 176, 248), (255, 248, 255),
        (120, 240, 255), (56, 184, 248), (164, 40, 204), (112, 24, 156),
    ])
    # Ring 3 (240..255): Golden-emerald-cyan sparkle beads cascading down filaments & orbiting orbs!
    r3 = make_ring([
        (104, 168, 120), (88, 232, 212), (255, 228, 112), (255, 255, 228),
        (255, 164, 88), (144, 224, 176), (64, 196, 232), (84, 132, 168),
    ])

    buf = bytearray()
    for ring in (r1, r2, r3):
        words = [rgb888_to_bgr555(*c) for c in ring]
        for w in words + words:
            buf += struct.pack("<H", w)
    return (r1 + r2 + r3), bytes(buf)


def build_luts() -> tuple[bytes, bytes, bytes]:
    """Asymmetric serene underwater bell stroke LUT, coupled hover lift LUT, and 64-entry int8 sine LUT."""
    stroke = []
    surge = []
    for i in range(128):
        if i < 36:
            t = i / 36.0
            e = 0.5 - 0.5 * math.cos(t * math.pi)
            val = int(round(3600.0 - 8200.0 * e))  # graceful serene squeeze (+3600 -> -4600)
        else:
            t = (i - 36) / 92.0
            e = 0.5 - 0.5 * math.cos(t * math.pi)
            val = int(round(-4600.0 + 8200.0 * e))  # slow silky recovery flare
        stroke.append(val)
        s_ph = ((i - 20) % 128) / 128.0
        surge.append(int(round(620.0 * math.sin(s_ph * 2.0 * math.pi))))
    sin64 = [int(round(32.0 * math.sin(i * 2.0 * math.pi / 64.0))) for i in range(64)]
    return struct.pack("<128h", *stroke), struct.pack("<128h", *surge), struct.pack("<64b", *sin64)


def gen_specimen_aurelia(n: int = SPECIMEN_N) -> bytes:
    """580-splat Hybrid Crystal Micro Specimen (F 20 locked in bsnes, zero Bayer static!):
      - 264 outer glass dome splats (r=3 pinhole-free translucent glass veil + solid crown/veins!)
      -  48 scalloped orchid-violet rim splats (r=2 zero-grain solid-core!)
      -  84 dense warm magenta-coral inner heart splats (r=2 zero-grain solid-core shining THROUGH the glass bell!)
      - 108 continuous silk ribbon tentacles (4 x 27 crisp r=2 zero-grain micro-disks!)
      -  16 restrained 60 FPS pulsing bioluminescent pearls
      -  60 glossy golden-amber orbiting spheres (3 x 20 crisp r=2 zero-grain solid-core spheres!)
    """
    out: list[dict] = []
    ga = math.pi * (3.0 - math.sqrt(5.0))

    # 1a. Outer Translucent Crystal Glass Dome (264 splats, r=3 pinhole-free veil + solid crown & meridian veins!)
    for i in range(264):
        u = (i + 0.5) / 264.0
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
        # Solid zero-grain crown, rim edge, & 8 meridian veins; sheer translucent belly window reveals glowing heart!
        op = 64 if (u < 0.26 or u > 0.82 or rib > 0.72) else 40
        rad = int(840 - 80 * u) if op < 60 else int(740 - 60 * u)
        qbit = (0x10 << (int(((math.atan2(z, x) / (2.0 * math.pi)) + 1.125) * 4.0) & 3)) if (i % 5 in (1, 3) and u > 0.28) else 0
        out.append(dict(x=x, y=y, z=z, rad=rad, col=HUE_BASE_SLOTS[hue], op=op, part=0, sat=0, qbit=qbit))

    # 1b. Smooth Continuous Scalloped Orchid-Violet Rim Collar (48 splats, crisp r=2 zero-grain solid-core!)
    for i in range(48):
        th = (i / 48.0) * 2.0 * math.pi
        rib = math.cos(8.0 * th)
        r_ring = 8700.0 * (1.05 + 0.08 * rib)
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.96
        y = 1850.0 - 300.0 * rib
        hue = 8 if rib > 0 else 7
        qbit = (0x10 << (int(((math.atan2(z, x) / (2.0 * math.pi)) + 1.125) * 4.0) & 3)) if (i % 3 == 1) else 0
        out.append(dict(x=x, y=y, z=z, rad=640, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=0, qbit=qbit))

    # 2. Dense Sculpted Warm Magenta-Coral Bioluminescent Heart inside Hollow Bell (84 splats, r=2 zero-grain solid!)
    for i in range(84):
        t = (i + 0.5) / 84.0
        yu = 1.0 - 2.0 * t
        rr = math.sqrt(max(0.0, 1.0 - yu * yu))
        th = ga * i
        petal = 1.0 + 0.30 * math.sin(3.0 * th) * rr + 0.14 * math.cos(th) * rr
        layer = 0.42 + 0.58 * ((i % 4) / 3.0)
        cr = 4000.0 * layer * petal
        x = math.cos(th) * rr * cr + 420.0
        y = 2700.0 + yu * 2500.0 * layer
        z = math.sin(th) * rr * cr * 0.92
        hue = 14 if layer < 0.62 else (13 if yu > -0.15 else 12)
        out.append(dict(x=x, y=y, z=z, rad=620, col=HUE_BASE_SLOTS[hue], op=64, part=1, sat=0))

    # 3. Four Lush Continuous Tapered Silk Ribbon Tentacles (108 splats = 4 x 27 crisp r=2 zero-grain micro-disks!)
    arm_lengths = [6800.0, 7600.0, 6400.0, 7200.0]
    arm_radii = [3800.0, 4700.0, 4100.0, 5000.0]
    for arm in range(4):
        base_th = (arm / 4.0) * 2.0 * math.pi + 0.4
        L = arm_lengths[arm]
        R0 = arm_radii[arm]
        for sub in range(27):
            s = sub / 26.0
            helix = base_th + s * 2.35
            ruffle = math.sin(s * 9.5 + arm * 1.6) * (420.0 + 500.0 * s)
            r_arm = R0 * (1.0 - 0.32 * s) + ruffle
            x = math.cos(helix) * r_arm
            z = math.sin(helix) * r_arm * 0.94
            y = 1700.0 - s * L
            rad = int(560 - 160 * s)
            part = 2 + (arm & 1)
            hue = (15 if s < 0.55 else 17) if (arm % 2 == 0) else (16 if s < 0.55 else 18)
            out.append(dict(x=x, y=y, z=z, rad=rad, col=HUE_BASE_SLOTS[hue], op=64, part=part, sat=0))

    # 4. Restrained 60 FPS Bioluminescent Shimmer Pearls (16 splats: 8 inner heart ring + 8 glowing ribbon tips!)
    for k in range(8):
        ang = (k / 8.0) * 2.0 * math.pi
        x = math.cos(ang) * 2900.0 + 420.0
        z = math.sin(ang) * 2900.0
        y = 2600.0 + math.sin(ang * 2.0) * 420.0
        out.append(dict(x=x, y=y, z=z, rad=440, col=224 + ((k * 2) & 15), op=64, part=1, sat=0))
    for arm in range(4):
        base_th = (arm / 4.0) * 2.0 * math.pi + 0.4
        L = arm_lengths[arm]
        R0 = arm_radii[arm]
        for tip_j, s in enumerate((0.88, 1.0)):
            helix = base_th + s * 2.35
            ruffle = math.sin(s * 9.5 + arm * 1.6) * (420.0 + 500.0 * s)
            r_arm = R0 * (1.0 - 0.32 * s) + ruffle
            x = math.cos(helix) * r_arm
            z = math.sin(helix) * r_arm * 0.94
            y = 1700.0 - s * L
            out.append(dict(x=x, y=y, z=z, rad=440, col=240 + ((arm * 4 + tip_j * 3) & 15), op=64, part=2 + (arm & 1), sat=0))

    assert len(out) == 520

    # 5. THREE SOLID GLOSSY GOLDEN-AMBER ORBITING VOLUMETRIC SPHERES (60 splats = 3 x 20 crisp r=2 solid spheres!)
    for sat_idx in (1, 2, 3):
        for j in range(20):
            t = (j + 0.5) / 20.0
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * j + sat_idx * 2.1
            r_o = 1400.0
            x = math.cos(th) * rr * r_o
            y = yu * r_o
            z = math.sin(th) * rr * r_o
            out.append(dict(x=x, y=y, z=z, rad=580, col=HUE_BASE_SLOTS[19], op=64, part=0, sat=sat_idx))

    assert len(out) == n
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
    return bytes(buf)


def gen_cgram_and_hdma(pal160: np.ndarray, cyc48: list[tuple[int, int, int]]) -> tuple[bytes, bytes]:
    cgram = [0] * 256

    # --- CGRAM 0..15: BG2 4bpp Ceres Research Lab Panoramic Chamber ---
    bg2 = [
        (4, 10, 18),     # 0: backdrop (overridden per 4-lines by HDMA lab lighting!)
        (12, 20, 30),    # 1: dark lab bulkhead steel
        (22, 36, 50),    # 2: mid lab steel panel
        (38, 56, 74),    # 3: lit steel edge / bevel
        (68, 92, 114),   # 4: metallic specular rim
        (8, 14, 22),     # 5: deep pillar shadow
        (28, 44, 60),    # 6: vertical pillar body
        (96, 128, 152),  # 7: pillar metallic highlight
        (22, 72, 102),   # 8: LAB FLOODLIGHT WINDOW moody outer teal glow
        (56, 136, 172),  # 9: LAB FLOODLIGHT WINDOW luminous vertical skylight glass
        (116, 198, 224), # 10: LAB FLOODLIGHT WINDOW glowing center pane (doesn't wash out backlit jellyfish!)
        (148, 60, 16),   # 11: warm Metroid amber console dark
        (248, 152, 48),  # 12: warm Metroid amber status light
        (24, 116, 76),   # 13: bio-monitor emerald dark
        (88, 232, 160),  # 14: bio-monitor emerald waveform
        (184, 212, 232), # 15: crisp steel rivet glint
    ]
    for i, rgb in enumerate(bg2):
        cgram[i] = rgb888_to_bgr555(*rgb)

    # --- 160 Real-Time 3D-Shaded Specimen Colors + 48 Live 60 FPS Bioluminescent Colors ---
    for h in range(20):
        base = HUE_BASE_SLOTS[h]
        for s in range(8):
            r, g, b = pal160[h * 8 + s]
            cgram[base + s] = rgb888_to_bgr555(int(r), int(g), int(b))
    for i, rgb in enumerate(cyc48):
        cgram[208 + i] = rgb888_to_bgr555(*rgb)

    # --- CGRAM 128..143: OAM Pal 0 (Opaque Brushed-Steel Containment Caps, Pedestal, LEDs, HUD) ---
    oam0 = [
        (0, 0, 0),       # 0: transparent
        (8, 12, 20),     # 1: deep steel outline / seam
        (24, 34, 48),    # 2: dark brushed steel
        (48, 64, 84),    # 3: mid brushed steel
        (84, 108, 132),  # 4: light brushed steel
        (140, 168, 192), # 5: steel specular highlight
        (216, 236, 248), # 6: crisp metallic rim / HUD digits
        (24, 96, 124),   # 7: emitter housing dark cyan
        (68, 208, 240),  # 8: emitter glowing cyan ring
        (196, 248, 255), # 9: emitter hot core
        (140, 24, 24),   # 10: warning LED dim red
        (255, 64, 52),   # 11: warning LED bright red
        (248, 176, 48),  # 12: containment status amber
        (48, 224, 140),  # 13: bio-telemetry green
        (16, 22, 34),    # 14: recessed pedestal shadow
        (248, 252, 255), # 15: pure white glint
    ]
    for i, rgb in enumerate(oam0):
        cgram[128 + i] = rgb888_to_bgr555(*rgb)

    # --- CGRAM 192..207: OAM Pal 4 (SNES HARDWARE ADDITIVE COLOR MATH: Curved Glass Glare & Scanner!) ---
    # Subtle RGB values add smoothly over BOTH BG1 specimen & BG2 lab to create real translucent curved glass!
    oam4_glass = [
        (0, 0, 0),       # 0: transparent
        (8, 22, 32),     # 1: subtle glass wall tint
        (18, 44, 62),    # 2: curved glass soft reflection
        (36, 84, 112),   # 3: curved glass bright edge reflection
        (72, 136, 168),  # 4: crisp vertical glass specular streak
        (112, 184, 208), # 5: bright glass corner glint
        (16, 56, 68),    # 6: emitter volumetric cone soft glow
        (36, 108, 128),  # 7: emitter volumetric cone inner
        (48, 148, 184),  # 8: scanner laser halo
        (112, 224, 248), # 9: scanner laser bright core
        (200, 248, 255), # 10: scanner laser hot center
        (48, 32, 8),     # 11: subtle amber bounce reflection
        (96, 64, 16),    # 12: bright amber glint
        (20, 64, 48),    # 13: bio-fluid caustic glow
        (48, 128, 96),   # 14: caustic bright
        (168, 224, 244), # 15: pure glass highlight
    ]
    for i, rgb in enumerate(oam4_glass):
        cgram[192 + i] = rgb888_to_bgr555(*rgb)

    pal_bin = b"".join(struct.pack("<H", c) for c in cgram)

    # --- HDMA Ch 2 Backdrop Lighting Gradient (56 bands x 4 lines = 224 lines -> 281 B, padded 288 B!) ---
    # Dark Ceres ceiling -> luminous cyan-teal containment bay center -> deep moody steel deck!
    stops = [
        (4, 8, 14),     # y=0   ceiling dark
        (6, 14, 24),    # y=28  upper bulkhead
        (10, 26, 40),   # y=56  top of glass tube glow
        (14, 38, 56),   # y=104 luminous deep-teal bio-chamber center
        (12, 32, 48),   # y=152 lower glass glow
        (10, 20, 32),   # y=184 pedestal bay
        (6, 10, 18),    # y=224 floor deck dark
    ]
    hdma = bytearray()
    for i in range(56):
        u = (i / 55.0) * (len(stops) - 1)
        idx = min(len(stops) - 2, int(u))
        f = u - idx
        c0, c1 = stops[idx], stops[idx + 1]
        r = int(round(c0[0] + (c1[0] - c0[0]) * f))
        g = int(round(c0[1] + (c1[1] - c0[1]) * f))
        b = int(round(c0[2] + (c1[2] - c0[2]) * f))
        col = rgb888_to_bgr555(r, g, b)
        hdma += bytes([4, 0, 0, col & 0xFF, (col >> 8) & 0xFF])
    hdma.append(0)
    while len(hdma) < 288:
        hdma.append(0)
    return pal_bin, bytes(hdma)


def gen_bg2_lab_room() -> tuple[bytes, bytes]:
    """Build 32-tile (1,024 B) 4bpp Ceres Research Lab tileset + 32x32 seamless 360-deg panoramic tilemap!
    Key 3D landmark: tall blazing Lab Skylight Floodlight Window centered at col 14..17 (world_x = 128)!
    As you pivot 360-deg around the glass tube, this bright skylight scrolls seamlessly behind the specimen
    in exact 1:1 lockstep with the real-time 3D directional lighting on the jellyfish!
    """
    tiles: list[bytes] = []

    def mk_tile(fn) -> bytes:
        px = [[fn(x, y) for x in range(8)] for y in range(8)]
        return encode_4bpp_tile(px)

    # 0: transparent
    tiles.append(mk_tile(lambda x, y: 0))
    # 1: dark bulkhead wall panel w/ subtle seam
    tiles.append(mk_tile(lambda x, y: 2 if (x == 0 or y == 0) else (1 if (x < 7 and y < 7) else 0)))
    # 2: ribbed bulkhead wall w/ horizontal pipe conduit
    tiles.append(mk_tile(lambda x, y: 3 if y in (3, 4) else (2 if y in (2, 5) else 1)))
    # 3: structural vertical steel pillar (left half)
    tiles.append(mk_tile(lambda x, y: 5 if x < 2 else (6 if x < 6 else 7)))
    # 4: structural vertical steel pillar (right half)
    tiles.append(mk_tile(lambda x, y: 4 if x < 2 else (6 if x < 6 else 5)))
    # 5: ceiling girder beam
    tiles.append(mk_tile(lambda x, y: 5 if y in (0, 7) else (4 if y == 1 else (3 if ((x + y) & 3) == 0 else 2))))
    # 6: ceiling girder bottom trim w/ amber warning chevron
    tiles.append(mk_tile(lambda x, y: 12 if (y in (5, 6) and (x & 4)) else (11 if y in (5, 6) else (3 if y == 4 else 2))))
    # 7: LAB SKYLIGHT FLOODLIGHT — left frame & soft cyan atmospheric edge
    tiles.append(mk_tile(lambda x, y: 5 if x < 2 else (4 if x == 2 else (8 if x < 6 else 9))))
    # 8: LAB SKYLIGHT FLOODLIGHT — moody vertical observation bay glass w/ subtle mullion!
    tiles.append(mk_tile(lambda x, y: 8 if (x == 0 or y == 0) else (10 if (2 <= x <= 5 and y >= 2) else 9)))
    # 9: LAB SKYLIGHT FLOODLIGHT — right frame & soft cyan atmospheric edge
    tiles.append(mk_tile(lambda x, y: 5 if x > 5 else (4 if x == 5 else (8 if x > 1 else 9))))
    # 10: LAB SKYLIGHT FLOODLIGHT — top/bottom illuminated soft spill
    tiles.append(mk_tile(lambda x, y: 8 if y in (2, 3, 4, 5) else (3 if y in (1, 6) else 1)))
    # 11: diagnostic wall console — glowing emerald ECG bio-waveform screen!
    tiles.append(mk_tile(lambda x, y: 3 if (x in (0, 7) or y in (0, 7)) else (14 if (y == 3 + int(round(1.6 * math.sin(x * 1.1)))) else 13)))
    # 12: diagnostic wall console — glowing Metroid amber readout bars!
    tiles.append(mk_tile(lambda x, y: 3 if (x in (0, 7) or y in (0, 7)) else (12 if (y in (2, 4, 5) and x < (6 if y == 2 else 4)) else 11)))
    # 13: lab floor deck top lip
    tiles.append(mk_tile(lambda x, y: 7 if y == 0 else (4 if y == 1 else (3 if y == 2 else (2 if x == 0 else 1)))))
    # 14: lab floor deck perspective grid tile
    tiles.append(mk_tile(lambda x, y: 3 if (y == 0 or x == 0) else (2 if y == 4 else 1)))
    # 15: wall vertical conduit pipe w/ metallic glint
    tiles.append(mk_tile(lambda x, y: 7 if x == 3 else (3 if x in (2, 4) else (5 if x in (1, 5) else 1))))

    assert len(tiles) == 16
    tiles_bin = b"".join(tiles)  # 16 x 32 = 512 B!

    # Build 32x32 panoramic BG2 tilemap (cols 0..31 wrap seamlessly 360 degrees!)
    tmap = bytearray()
    for row in range(32):
        for col in range(32):
            tid = 0
            if row <= 1:
                tid = 5
            elif row == 2:
                tid = 6 if (col % 8 in (3, 4)) else 5
            elif row >= 24 and row <= 27:
                tid = 13 if row == 24 else 14
            elif row >= 28:
                tid = 1
            else:
                # Main panoramic chamber walls (rows 3..23)
                if col in (0, 8, 23, 30):
                    tid = 3
                elif col in (1, 9, 24, 31):
                    tid = 4
                elif col == 13 and 4 <= row <= 22:
                    tid = 7  # Bright 3D Lab Floodlight left edge!
                elif col in (14, 15, 16, 17) and 4 <= row <= 22:
                    tid = 8  # Blazing 3D Lab Floodlight core (centered at col 15.5 -> world_x = 128)!
                elif col == 18 and 4 <= row <= 22:
                    tid = 9  # Bright 3D Lab Floodlight right edge!
                elif col in (13, 14, 15, 16, 17, 18) and row in (3, 23):
                    tid = 10
                elif col in (4, 5) and row in (10, 11):
                    tid = 11 if col == 4 else 12  # Left bay bio-console!
                elif col in (26, 27) and row in (10, 11):
                    tid = 12 if col == 26 else 11  # Right bay bio-console!
                elif col in (2, 7, 11, 20, 25, 29):
                    tid = 15  # Vertical steel conduit pipes
                elif row in (7, 15, 21):
                    tid = 2   # Horizontal wall rib
                else:
                    tid = 1 if ((row + col) & 1) == 0 else 0  # Clean dark recesses let HDMA ambient breathe!
            tmap += struct.pack("<H", tid)
    return tiles_bin, bytes(tmap)


def gen_oam_tube_sprites() -> bytes:
    """Build 128 4bpp OAM tiles (4,096 B) for the Metroid Glass Containment Tube:
      - Brushed-steel top containment cap (left curve, center collar, right curve) + glowing cyan emitter!
      - Brushed-steel bottom containment pedestal (left curve, center collar, right curve) + glowing base!
      - Hardware Additive (Pal 4) curved vertical glass reflection strips (left & right cylinder walls!)
      - Hardware Additive (Pal 4) horizontal laser containment scanner bar & soft overhead light cone!
      - Crisp minimal OAM HUD digits (0-9, F, Y, L, G) & tiny blinking status LEDs!
    """
    tiles = [bytes(32)] * 128

    def place16(row_blk: int, col_blk: int, art: list[str], cmap: dict[str, int]) -> None:
        base = (row_blk * 2) * 16 + col_blk * 2
        for ty in range(2):
            for tx in range(2):
                px = [[cmap.get(art[ty * 8 + y][tx * 8 + x], 0) for x in range(8)] for y in range(8)]
                tiles[base + ty * 16 + tx] = encode_4bpp_tile(px)

    c0 = {".": 0, "k": 1, "d": 2, "m": 3, "l": 4, "h": 5, "w": 6, "e": 7, "c": 8, "C": 9, "r": 10, "R": 11, "a": 12, "g": 13, "s": 14, "W": 15}
    c4 = {".": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "a": 10, "b": 11, "c": 12, "d": 13, "e": 14, "f": 15}

    # $00 (Pal 0): 3D Elliptical Top Containment Cap — Left Curved Cylinder Arch (16x16)
    cap_top_l = [
        "........kkkkkkkk",
        ".....kkkdddddddd",
        "...kkdddmmmmmmmm",
        "..kddmllhhhhhhhh",
        ".kdmllhhwwwwwwww",
        "kdlhhmmmmmmmmmmm",
        "kdmddsssssssssss",
        "kdmddkdddkdddddd",
        "kdmllhllhklhhhhh",
        "kdmddddddkdddddd",
        ".keeeeeeeeeeeeee",
        "..kkcccccccccccc",
        "....kCCCCCCCCCCC",
        ".....kkccccccccc",
        ".......kkkkkkkkk",
        "................",
    ]
    # $02 (Pal 0): 3D Elliptical Top Containment Cap — Center Curved Steel Collar w/ Recessed Lip (16x16)
    cap_top_c = [
        "kkkkkkkkkkkkkkkk",
        "dddddddddddddddd",
        "mmmmmmmmmmmmmmmm",
        "hhhhhhhhhhhhhhhh",
        "wwwwwwwwwwwwwwww",
        "mmmmmmmmmmmmmmmm",
        "ssssssssssssssss",
        "dddddddkdddddddd",
        "hhhhhhhkhhhhhhhh",
        "dddddddkdddddddd",
        "eeeeeeeeeeeeeeee",
        "cccccccccccccccc",
        "CCCCCCCCCCCCCCCC",
        "cccccccccccccccc",
        "kkkkkkkkkkkkkkkk",
        "................",
    ]
    # $04 (Pal 0): 3D Elliptical Top Containment Cap — Right Curved Cylinder Arch (16x16)
    cap_top_r = [row[::-1] for row in cap_top_l]

    # $06 (Pal 0): 3D Elliptical Bottom Pedestal — Left Curved Cylinder Arch (16x16)
    cap_bot_l = [
        ".......kkkkkkkkk",
        ".....kkccccccccc",
        "....kCCCCCCCCCCC",
        "..kkcccccccccccc",
        ".keeeeeeeeeeeeee",
        "kdmddddddkdddddd",
        "kdmllhhhhkhhhhhh",
        "kdmddddddkdddddd",
        "kdmddsssssssssss",
        "kdlhhmmmmmmmmmmm",
        ".kdmllhhwwwwwwww",
        "..kddmllhhhhhhhh",
        "...kkdddmmmmmmmm",
        ".....kkkdddddddd",
        "........kkkkkkkk",
        "................",
    ]
    # $08 (Pal 0): 3D Elliptical Bottom Pedestal — Center Curved Base w/ Inner Cyan Seal (16x16)
    cap_bot_c = [
        "kkkkkkkkkkkkkkkk",
        "cccccccccccccccc",
        "CCCCCCCCCCCCCCCC",
        "cccccccccccccccc",
        "eeeeeeeeeeeeeeee",
        "dddddddkdddddddd",
        "hhhhhhhkhhhhhhhh",
        "dddddddkdddddddd",
        "ssssssssssssssss",
        "mmmmmmmmmmmmmmmm",
        "wwwwwwwwwwwwwwww",
        "hhhhhhhhhhhhhhhh",
        "mmmmmmmmmmmmmmmm",
        "dddddddddddddddd",
        "kkkkkkkkkkkkkkkk",
        "................",
    ]
    # $0A (Pal 0): 3D Elliptical Bottom Pedestal — Right Curved Cylinder Arch (16x16)
    cap_bot_r = [row[::-1] for row in cap_bot_l]

    # $0C (Pal 4 Additive Glow): Curved Glass Cylinder Left Wall Reflection Strip (16x16, seamless vertical tile!)
    glass_l = [
        "..123453211.....",
        "..123453211.....",
        "..123443211.....",
        "..123453211.....",
        "..123453211.....",
        "..123443211.....",
        "..123453211.....",
        "..12345321121...",
        "..123443211.....",
        "..123453211.....",
        "..123453211.....",
        "..123443211.....",
        "..123453211.....",
        "..123453211.....",
        "..123443211.....",
        "..123453211.....",
    ]
    # $0E (Pal 4 Additive Glow): Curved Glass Cylinder Right Wall Reflection Strip (16x16, softer rim bounce!)
    glass_r = [
        ".......11234321.",
        ".......11234321.",
        ".......11233321.",
        ".......11234321.",
        ".......11234321.",
        ".......11233321.",
        ".......11234321.",
        ".....1211234321.",
        ".......11233321.",
        ".......11234321.",
        ".......11234321.",
        ".......11233321.",
        ".......11234321.",
        ".......11234321.",
        ".......11233321.",
        ".......11234321.",
    ]

    # $20 (Pal 4 Additive Glow): Sleek Continuous Containment Liquid Rim Glow (16x16, tiles cleanly across tube!)
    cone_glow = [
        "7777777777777777",
        "7777777777777777",
        "6666666666666666",
        "6666666666666666",
        "1666666666666661",
        "1111111111111111",
        "1111111111111111",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]

    # $22 (Pal 4 Additive Glow): Horizontal Containment Laser Scanner Beam (16x16)
    scanner_bar = [
        "................",
        "................",
        "................",
        "................",
        "8888888888888888",
        "9999999999999999",
        "aaaaaaaaaaaaaaaa",
        "aaaaaaaaaaaaaaaa",
        "9999999999999999",
        "8888888888888888",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]

    # $24 (Pal 0 Opaque Steel): Heavy Vertical Ceiling / Floor Anchor Strut Column (16x16)
    glass_tick = [
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kkkkkkkkkkkkk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kkkkkkkkkkkkk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
        "..kddmllhhwmddk.",
    ]

    # $26 (Pal 0): Blinking Containment Warning LEDs (16x16)
    led_blink = [
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "......kRRk......",
        ".....kRWRRk.....",
        "......kRRk......",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]

    # $28 (Pal 4 Additive): Orbiting FRONT Curved Glass Calibration Rib (Pri 3 — crisp gleams IN FRONT OF jellyfish!)
    glass_rib_front = [
        ".......243......",
        ".......132......",
        ".......121......",
        ".......121......",
        ".....1234321....",
        ".......121......",
        ".......121......",
        ".......132......",
        ".......243......",
        ".......132......",
        ".......121......",
        ".......121......",
        ".....1234321....",
        ".......121......",
        ".......121......",
        ".......132......",
    ]
    # $2A (Pal 4 Additive): Orbiting BACK Curved Glass Calibration Rib (Pri 2 — glides BEHIND jellyfish!)
    glass_rib_back = [
        ".......121......",
        ".......11.......",
        ".......11.......",
        ".......11.......",
        "......12321.....",
        ".......11.......",
        ".......11.......",
        ".......11.......",
        ".......121......",
        ".......11.......",
        ".......11.......",
        ".......11.......",
        "......12321.....",
        ".......11.......",
        ".......11.......",
        ".......11.......",
    ]
    # $2C (Pal 4 Additive): Convex Glass Skylight Reflection Band (glides across curved glass synced to skylight!)
    skylight_glare = [
        "..11223332211...",
        "..11223332211...",
        "..11223332211...",
        "..11222322211...",
        "..11223332211...",
        "..11223332211...",
        "..11223332211...",
        "..11222322211...",
        "..11223332211...",
        "..11223332211...",
        "..11223332211...",
        "..11222322211...",
        "..11223332211...",
        "..11223332211...",
        "..11223332211...",
        "..11222322211...",
    ]
    # $2E (Pal 4 Additive): Near-Glass Converging 3D Player Plasma Bolt (16x16)
    plasma_bolt_16 = [
        "................",
        "......8888......",
        "....88999988....",
        "...899aaaa998...",
        "..89aaaffaa98...",
        "..89aaffffaa98..",
        ".89aaffffffaa98.",
        ".89aaffffffaa98.",
        ".89aaffffffaa98.",
        ".89aaffffffaa98.",
        "..89aaffffaa98..",
        "..89aaaffaa98...",
        "...899aaaa998...",
        "....88999988....",
        "......8888......",
        "................",
    ]
    # $40 (Pal 0 Opaque): Close-Range Outgoing 3D Boss Plasma Fireball (16x16 — zooms toward glass wall!)
    boss_orb_16 = [
        ".....rrrrrr.....",
        "...rrRRRRRRrr...",
        "..rRRaWWWWaRRr..",
        ".rRRaWWWWWWaRRr.",
        ".rRaWWWWWWRaRRr.",
        "rRRaWWWWWWWWaRRr",
        "rRaWWWWWWWWWWaRr",
        "rRaWWWWWWWWWWaRr",
        "rRaWWWWWWWWWWaRr",
        "rRaWWWWWWWWWWaRr",
        "rRRaWWWWWWWWaRRr",
        ".rRaWWWWWWRaRRr.",
        ".rRRaWWWWWWaRRr.",
        "..rRRaWWWWaRRr..",
        "...rrRRRRRRrr...",
        ".....rrrrrr.....",
    ]
    # $42 (Pal 4 Additive): 3D Surface Impact Flare Burst (16x16)
    hit_burst_16 = [
        ".......8........",
        ".......9........",
        "..8....a....8...",
        "...9..afa..9....",
        "....aafafaa.....",
        "....afffffa.....",
        "..8aafffffaa8...",
        "89afffffffff98..",
        "..8aafffffaa8...",
        "....afffffa.....",
        "....aafafaa.....",
        "...9..afa..9....",
        "..8....a....8...",
        ".......9........",
        ".......8........",
        "................",
    ]

    place16(0, 0, cap_top_l, c0)
    place16(0, 1, cap_top_c, c0)
    place16(0, 2, cap_top_r, c0)
    place16(0, 3, cap_bot_l, c0)
    place16(0, 4, cap_bot_c, c0)
    place16(0, 5, cap_bot_r, c0)
    place16(0, 6, glass_l, c4)
    place16(0, 7, glass_r, c4)

    place16(1, 0, cone_glow, c4)
    place16(1, 1, scanner_bar, c4)
    place16(1, 2, glass_tick, c0)
    place16(1, 3, led_blink, c0)
    place16(1, 4, glass_rib_front, c4)
    place16(1, 5, glass_rib_back, c4)
    place16(1, 6, skylight_glare, c4)
    place16(1, 7, plasma_bolt_16, c4)

    place16(2, 0, boss_orb_16, c0)
    place16(2, 1, hit_burst_16, c4)

    # Compact 8x8 3D cylinder & combat sprites ($44..$4D)
    def place8(tid: int, art: list[str], cmap: dict[str, int]) -> None:
        tiles[tid] = encode_4bpp_tile([[cmap.get(art[y][x], 0) for x in range(8)] for y in range(8)])

    # $44 (Pal 4 Additive): 3D Aiming Reticle Top-Left Corner (H/V-flip -> all 4 corners!)
    place8(0x44, [
        "99999...",
        "9a888...",
        "98......",
        "98......",
        "98......",
        "........",
        "........",
        "........",
    ], c4)
    # $45 (Pal 4 Additive): Deep-Tank Small Converging Plasma Bolt (8x8)
    place8(0x45, [
        "..8998..",
        ".89aa98.",
        "89affa98",
        "9affffa9",
        "9affffa9",
        "89affa98",
        ".89aa98.",
        "..8998..",
    ], c4)
    # $46 (Pal 0): Far Deep-Tank Small Outgoing Boss Energy Orb (8x8)
    place8(0x46, [
        "..rrrr..",
        ".rRRRRr.",
        "rRaWWaRr",
        "rRWWWWrr",
        "rRWWWWrr",
        "rRaWWaRr",
        ".rRRRRr.",
        "..rrrr..",
    ], c0)
    # $47 (Pal 0): Orbiting 3D Cylinder Collar Status LED / Rivet (8x8)
    place8(0x47, [
        "........",
        "..kkkk..",
        ".kcaack.",
        ".kaWWak.",
        ".kcaack.",
        "..kkkk..",
        "........",
        "........",
    ], c0)
    # $48 (Pal 4 Additive): Rising 3D Containment Fluid Micro-Bubble (8x8)
    place8(0x48, [
        "........",
        "...23...",
        "..2452..",
        "..3212..",
        "...22...",
        "........",
        "........",
        "........",
    ], c4)
    # $49 (Pal 0): Diegetic Specimen HP Bar Segment (Full)
    place8(0x49, [
        "........",
        "kkkkkkkk",
        "kCCCCCCk",
        "kcccccck",
        "kcccccck",
        "keeeeeek",
        "kkkkkkkk",
        "........",
    ], c0)
    # $4A (Pal 0): Diegetic Specimen HP Bar Segment (Empty)
    place8(0x4A, [
        "........",
        "kkkkkkkk",
        "kssssssk",
        "kssssssk",
        "kssssssk",
        "kssssssk",
        "kkkkkkkk",
        "........",
    ], c0)
    # $4B (Pal 0): Intact Golden Shield Orb Status Pip
    place8(0x4B, [
        "..kkkk..",
        ".kkaaak.",
        "kaWWWWak",
        "kaWWWWak",
        "kaaaaaak",
        ".kkaaak.",
        "..kkkk..",
        "........",
    ], c0)
    # $4C (Pal 0): Shattered Shield Orb Slot
    place8(0x4C, [
        "..kkkk..",
        ".kksskk.",
        "ksddddsk",
        "ksddddsk",
        "kssssssk",
        ".kksskk.",
        "..kkkk..",
        "........",
    ], c0)
    # $4D (Pal 0): Golden Lock-On Reticle Top-Left Corner (lights up gold when target is in sights!)
    place8(0x4D, [
        "aaaaa...",
        "aWWaa...",
        "aa......",
        "aa......",
        "aa......",
        "........",
        "........",
        "........",
    ], c0)

    # Row 6 ($60..$6E): Crisp minimal 8x8 OAM HUD digits & labels (Pal 0)
    font5x7 = {
        "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
        "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
        "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
        "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
        "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
        "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
        "6": ["01110", "10000", "11110", "10001", "10001", "10001", "01110"],
        "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
        "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
        "9": ["01110", "10001", "10001", "01111", "00001", "00010", "11100"],
        "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
        "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
        "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
        "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
        "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    }
    for idx, ch in enumerate("0123456789FLYSP"):
        px = [[0] * 8 for _ in range(8)]
        rows = font5x7[ch]
        for y in range(7):
            for x in range(5):
                if rows[y][x] == "1":
                    px[y][x + 1] = 6
                    if y + 1 < 8 and px[y + 1][x + 2] == 0:
                        px[y + 1][x + 2] = 1
        tiles[96 + idx] = encode_4bpp_tile(px)

    return b"".join(tiles)


def main() -> None:
    pal160 = build_20x8_palette()
    cyc48, cyc_bin = build_cyc_rings()
    bell_stroke_bin, bell_surge_bin, sin64_bin = build_luts()
    pal_bin, hdma_lab = gen_cgram_and_hdma(pal160, cyc48)
    bg2_tiles, bg2_map = gen_bg2_lab_room()
    oam_tiles = gen_oam_tube_sprites()
    specimen_bin = gen_specimen_aurelia(SPECIMEN_N)

    bank42 = bytearray(8192)
    bank42[: len(specimen_bin)] = specimen_bin

    (OUT / "palette.bin").write_bytes(pal_bin)
    (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
    (OUT / "hdma_lab.bin").write_bytes(hdma_lab)
    (OUT / "bell_stroke_lut.bin").write_bytes(bell_stroke_bin)
    (OUT / "bell_surge_lut.bin").write_bytes(bell_surge_bin)
    (OUT / "sin64_lut.bin").write_bytes(sin64_bin)
    (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
    (OUT / "bg2_map.bin").write_bytes(bg2_map)
    (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
    (OUT / "specimen_bank42.bin").write_bytes(bytes(bank42))
    (OUT / "stamp_luts.bin").write_bytes(build_super_stamp_luts())
    print(f"Generated Ceres Lab Specimen Tube assets: {SPECIMEN_N} splats (520 specimen + 60 orbs), Super-Gaussian zero-grain stamps!")


if __name__ == "__main__":
    main()
