# `TRTL` v3 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@turtle-v3-ml` (`snes-ai-turtle/ml/`) and `@turtle-v3-rom` (`snes-ai-turtle/rom/`) for **SNES AI Turtle v3 — True Conceptual Fusion (`1,280` Combinations, `384` Strictly Held-Out `[OOD]` Fusions)**.

The **ENTIRE** binary (`turtle_llm.bin` = `46,904 B = 0xB738 < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during both 4-slot conceptual fusion LLM code generation and live 56-opcode Turtle/Vector execution!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-turtle/rom/src/gsu_turtle.asm`) and the pure-integer Python reference (`snes-ai-turtle/ml/ref_turtle.py`) MUST implement every equation, rounding rule, wrap, clamp, clip, mirror, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `turtle_llm.bin` are **little-endian**.

---

## 2. Mode 3 Canvas & 8 Curated `ELEMENT` Palettes

- **Native Resolution**: `W = 160`, `H = 128` (`20,480` pixels, row-major `idx = y * 160 + x`, `0 <= x < 160`, `0 <= y < 128`).
  - Hardware 8bpp Mode 3 (`SCBR=$01`, 20×16 = 320 tiles = `20,480 B` in Cart SRAM), plotted 1×1 natively via GSU-2 `PLOT`.
  - Before executing any program, the canvas is cleared to palette index **`7`** (`PALETTES[elem_id][7]` = active `ELEMENT` atmospheric sky/canvas backdrop).
- **CGRAM Palette Reservation** (`PALETTES[elem_id][0..15]`, `elem_id in 0..7`, `uint16` LE SNES `BGR555`):
  - `0..6`: Shared BG2 HUD colors (identical to `TRTL` v2: `0x1041, 0x7FFF, 0x273F, 0x45EE, 0x7F64, 0x2F47, 0x2908`).
  - `7`: **Active `ELEMENT` canvas clear / sky background**:
    - `0 = CLASSIC`: Storybook twilight navy (`#142044`)
    - `1 = ICE`: Arctic fjord midnight (`#081830`)
    - `2 = FIRE`: Volcanic ember dusk (`#1C080C`)
    - `3 = CYBER`: Synthwave midnight (`#08081C`)
    - `4 = FLORAL`: Garden twilight teal (`#0C2424`)
    - `5 = ROYAL`: Imperial velvet burgundy (`#1C0C20`)
    - `6 = SPOOKY`: Haunted midnight plum (`#100818`)
    - `7 = COSMIC`: Deep space indigo (`#08081C`)
  - `8..15`: **Element-curated 8-color theme (`COL_0..COL_7` -> plots CGRAM index `8 + col_idx`)**:
    - `COL_0`: Primary bright / snow / ivory / starlight
    - `COL_1`: Secondary structural mid-tone (slate, glacier blue, volcanic basalt, cyber steel, sage, royal purple, gothic plum, nebula indigo)
    - `COL_2`: Primary elemental hero accent (crimson, crystal cyan, magma red, hot neon magenta, rose pink, ruby, haunted crimson, supernova magenta)
    - `COL_3`: Luminous glow / gold / diamond frost / solar core
    - `COL_4`: Energy / nature / flame orange / tron cyan / emerald / ectoplasm / pulsar cyan
    - `COL_5`: Secondary vivid accent / sky / ember amber / matrix green / sapphire / aurora blue
    - `COL_6`: Tertiary warm detail / frost pink / magma scarlet / coral / jack-o-lantern / orchid
    - `COL_7`: Deep shadow / contrast / obsidian / bark / fjord cobalt / void indigo
  - `128..143`: Hardware OAM glowing turtle/pen cursor sprite (managed by ROM/65C816; never written into the `160×128` SRAM canvas).
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `20,480`-byte `uint8` row-major array `[fb[y * 160 + x] for y in range(128) for x in range(160)]` of Mode 3 palette indices (values strictly in `{7, 8..15}`).

