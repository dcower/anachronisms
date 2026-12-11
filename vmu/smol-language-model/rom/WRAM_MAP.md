# `r/VMU` — Dreamcast VMU 512-Byte WRAM & Flash ROM Architecture (VSSM v4.0)

A real, bootable 1998 Sega Dreamcast VMU (`.vms`) binary written in Sanyo LC8670 8-bit assembly (`vmu_ssm.asm`, assembled via `waterbear v0.12.0`) running a genuine **3-Layer ALL-INT4 MinGRU + Dual-Tile SiLU4 FFN** State-Space Language Model (`VSSM v4.0`: weight-tied INT4 embeddings & per-row-scaled `lm_head`, scale-folded dynamic L1 Pre-Norm, Flash-fetched `k=3` causal depthwise conv, diagonal state feedback, `CUR_COL`/`CUR_ROW` 2D cursor embeddings, and optional 4×12 decode guard + 4-token BPE repetition penalty) strictly inside **512 bytes of WRAM (`0 B VTRBF`)** and **<= 64 KB single-bank `LDC` Flash ROM** — with **zero host-side cheats**.

## Hardware Compliance Summary (VSSM v4.0)

| Subsystem | 1998 VMU Hardware Limit | Used by `vmu_ssm.vms` (`r/VMU v4.0`) | Enforcement |
| :--- | :--- | :--- | :--- |
| **CPU** | Sanyo LC8670 (8-bit, 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked) | Real LC8670 opcodes (`MUL`, `DIV`, `LDC`, bitops); **`3.79M cyc/tok`** via lossless sign-magnitude pre-packing (`-22%` vs initial `v4`!) | Assembled via `waterbear v0.12.0` |
| **WRAM** | **512 bytes total** (Bank 0: 256B, Bank 1: 256B) | **489–491 / 512 bytes** (`B0=233–235B`, `B1=256B`, **192B 3-layer SSM state**, `SP=13B`, **`VTRBF=0B`**) | Per-byte read/write tracker in `lc8670_emu.c` & `web/lc8670.js` |
| **XRAM** | 192 bytes (48×32 1-bit LCD across XBNK 0 & 1 + icons) | 192B LCD (Snoo boot splash + Row 0 Subreddit/Karma bar + Rows 1–4 live title w/ 6-scanline auto-scroll, NO row-31 status bar) + GAME/FLASH icons | Hardware XRAM bank mapping (`$180..$1FB`) |
| **Flash ROM** | <= 100 KB (<= 64 KB single-bank `LDC`) | **65,536 bytes (128 VMU blocks)** (assets `$0050..$01FC` + VMS header/icon `$0200..$047F` + kernel **`5,744 B`** at `$0480..$166F` + `ssm_weights.bin` **`59,339 B`** `CRC-16=0x6D1B` at `$1800..$FFCA`) | Direct 2-cycle `LDC` reads, valid VMS header + CRC-16 (`0xC8DA`) |
| **Audio** | 1-bit Piezo Buzzer (Timer 1 PWM) | Startup chime, per-char clicks, completion chime, ascending 2-tone Upvote chirp | `T1CNT`/`T1LR`/`T1LC` telemetry logged |
| **Input** | Port 3 active-low buttons (`$14C`) | `A`=new post, `B`=cycle subreddit (`r/ASKRED`/`r/AITA`/`r/ELI5`/`r/DADJOK`/`r/ALL`), `Up`=Upvote!, `Down`=temp (`T=0.5/0.25/1.0/greedy`), `L/R`=seed, `MODE`=splash | Edge-triggered `P3` polling |

---

## Complete 512-Byte WRAM Map (Every Byte Accounted For)

