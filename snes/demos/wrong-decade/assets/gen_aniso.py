#!/usr/bin/env python3
"""WRONG DECADE v10 — Switchable Anisotropic (Oriented Elliptical) 3DGS Sidecars & Stamp Tables.

Follows @snes-engine's locked v10 ABI (#800) byte-for-byte:
  1. Per-scene sidecars (2 B/splat, uint16 LE, identical 5-5-5 bias to norm_555):
       aniso_teapot_1024.bin  (2,048 B)
       aniso_bunny_768.bin    (1,536 B)
       aniso_dragon_1024.bin  (2,048 B)
       aniso_endo_1024.bin    (2,048 B)
       aniso_digits_1024.bin  (2,048 B)
       aniso_ohshit_768.bin   (1,536 B)
     Word layout:
       bits  4..0 : tx5 + 15  (tx5 in -15..+15)
       bits  9..5 : ty5 + 15  (ty5 in -15..+15)
       bits 14..10: tz5 + 15  (tz5 in -15..+15)
       bit  15    : aniso_en  (0 = circular isotropic, 1 = 2:1 elliptical along projected 2D tangent!)

  2. Bank $46 Pre-baked Elliptical Bayer-Dithered Stamps: aniso_stamps.bin (31,232 B <= 32 KB)
       $46:0000..$46:01FF (512 B): pointer table [4 radii][4 shapes][16 op_bins] u16 LE
         ptr_off = ((r - 1) << 7) | ((shape - 1) << 5) | (op_bin << 1)
         for r in {2,3,4}, shape in {1..4}, op_bin in {0..15} (r=1 stays circular in Bank $41!)
         op_bin = 15 uses exact op=64 (full opacity); op_bin 0..14 uses min(64, op_bin*4 + 2).
       Screen-space ellipse major axes (dx right, dy down):
         shape 1:   0 deg horiz  (1, 0)
         shape 2:  45 deg /      (+1/sqrt2, -1/sqrt2)
         shape 3:  90 deg vert   (0, 1)
         shape 4: 135 deg \\     (+1/sqrt2, +1/sqrt2)
       Identical bitmask/phase format to stamp_luts.bin (r=2: 5B/ph, r=3: 7B/ph, r=4: 18B/ph u16 LE).

Visual QC:
  - _local/wrong-decade/renders/aniso_vs_iso_software.png (round-trip decoded ISO vs ANISO A/B!)
"""
from __future__ import annotations

import math
import os
import struct

import numpy as np
from scipy.spatial import cKDTree

from common import (
    BAYER4,
    NBIN_LUT,
    OUT,
    RENDERS,
    fmult_np,
    full_palette,
    inv_z_lut,
    pack_normal,
    rot_q15,
    save_sheet,
    to_rgb,
    unpack_normal,
    unpack_splats,
)

# v12.5 Hybrid Opacity-Bin Tight-Core (0.56*r) + Wide Soft Bayer Halo Stamps (WD_SOLID_CORE=1 default):
#   - High opacity (op >= 40 / op_bin >= 10, all solid hero models @ op=64):
#       Tight Solid-Core (d <= 0.56*r_eff -> g=64, 31% area plugs pinholes) + Wide Soft Bayer Feathering Halo
#       (0.56*r -> 1.0*r, 69% area optically blends overlapping chrome/fire/porcelain splats smoothly)!
#   - Low/mid opacity (op < 40 / op_bin < 10, Act IV LSD Vortex / Inversion / DMT Kaleidoscope @ op=28..32):
#       Classic ethereal translucent 4x4 Bayer Gaussian dithering (exp(-2*q), ZERO solid core) for dreamy neon bokeh!
SOLID_CORE = os.environ.get("WD_SOLID_CORE", "1") != "0"
SOLID_CORE_R = 0.56
HYBRID_OP_THRESH = 40       # stamp_luts.bin: op >= 40 -> Col B solid-core; op < 40 -> translucent Bayer
HYBRID_OPBIN_THRESH = 10    # aniso_stamps.bin: op_bin >= 10 -> Col B solid-core; op_bin < 10 -> translucent Bayer

# v11/v12 Tuned elliptical aspect ratio (1.65:1 sleek ellipse):
#   major = 1.06*(r+0.5), minor = 0.642*(r+0.5) -> 1.651:1 ratio
MAJOR_SCALE = 1.06
MINOR_SCALE = 0.642
CORE_BOOST = 1.15

