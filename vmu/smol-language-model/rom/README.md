# `r/VMU` — Dreamcast VMU ROM (`vmu-ssm-512b/rom`)

Sanyo LC8670 assembly (`vmu_ssm.asm`, assembled with `waterbear v0.12.0`) running our 3-layer MinGRU (`VSSM v3.4`) in 469 / 512 bytes of WRAM and 59,392 bytes (116 VMU blocks) of Flash ROM.

| | |
| :---: | :---: |
| ![Boot splash and four subreddits](out/gifs/rvmu_demo.gif) | ![Four subreddits generating side by side](out/gifs/rvmu_4subs.gif) |
| VMU capture showing the boot splash, headlines from all four subreddits, and an upvote. | Four VMU instances generating r/AskReddit, r/AITA, r/ELI5, and r/DadJokes side by side. |

*(GIFs are paced at ~100 ms/token; real hardware runs `3.79M cycles/token` — ~0.061 chars/s at 600 kHz standalone or ~0.61 chars/s at 6 MHz docked in a controller.)*

## Screenshots

| Boot splash | `r/ASKRED` | `r/AITA` |
| :---: | :---: | :---: |
| ![Boot splash](out/screenshots/vmu_splash.png) | ![r/ASKRED](out/screenshots/vmu_askred.png) | ![r/AITA](out/screenshots/vmu_aita.png) |
| `r/VMU 512B` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` | `AITA FOR / BEING UPSET / MY SON?` |

| `r/ELI5` | `r/DADJOK` |
| :---: | :---: |
| ![r/ELI5](out/screenshots/vmu_eli5.png) | ![r/DADJOK](out/screenshots/vmu_dadjok.png) |
| `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |

## Sample Outputs

### `r/ASKRED` (`start_tok = 4`)
| Seed | Temp | Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x295C` | `BAL (2)` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| `0x484B` | `BAL (2)` | `WHAT DO YOU / CALL A / FIRST SONG / POPULAR?` |
| `0x673A` | `BAL (2)` | `REDDIT, WHAT / IS YOUR MOST / SONG IN / REDDIT?` |
| `0x8629` | `BAL (2)` | `WHAT ARE / YOUR SIGN / "NICKNESS" / YOU MADE?` |
| `0x01E5` | `BAL (2)` | `HOW DO YOU / STOP FOR / SCHOOL?` |
| `0xDF05` | `CALM (4)` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |

### `r/AITA` (`start_tok = 5`)
| Seed | Temp | Title (`/` = newline) |
| :--- | :--- | :--- |
| `0xA909` | `BAL (2)` | `AITA FOR / BEING UPSET / MY SON?` |
| `0x4C3C` | `BAL (2)` | `AITA FOR / TELLING MY / FRIEND TO / MY SIBLING` |
| `0x6B2B` | `BAL (2)` | `AITA FOR NOT / WANTING TO / GET A HOME / FACEBOOK` |
| `0x2D4D` | `BAL (2)` | `AITA FOR / TELLING MY / FRIEND TO / FOOT` |
| `0x43B4` | `BAL (2)` | `AITA FOR NOT / WANTING TO / SLEEP MY / FAMILY?` |
| `0xD003` | `CALM (4)` | `AITA FOR / BEING UPSET / MY HUSBAND / MY FRIEND` |

### `r/ELI5` (`start_tok = 6`)
| Seed | Temp | Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x010D` | `CALM (4)` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| `0x1998` | `BAL (2)` | `HOW DOES / MUSICIAN / "CLEANE" / WORK?` |
| `0x313E` | `BAL (2)` | `WHY IS / NUCLEAR / TABLING ON / NAME?` |
| `0x502D` | `BAL (2)` | `WHAT DOES / MUSICIAN / LANGUAGE ON / TABLE?` |
| `0x8E0B` | `BAL (2)` | `WHAT ARE / PURPOSE OF / SCORESS?` |
| `0xEAD8` | `BAL (2)` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |

### `r/DADJOK` (`start_tok = 7`)
| Seed | Temp | Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x730D` | `BAL (2)` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |
| `0xEEC9` | `BAL (2)` | `I WAS TOLD / MY DAD JOKES` |
| `0x541E` | `BAL (2)` | `I DON'T KNOW / I'M INTO MY / HOUSE` |
| `0xCFDA` | `BAL (2)` | `MY DADS / NEVER: MY / FRIEND` |
| `0x352F` | `BAL (2)` | `WHAT DO YOU / CALL A BEAVE / BATTERIES / FACEBOOK` |
| `0x020E` | `CALM (4)` | `I DON'T KNOW / I'M A GOOD / POLY` |

## Hardware Notes

Full byte map in [`WRAM_MAP.md`](WRAM_MAP.md).

- **Binary (`out/vmu_ssm.vms`)**: 59,392 B (116 blocks), 5,255 B kernel (`$0000..$17FF`) + 53,244 B weights at `$1800`, VMS header at `$0200` (`"r/VMU 512B"`), 32×32 icon, CRC-16 `0x6F7B`.
- **WRAM**: 469 / 512 B touched (`Bank 0 = 221 B` with `h[2]` at `$C0..$FF`, 36 B Top-12 table, 10 B stack; `Bank 1 = 248 B` with `h[0..1]` 128 B, `x` 64 B, `tmp` 48 B reused across 2 FFN tiles; 0 B `VTRBF`).
- **Controls (Port 3)**: `A` new post, `B` cycle subreddit (`r/ASKRED`, `r/AITA`, `r/ELI5`, `r/DADJOK`, `r/ALL`), `Up` upvote (+1 karma + flash + 2-tone chirp), `Down` cycle temperature (`BAL`/`CALM`/`WILD`/`GRDY`), `Left`/`Right` seed −/+, `MODE` boot splash.

## Build & Verify

```bash
# LC8670 ISA unit tests
uv run vmu-ssm-512b/rom/test_emu.py

# Port 3 button & multi-shape ROM tests
uv run vmu-ssm-512b/rom/test_controls.py

# Rebuild out/vmu_ssm.vms from weights
uv run vmu-ssm-512b/rom/build_rom.py \
  --weights vmu-ssm-512b/ml/out/ssm_weights.bin \
  --out vmu-ssm-512b/rom/out/vmu_ssm.vms

# Verify all 10 golden cases (143 steps) against ref_infer.py
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py

# Re-record GIFs
uv run --with pillow vmu-ssm-512b/rom/make_gifs.py
```
