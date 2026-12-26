"""Stacked 3DGS 'OH / SHIT' sculpture -> ohshit_768.bin (9,216 B) + ohshit_pal.bin (320 B).

Designed for WRONG DECADE v8 Act IV-B (b26 slam -> S-wave/expand/acid crossfade ->
b27 vortex morph straight into Acid T-800 endo_768.bin):
  - Stacked bold sculpted chrome letters: 'OH' (top row) + 'SHIT' (bottom row)
  - 128 splats per letter x 6 letters = 768 splats exact (same density as 1993/2026)
  - Block-wise hierarchical Hungarian matching against endo_768.bin across prefix cuts
    [0..303], [304..575], [576..767] so:
      * 304-prefix, 576-prefix (b26 slam), AND full 768 ALL have 100% balanced coverage
        of every letter in 'OH / SHIT' (zero patchy strokes at 576-prefix!)
      * Record i morphs smoothly 1-to-1 into endo_768.bin record i on b27!
  - Blazing chrome-white + crisp steel-blue 3D horizon/bevel palette (ohshit_pal.bin,
    CGRAM 32..191) engineered to pop monumentally on pitch black at b26 r0..7 and
    crossfade cleanly into cycling kaleido_pal.bin via SHADER_EN=4 at b26 r8..15.
"""
from __future__ import annotations

import json
import math

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from common import (
    OUT,
    RENDERS,
    farthest_point_order,
    full_palette,
    hex_rgb,
    knn_spacing,
    lerp_stops,
    pack_pal,
    pack_splats,
    render,
    rgb555,
    save_sheet,
    to_rgb,
    unpack_splats,
)
from gen_mesh import ramp_quantize

# Crisp bold sculpted sans-serif letterforms with generous counters & clean stems
# so 576-prefix Gaussian splats stay 100% razor-readable with black air around every letter!
GLYPHS = {
    "O": [
        "..#####..",
        ".#######.",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        ".#######.",
        "..#####..",
    ],
    "H": [
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "#########",
        "#########",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
        "##.....##",
    ],
    "S": [
        ".#######.",
        "#########",
        "##.....##",
        "##.......",
        "##.......",
        ".#######.",
        "..#######",
        ".......##",
        ".......##",
        "##.....##",
        "#########",
        ".#######.",
    ],
    "I": [
        "####",
        "####",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        "####",
        "####",
    ],
    "T": [
        "#########",
        "#########",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
        "...###...",
    ],
}

SUB = 8       # sub-pixels per glyph cell for smooth EDT bevels
SHEAR = 0.05  # subtle heroic forward lean without crowding adjacent letters


