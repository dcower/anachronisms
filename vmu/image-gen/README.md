# `CAT512` — Generating Persian Cats in 512 Bytes of Dreamcast VMU RAM

A bootable 1998 Sega Dreamcast VMU program (`rom/out/vmu_cats.vms`, 51,712 bytes / 101 VMU blocks) that generates brand-new 48×32 1-bit Persian cat portraits tile by tile on the Sanyo LC8670 8-bit CPU—with a full interactive browser emulator, live 512-byte RAM X-Ray, and assembly walkthrough in [`index.html`](index.html).

Instead of a CNN or diffusion U-Net (where even a single 8×8×16 feature map overflows the VMU's RAM twice over), the screen is treated as a 6×4 grid of 8×8 visual tiles. A 3-layer 1.58-bit MinGRU with tiled ReLU FFNs and learned 24-position spatial embeddings predicts the 24 tiles in raster order inside 466 of 512 bytes of RAM, copying each 8-byte tile straight from a Flash codebook into the LCD framebuffer with piezo clicks.

| | |
| :---: | :---: |
| ![Boot splash and four Persian cats](rom/out/gifs/vmu_cats_demo.gif) | ![Four Persian cats generating side by side](rom/out/gifs/vmu_cats_grid.gif) |
| Boot splash, live tile-by-tile reveal across four coats, and `Up` overlay toggle | Four coats generating side by side |

*(GIFs are paced at ~160 ms/tile so the reveal is easy to watch; real hardware runs ~2.38M cycles/tile — ~57 seconds per cat at 6 MHz docked in a Dreamcast controller, or ~9.5 minutes at 600 kHz standalone.)*

## Interactive Browser Demo

Open [`index.html`](index.html) over any local static server (for example `uv run python -m http.server 8000` from the repository root, then visit `http://localhost:8000/vmu-persian-cats/`):

- **Real Sanyo LC8670 Emulator**: Boots and executes `rom/out/vmu_cats.vms` directly in the browser with clickable Pearl/Smoke VMU buttons, keyboard shortcuts, reflective 48×32 olive LCD, animated `GAME`/`FLSH` hardware icons, and Web Audio piezo clicks.
- **Live 512-Byte RAM X-Ray**: Watch Bank 0 and Bank 1 light up byte-by-byte as the 3-layer MinGRU computes each tile, alongside the live Top-12 candidate 8×8 tiles competing in Bank 0.
- **Visual Pipeline & Ordered Bayer Seam Lab**: Step through the 24-tile portrait pipeline and compare ordered 4×4 Bayer dithering against Atkinson error diffusion to see why Bayer phase-locks cleanly to 8×8 tile boundaries with zero seams.
- **Inside the Assembly**: Interactive walkthrough of real LC8670 assembly routines from [`rom/vmu_cats.asm`](rom/vmu_cats.asm) — 4-trit zero-skip packing, 192-byte MinGRU state updates across Bank 0/1, 24-position spatial embeddings, and direct XRAM tile blitting.

## Screenshots

| Boot splash | White (`WHT 4C3C CLM`) | Ginger (`GNG 1998 CLM`) |
| :---: | :---: | :---: |
| ![Boot splash](rom/out/screenshots/vmu_cats_splash.png) | ![White Persian cat](rom/out/screenshots/cat_white.png) | ![Ginger Persian cat](rom/out/screenshots/cat_ginger.png) |
| `CAT512 / VMU AI` | White/cream coat | Ginger/golden coat |

| Black (`BLK 1998 BAL`) | Calico (`CAL 0100 CLM`) | `Up` Overlay (`WHT 4C3C CLM`) |
| :---: | :---: | :---: |
| ![Black Persian cat](rom/out/screenshots/cat_black.png) | ![Calico Persian cat](rom/out/screenshots/cat_calico.png) | ![HUD overlay toggled on](rom/out/screenshots/cat_white_hud.png) |
| Black/smoke coat | Calico/bicolor coat | Press `Up` again to restore the full portrait |

## Controls

| Button | Keyboard | Action |
| :--- | :--- | :--- |
| `A` | `A` / `Z` | Generate a new Persian cat (advances seed after the first cat) |
| `B` | `B` / `X` | Cycle coat style (`ANY` → `WHT` → `GNG` → `SLV` → `BLK` → `CAL`) and generate |
| `Down` | `↓` | Cycle sampling temperature (`BAL` → `CLM` → `WLD` → `GRD`) and generate |
| `Left` / `Right` | `←` / `→` | Step the 16-bit seed backward / forward and generate |
| `Up` | `↑` | Toggle the top-row `COAT SEED TEMP` overlay on or off without disturbing the cat |
| `MODE` | `M` | Return to the boot splash |

## How It Fits in 512 Bytes

1. **Ordered Bayer visual codebook (256 tiles, 2 KB Flash):** Eye-nose-aligned Persian cat portraits are framed into 48×32 and converted to 1-bit using an ordered 4×4 Bayer dither that phase-locks cleanly to 8×8 tile boundaries (94.6% pixel accuracy with zero visible tile seams). Drawing a tile is a direct 8-byte copy from Flash into VMU XRAM.
2. **Spatial awareness at zero extra RAM:** At each tile position `p = 0..23`, a learned 4-bit spatial embedding (`24 × 32 B` in Flash) is added to the token embedding before Layer 0 so the recurrent state always knows whether it is drawing an ear, eye, button nose, or cheek fluff.
3. **Constant 192-byte recurrent state:** Three MinGRU layers (`D = 64`) keep their entire recurrent state in 192 bytes across Bank 1 (`h[0]`, `h[1]`) and Bank 0 (`h[2]`), while three sequential 48-wide ReLU FFN tiles reuse a single 48-byte scratch buffer.
4. **Distilled integer weights (45,224 B Flash):** Pretrained on 30,944 aligned cat faces, fine-tuned on Persian cats with coat conditioning, and distilled from a 3.3M FP32 Transformer teacher. The quantized model reaches **3.58 bits/tile** on held-out Persian cats (within 0.09 bits/tile of the FP32 teacher), with unique cats across seeds and clear dark-pixel density separation from bright white coats (22% dark) to black smoke coats (52% dark).

| Hardware Resource | 1998 VMU Limit | Used by `vmu_cats.vms` |
| :--- | ---: | ---: |
| WRAM Bank 0 | 256 B | 218 B (pointers, Top-12 table, LFSR, UI/blitter, 12 B stack, 6 B top-row cache, 64 B `h[2]`) |
| WRAM Bank 1 | 256 B | 248 B (dot-product regs, 64 B `h[0]`, 64 B `h[1]`, 64 B `x`, 48 B reused FFN `tmp`) |
| **Total WRAM** | **512 B** | **466 B** (46 B spare) |
| XRAM LCD | 192 B | 192 B (48×32 1-bit canvas + `GAME`/`FLSH` hardware icons) |
| Flash ROM | 64 KB single-bank | 51,712 B (101 VMU blocks: 5,227 B LC8670 kernel + 45,224 B weights & codebook) |

Byte-level WRAM layout: [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) · Binary layout: [`ml/SPEC.md`](ml/SPEC.md).

## Layout & Build

- [`index.html`](index.html) & [`web/`](web/) — Browser Sanyo LC8670 emulator (`lc8670.js`), piezo synthesizer (`audio.js`), live 512-byte RAM X-Ray (`wram_xray.js`), Visual Pipeline & Bayer Seam Lab (`explainer.js`), and interactive assembly walkthrough (`code_tour.js`).
- [`ml/`](ml/) — Dataset prep & framing/dither ablations (`prep_dataset.py`), 256-tile codebook (`codebook.py`), MinGRU + Transformer teacher training (`model.py`, `train.py`), integer reference engine (`ref_infer.py`), and exported weights (`out/vmu_cats.bin`).
- [`rom/`](rom/) — Sanyo LC8670 assembly (`vmu_cats.asm`), Dreamcast icon/font/splash generator (`gen_assets.py`), C/Python LC8670 emulator (`lc8670_emu.c`, `vmu_emu.py`), ROM packer (`build_rom.py`), verification suite (`verify_golden.py`), and GIF recorder (`make_gifs.py`).

```bash
# Assemble vmu_cats.vms and verify emulator output and button controls
uv run --with numpy --with pillow vmu-persian-cats/rom/verify_golden.py

# Re-record live LC8670 animated GIFs
uv run --with pillow vmu-persian-cats/rom/make_gifs.py
```

## Disclaimer

Independent research and hobby project. Not affiliated with or endorsed by Sega. Dreamcast and Visual Memory Unit (VMU) are trademarks of Sega Corporation.
