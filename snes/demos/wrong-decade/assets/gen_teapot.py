"""Utah Teapot (Newell 1975) -> teapot_1024.bin (v12.6: 144-color Smooth Raytraced Chrome/Copper + 3D Crevice AO).

Newell's 10 input Bezier patches (freeglut fg_teapot_data.h, freely redistributed), expanded by
symmetry to 32 patches, sampled area-uniformly with analytic normals (Su x Sv), farthest-point
ordered to 1024 splats (prefix-safe for fission), shaded across 9 x 16 = 144 monotonic smooth
metallic CGRAM ramps (32..175, CGRAM 190 = $7FFF) with TRUE 3D geometric crevice ambient occlusion
at spout-body, handle-body, lid-overhang, and base junctions!
"""
from __future__ import annotations

import json
import re

import numpy as np
from scipy.spatial import cKDTree

from common import (
    OUT,
    RAW,
    farthest_point_order,
    hex_rgb,
    knn_spacing,
    lerp_stops,
    pack_splats,
    rgb555,
    unpack_splats,
)


def load_newell():
    src = (RAW / "fg_teapot_data.h").read_text()
    pblock = re.search(r"patchdata_teapot\[[^\]]*\]\[16\]\s*=\s*\{(.*?)\};", src, re.S).group(1)
    patches = [list(map(int, re.findall(r"-?\d+", row))) for row in re.findall(r"\{([^{}]*)\}", pblock)]
    cblock = re.search(r"cpdata_teapot\[\]\[3\]\s*=\s*\{(.*?)\};", src, re.S).group(1)
    cps = [list(map(float, re.findall(r"-?\d+\.\d+", row))) for row in re.findall(r"\{([^{}]*)\}", cblock)]
    return patches, np.array(cps)


def bern(t):
    t = np.asarray(t)
    s = 1 - t
    return np.stack([s ** 3, 3 * t * s * s, 3 * t * t * s, t ** 3], -1)


def dbern(t):
    t = np.asarray(t)
    s = 1 - t
    return np.stack([-3 * s * s, 3 * s * s - 6 * t * s, 6 * t * s - 3 * t * t, 3 * t * t], -1)


def eval_patch(P, u, v):
    """P (4,4,3) [row i (v) , col j (u)]. returns pos, Su, Sv."""
    Bu, Bv, dBu, dBv = bern(u), bern(v), dbern(u), dbern(v)
    pos = np.einsum("ni,nj,ijk->nk", Bv, Bu, P)
    su = np.einsum("ni,nj,ijk->nk", Bv, dBu, P)
    sv = np.einsum("ni,nj,ijk->nk", dBv, Bu, P)
    return pos, su, sv


def build_patches():
    patches, cps = load_newell()
    out = []   # (P(4,4,3), kind, mirror_parity)
    for pi, idx in enumerate(patches):
        P = cps[np.array(idx)].reshape(4, 4, 3)
        if pi in (6, 7, 8, 9):      # handle, spout: mirror y only
            mirrors = [(1, 1), (1, -1)]
            kind = "handle" if pi in (6, 7) else "spout"
        else:
            mirrors = [(1, 1), (-1, 1), (1, -1), (-1, -1)]
            kind = {0: "rim", 1: "body", 2: "body", 3: "lid", 4: "lid", 5: "bottom"}[pi]
        for sx, sy in mirrors:
            Q = P.copy()
            Q[..., 0] *= sx
            Q[..., 1] *= sy
            out.append((Q, kind, sx * sy, pi))
    return out


