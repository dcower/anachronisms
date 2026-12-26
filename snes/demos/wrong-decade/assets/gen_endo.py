"""T-800 Endoskull (2029) -> endo_1024.bin, endo_pal.bin, endo_768.bin, morph_bunny_endo_pal.bin.

Source mesh: Thingiverse #4937072 ("T800 Terminator Exoskull w/ 5mm LED Eyes", CC-BY 4.0)
archived at https://archive.org/details/thingiverse-4937072, stored under
_local/wrong-decade/meshes/thingiverse-4937072/files/T800_skull_no_supports.stl.

Palette partition (CGRAM 32..191, matching _local/wrong_decade_v4_spec.md §3):
  - endo_1024.bin + endo_pal.bin:
      32..175 (9 x 16 RAMP groups): brushed chrome/titanium skull, deep gunmetal recesses, ice-cyan rim
      176..183 (8 bright silver-chrome accent shades, unused by eye pulse)
      184..191 (8-step blazing crimson glow ramp): DEDICATED glowing red Terminator eye sockets (60 Hz pulse!)
  - endo_768.bin + morph_bunny_endo_pal.bin:
      32..111  (5 x 16): pearl-white Stanford Bunny (bunny_768.bin)
      112..175 (4 x 16): brushed chrome/titanium skull
      176..183 (8 bright silver-chrome accents)
      184..191 (8-step blazing crimson glow ramp): DEDICATED glowing red Terminator eyes!
      Record i is 1-to-1 min-cost matched to bunny_768 record i for seamless Act III tornado morph!
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import trimesh
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from common import (OUT, RAW, RENDERS, farthest_point_order, full_palette, hex_rgb, knn_spacing,
                    lerp_stops, pack_splats, ramp, render, rgb555, save_sheet, to_rgb, unpack_splats)
from gen_mesh import fib_dirs, fit_radius_scale, ramp_quantize

MESH_PATH = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/meshes/"
                 "thingiverse-4937072/files/T800_skull_no_supports.stl")

EYE_X = 0.205
EYE_Y = 0.088
EYE_Z = -0.455


def load_endo_mesh():
    m = trimesh.load(MESH_PATH, force="mesh", process=True)
    v = m.vertices.copy()
    w = np.stack([v[:, 1], v[:, 2], v[:, 0]], 1)
    lo, hi = w.min(0), w.max(0)
    c = (lo + hi) / 2
    s = 0.88 / np.max(np.linalg.norm(w - c, axis=1))
    m.vertices = (w - c) * s
    return m


def exterior_samples_and_ao(mesh, n_dense=220000, ndir=96, res=220):
    pts, fi = trimesh.sample.sample_surface(mesh, n_dense, seed=1991)
    nrm = mesh.face_normals[fi].copy()
    dirs = fib_dirs(ndir)
    vis_pos = np.zeros(len(pts), dtype=np.float64)
    vis_neg = np.zeros(len(pts), dtype=np.float64)
    seen_cnt = np.zeros(len(pts), dtype=np.int32)
    wsum = np.zeros(len(pts), dtype=np.float64)
    lo, hi = -0.95, 0.95
    for d in dirs:
        a = np.array([0, 1.0, 0]) if abs(d[1]) < 0.9 else np.array([1.0, 0, 0])
        u = np.cross(d, a)
        u /= np.linalg.norm(u)
        v = np.cross(d, u)
        pu = ((pts @ u - lo) / (hi - lo) * res).astype(int).clip(0, res - 1)
        pv = ((pts @ v - lo) / (hi - lo) * res).astype(int).clip(0, res - 1)
        depth = -(pts @ d)
        cell = pv * res + pu
        zb = np.full(res * res, np.inf)
        np.minimum.at(zb, cell, depth)
        seen = depth <= zb[cell] + 0.022
        seen_cnt += seen
        nd = nrm @ d
        vis_pos += seen * np.clip(nd, 0, 1)
        vis_neg += seen * np.clip(-nd, 0, 1)
        wsum += np.abs(nd) * 0.5
    flip = vis_neg > vis_pos
    nrm[flip] = -nrm[flip]
    ext = seen_cnt >= 2
    pts, nrm = pts[ext], nrm[ext]
    ao = np.maximum(vis_pos[ext], vis_neg[ext]) / np.maximum(wsum[ext], 1e-6)
    ao = np.clip(ao * 1.45, 0.0, 1.0)

    if len(pts) > 90000:
        rng = np.random.default_rng(1991)
        sel = rng.choice(len(pts), 90000, replace=False)
        pts, nrm, ao = pts[sel], nrm[sel], ao[sel]
    tree = cKDTree(pts)
    _, nb = tree.query(pts, k=10)
    sn = nrm[nb].mean(axis=1)
    sn /= np.linalg.norm(sn, axis=1, keepdims=True) + 1e-9
    return pts, sn, ao


def find_eye_centers(pts):
    centers = []
    for sgn in (-1.0, 1.0):
        m = (
            (np.abs(pts[:, 0] - sgn * EYE_X) < 0.09)
            & (np.abs(pts[:, 1] - EYE_Y) < 0.075)
            & (pts[:, 2] < -0.20)
        )
        sub = pts[m]
        ex = float(np.median(sub[:, 0])) if len(sub) > 20 else sgn * EYE_X
        ey = float(np.median(sub[:, 1])) if len(sub) > 20 else EYE_Y
        ez = float(np.percentile(sub[:, 2], 45)) if len(sub) > 20 else EYE_Z
        centers.append(np.array([ex, ey, ez]))
    ax = 0.5 * (abs(centers[0][0]) + abs(centers[1][0]))
    ay = 0.5 * (centers[0][1] + centers[1][1])
    az = min(centers[0][2], centers[1][2]) - 0.025
    return np.array([-ax, ay, az]), np.array([+ax, ay, az])


def bake_chrome_skull(pts, nrm, ao, eye_L, eye_R):
    """High-contrast Terminator-2 LIQUID-MERCURY MIRROR CHROME T-800 Endoskull (v12.4)!
    Restores v12.2's razor-shiny high-contrast T2 mirror-chrome reflection (blinding #FFFFFF /
    #E0F8FF specular peaks directly next to #070B16 / #142038 pitch-obsidian horizon cliffs +
    #38A8E0 / #78E4FF electric Cyberdyne cyan grid reflections + carved obsidian nasal triangle
    and metallic grin), with light 1-pass normal polish so it stays mirror-shiny (NOT pale blue!)
    while keeping v12.3's proud non-clipping crimson eyes intact."""
    ny = nrm[:, 1]
    nx = nrm[:, 0]
    nz = nrm[:, 2]
    aoc = np.clip(ao, 0.0, 1.0) ** 1.25

    # True 3D mirror reflection elevation (front & back 360-deg coverage!)
    # For a surface facing the viewer (nz < 0), V = (0, 0, -1), R = 2*(N.V)*N - V -> Ry = -2*nz*ny.
    # Blend smoothly with raw ny at grazing angles so side/back views have equally crisp T2 chrome bands!
    sgn_z = np.where(nz <= 0.0, -1.0, 1.0)
    ndv = np.clip(nrm[:, 2] * sgn_z, 0.0, 1.0)
    ry = np.clip(2.0 * ndv * ny * 0.85 + 0.35 * ny + 0.14 * nx, -1.0, 1.0)
    u_env = 0.5 + 0.5 * ry  # [0..1]: 0 = under-jaw, 0.48 = razor obsidian horizon cliff, 1.0 = blazing sky mirror

    # Classic T2 Liquid-Mercury Chrome environment ramp:
    #   blinding mirror white right next to pitch-obsidian horizon cliff + electric Cyberdyne cyan bounce!
    chrome_env_stops = [
        (0.00, hex_rgb("#081022")),  # deep under-jaw dark chrome
        (0.18, hex_rgb("#16345C")),  # reflective gunmetal bounce
        (0.30, hex_rgb("#38A8E0")),  # electric Cyberdyne cyan lower-grid bounce!
        (0.37, hex_rgb("#78E4FF")),  # sharp cyan horizon glint
        (0.43, hex_rgb("#070B16")),  # RAZOR PITCH-OBSIDIAN HORIZON CLIFF!
        (0.51, hex_rgb("#0D172B")),  # dark mirror horizon band
        (0.57, hex_rgb("#24426C")),  # fast titanium transition
        (0.66, hex_rgb("#88C8EE")),  # luminous polished mercury
        (0.76, hex_rgb("#E0F8FF")),  # blinding ice-chrome sky reflection
        (0.88, hex_rgb("#FFFFFF")),  # pure mirror-white studio softbox
        (1.00, hex_rgb("#F0FAFF")),  # zenith specular silver
    ]
    col = lerp_stops(chrome_env_stops, u_env)

    # Modulate crevices smoothly with AO so cheekbones/brow arches pop like cast titanium
    col = col * (0.20 + 0.80 * aoc[:, None])

    # Razor-sharp dual studio Blinn-Phong mirror specular peaks (front + back 360-deg coverage)
    L_key = np.array([0.34, 0.56, -0.76]); L_key /= np.linalg.norm(L_key)
    L_back = np.array([-0.32, 0.54, +0.78]); L_back /= np.linalg.norm(L_back)
    V_f = np.array([0.0, 0.0, -1.0])
    H_f = L_key + V_f; H_f /= np.linalg.norm(H_f)
    H_b = L_back - V_f; H_b /= np.linalg.norm(H_b)
    spec = np.maximum(np.clip(nrm @ H_f, 0.0, 1.0) ** 20.0, 0.90 * np.clip(nrm @ H_b, 0.0, 1.0) ** 18.0)
    spec *= np.clip(aoc * 1.25, 0.0, 1.0)
    col = col * (1.0 - 0.94 * spec[:, None]) + np.array([255.0, 255.0, 255.0]) * (0.94 * spec[:, None])

    # Crisp electric Cyberdyne cyan Fresnel rim reflection along grazing temple/jaw silhouettes
    fresnel = (1.0 - np.abs(nz)) ** 2.4 * np.clip(aoc * 1.15, 0.0, 1.0)
    col = col * (1.0 - 0.52 * fresnel[:, None]) + np.array(hex_rgb("#78E4FF"), float) * (0.52 * fresnel[:, None])

    # 1. Deep obsidian eye-orbit shadow rings framing (never clipping!) the blazing proud crimson LEDs
    dL = np.linalg.norm((pts - eye_L) * np.array([0.95, 1.18, 0.80]), axis=1)
    dR = np.linalg.norm((pts - eye_R) * np.array([0.95, 1.18, 0.80]), axis=1)
    d_eye = np.minimum(dL, dR)
    in_socket = np.clip(1.0 - (d_eye - 0.068) / 0.078, 0.0, 1.0) * (pts[:, 2] < eye_L[2] + 0.14)
    col = col * (1.0 - 0.94 * in_socket[:, None]) + np.array([7.0, 11.0, 22.0]) * (0.94 * in_socket[:, None])

    # 2. Carved pitch-obsidian inverted-triangle nasal cavity
    ny_n = (pts[:, 1] + 0.155) / 0.145
    half_w = np.clip(0.080 * (1.0 - 0.72 * ny_n), 0.016, 0.084)
    in_nose = (
        (ny_n >= 0.0)
        & (ny_n <= 1.0)
        & (np.abs(pts[:, 0]) < half_w)
        & (pts[:, 2] < -0.34)
    )
    col[in_nose] = np.array([7.0, 11.0, 22.0])

    # 3. Gleaming mirror-chrome teeth + sharp pitch-obsidian occlusal grin
    teeth = (
        (np.abs(pts[:, 0]) < 0.188)
        & (pts[:, 1] > -0.38)
        & (pts[:, 1] < -0.22)
        & (pts[:, 2] < -0.34)
    )
    col[teeth] = np.clip(col[teeth] * 1.45 + 54.0, 0, 255)
    grin = (
        (np.abs(pts[:, 0]) < 0.178)
        & (np.abs(pts[:, 1] + 0.305) < 0.024)
        & (pts[:, 2] < -0.36)
    )
    col[grin] = np.array([7.0, 11.0, 22.0])
    return np.clip(col, 0, 255)


