# Super FX² // ARC-Solver

A bootable **1993 Super Nintendo + SuperFX (GSU-2)** cartridge ROM (`128 KB` LoROM, `64 KB` cart SRAM) that solves **genuinely held-out Mini-ARC puzzles—and live puzzles painted on the SNES controller—using on-chip execution-guided test-time search**.

There are no task labels, category prompts, or ground-truth answers stored in the ROM. Instead, the cartridge receives two raw `6×6` four-color Input → Output examples and a third unseen Test Input grid. Running natively on the 21.47 MHz SuperFX coprocessor, a **1.58-bit neural program synthesizer** encodes the examples, generates a candidate Grid-DSL bytecode program one instruction at a time with live execution feedback after every step, and immediately tests it against both examples on-chip. If Candidate #1 misses even a single cell (for example `53/72 FAIL`), the SuperFX automatically samples Candidate #2, #3, and up to 12 tries—displaying every live attempt on screen until it discovers a program that hits **72/72 exact pixel match**, then executes that verified bytecode on the unseen Test Input grid.

Press **B** at any time to paint your own custom `6×6` Input → Output puzzle directly on the SNES D-pad, then press **A** to watch the 1993 SuperFX search for, verify, and run bytecode that solves *your* puzzle.

![Six held-out 3-op Mini-ARC compositions solved 72/72 natively on cycle-accurate bsnes](rom/out/arc_grid_bsnes.png)

