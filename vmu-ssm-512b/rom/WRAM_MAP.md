# `r/VMU` — Dreamcast VMU 512-Byte WRAM & Flash ROM Architecture (VSSM v2)

A real, bootable 1998 Sega Dreamcast VMU (`.vms`) binary written in Sanyo LC8670 8-bit assembly (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) running a genuine 2024 **3-Layer MinGRU + BitNet b1.58** State-Space Language Model trained on real human Reddit titles (`r/AskReddit`, `r/AmItheAsshole`, `r/explainlikeimfive`, `r/dadjokes`) strictly inside **512 bytes of WRAM** and **<= 64 KB single-bank `LDC` Flash ROM** — with **zero host-side cheats**.

## Hardware Compliance Summary (VSSM v2)

| Subsystem | 1998 VMU Hardware Limit | Used by `vmu_ssm.vms` (`r/VMU`) | Enforcement |
| :--- | :--- | :--- | :--- |
| **CPU** | Sanyo LC8670 (8-bit, 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked) | Real LC8670 opcodes (`MUL`, `DIV`, `LDC`, bitops) | Assembled via `waterbear v0.12.0` |
| **WRAM** | **512 bytes total** (Bank 0: 256B, Bank 1: 256B) | **448 / 512 bytes** (`B0=200B`, `B1=248B`, **192B 3-layer SSM state**, `SP=10B`, `VTRBF=0B`) | Per-byte read/write tracker in `lc8670_emu.c` |
| **XRAM** | 192 bytes (48×32 1-bit LCD across XBNK 0 & 1 + icons) | 192B LCD (Boot splash + Row 0 Subreddit/Karma bar + Rows 1–4 live title) + GAME/FLASH icons | Hardware XRAM bank mapping (`$180..$1FB`) |
| **Flash ROM** | <= 100 KB (<= 64 KB single-bank `LDC`) | **46,080 bytes (90 VMU blocks)** (kernel ~4.7 KB + `ssm_weights.bin` ~37.8 KB at `$2000`) | Direct 2-cycle `LDC` reads, valid VMS header + CRC-16 |
| **Audio** | 1-bit Piezo Buzzer (Timer 1 PWM) | Startup chime, per-char clicks, completion chime, ascending 2-tone Upvote chirp | `T1CNT`/`T1LR`/`T1LC` telemetry logged |
| **Input** | Port 3 active-low buttons (`$14C`) | `A`=new post, `B`=cycle subreddit (`r/ASKRED`/`r/AITA`/`r/ELI5`/`r/DADJOK`/`r/ALL`), `Up`=Upvote!, `Down`=temp, `L/R`=seed, `MODE`=splash | Edge-triggered `P3` polling |

---

## Complete 512-Byte WRAM Map (Every Byte Accounted For)