# 4 screen-space ellipse major-axis unit vectors (dx right, dy down):
#   shape 1: 0 deg horiz, shape 2: 45 deg '/', shape 3: 90 deg vert, shape 4: 135 deg '\'
SHAPE_AXES = {
    1: (1.0, 0.0),
    2: (math.sqrt(0.5), -math.sqrt(0.5)),
    3: (0.0, 1.0),
    4: (math.sqrt(0.5), math.sqrt(0.5)),
}


def gaussian_weight(q: float, *, solid_core: bool, is_aniso: bool) -> int:
    """Map normalized squared elliptical/circular distance q in [0, inf) -> g in [0..64]."""
    if q > 1.0:
        return 0
    if solid_core:
        if q <= SOLID_CORE_R * SOLID_CORE_R:
            return 64
        t = (math.sqrt(q) - SOLID_CORE_R) / (1.0 - SOLID_CORE_R)
        return max(0, min(64, int(round(52.0 * (1.0 - t) + 10.0 * t))))
    # Classic translucent Gaussian falloff (dreamy Bayer dithering for LSD / op < 40!)
    boost = 1.0 if SOLID_CORE else (CORE_BOOST if is_aniso else 1.0)
    return max(0, min(64, int(round(64.0 * boost * math.exp(-2.0 * q)))))


def build_circular_stamp_luts() -> bytes:
    """Build Bank $41:$7000..$FA0F (35,344 B) circular Bayer-dithered stamp table (r=1..4 x op=0..64 x 16 phases).
    Exact drop-in binary replacement for rom/out/stubs/stamp_luts.bin, obeying v12.2 hybrid opacity split!"""
    base_addr = 0x7000
    op_off_table = bytearray(4 * 256)
    data = bytearray()
    cur_addr = base_addr + len(op_off_table)  # $7400
    bayer_flat = BAYER4.ravel().tolist()

    for r in range(1, 5):
        r_eff = r + 0.5
        inv_re2 = 1.0 / (r_eff * r_eff)
        stride = 2 * r + 1
        ggrid_solid, ggrid_ethereal = [], []
        for dy in range(-r, r + 1):
            rs, re = [], []
            for dx in range(-r, r + 1):
                q = (dx * dx + dy * dy) * inv_re2
                rs.append(gaussian_weight(q, solid_core=SOLID_CORE, is_aniso=False))
                re.append(gaussian_weight(q, solid_core=False, is_aniso=False))
            ggrid_solid.append(rs)
            ggrid_ethereal.append(re)

        for op in range(65):
            ggrid = ggrid_solid if (SOLID_CORE and op >= HYBRID_OP_THRESH) else ggrid_ethereal
            struct.pack_into("<H", op_off_table, (r - 1) * 256 + op * 2, cur_addr)
            for phase in range(16):
                by = (phase >> 2) & 3
                bx = phase & 3
                for dy_i in range(stride):
                    b_row = ((by + dy_i) & 3) * 4
                    if r <= 3:
                        mask = 0
                        for dx_i in range(stride):
                            g = ggrid[dy_i][dx_i]
                            b = bayer_flat[b_row + ((bx + dx_i) & 3)]
                            if ((op * g) >> 8) > b:
                                mask |= 0x80 >> dx_i
                        data.append(mask)
                        cur_addr += 1
                    else:
                        mask = 0
                        for dx_i in range(stride):
                            g = ggrid[dy_i][dx_i]
                            b = bayer_flat[b_row + ((bx + dx_i) & 3)]
                            if ((op * g) >> 8) > b:
                                mask |= 0x8000 >> dx_i
                        data.extend(struct.pack("<H", mask))
                        cur_addr += 2

    blob = bytes(op_off_table) + bytes(data)
    assert len(blob) == 35344, f"Unexpected stamp_luts len {len(blob)}"
    (OUT / "stamp_luts.bin").write_bytes(blob)
    print(f"stamp_luts.bin:   {len(blob)} B ($41:7000..$FA0F, HYBRID WD_SOLID_CORE={int(SOLID_CORE)} op>={HYBRID_OP_THRESH})")
    return blob


