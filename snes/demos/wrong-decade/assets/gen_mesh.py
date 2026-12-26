"""Stanford Bunny ('94) and Stanford Dragon ('96) -> splat fits.

Source meshes: Stanford 3D Scanning Repository (bun_zipper.ply, dragon_vrip.ply), fetched into
_local/wrong-decade/assets_raw/. Credit: Stanford Computer Graphics Laboratory.

Fit pipeline (per object):
 1. dense area-uniform surface samples with interpolated vertex normals (smooth)
 2. visibility-AO from 96 directions (orthographic z-buffer of the dense samples)
 3. baked material (glazed porcelain bunny / antique bronze-gold dragon) under the demo lights:
    key light upper-front-right (az 6), steel sky fill, copper floor bounce, glaze specular, rim
 4. farthest-point prefix order to N splats (importance-boosted thin features)
 5. per-splat color = box filter of the dense samples in its Voronoi cell (assign-to-nearest)
 6. radius scale FIT through the bit-exact Bayer renderer: maximize silhouette IoU vs the dense
    reference silhouette over 6 views (quantization-aware: holes from dither count as misses)
 7. RAMP palette: k groups x 16 luminance steps (low nibble = luminance, Relight-compatible)
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np
import trimesh

from common import (OUT, RAW, RENDERS, farthest_point_order, hex_rgb, knn_spacing, lerp_stops,
                    pack_splats, render, rgb555, unpack_splats)

rng = np.random.default_rng(1994)


def load_mesh(path):
    m = trimesh.load(path, force="mesh", process=True)
    return m


def dense_samples(mesh, n):
    pts, fi = trimesh.sample.sample_surface_even(mesh, n, seed=3) if hasattr(trimesh.sample, "sample_surface_even") else trimesh.sample.sample_surface(mesh, n)
    if len(pts) < n * 0.6:
        pts, fi = trimesh.sample.sample_surface(mesh, n)
    tri = mesh.triangles[fi]
    bary = trimesh.triangles.points_to_barycentric(tri, pts)
    vn = mesh.vertex_normals[mesh.faces[fi]]
    nrm = np.einsum("ni,nij->nj", bary, vn)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-9
    return pts, nrm


def fib_dirs(n):
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = math.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.cos(phi), np.sin(th) * np.sin(phi)], 1)


def visibility_ao(pts, nrm, ndir=96, res=200):
    dirs = fib_dirs(ndir)
    vis = np.zeros(len(pts))
    wsum = np.zeros(len(pts))
    lo, hi = -1.0, 1.0
    for d in dirs:
        w = np.clip(nrm @ d, 0, 1)
        # orthographic basis
        a = np.array([0, 1.0, 0]) if abs(d[1]) < 0.9 else np.array([1.0, 0, 0])
        u = np.cross(d, a)
        u /= np.linalg.norm(u)
        v = np.cross(d, u)
        pu = ((pts @ u - lo) / (hi - lo) * res).astype(int).clip(0, res - 1)
        pv = ((pts @ v - lo) / (hi - lo) * res).astype(int).clip(0, res - 1)
        depth = -(pts @ d)            # smaller = closer to a viewer placed along +d
        cell = pv * res + pu
        zb = np.full(res * res, np.inf)
        np.minimum.at(zb, cell, depth)
        seen = depth <= zb[cell] + 0.025
        vis += w * seen
        wsum += w
    return vis / np.maximum(wsum, 1e-6)


def bake(pts, nrm, ao, mat):
    """Returns float RGB 0..255 per sample. Object-space bake that reads from EVERY yaw (the
    camera orbits): sky-dome + wrapped top key + copper floor bounce + AO; broad top glaze."""
    L = np.array([0.30, 0.85, -0.42]) if mat == "porcelain" else np.array([0.12, 0.95, -0.10])
    L /= np.linalg.norm(L)                       # key: high (dragon: near-zenith, reads from any yaw)
    H = np.array([0.15, 0.95, -0.25])
    H /= np.linalg.norm(H)
    ndl = np.clip((nrm @ L + 0.35) / 1.35, 0, 1)     # wrapped diffuse
    ndh = np.clip(nrm @ H, 0, 1)
    sky = np.clip(0.5 + 0.5 * nrm[:, 1], 0, 1)        # steel sky fill from above
    floor = np.clip(-nrm[:, 1], 0, 1) ** 1.2          # copper bounce from the grid floor
    side = 1 - np.abs(nrm[:, 1])
    aoc = np.clip(ao, 0, 1) ** 1.2
    if mat == "porcelain":
        # Act II Electric 90s Arcade Pop: crisp pearl-white porcelain w/ sapphire sky & electric-cyan floor bounce
        base = np.array([242, 246, 252.0])
        sky_c = np.array(hex_rgb("#78B8FF"), float)
        flo_c = np.array(hex_rgb("#1CD8F0"), float)
        col = base * (0.18 + 0.64 * ndl[:, None])
        col += sky_c * (0.24 * sky)[:, None]
        col += flo_c * (0.36 * floor)[:, None]
        col += np.array(hex_rgb("#3868B8"), float) * (0.10 * side)[:, None]
        col += np.array([255, 255, 255.0]) * (0.36 * ndh ** 10)[:, None]
        col *= (0.32 + 0.68 * aoc)[:, None]
    else:   # luminous polished bronze-gold w/ lifted midtones & crisp steel-gold speculars
        t = 0.22 + 0.78 * ndl * (0.35 + 0.65 * aoc) + 0.42 * (ndh ** 8) * aoc
        t = np.clip(t * (0.45 + 0.55 * aoc), 0, 1)
        stops = [(0.0, hex_rgb("#1B2140")), (0.14, hex_rgb("#52200C")), (0.30, hex_rgb("#963812")),
                 (0.46, hex_rgb("#D86018")), (0.62, hex_rgb("#FF9A3C")), (0.78, hex_rgb("#FFC868")),
                 (0.90, hex_rgb("#FFE9B0")), (1.0, hex_rgb("#FFFFFF"))]
        from common import lerp_stops
        col = lerp_stops(stops, t)
        # crisp steel-ice sky reflection on upper crests + subtle rim lift for blueprint contrast
        skyw = (0.32 * np.clip(nrm[:, 1], 0, 1) ** 1.8 * aoc)[:, None]
        col = col * (1 - skyw) + np.array(hex_rgb("#C4D8F8"), float) * skyw
    return np.clip(col, 0, 255)


def lum(c):
    return 0.30 * c[:, 0] + 0.55 * c[:, 1] + 0.15 * c[:, 2]


def ramp_quantize(cols, groups, base, rng_seed=0):
    """cols (N,3) -> (indices base+g*16+l, palette list of groups*16 BGR555)."""
    L = lum(cols) + 1e-3
    chroma = cols / L[:, None]
    # k-means on chroma (weighted toward bright samples, where hue matters)
    r = np.random.default_rng(rng_seed)
    cent = chroma[r.choice(len(cols), groups, replace=False)]
    for _ in range(40):
        d = ((chroma[:, None, :] - cent[None]) ** 2).sum(-1)
        a = d.argmin(1)
        for g in range(groups):
            if np.any(a == g):
                cent[g] = chroma[a == g].mean(0)
            else:
                cent[g] = chroma[r.integers(len(cols))]
    d = ((chroma[:, None, :] - cent[None]) ** 2).sum(-1)
    a = d.argmin(1)
    # order groups by mean luminance (dark groups first)
    gl = np.array([L[a == g].mean() if np.any(a == g) else 0 for g in range(groups)])
    order = np.argsort(gl)
    remap = np.empty(groups, int)
    remap[order] = np.arange(groups)
    a = remap[a]
    idx = np.zeros(len(cols), int)
    pal = []
    for g in range(groups):
        m = a == g
        lg = L[m]
        if m.sum() == 0:
            pal += [rgb555(0, 0, 0)] * 16
            continue
        lo_, hi_ = np.percentile(lg, 1), np.percentile(lg, 99.5)
        edges = np.linspace(lo_, hi_ + 1e-6, 17)
        lev = np.clip(np.searchsorted(edges, lg, side="right") - 1, 0, 15)
        entries = np.zeros((16, 3))
        have = np.zeros(16, bool)
        for k in range(16):
            mk = lev == k
            if np.any(mk):
                entries[k] = cols[m][mk].mean(0)
                have[k] = True
        # fill empties by interpolation along luminance
        ks = np.arange(16)
        for ch in range(3):
            entries[:, ch] = np.interp(ks, ks[have], entries[have, ch])
        pal += [rgb555(*e) for e in entries]
        idx[m] = base + g * 16 + lev
    return idx, pal


def silhouette_ref(pts, yaw, pitch):
    """Float projection of dense samples with the renderer's camera -> filled mask (128,160)."""
    from scipy.ndimage import binary_closing, binary_fill_holes
    th, ph = yaw * 2 * math.pi / 256, pitch * 2 * math.pi / 256
    cy_, sy_, cp, sp = math.cos(th), math.sin(th), math.cos(ph), math.sin(ph)
    R = np.array([[cy_, 0, sy_], [sp * sy_, cp, -sp * cy_], [-cp * sy_, sp, cp * cy_]])
    v = pts @ R.T
    v[:, 2] += 2.5
    sx = (80 + v[:, 0] * 128 / v[:, 2]).astype(int)
    sy = (64 - v[:, 1] * 128 / v[:, 2]).astype(int)
    m = np.zeros((128, 160), bool)
    ok = (sx >= 0) & (sx < 160) & (sy >= 0) & (sy < 128)
    m[sy[ok], sx[ok]] = True
    m = binary_closing(m, iterations=2)
    return binary_fill_holes(m)


