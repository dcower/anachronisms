# Super FX2 Persian Cat Diffuser

A bootable **1993 Super Nintendo + SuperFX (GSU-2)** cartridge ROM (512 KB ROM, 64 KB cart SRAM) running **real multi-step 64×64 pixel diffusion (Rectified Flow)** natively on the 21.47 MHz SuperFX coprocessor.

Press **A** and the SNES fills the Mode 3 CRT viewport with pure random RGB static sampled on-chip from the 16-bit seed (`STEP 0`), then runs a pure-integer U-Net denoiser step-by-step directly in cart SRAM — sweeping each freshly denoised horizontal strip straight to VRAM as a live top-to-bottom scan-wave until a 256-color Persian cat emerges from the static.

![Step-by-step 64x64 pixel diffusion from pure TV static to a Persian cat on SNES Mode 3 in bsnes](rom/out/persian_diff_trajectory_bsnes.png)

![Four Persian cat coats denoised natively on SNES SuperFX GSU-2 in bsnes](rom/out/persian_diff_showcase_bsnes.png)

![Live strip-by-strip multi-step denoising scan-wave on SNES Mode 3](rom/out/persian_diff_bsnes.gif)

## Controls

| Button | Action |
| --- | --- |
| **A** | Start a new seed (`seed + 1`) from pure RGB static and denoise live |
| **L / R** or **SELECT** | Cycle coat class (`ANY`, `WHITE/CREAM`, `GINGER/GOLD`, `SILVER/GRAY`, `BLACK/SMOKE`, `CALICO/TABBY`) |
| **Left / Right** | Step seed `-1` / `+1` |
| **Up / Down** | Step seed `+16` / `-16` |
| **X** | Toggle **6-STEP HQ** (~33.4 s) vs **4-STEP FAST** (~22.3 s) |
| **START** | Toggle auto-gallery mode (automatically cycles seeds and coats) |

Joypad presses are latched at 60 Hz inside the WRAM NMI handler even while the SuperFX owns the cartridge bus (`RON=1`), so switching coat, seed, or step mode mid-denoise restarts cleanly without waiting for the current run to finish.

## GAN vs. Diffusion on 1993 SNES Hardware

Both projects target the exact same **512 KB LoROM + 64 KB SRAM SuperFX GSU-2** cartridge and **64×64 256-color Mode 3** display so you can compare single-pass GAN synthesis against iterative pixel diffusion side-by-side:

| Dimension | Single-Pass GAN (`snes-persian-gen/`) | Multi-Step Diffusion (`snes-persian-diffusion/`) |
| --- | --- | --- |
| **Generative model** | Single-pass StyleConvNeXt-R3GAN (`4 → 8 → 16 → 32 → 64`) | Iterative Rectified Flow U-Net (`32 → 16 → 8 → 4 → 8 → 16 → 32` over `2×2` patches) |
| **Starting state** | Learned `4×4×96` constant grid modulated by a 32-dim latent | Full `64×64×3` random RGB Gaussian static (`x_0`) in Cart SRAM |
| **On-screen reveal** | Top-to-bottom paint-in in a single pass | Instant TV static, then 4 or 6 full-image denoising waves sweeping top-to-bottom |
| **Wall-clock time (`bsnes`)** | ~16.3 s per cat | ~5.6 s per denoising step (~22.3 s in 4-step Fast, ~33.4 s in 6-step HQ) |
| **Cartridge footprint** | 512 KB ROM (258 KB weights + LUTs), 64 KB SRAM | 512 KB ROM (188 KB weights, LUTs & pre-baked Ada tables), 64 KB SRAM |
| **Core SRAM challenge** | Streaming high-res `32×32` & `64×64` feature maps without overflowing 64 KB | Holding persistent `12 KB` pixel state + U-Net skips + `16 KB` framebuffer in 64 KB |

## How It Fits on 1993 Hardware