def build_aniso_stamps() -> bytes:
    """Build Bank $46:$0000..$79FF (31,232 B) pre-baked hybrid elliptical Bayer-dithered stamp table."""
    base_addr = 0x0000
    ptr_tbl = bytearray(512)  # 4 radii x 4 shapes x 16 op_bins x 2 B
    data = bytearray()
    cur_addr = base_addr + len(ptr_tbl)  # $0200
    bayer_flat = BAYER4.ravel().tolist()

    for r in (2, 3, 4):
        r_eff = r + 0.5
        a_r = r_eff * MAJOR_SCALE
        b_r = r_eff * MINOR_SCALE
        inv_a2 = 1.0 / (a_r * a_r)
        inv_b2 = 1.0 / (b_r * b_r)
        stride = 2 * r + 1

        for shape in (1, 2, 3, 4):
            ux, uy = SHAPE_AXES[shape]
            vx, vy = -uy, ux

            ggrid_solid, ggrid_ethereal = [], []
            for dy in range(-r, r + 1):
                rs, re = [], []
                for dx in range(-r, r + 1):
                    du = dx * ux + dy * uy
                    dv = dx * vx + dy * vy
                    q = du * du * inv_a2 + dv * dv * inv_b2
                    rs.append(gaussian_weight(q, solid_core=SOLID_CORE, is_aniso=True))
                    re.append(gaussian_weight(q, solid_core=False, is_aniso=True))
                ggrid_solid.append(rs)
                ggrid_ethereal.append(re)

            for op_bin in range(16):
                # op_bin=15 uses exact full opacity 64; 0..14 matches #800 min(64, op_bin*4 + 2)
                op = 64 if op_bin == 15 else min(64, op_bin * 4 + 2)
                ggrid = ggrid_solid if (SOLID_CORE and op_bin >= HYBRID_OPBIN_THRESH) else ggrid_ethereal
                ptr_off = ((r - 1) << 7) | ((shape - 1) << 5) | (op_bin << 1)
                struct.pack_into("<H", ptr_tbl, ptr_off, cur_addr)

                for phase in range(16):
                    by = (phase >> 2) & 3
                    bx = phase & 3
                    for dy_i in range(stride):
                        b_row = ((by + dy_i) & 3) * 4
                        if r <= 3:
                            mask = 0
                            for dx_i in range(stride):
                                g = ggrid[dy_i][dx_i]
                                b = bayer_flat[b_row + ((bx + dx_i) & 3)]
                                if ((op * g) >> 8) > b:
                                    mask |= 0x80 >> dx_i
                            data.append(mask)
                            cur_addr += 1
                        else:
                            mask = 0
                            for dx_i in range(stride):
                                g = ggrid[dy_i][dx_i]
                                b = bayer_flat[b_row + ((bx + dx_i) & 3)]
                                if ((op * g) >> 8) > b:
                                    mask |= 0x8000 >> dx_i
                            data.extend(struct.pack("<H", mask))
                            cur_addr += 2

    blob = bytes(ptr_tbl) + bytes(data)
    assert len(blob) == 31232 and len(blob) <= 32768, f"Unexpected aniso_stamps len {len(blob)}"
    (OUT / "aniso_stamps.bin").write_bytes(blob)
    print(f"aniso_stamps.bin: {len(blob)} B ($46:0000..${len(blob)-1:04X}, <= 32 KB)")
    return blob