### WRAM Bank 0 (`$00..$FF` = 256 bytes) — System, Config, Top-12 Sampler, UI, Stack, & Layer 2 State `h[2]`

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B0_R0..B0_R3` | LC8670 indirect pointers (`@R0/@R1` RAM, `@R2/@R3` SFR/XRAM) |
| `$04..$0B` | 8 B | `CFG_L, CFG_D, CFG_D4, CFG_DFF, CFG_DFF4, CFG_V, CFG_TOK_B, CFG_TOPK` | Cached VSSM v2 dimensions (`L=3, D=64, D_ff=48, V=255, tok_bytes=6, top_k=12`) |
| `$0C..$0F` | 4 B | `B1_H0, B1_H1, B1_X, B1_TMP` | Dynamic Bank 1 vector base addresses (`$10, $50, $90, $D0`) |
| `$10..$27` | 24 B | `PTR_VOC..PTR_LM, CUR_PTR, AUX_PTR, WH_PTR, BZ_PTR, BH_PTR` | 16-bit Flash ROM section & active matrix cursors (`$2000 + offset`) |
| `$28..$3F` | 24 B | `SC_Z..MAT_SH, CUR_LAYER, CUR_H_BASE, ROW_IDX/MAX, PRE_Z/H, GATE_Z/HT/H, MUL_*, DOT_BIAS/RES, VEC_BASE/K4/BANK` | Layer loop, branchless `MUL` MinGRU gating, Bank-aware matvec args |
| `$40..$4B` | 12 B | `TOP_TOK[0..11]` | Streaming Top-12 candidate token IDs (sorted best-first, lower tok wins ties) |
| `$4C..$57` | 12 B | `TOP_LOG[0..11]` | Streaming Top-12 candidate logits (INT8, highest-first; 2-pass `LDC` -> 0B `TOP_W`!) |
| `$58..$6F` | 24 B | `TOP_SUM, TOP_THRESH, CAND_TOK/LOG, RNG_L/H, SEED_L/H, TEMP_MUL, SUB_IDX, CUR_TOK, GEN_STEP, CHAR_COUNT, CUR_COL/ROW, PREV_P3, ROM_STATUS, BUZZ_PITCH, GLYPH_*, DRAW_*` | Top-12 LFSR sampler, subreddit/seed/temp state, LCD renderer |
| `$70..$7E` | 15 B | `DRAW_NIB, DOT_SIGN, TMP16_L/H, KARMA_VAL, HDR_INV, B0_DOT_*, K_IDX, K_MAXM1, UPV_FLASH` | Karma counter, Bank-0 `dot_ternary_row_b0` hot vars (for Layer 2 `W_o`), Top-K loop counters |
| `$7F` | 1 B | *Spare* | 0 bytes touched |
| `$80..$BF` | 64 B | **Hardware Stack** (`SP` init `$7F`, grows upward) | Call frames & saved matrix cursors (observed max depth: 10 bytes!) |
| `$C0..$FF` | 64 B | **`B0_H2` (`h[2][0..63]`)** | **Layer 2 persistent SSM hidden state** (INT8 Q0.7, read directly by `dot_ternary_row_b0`!) |

### WRAM Bank 1 (`$00..$FF` = 256 bytes) — Dedicated SSM Neural State & Hot Matvec Engine

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B1_R0..B1_R3` | Bank 1 indirect pointers (`@R0` walks input vector, `@R1` scalar helper) |
| `$04..$09` | 6 B | `DOT_ACC_L/H, DOT_IDX, DOT_K4, DOT_TRITS, DOT_VAL` | Hot 4× unrolled ternary dot-product loop (zero bank switches per row!) |
| `$0A..$0F` | 6 B | *Reserved Scratch* | 0 bytes touched |
| `$10..$4F` | 64 B | **`h[0][0..63]`** | **Layer 0 persistent SSM hidden state** (INT8 Q0.7) |
| `$50..$8F` | 64 B | **`h[1][0..63]`** | **Layer 1 persistent SSM hidden state** (INT8 Q0.7) |
| `$90..$CF` | 64 B | **`x[0..63]`** | Current token embedding & residual activation vector (INT8 Q0.7) |
| `$D0..$FF` | 48 B | **`tmp[0..47]`** | ReLU FFN hidden activation vector (`D_ff = 48`) |

---

## Flash ROM Layout (`0x0000..0xFFFF`, <= 64 KB Single-Bank `LDC`)

| Address Range | Size | Contents |
| :--- | ---: | :--- |
| `$0000..$004F` | 80 B | LC8670 reset vector (`JMPF start`) + all 10 hardware interrupt vectors (`RETI`) |
| `$0200..$027F` | 128 B | Standard Dreamcast VMS Game Header (`"r/VMU 512B"`, `"2020s Reddit SSM in 512B VMU RAM"`, CRC-16, palette) |
| `$0280..$047F` | 512 B | 32×32 16-color `r/VMU` Orangered Snoo + Upvote menu icon bitmap |
| `$0480..$1286` | ~3.6 KB | LC8670 VSSM v2 3-layer inference engine (`dot_ternary_row` + `dot_ternary_row_b0`), branchless `MUL` MinGRU gate, Top-12 2-pass LFSR sampler, subreddit/karma header bar (`DIV`), Upvote chirp, blinking cursor, 192B 4×6 font, 192B Snoo boot splash |
| `$2000..$FFFF` | <= 56 KB | `ssm_weights.bin` (`VSSM` v2: 255-token 6B BPE vocab, `SIGMOID`/`TANH`/`EXP` LUTs, INT8 embeddings, 3 layers + LM head BitNet b1.58 ternary weights) |
