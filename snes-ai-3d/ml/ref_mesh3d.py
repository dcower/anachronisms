"""Bit-exact pure-integer reference for M3D1 v1 (SNES + SuperFX AI 3D Mesh Coder).

Implements EVERY equation in snes-ai-3d/ml/SPEC.md bit-for-bit:
- Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN code-gen LLM (L=3, D=96, D_ff=96,
  V=58, M_out=52, 47,508 B single-bank M3D1 v1 binary in GSU-2 Bank $41).
- Engine B: 52-opcode 3D Procedural Mesh Compiler (7 table-driven primitives,
  Q0.6 orbit-aware Y rotation, X-mirror symmetry, 4-deep state stack, 1-deep
  REP_4/REP_6 loops -> up to 160 Q2.14 vertices & 160 flat-shaded triangles).
- Engine C: Division-free Star-Fox 3D polygon renderer on 160x128 Mode 3
  (Q1.15 FMULT orbit camera, object-space Lambertian flat shading across
  6x16-shade material ramps in CGRAM 32..127, 256-bucket painter sort,
  biased Q10.6 FMULT;ROL scanline triangle fill).
- Binary pack/unpack, CRC-16/CCITT verification, golden manifest export, and
  synthetic fixture generator for early SuperFX GSU-2 bring-up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image

# =============================================================================
# Constants matching SPEC.md verbatim
# =============================================================================

MAGIC = b"M3D1"
VERSION = 1

N_LAYERS = 3
D_MODEL = 96
D_FF = 96
M_OUT = 52
N_PROMPTS = 6
VOCAB_SIZE = M_OUT + N_PROMPTS  # 58
TOP_K = 8
MIN_LEN = 16
MAX_LEN = 48

CANVAS_W = 160
CANVAS_H = 128
MAX_VM_STEPS = 256
MAX_VERTS = 160
MAX_TRIS = 160
N_PRIMS = 7

DEFAULT_YAW = 24
DEFAULT_PITCH = 18
DEFAULT_CAM_DIST = 20480  # 2.5 in Q3.13

# Camera-space directional key light (|L_cam| ~= 127)
LC_X = -56
LC_Y = 80
LC_Z = -81

# Fixed binary section offsets (M3D1 v1, 47,508 B = 0xB994)
HEADER_SIZE = 64
OFF_LUTS = 0x0100
OFF_SIGMOID = 0x0100
OFF_TANH = 0x0200
OFF_EXP = 0x0300
OFF_SIN_LUT = 0x0400
OFF_INV_Z_LUT = 0x0600
OFF_INV_DY_LUT = 0x0800
OFF_RY_COS = 0x0A00
OFF_RY_SIN = 0x0A18
OFF_PRIMS = 0x0A30
OFF_PALETTES = 0x0D00  # BG_COLORS[6] at 0x0D00, PALETTES[6][96] at 0x0D10
OFF_BG_COLORS = 0x0D00
OFF_MAT_PALS = 0x0D10
OFF_EMB = 0x1200
OFF_LAYERS = 0x27C0
OFF_LM_HEAD = 0xB47E
TOTAL_BYTES = 0xB994  # 47,508 B

# Opcode table (0..51)
OP_NAMES: Tuple[str, ...] = (
    # 0..6: 3D Primitives
    "BOX", "PYRAMID", "NOSE", "WING", "FIN", "OCTA", "PRISM",
    # 7..12: Translate X
    "TX_P4", "TX_P12", "TX_P24", "TX_M4", "TX_M12", "TX_M24",
    # 13..18: Translate Y
    "TY_P4", "TY_P12", "TY_P24", "TY_M4", "TY_M12", "TY_M24",
    # 19..24: Translate Z
    "TZ_P4", "TZ_P12", "TZ_P24", "TZ_M4", "TZ_M12", "TZ_M24",
    # 25..33: Scale
    "SC_WIDE", "SC_NARROW", "SC_TALL", "SC_FLAT", "SC_LONG", "SC_SHORT",
    "SC_BIG", "SC_SMALL", "SC_RESET",
    # 34..35: Mirror X symmetry
    "MIRROR_ON", "MIRROR_OFF",
    # 36..38: Orbit-aware Y rotation
    "ROT_Y_45", "ROT_Y_60", "ROT_Y_90",
    # 39..41: Bounded 1-deep loops
    "REP_4", "REP_6", "END_REP",
    # 42..44: Stack & Home
    "PUSH", "POP", "HOME",
    # 45..50: 6 flat-shaded materials (CGRAM 32..127)
    "MAT_0", "MAT_1", "MAT_2", "MAT_3", "MAT_4", "MAT_5",
    # 51: Control
    "HALT",
)
assert len(OP_NAMES) == M_OUT

OP_ID: Dict[str, int] = {name: idx for idx, name in enumerate(OP_NAMES)}

PROMPT_NAMES: Tuple[str, ...] = (
    "STARFIGHTER",
    "MECH",
    "TOWER",
    "SATELLITE",
    "CRYSTAL",
    "ROCKET",
)
assert len(PROMPT_NAMES) == N_PROMPTS
PROMPT_ID: Dict[str, int] = {name: idx for idx, name in enumerate(PROMPT_NAMES)}

HALT_ID = OP_ID["HALT"]

TX_DELTAS: Tuple[int, ...] = (4, 12, 24, -4, -12, -24)
TY_DELTAS: Tuple[int, ...] = (4, 12, 24, -4, -12, -24)
TZ_DELTAS: Tuple[int, ...] = (4, 12, 24, -4, -12, -24)


# =============================================================================
# Exact Integer Helpers & Shared LUTs
# =============================================================================

def to_i16(x: int) -> int:
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


def clamp_i8(x: int) -> int:
    if x < -127:
        return -127
    if x > 127:
        return 127
    return x


def clamp_pos(x: int) -> int:
    if x < -96:
        return -96
    if x > 96:
        return 96
    return x


def fmult(a: int, b: int) -> int:
    """Exact SuperFX GSU-2 FMULT: signed 16x16 >> 16."""
    return (to_i16(a) * to_i16(b)) >> 16


def fmult_rol(a: int, b: int) -> int:
    """Exact SuperFX GSU-2 FMULT; ROL: signed 16x16 >> 15."""
    return (to_i16(a) * to_i16(b)) >> 15


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    r5 = (max(0, min(255, int(round(r)))) >> 3) & 0x1F
    g5 = (max(0, min(255, int(round(g)))) >> 3) & 0x1F
    b5 = (max(0, min(255, int(round(b)))) >> 3) & 0x1F
    return (b5 << 10) | (g5 << 5) | r5


def bgr555_to_rgb888(c: int) -> Tuple[int, int, int]:
    r5 = c & 0x1F
    g5 = (c >> 5) & 0x1F
    b5 = (c >> 10) & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))


def build_sigmoid_lut() -> List[int]:
    return [int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))) for u in range(256)]


def build_tanh_lut() -> List[int]:
    return [int(round(127.0 * math.tanh((u - 128) / 32.0))) for u in range(256)]


def build_exp_lut(temp: float = 0.75) -> List[int]:
    denom = 16.0 * temp
    lut = [int(round(31.0 * math.exp(-d / denom))) for d in range(256)]
    lut[0] = 31
    return lut


def build_sin_lut() -> List[int]:
    return [int(round(32767.0 * math.sin(i * 2.0 * math.pi / 256.0))) for i in range(256)]


def build_inv_z_lut() -> List[int]:
    return [
        min(32767, int(round(128.0 * 65536.0 / (8192.0 + i * 128.0 + 64.0))))
        for i in range(256)
    ]


def build_inv_dy_lut() -> List[int]:
    return [0] + [(16384 + (dy >> 1)) // dy for dy in range(1, 256)]


def build_ry_luts() -> Tuple[List[int], List[int]]:
    cos_l = [int(round(64.0 * math.cos(2.0 * math.pi * a / 24.0))) for a in range(24)]
    sin_l = [int(round(64.0 * math.sin(2.0 * math.pi * a / 24.0))) for a in range(24)]
    return cos_l, sin_l


SIN_LUT = build_sin_lut()
INV_Z_LUT = build_inv_z_lut()
INV_DY_LUT = build_inv_dy_lut()
RY_COS, RY_SIN = build_ry_luts()


# =============================================================================
# 7 Table-Driven 3D Primitive Templates (Verified Outward CCW + Unit Normals)
# =============================================================================

@dataclass(frozen=True)
class PrimitiveTemplate:
    name: str
    verts: Tuple[Tuple[int, int, int], ...]
    # Each tri: (i0, i1, i2, tnx, tny, tnz)
    tris: Tuple[Tuple[int, int, int, int, int, int], ...]


def _make_prim(
    name: str,
    verts: Sequence[Tuple[int, int, int]],
    tri_indices: Sequence[Tuple[int, int, int]],
) -> PrimitiveTemplate:
    cx = sum(v[0] for v in verts) / len(verts)
    cy = sum(v[1] for v in verts) / len(verts)
    cz = sum(v[2] for v in verts) / len(verts)
    tris_out: List[Tuple[int, int, int, int, int, int]] = []
    for i0, i1, i2 in tri_indices:
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        e1x, e1y, e1z = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        e2x, e2y, e2z = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        # Outward normal in (+X right, +Y up, +Z into screen) is -(e1 x e2)
        nx = -(e1y * e2z - e1z * e2y)
        ny = -(e1z * e2x - e1x * e2z)
        nz = -(e1x * e2y - e1y * e2x)
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        assert mag > 1e-6, f"Degenerate tri in {name}: {(i0, i1, i2)}"
        ux, uy, uz = nx / mag, ny / mag, nz / mag
        # Verify outward-facing relative to primitive centroid
        fx = (v0[0] + v1[0] + v2[0]) / 3.0 - cx
        fy = (v0[1] + v1[1] + v2[1]) / 3.0 - cy
        fz = (v0[2] + v1[2] + v2[2]) / 3.0 - cz
        dot_out = fx * ux + fy * uy + fz * uz
        assert dot_out > 0.0, f"Inward-facing tri in {name}: {(i0, i1, i2)}, dot={dot_out}"
        tnx = clamp_i8(int(round(ux * 127.0)))
        tny = clamp_i8(int(round(uy * 127.0)))
        tnz = clamp_i8(int(round(uz * 127.0)))
        tris_out.append((i0, i1, i2, tnx, tny, tnz))
    return PrimitiveTemplate(name=name, verts=tuple(verts), tris=tuple(tris_out))


def build_primitives() -> Tuple[PrimitiveTemplate, ...]:
    # 0: BOX (8 verts, 12 tris)
    box_v = (
        (-16, -16, -16), (16, -16, -16), (16, 16, -16), (-16, 16, -16),
        (-16, -16, 16), (16, -16, 16), (16, 16, 16), (-16, 16, 16),
    )
    box_t = (
        (0, 1, 2), (0, 2, 3),  # front (-Z)
        (5, 4, 7), (5, 7, 6),  # back (+Z)
        (1, 5, 6), (1, 6, 2),  # right (+X)
        (4, 0, 3), (4, 3, 7),  # left (-X)
        (3, 2, 6), (3, 6, 7),  # top (+Y)
        (4, 5, 1), (4, 1, 0),  # bottom (-Y)
    )

    # 1: PYRAMID (5 verts, 6 tris, apex +Y)
    pyr_v = (
        (-16, -16, -16), (16, -16, -16), (16, -16, 16), (-16, -16, 16),
        (0, 16, 0),
    )
    pyr_t = (
        (0, 1, 4),  # front
        (1, 2, 4),  # right
        (2, 3, 4),  # back
        (3, 0, 4),  # left
        (3, 2, 1), (3, 1, 0),  # bottom
    )

    # 2: NOSE (5 verts, 6 tris, apex -Z forward)
    nose_v = (
        (-16, -16, 16), (16, -16, 16), (16, 16, 16), (-16, 16, 16),
        (0, 0, -16),
    )
    nose_t = (
        (4, 2, 3),  # top slope
        (4, 0, 1),  # bottom slope
        (4, 1, 2),  # right slope
        (4, 3, 0),  # left slope
        (1, 0, 3), (1, 3, 2),  # rear base (+Z)
    )

    # 3: WING (6 verts, 8 tris, swept delta wing tapering +X toward rear +Z)
    wing_v = (
        (-16, -16, -16), (-16, 16, -16),
        (-16, -16, 16), (-16, 16, 16),
        (16, -16, 16), (16, 16, 16),
    )
    wing_t = (
        (1, 5, 3),             # top (+Y)
        (0, 2, 4),             # bottom (-Y)
        (2, 0, 1), (2, 1, 3),  # root (-X)
        (0, 4, 5), (0, 5, 1),  # swept leading edge (+X, -Z)
        (4, 2, 3), (4, 3, 5),  # trailing edge (+Z)
    )

    # 4: FIN (6 verts, 8 tris, vertical sloped ramp/fin tapering +Y toward rear +Z)
    fin_v = (
        (-16, -16, -16), (16, -16, -16),
        (-16, -16, 16), (16, -16, 16),
        (-16, 16, 16), (16, 16, 16),
    )
    fin_t = (
        (0, 1, 5), (0, 5, 4),  # sloped front (+Y, -Z)
        (3, 2, 4), (3, 4, 5),  # vertical back (+Z)
        (2, 3, 1), (2, 1, 0),  # bottom (-Y)
        (1, 3, 5),             # right (+X)
        (2, 0, 4),             # left (-X)
    )

    # 5: OCTA (6 verts, 8 tris)
    octa_v = (
        (0, 16, 0), (0, -16, 0),
        (-16, 0, 0), (0, 0, -16), (16, 0, 0), (0, 0, 16),
    )
    octa_t = (
        (2, 3, 0), (3, 4, 0), (4, 5, 0), (5, 2, 0),  # upper 4
        (3, 2, 1), (4, 3, 1), (5, 4, 1), (2, 5, 1),  # lower 4
    )

    # 6: PRISM (12 verts, 20 tris, vertical hexagonal prism)
    ring_xz = ((16, 0), (8, -14), (-8, -14), (-16, 0), (-8, 14), (8, 14))
    prism_v = tuple((x, -16, z) for x, z in ring_xz) + tuple((x, 16, z) for x, z in ring_xz)
    prism_t_list: List[Tuple[int, int, int]] = []
    # Side quads: ring goes +X -> (+X,-Z) -> (-X,-Z) -> -X -> (-X,+Z) -> (+X,+Z)
    # Viewed from outside, going from i+1 to i along bottom is CCW!
    for i in range(6):
        ni = (i + 1) % 6
        b0, b1 = ni, i
        t0, t1 = ni + 6, i + 6
        prism_t_list.append((b0, b1, t1))
        prism_t_list.append((b0, t1, t0))
    # Top cap (+Y): fan from 6
    for i in range(1, 5):
        prism_t_list.append((6, 6 + i + 1, 6 + i))
    # Bottom cap (-Y): fan from 0
    for i in range(1, 5):
        prism_t_list.append((0, i, i + 1))

    prims = (
        _make_prim("BOX", box_v, box_t),
        _make_prim("PYRAMID", pyr_v, pyr_t),
        _make_prim("NOSE", nose_v, nose_t),
        _make_prim("WING", wing_v, wing_t),
        _make_prim("FIN", fin_v, fin_t),
        _make_prim("OCTA", octa_v, octa_t),
        _make_prim("PRISM", prism_v, prism_t_list),
    )
    assert len(prims) == N_PRIMS
    return prims


PRIMITIVES: Tuple[PrimitiveTemplate, ...] = build_primitives()


def pack_primitives() -> bytes:
    """Pack PRIM_OFFSETS[7] (14B) + PRIM_DATA (566B) = 580B starting at OFF_PRIMS."""
    offsets: List[int] = []
    body = bytearray()
    base_data_off = OFF_PRIMS + N_PRIMS * 2
    for prim in PRIMITIVES:
        offsets.append(base_data_off + len(body))
        body.append(len(prim.verts))
        body.append(len(prim.tris))
        for vx, vy, vz in prim.verts:
            body.extend(struct.pack("<bbb", vx, vy, vz))
        for i0, i1, i2, tnx, tny, tnz in prim.tris:
            body.extend(struct.pack("<BBBbbb", i0, i1, i2, tnx, tny, tnz))
    header = struct.pack(f"<{N_PRIMS}H", *offsets)
    out = bytes(header) + bytes(body)
    assert len(out) == 580, f"Expected 580B prim table, got {len(out)}"
    return out


# =============================================================================
# Curated 6 x 6 x 16-Shade Star-Fox Material Palettes (CGRAM 32..127)
# =============================================================================

def _make_shade_ramp(
    base_rgb: Tuple[int, int, int],
    shadow_tint: Tuple[int, int, int] = (14, 18, 36),
    spec_boost: float = 0.22,
) -> List[int]:
    """Build 16-level Lambertian SNES BGR555 shade ramp with rich Star-Fox contrast."""
    r0, g0, b0 = base_rgb
    sr, sg, sb = shadow_tint
    ramp: List[int] = []
    for s in range(16):
        t = s / 15.0  # 0.0 (shadow) .. 1.0 (full lit)
        # Smooth contrast curve: deep tinted shadow -> vibrant mid -> crisp highlight
        illum = 0.20 + 0.80 * (t ** 0.88)
        r = sr * (1.0 - t) * 0.45 + r0 * illum
        g = sg * (1.0 - t) * 0.45 + g0 * illum
        b = sb * (1.0 - t) * 0.45 + b0 * illum
        if s >= 12:
            # Subtle Star-Fox specular highlight kiss on brightest facets
            hi = ((s - 11) / 4.0) * spec_boost
            r = r + (255.0 - r) * hi
            g = g + (255.0 - g) * hi
            b = b + (255.0 - b) * hi
        ramp.append(rgb888_to_bgr555(r, g, b))
    return ramp


def build_palettes() -> Tuple[List[int], List[List[int]]]:
    """Return (bg_colors[6], palettes[6][96]) in SNES BGR555."""
    # Each prompt: (backdrop_rgb, [MAT_0..MAT_5 base RGBs])
    themes = [
        # 0: STARFIGHTER (Corneria / Star Fox Arwing!)
        (
            (8, 12, 32),
            [
                (232, 238, 248),  # MAT_0: Arwing titanium white
                (48, 112, 236),   # MAT_1: Corneria cobalt wing blue
                (228, 52, 68),    # MAT_2: Ace crimson stripe / trim
                (52, 228, 248),   # MAT_3: Cyan glass cockpit canopy
                (108, 120, 140),  # MAT_4: Gunmetal laser cannons / hull
                (252, 168, 40),   # MAT_5: Glowing gold-orange thrusters
            ],
        ),
        # 1: MECH (Gundam / BattleTech Mecha!)
        (
            (14, 16, 28),
            [
                (224, 224, 232),  # MAT_0: Ceramic armor ivory-white
                (52, 108, 224),   # MAT_1: Command cobalt chest/arms
                (220, 48, 64),    # MAT_2: Crimson pauldrons & accents
                (92, 100, 116),   # MAT_3: Dark steel inner frame & cannon
                (48, 236, 176),   # MAT_4: Glowing emerald-cyan visor
                (248, 196, 48),   # MAT_5: Reactor gold & V-fin
            ],
        ),
        # 2: TOWER (Medieval / Sci-Fi Citadel Spire!)
        (
            (16, 24, 52),
            [
                (204, 196, 184),  # MAT_0: Warm sunlit limestone
                (116, 124, 148),  # MAT_1: Shaded slate buttress stone
                (208, 48, 64),    # MAT_2: Royal crimson spire roof
                (244, 196, 64),   # MAT_3: Gilded gold trim & crown
                (56, 224, 248),   # MAT_4: Glowing arcane beacon crystal
                (112, 144, 100),  # MAT_5: Weathered bronze / moss plinth
            ],
        ),
        # 3: SATELLITE (Orbital Spacecraft!)
        (
            (6, 10, 26),
            [
                (244, 192, 48),   # MAT_0: Kapton gold thermal foil bus
                (212, 220, 232),  # MAT_1: Brushed titanium silver hull
                (36, 104, 232),   # MAT_2: Photovoltaic cobalt solar arrays
                (204, 128, 72),   # MAT_3: Copper parabolic dish antenna
                (64, 232, 248),   # MAT_4: Telemetry sensor cyan
                (232, 64, 72),    # MAT_5: Beacon red / thruster accent
            ],
        ),
        # 4: CRYSTAL (Abyssal Faceted Energy Crystal Cluster!)
        (
            (16, 8, 32),
            [
                (48, 228, 248),   # MAT_0: Electric cyan hero crystal
                (168, 80, 248),   # MAT_1: Luminous amethyst violet
                (244, 72, 196),   # MAT_2: Radiant magenta shard
                (224, 244, 255),  # MAT_3: Glacier ice-white core
                (84, 88, 112),    # MAT_4: Dark obsidian mineral base
                (252, 212, 64),   # MAT_5: Floating golden energy prism
            ],
        ),
        # 5: ROCKET (Saturn / Retro-Futuristic Space Rocket!)
        (
            (8, 12, 30),
            [
                (240, 242, 248),  # MAT_0: Ceramic white upper hull
                (232, 48, 56),    # MAT_1: NASA crimson nose & fins
                (156, 172, 196),  # MAT_2: Brushed steel interstage
                (84, 92, 112),    # MAT_3: Dark iron engine bell
                (56, 216, 248),   # MAT_4: Cyan cockpit porthole
                (252, 160, 36),   # MAT_5: Plasma orange-gold exhaust
            ],
        ),
    ]

    bg_colors: List[int] = []
    palettes: List[List[int]] = []
    for bg_rgb, mats in themes:
        bg_colors.append(rgb888_to_bgr555(*bg_rgb))
        pal: List[int] = []
        for mat_rgb in mats:
            pal.extend(_make_shade_ramp(mat_rgb))
        assert len(pal) == 96
        palettes.append(pal)
    return bg_colors, palettes


# =============================================================================
# Engine A: Pure-Integer 1.58-Bit MinGRU Model
# =============================================================================

@dataclass
class TernaryBlock:
    rows: int
    cols: int
    weights: List[List[int]]  # [rows][cols] in {-1, 0, +1}
    bias: List[int]           # [rows] int8 in [-127, 127]
    mult_q15: int             # uint16 in [0, 32767]

    def byte_size(self) -> int:
        assert self.cols % 4 == 0
        return self.rows * (self.cols // 4) + self.rows + 2

    def pack(self) -> bytes:
        assert self.cols % 4 == 0
        out = bytearray()
        for r in range(self.rows):
            row = self.weights[r]
            for c in range(0, self.cols, 4):
                b = 0
                for j in range(4):
                    w = row[c + j]
                    code = 1 if w > 0 else (2 if w < 0 else 0)
                    b |= code << (2 * j)
                out.append(b)
        for r in range(self.rows):
            out.append(clamp_i8(self.bias[r]) & 0xFF)
        out.extend(struct.pack("<H", self.mult_q15 & 0x7FFF))
        return bytes(out)

    @classmethod
    def unpack(cls, buf: bytes, offset: int, rows: int, cols: int) -> Tuple["TernaryBlock", int]:
        assert cols % 4 == 0
        stride = cols // 4
        weights: List[List[int]] = []
        pos = offset
        for _ in range(rows):
            row: List[int] = []
            for _ in range(stride):
                b = buf[pos]
                pos += 1
                for j in range(4):
                    code = (b >> (2 * j)) & 0x03
                    row.append(1 if code == 1 else (-1 if code == 2 else 0))
            weights.append(row)
        bias = [struct.unpack_from("<b", buf, pos + r)[0] for r in range(rows)]
        pos += rows
        mult_q15 = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        return cls(rows=rows, cols=cols, weights=weights, bias=bias, mult_q15=mult_q15), pos


@dataclass
class LayerBlocks:
    w_z: TernaryBlock
    w_h: TernaryBlock
    w_o: TernaryBlock
    w_up: TernaryBlock
    w_dn: TernaryBlock

    def pack(self) -> bytes:
        return (
            self.w_z.pack()
            + self.w_h.pack()
            + self.w_o.pack()
            + self.w_up.pack()
            + self.w_dn.pack()
        )

    @classmethod
    def unpack(cls, buf: bytes, offset: int, d_model: int, d_ff: int) -> Tuple["LayerBlocks", int]:
        w_z, pos = TernaryBlock.unpack(buf, offset, d_model, d_model)
        w_h, pos = TernaryBlock.unpack(buf, pos, d_model, d_model)
        w_o, pos = TernaryBlock.unpack(buf, pos, d_model, d_model)
        w_up, pos = TernaryBlock.unpack(buf, pos, d_ff, d_model)
        w_dn, pos = TernaryBlock.unpack(buf, pos, d_model, d_ff)
        return cls(w_z=w_z, w_h=w_h, w_o=w_o, w_up=w_up, w_dn=w_dn), pos


@dataclass
class M3D1Model:
    sigmoid_lut: List[int]     # 256 uint8
    tanh_lut: List[int]        # 256 int8
    exp_lut: List[int]         # 256 uint8
    sin_lut: List[int]         # 256 int16
    inv_z_lut: List[int]       # 256 int16
    inv_dy_lut: List[int]      # 256 int16
    ry_cos: List[int]          # 24 int8
    ry_sin: List[int]          # 24 int8
    bg_colors: List[int]       # 6 uint16 BGR555
    palettes: List[List[int]]  # 6 x 96 uint16 BGR555
    emb: List[List[int]]       # 58 x 96 int8
    layers: List[LayerBlocks]  # 3 layers
    lm_head: TernaryBlock      # 52 x 96

    def pack(self) -> bytes:
        buf = bytearray(TOTAL_BYTES)

        # Header (64 B) with crc16 = 0
        struct.pack_into(
            "<4sBBBBBBBBBBBBHHHHHHHHBBB",
            buf,
            0,
            MAGIC,
            VERSION,
            N_LAYERS,
            D_MODEL,
            D_FF,
            VOCAB_SIZE,
            M_OUT,
            N_PROMPTS,
            TOP_K,
            MIN_LEN,
            MAX_LEN,
            CANVAS_W,
            CANVAS_H,
            OFF_LUTS,
            OFF_PRIMS,
            OFF_PALETTES,
            OFF_EMB,
            OFF_LAYERS,
            OFF_LM_HEAD,
            TOTAL_BYTES,
            0,  # crc16 placeholder
            MAX_VERTS,
            MAX_TRIS,
            N_PRIMS,
        )

        # LUTs
        buf[OFF_SIGMOID:OFF_SIGMOID + 256] = bytes(self.sigmoid_lut)
        buf[OFF_TANH:OFF_TANH + 256] = struct.pack("<256b", *self.tanh_lut)
        buf[OFF_EXP:OFF_EXP + 256] = bytes(self.exp_lut)
        buf[OFF_SIN_LUT:OFF_SIN_LUT + 512] = struct.pack("<256h", *self.sin_lut)
        buf[OFF_INV_Z_LUT:OFF_INV_Z_LUT + 512] = struct.pack("<256h", *self.inv_z_lut)
        buf[OFF_INV_DY_LUT:OFF_INV_DY_LUT + 512] = struct.pack("<256h", *self.inv_dy_lut)
        buf[OFF_RY_COS:OFF_RY_COS + 24] = struct.pack("<24b", *self.ry_cos)
        buf[OFF_RY_SIN:OFF_RY_SIN + 24] = struct.pack("<24b", *self.ry_sin)

        # Primitive templates
        prim_bytes = pack_primitives()
        buf[OFF_PRIMS:OFF_PRIMS + len(prim_bytes)] = prim_bytes

        # Palettes (BG_COLORS[6] at 0x0D00, PALETTES[6][96] at 0x0D10)
        buf[OFF_BG_COLORS:OFF_BG_COLORS + 12] = struct.pack("<6H", *self.bg_colors)
        pos = OFF_MAT_PALS
        for p in range(N_PROMPTS):
            struct.pack_into("<96H", buf, pos, *self.palettes[p])
            pos += 192
        assert pos == OFF_MAT_PALS + 1152

        # Embeddings (58 x 96)
        pos = OFF_EMB
        for v in range(VOCAB_SIZE):
            struct.pack_into("<96b", buf, pos, *[clamp_i8(x) for x in self.emb[v]])
            pos += D_MODEL
        assert pos == OFF_LAYERS

        # Layers (3 x 12,010)
        for lyr in self.layers:
            lb = lyr.pack()
            buf[pos:pos + len(lb)] = lb
            pos += len(lb)
        assert pos == OFF_LM_HEAD

        # LM head (52 x 96 = 1,302 B)
        hb = self.lm_head.pack()
        buf[pos:pos + len(hb)] = hb
        pos += len(hb)
        assert pos == TOTAL_BYTES

        # CRC-16/CCITT
        crc = crc16_ccitt(bytes(buf))
        struct.pack_into("<H", buf, 0x1E, crc)
        return bytes(buf)

    @classmethod
    def unpack(cls, data: bytes) -> "M3D1Model":
        if len(data) != TOTAL_BYTES:
            raise ValueError(f"Expected {TOTAL_BYTES} bytes, got {len(data)}")
        fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHBBB", data, 0)
        magic, ver, nl, dm, dff, vs, mout, np, tk, minl, maxl, cw, ch = fields[:13]
        off_luts, off_prims, off_pals, off_emb, off_layers, off_lm, tot, crc_stored = fields[13:21]
        mv, mt, npr = fields[21:24]
        assert magic == MAGIC and ver == VERSION
        assert (nl, dm, dff, vs, mout, np, tk, minl, maxl, cw, ch) == (
            N_LAYERS, D_MODEL, D_FF, VOCAB_SIZE, M_OUT, N_PROMPTS, TOP_K, MIN_LEN, MAX_LEN, CANVAS_W, CANVAS_H
        )
        assert (off_luts, off_prims, off_pals, off_emb, off_layers, off_lm, tot) == (
            OFF_LUTS, OFF_PRIMS, OFF_PALETTES, OFF_EMB, OFF_LAYERS, OFF_LM_HEAD, TOTAL_BYTES
        )
        assert (mv, mt, npr) == (MAX_VERTS, MAX_TRIS, N_PRIMS)

        # Verify CRC
        check = bytearray(data)
        check[0x1E] = 0
        check[0x1F] = 0
        crc_calc = crc16_ccitt(bytes(check))
        if crc_calc != crc_stored:
            raise ValueError(f"CRC mismatch: stored=0x{crc_stored:04X}, calc=0x{crc_calc:04X}")

        sigmoid_lut = list(data[OFF_SIGMOID:OFF_SIGMOID + 256])
        tanh_lut = list(struct.unpack_from("<256b", data, OFF_TANH))
        exp_lut = list(data[OFF_EXP:OFF_EXP + 256])
        sin_lut = list(struct.unpack_from("<256h", data, OFF_SIN_LUT))
        inv_z_lut = list(struct.unpack_from("<256h", data, OFF_INV_Z_LUT))
        inv_dy_lut = list(struct.unpack_from("<256h", data, OFF_INV_DY_LUT))
        ry_cos = list(struct.unpack_from("<24b", data, OFF_RY_COS))
        ry_sin = list(struct.unpack_from("<24b", data, OFF_RY_SIN))
        bg_colors = list(struct.unpack_from("<6H", data, OFF_BG_COLORS))
        palettes = [
            list(struct.unpack_from("<96H", data, OFF_MAT_PALS + p * 192))
            for p in range(N_PROMPTS)
        ]
        emb = [
            list(struct.unpack_from("<96b", data, OFF_EMB + v * D_MODEL))
            for v in range(VOCAB_SIZE)
        ]
        layers: List[LayerBlocks] = []
        pos = OFF_LAYERS
        for _ in range(N_LAYERS):
            lyr, pos = LayerBlocks.unpack(data, pos, D_MODEL, D_FF)
            layers.append(lyr)
        assert pos == OFF_LM_HEAD
        lm_head, pos = TernaryBlock.unpack(data, pos, M_OUT, D_MODEL)
        assert pos == TOTAL_BYTES

        return cls(
            sigmoid_lut=sigmoid_lut,
            tanh_lut=tanh_lut,
            exp_lut=exp_lut,
            sin_lut=sin_lut,
            inv_z_lut=inv_z_lut,
            inv_dy_lut=inv_dy_lut,
            ry_cos=ry_cos,
            ry_sin=ry_sin,
            bg_colors=bg_colors,
            palettes=palettes,
            emb=emb,
            layers=layers,
            lm_head=lm_head,
        )


def scaled_dot_block(block: TernaryBlock, vec: Sequence[int]) -> List[int]:
    out: List[int] = []
    mult = block.mult_q15
    bias = block.bias
    for r in range(block.rows):
        row = block.weights[r]
        acc = 0
        for k in range(block.cols):
            w = row[k]
            if w == 1:
                acc += vec[k]
            elif w == -1:
                acc -= vec[k]
        val = (acc * mult) >> 15
        out.append(clamp_i8(val + bias[r]))
    return out


def step_token(model: M3D1Model, tok: int, h: List[List[int]]) -> List[int]:
    x = list(model.emb[tok])
    sig = model.sigmoid_lut
    tan = model.tanh_lut
    for l_idx in range(N_LAYERS):
        lyr = model.layers[l_idx]
        z_pre = scaled_dot_block(lyr.w_z, x)
        h_pre = scaled_dot_block(lyr.w_h, x)
        hl = h[l_idx]
        for i in range(D_MODEL):
            z_u8 = sig[z_pre[i] + 128]
            ht_i8 = tan[h_pre[i] + 128]
            num = (255 - z_u8) * (hl[i] + 128) + z_u8 * (ht_i8 + 128) + 128
            hl[i] = clamp_i8((num >> 8) - 128)
        o = scaled_dot_block(lyr.w_o, hl)
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + o[j])
        up = scaled_dot_block(lyr.w_up, x)
        tmp = [u if u > 0 else 0 for u in up]
        dn = scaled_dot_block(lyr.w_dn, tmp)
        for j in range(D_MODEL):
            x[j] = clamp_i8(x[j] + dn[j])
    return scaled_dot_block(model.lm_head, x)


def init_rng(prompt_id: int, seed_u16: int) -> int:
    rng = (seed_u16 ^ (((prompt_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF
    return 0xACE1 if rng == 0 else rng


def lfsr_next(rng: int) -> int:
    lsb = rng & 1
    rng >>= 1
    if lsb:
        rng ^= 0xB400
    return rng & 0xFFFF


def generate_program(
    model: M3D1Model,
    prompt_id: int,
    seed_u16: int,
) -> Tuple[List[int], int, List[List[int]]]:
    """Deterministic Engine A program generation matching SPEC.md Section 6."""
    h = [[0] * D_MODEL for _ in range(N_LAYERS)]
    rng = init_rng(prompt_id, seed_u16)
    tok = M_OUT + prompt_id
    prog: List[int] = []
    logits_trace: List[List[int]] = []

    for step in range(MAX_LEN):
        if step == MAX_LEN - 1:
            prog.append(HALT_ID)
            break

        logits = step_token(model, tok, h)
        if step < MIN_LEN:
            logits[HALT_ID] = -128
        logits_trace.append(list(logits))

        # Top-8 selection (v = 0..51 ascending, strict >, lower ID wins ties)
        top_ids = [-1] * TOP_K
        top_vals = [-129] * TOP_K
        for v in range(M_OUT):
            lv = logits[v]
            if lv > top_vals[TOP_K - 1]:
                pos = TOP_K - 1
                while pos > 0 and lv > top_vals[pos - 1]:
                    top_vals[pos] = top_vals[pos - 1]
                    top_ids[pos] = top_ids[pos - 1]
                    pos -= 1
                top_vals[pos] = lv
                top_ids[pos] = v

        w = [model.exp_lut[min(255, top_vals[0] - top_vals[i])] for i in range(TOP_K)]
        sum_w = sum(w)

        rng = lfsr_next(rng)
        thresh = ((rng & 0xFF) * sum_w) >> 8
        cum = 0
        chosen = top_ids[TOP_K - 1]
        for i in range(TOP_K):
            cum += w[i]
            if cum > thresh:
                chosen = top_ids[i]
                break

        prog.append(chosen)
        if chosen == HALT_ID:
            break
        tok = chosen

    return prog, rng, logits_trace


# =============================================================================
# Engine B: 3D Procedural Mesh Compiler (Bytecode -> Vertices & Triangles)
# =============================================================================

@dataclass
class CompiledMesh:
    verts: List[Tuple[int, int, int]]                       # Q2.14 int16 (x, y, z)
    tris: List[Tuple[int, int, int, int, int, int, int]]    # (v0, v1, v2, mat_id, nx, ny, nz)
    vm_steps: int
    prims_emitted: int
    prims_skipped: int

    def mesh_sha256(self) -> str:
        h = hashlib.sha256()
        h.update(struct.pack("<HH", len(self.verts), len(self.tris)))
        for x, y, z in self.verts:
            h.update(struct.pack("<hhh", x, y, z))
        for v0, v1, v2, mat_id, nx, ny, nz in self.tris:
            h.update(struct.pack("<BBBBbbbB", v0, v1, v2, mat_id, nx, ny, nz, 0))
        return h.hexdigest()


def compile_mesh(prog: Sequence[int]) -> CompiledMesh:
    """Bit-exact Engine B compiler matching SPEC.md Section 3."""
    px = 0
    py = 0
    pz = 0
    sx = 12
    sy = 12
    sz = 12
    rot_y = 0
    mirror_x = 0
    mat_id = 0

    stack: List[Tuple[int, int, int, int, int, int, int, int, int]] = []
    loop_active = 0
    loop_start_pc = 0
    loop_rem = 0

    verts: List[Tuple[int, int, int]] = []
    tris: List[Tuple[int, int, int, int, int, int, int]] = []
    prims_emitted = 0
    prims_skipped = 0

    def emit_copy(prim_id: int, mirrored: int) -> None:
        nonlocal prims_emitted, prims_skipped
        prim = PRIMITIVES[prim_id]
        nv = len(prim.verts)
        nt = len(prim.tris)
        if len(verts) + nv > MAX_VERTS or len(tris) + nt > MAX_TRIS:
            prims_skipped += 1
            return
        base_v = len(verts)
        rc = RY_COS[rot_y]
        rs = RY_SIN[rot_y]
        for lx, ly, lz in prim.verts:
            dx = clamp_i8((lx * sx) >> 4)
            dy = clamp_i8((ly * sy) >> 4)
            dz = clamp_i8((lz * sz) >> 4)
            rx = (dx * rc + dz * rs) >> 6
            rz = (-dx * rs + dz * rc) >> 6
            wx = clamp_i8(px + rx)
            wy = clamp_i8(py + dy)
            wz = clamp_i8(pz + rz)
            if mirrored:
                wx = -wx
            verts.append((wx << 7, wy << 7, wz << 7))
        for i0, i1, i2, tnx, tny, tnz in prim.tris:
            nx = clamp_i8((tnx * rc + tnz * rs) >> 6)
            ny = tny
            nz = clamp_i8((-tnx * rs + tnz * rc) >> 6)
            if mirrored:
                nx = -nx
                tris.append((base_v + i0, base_v + i2, base_v + i1, mat_id, nx, ny, nz))
            else:
                tris.append((base_v + i0, base_v + i1, base_v + i2, mat_id, nx, ny, nz))
        prims_emitted += 1

    pc = 0
    vm_steps = 0
    prog_len = len(prog)

    while pc < prog_len and vm_steps < MAX_VM_STEPS:
        op = prog[pc]
        vm_steps += 1

        if op <= 6:
            emit_copy(op, 0)
            if mirror_x:
                emit_copy(op, 1)
            pc += 1
        elif 7 <= op <= 12:
            px = clamp_pos(px + TX_DELTAS[op - 7])
            pc += 1
        elif 13 <= op <= 18:
            py = clamp_pos(py + TY_DELTAS[op - 13])
            pc += 1
        elif 19 <= op <= 24:
            pz = clamp_pos(pz + TZ_DELTAS[op - 19])
            pc += 1
        elif op == 25:  # SC_WIDE
            sx = min(48, sx + 8)
            pc += 1
        elif op == 26:  # SC_NARROW
            sx = max(2, sx >> 1)
            pc += 1
        elif op == 27:  # SC_TALL
            sy = min(48, sy + 8)
            pc += 1
        elif op == 28:  # SC_FLAT
            sy = max(2, sy >> 1)
            pc += 1
        elif op == 29:  # SC_LONG
            sz = min(48, sz + 8)
            pc += 1
        elif op == 30:  # SC_SHORT
            sz = max(2, sz >> 1)
            pc += 1
        elif op == 31:  # SC_BIG
            sx = min(48, sx + 6)
            sy = min(48, sy + 6)
            sz = min(48, sz + 6)
            pc += 1
        elif op == 32:  # SC_SMALL
            sx = max(2, sx - 4)
            sy = max(2, sy - 4)
            sz = max(2, sz - 4)
            pc += 1
        elif op == 33:  # SC_RESET
            sx, sy, sz = 12, 12, 12
            pc += 1
        elif op == 34:  # MIRROR_ON
            mirror_x = 1
            pc += 1
        elif op == 35:  # MIRROR_OFF
            mirror_x = 0
            pc += 1
        elif op == 36:  # ROT_Y_45
            npx = clamp_pos((px * 45 + pz * 45 + 32) >> 6)
            npz = clamp_pos((-px * 45 + pz * 45 + 32) >> 6)
            px, pz = npx, npz
            rot_y = (rot_y + 3) % 24
            pc += 1
        elif op == 37:  # ROT_Y_60
            npx = clamp_pos((px * 32 + pz * 55 + 32) >> 6)
            npz = clamp_pos((-px * 55 + pz * 32 + 32) >> 6)
            px, pz = npx, npz
            rot_y = (rot_y + 4) % 24
            pc += 1
        elif op == 38:  # ROT_Y_90
            px, pz = pz, -px
            rot_y = (rot_y + 6) % 24
            pc += 1
        elif op == 39:  # REP_4
            if loop_active == 0:
                loop_active = 1
                loop_start_pc = pc + 1
                loop_rem = 4
            pc += 1
        elif op == 40:  # REP_6
            if loop_active == 0:
                loop_active = 1
                loop_start_pc = pc + 1
                loop_rem = 6
            pc += 1
        elif op == 41:  # END_REP
            if loop_active == 1:
                loop_rem -= 1
                if loop_rem > 0:
                    pc = loop_start_pc
                else:
                    loop_active = 0
                    pc += 1
            else:
                pc += 1
        elif op == 42:  # PUSH
            if len(stack) < 4:
                stack.append((px, py, pz, sx, sy, sz, rot_y, mirror_x, mat_id))
            pc += 1
        elif op == 43:  # POP
            if stack:
                px, py, pz, sx, sy, sz, rot_y, mirror_x, mat_id = stack.pop()
            pc += 1
        elif op == 44:  # HOME
            px, py, pz = 0, 0, 0
            sx, sy, sz = 12, 12, 12
            rot_y = 0
            mirror_x = 0
            pc += 1
        elif 45 <= op <= 50:  # MAT_0..MAT_5
            mat_id = op - 45
            pc += 1
        elif op == HALT_ID:
            break
        else:
            pc += 1

    return CompiledMesh(
        verts=verts,
        tris=tris,
        vm_steps=vm_steps,
        prims_emitted=prims_emitted,
        prims_skipped=prims_skipped,
    )


# =============================================================================
# Engine C: Bit-Exact Star-Fox 3D Polygon Renderer (160x128 Mode 3)
# =============================================================================

@dataclass
class RenderStats:
    fb: bytearray
    visible_tris: int
    pixels_drawn: int

    def fb_sha256(self) -> str:
        return hashlib.sha256(bytes(self.fb)).hexdigest()


def _step_q6(dx: int, dy: int) -> int:
    return fmult_rol(dx << 7, INV_DY_LUT[dy])


def _hline(fb: bytearray, x0: int, x1: int, y: int, col: int) -> int:
    if y < 0 or y >= CANVAS_H or x1 < 0 or x0 >= CANVAS_W or x0 > x1:
        return 0
    xa = 0 if x0 < 0 else x0
    xb = CANVAS_W - 1 if x1 >= CANVAS_W else x1
    row_off = y * CANVAS_W
    for x in range(xa, xb + 1):
        fb[row_off + x] = col
    return xb - xa + 1


def _draw_line(fb: bytearray, x0: int, y0: int, x1: int, y1: int, col: int) -> int:
    dx = abs(x1 - x0)
    sx = 1 if x0 < x1 else -1
    dy = -abs(y1 - y0)
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    drawn = 0
    while True:
        if 0 <= x < CANVAS_W and 0 <= y < CANVAS_H:
            fb[y * CANVAS_W + x] = col
            drawn += 1
        if x == x1 and y == y1:
            break
        e2 = err << 1
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return drawn


def render_mesh(
    mesh: CompiledMesh,
    yaw_idx: int = DEFAULT_YAW,
    pitch_idx: int = DEFAULT_PITCH,
    cam_dist: int = DEFAULT_CAM_DIST,
    wireframe: bool = False,
) -> RenderStats:
    """Bit-exact Engine C renderer matching SPEC.md Section 4."""
    fb = bytearray(CANVAS_W * CANVAS_H)  # cleared to 0
    bucket_head = [-1] * 256

    # 1. Camera matrix R(yaw_idx, pitch_idx)
    sy = SIN_LUT[yaw_idx & 255]
    cy = SIN_LUT[(yaw_idx + 64) & 255]
    sp = SIN_LUT[pitch_idx & 255]
    cp = SIN_LUT[(pitch_idx + 64) & 255]

    r00 = cy
    r02 = sy
    r10 = fmult_rol(sp, sy)
    r11 = cp
    r12 = fmult_rol(-sp, cy)
    r20 = fmult_rol(-cp, sy)
    r21 = sp
    r22 = fmult_rol(cp, cy)

    # 2. Object-space key light L_model = R^T @ L_cam
    lx = clamp_i8(fmult_rol(LC_X, r00) + fmult_rol(LC_Y, r10) + fmult_rol(LC_Z, r20))
    ly = clamp_i8(fmult_rol(LC_Y, r11) + fmult_rol(LC_Z, r21))
    lz = clamp_i8(fmult_rol(LC_X, r02) + fmult_rol(LC_Y, r12) + fmult_rol(LC_Z, r22))

    # 3. Transform & project all vertices
    n_verts = len(mesh.verts)
    proj_x = [0] * n_verts
    proj_y = [0] * n_verts
    proj_z = [-1] * n_verts

    for v in range(n_verts):
        x, y, z = mesh.verts[v]
        vz = fmult(x, r20) + fmult(y, r21) + fmult(z, r22) + cam_dist
        if vz < 8192:
            continue
        z_idx = (vz - 8192) >> 7
        if z_idx > 255:
            continue
        inv_z = INV_Z_LUT[z_idx]
        vx = fmult(x, r00) + fmult(z, r02)
        vy = fmult(x, r10) + fmult(y, r11) + fmult(z, r12)
        proj_x[v] = 80 + fmult(vx, inv_z)
        proj_y[v] = 64 - fmult(vy, inv_z)
        proj_z[v] = z_idx

    # 4. Triangle cull, Lambertian flat shade & 256-bucket LIFO sort
    n_tris = len(mesh.tris)
    tri_col = [0] * n_tris
    tri_next = [-1] * n_tris
    visible_tris = 0

    for t in range(n_tris):
        i0, i1, i2, mat_id, nx, ny, nz = mesh.tris[t]
        z0 = proj_z[i0]
        z1 = proj_z[i1]
        z2 = proj_z[i2]
        if z0 < 0 or z1 < 0 or z2 < 0:
            continue
        sx0, sy0 = proj_x[i0], proj_y[i0]
        sx1, sy1 = proj_x[i1], proj_y[i1]
        sx2, sy2 = proj_x[i2], proj_y[i2]

        # Guard bounds for overflow-free biased Q10.6 rasterizer
        if (
            sx0 < -40 or sx0 > 199 or sx1 < -40 or sx1 > 199 or sx2 < -40 or sx2 > 199
            or sy0 < -32 or sy0 > 160 or sy1 < -32 or sy1 > 160 or sy2 < -32 or sy2 > 160
        ):
            continue

        # Viewport AABB cull
        if (
            max(sx0, sx1, sx2) < 0 or min(sx0, sx1, sx2) >= CANVAS_W
            or max(sy0, sy1, sy2) < 0 or min(sy0, sy1, sy2) >= CANVAS_H
        ):
            continue

        # Backface cull (exact 32-bit signed area; front CCW has area2 < 0)
        area2 = (sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0)
        if area2 >= 0:
            continue

        # Lambertian flat shading -> shade in 0..15 -> CGRAM 32..127
        dot = (nx * lx + ny * ly + nz * lz) >> 7
        if dot < -128:
            dot = -128
        elif dot > 127:
            dot = 127
        shade = (dot + 128) >> 4
        tri_col[t] = 32 + (mat_id << 4) + shade

        tri_z = (z0 + z1 + z2) >> 1
        if tri_z > 255:
            tri_z = 255
        tri_next[t] = bucket_head[tri_z]
        bucket_head[tri_z] = t
        visible_tris += 1

    # 5. Back-to-front painter traversal & division-free Q10.6 scanline fill
    pixels_drawn = 0
    for b in range(255, -1, -1):
        t = bucket_head[b]
        while t != -1:
            i0, i1, i2, _, _, _, _ = mesh.tris[t]
            x0, y0 = proj_x[i0], proj_y[i0]
            x1, y1 = proj_x[i1], proj_y[i1]
            x2, y2 = proj_x[i2], proj_y[i2]
            col = tri_col[t]

            if wireframe:
                wcol = 32 + 15  # bright highlight in wireframe debug
                pixels_drawn += _draw_line(fb, x0, y0, x1, y1, wcol)
                pixels_drawn += _draw_line(fb, x1, y1, x2, y2, wcol)
                pixels_drawn += _draw_line(fb, x2, y2, x0, y0, wcol)
                t = tri_next[t]
                continue

            # 3-step sort by y ascending
            if y0 > y1:
                x0, y0, x1, y1 = x1, y1, x0, y0
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            if y0 > y1:
                x0, y0, x1, y1 = x1, y1, x0, y0

            if y0 < y2:
                xa_q6 = ((x0 + 48) << 6) + 32
                da_q6 = _step_q6(x2 - x0, y2 - y0)

                if y0 < y1:
                    xb_q6 = ((x0 + 48) << 6) + 32
                    db_q6 = _step_q6(x1 - x0, y1 - y0)
                    for y in range(y0, y1):
                        if 0 <= y < CANVAS_H:
                            lx_px = (xa_q6 >> 6) - 48
                            rx_px = (xb_q6 >> 6) - 48
                            if lx_px > rx_px:
                                lx_px, rx_px = rx_px, lx_px
                            pixels_drawn += _hline(fb, lx_px, rx_px, y, col)
                        xa_q6 = to_i16(xa_q6 + da_q6)
                        xb_q6 = to_i16(xb_q6 + db_q6)

                if y1 < y2:
                    xb_q6 = ((x1 + 48) << 6) + 32
                    db_q6 = _step_q6(x2 - x1, y2 - y1)
                    for y in range(y1, y2):
                        if 0 <= y < CANVAS_H:
                            lx_px = (xa_q6 >> 6) - 48
                            rx_px = (xb_q6 >> 6) - 48
                            if lx_px > rx_px:
                                lx_px, rx_px = rx_px, lx_px
                            pixels_drawn += _hline(fb, lx_px, rx_px, y, col)
                        xa_q6 = to_i16(xa_q6 + da_q6)
                        xb_q6 = to_i16(xb_q6 + db_q6)

            t = tri_next[t]

    return RenderStats(fb=fb, visible_tris=visible_tris, pixels_drawn=pixels_drawn)


def fb_to_rgb_image(
    fb: Sequence[int],
    bg_color_bgr555: int,
    palette_96_bgr555: Sequence[int],
) -> Image.Image:
    """Convert 160x128 Mode 3 palette-index framebuffer to RGB888 PIL Image."""
    lut = [(0, 0, 0)] * 256
    lut[0] = bgr555_to_rgb888(bg_color_bgr555)
    for idx in range(96):
        lut[32 + idx] = bgr555_to_rgb888(palette_96_bgr555[idx])
    img = Image.new("RGB", (CANVAS_W, CANVAS_H))
    img.putdata([lut[c] for c in fb])
    return img


# =============================================================================
# Disassembly, Structural Validation & Golden Manifest Export
# =============================================================================

def disassemble(prog: Sequence[int]) -> List[str]:
    return [OP_NAMES[op] if 0 <= op < M_OUT else f"UNK_{op}" for op in prog]


def check_bytecode_structure(prog: Sequence[int]) -> Tuple[bool, str]:
    if not prog or prog[-1] != HALT_ID:
        return False, "missing_halt"
    if len(prog) < MIN_LEN or len(prog) > MAX_LEN:
        return False, "bad_len"
    sp = 0
    in_loop = False
    prim_cnt = 0
    for op in prog[:-1]:
        if op < 0 or op >= M_OUT or op == HALT_ID:
            return False, "bad_opcode"
        if op <= 6:
            prim_cnt += 1
        elif op == OP_ID["PUSH"]:
            if sp >= 4:
                return False, "stack_overflow"
            sp += 1
        elif op == OP_ID["POP"]:
            if sp <= 0:
                return False, "stack_underflow"
            sp -= 1
        elif op in (OP_ID["REP_4"], OP_ID["REP_6"]):
            if in_loop:
                return False, "nested_rep"
            in_loop = True
        elif op == OP_ID["END_REP"]:
            if not in_loop:
                return False, "unmatched_end_rep"
            in_loop = False
    if in_loop:
        return False, "unclosed_rep"
    if sp != 0:
        return False, "unbalanced_stack"
    if prim_cnt < 2:
        return False, "too_few_prims"
    return True, "ok"


def export_golden(
    model: M3D1Model,
    bin_path: Path,
    manifest_path: Path,
    seeds: Sequence[int] = (1, 7),
    angles: Sequence[Tuple[int, int]] = ((24, 18), (88, 22), (168, 14)),
) -> Dict[str, object]:
    """Export deterministic golden manifest for bit-exact GSU-2 bsnes parity."""
    raw = bin_path.read_bytes()
    entries: List[Dict[str, object]] = []
    for p_id in range(N_PROMPTS):
        for seed in seeds:
            prog, end_rng, trace = generate_program(model, p_id, seed)
            mesh = compile_mesh(prog)
            views: List[Dict[str, object]] = []
            for yaw, pitch in angles:
                r = render_mesh(mesh, yaw_idx=yaw, pitch_idx=pitch, cam_dist=DEFAULT_CAM_DIST)
                views.append({
                    "yaw": yaw,
                    "pitch": pitch,
                    "cam_dist": DEFAULT_CAM_DIST,
                    "visible_tris": r.visible_tris,
                    "pixels_drawn": r.pixels_drawn,
                    "fb_sha256": r.fb_sha256(),
                })
            entries.append({
                "prompt_id": p_id,
                "prompt_name": PROMPT_NAMES[p_id],
                "seed": seed,
                "prog": prog,
                "asm": disassemble(prog),
                "prog_len": len(prog),
                "end_rng": end_rng,
                "step0_logits": trace[0] if trace else [],
                "n_verts": len(mesh.verts),
                "n_tris": len(mesh.tris),
                "vm_steps": mesh.vm_steps,
                "mesh_sha256": mesh.mesh_sha256(),
                "views": views,
            })

    manifest: Dict[str, object] = {
        "format": "M3D1",
        "version": VERSION,
        "bin_file": bin_path.name,
        "bin_size": len(raw),
        "bin_sha256": hashlib.sha256(raw).hexdigest(),
        "crc16": f"0x{struct.unpack_from('<H', raw, 0x1E)[0]:04X}",
        "entries": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def make_synthetic_model(seed: int = 2026) -> M3D1Model:
    """Create a deterministic random M3D1 v1 binary that emits valid rich 3D meshes."""
    rng = random.Random(seed)
    bg_colors, palettes = build_palettes()

    def rand_block(rows: int, cols: int, mult: int, bias_fn=None) -> TernaryBlock:
        w = [[rng.choice((-1, 0, 1)) for _ in range(cols)] for _ in range(rows)]
        b = [bias_fn(r) if bias_fn else rng.randint(-12, 12) for r in range(rows)]
        return TernaryBlock(rows=rows, cols=cols, weights=w, bias=b, mult_q15=mult)

    emb = [[rng.randint(-48, 48) for _ in range(D_MODEL)] for _ in range(VOCAB_SIZE)]
    layers = [
        LayerBlocks(
            w_z=rand_block(D_MODEL, D_MODEL, 4096),
            w_h=rand_block(D_MODEL, D_MODEL, 4096),
            w_o=rand_block(D_MODEL, D_MODEL, 6144),
            w_up=rand_block(D_FF, D_MODEL, 6144),
            w_dn=rand_block(D_MODEL, D_FF, 6144),
        )
        for _ in range(N_LAYERS)
    ]

    # Bias LM head toward emitting primitives, transforms, materials, and HALT
    def lm_bias(r: int) -> int:
        if r <= 6:
            return 28  # primitives
        if 7 <= r <= 35:
            return 14  # transforms / scale / mirror
        if 45 <= r <= 50:
            return 18  # materials
        if r == HALT_ID:
            return 22
        return 6

    lm_head = rand_block(M_OUT, D_MODEL, 2048, bias_fn=lm_bias)

    return M3D1Model(
        sigmoid_lut=build_sigmoid_lut(),
        tanh_lut=build_tanh_lut(),
        exp_lut=build_exp_lut(temp=0.75),
        sin_lut=list(SIN_LUT),
        inv_z_lut=list(INV_Z_LUT),
        inv_dy_lut=list(INV_DY_LUT),
        ry_cos=list(RY_COS),
        ry_sin=list(RY_SIN),
        bg_colors=bg_colors,
        palettes=palettes,
        emb=emb,
        layers=layers,
        lm_head=lm_head,
    )


def self_test() -> None:
    # 1. Verify all 7 primitives pack/unpack & outward normals
    prim_bytes = pack_primitives()
    assert len(prim_bytes) == 580

    # 2. Verify Q10.6 guard band never wraps on worst-case triangle
    for x0 in (-40, 199):
        for x2 in (-40, 199):
            for dy in (1, 2, 7, 63, 127, 192):
                xa = ((x0 + 48) << 6) + 32
                da = _step_q6(x2 - x0, dy)
                for _ in range(dy):
                    assert 0 <= xa < 16384, f"Wrap risk: xa={xa}"
                    assert ((xa << 2) >> 8) - 48 == (xa >> 6) - 48
                    xa = to_i16(xa + da)

    # 3. Verify synthetic model pack -> unpack roundtrip
    m = make_synthetic_model(2026)
    raw = m.pack()
    assert len(raw) == TOTAL_BYTES
    m2 = M3D1Model.unpack(raw)
    assert m2.pack() == raw

    # 4. Verify generation, compilation & multi-angle rendering
    for p_id in range(N_PROMPTS):
        prog, _, _ = generate_program(m2, p_id, seed_u16=1)
        mesh = compile_mesh(prog)
        assert len(mesh.verts) <= MAX_VERTS and len(mesh.tris) <= MAX_TRIS
        r = render_mesh(mesh, yaw_idx=24, pitch_idx=18)
        assert len(r.fb) == CANVAS_W * CANVAS_H
        for px in r.fb:
            assert px == 0 or (32 <= px <= 127)
    print(f"[ref_mesh3d] ALL SELF-TESTS PASSED! M3D1 binary = {TOTAL_BYTES} B (0x{TOTAL_BYTES:04X})")


def main() -> None:
    parser = argparse.ArgumentParser(description="M3D1 v1 pure-integer reference & fixture generator")
    parser.add_argument("--self-test", action="store_true", help="Run bit-exact self-tests")
    parser.add_argument("--make-synthetic", action="store_true", help="Export synthetic_mesh3d.bin + synthetic_golden.json")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = parser.parse_args()

    if args.self_test:
        self_test()
    if args.make_synthetic:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        model = make_synthetic_model(2026)
        bin_path = args.out_dir / "synthetic_mesh3d.bin"
        bin_path.write_bytes(model.pack())
        manifest_path = args.out_dir / "synthetic_golden.json"
        man = export_golden(model, bin_path, manifest_path, seeds=(1, 7))
        print(
            f"[ref_mesh3d] Wrote {bin_path.name} ({man['bin_size']} B, CRC={man['crc16']}) "
            f"+ {manifest_path.name} ({len(man['entries'])} entries)"
        )
        for e in man["entries"][:6]:
            v0 = e["views"][0]
            print(
                f"  {e['prompt_name']:11s} seed={e['seed']} len={e['prog_len']:2d} "
                f"verts={e['n_verts']:3d} tris={e['n_tris']:3d} vis={v0['visible_tris']:2d} "
                f"px={v0['pixels_drawn']:5d} fb={v0['fb_sha256'][:12]}"
            )


if __name__ == "__main__":
    main()
