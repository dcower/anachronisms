# `r/VMU` — A 2024 State-Space Language Model in 512 Bytes of 1998 Sega Dreamcast VMU RAM

> **2020s Reddit titles hallucinated live inside a 1998 Dreamcast memory card** — real Sanyo LC8670 8-bit machine code, a 3-layer **MinGRU + BitNet b1.58 (1.58-bit ternary)** SSM with a **192-byte constant-size hidden state**, strictly **448 / 512 bytes of WRAM**, **46 KB Flash ROM**, 48×32 monochrome LCD rendering, D-pad/A/B subreddit & upvote controls, and 1-bit piezo buzzer blips. Zero host-side cheats.

## Real LC8670 Emulator 48×32 VMU LCD Screenshots

Captured directly from the bootable Dreamcast VMU ROM [`rom/out/vmu_ssm.vms`](rom/out/vmu_ssm.vms) (`46,080 B`, 90 VMU blocks, CRC-16 `0x91A9`, `sha256: a35e116af9ce3658`) executing on our cycle-accurate Sanyo LC8670 emulator and verified **100% bit-exact** against [`ml/ref_infer.py`](ml/ref_infer.py):

| Boot Splash (`A:NEW B:SUB`) | `r/ASKRED` (`seed=0x0404, CALM` + `Up` Upvote!) | `r/AITA` (`seed=0x0505, BAL`) |
| :---: | :---: | :---: |
| ![r/VMU Boot Splash](rom/out/screenshots/vmu_splash.png) | ![r/ASKRED live post](rom/out/screenshots/vmu_askred.png) | ![r/AITA live post](rom/out/screenshots/vmu_aita.png) |
| **Snoo + Upvote + `1998 X 2024`** | **`WHAT IS YOUR / FAVORITE / PARTY?`** (`^12 -> ^13`) | **`AITA FOR / WANTING TO / GET A / BIRTHDAY`** |

| `r/ELI5` (`seed=0x1998, BAL`) | `r/DADJOK` (`seed=0x1998, CALM`) |
| :---: | :---: |
| ![r/ELI5 live post](rom/out/screenshots/vmu_eli5.png) | ![r/DADJOK live post](rom/out/screenshots/vmu_dadjok.png) |
| **`WHY DOES A / BROWN CROW / SO MAD?`** | **`WHAT DO YOU / CALL A / PARTY COW / SO MAD?`** |

---

## Live Generation Showcase (24 Real Bit-Exact Outputs Across 4 Subreddits)

Trained on **23,996 deduplicated real human-written Reddit titles** from 4 public HuggingFace datasets (`AskReddit`, `AmItheAsshole`, `explainlikeimfive`, `dadjokes` — zero synthetic templates). Pressing **`B`** on the VMU feeds the subreddit's conditioning token (`4=<ASKRED>`, `5=<AITA>`, `6=<ELI5>`, `7=<DADJOK>`, `0=<ANY>`) directly into Step 0 of the 3-layer MinGRU!

