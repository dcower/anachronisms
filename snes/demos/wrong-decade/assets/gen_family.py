"""Family portrait turntable: teapot 300 + bunny 300 + dragon 324 = family_924.bin (FAMILY pal).

Each mini is the farthest-point PREFIX of its hero asset (so it is the same object, just coarser),
re-scaled, faced outward on a 0.5-radius turntable at 120 degree spacing, standing on a common floor.
Colors: teapot = continuous chrome/gold env bake, bunny/dragon = box-filtered material bake.
Palette: 3 objects x (3 groups x 16 luminance) at CGRAM 32 / 82 / 132 (50 each), 182..191 spare.
Records are round-robin interleaved by fractional rank -> any prefix keeps all three objects.
"""
from __future__ import annotations

import json
import math

import numpy as np
from scipy.spatial import cKDTree

from common import (OUT, RAW, hex_rgb, knn_spacing, lerp_stops, pack_splats, rot_q15,
                    unpack_splats)
from gen_mesh import ramp_quantize

RING = 0.72
SPECS = [("teapot", 300, 0.0, 0.30), ("bunny", 300, 120.0, 0.28), ("dragon", 324, 240.0, 0.31)]


def voronoi_colors(dense_pts, dense_cols, P):
    _, owner = cKDTree(P).query(dense_pts, k=1)
    n = len(P)
    cnt = np.bincount(owner, minlength=n).astype(float)
    C = np.zeros((n, 3))
    for ch in range(3):
        C[:, ch] = np.bincount(owner, weights=dense_cols[:, ch], minlength=n) / np.maximum(cnt, 1)
    return C, cnt


def dome_chrome(N: np.ndarray, tint: str) -> np.ndarray:
    """View-independent 360-degree chrome bake by surface normal elevation ny.
    Works from EVERY turntable angle without inverting on the back side!"""
    e = np.arcsin(np.clip(N[:, 1], -1, 1)) / (math.pi / 2) + 0.15
    if tint == "steel":
        up = [(0.0, hex_rgb("#F4F8FF")), (0.18, hex_rgb("#D2DCF0")), (0.45, hex_rgb("#A3B3D6")),
              (0.75, hex_rgb("#7385B3")), (1.2, hex_rgb("#4A5A8C"))]
        lo = [(-1.2, hex_rgb("#7A2A0A")), (-0.65, hex_rgb("#C2470F")), (-0.25, hex_rgb("#FF6A13")),
              (-0.04, hex_rgb("#3A1206")), (0.0, hex_rgb("#1B2140"))]
    else:
        up = [(0.0, hex_rgb("#FFFFFF")), (0.2, hex_rgb("#FFE9B0")), (0.55, hex_rgb("#FFC56E")),
              (0.9, hex_rgb("#FF9A3C")), (1.2, hex_rgb("#C2470F"))]
        lo = [(-1.2, hex_rgb("#7A2A0A")), (-0.5, hex_rgb("#C2470F")), (-0.15, hex_rgb("#7A2A0A")),
              (0.0, hex_rgb("#3A1206"))]
    return np.where((e >= 0)[:, None], lerp_stops(up, e), lerp_stops(lo, e))


def mini(name, n):
    if name == "teapot":
        s = unpack_splats((OUT / "teapot_1024.bin").read_bytes())
        P = np.stack([s["x"], s["y"], s["z"]], 1)[:n] / 16384.0
        w = s["n"][:n]
        N = np.stack([(w & 31) - 15, ((w >> 5) & 31) - 15, ((w >> 10) & 31) - 15], 1).astype(float)
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
        alb = (s["c"][:n] - 32) // 16
        C = np.where((alb == 8)[:, None], dome_chrome(N, "gold"), dome_chrome(N, "steel"))
        return P, N, C, 0.98
    c = np.load(RAW / f"cache_{name}.npz")
    order = c["order"][:n]
    P = c["pts"][order]
    C, cnt = voronoi_colors(c["pts"], c["cols"], P)
    N = c["Nc"][:n] if len(c["Nc"]) >= n else c["nrm"][order]
    return P, N, C, (0.86 if name == "bunny" else 0.90)


def roty(p, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    return np.stack([x * ca + z * sa, y, -x * sa + z * ca], 1)


def main():
    objs = []
    floor = -0.16
    for oi, (name, n, phi, size) in enumerate(SPECS):
        P, N, C, br = mini(name, n)
        k = size / br
        Pm = P * k
        Pm[:, 1] += floor - Pm[:, 1].min()
        sp = knn_spacing(Pm, k=4)
        rad = np.clip(sp * 1.12, 0.022, 0.062)
        Pm = roty(Pm + np.array([0, 0, -RING]), phi)
        Nm = roty(N, phi)
        idx, pal = ramp_quantize(C, 3, 32 + 50 * oi)
        objs.append(dict(name=name, P=Pm, N=Nm, R=rad, I=idx, pal=pal, n=n, phi=phi))
    # palette 160: 3 x 50 (48 used + 2 copies) + 10 spare copies
    full = []
    for o in objs:
        full += o["pal"] + o["pal"][-2:]
    full += full[:10]
    assert len(full) == 160
    (OUT / "family_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in full))
    # interleave by fractional rank
    keys = []
    for oi, o in enumerate(objs):
        for i in range(o["n"]):
            keys.append(((i + 0.5) / o["n"], oi, i))
    keys.sort()
    P = np.array([objs[oi]["P"][i] for _, oi, i in keys])
    N = np.array([objs[oi]["N"][i] for _, oi, i in keys])
    R = np.array([objs[oi]["R"][i] for _, oi, i in keys])
    I = np.array([objs[oi]["I"][i] for _, oi, i in keys])
    raw = pack_splats(P, R, I, np.full(len(P), 64), N)
    (OUT / "family_924.bin").write_bytes(raw)
    print("family", len(P), "bound", np.linalg.norm(P, axis=1).max().round(3))
    # facing yaw: camera yaw that puts each object nearest the camera (min view z)
    facing, centers = {}, {}
    for o in objs:
        c = o["P"].mean(0)
        centers[o["name"]] = [int(round(v * 16384)) for v in c]
        best = min(range(256), key=lambda y: (rot_q15(y, 0)[6] * c[0] + rot_q15(y, 0)[8] * c[2]))
        facing[o["name"]] = best
    ap = OUT / "anchors.json"
    a = json.loads(ap.read_text()) if ap.exists() else {}
    a["family_924"] = {"centers": centers, "facing_yaw": facing,
                       "color_ranges": {"teapot": [32, 81], "bunny": [82, 131], "dragon": [132, 181]},
                       "counts": {o["name"]: o["n"] for o in objs}}
    ap.write_text(json.dumps(a, indent=1))
    print("facing", facing)


if __name__ == "__main__":
    main()
