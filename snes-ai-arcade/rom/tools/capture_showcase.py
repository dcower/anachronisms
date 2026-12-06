#!/usr/bin/env python3
"""Capture genuine cycle-accurate bsnes showcase GIF & 6-genre live action collage PNG
for SUPER FX2 // AI ARCADE (snes-ai-arcade/rom/out/).

Every single frame is rendered directly by real cycle-accurate bsnes_libretro running
the 128 KB SNES + SuperFX (GSU-2) ROM with real SNES joypad inputs (using ref_arcade's
smart_bot_pad so the SNES actually plays, shoots, dodges, bounces, jumps, and scores!):
  - rom/out/arcade_showcase_bsnes.gif : Animated showcase (LLM live coding -> 60 FPS play
    across SHMUP + X Code Inspector, DODGER, CATCHER, ARENA, BREAKER, and RUNNER!)
  - rom/out/arcade_grid_bsnes.png     : Crisp 3x2 6-genre live action collage (2x nearest)
"""

from __future__ import annotations

import json
import struct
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
import ref_arcade  # noqa: E402
sys.path.insert(0, str(ROM_DIR))
import verify_rom  # noqa: E402


def run_bsnes(sfc_path: Path, num_frames: int, holds: list[str], dumps: list[tuple[int, Path]]) -> None:
    core = CORES_DIR / "bsnes_libretro.dylib"
    # snes_runner caps at 64 --hold and 64 --dump per call
    assert len(holds) <= 64, f"Too many holds ({len(holds)} > 64)"
    assert len(dumps) <= 64, f"Too many dumps ({len(dumps)} > 64)"
    cmd = [str(RUNNER), str(core), str(sfc_path), str(num_frames), "--raw-color"]
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    subprocess.run(cmd, check=True, capture_output=True)


def compute_smart_bot_holds(
    prog_bytes: list[int],
    genre_id: int,
    seed: int,
    n_game_frames: int,
    base_emu_frame: int,
    max_holds: int = 58,
) -> list[str]:
    """Simulate ref_arcade.smart_bot_pad to generate realistic SNES joypad holds (<= max_holds)."""
    cfg = ref_arcade.compile_game(prog_bytes)
    sim = ref_arcade.ArcadeSim(cfg, genre_id, seed)
    pads: list[int] = []
    # Quantize bot decisions to 4-frame blocks so --hold count stays well under 64 while playing super well!
    cur_pad = 0
    for f in range(n_game_frames):
        if f % 4 == 0:
            cur_pad = ref_arcade.smart_bot_pad(sim)
        sim.step_frame(cur_pad)
        pads.append(cur_pad)
    holds = verify_rom.pad_schedule_to_holds(pads, base_emu_frame)
    return holds[:max_holds]


def capture_live_coding_and_shmup(sfc_path: Path, golden_shmup: dict, tmp_dir: Path) -> tuple[list[Image.Image], Image.Image, Image.Image]:
    """Capture unmodified ROM on bsnes:
       1. Live SuperFX MinGRU streaming bytecode (frames 30..310)
       2. Seamless transition into 60 FPS SHMUP gameplay with smart-bot joypad!
       3. Pressing X mid-game to inspect the AI-written rules with fired rule highlighted!
    """
    # First find exact bsnes transition frame where SHMUP starts playing
    # From bsnes measurement: ~26 tokens * ~12-16 VBl -> let's probe cleanly in 1 pass!
    probe_frames = list(range(200, 540, 6))[:58]
    probe_dumps = [(fr, tmp_dir / f"pr_f{fr}.ppm") for fr in probe_frames]
    run_bsnes(sfc_path, probe_frames[-1] + 2, [], probe_dumps)

    import numpy as np
    play_start = 480
    for fr, p in probe_dumps:
        arr = np.asarray(Image.open(p))
        r, g, b = arr[35, 128]
        if not (b > 150 and g > 150):
            play_start = fr
            break
    print(f"  [bsnes] Unmodified ROM finished 26-byte SHMUP LLM coding by frame {play_start} (~{play_start/60.0:.2f}s @ 60Hz)!")

    # Capture 14 live-coding frames spanning start -> near-complete
    coding_frames = [int(24 + i * (play_start - 36) / 13) for i in range(14)]
    c_dumps = [(fr, tmp_dir / f"cod_f{fr}.ppm") for fr in coding_frames]
    run_bsnes(sfc_path, coding_frames[-1] + 2, [], c_dumps)
    coding_imgs = [Image.open(p).convert("RGB") for _, p in c_dumps]

    # Now capture live 60 FPS SHMUP play (24 frames @ 4f stride = 96 game frames) + X Code Inspector!
    bot_holds = compute_smart_bot_holds(
        golden_shmup["prog_bytes"], 0, golden_shmup["seed"], 120, play_start, max_holds=50
    )
    insp_tap = play_start + 124
    all_holds = bot_holds + [f"{insp_tap}:{insp_tap+2}:X"]
    play_frames = [play_start + 12 + i * 4 for i in range(26)]
    insp_frame = insp_tap + 12
    p_dumps = [(fr, tmp_dir / f"sh_p{i}.ppm") for i, fr in enumerate(play_frames)] + [
        (insp_frame, tmp_dir / "sh_insp.ppm")
    ]
    run_bsnes(sfc_path, insp_frame + 2, all_holds, p_dumps)
    play_imgs = [Image.open(tmp_dir / f"sh_p{i}.ppm").convert("RGB") for i in range(len(play_frames))]
    insp_img = Image.open(tmp_dir / "sh_insp.ppm").convert("RGB")
    hero_shmup = play_imgs[min(18, len(play_imgs) - 1)]
    return coding_imgs + play_imgs + [insp_img] * 10, hero_shmup, insp_img


