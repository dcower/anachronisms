# SuperFX AI Raw JIT

A bootable **128 KB 1993 Super Nintendo + SuperFX (GSU-2)** cartridge where an on-chip 1.58-bit language model writes **actual raw SuperFX machine-code bytes** directly into cartridge SRAM, prints both the raw hex dump and live GSU-2 disassembly on screen, and then jumps the SuperFX processor straight into its own freshly written machine code — **no bytecode virtual machine, no interpreter, pure 21.47 MHz silicon execution at 15–20 FPS**.

![SuperFX AI Raw JIT running live on bsnes](rom/out/jit_showcase_bsnes.gif)

## What Is Happening on Hardware

Most retro code-generation demos generate an intermediate bytecode and run a small interpreter loop per pixel. This cartridge skips the VM entirely:

1. **On-Chip Machine-Code Generation**: A 3-layer 1.58-bit MinGRU language model running on the 21.47 MHz SuperFX chip samples a sequence of register, ALU, shift, multiply, and ROM-table operations conditioned on one of six demoscene prompts (`PLASMA`, `VORTEX`, `TUNNEL`, `MOIRE`, `WARP`, `NEBULA`).
2. **Direct SRAM Emission (`$70:0100`)**: As each token is sampled, the SuperFX writes the corresponding raw GSU-2 machine-code bytes verbatim into cartridge SRAM starting at `$70:0130`, wrapped in a fixed 48-byte frame prologue (`$70:0100`) and an 87-byte hardware `COLOR`/`PLOT`/`LOOP`/`RPIX`/`STOP` epilogue. The entire self-contained kernel always fits inside **one single 512-byte SuperFX instruction cache block**.
3. **Live Hex + Assembly Disassembly**: While the model emits bytes, the SNES Ricoh 5A22 CPU reads the live bytes directly out of `$70:0130` and streams both the raw hex dump and real GSU-2 assembly mnemonics (`MV0,1`, `ADD R3`, `MUL #3`, `XOR R1`, `GETB`, `GETBS`, `ASR`, `HIB`) onto the Mode 3 BG2 HUD.
4. **Native Execution (`PBR = $70`, `R15 = $0100`)**: The moment the kernel finishes compiling, the SNES sets the SuperFX program bank register to cartridge SRAM (`PBR = $70`) and starts execution at `R15 = $0100`. The GSU-2 caches its own AI-written machine code via `CACHE` and renders 80×64 pixels scaled 2×2 into a 160×128 256-color Mode 3 canvas via hardware `PLOT` at **15–20 FPS** on cycle-accurate `bsnes` — roughly 2× faster than an equivalent on-chip bytecode VM.

![All six prompts compiled and executed natively from Cart SRAM on bsnes](rom/out/jit_grid_bsnes.png)

## Controls

| Button | Action |
|---|---|
| **A** | Compile and jump into a brand-new raw GSU-2 shader kernel |
| **L / R / SELECT** | Cycle prompt (`PLASMA`, `VORTEX`, `TUNNEL`, `MOIRE`, `WARP`, `NEBULA`) |
| **Left / Right** | Step random seed by `-1` / `+1` |
| **Up / Down** | Step random seed by `+16` / `-16` |
| **X** | Toggle live `$70:0130` raw hex + GSU-2 disassembly HUD |
| **START** | Pause / resume animation time `T` |

## Cartridge Architecture

- **Cartridge Size**: 128 KB LoROM (`snes_ai_jit.sfc`) with 64 KB cartridge SRAM (`$70:0000–$70:FFFF`).
- **Bank `$00` (65C816)**: Mode 3 PPU setup, 60 Hz WRAM NMI joypad latching (works cleanly while the SuperFX owns the cartridge bus), live `$70:0130` hex/disassembly HUD renderer, double-buffered 2-chunk V-IRQ VRAM DMA at scanline 193, and direct `PBR = $70, R15 = $0100` kernel launching.
- **Bank `$01` (SuperFX GSU-2)**: Six I-cache-aligned code blocks (all under 512 bytes) implementing the ternary matvec kernel, MinGRU gate update, Top-8 Galois LFSR sampler, and raw machine-code emitter into cartridge SRAM.
- **Bank `$41` (Model + Tables)**: Single 64 KB linear SuperFX ROM bank holding all quantized 1.58-bit model weights, trig and polar lookup tables, the raw GSU-2 instruction emission table, and six 252-color demoscene palettes with zero bank crossings.
- **Safety by Construction**: Every emitted instruction sequence uses only register-to-register ALU ops and read-only ROM table lookups (`R0`, `R7`, `R8`, `R14`), with zero branches and zero writes to loop counters or SRAM — so every generated program is guaranteed crash-free real SuperFX machine code.

## Interactive Browser Demo

Open [`index.html`](index.html) over any local HTTP server (for example `uv run python -m http.server 8000` from the repository root, then visit `http://localhost:8000/snes-ai-jit/`). The page loads `ml/out/jit_llm.bin` directly in the browser, streams raw GSU-2 opcode bytes into simulated Cart SRAM at `$70:0130`, disassembles them side-by-side, and lets you click any pixel on the live Mode 3 viewport to trace `R0–R14` instruction by instruction with zero virtual machine.

## Building and Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Build the 128 KB SNES + SuperFX cartridge (rom/out/snes_ai_jit.sfc)
uv run snes-ai-jit/rom/build.py

# Verify emitted machine code and Mode 3 output on bsnes & snes9x
uv run --with pillow --with numpy snes-ai-jit/rom/verify_rom.py

# Re-capture the bsnes showcase GIF and 6-prompt gallery PNG
uv run --with pillow snes-ai-jit/rom/tools/capture_showcase.py
```

You can load `snes-ai-jit/rom/out/snes_ai_jit.sfc` in any accurate SuperFX-capable SNES emulator (`bsnes`, `ares`, `Mesen 2`, `Snes9x`) or on real SNES hardware via an FXPAK Pro / SD2SNES.

---

*Disclaimer: This is an independent, non-commercial research and demoscene homebrew project. Super Nintendo Entertainment System (SNES) and Super FX are registered trademarks of Nintendo Co., Ltd. This project is not affiliated with, endorsed by, or sponsored by Nintendo.*
