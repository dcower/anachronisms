#!/usr/bin/env python3
"""Capture authentic cycle-accurate bsnes showcase GIF & 6-prompt 3x2 collage PNG
from the unmodified 128 KB snes-ai-jit/rom/out/snes_ai_jit.sfc cartridge!

Outputs:
  - snes-ai-jit/rom/out/jit_showcase_bsnes.gif (2x nearest-neighbor 512x448)
    showing raw GSU-2 hex bytes + assembly streaming into Cart SRAM $70:0130
    followed immediately by blazing live PBR=$70 native execution across all
    6 trained prompts (PLASMA, VORTEX, TUNNEL, MOIRE, WARP, NEBULA).
  - snes-ai-jit/rom/out/jit_grid_bsnes.png (3x2 gallery of all 6 prompts).
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
ROM_DIR = TOOLS_DIR.parent
REPO_ROOT = ROM_DIR.parent.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES_CORE = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
SFC_PATH = ROM_DIR / "out" / "snes_ai_jit.sfc"


def capture_bsnes_frames(
    holds: list[str], frame_indices: list[int], tmp_dir: Path, tag: str
) -> list[Image.Image]:
    """Capture a list of frames in chunks of <= 60 dumps per snes_runner call."""
    out_imgs: dict[int, Image.Image] = {}
    unique_sorted = sorted(set(frame_indices))
    for i in range(0, len(unique_sorted), 60):
        chunk = unique_sorted[i : i + 60]
        cmd = [str(RUNNER), str(BSNES_CORE), str(SFC_PATH), str(max(chunk) + 1), "--raw-color"]
        for h in holds:
            cmd.extend(["--hold", h])
        paths = []
        for fr in chunk:
            p = tmp_dir / f"{tag}_f{fr}.ppm"
            paths.append((fr, p))
            cmd.extend(["--dump", f"{fr}:{p}"])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        for fr, p in paths:
            out_imgs[fr] = Image.open(p).convert("RGB")
    return [out_imgs[fr] for fr in frame_indices]


def vibe_holds(vibe_id: int) -> tuple[list[str], int]:
    holds: list[str] = []
    f = 6
    for _ in range(vibe_id):
        holds.append(f"{f}:{f + 1}:R")
        f += 4
    return holds, f


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-gif", default=str(ROM_DIR / "out" / "jit_showcase_bsnes.gif"))
    ap.add_argument("--out-grid", default=str(ROM_DIR / "out" / "jit_grid_bsnes.png"))
    ap.add_argument("--brain-dir", default=None, help="Optional dir to also save key PNGs for inspection")
    args = ap.parse_args()

    # Known exact bsnes t=0 completion frames from verify_rom.py:
    # PLASMA:147, VORTEX:141, TUNNEL:148, MOIRE:135, WARP:192, NEBULA:179
    vibe_specs = [
        ("plasma", 0, 147, True),   # Show live raw GSU-2 hex+asm streaming + animation
        ("vortex", 1, 141, True),   # Show live codegen + spinning vortex
        ("tunnel", 2, 148, False),  # Live animation
        ("moire",  3, 135, False),  # Live 20 FPS animation
        ("warp",   4, 192, False),  # Live animation
        ("nebula", 5, 179, False),  # Live animation
    ]

    gif_frames: list[Image.Image] = []
    gif_durations: list[int] = []
    grid_tiles: list[Image.Image] = []
    live_emit_img: Image.Image | None = None

    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)
        for name, vid, t0_fr, show_codegen in vibe_specs:
            holds, last_tap = vibe_holds(vid)
            frames_to_grab: list[int] = []
            gen_count = 0
            if show_codegen:
                # Sample live raw hex + GSU-2 assembly streaming into Cart SRAM $70:0130!
                gen_start = last_tap + 18
                gen_end = t0_fr - 12
                n_gen = 8
                gen_frames = [
                    gen_start + (gen_end - gen_start) * k // (n_gen - 1) for k in range(n_gen)
                ]
                frames_to_grab.extend(gen_frames)
                gen_count = len(gen_frames)

            # Sample 12 live animated frames (every 4 VBlanks = ~0.8s smooth motion!)
            anim_frames = [t0_fr + k * 4 for k in range(12)]
            frames_to_grab.extend(anim_frames)

            imgs = capture_bsnes_frames(holds, frames_to_grab, tmp_dir, name)
            if show_codegen and live_emit_img is None:
                # Grab mid-generation frame showing live raw hex bytes streaming!
                live_emit_img = imgs[gen_count // 2]

            # Save crisp non-blanked frame near t0+24 for the 3x2 grid collage
            tile_cands = capture_bsnes_frames(holds, [t0_fr + 24 + k for k in range(4)], tmp_dir, f"{name}_tile")
            chosen_tile = tile_cands[0]
            for cand in tile_cands:
                if cand.getpixel((0, 220)) == cand.getpixel((0, 0)):
                    chosen_tile = cand
                    break
            grid_tiles.append(chosen_tile)

            # Append upscaled 2x (512x448) frames to GIF
            for idx, im in enumerate(imgs):
                up = im.resize((512, 448), Image.Resampling.NEAREST)
                gif_frames.append(up)
                if idx < gen_count:
                    gif_durations.append(120)
                else:
                    gif_durations.append(80)

    # 1. Build 3x2 collage PNG (2x nearest-neighbor tiles with crisp dark gutters)
    tw, th = 512, 448
    pad = 8
    grid_w = 3 * tw + 4 * pad
    grid_h = 2 * th + 3 * pad
    grid_img = Image.new("RGB", (grid_w, grid_h), (8, 10, 16))
    for i, tile in enumerate(grid_tiles):
        r, c = divmod(i, 3)
        x = pad + c * (tw + pad)
        y = pad + r * (th + pad)
        grid_img.paste(tile.resize((tw, th), Image.Resampling.NEAREST), (x, y))

    out_grid = Path(args.out_grid)
    out_grid.parent.mkdir(parents=True, exist_ok=True)
    grid_img.save(out_grid, optimize=True)
    print(f"Saved 6-prompt bsnes collage -> {out_grid} ({grid_img.size}, {out_grid.stat().st_size:,} B)")

    # 2. Save animated GIF (quantized with global adaptive palette for crisp pixel art)
    out_gif = Path(args.out_gif)
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    pal_frames = [f.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) for f in gif_frames]
    pal_frames[0].save(
        out_gif,
        save_all=True,
        append_images=pal_frames[1:],
        duration=gif_durations,
        loop=0,
        optimize=True,
    )
    print(f"Saved animated bsnes showcase GIF -> {out_gif} ({len(pal_frames)} frames, {out_gif.stat().st_size:,} B)")

    if args.brain_dir:
        bdir = Path(args.brain_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        grid_img.save(bdir / "bsnes_jit_grid.png", optimize=True)
        if live_emit_img is not None:
            live_emit_img.resize((512, 448), Image.Resampling.NEAREST).save(bdir / "bsnes_live_emit.png")
        # Also capture X-toggled framed iconified SNES Controls panel for visual inspection
        with tempfile.TemporaryDirectory() as td_ctrl:
            ctrl_imgs = capture_bsnes_frames(["160:162:X"], [174, 175, 176, 177], Path(td_ctrl), "ctrl")
            ctrl_im = ctrl_imgs[0]
            for c in ctrl_imgs:
                if c.getpixel((0, 220)) == c.getpixel((0, 0)):
                    ctrl_im = c
                    break
            ctrl_im.resize((512, 448), Image.Resampling.NEAREST).save(bdir / "bsnes_jit_controls.png")
        print(f"Copied inspection PNGs to {bdir}")


if __name__ == "__main__":
    main()