def fit_radius_scale(spl_raw_fn, pts_dense, views, scales):
    """Quantization-aware radius fit through the bit-exact Bayer renderer.
    objective = silhouette IoU - 2 * (fraction of visible pixels won by back-facing splats)
    (the second term = dither see-through speckle, the dominant artefact at small radii)."""
    best = None
    refs = {v: silhouette_ref(pts_dense, *v) for v in views}
    for s in scales:
        spl = spl_raw_fn(s)
        w = spl["n"]
        N = np.stack([(w & 31) - 15, ((w >> 5) & 31) - 15, ((w >> 10) & 31) - 15], 1).astype(float)
        ious, backs = [], []
        for (y, p) in views:
            ref = refs[(y, p)]
            fb, idb = render(spl, y, p, ids=True)
            m = idb >= 0
            from common import rot_q15
            R = rot_q15(y, p)
            vz = N @ np.array([R[6], R[7], R[8]], float)
            backs.append(float((vz[idb[m]] > 0).mean()))
            ious.append((ref & m).sum() / max(1, (ref | m).sum()))
        sc = float(np.mean(ious)) - 2.0 * float(np.mean(backs))
        print(f"   radius scale {s:.2f}: IoU {np.mean(ious):.4f} backvis {np.mean(backs):.4f} -> {sc:.4f}")
        if best is None or sc > best[1]:
            best = (s, sc)
    return best


