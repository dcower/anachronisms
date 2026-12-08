#!/usr/bin/env python3
"""One-command artifact refresh pipeline for SUPER FX2 // 2026 RELICS (snes-superfx-3dgs).

Rebuilds the unified + standalone .sfc cartridges, verifies 0.0 MAE in bsnes + snes9x,
re-records all real-time 1x NTSC bsnes GIFs and VFX showcase media, and optionally
syncs the refreshed artifacts into an external mirror (e.g. anachronisms/snes/gaussian-splats).

Usage:
    uv run --with pillow --with numpy snes-superfx-3dgs/rom/refresh_artifacts.py
    uv run --with pillow --with numpy snes-superfx-3dgs/rom/refresh_artifacts.py --sync /path/to/anachronisms/snes/gaussian-splats
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROM_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROM_DIR.parent
OUT_DIR = ROM_DIR / "out"

STANDALONE_SCENES = [
    ("vision_pro", "snes_vision_pro.sfc"),
    ("iced_boba", "snes_iced_boba.sfc"),
    ("mario", "snes_mario.sfc"),
    ("link", "snes_link.sfc"),
]


def run_step(label: str, cmd: list[str]) -> None:
    print(f"\n==> {label}")
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True)
    dt = time.perf_counter() - t0
    print(f"    done in {dt:.1f}s")


def sync_to_target(dst: Path) -> None:
    print(f"\n==> Syncing refreshed artifacts -> {dst}")
    assert dst.exists(), f"Sync destination does not exist: {dst}"

    rel_files = [
        "rom/build.py",
        "rom/verify_rom.py",
        "rom/make_gifs.py",
        "rom/make_vfx_media.py",
        "rom/refresh_artifacts.py",
        "rom/tools/gen_assets.py",
        "rom/src/main.asm",
        "rom/src/gsu_3dgs.asm",
        "rom/out/snes_3dgs.sfc",
        "rom/out/snes_3dgs.sym",
        "rom/out/rom_metrics.json",
        "rom/out/stamp_luts.bin",
        "rom/out/vfx_grid_bsnes.png",
        "rom/out/vfx_showcase_bsnes.gif",
    ]
    for _, fname in STANDALONE_SCENES:
        p = OUT_DIR / fname
        if p.exists():
            rel_files.append(f"rom/out/{fname}")

    for rel in rel_files:
        src_p = PROJECT_DIR / rel
        if src_p.exists():
            dst_p = dst / rel
            dst_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_p, dst_p)

    for sub in ("rom/out/screenshots", "rom/out/gifs"):
        src_d = PROJECT_DIR / sub
        dst_d = dst / sub
        if src_d.exists():
            dst_d.mkdir(parents=True, exist_ok=True)
            for item in src_d.iterdir():
                if item.is_file() and not item.name.startswith("."):
                    shutil.copy2(item, dst_d / item.name)

    print("    sync complete.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Rebuild ROMs, verify in bsnes/snes9x, and re-record all 3DGS GIFs.")
    ap.add_argument("--skip-build", action="store_true", help="Skip rebuilding unified + standalone .sfc ROMs")
    ap.add_argument("--skip-standalone", action="store_true", help="Skip rebuilding the 4 standalone single-scene .sfc ROMs")
    ap.add_argument("--skip-verify", action="store_true", help="Skip dual-emulator verify_rom.py check")
    ap.add_argument("--skip-gifs", action="store_true", help="Skip re-recording 4-scene + showcase bsnes GIFs")
    ap.add_argument("--skip-vfx", action="store_true", help="Skip re-recording 6-mode VFX grid PNG + showcase GIF")
    ap.add_argument("--sync", type=Path, default=None, help="Optional destination directory to copy refreshed artifacts into")
    args = ap.parse_args()

    py = sys.executable
    t_all = time.perf_counter()

    if not args.skip_build:
        run_step("Build unified 4-scene ROM (snes_3dgs.sfc)", [py, str(ROM_DIR / "build.py")])
        if not args.skip_standalone:
            for slug, fname in STANDALONE_SCENES:
                run_step(
                    f"Build standalone ROM ({fname})",
                    [py, str(ROM_DIR / "build.py"), "--scene", slug, "--out", str(OUT_DIR / fname)],
                )

    if not args.skip_verify:
        run_step("Verify ROM in bsnes + snes9x & refresh screenshots", [py, str(ROM_DIR / "verify_rom.py")])

    if not args.skip_gifs:
        run_step("Re-record 1x bsnes scene + showcase GIFs", [py, str(ROM_DIR / "make_gifs.py")])

    if not args.skip_vfx:
        run_step("Re-record 1x bsnes 6-mode VFX grid & showcase GIF", [py, str(ROM_DIR / "make_vfx_media.py")])

    if args.sync is not None:
        sync_to_target(args.sync)

    print(f"\nAll requested 3DGS artifacts refreshed in {time.perf_counter() - t_all:.1f}s.")


if __name__ == "__main__":
    main()