def sample_letter(ch: str, cx_world: float, cy_world: float, cell_w: float, cell_h: float,
                  n_splats: int = 128, half_thick: float = 0.095):
    """Sample a single sculpted 3D beveled chrome letter -> (P, N, R, C_rgb) in FPS order."""
    rows = GLYPHS[ch]
    gh, gw = len(rows), len(rows[0])
    m = np.zeros((gh * SUB, gw * SUB), dtype=bool)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v == "#":
                m[r * SUB:(r + 1) * SUB, c * SUB:(c + 1) * SUB] = True

    H, W = m.shape
    px_x = cell_w / SUB
    px_y = cell_h / SUB

    d = distance_transform_edt(m)
    bev = 0.95 * SUB  # beveled rim (~1 cell) transitioning into curved pillow front face
    ds = gaussian_filter(d, 1.4)
    gy, gx = np.gradient(ds)

    ys, xs = np.nonzero(m)
    dd = d[ys, xs]
    s = np.clip(1.0 - dd / bev, 0.0, 1.0)  # 1 at outer silhouette edge -> 0 inside flat face
    ox = -gx[ys, xs]
    oy = gy[ys, xs]  # raster y down -> world y up
    on = np.sqrt(ox * ox + oy * oy) + 1e-9
    ox, oy = ox / on, oy / on

    lx = (xs + 0.5 - W / 2.0) * px_x
    ly = (H / 2.0 - (ys + 0.5)) * px_y

    # Front pillow-beveled surface points
    wx_f = cx_world + lx + SHEAR * ly
    wy_f = cy_world + ly
    # Curved pillow dome + recessed bevel edge for authentic 3D depth
    dome = 0.025 * (1.0 - np.clip(ly / (H * 0.5 * px_y), -1.0, 1.0) ** 2)
    wz_f = -(half_thick + dome) + 0.060 * (s ** 1.35)

    # Normal: barrel curvature along vertical letter height -> classic razor Amiga chrome horizon
    # + outward bevel tilt at stroke edges so every edge catches specular rim light!
    curv_y = 0.55 * (ly / (H * 0.5 * px_y))
    n_f = np.stack([ox * s * 0.72, oy * s * 0.72 + curv_y, np.full_like(s, -1.0)], axis=1)
    n_f /= np.linalg.norm(n_f, axis=1, keepdims=True) + 1e-9

    # Also generate subtle extruded 3D side-wall rim points behind the silhouette edge
    # so tilts/vortex twists reveal chunky metallic thickness (approx 12% of samples)
    edge_mask = (dd >= 0.5) & (dd <= 2.2)
    ey, ex = ys[edge_mask], xs[edge_mask]
    eox, eoy = ox[edge_mask], oy[edge_mask]
    elx = (ex + 0.5 - W / 2.0) * px_x
    ely = (H / 2.0 - (ey + 0.5)) * px_y
    side_pts, side_nrm, side_edge = [], [], []
    for z_side in (-0.01, +0.065):
        swx = cx_world + elx + SHEAR * ely
        swy = cy_world + ely
        swz = np.full_like(swx, z_side)
        sn = np.stack([eox * 0.92, eoy * 0.92, np.full_like(eox, -0.35 if z_side < 0 else 0.15)], axis=1)
        sn /= np.linalg.norm(sn, axis=1, keepdims=True) + 1e-9
        side_pts.append(np.stack([swx, swy, swz], axis=1))
        side_nrm.append(sn)
        side_edge.append(np.full(len(swx), 1.0))

    pts_front = np.stack([wx_f, wy_f, wz_f], axis=1)
    # Allocate 112 front-face splats + 16 extruded 3D side-wall splats = 128 per letter!
    n_front = n_splats - 16
    n_side = 16

    w_f = 1.0 + 0.65 * s
    start_f = int(np.argmin(lx ** 2 + ly ** 2))
    ord_f = farthest_point_order(pts_front, n_front, weight=w_f, start=start_f)
    Pf, Nf, sf = pts_front[ord_f], n_f[ord_f], s[ord_f]

    pts_s = np.concatenate(side_pts, axis=0)
    nrm_s = np.concatenate(side_nrm, axis=0)
    ord_s = farthest_point_order(pts_s, n_side)
    Ps, Ns = pts_s[ord_s], nrm_s[ord_s]

    # Put front-face splats FIRST in FPS order, interleaving side-wall splats sparsely after index 64
    # so 304-prefix and 576-prefix prioritize crystal-clear front-face legibility!
    P_all, N_all, is_side = [], [], []
    fi = si = 0
    for k in range(n_splats):
        if k >= 68 and (k - 68) % 4 == 0 and si < n_side:
            P_all.append(Ps[si]); N_all.append(Ns[si]); is_side.append(1.0)
            si += 1
        elif fi < n_front:
            P_all.append(Pf[fi]); N_all.append(Nf[fi]); is_side.append(0.0)
            fi += 1
        else:
            P_all.append(Ps[si]); N_all.append(Ns[si]); is_side.append(1.0)
            si += 1
    assert fi == n_front and si == n_side
    P = np.array(P_all)
    N = np.array(N_all)
    side_flag = np.array(is_side)

    sp = knn_spacing(P, k=4)
    # Solid razor-clean strokes at 576-prefix (rad_scale=1.0x) with open counters & clean letter air!
    R = np.clip(sp * 1.24, 0.034, 0.060)
    R = np.where(side_flag > 0.5, R * 0.88, R)
    return P, N, R, side_flag, ly.max() - ly.min()