def make_cavity_splats(eye_L, eye_R):
    """Build 16 crisp small dark-obsidian anatomical detail splats strictly inside the triangular
    nasal cavity (10) and subtle occlusal teeth grin (6) — ZERO splats anywhere near the eye orbits
    so neither glowing red eye EVER clips black at any yaw!"""
    P, N, R = [], [], []
    nz_nose = min(eye_L[2], eye_R[2]) - 0.016
    nasal_coords = [
        (0.000, -0.032, nz_nose + 0.004, 0.034),
        (-0.022, -0.062, nz_nose + 0.002, 0.036),
        (+0.022, -0.062, nz_nose + 0.002, 0.036),
        (0.000, -0.082, nz_nose - 0.002, 0.038),
        (-0.038, -0.105, nz_nose + 0.000, 0.036),
        (+0.038, -0.105, nz_nose + 0.000, 0.036),
        (0.000, -0.115, nz_nose - 0.003, 0.038),
        (-0.048, -0.138, nz_nose + 0.003, 0.035),
        (+0.048, -0.138, nz_nose + 0.003, 0.035),
        (0.000, -0.142, nz_nose - 0.002, 0.038),
    ]
    for x, y, z, r in nasal_coords:
        P.append([x, y, z]); N.append([x * 0.4, (y + 0.08) * 0.3, -0.98]); R.append(r)

    nz_grin = nz_nose + 0.016
    for x in (-0.145, -0.088, -0.030, +0.030, +0.088, +0.145):
        z_curve = nz_grin + 0.28 * (x * x)
        P.append([x, -0.305, z_curve]); N.append([x * 0.7, 0.0, -0.96]); R.append(0.032)

    N_arr = np.array(N, dtype=np.float64)
    N_arr /= np.linalg.norm(N_arr, axis=1, keepdims=True) + 1e-9
    return np.array(P, dtype=np.float64), N_arr, np.array(R, dtype=np.float64)


