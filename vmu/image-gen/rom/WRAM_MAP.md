# `CAT512` — Dreamcast VMU 512-Byte WRAM & Flash ROM Architecture (`VCAT` v1)

A real, bootable 1998 Sega Dreamcast VMU (`.vms`) binary written in Sanyo LC8670 8-bit assembly (`vmu_cats.asm`, assembled via `waterbear v0.12.0`) running a genuine **24-Token VQ-Tile 3-Layer 1.58-Bit MinGRU + Multi-Tile ReLU FFN** Persian Cat Generator strictly inside **512 bytes of WRAM** and **<= 64 KB single-bank `LDC` Flash ROM** — with zero host-side shortcuts.

## Hardware Budget Summary

| Subsystem | 1998 VMU Hardware Limit | Used by `vmu_cats.vms` (`CAT512`) | Enforcement |
| :--- | :--- | :--- | :--- |
| **CPU** | Sanyo LC8670 (8-bit, 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked) | Real LC8670 opcodes (`MUL`, `LDC`, bitops) | Assembled via `waterbear v0.12.0` |
| **WRAM** | **512 bytes total** (Bank 0: 256 B, Bank 1: 256 B) | **466 / 512 bytes** (`B0=218 B`, `B1=248 B`, **192 B 3-layer MinGRU state**, `SP=12 B`, `VTRBF=0 B`) | Per-byte read/write tracker in `lc8670_emu.c` |
| **XRAM** | 192 bytes (`48×32` 1-bit LCD across XBNK 0 & 1 + Bank 2 icons) | Full `48×32` (`6×4` grid of `8×8` tiles) Persian cat portrait + `GAME`/`FLSH` hardware icons | Direct XRAM bank-gap tile blitter (`$180..$1FB`) |
| **Flash ROM** | <= 64 KB single-bank `LDC` | **51,712 bytes (101 VMU blocks)** (`kernel=5,227 B` at `$0000..$17FF` + `vmu_cats.bin=45,224 B` at `$1800`) | Direct 2-cycle `LDC` reads, valid VMS header + CRC-16 (`0x82EB`) |
| **Audio** | 1-bit Piezo Buzzer (Timer 1 PWM) | Startup chime, per-tile ascending ticks, completion chime, HUD toggle chirp | `T1CNT`/`T1LR`/`T1LC` telemetry logged |
| **Input** | Port 3 active-low buttons (`$14C`) | `A`=new cat, `B`=cycle coat (`ANY/WHT/GNG/SLV/BLK/CAL`), `Up`=toggle `COAT SEED TEMP` overlay, `Down`=temp, `L/R`=seed, `MODE`=splash | Edge-triggered `P3` polling |

---

## Complete 512-Byte WRAM Map

