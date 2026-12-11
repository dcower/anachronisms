# `r/VMU` — A Language Model in 512 Bytes of Dreamcast VMU RAM (`VSSM v4.0`)

**[Try it live in your browser &rarr;](https://dcower.com/anachronisms/vmu/smol-language-model/)**

A 3-layer ALL-INT4 MinGRU language model (`VSSM v4.0`, 105,632 parameters, weight-tied INT4 embeddings & per-row-scaled `lm_head`, scale-folded L1 Pre-Norm, `SiLU4` dual-tile FFN, Flash-fetched `k=3` depthwise conv, diagonal state feedback, 2D cursor position embeddings, and a 4×12 decode guard) compiled into a bootable Sega Dreamcast VMU binary (`rom/out/vmu_ssm.vms`, 65,536 bytes / 128 VMU blocks, `CRC-16 0xC8DA`). It generates Reddit post titles live in Sanyo LC8670 8-bit assembly using 491 of 512 bytes of WRAM (`0 B VTRBF`, `13 B` peak stack), a 48×32 monochrome LCD, D-pad/A/B controls, and Timer 1 piezo beeps.

| | |
| :---: | :---: |
| ![Boot splash and four subreddits](rom/out/gifs/rvmu_demo.gif) | ![Four subreddits generating side by side](rom/out/gifs/rvmu_4subs.gif) |
| VMU capture showing the boot splash, headlines from all four subreddits, and an upvote. | Four VMU instances generating r/AskReddit, r/AITA, r/ELI5, and r/DadJokes side by side. |

*(GIFs are paced at ~100 ms/token; real hardware runs `3.79M cycles/token` — ~0.061 chars/s at 600 kHz standalone or ~0.61 chars/s at 6 MHz docked in a controller.)*

## Screenshots

| Boot splash | `r/ASKRED` | `r/AITA` |
| :---: | :---: | :---: |
| ![Boot splash](rom/out/screenshots/vmu_splash.png) | ![r/ASKRED](rom/out/screenshots/vmu_askred.png) | ![r/AITA](rom/out/screenshots/vmu_aita.png) |
| `r/VMU 512B` | `WHAT IS YOUR / FAVORITE / SONG OF YOUR / LIFE?` | `AITA FOR / BEING UPSET / AT MY MOM?` |

| `r/ELI5` | `r/DADJOK` |
| :---: | :---: |
| ![r/ELI5](rom/out/screenshots/vmu_eli5.png) | ![r/DADJOK](rom/out/screenshots/vmu_dadjok.png) |
| `WHY DOES / SLEEP BRAIN / WORK?` | `WHAT DO YOU / CALL A / TATTOO TO / MICROWAVE?` |

## Sample Outputs

Trained on 223,700 Reddit titles from four HuggingFace datasets (`AskReddit`, `AmItheAsshole`, `explainlikeimfive`, `dadjokes`) with a 448-token pruned-BPE Viterbi vocabulary (`2.21` chars/tok). Pressing `B` cycles the subreddit start token (`4=<ASKRED>`, `5=<AITA>`, `6=<ELI5>`, `7=<DADJOK>`, `0=<ANY>`). On the held-out test set, outputs reach **97.8% (`BAL`) / 99.6% (`CALM`)** known English words and **100.0%** valid 4×12 VMU formatting.

| Subreddit | Seed / Temp | Generated Title (`/` = newline) |
| :--- | :--- | :--- |
| `r/ASKRED` | `0x295C` `BAL` | `WHAT IS YOUR / FAVORITE / SONG OF YOUR / LIFE?` |
| `r/ASKRED` | `0xCAFE` `CALM` | `WHAT WOULD / YOU DO WITH / YOUR LIFE?` |
| `r/ASKRED` | `0x484B` `BAL` | `WHAT DO YOU / THINK ABOUT / YOUR CAR?` |
| `r/ASKRED` | `0x673A` `BAL` | `WHAT IS THE / BEST SONG OF / REDDIT?` |
| `r/ASKRED` | `0x1998` `BAL` | `HOW DO YOU / MAKE YOUR / HOT SLEEP?` |
| `r/AITA` | `0xCAFE` `CALM` | `AITA FOR / BEING UPSET / AT MY MOM?` |
| `r/AITA` | `0x1998` `BAL` | `AITA FOR / BEING MAD TO / THE MOON?` |
| `r/AITA` | `0x4C3C` `BAL` | `AITA FOR / SWITCHING ON / MY DAD'S / BIRTHDAY` |
| `r/AITA` | `0x2D4D` `BAL` | `AITA FOR / CALLING MY / SISTER / STUDENTS?` |
| `r/AITA` | `0xACE1` `GRDY` | `AITA FOR / WANTING TO / SELL MY DAD / TO BE SICK?` |
| `r/ELI5` | `0x1998` `BAL` | `WHY DOES / SLEEP BRAIN / WORK?` |
| `r/ELI5` | `0x295C` `BAL` | `HOW DOES / SOLAR / EXIST?` |
| `r/ELI5` | `0xACE1` `GRDY` | `WHAT IS / "SOLAR / SYSTEM"?` |
| `r/ELI5` | `0x010D` `CALM` | `HOW IS / SOLAR AND / HOLIDAY AND / WHY?` |
| `r/ELI5` | `0xCAFE` `CALM` | `HOW CAN WE / EXPOSE ON / THE SKIN?` |
| `r/DADJOK` | `0x730D` `BAL` | `WHAT DO YOU / CALL A / TATTOO TO / MICROWAVE?` |
| `r/DADJOK` | `0x1998` `BAL` | `MY DAD IS / FAST FROM AN / AIRPLANE` |
| `r/DADJOK` | `0xEEC9` `BAL` | `I GOT A / JOKE ABOUT / THE BIRTHDAY` |
| `r/DADJOK` | `0x0042` `WILD` | `I WENT TO / THE OCEAN / DAY` |
| `r/ALL` | `0xFACE` `CALM` | `AITA FOR / SPEAKING UP / WITH MY / FRIEND` |

## Training Progression

Evaluated on the same frozen 1,199-title (41,583-char) held-out test split. Full notes in [`EXPERIMENTS.md`](EXPERIMENTS.md) and [`ml/out/experiments.json`](ml/out/experiments.json).

| Stage | Change | Params | Weights | WRAM | Test BPC (PyT) | Test BPC (Int) | Known Words (BAL / CALM) | Valid 4×12 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exp 0 (`v2.0`) | Baseline (`V=255`, 21.6K titles, `n_ffn=1`, ternary head) | 89,103 | 37,753 B | 448 B | 2.1167 | 2.1204 | 87.8% / 91.3% | 86.0% |
| Exp 1 (`v3.1`) | 6.4× corpus (137.4K titles), same `v2` arch | 89,103 | 37,753 B | 448 B | 2.1145 | 2.1235 | 89.5% / 87.8% | 91.0% |
| Exp 2 (`v3.2`) | `VSSM v3` (`V=448`, INT4 emb+head, `n_ffn=2`) | 132,768 | 53,244 B | 469 B | 1.9250 | 1.9309 | 94.5% / 94.3% | 99.0% |
| *Oracle v3* | *3.29M FP32 Causal Transformer* | *3,290,624* | *~13.2 MB* | *—* | *1.7383* | *—* | *—* | *—* |
| Exp 3 (`v3.3`) | Teacher KD (`T=2.0, α=0.5`) | 132,768 | 53,244 B | 469 B | 1.9869 | 1.9882 | 95.7% / 96.0% | 90.0% |
| Exp 4 (`v3.4`) | KD warmstart → 18 ep pure CE cosine decay | 132,768 | 53,244 B | 469 B | 1.9094 | 1.9126 | 94.8% / 95.2% | 92.0% |
| *Oracle v4* | *2×9.1M Causal Transformer Ensemble (`V=448` pruned-BPE)* | *18,139,392* | *~72.6 MB* | *—* | *1.3788* | *—* | *—* | *—* |
| `v3.5` | Zero-ASM lift: 223.7K corpus, Viterbi BPE, LSQ QAT, ensemble KD, EMA, polish | 132,768 | 53,244 B | 469 B | 1.8244 | 1.8241 | 95.5% / 97.2% | 89.0% |
| `v3.6a` | Zero-ASM ablation: `n_ffn=3` (144 ternary FFN units/layer) | 151,536 | 58,200 B | 469 B | 1.8307 | 1.8337 | 96.0% / 98.9% | 85.0% |
| `v3.6b` | Zero-ASM ablation: `V=512` pruned-BPE Viterbi | 141,024 | 57,916 B | 469 B | 1.8375 | 1.8380 | 94.9% / 96.1% | 82.0% |
| **`v4.0`** | **Shipped `VSSM v4.0`**: Weight-tied INT4 Emb+LM (per-row `scale_u8`), ALL-INT4 MinGRU & 2× `SiLU4` FFN, L1 Pre-Norm, `k=3` conv, diag feedback, 2D pos emb, `decode_cfg=0x03` | **105,632** | **59,339 B** | **491 B** | **1.7441** | **1.7460** | **97.8% / 99.6%** | **100.0%** |

`v4.0` cuts integer test BPC from `1.9126` (`v3.4`) to `1.7460` (`−0.1666` vs `v3.4`, `−0.3744` vs `v2.0`) with 20.4% fewer parameters (`105,632` vs `132,768`), closing **95.6%** of the `v3.4` gap to the 3.29M FP32 Transformer oracle (`1.7383`) with a `+0.0019` BPC PyTorch-to-integer quantization gap.

## How It Fits in 512 Bytes

A Transformer's KV cache outgrows 512 bytes by token 2 (`384 B/token`). `VSSM v4.0` updates a fixed 192-byte recurrent state across 3 layers, weight-ties input embeddings to `W_lm` to reclaim 14.3 KB of Flash for ALL-INT4 layers, pre-packs vectors in-place to `(sign<<7) | (|x|>>1)` while preserving LSBs in 8 bytes (`SM_LSB0..7`), and streams every weight straight from Flash via 2-cycle `LDC`.

| Memory Region | Limit | Used | Contents |
| :--- | ---: | ---: | :--- |
| WRAM Bank 0 (`$00..$FF`) | 256 B | 235 B | Pointers, 36 B Top-12 table, 16-bit LFSR, UI/LCD/buzzer, 12 B `v4` config + `NORM_G` + 4-tok history (`$B4..$BF`), 13 B peak stack (`$80..$9F`, 19 B margin), 64 B `h[2]` (`$C0..$FF`) |
| WRAM Bank 1 (`$00..$FF`) | 256 B | 256 B | 8 B INT4 dot regs (`$00..$07`), 8 B lossless `SM_LSB0..7` (`$08..$0F`), 64 B `h[0]`, 64 B `h[1]`, 64 B `x`, 48 B `tmp` (reused across 2 `SiLU4` FFN tiles) |
| Total WRAM | 512 B | 491 B | 192 B 3-layer state, 0 B `VTRBF`, 21 B untouched headroom |
| XRAM LCD (`$180..$1FB`) | 192 B | 192 B | 48×32 1-bit LCD + `GAME`/`FLSH` status icons |
| Flash ROM (`$0000..$FFFF`) | 64 KB (`LDC`) | 65,536 B | 5,744 B LC8670 kernel/assets/header (`waterbear`, 400 B free below `$1800`) + 59,339 B weights at `$1800` (`CRC-16 0x6D1B`, +53 B headroom), VMS `CRC-16 0xC8DA` |

Byte-level map: [`rom/WRAM_MAP.md`](rom/WRAM_MAP.md) · Binary format: [`ml/SPEC.md`](ml/SPEC.md) · Phase 2 ablations: [`ml/out/v4_ablations.json`](ml/out/v4_ablations.json).

## Layout & Quick Start

- [`index.html`](index.html) / [`web/`](web/) — Browser LC8670 emulator, live 512-byte WRAM X-Ray, interactive `VSSM v4.0` pipeline & BPE playground, LC8670 assembly walkthrough, and interactive training & distillation pipeline diagram + progression explorer.
- [`EXPERIMENTS.md`](EXPERIMENTS.md) — `v2.0` → `v4.0` experiment & ablation log.
- [`ml/`](ml/README.md) — Corpus curation (`corpus.py`, `build_v4_corpus.py`), `VSSM v4.0` model & training (`model_v4.py`, `train_v4.py`, `polish_v4_champion.py`, `export_final_v4.py`), pure-integer reference engine (`ref_infer.py`), and `out/ssm_weights.bin`.
- [`rom/`](rom/README.md) — LC8670 assembly (`vmu_ssm.asm`), C/Python emulator (`lc8670_emu.c`, `vmu_emu.py`), ROM builder (`build_rom.py`), GIF recorder (`make_gifs.py`), and golden verification (`verify_golden.py`, `verify_bitexact.py`).

```bash
uv run vmu-ssm-512b/rom/test_emu.py
uv run vmu-ssm-512b/rom/test_controls.py
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py
node vmu-ssm-512b/web/verify_lc8670.mjs
uv run --with pillow vmu-ssm-512b/rom/make_gifs.py
```

## Disclaimer

Independent research and hobby project. Not affiliated with or endorsed by Sega or Reddit. Dreamcast and Visual Memory Unit (VMU) are trademarks of Sega Corporation; Reddit is a trademark of Reddit, Inc.
