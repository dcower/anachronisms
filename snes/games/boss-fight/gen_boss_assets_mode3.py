#!/usr/bin/env python3
"""Generate AETHER FX v2 assets (Mode 3 8bpp 184x128 112-color 3DGS + 60 FPS Axelay 3D Trench):
  - Sculpted 3D SDF bosses with exact surface normals, 3D Ambient Occlusion, 3-point Phong +
    Fresnel rim lighting, and emissive eyes/cores:
      * Phase 1: AETHERION (Cyber-Organic Armored Seraph Skull + Hinged Jaw + Swept Wing-Blades)
      * Phase 2: SOLARIS WYRM (Horned Solar Dragon Skull + Hinged Roaring Jaw + Bat-Dragon Wings)
  - Fitted via importance-weighted farthest-point sampling (576 splats) into 112 Mode 3 colors!
  - 60 FPS Axelay 3D perspective neon cyber-trench BG2 tiles + HDMA Z-scroll & sky tables
  - 32x32 Starfighter (Neutral, Bank Left, Bank Right), 3D-scaled projectiles (8/16/32),
    additive-glow laser beams & bloom (OAM Pal 4), ground shadow, and crisp OAM HUD!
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

BOSS_N = 576
CLOUD_B_OFF = 0x1C00  # 576 * 12 = 6,912 B ($1B00) -> Cloud B cleanly at $1C00 (fits 16KB!)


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


# ============================================================================
# Vectorized 3D SDF Sculpting Primitives (Real Geometry, Normals & 3D AO!)
# ============================================================================
def sd_ellipsoid(p: np.ndarray, c: tuple[float, float, float], r: tuple[float, float, float]) -> np.ndarray:
    q = (p - np.array(c, dtype=np.float32)) / np.array(r, dtype=np.float32)
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(q / np.array(r, dtype=np.float32), axis=-1)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-6)


def sd_box(p: np.ndarray, c: tuple[float, float, float], b: tuple[float, float, float], r: float = 0.0) -> np.ndarray:
    q = np.abs(p - np.array(c, dtype=np.float32)) - np.array(b, dtype=np.float32)
    return np.linalg.norm(np.maximum(q, 0.0), axis=-1) + np.minimum(np.maximum(q[..., 0], np.maximum(q[..., 1], q[..., 2])), 0.0) - r


def sd_capsule(p: np.ndarray, a: tuple[float, float, float], b: tuple[float, float, float], r0: float, r1: float) -> np.ndarray:
    pa = p - np.array(a, dtype=np.float32)
    ba = np.array(b, dtype=np.float32) - np.array(a, dtype=np.float32)
    h = np.clip(np.sum(pa * ba, axis=-1) / (float(np.dot(ba, ba)) + 1e-6), 0.0, 1.0)
    rad = r0 + (r1 - r0) * h
    return np.linalg.norm(pa - ba * h[..., None], axis=-1) - rad


def smin(a: np.ndarray, b: np.ndarray, k: float = 0.14) -> np.ndarray:
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def smax(a: np.ndarray, b: np.ndarray, k: float = 0.10) -> np.ndarray:
    return -smin(-a, -b, k)


def sdf_aetherion(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Boss 1: AETHERION — Sculpted Cyber-Organic Armored Seraph Skull + Hinged Jaw + Swept Wing-Blades!
    Returns (dist, mat_id, part_id):
      mat_id: 0=pearl-titanium armor, 1=dark gunmetal recess, 2=electric cyan eye/conduit,
              3=hot magenta core/vent, 4=gold trim/crest
      part_id: 0=cranium, 1=hinged jaw+core, 2=left wing-blade, 3=right wing-blade
    """
    px = np.abs(p[..., 0])
    py = p[..., 1]
    pz = p[..., 2]
    psym = np.stack([px, py, pz], axis=-1)

    # --- Cranium / Armored Cyber-Mask (part 0) ---
    dome = sd_ellipsoid(p, (0.0, 0.22, 0.05), (0.46, 0.42, 0.48))
    cheek = sd_ellipsoid(psym, (0.28, -0.05, -0.18), (0.20, 0.24, 0.26))
    brow = sd_box(p, (0.0, 0.26, -0.34), (0.36, 0.08, 0.16), r=0.05)
    head = smin(smin(dome, cheek, 0.12), brow, 0.08)

    # Sculpted deep recessed eye sockets (carved into front face for unmistakable 3D depth!)
    socket = sd_ellipsoid(psym, (0.20, 0.09, -0.44), (0.14, 0.09, 0.16))
    head = smax(head, -socket, 0.05)

    # Vertical golden forehead crest + swept temple horns
    crest = sd_capsule(p, (0.0, 0.22, -0.44), (0.0, 0.68, -0.14), 0.06, 0.03)
    horn = sd_capsule(psym, (0.34, 0.34, -0.10), (0.68, 0.72, 0.28), 0.09, 0.025)
    crown = smin(crest, horn, 0.06)

    # Glowing twin cyan eyes seated deep inside the sockets!
    eye = sd_ellipsoid(psym, (0.20, 0.09, -0.35), (0.095, 0.055, 0.07))

    # --- Hinged Articulated Lower Jaw + Throat Plasma Reactor (part 1) ---
    jaw_l = sd_capsule(psym, (0.26, -0.22, -0.16), (0.10, -0.52, -0.36), 0.09, 0.06)
    chin = sd_box(p, (0.0, -0.50, -0.34), (0.14, 0.08, 0.10), r=0.04)
    jaw = smin(jaw_l, chin, 0.08)
    core = sd_ellipsoid(p, (0.0, -0.26, -0.18), (0.20, 0.18, 0.18))

    # --- Left & Right Swept Wing-Blades (part 2 = Left x<0, part 3 = Right x>=0) ---
    # 3 layered sculpted feather-blades per wing sweeping outward & slightly forward in 3D!
    w1 = sd_capsule(psym, (0.56, 0.22, 0.06), (1.32, 0.56, -0.22), 0.11, 0.035)
    w2 = sd_capsule(psym, (0.54, 0.04, 0.10), (1.24, 0.16, -0.06), 0.10, 0.032)
    w3 = sd_capsule(psym, (0.50, -0.16, 0.14), (1.06, -0.26, 0.10), 0.09, 0.030)
    w_arm = sd_capsule(psym, (0.44, 0.08, 0.08), (0.68, 0.14, 0.02), 0.11, 0.09)
    wings = smin(smin(w1, w2, 0.07), smin(w3, w_arm, 0.07), 0.07)

    # Combine all surfaces and track material + part_id
    d_head = np.minimum(head, crown)
    d_jaw_all = np.minimum(jaw, core)
    d = np.minimum(np.minimum(d_head, eye), np.minimum(d_jaw_all, wings))

    mat = np.zeros(p.shape[:-1], dtype=np.int32)
    part = np.zeros(p.shape[:-1], dtype=np.int32)

    is_crown = crown <= head + 0.015
    is_eye = eye <= d + 0.015
    is_core = core <= d + 0.015
    is_jaw = d_jaw_all <= d + 0.015
    is_wing = wings <= d + 0.015

    # Dark gunmetal inside eye sockets & lower cheekbones
    in_socket = (socket < 0.08) & (~is_eye)
    mat[in_socket] = 1
    mat[is_crown] = 4
    # Wing glowing cyan leading edges & golden shoulder hubs
    wing_edge = is_wing & (pz < -0.06) & (px > 0.78)
    mat[is_wing] = 0
    mat[wing_edge] = 2
    mat[is_jaw] = 1
    mat[is_core] = 3
    mat[is_eye] = 2

    part[is_jaw] = 1
    part[is_wing & (p[..., 0] < 0)] = 2
    part[is_wing & (p[..., 0] >= 0)] = 3
    return d, mat, part


