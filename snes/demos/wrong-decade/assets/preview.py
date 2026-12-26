"""Software Mode-3 Bayer previews of every splat asset -> _local/wrong-decade/renders/.

uv run --with numpy --with scipy --with pillow preview.py [teapot|bunny|dragon|digits|family|all]
"""
from __future__ import annotations

import sys

import numpy as np

from common import (OUT, RENDERS, full_palette, hex_rgb, render, rgb555, save_sheet, to_rgb,
                    unpack_splats, shade_lut)

YAWS = [0, 32, 64, 96, 128, 160, 192, 224]


def load(name):
    return unpack_splats((OUT / f"{name}.bin").read_bytes())


def pal_from(file, backdrop="#10152E"):
    raw = (OUT / file).read_bytes()
    p = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    return full_palette(p[:160], backdrop)


def gbuf_pal_az(scene, az, sky="act1", backdrop="#10152E"):
    kinds = list((OUT / f"{scene}_albedo_kind.bin").read_bytes())
    rr = (OUT / f"{scene}_ramps.bin").read_bytes()
    ramps = np.frombuffer(rr, dtype="<u2").reshape(10, 32)
    es = np.frombuffer((OUT / f"env_{sky}.bin").read_bytes(), dtype="<u2").reshape(32, 16)
    eg = np.frombuffer((OUT / f"env_gold_{sky}.bin").read_bytes(), dtype="<u2").reshape(32, 16)
    sh = shade_lut()
    p = []
    for a in range(10):
        for b in range(16):
            k = kinds[a]
            p.append(int(es[az][b]) if k == 2 else int(eg[az][b]) if k == 3 else int(ramps[a][sh[az][b]]))
    return full_palette(p, backdrop)


def sheet_angles(name, pal, out, gbuf=False, pitches=(-12, 12), cull=False, prefix=None, **kw):
    s = load(name)
    tiles, labels = [], []
    for p in pitches:
        for y in YAWS:
            fb = render(s, y, p, gbuf=gbuf, cull=cull, prefix=prefix, **kw)
            tiles.append(to_rgb(fb, pal))
            labels.append(f"yaw{y} p{p}")
    save_sheet(tiles, 8, RENDERS / out, scale=2, labels=labels)
    return RENDERS / out


def ball(pal256, albedo=0, size=64):
    from common import bin_of
    g = (np.arange(size) + 0.5) / size * 2 - 1
    X, Y = np.meshgrid(g, -g)
    m = X * X + Y * Y < 1
    b = bin_of(X, Y)
    lut = np.array([pal256[32 + albedo * 16 + k] for k in range(16)])
    from common import bgr555_rgb
    rgb = np.array([bgr555_rgb(int(c)) for c in lut], dtype=np.uint8)[b]
    rgb[~m] = (16, 21, 46)
    return rgb


def teapot():
    s = load("teapot_1024")
    pal = gbuf_pal_az("teapot", 6)
    print(sheet_angles("teapot_1024", pal, "teapot_angles_gbuf.png", gbuf=True))
    # 60 Hz shader: light azimuth sweep at one geometry frame
    tiles, labels = [], []
    for az in range(0, 32, 4):
        fb = render(s, 32, -12, gbuf=True, prefix=768)
        tiles.append(to_rgb(fb, gbuf_pal_az("teapot", az)))
        labels.append(f"768 az{az}")
    for az in range(0, 32, 4):
        b = np.zeros((128, 160, 3), dtype=np.uint8)
        b[:] = (16, 21, 46)
        p = gbuf_pal_az("teapot", az)
        b[32:96, 8:72] = ball(p, 0)
        b[32:96, 88:152] = ball(p, 1)
        tiles.append(b)
        labels.append(f"bins az{az}")
    save_sheet(tiles, 8, RENDERS / "teapot_shader_az.png", scale=2, labels=labels)
    # fission
    fr = np.frombuffer((OUT / "fission_radius.bin").read_bytes(), dtype="<u2")
    mono = full_palette([rgb555(*hex_rgb(c)) for c in ["#A3B3D6"] * 160], "#06070F")
    stp = gbuf_pal_az("teapot", 6, backdrop="#06070F")
    tiles, labels = [], []
    for k in range(11):
        n = 1 << k
        ro = None if fr[k] == 0 else int(fr[k])
        fb = render(s, 0, -12, gbuf=True, prefix=n, rad_override=ro)
        tiles.append(to_rgb(fb, stp))
        labels.append(f"N={n}")
    save_sheet(tiles, 6, RENDERS / "teapot_fission.png", scale=2, labels=labels)
    print(RENDERS / "teapot_fission.png")


