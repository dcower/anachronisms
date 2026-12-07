#!/usr/bin/env python3
"""Capture real cycle-accurate bsnes audio & video showcase media for SNES AI MUSIC.

Generates directly from `snes_ai_music.sfc` running on `bsnes_libretro.dylib`:
  1. out/music_showcase_bsnes.gif  : Animated 2x crisp tracker + live piano roll +
                                     3-CPU activity LEDs + live OVERWORLD -> BOSS -> WATER morph
  2. out/music_grid_bsnes.png      : 2x2 collage across 4 styles (OVERWORLD, BOSS, WATER, STARLIGHT)
  3. out/music_bsnes_overworld.wav : Real bsnes stereo S-DSP recording (8 bars OVERWORLD, 124 BPM)
  4. out/music_bsnes_boss.wav      : Real bsnes stereo S-DSP recording (8 bars BOSS, 140 BPM)
  5. out/music_bsnes_morph.wav     : Real bsnes stereo S-DSP recording (12 bars live OVERWORLD->BOSS->WATER morph!)
"""

from __future__ import annotations

import struct
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROM_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROM_DIR.parent.parent
RUNNER = ROM_DIR / "tools" / "snes_audio_runner"
BSNES = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
OUT_DIR = ROM_DIR / "out"
SFC = OUT_DIR / "snes_ai_music.sfc"


def patch_boot_config(sfc_bytes: bytes, seed: int, style: int, temp: int, out_path: Path) -> None:
    rom = bytearray(sfc_bytes)
    struct.pack_into("<HBB", rom, 0x0010, seed & 0xFFFF, style & 7, temp & 3)
    rom[0x7FDC:0x7FE0] = b"\x00\x00\xFF\xFF"
    csum = sum(rom) & 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, csum ^ 0xFFFF, csum)
    out_path.write_bytes(rom)


