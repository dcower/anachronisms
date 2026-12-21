#!/usr/bin/env python3
"""Generate SNES SuperFX 3DGS assets for PHANTOM TITAN (Andross/Metroid-inspired 3D Skull Boss + Twin Hands):
  - Analytical 3D SDF Sculpt with true surface normals & baked cavity ambient occlusion:
      * 340-splat Biomechanical Skull Cranium (recessed eye sockets, blazing ruby optics, brow ridge,
        high cheekbones, sculpted nasal bridge, swept-back cyber-horns, upper fangs, rear exposed brain!)
      *  80-splat Articulated 3D Lower Jaw + Fangs + Inner Molten Throat (drops wide open to roar/fire!)
      * 160-splat Twin Independent 3D Clawed Gauntlet Hands (2 x 80, glowing palm cores — weave & lunge in 3D!)
  - Cinematic chiaroscuro palette: Obsidian-Slate, Weathered Ivory-Silver Bone, Burnished Bronze, Blazing Ruby & Molten Gold!
  - Flat-top Super-Gaussian zero-grain stamp_luts.bin (35,344 B) for crisp, solid, zero-static 3D shading!
  - Run with `--preview` to render a fast 2x2 angle + animation verification grid (Front, 3/4, Profile, Open-Jaw Lunge)!
"""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(parents=True, exist_ok=True)

SPEC_N = 340
JAW_N = 80
HAND_N = 80
TOTAL_N = SPEC_N + JAW_N + HAND_N * 2  # 580 splats!

BAYER4 = [
     0,  8,  2, 10,
    12,  4, 14,  6,
     3, 11,  1,  9,
    15,  7, 13,  5,
]

# 20 Hue Slots x 8 Real-Time Chiaroscuro Lighting Shades (160 CGRAM entries: 16..127 and 144..191)
HUE_BASE_SLOTS = [16 + h * 8 for h in range(14)] + [144 + h * 8 for h in range(6)]
assert len(HUE_BASE_SLOTS) == 20

TITAN_20_HUES = [
    # 0..5: Sculpted Bone-Ivory / Weathered Pale Titanium Skull (deep chiaroscuro slate -> pale ivory-white specular!)
    ((5, 5, 10),     (26, 26, 38),    (72, 74, 96)),     # 0: deep orbital cavity / recess shadow
    ((10, 10, 18),   (56, 56, 72),    (138, 140, 162)),  # 1: cool gunmetal-bone shadow
    ((16, 15, 22),   (94, 90, 104),   (194, 190, 204)),  # 2: mid weathered skull bone
    ((22, 20, 26),   (132, 126, 134), (232, 226, 224)),  # 3: lit ivory-silver skull plate
    ((28, 25, 28),   (168, 158, 154), (252, 246, 236)),  # 4: high cheek / brow / nasal ridge
    ((34, 30, 32),   (196, 186, 174), (255, 255, 248)),  # 5: razor specular fang / brow crest
    # 6..9: Burnished Dark Bronze / Obsidian Cyber-Crown, Horns & Temple Plates
    ((8, 6, 8),      (48, 32, 24),    (124, 86, 54)),    # 6: dark iron-bronze horn base
    ((14, 9, 8),     (82, 52, 30),    (184, 126, 72)),   # 7: burnished bronze cyber-crest
    ((20, 13, 10),   (120, 76, 38),   (228, 168, 96)),   # 8: gilded temple ridge
    ((28, 18, 12),   (156, 104, 48),  (255, 212, 132)),  # 9: bright antique gold accent
    # 10..12: Piercing Glowing Ruby-Crimson Optic Cores & Palm Eyes (self-luminous even in shadow!)
    ((72, 6, 14),    (196, 18, 36),   (255, 96, 92)),    # 10: deep blood-ruby rim
    ((128, 12, 20),  (248, 36, 44),   (255, 168, 128)),  # 11: blazing scarlet eye core
    ((192, 48, 32),  (255, 124, 68),  (255, 252, 224)),  # 12: incandescent pupil spark
    # 13..15: Molten Inner Throat / Exposed Rear Biomechanical Brain
    ((56, 10, 8),    (168, 38, 18),   (255, 132, 48)),   # 13: dark ember throat/brain
    ((108, 28, 10),  (244, 92, 24),   (255, 212, 112)),  # 14: molten orange-gold neural core
    ((176, 88, 24),  (255, 188, 68),  (255, 255, 232)),  # 15: blinding solar-plasma center
    # 16..18: Articulated Cyber-Skeletal Gauntlet Hands (cool dark gunmetal -> brushed silver claws!)
    ((8, 10, 16),    (46, 54, 70),    (118, 132, 156)),  # 16: dark steel gauntlet palm
    ((14, 16, 24),   (86, 96, 116),   (188, 200, 222)),  # 17: brushed steel knuckles/fingers
    ((22, 24, 32),   (134, 144, 164), (242, 248, 255)),  # 18: razor silver claw tips
    # 19: Blazing Molten-Gold Energy Accent (charging claws / crown conduits)
    ((64, 32, 10),   (232, 144, 28),  (255, 248, 188)),  # 19: blazing molten gold
]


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


def build_20x8_palette() -> np.ndarray:
    """High-contrast chiaroscuro 8-shade ramp: deep dramatic obsidian shadows (0-1) -> razor highlights (6-7)!"""
    pal160 = np.zeros((160, 3), dtype=np.uint8)
    for h, (c_dark, c_mid, c_hi) in enumerate(TITAN_20_HUES):
        d = np.array(c_dark, dtype=np.float32)
        m = np.array(c_mid, dtype=np.float32)
        hi = np.array(c_hi, dtype=np.float32)
        for s in range(8):
            t = s / 7.0
            if t < 0.55:
                u = (t / 0.55) ** 1.15
                col = d * (1.0 - u) + m * u
            else:
                u = ((t - 0.55) / 0.45) ** 1.2
                col = m * (1.0 - u) + hi * u
            pal160[h * 8 + s] = np.clip(np.round(col), 0, 255).astype(np.uint8)
    return pal160