def bake_blazing_chrome(P: np.ndarray, N: np.ndarray, side_flag: np.ndarray, row_id: np.ndarray):
    """Blazing monumental chrome-white with crisp metallic 3D horizon & icy-steel bevels.
    Designed to SLAM off pure #000000 black with maximum readability + unmistakable 3D sheen,
    and crossfade gorgeously into cycling kaleido_pal.bin via SHADER_EN=4!"""
    nx, ny, nz = N[:, 0], N[:, 1], N[:, 2]
    # Chrome elevation curve with subtle wave across X for studio chrome sheen
    e = ny + 0.14 * np.sin(P[:, 0] * 3.0 + nx * 1.8)

    # High-key blazing chrome-white stops (much brighter overall than T-800 so text slams!)
    # Sharp steel-sapphire horizon dip right around e=-0.06 gives instant sculpted 3D metal look,
    # flanked immediately by blinding #FFFFFF sky & bright icy-silver lower reflection!
    chrome_stops = [
        (-1.00, hex_rgb("#4864A0")),  # deep cool steel underside
        (-0.58, hex_rgb("#90BCE8")),  # crisp silver-cyan lower curve
        (-0.30, hex_rgb("#E8F6FF")),  # bright icy-white lower chrome catchlight!
        (-0.14, hex_rgb("#5A78B4")),  # steel-blue horizon drop
        (-0.04, hex_rgb("#2C4074")),  # crisp dark steel horizon line (sculpted 3D read!)
        (+0.06, hex_rgb("#7C9CD0")),  # sharp metallic horizon rise
        (+0.16, hex_rgb("#F2F9FF")),  # blazing ice-white flash
        (+0.32, hex_rgb("#FFFFFF")),  # PURE BLINDING WHITE SPECULAR CROWN!
        (+0.62, hex_rgb("#D8EAFF")),  # luminous sky chrome
        (+0.85, hex_rgb("#FFFFFF")),  # top bevel highlight
        (+1.00, hex_rgb("#FFFFFF")),
    ]
    col = lerp_stops(chrome_stops, np.clip(e, -1.0, 1.0))

    # Dual specular studio glints (front-right + front-left)
    L1 = np.array([0.30, 0.45, -0.84]); L1 /= np.linalg.norm(L1)
    L2 = np.array([-0.38, 0.32, -0.87]); L2 /= np.linalg.norm(L2)
    sp = np.maximum(np.clip(N @ L1, 0, 1) ** 10.0, 0.8 * np.clip(N @ L2, 0, 1) ** 10.0)
    col = col * (1.0 - 0.75 * sp[:, None]) + np.array([255.0, 255.0, 255.0]) * (0.75 * sp[:, None])

    # Subtle icy-cyan Fresnel rim along letter edges
    fres = (1.0 - np.abs(nz)) ** 1.8
    col = col * (1.0 - 0.25 * fres[:, None]) + np.array(hex_rgb("#B8F0FF"), float) * (0.25 * fres[:, None])

    # Extruded side walls get deeper cool titanium-steel tone so 3D extrusion pops during turns/waves!
    side_col = lerp_stops([
        (-1.0, hex_rgb("#1E2C54")),
        (0.0,  hex_rgb("#48649C")),
        (+1.0, hex_rgb("#90B8E8")),
    ], np.clip(ny, -1.0, 1.0))
    col = np.where(side_flag[:, None] > 0.5, side_col, col)

    # Give 'SHIT' bottom line a tiny subtle warm-diamond brilliance boost so both lines punch equally
    col = np.where((row_id[:, None] == 1) & (side_flag[:, None] < 0.5),
                   np.clip(col * 1.03 + 6.0, 0, 255), col)
    return np.clip(col, 0, 255)