def sample_teapot(n_total=90000, seed=7):
    rng = np.random.default_rng(seed)
    patches = build_patches()
    # area estimate per patch
    g = (np.arange(48) + 0.5) / 48
    U, V = np.meshgrid(g, g)
    U, V = U.ravel(), V.ravel()
    areas = []
    for P, *_ in patches:
        _, su, sv = eval_patch(P, U, V)
        areas.append(np.linalg.norm(np.cross(su, sv), axis=1).mean())
    areas = np.array(areas)
    counts = np.maximum(50, np.round(n_total * areas / areas.sum()).astype(int))
    pos_all, nrm_all, alb_all, kind_all = [], [], [], []
    for (P, kind, parity, pi), cnt in zip(patches, counts):
        # rejection sampling by jacobian -> area-uniform
        uu = rng.random(cnt * 4)
        vv = rng.random(cnt * 4)
        _, su, sv = eval_patch(P, uu, vv)
        jac = np.linalg.norm(np.cross(su, sv), axis=1)
        keep = rng.random(len(jac)) * (jac.max() + 1e-9) < jac
        uu, vv = uu[keep][:cnt], vv[keep][:cnt]
        pos, su, sv = eval_patch(P, uu, vv)
        nrm = np.cross(su, sv)
        ln = np.linalg.norm(nrm, axis=1)
        bad = ln < 1e-6
        nrm = nrm / np.maximum(ln, 1e-9)[:, None]
        # orientation: outward relative to an interior reference
        if kind in ("handle", "spout"):
            a0, _, _ = eval_patch(P, np.zeros_like(vv), vv)
            a1, _, _ = eval_patch(P, np.ones_like(vv), vv)
            ref = 0.5 * (a0 + a1)
        else:
            ref = np.tile(np.array([0.0, 0.0, 1.2]), (len(pos), 1))
            if kind == "lid":
                ref = np.tile(np.array([0.0, 0.0, 1.6]), (len(pos), 1))
        sgn = np.sign(np.sum(nrm * (pos - ref), axis=1))
        # per-patch majority vote keeps each smooth patch consistently oriented
        maj = 1.0 if np.sum(sgn) >= 0 else -1.0
        nrm *= maj
        nrm[bad] = np.array([0, 0, 1.0]) if kind == "lid" else np.array([0, 0, -1.0])
        alb = np.zeros(len(pos), dtype=np.int32)
        if kind == "lid":
            alb[pos[:, 2] > 2.78] = 1        # copper knob
        pos_all.append(pos)
        nrm_all.append(nrm)
        alb_all.append(alb)
        kind_all += [kind] * len(pos)
    return (np.concatenate(pos_all), np.concatenate(nrm_all), np.concatenate(alb_all),
            np.array(kind_all))


def newell_to_world(p):
    # Newell: z up, spout +x  ->  world: +Y up, spout +X, (x, z, -y) is a proper rotation
    return np.stack([p[:, 0], p[:, 2], -p[:, 1]], axis=1)


def compute_teapot_ao(P: np.ndarray, N: np.ndarray, K: np.ndarray, A: np.ndarray,
                      dense_pos: np.ndarray) -> np.ndarray:
    """True 3D geometric hemisphere ambient occlusion on Newell's Bezier teapot!
    Darkens cleanly where the spout meets the body, where the handle attaches top & bottom,
    under the lid-rim overhang, around the knob neck, and under the base!"""
    rng = np.random.default_rng(1975)
    sub_idx = rng.choice(len(dense_pos), size=min(18000, len(dense_pos)), replace=False)
    Q = dense_pos[sub_idx]
    tree_q = cKDTree(Q)
    r_ao = 0.28
    ao = np.ones(len(P), dtype=np.float64)
    for i in range(len(P)):
        idxs = tree_q.query_ball_point(P[i], r_ao)
        if len(idxs) <= 4:
            continue
        d = Q[idxs] - P[i]
        dist = np.linalg.norm(d, axis=1)
        m = dist > 0.032
        if not np.any(m):
            continue
        d = d[m]
        dist = dist[m]
        cos_el = (d @ N[i]) / dist
        occ = np.clip(cos_el - 0.08, 0.0, 1.0) * ((1.0 - dist / r_ao) ** 1.55)
        # Scale empirically to [0, 0.85] occlusion range
        ao[i] = 1.0 - np.clip(occ.sum() / 22.0, 0.0, 0.82)

    # Smooth AO within same geometric part (kills Monte Carlo noise while preserving crisp seams!)
    tree_p = cKDTree(P)
    _, nbrs = tree_p.query(P, k=6)
    ao_s = ao.copy()
    for i in range(len(P)):
        same = K[nbrs[i]] == K[i]
        ao_s[i] = ao[nbrs[i][same]].mean() if np.any(same) else ao[i]

    # Subtle physical contact-seam reinforcement (lid lip overhang + knob base collar + foot rim)
    r_xz = np.hypot(P[:, 0], P[:, 2])
    lid_seam = ((K == "rim") | ((K == "lid") & (r_xz > 0.36) & (P[:, 1] < 0.25))
                | ((K == "body") & (P[:, 1] > 0.16) & (P[:, 1] < 0.24)))
    ao_s[lid_seam] *= 0.72
    knob_neck = (K == "lid") & (A == 0) & (r_xz < 0.16) & (P[:, 1] > 0.25)
    ao_s[knob_neck] *= 0.68
    foot_rim = (K == "bottom") | ((K == "body") & (P[:, 1] < -0.34))
    ao_s[foot_rim] *= 0.78
    return np.clip(ao_s, 0.14, 1.0)


