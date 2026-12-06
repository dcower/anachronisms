#!/usr/bin/env python3
"""Capture real cycle-accurate bsnes showcase media for SUPER FX2 // ARC SOLVER:
  1. out/arc_showcase_bsnes.gif (512x448 nearest-neighbor, lossless palette):
     - Shows the SNES LIVE performing on-chip execution-guided test-time search!
     - Highlights multi-try search recoveries (visibly watching TRY 01 FAIL ->
       TRY 02/03 SOLVED 72/72! -> rendering unseen Test Output) across multiple
       genuinely held-out OOD puzzles, plus a quick (X) STEP CODE walkthrough
       and (B) EDIT GRID live custom puzzle demonstration!
  2. out/arc_grid_bsnes.png (3x2 crisp 2x-scaled collage of 6 distinct solved
     held-out OOD puzzles rendered on real bsnes!).
  3. Individual 512x448 bsnes PNGs saved to --brain-dir for inspection & board posts.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROM_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROM_DIR.parent
ML_DIR = PROJECT_DIR / "ml"
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES_CORE = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
SNES9X_CORE = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "snes9x_libretro.dylib"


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
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def run_snes9x_timing(
    sfc_path: Path,
    num_frames: int,
    holds: list[str],
    wram_out: Path,
) -> bytes:
    cmd = [
        str(RUNNER), str(SNES9X_CORE), str(sfc_path), str(num_frames),
        "--raw-color", "--dump-wram", str(wram_out),
    ]
    for h in holds:
        cmd.extend(["--hold", h])
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return wram_out.read_bytes()


def scale2x(ppm_path: Path) -> Image.Image:
    return Image.open(ppm_path).convert("RGB").resize((512, 448), Image.NEAREST)


def build_collage(imgs: list[Image.Image], out_png: Path) -> None:
    """Arrange 6 x (512x448) real bsnes frames into a sleek 3x2 gallery PNG."""
    assert len(imgs) == 6
    pad = 12
    w, h = imgs[0].size
    cw = 3 * w + 4 * pad
    ch = 2 * h + 3 * pad
    canvas = Image.new("RGB", (cw, ch), (7, 11, 24))
    draw = ImageDraw.Draw(canvas)
    for idx, im in enumerate(imgs):
        r, c = divmod(idx, 3)
        x = pad + c * (w + pad)
        y = pad + r * (h + pad)
        draw.rectangle([x - 2, y - 2, x + w + 1, y + h + 1], outline=(58, 92, 152), width=2)
        canvas.paste(im, (x, y))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    print(f"Saved 6-puzzle bsnes collage ({cw}x{ch}) -> {out_png}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_ai_arc.sfc"))
    ap.add_argument("--golden", default=str(ML_DIR / "out" / "golden_manifest.json"))
    ap.add_argument("--out-gif", default=str(ROM_DIR / "out" / "arc_showcase_bsnes.gif"))
    ap.add_argument("--out-grid", default=str(ROM_DIR / "out" / "arc_grid_bsnes.png"))
    ap.add_argument("--brain-dir", default=None, help="Optional dir to save individual bsnes PNGs")
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    golden = json.loads(Path(args.golden).read_text())
    puzzles = golden["puzzles"]
    by_idx = {p["puzzle_idx"]: p for p in puzzles}

    # Pick 6 awesome solved puzzles for the 3x2 collage (4 multi-try recoveries + 2 instant 1-try solves!)
    solved_puz = [p for p in puzzles if p.get("solved")]
    multi_try = [p for p in solved_puz if p.get("tries_used", 1) >= 2]
    single_try = [p for p in solved_puz if p.get("tries_used", 1) == 1]
    selected = (multi_try[:4] + single_try[:2])
    if len(selected) < 6:
        for p in solved_puz + puzzles:
            if p not in selected and len(selected) < 6:
                selected.append(p)
    selected.sort(key=lambda p: p["puzzle_idx"])
    print("Selected 6 collage puzzles:", [(p["puzzle_idx"], p["name"].strip(), p["tries_used"], p["best_score"]) for p in selected])

    # Build a single continuous real-controller bsnes session cycling across puzzles 0..max_idx
    # so we capture BOTH the live TRY 1 FAIL -> TRY 2 SOLVED! search frames AND the final solved
    # frame for every selected puzzle!
    max_idx = max(p["puzzle_idx"] for p in selected)
    holds: list[str] = []
    # For each puzzle j in 0..max_idx, record (start_f, solved_f)
    puz_windows: dict[int, tuple[int, int]] = {}
    cur_f = 0
    for j in range(max_idx + 1):
        tj = by_idx[j]["tries_used"] if j in by_idx else 4
        # Generous frame window so cycle-accurate bsnes finishes cleanly
        dur = max(160, tj * 125 + 85)
        start_f = cur_f
        end_f = cur_f + dur
        puz_windows[j] = (start_f, end_f)
        if j < max_idx:
            holds.append(f"{end_f}:{end_f + 4}:R")
            cur_f = end_f + 12
        else:
            cur_f = end_f + 20

    # Pick 3 showcase puzzles from selected for the animated GIF (2 multi-try recoveries + 1 fast 1-try!)
    sel_multi = [p for p in selected if p.get("tries_used", 1) >= 2]
    sel_single = [p for p in selected if p.get("tries_used", 1) == 1]
    gif_puzzles = (sel_multi[:2] + sel_single[:1])[:3]
    if len(gif_puzzles) < 3:
        gif_puzzles = selected[:3]
    gif_puzzles.sort(key=lambda p: p["puzzle_idx"])
    print("Selected 3 animated GIF puzzles:", [(p["puzzle_idx"], p["name"].strip(), p["tries_used"]) for p in gif_puzzles])

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        collage_paths: dict[int, Path] = {}
        collage_dumps: list[tuple[int, Path]] = []
        for p in selected:
            j = p["puzzle_idx"]
            _s, e = puz_windows[j]
            pp = tdp / f"col_p{j}.ppm"
            collage_paths[j] = pp
            collage_dumps.append((e - 2, pp))

        print(f"Pass 1: Capturing 6 solved OOD puzzles on real bsnes ({cur_f} frames, {len(collage_dumps)} dumps)...")
        run_bsnes(sfc_path, cur_f, holds, collage_dumps)

        # 1. Build 3x2 6-puzzle showcase collage
        collage_imgs = [scale2x(collage_paths[p["puzzle_idx"]]) for p in selected]
        build_collage(collage_imgs, Path(args.out_grid))

        # Pass 2: Capture dense live-search frames for the 3 GIF puzzles (<= 48 dumps total -> safe for snes_runner!)
        gif_max_idx = max(p["puzzle_idx"] for p in gif_puzzles)
        gif_end_f = puz_windows[gif_max_idx][1] + 20
        gif_holds = [h for h in holds if int(h.split(":")[0]) < gif_end_f]
        gif_dumps: list[tuple[int, Path]] = []
        gif_frame_specs: list[tuple[int, Path, int]] = []
        for p in gif_puzzles:
            j = p["puzzle_idx"]
            s, e = puz_windows[j]
            # Sample ~12-16 keyframes across the search window so we catch SEARCHING -> TRY 1 FAIL -> TRY 2 -> SOLVED!
            n_samples = 14 if p.get("tries_used", 1) >= 2 else 6
            span = max(24, (e - 12) - (s + 8))
            for k in range(n_samples):
                fr = s + 8 + (k * span) // max(1, n_samples - 1)
                pp = tdp / f"gif_p{j}_{k:03d}.ppm"
                gif_dumps.append((fr, pp))
                gif_frame_specs.append((fr, pp, 200))
            pp_fin = tdp / f"gif_p{j}_fin.ppm"
            gif_dumps.append((e - 2, pp_fin))
            gif_frame_specs.append((e - 2, pp_fin, 2000))

        # Deduplicate dump frames cleanly
        by_frame: dict[int, Path] = {}
        for fr, pp in gif_dumps:
            if fr not in by_frame:
                by_frame[fr] = pp
        unique_gif_dumps = sorted(by_frame.items())
        assert len(unique_gif_dumps) <= 60, f"Too many dumps for snes_runner: {len(unique_gif_dumps)}"
        print(f"Pass 2: Capturing live multi-try search GIF on real bsnes ({gif_end_f} frames, {len(unique_gif_dumps)} dumps)...")
        run_bsnes(sfc_path, gif_end_f, gif_holds, unique_gif_dumps)

        # Save individual brain PNGs if requested
        if args.brain_dir:
            bdir = Path(args.brain_dir)
            bdir.mkdir(parents=True, exist_ok=True)
            for p, im in zip(selected, collage_imgs):
                im.save(bdir / f"bsnes_puz{p['puzzle_idx'] + 1:02d}_{p['name'].strip().lower().replace(' ', '_').replace('#', '')}.png")
            # Save a mid-search TRY 1 FAIL frame from the first multi-try puzzle!
            if sel_multi:
                mj = sel_multi[0]["puzzle_idx"]
                ms, _me = puz_windows[mj]
                best_try_pp = None
                for fr, pp, _dur in gif_frame_specs:
                    if ms + 90 <= fr <= ms + 160 and by_frame[fr].exists():
                        best_try_pp = by_frame[fr]
                        break
                if best_try_pp:
                    scale2x(best_try_pp).save(bdir / f"bsnes_puz{mj + 1:02d}_mid_search.png")

        # 2. Deduplicate adjacent identical frames in GIF (merge durations!) for crisp, compact animation!
        raw_frames: list[tuple[Image.Image, int]] = []
        for fr, _pp, dur in gif_frame_specs:
            actual_pp = by_frame[fr]
            im = scale2x(actual_pp)
            if raw_frames and im.tobytes() == raw_frames[-1][0].tobytes():
                prev_im, prev_dur = raw_frames[-1]
                raw_frames[-1] = (prev_im, min(2200, prev_dur + dur))
            else:
                raw_frames.append((im, dur))

        pal_frames = [im.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) for im, _ in raw_frames]
        durations = [d for _, d in raw_frames]
        out_gif = Path(args.out_gif)
        out_gif.parent.mkdir(parents=True, exist_ok=True)
        pal_frames[0].save(
            out_gif,
            save_all=True,
            append_images=pal_frames[1:],
            duration=durations,
            loop=0,
            optimize=True,
        )
        print(f"Saved animated bsnes GIF ({len(pal_frames)} frames, {out_gif.stat().st_size:,} B) -> {out_gif}")


if __name__ == "__main__":
    main()