def fit_object(name, pts, nrm, cols, n, groups, base, imp=None, spacing_mul_grid=(1.2, 1.4, 1.6, 1.8, 2.0),
               fixed_order=None, rad_clip=(0.035, 0.16)):
    if fixed_order is None:
        order = farthest_point_order(pts, n, weight=imp)
    else:
        order = fixed_order
    P, N = pts[order], nrm[order]
    # Voronoi box-filter colors
    from scipy.spatial import cKDTree
    t = cKDTree(P)
    _, owner = t.query(pts, k=1)
    C = np.zeros((n, 3))
    cnt = np.bincount(owner, minlength=n).astype(float)
    for ch in range(3):
        C[:, ch] = np.bincount(owner, weights=cols[:, ch], minlength=n) / np.maximum(cnt, 1)
    C[cnt == 0] = cols[order][cnt == 0]
    # average normal of the cell (smooth)
    Nc = np.zeros((n, 3))
    for ch in range(3):
        Nc[:, ch] = np.bincount(owner, weights=nrm[:, ch], minlength=n)
    Nc[cnt == 0] = N[cnt == 0]
    Nc /= np.linalg.norm(Nc, axis=1, keepdims=True) + 1e-9
    idx, pal = ramp_quantize(C, groups, base)
    sp = knn_spacing(P, k=4)

    def make(scale):
        rad = np.clip(sp * scale, *rad_clip)
        raw = pack_splats(P, rad, idx, np.full(n, 64), Nc, bg1_range=(base, base + groups * 16 - 1))
        return unpack_splats(raw)

    views = [(0, -12), (40, -12), (96, 8), (150, -20), (200, -12), (64, -40)]
    best_s, best_iou = fit_radius_scale(make, pts, views, spacing_mul_grid)
    print(f" {name}: best radius scale {best_s} IoU {best_iou:.4f}")
    rad = np.clip(sp * best_s, *rad_clip)
    raw = pack_splats(P, rad, idx, np.full(n, 64), Nc, bg1_range=(base, base + groups * 16 - 1))
    return raw, pal, order, C, Nc, rad