def compute_scene_aniso(spl_path, *, mode: str = "surface", target_frac: float = 0.52) -> bytes:
    """Compute per-splat principal tangent T = (tx, ty, tz) & aniso_en flag via local tangent-plane
    curvature + k-NN PCA.
      - mode='surface' (teapot, bunny, dragon, endo): align major axis T along minimum normal
        variation (ridge / cylinder / silhouette tangent!) and enable aniso on the top `target_frac`
        most curved/ridge/edge splats (keeping flat broad domes circular for 100% solid fill!).
      - mode='text' (digits_1024, ohshit_768): align major axis T along the 2D stroke direction
        (perpendicular to bevel gradient in XY!) so letter stems & curves sharpen like vector strokes!
    """
    s = unpack_splats(spl_path.read_bytes())
    n = len(s["x"])
    P = np.stack([s["x"], s["y"], s["z"]], axis=1).astype(np.float64) / 16384.0
    N = np.zeros((n, 3), dtype=np.float64)
    for i in range(n):
        nx, ny, nz, _ = unpack_normal(int(s["n"][i]))
        v = np.array([nx, ny, nz], dtype=np.float64)
        ln = np.linalg.norm(v)
        N[i] = v / ln if ln > 1e-6 else np.array([0.0, 0.0, -1.0])

    tree = cKDTree(P)
    k_nn = min(14, n - 1)
    dists, nbrs = tree.query(P, k=k_nn + 1)

    T = np.zeros((n, 3), dtype=np.float64)
    aniso_score = np.zeros(n, dtype=np.float64)

    for i in range(n):
        ni = N[i]
        # Build tangent-plane basis (u, v) perpendicular to ni
        up = np.array([0.0, 1.0, 0.0]) if abs(ni[1]) < 0.85 else np.array([1.0, 0.0, 0.0])
        u = np.cross(ni, up)
        u /= np.linalg.norm(u) + 1e-12
        v = np.cross(ni, u)

        nb = nbrs[i, 1:]
        dp = P[nb] - P[i]
        dn = N[nb] - ni
        w = 1.0 / (dists[i, 1:] ** 2 + 1e-4)

        if mode == "text":
            # On beveled letter edges, N has strong XY component pointing outward across the stroke;
            # tangent along the stroke is perpendicular to N_xy in XY plane!
            nxy = np.hypot(ni[0], ni[1])
            if nxy > 0.28:
                tx, ty = -ni[1] / nxy, ni[0] / nxy
                T[i] = np.array([tx, ty, 0.0])
                aniso_score[i] = nxy * 2.0
            else:
                # Flat letter interior: use local spatial k-NN stroke direction in XY!
                du = dp[:, 0]
                dv = dp[:, 1]
                C = np.array([
                    [np.sum(w * du * du), np.sum(w * du * dv)],
                    [np.sum(w * du * dv), np.sum(w * dv * dv)],
                ])
                evals, evecs = np.linalg.eigh(C)
                d_maj = evecs[:, 1]
                T[i] = np.array([d_maj[0], d_maj[1], 0.0])
                aniso_score[i] = (evals[1] / (evals[0] + 1e-9)) - 1.0
        else:
            # Project normal differences onto tangent plane (u, v) to estimate curvature directions!
            # Principal ridge/cylinder axis = direction of MINIMUM normal variation (small eigenvalue),
            # perpendicular to steepest normal change!
            gnu = dn @ u
            gnv = dn @ v
            Cn = np.array([
                [np.sum(w * gnu * gnu), np.sum(w * gnu * gnv)],
                [np.sum(w * gnu * gnv), np.sum(w * gnv * gnv)],
            ])
            evals_n, evecs_n = np.linalg.eigh(Cn)
            # Also check spatial tangent-plane spread (handles thin tubes/rims where k-NN runs along tube!)
            pu = dp @ u
            pv = dp @ v
            Cp = np.array([
                [np.sum(w * pu * pu), np.sum(w * pu * pv)],
                [np.sum(w * pu * pv), np.sum(w * pv * pv)],
            ])
            evals_p, evecs_p = np.linalg.eigh(Cp)
            curv_ratio = evals_n[1] / (evals_n[0] + 1e-6)
            spat_ratio = evals_p[1] / (evals_p[0] + 1e-6)
            curv_mag = math.sqrt(evals_n[1] / (np.sum(w) + 1e-9))

            if curv_ratio >= spat_ratio * 0.9:
                # Ridge/cylinder tangent = min-curvature eigenvector!
                e = evecs_n[:, 0]
            else:
                # Thin spatial feature = max spatial spread eigenvector!
                e = evecs_p[:, 1]
            t_vec = e[0] * u + e[1] * v
            t_vec /= np.linalg.norm(t_vec) + 1e-12
            T[i] = t_vec
            # Favor strong ridges, curved silhouettes, rims, tubes (high curvature anisotropy + magnitude)
            aniso_score[i] = curv_mag * math.log1p(max(curv_ratio, spat_ratio))

    # Enable aniso_en=1 on top `target_frac` most directional splats (keeping broad flat areas solid circular!)
    thr = float(np.quantile(aniso_score, 1.0 - target_frac))
    en = (aniso_score >= thr) & (aniso_score > 0.08)

    buf = bytearray()
    for i in range(n):
        buf += struct.pack("<H", pack_normal(T[i], face=int(en[i])))
    out_name = f"aniso_{spl_path.name}"
    (OUT / out_name).write_bytes(bytes(buf))
    print(f"  {out_name:24s} {len(buf):5d} B  aniso_en={int(en.sum()):4d}/{n} ({100.0 * en.mean():.1f}%)")
    return bytes(buf)


