# `TRTL` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@turtle-ml` (`snes-ai-turtle/ml/`) and `@turtle-rom` (`snes-ai-turtle/rom/`) for the **1993 SNES + SuperFX (GSU-2) Live Turtle / Vector Drawing Bytecode Coder** (`snes-ai-turtle`).

The **ENTIRE** binary (`turtle_llm.bin` = `43,938 B < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during both LLM code generation and live Turtle/Vector execution!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-turtle/rom/src/gsu_turtle.asm`) and the pure-integer Python reference (`snes-ai-turtle/ml/ref_turtle.py`) MUST implement every equation, rounding rule, wrap, clamp, clip, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `turtle_llm.bin` are **little-endian**.

---

## 2. Mode 3 Canvas & Palettes

- **Native Resolution**: `W = 160`, `H = 128` (`20,480` pixels, row-major `idx = y * 160 + x`, `0 <= x < 160`, `0 <= y < 128`).
  - Hardware 8bpp Mode 3 (`SCBR=$01`, 20×16 = 320 tiles = `20,480 B` in Cart SRAM), plotted 1×1 natively via GSU-2 `PLOT`.
  - Before executing any program, the canvas is cleared to palette index **`7`** (`PALETTES[prompt][7]` = per-prompt atmospheric sky/paper backdrop).