---

## 3. Engine B: Expressive Live Turtle / Vector Bytecode ISA (`M_out = 56` Opcodes)

### 3.1 Turtle VM State (Initialized Before Every Program)

- `x_fp = 80 << 6` (`5120`, signed `int16` **Q10.6**, `64` subpixels per pixel)
- `y_fp = 64 << 6` (`4096`, signed `int16` **Q10.6**)
- `ang = 0` (`uint8` in `0..23`, `15°` clockwise increments; `0 = UP`, `6 = RIGHT`, `12 = DOWN`, `18 = LEFT`)
- `col_idx = 0` (`uint8` in `0..7`, plots CGRAM index `8 + col_idx`)
- **`mirror_x = 0`** (`uint8` in `{0, 1}`, toggled by opcode `54 = MIRROR_X`; NOT pushed on stack and NOT reset by `HOME`)
- **State Stack** (4-deep): `stack[0..3]` holding `(x_fp, y_fp, ang, col_idx)`, stack pointer `sp = 0`.
  - `PUSH`: if `sp < 4`: `stack[sp] = (x_fp, y_fp, ang, col_idx); sp += 1` (else no-op).
  - `POP`: if `sp > 0`: `sp -= 1; (x_fp, y_fp, ang, col_idx) = stack[sp]` (else no-op).
- **1-Deep Loop Register**: `loop_active = 0`, `loop_start_pc = 0`, `loop_rem = 0`.
- **Execution Cap**: **`MAX_VM_STEPS = 640`** (every executed opcode increments `vm_steps` by 1; halt cleanly at `HALT`, `pc >= prog_len`, or `vm_steps >= 640`).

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

### 3.3 Exact Bit-Exact Rasterization Primitives & `MIRROR_X`

Every primitive calls ONLY `_plot_clipped` and `_hline`, where horizontal mirroring around `x = 80` (`x_m = 160 - x`) is applied uniformly when `mirror_x == 1`:

1. **`_plot_raw(x, y, col)`**: if `0 <= x < 160` and `0 <= y < 128`: `fb[y * 160 + x] = col`.
2. **`plot_clipped(x, y, col)`**:
   ```python
   _plot_raw(x, y, col)
   if mirror_x:
       _plot_raw(160 - x, y, col)
   ```
3. **`_hline_raw(x0, x1, y, col)`**: if `0 <= y < 128` and `x0 <= x1`: clip `[x0, x1]` to `[0, 159]` and fill inclusive.
4. **`hline(x0, x1, y, col)`**:
   ```python
   _hline_raw(x0, x1, y, col)
   if mirror_x:
       _hline_raw(160 - x1, 160 - x0, y, col)
   ```
5. **`draw_line(x0, y0, x1, y1, col)`**: standard integer Bresenham (`dx = abs(x1-x0)`, `dy = -abs(y1-y0)`, `err = dx + dy`) calling `plot_clipped`.
6. **`draw_circ(cx, cy, r, col)`**: integer midpoint circle (`r in {6, 12, 15, 16, 20}`, 8-octant `plot_clipped`).
7. **`draw_disc(cx, cy, r, col)`**: integer midpoint circle horizontal span fill (`r in {4, 8, 14}`, 4-span `hline`).
8. **`draw_rect(cx, cy, w, h, col)`**: filled centered rectangle (`(12,12)`, `(20,20)`, `(32,24)`) via `hline`.
9. **`draw_tri(cx, cy, h, col)`**: filled upright 45° isosceles triangle (`h = 8` for `TRI_14`, `h = 13` for `TRI_24`):
   ```python
   y0 = cy - (h >> 1)
   for row in range(h):
       hline(cx - row, cx + row, y0 + row, col)
   ```