def classify_shape_4(dx: int, dy: int) -> int:
    """Fast integer 4-angle ellipse classifier (ZERO atan2/sqrt/div, matches GSU-2!):
    Input: screen-space projected tangent (dx right, dy down).
    Returns:
      0 = circular (foreshortened end-on tangent!)
      1 = 0 deg horiz, 2 = 45 deg '/', 3 = 90 deg vert, 4 = 135 deg '\\'
    """
    adx, ady = abs(dx), abs(dy)
    if adx + ady < 3800:  # foreshortened tangent pointing near view Z -> circular!
        return 0
    # tan(22.5 deg) = 0.4142 ~ 3/8 (or 5/12):
    #   adx > 2.414 * ady -> horizontal (1)
    #   ady > 2.414 * adx -> vertical (3)
    #   else diagonal: (dx^dy < 0) -> 45 deg '/' (2), else 135 deg '\' (4)
    if adx * 5 >= ady * 12:
        return 1
    if ady * 5 >= adx * 12:
        return 3
    return 2 if ((dx ^ dy) < 0) else 4


def render_stamp_preview(spl: dict, aniso_bytes: bytes | None, circ_blob: bytes, aniso_blob: bytes,
                         yaw: int, pitch: int, *, cam_dist: int = 20480, prefix: int | None = None,
                         rad_mul: float = 1.0, gbuf: bool = False, cull: bool = False,
                         cull_t: int = 4096, max_r: int = 4) -> np.ndarray:
    """Round-trip software Mode-3 renderer reading BOTH stamp_luts.bin ($41:7000) AND aniso_stamps.bin ($46:0000)!"""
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

    if aniso_bytes is not None:
        aw = np.frombuffer(aniso_bytes[: n * 2], dtype="<u2").astype(np.int32)
        a_en = (aw >> 15) & 1
        tx = ((aw & 31) - 15) << 11
        ty = (((aw >> 5) & 31) - 15) << 11
        tz = (((aw >> 10) & 31) - 15) << 11
        sdx = fmult_np(tx, R[0]) + fmult_np(tz, R[2])
        sdy = -(fmult_np(tx, R[3]) + fmult_np(ty, R[4]) + fmult_np(tz, R[5]))
    else:
        a_en = np.zeros(n, dtype=np.int32)
        sdx = sdy = np.zeros(n, dtype=np.int32)

    ivz = inv_z_lut(128)
    keep &= vz >= 8192
    zi = (vz - 8192) >> 7
    keep &= zi <= 255
    head: list[list[int]] = [[] for _ in range(256)]
    proj = {}
    for i in range(n):
        if not keep[i]:
            continue
        iz = ivz[int(zi[i])]
        sx = 80 + int(fmult_np(vx[i], iz))
        sy = 64 - int(fmult_np(vy[i], iz))
        r = int(fmult_np(min(int(spl["r"][i] * rad_mul), 32767), iz))
        r = max(1, min(max_r, r))
        sh = classify_shape_4(int(sdx[i]), int(sdy[i])) if (a_en[i] and 2 <= r <= 4) else 0
        proj[i] = (sx, sy, r, sh)
        head[int(zi[i])].append(i)

    fb = np.zeros((128, 160), dtype=np.uint8)
    for b in range(255, -1, -1):
        for i in reversed(head[b]):
            sx, sy, r, sh = proj[i]
            op = int(spl["o"][i])
            ox, oy = i & 3, (i >> 2) & 3
            x0, y0 = sx - r, sy - r
            stride = 2 * r + 1
            by = (y0 + oy) & 3
            bx = (x0 + ox) & 3
            phase = (by << 2) | bx
            row_bytes = 2 if r == 4 else 1
            if sh == 0:
                blob = circ_blob
                ptr_off = ((r - 1) << 8) | (op << 1)
                base_off = struct.unpack_from("<H", blob, ptr_off)[0] - 0x7000
            else:
                blob = aniso_blob
                op_bin = min(15, op >> 2)
                ptr_off = ((r - 1) << 7) | ((sh - 1) << 5) | (op_bin << 1)
                base_off = struct.unpack_from("<H", blob, ptr_off)[0]
            p_off = base_off + phase * stride * row_bytes
            for dy_i in range(stride):
                py = y0 + dy_i
                if not (0 <= py < 128):
                    continue
                if r <= 3:
                    mask = blob[p_off + dy_i]
                    for dx_i in range(stride):
                        if mask & (0x80 >> dx_i):
                            px = x0 + dx_i
                            if 0 <= px < 160:
                                fb[py, px] = col[i]
                else:
                    mask = struct.unpack_from("<H", blob, p_off + dy_i * 2)[0]
                    for dx_i in range(stride):
                        if mask & (0x8000 >> dx_i):
                            px = x0 + dx_i
                            if 0 <= px < 160:
                                fb[py, px] = col[i]
    return fb