def run_bsnes(
    sfc: Path,
    num_frames: int,
    holds: list[str] | None = None,
    dumps: list[tuple[int, Path]] | None = None,
    dump_seq: tuple[int, int, int, Path] | None = None,
    wav_out: Path | None = None,
    wav_start: int = 52,
) -> None:
    cmd = [str(RUNNER), str(BSNES), str(sfc), str(num_frames), "--raw-color"]
    for h in holds or []:
        cmd.extend(["--hold", h])
    for fr, p in dumps or []:
        cmd.extend(["--dump", f"{fr}:{p}"])
    if dump_seq:
        st, step, end, pref = dump_seq
        cmd.extend(["--dump-seq", f"{st}:{step}:{end}:{pref}"])
    if wav_out:
        cmd.extend(["--wav-out", str(wav_out), "--wav-start", str(wav_start)])
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    for line in res.stdout.splitlines():
        if any(k in line for k in ("Saved WAV", "Saved ", "sequence")):
            print(" ", line)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sfc_bytes = SFC.read_bytes()

    with tempfile.TemporaryDirectory(prefix="snes_music_cap_") as td:
        tmp = Path(td)

        # ---- 1. Real bsnes Stereo S-DSP WAV Recordings ----
        print("=== 1. Capturing real bsnes stereo S-DSP WAV recordings ===")
        # 1a. OVERWORLD (unmodified ROM, seed=100, 8+ bars ~16s)
        run_bsnes(SFC, num_frames=1020, wav_out=OUT_DIR / "music_bsnes_overworld.wav", wav_start=54)

        # 1b. BOSS (seed=101, 140 BPM, 8+ bars ~14.5s)
        rom_boss = tmp / "boss.sfc"
        patch_boot_config(sfc_bytes, 101, 1, 1, rom_boss)
        run_bsnes(rom_boss, num_frames=920, wav_out=OUT_DIR / "music_bsnes_boss.wav", wav_start=54)

        # 1c. Live 12-bar Style Morph (OVERWORLD -> BOSS -> WATER via real R joypad taps, seed=42!)
        rom_morph = tmp / "morph.sfc"
        patch_boot_config(sfc_bytes, 42, 0, 1, rom_morph)
        run_bsnes(
            rom_morph,
            num_frames=1480,
            holds=["360:363:R", "795:798:R"],
            wav_out=OUT_DIR / "music_bsnes_morph.wav",
            wav_start=54,
        )

        # ---- 2. 4-Panel Style Collage (music_grid_bsnes.png) ----
        print("\n=== 2. Capturing 4-panel bsnes style collage (OVERWORLD / BOSS / WATER / STARLIGHT) ===")
        panel_specs = [
            (0, 100, 260),  # OVERWORLD (emerald) — Bar 2 playing + Bar 3 lavender preview ready!
            (1, 101, 200),  # BOSS (fiery crimson) — Bar 2 playing + GSU LED lit composing Bar 3!
            (2, 102, 315),  # WATER (deep aqua) — Bar 2 playing + Bar 3 lavender preview ready!
            (3, 103, 225),  # STARLIGHT (luminous violet) — Bar 2 playing + GSU LED lit composing Bar 3!
        ]
        panels: list[Image.Image] = []
        for sid, seed, cap_fr in panel_specs:
            rom_p = tmp / f"panel_{sid}.sfc"
            ppm_p = tmp / f"panel_{sid}.ppm"
            patch_boot_config(sfc_bytes, seed, sid, 1, rom_p)
            run_bsnes(rom_p, num_frames=cap_fr + 5, dumps=[(cap_fr, ppm_p)])
            im = Image.open(ppm_p).convert("RGB").resize((512, 448), Image.NEAREST)
            panels.append(im)

        pad = 8
        grid = Image.new("RGB", (512 * 2 + pad * 3, 448 * 2 + pad * 3), (12, 16, 28))
        grid.paste(panels[0], (pad, pad))
        grid.paste(panels[1], (512 + pad * 2, pad))
        grid.paste(panels[2], (pad, 448 + pad * 2))
        grid.paste(panels[3], (512 + pad * 2, 448 + pad * 2))
        grid_path = OUT_DIR / "music_grid_bsnes.png"
        grid.save(grid_path, optimize=True)
        print(f"  Saved 4-panel collage -> {grid_path} ({grid.size[0]}x{grid.size[1]})")

        # ---- 3. Animated 60 FPS Live Style Morph Showcase GIF (music_showcase_bsnes.gif) ----
        print("\n=== 3. Capturing animated bsnes showcase GIF (live OVERWORLD -> BOSS -> WATER morph!) ===")
        # Start on unmodified OVERWORLD -> press R at f=145 so Bar 2 switches to BOSS!
        # Bar 0 plays f=55..170 (OVERWORLD), Bar 1 plays f=171..286 (OVERWORLD while Bar 2 BOSS composes!),
        # Bar 2 plays f=287..389 (BOSS crimson theme!), press R at f=340 so Bar 4 switches to WATER!
        # Bar 3 plays f=390..492 (BOSS), Bar 4 plays f=493..640 (WATER aqua theme!)
        seq_dir = tmp / "seq"
        seq_dir.mkdir()
        run_bsnes(
            SFC,
            num_frames=620,
            holds=["145:148:R", "340:343:R"],
            dump_seq=(60, 4, 616, seq_dir / "fr"),
        )
        ppm_files = sorted(seq_dir.glob("fr_*.ppm"))
        frames = [
            Image.open(p).convert("RGB").resize((512, 448), Image.NEAREST).quantize(colors=64, method=Image.Quantize.MEDIANCUT)
            for p in ppm_files
        ]
        gif_path = OUT_DIR / "music_showcase_bsnes.gif"
        frames[0].save(
            gif_path,
            save_all=True,
            append_images=frames[1:],
            duration=67,  # ~15 fps (exact 4-frame step of 60 Hz = 66.6ms!)
            loop=0,
            optimize=True,
        )
        print(f"  Saved animated showcase GIF -> {gif_path} ({len(frames)} frames, {gif_path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