def build_ohshit():
    # World geometry tuned for CAM_DIST = 17800 (1.0 world = ~58.75 px on 160x128 BG1):
    #   Target footprint: ~136 x 96 px -> x in [-1.08, +1.08], y in [-0.74, +0.76]
    #   Generous vertical gap (~12 px black air) between 'OH' and 'SHIT' and clean inter-letter gaps!
    top_chars = ["O", "H"]
    bot_chars = ["S", "H", "I", "T"]

    cell_w_top, cell_h_top = 0.055, 0.047
    gap_top = 0.22
    top_widths = [len(GLYPHS[c][0]) * cell_w_top for c in top_chars]
    tot_top = sum(top_widths) + gap_top * (len(top_chars) - 1)
    x_cur = -tot_top / 2.0
    letter_specs = []
    for ch, w in zip(top_chars, top_widths):
        letter_specs.append((ch, x_cur + w / 2.0, +0.46, cell_w_top, cell_h_top, 0))
        x_cur += w + gap_top

    cell_w_bot, cell_h_bot = 0.052, 0.048
    gap_bot = 0.16
    bot_widths = [len(GLYPHS[c][0]) * cell_w_bot for c in bot_chars]
    tot_bot = sum(bot_widths) + gap_bot * (len(bot_chars) - 1)
    x_cur = -tot_bot / 2.0
    for ch, w in zip(bot_chars, bot_widths):
        letter_specs.append((ch, x_cur + w / 2.0, -0.44, cell_w_bot, cell_h_bot, 1))
        x_cur += w + gap_bot

    per_letter = []
    for ch, cx, cy, cw, chh, rid in letter_specs:
        P, N, R, sf, _ = sample_letter(ch, cx, cy, cw, chh, n_splats=128)
        per_letter.append((P, N, R, sf, np.full(128, rid, dtype=np.int32)))

    # Round-robin interleave all 6 letters so every prefix (304, 576, 768) has exact balanced coverage!
    P_fps, N_fps, R_fps, sf_fps, rid_fps = [], [], [], [], []
    for i in range(128):
        for P, N, R, sf, rid in per_letter:
            P_fps.append(P[i]); N_fps.append(N[i]); R_fps.append(R[i])
            sf_fps.append(sf[i]); rid_fps.append(rid[i])
    P_fps = np.array(P_fps)
    N_fps = np.array(N_fps)
    R_fps = np.array(R_fps)
    sf_fps = np.array(sf_fps)
    rid_fps = np.array(rid_fps)
    assert len(P_fps) == 768

    cols_rgb = bake_blazing_chrome(P_fps, N_fps, sf_fps, rid_fps)
    # Quantize into 10 x 16 = 160 chrome-white/steel RAMP colors in CGRAM 32..191!
    c_idx, pal160 = ramp_quantize(cols_rgb, 10, 32, rng_seed=2026)
    assert c_idx.min() >= 32 and c_idx.max() <= 191 and len(pal160) == 160

    # Block-wise hierarchical 1-to-1 Hungarian match against endo_768.bin!
    # Preserves 100% uniform per-letter FPS coverage at 304-prefix, 576-prefix, AND 768-full
    # while minimizing morph travel distance from ohshit_768[i] -> endo_768[i]!
    endo_raw = (OUT / "endo_768.bin").read_bytes()
    endo = unpack_splats(endo_raw)
    ep = np.stack([endo["x"], endo["y"], endo["z"]], axis=1) / 16384.0

    perm = np.empty(768, dtype=np.int64)
    block_dists = []
    for lo, hi in ((0, 304), (304, 576), (576, 768)):
        e_blk = ep[lo:hi]
        o_blk = P_fps[lo:hi]
        cost = ((e_blk[:, None, :] - o_blk[None, :, :]) ** 2).sum(-1)
        ri, ci = linear_sum_assignment(cost)
        # row ri = endo index (relative to lo), col ci = ohshit_fps index (relative to lo)
        order = ci[np.argsort(ri)]
        perm[lo:hi] = lo + order
        block_dists.append(float(np.sqrt(cost[ri, ci]).mean()))

    assert len(set(perm.tolist())) == 768
    P_out = P_fps[perm]
    N_out = N_fps[perm]
    R_out = R_fps[perm]
    C_out = c_idx[perm]

    raw = pack_splats(P_out, R_out, C_out, np.full(768, 64), N_out, bg1_range=(32, 191))
    assert len(raw) == 768 * 12
    (OUT / "ohshit_768.bin").write_bytes(raw)
    pal_bytes = pack_pal(pal160)
    assert len(pal_bytes) == 320
    (OUT / "ohshit_pal.bin").write_bytes(pal_bytes)

    print(f"ohshit_768.bin: {len(raw)} B, extents {P_out.min(0).round(3)} .. {P_out.max(0).round(3)}")
    print(f"ohshit -> endo_768 block morph mean dists (0..304, 304..576, 576..768): {[round(d, 3) for d in block_dists]}")

    # Record metadata in anchors.json
    ap = OUT / "anchors.json"
    anc = json.loads(ap.read_text()) if ap.exists() else {}
    anc["ohshit_768"] = {
        "splats": 768,
        "splats_per_letter": 128,
        "recommended_prefix": 576,
        "slam_cam_dist": 17800,
        "expand_cam_dist": 11200,
        "matched_target": "endo_768.bin",
        "matched_blocks": [[0, 304], [304, 576], [576, 768]],
    }
    ap.write_text(json.dumps(anc, indent=1))

    # ---- Mandatory Software Mode-3 Bayer Visual QC Preview ----
    s = unpack_splats(raw)
    p_chrome = full_palette(pal160, "#000000")
    kpal_raw = (OUT / "kaleido_pal.bin").read_bytes()
    kpal = [int.from_bytes(kpal_raw[i:i + 2], "little") for i in range(0, 320, 2)]

    # Simulate 50% and 100% SHADER_EN=4 RGB555 crossfade into kaleido_pal
    def xfade_pal(a, b, step):
        out = []
        for ca, cb in zip(a, b):
            if step == 0:
                out.append(ca)
            elif step == 4:
                out.append(cb)
            else:
                mid = ((ca & 0x7BDE) >> 1) + ((cb & 0x7BDE) >> 1)
                if step == 2:
                    out.append(mid)
                elif step == 1:
                    out.append(((ca & 0x7BDE) >> 1) + ((mid & 0x7BDE) >> 1))
                else:
                    out.append(((cb & 0x7BDE) >> 1) + ((mid & 0x7BDE) >> 1))
        return full_palette(out, "#000000")

    p_acid50 = xfade_pal(pal160, kpal, 2)
    p_acid100 = xfade_pal(pal160, kpal, 4)

    tiles, labels = [], []
    # 1. b26 r0..7 Slam: 576-prefix @ CAM_DIST=17800 (pure chrome on black, exact 1.0x radii!)
    fb576 = render(s, 0, 0, cam_dist=17800, prefix=576, rad_mul=1.0, max_r=6)
    tiles.append(to_rgb(fb576, p_chrome)); labels.append("b26 SLAM 576-PRE d=17800")

    # 2. Full 768 @ CAM_DIST=17800
    fb768 = render(s, 0, 0, cam_dist=17800, prefix=768, rad_mul=1.0, max_r=6)
    tiles.append(to_rgb(fb768, p_chrome)); labels.append("FULL 768 d=17800")

    # 3. 3/4 Hero Tilt (verifying 3D sculpted depth!)
    fb_tilt = render(s, 18, -10, cam_dist=17800, prefix=576, rad_mul=1.0, max_r=6)
    tiles.append(to_rgb(fb_tilt, p_chrome)); labels.append("3D TILT yaw18 pitch-10")

    # 4. b26 r10..15 S-Wave + Expand (d=13200) + 50% Acid Crossfade!
    fb_exp = render(s, 0, 0, cam_dist=13200, prefix=576, rad_mul=1.12, max_r=6)
    rgb_exp = to_rgb(fb_exp, p_acid50).copy()
    # Apply 60 Hz BG1_FX_MODE=4 S-wave horizontal scanline ripple preview!
    waved = np.zeros_like(rgb_exp)
    for y in range(rgb_exp.shape[0]):
        dx = int(round(10.0 * math.sin(y * 0.14)))
        waved[y] = np.roll(rgb_exp[y], dx, axis=0)
    tiles.append(waved); labels.append("b26.12 S-WAVE+ACID50 d=13200")

    # 5-8. b27 Vortex Morph: ohshit_768 -> endo_768 (304-prefix, smooth oil-slick acid!)
    for t, swirl, lbl in [
        (0.00, 0.35, "b27 MORPH t=0.00 SWIRL"),
        (0.35, 0.90, "b27 MORPH t=0.35 VORTEX"),
        (0.70, 0.55, "b27 MORPH t=0.70 -> T800"),
        (1.00, 0.00, "b27 MORPH t=1.00 ACID T800"),
    ]:
        m = {k: v[:304].copy() for k, v in s.items()}
        for k in ("x", "y", "z", "r"):
            m[k] = np.round(s[k][:304] * (1.0 - t) + endo[k][:304] * t).astype(np.int32)
        if swirl > 0:
            xf = m["x"] / 16384.0
            yf = m["y"] / 16384.0
            rxy = np.abs(xf) + np.abs(yf)
            ang = rxy * swirl
            ca, sa = np.cos(ang), np.sin(ang)
            m["x"] = np.round((xf * ca - yf * sa) * 16384.0).astype(np.int32)
            m["y"] = np.round((xf * sa + yf * ca) * 16384.0).astype(np.int32)
        # Smooth oil-slick topographic color (matching GsuVfxLsdMorph!)
        oil = 32 + ((((np.abs(m["x"]) + np.abs(m["y"]) + np.abs(m["z"])) >> 7) + (m["y"] >> 8) + int(t * 48)) & 127)
        m["c"] = oil.astype(np.int32)
        fb_m = render(m, int(round(t * 16)), -6, cam_dist=17800, prefix=304, rad_mul=1.25, max_r=6)
        tiles.append(to_rgb(fb_m, p_acid100)); labels.append(lbl)

    save_sheet(tiles, 4, RENDERS / "ohshit_splat_preview.png", scale=2, labels=labels)
    print("Saved", RENDERS / "ohshit_splat_preview.png")


if __name__ == "__main__":
    build_ohshit()
