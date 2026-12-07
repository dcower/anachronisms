#!/usr/bin/env python3
"""Capture real cycle-accurate bsnes audio & video showcase media for SNES AI SYMPHONY (SMUS v2).

Generates directly from `snes_ai_music.sfc` (256 KB LoROM) running on `bsnes_libretro.dylib`:
  1. out/music_bsnes_overworld.wav : Real bsnes stereo S-DSP recording (16-bar macro arc OVERWORLD, 120 BPM, ~32 s)
  2. out/music_bsnes_boss.wav      : Real bsnes stereo S-DSP recording (16-bar macro arc BOSS, 136 BPM, ~28 s)
  3. out/music_bsnes_water.wav     : Real bsnes stereo S-DSP recording (12-bar macro arc WATER, 92 BPM, ~31 s)
  4. out/music_bsnes_morph.wav     : Real bsnes stereo S-DSP recording (12-bar live OVERWORLD->BOSS->WATER morph, ~26 s)
  5. out/music_grid_bsnes.png      : 2x2 5-track HUD collage across OVERWORLD, BOSS, WATER, STARLIGHT (CHORUS!)
  6. out/music_showcase_bsnes.gif  : Animated 2x crisp 5-track tracker + live AI BRR choir + style morph
"""

from __future__ import annotations

import struct
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image

ROM_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROM_DIR.parent.parent
RUNNER = ROM_DIR / "tools" / "snes_audio_runner"
BSNES = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
OUT_DIR = ROM_DIR / "out"
SFC = OUT_DIR / "snes_ai_music.sfc"


def patch_boot_config(
    sfc_bytes: bytes,
    seed: int,
    style: int,
    temp: int,
    out_path: Path,
    arc_start: int = 0,
) -> None:
    rom = bytearray(sfc_bytes)
    struct.pack_into("<HBBBB", rom, 0x0010, seed & 0xFFFF, style & 7, temp & 3, arc_start & 15, 0)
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
    wav_start: int = 186,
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


def wav_stats(path: Path) -> str:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(raw, dtype=np.int16).reshape(-1, 2).astype(np.float64) / 32768.0
    dur = len(pcm) / sr
    rms_l = float(np.sqrt(np.mean(pcm[:, 0] ** 2)))
    rms_r = float(np.sqrt(np.mean(pcm[:, 1] ** 2)))
    peak = float(np.max(np.abs(pcm)))
    sdiff = float(np.sqrt(np.mean((pcm[:, 0] - pcm[:, 1]) ** 2)))
    return f"{dur:.1f}s @ {sr} Hz | RMS L={rms_l:.3f} R={rms_r:.3f} Peak={peak:.3f} StereoDiff={sdiff:.3f}"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sfc_bytes = SFC.read_bytes()

    with tempfile.TemporaryDirectory(prefix="snes_music_v2_cap_") as td:
        tmp = Path(td)

        # ---- 1. Real bsnes Stereo S-DSP WAV Recordings (Full Macro Arcs!) ----
        print("=== 1. Capturing real bsnes stereo S-DSP WAV recordings (SMUS v2) ===")
        wav_ow = OUT_DIR / "music_bsnes_overworld.wav"
        run_bsnes(SFC, num_frames=2100, wav_out=wav_ow, wav_start=186)
        print("  OVERWORLD:", wav_stats(wav_ow))

        rom_boss = tmp / "boss.sfc"
        patch_boot_config(sfc_bytes, 101, 1, 1, rom_boss)
        wav_boss = OUT_DIR / "music_bsnes_boss.wav"
        run_bsnes(rom_boss, num_frames=1880, wav_out=wav_boss, wav_start=186)
        print("  BOSS     :", wav_stats(wav_boss))

        rom_water = tmp / "water.sfc"
        patch_boot_config(sfc_bytes, 102, 2, 1, rom_water)
        wav_water = OUT_DIR / "music_bsnes_water.wav"
        run_bsnes(rom_water, num_frames=2080, wav_out=wav_water, wav_start=186)
        print("  WATER    :", wav_stats(wav_water))

        rom_morph = tmp / "morph.sfc"
        patch_boot_config(sfc_bytes, 42, 0, 1, rom_morph)
        wav_morph = OUT_DIR / "music_bsnes_morph.wav"
        run_bsnes(
            rom_morph,
            num_frames=1740,
            holds=["510:513:R", "955:958:R"],
            wav_out=wav_morph,
            wav_start=186,
        )
        print("  MORPH    :", wav_stats(wav_morph))

        # ---- 2. 4-Panel Style Collage (music_grid_bsnes.png) ----
        print("\n=== 2. Capturing 4-panel bsnes 5-track HUD collage (CHORUS across 4 styles!) ===")
        panel_specs = [
            (0, 100, 995),   # OVERWORLD (emerald) — CHORUS Bar 7 playing + Bar 8 preview ready!
            (1, 101, 855),   # BOSS (crimson) — CHORUS Bar 7 playing + GSU LED lit composing!
            (2, 102, 1235),  # WATER (aqua) — CHORUS Bar 7 playing + Bar 8 preview ready!
            (3, 103, 1095),  # STARLIGHT (violet) — CHORUS Bar 7 playing + GSU LED lit composing!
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
        # Start on arc_start=5 (VERSE turnaround -> CHORUS!) so GIF immediately bursts into full 5-track CHORUS + live VOX!
        # Bar 0 (f=188..306 OVERWORLD), Bar 1 (f=307..425 OVERWORLD CHORUS!), press R at f=390 -> Bar 2 switches to BOSS (f=426..530)!
        # Press R at f=510 -> Bar 4 switches to WATER (f=636..792)!
        rom_gif = tmp / "gif.sfc"
        patch_boot_config(sfc_bytes, 100, 0, 1, rom_gif, arc_start=5)
        seq_dir = tmp / "seq"
        seq_dir.mkdir()
        run_bsnes(
            rom_gif,
            num_frames=820,
            holds=["390:393:R", "510:513:R"],
            dump_seq=(200, 5, 815, seq_dir / "fr"),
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
            duration=83,  # ~12 fps (exact 5-frame step of 60 Hz = 83.3 ms!)
            loop=0,
            optimize=True,
        )
        print(f"  Saved animated showcase GIF -> {gif_path} ({len(frames)} frames, {gif_path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