def sdf_solaris_wyrm(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Boss 2: SOLARIS WYRM — Sculpted Horned Solar Dragon Skull + Roaring Jaw + Bat-Dragon Wings!"""
    px = np.abs(p[..., 0])
    py = p[..., 1]
    pz = p[..., 2]
    psym = np.stack([px, py, pz], axis=-1)

    # Long forward-jutting armored dragon snout & brow (part 0)
    cranium = sd_ellipsoid(p, (0.0, 0.18, 0.06), (0.42, 0.34, 0.44))
    snout = sd_capsule(p, (0.0, 0.14, -0.14), (0.0, 0.06, -0.68), 0.25, 0.14)
    brow = sd_capsule(psym, (0.14, 0.30, -0.44), (0.34, 0.38, -0.06), 0.09, 0.07)
    skull = smin(smin(cranium, snout, 0.10), brow, 0.08)
    # Recessed eye sockets
    socket = sd_ellipsoid(psym, (0.22, 0.20, -0.36), (0.12, 0.08, 0.14))
    skull = smax(skull, -socket, 0.04)

    # Swept golden dragon horns
    horn1 = sd_capsule(psym, (0.26, 0.36, 0.02), (0.64, 0.80, 0.44), 0.10, 0.025)
    horn2 = sd_capsule(psym, (0.34, 0.16, 0.10), (0.62, 0.32, 0.42), 0.07, 0.02)
    horns = np.minimum(horn1, horn2)

    # Blazing electric-cyan dragon eyes!
    eye = sd_ellipsoid(psym, (0.21, 0.20, -0.29), (0.08, 0.055, 0.07))

    # Roaring hinged lower jaw + molten solar throat core (part 1)
    jaw = sd_capsule(p, (0.0, -0.24, -0.10), (0.0, -0.42, -0.58), 0.20, 0.11)
    fang = sd_capsule(psym, (0.12, -0.10, -0.56), (0.11, -0.26, -0.58), 0.035, 0.015)
    jaw_all = np.minimum(jaw, fang)
    core = sd_ellipsoid(p, (0.0, -0.16, -0.26), (0.22, 0.18, 0.22))

    # Sweeping bat-dragon wings (part 2 = Left, part 3 = Right)
    spar = sd_capsule(psym, (0.44, 0.16, 0.10), (1.18, 0.64, -0.14), 0.10, 0.04)
    tip = sd_capsule(psym, (1.18, 0.64, -0.14), (1.42, 0.02, -0.24), 0.05, 0.025)
    mem1 = sd_capsule(psym, (0.48, 0.02, 0.14), (1.20, 0.24, -0.10), 0.11, 0.04)
    mem2 = sd_capsule(psym, (0.46, -0.16, 0.18), (1.06, -0.20, 0.02), 0.10, 0.04)
    wings = smin(smin(spar, tip, 0.06), smin(mem1, mem2, 0.09), 0.09)

    # Armored neck/chest spine
    neck = sd_capsule(p, (0.0, -0.26, 0.24), (0.0, -0.78, 0.42), 0.24, 0.15)
    d_skull = smin(np.minimum(skull, horns), neck, 0.10)
    d_jaw = np.minimum(jaw_all, core)
    d = np.minimum(np.minimum(d_skull, eye), np.minimum(d_jaw, wings))

    mat = np.zeros(p.shape[:-1], dtype=np.int32)
    part = np.zeros(p.shape[:-1], dtype=np.int32)

    is_horn = horns <= skull + 0.015
    is_eye = eye <= d + 0.015
    is_core = core <= d + 0.015
    is_jaw = d_jaw <= d + 0.015
    is_wing = wings <= d + 0.015

    in_socket = (socket < 0.08) & (~is_eye)
    mat[in_socket] = 1
    mat[is_horn] = 4
    mat[is_wing] = 0
    mat[is_wing & (py < 0.28) & (px > 0.62)] = 4  # glowing golden wing membranes!
    mat[is_jaw] = 1
    mat[is_core] = 3
    mat[is_eye] = 2

    part[is_jaw] = 1
    part[is_wing & (p[..., 0] < 0)] = 2
    part[is_wing & (p[..., 0] >= 0)] = 3
    return d, mat, part


def fit_sdf_to_3dgs(
    sdf_fn,
    palette_materials: dict[int, tuple[tuple[float, float, float], float, float]],
    target_n: int = BOSS_N,
    scale_xyz: float = 6400.0,
    seed: int = 42,
) -> list[dict]:
    """Sample exact SDF surface points, compute analytical normals + 3D Ambient Occlusion +
    3-point studio lighting, and select target_n cohesive Gaussian splats via FPS!"""
    rng = np.random.default_rng(seed)

    # 1. Sample 3D grid + Newton-project onto exact zero-isosurface (|sdf| < 0.004)
    gx = np.linspace(-1.48, 1.48, 44, dtype=np.float32)
    gy = np.linspace(-0.88, 0.88, 30, dtype=np.float32)
    gz = np.linspace(-0.78, 0.62, 26, dtype=np.float32)
    X, Y, Z = np.meshgrid(gx, gy, gz, indexing="ij")
    pts = np.stack([X, Y, Z], axis=-1).reshape(-1, 3)

    d, _, _ = sdf_fn(pts)
    mask = np.abs(d) < 0.14
    pts = pts[mask].copy()
    # Add minimal jitter to break grid lines without roughing up surface normals
    pts += rng.uniform(-0.008, 0.008, size=pts.shape).astype(np.float32)

    # 3 Newton-Raphson projection iterations directly onto exact SDF zero-surface!
    eps = 0.014
    ex = np.array([eps, 0.0, 0.0], dtype=np.float32)
    ey = np.array([0.0, eps, 0.0], dtype=np.float32)
    ez = np.array([0.0, 0.0, eps], dtype=np.float32)
    for _ in range(3):
        d0, _, _ = sdf_fn(pts)
        nx = sdf_fn(pts + ex)[0] - sdf_fn(pts - ex)[0]
        ny = sdf_fn(pts + ey)[0] - sdf_fn(pts - ey)[0]
        nz = sdf_fn(pts + ez)[0] - sdf_fn(pts - ez)[0]
        grad = np.stack([nx, ny, nz], axis=-1)
        gn = np.linalg.norm(grad, axis=-1, keepdims=True) + 1e-6
        pts -= (d0[:, None] * (grad / gn))

    d_final, mat, part = sdf_fn(pts)
    ok = np.abs(d_final) < 0.020
    pts, mat, part = pts[ok], mat[ok], part[ok]

    # Smooth analytical surface normals on zero-isosurface (eps=0.022 -> silky Phong shading!)
    eps_n = 0.022
    nx = sdf_fn(pts + np.array([eps_n, 0, 0], dtype=np.float32))[0] - sdf_fn(pts - np.array([eps_n, 0, 0], dtype=np.float32))[0]
    ny = sdf_fn(pts + np.array([0, eps_n, 0], dtype=np.float32))[0] - sdf_fn(pts - np.array([0, eps_n, 0], dtype=np.float32))[0]
    nz = sdf_fn(pts + np.array([0, 0, eps_n], dtype=np.float32))[0] - sdf_fn(pts - np.array([0, 0, eps_n], dtype=np.float32))[0]
    nrm = np.stack([nx, ny, nz], axis=-1)
    nrm /= (np.linalg.norm(nrm, axis=-1, keepdims=True) + 1e-6)

    # Real 3D Ambient Occlusion (4 steps along surface normal!)
    ao = np.ones(len(pts), dtype=np.float32)
    for k, step in enumerate((0.05, 0.11, 0.20, 0.34)):
        d_ao = sdf_fn(pts + nrm * step)[0]
        occ = np.clip((step - d_ao) / step, 0.0, 1.0)
        ao -= occ * (0.28 / (k + 1))
    ao = np.clip(ao, 0.18, 1.0)

    # Studio 3-point lighting (key upper-front-left, cyan/warm under-fill, rim glow!)
    l_key = np.array([-0.42, 0.62, -0.66], dtype=np.float32)
    l_key /= np.linalg.norm(l_key)
    l_fill = np.array([0.45, -0.58, -0.50], dtype=np.float32)
    l_fill /= np.linalg.norm(l_fill)
    v_dir = np.array([0.0, 0.0, -1.0], dtype=np.float32)
    h_vec = l_key + v_dir
    h_vec /= np.linalg.norm(h_vec)

    ndotl_key = np.clip(np.sum(nrm * l_key, axis=-1), 0.0, 1.0)
    ndotl_fill = np.clip(np.sum(nrm * l_fill, axis=-1), 0.0, 1.0)
    spec = np.clip(np.sum(nrm * h_vec, axis=-1), 0.0, 1.0) ** 14.0
    rim = (1.0 - np.clip(np.abs(np.sum(nrm * v_dir, axis=-1)), 0.0, 1.0)) ** 2.4

    # Evaluate final RGB for every surface point
    rgb = np.zeros((len(pts), 3), dtype=np.float32)
    imp = np.ones(len(pts), dtype=np.float32)
    for mid, (base_col, spec_str, emis_str) in palette_materials.items():
        m = mat == mid
        if not np.any(m):
            continue
        bc = np.array(base_col, dtype=np.float32)
        if emis_str > 0.5:
            # Emissive eyes / plasma reactor: bright glowing core with subtle Fresnel shading
            lit = bc[None, :] * (0.68 + 0.38 * ndotl_key[m, None]) + np.array([65, 65, 65]) * spec[m, None]
            imp[m] = 2.6  # prioritize eyes/core during FPS!
        else:
            amb = 0.24 * ao[m, None]
            dif = 0.76 * ndotl_key[m, None] * ao[m, None]
            fil = 0.22 * ndotl_fill[m, None] * ao[m, None]
            sp = spec_str * spec[m, None] * 140.0
            rm = rim[m, None] * 38.0
            lit = bc[None, :] * (amb + dif + fil) + sp + rm
        rgb[m] = np.clip(lit, 0.0, 255.0)

    # Importance-weighted Farthest-Point Sampling -> target_n evenly distributed, crisp splats!
    # Guarantee eyes & core get dense crisp detail!
    chosen = [int(np.argmax(imp))]
    min_d2 = np.full(len(pts), np.inf, dtype=np.float32)
    for _ in range(1, target_n):
        last = pts[chosen[-1]]
        d2 = np.sum((pts - last) ** 2, axis=1)
        min_d2 = np.minimum(min_d2, d2)
        score = min_d2 * imp
        score[chosen] = -1.0
        chosen.append(int(np.argmax(score)))

    # Estimate local nearest-neighbor spacing so splats seal seamlessly with ZERO holes & ZERO bloat!
    sel_pts = pts[chosen]
    sel_rgb = rgb[chosen]
    sel_mat = mat[chosen]
    sel_part = part[chosen]

    out: list[dict] = []
    for i in range(target_n):
        d2 = np.sum((sel_pts - sel_pts[i]) ** 2, axis=1)
        d2[i] = np.inf
        nn = float(np.sqrt(np.min(d2)))
        # Tight radius on eyes/core for crisp readability; smooth overlapping seal on armor!
        rad_world = nn * (0.95 if sel_mat[i] in (2, 3) else 1.25) * scale_xyz
        rad = max(460, min(1050, int(round(rad_world))))
        op = 64 if sel_mat[i] in (0, 1, 4) else 58  # solid armor, luminous eyes/core
        out.append(dict(
            x=int(round(sel_pts[i, 0] * scale_xyz)),
            y=int(round(sel_pts[i, 1] * scale_xyz)),
            z=int(round(sel_pts[i, 2] * scale_xyz)),
            rad=rad,
            rgb=(int(sel_rgb[i, 0]), int(sel_rgb[i, 1]), int(sel_rgb[i, 2])),
            op=op,
            part=int(sel_part[i]),
        ))
    return out


STATIC_SLOTS_160 = list(range(16, 128)) + list(range(144, 192))
assert len(STATIC_SLOTS_160) == 160
# CGRAM 208..255 (48 live colors!) are 3 independent 16-entry 60 FPS bioluminescent cyclic rings:
#   Ring 1 (208..223): Electric Aqua-White Meridian Vein cascade (streams down all 8 dome ribs!)
#   Ring 2 (224..239): Neon Magenta-Violet-Cyan Scalloped Rim & 4-Petal Heart pulse!
#   Ring 3 (240..255): Electric Gold-Cyan-Pink Filament Bead cascade (streams down delicate tendrils!)


def build_cyc_rings() -> tuple[list[tuple[int, int, int]], list[tuple[int, int, int]], bytes]:
    """Build 3 x 16-color 60 FPS cyclic bioluminescent rings for Phase 1 & Phase 2,
    returning (p1_48_rgb, p2_48_rgb, doubled_384B_bin for zero-copy NMI DMA!)."""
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

    # Phase 1 AURELIA-9: Ethereal deep-sea ctenophore / bioluminescent neon waves!
    p1_r1 = make_ring([
        (36, 136, 224), (56, 208, 255), (176, 252, 255), (255, 255, 255),
        (132, 248, 255), (44, 184, 248), (28, 112, 208), (28, 112, 208),
    ])
    p1_r2 = make_ring([
        (140, 32, 188), (228, 64, 224), (255, 168, 248), (255, 244, 255),
        (124, 236, 255), (64, 188, 255), (168, 44, 212), (120, 28, 168),
    ])
    p1_r3 = make_ring([
        (124, 108, 232), (80, 216, 255), (255, 228, 124), (255, 252, 224),
        (255, 136, 220), (168, 96, 244), (72, 180, 244), (96, 92, 208),
    ])

    # Phase 2 SOLARIS SERAPH: Blazing molten solar flare & electric-cyan halo waves!
    p2_r1 = make_ring([
        (184, 40, 24), (248, 116, 32), (255, 224, 96), (255, 252, 228),
        (255, 176, 52), (224, 68, 28), (168, 32, 24), (168, 32, 24),
    ])
    p2_r2 = make_ring([
        (48, 176, 232), (144, 248, 255), (255, 255, 255), (255, 232, 128),
        (255, 148, 48), (255, 212, 88), (96, 224, 255), (40, 152, 216),
    ])
    p2_r3 = make_ring([
        (188, 52, 24), (255, 148, 40), (255, 240, 140), (255, 255, 240),
        (255, 196, 68), (232, 80, 28), (168, 40, 24), (152, 36, 24),
    ])

    def pack_doubled(rings: list[list[tuple[int, int, int]]]) -> bytes:
        buf = bytearray()
        for ring in rings:
            words = [rgb888_to_bgr555(*c) for c in ring]
            for w in words + words:  # 32 words (64 B) -> sliding 16-word window at any offset!
                buf += struct.pack("<H", w)
        return bytes(buf)

    cyc_bin = pack_doubled([p1_r1, p1_r2, p1_r3]) + pack_doubled([p2_r1, p2_r2, p2_r3])
    return (p1_r1 + p1_r2 + p1_r3), (p2_r1 + p2_r2 + p2_r3), cyc_bin


def build_sin64_lut() -> bytes:
    """64-entry smooth signed int8 sine table (-32..+32) copied to WRAM for 60 FPS Lissajous & HDMA silk ripple!"""
    vals = [int(round(32.0 * math.sin(i * 2.0 * math.pi / 64.0))) for i in range(64)]
    return struct.pack("<64b", *vals)


def build_bell_stroke_luts() -> tuple[bytes, bytes]:
    """Asymmetric biological jellyfish propulsion LUTs (128 signed 16-bit entries each):
      - bell_stroke_lut: snappy contraction (0..31: +4400 -> -6000) + slow cosine glide flare (32..127)!
      - bell_surge_lut : coupled upward/forward propulsion impulse trailing the jet squeeze!
    """
    stroke = []
    surge = []
    for i in range(128):
        if i < 32:
            # Snappy, energetic bell squeeze!
            t = i / 32.0
            e = 0.5 - 0.5 * math.cos(t * math.pi)
            val = int(round(4400.0 - 10400.0 * e))
        else:
            # Slow, dreamy silk-parachute recovery glide!
            t = (i - 32) / 96.0
            e = 0.5 - 0.5 * math.cos(t * math.pi)
            val = int(round(-6000.0 + 10400.0 * e))
        stroke.append(val)
        # Propulsion surge peaks right after peak contraction (phase ~36), decays smoothly during coast!
        s_ph = ((i - 18) % 128) / 128.0
        s_val = int(round(920.0 * math.sin(s_ph * 2.0 * math.pi) - 260.0 * math.cos(s_ph * 4.0 * math.pi)))
        surge.append(s_val)
    return struct.pack("<128h", *stroke), struct.pack("<128h", *surge)


# 20 Hue Bases (each owns 8 contiguous CGRAM brightness levels: shade 0=deep shadow -> shade 7=bright specular!)
#   Hues 0..13 -> CGRAM 16..127 (14 x 8 = 112)
#   Hues 14..19 -> CGRAM 144..191 (6 x 8 = 48)
#   Live 60 FPS cyclic bioluminescent rings -> CGRAM 208..255 (48, untouched by real-time depth shading!)
HUE_BASE_SLOTS = [16 + h * 8 for h in range(14)] + [144 + h * 8 for h in range(6)]
assert len(HUE_BASE_SLOTS) == 20


def build_20x8_shaded_palette(
    hue_ramps: list[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]]
) -> tuple[np.ndarray, np.ndarray]:
    """Expand 20 (shadow, mid, specular) triples into 160 RGB entries (20 hues x 8 real-time view-space shades!)
    plus return the 20 midtone RGBs for nearest-hue matching."""
    assert len(hue_ramps) == 20
    pal160 = np.zeros((160, 3), dtype=np.uint8)
    mids = np.zeros((20, 3), dtype=np.float32)
    for h, (c_dark, c_mid, c_hi) in enumerate(hue_ramps):
        mids[h] = np.array(c_mid, dtype=np.float32)
        d = np.array(c_dark, dtype=np.float32)
        m = np.array(c_mid, dtype=np.float32)
        hi = np.array(c_hi, dtype=np.float32)
        for s in range(8):
            t = s / 7.0
            if t < 0.55:
                u = t / 0.55
                col = d * (1.0 - u) + m * u
            else:
                u = (t - 0.55) / 0.45
                col = m * (1.0 - u) + hi * u
            pal160[h * 8 + s] = np.clip(np.round(col), 0, 255).astype(np.uint8)
    return pal160, mids


AURELIA_20_HUES = [
    # 0..5: Translucent Sapphire / Cerulean / Teal / Aqua Glass Dome
    ((10, 14, 52),  (22, 54, 152),  (88, 184, 255)),   # 0: deep cosmic sapphire
    ((12, 22, 68),  (26, 86, 192),  (124, 224, 255)),  # 1: royal cerulean dome
    ((12, 34, 78),  (32, 134, 224), (168, 248, 255)),  # 2: luminous oceanic blue
    ((14, 48, 86),  (44, 186, 244), (220, 255, 255)),  # 3: electric cyan glass
    ((20, 66, 98),  (86, 228, 255), (255, 255, 255)),  # 4: bright aqua crown glass
    ((28, 20, 74),  (68, 56, 176),  (164, 176, 255)),  # 5: twilight indigo-cobalt blend
    # 6..9: Violet / Orchid / Magenta Bell Skirt Transitions
    ((28, 12, 58),  (86, 28, 148),  (188, 112, 255)),  # 6: deep abyssal violet
    ((40, 14, 68),  (132, 34, 184), (232, 132, 255)),  # 7: royal orchid
    ((52, 16, 72),  (184, 40, 196), (255, 164, 255)),  # 8: electric magenta skirt
    ((64, 22, 82),  (228, 72, 224), (255, 212, 255)),  # 9: neon rose-magenta
    # 10..11: Dark Recessed Sub-Umbrella Inner Cavity (stays dark-velvety so hollow bowl pops!)
    ((8, 6, 30),    (18, 10, 58),   (46, 24, 104)),    # 10: deep hollow cavity core
    ((14, 8, 42),   (34, 16, 84),   (78, 40, 148)),    # 11: hollow cavity rim shadow
    # 12..14: Radiant 4-Petal Bioluminescent Heart inside Hollow Bell
    ((72, 14, 58),  (196, 32, 148), (255, 128, 220)),  # 12: deep ruby-magenta petal
    ((92, 26, 80),  (248, 88, 198), (255, 196, 244)),  # 13: glowing hot-pink petal
    ((120, 64, 116),(255, 188, 244),(255, 252, 255)),  # 14: blinding white-pink heart nucleus
    # 15..16: Ruffled Pearlescent Lacy Oral Ribbons
    ((68, 28, 84),  (228, 116, 224),(255, 224, 255)),  # 15: rose-pearl oral ribbon
    ((48, 42, 92),  (184, 152, 248),(244, 236, 255)),  # 16: lavender-pearl lace fringe
    # 17..18: Hair-Thin Translucent Outer Stinging Filaments
    ((22, 48, 88),  (76, 196, 252), (212, 252, 255)),  # 17: ice-cyan filament
    ((44, 28, 88),  (164, 112, 248),(236, 216, 255)),  # 18: bioluminescent lilac filament
    # 19: Orbiting Volumetric Crystal-Medusa Satellite Pods (blazes gold-aqua in front, sapphire behind!)
    ((24, 34, 88),  (92, 224, 255), (255, 248, 184)),  # 19: volumetric satellite crystal-medusa!
]

SOLARIS_20_HUES = [
    ((36, 10, 12),  (132, 22, 22),  (236, 84, 52)),    # 0: obsidian crimson wing shadow
    ((48, 14, 12),  (176, 34, 24),  (255, 124, 60)),   # 1: molten ruby wing
    ((60, 20, 12),  (212, 52, 24),  (255, 164, 72)),   # 2: fiery vermilion
    ((72, 28, 12),  (236, 86, 28),  (255, 200, 96)),   # 3: blazing flame orange
    ((84, 40, 14),  (252, 132, 34), (255, 228, 128)),  # 4: solar orange mid-wing
    ((96, 56, 16),  (255, 172, 48), (255, 244, 172)),  # 5: bright amber plasma
    ((108, 72, 20), (255, 208, 76), (255, 252, 216)),  # 6: molten gold feather tips
    ((116, 88, 32), (255, 232, 132),(255, 255, 244)),  # 7: pale solar gold
    ((128, 108, 68),(255, 244, 196),(255, 255, 255)),  # 8: blinding white-gold core
    ((68, 22, 28),  (204, 68, 64),  (255, 172, 148)),  # 9: rose-ember flare
    ((48, 24, 14),  (148, 68, 24),  (244, 168, 88)),   # 10: bronze flame underside
    ((44, 16, 24),  (156, 36, 52),  (248, 124, 124)),  # 11: crimson corona
    ((16, 48, 80),  (48, 184, 236), (208, 255, 255)),  # 12: electric cyan halo
    ((28, 68, 96),  (116, 240, 255),(255, 255, 255)),  # 13: bright plasma-cyan
    ((76, 36, 16),  (228, 108, 32), (255, 216, 112)),  # 14: magma ribbon upper
    ((88, 52, 18),  (248, 152, 44), (255, 236, 152)),  # 15: magma ribbon mid
    ((100, 68, 24), (255, 196, 72), (255, 248, 196)),  # 16: magma ribbon tip
    ((56, 18, 16),  (188, 48, 28),  (255, 144, 80)),   # 17: deep coal flame
    ((80, 44, 36),  (236, 140, 96), (255, 228, 196)),  # 18: hot ash highlight
    ((24, 52, 92),  (124, 232, 255),(255, 252, 200)),  # 19: orbiting solar-cyan shield pods!
]


def quantize_boss_20x8(
    splats: list[dict],
    hue_ramps: list[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]],
) -> tuple[np.ndarray, list[dict]]:
    """Map static splats to their nearest 20-hue BASE slot (multiple of 8: hue*8 + 0)!
    GsuShadeBuckets dynamically adds live view-space 3D depth+light shade (0..7) EVERY frame!
    Cyclic splats (208..255) pass straight through untouched for 60 FPS bioluminescence!"""
    pal160, mids = build_20x8_shaded_palette(hue_ramps)
    weights = np.array([2.0, 4.0, 3.0], dtype=np.float32)
    out = []
    for s in splats:
        ns = dict(s)
        if "cyc_col" in s:
            ns["col"] = int(s["cyc_col"])
        elif "hue" in s:
            ns["col"] = HUE_BASE_SLOTS[int(s["hue"])]
        else:
            c = np.array(s["rgb"], dtype=np.float32)
            best = int(np.argmin(np.sum(((mids - c) ** 2) * weights, axis=1)))
            ns["col"] = HUE_BASE_SLOTS[best]
        out.append(ns)
    return pal160, out


def pack_splat_list(lst: list[dict]) -> bytes:
    buf = bytearray()
    for i, s in enumerate(lst):
        x = max(-16000, min(16000, int(s["x"])))
        y = max(-16000, min(16000, int(s["y"])))
        z = max(-16000, min(16000, int(s["z"])))
        rad = max(200, min(1600, int(s["rad"])))
        col_op = (max(1, min(64, int(s["op"]))) << 8) | (int(s["col"]) & 0xFF)
        sat_id = int(s.get("sat", 0)) & 3
        sidx = (sat_id << 10) | ((int(s["part"]) & 3) << 8) | (i & 0xFF)
        buf += struct.pack("<hhhHHH", x, y, z, rad, col_op, sidx)
    return bytes(buf)


def gen_cgram_and_hdma(
    pal1_rgb: np.ndarray,
    pal2_rgb: np.ndarray,
    cyc1_rgb: list[tuple[int, int, int]],
    cyc2_rgb: list[tuple[int, int, int]],
) -> tuple[bytes, bytes, bytes, bytes]:
    """Build:
      - palette_p1.bin (512B): BG2 Axelay Trench (0..15), Boss P1 112-color 3DGS (16..127),
        OAM Pal 0 Solid Ship/HUD (128..143), OAM Pal 4 ADDITIVE GLOW Lasers/Orbs (192..207)!
      - palette_p2_boss.bin (224B): Boss P2 112-color 3DGS (CGRAM 16..127)!
      - hdma_sky.bin (544B): 52-band silky Space Sky + Glowing Horizon (P1 indigo/magenta, P2 crimson/amber)
      - hdma_trench.bin (8 x 128B = 1024B): 8-phase 60 FPS Axelay Perspective Floor BG2VOFS tables!
    """
    cgram = [0] * 256

    # --- CGRAM 0..15: BG2 4bpp Axelay 3D Neon Trench + Star Sky ---
    bg2 = [
        (8, 8, 26),      # 0: backdrop (overridden per 4-lines by HDMA sky!)
        (16, 12, 42),    # 1: distant trench dark indigo
        (28, 16, 62),    # 2: trench panel dark violet
        (44, 22, 86),    # 3: trench panel mid violet
        (76, 34, 132),   # 4: trench rim glow
        (40, 152, 228),  # 5: neon cyan grid dim
        (96, 232, 255),  # 6: neon cyan grid bright
        (232, 60, 172),  # 7: neon magenta horizon stripe
        (255, 148, 224), # 8: bright pink-white horizon glint
        (248, 250, 255), # 9: crisp white 1px star
        (160, 184, 240), # 10: blue star
        (248, 212, 120), # 11: gold star
        (18, 28, 52),    # 12: carrier deck metal dark
        (36, 52, 84),    # 13: carrier deck metal mid
        (248, 128, 48),  # 14: warning orange accent
        (255, 244, 200), # 15: bright specular line
    ]
    for i, rgb in enumerate(bg2):
        cgram[i] = rgb888_to_bgr555(*rgb)

    # --- 160 Static Smooth 3D Mode 3 Boss Colors + 48 Live 60 FPS Bioluminescent Cyclic Colors (208 total!) ---
    for i, slot in enumerate(STATIC_SLOTS_160):
        cgram[slot] = rgb888_to_bgr555(int(pal1_rgb[i, 0]), int(pal1_rgb[i, 1]), int(pal1_rgb[i, 2]))
    for i, rgb in enumerate(cyc1_rgb):
        cgram[208 + i] = rgb888_to_bgr555(*rgb)

    # --- CGRAM 128..143: OAM Pal 0 (100% Opaque Starfighter, Reticle, HUD, Shadow!) ---
    oam0 = [
        (0, 0, 0),       # 0: transparent
        (16, 20, 36),    # 1: crisp dark outline / ground shadow
        (76, 92, 120),   # 2: ship steel shadow
        (136, 156, 184), # 3: ship steel mid
        (212, 228, 244), # 4: ship specular highlight
        (36, 112, 216),  # 5: cockpit glass blue
        (88, 228, 255),  # 6: cyan trim / shield fill
        (248, 252, 255), # 7: pure white HUD text
        (248, 212, 64),  # 8: gold reticle / HP frame
        (232, 56, 48),   # 9: red reticle / wing stripe / HP fill
        (255, 136, 36),  # 10: orange thruster flame
        (255, 228, 112), # 11: yellow thruster core
        (52, 20, 32),    # 12: HUD bar empty dark
        (68, 84, 112),   # 13: HUD frame silver
        (48, 56, 80),    # 14: engine nozzle dark
        (88, 224, 128),  # 15: emerald accent
    ]
    for i, rgb in enumerate(oam0):
        cgram[128 + i] = rgb888_to_bgr555(*rgb)

    # --- CGRAM 192..207: OAM Pal 4 (SNES HARDWARE ADDITIVE COLOR-MATH GLOW! Main + Sub!) ---
    # Darker RGB values add cleanly without clipping to pure white, creating lush luminous bloom!
    oam4_glow = [
        (0, 0, 0),       # 0: transparent
        (16, 44, 72),    # 1: soft cyan halo edge
        (36, 116, 168),  # 2: medium cyan laser glow
        (88, 200, 232),  # 3: bright cyan laser inner
        (184, 240, 255), # 4: hot white-cyan beam core
        (96, 16, 72),    # 5: magenta orb outer halo
        (168, 36, 132),  # 6: hot magenta orb mid
        (232, 116, 200), # 7: bright pink orb inner
        (255, 220, 244), # 8: white-pink orb core
        (96, 56, 8),     # 9: golden starburst outer glow
        (188, 132, 24),  # 10: bright gold bloom
        (244, 212, 96),  # 11: blazing yellow bloom core
        (255, 248, 212), # 12: white-hot flash
        (32, 16, 48),    # 13: soft purple shadow aura
        (48, 168, 96),   # 14: plasma bomb green-cyan
        (240, 248, 255), # 15: specular white
    ]
    for i, rgb in enumerate(oam4_glow):
        cgram[192 + i] = rgb888_to_bgr555(*rgb)

    pal_p1_bin = b"".join(struct.pack("<H", c) for c in cgram)
    cgram_p2 = list(cgram)
    for i, slot in enumerate(STATIC_SLOTS_160):
        cgram_p2[slot] = rgb888_to_bgr555(int(pal2_rgb[i, 0]), int(pal2_rgb[i, 1]), int(pal2_rgb[i, 2]))
    for i, rgb in enumerate(cyc2_rgb):
        cgram_p2[208 + i] = rgb888_to_bgr555(*rgb)
    pal_p2_bin = b"".join(struct.pack("<H", c) for c in cgram_p2)

    # --- Silky HDMA Space Sky + Horizon Bloom (52 bands x 4 lines = 208 lines, padded 272B each) ---
    # Sky runs y=0..135 (34 bands), Horizon glows brightly at y=136..143, Trench base darkens y=144..207!
    def make_hdma_sky(sky_stops: list[tuple[int, int, int]], floor_stops: list[tuple[int, int, int]]) -> bytes:
        tbl = bytearray()
        for i in range(52):
            if i < 35:
                u = i / 34.0 * (len(sky_stops) - 1)
                idx = min(len(sky_stops) - 2, int(u))
                f = u - idx
                c0, c1 = sky_stops[idx], sky_stops[idx + 1]
            else:
                u = (i - 35) / 16.0 * (len(floor_stops) - 1)
                idx = min(len(floor_stops) - 2, int(u))
                f = u - idx
                c0, c1 = floor_stops[idx], floor_stops[idx + 1]
            r = int(round(c0[0] * (1.0 - f) + c1[0] * f))
            g = int(round(c0[1] * (1.0 - f) + c1[1] * f))
            b = int(round(c0[2] * (1.0 - f) + c1[2] * f))
            c15 = rgb888_to_bgr555(r, g, b)
            tbl += bytes([4, 0, 0, c15 & 0xFF, (c15 >> 8) & 0xFF])
        tbl += b"\x00"
        tbl += b"\x00" * (272 - len(tbl))
        return bytes(tbl)

    sky_p1 = make_hdma_sky(
        [(6, 8, 24), (12, 14, 44), (26, 18, 72), (62, 24, 108), (124, 40, 136)],
        [(52, 20, 76), (24, 12, 46), (12, 8, 28)],
    )
    sky_p2 = make_hdma_sky(
        [(14, 4, 12), (28, 8, 20), (58, 16, 22), (108, 34, 22), (156, 68, 28)],
        [(76, 24, 16), (36, 12, 12), (18, 6, 10)],
    )
    hdma_sky = sky_p1 + sky_p2

    # --- 8-Phase 60 FPS Axelay 3D Perspective Trench BG2VOFS HDMA Tables (Mode $02 -> $2110) ---
    # Above y=136: static sky (BG2VOFS = 0, displays BG2 rows 0..16 = crisp stars!).
    # Below y=136 (y=136..211, 38 bands x 2 lines = 76 lines):
    #   Map perspective depth z = 1400 / (dy + 5) into BG2 rows 18..31 (y_tile = 144..255, repeating 64px stripe!)
    #   Because BG2 displays tile_y = (screen_y + BG2VOFS) & 255, we set:
    #     BG2VOFS = (144 + ((int(z) - phase*8) & 63) - screen_y) & 0x1FF!
    #   As phase cycles 0..7 at 60 FPS, glowing horizontal grid lines rush toward the bottom of the screen!
    hdma_trench = bytearray()
    for phase in range(8):
        tbl = bytearray()
        # Hold BG2VOFS = 0 for top 136 scanlines (127 + 9)
        tbl += bytes([127, 0, 0])
        tbl += bytes([9, 0, 0])
        # Perspective floor bands: 38 bands x 2 lines (y = 136..211)
        for band in range(38):
            sy = 136 + band * 2
            dy = sy - 134  # 2..76
            z = 760.0 / (dy + 4.0)  # dense at horizon, wide & fast in foreground!
            tex_y = 144 + ((int(round(z * 4.5)) - phase * 8) & 63)
            vofs = (tex_y - sy) & 0x01FF
            tbl += bytes([2, vofs & 0xFF, (vofs >> 8) & 0xFF])
        tbl += b"\x00"
        assert len(tbl) <= 128
        tbl += b"\x00" * (128 - len(tbl))
        hdma_trench += tbl

    return pal_p1_bin, pal_p2_bin, hdma_sky, bytes(hdma_trench)


def gen_bg2_trench_tiles_and_map() -> tuple[bytes, bytes]:
    """Generate BG2 4bpp tiles (32 tiles = 1,024 B) + 32x32 tilemap (2,048 B):
      - Rows 0..16 (y=0..135): Clean sparse 1px stars on transparent void
      - Row 17 (y=136..143): Glowing neon magenta-cyan horizon line
      - Rows 18..25 (y=144..207, 64px repeating Axelay texture!):
          Perspective neon grid pattern with glowing cyan longitudinal rails & horizontal speed bars!
    """
    tiles: list[bytes] = []

    # Tile 0: pure transparent sky void
    tiles.append(encode_4bpp_tile([[0] * 8 for _ in range(8)]))
    # Tiles 1..5: crisp sparse 1px stars
    star_pos = [(2, 5, 9), (6, 2, 10), (3, 3, 9), (5, 6, 11), (1, 1, 10)]
    for sy, sx, col in star_pos:
        t = [[0] * 8 for _ in range(8)]
        t[sy][sx] = col
        tiles.append(encode_4bpp_tile(t))

    # Tile 6: Glowing Horizon Line (y=136..143)
    t6 = [[0] * 8 for _ in range(8)]
    t6[5] = [7] * 8
    t6[6] = [8] * 8
    t6[7] = [6] * 8
    tiles.append(encode_4bpp_tile(t6))

    # Tile 7: Axelay Trench Dark Void Floor with subtle metallic longitudinal seam (col 5 dim cyan)
    t7 = [[0] * 8 for _ in range(8)]
    for y in range(8):
        t7[y][0] = 5
        t7[y][4] = 1
    tiles.append(encode_4bpp_tile(t7))

    # Tile 8: Axelay Trench Bright Glowing Horizontal Speed Bar (rows 0..1 bright cyan 6 + magenta 7!)
    t8 = [[0] * 8 for _ in range(8)]
    for y in range(8):
        t8[y][0] = 6
    t8[0] = [6] * 8
    t8[1] = [5] * 8
    t8[0][0] = 15
    tiles.append(encode_4bpp_tile(t8))

    # Tile 9: Axelay Trench Center Runway Spine (bright dual neon rails!)
    t9 = [[0] * 8 for _ in range(8)]
    for y in range(8):
        t9[y][0] = 7
        t9[y][7] = 7
        t9[y][3] = 5
        t9[y][4] = 5
    tiles.append(encode_4bpp_tile(t9))

    # Tile 10: Center Runway + Horizontal Speed Bar intersection
    t10 = [row[:] for row in t9]
    t10[0] = [8] * 8
    t10[1] = [7] * 8
    tiles.append(encode_4bpp_tile(t10))

    # Tile 11: Outer Trench Wall Pillar / Neon Rib
    t11 = [[1] * 8 for _ in range(8)]
    for y in range(8):
        t11[y][0] = 4
        t11[y][1] = 3
        t11[y][7] = 6
    tiles.append(encode_4bpp_tile(t11))

    # Tile 12: Outer Trench Wall + Horizontal Speed Bar
    t12 = [row[:] for row in t11]
    t12[0] = [6] * 8
    t12[1] = [5] * 8
    tiles.append(encode_4bpp_tile(t12))

    while len(tiles) < 16:
        tiles.append(encode_4bpp_tile([[0] * 8 for _ in range(8)]))

    # Build 32x32 BG2 Tilemap (2,048 B)
    tmap = bytearray()
    for row in range(32):
        for col in range(32):
            if row < 17:
                # Sparse stars
                h = ((col + 5) ^ 0x1B) + row * 7
                m = h & 0x1F
                tid = m if 1 <= m <= 5 else 0
            elif row == 17:
                tid = 6  # glowing horizon line
            else:
                # Repeating 8-row (64px) Axelay neon cyber-trench texture!
                is_bar = ((row - 18) & 3) == 0
                if col in (15, 16):
                    tid = 10 if is_bar else 9
                elif col < 4 or col >= 28:
                    tid = 12 if is_bar else 11
                else:
                    tid = 8 if is_bar else 7
            tmap += struct.pack("<H", tid)
    return b"".join(tiles), bytes(tmap)


def sprite_16x16_to_4bpp(grid: list[str], cmap: dict[str, int]) -> list[bytes]:
    out = []
    for ty in (0, 8):
        for tx in (0, 8):
            sub = [[cmap[grid[ty + y][tx + x]] for x in range(8)] for y in range(8)]
            out.append(encode_4bpp_tile(sub))
    return out


def gen_oam_tiles() -> bytes:
    """Build 128 4bpp OAM tiles (4,096 B = 8 VRAM rows of 16 tiles @ $6000):
      Rows 0-1:
        $00/$02/$04/$06: 32x32 Starfighter NEUTRAL (Pal 0 opaque)
        $08: 16x16 Red-Gold Reticle Corner (Pal 0)
        $0A: 16x16 Additive-Glow Diagonal Laser Streak (Pal 4 -> hardware bloom!)
        $0C: 16x16 Additive-Glow Impact Starburst Bloom (Pal 4!)
        $0E: 16x16 Additive-Glow Enemy Plasma Orb Mid (Pal 4!)
      Rows 2-3:
        $20/$22/$24/$26: 32x32 Starfighter BANKED LEFT (Pal 0)
        $28/$2A/$2C/$2E: 32x32 Starfighter BANKED RIGHT (Pal 0)
      Rows 4-5:
        $40: 8x8 Far Enemy Plasma Dot (Pal 4)
        $41: 8x8 3D Warp Star (Pal 4)
        $42: 16x16 Boss Ground Shadow Oval on 3D Trench (Pal 0 dark!)
        $44/$46: 32x32 Close-Up Blazing Enemy Plasma Orb (4x mirrored $44 on Pal 4!)
      Rows 6-7 ($60..$7F): Crisp 8x8 HUD digits '0'..'9', 'P','H','S','F', HP & Shield bar pips!
    """
    cmap0 = {
        ".": 0, "k": 1, "d": 2, "s": 3, "h": 4, "b": 5, "c": 6,
        "w": 7, "g": 8, "r": 9, "o": 10, "y": 11, "x": 12, "a": 13, "n": 14, "e": 15,
    }
    cmap4 = {
        ".": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6,
        "7": 7, "8": 8, "9": 9, "a": 10, "b": 11, "c": 12, "p": 13, "g": 14, "w": 15,
    }

    ship_c = [
        "...............kk...............",
        "..............khhk..............",
        ".............khsshk.............",
        ".............kshhsk.............",
        "............ksshhssk............",
        "............kssbbssk............",
        "...........kssbbbbssk...........",
        "...........kssbwwbssk...........",
        "..........kssdbbbbddsk..........",
        ".........kssddbbbbddssk.........",
        "......kk.kssddbbbbddssk.kk......",
        ".....kcckkssddddddddsskkcck.....",
        ".....khhkkssdhhhhhhdsskkhhk.....",
        "....kssskkssdhhsshhdsskksssk....",
        "....kssddkssddhhhhddsskkddsk....",
        "...kssdddkssddddddddsskdddssk...",
        "..kssddsskkssddssddsskkssddssk..",
        ".kssddsshkksddddddddskkhssddssk.",
        "kssddsshhkksddnnnnnnskhhssddsssk",
        "krrrsshhdkksddnkkknnskdhssrrrssk",
        "krrkkhhddkksddnkkknnskddhhkkrrsk",
        ".kk.khhddkkssdnkkknnskddhhk..kk.",
        "....kddddk.ksdnkkknnskddddk.....",
        ".....kkkk..kssnkkknssk.kkkk.....",
        "...........kddnkkknndk..........",
        "...........knnnkkknnnk..........",
        "...........koyokkkoyok..........",
        "...........koyokkkoyok..........",
        "............kcyk.kcyk...........",
        "............kcck.kcck...........",
        ".............kk...kk............",
        "................................",
    ]
    # Banked Left 32x32 Starfighter (left wing dipped down-left, right wing raised & foreshortened!)
    ship_l = [
        ".............kk.................",
        "............khhk................",
        "...........khsshk...............",
        "...........kshhsk...............",
        "..........ksshhssk..............",
        "..........kssbbssk..............",
        ".........kssbbbbssk.............",
        ".........kssbwwbssk.............",
        "........kssdbbbbddsk............",
        ".......kssddbbbbddssk...........",
        ".....kkkssddbbbbddsskkk.........",
        "....kcckssddddddddsskcck........",
        "...khhkssdhhhhhhdsskkhhk........",
        "..kssskssdhhsshhdsskksssk.......",
        ".kssddkssddhhhhddsskkssddk......",
        "kssdddkssddddddddsskkssddsk.....",
        "krrsshkssddssddsskkssddsshk.....",
        "krrkhhksddddddddskkssddsshhk....",
        ".kkkhhksddnnnnnnskksddssrrrk....",
        "...kddksddnkkknnskksddkkrrrk....",
        "....kk.ksdnkkknnskksddk..kk.....",
        ".......ksdnkkknnskddddk.........",
        "........ksnkkknnsk.kkk..........",
        "........kdnkkknndk..............",
        "........knnnkknnnk..............",
        "........koyokkoyok..............",
        ".........kcykkcyk...............",
        ".........kcckkcck...............",
        "..........kk..kk................",
        "................................",
        "................................",
        "................................",
    ]
    ship_r = [row[::-1] for row in ship_l]

    reticle = [
        "................",
        ".rrrrrrrr.......",
        ".rggggggr.......",
        ".rgwwwwgr.......",
        ".rgwkkkkr.......",
        ".rgwk...........",
        ".rgwk...........",
        ".rgwk...........",
        ".rggk...........",
        ".rrrk...........",
        "................",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]

    # $0A (Pal 4 Additive Glow): Sleek Steeply-Converging Twin Laser Lance (1:4 slope matches wingtip->reticle!)
    beam_glow = [
        ".......1234321..",
        ".......1234321..",
        ".......1234321..",
        "......12344321..",
        "......12344321..",
        "......12344321..",
        "......12344321..",
        ".....12344321...",
        ".....12344321...",
        ".....12344321...",
        ".....12344321...",
        "....12344321....",
        "....12344321....",
        "....12344321....",
        "....1234321.....",
        "....1234321.....",
    ]

    # $0C (Pal 4 Additive Glow): Blazing Gold-White Impact Bloom Starburst!
    bloom_glow = [
        ".......9a.......",
        "......9ab9......",
        "..99..abca..99..",
        "..9ab.abca.ba9..",
        "...9bbccccbb9...",
        "....abccccba....",
        "99aabccccccbaa99",
        "abbccccccccccbba",
        "abbccccccccccbba",
        "99aabccccccbaa99",
        "....abccccba....",
        "...9bbccccbb9...",
        "..9ab.abca.ba9..",
        "..99..abca..99..",
        "......9ab9......",
        ".......9a.......",
    ]

    # $0E (Pal 4 Additive Glow): Medium 16x16 Enemy Magenta Plasma Orb
    orb_mid = [
        ".....555555.....",
        "...5566666655...",
        "..566777777665..",
        ".56778888887765.",
        ".56788wwww88765.",
        "5678wwwwwwww8765",
        "5678wwwwwwww8765",
        "5678wwwwwwww8765",
        "5678wwwwwwww8765",
        ".56788wwww88765.",
        ".56778888887765.",
        "..566777777665..",
        "...5566666655...",
        ".....555555.....",
        "................",
        "................",
    ]

    # $42 (Pal 0): Soft Ground Shadow Oval under Boss on 3D Trench!
    shadow = [
        "................",
        "................",
        "................",
        "....k.k.k.k.....",
        "..k.k.k.k.k.k...",
        ".k.kkkkkkkkk.k..",
        "k.kkkkkkkkkkk.k.",
        "k.kkkkkkkkkkk.k.",
        ".k.kkkkkkkkk.k..",
        "..k.k.k.k.k.k...",
        "....k.k.k.k.....",
        "................",
        "................",
        "................",
        "................",
        "................",
    ]

    # $44 (Pal 4 Additive Glow): Top-Left Quadrant of HUGE 32x32 Close-Up Plasma Orb (4x mirrored!)
    orb_big_tl = [
        "..........555555",
        "........55666666",
        "......5566677777",
        ".....56677777888",
        "....56677888888w",
        "...5677888wwwwww",
        "..567788wwwwwwww",
        "..56788wwwwwwwww",
        ".56788wwwwwwwwww",
        ".5678wwwwwwwwwww",
        "56788wwwwwwwwwww",
        "5678wwwwwwwwwwww",
        "5678wwwwwwwwwwww",
        "5678wwwwwwwwwwww",
        "5678wwwwwwwwwwww",
        "5678wwwwwwwwwwww",
    ]

    zero = encode_4bpp_tile([[0] * 8 for _ in range(8)])
    tiles = [zero] * 128

    def place16(row_pair: int, col: int, grid: list[str], cmap: dict[str, int]) -> None:
        base = row_pair * 32 + col
        q = sprite_16x16_to_4bpp(grid, cmap)
        tiles[base] = q[0]
        tiles[base + 1] = q[1]
        tiles[base + 16] = q[2]
        tiles[base + 17] = q[3]

    def place32(row_pair: int, col0: int, grid32: list[str]) -> None:
        place16(row_pair, col0 + 0, [r[:16] for r in grid32[:16]], cmap0)
        place16(row_pair, col0 + 2, [r[16:] for r in grid32[:16]], cmap0)
        place16(row_pair, col0 + 4, [r[:16] for r in grid32[16:]], cmap0)
        place16(row_pair, col0 + 6, [r[16:] for r in grid32[16:]], cmap0)

    place32(0, 0, ship_c)
    place16(0, 8, reticle, cmap0)
    place16(0, 10, beam_glow, cmap4)
    place16(0, 12, bloom_glow, cmap4)
    place16(0, 14, orb_mid, cmap4)

    place32(1, 0, ship_l)
    place32(1, 8, ship_r)

    # $40: 8x8 Far Enemy Plasma Dot (Pal 4)
    t40 = [[0] * 8 for _ in range(8)]
    for y in range(2, 6):
        for x in range(2, 6):
            t40[y][x] = 8 if (3 <= x <= 4 and 3 <= y <= 4) else 6
    tiles[64] = encode_4bpp_tile(t40)

    # $41: 8x8 Glowing 3D Warp Star (Pal 4)
    t41 = [[0] * 8 for _ in range(8)]
    t41[3][3] = t41[3][4] = t41[4][3] = t41[4][4] = 4
    t41[2][3] = t41[5][4] = 2
    tiles[65] = encode_4bpp_tile(t41)

    place16(2, 2, shadow, cmap0)
    place16(2, 4, orb_big_tl, cmap4)

    # Row 6 ($60..$6F): Crisp 8x8 OAM HUD digits & framed bar pips (Pal 0!)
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
        "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
        "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
        "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
        "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    }
    for idx, ch in enumerate("0123456789PHSF"):
        px = [[0] * 8 for _ in range(8)]
        rows = font5x7[ch]
        for y in range(7):
            for x in range(5):
                if rows[y][x] == "1":
                    px[y][x + 1] = 7
                    if y + 1 < 8 and px[y + 1][x + 2] == 0:
                        px[y + 1][x + 2] = 1
        tiles[96 + idx] = encode_4bpp_tile(px)

    # $6E (110): Framed Red/Gold Boss HP Bar Pip
    hp_pip = [[0] * 8 for _ in range(8)]
    hp_pip[1] = [8] * 8
    hp_pip[6] = [8] * 8
    for y in range(2, 6):
        hp_pip[y] = [9, 9, 9, 1, 9, 9, 9, 1]
    tiles[110] = encode_4bpp_tile(hp_pip)

    # $6F (111): Framed Cyan/Silver Shield Bar Pip
    sh_pip = [[0] * 8 for _ in range(8)]
    sh_pip[1] = [13] * 8
    sh_pip[6] = [13] * 8
    for y in range(2, 6):
        sh_pip[y] = [6, 6, 6, 1, 6, 6, 6, 1]
    tiles[111] = encode_4bpp_tile(sh_pip)

    # $70 (112): Empty Framed Bar Pip
    em_pip = [[0] * 8 for _ in range(8)]
    em_pip[1] = [13] * 8
    em_pip[6] = [13] * 8
    for y in range(2, 6):
        em_pip[y] = [12] * 8
    tiles[112] = encode_4bpp_tile(em_pip)

    return b"".join(tiles)  # 128 x 32 = 4,096 B


def gen_aurelia9_112(n: int = BOSS_N) -> list[dict]:
    """Phase 1: AURELIA-9 — High-FPS Curated 576-Splat Bioluminescent Jellyfish (492 main + 84 orbiting satellites!):
      - Tuned radii so normal hover hits the ultra-fast 1-byte r=2..3 bitmask stamp path (2x faster!)
        while close dive-bombs & oncoming windshield chunks naturally swell to r=4!
      - 20-hue x 8-shade REAL-TIME view-space 3D depth+light shading + 48 live 60 FPS cyclic bioluminescent colors!
      - 3 Orbiting Volumetric Mini-Medusa Crystal Pods (sat=1,2,3) in the SAME 3DGS Z-buffer!
    """
    out: list[dict] = []
    ga = math.pi * (3.0 - math.sqrt(5.0))

    # 1a. Outer Translucent Glass Umbrella Saucer-Dome Shell (124 splats, part=0, real-time shaded hues 0..9!)
    n_shell = 124
    for i in range(n_shell):
        u = (i + 0.5) / n_shell
        phi = u * (math.pi * 0.56)
        th = ga * i
        rib = math.cos(8.0 * th)
        scallop = 1.0 + 0.11 * rib * math.sin(phi) + 0.16 * (u ** 3)
        r_ring = math.sin(phi) * 8900.0 * scallop
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.92
        y = 1450.0 + math.cos(phi) * 5350.0 - 360.0 * rib * (u ** 2)
        if u < 0.22:
            hue = 4
        elif u < 0.45:
            hue = 3 if rib > 0 else 2
        elif u < 0.72:
            hue = 2 if rib > 0 else 1
        elif u < 0.88:
            hue = 5 if rib > -0.2 else 6
        else:
            hue = 8 if rib > 0 else 7
        rad = int(530 - 80 * u)  # r=3 (7x7 fast 1-byte stamp!) at hover, swells to r=4 on dive-bomb!
        op = 60 if u < 0.75 else 64
        out.append(dict(x=x, y=y, z=z, rad=rad, rgb=(64, 192, 255), hue=hue, op=op, part=0, sat=0))

    # 1b. Eight Crisp Curved 3D Meridian Veins — 60 FPS Cascading Aqua-White Plasma (64 splats = 8 x 8, Ring 1: 208..223!)
    for rib_k in range(8):
        th = (rib_k / 8.0) * 2.0 * math.pi
        for j in range(8):
            u = (j + 0.5) / 8.0
            phi = u * (math.pi * 0.57)
            scallop = 1.0 + 0.11 * math.sin(phi) + 0.16 * (u ** 3)
            r_ring = math.sin(phi) * 9150.0 * scallop
            x = math.cos(th) * r_ring
            z = math.sin(th) * r_ring * 0.92
            y = 1480.0 + math.cos(phi) * 5500.0 - 360.0 * (u ** 2)
            phase = int(u * 15.9) & 15
            out.append(dict(x=x, y=y, z=z, rad=410, rgb=(120, 248, 255), op=64, part=0, sat=0, cyc_col=208 + phase))

    # 1c. Crisp 360-deg Scalloped Margin Skirt — 60 FPS Ctenophore Shimmer (40 splats, Ring 2: 224..239!)
    for i in range(40):
        th = (i / 40.0) * 2.0 * math.pi
        rib = math.cos(8.0 * th)
        scallop = 1.15 + 0.12 * rib
        r_ring = 8780.0 * scallop
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.92
        y = 1320.0 - 420.0 * rib
        phase = (i * 16 // 20) & 15
        out.append(dict(x=x, y=y, z=z, rad=420, rgb=(236, 96, 255), op=64, part=0, sat=0, cyc_col=224 + phase))

    # 1d. Recessed Dark Concave Inner Sub-Umbrella Bowl (28 splats, part=0, hues 10..11)
    for i in range(28):
        u = 0.22 + 0.72 * ((i + 0.5) / 28.0)
        phi = u * (math.pi * 0.52)
        th = ga * i
        r_ring = math.sin(phi) * 6800.0
        x = math.cos(th) * r_ring
        z = math.sin(th) * r_ring * 0.90
        y = 1550.0 + math.cos(phi) * 3800.0
        out.append(dict(x=x, y=y, z=z, rad=480, rgb=(24, 12, 64), hue=10 if u < 0.6 else 11, op=64, part=0, sat=0))

    # 2. Radiant 4-Petal Horseshoe Bioluminescent Heart inside Hollow Bell (72 splats, part=1, hues 12..14)
    n_core = 72
    for i in range(n_core):
        t = (i + 0.5) / n_core
        yu = 1.0 - 2.0 * t
        rr = math.sqrt(max(0.0, 1.0 - yu * yu))
        th = ga * i
        petal = 1.0 + 0.34 * math.sin(4.0 * th) * rr
        layer = 0.35 + 0.65 * ((i % 5) / 4.0)
        cr = 3950.0 * layer * petal
        x = math.cos(th) * rr * cr
        y = 2250.0 + yu * 2650.0 * layer
        z = math.sin(th) * rr * cr * 0.88
        if i % 5 == 0:
            phase = int(layer * 15.0) & 15
            out.append(dict(x=x, y=y, z=z, rad=450, rgb=(255, 160, 240), op=64, part=1, sat=0, cyc_col=224 + phase))
        else:
            hue = 14 if layer < 0.54 else (13 if yu > -0.1 else 12)
            out.append(dict(x=x, y=y, z=z, rad=470, rgb=(255, 120, 212), hue=hue, op=64, part=1, sat=0))

    # 3a. Four Lush Ruffled Pearlescent-Pink Lacy Inner Oral Ribbons (76 splats = 4 x 19, part=2/3)
    for arm in range(4):
        base_th = (arm / 4.0) * 2.0 * math.pi + 0.40
        for sub in range(19):
            s = sub / 18.0
            helix = base_th + s * 3.1
            ruffle = math.sin(s * 14.0 + arm * 1.7) * (580.0 + 720.0 * s)
            r_arm = 2550.0 * (1.0 - 0.30 * s) + ruffle
            x = math.cos(helix) * r_arm
            z = math.sin(helix) * r_arm * 0.88
            y = 1400.0 - s * 8400.0
            rad = int(410 - 150 * s)
            part = 2 + (arm & 1)
            if sub % 4 == 2:
                phase = int(s * 15.9) & 15
                out.append(dict(x=x, y=y, z=z, rad=max(260, rad), rgb=(255, 190, 244), op=64, part=part, sat=0, cyc_col=224 + phase))
            else:
                hue = 15 if s < 0.52 else 16
                out.append(dict(x=x, y=y, z=z, rad=rad, rgb=(232, 140, 232), hue=hue, op=60, part=part, sat=0))

    # 3b. Eight Long Hair-Thin Outer Stinging Filaments w/ 60 FPS Cascading Glow Beads (88 splats = 8 x 11!)
    for oi in range(8):
        base_th = (oi / 8.0) * 2.0 * math.pi
        for sub in range(11):
            s = sub / 10.0
            helix = base_th - s * 1.45
            r_arm = 7600.0 * (1.0 - 0.32 * s) + math.sin(s * 7.5 + oi * 1.2) * (660.0 + 1040.0 * s)
            x = math.cos(helix) * r_arm
            z = math.sin(helix) * r_arm * 0.90
            y = 1280.0 - s * 9600.0
            part = 2 + (oi & 1)
            if (sub % 3 == 2) or (s > 0.85):
                phase = int(s * 15.9) & 15
                rad = 340 if s > 0.85 else 280
                out.append(dict(x=x, y=y, z=z, rad=rad, rgb=(255, 228, 136), op=64, part=part, sat=0, cyc_col=240 + phase))
            else:
                hue = 17 if s < 0.55 else 18
                out.append(dict(x=x, y=y, z=z, rad=220, rgb=(112, 212, 255), hue=hue, op=58, part=part, sat=0))

    assert len(out) == 492, f"Expected 492 main splats, got {len(out)}"

    # 4. THREE ORBITING VOLUMETRIC MINI-MEDUSA SHIELD PODS (84 splats = 3 x 28, sat=1,2,3!)
    for sat_idx in (1, 2, 3):
        for j in range(28):
            if j < 15:
                u = (j + 0.5) / 15.0
                phi = u * (math.pi * 0.62)
                th = ga * j + sat_idx * 2.1
                r_c = math.sin(phi) * 1600.0
                x = math.cos(th) * r_c
                z = math.sin(th) * r_c
                y = 200.0 + math.cos(phi) * 1350.0
                out.append(dict(x=x, y=y, z=z, rad=400, rgb=(120, 240, 255), hue=19, op=64, part=0, sat=sat_idx))
            elif j < 23:
                k = j - 15
                ang = (k / 8.0) * 2.0 * math.pi
                x = math.cos(ang) * 1750.0
                z = math.sin(ang) * 1750.0
                y = 100.0
                phase = (k * 2 + sat_idx * 5) & 15
                out.append(dict(x=x, y=y, z=z, rad=340, rgb=(255, 224, 128), op=64, part=0, sat=sat_idx, cyc_col=240 + phase))
            else:
                k = j - 23
                ang = (k / 5.0) * 2.0 * math.pi
                x = math.cos(ang) * 650.0
                z = math.sin(ang) * 650.0
                y = -450.0 - (k & 1) * 700.0
                out.append(dict(x=x, y=y, z=z, rad=270, rgb=(255, 148, 240), hue=13, op=62, part=0, sat=sat_idx))

    assert len(out) == n
    return out


def gen_solaris_wyrm_112(n: int = BOSS_N) -> list[dict]:
    """Phase 2: SOLARIS SERAPH — High-FPS 576-Splat Solar Phoenix (492 main + 84 orbiting solar orbs!)"""
    out: list[dict] = []
    ga = math.pi * (3.0 - math.sqrt(5.0))

    # 1. Sweeping Luminous Solar Phoenix Wings (216 splats, part=0, real-time shaded hues 0..7)
    n_wings = 216
    for i in range(n_wings):
        side = -1.0 if (i & 1) else 1.0
        k = i // 2
        u = (k + 0.5) / (n_wings // 2)
        feather = ((k * 7) % 11) / 10.0 - 0.5
        span_x = side * (1350.0 + u * 9400.0)
        arch_y = 1000.0 + math.sin(u * math.pi * 0.82) * 4400.0 + feather * (3500.0 * (1.0 - 0.42 * u)) - 520.0 * abs(feather)
        sweep_z = -800.0 + u * 3000.0 + feather * 1100.0 + math.sin(u * 4.0) * 550.0
        rad = int(490 - 140 * u)
        if u > 0.72 and (k % 2 == 0):
            phase = int(u * 15.9) & 15
            out.append(dict(x=span_x, y=arch_y, z=sweep_z, rad=rad, rgb=(255, 224, 96), op=64, part=0, sat=0, cyc_col=208 + phase))
        else:
            hue = min(7, int(u * 7.5))
            out.append(dict(x=span_x, y=arch_y, z=sweep_z, rad=rad, rgb=(248, 128, 36), hue=hue, op=62, part=0, sat=0))

    # 2. Blazing White-Gold Solar Heart & 60 FPS Radiant Halo Crown (92 splats, part=1)
    n_core = 92
    for i in range(n_core):
        if i < 56:
            t = (i + 0.5) / 56.0
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * i
            layer = 0.45 + 0.55 * ((i % 5) / 4.0)
            cr = 3350.0 * layer
            x = math.cos(th) * rr * cr
            y = 1600.0 + yu * cr * 0.9
            z = -1100.0 + math.sin(th) * rr * cr * 0.85
            hue = 8 if layer < 0.65 else 6
            out.append(dict(x=x, y=y, z=z, rad=480, rgb=(255, 240, 180), hue=hue, op=64, part=1, sat=0))
        else:
            j = i - 56
            ang = (j / 36.0) * 2.0 * math.pi
            x = math.cos(ang) * 4500.0
            y = 4650.0 + math.sin(ang) * 1250.0
            z = -800.0 + math.sin(ang) * 2400.0
            phase = (j * 16 // 18) & 15
            out.append(dict(x=x, y=y, z=z, rad=420, rgb=(128, 244, 255), op=64, part=1, sat=0, cyc_col=224 + phase))

    # 3. Flowing Coiled Magma-Flame Tail Ribbons w/ 60 FPS Ember Cascades (184 splats, part=2/3)
    n_tail = 492 - len(out)
    n_ribbons = 4
    for i in range(n_tail):
        rb = i % n_ribbons
        sub = i // n_ribbons
        s = sub / max(1.0, (n_tail / n_ribbons) - 1.0)
        ang = s * 3.8 * math.pi + rb * (math.pi * 0.5)
        r_coil = (2400.0 + 3200.0 * math.sin(s * math.pi * 0.85)) * (1.0 - 0.25 * s)
        x = math.cos(ang) * r_coil
        z = 400.0 + math.sin(ang) * r_coil * 0.85
        y = 1200.0 - s * 8600.0
        rad = int(430 - 150 * s)
        if sub % 4 == 0:
            phase = int(s * 15.9) & 15
            out.append(dict(x=x, y=y, z=z, rad=max(240, rad), rgb=(255, 224, 112), op=64, part=2 + (rb & 1), sat=0, cyc_col=240 + phase))
        else:
            hue = 14 if s < 0.35 else (15 if s < 0.72 else 16)
            out.append(dict(x=x, y=y, z=z, rad=rad, rgb=(248, 128, 40), hue=hue, op=60, part=2 + (rb & 1), sat=0))

    assert len(out) == 492

    # 4. Three Orbiting Volumetric Solar-Cyan Plasma Shield Orbs (84 splats = 3 x 28, sat=1,2,3!)
    for sat_idx in (1, 2, 3):
        for j in range(28):
            t = (j + 0.5) / 28.0
            yu = 1.0 - 2.0 * t
            rr = math.sqrt(max(0.0, 1.0 - yu * yu))
            th = ga * j + sat_idx * 2.1
            r_o = 1500.0 if j < 20 else 1800.0
            x = math.cos(th) * rr * r_o
            y = yu * r_o
            z = math.sin(th) * rr * r_o
            if j >= 20:
                phase = ((j - 20) * 2 + sat_idx * 5) & 15
                out.append(dict(x=x, y=y, z=z, rad=360, rgb=(128, 244, 255), op=64, part=0, sat=sat_idx, cyc_col=224 + phase))
            else:
                out.append(dict(x=x, y=y, z=z, rad=410, rgb=(255, 212, 96), hue=19 if (j & 1) else 6, op=64, part=0, sat=sat_idx))

    assert len(out) == n
    return out


def main() -> None:
    p1_raw = gen_aurelia9_112(BOSS_N)
    p2_raw = gen_solaris_wyrm_112(BOSS_N)

    pal1_rgb, p1_q = quantize_boss_20x8(p1_raw, AURELIA_20_HUES)
    pal2_rgb, p2_q = quantize_boss_20x8(p2_raw, SOLARIS_20_HUES)
    cyc1_rgb, cyc2_rgb, cyc_bin = build_cyc_rings()
    bell_stroke_bin, bell_surge_bin = build_bell_stroke_luts()
    sin64_bin = build_sin64_lut()

    pal_p1_bin, pal_p2_bin, hdma_sky, hdma_trench = gen_cgram_and_hdma(pal1_rgb, pal2_rgb, cyc1_rgb, cyc2_rgb)
    bg2_tiles, bg2_map = gen_bg2_trench_tiles_and_map()
    oam_tiles = gen_oam_tiles()

    bank42 = bytearray(16384)  # 16 KB: AURELIA-9 ($0000..$1AFF) + SOLARIS SERAPH ($1C00..$36FF)
    a_bin = pack_splat_list(p1_q)
    w_bin = pack_splat_list(p2_q)
    bank42[0x0000 : 0x0000 + len(a_bin)] = a_bin
    bank42[CLOUD_B_OFF : CLOUD_B_OFF + len(w_bin)] = w_bin

    (OUT / "palette_p1.bin").write_bytes(pal_p1_bin)
    (OUT / "palette_p2_boss.bin").write_bytes(pal_p2_bin)
    (OUT / "cyc_pal.bin").write_bytes(cyc_bin)
    (OUT / "bell_stroke_lut.bin").write_bytes(bell_stroke_bin)
    (OUT / "bell_surge_lut.bin").write_bytes(bell_surge_bin)
    (OUT / "sin64_lut.bin").write_bytes(sin64_bin)
    (OUT / "hdma_sky.bin").write_bytes(hdma_sky)
    (OUT / "hdma_trench.bin").write_bytes(hdma_trench)
    (OUT / "bg2_tiles.bin").write_bytes(bg2_tiles)
    (OUT / "bg2_map.bin").write_bytes(bg2_map)
    (OUT / "oam_tiles.bin").write_bytes(oam_tiles)
    (OUT / "boss_bank42.bin").write_bytes(bytes(bank42))
    print(f"Generated HIGH-FPS Mode 3 8bpp 20x8 Real-Time 3D Shaded + 48 Live 60fps assets: AURELIA-9 (492+84 sat={len(p1_q)}) + SOLARIS SERAPH ({len(p2_q)})")


if __name__ == "__main__":
    main()