| Subreddit | Seed & Temp | Real LC8670-Generated 48×32 Title (`/` = newline) |
| :--- | :--- | :--- |
| **`r/ASKRED`** | `0x0404` `CALM` | `WHAT IS YOUR / FAVORITE / PARTY?` |
| **`r/ASKRED`** | `0x0404` `BAL` | `WHAT IS YOUR / FAVORITE / NAME?` |
| **`r/ASKRED`** | `0x1998` `BAL` | `HOW DO YOU / TELL YOU DO / THINGS OF / ME?` |
| **`r/ASKRED`** | `0xCAFE` `CALM` | `WHAT DO YOU / DO YOUR / GIRLFRIEND?` |
| **`r/ASKRED`** | `0xCAFE` `BAL` | `WHAT DO YOU / CALL A / DUCK?` |
| **`r/ASKRED`** | `0x2026` `BAL` | `WHAT IS YOUR / BIGGEST / START THING / TO TAKE?` |
| **`r/AITA`** | `0x0505` `BAL` | `AITA FOR / WANTING TO / GET A / BIRTHDAY` |
| **`r/AITA`** | `0x1998` `BAL` | `AITA FOR / KNOW MY / HOUSE OF / MY MOM?` |
| **`r/AITA`** | `0x0404` `CALM` | `AITA FOR / TELLING MY / BROTHER IN / A FAMILY?` |
| **`r/AITA`** | `0x0042` `BAL` | `AITA FOR / TELLING AT / MY MOM AND / PHONE?` |
| **`r/AITA`** | `0x2026` `CALM` | `AITA FOR / TELLING AT / MY DAD'S / PROM?` |
| **`r/AITA`** | `0x0101` `CALM` | `AITA FOR / TELLING MY / GIRLFRIEND?` |
| **`r/ELI5`** | `0x1998` `BAL` | `WHY DOES A / BROWN CROW / SO MAD?` |
| **`r/ELI5`** | `0x0505` `BAL` | `WHY IS / GOOD / DRUNK?` |
| **`r/ELI5`** | `0x0303` `CALM` | `WHY IS A / MUSIC SO / MADE SO / MAN?` |
| **`r/ELI5`** | `0x0808` `BAL` | `WHY IS / SO MAN / COW RUNS / SCARED IN / WATER?` |
| **`r/ELI5`** | `0x2024` `CALM` | `WHY IS / MARRIED / SO MAD?` |
| **`r/ELI5`** | `0x0707` `BAL` | `WHY ARE / GARTS HAVE / NUMBERS.` |
| **`r/DADJOK`** | `0x1998` `CALM` | `WHAT DO YOU / CALL A / PARTY COW / SO MAD?` |
| **`r/DADJOK`** | `0x1337` `CALM` | `WHAT DO YOU / CALL A DAD / OF MY DAD?` |
| **`r/DADJOK`** | `0x0404` `CALM` | `I HAVE A / BROKER / WALKING IN / THE BLINK` |
| **`r/DADJOK`** | `0x0808` `CALM` | `I HAVE A / PROBLEM OR / COOLD JOKES / EVER DAY` |
| **`r/DADJOK`** | `0x0101` `BAL` | `WHAT DO YOU / CALL A GUY / SAY TO A / BROKEN?` |
| **`r/DADJOK`** | `0x0606` `BAL` | `I WALKED / WITH A LONG / DUSTERS AND / STATE TOWED?` |

---

## Hardware & WRAM Architecture (Strictly <= 512 Bytes!)

Why a **2024 State-Space Model (MinGRU)** instead of a Transformer? A Transformer's KV cache grows linearly with sequence length and explodes past 512 bytes in seconds. A **MinGRU** updates a **fixed 192-byte recurrent hidden state** across 3 layers using LC8670's native 7-cycle unsigned hardware `MUL` (`h_t = (((255 - z) * (h ^ 0x80) + z * (ht ^ 0x80) + 128) >> 8) ^ 0x80`) while streaming **2-bit packed BitNet b1.58 ternary weights (`{-1, 0, +1}`)** directly from Flash ROM in 2 cycles via `LDC`!

| Memory Region | Budget | Used (`r/VMU`) | Contents |
| :--- | ---: | ---: | :--- |
| **WRAM Bank 0** (`$00..$FF`) | 256 B | **200 B** | Control/pointers, 24 B Top-12 logits (2-pass `LDC`, 0 B `TOP_W`), 16-bit LFSR, UI/LCD/buzzer, 10 B stack (`$80..$BF`), **64 B Layer-2 hidden state `h[2]` (`$C0..$FF`)** |
| **WRAM Bank 1** (`$00..$FF`) | 256 B | **248 B** | 8 B hot unrolled ternary dot-product regs, **64 B `h[0]`**, **64 B `h[1]`**, **64 B `x`**, **48 B `tmp`** (`D_ff = 48`) |
| **Total WRAM** | **512 B** | **448 B** | **192 B persistent 3-layer SSM state**, `0 B` `VTRBF`, 64 B spare |
| **XRAM LCD** (`$180..$1FB`) | 192 B | **192 B** | 48×32 1-bit monochrome LCD (Banks 0 & 1) + `GAME`/`FLASH` status icons (Bank 2) |
| **Flash ROM** (`$0000..$FFFF`) | <= 64 KB (`LDC`) | **46,080 B** (90 blocks) | 4,754 B Sanyo LC8670 kernel (`waterbear`) + 37,753 B `ssm_weights.bin` at `$2000`, valid VMS header + 32×32 icon + CRC-16 (`0x91A9`) |

