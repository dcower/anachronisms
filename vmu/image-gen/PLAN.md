# Plan: Dreamcast VMU 512-Byte Persian Cat Generator (`vmu-persian-cats`)

> Status: **Planned only — not yet executed.**

## Goal
Build a bootable 1998 Sega Dreamcast VMU `.vms` binary (`<= 64 KB` single-bank `LDC`, `<= 512 B` total WRAM) that generates brand-new, recognizable **48×32 1-bit Atkinson-dithered Persian cat portraits** natively on the Sanyo LC8670 ("Potato") 8-bit CPU, with coat/mood conditioning and piezo audio clicks.

---

## Core Architecture: 24-Token VQ-Tile Autoregressive MinGRU (Reusing VSSM v3 Silicon Layout)

A standard CNN/GAN cannot run in 512 bytes of WRAM because even an `8×8×16` activation map takes `1,024 B`. Instead, we exploit the exact geometry of the VMU LCD:

* **Screen geometry:** `48 × 32` 1-bit LCD = exactly a **`6 × 4` grid of `8 × 8` 1-bit tiles** = **24 discrete visual tokens** (`24 bytes` of RAM!).
* **Visual codebook (`K = 256` tiles, `2,048 B` Flash):**
  * Each tile is an `8 × 8` 1-bit pattern (`8 bytes/tile`), learned via K-medoids / binary VQ over eye-nose-aligned Persian cat faces converted to high-contrast `48×32` **Atkinson-dithered** 1-bit portraits (preserving dark eyes, button nose, fluffy cheeks, and ear silhouettes cleanly on olive LCD).
  * Drawing token `k` at tile position `p ∈ [0..23]` is a straight 8-byte copy from Flash (`CODEBOOK_BASE + k*8`) directly into the 192-byte LCD XRAM (`XRAM` banks 0 & 1) — zero runtime dithering!
* **Neural Generator (`VSSM-Vis v1`, ~50–54 KB Flash, 469 / 512 B WRAM):**
  * **3-layer 1.58-bit MinGRU + zero-extra-WRAM tiled FFN** (`L = 3, D = 64, D_ff = 48 × 2 = 96, V = 264`):
    * Tokens `0..255` = 256 visual `8×8` tile IDs.
    * Tokens `256..263` = conditioning start tokens (`<ANY>`, `<WHITE>`, `<CREAM>`, `<SILVER>`, `<ORANGE>`, `<DARK>`, `<CALICO>`, `<GRUMPY>`).
  * **Spatial position awareness (zero extra RAM!):** Because tile position `p ∈ [0..23]` is strictly deterministic in raster order, add a tiny learned **INT4 positional embedding** (`24 × 32 B = 768 B` Flash) to the token embedding at step `p`, so the MinGRU always knows whether it is drawing top-left ear (`p=1`), left eye (`p=8`), nose (`p=14`), or fluffy chin (`p=20`)!
  * **Precision:** INT4 `EMB_LUT` embeddings (`8.5 KB`), 1.58-bit ternary recurrent & FFN weights (`~19.7 KB`), INT4 sign-magnitude `lm_head` (`~8.7 KB`), `2 KB` tile codebook + `768 B` pos emb = **~40 KB total weights** (plenty of headroom inside `59.4 KB` single-bank `LDC` — enough to widen to `n_ffn = 3` (`D_ff = 144`) or `K = 384` tiles!).

---

## Hardware & WRAM Budget (`<= 512 B` Strict)

| Region | Address | Bytes | Purpose |
|---|---|---:|---|
| **Bank 1** | `$00..$0F` | 16 B | Hot loop registers & indirect pointers |
| **Bank 1** | `$10..$4F` | 64 B | Layer 0 MinGRU hidden state `h[0]` |
| **Bank 1** | `$50..$8F` | 64 B | Layer 1 MinGRU hidden state `h[1]` |
| **Bank 1** | `$90..$CF` | 64 B | Current activation vector `x` |
| **Bank 1** | `$D0..$FF` | 48 B | Tiled FFN scratch `tmp` (reused `n_ffn` times) |
| **Bank 0** | `$00..$7F` | ~112 B | Seed PRNG, coat mode, temp, tile cursor `p`, Top-12 `(tok, logit)` |
| **Bank 0** | `$80..$9F` | 32 B | Hardware stack (peak ~10 B) |
| **Bank 0** | `$C0..$FF` | 64 B | Layer 2 MinGRU hidden state `h[2]` (`192 B` total SSM state) |
| **XRAM** | Banks 0–1 | 192 B | Live `48×32` 1-bit LCD framebuffer (updated immediately after each tile!) |