10. **`draw_diam(cx, cy, r, col)`** *(NEW in v3: `r = 4` for `DIAM_8`, `r = 7` for `DIAM_14`)*:
    ```python
    for dy in range(-r, r + 1):
        span = r - abs(dy)
        hline(cx - span, cx + span, cy + dy, col)
    ```
11. **`draw_star8(cx, cy, col)`** *(NEW in v3: `STAR_8` crisp 9×9 sparkle / frost burst)*:
    ```python
    hline(cx - 4, cx + 4, cy, col)
    for d in range(1, 5):
        plot_clipped(cx, cy - d, col)
        plot_clipped(cx, cy + d, col)
    for d in (1, 2):
        plot_clipped(cx - d, cy - d, col)
        plot_clipped(cx + d, cy - d, col)
        plot_clipped(cx - d, cy + d, col)
        plot_clipped(cx + d, cy + d, col)
    ```
12. **`draw_inv_tri(cx, cy, h, col)`** *(NEW in v3: `h = 8` for `INV_TRI_14`)*:
    ```python
    y0 = cy - (h >> 1)
    for row in range(h):
        span = (h - 1) - row
        hline(cx - span, cx + span, y0 + row, col)
    ```
13. **`draw_ring16(cx, cy, col)`** *(NEW in v3: `RING_16` double-thick outline ring)*:
    ```python
    draw_circ(cx, cy, 16, col)
    draw_circ(cx, cy, 15, col)
    ```

### 3.4 Complete 56-Opcode Table (`0..55`)

| Opcode | Mnemonic | Exact Semantics |
|---:|---|---|
| `0..4` | `FWD_4, FWD_8, FWD_16, FWD_24, FWD_32` | Move forward `{4, 8, 16, 24, 32}` px & draw Bresenham line |
| `5..8` | `JMP_4, JMP_8, JMP_16, JMP_24` | Move forward `{4, 8, 16, 24}` px (pen up, no draw) |
| `9..14` | `TR_15, TR_30, TR_45, TR_60, TR_90, TR_120` | `ang = (ang + {1, 2, 3, 4, 6, 8}) % 24` |
| `15..20` | `TL_15, TL_30, TL_45, TL_60, TL_90, TL_120` | `ang = (ang + {23, 22, 21, 20, 18, 16}) % 24` |
| `21` | `HOME` | `x_fp = 5120; y_fp = 4096; ang = 0` (`col_idx` & `mirror_x` unchanged) |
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
| `50` | `DIAM_8` | `draw_diam(cx, cy, 4, 8 + col_idx)` (9×9 filled crystal/diamond) |
| `51` | `DIAM_14` | `draw_diam(cx, cy, 7, 8 + col_idx)` (15×15 filled crystal/diamond) |
| `52` | `STAR_8` | `draw_star8(cx, cy, 8 + col_idx)` (9×9 8-way sparkle/frost burst) |
| `53` | `INV_TRI_14` | `draw_inv_tri(cx, cy, 8, 8 + col_idx)` (downward filled 45° triangle) |
| `54` | `MIRROR_X` | `mirror_x ^= 1` (toggles horizontal mirroring around `x = 80`) |
| `55` | `RING_16` | `draw_ring16(cx, cy, 8 + col_idx)` (double-thick crisp outline circle `r=16, 15`) |

### 3.5 4-Slot Fused Concept Prompt Vocabulary (`56..81`, LLM Input Only)

Total fused concept prompts: `10 × 8 × 4 × 4 = 1,280`:
```python
prompt_idx = (((subj_id * 8 + elem_id) * 4 + form_id) * 4 + acc_id)  # 0..1279
```

