#!/usr/bin/env python3
"""Capture real cycle-accurate bsnes_libretro showcase media for
SUPER FX2 // AI SKETCH CODER (snes-ai-sketch/rom/):

  1. rom/out/sketch_grid_bsnes.png     : Crisp 3x2 collage of 6 never-seen OOD
     drawings (HEART 91%, HOUSE 91%, CROWN 93%, SMILEY 87%, SWORD 90%, LETTER A 89%)
  2. rom/out/sketch_showcase_bsnes.gif : Real bsnes animated GIF showing live
     step-by-step residual-guided synthesis (HEART -> HOUSE -> SMILEY -> live
     D-pad user-drawn CUSTOM sketch -> X Residual Diff Overlay!)
  3. High-res individual bsnes PNGs in --brain-dir for visual inspection.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
ROM_DIR = TOOLS_DIR.parent
PROJECT_DIR = ROM_DIR.parent
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES_CORE = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"


def run_bsnes(
    sfc: Path,
    num_frames: int,
    holds: list[tuple[int, int, str]],
    dumps: list[tuple[int, Path]],
) -> None:
    cmd = [str(RUNNER), str(BSNES_CORE), str(sfc), str(num_frames)]
    for s, e, btn in holds:
        cmd.extend(["--hold", f"{s}:{e}:{btn}"])
    for f, p in dumps:
        cmd.extend(["--dump", f"{f}:{p}"])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_2x(ppm: Path) -> Image.Image:
    im = Image.open(ppm).convert("RGB")
    return im.resize((im.width * 2, im.height * 2), Image.NEAREST)


def capture_6panel_gallery(sfc: Path, out_grid: Path, brain_dir: Path | None) -> None:
    """Capture 6 iconic unseen OOD shapes (HEART, HOUSE, CROWN, SMILEY, SWORD, LETTER A)
    plus Residual Diff Overlay on HOUSE, all on real bsnes_libretro!
    """
    # Presets: 0=HEART, 1=SMILEY, 2=HOUSE, 3=SWORD, 4=STAR, 5=CROWN, ..., 9=LETTER A
    wanted = {0: "heart", 1: "smiley", 2: "house", 3: "sword", 5: "crown", 9: "letter_a"}
    holds: list[tuple[int, int, str]] = []
    dumps: list[tuple[int, Path]] = []

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        t = 340
        dumps.append((t, td_p / "p0.ppm"))  # HEART

        for p_idx in range(1, 10):
            t += 6
            holds.append((t, t + 2, "R"))
            if p_idx in wanted:
                t += 8
                holds.append((t, t + 2, "A"))
                t += 350
                dumps.append((t, td_p / f"p{p_idx}.ppm"))
                if p_idx == 2:
                    # Also capture HOUSE Residual Diff Overlay!
                    t += 6
                    holds.append((t, t + 2, "X"))
                    t += 12
                    dumps.append((t, td_p / "p2_diff.ppm"))
                    t += 6
                    holds.append((t, t + 2, "X"))
                    t += 8
            else:
                t += 6

        run_bsnes(sfc, t + 10, holds, dumps)

        # Build crisp 3x2 collage (512x448 per tile with 8px dark divider)
        order = [0, 2, 5, 1, 3, 9]
        tw, th = 512, 448
        gap = 8
        grid_im = Image.new("RGB", (3 * tw + 2 * gap, 2 * th + gap), (8, 12, 24))
        for idx, p_idx in enumerate(order):
            tile = load_2x(td_p / f"p{p_idx}.ppm")
            col, row = idx % 3, idx // 3
            grid_im.paste(tile, (col * (tw + gap), row * (th + gap)))

        out_grid.parent.mkdir(parents=True, exist_ok=True)
        grid_im.save(out_grid)
        print(f"Saved 6-panel OOD bsnes gallery -> {out_grid} ({grid_im.size})")

        if brain_dir:
            brain_dir.mkdir(parents=True, exist_ok=True)
            grid_im.save(brain_dir / "sketch_grid_bsnes.png")
            load_2x(td_p / "p0.ppm").save(brain_dir / "sketch_heart_bsnes.png")
            load_2x(td_p / "p2.ppm").save(brain_dir / "sketch_house_bsnes.png")
            load_2x(td_p / "p2_diff.ppm").save(brain_dir / "sketch_house_diff_bsnes.png")
            load_2x(td_p / "p5.ppm").save(brain_dir / "sketch_crown_bsnes.png")


def capture_animated_gif(sfc: Path, out_gif: Path, brain_dir: Path | None) -> None:
    """Capture real bsnes animated GIF in 4 clean acts (each <= 32 dumps so we
    stay well under snes_runner's dump cap!):
      Act 1: HEART (91%) live step-by-step synthesis + X Residual Diff flash
      Act 2: HOUSE (91%) live step-by-step synthesis (carving door & windows!) + X Diff
      Act 3: SMILEY (87%) live step-by-step synthesis (carving eyes & smile!)
      Act 4: LIVE D-Pad + B custom user drawing -> press A -> SuperFX codes it to 87%!
    """
    all_frames: list[tuple[Image.Image, int]] = []

    def append_deduped(frame_pairs: list[tuple[Path, int]]) -> None:
        prev_sig: np.ndarray | None = None
        for p, dur_ms in frame_pairs:
            im = Image.open(p).convert("RGB")
            arr = np.array(im)
            sig = np.concatenate([
                arr[0:16, :, :].ravel(),
                arr[24:120, 144:240, :].ravel(),
                arr[128:184, :, :].ravel(),
                arr[24:120:6, 16:112:6, :].ravel(),
            ])
            if prev_sig is not None and np.array_equal(sig, prev_sig):
                if all_frames and dur_ms > all_frames[-1][1]:
                    all_frames[-1] = (all_frames[-1][0], dur_ms)
                continue
            prev_sig = sig
            all_frames.append((im.resize((im.width * 2, im.height * 2), Image.NEAREST), dur_ms))

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)

        # ---- Act 1: HEART (Preset 0 on boot, 7 steps ~252 VBlanks) ----
        a1_seq = [(f, 260) for f in range(8, 276, 16)] + [(295, 1100), (315, 850)]
        a1_holds = [(302, 304, "X")]
        a1_dumps = [(f, td_p / f"a1_{f:04d}.ppm") for f, _ in a1_seq]
        run_bsnes(sfc, 320, a1_holds, a1_dumps)
        append_deduped([(td_p / f"a1_{f:04d}.ppm", d) for f, d in a1_seq])

        # ---- Act 2: HOUSE (Preset 2: R, R, A -> 8 steps ~294 VBlanks + X Diff!) ----
        t0 = 285
        a2_holds = [(t0, t0 + 2, "R"), (t0 + 8, t0 + 10, "R"), (t0 + 18, t0 + 20, "A")]
        s2 = t0 + 22
        a2_seq = [(t0 + 16, 450)] + [(f, 260) for f in range(s2 + 12, s2 + 316, 16)]
        done2 = s2 + 330
        a2_seq += [(done2, 1100), (done2 + 20, 900)]
        a2_holds.append((done2 + 6, done2 + 8, "X"))
        a2_dumps = [(f, td_p / f"a2_{f:04d}.ppm") for f, _ in a2_seq]
        run_bsnes(sfc, done2 + 25, a2_holds, a2_dumps)
        append_deduped([(td_p / f"a2_{f:04d}.ppm", d) for f, d in a2_seq])

        # ---- Act 3: SMILEY (Preset 1: R, A -> 8 steps ~296 VBlanks!) ----
        a3_holds = [(t0, t0 + 2, "R"), (t0 + 10, t0 + 12, "A")]
        s3 = t0 + 14
        a3_seq = [(t0 + 8, 450)] + [(f, 260) for f in range(s3 + 12, s3 + 316, 16)] + [(s3 + 330, 1100)]
        a3_dumps = [(f, td_p / f"a3_{f:04d}.ppm") for f, _ in a3_seq]
        run_bsnes(sfc, s3 + 335, a3_holds, a3_dumps)
        append_deduped([(td_p / f"a3_{f:04d}.ppm", d) for f, d in a3_seq])

        # ---- Act 4: LIVE CUSTOM D-PAD DRAWN SKETCH (SELECT -> D-Pad+B -> A!) ----
        t = 285
        a4_holds: list[tuple[int, int, str]] = [(t, t + 2, "SELECT")]
        t += 10
        a4_seq: list[tuple[int, int]] = [(t - 2, 450)]

        def tap(btn: str, hold_b: bool = False) -> None:
            nonlocal t
            a4_holds.append((t, t + 2, btn))
            if hold_b:
                a4_holds.append((t, t + 3, "B"))
            t += 6

        for _ in range(4):
            tap("LEFT")
        a4_holds.append((t, t + 2, "B"))
        t += 6
        for i in range(7):
            tap("RIGHT", hold_b=True)
            if i in (1, 3, 6):
                a4_seq.append((t - 1, 160))
        for _ in range(3):
            tap("LEFT")
        for _ in range(4):
            tap("UP")
        a4_holds.append((t, t + 2, "B"))
        t += 6
        for i in range(7):
            tap("DOWN", hold_b=True)
            if i in (1, 3, 6):
                a4_seq.append((t - 1, 160))
        a4_seq.append((t + 2, 650))

        t += 8
        a4_holds.append((t, t + 2, "A"))
        a4_seq += [(f, 260) for f in range(t + 14, t + 206, 18)]
        custom_done_f = t + 225
        a4_seq.append((custom_done_f, 1500))
        a4_dumps = [(f, td_p / f"a4_{f:04d}.ppm") for f, _ in a4_seq]
        run_bsnes(sfc, custom_done_f + 10, a4_holds, a4_dumps)
        append_deduped([(td_p / f"a4_{f:04d}.ppm", d) for f, d in a4_seq])

        if brain_dir:
            brain_dir.mkdir(parents=True, exist_ok=True)
            load_2x(td_p / f"a4_{custom_done_f:04d}.ppm").save(brain_dir / "sketch_custom_dpad_bsnes.png")

        # Quantize cleanly with adaptive palette (zero dithering -> razor-sharp 16-bit pixels!)
        pal_frames = [
            im.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
            for im, _ in all_frames
        ]
        durs = [d for _, d in all_frames]
        out_gif.parent.mkdir(parents=True, exist_ok=True)
        pal_frames[0].save(
            out_gif,
            save_all=True,
            append_images=pal_frames[1:],
            duration=durs,
            loop=0,
            optimize=True,
        )
        kb = out_gif.stat().st_size / 1024.0
        print(f"Saved real bsnes animated GIF -> {out_gif} ({len(pal_frames)} frames, {kb:.1f} KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_ai_sketch.sfc"))
    ap.add_argument("--grid-out", default=str(ROM_DIR / "out" / "sketch_grid_bsnes.png"))
    ap.add_argument("--gif-out", default=str(ROM_DIR / "out" / "sketch_showcase_bsnes.gif"))
    ap.add_argument("--brain-dir", default=None, help="Optional brain artifact folder for PNG inspection")
    args = ap.parse_args()

    sfc = Path(args.sfc)
    brain = Path(args.brain_dir) if args.brain_dir else None
    capture_6panel_gallery(sfc, Path(args.grid_out), brain)
    capture_animated_gif(sfc, Path(args.gif_out), brain)


if __name__ == "__main__":
    main()