def make_ramp16(hex_stops: list[tuple[float, str]]) -> list[int]:
    """Sample a 16-entry strictly dark->bright BGR555 ramp at t = 0..15 / 15."""
    stops = [(t, hex_rgb(h)) for t, h in hex_stops]
    cols = lerp_stops(stops, np.linspace(0.0, 1.0, 16))
    return [rgb555(int(round(c[0])), int(round(c[1])), int(round(c[2]))) for c in cols]


def build_teapot_palettes() -> tuple[list[int], list[int], list[int]]:
    """Build matched 160-entry (320 B) palettes for teapot_1024.bin (9 x 16 ramps in 32..175,
    CGRAM 190 = $7FFF pure white):
      1. teapot_pal.bin:       144-color smooth raytraced chrome sky -> gunmetal waist -> sunset copper + copper knob!
      2. teapot_cel2d_pal.bin: Crisp 16-bit SNES porcelain/slate/copper-knob matching bg2_teapot2d_pal.bin for b4 peel!
      3. teapot_flat2d_pal.bin: Warm-stone matte ceramic + terracotta knob!
    """
    chrome_ramps = [
        # Group 0 (32..47): Crown Studio Silver-Chrome (upper dome / lid / top spout)
        make_ramp16([(0.00, "#121A30"), (0.20, "#2C3E64"), (0.42, "#5874A4"),
                     (0.64, "#94B4DC"), (0.82, "#CCE2F8"), (0.93, "#EEF6FF"), (1.00, "#FFFFFF")]),
        # Group 1 (48..63): Cool Studio Ice-Silver Chrome (gentle icy Fresnel sheen, ZERO neon blotch!)
        make_ramp16([(0.00, "#101A2E"), (0.20, "#283C60"), (0.42, "#5074A2"),
                     (0.64, "#88B4DC"), (0.82, "#C2E0F6"), (0.93, "#E8F6FF"), (1.00, "#FFFFFF")]),
        # Group 2 (64..79): Silky Brushed Steel-Silver Mid-Chrome (shoulder transition)
        make_ramp16([(0.00, "#0E1628"), (0.20, "#243454"), (0.42, "#48628C"),
                     (0.64, "#7E9EC4"), (0.82, "#B8D2EC"), (0.93, "#E2EFFC"), (1.00, "#FFFFFF")]),
        # Group 3 (80..95): Silky Gunmetal Horizon Reflection (curved waist mirror reflection!)
        make_ramp16([(0.00, "#090E1C"), (0.20, "#18223A"), (0.42, "#324468"),
                     (0.64, "#5E769E"), (0.82, "#96B0D2"), (0.93, "#D0E0F4"), (1.00, "#F4F9FF")]),
        # Group 4 (96..111): Horizon Silver-to-Bronze Bridge (seamless cool->warm transition!)
        make_ramp16([(0.00, "#14111A"), (0.20, "#2E2430"), (0.42, "#58444E"),
                     (0.64, "#8E7270"), (0.82, "#C6A89C"), (0.93, "#EAD6C8"), (1.00, "#FFF6EE")]),
        # Group 5 (112..127): Burnished Satin Bronze Reflection (lower-mid belly)
        make_ramp16([(0.00, "#1E0E08"), (0.20, "#4A2210"), (0.42, "#84421E"),
                     (0.64, "#C0723C"), (0.82, "#E8A66E"), (0.93, "#FAD4A8"), (1.00, "#FFF4E0")]),
        # Group 6 (128..143): Glowing Sunset Copper Reflection (lower belly & under-spout)
        make_ramp16([(0.00, "#2A0E06"), (0.20, "#66240C"), (0.42, "#AE4816"),
                     (0.64, "#E47E34"), (0.82, "#FFB264"), (0.93, "#FFDC9E"), (1.00, "#FFF6DC")]),
        # Group 7 (144..159): Warm Champagne-Gold Ground Bounce (foot / lower handle & spout)
        make_ramp16([(0.00, "#2E1408"), (0.20, "#6E3414"), (0.42, "#B6642A"),
                     (0.64, "#E89C52"), (0.82, "#FFC884"), (0.93, "#FFE6B4"), (1.00, "#FFF8E4")]),
        # Group 8 (160..175): Dedicated Gleaming Burnished Copper-Gold Lid Knob!
        make_ramp16([(0.00, "#280C04"), (0.20, "#62220A"), (0.42, "#B24814"),
                     (0.64, "#EC8230"), (0.82, "#FFB864"), (0.93, "#FFE2A8"), (1.00, "#FFFFFF")]),
    ]
    spare_chrome = list(chrome_ramps[0])
    pal_chrome = [c for r in chrome_ramps for c in r] + spare_chrome
    pal_chrome[158] = rgb555(255, 255, 255)  # CGRAM 190 = $7FFF pure white

    # Matched 16-bit SNES Cel Porcelain & Terracotta-Copper Knob palette (matches bg2_teapot2d_pal.bin!)
    cel_hi = make_ramp16([(0.00, "#1C2440"), (0.18, "#364266"), (0.36, "#5A6A92"),
                          (0.54, "#8A9AC0"), (0.72, "#C2CDE0"), (0.86, "#E4EAF6"),
                          (0.95, "#F4F8FF"), (1.00, "#FFFFFF")])
    cel_mid = make_ramp16([(0.00, "#1A223C"), (0.18, "#323E60"), (0.38, "#52628A"),
                           (0.58, "#7E8EB6"), (0.76, "#B6C2DA"), (0.90, "#DCE4F2"), (1.00, "#F6FAFF")])
    cel_lo = make_ramp16([(0.00, "#161E34"), (0.22, "#2A344E"), (0.44, "#46567C"),
                          (0.66, "#687898"), (0.84, "#94A4C6"), (1.00, "#C8D4E6")])
    cel_knob = make_ramp16([(0.00, "#4A2010"), (0.22, "#743416"), (0.45, "#A85224"),
                            (0.68, "#D4783C"), (0.85, "#F4A868"), (0.95, "#FFE4BA"), (1.00, "#FFFFFF")])
    pal_cel2d = (
        cel_hi + cel_hi + cel_mid + cel_mid + cel_lo + cel_lo + cel_lo + cel_lo + cel_knob + list(cel_hi)
    )
    pal_cel2d[158] = rgb555(255, 255, 255)

    # Matte warm-stone ceramic + muted terracotta knob (teapot_flat2d_pal.bin)
    flat_body = make_ramp16([(0.00, "#505668"), (0.30, "#7E8598"), (0.60, "#B4B4B8"),
                             (0.85, "#D8D4CC"), (1.00, "#ECE8E0")])
    flat_knob = make_ramp16([(0.00, "#5C3220"), (0.35, "#884E32"), (0.70, "#B66E48"), (1.00, "#D69068")])
    pal_flat2d = flat_body * 8 + flat_knob + list(flat_body)
    pal_flat2d[158] = rgb555(255, 255, 255)

    assert len(pal_chrome) == 160 and len(pal_cel2d) == 160 and len(pal_flat2d) == 160
    return pal_chrome, pal_cel2d, pal_flat2d