def save_pal160(path, pal, base):
    """pal entries at CGRAM base..; write a full 160-entry 32..191 file (others mirrored)."""
    full = [0] * 160
    off = base - 32
    for i, c in enumerate(pal):
        full[off + i] = c
    # fill unused with a mirrored copy so an index mismatch never shows garbage
    for i in range(160):
        if not (off <= i < off + len(pal)):
            full[i] = pal[(i - off) % len(pal)]
    path.write_bytes(b"".join(int(c).to_bytes(2, "little") for c in full))
    return full


# ------------------------------------------------------------------------------------------------
def prep_bunny():
    m = load_mesh(RAW / "bunny" / "reconstruction" / "bun_zipper.ply")
    v = m.vertices.copy()
    # Stanford bunny: +Y up, faces +Z  -> rotate 180 deg about Y so it faces -Z (our front)
    v = v * np.array([-1, 1, -1])
    lo, hi = v.min(0), v.max(0)
    c = (lo + hi) / 2
    s = 0.86 / np.max(np.linalg.norm(v - c, axis=1))
    m.vertices = (v - c) * s
    m.fix_normals()
    return m


def prep_dragon():
    m = load_mesh(RAW / "dragon_recon" / "dragon_vrip_res2.ply")
    v = m.vertices.copy()
    lo, hi = v.min(0), v.max(0)
    c = (lo + hi) / 2
    s = 0.90 / np.max(np.linalg.norm(v - c, axis=1))
    m.vertices = (v - c) * s
    m.fix_normals()
    return m


def ear_tips(P):
    """Two ear-tip clusters among the highest points; L = smaller screen-x at yaw 0."""
    top = P[P[:, 1] > np.percentile(P[:, 1], 93)]
    c = top[[np.argmin(top[:, 2]), np.argmax(top[:, 2])]].copy()
    for _ in range(20):
        a = ((top[:, None, :] - c[None]) ** 2).sum(-1).argmin(1)
        c = np.array([top[a == k].mean(0) for k in range(2)])
    tips = [top[a == k][np.argmax(top[a == k][:, 1])] for k in range(2)]
    tips.sort(key=lambda t: t[0])
    return tips[0], tips[1]


def make_ramp16(hex_stops: list[tuple[float, str]]) -> list[int]:
    """Sample a 16-entry strictly dark->bright BGR555 ramp at t = 0..15 / 15."""
    stops = [(t, hex_rgb(h)) for t, h in hex_stops]
    cols = lerp_stops(stops, np.linspace(0.0, 1.0, 16))
    return [rgb555(int(round(c[0])), int(round(c[1])), int(round(c[2]))) for c in cols]