- **2×2 space-to-depth patchified U-Net**: The `64×64×3` diffusion canvas is stored natively as a `32×32×12` HWC tensor (`12 KB` at `$70:D000..$FFFF`), keeping all convolutions at `32×32 → 16×16 → 8×8 → 4×4 → 8×8 → 16×16 → 32×32` while preserving full `64×64` pixel resolution with zero patchify copy buffers.
- **64 KB single-bank SRAM with live 8-strip scan-wave**: Because the SNES PPU renders from VRAM, the `16 KB` Mode 3 framebuffer in cart SRAM (`$70:0400..$43FF`) doubles as scratch memory during the encoder and bottleneck, then plots each freshly denoised `8×64` strip (`2 KB` DMA per VBlank) top-to-bottom during the `32×32` decoder pass while updating the pixel state in-place.
- **1-cycle `UMULT`, pre-baked conditioning, and 512-byte I-cache**: All 10 depthwise-separable AdaRes blocks run in biased 8-bit integer math (`UMULT` 4-channel unrolled pointwise loops + hardware `FMULT` requantization and Rectified Flow interpolation). Timestep and coat scale/shift tables for all 8 shared schedule slots × 6 coats are pre-baked in linear SuperFX ROM banks (`$42..$44`), eliminating runtime conditioning MLP overhead while supporting both 6-step and 4-step schedules.
- **16-color WRAM HDMA HUD + untouched 256-color viewport**: Four WRAM HDMA channels swap CGRAM entries `4..15` on the header and footer panels for beveled chrome, 4bpp Persian emblems, step progress bars, and colored SNES button icons, while restoring all 256 Mode 3 cat palette entries across the centered `128×128` CRT viewport.

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble snes_persian_diff.sfc from ml/out/persian_diff_snes.bin
uv run snes-persian-diffusion/rom/build.py

# Verify ROM header, I-cache budgets, joypad controls, and emulator output
uv run --with numpy --with pillow snes-persian-diffusion/rom/verify_rom.py
```

Open `rom/out/snes_persian_diff.sfc` in any accurate SNES emulator with SuperFX GSU-2 support (`bsnes`, `Mesen`, `Ares`, `Snes9x`) or on real SNES hardware with a SuperFX-capable flash cart (such as FXPAK PRO).

## Interactive Browser Demo

Open `index.html` over any local static server (e.g. `uv run python -m http.server` from the repository root, then visit `/snes-persian-diffusion/`) to run the pure-integer JavaScript diffusion engine directly on `ml/out/persian_diff_snes.bin` and `rom/out/hud_font.bin`:

- **Live Mode 3 Deck & Gamepad**: Watch pure RGB static sweep into a Persian cat strip-by-strip in **Live Sweep**, **Instant**, or **Hardware 1×** pace, toggle **6-Step HQ** vs **4-Step FAST** (`X`), and switch coats (`L`/`R`/`SELECT`).
- **Trajectory Scrubber & Velocity Field**: Scrub freely between `Step 0 (Noise)` and the final cat, or toggle **Velocity `v(xₜ, t)`** and **Clean `x̂₁`** overlays to inspect what the U-Net predicts at every step.
- **Visual Pipeline & Assembly Walkthrough**: Explore Rectified Flow + 1-round reflow trajectories, the 8-strip 64 KB SRAM sliding-window map, GAN vs. Diffusion comparisons, and an interactive walkthrough of `rom/src/gsu_diff.asm`.

## Directory Layout

- `ml/` — PyTorch Rectified Flow + Reflow training, quantization-aware training, binary exporter (`export_pfdf.py`), pure-integer reference engine (`ref_diff.py`), and binary format spec (`SPEC.md`).
- `rom/src/main.asm` — Ricoh 5A22 (65C816) PPU Mode 3 setup, WRAM HDMA palette split, 60 Hz WRAM NMI joypad handler, multi-step schedule driver, and strip-by-strip VRAM DMA.
- `rom/src/gsu_diff.asm` — SuperFX GSU-2 assembly implementation of the complete patchified U-Net, on-chip noise initializer, integer Rectified Flow step update, and Bayer + hardware `PLOT` streamer across 17 I-cache-aligned blocks.
- `rom/build.py` — Bank-aligns weights and Ada tables into linear SuperFX banks, invokes `asar`, checks I-cache budgets, and patches the SNES checksum.
- `rom/verify_rom.py` — Boots the ROM in `bsnes` and `snes9x`, checks joypad controls and every denoising step against `ml/ref_diff.py`, and captures showcase PNGs and animated GIFs.

---

*Independent research & hobby project. Not affiliated with or endorsed by Nintendo. Super Nintendo Entertainment System (SNES) and Super FX are trademarks of Nintendo.*