def ramp_scene(name, palfile, out, pitches=(-12, 12), **kw):
    pal = pal_from(palfile)
    print(sheet_angles(name, pal, out, pitches=pitches, **kw))


def bunny():
    ramp_scene("bunny_768", "bunny_pal.bin", "bunny_angles.png")
    s = load("bunny_768")
    pal = pal_from("bunny_pal.bin")
    tiles, labels = [], []
    for n in (128, 256, 384, 512, 640, 768):
        fb = render(s, 24, -10, prefix=n, rad_mul=(768 / n) ** 0.5)
        tiles.append(to_rgb(fb, pal))
        labels.append(f"prefix {n}")
    save_sheet(tiles, 6, RENDERS / "bunny_prefix.png", scale=2, labels=labels)


def dragon():
    ramp_scene("dragon_1024", "dragon1024_pal.bin", "dragon1024_angles.png")
    ramp_scene("dragon_768", "morph_pal.bin", "dragon768_angles.png", pitches=(-12,))
    # slice preview: cut plane sweeping (world y threshold) top->bottom
    s = load("dragon_1024")
    pal = pal_from("dragon1024_pal.bin")
    tiles, labels = [], []
    for cut in (12000, 6000, 2000, -2000, -6000, -12000):
        ss = {k: v.copy() for k, v in s.items()}
        keep = ss["y"] > cut
        ss = {k: v[keep] for k, v in ss.items()}
        fb = render(ss, 0, 0)
        tiles.append(to_rgb(fb, pal))
        labels.append(f"slice y>{cut}")
    save_sheet(tiles, 6, RENDERS / "dragon_slice.png", scale=2, labels=labels)


def morph():
    b = load("bunny_768")
    d = load("dragon_768")
    pal = pal_from("morph_pal.bin")
    tiles, labels = [], []
    for t in (0, 0.2, 0.4, 0.6, 0.8, 1.0):
        m = {k: v.copy() for k, v in b.items()}
        for k in ("x", "y", "z", "r"):
            m[k] = np.round(b[k] * (1 - t) + d[k] * t).astype(np.int32)
        m["c"] = np.where(np.arange(768) / 768.0 < t, d["c"], b["c"])   # staggered handoff
        fb = render(m, 16, -10)
        tiles.append(to_rgb(fb, pal))
        labels.append(f"morph t={t}")
    save_sheet(tiles, 6, RENDERS / "morph_bunny_dragon.png", scale=2, labels=labels)


def digits():
    s = load("digits_1024")
    tiles, labels = [], []
    for yaw in (0, 16, 32, 48, 60, 64, 68, 80, 96, 112, 128, 144, 176, 200, 224, 240):
        pal = gbuf_pal_az("digits", 6, sky="act4", backdrop="#06070F")
        fb = render(s, yaw, -6, gbuf=True, cull=True)
        tiles.append(to_rgb(fb, pal))
        labels.append(f"cull yaw{yaw}")
    for yaw in (0, 128):
        pal = gbuf_pal_az("digits", 6, sky="act4", backdrop="#06070F")
        fb = render(s, yaw, -6, gbuf=True, cull=False)
        tiles.append(to_rgb(fb, pal))
        labels.append(f"NO cull yaw{yaw}")
    for az in (0, 8, 16, 24):
        fb = render(s, 0, -6, gbuf=True, cull=True)
        tiles.append(to_rgb(fb, gbuf_pal_az("digits", az, sky="act4", backdrop="#06070F")))
        labels.append(f"front az{az}")
    save_sheet(tiles, 6, RENDERS / "digits_spin_cull.png", scale=2, labels=labels)
    print(RENDERS / "digits_spin_cull.png")


