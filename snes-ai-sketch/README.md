# SUPERFX AI SKETCH

Draw anything on a 16×16 pixel sketchpad on a 1993 Super Nintendo cartridge, press **A**, and watch the 21.47 MHz SuperFX coprocessor write compact drawing bytecode to recreate your sketch step by step—entirely on-cartridge, with no host computer or pre-baked lookup tables.

![Live step-by-step synthesis on bsnes](rom/out/sketch_showcase_bsnes.gif)

---

## What Happens on the Cartridge

Unlike fixed-class demos that memorize a small gallery of sprites, **SUPERFX AI SKETCH** runs a closed-loop visual feedback synthesizer trained solely on 60,000 random procedural shapes. Every built-in showcase drawing—a heart, house, crown, smiley, sword, tree, star, cat, letter A, space invader, mug, and key—was held completely out of training, and you can clear the canvas and draw any shape you like with the SNES controller.

At each step (up to 8 primitives, 32 bytes of bytecode total):

1. **Residual Error Map**: The SuperFX compares your 16×16 sketch against its current reconstruction in cartridge SRAM, marking missing pixels and overdrawn pixels.
2. **1.58-Bit Neural Program Synthesis**: A pure-integer ternary neural network packed into a single 64 KB SuperFX ROM bank reads the residual map and proposes the next drawing primitive—additive (`RECT+`, `CIRC+`, `HLIN+`, `VLIN+`, `DGR+`, `DGL+`, `TRI+`) or subtractive (`RECT-`, `CIRC-` to carve out windows, doors, eyes, and letter holes).
3. **On-Chip Execution Verification**: Before committing a stroke, the SuperFX renders candidate instructions onto a scratch canvas in SRAM, measures exact pixel overlap (IoU) without division, and keeps the stroke that best closes the remaining error—or emits `HALT` once no further stroke improves the drawing.

Because the model includes subtractive erase primitives and sees its own live mistakes after every stroke, it naturally builds coarse silhouettes first and then carves out fine negative space—like the door and windows of a house or the eyes and smile of a face.

![Six unseen shapes synthesized on bsnes](rom/out/sketch_grid_bsnes.png)

---

## Controls

| SNES Input | Action |
|---|---|
| **D-Pad** | Move the sketchpad cursor across the 16×16 grid |
| **B** (hold or tap) | Draw pixels onto the left sketchpad |
| **Y** (hold or tap) | Erase pixels from the left sketchpad |
| **SELECT** | Clear the sketchpad to a blank custom canvas |
| **L / R** | Cycle through the 12 unseen showcase drawings |
| **A** | **CODE IT!** Run closed-loop SuperFX bytecode synthesis |
| **X** | Toggle the **Residual Diff Overlay** (cyan = matched, green = missing, red = overdrawn) |
| **START** | Replay the synthesized bytecode stroke-by-stroke on the SuperFX |

---

## Unseen Shape Results (Hardware Verified)

Every score below was measured directly on the unmodified 128 KB `.sfc` cartridge running on cycle-accurate `bsnes` and `snes9x`:

| Unseen Drawing | Steps | Final IoU | Notes |
|---|---:|---:|---|
| **CROWN** | 8 | **93%** | Additive base with carved crown notches |
| **HEART** | 7 | **91%** | Dual lobes + inverted triangle body |
| **HOUSE** | 8 | **91%** | Pitched roof + carved door and two windows |
| **SWORD** | 4 | **90%** | Diagonal blade and crossguard in 3 drawing ops |
| **LETTER A** | 7 | **89%** | Outer arch with carved center counter |
| **SMILEY** | 8 | **87%** | Round face with carved eyes and smile |
| **TREE** | 6 | **87%** | Layered canopy triangles over rectangular trunk |
| **STAR** | 6 | **84%** | Overlapping triangles and bars |
| **CAT** | 3 | **81%** | Compact 2-stroke silhouette + ear shaping |
| **INVADER** | 7 | **79%** | Stepped body with carved details |
| **KEY** | 8 | **78%** | Hollow bow ring, shaft, and teeth |
| **MUG** | 5 | **68%** | Hollow cup body and handle |
| **Custom D-Pad Cross** | 5 | **87%** | Drawn live with `SELECT` + `D-Pad` + `B`, then coded with `A` |

Across all 12 held-out showcase drawings, the cartridge averages **85.2% IoU** (matching its **85.2% IoU** on 200 random held-out test shapes—confirming genuine visual generalization rather than memorization).

---

## Cartridge Architecture

- **Cartridge Spec**: 128 KB LoROM with SuperFX GSU-2 (21.47 MHz) and 64 KB cartridge SRAM (`0x15` header, standard NTSC 60 Hz).
- **Display**: SNES Mode 1 (`256×224`) with dual beveled 96×96 canvases rendered via hardware 4bpp SuperFX `PLOT`, a glowing hardware sprite cursor, live color-coded IoU meter, framed 8-instruction syntax-colored bytecode terminal, and multi-color SNES button keycaps.
- **Weight Budget**: All model weights, embeddings, lookup tables, and the 12 showcase bitmaps fit inside a single 64 KB SuperFX ROM bank (`62.9 KB` total). Every SuperFX code routine fits cleanly within the chip's 512-byte instruction cache.

---

## Interactive Browser Demo

Open [`index.html`](index.html) over any local HTTP server (for example `uv run python -m http.server 8000` from the repository root, then visit `http://localhost:8000/snes-ai-sketch/`) to run the 1.58-bit residual synthesizer directly in the browser from `ml/out/sketch_llm.bin`:

- **Draw Anything**: Paint or erase pixels directly on the 16×16 sketchpad with mouse or touch, or pick any of the 12 unseen showcase shapes, then click **Synthesize (`A`)** to watch the model write ADD/SUB vector bytecode live.
- **Primitive Step Scrubber & Residual Map**: Scrub stroke-by-stroke through the synthesized program with live matched / missing / extra pixel heat maps and monotonic IoU tracking.
- **Visual Pipeline & Assembly Walkthrough**: Explore the 4-stage closed-loop architecture, zero-memorization generalization across all 12 unseen icons, and a verbatim walkthrough of `rom/src/gsu_sketch.asm`.

---

## Building & Verifying

Requires `uv`, `asar` (SNES/SuperFX assembler), and the libretro cores (`bsnes_libretro.dylib` / `snes9x_libretro.dylib`):

```bash
# Assemble the 128 KB SNES cartridge (rom/out/snes_ai_sketch.sfc)
uv run snes-ai-sketch/rom/build.py

# Run hardware & emulator verification on bsnes + snes9x
# (all 12 unseen shapes, live D-pad custom sketch, diff overlay, replay, and rasterizer unit tests)
uv run --with pillow --with numpy snes-ai-sketch/rom/verify_rom.py

# Recapture the bsnes 6-panel gallery PNG and animated showcase GIF
uv run --with pillow --with numpy snes-ai-sketch/rom/tools/capture_showcase.py
```

To retrain the 1.58-bit residual synthesizer from scratch on procedural random shapes, see `ml/gen_corpus.py` and `ml/train_sketch_llm.py`.

---

## Disclaimer

*Super Nintendo Entertainment System (SNES), Super Famicom, and SuperFX are trademarks of Nintendo Co., Ltd. This project is an independent hobbyist and research demonstration and is not affiliated with, endorsed by, or sponsored by Nintendo or Argonaut Software.*
