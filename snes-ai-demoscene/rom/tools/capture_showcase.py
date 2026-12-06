#!/usr/bin/env python3
"""Capture authentic cycle-accurate bsnes screenshots & animated showcase GIF
for SUPER FX2 // AI DEMOSCENE (snes-ai-demoscene/rom/).

Outputs:
  - rom/out/demoscene_grid_bsnes.png     : Crisp 3x2 6-vibe bsnes screenshot collage
  - rom/out/demoscene_showcase_bsnes.gif : Real bsnes animated GIF showing live
    token-by-token LLM bytecode generation -> immediate animated Mode 3 execution
    across multiple vibes!
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROM_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROM_DIR.parent.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
BSNES = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
SFC = ROM_DIR / "out" / "snes_ai_demoscene.sfc"


def run_bsnes(num_frames: int, holds: list[str], dumps: list[tuple[int, Path]]) -> None:
    cmd = [str(RUNNER), str(BSNES), str(SFC), str(num_frames), "--raw-color"]
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def capture_6vibe_grid(out_png: Path, scale: int = 2) -> None:
    """Capture all 6 golden vibes (PLASMA#0, TUNNEL#0, SPIRAL#0, WAVES#1, RIPPLE#0, CHECKER#0)
    directly from unmodified bsnes via real SNES joypad presses and compose a crisp 3x2 collage."""
    vibe_specs = [
        ("PLASMA", []),
        ("TUNNEL", ["6:7:R"]),
        ("SPIRAL", ["6:7:R", "10:11:R"]),
        ("WAVES", ["6:7:R", "10:11:R", "14:15:R", "18:19:RIGHT"]),
        ("RIPPLE", ["6:7:R", "10:11:R", "14:15:R", "18:19:R"]),
        ("CHECKER", ["6:7:R", "10:11:R", "14:15:R", "18:19:R", "22:23:R"]),
    ]
    tiles: list[Image.Image] = []
    with tempfile.TemporaryDirectory(prefix="dsfx_grid_") as td:
        tmp = Path(td)
        for name, holds in vibe_specs:
            # Grab 4 consecutive frames around 240 and pick a clean non-V-IRQ-blanked frame
            cands = [(240 + k, tmp / f"{name}_{k}.ppm") for k in range(4)]
            run_bsnes(246, holds=holds, dumps=cands)
            chosen = Image.open(cands[0][1]).convert("RGB")
            for _, p in cands:
                im = Image.open(p).convert("RGB")
                if im.getpixel((0, 220)) == im.getpixel((0, 0)):
                    chosen = im
                    break
            if scale > 1:
                chosen = chosen.resize((chosen.width * scale, chosen.height * scale), Image.Resampling.NEAREST)
            tiles.append(chosen)

    tw, th = tiles[0].size
    pad = 8
    grid_w = 3 * tw + 4 * pad
    grid_h = 2 * th + 3 * pad
    canvas = Image.new("RGB", (grid_w, grid_h), (8, 10, 16))
    for i, im in enumerate(tiles):
        r, c = divmod(i, 3)
        canvas.paste(im, (pad + c * (tw + pad), pad + r * (th + pad)))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, optimize=True)
    print(f"Saved 6-vibe bsnes collage -> {out_png} ({canvas.size[0]}x{canvas.size[1]})")


def capture_showcase_gif(out_gif: Path, scale: int = 2) -> None:
    """Capture a seamless real bsnes animated GIF showing:
    1. PLASMA#0: live token-by-token LLM bytecode generation -> animated Mode 3 plasma!
    2. Press R -> TUNNEL#0: live bytecode streaming -> animated cyberpunk tunnel!
    3. Press R -> SPIRAL#0: live bytecode streaming -> animated psychedelic spiral!
    4. Press R -> RIPPLE#0 (2 taps): live bytecode streaming -> animated liquid ripple!
    """
    # Timeline in one continuous single bsnes session (real joypad transitions!):
    #   f=0..144   : PLASMA#0 LLM generates 19 tokens live on HUD
    #   f=144..248 : PLASMA#0 animates live (~13 frames at 8.6 FPS!)
    #   f=250      : Tap R -> TUNNEL#0!
    #   f=252..415 : TUNNEL#0 LLM generates 22 tokens live
    #   f=415..520 : TUNNEL#0 animates live (~13 frames!)
    #   f=524      : Tap R -> SPIRAL#0!
    #   f=526..676 : SPIRAL#0 LLM generates 20 tokens live
    #   f=676..780 : SPIRAL#0 animates live (~13 frames!)
    #   f=784,788  : Tap R, R -> RIPPLE#0!
    #   f=790..955 : RIPPLE#0 LLM generates 22 tokens live
    #   f=955..1060: RIPPLE#0 animates live (~13 frames!)
    holds = [
        "250:251:R",
        "524:525:R",
        "784:785:R",
        "788:789:R",
    ]
    # Sample frames densely during live streaming & animation (60 Hz -> ~12-15 FPS GIF cadence,
    # keeping file compact while showing real-time token streaming + smooth shader motion!)
    sample_frames: list[int] = []
    # Segment 1: PLASMA generation (every 10 vbl) + live animation (every 7 vbl)
    sample_frames.extend(range(12, 144, 12))
    sample_frames.extend(range(144, 249, 7))
    # Segment 2: TUNNEL generation (every 14 vbl) + live animation (every 8 vbl)
    sample_frames.extend(range(260, 415, 16))
    sample_frames.extend(range(416, 521, 8))
    # Segment 3: SPIRAL generation (every 14 vbl) + live animation (every 8 vbl)
    sample_frames.extend(range(534, 676, 16))
    sample_frames.extend(range(678, 781, 8))
    # Segment 4: RIPPLE generation (every 14 vbl) + live animation (every 8 vbl)
    sample_frames.extend(range(798, 955, 16))
    sample_frames.extend(range(958, 1061, 8))

    # snes_runner supports up to 64 --dump flags per invocation; batch cleanly!
    frames_imgs: list[Image.Image] = []
    durations_ms: list[int] = []
    with tempfile.TemporaryDirectory(prefix="dsfx_gif_") as td:
        tmp = Path(td)
        batch_size = 56
        ppm_by_frame: dict[int, Path] = {}
        for i in range(0, len(sample_frames), batch_size):
            batch = sample_frames[i : i + batch_size]
            dumps = [(fr, tmp / f"f{fr:04d}.ppm") for fr in batch]
            run_bsnes(max(batch) + 2, holds=holds, dumps=dumps)
            for fr, p in dumps:
                ppm_by_frame[fr] = p

        for idx, fr in enumerate(sample_frames):
            im = Image.open(ppm_by_frame[fr]).convert("RGB")
            if scale > 1:
                im = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
            # Quantize cleanly to 256-color palette per frame for crisp pixel-art GIF
            frames_imgs.append(im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
            if idx + 1 < len(sample_frames):
                dv = sample_frames[idx + 1] - fr
                # Real-time 60Hz timing (capped cleanly for snappy showcase pacing!)
                ms = max(70, min(220, int(round(dv * 1000.0 / 60.0988))))
            else:
                ms = 200
            durations_ms.append(ms)

    out_gif.parent.mkdir(parents=True, exist_ok=True)
    frames_imgs[0].save(
        out_gif,
        save_all=True,
        append_images=frames_imgs[1:],
        duration=durations_ms,
        loop=0,
        optimize=True,
    )
    kb = out_gif.stat().st_size / 1024.0
    print(f"Saved real bsnes animated GIF -> {out_gif} ({len(frames_imgs)} frames, {kb:.1f} KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default=str(ROM_DIR / "out" / "demoscene_grid_bsnes.png"))
    ap.add_argument("--gif", default=str(ROM_DIR / "out" / "demoscene_showcase_bsnes.gif"))
    ap.add_argument("--brain-dir", default=None, help="Optional brain dir to copy milestone PNGs")
    args = ap.parse_args()

    grid_p = Path(args.grid)
    gif_p = Path(args.gif)
    capture_6vibe_grid(grid_p, scale=2)
    capture_showcase_gif(gif_p, scale=2)

    if args.brain_dir:
        bd = Path(args.brain_dir)
        bd.mkdir(parents=True, exist_ok=True)
        (bd / "demoscene_grid_bsnes.png").write_bytes(grid_p.read_bytes())
        # Also save a mid-generation frame and active shader frame from the GIF for visual inspection
        gif_im = Image.open(gif_p)
        gif_im.seek(4)
        gif_im.convert("RGB").save(bd / "bsnes_live_codegen.png")
        gif_im.seek(20)
        gif_im.convert("RGB").save(bd / "bsnes_live_plasma.png")
        print(f"Copied visual inspection PNGs to {bd}")


if __name__ == "__main__":
    main()