### WRAM Bank 0 (`$00..$FF` = 256 bytes) — System, Config, Top-12 (`u8`), UI, Stack, & Layer 2 State `h[2]`

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B0_R0..B0_R3` | LC8670 indirect pointers (`@R0/@R1` RAM, `@R2/@R3` SFR/XRAM) |
| `$04..$0B` | 8 B | `CFG_L, CFG_D, CFG_D4, CFG_DFF, CFG_DFF4, CFG_V_L, CFG_NPOS, CFG_TOPK` | Cached VCAT v1 dimensions (`L=3, D=64, D_ff=48, V=264, n_pos=24, top_k=12`) |
| `$0C..$0F` | 4 B | `B1_H0, B1_H1, B1_X, B1_TMP` | Dynamic Bank 1 vector base addresses (`$10, $50, $90, $D0`) |
| `$10..$27` | 24 B | `PTR_CB..PTR_LM, CUR_PTR, AUX_PTR, WH_PTR, BZ_PTR, BH_PTR` | 16-bit Flash ROM section & active matrix cursors (`$1800 + offset`) |
| `$28..$3F` | 24 B | `SC_Z..MAT_SH, CUR_LAYER, CUR_H_BASE, ROW_IDX/MAX, PRE_Z/H, GATE_*, MUL_*, DOT_BIAS/RES, VEC_*` | Layer loop, branchless `MUL` MinGRU gating, Bank-aware matvec args |
| `$40..$4B` | 12 B | `TOP_TOK0[0..11]` | Streaming Top-12 candidate tile IDs (`u8` `0..255`, sorted best-first) |
| `$4C..$57` | 12 B | `TOP_LOG0[0..11]` | Streaming Top-12 candidate logits (INT8, highest-first; 2-pass `LDC` -> 0 B `TOP_W`) |
| `$58..$6F` | 24 B | `TOP_SUM, TOP_THRESH, CAND_TOK/LOG, RNG_L/H, SEED_L/H, TEMP_MUL, COAT_IDX, CUR_TOK, TILE_POS/ROW/COL, CUR_ROW, PREV_P3, ROM_STATUS, BUZZ_PITCH, GLYPH_*, DRAW_*` | Top-12 LFSR sampler, coat/seed/temp state, tile blitter & HUD overlay |
| `$70..$7F` | 16 B | `DRAW_NIB, DOT_SIGN, TMP16_L/H, HUD_ON, HDR_INV, B0_DOT_*, K_IDX, K_MAXM1, CFG_MT_L/H` | Bank-0 `dot_ternary_row_b0` hot vars (Layer 2 `W_o`), Top-K counters, `M_tiles=256` |
| `$80..$9F` | 32 B | **Hardware Stack** (`SP` init `$7F`, grows upward) | Call frames & saved matrix cursors (observed max depth: **12 bytes**, 20 B headroom) |
| `$A0..$A8` | 9 B | `CFG_V_H, CFG_NFFN, CFG_FLAGS, FFN_IDX, CUR_TOK_H, ROW_IDX_H, PTR_POS_L/H, CFG_D2` | VCAT v1 extended config (`V=264`, `n_ffn`, `flags=$07`, `PTR_POS`, `D/2=32`) |
| `$A9..$AE` | 6 B | `TILE_BUF0[0..5]` | Top-row (`p=0..5`) tile cache so toggling the `Up` HUD overlay OFF restores every pixel cleanly |
| `$AF..$BF` | 17 B | *Spare Bank 0 Headroom* | 0 bytes touched |
| `$C0..$FF` | 64 B | **`B0_H2` (`h[2][0..63]`)** | **Layer 2 persistent MinGRU hidden state** (INT8 Q0.7, read directly by `dot_ternary_row_b0`) |

### WRAM Bank 1 (`$00..$FF` = 256 bytes) — Dedicated Neural State & Hot Matvec Engine

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B1_R0..B1_R3` | Bank 1 indirect pointers (`@R0` walks input vector, `@R1` scalar helper) |
| `$04..$09` | 6 B | `DOT_ACC_L/H, DOT_IDX, DOT_K4, DOT_TRITS, DOT_VAL` | Hot ternary (`dot_ternary_row`) & INT4 (`dot_int4_row`) dot-product loop (zero bank switches per row) |
| `$0A..$0F` | 6 B | *Reserved Scratch* | 0 bytes touched |
| `$10..$4F` | 64 B | **`h[0][0..63]`** | **Layer 0 persistent MinGRU hidden state** (INT8 Q0.7) |
| `$50..$8F` | 64 B | **`h[1][0..63]`** | **Layer 1 persistent MinGRU hidden state** (INT8 Q0.7) |
| `$90..$CF` | 64 B | **`x[0..63]`** | Unpacked INT4 token + spatial position embedding & residual activations (halved `>>1` before INT4 `lm_head`) |
| `$D0..$FF` | 48 B | **`tmp[0..47]`** | ReLU FFN hidden activation vector (`D_ff = 48`, reused across `n_ffn` tiles with 0 B extra WRAM) |

---

## Flash ROM Layout (`0x0000..0xFFFF`, <= 64 KB Single-Bank `LDC`)

| Address Range | Size | Contents |
| :--- | ---: | :--- |
| `$0000..$004F` | 80 B | LC8670 reset vector (`JMPF start`) + all 10 hardware interrupt vectors (`RETI`) |
| `$0200..$027F` | 128 B | Standard Dreamcast VMS Game Header (`"VMU CAT512"`, `"512B VMU Persian Cat Generator"`, CRC-16, 16-color ARGB4444 icon palette) |
| `$0280..$047F` | 512 B | 32×32 16-color fluffy Persian cat Dreamcast menu icon |
| `$0480..$146B` | ~4.1 KB | LC8670 VCAT v1 3-layer inference engine (`load_embedding` + `add_pos_embedding`, `dot_ternary_row`, `dot_ternary_row_b0`, `dot_int4_row` w/ `MUL`, `halve_x_s7`, `n_ffn` tiled ReLU FFN, branchless `MUL` MinGRU gate, Top-12 2-pass LFSR sampler, `8×8` XRAM tile blitter, toggleable `COAT SEED TEMP` overlay, 4×6 font, Persian cat boot splash) |
| `$1800..` | <= 59.4 KB | `vmu_cats.bin` (`VCAT` v1: `256×8 B` 1-bit tile codebook, `SIGMOID`/`TANH`/`EXP` LUTs, `EMB_LUT` + INT4 token embeddings, `POS_LUT` + 24-position INT4 spatial embeddings, 3 ternary MinGRU+FFN layers, INT4 sign-magnitude `M=256` `lm_head`) |