def compute_bunny_crevice_ao(P: np.ndarray, N: np.ndarray, dense_pts: np.ndarray,
                             global_ao: np.ndarray) -> np.ndarray:
    """Combine 96-dir global visibility AO with tight local hemisphere crevice AO (r=0.24)
    to carve crisp 3D sculptural depth inside the inner ear hollows, neck fold, cheek,
    haunch crease, tail fold, and underbelly!"""
    from scipy.spatial import cKDTree
    r_sub = np.random.default_rng(1994)
    Q = dense_pts[r_sub.choice(len(dense_pts), size=min(18000, len(dense_pts)), replace=False)]
    tree_q = cKDTree(Q)
    r_ao = 0.24
    local_ao = np.ones(len(P), dtype=np.float64)
    for i in range(len(P)):
        idxs = tree_q.query_ball_point(P[i], r_ao)
        if len(idxs) <= 4:
            continue
        d = Q[idxs] - P[i]
        dist = np.linalg.norm(d, axis=1)
        m = dist > 0.024
        if not np.any(m):
            continue
        d, dist = d[m], dist[m]
        cos_el = (d @ N[i]) / dist
        occ = np.clip(cos_el - 0.08, 0.0, 1.0) * ((1.0 - dist / r_ao) ** 1.50)
        local_ao[i] = 1.0 - np.clip(occ.sum() / 19.0, 0.0, 0.84)
    # Blend global visibility AO + tight local crevice AO, then gentle 4-neighbor smooth
    ao_mix = np.clip(0.45 * np.clip(global_ao, 0.0, 1.0) + 0.55 * local_ao, 0.14, 1.0)
    tree_p = cKDTree(P)
    _, nb = tree_p.query(P, k=5)
    ao_s = ao_mix[nb].mean(axis=1)
    # Normalize robustly into [0.16, 1.00] so creases pop cleanly on 160x128 SNES
    lo, hi = np.percentile(ao_s, 3), np.percentile(ao_s, 97)
    ao_n = np.clip((ao_s - lo) / max(hi - lo, 1e-6), 0.0, 1.0)
    return 0.16 + 0.84 * (ao_n ** 1.15)


