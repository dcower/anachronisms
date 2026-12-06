# `r/VMU` — A 2024 State-Space Language Model in 512 Bytes of 1998 Sega Dreamcast VMU RAM

> **2020s Reddit titles hallucinated live inside a 1998 Dreamcast memory card** — real Sanyo LC8670 8-bit machine code, a 3-layer **MinGRU + Dual-Tile ReLU FFN** (`VSSM v3.4`, `147,968` params: 1.58-bit ternary layers + INT4 LUT embeddings & INT4 `lm_head`) with a **192-byte constant-size hidden state**, strictly **469 / 512 bytes of WRAM**, **59.4 KB Flash ROM**, 48×32 monochrome LCD rendering, D-pad/A/B subreddit & upvote controls, and 1-bit piezo buzzer blips. Zero host-side cheats.

## Live LC8670 Emulator Demo (Animated GIFs)

Every pixel and `GAME`/`FLSH` hardware status icon below is recorded frame-by-frame straight from the real bootable Dreamcast VMU binary [`rom/out/vmu_ssm.vms`](rom/out/vmu_ssm.vms) (`59,392 B`, 116 VMU blocks, CRC-16 `0x6F7B`) executing real Sanyo LC8670 instructions on our cycle-accurate emulator *(showcase pacing ~95–115 ms/token; real hardware runs `~2.54M cyc/tok` = `~0.11–0.15 chars/s` @ 600 kHz standalone RC or `~1.1–1.5 chars/s` @ 6 MHz docked in a Dreamcast controller)*:

| Boot Splash → 4 Live Subreddits + `Up` Upvote! (`74.3 KB`) | 2×2 Synchronized 4-Subreddit Live LCD Grid (`52.7 KB`) |
| :---: | :---: |
| ![r/VMU live LC8670 demo](rom/out/gifs/rvmu_demo.gif) | ![r/VMU 2x2 animated subreddit grid](rom/out/gifs/rvmu_4subs.gif) |

## Real LC8670 Emulator 48×32 VMU LCD Screenshots (`VSSM v3.4`)

| Boot Splash (`A:NEW B:SUB`) | `r/ASKRED` (`seed=0x295C, BAL` + `Up` Upvote!) | `r/AITA` (`seed=0xA909, BAL`) |
| :---: | :---: | :---: |
| ![r/VMU Boot Splash](rom/out/screenshots/vmu_splash.png) | ![r/ASKRED live post](rom/out/screenshots/vmu_askred.png) | ![r/AITA live post](rom/out/screenshots/vmu_aita.png) |
| **Snoo + Upvote + `1998 X 2024`** | **`REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?`** (`^65 -> ^66`) | **`AITA FOR / BEING UPSET / MY SON?`** |

| `r/ELI5` (`seed=0x010D, CALM`) | `r/DADJOK` (`seed=0x730D, BAL`) |
| :---: | :---: |
| ![r/ELI5 live post](rom/out/screenshots/vmu_eli5.png) | ![r/DADJOK live post](rom/out/screenshots/vmu_dadjok.png) |
| **`HOW DID THE / ROMANS GET / MILKING / SOUNDING?`** | **`WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?`** |

---

## Live Generation Showcase (24 Real Bit-Exact `v3.4` Outputs Across 4 Subreddits)

Trained on **137,444 dictionary-cleaned, deduplicated real human-written Reddit titles** from 4 public HuggingFace datasets (`AskReddit`, `AmItheAsshole`, `explainlikeimfive`, `dadjokes` — zero synthetic templates). Pressing **`B`** on the VMU feeds the subreddit's conditioning token (`4=<ASKRED>`, `5=<AITA>`, `6=<ELI5>`, `7=<DADJOK>`, `0=<ANY>`) directly into Step 0 of the 3-layer MinGRU — achieving **`94.8% (BAL) / 95.2% (CALM)` known English words** and **100% novel** titles!

