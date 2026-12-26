"""Two-sided 1993 <-> 2026 digits -> digits_1024.bin (GBUF).

Chunky italic chrome numerals (hand-designed 8x12 cell glyphs, stroke 2), pillow-beveled faces:
  front  = '1993' at z=-T, normals toward -Z (+ bevel tilt), albedo 0 chrome, face bit 0
  back   = '2026' at z=+T, normals toward +Z, albedo 1 copper-gold, face bit 1, laid out
           X-MIRRORED in world so it reads correctly from yaw 128.
Records interleaved (even = front, odd = back), each face in farthest-point prefix order.
"""
from __future__ import annotations

import json

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter

from common import OUT, farthest_point_order, knn_spacing, pack_splats, unpack_splats

GLYPHS = {
    "1": ["...##...", "..###...", ".####...", "##.##...", "...##...", "...##...",
          "...##...", "...##...", "...##...", "...##...", "########", "########"],
    "9": [".######.", "########", "##....##", "##....##", "##....##", "########",
          ".#######", "......##", "......##", "##....##", "########", ".######."],
    "3": [".######.", "########", "##....##", "......##", "......##", "..#####.",
          "..#####.", "......##", "......##", "##....##", "########", ".######."],
    "2": [".######.", "########", "##....##", "......##", ".....###", "...####.",
          "..####..", ".###....", "###.....", "##......", "########", "########"],
    "0": [".######.", "########", "##....##", "##....##", "##....##", "##....##",
          "##....##", "##....##", "##....##", "##....##", "########", ".######."],
    "6": [".######.", "########", "##....##", "##......", "##......", "#######.",
          "########", "##....##", "##....##", "##....##", "########", ".######."],
}
SUB = 8            # raster pixels per glyph cell
GAP = 2            # cells between digits
WIDTH_W = 2.08     # world width of the 4-digit row
T = 0.095          # half thickness (front at -T, back at +T)
SHEAR = 0.14       # italic shear (x += SHEAR * y)


def raster(text):
    cols = len(text) * 8 + (len(text) - 1) * GAP
    m = np.zeros((12 * SUB, cols * SUB), bool)
    for k, ch in enumerate(text):
        x0 = k * (8 + GAP)
        for r, row in enumerate(GLYPHS[ch]):
            for c, v in enumerate(row):
                if v == "#":
                    m[r * SUB:(r + 1) * SUB, (x0 + c) * SUB:(x0 + c + 1) * SUB] = True
    # soften the 90-degree outer corners by one sub-pixel radius (chunky but not jaggy)
    return m, cols


def face_samples(text, back: bool):
    m, cols = raster(text)
    H, W = m.shape
    cell_w = WIDTH_W / cols
    px = cell_w / SUB
    d = distance_transform_edt(m)                    # inside distance (raster px)
    bev = 0.7 * SUB                                  # thin bevel ~0.7 cell, flat chrome face
    ds = gaussian_filter(d, 1.2)
    gy, gx = np.gradient(ds)                         # points inward (toward stroke center)
    ys, xs = np.nonzero(m)
    dd = d[ys, xs]
    s = np.clip(1.0 - dd / bev, 0, 1)               # 1 at edge -> 0 inside
    ox = -gx[ys, xs]
    oy = gy[ys, xs]                                  # raster y down -> world y up
    on = np.sqrt(ox * ox + oy * oy) + 1e-9
    ox, oy = ox / on, oy / on
    wx = (xs + 0.5 - W / 2) * px
    wy = (H / 2 - (ys + 0.5)) * px
    wx = wx + SHEAR * wy
    nz_sign = 1.0 if back else -1.0
    # barrel curvature about X: top of the row reflects sky, bottom reflects the copper ground
    # -> classic Amiga chrome horizon line through the middle of every numeral.
    # Keep horizontal bevel gentle (0.65) so back-face normal culling stays razor clean up to +-70 deg.
    curv = 0.48 * (wy / (H / 2 * px))
    n = np.stack([ox * s * 0.65, oy * s * 0.85 + curv, np.full_like(s, nz_sign)], 1)
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    # italic shear tilts normals: n' = M^-T n with M = [[1,SHEAR],[0,1]] in xy
    n[:, 1] = n[:, 1] - SHEAR * n[:, 0]
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    z = nz_sign * (T - 0.035 * s)                    # bevel edges recede toward the core
    if back:
        wx = -wx                                     # mirror so it reads correctly from yaw 128
        n[:, 0] = -n[:, 0]
    pts = np.stack([wx, wy, z], 1)
    return pts, n, s


def main():
    out_P, out_N, out_C, out_F, out_R = [], [], [], [], []
    faces = []
    for text, back, alb in (("1993", False, 0), ("2026", True, 1)):
        pts, n, s = face_samples(text, back)
        # light subsample for speed, bias toward bevel edges for crisp outlines
        w = 1.0 + 0.8 * s
        order = farthest_point_order(pts, 512, weight=w,
                                     start=int(np.argmin(np.abs(pts[:, 0]) + np.abs(pts[:, 1]))))
        P, N = pts[order], n[order]
        sp = knn_spacing(P, k=4)
        R = np.clip(sp * 1.45, 0.026, 0.06)
        faces.append((P, N, R, alb, int(back)))
        print(text, "extent", pts.min(0).round(3), pts.max(0).round(3), "rad px", (R * 51.2).mean().round(2))
    for i in range(512):
        for P, N, R, alb, f in faces:
            out_P.append(P[i]); out_N.append(N[i]); out_R.append(R[i])
            out_C.append(32 + alb * 16); out_F.append(f)
    P = np.array(out_P)
    raw = pack_splats(P, np.array(out_R), np.array(out_C), np.full(1024, 64), np.array(out_N),
                      face=np.array(out_F))
    (OUT / "digits_1024.bin").write_bytes(raw)
    print("bound radius", np.linalg.norm(P, axis=1).max())
    ap = OUT / "anchors.json"
    a = json.loads(ap.read_text()) if ap.exists() else {}
    a["digits_1024"] = {"front_yaw": 0, "back_yaw": 128, "front": "1993", "back": "2026",
                        "cull": "draw iff sz < +1024 (see ABI 1.2)", "even_records": "front",
                        "odd_records": "back"}
    ap.write_text(json.dumps(a, indent=1))
    s = unpack_splats(raw)
    assert ((s["n"] >> 15) == (np.arange(1024) & 1)).all()


if __name__ == "__main__":
    main()