Full byte-by-byte documentation: [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) & [`ml/SPEC.md`](ml/SPEC.md).

---

## State-Size & Quantization Ablation (Held-Out Test Split: 1,199 Unseen Reddit Titles)

From [`ml/out/ablation_results.json`](ml/out/ablation_results.json) (18-epoch controlled sweep on Apple Silicon MPS) + full 60-epoch shipped ROM model:

| Model Config | Quantization | Hidden State | Params | ROM Size | PyTorch Test PPL | Exact LC8670 Int PPL | Fits 64 KB `LDC`? |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: |
| `64B_L1_D64` | 1.58-bit Ternary | 64 B | 51,631 | 27,909 B | 16.203 | 16.277 | Yes |
| `96B_L2_D48` | 1.58-bit Ternary | 96 B | 48,255 | 24,147 B | 16.746 | 16.778 | Yes |
| `128B_L2_D64` | 1.58-bit Ternary | 128 B | 70,367 | 32,831 B | 14.948 | 14.971 | Yes |
| `192B_L3_D64` (18 ep) | 1.58-bit Ternary | 192 B | 89,103 | 37,753 B | 14.230 | 14.373 | Yes |
| `192B_FP32` (18 ep) | FP32 | 192 B | 89,103 | 358,742 B | 11.679 | — | No (9.5× too large) |
| `192B_INT8` (18 ep) | INT8 | 192 B | 89,103 | 91,433 B | 12.315 | — | No (>64 KB `LDC`) |
| **`192B_L3_D64` (Shipped, 60 ep)** | **1.58-bit Ternary** | **192 B** | **89,103** | **37,753 B** | **13.537** | **13.600** | **Yes (46 KB `.vms`)** |

- **Zero-cheat Verification**: All **10/10 golden cases (188/188 SSM steps)** + 4 independent unseen subreddit seeds (68 extra steps) verified **100% bit-exact** between `vmu_ssm.vms` on the cycle-accurate LC8670 emulator and `ml/ref_infer.py` (`out_tok`, full `top12`, `rng_after`, and 192 B `state_crc16`).
- **Performance**: `~1.26M LC8670 cycles/token` (`~0.16–0.21 chars/s` @ 600 kHz standalone RC / `~1.6–2.1 chars/s` @ 6 MHz docked in Dreamcast controller).

---

## Project Layout & Quick Start

- [`ml/`](ml/README.md) — HuggingFace Reddit corpus curation (`corpus.py`), PyTorch MPS QAT (`train.py`, `model.py`), 6-config ablation (`ablation.py`), bit-exact integer engine (`ref_infer.py`), and exported `out/ssm_weights.bin`.
- [`rom/`](rom/README.md) — Sanyo LC8670 assembly kernel (`vmu_ssm.asm`), cycle-accurate C/Python VMU emulator (`lc8670_emu.c`, `vmu_emu.py`), VMS header/icon/splash builder (`build_rom.py`, `gen_assets.py`), and full bit-exact golden verification (`verify_golden.py`).

```bash
# Verify LC8670 emulator ISA, P3 controls, and 10/10 golden bit-exact parity:
uv run vmu-ssm-512b/rom/test_emu.py
uv run vmu-ssm-512b/rom/test_controls.py
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py
```
