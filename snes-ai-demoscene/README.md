# Super FX² // AI Demoscene Coder

A bootable **1993 Super Nintendo + SuperFX (GSU-2)** cartridge ROM (`128 KB` LoROM, `64 KB` cart SRAM) that runs a **1.58-bit MinGRU language model** right on the 21.47 MHz SuperFX coprocessor to write fresh shader bytecode, then immediately compiles and executes its own code per pixel in animated 256-color Mode 3.

Nothing is pre-generated or streamed from a host PC. Pick a vibe or press **A** on a real SNES controller, watch the on-cartridge neural network stream assembly mnemonics into cartridge SRAM live on the HUD (~2 seconds per shader at 21.47 MHz), and watch the SuperFX stack VM animate the freshly written shader at **7–10 FPS**.

![Six AI-generated Mode 3 shaders running natively on SNES SuperFX in bsnes](rom/out/demoscene_grid_bsnes.png)

![Live on-cartridge bytecode generation and real-time Mode 3 execution in bsnes](rom/out/demoscene_showcase_bsnes.gif)

## Controls

| Button | Action |
| --- | --- |
| **A** | Write & run a brand-new shader (`seed + 257` for an immediate motif jump) |
| **L / R** or **SELECT** | Switch prompt vibe (`PLASMA`, `TUNNEL`, `SPIRAL`, `WAVES`, `RIPPLE`, `CHECKER`) and load its 252-color palette |
| **Left / Right** | Step seed `-1` / `+1` |
| **Up / Down** | Step seed `+16` / `-16` |
| **X** | Toggle the live disassembled bytecode listing on the HUD |
| **START** | Pause / resume animation time `T` |

Controller inputs are latched at 60 Hz inside a WRAM NMI handler even while the SuperFX owns the cartridge bus, so switching vibes or nudging the seed mid-generation restarts cleanly on the next token.

## How It Fits on 1993 Hardware

- **Everything in one 64 KB ROM bank**: All 146,448 1.58-bit MinGRU weights, five page-aligned math lookup tables (`SIN`, `COLOR_MAP`, `SIGMOID`, `TANH`, `EXP`), three precomputed `80×64` polar/tunnel coordinate tables (`RAD`, `ANG`, `RINV`), and six 252-color SNES Mode 3 palettes pack into **60,448 bytes** inside a single SuperFX linear ROM bank (`$41`). Neither the language model nor the shader engine ever crosses a ROM bank boundary.
- **On-cartridge 1.58-bit MinGRU**: Four ternary weights (`-1, 0, +1`) pack into every ROM byte LSB-first, letting zero weights skip cartridge SRAM reads altogether. Each row requantizes with hardware `FMULT; ROL`, the MinGRU hidden-state blend uses single-cycle `UMULT` + `HIB`, and Top-8 sampling picks the next opcode with a 16-bit Galois LFSR and zero division. Stepping one token per GSU call lets the SNES stream every newly generated mnemonic straight to the HUD.
- **Stack-specialized Direct-Threaded Stack-VM**: Before rendering each frame, a tiny on-chip compiler walks the straight-line 8–24 byte shader once, tracks exact compile-time stack depth (`0..8`), strips `NOP`s, and emits fused `Spill+Push` threaded pointers into SRAM. The entire 32-opcode VM, central dispatch loop, and 2×2 hardware `PLOT` scanline flush fit inside **one 512-byte GSU-2 instruction cache block**, keeping top-of-stack live in `R0` with zero runtime bounds checks and zero cache misses.
- **Tear-free 256-color Mode 3**: The VM shades `80×64` native pixels, doubles them 2×2 through hardware `PLOT` into a `160×128` 8bpp framebuffer in cartridge SRAM, and double-buffers VRAM via scanline-timed V-IRQ DMA so every frame flips cleanly with zero flicker.

## Interactive Browser Demo

Open [`index.html`](index.html) over a local static server to run the exact pure-integer SuperFX neural network and 32-opcode Stack-VM directly on [`ml/out/demo_llm.bin`](ml/out/demo_llm.bin) in your browser—complete with a clickable SNES gamepad, live 21 MHz token streaming, an interactive **Bytecode Expression Inspector**, a **Stack-VM Step Visualizer**, and an **Inside the Assembly** walkthrough of [`rom/src/gsu_demo.asm`](rom/src/gsu_demo.asm).

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble snes_ai_demoscene.sfc (128 KB) from ml/out/demo_llm.bin
uv run snes-ai-demoscene/rom/build.py

# Run the cartridge verification suite on bsnes and snes9x
uv run --with numpy --with pillow snes-ai-demoscene/rom/verify_rom.py

# Serve the interactive webpage locally
uv run -m http.server 8000 --directory snes-ai-demoscene
```

Open `rom/out/snes_ai_demoscene.sfc` in any accurate SuperFX-capable SNES emulator (`bsnes`, `Mesen`, `Ares`, `Snes9x`) or on real SNES hardware via an FXPAK PRO / SD2SNES flash cart.

## Directory Layout

- [`index.html`](index.html) + [`web/`](web/) — Standalone interactive browser port of the 1.58-bit MinGRU + 32-opcode Stack-VM, Expression Inspector, Visual Pipeline, and GSU-2 Assembly Tour.
- [`ml/`](ml/) — 21,000-shader corpus generator (`gen_corpus.py`), quantization-aware 1.58-bit MinGRU trainer (`train_demo_llm.py`), pure-integer reference engine (`ref_demo.py`), binary spec (`SPEC.md`), and trained `out/demo_llm.bin`.
- [`rom/src/main.asm`](rom/src/main.asm) — Ricoh 5A22 (65C816) Mode 3 PPU setup, per-vibe palette upload, 60 Hz WRAM joypad latch, live bytecode HUD disassembler, and double-buffered VRAM DMA.
- [`rom/src/gsu_demo.asm`](rom/src/gsu_demo.asm) — SuperFX GSU-2 assembly for both the 1.58-bit MinGRU language model and the 32-opcode Direct-Threaded Stack-VM + 2×2 `PLOT`.
- [`rom/build.py`](rom/build.py) & [`rom/verify_rom.py`](rom/verify_rom.py) — ROM builder, I-cache audit, and headless `bsnes`/`snes9x` verification suite.

---

*Independent research & hobby project. Not affiliated with or endorsed by Nintendo. Super Nintendo Entertainment System (SNES) and Super FX are trademarks of Nintendo.*