---

## Staged Execution Plan (When Approved)

### Phase 1 — Aligned 1-Bit Persian Cat Dataset & VQ Codebook (`vmu-persian-cats/ml/`)
1. Reuse the eye-nose-aligned Persian cat dataset from `PERSIAN386` (`/Users/dcower/diffusion/data_v2/persian_aligned_128.npy` + `cats_aligned_128.npy` for pretraining + coat labels).
2. Build `prep_vmu_cats.py`: crop/scale to `48×32` (center-padded or `32×32` centered + fluffy background framing), apply CLAHE contrast boost + **Atkinson dithering** (and compare vs Floyd-Steinberg & Bayer 4×4 on 1-bit facial legibility), augment with subtle shifts/flips/brightness jitter.
3. Learn `K = 256` (and ablate `K = 128` vs `K = 256` vs `K = 384`) `8×8` binary tile codebooks via weighted Hamming K-medoids (upweighting eye/nose center tiles so faces stay crisp!). Visually verify reconstructed 1-bit cats before training the generator.

### Phase 2 — Train & Distill the 512B Visual MinGRU (`ml/`)
1. Pretrain on all aligned cats (`cats_aligned_128`) → fine-tune on Persian cats (`persian_aligned_128`) with coat conditioning + 24-position spatial embeddings.
2. Run a short logged hillclimb (`EXPERIMENTS.md`):
   - Exp 0: Baseline 2-layer 1.58b MinGRU (`K=256`).
   - Exp 1: 3-layer + INT4 `lm_head` + `n_ffn=3` (`D_ff=144`) + spatial pos emb.
   - Exp 2: Small FP32 Transformer teacher KD → CE polish (the exact winning recipe from `vmu-smol-language-model`!).
   - Optional Exp 3: Compare raster autoregressive vs **6-step Masked Discrete Diffusion (MaskGIT)** directly over the 24 tiles.
3. Evaluate with held-out tile NLL/BPC, diversity/novelty vs nearest training cat (Hamming distance), and a visual 4×4 contact sheet of generated 1-bit VMU cats.
4. Export `out/vmu_cats.bin` + bit-exact `ref_infer.py` + `golden_tests.json`.

### Phase 3 — LC8670 `.vms` ROM & Interactive UX (`vmu-persian-cats/rom/`)
1. Adapt our verified `waterbear` LC8670 `VSSM v3` kernel:
   - Replace the 4×6 ASCII text renderer with an ultra-compact **8×8 XRAM tile blitter** (`CODEBOOK_BASE + tok*8` → XRAM tile `(p%6, p/6)`).
   - Add the 24-entry INT4 positional embedding addition before Layer 0.
   - **UX**: Cute 1-bit Persian cat face boot splash (`CAT512 / A:NEW B:COAT`); pressing `A` clears LCD and reveals a new cat tile-by-tile (`24` steps ≈ **~3–4s docked** / ~35s standalone) with soft piezo clicks; `B` cycles coat style (`ALL / WHITE / CREAM / DARK / CALICO`); `Down` cycles temperature; `Left/Right` steps seeds; `Up` toggles brief coat/seed overlay.
2. Verify 100% bit-exactness on `lc8670_emu` across 10 golden seeds, strictly `<= 512 B` WRAM, valid VMS CRC-16, and capture real emulator GIFs (`vmu_cats_demo.gif`).

### Phase 4 — Interactive `github.io` Webpage
* Reuse the clean Pearl/Smoke Dreamcast VMU shell, live 512-byte WRAM X-ray, tappable `COAT / TEMP / SEED` chips, Web Audio piezo buzzer, and `600 kHz / 6 MHz / Turbo` clock selector—booting the real compiled `.vms` binary in-browser.