![Live on-chip execution-guided Best-of-12 search watching Candidate #1 fail and Candidate #3 solve 72/72 on real bsnes](rom/out/arc_showcase_bsnes.gif)

## Controls

| Button | Normal / Step Mode | Live Edit Mode (`B`) |
| --- | --- | --- |
| **A** | Run on-chip Best-of-12 search on the active puzzle | Exit Edit Mode & immediately solve your custom puzzle |
| **L / R** (or **SELECT**) | Cycle across 12 built-in held-out unseen compositions & solve | Switch active `6×6` grid (`EX1 IN`, `EX1 OUT`, `EX2 IN`, `EX2 OUT`, `TEST IN`) |
| **B** | Enter Live User-Editable Puzzle Mode | Exit Edit Mode back to view mode |
| **D-Pad** | — | Move glowing cell cursor across the `6×6` grid |
| **Y** | — | Cycle cell color (`Empty → Cyan → Gold → Coral`) |
| **X** | Step through synthesized bytecode one op at a time on `TEST IN` | Cycle cell color |
| **START** | Advance RNG seed (`seed + 1`) and run a fresh Best-of-12 search | Clear the active `6×6` grid to empty |

Controller input is latched at 60 Hz inside a WRAM NMI handler even while the SuperFX owns the cartridge bus, keeping menus, stepping, and grid editing crisp and responsive.

## Held-Out Generalization & Test-Time Compute

To prove genuine program synthesis rather than memorization, the 2-op and 3-op instruction composition space was formally split with zero leakage: **120 ordered 2-op pairs** and **110 ordered 3-op triples** were completely held out from training (and no held-out 2-op pair was allowed to appear inside any 3-op training sequence either).

Evaluated across **460 unseen held-out puzzles** using pure-integer SuperFX arithmetic:

| Split | Greedy (`pass@1`) | Best-of-4 (`pass@4`) | Best-of-12 (`pass@12`) | Unseen Test Exact (`pass@1 → pass@12`) |
| --- | ---: | ---: | ---: | ---: |
| Seen 1-op (27 ops) | 96.3% | 100.0% | 100.0% | 100.0% → 100.0% |
| **Held-Out 2-op** (240 unseen) | 48.8% | 66.7% | **82.1%** | 48.8% → **79.2%** (+30.4%) |
| **Held-Out 3-op** (220 unseen) | 42.3% | 56.8% | **70.0%** | 42.3% → **67.7%** (+25.5%) |
| **Combined Held-Out** (460 unseen) | 45.7% | 62.0% | **76.3%** | 45.7% → **73.7%** (+28.0%) |

On-chip execution-guided test-time search recovers **141 held-out puzzles** that greedy decoding missed on the first try—including discovering equivalent alternative programs on the fly when an unseen composition can be factored another way.

## How It Fits on 1993 Hardware

- **One 64 KB ROM bank for the entire synthesizer**: The spatial/relational 1.58-bit encoder, 3-layer 1.58-bit MinGRU decoder (`D = 96`), three page-aligned lookup tables (`SIGMOID`, `TANH`, `EXP`), and 12 built-in held-out puzzles (inputs and example targets only, zero answers) all fit in **57.6 KB** inside a single SuperFX linear ROM bank (`$41`) with zero bank crossings.
- **28-opcode `6×6` Grid-DSL VM right on the SuperFX**: All 27 grid transformations (rotations, flips, transpose, four-way gravity, shifts, left/right & top/bottom mirroring, bounding-box fill, 4-connected halo outline, interior hollowing, `2×2` quadrant tiling, and nine color remaps) plus `HALT` execute natively in 13 instruction-cache-friendly SuperFX code blocks (every block under the 512-byte GSU-2 I-cache limit).
- **REPL execution feedback + zero-division math**: After every generated instruction, the SuperFX applies the op to both examples in cart SRAM and re-encodes the updated intermediate grids so the neural network sees the exact effect of its own code before picking the next instruction. Every feature, ternary dot product (`FMULT; ROL`), MinGRU gate (`UMULT` + `HIB`), and Top-8 Galois LFSR sample runs in pure integer arithmetic with zero floating-point ops and zero division.
- **16-bit Mode 1 multi-grid UI on the 65C816**: The 3.58 MHz Ricoh 5A22 renders all six beveled `6×6` 4bpp tile grids (`EX1`, `EX2`, and `TEST → AI OUT`), live `PASS`/`FAIL` badges, score progress bar, live candidate bytecode pipeline, multi-try history strip, animated OAM edit cursor and search sparks, and pixel-art SNES button keycaps.

## Interactive Browser Demo

Open [`index.html`](index.html) over any local static server (for example `python3 -m http.server` from the repo root, then visit `/snes-ai-arc/`) to run the exact `ml/out/arc_llm.bin` synthesizer and 28-opcode Grid-DSL VM directly in your browser:

- **Live `6×6` Grid Editor & Best-of-12 Search Trace**: Cycle all 12 built-in held-out compositions, click any Demo or Test Input cell to paint your own custom puzzle, and press **Solve (`A`)** to watch every candidate attempt (`pass@1` vs `pass@k` rescue) verify on-chip in real time.
- **Visual Pipeline & Assembly Walkthrough**: Explore the 45.7% → 73.7% (`+28.0%`) test-time search lift, experiment with all 28 Grid-DSL opcodes in a live `6×6` sandbox, and step through verbatim SuperFX GSU-2 assembly from [`rom/src/gsu_arc.asm`](rom/src/gsu_arc.asm).

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble snes_ai_arc.sfc (128 KB) with 4bpp Mode 1 assets and trained ml/out/arc_llm.bin
uv run --with pillow snes-ai-arc/rom/build.py

# Run the full bsnes + snes9x verification suite (81 VM unit tests, 12 held-out puzzles, X step, live B edit)
uv run --with pillow --with numpy snes-ai-arc/rom/verify_rom.py --bsnes-count 12

# Regenerate the real bsnes animated GIF and 6-puzzle showcase collage
uv run --with pillow snes-ai-arc/rom/capture_media.py
```

Open `rom/out/snes_ai_arc.sfc` in any accurate SuperFX-capable SNES emulator (`bsnes`, `Mesen`, `Ares`, `Snes9x`) or on real SNES hardware via an FXPAK PRO / SD2SNES flash cartridge.

## Directory Layout

- [`ml/`](ml/) — Binary contract (`SPEC.md`), pure-integer reference simulator (`ref_arc.py`), zero-leakage OOD split & corpus generator (`gen_corpus.py`), 1.58-bit QAT trainer & formal OOD evaluator (`train_arc_llm.py`), and exported `out/arc_llm.bin`.
- [`rom/src/main.asm`](rom/src/main.asm) — Ricoh 5A22 (65C816) Mode 1 PPU setup, 60 Hz WRAM joypad latch & SuperFX runner, live Best-of-12 search controller, `X` Step Mode, and `B` Live Grid Editor.
- [`rom/src/gsu_arc.asm`](rom/src/gsu_arc.asm) — SuperFX GSU-2 assembly for the 352-dim feature extractor, 1.58-bit REPL encoder & 3-layer MinGRU, Top-8 LFSR sampler, and all 28 Grid-DSL VM instructions.
- [`rom/src/render_ui.asm`](rom/src/render_ui.asm) — 16-bit Mode 1 multi-grid renderer, cyberdeck search monitor, multi-try trace strip, SNES button keycap dock, and animated OAM cursor/spark sprites.
- [`rom/tools/gen_assets.py`](rom/tools/gen_assets.py) — Procedural 4bpp beveled puzzle block, circuit backdrop, drop-shadow font, cyberdeck chrome, keycap, and palette generator.
- [`rom/build.py`](rom/build.py), [`rom/verify_rom.py`](rom/verify_rom.py), & [`rom/capture_media.py`](rom/capture_media.py) — Reproducible 128 KB ROM builder, I-cache audit, headless `bsnes`/`snes9x` verification suite, and showcase capture tool.

---

*Independent research & hobby project. Not affiliated with or endorsed by Nintendo. Super Nintendo Entertainment System (SNES) and Super FX are trademarks of Nintendo.*
