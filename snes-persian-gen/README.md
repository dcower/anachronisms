# Super FX2 Persian Cat Generator

A bootable **1993 Super Nintendo + SuperFX (GSU-2)** cartridge ROM (`512 KB` ROM, `64 KB` cart SRAM) that generates brand-new **64×64 256-color Persian cats** from scratch on the 21.47 MHz SuperFX coprocessor.

No pre-rendered sprites or compressed photo sheets — every cat is synthesized live from a 16-bit seed and a coat class using an INT8 neural generator, streaming strip-by-strip onto SNES Mode 3 (~17.4 seconds per cat at 21.47 MHz).

![Four Persian cats generated natively on SNES SuperFX GSU-2 in bsnes](rom/out/persian_showcase_bsnes.png)

![Live strip-by-strip Persian cat generation on SNES Mode 3](rom/out/persian_stream_bsnes.gif)

## Controls

| Button | Action |
| --- | --- |
| **A** | Generate a new Persian cat (`seed + 1`) |
| **L / R** or **SELECT** | Cycle coat class (`ANY`, `WHITE/CREAM`, `GINGER/GOLD`, `SILVER/GRAY`, `BLACK/SMOKE`, `CALICO/TABBY`) |
| **Left / Right** | Step seed `-1` / `+1` |
| **Up / Down** | Step seed `+16` / `-16` |
| **START** | Toggle auto-gallery mode |

Joypad presses are sampled at 60 Hz inside the WRAM NMI handler even while the SuperFX owns the cartridge bus (`RON=1`), so changing coat or seed mid-render restarts immediately on the next strip.

## How It Fits on 1993 Hardware

- **Single-pass StyleConvNeXt generator (`64×64`)**: Starts from a learned `4×4×96` feature grid and upsamples through five stages (`4 → 8 → 16 → 32 → 64`, channels `96 → 64 → 48 → 32 → 16`) modulated by a 3-layer style mapping network conditioned on a 16-bit LCG seed and coat embedding. Total weights + lookup tables take `258 KB` (`PCFX` v1), packed into four 64 KB linear SuperFX ROM banks (`$42..$45`).
- **64 KB single-bank SRAM via overlap strip-tiling**: Stages `4×4`, `8×8`, and `16×16` run once into an `8 KB` resident `16×16×32` buffer. The `32×32` and `64×64` stages then stream in **8 horizontal strips of 8 output rows**, carrying the exact `±1`-row depthwise and bilinear halos needed to match full-frame execution bit-for-bit without exceeding `64 KB` of cart RAM (`RAMBR=0`).
- **1-cycle `UMULT` & 512-byte I-cache kernels**: Activations and weights are stored as biased unsigned bytes (`x + 128`) so the SuperFX's 1-cycle `UMULT` instruction accumulates four output channels per input byte read, with signed requantization handled by hardware `FMULT` + `ADC #0`. Every hot GSU-2 routine fits inside its own `<= 512`-byte instruction cache block.
- **256-color Mode 3 streaming**: Each finished `8×64` RGB strip passes through `4×4` Bayer ordered dithering into a `32 KB` `BGR555 → palette` lookup table in ROM Bank `$41` (252 k-means Persian fur colors + 4 reserved HUD colors), plots 2×2 via hardware `PLOT` into a centered `128×128` framebuffer, and DMAs cleanly to VRAM during a single VBlank.

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble snes_persian_cat.sfc from ml/out/persian_snes.bin
uv run snes-persian-gen/rom/build.py

# Verify ROM header, I-cache budgets, joypad controls, and bit-exact bsnes parity
uv run --with numpy --with pillow snes-persian-gen/rom/verify_rom.py
```

Open `rom/out/snes_persian_cat.sfc` in any accurate SNES emulator that supports SuperFX GSU-2 (`bsnes`, `Mesen`, `Ares`, `Snes9x`) or on a flash cart with SuperFX support (such as FXPAK PRO / SD2SNES).

## Directory Layout

- `ml/` — PyTorch training, quantization-aware training, `PCFX` v1 exporter (`export_pcfx.py`), pure-integer reference engine (`ref_infer.py`), and binary format spec (`SPEC.md`).
- `rom/src/main.asm` — Ricoh 5A22 (65C816) PPU Mode 3 setup, CGRAM palette upload, WRAM NMI trampoline, strip-by-strip VRAM DMA, and 4bpp BG2 HUD.
- `rom/src/gsu_catgan.asm` — SuperFX GSU-2 assembly implementation of the complete generator across 16 I-cache-aligned blocks.
- `rom/build.py` — Bank-aligns `PCFX` v1 weights into linear SuperFX banks, invokes `asar`, audits I-cache block sizes, and patches the SNES checksum.
- `rom/verify_rom.py` — Boots the ROM in `bsnes` and `snes9x`, tests joypad controls, and checks pixel-for-pixel agreement with `ml/ref_infer.py`.

---

*Independent research & hobby project. Not affiliated with or endorsed by Nintendo. Super Nintendo Entertainment System (SNES) and Super FX are trademarks of Nintendo.*
