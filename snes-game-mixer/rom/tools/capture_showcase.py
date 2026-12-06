#!/usr/bin/env python3
"""Capture real cycle-accurate bsnes showcase media for SUPER FX2 // AI GAME MIXER:
  1. rom/out/mixer_showcase_bsnes.gif — End-to-end real bsnes gameplay walkthrough:
     Boot FLAPPY+SPACE [OOD] (live AI Art Forge sprite forging + bytecode stream ->
     60 FPS gameplay -> X Code + Fused Art Inspector) -> SELECT 4-Slot Mixer Bar ->
     Y jump to FLAPPY+SPACE+BRICK [TURBO] [OOD] -> live Forge + 60 FPS gameplay ->
     SNAKE+FROGGER [OOD] & BRICK+SPACE [OOD]!
  2. rom/out/mixer_grid_bsnes.png — 2x3 action collage of 6 strictly held-out [OOD]
     2-game & 3-game mashups captured live from cycle-accurate bsnes (with crisp 2x
     pixel-art scaling and clean labels)!
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROM_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = ROM_DIR.parent
ML_DIR = PROJECT_DIR / "ml"
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
CORES_DIR = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores"

sys.path.insert(0, str(ML_DIR))
import ref_mixer  # noqa: E402

BTN_NAMES = [
    (ref_mixer.BTN_B, "B"),
    (ref_mixer.BTN_Y, "Y"),
    (ref_mixer.BTN_SELECT, "SELECT"),
    (ref_mixer.BTN_START, "START"),
    (ref_mixer.BTN_UP, "UP"),
    (ref_mixer.BTN_DOWN, "DOWN"),
    (ref_mixer.BTN_LEFT, "LEFT"),
    (ref_mixer.BTN_RIGHT, "RIGHT"),
    (ref_mixer.BTN_A, "A"),
    (ref_mixer.BTN_X, "X"),
    (ref_mixer.BTN_L, "L"),
    (ref_mixer.BTN_R, "R"),
]


def pad_schedule_to_holds(pads: list[int], base_emu_frame: int) -> list[str]:
    holds: list[str] = []
    i = 0
    n = len(pads)
    while i < n:
        m = pads[i]
        if m == 0:
            i += 1
            continue
        j = i
        while j + 1 < n and pads[j + 1] == m:
            j += 1
        names = [name for bit, name in BTN_NAMES if m & bit]
        if names:
            holds.append(f"{base_emu_frame + i}:{base_emu_frame + j}:{'+'.join(names)}")
        i = j + 1
    return holds


def run_bsnes(sfc_path: Path, num_frames: int, holds: list[str], dumps: list[tuple[int, Path]]) -> None:
    core = CORES_DIR / "bsnes_libretro.dylib"
    cmd = [str(RUNNER), str(core), str(sfc_path), str(num_frames), "--raw-color"]
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def smart_bot_pads(model: ref_mixer.GMIXModel, case: dict, n_frames: int) -> list[int]:
    prog = case["prog_bytes"]
    cfg, _cv, _t, _bp, _op = ref_mixer.compile_and_forge(
        prog, model.art_parts, model.bg_ramps, model.obj_ramps
    )
    sim = ref_mixer.MixerSim(cfg, case["prompt_idx"], case["seed"], model.sin_lut)
    pads = []
    for _ in range(n_frames):
        p = ref_mixer.smart_bot_pad(sim)
        sim.step_frame(p)
        pads.append(p)
    return pads


def make_nav(show_idx: int, seed: int = 0) -> tuple[list[str], int]:
    holds: list[str] = []
    f = 16
    if show_idx > 0:
        holds.append(f"{f}:{f+2}:SELECT")
        f += 36
        for _ in range(show_idx):
            holds.append(f"{f}:{f+1}:Y")
            f += 6
        holds.append(f"{f}:{f+2}:A")
        f += 36
        rem_seed = seed
    else:
        rem_seed = max(0, seed - 1)
        if rem_seed > 0:
            f += 36
    for _ in range(rem_seed):
        holds.append(f"{f}:{f+2}:A")
        f += 36
    return holds, f


def capture_grid(sfc_path: Path, model: ref_mixer.GMIXModel, cases: list[dict], out_png: Path, tmp_dir: Path) -> None:
    """Capture 6 strictly held-out [OOD] mashups mid-action on real bsnes into a crisp 3x2 collage."""
    # Pick 6 showcase OOD cases covering both 2-game & 3-game headline mashups!
    pick_indices = [0, 2, 3, 4, 5, 6] if len(cases) >= 7 else list(range(min(6, len(cases))))
    selected = [cases[i] for i in pick_indices]
    tiles: list[tuple[str, Image.Image]] = []
    for idx, case in enumerate(selected):
        tup = (case["game_a"], case["game_b"], case["game_c"], case["twist"])
        s_idx = model.ood_showcase.index(tup)
        nav, nav_end = make_nav(s_idx, seed=int(case.get("seed", 0)))
        # bsnes finishes ~42-token Engine A in ~650-710 frames; start smart-bot cleanly at nav_end + 760!
        play_start = nav_end + 760
        pads = smart_bot_pads(model, case, 140)
        holds = nav + [f"{play_start-8}:{play_start-6}:START"] + pad_schedule_to_holds(pads, play_start)
        cap_frame = play_start + 105
        ppm = tmp_dir / f"grid_{idx}.ppm"
        run_bsnes(sfc_path, cap_frame + 3, holds, [(cap_frame, ppm)])
        im = Image.open(ppm).convert("RGB")
        tiles.append((case["label"], im))

    # Assemble crisp 3x2 grid at 2x nearest-neighbor scale with clean title banner
    cols, rows = 3, 2
    cw, ch = 256 * 2, 224 * 2
    pad = 16
    hdr_h = 54
    lbl_h = 28
    W = cols * cw + (cols + 1) * pad
    H = hdr_h + rows * (ch + lbl_h) + (rows + 1) * pad
    canvas = Image.new("RGB", (W, H), (10, 12, 26))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, W, hdr_h - 4], fill=(18, 26, 52))
    draw.rectangle([0, hdr_h - 4, W, hdr_h - 1], fill=(72, 232, 248))
    draw.text(
        (24, 16),
        "SUPER FX2 // AI GAME MIXER -- 6 STRICTLY HELD-OUT [OOD] MASHUPS (REAL CYCLE-ACCURATE BSNES)",
        fill=(248, 232, 104),
    )

    for i, (lbl, im) in enumerate(tiles):
        r, c = divmod(i, cols)
        x0 = pad + c * (cw + pad)
        y0 = hdr_h + pad + r * (ch + lbl_h + pad)
        draw.rectangle([x0 - 3, y0 - 3, x0 + cw + 2, y0 + ch + lbl_h + 2], outline=(72, 200, 248), width=2)
        scaled = im.resize((cw, ch), Image.Resampling.NEAREST)
        canvas.paste(scaled, (x0, y0))
        draw.rectangle([x0, y0 + ch, x0 + cw, y0 + ch + lbl_h], fill=(16, 22, 44))
        draw.text((x0 + 10, y0 + ch + 8), f"[OOD #{i+1}]  {lbl}", fill=(248, 248, 248))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    print(f"Saved 6-mashup OOD collage -> {out_png} ({W}x{H})")


def capture_gif(sfc_path: Path, model: ref_mixer.GMIXModel, cases: list[dict], out_gif: Path, tmp_dir: Path) -> None:
    """Capture real bsnes animated GIF showing:
      1. Boot FLAPPY+SPACE [OOD]: live AI Art Forge sprite assembly + bytecode streaming ->
         60 FPS gameplay -> X Code + Fused Art Inspector -> SELECT 4-Slot Mixer Bar!
      2. Live 60 FPS gameplay bursts of 3 more OOD mashups (FLAPPY+SPACE+BRICK [TURBO],
         SNAKE+FROGGER [CLASSIC], BRICK+SPACE [CLASSIC])!
    """
    frames_pil: list[Image.Image] = []
    durations: list[int] = []

    def add_seg(ppm_list: list[Path], dur_ms: int = 80, hold_last_ms: int | None = None) -> None:
        for k, p in enumerate(ppm_list):
            im = Image.open(p).convert("RGB").resize((512, 448), Image.Resampling.NEAREST)
            frames_pil.append(im)
            d = hold_last_ms if (hold_last_ms is not None and k == len(ppm_list) - 1) else dur_ms
            durations.append(d)

    # Segment 1: Boot FLAPPY+SPACE [OOD] -> live Forge + 60 FPS play + X Inspector + SELECT Mixer Bar!
    c0 = cases[0]
    pads0 = smart_bot_pads(model, c0, 150)
    play0 = 760
    insp0 = play0 + 135
    mix0 = insp0 + 28
    holds0 = [f"{play0-8}:{play0-6}:START"] + pad_schedule_to_holds(pads0, play0) + [
        f"{insp0}:{insp0+2}:X",
        f"{mix0}:{mix0+2}:SELECT",
        f"{mix0+14}:{mix0+15}:Y",  # Live jump to FLAPPY+SPACE+BRICK [TURBO] [OOD]!
    ]
    # Sample live AI Art Forge frames (40..660 step 42), 60 FPS gameplay (play0+12..play0+128 step 5),
    # X Inspector (insp0+14), and SELECT Mixer Bar (mix0+8 & mix0+22)!
    dump_frs0 = (
        list(range(40, 660, 42))
        + list(range(play0 + 12, play0 + 128, 5))
        + [insp0 + 14, mix0 + 8, mix0 + 22]
    )
    dumps0 = [(fr, tmp_dir / f"s0_{fr:04d}.ppm") for fr in dump_frs0]
    run_bsnes(sfc_path, mix0 + 26, holds0, dumps0)
    forge_ppms = [p for fr, p in dumps0 if fr < play0]
    play_ppms = [p for fr, p in dumps0 if play0 <= fr < insp0]
    insp_ppm = [p for fr, p in dumps0 if fr == insp0 + 14]
    mix_ppms = [p for fr, p in dumps0 if fr >= mix0]
    add_seg(forge_ppms, dur_ms=110)
    add_seg(play_ppms, dur_ms=75)
    add_seg(insp_ppm, dur_ms=1200)
    add_seg(mix_ppms, dur_ms=900)

    # Segments 2..4: SNAKE+FROGGER [CLASSIC], SNAKE+FROGGER+SPACE [CHAOS], BRICK+SPACE [CLASSIC]
    for ci in (2, 3, 4):
        if ci >= len(cases):
            continue
        case = cases[ci]
        tup = (case["game_a"], case["game_b"], case["game_c"], case["twist"])
        s_idx = model.ood_showcase.index(tup)
        nav, nav_end = make_nav(s_idx, seed=int(case.get("seed", 0)))
        play_s = nav_end + 760
        pads = smart_bot_pads(model, case, 130)
        holds = nav + [f"{play_s-8}:{play_s-6}:START"] + pad_schedule_to_holds(pads, play_s)
        frs = [nav_end + 360] + list(range(play_s + 12, play_s + 118, 5))
        dumps = [(fr, tmp_dir / f"s{ci}_{fr:04d}.ppm") for fr in frs]
        run_bsnes(sfc_path, play_s + 122, holds, dumps)
        add_seg([p for fr, p in dumps if fr < play_s], dur_ms=420)
        add_seg([p for fr, p in dumps if fr >= play_s], dur_ms=75, hold_last_ms=450)

    # Quantize & save crisp looping animated GIF
    pal_frames = [im.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) for im in frames_pil]
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    pal_frames[0].save(
        out_gif,
        save_all=True,
        append_images=pal_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    print(f"Saved animated bsnes showcase GIF -> {out_gif} ({len(pal_frames)} frames, {out_gif.stat().st_size // 1024} KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_game_mixer.sfc"))
    ap.add_argument("--gmix", default=None)
    ap.add_argument("--golden", default=None)
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--out-gif", default=str(ROM_DIR / "out" / "mixer_showcase_bsnes.gif"))
    ap.add_argument("--out-grid", default=str(ROM_DIR / "out" / "mixer_grid_bsnes.png"))
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    ml_out = ML_DIR / "out"
    if args.synthetic:
        gmix_path = ml_out / "synthetic_mixer.bin"
        golden_path = ml_out / "synthetic_golden.json"
    else:
        gmix_path = Path(args.gmix) if args.gmix else (
            ml_out / "mixer_llm.bin" if (ml_out / "mixer_llm.bin").exists() else ml_out / "synthetic_mixer.bin"
        )
        golden_path = Path(args.golden) if args.golden else (
            ml_out / "golden_manifest.json" if (ml_out / "golden_manifest.json").exists() else ml_out / "synthetic_golden.json"
        )

    model = ref_mixer.GMIXModel.unpack(gmix_path.read_bytes())
    golden = json.loads(golden_path.read_text())
    cases = golden["cases"]

    with tempfile.TemporaryDirectory(prefix="gmix_cap_") as td:
        tmp_dir = Path(td)
        capture_grid(sfc_path, model, cases, Path(args.out_grid), tmp_dir)
        capture_gif(sfc_path, model, cases, Path(args.out_gif), tmp_dir)


if __name__ == "__main__":
    main()