| Subreddit | Seed & Temp | Real LC8670-Generated 48×32 Title (`/` = newline) |
| :--- | :--- | :--- |
| **`r/ASKRED`** | `0x295C` `BAL` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| **`r/ASKRED`** | `0x484B` `BAL` | `WHAT DO YOU / CALL A / FIRST SONG / POPULAR?` |
| **`r/ASKRED`** | `0x673A` `BAL` | `REDDIT, WHAT / IS YOUR MOST / SONG IN / REDDIT?` |
| **`r/ASKRED`** | `0x8629` `BAL` | `WHAT ARE / YOUR SIGN / "NICKNESS" / YOU MADE?` |
| **`r/ASKRED`** | `0x01E5` `BAL` | `HOW DO YOU / STOP FOR / SCHOOL?` |
| **`r/ASKRED`** | `0xDF05` `CALM` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |
| **`r/AITA`** | `0xA909` `BAL` | `AITA FOR / BEING UPSET / MY SON?` |
| **`r/AITA`** | `0x4C3C` `BAL` | `AITA FOR / TELLING MY / FRIEND TO / MY SIBLING` |
| **`r/AITA`** | `0x6B2B` `BAL` | `AITA FOR NOT / WANTING TO / GET A HOME / FACEBOOK` |
| **`r/AITA`** | `0x2D4D` `BAL` | `AITA FOR / TELLING MY / FRIEND TO / FOOT` |
| **`r/AITA`** | `0x43B4` `BAL` | `AITA FOR NOT / WANTING TO / SLEEP MY / FAMILY?` |
| **`r/AITA`** | `0xD003` `CALM` | `AITA FOR / BEING UPSET / MY HUSBAND / MY FRIEND` |
| **`r/ELI5`** | `0x010D` `CALM` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| **`r/ELI5`** | `0x1998` `BAL` | `HOW DOES / MUSICIAN / "CLEANE" / WORK?` |
| **`r/ELI5`** | `0x313E` `BAL` | `WHY IS / NUCLEAR / TABLING ON / NAME?` |
| **`r/ELI5`** | `0x502D` `BAL` | `WHAT DOES / MUSICIAN / LANGUAGE ON / TABLE?` |
| **`r/ELI5`** | `0x8E0B` `BAL` | `WHAT ARE / PURPOSE OF / SCORESS?` |
| **`r/ELI5`** | `0xEAD8` `BAL` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |
| **`r/DADJOK`** | `0x730D` `BAL` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |
| **`r/DADJOK`** | `0xEEC9` `BAL` | `I WAS TOLD / MY DAD JOKES` |
| **`r/DADJOK`** | `0x541E` `BAL` | `I DON'T KNOW / I'M INTO MY / HOUSE` |
| **`r/DADJOK`** | `0xCFDA` `BAL` | `MY DADS / NEVER: MY / FRIEND` |
| **`r/DADJOK`** | `0x352F` `BAL` | `WHAT DO YOU / CALL A BEAVE / BATTERIES / FACEBOOK` |
| **`r/DADJOK`** | `0x020E` `CALM` | `I DON'T KNOW / I'M A GOOD / POLY` |

---

## `r/VMU v3` Hillclimb Progression (Standardized Bits-Per-Character!)

Full apples-to-apples experiment log in **[`EXPERIMENTS.md`](EXPERIMENTS.md)** (`ml/out/experiments.json`), evaluated on the exact same frozen 1,199-title (`41,583`-char) held-out Reddit benchmark split:

| Stage | Description | Params | Weights | WRAM | Test BPC (PyT) | **Test BPC (LC8670 Int)** | Known Words |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Exp 0 (`v2.0`)** | Baseline (`V=255`, 21.6K data, `n_ffn=1`, ternary `lm_head`) | 89,103 | 37,753 B | 448 B | 2.1167 | **2.1204** | 87.8% |
| **Exp 1 (`v3.1`)** | 6.4× clean data (137.4K train), old `v2` arch | 89,103 | 37,753 B | 448 B | 2.1145 | 2.1235 | 89.5% |
| **Exp 2 (`v3.2`)** | **`VSSM v3`** (`V=448` whole-word BPE, INT4 `emb`+`lm_head`, `n_ffn=2`) | 147,968 | 53,244 B | 469 B | 1.9250 | **1.9309** | 94.5% |
| *Exp 3a (Oracle)* | *3.3M FP32 Causal Transformer Teacher (reference ceiling)* | *3,332,352* | *13.3 MB* | *N/A* | *1.7383* | *—* | *—* |
| **Exp 3 (`v3.3`)** | Teacher KD (`T=2.0, α=0.5`) into 512B Student | 147,968 | 53,244 B | 469 B | 1.9841 | 1.9882 | **95.7%** |
| **Exp 4 (`v3.4` Shipped)** | **KD-warmstart → 18 ep Pure CE cosine polish** | **147,968** | **53,244 B** | **469 B** | **1.9094** | **1.9126** *(−0.208 BPC!)* | **94.8% / 95.2%** |