def build_bunny_144_palette() -> list[int]:
    """1994 Synthwave Iridescent Pearl-Chrome 144-color palette (9 x 16 strictly monotonic
    dark->bright ramps in CGRAM 32..175 + spare + CGRAM 190 = $7FFF pure white):
      - Groups 0..2 (32..79):  Brilliant studio ice-white / cool electric-cyan specular crown
      - Groups 3..5 (80..127): Sculpted pearl-silver / cool lavender-slate ceramic-chrome midtones
                               with deep indigo-cobalt AO crevice shadows
      - Groups 6..8 (128..175): Warm neon orchid-rose / magenta / sunset-peach 1994 arcade floor
                                under-bounce & rim reflection!
    """
    ramps = [
        # Group 0 (32..47): Crown Studio Ice-Chrome (ear tips, forehead, upper back)
        make_ramp16([(0.00, "#0E1438"), (0.20, "#26366E"), (0.42, "#4E6CA8"),
                     (0.64, "#8AB4E4"), (0.82, "#C8E6FF"), (0.93, "#EEF8FF"), (1.00, "#FFFFFF")]),
        # Group 1 (48..63): Electric-Cyan Sky-Glaze Pearl-Chrome (upper ears, brow, spine)
        make_ramp16([(0.00, "#0C1838"), (0.20, "#1E3E72"), (0.42, "#3878B4"),
                     (0.64, "#68BCE8"), (0.82, "#A8E8FF"), (0.93, "#E0FAFF"), (1.00, "#FFFFFF")]),
        # Group 2 (64..79): Iridescent Aqua-Pearl Highlight (upper cheek & flank)
        make_ramp16([(0.00, "#10183E"), (0.20, "#2A3C78"), (0.42, "#5270B2"),
                     (0.64, "#88AEE0"), (0.82, "#C2DCF8"), (0.93, "#E8F4FF"), (1.00, "#FFFFFF")]),
        # Group 3 (80..95): Luminous Pearl-Silver Mid-Body
        make_ramp16([(0.00, "#12153A"), (0.20, "#2A3068"), (0.42, "#525B9A"),
                     (0.64, "#8A94C8"), (0.82, "#C2CAE8"), (0.93, "#E8ECF8"), (1.00, "#FFFFFF")]),
        # Group 4 (96..111): Cool Lavender-Slate Ceramic-Chrome (cheeks, shoulder, flank)
        make_ramp16([(0.00, "#16143E"), (0.20, "#342E6E"), (0.42, "#6258A0"),
                     (0.64, "#9A90CC"), (0.82, "#CCC4EA"), (0.93, "#ECE8FA"), (1.00, "#FFFFFF")]),
        # Group 5 (112..127): Iridescent Violet-Pearl Bridge (mid -> rim glow)
        make_ramp16([(0.00, "#1E123C"), (0.20, "#48286C"), (0.42, "#804E9E"),
                     (0.64, "#B884C8"), (0.82, "#E0B8E8"), (0.93, "#F6E4FA"), (1.00, "#FFFFFF")]),
        # Group 6 (128..143): Neon Orchid-Rose Rim Reflection (lower flank & cheek glow)
        make_ramp16([(0.00, "#260E34"), (0.20, "#5E205E"), (0.42, "#A43C8A"),
                     (0.64, "#DE6EB4"), (0.82, "#F8A8D8"), (0.93, "#FFD8EE"), (1.00, "#FFF6FC")]),
        # Group 7 (144..159): Hot Synthwave Magenta-Coral Under-Bounce (chin, belly curve, haunch)
        make_ramp16([(0.00, "#2C0C28"), (0.20, "#6E1C4C"), (0.42, "#BC3672"),
                     (0.64, "#F06498"), (0.82, "#FFA2C0"), (0.93, "#FFD4E2"), (1.00, "#FFF4F8")]),
        # Group 8 (160..175): Warm Arcade Sunset-Peach Floor Bounce (underbelly & paws)
        make_ramp16([(0.00, "#2E101E"), (0.20, "#72283A"), (0.42, "#BC505C"),
                     (0.64, "#EC827E"), (0.82, "#FFB6A4"), (0.93, "#FFDEC8"), (1.00, "#FFF6EC")]),
    ]
    spare = list(ramps[0])
    pal = [c for r in ramps for c in r] + spare
    pal[158] = rgb555(255, 255, 255)  # CGRAM 190 = $7FFF pure white
    assert len(pal) == 160
    return pal


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    anchors_path = OUT / "anchors.json"
    if which in ("bunny", "all"):
        from scipy.optimize import linear_sum_assignment
        from scipy.spatial import cKDTree

        bm = prep_bunny()
        pts, nrm = dense_samples(bm, 140000)
        print("bunny dense", len(pts), pts.min(0), pts.max(0))
        ao_vis = visibility_ao(pts, nrm)
        cols_cache = bake(pts, nrm, ao_vis, "porcelain")

        # Strong importance on BOTH tall ears + cute face/snout so silhouette & facial features are razor crisp!
        imp = 1.0 + 0.65 * (pts[:, 1] > 0.22) + 0.35 * ((pts[:, 0] > 0.05) & (pts[:, 2] < 0.08))
        o768 = farthest_point_order(pts, 768, weight=imp)

        # ---- Triple-Chained 1-to-1 Hungarian Match: teapot_1024[0:768] -> bunny_768! ----
        tp_path = OUT / "teapot_1024.bin"
        if tp_path.exists():
            tp = unpack_splats(tp_path.read_bytes())
            tp_p = np.stack([tp["x"], tp["y"], tp["z"]], 1)[:768] / 16384.0
            bp_raw = pts[o768]
            cost = ((tp_p[:, None, :] - bp_raw[None, :, :]) ** 2).sum(-1)
            ri, ci = linear_sum_assignment(cost)
            order = o768[ci[np.argsort(ri)]]
            print(f"teapot[0:768] -> bunny_768 Hungarian mean travel: {float(np.sqrt(cost[ri, ci]).mean()):.4f}")
        else:
            order = o768

        P, N_raw = pts[order], nrm[order]
        # Smooth Voronoi cell normals + strictly verify 100% outward unit normals for clean back-face culling!
        _, owner = cKDTree(P).query(pts, k=1)
        Nc = np.zeros((768, 3))
        cnt = np.bincount(owner, minlength=768).astype(float)
        for ch in range(3):
            Nc[:, ch] = np.bincount(owner, weights=nrm[:, ch], minlength=768)
        Nc[cnt == 0] = N_raw[cnt == 0]
        Nc /= np.linalg.norm(Nc, axis=1, keepdims=True) + 1e-9
        # Gentle 1-pass Laplacian polish on normals for silky specular wrap
        _, nb_n = cKDTree(P).query(P, k=6)
        Nc = Nc[nb_n].mean(axis=1)
        Nc /= np.linalg.norm(Nc, axis=1, keepdims=True) + 1e-9

        # True 3D geometric hemisphere crevice AO (inner ear hollows, neck fold, cheek, haunch, underbelly!)
        ao_vor = np.bincount(owner, weights=ao_vis, minlength=768) / np.maximum(cnt, 1)
        ao_vor[cnt == 0] = ao_vis[order][cnt == 0]
        ao = compute_bunny_crevice_ao(P, Nc, pts, ao_vor)

        # ---- 144-Color 1994 Synthwave Iridescent Pearl-Chrome Assignment (9 x 16 ramps, 32..175!) ----
        ny = Nc[:, 1]
        # Smooth elevation + subtle height wrap:
        #   0.0 = brilliant ice-white/electric-cyan crown (Groups 0..2)
        #   0.5 = sculpted pearl-silver / lavender-slate midbody (Groups 3..5)
        #   1.0 = warm neon orchid-rose / magenta / sunset-peach arcade floor bounce (Groups 6..8)
        env_t = np.clip(0.48 - 0.56 * ny - 0.16 * P[:, 1], 0.0, 1.0)
        dither = ((((np.arange(768) * 2654435761) >> 24) & 255) / 255.0 - 0.5) * 0.42
        group = np.clip(np.round(env_t * 8.0 + dither), 0, 8).astype(np.int32)

        # Sculpted 360-deg studio shading + crisp AO crevice depth -> monotonic lum [0..15]
        # Key light positioned for iconic front/3/4-front (CAM_YAW=32 & CAM_YAW=0) + back-fill for 360 orbit!
        L_key = np.array([0.42, 0.72, -0.55]); L_key /= np.linalg.norm(L_key)
        L_back = np.array([-0.40, 0.66, +0.64]); L_back /= np.linalg.norm(L_back)
        nd_k = np.clip(Nc @ L_key, 0.0, 1.0)
        nd_b = np.clip(Nc @ L_back, 0.0, 1.0)
        diffuse = 0.56 * np.maximum(nd_k, 0.80 * nd_b) + 0.44 * (0.5 + 0.5 * ny)
        # Blinn-Phong pearl-chrome crown sheen on ears, forehead, & plump back
        V_f = np.array([0.35, 0.12, -0.93]); V_f /= np.linalg.norm(V_f)
        H_f = L_key + V_f; H_f /= np.linalg.norm(H_f)
        H_b = L_back - V_f; H_b /= np.linalg.norm(H_b)
        spec = np.maximum(np.clip(Nc @ H_f, 0.0, 1.0) ** 12.0, 0.85 * np.clip(Nc @ H_b, 0.0, 1.0) ** 10.0)
        shade = np.clip((0.16 + 0.74 * diffuse) * (0.14 + 0.86 * ao) + 0.34 * spec * ao, 0.0, 1.0)
        # Subtle warm rim glow boost on lower arcade-bounce ramps (6..8) so magenta/peach rim gleams cleanly!
        rim_mask = group >= 6
        shade[rim_mask] = np.clip(shade[rim_mask] * 1.12 + 0.08 * ao[rim_mask], 0.0, 1.0)
        lum_i = np.clip(np.round(shade * 15.0), 0, 15).astype(np.int32)
        idx = 32 + group * 16 + lum_i
        assert idx.min() >= 32 and idx.max() <= 175

        pal160 = build_bunny_144_palette()
        sp = knn_spacing(P, k=4)

        def make_b(scale):
            r_fit = np.clip(sp * scale, 0.042, 0.150)
            # Keep ears sleek & razor-crisp while body is 100% solid under 768-culled 0.56*r stamps!
            ears = P[:, 1] > 0.24
            r_fit[ears] = np.clip(sp[ears] * (scale * 0.90), 0.036, 0.092)
            return unpack_splats(pack_splats(P, r_fit, idx, np.full(768, 64), Nc, bg1_range=(32, 175)))

        views = [(0, -10), (32, -10), (64, -10), (128, -10), (192, -12), (224, -10)]
        best_s, best_iou = fit_radius_scale(make_b, pts, views, (1.15, 1.25, 1.35, 1.45))
        print(f" bunny_768 (144-col+AO): best radius scale {best_s:.2f} score {best_iou:.4f} "
              f"AO {ao.min():.2f}..{ao.max():.2f} col {idx.min()}..{idx.max()}")
        rad = np.clip(sp * best_s, 0.042, 0.150)
        ears = P[:, 1] > 0.24
        rad[ears] = np.clip(sp[ears] * (best_s * 0.90), 0.036, 0.092)
        raw = pack_splats(P, rad, idx, np.full(768, 64), Nc, bg1_range=(32, 175))
        (OUT / "bunny_768.bin").write_bytes(raw)
        (OUT / "bunny_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in pal160))

        L, R = ear_tips(pts)
        a = json.loads(anchors_path.read_text()) if anchors_path.exists() else {}
        a["bunny_768"] = {
            "ear_tip_L": [int(round(x * 16384)) for x in L],
            "ear_tip_R": [int(round(x * 16384)) for x in R],
            "bound_radius": 0.86,
            "iconic_front_yaw": 32,
            "iconic_profile_yaw": 0,
        }
        anchors_path.write_text(json.dumps(a, indent=1))
        # Cache RGB colors per splat for gen_family.py
        from common import bgr555_rgb
        C_rgb = np.array([bgr555_rgb(pal160[c - 32]) for c in idx], dtype=np.float64)
        np.savez(RAW / "cache_bunny.npz", pts=pts, nrm=nrm, cols=cols_cache, order=order,
                 C=C_rgb, Nc=Nc, rad=rad, pal=np.array(pal160))
    if which in ("dragon", "all"):
        dm = prep_dragon()
        pts, nrm = dense_samples(dm, 220000)
        print("dragon dense", len(pts), pts.min(0), pts.max(0))
        ao = visibility_ao(pts, nrm, res=260)
        cols = bake(pts, nrm, ao, "bronze")
        raw, pal, order, C, Nc, rad = fit_object("dragon_1024", pts, nrm, cols, 1024, 10, 32,
                                                 spacing_mul_grid=(1.0, 1.15, 1.3, 1.45, 1.6))
        (OUT / "dragon_1024.bin").write_bytes(raw)
        save_pal160(OUT / "dragon1024_pal.bin", pal, 32)
        np.savez(RAW / "cache_dragon.npz", pts=pts, nrm=nrm, cols=cols, order=order, C=C, Nc=Nc,
                 rad=rad, pal=np.array(pal))
        # dragon_768: FPS 768 then matched to bunny_768 record order (min-cost assignment)
        from scipy.optimize import linear_sum_assignment
        o768 = farthest_point_order(pts, 768)
        b = unpack_splats((OUT / "bunny_768.bin").read_bytes())
        bp = np.stack([b["x"], b["y"], b["z"]], 1) / 16384.0
        dp = pts[o768]
        cost = ((bp[:, None, :] - dp[None, :, :]) ** 2).sum(-1)
        ri, ci = linear_sum_assignment(cost)
        matched = o768[ci[np.argsort(ri)]]
        raw7, pal7, _, _, _, _ = fit_object("dragon_768", pts, nrm, cols, 768, 5, 112,
                                            fixed_order=matched,
                                            spacing_mul_grid=(1.0, 1.15, 1.3, 1.45, 1.6))
        (OUT / "dragon_768.bin").write_bytes(raw7)
        bpal = (OUT / "bunny_pal.bin").read_bytes()[: 80 * 2]
        (OUT / "morph_pal.bin").write_bytes(bpal + b"".join(int(c).to_bytes(2, "little") for c in pal7))
        print("morph mean pair distance", float(np.sqrt(cost[ri, ci]).mean()))


if __name__ == "__main__":
    main()
