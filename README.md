# Anachronistic Computing Lab

Modern 2020s ML and neural rendering algorithms engineered to run natively on iconic 1990s retro hardware — with **zero floating-point cheats**, strict memory/ROM/cache budgets, real bootable `.sfc` / `.vms` binaries, and **bit-exact emulator verification**.

| **1993 SNES + SuperFX (GSU-2): 3D Gaussian Splatting** | **1998 Dreamcast VMU: 512-Byte State-Space LM (`r/VMU`)** |
| :---: | :---: |
| ![SNES SuperFX 3D Gaussian Splatting Showcase](snes-superfx-3dgs/rom/out/gifs/snes_3dgs_showcase.gif) | ![Dreamcast VMU 512-Byte SSM Live Demo](vmu-ssm-512b/rom/out/gifs/rvmu_demo.gif) |
| **4 switchable 2020s relics + icons (`VISION PRO`, `ICED BOBA`, `MARIO`, `LINK`) rendered live @ 6.8–8.0 FPS (`13–15 FPS` `X` Point Cloud) on real `bsnes` (`0.000000` MAE!)** | **2024 3-layer MinGRU + BitNet b1.58 + INT4 SSM hallucinating live 2020s Reddit titles (`r/ASKRED`, `r/AITA`, `r/ELI5`, `r/DADJOK`) inside `469 / 512 B` of VMU WRAM!** |

---

## Projects

### 1. [`snes-superfx-3dgs/`](snes-superfx-3dgs/README.md) — `SUPER FX² // 2026 RELICS` (2023 3D Gaussian Splatting on a 1993 SNES)
Real differentiable 3D Gaussian Splatting trained in PyTorch (Apple Silicon MPS) with Smooth-STE Bayer-Dither-Aware QAT and running natively in hand-written **65C816 + SuperFX GSU-2 assembly** (`21.47 MHz`, hardware `FMULT`/`MULT`/`HIB`/`PLOT`, strictly `<=512 B` I-cache across all 3 blocks: `207 B / 328 B / 454 B`, `256 KB` LoROM, `64 KB` SRAM, Mode 3 256-color BG1 + 4bpp 1993 CES HUD BG2).

| `01: VISION PRO` (`1,016` splats) | `02: ICED BOBA` (`764` splats) | `03: MARIO` (`1,532` splats) | `04: LINK` (`1,496` splats) |
| :---: | :---: | :---: | :---: |
| ![Vision Pro 360 SNES](snes-superfx-3dgs/rom/out/gifs/vision_pro.gif) | ![Iced Boba 360 SNES](snes-superfx-3dgs/rom/out/gifs/iced_boba.gif) | ![Mario 360 SNES](snes-superfx-3dgs/rom/out/gifs/mario.gif) | ![Link 360 SNES](snes-superfx-3dgs/rom/out/gifs/link.gif) |

- **Bit-exact dual-emulator verification (`bsnes` + `snes9x`)**: **`0.000000` MAE (`20,480 / 20,480` exact RGB888)** across all 4 specimens (`snes_3dgs.sfc` unified cartridge + 4 standalone `.sfc` builds).
- **Interactive hardware controls**: Auto-turntable spin, D-pad 3D orbit, `L/R` zoom, **`X` live Splat-Center Point Cloud (`13–15 FPS`) toggle**, `SELECT` switch specimens.
- Explore: [`snes-superfx-3dgs/README.md`](snes-superfx-3dgs/README.md) · [`ml/`](snes-superfx-3dgs/ml/README.md) · [`rom/`](snes-superfx-3dgs/rom/README.md)

---

### 2. [`vmu-ssm-512b/`](vmu-ssm-512b/README.md) — `r/VMU` (2024 State-Space Language Model in 512 Bytes of 1998 Dreamcast VMU RAM)
A real **2024 3-layer MinGRU + Dual-Tile ReLU FFN** (`VSSM v3.4`, `147,968` params: 1.58-bit ternary layers + INT4 LUT embeddings + INT4 sign-magnitude `lm_head`, `V=448` whole-word BPE) trained on `137,444` real human Reddit titles from HuggingFace and running natively in hand-written **Sanyo LC8670 ("Potato") 8-bit machine code** (`waterbear v0.12.0`).

<p align="center">
  <img src="vmu-ssm-512b/rom/out/gifs/rvmu_4subs.gif" alt="r/VMU 2x2 Synchronized Animated Dreamcast VMU Subreddit Grid" />
</p>

- **Strict hardware compliance**: **`469 / 512 B` WRAM** (`192 B` persistent 3-layer hidden state across Bank 1 & Bank 0 `$C0..$FF`, `0 B` `VTRBF`, `10 B` stack), **`59,392 B` (116 VMU blocks <= 64 KB single-bank `LDC`)**, valid VMS game header + 32×32 Snoo/Upvote icon + CRC-16 (`0x6F7B`), live Timer-1 piezo buzzer clicks & Upvote chirp.
- **Bit-exact & hillclimbed (`EXPERIMENTS.md`)**: **10/10 golden cases (143/143 SSM steps)** 100% bit-exact vs `ref_infer.py`; **`1.9126` exact integer BPC** (`-0.2078 BPC` vs v2 baseline, only `+0.0032 BPC` quantization gap vs PyTorch QAT, **`94.8% / 95.2%`** known English words!).
- **Interactive hardware controls**: `A` new post, `B` switch subreddit (`r/ASKRED`, `r/AITA`, `r/ELI5`, `r/DADJOK`, `r/ALL`), `Up` Upvote (`^` flash + 2-tone piezo chirp!), `Down` temperature, `Left/Right` seed, `MODE` Snoo boot splash.
- Explore: [`vmu-ssm-512b/README.md`](vmu-ssm-512b/README.md) · [`EXPERIMENTS.md`](vmu-ssm-512b/EXPERIMENTS.md) · [`ml/`](vmu-ssm-512b/ml/README.md) · [`rom/`](vmu-ssm-512b/rom/README.md)