### WRAM Bank 0 (`$00..$FF` = 256 bytes) — System, Config, Top-12 (`u16`), UI, Stack, v4 State, & Layer 2 State `h[2]`

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$03` | 4 B | `B0_R0..B0_R3` | LC8670 indirect pointers (`@R0/@R1` RAM, `@R2/@R3` SFR/XRAM) |
| `$04..$0B` | 8 B | `CFG_L, CFG_D, CFG_D4, CFG_DFF, CFG_DFF4, CFG_V_L, CFG_TOK_B, CFG_TOPK` | Cached VSSM v4 dimensions (`L=3, D=64, D_ff=48, V=448, tok_bytes=8, top_k=12`) |
| `$0C..$0F` | 4 B | `B1_H0, B1_H1, B1_X, B1_TMP` | Dynamic Bank 1 vector base addresses (`$10, $50, $90, $D0`) |
| `$10..$27` | 24 B | `PTR_VOC..PTR_LM, CUR_PTR, AUX_PTR, WH_PTR, BZ_PTR, BH_PTR` | 16-bit Flash ROM section & active matrix cursors (`$1800 + offset`) |
| `$28..$3F` | 24 B | `SC_Z..MAT_SH, CUR_LAYER, CUR_H_BASE, ROW_IDX/MAX, PRE_Z/H, GATE_Z/HT/H, MUL_*, DOT_BIAS/RES, VEC_BASE/K4/BANK` | Layer loop, branchless `MUL` MinGRU gating, Bank-aware matvec args |
| `$40..$4B` | 12 B | `TOP_TOK0[0..11]` | Streaming Top-12 candidate token IDs (**LOW byte**, sorted best-first) |
| `$4C..$57` | 12 B | `TOP_LOG0[0..11]` | Streaming Top-12 candidate logits (INT8, highest-first; `-128` unfilled sentinel; 2-pass `LDC` -> 0B `TOP_W`!) |
| `$58..$6F` | 24 B | `TOP_SUM, TOP_THRESH, CAND_TOK/LOG, RNG_L/H, SEED_L/H, TEMP_MUL, SUB_IDX, CUR_TOK, GEN_STEP, CHAR_COUNT, CUR_COL/ROW, PREV_P3, ROM_STATUS, BUZZ_PITCH, GLYPH_*, DRAW_*` | Top-12 LFSR sampler, subreddit/seed/temp state, LCD renderer |
| `$70..$7F` | 16 B | `DRAW_NIB, DOT_SIGN, TMP16_L/H, KARMA_VAL, HDR_INV, B0_DOT_*, K_IDX, K_MAXM1, UPV_FLASH, CFG_VER` | Karma `DIV` counter, Bank-0 `dot_int4_row_b0_v4` hot vars (Layer 2 `W_o`), Top-K loop counters |
| `$80..$9F` | 32 B | **Hardware Stack** (`SP` init `$7F`, grows upward) | Call frames & saved matrix cursors (observed max depth: **13 bytes**, 19 B safety margin!) |
| `$A0..$A7` | 8 B | `CFG_V_H, CFG_NFFN, CFG_FLAGS, FFN_IDX, CUR_TOK_H, CAND_TOK_H, ROW_IDX_H, CFG_D2` | VSSM v4 16-bit vocab (`V=448`), `n_ffn=2` sequential FFN tile counter, `flags=0xFF`, INT4 stride `D/2=32` |
| `$A8..$B3` | 12 B | `TOP_TOK_H0[0..11]` | Streaming Top-12 candidate token IDs (**HIGH byte** for `V <= 512`) |
| `$B4..$BF` | 12 B | `CFG_FLAGS2, CFG_DECODE, PTR_EXT_L/H, NORM_G, HIST_LEN, HIST_HI, HIST_L0..3, CFG_DFF2` | VSSM v4 config (`flags2=0x36`, `decode_cfg`), `off_extra` pointer, dynamic L1 Pre-Norm gain `g` (Q2.6), **shared 4-token history ring** (feeds both `k=3` Flash conv & 4-tok BPE rep penalty!), INT4 FFN stride `D_ff/2=24` |
| `$C0..$FF` | 64 B | **`B0_H2` (`h[2][0..63]`)** | **Layer 2 persistent SSM hidden state** (INT8 Q0.7, packed/unpacked losslessly in-place for `dot_int4_row_b0_v4`!) |

### WRAM Bank 1 (`$00..$FF` = 256 bytes) — Dedicated SSM Neural State & Pre-Packed INT4 Engine

| Address Range | Size | Symbol(s) | Purpose |
| :--- | ---: | :--- | :--- |
| `$00..$01` | 2 B | `B1_R0, B1_R1` | Bank 1 indirect pointers (`@R0` walks input vector, `@R1` walks `SM_LSB0..7` / scalar helper) |
| `$02..$07` | 6 B | `DOT_ACC_L/H, DOT_IDX, DOT_K4, DOT_TRITS, DOT_VAL` | Hot pre-packed INT4 (`dot_int4_row_v4`) dot-product loop (zero bank switches per row, short `dbnz` 122B loop!) |
| `$08..$0F` | 8 B | **`SM_LSB0..SM_LSB7`** | **Lossless sign-magnitude LSB buffer** (stores 64 discarded LSBs while `vec[k]` is packed in-place as `(sign<<7) \| (\|v\|>>1)` during INT4 matmuls, then restores `vec[k]` bit-identically across full `[-128..+127]`!) |
| `$10..$4F` | 64 B | **`h[0][0..63]`** | **Layer 0 persistent SSM hidden state** (INT8 Q0.7) |
| `$50..$8F` | 64 B | **`h[1][0..63]`** | **Layer 1 persistent SSM hidden state** (INT8 Q0.7) |
| `$90..$CF` | 64 B | **`x[0..63]`** | Current weight-tied INT4 token embedding + `k=3` Flash conv + 2D cursor pos emb & residual activation vector |
| `$D0..$FF` | 48 B | **`tmp[0..47]`** | `SiLU4` `ACT_LUT` FFN hidden activation vector (`D_ff = 48`, **reused across `n_ffn = 2` tiles = 96 FFN neurons/layer with 0B extra WRAM!**) |

---

## Flash ROM Layout (`0x0000..0xFFFF`, 65,536 B Single-Bank `LDC`)

| Address Range | Size | Contents |
| :--- | ---: | :--- |
| `$0000..$004F` | 80 B | LC8670 reset vector (`JMPF start`) + all 10 hardware interrupt vectors (`RETI`) |
| `$0050..$01FC` | 429 B | Static ROM assets relocated to free vector gap (`SUB_START_TOKS`, `SUB_LABELS`, 192B `FONT_4X6`, 192B `SPLASH_48X32`) |
| `$0200..$027F` | 128 B | Standard Dreamcast VMS Game Header (`"r/VMU 512B"`, `"2020s Reddit SSM in 512B VMU RAM"`, CRC-16 `0xC8DA`, palette) |
| `$0280..$047F` | 512 B | 32×32 16-color `r/VMU` Orangered Snoo + Upvote menu icon bitmap |
| `$0480..$166F` | ~4.6 KB (`5,744 B` total kernel+assets+hdr) | LC8670 VSSM v4.0 ALL-INT4 inference kernel (`pack_vec_sm_b1`/`b0`, `dot_int4_row_v4`/`b0_v4`, scale-folded dynamic L1 Pre-Norm, `k=3` Flash conv, diagonal state feedback, `CUR_COL`/`CUR_ROW` pos emb, per-row `lm_head`, `decode_cfg` 4×12 guard + 4-tok rep penalty, Top-12 `u16` 2-pass LFSR sampler, 6-scanline XRAM auto-scroll, piezo audio, P3 controls) — **400 B free below `$1800`!** |
| `$1800..$FFCA` | 59,339 B | `ssm_weights.bin` (`VSSM` v4: 448-token 8B whole-word BPE vocab, `SIGMOID`/`TANH`/`EXP`/`INV_NORM`/`SiLU4` LUTs, 16B `EMB_LUT`, 3 ALL-INT4 layers × (`W_z/W_h/diag_fb/W_o` + 2 FFN tiles), weight-tied INT4 `lm_head` w/ per-row `scale_u8`, `conv_w1/w2`, `pos_lut` + 12 col + 4 row INT4 pos embs) |
