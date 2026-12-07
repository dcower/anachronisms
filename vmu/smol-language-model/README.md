# `r/VMU` — A Language Model in 512 Bytes of Dreamcast VMU RAM

**[Try it live in your browser &rarr;](https://dcower.github.io/vmu-smol-language-model/)**

A 3-layer MinGRU language model (`VSSM v3.4`, 1.58-bit ternary layers + INT4 embeddings and output head) compiled into a bootable 1998 Sega Dreamcast VMU binary (`rom/out/vmu_ssm.vms`, 59,392 bytes). It generates Reddit post titles live in Sanyo LC8670 8-bit assembly using 469 of 512 bytes of WRAM, a 48×32 monochrome LCD, D-pad/A/B controls, and Timer 1 piezo beeps.

| | |
| :---: | :---: |
| ![Boot splash and four subreddits](rom/out/gifs/rvmu_demo.gif) | ![Four subreddits at once](rom/out/gifs/rvmu_4subs.gif) |
| Boot splash, four subreddits, and an upvote | Four subreddits at once |

*(GIFs are paced at ~100 ms/token; real hardware runs ~2.54M cycles/token — ~0.1 chars/s at 600 kHz standalone or ~1.0 chars/s at 6 MHz docked in a controller.)*

## Screenshots

| Boot splash | `r/ASKRED` | `r/AITA` |
| :---: | :---: | :---: |
| ![Boot splash](rom/out/screenshots/vmu_splash.png) | ![r/ASKRED](rom/out/screenshots/vmu_askred.png) | ![r/AITA](rom/out/screenshots/vmu_aita.png) |
| `r/VMU 512B` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` | `AITA FOR / BEING UPSET / MY SON?` |

| `r/ELI5` | `r/DADJOK` |
| :---: | :---: |
| ![r/ELI5](rom/out/screenshots/vmu_eli5.png) | ![r/DADJOK](rom/out/screenshots/vmu_dadjok.png) |
| `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |

## Sample Outputs

Trained on 137,444 Reddit titles from four HuggingFace datasets (`AskReddit`, `AmItheAsshole`, `explainlikeimfive`, `dadjokes`). Pressing `B` cycles the subreddit start token (`4=<ASKRED>`, `5=<AITA>`, `6=<ELI5>`, `7=<DADJOK>`, `0=<ANY>`). On the held-out test set, outputs reach 94.8% (`BAL`) / 95.2% (`CALM`) known English words.

| Subreddit | Seed / Temp | Generated Title (`/` = newline) |
| :--- | :--- | :--- |
| `r/ASKRED` | `0x295C` `BAL` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| `r/ASKRED` | `0x484B` `BAL` | `WHAT DO YOU / CALL A / FIRST SONG / POPULAR?` |
| `r/ASKRED` | `0x673A` `BAL` | `REDDIT, WHAT / IS YOUR MOST / SONG IN / REDDIT?` |
| `r/ASKRED` | `0x8629` `BAL` | `WHAT ARE / YOUR SIGN / "NICKNESS" / YOU MADE?` |
| `r/ASKRED` | `0x01E5` `BAL` | `HOW DO YOU / STOP FOR / SCHOOL?` |
| `r/ASKRED` | `0xDF05` `CALM` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |
| `r/AITA` | `0xA909` `BAL` | `AITA FOR / BEING UPSET / MY SON?` |
| `r/AITA` | `0x4C3C` `BAL` | `AITA FOR / TELLING MY / FRIEND TO / MY SIBLING` |
| `r/AITA` | `0x6B2B` `BAL` | `AITA FOR NOT / WANTING TO / GET A HOME / FACEBOOK` |
| `r/AITA` | `0x2D4D` `BAL` | `AITA FOR / TELLING MY / FRIEND TO / FOOT` |
| `r/AITA` | `0x43B4` `BAL` | `AITA FOR NOT / WANTING TO / SLEEP MY / FAMILY?` |
| `r/AITA` | `0xD003` `CALM` | `AITA FOR / BEING UPSET / MY HUSBAND / MY FRIEND` |
| `r/ELI5` | `0x010D` `CALM` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| `r/ELI5` | `0x1998` `BAL` | `HOW DOES / MUSICIAN / "CLEANE" / WORK?` |
| `r/ELI5` | `0x313E` `BAL` | `WHY IS / NUCLEAR / TABLING ON / NAME?` |
| `r/ELI5` | `0x502D` `BAL` | `WHAT DOES / MUSICIAN / LANGUAGE ON / TABLE?` |
| `r/ELI5` | `0x8E0B` `BAL` | `WHAT ARE / PURPOSE OF / SCORESS?` |
| `r/ELI5` | `0xEAD8` `BAL` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |
| `r/DADJOK` | `0x730D` `BAL` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |
| `r/DADJOK` | `0xEEC9` `BAL` | `I WAS TOLD / MY DAD JOKES` |
| `r/DADJOK` | `0x541E` `BAL` | `I DON'T KNOW / I'M INTO MY / HOUSE` |
| `r/DADJOK` | `0xCFDA` `BAL` | `MY DADS / NEVER: MY / FRIEND` |
| `r/DADJOK` | `0x352F` `BAL` | `WHAT DO YOU / CALL A BEAVE / BATTERIES / FACEBOOK` |
| `r/DADJOK` | `0x020E` `CALM` | `I DON'T KNOW / I'M A GOOD / POLY` |

## Training Progression

Evaluated on the same 1,199-title (41,583-char) held-out test split. Full notes in [`EXPERIMENTS.md`](EXPERIMENTS.md) and [`ml/out/experiments.json`](ml/out/experiments.json).

| Stage | Change | Params | Weights | WRAM | Test BPC (PyT) | Test BPC (Int) | Known Words |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exp 0 (`v2.0`) | Baseline (`V=255`, 21.6K titles, `n_ffn=1`, ternary head) | 89,103 | 37,753 B | 448 B | 2.1167 | 2.1204 | 87.8% |
| Exp 1 (`v3.1`) | 6.4× corpus (137.4K titles), same `v2` arch | 89,103 | 37,753 B | 448 B | 2.1145 | 2.1235 | 89.5% |
| Exp 2 (`v3.2`) | `VSSM v3` (`V=448`, INT4 emb+head, `n_ffn=2`) | 147,968 | 53,244 B | 469 B | 1.9250 | 1.9309 | 94.5% |
| *Oracle* | *3.3M FP32 Causal Transformer* | *3,290,624* | *13.2 MB* | *—* | *1.7383* | *—* | *—* |
| Exp 3 (`v3.3`) | Teacher KD (`T=2.0, α=0.5`) | 147,968 | 53,244 B | 469 B | 1.9869 | 1.9882 | 95.7% |
| **Exp 4 (`v3.4`)** | **KD warmstart → 18 ep pure CE cosine decay** | **147,968** | **53,244 B** | **469 B** | **1.9094** | **1.9126** | **94.8% / 95.2%** |

`v3.4` closes 54.4% of the BPC gap to the 3.3M FP32 Transformer with a +0.0032 BPC quantization gap between PyTorch and 8-bit integer execution.

## How It Fits in 512 Bytes

A Transformer's KV cache outgrows 512 bytes after a few tokens. A MinGRU updates a fixed 192-byte recurrent state across 3 layers using the LC8670's 7-cycle unsigned `MUL`, streaming 2-bit ternary layers and 4-bit INT4 embeddings/head straight from Flash via 2-cycle `LDC`.

| Memory Region | Limit | Used | Contents |
| :--- | ---: | ---: | :--- |
| WRAM Bank 0 (`$00..$FF`) | 256 B | 221 B | Pointers, 36 B Top-12 table, 16-bit LFSR, UI/LCD/buzzer, 10 B stack, 64 B `h[2]` (`$C0..$FF`) |
| WRAM Bank 1 (`$00..$FF`) | 256 B | 248 B | 8 B dot-product regs, 64 B `h[0]`, 64 B `h[1]`, 64 B `x`, 48 B `tmp` (reused across 2 FFN tiles) |
| Total WRAM | 512 B | 469 B | 192 B 3-layer state, 0 B `VTRBF`, 43 B spare |
| XRAM LCD (`$180..$1FB`) | 192 B | 192 B | 48×32 1-bit LCD + `GAME`/`FLSH` status icons |
| Flash ROM (`$0000..$FFFF`) | 64 KB (`LDC`) | 59,392 B | 5,255 B LC8670 kernel (`waterbear`) + 53,244 B weights at `$1800`, VMS header + CRC-16 (`0x6F7B`) |

Byte-level map: [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) · Binary format: [`ml/SPEC.md`](ml/SPEC.md) · Ablations: [`ml/out/ablation_results.json`](ml/out/ablation_results.json).

## Layout & Quick Start

- [`index.html`](index.html) / [`web/`](web/) — Browser LC8670 emulator, live 512-byte WRAM X-Ray, and experiment explorer.
- [`EXPERIMENTS.md`](EXPERIMENTS.md) — Exp 0 → Exp 4 log.
- [`ml/`](ml/README.md) — Corpus curation (`corpus.py`), QAT/KD training (`hillclimb_v3.py`, `model.py`), integer reference engine (`ref_infer.py`), and `out/ssm_weights.bin`.
- [`rom/`](rom/README.md) — LC8670 assembly (`vmu_ssm.asm`), C/Python emulator (`lc8670_emu.c`, `vmu_emu.py`), ROM builder (`build_rom.py`), GIF recorder (`make_gifs.py`), and golden verification (`verify_golden.py`).

```bash
uv run vmu-ssm-512b/rom/test_emu.py
uv run vmu-ssm-512b/rom/test_controls.py
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py
uv run --with pillow vmu-ssm-512b/rom/make_gifs.py
```


## Disclaimer

Independent research and hobby project. Not affiliated with or endorsed by Sega or Reddit. Dreamcast and Visual Memory Unit (VMU) are trademarks of Sega Corporation; Reddit is a trademark of Reddit, Inc.