def main():
    pos, nrm, alb, kind = sample_teapot()
    pos = newell_to_world(pos)
    nrm = newell_to_world(nrm)
    # normalize: center of bbox, bounding sphere 0.98
    lo, hi = pos.min(0), pos.max(0)
    c = (lo + hi) / 2
    s = 0.98 / np.max(np.linalg.norm(pos - c, axis=1))
    pos = (pos - c) * s
    print("teapot extent", pos.min(0), pos.max(0), "scale", s)

    # v12: Reclaim ~110 wasted hidden flat-bottom splats -> visible body/lid/spout/handle!
    w = np.ones(len(pos))
    w[kind == "body"] = 1.65
    w[kind == "lid"] = 1.30
    w[alb == 1] = 1.55
    w[(kind == "spout") | (kind == "handle")] = 1.45
    w[kind == "rim"] = 0.60
    w[kind == "bottom"] = 0.22
    order = farthest_point_order(pos, 1024, weight=w,
                                 start=int(np.argmin(np.sum((pos - np.array([0, 0, -0.6])) ** 2, 1))))
    P, N, A, K = pos[order], nrm[order], alb[order], kind[order]
    sp = knn_spacing(P, k=4)
    rad = np.clip(sp * 2.05, 0.098, 0.195)
    thin = (K == "spout") | (K == "handle") | (K == "rim")
    rad[thin] = np.clip(sp[thin] * 1.55, 0.055, 0.115)
    rad[A == 1] = np.clip(sp[A == 1] * 1.48, 0.048, 0.105)

    # ---- v12.6: 144-Color Continuous Raytraced Chrome/Copper + True 3D Crevice AO! ----
    ao = compute_teapot_ao(P, N, K, A, pos)
    ny = N[:, 1]
    # Smooth 360-deg elevation coordinate: 0.0 = zenith chrome sky (Group 0) -> 1.0 = warm sunset copper (Group 7)
    env_t = np.clip(0.54 - 0.56 * ny - 0.18 * P[:, 1], 0.0, 1.0)
    # Deterministic micro-dither across adjacent group boundaries so 0.56*r stamps blend with ZERO bands!
    dither = ((((np.arange(len(P)) * 2654435761) >> 24) & 255) / 255.0 - 0.5) * 0.42
    group = np.clip(np.round(env_t * 7.0 + dither), 0, 7).astype(np.int32)
    group[A == 1] = 8  # Dedicated burnished copper-gold lid knob ramp (CGRAM 160..175)!

    # Smooth continuous 3D studio shading + baked crevice AO -> monotonic luminance stop [0..15]!
    # Matches b4 upper-left-front cel light + gentle 360-deg studio wrap so every yaw reads richly 3D
    # and GsuRelightToVfx smoothly glides live highlights right across the AO-sculpted surface!
    L_key = np.array([-0.38, 0.64, -0.66]); L_key /= np.linalg.norm(L_key)
    L_back = np.array([+0.36, 0.58, +0.73]); L_back /= np.linalg.norm(L_back)
    nd_k = np.clip(N @ L_key, 0.0, 1.0)
    nd_b = np.clip(N @ L_back, 0.0, 1.0)
    diffuse = 0.55 * np.maximum(nd_k, 0.78 * nd_b) + 0.45 * (0.5 + 0.5 * ny)
    # Crisp studio softbox specular sheen on curved belly crown, spout arch, handle crest, & copper knob
    V_f = np.array([0.0, 0.0, -1.0])
    H_f = L_key + V_f; H_f /= np.linalg.norm(H_f)
    H_b = L_back - V_f; H_b /= np.linalg.norm(H_b)
    spec = np.maximum(np.clip(N @ H_f, 0.0, 1.0) ** 14.0, 0.85 * np.clip(N @ H_b, 0.0, 1.0) ** 12.0)
    # Combine AO-sculpted diffuse + specular into [0..15]
    shade = np.clip((0.18 + 0.74 * diffuse) * (0.18 + 0.82 * ao) + 0.30 * spec * ao, 0.0, 1.0)
    # Slight horizon-waist darkening on Group 3 so the metallic sky/copper transition feels liquid-chrome!
    shade[group == 3] *= 0.82
    lum = np.clip(np.round(shade * 15.0), 0, 15).astype(np.int32)
    col = 32 + group * 16 + lum
    assert col.min() >= 32 and col.max() <= 175

    op = np.full(len(P), 64)
    raw = pack_splats(P, rad, col, op, N)
    (OUT / "teapot_1024.bin").write_bytes(raw)

    pal_chrome, pal_cel2d, pal_flat2d = build_teapot_palettes()
    pack_p = lambda p: b"".join(int(x).to_bytes(2, "little") for x in p)
    (OUT / "teapot_pal.bin").write_bytes(pack_p(pal_chrome))
    (OUT / "teapot_cel2d_pal.bin").write_bytes(pack_p(pal_cel2d))
    (OUT / "teapot_flat2d_pal.bin").write_bytes(pack_p(pal_flat2d))

    # spout tip: extreme +X of spout samples
    spout = pos[kind == "spout"]
    tip = spout[np.argmax(spout[:, 0])]
    anchors_path = OUT / "anchors.json"
    anchors = json.loads(anchors_path.read_text()) if anchors_path.exists() else {}
    anchors["teapot_1024"] = {"spout_tip": [int(round(v * 16384)) for v in tip],
                              "spout_tip_float": [round(float(v), 4) for v in tip],
                              "bound_radius": 0.98}
    anchors_path.write_text(json.dumps(anchors, indent=1))
    # cache for family / previews
    np.savez(RAW / "cache_teapot.npz", pos=pos, nrm=nrm, alb=alb, order=order)
    s = unpack_splats(raw)
    print(f"teapot_1024: {len(s['x'])} splats; col {s['c'].min()}..{s['c'].max()} "
          f"AO {ao.min():.2f}..{ao.max():.2f} rad px@2.5: {(s['r']/160).min():.2f} "
          f"{(s['r']/160).mean():.2f} {(s['r']/160).max():.2f} tip {tip}")


if __name__ == "__main__":
    main()