def build_cyc_rings() -> tuple[list[tuple[int, int, int]], bytes]:
    """3 x 16-entry 60 FPS cyclic molten/crimson neural energy rings (CGRAM 208..255)."""
    def make_ring(stops: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
        out = []
        n = len(stops)
        for i in range(16):
            u = (i / 16.0) * n
            k = int(u) % n
            f = u - int(u)
            c0, c1 = stops[k], stops[(k + 1) % n]
            out.append(tuple(int(round(c0[c] + (c1[c] - c0[c]) * f)) for c in range(3)))
        return out

    # Ring 1 (208..223): Blazing Ruby-Crimson Eye Pulse
    r1 = make_ring([(140, 12, 20), (240, 28, 36), (255, 132, 68), (255, 240, 192), (255, 92, 44), (188, 16, 26)])
    # Ring 2 (224..239): Molten Gold-Orange Inner Throat / Brain Reactor
    r2 = make_ring([(120, 24, 8), (228, 76, 18), (255, 176, 48), (255, 252, 212), (255, 140, 36), (168, 42, 12)])
    # Ring 3 (240..255): Subtle Steel-Amber Conduit Spark
    r3 = make_ring([(84, 40, 14), (176, 88, 28), (248, 184, 72), (255, 236, 164), (192, 108, 36), (96, 48, 18)])

    buf = bytearray()
    for ring in (r1, r2, r3):
        words = [rgb888_to_bgr555(*c) for c in ring]
        for w in words + words:
            buf += struct.pack("<H", w)
    return (r1 + r2 + r3), bytes(buf)


def build_super_stamp_luts() -> bytes:
    """Silky-feathered Super-Gaussian stamp LUTs ($41:$7000..$FA0F, 35,344 B):
    Solid noise-free inner core (g>=52) + soft 1-px Bayer feathered rim -> kills BOTH static fuzz AND fish-scale Z-popping!"""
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
                    g = max(0, min(64, int(round(64.0 * math.exp(-2.4 * (u2 ** 1.5))))))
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


# ============================================================================
# ANALYTICAL 3D SDF SCULPTING HELPERS (Coordinate frame: +X=right, +Y=up, -Z=FRONT toward camera!)
# ============================================================================
def smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def smax(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    return -smin(-a, -b, k)


def sd_ellipsoid(p: np.ndarray, c: tuple[float, float, float], r: tuple[float, float, float]) -> np.ndarray:
    q = p - np.array(c, dtype=np.float32)
    rv = np.array(r, dtype=np.float32)
    k0 = np.linalg.norm(q / rv, axis=-1)
    k1 = np.linalg.norm(q / (rv * rv), axis=-1) + 1e-6
    return k0 * (k0 - 1.0) / k1


def sd_capsule(p: np.ndarray, a: tuple[float, float, float], b: tuple[float, float, float], r0: float, r1: float) -> np.ndarray:
    av = np.array(a, dtype=np.float32)
    bv = np.array(b, dtype=np.float32)
    pa = p - av
    ba = bv - av
    h = np.clip(np.sum(pa * ba, axis=-1) / (float(np.dot(ba, ba)) + 1e-6), 0.0, 1.0)
    rad = r0 + (r1 - r0) * h
    return np.linalg.norm(pa - ba * h[..., None], axis=-1) - rad


def sdf_skull_cranium(p: np.ndarray) -> np.ndarray:
    """Fierce, crisp, high-relief biomechanical Titan Skull in normalized units [-1.4..1.4]:
      - Front face is -Z (facing camera at yaw=0!)
      - Menacing angled V-shaped overhanging brow ridge, deep recessed eye sockets,
        clean high cheekbones, sharp nasal bridge, hollow inverted-V nose cavity,
        and sculpted elongated cranium (horns & fangs added explicitly for 100% solid density!).
    """
    ps = p.copy()
    ps[..., 0] = np.abs(ps[..., 0])

    # 1. Clean elongated sculpted cranium dome (deeper front-to-back -> unmistakable 3D side profile!)
    d_cran = sd_ellipsoid(ps, (0.0, 0.34, 0.16), (0.78, 0.76, 0.94))
    # 2. Chiseled facial maxilla & upper jaw mass (-Z front!)
    d_face = sd_ellipsoid(ps, (0.0, -0.10, -0.44), (0.60, 0.52, 0.54))
    d = smin(d_cran, d_face, 0.16)

    # 3. Fierce Angled V-Shaped Overhanging Brow Ridge (dips low between eyes, sweeps high at temples!)
    d_brow = sd_capsule(ps, (0.06, 0.24, -0.88), (0.68, 0.44, -0.58), 0.16, 0.15)
    d = smin(d, d_brow, 0.10)

    # 4. Crisp High Zygomatic Cheekbones (sweep cleanly back to temples!)
    d_cheek = sd_capsule(ps, (0.46, -0.08, -0.78), (0.80, 0.06, -0.16), 0.18, 0.16)
    d = smin(d, d_cheek, 0.12)

    # 5. Protruding Sculpted Nasal Bridge (-Z vertical ridge!)
    d_nose = sd_capsule(ps, (0.0, 0.22, -0.90), (0.0, -0.06, -0.98), 0.10, 0.08)
    d = smin(d, d_nose, 0.08)

    # 6. Upper Dental Arch / Maxilla Ridge
    d_arch = sd_ellipsoid(ps, (0.0, -0.44, -0.62), (0.46, 0.20, 0.32))
    d = smin(d, d_arch, 0.08)

    # 7. Central Sagittal Crown Crest (sleek dorsal ridge running front-to-back!)
    d_crown = sd_capsule(ps, (0.0, 0.86, -0.36), (0.0, 0.94, 0.62), 0.13, 0.10)
    d = smin(d, d_crown, 0.09)

    # 8. CARVE DEEP RECESSED EYE SOCKETS (angry oval sockets tucked beneath V-brow!)
    d_eye_cut = sd_ellipsoid(ps, (0.35, 0.08, -0.82), (0.24, 0.18, 0.34))
    d = smax(d, -d_eye_cut, 0.06)

    # 9. CARVE SHARP HOLLOW NASAL CAVITY
    d_nose_cut = sd_ellipsoid(ps, (0.0, -0.22, -0.96), (0.13, 0.17, 0.24))
    d = smax(d, -d_nose_cut, 0.04)

    # 10. CARVE HOLLOW CHEEK / TEMPLE RECESSES (gaunt, fierce skeletal jaw silhouette!)
    d_temple_cut = sd_ellipsoid(ps, (0.80, -0.36, -0.34), (0.28, 0.34, 0.42))
    d = smax(d, -d_temple_cut, 0.08)

    # 11. CARVE UNDER-SKULL ORAL ROOF
    d_mouth_cut = sd_ellipsoid(ps, (0.0, -0.68, -0.34), (0.50, 0.32, 0.54))
    d = smax(d, -d_mouth_cut, 0.05)
    return d


def sample_sdf_surface(
    sdf_fn,
    bounds: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    n_target: int,
    res: int = 44,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract clean evenly-spaced Poisson-disk 3D surface points + analytical normals + cavity AO from an SDF!"""
    (x0, x1), (y0, y1), (z0, z1) = bounds
    xs = np.linspace(x0, x1, res, dtype=np.float32)
    ys = np.linspace(y0, y1, res, dtype=np.float32)
    zs = np.linspace(z0, z1, res, dtype=np.float32)
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    pts = np.stack([gx, gy, gz], axis=-1).reshape(-1, 3)

    d = sdf_fn(pts)
    voxel = max((x1 - x0), (y1 - y0), (z1 - z0)) / res
    surf_mask = np.abs(d) < (voxel * 0.85)
    cand = pts[surf_mask]
    d_cand = d[surf_mask]

    # Project candidate points onto exact iso-surface (2 Newton steps along SDF gradient!)
    eps = 0.015
    for _ in range(2):
        nx = sdf_fn(cand + np.array([eps, 0, 0], dtype=np.float32)) - sdf_fn(cand - np.array([eps, 0, 0], dtype=np.float32))
        ny = sdf_fn(cand + np.array([0, eps, 0], dtype=np.float32)) - sdf_fn(cand - np.array([0, eps, 0], dtype=np.float32))
        nz = sdf_fn(cand + np.array([0, 0, eps], dtype=np.float32)) - sdf_fn(cand - np.array([0, 0, eps], dtype=np.float32))
        grad = np.stack([nx, ny, nz], axis=-1)
        gnorm = np.linalg.norm(grad, axis=-1, keepdims=True) + 1e-6
        grad /= gnorm
        d_cur = sdf_fn(cand)
        cand = cand - grad * d_cur[:, None]

    # Compute exact analytical surface normals + 3-step SDF Ambient Occlusion (carves razor-sharp sockets/ridges!)
    nx = sdf_fn(cand + np.array([eps, 0, 0], dtype=np.float32)) - sdf_fn(cand - np.array([eps, 0, 0], dtype=np.float32))
    ny = sdf_fn(cand + np.array([0, eps, 0], dtype=np.float32)) - sdf_fn(cand - np.array([0, eps, 0], dtype=np.float32))
    nz = sdf_fn(cand + np.array([0, 0, eps], dtype=np.float32)) - sdf_fn(cand - np.array([0, 0, eps], dtype=np.float32))
    norms = np.stack([nx, ny, nz], axis=-1)
    norms /= (np.linalg.norm(norms, axis=-1, keepdims=True) + 1e-6)

    ao = np.ones(len(cand), dtype=np.float32)
    for step_d, w in ((0.08, 0.45), (0.18, 0.35), (0.34, 0.20)):
        sample_d = sdf_fn(cand + norms * step_d)
        ao -= w * np.clip((step_d - sample_d) / step_d, 0.0, 1.0)
    ao = np.clip(ao, 0.0, 1.0)

    # Farthest-point / greedy blue-noise sampling for ultra-even gap-free splat spacing!
    rng = np.random.default_rng(seed)
    # Give slightly higher priority to front facial features (-Z) so face detail is razor sharp!
    order = rng.permutation(len(cand))
    cand, norms, ao = cand[order], norms[order], ao[order]

    # Greedy farthest-point sampling (exact blue-noise distribution in O(N * M), takes ~0.08s for M=300!)
    chosen = [0]
    min_d2 = np.sum((cand - cand[0]) ** 2, axis=-1)
    # Slight front-face importance weight (1.28x denser on front face/sockets!)
    front_w = np.where(cand[:, 2] < -0.2, 1.32, 1.0).astype(np.float32)
    for _ in range(1, min(n_target, len(cand))):
        idx = int(np.argmax(min_d2 * front_w))
        chosen.append(idx)
        d2 = np.sum((cand - cand[idx]) ** 2, axis=-1)
        min_d2 = np.minimum(min_d2, d2)

    idx_arr = np.array(chosen, dtype=np.int32)
    return cand[idx_arr], norms[idx_arr], ao[idx_arr]


def build_titan_splats() -> tuple[list[dict], bytes]:
    """Build 580 sculpted 3DGS splats with SMOOTH cohesive bone/bronze shading (ZERO patchy noise!):
      - 340 Skull Cranium (240 smooth bone SDF + 36 dense curved bronze horns + 20 piercing ruby eye slits
                           + 16 razor upper fangs + 28 exposed rear molten neural brain!)
      -  80 Articulated Lower Jaw (52 smooth armored mandible + 12 lower fangs + 16 molten inner throat!)
      - 160 Twin Independent 3D Clawed Gauntlet Hands (2 x 80: smooth steel palm + crimson palm-eye + 5 claws!)
    """
    SCALE = 6000.0
    out: list[dict] = []

    # 1a. Smooth Ivory-Silver Skull Cranium (220 splats -> cohesive zero-pop sculpted bone!)
    pts, norms, ao = sample_sdf_surface(
        sdf_skull_cranium,
        bounds=((-1.05, 1.05), (-0.75, 1.15), (-1.10, 1.15)),
        n_target=220,
        res=46,
        seed=101,
    )
    for p, n, a in zip(pts, norms, ao):
        x, y, z = float(p[0]) * SCALE, float(p[1]) * SCALE, float(p[2]) * SCALE
        ax = abs(float(p[0]))
        py, pz = float(p[1]), float(p[2])

        is_crest = (py > 0.76 and ax < 0.18)
        in_socket = (math.hypot(ax - 0.35, (py - 0.08) * 1.25) < 0.25 and pz < -0.50)
        in_nose = (ax < 0.13 and -0.34 < py < -0.04 and pz < -0.76)

        if in_socket or in_nose:
            hue = 0
            ao_bias = 0
            rad = 700
        elif is_crest:
            hue = 8
            ao_bias = 3
            rad = 740
        else:
            hue = 3
            ao_bias = 2
            rad = 980 if pz > -0.20 else 920

        out.append(dict(x=x, y=y, z=z, rad=rad, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=0, ao=ao_bias))

    # 1a-2. Twin Swept-Back Curved Burnished-Bronze Titan Horns (36 splats = 2 x 18 densely overlapped)
    for side in (-1.0, 1.0):
        for k in range(18):
            s = k / 17.0
            hx = side * (0.58 + 0.52 * math.sin(s * math.pi * 0.72)) * SCALE
            hy = (0.44 + 0.74 * (s ** 0.85)) * SCALE
            hz = (-0.28 + 1.28 * (s ** 1.15)) * SCALE
            hue = 9 if s > 0.72 else (8 if s > 0.32 else 7)
            rad = int(780 - 260 * s)
            out.append(dict(x=hx, y=hy, z=hz, rad=rad, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=0, ao=3 if s > 0.4 else 2))

    # 1b. Piercing Narrow Glowing Ruby-Crimson Optic Slits set DEEP INSIDE carved sockets (20 splats)
    ga = math.pi * (3.0 - math.sqrt(5.0))
    for side in (-1.0, 1.0):
        cx, cy, cz = side * 0.35 * SCALE, 0.08 * SCALE, -0.66 * SCALE
        for j in range(10):
            if j < 4:
                u = (j / 3.0) * 2.0 - 1.0
                ox = u * 460.0
                oy = -u * side * 120.0
                out.append(dict(x=cx + ox, y=cy + oy, z=cz - 280.0, rad=420, col=208 + ((j * 4) & 15), op=64, part=0, sat=0, ao=3))
            else:
                k = j - 4
                ang = (k / 6.0) * 2.0 * math.pi
                ox = math.cos(ang) * 540.0
                oy = math.sin(ang) * 320.0 - (math.cos(ang) * side * 90.0)
                out.append(dict(x=cx + ox, y=cy + oy, z=cz - 120.0, rad=460, col=HUE_BASE_SLOTS[11], op=64, part=0, sat=0, ao=3))

    # 1c. Upper Sculpted Fangs & Teeth Row (16 splats)
    for i in range(8):
        u = (i / 7.0) * 2.0 - 1.0
        ang = u * 1.05
        tx = math.sin(ang) * 0.42 * SCALE
        tz = (-0.54 - math.cos(ang) * 0.30) * SCALE
        is_fang = i in (1, 6)
        ty = (-0.64 if is_fang else -0.58) * SCALE
        out.append(dict(x=tx, y=ty + 300.0, z=tz, rad=460, col=HUE_BASE_SLOTS[4], op=64, part=0, sat=0, ao=3))
        out.append(dict(x=tx, y=ty - (240.0 if is_fang else 40.0), z=tz - 80.0, rad=420, col=HUE_BASE_SLOTS[5], op=64, part=0, sat=0, ao=3))

    # 1d. SHOWSTOPPER EXPOSED MOLTEN-GOLD & CRIMSON REAR BRAIN WEAKPOINT (+Z, 48 splats!)
    #     The literal centerpiece of The Blindspot Duel: split bronze occipital ring cradling a blazing pulsing brain!
    for j in range(48):
        if j < 36:
            # Convoluted twin-hemisphere glowing molten brain bulging out the back of the skull!
            t = (j + 0.5) / 36.0
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * j
            lobe = 1.0 + 0.22 * abs(math.cos(th))  # twin brain hemispheres!
            bx = math.cos(th) * rr * 2950.0 * lobe
            by = (0.14 * SCALE) + yu * 2450.0
            bz = (0.76 * SCALE) + abs(math.sin(th)) * rr * 1850.0
            if j % 3 == 0:
                out.append(dict(x=bx, y=by, z=bz, rad=680, col=224 + ((j * 2) & 15), op=64, part=0, sat=0, ao=3))
            else:
                hue = 15 if rr < 0.58 else (14 if yu > -0.25 else 13)
                out.append(dict(x=bx, y=by, z=bz, rad=720, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=0, ao=3))
        else:
            # 12 Armored Bronze Occipital Collar Plates framing the exposed glowing brain!
            k = j - 36
            ang = (k / 12.0) * 2.0 * math.pi
            bx = math.cos(ang) * 3400.0
            by = (0.14 * SCALE) + math.sin(ang) * 2850.0
            bz = (0.72 * SCALE)
            out.append(dict(x=bx, y=by, z=bz, rad=640, col=HUE_BASE_SLOTS[8], op=64, part=0, sat=0, ao=3))

    assert len(out) == SPEC_N, f"Expected {SPEC_N}, got {len(out)}"

    # ---- PART 1: ARTICULATED 3D LOWER JAW + FANGS + BLAZING INNER THROAT (80 splats) ----
    # Cohesive smooth armored ivory mandible (52 splats, zero patchy noise!)
    for i in range(52):
        u = ((i % 26) / 25.0) * 2.0 - 1.0
        layer = i // 26
        ang = u * 1.48
        w_arch = 0.48 if layer == 0 else 0.46
        d_arch = 0.44 if layer == 0 else 0.42
        jx = math.sin(ang) * w_arch * SCALE
        jz = (-0.42 - math.cos(ang) * d_arch) * SCALE
        chin_dip = math.cos(ang) * 0.24
        jy = ((-0.90 - chin_dip) if layer == 0 else (-0.70 - chin_dip * 0.65)) * SCALE
        jy += (abs(u) ** 2) * 0.42 * SCALE
        is_chin = abs(u) < 0.30
        hue = 3  # smooth continuous bone mandible matching cranium -> zero Z-pop!
        rad = 700 if is_chin else 640
        out.append(dict(x=jx, y=jy, z=jz, rad=rad, col=HUE_BASE_SLOTS[hue], op=64, part=1, sat=0, ao=2))

    # Lower Fangs & Teeth (12 splats)
    for i in range(6):
        u = (i / 5.0) * 2.0 - 1.0
        ang = u * 0.95
        tx = math.sin(ang) * 0.39 * SCALE
        tz = (-0.46 - math.cos(ang) * 0.34) * SCALE
        is_fang = i in (0, 5)
        ty = (-0.70 + (0.08 if is_fang else 0.02)) * SCALE
        out.append(dict(x=tx, y=ty - 160.0, z=tz, rad=440, col=HUE_BASE_SLOTS[4], op=64, part=1, sat=0, ao=3))
        out.append(dict(x=tx, y=ty + (160.0 if is_fang else 40.0), z=tz - 60.0, rad=420, col=HUE_BASE_SLOTS[5], op=64, part=1, sat=0, ao=3))

    # Blazing Molten Inner Throat Reactor (16 splats -> revealed when articulated jaw drops WIDE OPEN!)
    for j in range(16):
        t = (j + 0.5) / 16.0
        yu = 1.0 - 2.0 * t
        rr = math.sqrt(max(0.0, 1.0 - yu * yu))
        th = ga * j
        mx = math.cos(th) * rr * 1350.0
        my = (-0.70 * SCALE) + yu * 850.0
        mz = (-0.28 * SCALE) + math.sin(th) * rr * 950.0
        col = (224 + ((j * 2) & 15)) if (j % 2 == 0) else HUE_BASE_SLOTS[15 if rr < 0.65 else 14]
        out.append(dict(x=mx, y=my, z=mz, rad=640, col=col, op=64, part=1, sat=0, ao=3))

    assert len(out) == SPEC_N + JAW_N, f"Expected {SPEC_N + JAW_N}, got {len(out)}"

    # ---- PART 2 & 3: TWO INDEPENDENT 3D CLAWED GAUNTLET HANDS (sat=1 Left, sat=2 Right; 80 splats EACH!) ----
    for sat_idx, side in ((1, -1.0), (2, 1.0)):
        # A. Smooth Armored Gauntlet Palm & Bronze Wrist Cuff (34 splats)
        for j in range(34):
            t = (j + 0.5) / 34.0
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * j
            px = math.cos(th) * rr * 1620.0
            py = yu * 1900.0
            pz = math.sin(th) * rr * 760.0
            hue = 8 if py < -1150.0 else 17  # clean brushed steel palm + bronze wrist cuff!
            out.append(dict(x=px, y=py, z=pz, rad=700, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=sat_idx, ao=2))

        # B. Glowing Crimson Palm-Eye Weakpoint Core on FRONT (-Z) of palm (10 splats)
        for j in range(10):
            ang = (j / 10.0) * 2.0 * math.pi
            r_c = 260.0 if j < 3 else 640.0
            cx = math.cos(ang) * r_c
            cy = math.sin(ang) * r_c + 120.0
            cz = -800.0 - (140.0 if j < 3 else 0.0)
            col = (208 + ((j * 3) & 15)) if j < 4 else HUE_BASE_SLOTS[11]
            out.append(dict(x=cx, y=cy, z=cz, rad=520, col=col, op=64, part=0, sat=sat_idx, ao=3))

        # C. Four Curled Articulated Cyber-Claw Fingers + Opposable Thumb (36 splats -> unmistakable 3D HAND!)
        finger_defs = [
            (-1250.0 * side, 1650.0, -520.0 * side, 2350.0, -1850.0, 8),
            (-350.0 * side,  1850.0, -140.0 * side, 2650.0, -2100.0, 8),
            (550.0 * side,   1750.0,  260.0 * side, 2400.0, -1850.0, 7),
            (1320.0 * side,  1400.0,  620.0 * side, 1900.0, -1450.0, 6),
            (-1680.0 * side, -150.0, -1250.0 * side, 1350.0, -1650.0, 7),
        ]
        for bx, by, sx, ly, cz_max, nseg in finger_defs:
            for k in range(nseg):
                s = k / max(1, nseg - 1)
                fx = bx + sx * s
                fy = by + ly * math.sin(s * math.pi * 0.68)
                fz = -220.0 + cz_max * (s ** 1.45)
                hue = 18 if s > 0.65 else 17
                rad = int(580 - 140 * s)
                out.append(dict(x=fx, y=fy, z=fz, rad=rad, col=HUE_BASE_SLOTS[hue], op=64, part=0, sat=sat_idx, ao=3 if s > 0.6 else 2))

    assert len(out) == TOTAL_N, f"Expected {TOTAL_N}, got {len(out)}"

    buf = bytearray()
    for i, s in enumerate(out):
        x = max(-16000, min(16000, int(round(s["x"]))))
        y = max(-16000, min(16000, int(round(s["y"]))))
        z = max(-16000, min(16000, int(round(s["z"]))))
        rad = max(200, min(1600, int(s["rad"])))
        col_op = (max(1, min(64, int(s["op"]))) << 8) | (int(s["col"]) & 0xFF)
        # Pack exact 2-bit baked sculptural cavity AO (0..3) in bits 4..5 of sidx!
        ao_bits = (int(s.get("ao", 2)) & 3) << 4
        sidx = ((int(s["sat"]) & 3) << 10) | ((int(s["part"]) & 3) << 8) | ao_bits | (i & 0x0F)
        buf += struct.pack("<hhhHHH", x, y, z, rad, col_op, sidx)
    return out, bytes(buf)


def gen_cgram_and_hdma(pal160: np.ndarray, cyc48: list[tuple[int, int, int]]) -> tuple[bytes, bytes]:
    cgram = [0] * 256
    # CGRAM 0..15: Minimal Deep Abyssal Void Starfield & Perspective Horizon BG2 (zero cheap checkerboard clutter!)
    bg2 = [
        (0, 0, 0),       # 0: backdrop (overridden per 4-lines by HDMA obsidian-crimson void!)
        (14, 10, 18),    # 1: faint distant nebula dust
        (28, 16, 26),    # 2: deep crimson-indigo void star dim
        (68, 34, 42),    # 3: ember star mid
        (132, 72, 64),   # 4: distant warm star bright
        (24, 12, 18),    # 5: deep void floor horizon grid dark
        (56, 22, 26),    # 6: subtle abyssal perspective grid dim
        (108, 42, 36),   # 7: horizon perspective glow
        (184, 88, 52),   # 8: warm distant horizon ember
        (44, 48, 64),    # 9: cool silver void star
        (112, 124, 152), # 10: bright cold star
        (204, 212, 232), # 11: crisp pinpoint star
        (36, 14, 22),    # 12: subtle mist
        (72, 26, 32),    # 13: mist mid
        (148, 58, 44),   # 14: mist warm
        (240, 200, 148), # 15: star glint
    ]
    for i, rgb in enumerate(bg2):
        cgram[i] = rgb888_to_bgr555(*rgb)

    for h in range(20):
        base = HUE_BASE_SLOTS[h]
        for s in range(8):
            r, g, b = pal160[h * 8 + s]
            cgram[base + s] = rgb888_to_bgr555(int(r), int(g), int(b))
    for i, rgb in enumerate(cyc48):
        cgram[208 + i] = rgb888_to_bgr555(*rgb)

    # CGRAM 128..143: OAM Pal 0 (Minimal Sleek Dark-Bronze & Crimson HUD + Boss Fireballs)
    oam0 = [
        (0, 0, 0),       # 0: transparent
        (10, 8, 12),     # 1: dark outline
        (42, 32, 28),    # 2: dark bronze HUD frame
        (96, 72, 52),    # 3: brushed bronze edge
        (168, 132, 92),  # 4: gilded bronze highlight
        (228, 216, 204), # 5: crisp bone-white HUD text
        (112, 16, 22),   # 6: deep crimson HP dark
        (208, 28, 36),   # 7: vivid crimson HP bar
        (255, 108, 64),  # 8: molten orange fireball mid
        (255, 224, 132), # 9: blinding gold fireball core
        (255, 255, 244), # 10: pure white hot core
        (28, 24, 30),    # 11: empty HP slot
        (68, 188, 232),  # 12: player shield/reticle cyan accent
        (188, 244, 255), # 13: bright reticle glint
        (248, 184, 56),  # 14: golden lock-on reticle
        (255, 248, 212), # 15: lock-on hot glint
    ]
    for i, rgb in enumerate(oam0):
        cgram[128 + i] = rgb888_to_bgr555(*rgb)

    # CGRAM 192..207: OAM Pal 4 (SNES Hardware Additive Plasma Bolts, Impact Flares & Reticle!)
    oam4 = [
        (0, 0, 0),
        (12, 28, 44),    # 1: soft cyan halo
        (28, 72, 108),   # 2: plasma outer glow
        (56, 148, 204),  # 3: plasma bright blue-cyan
        (128, 228, 255), # 4: plasma hot inner
        (224, 252, 255), # 5: plasma core white
        (64, 18, 12),    # 6: crimson impact outer
        (148, 44, 20),   # 7: molten ember flare
        (232, 112, 36),  # 8: fiery flare mid
        (255, 204, 108), # 9: golden flare inner
        (255, 252, 224), # 10: white-hot burst
        (24, 18, 28),    # 11: subtle vignette
        (48, 36, 56),    # 12: reticle soft glow
        (112, 92, 64),   # 13: warm reticle
        (212, 168, 84),  # 14: gold reticle
        (255, 244, 204), # 15: reticle highlight
    ]
    for i, rgb in enumerate(oam4):
        cgram[192 + i] = rgb888_to_bgr555(*rgb)

    pal_bin = b"".join(struct.pack("<H", c) for c in cgram)

    # HDMA Ch 2 Cinematic Obsidian-to-Deep-Ember Abyssal Void (zero clutter — skull looms out of darkness!)
    stops = [
        (2, 2, 5),      # y=0   pure pitch-black abyss
        (3, 3, 7),      # y=48  deep void
        (5, 4, 10),     # y=104 subtle dark slate-indigo behind skull
        (12, 6, 12),    # y=156 faint deep crimson-obsidian undertone
        (26, 10, 14),   # y=192 moody abyssal ember horizon
        (12, 5, 9),     # y=212 lower floor fade
        (4, 2, 5),      # y=224 bottom frame dark
    ]
    hdma = bytearray()
    for i in range(56):
        u = (i / 55.0) * (len(stops) - 1)
        idx = min(len(stops) - 2, int(u))
        f = u - idx
        c0, c1 = stops[idx], stops[idx + 1]
        col = rgb888_to_bgr555(*[int(round(c0[c] + (c1[c] - c0[c]) * f)) for c in range(3)])
        hdma += bytes([4, 0, 0, col & 0xFF, (col >> 8) & 0xFF])
    hdma.append(0)
    while len(hdma) < 288:
        hdma.append(0)
    return pal_bin, bytes(hdma)


def gen_bg2_abyss() -> tuple[bytes, bytes]:
    """360-deg Abyssal Space-Cathedral Horizon: crisp deep stars + 4 distant burning obsidian spires + perspective grid floor!
    As you Boost-Orbit 180-deg around the Titan, the distant burning spires & HDMA line-scroll floor whip past!"""
    tiles = [bytes(32)] * 16
    rng = np.random.default_rng(77)

    # Tiles 1..6: sparse crisp pinpoint void stars
    for tid in range(1, 7):
        px = [[0] * 8 for _ in range(8)]
        sx, sy = int(rng.integers(1, 7)), int(rng.integers(1, 7))
        col = [2, 3, 9, 10, 4, 11][tid - 1]
        px[sy][sx] = col
        if tid in (4, 6):
            px[sy][sx - 1] = 2
            px[sy][sx + 1] = 2
        tiles[tid] = encode_4bpp_tile(px)

    # Tiles 7..10: receding abyssal perspective floor deck with vertical parallax markers (scrolls via HDMA Ch 5!)
    for tid, line_ys, col in (
        (7, [7], 6),
        (8, [2, 6], 6),
        (9, [0, 4], 7),
        (10, [1, 6], 7),
    ):
        px = [[0] * 8 for _ in range(8)]
        for y in line_ys:
            for x in range(8):
                px[y][x] = col if ((x & 1) == 0 or tid >= 9) else 5
        if tid >= 8:
            for y in range(8):
                px[y][0] = 6 if tid == 8 else 7  # crisp vertical floor seam -> makes HDMA speed-parallax POP!
        tiles[tid] = encode_4bpp_tile(px)

    # Tiles 11..13: Distant Obsidian Horizon Monolith Spires w/ Burning Crimson Slit (4 landmarks around 360 deg!)
    tiles[11] = encode_4bpp_tile([[0 if (x < 3 - y // 3 or x > 4 + y // 3) else (8 if x in (3, 4) and y >= 4 else 5) for x in range(8)] for y in range(8)])
    tiles[12] = encode_4bpp_tile([[0 if x in (0, 7) else (8 if x in (3, 4) else (6 if x in (2, 5) else 5)) for x in range(8)] for y in range(8)])
    tiles[13] = encode_4bpp_tile([[14 if (x in (3, 4) and y < 5) else (7 if x in (2, 5) else 5) for x in range(8)] for y in range(8)])

    tmap = bytearray()
    for row in range(32):
        for col in range(32):
            if row == 22:
                tid = 7
            elif row == 23:
                tid = 8
            elif row == 24:
                tid = 9
            elif row in (25, 26, 27):
                tid = 10
            elif row >= 28:
                tid = 0
            elif (col % 8 == 4) and row == 18:
                tid = 11  # spire tip
            elif (col % 8 == 4) and row in (19, 20):
                tid = 12  # tall burning spire body
            elif (col % 8 == 4) and row == 21:
                tid = 13  # glowing spire base on horizon
            else:
                h = (row * 37 + col * 73 + row * col * 13) & 31
                tid = (h % 6) + 1 if h < 6 else 0
            tmap += struct.pack("<H", tid)
    return b"".join(tiles), bytes(tmap)


def gen_oam_sprites() -> bytes:
    """Crisp minimal OAM tiles (4,096 B): converging 3D plasma bolts, outgoing molten fireballs, reticle, sleek HUD!"""
    tiles = [bytes(32)] * 128

    def place16(row_blk: int, col_blk: int, art: list[str], cmap: dict[str, int]) -> None:
        base = (row_blk * 2) * 16 + col_blk * 2
        for ty in range(2):
            for tx in range(2):
                px = [[cmap.get(art[ty * 8 + y][tx * 8 + x], 0) for x in range(8)] for y in range(8)]
                tiles[base + ty * 16 + tx] = encode_4bpp_tile(px)

    def place8(tid: int, art: list[str], cmap: dict[str, int]) -> None:
        tiles[tid] = encode_4bpp_tile([[cmap.get(art[y][x], 0) for x in range(8)] for y in range(8)])

    c0 = {".": 0, "k": 1, "b": 2, "B": 3, "g": 4, "w": 5, "d": 6, "r": 7, "o": 8, "y": 9, "W": 10, "e": 11, "c": 12, "C": 13, "a": 14, "A": 15}
    c4 = {".": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "a": 10, "b": 11, "c": 12, "d": 13, "e": 14, "f": 15}

    # $00 (Pal 4 Additive): Near-Cockpit Player Plasma Bolt (16x16)
    place16(0, 0, [
        "................",
        "......1221......",
        "....12344321....",
        "...1234554321...",
        "..123455554321..",
        "..234555555432..",
        ".12345555554321.",
        ".23455555555432.",
        ".23455555555432.",
        ".12345555554321.",
        "..234555555432..",
        "..123455554321..",
        "...1234554321...",
        "....12344321....",
        "......1221......",
        "................",
    ], c4)

    # $02 (Pal 0 Opaque): Close-Range Outgoing Boss Molten Fireball (16x16)
    place16(0, 1, [
        ".....dddddd.....",
        "...ddrrrrrrdd...",
        "..drrooyyoorrd..",
        ".drroyyWWyyorrd.",
        ".droyyWWWWyyord.",
        "droyyWWWWWWyyord",
        "drooyWWWWWWyoord",
        "drooyWWWWWWyoord",
        "drooyWWWWWWyoord",
        "drooyWWWWWWyoord",
        "droyyWWWWWWyyord",
        ".droyyWWWWyyord.",
        ".drroyyWWyyorrd.",
        "..drrooyyoorrd..",
        "...ddrrrrrrdd...",
        ".....dddddd.....",
    ], c0)

    # $04 (Pal 4 Additive): Molten Gold-White 3D Surface Impact Flare Burst (16x16)
    place16(0, 2, [
        ".......6........",
        ".......7........",
        "..6....8....6...",
        "...7..898..7....",
        "....89aaa98.....",
        "....9aaaaa9.....",
        "..68aaaaaaa86...",
        "678aaaaaaaaa876.",
        "..68aaaaaaa86...",
        "....9aaaaa9.....",
        "....89aaa98.....",
        "...7..898..7....",
        "..6....8....6...",
        ".......7........",
        ".......6........",
        "................",
    ], c4)

    # $06 (Pal 4 Additive): Metallic Armor Ricochet Deflection Sparks (16x16 -> instant visual cue: ARMORED!)
    place16(0, 3, [
        "..5..........5..",
        "...4........4...",
        "....3..15..3....",
        ".....2.45.2.....",
        "......1441......",
        "...32.1551.23...",
        ".....155551.....",
        "......1441......",
        "....2..33..2....",
        "...3........3...",
        "..4..........4..",
        "................",
        "................",
        "................",
        "................",
        "................",
    ], c4)

    # $08 (Pal 4 Additive): Blazing Crimson 3D Eye-Gaze Beam Core (16x16 -> lethal when Titan stares at you!)
    place16(0, 4, [
        ".....678876.....",
        "....67899876....",
        "...6789aa9876...",
        "...789aaaa987...",
        "..6789aaaa9876..",
        "..789aaaaaa987..",
        "..789aaaaaa987..",
        "..789aaaaaa987..",
        "..789aaaaaa987..",
        "..789aaaaaa987..",
        "..6789aaaa9876..",
        "...789aaaa987...",
        "...6789aa9876...",
        "....67899876....",
        ".....678876.....",
        "................",
    ], c4)

    # 8x8 Combat, Boost-Streak, Shield & Minimal HUD tiles ($20..$2C)
    place8(0x20, ["3333....", "342.....", "32......", "3.......", "........", "........", "........", "........"], c4)  # cyan reticle corner
    place8(0x21, ["aaaa....", "aAAa....", "aa......", "a.......", "........", "........", "........", "........"], c0)  # gold BACKSTAB/CRIT lock-on!
    place8(0x22, ["..1221..", ".123421.", "12355321", "23555532", "23555532", "12355321", ".123421.", "..1221.."], c4)  # deep-3D player bolt
    place8(0x23, ["..dddd..", ".drrood.", "droWWood", "doWWWWod", "doWWWWod", "droWWood", ".drrood.", "..dddd.."], c0)  # far boss fireball
    place8(0x24, ["........", "kkkkkkkk", "krrrrrrk", "kooooook", "kddddddk", "kkkkkkkk", "........", "........"], c0)  # crimson HP seg full
    place8(0x25, ["........", "kkkkkkkk", "keeeeeek", "keeeeeek", "keeeeeek", "kkkkkkkk", "........", "........"], c0)  # HP seg empty
    place8(0x26, ["..kkkk..", ".kBrrBk.", "kBryyrBk", "kBryyrBk", ".kBrrBk.", "..kkkk..", "........", "........"], c0)  # hand core pip active
    place8(0x27, ["..kkkk..", ".kbbbbk.", "kbebeebk", "kbebeebk", ".kbbbbk.", "..kkkk..", "........", "........"], c0)  # hand core pip shattered
    place8(0x28, ["........", "........", "12345554", "12345554", "........", "........", "........", "........"], c4)  # Boost-Orbit thruster speed streak!
    place8(0x29, ["..kkkk..", ".kcCCck.", "kcCCCCck", "kcCCCCck", ".kcccck.", "..kkkk..", "........", "........"], c0)  # player shield pip intact
    place8(0x2A, ["..kkkk..", ".keeeeek", "keeeeeek", "keeeeeek", ".keeeeek", "..kkkk..", "........", "........"], c0)  # player shield pip lost
    place8(0x2B, ["...aa...", "..aAAa..", ".aAAAAa.", "aAAWWAAa", ".aAAAAa.", "..aAAa..", "...aa...", "........"], c0)  # STAGGERED! Flank behind now!
    place8(0x2C, ["..rrrr..", ".rroorr.", "rroWWorr", "rroWWorr", ".rroorr.", "..rrrr..", "........", "........"], c0)  # RED EYE GAZE LOCK WARNING!

    # Crisp 8x8 HUD digits (Row 6: $60..$6E)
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
    }
    for idx, ch in enumerate("0123456789F"):
        px = [[0] * 8 for _ in range(8)]
        rows = font5x7[ch]
        for y in range(7):
            for x in range(5):
                if rows[y][x] == "1":
                    px[y][x + 1] = 5
                    if y + 1 < 8 and px[y + 1][x + 2] == 0:
                        px[y + 1][x + 2] = 1
        tiles[96 + idx] = encode_4bpp_tile(px)
    return b"".join(tiles)


def preview_sculpt(splats: list[dict], pal160: np.ndarray, cyc48: list[tuple[int, int, int]]) -> None:
    """Fast faithful software preview of the 580-splat Titan Skull + Twin Hands from 4 dramatic angles!"""
    pal = np.zeros((256, 3), dtype=np.uint8)
    for h in range(20):
        base = HUE_BASE_SLOTS[h]
        for s in range(8):
            pal[base + s] = pal160[h * 8 + s]
    for i, c in enumerate(cyc48):
        pal[208 + i] = c

    def render_view(yaw_deg: float, pitch_deg: float, jaw_open: float, lh_pos: tuple, rh_pos: tuple, mouth_glow: float, title: str) -> Image.Image:
        W, H = 184, 128
        img = np.zeros((H, W, 3), dtype=np.uint8)
        # Subtle obsidian-crimson backdrop gradient
        for y in range(H):
            t = y / H
            img[y, :] = (int(4 + 18 * (t ** 2)), int(3 + 6 * (t ** 2)), int(7 + 8 * (t ** 2)))

        ry, rp = math.radians(yaw_deg), math.radians(pitch_deg)
        cy, sy = math.cos(ry), math.sin(ry)
        cp, sp = math.cos(rp), math.sin(rp)
        cam_dist = 15200.0
        drawn = []
        for s in splats:
            x, y, z = s["x"], s["y"], s["z"]
            if s["part"] == 1:  # articulated jaw hinge!
                y -= jaw_open * 1900.0
                z -= jaw_open * 750.0
            elif s["sat"] == 1:
                x += lh_pos[0]; y += lh_pos[1]; z += lh_pos[2]
            elif s["sat"] == 2:
                x += rh_pos[0]; y += rh_pos[1]; z += rh_pos[2]

            # Exact SNES GsuBuildRotMat rotation
            vx = cy * x + sy * sp * y + sy * cp * z
            vy = cp * y - sp * z
            vz = -sy * x + cy * sp * y + cy * cp * z + cam_dist
            if vz < 2000.0:
                continue
            scale = 104.0 / vz
            sx = int(round(92.0 + vx * scale))
            sy_p = int(round(62.0 - vy * scale))
            r_px = max(1, min(3, int(round(s["rad"] * scale * 0.65))))
            col = s["col"]
            if col < 208:
                ao_b = s.get("ao", 2)
                # Key light upper-left-front + rim + optional open-mouth molten glow!
                lit = (ao_b * 1.4) + ((92 - sx) * 0.045) + ((cam_dist - vz) * 0.00028) + ((62 - sy_p) * 0.03)
                if mouth_glow > 0.0:
                    md = abs(sx - 92) + abs(sy_p - 80) + abs(vz - (cam_dist - 2000.0)) * 0.012
                    lit += max(0.0, (48.0 - md) * 0.14 * mouth_glow)
                sh = max(0, min(7, int(round(lit))))
                col = col + sh
            drawn.append((vz, sx, sy_p, r_px, pal[col]))

        drawn.sort(key=lambda t: -t[0])
        for _, sx, sy_p, r_px, rgb in drawn:
            r2 = (r_px + 0.35) ** 2
            for dy in range(-r_px, r_px + 1):
                yy = sy_p + dy
                if 0 <= yy < H:
                    for dx in range(-r_px, r_px + 1):
                        xx = sx + dx
                        if 0 <= xx < W and (dx * dx + dy * dy) <= r2:
                            img[yy, xx] = rgb
        pil = Image.fromarray(img).resize((368, 256), Image.NEAREST)
        d = ImageDraw.Draw(pil)
        d.rectangle([0, 238, 368, 256], fill=(8, 6, 10))
        d.text((8, 241), title, fill=(235, 220, 200))
        return pil

    views = [
        render_view(0, 4, 0.0, (-8200, -1400, -1800), (8200, -1400, -1800), 0.0, "1. FRONT — Stalking Titan Skull + Twin Clawed Hands"),
        render_view(-38, 8, 0.25, (-7600, -600, -2400), (7200, -2200, -600), 0.2, "2. 3/4 ANGLE — Recessed Eyes, Brow Ridge, Cheekbones, Horns"),
        render_view(-78, 4, 0.15, (-8400, -1400, -1200), (8400, -1400, -1200), 0.0, "3. SIDE PROFILE — Nose Bridge, Jaw, Solid Horns & Rear Brain!"),
        render_view(16, -6, 1.0, (-3400, -1400, -7200), (8000, 600, 1400), 1.0, "4. JAW-DROP ROAR + 3D CLAW LUNGE (Molten Mouth Lighting!)"),
    ]
    grid = Image.new("RGB", (736, 512))
    for i, im in enumerate(views):
        grid.paste(im, ((i % 2) * 368, (i // 2) * 256))
    grid.save(OUT / "skull_sculpt_preview.png")
    print(f"Saved 3D SDF Sculpt Preview -> {OUT / 'skull_sculpt_preview.png'}")


FREE_BG1_SLOTS = list(range(16, 128)) + list(range(144, 192)) + list(range(208, 256))


def pack_trained_helmet(pkl_path: Path, pal_bin: bytes) -> tuple[bytes, bytes, int]:
    """Load real 3DGS-trained DamagedHelmet (560 splats, 208 QAT colors) into FREE_BG1_SLOTS."""
    import pickle
    import sys as _sys

    ml_dir = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
    if str(ml_dir) not in _sys.path:
        _sys.path.insert(0, str(ml_dir))

    with open(pkl_path, "rb") as f:
        data = pickle.load(f)
    scene = data["scene"]
    n_colors = int(data.get("n_colors", 208))
    assert n_colors <= len(FREE_BG1_SLOTS)

    cgram = list(struct.unpack("<256H", pal_bin))
    pal_src = getattr(scene, "palette_bgr555", None) or getattr(scene, "palette", None)
    for ci in range(n_colors):
        cgram[FREE_BG1_SLOTS[ci]] = int(pal_src[4 + ci]) & 0x7FFF

    raw = bytearray()
    for idx, sp in enumerate(scene.splats):
        ci = max(0, min(n_colors - 1, int(sp.color_idx) - 4))
        col_slot = FREE_BG1_SLOTS[ci]
        op = max(1, min(64, int(sp.opacity_q6)))
        raw += struct.pack(
            "<hhhHBBH",
            int(sp.x),
            int(sp.y),
            int(sp.z),
            int(sp.radius_q13) & 0xFFFF,
            col_slot & 0xFF,
            op & 0xFF,
            idx & 0x3F,
        )
    return struct.pack("<256H", *cgram), bytes(raw), len(scene.splats)


def pack_viewdep_helmet(pkl_path: Path, pal_bin: bytes) -> tuple[bytes, bytes, bytes, int]:
    """Load 32-bin View-Dependent 3DGS DamagedHelmet (560 splats, 32 x 208 QAT colors)."""
    import pickle
    import sys as _sys

    ml_dir = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
    if str(ml_dir) not in _sys.path:
        _sys.path.insert(0, str(ml_dir))

    with open(pkl_path, "rb") as f:
        data = pickle.load(f)
    splats = data["splats"]
    pal_bins = data["pal_bins_555"]  # (32, 208) uint16
    n_bins, n_colors = pal_bins.shape
    assert n_bins == 32 and n_colors <= len(FREE_BG1_SLOTS)

    base_cgram = list(struct.unpack("<256H", pal_bin))
    all_pals = bytearray()
    for b in range(n_bins):
        cg = list(base_cgram)
        for ci in range(n_colors):
            cg[FREE_BG1_SLOTS[ci]] = int(pal_bins[b, ci]) & 0x7FFF
        all_pals += struct.pack("<256H", *cg)

    raw = bytearray()
    for idx, sp in enumerate(splats):
        ci = max(0, min(n_colors - 1, int(sp.color_idx) - 4))
        col_slot = FREE_BG1_SLOTS[ci]
        op = max(1, min(64, int(sp.opacity_q6)))
        raw += struct.pack(
            "<hhhHBBH",
            int(sp.x),
            int(sp.y),
            int(sp.z),
            int(sp.radius_q13) & 0xFFFF,
            col_slot & 0xFF,
            op & 0xFF,
            idx & 0x3F,
        )
    return bytes(all_pals[:512]), bytes(all_pals), bytes(raw), len(splats)


def pack_aniso_model(pkl_path: Path, pal_bin: bytes) -> tuple[bytes, bytes, bytes, bytes, bytes, int]:
    """Pack true Anisotropic Elliptical 3DGS model (640 splats, 64x256 3D-to-2D shape LUT, crisp ellipse stamps)."""
    import pickle

    with open(pkl_path, "rb") as f:
        data = pickle.load(f)
    splats = data["splats"]       # (x, y, z, rad_q13_x2, col_i, asp_idx, dir_id)
    dirs64 = data["dirs64"]       # (64, 3) float32
    pal_208 = data["pal_208"]     # 208 uint16 BGR555
    stamp_blob = data["stamp_blob"]

    base_cgram = list(struct.unpack("<256H", pal_bin))
    for ci in range(min(len(pal_208), len(FREE_BG1_SLOTS))):
        base_cgram[FREE_BG1_SLOTS[ci]] = int(pal_208[ci]) & 0x7FFF
    pal0_bin = struct.pack("<256H", *base_cgram)
    vd_pals_bin = pal0_bin * 32

    # Build 64-yaw x 256-(asp<<6|dir) 3D-to-2D foreshortened ellipse shape LUT (16,384 B)!
    shape_lut = bytearray(64 * 256)
    for yb in range(64):
        yaw_rad = (yb * 4) * 2.0 * math.pi / 256.0
        sy, cy = math.sin(yaw_rad), math.cos(yaw_rad)
        # Match GSU R(yaw, pitch=0)
        R = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float32)
        for dir_id in range(64):
            dc = R @ dirs64[dir_id]
            vx, vy = float(dc[0]), float(-dc[1])  # screen +Y down
            l2 = min(1.0, math.hypot(vx, vy))
            ang_idx = int(round((math.atan2(vy, vx) % math.pi) * 8.0 / math.pi)) % 8
            for asp_idx in range(4):
                eff_asp = int(round(asp_idx * l2))
                shape = 0 if eff_asp == 0 else (1 + (eff_asp - 1) * 8 + ang_idx)
                shape_lut[yb * 256 + ((asp_idx << 6) | dir_id)] = shape

    raw = bytearray()
    for x, y, z, rad_q13_x2, col_i, asp_idx, dir_id in splats[:640]:
        col_slot = FREE_BG1_SLOTS[max(0, min(len(FREE_BG1_SLOTS) - 1, int(col_i)))]
        # GSU fmult is >>16 (half of Q15), so scale Q13 coords by 1.85x to fill viewport & match ellipse radii!
        xs = max(-32000, min(32000, int(round(x * 1.85))))
        ys = max(-32000, min(32000, int(round(y * 1.85))))
        zs = max(-32000, min(32000, int(round(z * 1.85))))
        rad_q13 = max(64, int(round(rad_q13_x2 * 0.48)))
        sidx = ((int(asp_idx) & 3) << 6) | (int(dir_id) & 63)
        raw += struct.pack("<hhhHBBH", xs, ys, zs, rad_q13 & 0xFFFF, col_slot & 0xFF, 64, sidx)
    return pal0_bin, vd_pals_bin, bytes(raw), bytes(shape_lut), stamp_blob, min(len(splats), 640)


def main() -> None:
    pal160 = build_20x8_palette()
    cyc48, cyc_bin = build_cyc_rings()
    sin64 = struct.pack("<64b", *[int(round(32.0 * math.sin(i * 2.0 * math.pi / 64.0))) for i in range(64)])
    pal_bin, hdma_bin = gen_cgram_and_hdma(pal160, cyc48)
    bg2_tiles, bg2_map = gen_bg2_abyss()
    oam_tiles = gen_oam_sprites()

    import os as _os
    model_slug = _os.environ.get("SNES_MODEL", "dragon")
    aniso_pkl = OUT / f"{model_slug}_aniso.pkl"
    if aniso_pkl.exists():
        pal0_bin, vd_pals_bin, bank42_raw, shape_lut, stamp_blob, n_aniso = pack_aniso_model(aniso_pkl, pal_bin)
        bank42 = bytearray(8192)
        bank42[: len(bank42_raw)] = bank42_raw
        (OUT / "palette.bin").write_bytes(pal0_bin)
        (OUT / "viewdep_pals.bin").write_bytes(vd_pals_bin)
        (OUT / "aniso_shape_lut.bin").write_bytes(shape_lut)
        (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
        (OUT / "hdma_void.bin").write_bytes(hdma_bin)
        (OUT / "sin64_lut.bin").write_bytes(sin64)
        (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
        (OUT / "bg2_map.bin").write_bytes(bg2_map)
        (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
        (OUT / "titan_bank42.bin").write_bytes(bytes(bank42))
        (OUT / "stamp_luts.bin").write_bytes(stamp_blob)
        print(f"Packed ANISOTROPIC Elliptical 3DGS ({model_slug}): {n_aniso} oriented ellipses, 64x256 3D shape LUT!")
        return

    vd_pkl = OUT / f"{model_slug}_viewdep.pkl"
    if not vd_pkl.exists():
        vd_pkl = OUT / "helmet_viewdep.pkl"
    if vd_pkl.exists():
        pal0_bin, vd_pals_bin, bank42_raw, n_helmet = pack_viewdep_helmet(vd_pkl, pal_bin)
        bank42 = bytearray(8192)
        bank42[: len(bank42_raw)] = bank42_raw
        (OUT / "palette.bin").write_bytes(pal0_bin)
        (OUT / "viewdep_pals.bin").write_bytes(vd_pals_bin)
        (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
        (OUT / "hdma_void.bin").write_bytes(hdma_bin)
        (OUT / "sin64_lut.bin").write_bytes(sin64)
        (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
        (OUT / "bg2_map.bin").write_bytes(bg2_map)
        (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
        (OUT / "titan_bank42.bin").write_bytes(bytes(bank42))
        canon_stamps = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "out" / "stamp_luts.bin"
        (OUT / "stamp_luts.bin").write_bytes(canon_stamps.read_bytes())
        print(f"Packed View-Dependent 3DGS DamagedHelmet: {n_helmet} splats, 32 x 208-color SH palettes (16 KB)!")
        return

    helmet_pkl = OUT / "helmet_qat_scene.pkl"
    if helmet_pkl.exists():
        pal_bin, bank42_raw, n_helmet = pack_trained_helmet(helmet_pkl, pal_bin)
        bank42 = bytearray(8192)
        bank42[: len(bank42_raw)] = bank42_raw
        (OUT / "palette.bin").write_bytes(pal_bin)
        (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
        (OUT / "hdma_void.bin").write_bytes(hdma_bin)
        (OUT / "sin64_lut.bin").write_bytes(sin64)
        (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
        (OUT / "bg2_map.bin").write_bytes(bg2_map)
        (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
        (OUT / "titan_bank42.bin").write_bytes(bytes(bank42))
        canon_stamps = ROOT.parents[1] / "snes/gaussian-splats" / "rom" / "out" / "stamp_luts.bin"
        (OUT / "stamp_luts.bin").write_bytes(canon_stamps.read_bytes())
        print(f"Packed real 3DGS-trained DamagedHelmet: {n_helmet} splats, 208 free BG1 CGRAM colors (canonical QAT Gaussian stamps)!")
        return

    splats, bank42_raw = build_titan_splats()

    if "--preview" in sys.argv:
        preview_sculpt(splats, pal160, cyc48)

    bank42 = bytearray(8192)
    bank42[: len(bank42_raw)] = bank42_raw
    (OUT / "palette.bin").write_bytes(pal_bin)
    (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
    (OUT / "hdma_void.bin").write_bytes(hdma_bin)
    (OUT / "sin64_lut.bin").write_bytes(sin64)
    (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
    (OUT / "bg2_map.bin").write_bytes(bg2_map)
    (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
    (OUT / "titan_bank42.bin").write_bytes(bytes(bank42))
    (OUT / "stamp_luts.bin").write_bytes(build_super_stamp_luts())
    print(f"Generated PHANTOM TITAN assets: {TOTAL_N} splats ({SPEC_N} skull + {JAW_N} jaw + {HAND_N*2} twin hands), zero-grain Super-Gaussian stamps!")


if __name__ == "__main__":
    main()