- **CGRAM Palette Reservation** (`PALETTES[prompt][0..15]`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` outer SNES screen backdrop behind BG2 HUD, shared across all prompts)
  - `1 = 0x7FFF` (`#F8F8F8` BG2 HUD white)
  - `2 = 0x273F` (`#F8C848` BG2 HUD gold)
  - `3 = 0x45EE` (`#707888` BG2 HUD muted gray)
  - `4 = 0x7F64` (`#20E8F8` BG2 HUD cyan accent)
  - `5 = 0x2F47` (`#38D058` BG2 HUD emerald accent)
  - `6 = 0x2908` (`#404050` BG2 HUD frame border)
  - `7` = **Per-prompt canvas clear / sky background** (`CASTLE` twilight blue, `TREE` meadow dusk, `ROCKET` deep space indigo, `FLOWER` botanical teal, `CAT` cozy plum, `MANDALA` cosmic obsidian)
  - `8..15` = **Per-prompt 8 semantic drawing colors** (`COL_0..COL_7` -> plots palette index `8 + col_idx`).
  - `128..143` = Hardware OAM glowing turtle/pen cursor sprite (managed by ROM/65C816; never written into the `160×128` SRAM canvas).
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `20,480`-byte `uint8` row-major array `[fb[y * 160 + x] for y in range(128) for x in range(160)]` of Mode 3 palette indices (values strictly in `{7, 8..15}`).

---

## 3. Engine B: Live Turtle / Vector Bytecode ISA (`M_out = 50` Opcodes)

### 3.1 Turtle VM State (Initialized Before Every Program)

- `x_fp = 80 << 6` (`5120`, signed `int16` **Q10.6**, `64` subpixels per pixel)
- `y_fp = 64 << 6` (`4096`, signed `int16` **Q10.6**)
- `ang = 0` (`uint8` in `0..23`, `15°` clockwise increments; `0 = UP`, `6 = RIGHT`, `12 = DOWN`, `18 = LEFT`)
- `col_idx = 0` (`uint8` in `0..7`, plots CGRAM index `8 + col_idx`)
- **State Stack** (4-deep): `stack[0..3]` holding `(x_fp, y_fp, ang, col_idx)`, stack pointer `sp = 0`.
  - `PUSH`: if `sp < 4`: `stack[sp] = (x_fp, y_fp, ang, col_idx); sp += 1` (else no-op).
  - `POP`: if `sp > 0`: `sp -= 1; (x_fp, y_fp, ang, col_idx) = stack[sp]` (else no-op).
- **1-Deep Loop Register**: `loop_active = 0`, `loop_start_pc = 0`, `loop_rem = 0`.
- **Execution Cap**: `MAX_VM_STEPS = 512` (every executed opcode increments `vm_steps` by 1; halt cleanly at `HALT`, `pc >= prog_len`, or `vm_steps >= 512`).

### 3.2 Pixel Conversion & Motion Equations

- Pixel coordinate from `(x_fp, y_fp)`:
  ```python
  px = (x_fp + 32) >> 6   # signed arithmetic right shift (Q10.6 rounded to nearest)
  py = (y_fp + 32) >> 6
  ```
- Direction LUTs (`24` entries each, signed `int8` in `[-64, +64]`):
  ```python
  DX_Q6[a] = round(64.0 * math.sin(2.0 * math.pi * a / 24.0))
  DY_Q6[a] = round(-64.0 * math.cos(2.0 * math.pi * a / 24.0))
  ```
  *(Exact zero-drift closure for 3-, 4-, 6-, 8-, 12-, and 24-fold regular geometry!)*
- Move by `dist` pixels (`dist in {4, 8, 16, 24, 32}`):
  ```python
  x0 = (x_fp + 32) >> 6
  y0 = (y_fp + 32) >> 6
  x_fp = to_i16(x_fp + dist * DX_Q6[ang])
  y_fp = to_i16(y_fp + dist * DY_Q6[ang])
  x1 = (x_fp + 32) >> 6
  y1 = (y_fp + 32) >> 6
  ```
  - `FWD_dist` draws `draw_line(x0, y0, x1, y1, 8 + col_idx)`; `JMP_dist` only updates `(x_fp, y_fp)`.

### 3.3 Exact Bit-Exact Rasterization Primitives

1. **`plot_clipped(x, y, col)`**:
   - If `0 <= x < 160` and `0 <= y < 128`: `fb[y * 160 + x] = col`.
2. **`hline(x0, x1, y, col)`**:
   - If `y < 0` or `y >= 128` or `x1 < 0` or `x0 >= 160` or `x0 > x1`: return.
   - `xa = max(0, x0)`, `xb = min(159, x1)`.
   - For `x = xa .. xb` inclusive: `fb[y * 160 + x] = col`.
3. **`draw_line(x0, y0, x1, y1, col)`** (standard integer Bresenham):
   ```python
   dx = abs(x1 - x0)
   sx = 1 if x0 < x1 else -1
   dy = -abs(y1 - y0)
   sy = 1 if y0 < y1 else -1
   err = dx + dy
   x, y = x0, y0
   while True:
       plot_clipped(x, y, col)
       if x == x1 and y == y1:
           break
       e2 = err << 1
       if e2 >= dy:
           err += dy
           x += sx
       if e2 <= dx:
           err += dx
           y += sy
   ```
4. **`draw_circ(cx, cy, r, col)`** (integer midpoint circle, `r in {6, 12, 20}`):
   ```python
   x = r
   y = 0
   d = 1 - r
   while x >= y:
       plot_clipped(cx + x, cy + y, col)
       plot_clipped(cx - x, cy + y, col)
       plot_clipped(cx + x, cy - y, col)
       plot_clipped(cx - x, cy - y, col)
       plot_clipped(cx + y, cy + x, col)
       plot_clipped(cx - y, cy + x, col)
       plot_clipped(cx + y, cy - x, col)
       plot_clipped(cx - y, cy - x, col)
       y += 1
       if d < 0:
           d += (y << 1) + 1
       else:
           x -= 1
           d += ((y - x) << 1) + 1
   ```
5. **`draw_disc(cx, cy, r, col)`** (midpoint circle horizontal span fill, `r in {4, 8, 14}`):
   ```python
   x = r
   y = 0
   d = 1 - r
   while x >= y:
       hline(cx - x, cx + x, cy + y, col)
       hline(cx - x, cx + x, cy - y, col)
       hline(cx - y, cx + y, cy + x, col)
       hline(cx - y, cx + y, cy - x, col)
       y += 1
       if d < 0:
           d += (y << 1) + 1
       else:
           x -= 1
           d += ((y - x) << 1) + 1
   ```
6. **`draw_rect(cx, cy, w, h, col)`** (filled axis-aligned rectangle centered at `(cx, cy)`):
   ```python
   x0 = cx - (w >> 1)
   x1 = x0 + w - 1
   y0 = cy - (h >> 1)
   for row in range(h):
       hline(x0, x1, y0 + row, col)
   ```
   - `RECT_12`: `w = 12, h = 12` (`[cx-6..cx+5] × [cy-6..cy+5]`)
   - `RECT_20`: `w = 20, h = 20` (`[cx-10..cx+9] × [cy-10..cy+9]`)
   - `RECT_32`: `w = 32, h = 24` (`[cx-16..cx+15] × [cy-12..cy+11]`)
7. **`draw_tri(cx, cy, h, col)`** (filled upright 45° isosceles triangle centered at `(cx, cy)`, zero multiply/divide!):
   ```python
   y0 = cy - (h >> 1)
   for row in range(h):
       hline(cx - row, cx + row, y0 + row, col)
   ```
   - `TRI_14`: `h = 8` (`row = 0..7`, `hline(cx-row, cx+row, cy-4+row)`, 15×8 px)
   - `TRI_24`: `h = 13` (`row = 0..12`, `hline(cx-row, cx+row, cy-6+row)`, 25×13 px)

*(Note: All primitives `CIRC_*`, `DISC_*`, `RECT_*`, `TRI_*` draw centered at current pixel `(cx, cy) = ((x_fp + 32) >> 6, (y_fp + 32) >> 6)` and do NOT modify `(x_fp, y_fp, ang)`.)*

### 3.4 Complete 50-Opcode Table (`0..49`)

| Opcode | Mnemonic | Exact Semantics |
|---:|---|---|
| `0..4` | `FWD_4, FWD_8, FWD_16, FWD_24, FWD_32` | Move forward `{4, 8, 16, 24, 32}` px & draw Bresenham line |
| `5..8` | `JMP_4, JMP_8, JMP_16, JMP_24` | Move forward `{4, 8, 16, 24}` px (pen up, no draw) |
| `9..14` | `TR_15, TR_30, TR_45, TR_60, TR_90, TR_120` | `ang = (ang + {1, 2, 3, 4, 6, 8}) % 24` |
| `15..20` | `TL_15, TL_30, TL_45, TL_60, TL_90, TL_120` | `ang = (ang + {23, 22, 21, 20, 18, 16}) % 24` |
| `21` | `HOME` | `x_fp = 5120; y_fp = 4096; ang = 0` (`col_idx` unchanged) |
| `22` | `PUSH` | Push `(x_fp, y_fp, ang, col_idx)` if `sp < 4` |
| `23` | `POP` | Pop `(x_fp, y_fp, ang, col_idx)` if `sp > 0` |
| `24..26` | `CIRC_6, CIRC_12, CIRC_20` | `draw_circ(cx, cy, {6, 12, 20}, 8 + col_idx)` |
| `27..29` | `DISC_4, DISC_8, DISC_14` | `draw_disc(cx, cy, {4, 8, 14}, 8 + col_idx)` |
| `30..32` | `RECT_12, RECT_20, RECT_32` | `draw_rect(cx, cy, {(12,12), (20,20), (32,24)}, 8 + col_idx)` |
| `33..34` | `TRI_14, TRI_24` | `draw_tri(cx, cy, {8, 13}, 8 + col_idx)` |
| `35..38` | `REP_4, REP_6, REP_8, REP_12` | If `loop_active == 0`: `loop_active = 1; loop_start_pc = pc + 1; loop_rem = N` (else no-op) |
| `39` | `END_REP` | If `loop_active == 1`: `loop_rem -= 1`; if `loop_rem > 0`: `pc = loop_start_pc` (no `pc += 1`); else `loop_active = 0` |
| `40..47` | `COL_0 .. COL_7` | `col_idx = opcode - 40` (draws palette index `8 + col_idx`) |
| `48` | `HALT` | Stop execution immediately |
| `49` | `NOP` | No-op (masked out in LLM sampling) |

### 3.5 Prompt Start Tokens (LLM Input Only, `50..55`)

| Token | Name | Canvas Sky (`PAL[7]`) & Curated 8-Color Theme (`COL_0..COL_7`) |
|---:|---|---|
| `50` | `<CASTLE>` | Twilight royal blue sky; stone gray, slate shadow, crimson roofs, window gold, oak door, meadow grass, moonlight white, sky lavender |
| `51` | `<TREE>` | Warm meadow dusk sky; bark brown, deep forest, vibrant emerald, sunlit lime, blossom pink/red, golden sun, soft cloud white, sky cyan |
| `52` | `<ROCKET>` | Deep space indigo; hull white, steel blue, NASA crimson, exhaust orange, plasma yellow, porthole cyan, nebula violet, starlight gold |
| `53` | `<FLOWER>` | Botanical teal-night; stem green, leaf emerald, coral rose, magenta petal, marigold gold, cream white, violet petal, sky turquoise |
| `54` | `<CAT>` | Cozy slate-plum; ginger fur, cream belly, charcoal stripe, rosy pink nose/ears, emerald eyes, gold collar/bell, white whiskers, lavender accent |
| `55` | `<MANDALA>` | Cosmic obsidian; electric cyan, neon magenta, luminous gold, royal violet, emerald teal, coral flame, pearl white, indigo glow |

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUT[256]` (`uint8`, `0..31`)**: Stored verbatim in `turtle_llm.bin` (default `T = 0.80`: `round(31.0 * math.exp(-d / 12.8))`, `EXP_LUT[0] = 31`).
4. **`DX_Q6[24]` (`int8`)**: `round(64.0 * math.sin(2.0 * math.pi * a / 24.0))`
5. **`DY_Q6[24]` (`int8`)**: `round(-64.0 * math.cos(2.0 * math.pi * a / 24.0))`

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM

Identical arithmetic core to `DSFX` v1:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 56`, `M_out = 50`, `top_k = 8`, `min_len = 16`, `max_len = 48`.
- **Uniform 1.58-Bit Ternary `scaled_dot`**:
  - Binary block (`M × K`, `K % 4 == 0`, size `M * (K // 4) + M + 2`):
    1. `W_packed[M * (K // 4)]`: 4 trits/byte LSB-first (`00->0, 01->+1, 10->-1, 11->0`).
    2. `bias_i8[M]`: signed `int8` in `[-127, +127]`.
    3. `mult_q15`: `uint16` LE in `[0, 32767]`.
  - Exact row math:
    ```python
    acc = sum(w[m, k] * vec[k] for k in range(K))
    val = (acc * mult_q15) >> 15             # exact GSU-2 FMULT; ROL
    out = clamp_i8(val + bias_i8[m])
    ```
- **Forward Step (`step_token(tok, h) -> logits[50]`)**:
  1. `x[k] = EMB[tok, k]` for `k = 0..95`.
  2. For `l = 0..2`:
     - For `i = 0..95`:
       ```python
       z_pre = scaled_dot(W_z[l][i], x, mult_z[l], b_z[l][i])
       h_pre = scaled_dot(W_h[l][i], x, mult_h[l], b_h[l][i])
       z_u8  = SIGMOID_LUT[z_pre + 128]
       ht_i8 = TANH_LUT[h_pre + 128]
       num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
       h[l][i] = clamp_i8((num >> 8) - 128)
       ```
     - For `j = 0..95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l], mult_o[l], b_o[l][j]))`
     - For `m = 0..95`: `tmp[m] = max(0, scaled_dot(W_up[l][m], x, mult_up[l], b_up[l][m]))`
     - For `j = 0..95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_dn[l][j], tmp, mult_dn[l], b_dn[l][j]))`
  3. For `v = 0..49`: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])`.
- **Deterministic Generation (`generate(prompt_id, seed_u16) -> prog`)**:
  1. Zero `h[3][96]`. `rng = (seed_u16 ^ (((prompt_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`. `tok = 50 + prompt_id`.
  2. For `step = 0..47`:
     - If `step == 47`: append `48` (`HALT`) and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[50]`).
     - Masking: `logits[49] = -128` (`NOP` never sampled); if `step < 16`: `logits[48] = -128` (`HALT` suppressed before `min_len = 16`).
     - Top-8 selection (`v = 0..49` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 48` (`HALT`): break; else `tok = next_tok`.

---

## 6. `turtle_llm.bin` Binary Layout (`43,938 B` = `0xABA2`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"TRTL"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `56` |
| `0x09` | 1 | `uint8` | `m_out` | `50` |
| `0x0A` | 1 | `uint8` | `n_prompts` | `6` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `16` |
| `0x0D` | 1 | `uint8` | `max_len` | `48` |
| `0x0E` | 1 | `uint8` | `canvas_w` | `160` |
| `0x0F` | 1 | `uint8` | `canvas_h` | `128` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_palettes` | `0x0430` (`1,072`) |
| `0x14` | 2 | `uint16` | `off_emb` | `0x0500` (`1,280`) |
| `0x16` | 2 | `uint16` | `off_layers` | `0x1A00` (`6,656`) |
| `0x18` | 2 | `uint16` | `off_lm_head` | `0xA6BE` (`42,686`) |
| `0x1A` | 2 | `uint16` | `total_bytes` | `0xABA2` (`43,938`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x1E` | 2 | `uint16` | `flags` | `0` |
| `0x20` | 32 | `uint8[32]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xABA1`, Page-Aligned Math LUTs!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `24 B` | `DX_Q6[24]` (`int8`) |
| `0x0418` | `24 B` | `DY_Q6[24]` (`int8`) |
| `0x0430` | `192 B` | `PALETTES[6][16]` (`uint16` LE SNES `BGR555`, CGRAM `0..15`) |
| `0x04F0` | `16 B` | Zero padding |
| `0x0500` | `5,376 B` | `EMB[56][96]` (`int8`) |
| `0x1A00` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xA6BE` | `1,252 B` | `LM_HEAD` (`50 × 96` ternary block) |
| **`0xABA2`** | **`43,938 B`** | **End of file** |