| Slot | Token IDs | Count | Words (in ID order) |
|---|---:|---:|---|
| **Slot 0: `SUBJECT`** | `56..65` | 10 | `0=CAT`, `1=CASTLE`, `2=ROCKET`, `3=TREE`, `4=FLOWER`, `5=ROBOT`, `6=SHIP`, `7=OWL`, `8=DRAGON`, `9=CROWN` |
| **Slot 1: `ELEMENT`** | `66..73` | 8 | `0=CLASSIC`, `1=ICE`, `2=FIRE`, `3=CYBER`, `4=FLORAL`, `5=ROYAL`, `6=SPOOKY`, `7=COSMIC` |
| **Slot 2: `FORM`** | `74..77` | 4 | `0=BALANCED`, `1=CHIBI`, `2=TALL`, `3=WIDE` |
| **Slot 3: `ACCENT`** | `78..81` | 4 | `0=PURE`, `1=HALO`, `2=SHARDS`, `3=CREST` |

### 3.6 Strict Zero-Leakage OOD Split (`896 TRAIN / 384 OOD`)

**24 complete `(SUBJECT, ELEMENT)` pairs** (exact 3 per element, 2–3 per subject) are strictly held out across **ALL 16 `(FORM, ACCENT)` combinations** (`24 × 16 = 384` OOD fusions = `30.0%`, **ZERO** occurrences in training):
- `CLASSIC` (3): `(ROBOT, CLASSIC)`, `(SHIP, CLASSIC)`, `(FLOWER, CLASSIC)`
- `ICE` (3): **`(CAT, ICE)`**, **`(DRAGON, ICE)`**, **`(FLOWER, ICE)`**
- `FIRE` (3): **`(CASTLE, FIRE)`**, **`(SHIP, FIRE)`**, `(TREE, FIRE)`
- `CYBER` (3): **`(CASTLE, CYBER)`**, **`(CAT, CYBER)`**, **`(TREE, CYBER)`**
- `FLORAL` (3): **`(ROCKET, FLORAL)`**, **`(ROBOT, FLORAL)`**, `(DRAGON, FLORAL)`
- `ROYAL` (3): `(CAT, ROYAL)`, `(ROCKET, ROYAL)`, `(OWL, ROYAL)`
- `SPOOKY` (3): **`(CROWN, SPOOKY)`**, `(CASTLE, SPOOKY)`, `(OWL, SPOOKY)`
- `COSMIC` (3): **`(OWL, COSMIC)`**, `(ROCKET, COSMIC)`, `(CROWN, COSMIC)`

`OOD_MASK[160]` at `0x0530` encodes all 1,280 combinations LSB-first:
```python
is_ood = (OOD_MASK[prompt_idx >> 3] >> (prompt_idx & 7)) & 1  # 1 = strictly held-out OOD
```

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUT[256]` (`uint8`, `0..31`)**: Stored verbatim in `turtle_llm.bin` (`round(31.0 * math.exp(-d / (16.0 * T)))`, `EXP_LUT[0] = 31`).
4. **`DX_Q6[24]` (`int8`)**: `round(64.0 * math.sin(2.0 * math.pi * a / 24.0))`
5. **`DY_Q6[24]` (`int8`)**: `round(-64.0 * math.cos(2.0 * math.pi * a / 24.0))`

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Conceptual Fusion LLM

Identical arithmetic core to `TRTL` v2, upgraded to 4-slot prefill and `M_out = 56`:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, **`V = 82`**, **`M_out = 56`**, `top_k = 8`, `min_len = 16`, `max_len = 64`.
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
- **Forward Step (`forward_layers(tok, h) -> x[96]` + `step_token(tok, h) -> logits[56]`)**:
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
  3. (Generation steps only) For `v = 0..55`: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])`.
