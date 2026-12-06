# Dreamcast VMU 512-Byte WRAM & Flash ROM Architecture (`vmu-ssm-512b/rom`)

A real, bootable 1998 Sega Dreamcast VMU (`.vms`) binary written in Sanyo LC8670 8-bit assembly (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) executing a genuine 2024 **MinGRU + BitNet b1.58** State-Space Language Model with **zero host-side cheats**.

## Hardware Compliance Summary

| Subsystem | 1998 VMU Hardware Limit | Used by `vmu_ssm.vms` | Enforcement |
| :--- | :--- | :--- | :--- |
| **CPU** | Sanyo LC8670 (8-bit, 600 kHz RC / 6 = 100 kHz cyc) | Real LC8670 opcodes (`MUL`, `LDC`, bitops) | Assembled via `waterbear v0.12.0` |
| **WRAM** | **512 bytes total** (Bank 0: 256B, Bank 1: 256B) | **384 / 512 bytes** (B0=136B, B1=248B, 128B SSM state, 10B stack, 0B VTRBF) | Per-byte read/write tracker in `lc8670_emu.c` |
| **XRAM** | 192 bytes (48×32 1-bit LCD across XBNK 0 & 1 + icons) | 192 bytes + GAME/FLASH icons (XBNK 2) | Hardware XRAM bank mapping (`$180..$1FB`) |
| **Flash ROM** | <= 100 KB (<= 64 KB single-bank `LDC`) | **30,208 bytes (59 VMU blocks)** (kernel 3,800B + `ssm_weights.bin` 21,526B at `$2000`) | Direct 2-cycle `LDC` reads, valid VMS header + CRC-16 (`0xD1A9`) |
| **Audio** | 1-bit Piezo Buzzer (Timer 1 PWM) | Per-char musical pitch blips + completion chime | `T1CNT`/`T1LR`/`T1LC` telemetry logged |
| **Input** | Port 3 active-low buttons (`$14C`) | A=new, B=temp cycle, D-pad=seed ±1/±16 | Edge-triggered `P3` polling |

---

## Complete 512-Byte WRAM Map (Every Byte Accounted For)