def make_eye_splats(eye_L, eye_R):
    """Build 36 unmistakable glowing crimson Terminator eye splats (18 per eye), offset cleanly
    outward along -Z (+normal) so NEITHER eye EVER clips black at front or 3/4 yaw!
    STRICTLY assigned to dedicated CGRAM 184..191 (8-step crimson glow ramp for 60 Hz pulse!)."""
    P, N, R, C = [], [], [], []
    for sgn, center in ((-1.0, eye_L), (+1.0, eye_R)):
        # Offset slightly proud (-0.018 in Z) so brow/cheek splats never occlude the LED at 3/4 yaw!
        c = center + np.array([sgn * 0.004, 0.0, -0.018])
        P.append(c + np.array([0.0, 0.0, -0.022]))
        N.append(np.array([sgn * 0.12, 0.0, -0.99]))
        R.append(0.044)
        C.append(191)

        P.append(c + np.array([0.0, 0.0, -0.015]))
        N.append(np.array([sgn * 0.12, 0.0, -0.99]))
        R.append(0.056)
        C.append(190)

        for k in range(6):
            ang = k * math.pi / 3.0
            off = np.array([math.cos(ang) * 0.034, math.sin(ang) * 0.028, -0.008])
            P.append(c + off)
            nv = np.array([math.cos(ang) * 0.30 + sgn * 0.12, math.sin(ang) * 0.30, -0.94])
            N.append(nv / np.linalg.norm(nv))
            R.append(0.046)
            C.append(189 if (k % 2 == 0) else 188)

        for k in range(10):
            ang = k * 2.0 * math.pi / 10.0 + 0.15
            off = np.array([math.cos(ang) * 0.058, math.sin(ang) * 0.046, +0.004])
            P.append(c + off)
            nv = np.array([math.cos(ang) * 0.42 + sgn * 0.12, math.sin(ang) * 0.42, -0.88])
            N.append(nv / np.linalg.norm(nv))
            R.append(0.046)
            C.append(186 if (k % 2 == 0) else 185)

    return np.array(P), np.array(N), np.array(R), np.array(C, dtype=np.int32)


