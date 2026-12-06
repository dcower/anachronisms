# VMU CODE — 512-Byte Dreamcast VMU Shader & Piezo Bytebeat Coder

A bootable **1998 Sega Dreamcast VMU** (`.vms`) binary written in hand-tuned Sanyo LC8670 8-bit assembly. Press **A** and an on-device **1.58-bit MinGRU language model** runs inside **486 bytes of RAM**, streams a fresh **9–16 byte executable program** straight into Bank 0 RAM, and immediately hands it to an **8-bit stack virtual machine**—animating 48×32 Bayer-dithered shaders on the olive LCD while driving the VMU's piezo buzzer as a synchronized Bytebeat synth.

![VMU CODE live bytecode writing and shader animation on LC8670](rom/out/gifs/vmu_bytecode_demo.gif)

Every frame above is captured directly from [`vmu_bytecode.vms`](rom/out/vmu_bytecode.vms) executing on our Sanyo LC8670 emulator with zero host-side inference, rendering, or audio shortcuts.

---

## Two Engines in 486 Bytes of RAM

The entire ROM fits into **32 KB (63 VMU blocks)** of single-bank Flash and **486 / 512 bytes** of physical work RAM:

1. **Engine A — On-Device 1.58-Bit MinGRU Code Generator**
   - A 3-layer ternary MinGRU (`D=64`, dual-tile `48`-wide ReLU FFN reused twice per layer, 4-bit lookup embeddings, and a 4-bit sign-magnitude output head) streams straight from Flash ROM via 2-cycle `LDC` reads.
   - Give it one of four vibe prompts—**`PLASMA`**, **`RADAR`**, **`WAVES`**, or **`MATRIX`**—and its division-free Top-8 Galois LFSR sampler writes 9–16 single-byte opcodes straight into Bank 0 `PROG_BUF` (`$A0..$AF`), word-wrapping each mnemonic onto the 48×32 LCD as it goes.
   - Across 240 fresh generations, **99.6%** are stack-balanced and **99.2%** produce animated shaders, with **85%** completely novel programs unseen during training.

2. **Engine B — Live 8-Bit Stack-VM, 4×4 Bayer Halftones & Piezo Bytebeat**
   - A straight-line 28-opcode RPN virtual machine (`X`, `Y`, `T`, `CX`, `CY`, `DIST`, `ANG`, constants `K1..K15`, `SIN`, shifts, `ADD`, `SUB`, `MUL`, `XOR`, `AND`, `OR`, `AVG`, `DUP`, `SWAP`, `HALT`) running on a 6-byte stack (`$B0..$B5`) with a 5-bit binary branch tree and a 2-instruction 9-bit `AVG` (`ADD; RORC`).
   - Evaluates the AI-written bytecode over a `24×16` grid and expands every logical pixel into a `2×2` sub-pixel halftone via a single 64-byte ordered Bayer table (`BAYER2X2_LUT`), animating at **3.3–4.1 FPS** on a controller-docked 6 MHz VMU.
   - Once per frame `t`, evaluates the exact same bytecode at `(x = t & 15, y = (t >> 2) & 15, t)` to modulate hardware Timer-1 (`T1LR = 0x50 + (audio_tos >> 1)`, `T1LC = T1LR >> 1`), giving every shader its own matching square-wave chiptune pulse.

![Four AI-written bytecode shaders running on LC8670](rom/out/screenshots/vmu_bytecode_4vibe_grid.png)

---

## Controls

| Button | Action |
| :--- | :--- |
| **`A`** | Generate a fresh bytecode shader (streams opcodes, then runs live) |
| **`B`** | Cycle vibe (`PLASMA` → `RADAR` → `WAVES` → `MATRIX`) and generate |
| **`Up`** | Toggle **Live Shader View** ↔ **Disassembled Bytecode View** |
| **`Down`** | Mute / unmute Timer-1 Piezo Bytebeat |
| **`Left` / `Right`** | Step 16-bit seed down / up and generate |
| **`MODE`** | Return to Boot Splash |

---

## Interactive Browser Demo

Open [`index.html`](index.html) over any local HTTP server (for example `uv run python -m http.server 8080`) to boot `vmu_bytecode.vms` in a cycle-accurate JavaScript Sanyo LC8670 emulator with:

- Live Web Audio Timer-1 square-wave Piezo Bytebeat playback
- Pearl White / Smoke translucent VMU shell with clickable buttons and keyboard shortcuts
- Live 512-byte WRAM X-Ray highlighting `PROG_BUF` (`$A0..$AF`) and `VM_STK` (`$B0..$B5`) in real time
- Interactive **Visual Pipeline** (including a steppable RPN Stack-VM & Piezo Pitch Explorer) and **Inside the Assembly** walkthrough backed by verbatim `rom/vmu_bytecode.asm` excerpts

---

## Memory & ROM Layout

- **WRAM Bank 0 (`238 / 256 B` active)**: ROM pointers, MinGRU gate scratch, Top-8 sampler (`$40..$4F`), hardware stack (`$80..$97`, max depth 10 B), AI-written bytecode `PROG_BUF` (`$A0..$AF`), 6-byte `VM_STK` (`$B0..$B5`), Bayer/Piezo registers, and Layer 3 hidden state `h[2]` (`$C0..$FF`).
- **WRAM Bank 1 (`248 / 256 B` active)**: Hot ternary/INT4 dot-product registers, Layer 1 & 2 hidden states `h[0..1]` (`$10..$8F`), activation vector `x` (`$90..$CF`), and reused FFN buffer `tmp` (`$D0..$FF`).
- **Flash ROM (`32 KB` / 63 blocks)**: 5.8 KB LC8670 dual-engine kernel + 23.7 KB packed weights and page-aligned lookup tables (`SIGMOID`, `TANH`, `EXP`, `SIN`, `DIST`, `ANG`, `BAYER2X2`).

See [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) for the complete byte-by-byte map.

---

## Build & Run Locally

Requires [`waterbear`](https://github.com/wtetzner/waterbear) (`0.12.0`), a C compiler (`cc`), and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble vmu_bytecode.asm, attach trained weights, and verify against the Python reference
cd vmu-ai-bytecode/rom
uv run verify_golden.py \
  --weights ../ml/out/vmu_bytecode_llm.bin \
  --golden ../ml/out/golden_tests.json \
  --out-vms out/vmu_bytecode.vms \
  --report out/rom_verification.json

# Regenerate the LC8670 demo GIF and 4-vibe showcase grid
uv run --with pillow make_gifs.py \
  --vms out/vmu_bytecode.vms \
  --golden ../ml/out/golden_tests.json
```

---

## Disclaimer

This is an independent, non-commercial homebrew research project and is **not affiliated with, endorsed by, or sponsored by SEGA Corporation**. **Sega**, **Dreamcast**, and **VMU** (Visual Memory Unit) are trademarks or registered trademarks of SEGA Corporation.