def family():
    ramp_scene("family_924", "family_pal.bin", "family_angles.png", pitches=(-18, -10))


def anchors_check():
    """Draw bright mint crosshairs at projected anchors.json coordinates to verify spout + ear tips."""
    import json
    from common import rot_q15, fmult_np, inv_z_lut
    anc = json.loads((OUT / "anchors.json").read_text())
    ivz = inv_z_lut(128)
    tiles, labels = [], []

    def mark(rgb, pt_q14, yaw, pitch, col=(140, 255, 217)):
        R = rot_q15(yaw, pitch)
        x, y, z = pt_q14
        vx = int(fmult_np(x, R[0]) + fmult_np(y, R[1]) + fmult_np(z, R[2]))
        vy = int(fmult_np(x, R[3]) + fmult_np(y, R[4]) + fmult_np(z, R[5]))
        vz = int(fmult_np(x, R[6]) + fmult_np(y, R[7]) + fmult_np(z, R[8])) + 20480
        zi = max(0, min(255, (vz - 8192) >> 7))
        iz = ivz[zi]
        sx = 80 + int(fmult_np(vx, iz))
        sy = 64 - int(fmult_np(vy, iz))
        for d in range(-4, 5):
            if 0 <= sx + d < 160 and 0 <= sy < 128:
                rgb[sy, sx + d] = col
            if 0 <= sx < 160 and 0 <= sy + d < 128:
                rgb[sy + d, sx] = col

    st = load("teapot_1024")
    pt_pal = gbuf_pal_az("teapot", 6)
    for y in (0, 32, 128):
        rgb = to_rgb(render(st, y, -12, gbuf=True), pt_pal).copy()
        mark(rgb, anc["teapot_1024"]["spout_tip"], y, -12)
        tiles.append(rgb)
        labels.append(f"spout yaw{y}")

    sb = load("bunny_768")
    pb = pal_from("bunny_pal.bin")
    for y in (0, 32, 64):
        rgb = to_rgb(render(sb, y, -12), pb).copy()
        mark(rgb, anc["bunny_768"]["ear_tip_L"], y, -12, (140, 255, 217))
        mark(rgb, anc["bunny_768"]["ear_tip_R"], y, -12, (255, 233, 176))
        tiles.append(rgb)
        labels.append(f"ears yaw{y}")

    save_sheet(tiles, 3, RENDERS / "anchors_check.png", scale=3, labels=labels)
    print(RENDERS / "anchors_check.png")


def kaleido():
    """Validate kaleido_map.bin: render the 128x96 quadrant (principal point at its inner corner),
    lay it out as GSU column-major 8bpp tiles (16 rows/col), compose the screen from the map."""
    s = load("dragon_1024")
    pal = pal_from("dragon1024_pal.bin", "#06070F")
    m = np.frombuffer((OUT / "kaleido_map.bin").read_bytes(), dtype="<u2")
    tiles_out, labels = [], []
    for yaw, cd in ((20, 9000), (60, 12000), (110, 7000)):
        fb = render(s, yaw, -20, width=128, height=96, cx=128, cy=96, cam_dist=cd, points=True)
        fbt = np.zeros((128, 128), np.uint8)
        fbt[:96] = fb
        tiles = {}
        for c in range(16):
            for r in range(16):
                tiles[c * 16 + r] = fbt[r * 8:(r + 1) * 8, c * 8:(c + 1) * 8]
        scr = np.zeros((256, 256), np.uint8)
        for r in range(32):
            for c in range(32):
                e = int(m[r * 32 + c])
                t = tiles.get(e & 0x3FF, np.zeros((8, 8), np.uint8))
                if e & 0x4000:
                    t = t[:, ::-1]
                if e & 0x8000:
                    t = t[::-1, :]
                scr[r * 8:(r + 1) * 8, c * 8:(c + 1) * 8] = t
        tiles_out.append(to_rgb(scr[16:208], pal))
        labels.append(f"kaleido yaw{yaw} cd{cd}")
    save_sheet(tiles_out, 3, RENDERS / "kaleido_check.png", scale=2, labels=labels)
    print(RENDERS / "kaleido_check.png")


