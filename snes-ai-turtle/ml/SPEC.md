# `TRTL` v2 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@turtle-ood-ml` (`snes-ai-turtle/ml/`) and `@turtle-ood-rom` (`snes-ai-turtle/rom/`) for the **1993 SNES + SuperFX (GSU-2) Compositional Multi-Word AI Turtle / Vector Coder** (`snes-ai-turtle`).

The **ENTIRE** binary (`turtle_llm.bin` = `45,474 B = 0xB1A2 < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during both 3-word compositional LLM code generation and live Turtle/Vector execution!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-turtle/rom/src/gsu_turtle.asm`) and the pure-integer Python reference (`snes-ai-turtle/ml/ref_turtle.py`) MUST implement every equation, rounding rule, wrap, clamp, clip, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `turtle_llm.bin` are **little-endian**.

---

## 2. Mode 3 Canvas & 4 Shared `STYLE` Palettes

- **Native Resolution**: `W = 160`, `H = 128` (`20,480` pixels, row-major `idx = y * 160 + x`, `0 <= x < 160`, `0 <= y < 128`).
  - Hardware 8bpp Mode 3 (`SCBR=$01`, 20×16 = 320 tiles = `20,480 B` in Cart SRAM), plotted 1×1 natively via GSU-2 `PLOT`.
  - Before executing any program, the canvas is cleared to palette index **`7`** (`PALETTES[style_id][7]` = active `STYLE` atmospheric sky/paper backdrop).