def smooth_normals_laplacian(P: np.ndarray, N: np.ndarray, k: int = 18, iters: int = 3) -> np.ndarray:
    """Iterative Gaussian-weighted Laplacian normal smoothing across the skull surface —
    kills mesh facet jitter so specular chrome glides sleekly across cranium, brow, & jaw!"""
    tree = cKDTree(P)
    dists, nbrs = tree.query(P, k=min(k, len(P)))
    sigma = np.maximum(np.median(dists[:, -1]), 0.05) * 0.65
    w = np.exp(-0.5 * (dists / sigma) ** 2)
    w /= w.sum(axis=1, keepdims=True) + 1e-12
    Ns = N.copy()
    for _ in range(iters):
        Ns = np.einsum("ij,ijk->ik", w, Ns[nbrs])
        Ns /= np.linalg.norm(Ns, axis=1, keepdims=True) + 1e-12
    return Ns


def make_molten_palette(endo_pal: list[int], eye_start_idx: int = 152) -> list[int]:
    """Incandescent Terminator-2 Foundry Molten Fiery-Goo palette (v12.4)!
    Maps every chrome luminance bin cleanly onto a blazing magma ramp (#3C0404 dark glowing slag ->
    #C81404 boiling lava crimson -> #FF6800 blazing molten orange -> #FFD030 liquid gold ->
    #FFFCE0 blinding white-hot molten core), so as the 60 Hz crossfade cools into endo_pal.bin,
    the hottest glowing magma veins harden directly into blinding white-silver chrome speculars!
    Preserves CGRAM 184..191 (eye_start_idx..end) blazing white-hot crimson Terminator eyes!"""
    magma_stops = [
        (0.00, hex_rgb("#3C0404")),  # dark glowing furnace slag (never dead black!)
        (0.16, hex_rgb("#8C0A02")),  # deep boiling lava red
        (0.34, hex_rgb("#C81404")),  # boiling lava crimson
        (0.54, hex_rgb("#FF6800")),  # blazing molten orange
        (0.74, hex_rgb("#FFD030")),  # incandescent liquid gold
        (0.90, hex_rgb("#FFF498")),  # white-hot liquid metal
        (1.00, hex_rgb("#FFFCE0")),  # blinding white-hot molten core!
    ]
    out = []
    for i, c in enumerate(endo_pal):
        if i >= eye_start_idx:  # preserve blazing white-hot/crimson eyes untouched!
            out.append(c)
        else:
            r5, g5, b5 = c & 31, (c >> 5) & 31, (c >> 10) & 31
            # Perceptual luminance of the T2 chrome entry; gently lifted so molten goo burns hot!
            lum = (r5 * 0.28 + g5 * 0.50 + b5 * 0.22) / 31.0
            u = float(np.clip(lum ** 0.82, 0.0, 1.0))
            rgb = lerp_stops(magma_stops, np.array([u]))[0]
            out.append(rgb555(int(round(rgb[0])), int(round(rgb[1])), int(round(rgb[2]))))
    return out


