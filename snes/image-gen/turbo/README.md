# SUPER FX2 // TURBO CAT GAN (`snes-persian-fast`)

A bootable **256 KB 1993 Super Nintendo (SNES) + SuperFX (GSU-2 @ 21.47 MHz)** cartridge that synthesizes **64×64 Mode 3 Persian cats on-chip in ~5.2 seconds** — over **3× faster** than our HQ GAN (`snes-persian-gen`) in half the ROM size — with an **instant `16×16` coarse preview at ~1.28s** that smoothly sharpens top-to-bottom across 16 horizontal slices.

![Real bsnes 16x16 preview to 64x64 sharpening](rom/out/persian_fast_bsnes.gif)

![Real bsnes 4-coat showcase](rom/out/persian_fast_showcase_bsnes.png)

## How It Works

The model (`PCFT` v1, `108,696 B` total binary) runs pure-integer `uint8`/`int8` inference directly on the 1993 GSU-2 RISC coprocessor using 1-cycle `UMULT`, `FMULT; ROL`, and 64 KB single-bank Cart SRAM (`RAMBR = $00`):

1. **Instant `16×16` Coarse Preview (`V_CMD = 0`, ~0.82M MACs, `1.28s` on `bsnes`)**:
   - Deterministic 16-bit LCG PRNG (`GAUSS_LUT`) → 3-layer Mapping MLP (`32 → 64 → 64 → 64`) + coat embedding + truncation (`trunc_psi = 0.88`) → precomputes fused per-block `(gain_q12, shift_q5)` style parameters (`1,024 B`).
   - Runs lightweight Depthwise-Separable AdaResBlocks (`4×4` C=64 ×2 → `8×8` C=32 ×2 → `16×16` C=32 ×1) and immediately runs the `to_rgb_16` (`32 → 4`) preview head, dithering with 4×4 Bayer → 32 KB `RGB555_LUT` → hardware `8×8`-block `PLOT` straight to Mode 3 VRAM (`PRV16`).
2. **16-Slice `2×2` Pixel-Shuffle Refinement (`V_CMD = 1`, ~3.05M MACs, `1.28s → 5.24s`)**:
   - Performs high-resolution refinement at `32×32` (`StyleConvNeXtBlock(32, mid=32)`) and projects `32 → 12` channels (`[TL_RGB, TR_RGB, BL_RGB, BR_RGB]`) via exact `2×2` Pixel-Shuffle straight into `64×64` Mode 3 pixels — avoiding all `64×64` convolutions and eliminating duplicate `1×1` halo work across slices.
   - Streams 16 horizontal slices (`2` rows of `32×32` = `4` rows of `64×64` = 1 VRAM tile row = `1,024 B` DMA in 1 VBlank), visibly sharpening the blocky `16×16` preview into crisp eyes, fur, and ears in real time.

## Cartridge & Verified Hardware Metrics

| Metric | Value |
| --- | --- |
| **ROM Image** | `rom/out/snes_persian_fast.sfc` (`262,144 B` = **256 KB LoROM**) |
| **Header / Hardware** | `SUPERFX TURBO CATS`, `type=0x15` (GSU-2 + 64 KB SRAM), `CLSR=$01` (21.47 MHz), `CFGR=$A0` |
| **GSU-2 I-Cache Compliance** | 16/16 blocks strictly `<= 512 B` (max `398 / 512 B`) |
| **Real `bsnes` `16×16` Preview** | **Frame 77 (`1.28s`)**, progressive `8×8` coarse cat portrait |
| **Real `bsnes` Final `64×64`** | **Frame 315 (`5.24s`)**, full `64×64` Mode 3 portrait across all 6 coats |
| **Emulator Verification** | Verified on both `bsnes` and `snes9x` against `ml/ref_fast.py` |
| **QAT vs. INT8 Fidelity** | `33.77 dB` (`16×16` preview), `32.98 dB` / `SSIM 0.9913` (`64×64` raw), `30.46 dB` (`64×64` Mode 3) |

## Controls

- **`A`**: Generate next Persian cat (`seed + 1`)
- **`L` / `R` / `SELECT`**: Cycle all 6 coats (`ANY`, `WHITE`, `GINGER`, `SILVER`, `BLACK`, `CALICO`)
- **`Left` / `Right`**: Step seed `-1` / `+1` (`Up` / `Down`: `±16`)
- **`START`**: Toggle `AUTO` gallery mode

## Interactive Browser Demo

Open `index.html` over any local static server (e.g. `uv run python -m http.server` from the repository root, then visit `/snes-persian-fast/`) to run the pure-integer JavaScript Turbo GAN directly on `ml/out/persian_fast_snes.bin` and `rom/out/hud_font.bin`:

- **Live Mode 3 Turbo Deck & Gamepad**: Watch the coarse `16×16` preview snap in first (`1.28s` hardware time) and sharpen across 16 horizontal slices into crisp `64×64` Mode 3 (`5.24s` hardware time) in **Live Sweep**, **Instant**, or **Hardware 1× (5.2s)** pace across all 6 coats.
- **Progressive Reveal Inspector**: Drag the split curtain or scrub slices `0..16` to compare the `16×16` preview directly against the sharpened `64×64` portrait, or pick curated seeds from the quick gallery.
- **Visual Pipeline & Assembly Walkthrough**: Explore the interactive Depthwise-Separable Conv MAC calculator (`3.1×` speedup), live 16-slice 64 KB SRAM breakdown, side-by-side comparison of all 3 SNES cat engines, and a verbatim `rom/src/gsu_fastgan.asm` assembly walkthrough.

## Build & Verify

```bash
# Build 256 KB SuperFX LoROM from trained weights
uv run snes-persian-fast/rom/build.py

# Run hardware header/I-cache audit + bsnes & snes9x verification across all 6 coats
uv run --with numpy --with pillow snes-persian-fast/rom/verify_rom.py \
  --gif-out snes-persian-fast/rom/out/persian_fast_bsnes.gif \
  --showcase-out snes-persian-fast/rom/out/persian_fast_showcase_bsnes.png
```

---

*Disclaimer: Super Nintendo Entertainment System (SNES) and SuperFX are trademarks of Nintendo Co., Ltd. This project is an independent, non-commercial technical demonstration and is not affiliated with or endorsed by Nintendo.*
