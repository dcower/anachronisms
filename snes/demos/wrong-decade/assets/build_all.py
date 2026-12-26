"""Build every WP5 asset in dependency order, then validate + summarize.

    cd snes/demos/wrong-decade/assets && ./run.sh build_all.py [--previews]
(run.sh = `uv run --with numpy --with scipy --with pillow --with trimesh`)
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import OUT, assert_bg1_file, unpack_splats  # noqa: E402


def run(script, *args):
    print(f"==> {script} {' '.join(args)}")
    sys.argv = [script, *args]
    runpy.run_path(str(HERE / script), run_name="__main__")


def main():
    run("gen_teapot.py")
    run("gen_luts.py")
    run("gen_digits.py")
    run("gen_mesh.py", "bunny")
    run("gen_mesh.py", "dragon")
    run("gen_endo.py")
    run("gen_ohshit.py")
    run("gen_family.py")
    run("gen_aniso.py")
    run("gen_digits_morph.py")
    if (HERE / "gen_2d.py").exists():
        run("gen_2d.py")
    run("gen_twist_cards.py")
    run("gen_teapot2d.py")
    # ---- validation ----
    expect = {"teapot_1024.bin": 1024, "bunny_768.bin": 768, "dragon_1024.bin": 1024,
              "dragon_768.bin": 768, "endo_1024.bin": 1024, "endo_768.bin": 768,
              "ohshit_768.bin": 768, "digits_1024.bin": 1024, "digits_1993_512.bin": 512,
              "digits_2026_512.bin": 512, "family_924.bin": 924}
    ranges = {"bunny_768.bin": (32, 175), "dragon_768.bin": (112, 191), "endo_768.bin": (32, 191),
              "digits_1993_512.bin": (32, 111), "digits_2026_512.bin": (112, 191)}
    for f, n in expect.items():
        p = OUT / f
        assert p.stat().st_size == n * 12, f"{f}: size {p.stat().st_size} != {n * 12}"
        assert_bg1_file(p)
        s = unpack_splats(p.read_bytes())
        lo, hi = ranges.get(f, (32, 191))
        assert s["c"].min() >= lo and s["c"].max() <= hi, f"{f}: colors outside [{lo},{hi}]"
        if f == "digits_1024.bin":
            assert ((s["c"] - 32) % 16 == 0).all(), f"{f}: GBUF low nibble must be 0"
        print(f"  OK {f:18s} N={n:5d} col {s['c'].min()}..{s['c'].max()} "
              f"rad_q13 {s['r'].min()}..{s['r'].max()}")
    for f in ("teapot_pal.bin", "teapot_flat2d_pal.bin", "teapot_cel2d_pal.bin", "digits_pal.bin",
              "digits_morph_pal.bin", "bunny_pal.bin", "dragon1024_pal.bin", "morph_pal.bin",
              "endo_pal.bin", "endo_molten_pal.bin", "endo_quench_pal.bin", "ohshit_pal.bin",
              "morph_bunny_endo_pal.bin", "morph_bunny_molten_pal.bin", "family_pal.bin"):
        assert (OUT / f).stat().st_size == 320, f
    for f, sz in (
        ("gbuf_nbin_lut.bin", 256), ("gbuf_bin_normals.bin", 48), ("gbuf_spec_bins.bin", 64),
        ("shade_lut.bin", 512), ("sine256.bin", 256), ("laser_rgb.bin", 6),
        ("fission_radius.bin", 22), ("fission_infl_q88.bin", 22),
        ("kaleido_map.bin", 2048), ("bg1_window_map.bin", 2048), ("kaleido_pal.bin", 320),
        ("hdma_sky_act1.bin", 384), ("hdma_sky_act2.bin", 384), ("hdma_sky_act5.bin", 384),
        ("hdma_mint_ramp.bin", 128), ("hdma_copper_bars.bin", 72), ("hdma_rainbow_bars.bin", 144),
        ("hdma_logo_copper.bin", 512), ("hdma_scroller_grad.bin", 448),
        ("hdma_trench_vofs.bin", 1088), ("trench_skew_q88.bin", 136),
        ("logo_map.bin", 320), ("logo_pal.bin", 32), ("obj_pal.bin", 128),
        ("bg2_stars_map.bin", 4096), ("bg2_stars_pal.bin", 32),
        ("bg2_grid_map.bin", 4096), ("bg2_grid_pal.bin", 32),
        ("bg2_horizon_ridge_map.bin", 4096), ("bg2_horizon_ridge_pal.bin", 32),
        ("bg2_winamp_eq.bin", 480), ("bg2_winamp_pal.bin", 32),
        ("bg2_blueprint_map.bin", 4096), ("bg2_blueprint_pal.bin", 32),
        ("bg2_blueprint_pal_dim.bin", 32),
        ("bg2_twist1_map.bin", 2048), ("bg2_twist2_map.bin", 2048),
        ("bg2_twist_pal.bin", 32), ("bg2_twist_pal_dim.bin", 32),
        ("bg2_teapot2d_map.bin", 2048), ("bg2_teapot2d_pal.bin", 32),
        ("stamp_luts.bin", 35344), ("aniso_stamps.bin", 31232),
        ("aniso_teapot_1024.bin", 2048), ("aniso_bunny_768.bin", 1536),
        ("aniso_dragon_1024.bin", 2048), ("aniso_endo_1024.bin", 2048),
        ("aniso_endo_768.bin", 1536), ("aniso_digits_1024.bin", 2048), ("aniso_ohshit_768.bin", 1536),
        ("aniso_digits_1993_512.bin", 1024), ("aniso_digits_2026_512.bin", 1024),
        ("oam_odometer.bin", 6144), ("oam_font16.bin", 5120), ("oam_band3.bin", 2048),
    ):
        got = (OUT / f).stat().st_size
        assert got == sz, f"{f}: size {got} != {sz}"
    assert (OUT / "logo_tiles.bin").stat().st_size <= 160 * 32
    assert (OUT / "bg2_twist_tiles.bin").stat().st_size <= 140 * 32
    assert (OUT / "bg2_teapot2d_tiles.bin").stat().st_size <= 128 * 32
    assert (OUT / "bg2_horizon_ridge.bin").stat().st_size <= 42 * 32
    assert (OUT / "bg2_stars.bin").stat().st_size <= 64 * 32
    assert (OUT / "bg2_grid.bin").stat().st_size <= 64 * 32
    assert (OUT / "bg2_blueprint.bin").stat().st_size <= 64 * 32
    for sky in ("act1", "act4", "act5"):
        assert (OUT / f"env_{sky}.bin").stat().st_size == 1024
        assert (OUT / f"env_gold_{sky}.bin").stat().st_size == 1024
    for j in ("anchors.json", "master_palette.json", "prefix_infl_q88.json",
              "font16_charmap.json", "font8_charmap.json", "oam_band3_layout.json"):
        assert (OUT / j).exists() and (OUT / j).stat().st_size > 10, j
    total = sum(p.stat().st_size for p in OUT.iterdir() if p.is_file())
    print(f"ALL WP5 assets valid; {len(list(OUT.iterdir()))} files, {total:,} bytes")
    if "--previews" in sys.argv[1:] or "--previews" in sys.orig_argv:
        run("preview.py", "all")


if __name__ == "__main__":
    main()