*Shipped `v3.4` closes **54.4%** of the BPC gap to a 3.3M-param FP32 Transformer while keeping only a **`+0.0032 BPC`** integer quantization gap!*

---

## Hardware & 512-Byte WRAM Architecture

Why a **2024 State-Space Model (MinGRU)** instead of a Transformer? A Transformer's KV cache grows linearly with sequence length and blows past 512 bytes immediately. A **MinGRU** updates a **fixed 192-byte recurrent hidden state** across 3 layers using LC8670's native 7-cycle unsigned hardware `MUL` while streaming **2-bit BitNet b1.58 ternary layer weights** and **4-bit INT4 embeddings & `lm_head`** directly from Flash ROM via 2-cycle `LDC`!

| Memory Region | Budget | Used (`r/VMU v3.4`) | Contents |
| :--- | ---: | ---: | :--- |
| **WRAM Bank 0** (`$00..$FF`) | 256 B | **221 B** | Control/pointers, 36 B Top-12 `u16` logits (2-pass `LDC`, 0 B `TOP_W`), 16-bit LFSR, UI/LCD/buzzer, 10 B stack (`$80..$9F`), **64 B Layer-2 hidden state `h[2]` (`$C0..$FF`)** |
| **WRAM Bank 1** (`$00..$FF`) | 256 B | **248 B** | 8 B hot unrolled ternary/INT4 dot-product regs, **64 B `h[0]`**, **64 B `h[1]`**, **64 B `x`**, **48 B `tmp`** (reused across `n_ffn = 2` sequential FFN tiles = 96 FFN neurons/layer!) |
| **Total WRAM** | **512 B** | **469 B** | **192 B persistent 3-layer SSM state**, `0 B` `VTRBF`, 43 B spare |
| **XRAM LCD** (`$180..$1FB`) | 192 B | **192 B** | 48×32 1-bit monochrome LCD (Banks 0 & 1) + `GAME`/`FLASH` status icons (Bank 2) |
| **Flash ROM** (`$0000..$FFFF`) | <= 64 KB (`LDC`) | **59,392 B** (116 blocks) | 5,255 B Sanyo LC8670 kernel (`waterbear`) at `$0000..$17FF` + 53,244 B `ssm_weights.bin` at `$1800`, valid VMS header + 32×32 icon + CRC-16 (`0x6F7B`) |

Full byte-by-byte map: [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) · Binary spec: [`ml/SPEC.md`](ml/SPEC.md) · State-size & quantization ablations: [`ml/out/ablation_results.json`](ml/out/ablation_results.json).

---

## Project Layout & Quick Start

- [`EXPERIMENTS.md`](EXPERIMENTS.md) — Full standardized BPC hillclimb log (Exp 0 → Exp 4).
- [`ml/`](ml/README.md) — HuggingFace Reddit corpus curation (`corpus.py`), PyTorch MPS QAT & KD (`hillclimb_v3.py`, `model.py`), bit-exact integer engine (`ref_infer.py`), and exported `out/ssm_weights.bin`.
- [`rom/`](rom/README.md) — Sanyo LC8670 assembly kernel (`vmu_ssm.asm`), cycle-accurate C/Python VMU emulator (`lc8670_emu.c`, `vmu_emu.py`), VMS ROM builder (`build_rom.py`), animated GIF recorder (`make_gifs.py`), and 10/10 golden bit-exact verification (`verify_golden.py`).

```bash
# Verify LC8670 emulator ISA, P3 controls, 10/10 golden bit-exact parity, and animated GIFs:
uv run vmu-ssm-512b/rom/test_emu.py
uv run vmu-ssm-512b/rom/test_controls.py
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py
uv run --with pillow vmu-ssm-512b/rom/make_gifs.py
```
