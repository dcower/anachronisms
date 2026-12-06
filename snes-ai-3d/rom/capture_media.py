#!/usr/bin/env python3
"""Capture authentic cycle-accurate bsnes showcase GIF & 6-prompt 3D collage PNG
for SUPER FX2 // AI 3D MESH CODER (snes-ai-3d/rom/out/snes_ai_3d.sfc).

Outputs:
  - rom/out/mesh3d_grid_bsnes.png     : 3x2 gallery of all 6 AI-coded 3D subjects on real bsnes
  - rom/out/mesh3d_showcase_bsnes.gif : Animated showcase showing live 3D bytecode streaming,
                                        solid Star-Fox 3D turntable orbit, wireframe toggle,
                                        and spinning Mech, Tower, Satellite, Crystal & Rocket!
  - Optional milestone PNGs in --brain-dir for visual inspection.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROM_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROM_DIR.parent
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES_CORE = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"


def run_bsnes(
    sfc_path: Path,
    num_frames: int,
    holds: list[str],
    dumps: list[tuple[int, Path]],
) -> None:
    cmd = [str(RUNNER), str(BSNES_CORE), str(sfc_path), str(num_frames), "--raw-color"]
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def load_2x(ppm_path: Path) -> Image.Image:
    return Image.open(ppm_path).convert("RGB").resize((512, 448), Image.Resampling.NEAREST)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_ai_3d.sfc"))
    ap.add_argument("--brain-dir", default=None, help="Directory to also save inspection PNGs")
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    out_dir = ROM_DIR / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    brain_dir = Path(args.brain_dir) if args.brain_dir else None
    if brain_dir:
        brain_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="m3d1_media_") as td:
        tmp = Path(td)

        # ---- 1. Capture 3x2 6-Prompt Gallery (all 6 subjects at crisp hero angle on bsnes!) ----
        print("Capturing 6-prompt 3D gallery on cycle-accurate bsnes...")
        grid_imgs: list[Image.Image] = []
        for pid in range(6):
            holds = []
            f = 8
            # Pause turntable right after hero angle? No: pause early -> exact (24,18) hero angle!
            holds.append(f"{f}:{f+1}:START")
            f += 4
            for _ in range(pid):
                holds.append(f"{f}:{f+1}:R")
                f += 4
            ppm = tmp / f"grid_p{pid}.ppm"
            run_bsnes(sfc_path, num_frames=440, holds=holds, dumps=[(439, ppm)])
            grid_imgs.append(Image.open(ppm).convert("RGB"))

        # Assemble 3x2 collage at 2x crisp pixel-art scale (1536 x 896)
        tile_w, tile_h = 512, 448
        pad = 8
        grid = Image.new("RGB", (tile_w * 3 + pad * 4, tile_h * 2 + pad * 3), (8, 11, 20))
        for idx, im in enumerate(grid_imgs):
            r, c = divmod(idx, 3)
            x = pad + c * (tile_w + pad)
            y = pad + r * (tile_h + pad)
            grid.paste(im.resize((tile_w, tile_h), Image.Resampling.NEAREST), (x, y))

        grid_out = out_dir / "mesh3d_grid_bsnes.png"
        grid.save(grid_out)
        print(f"Wrote {grid_out} ({grid.size[0]}x{grid.size[1]})")
        if brain_dir:
            grid.save(brain_dir / "bsnes_mesh3d_grid.png")

        # ---- 2. Capture Showcase GIF: Live Codegen -> Solid Spin -> Wireframe -> All 6 Spinning! ----
        print("Capturing live animated showcase on cycle-accurate bsnes...")
        gif_frames: list[Image.Image] = []
        gif_durations: list[int] = []

        # Segment A: STARFIGHTER live LLM codegen streaming (frames 40..360) + smooth 3D spin + wireframe!
        seg_a_dumps: list[tuple[int, Path]] = []
        # 8 frames of live 3D bytecode streaming onto HUD
        for fr in (50, 95, 140, 185, 230, 275, 320, 355):
            seg_a_dumps.append((fr, tmp / f"sa_gen_{fr}.ppm"))
        # 18 frames of smooth solid 3D turntable orbit (every 4 VBlanks)
        for k in range(18):
            fr = 390 + k * 4
            seg_a_dumps.append((fr, tmp / f"sa_sol_{k:02d}.ppm"))
        # Tap X at frame 466 to toggle Wireframe ON, capture 8 wireframe spin frames!
        holds_a = ["466:467:X"]
        for k in range(8):
            fr = 472 + k * 4
            seg_a_dumps.append((fr, tmp / f"sa_wir_{k:02d}.ppm"))

        run_bsnes(sfc_path, num_frames=510, holds=holds_a, dumps=seg_a_dumps)

        for fr in (50, 95, 140, 185, 230, 275, 320, 355):
            gif_frames.append(load_2x(tmp / f"sa_gen_{fr}.ppm"))
            gif_durations.append(160)
        for k in range(18):
            gif_frames.append(load_2x(tmp / f"sa_sol_{k:02d}.ppm"))
            gif_durations.append(75)
        for k in range(8):
            gif_frames.append(load_2x(tmp / f"sa_wir_{k:02d}.ppm"))
            gif_durations.append(85)

        if brain_dir:
            load_2x(tmp / "sa_gen_230.ppm").save(brain_dir / "bsnes_live_codegen.png")
            load_2x(tmp / "sa_sol_00.ppm").save(brain_dir / "bsnes_starfighter_solid.png")
            load_2x(tmp / "sa_wir_03.ppm").save(brain_dir / "bsnes_starfighter_wireframe.png")

        # Segment B..F: Smooth spinning 3D orbits of MECH, TOWER, SATELLITE, CRYSTAL, ROCKET!
        for pid in range(1, 6):
            holds_p = []
            f = 8
            for _ in range(pid):
                holds_p.append(f"{f}:{f+1}:R")
                f += 4
            # Wait for LLM + compile (max ~430 frames), then capture 12 smooth spin frames (every 4 VBlanks)
            dumps_p = [(450 + k * 4, tmp / f"sp{pid}_{k:02d}.ppm") for k in range(12)]
            run_bsnes(sfc_path, num_frames=505, holds=holds_p, dumps=dumps_p)
            for k in range(12):
                gif_frames.append(load_2x(tmp / f"sp{pid}_{k:02d}.ppm"))
                gif_durations.append(75)

        # Quantize & save crisp animated GIF
        gif_out = out_dir / "mesh3d_showcase_bsnes.gif"
        pal_frames = [im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for im in gif_frames]
        pal_frames[0].save(
            gif_out,
            save_all=True,
            append_images=pal_frames[1:],
            duration=gif_durations,
            loop=0,
            optimize=True,
        )
        print(f"Wrote {gif_out} ({len(gif_frames)} frames, {gif_out.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
