# `r/VMU` — Dreamcast VMU Sanyo LC8670 `.vms` ROM (`vmu-ssm-512b/rom`)

A real, bootable **1998 Sega Dreamcast VMU** (`.vms`) binary written in hand-crafted **Sanyo LC8670 ("Potato") 8-bit assembly** (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) running our **`VSSM v3.4`** 2024 **3-Layer MinGRU + Dual-Tile ReLU FFN** State-Space Language Model (`147,968` params, trained on `137,444` real human Reddit titles) — strictly inside **512 bytes of WRAM** (`469 / 512 B` used, `0 B` `VTRBF`) and **<= 64 KB single-bank `LDC` Flash ROM** (`59,392 B`, 116 VMU blocks), with **zero host-side cheats**.

## Live LC8670 Emulator Animated GIFs

Recorded frame-by-frame directly from real Sanyo LC8670 execution of [`out/vmu_ssm.vms`](out/vmu_ssm.vms) (every LCD pixel and `GAME`/`FLSH` hardware icon read straight from emulated 192-byte XRAM; showcase pacing ~95–115 ms/token; real hardware runs `~2.54M cyc/tok` = `~0.11–0.15 chars/s` @ 600 kHz standalone RC or `~1.1–1.5 chars/s` @ 6 MHz Dreamcast controller-docked clock):

| Hero Demo: Boot Splash → 4 Live Subreddits + `Up` Upvote! (`74.3 KB`) | 2×2 Synchronized 4-Subreddit Live LCD Grid (`52.7 KB`) |
| :---: | :---: |
| ![r/VMU live LC8670 demo](out/gifs/rvmu_demo.gif) | ![r/VMU 2x2 animated subreddit grid](out/gifs/rvmu_4subs.gif) |

## Real LC8670 Emulator 48×32 LCD Screenshots (`VSSM v3.4`)

All five screenshots below are captured directly from `out/vmu_ssm.vms` (`59,392 B`, 116 VMU blocks, CRC-16 `0x6F7B`) executing real Sanyo LC8670 instructions on `lc8670_emu.c` and verified **100% bit-exact** against `../ml/ref_infer.py`:

| Boot Splash (`ROM_STATUS=0`) | `r/ASKRED` (`seed=0x295C, BAL` + `Up` Upvote!) | `r/AITA` (`seed=0xA909, BAL`) |
| :---: | :---: | :---: |
| ![r/VMU Boot Splash](out/screenshots/vmu_splash.png) | ![r/ASKRED live post](out/screenshots/vmu_askred.png) | ![r/AITA live post](out/screenshots/vmu_aita.png) |
| **Snoo + Upvote + `A:NEW B:SUB`** | **`REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?`** (`^65 -> ^66`) | **`AITA FOR / BEING UPSET / MY SON?`** |

| `r/ELI5` (`seed=0x010D, CALM`) | `r/DADJOK` (`seed=0x730D, BAL`) |
| :---: | :---: |
| ![r/ELI5 live post](out/screenshots/vmu_eli5.png) | ![r/DADJOK live post](out/screenshots/vmu_dadjok.png) |
| **`HOW DID THE / ROMANS GET / MILKING / SOUNDING?`** | **`WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?`** |

---

## Live Generation Gallery (24 Real Bit-Exact `v3.4` LC8670 Outputs)

Every title below is a genuine, 100% novel output from `out/vmu_ssm.vms` / `ref_infer.py` (`469 / 512 B` WRAM, `192 B` 3-layer MinGRU hidden state, `V=448` whole-word BPE, Top-12 2-pass LFSR sampling, zero hardcoded strings — `94.8% BAL / 95.2% CALM` known real English words!):

### `r/ASKRED` (`start_tok = 4`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x295C` | `BAL (2)` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| `0x484B` | `BAL (2)` | `WHAT DO YOU / CALL A / FIRST SONG / POPULAR?` |
| `0x673A` | `BAL (2)` | `REDDIT, WHAT / IS YOUR MOST / SONG IN / REDDIT?` |
| `0x8629` | `BAL (2)` | `WHAT ARE / YOUR SIGN / "NICKNESS" / YOU MADE?` |
| `0x01E5` | `BAL (2)` | `HOW DO YOU / STOP FOR / SCHOOL?` |
| `0xDF05` | `CALM (4)` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |

### `r/AITA` (`start_tok = 5`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0xA909` | `BAL (2)` | `AITA FOR / BEING UPSET / MY SON?` |
| `0x4C3C` | `BAL (2)` | `AITA FOR / TELLING MY / FRIEND TO / MY SIBLING` |
| `0x6B2B` | `BAL (2)` | `AITA FOR NOT / WANTING TO / GET A HOME / FACEBOOK` |
| `0x2D4D` | `BAL (2)` | `AITA FOR / TELLING MY / FRIEND TO / FOOT` |
| `0x43B4` | `BAL (2)` | `AITA FOR NOT / WANTING TO / SLEEP MY / FAMILY?` |
| `0xD003` | `CALM (4)` | `AITA FOR / BEING UPSET / MY HUSBAND / MY FRIEND` |

### `r/ELI5` (`start_tok = 6`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x010D` | `CALM (4)` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| `0x1998` | `BAL (2)` | `HOW DOES / MUSICIAN / "CLEANE" / WORK?` |
| `0x313E` | `BAL (2)` | `WHY IS / NUCLEAR / TABLING ON / NAME?` |
| `0x502D` | `BAL (2)` | `WHAT DOES / MUSICIAN / LANGUAGE ON / TABLE?` |
| `0x8E0B` | `BAL (2)` | `WHAT ARE / PURPOSE OF / SCORESS?` |
| `0xEAD8` | `BAL (2)` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |

### `r/DADJOK` (`start_tok = 7`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x730D` | `BAL (2)` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |
| `0xEEC9` | `BAL (2)` | `I WAS TOLD / MY DAD JOKES` |
| `0x541E` | `BAL (2)` | `I DON'T KNOW / I'M INTO MY / HOUSE` |
| `0xCFDA` | `BAL (2)` | `MY DADS / NEVER: MY / FRIEND` |
| `0x352F` | `BAL (2)` | `WHAT DO YOU / CALL A BEAVE / BATTERIES / FACEBOOK` |
| `0x020E` | `CALM (4)` | `I DON'T KNOW / I'M A GOOD / POLY` |

---

## Hardware Architecture & 512-Byte WRAM Budget

See [`WRAM_MAP.md`](WRAM_MAP.md) for the complete byte-by-byte map of every single RAM address.

- **Binary (`out/vmu_ssm.vms`)**: `59,392 B` (**116 VMU blocks** <= 128 blocks / 64 KB single-bank `LDC`), `5,255 B` LC8670 kernel (`$0000..$17FF`) + `53,244 B` `VSSM v3` weights at `$1800`, valid VMS game header at `$0200` (`"r/VMU 512B"`) + 32×32 Orangered Snoo/Upvote icon + valid CRC-16 (`0x6F7B`).
- **WRAM (Strictly <= 512 B)**: **`469 / 512 B` touched** (`Bank 0 = 221 B` including Layer-2 hidden state `h[2]` at `$C0..$FF`, 36 B Top-12 `u16` buffers, 10 B stack depth; `Bank 1 = 248 B` including `h[0..1]` 128 B + `x` 64 B + `tmp` 48 B reused across `n_ffn=2` sequential FFN tiles + 8 B hot dot-product regs; **192 B total 3-layer SSM state**, **`VTRBF = 0 B`**).
- **Controls (Port 3 active-low)**: `A` = generate new post, `B` = cycle subreddit (`r/ASKRED` / `r/AITA` / `r/ELI5` / `r/DADJOK` / `r/ALL`), `Up` = Upvote! (`^` karma +1 + flash + ascending 2-tone piezo chirp), `Down` = cycle temperature (`BAL`/`CALM`/`WILD`/`GRDY`), `Left/Right` = prev/next seed, `MODE` = return to boot splash.

## Reproducible Build, Verification & GIF Commands

```bash
# 1. Run LC8670 ISA unit tests (assembled with real waterbear)
uv run vmu-ssm-512b/rom/test_emu.py

# 2. Run interactive P3 button & VSSM v3/v2 multi-shape ROM tests
uv run vmu-ssm-512b/rom/test_controls.py

# 3. Rebuild out/vmu_ssm.vms byte-for-byte from trained VSSM v3 weights
uv run vmu-ssm-512b/rom/build_rom.py \
  --weights vmu-ssm-512b/ml/out/ssm_weights.bin \
  --out vmu-ssm-512b/rom/out/vmu_ssm.vms

# 4. Run 10/10 golden bit-exact verification (143 SSM steps) + ref_infer.py parity
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py

# 5. Re-record authentic LC8670 animated GIFs
uv run --with pillow vmu-ssm-512b/rom/make_gifs.py
```
