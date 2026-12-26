"""WRONG DECADE asset common library (WP5).

- Master COPPER & CHROME + MINT palette (storyboard §2.2) -> BGR555
- 12-byte splat packer (ASSET_ABI.md §1) with hard CGRAM asserts (BG1 in [32,191])
- Farthest-point prefix ordering, 5-5-5 normal packing
- G-buffer view-normal bins, shade LUT, chrome env maps (Trick B)
- Software Mode-3 Bayer renderer following gaussian-splats SPEC v1 (FMULT, INV_Z, GAUSS_LUT,
  LIFO bucket sort, Bayer 4x4) + G-buffer / back-face cull / prefix / radius override options.

Run everything via `uv run --with numpy --with pillow --with scipy ...`.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[4]          # repo root
ASSETS = Path(__file__).resolve().parent
OUT = ASSETS / "out"
RAW = ROOT / "_local" / "wrong-decade" / "assets_raw"
RENDERS = ROOT / "_local" / "wrong-decade" / "renders"
OUT.mkdir(parents=True, exist_ok=True)
RENDERS.mkdir(parents=True, exist_ok=True)

# --------------------------------------------------------------------------------------------
# Master palette (storyboard §2.2)
# --------------------------------------------------------------------------------------------
INK = ["#06070F", "#10152E"]
CHROME = ["#1B2140", "#2D3866", "#4A5A8C", "#7385B3", "#A3B3D6", "#D2DCF0", "#F4F8FF"]
COPPER = ["#3A1206", "#7A2A0A", "#C2470F", "#FF6A13", "#FF9A3C", "#FFC56E", "#FFE9B0"]
MINT = ["#0B3B33", "#138A6E", "#2FD6A3", "#8CFFD9"]
FLASH = "#FFFFFF"


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb555(r: float, g: float, b: float) -> int:
    """sRGB888 -> BGR555 with rounding (not truncation)."""
    r5 = int(min(31, max(0, round(r * 31.0 / 255.0))))
    g5 = int(min(31, max(0, round(g * 31.0 / 255.0))))
    b5 = int(min(31, max(0, round(b * 31.0 / 255.0))))
    return (b5 << 10) | (g5 << 5) | r5


def bgr555_rgb(c: int) -> tuple[int, int, int]:
    r5, g5, b5 = c & 31, (c >> 5) & 31, (c >> 10) & 31
    return (r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2)


def ramp(stops: list[str], n: int) -> np.ndarray:
    """Piecewise-linear (in linear-ish sRGB) ramp through hex stops -> (n,3) float sRGB."""
    pts = np.array([hex_rgb(s) for s in stops], dtype=np.float64)
    t = np.linspace(0, len(stops) - 1, n)
    i0 = np.clip(np.floor(t).astype(int), 0, len(stops) - 2)
    f = (t - i0)[:, None]
    return pts[i0] * (1 - f) + pts[i0 + 1] * f


def lerp_stops(stops: list[tuple[float, tuple[float, float, float]]], x: np.ndarray) -> np.ndarray:
    """stops: [(pos, rgb)] sorted by pos; x array -> (..,3)."""
    xs = np.array([s[0] for s in stops])
    cs = np.array([s[1] for s in stops], dtype=np.float64)
    x = np.clip(x, xs[0], xs[-1])
    out = np.zeros(x.shape + (3,))
    for c in range(3):
        out[..., c] = np.interp(x, xs, cs[:, c])
    return out


def pack_pal(colors555: list[int]) -> bytes:
    return b"".join(struct.pack("<H", c & 0x7FFF) for c in colors555)


# --------------------------------------------------------------------------------------------
# Normals & splat packing
# --------------------------------------------------------------------------------------------
def pack_normal(n: np.ndarray, face: int = 0) -> int:
    n = np.asarray(n, dtype=np.float64)
    n = n / (np.linalg.norm(n) + 1e-12)
    q = [int(max(-15, min(15, round(float(c) * 15.0)))) for c in n]
    return ((face & 1) << 15) | ((q[2] + 15) << 10) | ((q[1] + 15) << 5) | (q[0] + 15)


def unpack_normal(w: int) -> tuple[int, int, int, int]:
    return (w & 31) - 15, ((w >> 5) & 31) - 15, ((w >> 10) & 31) - 15, (w >> 15) & 1


Q14 = 16384.0
Q13 = 8192.0


def pack_splats(pos: np.ndarray, rad: np.ndarray, col: np.ndarray, op: np.ndarray, nrm: np.ndarray,
                face: np.ndarray | None = None, bg1_range: tuple[int, int] = (32, 191)) -> bytes:
    """pos world float (N,3) in [-1,1]; rad world float radius; col uint8; op q6; nrm (N,3)."""
    n = len(pos)
    assert n <= 1024
    lo, hi = bg1_range
    assert 32 <= lo <= hi <= 191
    buf = bytearray()
    for i in range(n):
        x, y, z = (int(round(float(v) * Q14)) for v in pos[i])
        for v in (x, y, z):
            assert -19000 <= v <= 19000, f"splat {i} coord {v} out of Q2.14 safe range"
        r = int(round(float(rad[i]) * Q13))
        r = max(160, min(2400, r))
        c = int(col[i])
        assert lo <= c <= hi, f"splat {i}: color_idx {c} outside BG1 range [{lo},{hi}]"
        assert 32 <= c <= 191, f"splat {i}: color_idx {c} outside CGRAM BG1 partition [32,191]"
        o = int(op[i])
        assert 4 <= o <= 64
        f = 0 if face is None else int(face[i])
        buf += struct.pack("<hhhHBBH", x, y, z, r, c, o, pack_normal(nrm[i], f))
    return bytes(buf)


def unpack_splats(raw: bytes) -> dict:
    n = len(raw) // 12
    arr = np.frombuffer(raw[: n * 12], dtype=np.dtype([("x", "<i2"), ("y", "<i2"), ("z", "<i2"),
                                                         ("r", "<u2"), ("c", "u1"), ("o", "u1"),
                                                         ("n", "<u2")]))
    return {k: arr[k].astype(np.int32) for k in arr.dtype.names}


def assert_bg1_file(path: Path) -> None:
    s = unpack_splats(path.read_bytes())
    assert len(s["c"]) > 0
    assert s["c"].min() >= 32 and s["c"].max() <= 191, f"{path.name}: BG1 index out of [32,191]"


# --------------------------------------------------------------------------------------------
# Sampling helpers
# --------------------------------------------------------------------------------------------
def farthest_point_order(pts: np.ndarray, n: int, start: int | None = None,
                         weight: np.ndarray | None = None) -> np.ndarray:
    """Greedy farthest-point sampling -> indices in prefix order."""
    m = len(pts)
    if start is None:
        c = pts.mean(axis=0)
        start = int(np.argmin(np.sum((pts - c) ** 2, axis=1)))
    chosen = np.empty(n, dtype=np.int64)
    chosen[0] = start
    d2 = np.sum((pts - pts[start]) ** 2, axis=1)
    for k in range(1, n):
        score = d2 if weight is None else d2 * weight
        j = int(np.argmax(score))
        chosen[k] = j
        d2 = np.minimum(d2, np.sum((pts - pts[j]) ** 2, axis=1))
    return chosen


def reorder_fps(pts: np.ndarray, start: int | None = None) -> np.ndarray:
    """Return a permutation of an existing point set in farthest-point prefix order."""
    return farthest_point_order(pts, len(pts), start=start)


def knn_spacing(pts: np.ndarray, k: int = 4) -> np.ndarray:
    from scipy.spatial import cKDTree
    t = cKDTree(pts)
    d, _ = t.query(pts, k=k + 1)
    return d[:, 1:].mean(axis=1)


def normalize_to_sphere(pts: np.ndarray, radius: float = 0.86) -> tuple[np.ndarray, np.ndarray, float]:
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    c = (lo + hi) / 2
    r = np.max(np.linalg.norm(pts - c, axis=1))
    s = radius / r
    return (pts - c) * s, c, s


# --------------------------------------------------------------------------------------------
# G-buffer normal bins (view space; camera looks down +z, +y up, normals toward camera have nz<0)
# Rows by vny: [>0.6] 3 bins, [0.2,0.6] 3, [-0.2,0.2] 5 (center = bin 0), [-0.6,-0.2] 3, [<-0.6] 2
# --------------------------------------------------------------------------------------------
ROW_EDGES = [1.0001, 0.6, 0.2, -0.2, -0.6, -1.0001]
ROW_COLS = [3, 3, 5, 3, 2]
# bin numbering: middle-center = 0, then rows top->bottom, left->right skipping center
_BIN_IDS: list[list[int]] = []
_k = 1
for _r, _nc in enumerate(ROW_COLS):
    row = []
    for _c in range(_nc):
        if _r == 2 and _c == 2:
            row.append(0)
        else:
            row.append(_k)
            _k += 1
    _BIN_IDS.append(row)
assert _k == 16


def bin_of(vx: np.ndarray, vy: np.ndarray) -> np.ndarray:
    vx = np.asarray(vx, dtype=np.float64)
    vy = np.asarray(vy, dtype=np.float64)
    rr = np.sqrt(vx * vx + vy * vy)
    s = np.where(rr > 0.999, 0.999 / np.maximum(rr, 1e-9), 1.0)
    vx, vy = vx * s, vy * s
    out = np.zeros(vx.shape, dtype=np.int32)
    for r in range(5):
        top, bot = ROW_EDGES[r], ROW_EDGES[r + 1]
        m = (vy <= top) & (vy > bot)
        if not np.any(m):
            continue
        # chord half-width at the row's mid height
        ym = np.clip((min(top, 1.0) + max(bot, -1.0)) / 2, -1, 1)
        hw = math.sqrt(max(1e-6, 1 - ym * ym))
        nc = ROW_COLS[r]
        c = np.floor((vx[m] + hw) / (2 * hw) * nc).astype(int)
        c = np.clip(c, 0, nc - 1)
        out[m] = np.array(_BIN_IDS[r])[c]
    return out


def bin_normals() -> np.ndarray:
    """Area-centroid representative view-space unit normal per bin (nz<0 toward camera)."""
    g = np.linspace(-1, 1, 801)
    X, Y = np.meshgrid(g, g)
    m = X * X + Y * Y < 0.998
    b = bin_of(X[m], Y[m])
    out = np.zeros((16, 3))
    for i in range(16):
        sel = b == i
        x, y = X[m][sel].mean(), Y[m][sel].mean()
        z = -math.sqrt(max(0.0, 1 - x * x - y * y))
        v = np.array([x, y, z])
        out[i] = v / np.linalg.norm(v)
    return out


BIN_N = bin_normals()


def nbin_lut() -> bytes:
    """256 B: index qy*16+qx, qx = clamp((sx asr 11)+8,0,15) with sx ~ vnx*15360."""
    lut = bytearray(256)
    for qy in range(16):
        for qx in range(16):
            # cell value range: (s asr 11) = q-8 -> s in [(q-8)*2048, (q-7)*2048) -> vn = s/15360
            vx = ((qx - 8) + 0.5) * 2048.0 / 15360.0
            vy = ((qy - 8) + 0.5) * 2048.0 / 15360.0
            lut[qy * 16 + qx] = int(bin_of(np.array([vx]), np.array([vy]))[0])
    return bytes(lut)


NBIN_LUT = nbin_lut()


def light_dir(az: int) -> np.ndarray:
    th = az * 2 * math.pi / 32
    v = np.array([math.cos(th) * 0.82, 0.57, -math.sin(th) * 0.82])
    return v / np.linalg.norm(v)


def shade_value(n: np.ndarray, az: int, spec_pow: float = 24.0, spec_k: float = 0.55,
                amb: float = 0.10) -> np.ndarray:
    """0..1 shade for view normals n (..,3)."""
    L = light_dir(az)
    V = np.array([0.0, 0.0, -1.0])
    H = (L + V) / np.linalg.norm(L + V)
    ndl = np.clip(n @ L, 0, 1)
    ndh = np.clip(n @ H, 0, 1)
    rim = (1 - np.clip(-(n @ V), 0, 1)) ** 3
    return np.clip(amb + 0.72 * ndl + spec_k * ndh ** spec_pow + 0.12 * rim * (ndl > 0.05), 0, 1.0)


def shade_lut() -> np.ndarray:
    t = np.zeros((32, 16), dtype=np.int32)
    for az in range(32):
        s = shade_value(BIN_N, az)
        t[az] = np.clip(np.round(s * 31), 0, 31)
    return t


def spec_bins() -> np.ndarray:
    out = np.zeros((32, 2), dtype=np.int32)
    V = np.array([0.0, 0.0, -1.0])
    for az in range(32):
        L = light_dir(az)
        H = (L + V) / np.linalg.norm(L + V)
        sc = BIN_N @ H
        out[az] = np.argsort(-sc)[:2]
    return out


# Chrome environment: reflection vector in view space, rotated about +Y by light azimuth.
def env_color(rv: np.ndarray, az: int, sky: str = "act1", tint: str = "steel") -> np.ndarray:
    th = (az - 6) * 2 * math.pi / 32          # az 6 = reference orientation
    c, s = math.cos(th), math.sin(th)
    rx = rv[..., 0] * c - rv[..., 2] * s
    rz = rv[..., 0] * s + rv[..., 2] * c
    ry = rv[..., 1]
    # horizon sits slightly below eye level so the facing bins reflect pale sky and the
    # sky->ground edge lands between bin rows (crisp Amiga-chrome horizon)
    e = np.arcsin(np.clip(ry, -1, 1)) / (math.pi / 2) + 0.18
    if tint == "steel":
        upper = [(0.0, hex_rgb("#D2DCF0")), (0.15, hex_rgb("#A3B3D6")), (0.4, hex_rgb("#7385B3")),
                 (0.7, hex_rgb("#4A5A8C")), (1.3, hex_rgb("#2D3866"))]
        warm_up = [(0.0, hex_rgb("#FFFFFF")), (0.12, hex_rgb("#F4F8FF")), (0.4, hex_rgb("#D2DCF0")),
                   (0.7, hex_rgb("#A3B3D6")), (1.3, hex_rgb("#687CB0"))]
        lower = [(-1.2, hex_rgb("#FF9A3C")), (-0.75, hex_rgb("#E06418")), (-0.42, hex_rgb("#A84214")),
                 (-0.15, hex_rgb("#682E18")), (0.0, hex_rgb("#344070"))]
        warm_lo = [(-1.2, hex_rgb("#FFC56E")), (-0.75, hex_rgb("#FF8828")), (-0.42, hex_rgb("#D85814")),
                   (-0.15, hex_rgb("#8C3A14")), (0.0, hex_rgb("#522618"))]
        hot = np.array(hex_rgb("#FFFFFF"), dtype=np.float64)
    else:  # copper/gold chrome (rich gleaming gold sky + warm copper ground, never muddy black)
        upper = [(0.0, hex_rgb("#FFE9B0")), (0.22, hex_rgb("#FFC56E")), (0.52, hex_rgb("#FF9A3C")),
                 (0.85, hex_rgb("#C2470F")), (1.3, hex_rgb("#7A2A0A"))]
        warm_up = [(0.0, hex_rgb("#FFFFFF")), (0.22, hex_rgb("#FFE9B0")), (0.52, hex_rgb("#FFC56E")),
                   (0.85, hex_rgb("#FF9A3C")), (1.3, hex_rgb("#C2470F"))]
        lower = [(-1.2, hex_rgb("#FF9A3C")), (-0.75, hex_rgb("#FF6A13")), (-0.42, hex_rgb("#C2470F")),
                 (-0.15, hex_rgb("#7A2A0A")), (0.0, hex_rgb("#3A1206"))]
        warm_lo = [(-1.2, hex_rgb("#FFC56E")), (-0.75, hex_rgb("#FF9A3C")), (-0.42, hex_rgb("#FF6A13")),
                   (-0.15, hex_rgb("#C2470F")), (0.0, hex_rgb("#7A2A0A"))]
        hot = np.array(hex_rgb("#FFFFFF"), dtype=np.float64)
    # warm side faces the key light azimuth (env rotates with the light)
    rxz = np.sqrt(rx * rx + rz * rz) + 1e-9
    sun_xz = np.array([math.cos(math.pi * 0.375), -math.sin(math.pi * 0.375)])   # az-6 reference
    warm = np.clip(0.5 + 0.5 * (rx * sun_xz[0] + rz * sun_xz[1]) / rxz, 0, 1)[..., None] ** 0.9
    cu = lerp_stops(upper, e) * (1 - warm) + lerp_stops(warm_up, e) * warm
    cl = lerp_stops(lower, e) * (1 - warm) + lerp_stops(warm_lo, e) * warm
    col = np.where((e >= 0)[..., None], cu, cl)
    if sky == "act4":   # slightly crisper dark-world contrast, keep digits bright & punchy
        col = col * 0.94
    # key-light hotspot (sun) in the env at elevation ~35deg toward the light
    sun = np.array([sun_xz[0] * 0.82, 0.57, sun_xz[1] * 0.82])
    d = rx * sun[0] + ry * sun[1] + rz * sun[2]
    hs = np.clip((d - 0.80) / 0.12, 0, 1)[..., None]
    return np.clip(col * (1 - hs) + hot * hs, 0, 255)


def reflect_view(n: np.ndarray) -> np.ndarray:
    d = np.array([0.0, 0.0, 1.0])
    dn = n @ d
    return d - 2 * dn[..., None] * n


def env_table(sky: str, tint: str) -> np.ndarray:
    """[32][16] BGR555."""
    t = np.zeros((32, 16), dtype=np.int32)
    rv = reflect_view(BIN_N)
    for az in range(32):
        c = env_color(rv, az, sky, tint)
        # fresnel-ish darkening toward rim keeps silhouettes crisp
        t[az] = [rgb555(*cc) for cc in c]
    return t


# --------------------------------------------------------------------------------------------
# Software Mode-3 renderer (SPEC v1 equations)
# --------------------------------------------------------------------------------------------
SIN_LUT = [int(round(math.sin(i * 2.0 * math.pi / 256.0) * 32767.0)) for i in range(256)]
COS_LUT = [SIN_LUT[(i + 64) & 255] for i in range(256)]
BAYER4 = np.array([0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5], dtype=np.int32).reshape(4, 4)


def inv_z_lut(focal: int = 128) -> list[int]:
    return [min(32767, int(round(focal * 65536.0 / (8192 + i * 128 + 64.0)))) for i in range(256)]


def gauss_lut(r: int) -> np.ndarray:
    re = r + 0.5
    d = np.arange(-r, r + 1)
    dx, dy = np.meshgrid(d, d)
    d2 = dx * dx + dy * dy
    g = np.round(64.0 * np.exp(-2.0 * d2 / (re * re)))
    g[d2 > re * re] = 0
    return np.clip(g, 0, 64).astype(np.int32)


GAUSS = [None] + [gauss_lut(r) for r in range(1, 16)]


def fmult_np(a: np.ndarray, b: int) -> np.ndarray:
    a = ((np.asarray(a, dtype=np.int64) + 32768) & 0xFFFF) - 32768
    b = ((int(b) + 32768) & 0xFFFF) - 32768
    return (a * b) >> 16


def rot_q15(yaw: int, pitch: int) -> tuple[int, ...]:
    sy, cy = SIN_LUT[yaw & 255], COS_LUT[yaw & 255]
    sp, cp = SIN_LUT[pitch & 255], COS_LUT[pitch & 255]
    return (cy, 0, sy, (sp * sy) >> 15, cp, (-sp * cy) >> 15, (-cp * sy) >> 15, sp, (cp * cy) >> 15)


def render(spl: dict, yaw: int = 0, pitch: int = 0, *, width: int = 160, height: int = 128,
           cx: int | None = None, cy: int | None = None, cam_dist: int = 20480, focal: int = 128,
           max_r: int = 15, prefix: int | None = None, rad_override: int | None = None,
           rad_mul: float = 1.0, gbuf: bool = False, cull: bool = False, cull_t: int = 1024,
           points: bool = False, ids: bool = False):
    """Returns uint8 index framebuffer (H,W); 0 = backdrop."""
    cx = width // 2 if cx is None else cx
    cy = height // 2 if cy is None else cy
    R = rot_q15(yaw, pitch)
    n = len(spl["x"]) if prefix is None else min(prefix, len(spl["x"]))
    x, y, z = spl["x"][:n], spl["y"][:n], spl["z"][:n]
    vx = fmult_np(x, R[0]) + fmult_np(y, R[1]) + fmult_np(z, R[2])
    vy = fmult_np(x, R[3]) + fmult_np(y, R[4]) + fmult_np(z, R[5])
    vz = fmult_np(x, R[6]) + fmult_np(y, R[7]) + fmult_np(z, R[8]) + cam_dist
    col = spl["c"][:n].copy()
    keep = np.ones(n, dtype=bool)
    if gbuf or cull:
        w = spl["n"][:n]
        n5 = [((w & 31) - 15) << 11, (((w >> 5) & 31) - 15) << 11, (((w >> 10) & 31) - 15) << 11]
        sx_ = fmult_np(n5[0], R[0]) + fmult_np(n5[1], R[1]) + fmult_np(n5[2], R[2])
        sy_ = fmult_np(n5[0], R[3]) + fmult_np(n5[1], R[4]) + fmult_np(n5[2], R[5])
        sz_ = fmult_np(n5[0], R[6]) + fmult_np(n5[1], R[7]) + fmult_np(n5[2], R[8])
        if gbuf:
            qx = np.clip((sx_ >> 11) + 8, 0, 15)
            qy = np.clip((sy_ >> 11) + 8, 0, 15)
            lut = np.frombuffer(NBIN_LUT, dtype=np.uint8).astype(np.int32)
            col = (col & 0xF0) + lut[qy * 16 + qx]
        if cull:
            keep &= sz_ < cull_t
    ivz = inv_z_lut(focal)
    keep &= (vz >= 8192)
    zi = (vz - 8192) >> 7
    keep &= zi <= 255
    head: list[list[int]] = [[] for _ in range(256)]
    fb = np.zeros((height, width), dtype=np.uint8)
    idb = np.full((height, width), -1, dtype=np.int32)
    proj = {}
    for i in range(n):
        if not keep[i]:
            continue
        iz = ivz[int(zi[i])]
        sx = cx + int(fmult_np(vx[i], iz))
        sy = cy - int(fmult_np(vy[i], iz))
        r_src = spl["r"][i] if rad_override is None else rad_override
        r_src = int(r_src * rad_mul)
        r = int(fmult_np(min(r_src, 32767), iz))
        r = max(1, min(max_r, r))
        if points:
            r = 1
        proj[i] = (sx, sy, r)
        head[int(zi[i])].append(i)          # LIFO list: later inserted drawn first
    for b in range(255, -1, -1):
        for i in reversed(head[b]):
            sx, sy, r = proj[i]
            op = int(spl["o"][i])
            ox, oy = i & 3, (i >> 2) & 3
            g = GAUSS[r]
            x0, x1 = sx - r, sx + r + 1
            y0, y1 = sy - r, sy + r + 1
            gx0, gy0 = max(0, -x0), max(0, -y0)
            X0, Y0 = max(0, x0), max(0, y0)
            X1, Y1 = min(width, x1), min(height, y1)
            if X0 >= X1 or Y0 >= Y1:
                continue
            gg = g[gy0:gy0 + (Y1 - Y0), gx0:gx0 + (X1 - X0)]
            wv = (op * gg) >> 8
            py = np.arange(Y0, Y1)[:, None]
            px = np.arange(X0, X1)[None, :]
            th = BAYER4[(py + oy) & 3, (px + ox) & 3]
            m = (wv > th) & (gg > 0)
            if points:
                m = np.ones_like(m)
            sub = fb[Y0:Y1, X0:X1]
            sub[m] = col[i]
            if ids:
                idb[Y0:Y1, X0:X1][m] = i
    return (fb, idb) if ids else fb


def to_rgb(fb: np.ndarray, pal256: list[int]) -> np.ndarray:
    lut = np.array([bgr555_rgb(c) for c in pal256], dtype=np.uint8)
    return lut[fb]


def full_palette(bg1_160: list[int], backdrop: str = "#10152E") -> list[int]:
    pal = [rgb555(*hex_rgb(backdrop))] * 256
    for i, c in enumerate(bg1_160):
        pal[32 + i] = c
    return pal


def save_sheet(tiles: list[np.ndarray], cols: int, path: Path, scale: int = 3, pad: int = 2,
               labels: list[str] | None = None, bg=(6, 7, 15)) -> None:
    from PIL import Image, ImageDraw
    h, w = tiles[0].shape[:2]
    rows = (len(tiles) + cols - 1) // cols
    lab_h = 12 if labels else 0
    W = cols * (w * scale + pad) + pad
    H = rows * (h * scale + pad + lab_h) + pad
    img = Image.new("RGB", (W, H), bg)
    dr = ImageDraw.Draw(img)
    for k, t in enumerate(tiles):
        r, c = divmod(k, cols)
        im = Image.fromarray(t).resize((w * scale, h * scale), Image.Resampling.NEAREST)
        X = pad + c * (w * scale + pad)
        Y = pad + r * (h * scale + pad + lab_h)
        img.paste(im, (X, Y + lab_h))
        if labels:
            dr.text((X + 2, Y), labels[k], fill=(210, 220, 240))
    img.save(path)
