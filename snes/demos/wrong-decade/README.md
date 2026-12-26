# WRONG DECADE — SNES SuperFX Demoscene Prod

A real, bootable **71.2-second SNES SuperFX GSU-2 + Sony SPC700 demoscene prod** ("trackmo") packed into a single **512 KB LoROM cartridge** (`out/wrong_decade.sfc`, 489.0 KB used).

**Watch & Download:** [dcower.com/anachronisms/snes/demos/wrong-decade/](https://dcower.com/anachronisms/snes/demos/wrong-decade/)

## What Runs on the SNES

- **Real-Time Anisotropic 3D Gaussian Splatting (GSU-2 @ 21.47 MHz, 64 KB SRAM):**
  - Up to `1,024` back-face-culled anisotropic Gaussian splats in Mode 3 (`256×224`, 256 colors) with hybrid `0.56r` solid-core + Bayer-dithered optical blending stamps (`WD_ANISO=1|0`, `WD_SOLID_CORE=1|0`).
  - Smooth 144-color (`9 × 16` monotonic ramps) metallic/iridescent relighting (`GsuRelightToVfx`) with baked 3D hemisphere crevice ambient occlusion.
  - Seamless 2D-to-3D cyan laser peel (16-bit pixel-art Utah Teapot → 3DGS, `IoU = 0.906`), triple-chained 1-to-1 Hungarian morphs (`Teapot → Stanford Bunny → T-800`), 60 FPS volumetric cryo-laser quench (`molten fire → T2 liquid-mercury chrome`), real-model LSD space inversion + 4-way kaleidoscope, and 3DGS digit morphing (`1993 ↔ 2026`).
- **Live On-Chip Neural Chiptune Composer (17.2 KB Ternary MinGRU on GSU-2 + Sony SPC700):**
  - A 2-layer `D = 64` ternary MinGRU (`ml/out/chiptune_weights.bin`, `17,202 B`) trained on 1,290 real `.xm`/`.mod` keygen/cracktro modules.
  - Runs live on the SuperFX between graphics frames (`1.48` frames/step), composing distinct multi-decade motifs (`1975`, `1994`, `2029`), interpolating 128-D hidden states across eras for the Act IV breakdown, and composing 100% of the Act V outro live on hardware—verified bit-exact (`264/264` steps, `234/234` tokens, `17/17` ARAM uploads) against the Python reference in `bsnes`.
  - Played back on the Sony SPC700 + S-DSP (`spc/out/spc_driver.bin`, `3.5 KB`) with custom BRR chiptune instruments, stereo FIR echo, and live 8-channel `VxENVX` telemetry driving the 60 FPS oscilloscope and 32-band spectrum analyzer.
- **60 FPS 65C816 PPU / HDMA Raster Effects:**
  - Beat-pulsing wireframe mountains (`BG2VOFS` + `BG2HOFS` raster wave + CGRAM neon flash), 3-depth vaporwave parallax city skyline with sliced retro sun and 60 FPS twinkling CGRAM windows, live MinGRU neural-delta bars, progressive piano roll, and Trinitron CRT power-on/off bookends.

## Directory Layout

- `out/wrong_decade.sfc` — Bootable 512 KB SNES LoROM cartridge (run in `bsnes` or hardware/flashcart with SuperFX GSU-2 support).
- `ml/` — Keygen module parser, ternary MinGRU training/hillclimbing scripts, golden reference (`ref_chiptune.py`), and exported `17.2 KB` weights (`ml/out/chiptune_weights.bin`).
- `spc/` — Sony SPC700 chiptune sound driver (`spc_chiptracker.asm`) and BRR soundfont generator (`gen_chip_brr.py`).
- `assets/` — 3D Gaussian splat fitters (`gen_teapot.py`, `gen_mesh.py`, `gen_endo.py`, `gen_ohshit.py`, `gen_aniso.py`), 2D PPU/HDMA generators (`gen_2d.py`, `gen_teapot2d.py`, `gen_twist_cards.py`), and prebuilt binaries (`assets/out/`).
- `rom/` — Full 65C816 + SuperFX GSU-2 assembly engine (`rom/src/`), ROM assembler (`rom/build.py`), and cycle-accurate `bsnes` verification/capture harness (`rom/capture_demo.py`).

## Building & Verifying

Requires `uv`, `asar`, and `bsnes` (with headless CLI or libretro core for capture/verification):

```bash
cd snes/demos/wrong-decade

# Assemble the 512 KB ROM from prebuilt assets, soundfont, and trained weights
uv run rom/build.py

# Verify 100% bit-exact on-SNES MinGRU composition in bsnes
uv run rom/capture_demo.py --bench-ml
```

## Model Credits

- **Utah Teapot** (Martin Newell, 1975)
- **Stanford Bunny** (Stanford Computer Graphics Laboratory, 1994)
- **T-800 Endoskull** — Thingiverse #4937072, licensed under [CC-BY 4.0](https://creativecommons.org/licenses/by/4.0/)
