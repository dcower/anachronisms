#!/usr/bin/env python3
"""Capture 100% real cycle-accurate bsnes_libretro showcase media for
SUPER FX2 // AI TURTLE v3 (TRTL v3 — True Conceptual Fusion, 1,280 Combos / 384 OOD).

Produces:
  1. rom/out/turtle_grid_bsnes.png     : 3x2 gallery of 6 held-out [OOD] true conceptual
                                         fusions (CAT+ICE, CASTLE+FIRE, ROCKET+FLORAL,
                                         TREE+CYBER, DRAGON+ICE, OWL+COSMIC) with glowing [OOD] badges!
  2. rom/out/turtle_showcase_bsnes.gif : Animated showcase of the SNES streaming bytecode
                                         live and visibly sketching held-out [OOD] fusions
                                         stroke-by-stroke with the glowing OAM turtle cursor!
  3. Milestone PNGs in --brain-dir     : bsnes_turtle_v3_ood_grid.png, bsnes_v3_live_codegen.png,
                                         bsnes_v3_live_sketch.png for visual QA & board posts.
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

sys.path.insert(0, str(ML_DIR))
sys.path.insert(0, str(ROM_DIR))
import ref_turtle  # noqa: E402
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


def capture_case_bsnes(
    sfc: Path,
    model: ref_turtle.TRTLModel,
    case: dict,
    tmp: Path,
    tag: str,
) -> tuple[list[tuple[int, Image.Image]], list[tuple[int, Image.Image]], Image.Image]:
    """Run one full animated boot on real bsnes, capturing live codegen frames,
    distinct live-sketching stroke frames (with glowing OAM turtle cursor!),
    and the 100% bit-exact finished frame!"""
    su = int(case["subj_id"])
    el = int(case["elem_id"])
    fo = int(case["form_id"])
    ac = int(case["acc_id"])
    seed = int(case["seed"])
    prog_len = int(case["prog_len"])
    vm_steps = int(case["vm_steps"])
    exp_rgb, _exp_sha, _ = verify_rom.expected_rgb_160x128(model, list(case["prog_bytes"]), el)

    holds, tap_end, _nav = verify_rom.build_composer_holds(
        model, su, el, fo, ac, seed, start_frame=8, fast_mode=False
    )

    # On real bsnes, Engine A runs 3 prefill + prog_len tokens at ~7.8-8.2 VBlanks/step;
    # Engine B draws 1 visible stroke primitive every 3 VBlanks (~50-95 VBlanks total)!
    est_llm_lo = int((prog_len + 3) * 7.2)
    est_llm_hi = int((prog_len + 3) * 8.4) + 24
    est_draw = min(vm_steps, 110) * 2 + 90

    gen_start = tap_end + 24
    win_start = max(gen_start + 24, tap_end + est_llm_lo)
    win_end = tap_end + est_llm_hi + est_draw

    gen_sample_frs = sorted(set(int(round(x)) for x in np.linspace(gen_start, win_start - 8, 6)))
    sketch_sample_frs = list(range(win_start, win_end, 4))
    fin_fr = win_end + 30

    all_frs = sorted(set(gen_sample_frs + sketch_sample_frs + [fin_fr]))
    dumps = [(fr, tmp / f"{tag}_{fr}.ppm") for fr in all_frs]
    run_bsnes(sfc, num_frames=fin_fr + 4, holds=holds, dumps=dumps)

    base_im = Image.open(tmp / f"{tag}_{gen_sample_frs[0]}.ppm").convert("RGB")
    base_vp = vp_crop(np.asarray(base_im))
    fin_im = Image.open(tmp / f"{tag}_{fin_fr}.ppm").convert("RGB")
    fin_vp = vp_crop(np.asarray(fin_im))

    exact_px = int(np.all(fin_vp == exp_rgb, axis=2).sum())
    assert exact_px == 20480, (
        f"{tag}: finished frame at fr={fin_fr} did not match bit-exact target ({exact_px}/20480)!"
    )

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
            if fr in gen_sample_frs:
                codegen_frames.append((fr, im))
        elif not np.array_equal(vp, fin_vp):
            if last_sketch_vp is None or not np.array_equal(vp, last_sketch_vp):
                sketch_frames.append((fr, im))
                last_sketch_vp = vp

    return codegen_frames, sketch_frames, fin_im


def capture_all(
    sfc: Path,
    model: ref_turtle.TRTLModel,
    golden: dict,
    out_grid: Path,
    out_gif: Path,
    brain_dir: Path | None,
) -> None:
    cases = golden["prompts"][:6]
    assert len(cases) == 6, f"Expected at least 6 OOD showcase prompts, got {len(cases)}"

    grid_tiles: list[Image.Image] = []
    gif_frames: list[Image.Image] = []
    gif_durations: list[int] = []
    captured: list[tuple[dict, list, list, Image.Image]] = []

    with tempfile.TemporaryDirectory(prefix="trtl_v3_media_") as td:
        tmp = Path(td)
        for i, c in enumerate(cases):
            label = c.get("label", f"OOD_{i}")
            tag = f"ood{i}"
            cg, sk, fin = capture_case_bsnes(sfc, model, c, tmp, tag)
            fin2x = fin.resize((fin.width * 2, fin.height * 2), Image.Resampling.NEAREST)
            grid_tiles.append(fin2x)
            captured.append((c, cg, sk, fin2x))
            print(
                f"  [{i+1}/6] {label:28s} sd={c['seed']:<2d}: "
                f"{len(cg)} codegen frames, {len(sk)} distinct live sketch strokes captured (20480/20480 exact!)"
            )

            if brain_dir and i == 0 and cg:
                brain_dir.mkdir(parents=True, exist_ok=True)
                mid_cg = cg[min(len(cg) - 1, max(0, len(cg) - 2))][1]
                mid_cg.resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_v3_live_codegen.png")
            if brain_dir and i == 1 and sk:
                brain_dir.mkdir(parents=True, exist_ok=True)
                mid_sk = sk[len(sk) // 2][1]
                mid_sk.resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_v3_live_sketch.png")

        # 1. Assemble 3x2 6-OOD Finished Gallery PNG (authentic [ANM] mode + glowing [OOD] badges!)
        tw, th = 512, 448
        pad = 8
        grid = Image.new("RGB", (3 * tw + 4 * pad, 2 * th + 3 * pad), (12, 14, 22))
        for i, tile in enumerate(grid_tiles):
            r, col = divmod(i, 3)
            grid.paste(tile, (pad + col * (tw + pad), pad + r * (th + pad)))
        out_grid.parent.mkdir(parents=True, exist_ok=True)
        grid.save(out_grid)
        print(f"\nSaved {out_grid} ({grid.size[0]}x{grid.size[1]}, {out_grid.stat().st_size:,} B)")
        if brain_dir:
            brain_dir.mkdir(parents=True, exist_ok=True)
            bp = brain_dir / "bsnes_turtle_v3_ood_grid.png"
            grid.save(bp)
            print(f"Saved {bp}")

        # 2. Assemble Live Animated Showcase GIF across first 4 iconic held-out [OOD] fusions
        for s_idx, (c, cg, sk, fin2x) in enumerate(captured[:4]):
            n_cg = 6 if s_idx == 0 else 2
            if cg:
                idxs = sorted(set(int(round(x)) for x in np.linspace(0, len(cg) - 1, min(n_cg, len(cg)))))
                for k in idxs:
                    gif_frames.append(cg[k][1].resize((512, 448), Image.Resampling.NEAREST))
                    gif_durations.append(150)

            max_sk = 20
            if sk:
                idxs = sorted(set(int(round(x)) for x in np.linspace(0, len(sk) - 1, min(max_sk, len(sk)))))
                for k in idxs:
                    gif_frames.append(sk[k][1].resize((512, 448), Image.Resampling.NEAREST))
                    gif_durations.append(105)

            gif_frames.append(fin2x)
            gif_durations.append(1500)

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
    ap.add_argument("--trtl", default=str(ML_DIR / "out" / "turtle_llm.bin"))
    ap.add_argument("--golden", default=str(ML_DIR / "out" / "golden_manifest.json"))
    ap.add_argument("--brain-dir", default="/Users/dcower/.gemini/antigravity/brain/ff82a1f4-514b-4989-b388-0bef2859b43b")
    args = ap.parse_args()

    sfc = Path(args.rom)
    model = ref_turtle.TRTLModel.unpack(Path(args.trtl).read_bytes())
    golden = json.loads(Path(args.golden).read_text())
    brain_dir = Path(args.brain_dir) if args.brain_dir else None

    print("=== Capturing Real bsnes 6-OOD True Fusion Gallery & Live Sketching Showcase GIF ===")
    capture_all(
        sfc,
        model,
        golden,
        ROM_DIR / "out" / "turtle_grid_bsnes.png",
        ROM_DIR / "out" / "turtle_showcase_bsnes.gif",
        brain_dir,
    )


if __name__ == "__main__":
    main()
