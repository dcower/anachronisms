# `r/VMU` — Dreamcast VMU 512-Byte WRAM & Flash ROM Architecture (VSSM v3)

A real, bootable 1998 Sega Dreamcast VMU (`.vms`) binary written in Sanyo LC8670 8-bit assembly (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) running a genuine 2024 **3-Layer MinGRU + Dual-Tile ReLU FFN** State-Space Language Model (`VSSM v3`: 1.58-bit ternary layers + INT4 embeddings & `lm_head`, 147,968 params) trained on 137,444 real human Reddit titles strictly inside **512 bytes of WRAM** and **<= 64 KB single-bank `LDC` Flash ROM** — with **zero host-side cheats**.

## Hardware Compliance Summary (VSSM v3.4 Shipped)

| Subsystem | 1998 VMU Hardware Limit | Used by `vmu_ssm.vms` (`r/VMU v3.4`) | Enforcement |
| :--- | :--- | :--- | :--- |
| **CPU** | Sanyo LC8670 (8-bit, 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked) | Real LC8670 opcodes (`MUL`, `DIV`, `LDC`, bitops) | Assembled via `waterbear v0.12.0` |
| **WRAM** | **512 bytes total** (Bank 0: 256B, Bank 1: 256B) | **469 / 512 bytes** (`B0=221B`, `B1=248B`, **192B 3-layer SSM state**, `SP=10B`, `VTRBF=0B`) | Per-byte read/write tracker in `lc8670_emu.c` |
| **XRAM** | 192 bytes (48×32 1-bit LCD across XBNK 0 & 1 + icons) | 192B LCD (Snoo boot splash + Row 0 Subreddit/Karma bar + Rows 1–4 live title) + GAME/FLASH icons | Hardware XRAM bank mapping (`$180..$1FB`) |
| **Flash ROM** | <= 100 KB (<= 64 KB single-bank `LDC`) | **59,392 bytes (116 VMU blocks)** (kernel `5,255 B` at `$0000..$17FF` + `ssm_weights.bin` `53,244 B` at `$1800`) | Direct 2-cycle `LDC` reads, valid VMS header + CRC-16 (`0x6F7B`) |
| **Audio** | 1-bit Piezo Buzzer (Timer 1 PWM) | Startup chime, per-char clicks, completion chime, ascending 2-tone Upvote chirp | `T1CNT`/`T1LR`/`T1LC` telemetry logged |
| **Input** | Port 3 active-low buttons (`$14C`) | `A`=new post, `B`=cycle subreddit (`r/ASKRED`/`r/AITA`/`r/ELI5`/`r/DADJOK`/`r/ALL`), `Up`=Upvote!, `Down`=temp, `L/R`=seed, `MODE`=splash | Edge-triggered `P3` polling |

---

## Complete 512-Byte WRAM Map (Every Byte Accounted For)