### WRAM Bank 0 (`$00..$FF` = 256 bytes) — Control, Model Header, Pointers, Sampler, UI, Stack

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B0_R0..B0_R3` | LC8670 indirect addressing pointers (`@R0/@R1` RAM, `@R2/@R3` SFR/XRAM) |
| `$04..$09` | 6 B | `CFG_L, CFG_D, CFG_D4, CFG_DFF, CFG_DFF4, CFG_V` | Cached model dimensions from `ssm_weights.bin` header |
| `$0A..$0D` | 4 B | `B1_H0, B1_H1, B1_X, B1_TMP` | Dynamic Bank 1 base addresses (`$10`, `$10+D`, `$10+2D`, `$10+3D`) |
| `$0E..$1B` | 14 B | `PTR_VOC, PTR_SIG, PTR_TANH, PTR_EXP, PTR_EMB, PTR_LAY, PTR_LM` | 16-bit Flash ROM pointers (`$2000 + offset`) |
| `$1C..$25` | 10 B | `CUR_PTR, AUX_PTR, WH_PTR, BZ_PTR, BH_PTR` | Active 16-bit ROM matrix/bias cursors |
| `$26..$2B` | 6 B | `SC_Z, SH_Z, SC_H, SH_H, MAT_SC, MAT_SH` | Per-matrix quantization scale (`u8`) and shift (`shift - 8`) |
| `$2C..$34` | 9 B | `CUR_LAYER, CUR_H_BASE, ROW_IDX, ROW_MAX, PRE_Z, PRE_H, GATE_Z, GATE_HT, GATE_H` | Layer loop and fused MinGRU scalar gating state |
| `$35..$38` | 4 B | `MUL_HI1, MUL_LO1, MUL_HI2, MUL_LO2` | Branchless unsigned `MUL` MinGRU gate temporaries |
| `$39..$3F` | 7 B | `DOT_BIAS, DOT_RES, VEC_BASE, VEC_K4, DOT_SIGN, TMP16_L, TMP16_H` | Scaled dot-product & 16-bit scratch registers |
| `$40..$4D` | 14 B | `TOP_TOK[0..3], TOP_LOG[0..3], TOP_W[0..3], TOP_SUM, TOP_THRESH` | Streaming Top-4 logit buffer & exp-weighted sampler (zero V-sized RAM!) |
| `$4E..$51` | 4 B | `CAND_TOK, CAND_LOG, RNG_L, RNG_H` | Top-4 candidate scratch & 16-bit Galois LFSR (`0xB400`) |
| `$52..$5B` | 10 B | `SEED_L/H, TEMP_MUL, CUR_TOK, GEN_STEP, CHAR_COUNT, CUR_COL, CUR_ROW, PREV_P3, ROM_STATUS` | User controls, LCD cursor, generation state |
| `$5C..$5F` | 4 B | `BUZZ_PITCH, GLYPH_IDX, GLYPH_ROW, GLYPH_TMP` | Piezo pitch and 4×6 glyph renderer counters |
| `$60..$7B` | 28 B | `GEN_LOG[0..27]` | Generated token ID trace buffer |
| `$7C..$7F` | 4 B | `DRAW_XADDR, DRAW_XBNK, DRAW_ODD, DRAW_NIB` | XRAM nibble renderer temporaries |
| `$80..$BF` | 64 B | **Hardware Stack** (`SP` init `$7F`, grows upward) | Call frames & saved matrix cursors (observed max depth: 10 bytes!) |
| `$C0..$FF` | 64 B | *Unused / Free Headroom* | 0 bytes touched |

### WRAM Bank 1 (`$00..$FF` = 256 bytes) — Dedicated SSM Neural State & Hot Matvec Engine

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B1_R0..B1_R3` | Bank 1 indirect pointers (`@R0` walks input vector, `@R1` scalar helper) |
| `$04..$0A` | 7 B | `DOT_ACC_L/H, DOT_IDX, DOT_K4, DOT_TRITS, DOT_VAL, DOT_TLEFT` | Hot unrolled 4-trit ternary dot-product loop (zero bank switches per row!) |
| `$0B..$0F` | 5 B | *Reserved Scratch* | 0 bytes touched |
| `$10..$FF` | 240 B | **SSM Neural Vectors** (`3*D + D_ff <= 240`) | Shipped `L=2, D=64, D_ff=48`: `h[0]` `$10..$4F` (64B), `h[1]` `$50..$8F` (64B), `x` `$90..$CF` (64B), `tmp` `$D0..$FF` (48B) — exact 240/240B fit! |

---

## Flash ROM Layout (`0x0000..0xFFFF`, <= 64 KB Single-Bank `LDC`)

| Address Range | Size | Contents |
| :--- | ---: | :--- |
| `$0000..$004F` | 80 B | LC8670 reset vector (`JMPF start`) + all 10 hardware interrupt vectors (`RETI`) |
| `$0200..$027F` | 128 B | Standard Dreamcast VMS Game Header (short/long descriptions, app ID, payload size, CRC-16, 16-color palette) |
| `$0280..$047F` | 512 B | 32×32 16-color Dreamcast Spiral + Neural SSM icon bitmap |
| `$0480..$0ED8` | ~2.6 KB | LC8670 SSM inference engine, 4× unrolled BitNet b1.58 dot-product, branchless `MUL` MinGRU gate, Top-4 LFSR sampler, XRAM 4×6 renderer, T1 piezo buzzer, P3 button controls, 192B 4×6 font |
| `$2000..$FFFF` | <= 56 KB | `ssm_weights.bin` (`VSSM` v1: tiny-BPE vocab, 256B `SIGMOID`/`TANH`/`EXP` LUTs, INT8 embeddings, 2-bit packed ternary layer weights & LM head) |

## Build & Verification Commands

```bash
# 1. Run LC8670 emulator ISA unit tests (assembled with real waterbear)
uv run vmu-ssm-512b/rom/test_emu.py

# 2. Build final .vms ROM from trained weights
uv run vmu-ssm-512b/rom/build_rom.py --weights vmu-ssm-512b/ml/out/ssm_weights.bin --out vmu-ssm-512b/rom/out/vmu_ssm.vms

# 3. Verify 100% bit-exact agreement across all 8 golden cases (172 SSM steps) + ref_infer.py + capture LCD screenshots
uv run --with pillow --with numpy vmu-ssm-512b/rom/verify_golden.py

# 4. Run interactive P3 button & multi-shape tests
uv run vmu-ssm-512b/rom/test_controls.py
```