def _dec4bpp(blob: bytes) -> list[np.ndarray]:
    tiles = []
    for off in range(0, len(blob), 32):
        ch = blob[off:off + 32]
        t = np.zeros((8, 8), np.uint8)
        for y in range(8):
            p0, p1 = ch[y * 2], ch[y * 2 + 1]
            p2, p3 = ch[16 + y * 2], ch[16 + y * 2 + 1]
            for x in range(8):
                sh = 7 - x
                t[y, x] = ((p0 >> sh) & 1) | (((p1 >> sh) & 1) << 1) | (((p2 >> sh) & 1) << 2) | (((p3 >> sh) & 1) << 3)
        tiles.append(t)
    return tiles


def _pal_rgb(name: str) -> np.ndarray:
    from common import bgr555_rgb
    raw = (OUT / name).read_bytes()
    vals = np.frombuffer(raw, dtype="<u2")
    return np.array([bgr555_rgb(int(c)) for c in vals], dtype=np.uint8)


def composite():
    """Full 256x192 6-panel composite decoding EVERY 3D + 2D + HDMA binary from assets/out/."""
    import json
    from common import bgr555_rgb

    logo_tiles = _dec4bpp((OUT / "logo_tiles.bin").read_bytes())
    logo_map = np.frombuffer((OUT / "logo_map.bin").read_bytes(), dtype="<u2").reshape(5, 32)
    logo_pal = _pal_rgb("logo_pal.bin")
    logo_cop = np.frombuffer((OUT / "hdma_logo_copper.bin").read_bytes(), dtype="<u2").reshape(64, 4)
    obj_pal = _pal_rgb("obj_pal.bin").reshape(4, 16, 3)
    odom_tiles = _dec4bpp((OUT / "oam_odometer.bin").read_bytes())
    f16_tiles = _dec4bpp((OUT / "oam_font16.bin").read_bytes())
    f16_cm = json.loads((OUT / "font16_charmap.json").read_text())
    band3_tiles = _dec4bpp((OUT / "oam_band3.bin").read_bytes())
    scr_grad = np.frombuffer((OUT / "hdma_scroller_grad.bin").read_bytes(), dtype="<u2").reshape(32, 7)
    cop_bars = np.frombuffer((OUT / "hdma_copper_bars.bin").read_bytes(), dtype="<u2").reshape(3, 12)
    sine256 = np.frombuffer((OUT / "sine256.bin").read_bytes(), dtype=np.int8)

    def sky_bg(fn):
        cols = _pal_rgb(fn)  # (192, 3)
        return np.repeat(cols[:, None, :], 256, axis=1).copy()

    def blit_3d(scr, fb, pal256, x0=48, y0=32):
        rgb = to_rgb(fb, pal256)
        m = fb > 0
        scr[y0:y0 + fb.shape[0], x0:x0 + fb.shape[1]][m] = rgb[m]

    def blit_logo(scr, phase=4, wave=False):
        for r in range(5):
            for c in range(32):
                tid = int(logo_map[r, c] & 0x3FF)
                t = logo_tiles[tid]
                for ly in range(8):
                    sy = r * 8 + ly
                    if sy >= 40:
                        continue
                    pal = logo_pal.copy()
                    for k in range(4):
                        pal[1 + k] = bgr555_rgb(int(logo_cop[(sy + phase) & 63, k]))
                    dx = int(round(int(sine256[(sy * 6 + phase * 3) & 255]) * 4 / 127.0)) if wave else 0
                    for lx in range(8):
                        ci = int(t[ly, lx])
                        if ci:
                            sx = c * 8 + lx + dx
                            if 0 <= sx < 256:
                                scr[sy, sx] = pal[ci]

    def blit_year(scr, year: str, y0=160):
        x0 = 64
        for idx_ch, ch in enumerate(year):
            d = int(ch)
            base = (d // 4) * 64 + (d % 4) * 4
            for ty in range(4):
                for tx in range(4):
                    t = odom_tiles[base + ty * 16 + tx]
                    m = t > 0
                    scr[y0 + ty * 8:y0 + ty * 8 + 8, x0 + idx_ch * 32 + tx * 8:x0 + idx_ch * 32 + tx * 8 + 8][m] = obj_pal[1][t[m]]
        # mint underline (band3 tile 198 -> index 6)
        ul = band3_tiles[198 - 192]
        m = ul > 0
        for tx in range(16):
            scr[y0 + 30 - 6:y0 + 30 + 2, x0 + tx * 8:x0 + tx * 8 + 8][m] = obj_pal[0][ul[m]]

    panels, labels = [], []

    # 1. Act I: Teapot + Logo + Copper Sky + 1975
    s1 = sky_bg("hdma_sky_act1.bin")
    blit_3d(s1, render(load("teapot_1024"), 24, -12, gbuf=True, prefix=768, rad_mul=(1024 / 768) ** 0.5),
            gbuf_pal_az("teapot", 6))
    blit_logo(s1, phase=4, wave=False)
    blit_year(s1, "1975", y0=160)
    panels.append(s1); labels.append("ACT I: 1975 UTAH TEAPOT")

    # 2. Act II: Bunny + Copper Axelay Grid + Shadow + 1994
    s2 = sky_bg("hdma_sky_act2.bin")
    gtiles = _dec4bpp((OUT / "bg2_grid.bin").read_bytes())
    gmap = np.frombuffer((OUT / "bg2_grid_map.bin").read_bytes(), dtype="<u2")
    gpal = _pal_rgb("bg2_grid_pal.bin")
    vofs = np.frombuffer((OUT / "hdma_trench_vofs.bin").read_bytes(), dtype="<u2").reshape(8, 68)
    # decode left 32x32 page (rows 0..31, cols 0..31 -> first 1024 entries in 64x32 VRAM layout)
    gtex = np.zeros((256, 256), np.uint8)
    for r in range(32):
        for c in range(32):
            tid = int(gmap[r * 32 + c] & 0x3FF) - 160
            if 0 <= tid < len(gtiles):
                gtex[r * 8:r * 8 + 8, c * 8:c * 8 + 8] = gtiles[tid]
    for sy_abs in range(136, 208):
        sy = sy_abs - 16
        vo = int(vofs[3, sy_abs - 140]) if sy_abs >= 140 else 0
        ty = (sy_abs + vo) & 255
        row = gtex[ty]
        m = row > 0
        # additive color math onto backdrop
        s2[sy, m] = np.clip(s2[sy, m].astype(int) + gpal[row[m]].astype(int), 0, 255).astype(np.uint8)
    # subtractive shadow ellipse (tiles 192..195 / 208..211)
    for ty, base in ((0, 0), (1, 16)):
        for tx in range(4):
            t = band3_tiles[base + tx]
            m = t > 0
            sub = s2[146 + ty * 8:154 + ty * 8, 112 + tx * 8:120 + tx * 8]
            sub[m] = np.clip(sub[m].astype(int) - obj_pal[0][t[m]].astype(int), 0, 255).astype(np.uint8)
    blit_3d(s2, render(load("bunny_768"), 28, -10), pal_from("bunny_pal.bin"))
    panels.append(s2); labels.append("ACT II: 1994 STANFORD BUNNY")

    # 3. Act III: Dragon MRI Slice + Steel Blueprint + Gold/White Scanline Laser
    s3 = np.full((192, 256, 3), (6, 7, 15), dtype=np.uint8)
    btiles = _dec4bpp((OUT / "bg2_blueprint.bin").read_bytes())
    bmap = np.frombuffer((OUT / "bg2_blueprint_map.bin").read_bytes(), dtype="<u2")
    bpal_lit = _pal_rgb("bg2_blueprint_pal.bin")
    bpal_dim = _pal_rgb("bg2_blueprint_pal_dim.bin")
    laser_y = 104
    for r in range(24):
        for c in range(32):
            tid = int(bmap[(r + 2) * 32 + c] & 0x3FF) - 160
            if 0 <= tid < len(btiles):
                t = btiles[tid]
                for ly in range(8):
                    sy = r * 8 + ly
                    pal = bpal_lit if sy < laser_y else bpal_dim
                    m = t[ly] > 0
                    s3[sy, c * 8:c * 8 + 8][m] = pal[t[ly, m]]
    ds = load("dragon_1024")
    keep = ds["y"] > -2000
    ds = {k: v[keep] for k, v in ds.items()}
    blit_3d(s3, render(ds, 0, 0), pal_from("dragon1024_pal.bin"))
    lrgb = _pal_rgb("laser_rgb.bin")
    for dy, col in ((-1, lrgb[0]), (0, lrgb[1]), (1, lrgb[2])):
        s3[laser_y + dy] = np.clip(s3[laser_y + dy].astype(int) + col.astype(int), 0, 255).astype(np.uint8)
    panels.append(s3); labels.append("ACT III: 1996 DRAGON MRI SLICE")

    # 4 & 5. Act IV: 1993 front & 2026 back + bouncing copper bars
    for yaw, lbl in ((0, "ACT IV: 1993 (FRONT CULLED)"), (128, "ACT IV: 2026 (BACK CULLED)")):
        s4 = np.full((192, 256, 3), (6, 7, 15), dtype=np.uint8)
        for bi, (prof, by) in enumerate(((0, 24), (1, 56), (2, 92), (0, 128), (1, 160))):
            for k in range(12):
                s4[by + k] = bgr555_rgb(int(cop_bars[prof, k]))
        blit_3d(s4, render(load("digits_1024"), yaw, -6, gbuf=True, cull=True),
                gbuf_pal_az("digits", 6, sky="act4"))
        panels.append(s4); labels.append(lbl)

    # 6. Act V: Family Portrait + Flag-Wave Logo + Copper-Gold Sine Scroller
    s5 = sky_bg("hdma_sky_act5.bin")
    blit_3d(s5, render(load("family_924"), 24, -18), pal_from("family_pal.bin"))
    blit_logo(s5, phase=22, wave=True)
    txt = "GREETINGS TO NEWELL 75 *"
    for ci, ch in enumerate(txt[:16]):
        g = int(f16_cm[ch]["glyph"])
        base = (g // 8) * 32 + (g % 8) * 2
        y_off = 168 + int(round(int(sine256[(ci * 18) & 255]) * 6 / 127.0))
        for ty in range(2):
            for tx in range(2):
                t = f16_tiles[base + ty * 16 + tx]
                for ly in range(8):
                    sy = y_off + ty * 8 + ly
                    if not (160 <= sy < 192):
                        continue
                    row_pal = obj_pal[2].copy()
                    for k in range(7):
                        row_pal[1 + k] = bgr555_rgb(int(scr_grad[sy - 160, k]))
                    for lx in range(8):
                        cv = int(t[ly, lx])
                        if cv:
                            sx = ci * 16 + tx * 8 + lx
                            if 0 <= sx < 256:
                                s5[sy, sx] = row_pal[cv]
    panels.append(s5); labels.append("ACT V: FAMILY + GREETS SCROLLER")

    save_sheet(panels, 3, RENDERS / "wp5_composite_acts.png", scale=2, pad=4, labels=labels)
    print(RENDERS / "wp5_composite_acts.png")


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("composite", "all"):
        composite()
    if which in ("kaleido", "all"):
        kaleido()
    if which in ("teapot", "all"):
        teapot()
    if which in ("bunny", "all"):
        bunny()
    if which in ("dragon", "all"):
        dragon()
    if which in ("morph", "all"):
        morph()
    if which in ("digits", "all"):
        digits()
    if which in ("family", "all"):
        family()
    if which in ("anchors", "all"):
        anchors_check()


if __name__ == "__main__":
    main()