- **CGRAM Palette Reservation** (`PALETTES[style_id][0..15]`, `style_id in 0..3`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` outer SNES screen backdrop behind BG2 HUD, shared across all styles)
  - `1 = 0x7FFF` (`#F8F8F8` BG2 HUD white)
  - `2 = 0x273F` (`#F8C848` BG2 HUD gold)
  - `3 = 0x45EE` (`#707888` BG2 HUD muted gray)
  - `4 = 0x7F64` (`#20E8F8` BG2 HUD cyan accent)
  - `5 = 0x2F47` (`#38D058` BG2 HUD emerald accent)
  - `6 = 0x2908` (`#404050` BG2 HUD frame border)
  - `7` = **Active `STYLE` canvas clear / sky background**:
    - `0 = CLASSIC`: Twilight navy (`#142044`)
    - `1 = NEON`: Cyber obsidian violet (`#0C0820`)
    - `2 = GOLD`: Imperial burgundy noir (`#201018`)
    - `3 = ICE`: Arctic fjord midnight (`#081C30`)
  - `8..15` = **Universal semantic 8-color theme (`COL_0..COL_7` -> plots CGRAM index `8 + col_idx`)**:
    - `COL_0`: Primary light / body (stone, hull, cream, snow, whiskers)
    - `COL_1`: Secondary shaded structural (slate turret, steel trim, bronze, glacier blue)
    - `COL_2`: Hero accent A (crimson/magenta/ruby/ice-cyan roof, nose, fins, fur)
    - `COL_3`: Luminous gold / sun / moon / stars / windows / marigold
    - `COL_4`: Nature / emerald / energy (foliage, stems, grass, cat eyes, aurora)
    - `COL_5`: Vivid accent B (sky cyan, porthole, bright highlights, mandala)
    - `COL_6`: Vivid accent C (blossom pink, rose petals, flame orange, cat nose/ears)
    - `COL_7`: Deep wood / shadow / contrast (bark, oak gate, dark rim)
  - `128..143` = Hardware OAM glowing turtle/pen cursor sprite (managed by ROM/65C816; never written into the `160×128` SRAM canvas).
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `20,480`-byte `uint8` row-major array `[fb[y * 160 + x] for y in range(128) for x in range(160)]` of Mode 3 palette indices (values strictly in `{7, 8..15}`).

---

## 3. Engine B: Live Turtle / Vector Bytecode ISA (`M_out = 50` Opcodes, Identical to v1)

### 3.1 Turtle VM State (Initialized Before Every Program)

- `x_fp = 80 << 6` (`5120`, signed `int16` **Q10.6**, `64` subpixels per pixel)
- `y_fp = 64 << 6` (`4096`, signed `int16` **Q10.6**)
- `ang = 0` (`uint8` in `0..23`, `15°` clockwise increments; `0 = UP`, `6 = RIGHT`, `12 = DOWN`, `18 = LEFT`)
- `col_idx = 0` (`uint8` in `0..7`, plots CGRAM index `8 + col_idx`)
- **State Stack** (4-deep): `stack[0..3]` holding `(x_fp, y_fp, ang, col_idx)`, stack pointer `sp = 0`.
  - `PUSH`: if `sp < 4`: `stack[sp] = (x_fp, y_fp, ang, col_idx); sp += 1` (else no-op).
  - `POP`: if `sp > 0`: `sp -= 1; (x_fp, y_fp, ang, col_idx) = stack[sp]` (else no-op).
- **1-Deep Loop Register**: `loop_active = 0`, `loop_start_pc = 0`, `loop_rem = 0`.
- **Execution Cap**: **`MAX_VM_STEPS = 640`** (upgraded from 512 for compound 2-object scenes + loops; every executed opcode increments `vm_steps` by 1; halt cleanly at `HALT`, `pc >= prog_len`, or `vm_steps >= 640`).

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

### 3.3 Exact Bit-Exact Rasterization Primitives (Identical to v1)

1. **`plot_clipped(x, y, col)`**: if `0 <= x < 160` and `0 <= y < 128`: `fb[y * 160 + x] = col`.
2. **`hline(x0, x1, y, col)`**: clip `x` to `[0, 159]` when `0 <= y < 128` and `x0 <= x1`, fill inclusive.
3. **`draw_line(x0, y0, x1, y1, col)`**: standard integer Bresenham (`dx = abs(x1-x0)`, `dy = -abs(y1-y0)`, `err = dx + dy`).
4. **`draw_circ(cx, cy, r, col)`**: integer midpoint circle (`r in {6, 12, 20}`, 8-octant `plot_clipped`).
5. **`draw_disc(cx, cy, r, col)`**: integer midpoint circle horizontal span fill (`r in {4, 8, 14}`, 4-span `hline`).
6. **`draw_rect(cx, cy, w, h, col)`**: filled centered rectangle (`(12,12)`, `(20,20)`, `(32,24)`).
7. **`draw_tri(cx, cy, h, col)`**: filled upright 45° isosceles triangle (`h = 8` for `TRI_14`, `h = 13` for `TRI_24`).

### 3.4 Complete 50-Opcode Table (`0..49`, Identical to v1)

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
| `35..38` | `REP_4, REP_6, REP_8, REP_12` | If `loop_active == 0`: `loop_active = 1; loop_start_pc = pc + 1; loop_rem = N` |
| `39` | `END_REP` | If `loop_active == 1`: `loop_rem -= 1`; if `loop_rem > 0`: `pc = loop_start_pc`; else `loop_active = 0` |
| `40..47` | `COL_0 .. COL_7` | `col_idx = opcode - 40` (draws palette index `8 + col_idx`) |
| `48` | `HALT` | Stop execution immediately |
| `49` | `NOP` | No-op (masked out in LLM sampling) |

### 3.5 3-Word Compositional Prompt Vocabulary (`50..69`, LLM Input Only)

Total compositional prompts: `4 × 6 × 10 = 240` (`prompt_idx = (style_id * 6 + main_id) * 10 + with_id`, in `0..239`).

| Slot | Token IDs | Count | Words (in ID order) |
|---|---:|---:|---|
| **Slot 0: `STYLE`** | `50..53` | 4 | `0=CLASSIC`, `1=NEON`, `2=GOLD`, `3=ICE` |
| **Slot 1: `MAIN`** | `54..59` | 6 | `0=CASTLE`, `1=TREE`, `2=ROCKET`, `3=FLOWER`, `4=CAT`, `5=MANDALA` |
| **Slot 2: `WITH`** | `60..69` | 10 | `0=SOLO`, `1=MOON`, `2=STARS`, `3=RING`, `4=TWIN`, `5=CASTLE`, `6=TREE`, `7=ROCKET`, `8=FLOWER`, `9=CAT` |

### 3.6 Strict Zero-Leakage OOD Split (`192 TRAIN / 48 OOD`)

12 complete `(MAIN, WITH)` object/layout pairs are strictly held out across **ALL 4 STYLES** (`12 × 4 = 48` OOD triples, **ZERO** occurrences in training):
- `CASTLE`: `+RING`, `+STARS`
- `TREE`: `+CASTLE`, `+FLOWER`
- `ROCKET`: `+TWIN`, `+TREE`
- `FLOWER`: `+SOLO`, `+CAT`
- `CAT`: `+MOON`, `+ROCKET`
- `MANDALA`: `+FLOWER`, `+CASTLE`

`OOD_MASK[30]` at `0x04B0` encodes all 240 combinations LSB-first:
```python
prompt_idx = (style_id * 6 + main_id) * 10 + with_id
is_ood = (OOD_MASK[prompt_idx >> 3] >> (prompt_idx & 7)) & 1  # 1 = strictly held-out OOD
```

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUT[256]` (`uint8`, `0..31`)**: Stored verbatim in `turtle_llm.bin` (default `T = 0.72`: `round(31.0 * math.exp(-d / (16.0 * T)))`, `EXP_LUT[0] = 31`).
4. **`DX_Q6[24]` (`int8`)**: `round(64.0 * math.sin(2.0 * math.pi * a / 24.0))`
5. **`DY_Q6[24]` (`int8`)**: `round(-64.0 * math.cos(2.0 * math.pi * a / 24.0))`

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Compositional Code-Gen LLM

Identical arithmetic core to `TRTL` v1:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, **`V = 70`**, `M_out = 50`, `top_k = 8`, `min_len = 16`, **`max_len = 64`**.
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
- **Forward Step (`forward_layers(tok, h) -> x[96]` + `step_token(tok, h) -> logits[50]`)**:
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
  3. (Generation steps only) For `v = 0..49`: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])`.
- **Deterministic 3-Word Prefill + Generation (`generate(style_id, main_id, with_id, seed_u16) -> prog`)**:
  1. Compute `prompt_idx = (style_id * 6 + main_id) * 10 + with_id` (`0..239`).
  2. Zero `h[3][96]`.
     `rng = (seed_u16 ^ (((prompt_idx + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
  3. **Prefill 0**: `forward_layers(50 + style_id, h)` (updates `h`, skips `LM_HEAD` and sampler, does not advance `rng`).
  4. **Prefill 1**: `forward_layers(54 + main_id, h)` (updates `h`, skips `LM_HEAD` and sampler, does not advance `rng`).
  5. Set `tok = 60 + with_id`.
  6. For `step = 0..63`:
     - If `step == 63`: append `48` (`HALT`) and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[50]`).
     - Masking: `logits[49] = -128` (`NOP` never sampled); if `step < 16`: `logits[48] = -128` (`HALT` suppressed before `min_len = 16`).
     - Top-8 selection (`v = 0..49` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 48` (`HALT`): break; else `tok = next_tok`.

---

## 6. `turtle_llm.bin` Binary Layout (`45,474 B` = `0xB1A2`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v2`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"TRTL"` |
| `0x04` | 1 | `uint8` | `version` | `2` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `70` |
| `0x09` | 1 | `uint8` | `m_out` | `50` |
| `0x0A` | 1 | `uint8` | `n_styles` | `4` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `16` |
| `0x0D` | 1 | `uint8` | `max_len` | `64` |
| `0x0E` | 1 | `uint8` | `canvas_w` | `160` |
| `0x0F` | 1 | `uint8` | `canvas_h` | `128` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_palettes` | `0x0430` (`1,072`) |
| `0x14` | 2 | `uint16` | `off_emb` | `0x0500` (`1,280`) |
| `0x16` | 2 | `uint16` | `off_layers` | `0x2000` (`8,192`) |
| `0x18` | 2 | `uint16` | `off_lm_head` | `0xACBE` (`44,222`) |
| `0x1A` | 2 | `uint16` | `total_bytes` | `0xB1A2` (`45,474`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x1E` | 2 | `uint16` | `flags` | `0` |
| `0x20` | 1 | `uint8` | `n_main` | `6` |
| `0x21` | 1 | `uint8` | `n_with` | `10` |
| `0x22` | 2 | `uint16` | `max_vm_steps` | `640` (`0x0280`) |
| `0x24` | 2 | `uint16` | `off_ood_mask` | `0x04B0` (`1,200`) |
| `0x26` | 2 | `uint16` | `off_ood_showcase` | `0x04D0` (`1,232`) |
| `0x28` | 2 | `uint16` | `off_ood_seeds` | `0x04E0` (`1,248`) |
| `0x2A` | 22 | `uint8[22]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xB1A1`, Page-Aligned Math LUTs & Layers!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `24 B` | `DX_Q6[24]` (`int8`) |
| `0x0418` | `24 B` | `DY_Q6[24]` (`int8`) |
| `0x0430` | `128 B` | `PALETTES[4][16]` (`uint16` LE SNES `BGR555`, CGRAM `0..15`) |
| `0x04B0` | `30 B` | `OOD_MASK[30]` (`uint8`, 240-bit LSB-first OOD bitmap) |
| `0x04CE` | `2 B` | Zero padding |
| `0x04D0` | `16 B` | `OOD_SHOWCASE[16]` (`uint8` `prompt_idx` list for `SELECT`, `0xFF`-terminated) |
| `0x04E0` | `16 B` | `OOD_SHOWCASE_SEEDS[16]` (`uint8` recommended seed per showcase entry) |
| `0x04F0` | `16 B` | Zero padding |
| `0x0500` | `6,720 B` | `EMB[70][96]` (`int8`) |
| `0x1F40` | `192 B` | Zero padding (aligns `LAYERS` to `0x2000`) |
| `0x2000` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xACBE` | `1,252 B` | `LM_HEAD` (`50 × 96` ternary block) |
| **`0xB1A2`** | **`45,474 B`** | **End of file** |