- **Deterministic 4-Slot Prefill + Generation (`generate(subj_id, elem_id, form_id, acc_id, seed_u16) -> prog`)**:
  1. Compute `prompt_idx = (((subj_id * 8 + elem_id) * 4 + form_id) * 4 + acc_id)` (`0..1279`).
  2. Zero `h[3][96]`.
     `rng = (seed_u16 ^ (((prompt_idx + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
  3. **Prefill 0**: `forward_layers(56 + subj_id, h)` (updates `h`, skips `LM_HEAD` & sampler, does not advance `rng`).
  4. **Prefill 1**: `forward_layers(66 + elem_id, h)` (updates `h`, skips `LM_HEAD` & sampler, does not advance `rng`).
  5. **Prefill 2**: `forward_layers(74 + form_id, h)` (updates `h`, skips `LM_HEAD` & sampler, does not advance `rng`).
  6. Set `tok = 78 + acc_id`.
  7. For `step = 0..63`:
     - If `step == 63`: append `48` (`HALT`) and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[56]`).
     - Masking: `logits[49] = -128` (`NOP` never sampled); if `step < 16`: `logits[48] = -128` (`HALT` suppressed before `min_len = 16`).
     - Top-8 selection (`v = 0..55` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 48` (`HALT`): break; else `tok = next_tok`.

---

## 6. `turtle_llm.bin` Binary Layout (`46,904 B` = `0xB738`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v3`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"TRTL"` |
| `0x04` | 1 | `uint8` | `version` | `3` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `82` |
| `0x09` | 1 | `uint8` | `m_out` | `56` |
| `0x0A` | 1 | `uint8` | `n_elements` | `8` (palette count) |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `16` |
| `0x0D` | 1 | `uint8` | `max_len` | `64` |
| `0x0E` | 1 | `uint8` | `canvas_w` | `160` |
| `0x0F` | 1 | `uint8` | `canvas_h` | `128` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_palettes` | `0x0430` (`1,072`) |
| `0x14` | 2 | `uint16` | `off_emb` | `0x0600` (`1,536`) |
| `0x16` | 2 | `uint16` | `off_layers` | `0x2500` (`9,472`) |
| `0x18` | 2 | `uint16` | `off_lm_head` | `0xB1BE` (`45,502`) |
| `0x1A` | 2 | `uint16` | `total_bytes` | `0xB738` (`46,904`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x1E` | 2 | `uint16` | `flags` | `0` |
| `0x20` | 1 | `uint8` | `n_subjects` | `10` |
| `0x21` | 1 | `uint8` | `n_forms` | `4` |
| `0x22` | 1 | `uint8` | `n_accents` | `4` |
| `0x23` | 1 | `uint8` | `pad` | `0` |
| `0x24` | 2 | `uint16` | `max_vm_steps` | `640` (`0x0280`) |
| `0x26` | 2 | `uint16` | `off_ood_mask` | `0x0530` (`1,328`) |
| `0x28` | 2 | `uint16` | `off_ood_showcase` | `0x05D0` (`1,488`) |
| `0x2A` | 2 | `uint16` | `off_ood_seeds` | `0x05F0` (`1,520`) |
| `0x2C` | 20 | `uint8[20]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xB737`, Page-Aligned Math LUTs, EMB & Layers!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `24 B` | `DX_Q6[24]` (`int8`) |
| `0x0418` | `24 B` | `DY_Q6[24]` (`int8`) |
| `0x0430` | `256 B` | `PALETTES[8][16]` (`uint16` LE SNES `BGR555`, CGRAM `0..15`) |
| `0x0530` | `160 B` | `OOD_MASK[160]` (`uint8`, 1,280-bit LSB-first OOD bitmap) |
| `0x05D0` | `32 B` | `OOD_SHOWCASE[16]` (`uint16` LE `prompt_idx` list for `SELECT`, `0xFFFF`-terminated) |
| `0x05F0` | `16 B` | `OOD_SHOWCASE_SEEDS[16]` (`uint8` recommended seed per showcase entry) |
| `0x0600` | `7,872 B` | `EMB[82][96]` (`int8`) |
| `0x24C0` | `64 B` | Zero padding (aligns `LAYERS` to `0x2500`) |
| `0x2500` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xB1BE` | `1,402 B` | `LM_HEAD` (`56 × 96` ternary block) |
| **`0xB738`** | **`46,904 B`** | **End of file** |
