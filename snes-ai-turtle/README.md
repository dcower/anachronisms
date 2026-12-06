# SUPER FX2 // AI TURTLE

A bootable **128 KB 1993 Super Nintendo (SNES) + SuperFX (GSU-2)** cartridge that runs a tiny **1.58-bit MinGRU language model** right on the 21.47 MHz SuperFX chip. Instead of painting pixels one at a time, the model writes **16–48 bytes of Logo-style turtle drawing bytecode** from scratch—then hands its own program to an on-cartridge vector engine that sketches it stroke-by-stroke onto a `160×128` 256-color Mode 3 canvas while a glowing sprite turtle leads the pen.

![Live SNES + SuperFX Turtle Code-Gen Showcase](rom/out/turtle_showcase_bsnes.gif)

*Captured directly from `snes_ai_turtle.sfc` booting on `bsnes`: the 21.47 MHz SuperFX streams newly written bytecode onto the BG2 HUD, then executes it stroke-by-stroke with an 8-direction hardware sprite turtle cursor.*

![All Six Subjects Rendered on bsnes](rom/out/turtle_grid_bsnes.png)

*Six fresh drawings across all six subjects (`CASTLE`, `TREE`, `ROCKET`, `FLOWER`, `CAT`, `MANDALA`) generated and rasterized natively on `bsnes`—zero host-side inference, zero pre-drawn artwork.*

## How It Works

Two engines share the cartridge's 21.47 MHz SuperFX (GSU-2) RISC coprocessor, 128 KB LoROM, and 64 KB cartridge SRAM:

- **Single-Bank Weights (`44 KB` in ROM Bank `$41`)**: The entire trained weight pack (`ml/out/turtle_llm.bin`)—including activation lookup tables, 24-angle trigonometric tables, six curated 15-bit SNES theme palettes, `int8` embeddings, and 3-layer ternary weights—fits inside one 64 KB SuperFX ROM bank with zero bank crossings.
- **Engine A — 1.58-Bit MinGRU Code Writer (`~150K` parameters)**: Packs four ternary weights (`-1, 0, +1`) per byte and skips cartridge SRAM reads whenever a trit is zero. Scales rows with single-cycle `FMULT; ROL`, updates its 288-byte hidden state in place with `UMULT; HIB`, and picks each next instruction via division-free Top-8 Galois LFSR sampling. Generating one token per GSU-2 call lets bytecode stream live onto the HUD in roughly 3.5–5.5 seconds on real hardware.
- **Engine B — 50-Opcode Q10.6 Turtle Vector VM**: Executes the newly written bytecode straight out of cartridge SRAM (`$70:0100`), rasterizing onto the `160×128` 8bpp Mode 3 framebuffer via hardware `COLOR`, `PLOT`, and `RPIX`:
  - **Zero-drift 24-angle compass**: Subpixel Q10.6 coordinates (`64` subpixels per pixel, `15°` steps) close 3-, 4-, 6-, 8-, 12-, and 24-fold symmetry cleanly without floating point.
  - **Crisp integer primitives**: Clipped Bresenham lines, midpoint circles, horizontal-span filled discs, centered rectangles, and zero-multiply 45° filled triangles.
  - **Branches and bounded loops**: A 4-deep `(x, y, angle, color)` stack (`PUSH`/`POP`) for symmetric towers, fins, and leaves, paired with bounded `REP_4/6/8/12 .. END_REP` loops that expand ~30-byte programs into over 140 geometric steps while always terminating cleanly.
- **512-Byte I-Cache & 65C816 Shell**: Every SuperFX kernel fits inside the chip's 512-byte instruction cache (`rom/src/gsu_turtle.asm`). Meanwhile, the console's 3.58 MHz 65C816 (`rom/src/main.asm`) handles 60 Hz joypad input, double-buffered scanline-212 V-IRQ DMA, syntax-colored bytecode highlighting, and the pulsing turtle cursor sprite—hiding it automatically once a drawing finishes.

## Controls

| SNES Button | Action |
|---|---|
| `A` | Generate and sketch a brand-new drawing (`seed += 257`) |
| `L` / `R` / `SELECT` | Switch subject (`CASTLE`, `TREE`, `ROCKET`, `FLOWER`, `CAT`, `MANDALA`) |
| `Left` / `Right` | Step seed `-1` / `+1` |
| `Up` / `Down` | Step seed `+16` / `-16` |
| `Y` | Replay the current bytecode stroke-by-stroke from step 0 |
| `X` | Toggle full 3-row bytecode listing vs. compact active-instruction bar |
| `START` | Toggle animated stroke-by-stroke sketching vs. instant draw |

## Interactive Browser Demo

Open [`index.html`](index.html) over a local HTTP server to run the exact same integer 1.58-bit MinGRU and 50-opcode Turtle VM directly on `ml/out/turtle_llm.bin` in your browser—complete with a clickable SNES gamepad, interactive bytecode step scrubber, Loop & Branch Expansion Explorer, and an assembly walkthrough of `rom/src/gsu_turtle.asm`.

## Repository Layout

- [`index.html`](index.html) + [`web/`](web/) — Standalone interactive browser demo, bit-exact JS port (`web/trtl.js`), visual pipeline explorer (`web/explainer.js`), and assembly code tour (`web/code_tour.js`).
- [`ml/`](ml/) — Synthetic vector-art corpus generator, 1.58-bit QAT MinGRU trainer, pure-integer reference (`ref_turtle.py`), and exported weights (`out/turtle_llm.bin`).
- [`rom/`](rom/) — 65C816 PPU shell (`src/main.asm`), SuperFX GSU-2 engine (`src/gsu_turtle.asm`), ROM builder, emulator verification tools, and the bootable cartridge (`out/snes_ai_turtle.sfc`).

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/):

```bash
# Build the 128 KB SNES + SuperFX cartridge (rom/out/snes_ai_turtle.sfc)
uv run snes-ai-turtle/rom/build.py

# Run hardware emulator verification on bsnes and snes9x
uv run --with numpy --with pillow snes-ai-turtle/rom/verify_rom.py

# Serve the interactive webpage locally
uv run -m http.server 8000 --directory snes-ai-turtle
```

Load `snes-ai-turtle/rom/out/snes_ai_turtle.sfc` in `bsnes`, `Mesen`, `Ares`, `Snes9x`, or on real SuperFX flash hardware via FXPAK Pro.

## Disclaimer

This is an independent, non-commercial hobbyist research project and is not affiliated with, endorsed by, or sponsored by Nintendo Co., Ltd. Super Nintendo Entertainment System, SNES, and SuperFX are trademarks or registered trademarks of Nintendo Co., Ltd.