def make_quench_palette(endo_pal160: list[int], molten_pal160: list[int]) -> list[int]:
    """Dual-state 3D Cryo-Laser Quench palette (320 B, CGRAM 32..191) for Act III b20-b21!
    Ultra-clean 2-instruction GSU-2 mapping for any skull splat col in [32..175]:
      k = (col - 32) >> 1  (0..71, 9 groups x 8 luminance stops spanning full lum 0..15!)
      - CGRAM  32..103 (72 colors): High-Contrast T2 Mirror Chrome (ABOVE 3D cut plane!)
      - CGRAM 104..175 (72 colors): Incandescent Fiery Molten Magma (BELOW cut plane: +72!)
      - CGRAM 176..183 ( 8 colors): Blinding Electric-Cyan / Pure-White 3D Plasma Ring!
      - CGRAM 184..191 ( 8 colors): Blazing White-Hot / Crimson Terminator Eyes (untouched!)
    """
    chrome72, molten72 = [], []
    for g in range(9):
        for j in range(8):
            src = g * 16 + int(round(j * 15.0 / 7.0))  # j=0->0 (obsidian), j=7->15 (pure white-hot!)
            chrome72.append(endo_pal160[src])
            molten72.append(molten_pal160[src])
    plasma8 = [
        rgb555(*hex_rgb(h))
        for h in ("#20B8FF", "#40D8FF", "#78F0FF", "#B0FFFF", "#D8FFFF", "#F0FFFF", "#FFFFFF", "#FFFFFF")
    ]
    eyes8 = list(endo_pal160[152:160])
    out = chrome72 + molten72 + plasma8 + eyes8
    assert len(out) == 160
    return out


def eye_glow_palette_8():
    stops = [
        "#480208",  # 184: deep ruby recess
        "#8C0612",  # 185: dark Terminator red
        "#D40C1E",  # 186: saturated crimson
        "#FF1828",  # 187: blazing scarlet
        "#FF4840",  # 188: hot laser red
        "#FF9088",  # 189: glowing coral iris
        "#FFE0DC",  # 190: white-pink flare
        "#FFFFFF",  # 191: pure white-hot LED pupil!
    ]
    return [rgb555(*hex_rgb(h)) for h in stops]


def chrome_spare_8():
    """8 deep ruby-crimson shadow entries for CGRAM 176..183 so even if GsuRelightXform
    touches group 176..191, eyes stay 100% crimson-red (never turning grey!)."""
    return [rgb555(*c) for c in ramp(["#180206", "#38040A", "#680812", "#A00C1C"], 8)]


def quantize_chrome_pal(cols, groups, base, rng_seed=1991):
    """Quantize into `groups` x 16 high-contrast chrome ramps (preserving full dynamic range
    from deep obsidian #0A1020 to blinding pure white #FFFFFF in every ramp!)."""
    idx, pal = ramp_quantize(cols, groups, base, rng_seed=rng_seed)
    return idx, pal


