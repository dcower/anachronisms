#!/usr/bin/env python3
"""Capture 100% real cycle-accurate bsnes_libretro showcase media for SUPER FX2 // AI TURTLE.

Produces:
  1. rom/out/turtle_grid_bsnes.png     : 3x2 gallery of all 6 finished AI-generated artworks
                                         (CASTLE, TREE, ROCKET, FLOWER, CAT, MANDALA) on bsnes.
  2. rom/out/turtle_showcase_bsnes.gif : Animated showcase of the SNES streaming bytecode live
                                         and visibly sketching Castle, Rocket, Flower, Cat, and
                                         Mandala stroke-by-stroke with the glowing OAM turtle cursor!
  3. Milestone PNGs in --brain-dir     : bsnes_turtle_grid.png, bsnes_live_codegen.png,
                                         bsnes_live_sketch.png for visual inspection & board posts.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROM_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROM_DIR.parent
ML_DIR = PROJECT_DIR / "ml"
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"

sys.path.insert(0, str(ROM_DIR))
import verify_rom  # noqa: E402


def run_bsnes(sfc: Path, num_frames: int, holds: list[str], dumps: list[tuple[int, Path]]) -> None:
    cmd = [str(RUNNER), str(BSNES), str(sfc), str(num_frames), "--raw-color"]
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def vp_crop(arr: np.ndarray) -> np.ndarray:
    return arr[32:160, 48:208]


def capture_subject_bsnes(
    sfc: Path,
    prompt_id: int,
    seed: int,
    prog_len: int,
    vm_steps: int,
    tmp: Path,
    tag: str,
) -> tuple[list[tuple[int, Image.Image]], list[tuple[int, Image.Image]], Image.Image]:
    """Run one full animated boot on real bsnes, capturing live codegen frames,
    every distinct live-sketching stroke frame (with glowing OAM turtle cursor!),
    and the clean finished frame!"""
    holds, tap_end = verify_rom.build_seed_holds(prompt_id, seed, start_frame=8, fast_mode=False)

    # On real bsnes, Engine A runs at ~6.9 VBlanks/token; Engine B draws 1 stroke every 3 VBlanks!
    est_llm = int(prog_len * 7.0) + 12
    # Actual visible draw ops <= min(vm_steps, 65), each taking 3 VBlanks
    est_draw = min(vm_steps, 65) * 3 + 35

    gen_start = tap_end + 18
    win_start = max(gen_start + 20, tap_end + int(prog_len * 6.5) - 10)
    win_end = tap_end + est_llm + est_draw

    # snes_runner supports up to 64 --dump events per run -> use 6 + 50 + 1 = 57 dumps!
    gen_sample_frs = sorted(set(int(round(x)) for x in np.linspace(gen_start, win_start - 6, 6)))
    sketch_sample_frs = sorted(set(int(round(x)) for x in np.linspace(win_start, win_end, 50)))
    fin_fr = win_end + 12

    all_frs = sorted(set(gen_sample_frs + sketch_sample_frs + [fin_fr]))
    dumps = [(fr, tmp / f"{tag}_{fr}.ppm") for fr in all_frs]
    run_bsnes(sfc, num_frames=fin_fr + 4, holds=holds, dumps=dumps)

    # Identify exact canvas baseline (empty sky during codegen) vs sketching vs finished
    base_im = Image.open(tmp / f"{tag}_{gen_sample_frs[0]}.ppm").convert("RGB")
    base_vp = vp_crop(np.asarray(base_im))
    fin_im = Image.open(tmp / f"{tag}_{fin_fr}.ppm").convert("RGB")
    fin_vp = vp_crop(np.asarray(fin_im))

    codegen_frames: list[tuple[int, Image.Image]] = []
    sketch_frames: list[tuple[int, Image.Image]] = []
    last_sketch_vp: np.ndarray | None = None

    for fr in all_frs:
        if fr == fin_fr:
            continue
        im = Image.open(tmp / f"{tag}_{fr}.ppm").convert("RGB")
        arr = np.asarray(im)
        vp = vp_crop(arr)
        if np.array_equal(vp, base_vp):
            # Still in Engine A codegen!
            if fr in gen_sample_frs:
                codegen_frames.append((fr, im))
        elif not np.array_equal(vp, fin_vp):
            # Active live sketching (canvas changing and/or glowing OAM turtle cursor visible!)
            if last_sketch_vp is None or not np.array_equal(vp, last_sketch_vp):
                sketch_frames.append((fr, im))
                last_sketch_vp = vp

    return codegen_frames, sketch_frames, fin_im


def capture_all(sfc: Path, golden: dict, out_grid: Path, out_gif: Path, brain_dir: Path | None) -> None:
    cases = golden["prompts"]
    by_name = {c["prompt"]: c for c in cases}
    showcase_order = ["CASTLE", "ROCKET", "FLOWER", "CAT", "MANDALA"]

    grid_tiles: dict[str, Image.Image] = {}
    gif_frames: list[Image.Image] = []
    gif_durations: list[int] = []

    saved_codegen = False
    saved_sketch = False

    with tempfile.TemporaryDirectory(prefix="trtl_media_") as td:
        tmp = Path(td)
        for c in cases:
            name = c["prompt"]
            pid = int(c["prompt_id"])
            seed = int(c["seed"])
            cg, sk, fin = capture_subject_bsnes(
                sfc, pid, seed, int(c["prog_len"]), int(c["vm_steps"]), tmp, name
            )
            fin2x = fin.resize((fin.width * 2, fin.height * 2), Image.Resampling.NEAREST)
            grid_tiles[name] = fin2x
            print(f"  {name:7s} sd={seed:<2d}: {len(cg)} codegen frames, {len(sk)} distinct live sketch strokes captured!")

            # Save milestone PNGs to brain_dir
            if brain_dir and name == "CASTLE" and cg and not saved_codegen:
                brain_dir.mkdir(parents=True, exist_ok=True)
                mid_cg = cg[min(len(cg) - 1, max(0, len(cg) - 2))][1]
                mid_cg.resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_live_codegen.png")
                saved_codegen = True
            if brain_dir and name == "FLOWER" and sk and not saved_sketch:
                brain_dir.mkdir(parents=True, exist_ok=True)
                mid_sk = sk[len(sk) // 2][1]
                mid_sk.resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_live_sketch.png")
                saved_sketch = True

            # Store frames for GIF ordering below
            by_name[name]["_cg"] = cg
            by_name[name]["_sk"] = sk
            by_name[name]["_fin2x"] = fin2x

        # 1. Assemble 3x2 6-Prompt Finished Gallery PNG (authentic [ANM] boot mode!)
        order_grid = ["CASTLE", "TREE", "ROCKET", "FLOWER", "CAT", "MANDALA"]
        tw, th = 512, 448
        pad = 8
        grid = Image.new("RGB", (3 * tw + 4 * pad, 2 * th + 3 * pad), (12, 14, 22))
        for i, name in enumerate(order_grid):
            r, col = divmod(i, 3)
            grid.paste(grid_tiles[name], (pad + col * (tw + pad), pad + r * (th + pad)))
        out_grid.parent.mkdir(parents=True, exist_ok=True)
        grid.save(out_grid)
        print(f"\nSaved {out_grid} ({grid.size[0]}x{grid.size[1]}, {out_grid.stat().st_size:,} B)")
        if brain_dir:
            bp = brain_dir / "bsnes_turtle_grid.png"
            grid.save(bp)
            print(f"Saved {bp}")

        # 2. Assemble Live Animated Showcase GIF (Castle, Rocket, Flower, Cat, Mandala)
        for s_idx, name in enumerate(showcase_order):
            cg = by_name[name]["_cg"]
            sk = by_name[name]["_sk"]
            fin2x = by_name[name]["_fin2x"]

            # Codegen frames: 6 for Castle (show token streaming!), 2 for subsequent subjects
            n_cg = 6 if s_idx == 0 else 2
            if cg:
                idxs = sorted(set(int(round(x)) for x in np.linspace(0, len(cg) - 1, min(n_cg, len(cg)))))
                for k in idxs:
                    gif_frames.append(cg[k][1].resize((512, 448), Image.Resampling.NEAREST))
                    gif_durations.append(150)

            # Live sketching frames: subsample to ~18-24 crisp progressive stroke frames!
            max_sk = 22 if name in ("FLOWER", "MANDALA") else 18
            if sk:
                idxs = sorted(set(int(round(x)) for x in np.linspace(0, len(sk) - 1, min(max_sk, len(sk)))))
                for k in idxs:
                    gif_frames.append(sk[k][1].resize((512, 448), Image.Resampling.NEAREST))
                    gif_durations.append(105)

            # Hold finished masterpiece cleanly for 1.4s!
            gif_frames.append(fin2x)
            gif_durations.append(1400)

        q_frames = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in gif_frames]
        out_gif.parent.mkdir(parents=True, exist_ok=True)
        q_frames[0].save(
            out_gif,
            save_all=True,
            append_images=q_frames[1:],
            duration=gif_durations,
            loop=0,
            optimize=True,
        )
        print(f"Saved {out_gif} ({len(q_frames)} frames, {out_gif.stat().st_size:,} B)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROM_DIR / "out" / "snes_ai_turtle.sfc"))
    ap.add_argument("--golden", default=str(ML_DIR / "out" / "golden_manifest.json"))
    ap.add_argument("--brain-dir", default="/Users/dcower/.gemini/antigravity/brain/14985aea-d61f-4f27-860e-afc4c558b010")
    args = ap.parse_args()

    sfc = Path(args.rom)
    golden = json.loads(Path(args.golden).read_text())
    brain_dir = Path(args.brain_dir) if args.brain_dir else None

    print("=== Capturing Real bsnes 6-Prompt Gallery & Live Sketching Showcase GIF ===")
    capture_all(
        sfc,
        golden,
        ROM_DIR / "out" / "turtle_grid_bsnes.png",
        ROM_DIR / "out" / "turtle_showcase_bsnes.gif",
        brain_dir,
    )


if __name__ == "__main__":
    main()