### WRAM Bank 0 (`$00..$FF` = 256 bytes) — System, Config, Top-12 (`u16`), UI, Stack, & Layer 2 State `h[2]`

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B0_R0..B0_R3` | LC8670 indirect pointers (`@R0/@R1` RAM, `@R2/@R3` SFR/XRAM) |
| `$04..$0B` | 8 B | `CFG_L, CFG_D, CFG_D4, CFG_DFF, CFG_DFF4, CFG_V_L, CFG_TOK_B, CFG_TOPK` | Cached VSSM v3 dimensions (`L=3, D=64, D_ff=48, V=448, tok_bytes=8, top_k=12`) |
| `$0C..$0F` | 4 B | `B1_H0, B1_H1, B1_X, B1_TMP` | Dynamic Bank 1 vector base addresses (`$10, $50, $90, $D0`) |
| `$10..$27` | 24 B | `PTR_VOC..PTR_LM, CUR_PTR, AUX_PTR, WH_PTR, BZ_PTR, BH_PTR` | 16-bit Flash ROM section & active matrix cursors (`$1800 + offset`) |
| `$28..$3F` | 24 B | `SC_Z..MAT_SH, CUR_LAYER, CUR_H_BASE, ROW_IDX/MAX, PRE_Z/H, GATE_Z/HT/H, MUL_*, DOT_BIAS/RES, VEC_BASE/K4/BANK` | Layer loop, branchless `MUL` MinGRU gating, Bank-aware matvec args |
| `$40..$4B` | 12 B | `TOP_TOK0[0..11]` | Streaming Top-12 candidate token IDs (**LOW byte**, sorted best-first) |
| `$4C..$57` | 12 B | `TOP_LOG0[0..11]` | Streaming Top-12 candidate logits (INT8, highest-first; 2-pass `LDC` -> 0B `TOP_W`!) |
| `$58..$6F` | 24 B | `TOP_SUM, TOP_THRESH, CAND_TOK/LOG, RNG_L/H, SEED_L/H, TEMP_MUL, SUB_IDX, CUR_TOK, GEN_STEP, CHAR_COUNT, CUR_COL/ROW, PREV_P3, ROM_STATUS, BUZZ_PITCH, GLYPH_*, DRAW_*` | Top-12 LFSR sampler, subreddit/seed/temp state, LCD renderer |
| `$70..$7F` | 16 B | `DRAW_NIB, DOT_SIGN, TMP16_L/H, KARMA_VAL, HDR_INV, B0_DOT_*, K_IDX, K_MAXM1, UPV_FLASH, CFG_VER` | Karma `DIV` counter, Bank-0 `dot_ternary_row_b0` hot vars (Layer 2 `W_o`), Top-K loop counters |
| `$80..$9F` | 32 B | **Hardware Stack** (`SP` init `$7F`, grows upward) | Call frames & saved matrix cursors (observed max depth: **10 bytes**, 22 B safety margin!) |
| `$A0..$A7` | 8 B | `CFG_V_H, CFG_NFFN, CFG_FLAGS, FFN_IDX, CUR_TOK_H, CAND_TOK_H, ROW_IDX_H, CFG_D2` | VSSM v3 16-bit vocab (`V=448`), `n_ffn=2` sequential FFN tile counter, INT4 flags & stride `D/2=32` |
| `$A8..$B3` | 12 B | `TOP_TOK_H0[0..11]` | Streaming Top-12 candidate token IDs (**HIGH byte** for `V <= 512`) |
| `$B4..$BF` | 12 B | *Spare Bank 0 Headroom* | 0 bytes touched |
| `$C0..$FF` | 64 B | **`B0_H2` (`h[2][0..63]`)** | **Layer 2 persistent SSM hidden state** (INT8 Q0.7, read directly by `dot_ternary_row_b0`!) |

### WRAM Bank 1 (`$00..$FF` = 256 bytes) — Dedicated SSM Neural State & Hot Matvec Engine

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B1_R0..B1_R3` | Bank 1 indirect pointers (`@R0` walks input vector, `@R1` scalar helper) |
| `$04..$09` | 6 B | `DOT_ACC_L/H, DOT_IDX, DOT_K4, DOT_TRITS, DOT_VAL` | Hot ternary (`dot_ternary_row`) & INT4 (`dot_int4_row`) dot-product loop (zero bank switches per row!) |
| `$0A..$0F` | 6 B | *Reserved Scratch* | 0 bytes touched |
| `$10..$4F` | 64 B | **`h[0][0..63]`** | **Layer 0 persistent SSM hidden state** (INT8 Q0.7) |
| `$50..$8F` | 64 B | **`h[1][0..63]`** | **Layer 1 persistent SSM hidden state** (INT8 Q0.7) |
| `$90..$CF` | 64 B | **`x[0..63]`** | Current INT4-unpacked token embedding & residual activation vector (halved `>>1` before INT4 `lm_head`) |
| `$D0..$FF` | 48 B | **`tmp[0..47]`** | ReLU FFN hidden activation vector (`D_ff = 48`, **reused across `n_ffn = 2` tiles = 96 FFN neurons/layer with 0B extra WRAM!**) |

---

## Flash ROM Layout (`0x0000..0xFFFF`, <= 64 KB Single-Bank `LDC`)

| Address Range | Size | Contents |
| :--- | ---: | :--- |
| `$0000..$004F` | 80 B | LC8670 reset vector (`JMPF start`) + all 10 hardware interrupt vectors (`RETI`) |
| `$0200..$027F` | 128 B | Standard Dreamcast VMS Game Header (`"r/VMU 512B"`, `"2020s Reddit SSM in 512B VMU RAM"`, CRC-16 `0x6F7B`, palette) |
| `$0280..$047F` | 512 B | 32×32 16-color `r/VMU` Orangered Snoo + Upvote menu icon bitmap |
| `$0480..$1487` | ~4.1 KB | LC8670 VSSM v3 3-layer inference engine (`dot_ternary_row`, `dot_ternary_row_b0`, `dot_int4_row` w/ `MUL`, `halve_x_s7`, `n_ffn=2` loop, branchless `MUL` MinGRU gate, Top-12 `u16` 2-pass LFSR sampler, subreddit/karma header bar, Upvote chirp, blinking cursor, 192B 4×6 font, 192B Snoo boot splash) |
| `$1800..$E7FC` | 53,244 B | `ssm_weights.bin` (`VSSM` v3: 448-token 8B whole-word BPE vocab, `SIGMOID`/`TANH`/`EXP` LUTs, 16B `EMB_LUT` + INT4 embeddings, 3 layers × (`W_z/W_h/W_o` + 2 FFN tiles) ternary, INT4 sign-magnitude `lm_head`) |