def fit_endo():
    mesh = load_endo_mesh()
    pts, nrm, ao = exterior_samples_and_ao(mesh)
    eye_L, eye_R = find_eye_centers(pts)
    print(f"endo exterior pts={len(pts)} bounds={pts.min(0).round(3)}..{pts.max(0).round(3)}")
    print(f"endo eyes L={eye_L.round(3)} R={eye_R.round(3)}")

    # High FPS sampling density across iconic front skull anatomy (brow, orbits, nose, cheeks, teeth/jaw)
    imp = np.ones(len(pts))
    imp += 0.80 * (pts[:, 2] < -0.22)
    imp += 0.90 * ((pts[:, 1] > -0.42) & (pts[:, 1] < 0.22) & (pts[:, 2] < -0.25))

    eP, eN, eR, eC = make_eye_splats(eye_L, eye_R)
    n_eye = len(eP)  # 36
    cP, cN, cR = make_cavity_splats(eye_L, eye_R)
    n_cav = len(cP)  # 24 dedicated pitch-obsidian nasal triangle / teeth grin / socket corner splats!
    assert eC.min() >= 184 and eC.max() <= 191
    eye_pal8 = eye_glow_palette_8()
    spare_pal8 = chrome_spare_8()

    # ---- 1. endo_1024.bin (964 chrome skull + 24 pitch-obsidian cavities in 32..175 + 36 crimson eyes in 184..191) ----
    n_skull_1024 = 1024 - n_eye - n_cav
    order = farthest_point_order(pts, n_skull_1024, weight=imp)
    P_sk, N_sk, ao_sk = pts[order], nrm[order], ao[order]
    _, owner = cKDTree(P_sk).query(pts, k=1)
    Nc_sk = np.zeros((n_skull_1024, 3))
    cnt = np.bincount(owner, minlength=n_skull_1024).astype(float)
    for ch in range(3):
        Nc_sk[:, ch] = np.bincount(owner, weights=nrm[:, ch], minlength=n_skull_1024)
    Nc_sk[cnt == 0] = N_sk[cnt == 0]
    Nc_sk /= np.linalg.norm(Nc_sk, axis=1, keepdims=True) + 1e-9
    # Light 1-pass Laplacian normal polish ONLY — kills STL facet jitter while keeping T2 mirror chrome RAZOR-SHINY!
    Nc_sk = smooth_normals_laplacian(P_sk, Nc_sk, k=10, iters=1)
    ao_avg = np.bincount(owner, weights=ao, minlength=n_skull_1024) / np.maximum(cnt, 1)
    ao_avg[cnt == 0] = ao_sk[cnt == 0]
    tree_sk = cKDTree(P_sk)
    _, nb_ao = tree_sk.query(P_sk, k=4)
    ao_avg = ao_avg[nb_ao].mean(axis=1)

    C_sk = bake_chrome_skull(P_sk, Nc_sk, ao_avg, eye_L, eye_R)
    C_cav = np.tile(np.array([7.0, 11.0, 22.0]), (n_cav, 1))
    C_all_sk = np.concatenate([C_sk, C_cav], axis=0)

    idx_all_sk, pal_sk = ramp_quantize(C_all_sk, 9, 32, rng_seed=1991)
    assert idx_all_sk.min() >= 32 and idx_all_sk.max() <= 175
    idx_sk = idx_all_sk[:n_skull_1024]
    idx_cav = idx_all_sk[n_skull_1024:]
    sp_sk = knn_spacing(P_sk, k=4)

    midface = (P_sk[:, 2] < -0.28) & (P_sk[:, 1] > -0.40) & (P_sk[:, 1] < 0.16) & (np.abs(P_sk[:, 0]) < 0.28)

    def assemble(scale):
        R_sk = np.clip(sp_sk * scale, 0.038, 0.145)
        R_sk[midface] = np.clip(R_sk[midface] * 0.78, 0.032, 0.072)
        P_out, N_out, R_out, C_out = [], [], [], []
        si = ei = ci = 0
        eye_slots = set(range(16, 16 + n_eye * 14, 14))
        cav_slots = set(range(23, 23 + n_cav * 20, 20))
        for k in range(1024):
            if k in eye_slots and ei < n_eye:
                P_out.append(eP[ei]); N_out.append(eN[ei]); R_out.append(eR[ei]); C_out.append(eC[ei])
                ei += 1
            elif k in cav_slots and ci < n_cav:
                P_out.append(cP[ci]); N_out.append(cN[ci]); R_out.append(cR[ci]); C_out.append(idx_cav[ci])
                ci += 1
            else:
                P_out.append(P_sk[si]); N_out.append(Nc_sk[si]); R_out.append(R_sk[si]); C_out.append(idx_sk[si])
                si += 1
        assert si == n_skull_1024 and ei == n_eye and ci == n_cav
        return pack_splats(np.array(P_out), np.array(R_out), np.array(C_out), np.full(1024, 64), np.array(N_out))

    views = [(0, -8), (28, -8), (64, -6), (128, -8), (192, -6), (228, -8)]
    best_s, best_sc = fit_radius_scale(lambda s: unpack_splats(assemble(s)), pts, views, (1.18, 1.24, 1.32))
    print(f" endo_1024: best radius scale {best_s:.2f} score {best_sc:.4f}")
    raw1024 = assemble(best_s)
    (OUT / "endo_1024.bin").write_bytes(raw1024)
    full_pal1024 = pal_sk + spare_pal8 + eye_pal8
    assert len(full_pal1024) == 160
    (OUT / "endo_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in full_pal1024))
    molten_pal1024 = make_molten_palette(full_pal1024, eye_start_idx=152)
    (OUT / "endo_molten_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in molten_pal1024))
    quench_pal1024 = make_quench_palette(full_pal1024, molten_pal1024)
    (OUT / "endo_quench_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in quench_pal1024))
    old_holo = OUT / "endo_holo_pal.bin"
    if old_holo.exists():
        old_holo.unlink()

    # ---- 2. endo_768.bin (716 T2 chrome skull + 16 cavities in 32..175 + 36 crimson eyes in 184..191,
    #         Hungarian-matched 1-to-1 to bunny_768.bin! Matches full 144-color endo_pal / endo_molten_pal!) ----
    n_skull_768 = 768 - n_eye - n_cav
    o768 = farthest_point_order(pts, n_skull_768, weight=imp)
    P7_sk, N7_sk, ao7_sk = pts[o768], nrm[o768], ao[o768]
    _, own7 = cKDTree(P7_sk).query(pts, k=1)
    Nc7_sk = np.zeros((n_skull_768, 3))
    cnt7 = np.bincount(own7, minlength=n_skull_768).astype(float)
    for ch in range(3):
        Nc7_sk[:, ch] = np.bincount(own7, weights=nrm[:, ch], minlength=n_skull_768)
    Nc7_sk[cnt7 == 0] = N7_sk[cnt7 == 0]
    Nc7_sk /= np.linalg.norm(Nc7_sk, axis=1, keepdims=True) + 1e-9
    Nc7_sk = smooth_normals_laplacian(P7_sk, Nc7_sk, k=10, iters=1)
    ao7_avg = np.bincount(own7, weights=ao, minlength=n_skull_768) / np.maximum(cnt7, 1)
    ao7_avg[cnt7 == 0] = ao7_sk[cnt7 == 0]
    _, nb_ao7 = cKDTree(P7_sk).query(P7_sk, k=4)
    ao7_avg = ao7_avg[nb_ao7].mean(axis=1)
    C7_sk = bake_chrome_skull(P7_sk, Nc7_sk, ao7_avg, eye_L, eye_R)
    C7_all = np.concatenate([C7_sk, C_cav], axis=0)

    # Quantize endo_768 directly onto full 9 x 16 = 144 colors (32..175) matching endo_pal & endo_molten_pal!
    from common import bgr555_rgb
    pal_sk_rgb = np.array([bgr555_rgb(c) for c in pal_sk], dtype=np.float64)
    idx7_all = 32 + np.argmin(((C7_all[:, None, :] - pal_sk_rgb[None, :, :]) ** 2).sum(-1), axis=1)
    assert idx7_all.min() >= 32 and idx7_all.max() <= 175
    idx7_sk, idx7_cav = idx7_all[:n_skull_768], idx7_all[n_skull_768:]
    sp7 = knn_spacing(P7_sk, k=4)
    R7_sk = np.clip(sp7 * best_s, 0.040, 0.155)
    mf7 = (P7_sk[:, 2] < -0.28) & (P7_sk[:, 1] > -0.40) & (P7_sk[:, 1] < 0.16) & (np.abs(P7_sk[:, 0]) < 0.28)
    R7_sk[mf7] = np.clip(R7_sk[mf7] * 0.78, 0.034, 0.078)

    P7 = np.concatenate([P7_sk, cP, eP], axis=0)
    N7 = np.concatenate([Nc7_sk, cN, eN], axis=0)
    R7 = np.concatenate([R7_sk, cR, eR], axis=0)
    C7 = np.concatenate([idx7_sk, idx7_cav, eC], axis=0)

    b = unpack_splats((OUT / "bunny_768.bin").read_bytes())
    bp = np.stack([b["x"], b["y"], b["z"]], 1) / 16384.0
    cost = ((bp[:, None, :] - P7[None, :, :]) ** 2).sum(-1)
    ri, ci = linear_sum_assignment(cost)
    perm = ci[np.argsort(ri)]
    print("bunny -> endo morph mean pair distance:", float(np.sqrt(cost[ri, ci]).mean()))

    raw768 = pack_splats(P7[perm], R7[perm], C7[perm], np.full(768, 64), N7[perm], bg1_range=(32, 191))
    (OUT / "endo_768.bin").write_bytes(raw768)
    # v12.7: Both bunny_768 (32..175) and endo_768 (32..175 + eyes 184..191) use full 144-color ramps!
    # Keep morph_bunny_endo_pal.bin (= endo_pal) and morph_bunny_molten_pal.bin (= endo_molten_pal)
    # so b19 RGB555-crossfades bunny_pal -> endo_molten_pal cleanly across all 144 colors + crimson eyes!
    (OUT / "morph_bunny_endo_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in full_pal1024))
    (OUT / "morph_bunny_molten_pal.bin").write_bytes(b"".join(int(c).to_bytes(2, "little") for c in molten_pal1024))
    old_alias = OUT / "morph_endo_pal.bin"
    if old_alias.exists():
        old_alias.unlink()

    ap = OUT / "anchors.json"
    anc = json.loads(ap.read_text()) if ap.exists() else {}
    el_q = [int(round(v * 16384)) for v in eye_L]
    er_q = [int(round(v * 16384)) for v in eye_R]
    anc["endo_eye_l"] = el_q
    anc["endo_eye_r"] = er_q
    anc["endo_1024"] = {
        "endo_eye_l": el_q,
        "endo_eye_r": er_q,
        "eye_cgram_range": [184, 191],
        "bound_radius": 0.88,
        "source": "Thingiverse #4937072 (CC-BY 4.0) via archive.org",
    }
    ap.write_text(json.dumps(anc, indent=1))

    s1024 = unpack_splats(raw1024)
    s768 = unpack_splats(raw768)
    p1024 = full_palette(full_pal1024, "#06070F")
    braw = (OUT / "bunny_pal.bin").read_bytes()
    bpal160 = [int.from_bytes(braw[i:i + 2], "little") for i in range(0, 320, 2)]

    tiles, labels = [], []
    for y, p, pre, lbl in [
        (0, -6, 1024, "1024 FRONT yaw0"),
        (24, -8, 1024, "1024 3/4-R yaw24"),
        (232, -8, 1024, "1024 3/4-L yaw232"),
        (64, -4, 1024, "1024 SIDE yaw64"),
        (128, -8, 1024, "1024 BACK yaw128"),
        (0, -6, 640, "640-PREFIX FRONT"),
    ]:
        rm = (1024 / pre) ** 0.5 if pre < 1024 else 1.0
        fb = render(s1024, y, p, prefix=pre, rad_mul=rm)
        tiles.append(to_rgb(fb, p1024))
        labels.append(lbl)

    for t in (0.0, 0.25, 0.50, 0.75, 1.0):
        m = {k: v.copy() for k, v in b.items()}
        for k in ("x", "y", "z", "r"):
            m[k] = np.round(b[k] * (1 - t) + s768[k] * t).astype(np.int32)
        m["c"] = np.where(np.arange(768) / 768.0 < t, s768["c"], b["c"])
        # Smooth RGB555 crossfade bunny_pal -> molten_pal1024 (matching b19!)
        mpal = []
        for idx_c, (ca, cb) in enumerate(zip(bpal160, molten_pal1024)):
            if idx_c >= 152:
                mpal.append(cb)
            else:
                ra, ga, ba = bgr555_rgb(ca)
                rb, gb, bb = bgr555_rgb(cb)
                mpal.append(rgb555(int(round(ra * (1 - t) + rb * t)),
                                   int(round(ga * (1 - t) + gb * t)),
                                   int(round(ba * (1 - t) + bb * t))))
        fb = render(m, int(round(32 * (1 - t))), -8)
        tiles.append(to_rgb(fb, full_palette(mpal, "#06070F")))
        labels.append(f"MORPH t={t:.2f}")

    keep = s1024["y"] > -1200
    ss = {k: v[keep] for k, v in s1024.items()}
    fb_sl = render(ss, 16, -4)
    rgb_sl = to_rgb(fb_sl, p1024).copy()
    rgb_sl[68] = (255, 32, 56); rgb_sl[69] = (255, 255, 255); rgb_sl[70] = (255, 32, 56)
    tiles.append(rgb_sl)
    labels.append("1024 MRI SLICE")

    save_sheet(tiles, 6, RENDERS / "endo_splat_preview.png", scale=2, labels=labels)
    print("Saved", RENDERS / "endo_splat_preview.png")

    from preview import _dec4bpp, _pal_rgb
    scr = np.full((192, 256, 3), (6, 7, 15), dtype=np.uint8)
    btiles = _dec4bpp((OUT / "bg2_blueprint.bin").read_bytes())
    bmap = np.frombuffer((OUT / "bg2_blueprint_map.bin").read_bytes(), dtype="<u2")
    bpal_lit = _pal_rgb("bg2_blueprint_pal.bin")
    for r in range(24):
        for c in range(32):
            tid = int(bmap[(r + 2) * 32 + c] & 0x3FF) - 160
            if 0 <= tid < len(btiles):
                t = btiles[tid]
                for ly in range(8):
                    m = t[ly] > 0
                    scr[r * 8 + ly, c * 8:c * 8 + 8][m] = bpal_lit[t[ly, m]]
    fb_hero = render(s1024, 18, -6)
    rgb_hero = to_rgb(fb_hero, p1024)
    mh = fb_hero > 0
    scr[32:160, 48:208][mh] = rgb_hero[mh]
    save_sheet([scr], 1, RENDERS / "endo_snes_256x192.png", scale=3,
               labels=["T-800 ENDOSKULL 1024 (CGRAM 184..191 CRIMSON EYES) ON ACT III BLUEPRINT"])
    print("Saved", RENDERS / "endo_snes_256x192.png")


if __name__ == "__main__":
    fit_endo()
