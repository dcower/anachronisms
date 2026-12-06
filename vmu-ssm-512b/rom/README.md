# `r/VMU` — Dreamcast VMU Sanyo LC8670 `.vms` ROM (`vmu-ssm-512b/rom`)

A real, bootable **1998 Sega Dreamcast VMU** (`.vms`) binary written in hand-crafted **Sanyo LC8670 ("Potato") 8-bit assembly** (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) running a genuine 2024 **3-Layer MinGRU + BitNet b1.58** State-Space Language Model trained on 23,996 real human Reddit titles — strictly inside **512 bytes of WRAM** (`448 / 512 B` used, `0 B` `VTRBF`) and **<= 64 KB single-bank `LDC` Flash ROM** (`46,080 B`, 90 VMU blocks), with **zero host-side cheats**.

## Real LC8670 Emulator 48×32 LCD Screenshots

All five screenshots below are captured directly from `out/vmu_ssm.vms` (`sha256: a35e116af9ce3658`, CRC-16 `0x91A9`) executing real Sanyo LC8670 instructions on our cycle-accurate emulator (`lc8670_emu.c`) and verified **100% bit-exact** against `../ml/ref_infer.py`:

| Boot Splash (`ROM_STATUS=0`) | `r/ASKRED` (`seed=0x0404, CALM` + `Up` Upvote!) | `r/AITA` (`seed=0x0505, BAL`) |
| :---: | :---: | :---: |
| ![r/VMU Boot Splash](out/screenshots/vmu_splash.png) | ![r/ASKRED live post](out/screenshots/vmu_askred.png) | ![r/AITA live post](out/screenshots/vmu_aita.png) |
| **Snoo + Upvote + `A:NEW B:SUB`** | **`WHAT IS YOUR / FAVORITE / PARTY?`** (`^12 -> ^13`) | **`AITA FOR / WANTING TO / GET A / BIRTHDAY`** |

| `r/ELI5` (`seed=0x1998, BAL`) | `r/DADJOK` (`seed=0x1998, CALM`) |
| :---: | :---: |
| ![r/ELI5 live post](out/screenshots/vmu_eli5.png) | ![r/DADJOK live post](out/screenshots/vmu_dadjok.png) |
| **`WHY DOES A / BROWN CROW / SO MAD?`** | **`WHAT DO YOU / CALL A / PARTY COW / SO MAD?`** |

---

## Live Generation Gallery (24 Real Bit-Exact LC8670 Outputs)

Every title below is a genuine, unedited output from `out/vmu_ssm.vms` / `ref_infer.py` (strictly `448 / 512 B` WRAM, `192 B` 3-layer MinGRU hidden state, Top-12 2-pass LFSR sampling, zero hardcoded strings):

### `r/ASKRED` (`start_tok = 4`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x0404` | `CALM (4)` | `WHAT IS YOUR / FAVORITE / PARTY?` |
| `0x0404` | `BAL (2)` | `WHAT IS YOUR / FAVORITE / NAME?` |
| `0x1998` | `BAL (2)` | `HOW DO YOU / TELL YOU DO / THINGS OF / ME?` |
| `0xCAFE` | `CALM (4)` | `WHAT DO YOU / DO YOUR / GIRLFRIEND?` |
| `0xCAFE` | `BAL (2)` | `WHAT DO YOU / CALL A / DUCK?` |
| `0x2026` | `BAL (2)` | `WHAT IS YOUR / BIGGEST / START THING / TO TAKE?` |

### `r/AITA` (`start_tok = 5`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x0505` | `BAL (2)` | `AITA FOR / WANTING TO / GET A / BIRTHDAY` |
| `0x1998` | `BAL (2)` | `AITA FOR / KNOW MY / HOUSE OF / MY MOM?` |
| `0x0404` | `CALM (4)` | `AITA FOR / TELLING MY / BROTHER IN / A FAMILY?` |
| `0x0042` | `BAL (2)` | `AITA FOR / TELLING AT / MY MOM AND / PHONE?` |
| `0x2026` | `CALM (4)` | `AITA FOR / TELLING AT / MY DAD'S / PROM?` |
| `0x0101` | `CALM (4)` | `AITA FOR / TELLING MY / GIRLFRIEND?` |