def capture_genre_clip(
    base_sfc: Path,
    g_entry: dict,
    tmp_dir: Path,
    n_clip_frames: int = 22,
    stride: int = 5,
    hero_idx: int = 16,
) -> tuple[list[Image.Image], Image.Image]:
    """Capture live 60 FPS bsnes gameplay clip of an AI-generated golden game driven by smart_bot_pad."""
    gid = g_entry["genre_id"]
    seed = g_entry["seed"]
    name = g_entry["genre"].lower()
    ut_sfc = tmp_dir / f"show_{name}.sfc"
    verify_rom.make_engine_b_unit_rom(base_sfc, gid, seed, g_entry["prog_bytes"], ut_sfc)

    total_game_frames = 30 + n_clip_frames * stride + 10
    base_emu = 4
    holds = compute_smart_bot_holds(g_entry["prog_bytes"], gid, seed, total_game_frames, base_emu, max_holds=58)
    dump_frames = [base_emu + 28 + i * stride for i in range(n_clip_frames)]
    dumps = [(fr, tmp_dir / f"clip_{name}_{i}.ppm") for i, fr in enumerate(dump_frames)]
    run_bsnes(ut_sfc, dump_frames[-1] + 2, holds, dumps)
    imgs = [Image.open(p).convert("RGB") for _, p in dumps]
    return imgs, imgs[min(hero_idx, len(imgs) - 1)]


def build_grid_png(genre_shots: list[tuple[str, Image.Image]], out_png: Path) -> None:
    """Assemble crisp 3x2 6-genre live action collage PNG (2x nearest-neighbor scaled, dark frame)."""
    scale = 2
    cw, ch = 256 * scale, 224 * scale
    pad = 16
    hdr_h = 54
    W = 3 * cw + 4 * pad
    H = hdr_h + 2 * ch + 3 * pad
    canvas = Image.new("RGB", (W, H), (10, 12, 22))
    draw = ImageDraw.Draw(canvas)

    # Subtle crisp border around each panel
    for idx, (_label, im) in enumerate(genre_shots[:6]):
        r = idx // 3
        c = idx % 3
        x0 = pad + c * (cw + pad)
        y0 = hdr_h + pad + r * (ch + pad)
        draw.rectangle([x0 - 2, y0 - 2, x0 + cw + 1, y0 + ch + 1], outline=(56, 136, 200), width=2)
        up = im.resize((cw, ch), Image.Resampling.NEAREST)
        canvas.paste(up, (x0, y0))

    # Minimal clean title header (ASCII-only for crisp PIL bitmap font rendering)
    draw.text((pad, 16), "SUPER FX2 // AI ARCADE  -  6 AI-CODED 60 FPS SNES MICRO-GAMES (REAL BSNES)", fill=(240, 244, 255))
    draw.text((pad, 34), "On-cartridge 1.58-bit MinGRU writes 25-27B game rules on SuperFX, then plays live at 60 FPS on 65C816", fill=(136, 160, 192))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    print(f"Saved 6-genre bsnes collage -> {out_png} ({W}x{H})")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--brain-dir", default=None, help="Optional directory to also save inspection PNGs")
    args = ap.parse_args()

    sfc_path = ROM_DIR / "out" / "snes_ai_arcade.sfc"
    golden = json.loads((ML_DIR / "out" / "golden_manifest.json").read_text())
    genres = golden["genres"]

    out_gif = ROM_DIR / "out" / "arcade_showcase_bsnes.gif"
    out_grid = ROM_DIR / "out" / "arcade_grid_bsnes.png"
    brain_dir = Path(args.brain_dir) if args.brain_dir else None
    if brain_dir:
        brain_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="arcade_showcase_") as td:
        tmp_dir = Path(td)
        print("Capturing live coding + SHMUP + X Code Inspector on cycle-accurate bsnes...")
        gif_frames, hero_shmup, insp_img = capture_live_coding_and_shmup(sfc_path, genres[0], tmp_dir)
        if brain_dir:
            insp_img.resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_arcade_inspector.png")
            gif_frames[6].resize((512, 448), Image.Resampling.NEAREST).save(brain_dir / "bsnes_arcade_coding.png")

        genre_shots: list[tuple[str, Image.Image]] = [("SHMUP", hero_shmup)]
        for g_entry in genres[1:]:
            print(f"Capturing live 60 FPS {g_entry['genre']} clip on cycle-accurate bsnes...")
            clip, hero = capture_genre_clip(sfc_path, g_entry, tmp_dir, n_clip_frames=20, stride=5, hero_idx=14)
            gif_frames.extend(clip)
            genre_shots.append((g_entry["genre"], hero))

        # Build crisp 2x scaled GIF (~150 frames @ 90ms/frame = ~13.5s energetic arcade reel!)
        scaled_frames = [
            f.resize((512, 448), Image.Resampling.NEAREST).quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
            for f in gif_frames
        ]
        scaled_frames[0].save(
            out_gif,
            save_all=True,
            append_images=scaled_frames[1:],
            duration=90,
            loop=0,
            optimize=True,
        )
        print(f"Saved animated bsnes showcase GIF -> {out_gif} ({len(scaled_frames)} frames, {out_gif.stat().st_size // 1024} KB)")

        build_grid_png(genre_shots, out_grid)
        if brain_dir:
            (brain_dir / "bsnes_arcade_grid.png").write_bytes(out_grid.read_bytes())


if __name__ == "__main__":
    main()