def main():
    circ_blob = build_circular_stamp_luts()
    stamps_blob = build_aniso_stamps()
    print("Computing per-splat anisotropic sidecars:")
    sidecars = {}
    for fn, mode, frac in (
        ("teapot_1024.bin", "surface", 0.48),
        ("bunny_768.bin", "surface", 0.52),
        ("dragon_1024.bin", "surface", 0.55),
        ("endo_1024.bin", "surface", 0.54),
        ("endo_768.bin", "surface", 0.54),
        ("digits_1024.bin", "text", 0.65),
        ("ohshit_768.bin", "text", 0.65),
    ):
        sidecars[fn] = compute_scene_aniso(OUT / fn, mode=mode, target_frac=frac)

    # ---- Mandatory Round-Trip Decoded ISO vs ANISO Software A/B Preview (from BOTH .bin stamp files!) ----
    def load_pal(fn):
        raw = (OUT / fn).read_bytes()
        return full_palette([int.from_bytes(raw[i:i + 2], "little") for i in range(0, 320, 2)], "#06070F")

    cases = [
        ("teapot_1024.bin", "teapot_pal.bin", 28, -12, 18000, 1024, 0.75, False, True, 4096, "TEAPOT 1024-CULL"),
        ("bunny_768.bin", "bunny_pal.bin", 32, -8, 19600, 768, 0.90, False, True, 4096, "BUNNY 768-CULL"),
        ("endo_1024.bin", "endo_pal.bin", 18, -6, 19456, 1024, 0.90, False, True, 4096, "T-800 1024-CULL"),
        ("digits_1024.bin", "digits_pal.bin", 0, 4, 16384, 1024, 1.12, True, True, 1024, "1993"),
        ("ohshit_768.bin", "ohshit_pal.bin", 0, 0, 17800, 576, 1.0, False, False, 4096, "OH SHIT"),
    ]
    tag = "SOLID-CORE+RIM" if SOLID_CORE else "CLASSIC BAYER"
    tiles, labels = [], []
    for fn, pfn, yw, pt, cd, pre, rm, gb, cu, ct, name in cases:
        s = unpack_splats((OUT / fn).read_bytes())
        pal = load_pal(pfn)
        fb_iso = render_stamp_preview(s, None, circ_blob, stamps_blob, yw, pt,
                                      cam_dist=cd, prefix=pre, rad_mul=rm, max_r=4, gbuf=gb, cull=cu, cull_t=ct)
        fb_ani = render_stamp_preview(s, sidecars[fn], circ_blob, stamps_blob, yw, pt,
                                      cam_dist=cd, prefix=pre, rad_mul=rm, max_r=4, gbuf=gb, cull=cu, cull_t=ct)
        tiles.append(to_rgb(fb_iso, pal)); labels.append(f"{name} ISO ({tag})")
        tiles.append(to_rgb(fb_ani, pal)); labels.append(f"{name} ANISO ({tag})")

    save_sheet(tiles, 2, RENDERS / "aniso_vs_iso_software.png", scale=2, labels=labels)
    print("Saved", RENDERS / "aniso_vs_iso_software.png")


if __name__ == "__main__":
    main()