### `r/ELI5` (`start_tok = 6`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x1998` | `BAL (2)` | `WHY DOES A / BROWN CROW / SO MAD?` |
| `0x0505` | `BAL (2)` | `WHY IS / GOOD / DRUNK?` |
| `0x0303` | `CALM (4)` | `WHY IS A / MUSIC SO / MADE SO / MAN?` |
| `0x0808` | `BAL (2)` | `WHY IS / SO MAN / COW RUNS / SCARED IN / WATER?` |
| `0x2024` | `CALM (4)` | `WHY IS / MARRIED / SO MAD?` |
| `0x0707` | `BAL (2)` | `WHY ARE / GARTS HAVE / NUMBERS.` |

### `r/DADJOK` (`start_tok = 7`)
| Seed | Temp | Generated 48×32 VMU Title (`/` = newline) |
| :--- | :--- | :--- |
| `0x1998` | `CALM (4)` | `WHAT DO YOU / CALL A / PARTY COW / SO MAD?` |
| `0x1337` | `CALM (4)` | `WHAT DO YOU / CALL A DAD / OF MY DAD?` |
| `0x0404` | `CALM (4)` | `I HAVE A / BROKER / WALKING IN / THE BLINK` |
| `0x0808` | `CALM (4)` | `I HAVE A / PROBLEM OR / COOLD JOKES / EVER DAY` |
| `0x0101` | `BAL (2)` | `WHAT DO YOU / CALL A GUY / SAY TO A / BROKEN?` |
| `0x0606` | `BAL (2)` | `I WALKED / WITH A LONG / DUSTERS AND / STATE TOWED?` |

---

## Hardware Architecture & 512-Byte WRAM Budget

See [`WRAM_MAP.md`](WRAM_MAP.md) for the complete byte-by-byte map of every single RAM address.

- **Binary (`out/vmu_ssm.vms`)**: `46,080 B` (**90 VMU blocks** <= 128 blocks / 64 KB single-bank `LDC`), `4,754 B` LC8670 kernel (`$0000..$1291`) + `37,753 B` `ssm_weights.bin` at `$2000`, valid VMS game header at `$0200` (`"r/VMU 512B"`) + 32×32 Orangered Snoo/Upvote icon + valid CRC-16 (`0x91A9`).
- **WRAM (Strictly <= 512 B)**: **`448 / 512 B` touched** (`Bank 0 = 200 B` including Layer-2 hidden state `h[2]` at `$C0..$FF`, 24 B Top-12 buffers, 10 B stack depth; `Bank 1 = 248 B` including `h[0..1]` 128 B + `x` 64 B + `tmp` 48 B + 8 B hot ternary dot-product regs; **192 B total 3-layer SSM state**, **`VTRBF = 0 B`**).
- **Speed & Telemetry (`out/rom_verification.json`)**: `~1.26M LC8670 cycles/token` (`~0.16–0.21 chars/s` @ 600 kHz standalone RC / `~1.6–2.1 chars/s` @ 6 MHz controller-docked clock), `~15k–30k` hardware `MUL`s & `~250k–450k` Flash `LDC`s per post, plus Timer-1 piezo buzzer character clicks, completion chimes, and an ascending 2-tone Upvote chirp.
- **Controls (Port 3 active-low)**: `A` = generate new post, `B` = cycle subreddit (`r/ASKRED` / `r/AITA` / `r/ELI5` / `r/DADJOK` / `r/ALL`), `Up` = Upvote! (`^` karma +1 + flash + 2-tone piezo chirp), `Down` = cycle temperature (`BAL`/`CALM`/`WILD`/`GRDY`), `Left/Right` = prev/next seed, `MODE` = return to boot splash.

## Reproducible Build & Verification Commands

```bash
# 1. Run LC8670 ISA unit tests (assembled with real waterbear)
uv run vmu-ssm-512b/rom/test_emu.py

# 2. Run interactive P3 button & multi-shape ROM tests
uv run vmu-ssm-512b/rom/test_controls.py

# 3. Rebuild out/vmu_ssm.vms byte-for-byte from trained weights
uv run vmu-ssm-512b/rom/build_rom.py \
  --weights vmu-ssm-512b/ml/out/ssm_weights.bin \
  --out vmu-ssm-512b/rom/out/vmu_ssm.vms

# 4. Run 10/10 golden bit-exact verification (188 SSM steps) + ref_infer.py parity
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py
```
