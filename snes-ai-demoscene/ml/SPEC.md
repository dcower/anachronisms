# `DSFX` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@demo-ml` (`snes-ai-demoscene/ml/`) and `@demo-rom` (`snes-ai-demoscene/rom/`) for the **1993 SNES + SuperFX (GSU-2) On-Cartridge AI Demoscene Shader Generator** (`snes-ai-demoscene`).

The **ENTIRE** binary (`demo_llm.bin` = `60,448 B < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during both LLM code generation and live Mode 3 pixel execution!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-demoscene/rom/src/gsu_demo.asm`) and the pure-integer Python reference (`snes-ai-demoscene/ml/ref_demo.py`) MUST implement every equation, rounding rule, wrap, clamp, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `demo_llm.bin` are **little-endian**.

---

## 2. Mode 3 Viewport & Palettes

- **VM Native Resolution**: `W = 80`, `H = 64` (`5,120` pixels, row-major `idx = y * 80 + x`, `0 <= x < 80`, `0 <= y < 64`).
- **SNES Display**: Each VM pixel is plotted `2×2` into a `160×128` 256-color Mode 3 viewport centered on screen (`BG1`), with `BG2` HUD around/over the border.
- **CGRAM Palette Reservation** (identical across all 6 vibes, `PALETTES[vibe][0..255]`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` dark backdrop)
  - `1 = 0x7FFF` (`#F8F8F8` HUD white)
  - `2 = 0x273F` (`#F8C848` HUD gold)
  - `3 = 0x45EE` (`#707888` HUD muted gray)
  - `4..255`: **252 curated cyclic demoscene colors** per vibe (`0:PLASMA`, `1:TUNNEL`, `2:SPIRAL`, `3:WAVES`, `4:RIPPLE`, `5:CHECKER`).
- **Color Output Mapping**: Final VM top-of-stack `tos` maps to Mode 3 palette index via `COLOR_MAP[tos & 0xFF]` (values strictly in `4..255`):
  ```python
  COLOR_MAP[i] = 4 + ((i * 252) >> 8)   # for i in 0..255
  ```
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `5,120`-byte `uint8` array `[fb[y * 80 + x] for y in range(64) for x in range(80)]` of Mode 3 palette indices (`4..255`).

---

## 3. Engine B: Demoscene Stack-VM Bytecode ISA (`32` Opcodes)

- **Execution Model**: Straight-line execution of `prog[0 .. prog_len - 1]` (`8 <= prog_len <= 24`, no jumps/loops -> 100% terminating).
- **Stack**: 8-deep `int16` array `S[0..7]`, stack pointer `sp` initialized to `0` per pixel.
  - `push(v)`: `v = to_i16(v)`; if `sp < 8`: `S[sp] = v; sp += 1` else: `S[7] = v`.
  - `pop()`: if `sp > 0`: `sp -= 1; return S[sp]` else: `return 0`.
  - `peek()`: return `S[sp - 1]` if `sp > 0` else `0`.
- **Per-Pixel Inputs** (for pixel `(x, y)` at `px = y * 80 + x`, frame time `t = to_i16(t_raw)`):

| Opcode | Mnemonic | Stack Effect | Exact 16-bit Signed Semantics |
|---:|---|---|---|
| `0` | `X` | `-> x` | `push(x)` (`0..79`) |
| `1` | `Y` | `-> y` | `push(y)` (`0..63`) |
| `2` | `T` | `-> t` | `push(to_i16(t))` |
| `3` | `CX` | `-> x-40` | `push(x - 40)` (`-40..+39`) |
| `4` | `CY` | `-> y-32` | `push(y - 32)` (`-32..+31`) |
| `5` | `RAD` | `-> rad` | `push(RAD_LUT[px])` (`0..255` unsigned zero-extended to `int16`) |
| `6` | `ANG` | `-> ang` | `push(ANG_LUT[px])` (`0..255` unsigned zero-extended to `int16`) |
| `7` | `RINV` | `-> rinv` | `push(RINV_LUT[px])` (`0..255` unsigned zero-extended to `int16`) |
| `8` | `K1` | `-> 1` | `push(1)` |
| `9` | `K2` | `-> 2` | `push(2)` |
| `10` | `K3` | `-> 3` | `push(3)` |
| `11` | `K4` | `-> 4` | `push(4)` |
| `12` | `K8` | `-> 8` | `push(8)` |
| `13` | `K16` | `-> 16` | `push(16)` |
| `14` | `SIN` | `a -> v` | `a = pop(); push(SIN_LUT[a & 0xFF])` (`int8` sign-extended to `int16`, `-127..+127`) |
| `15` | `COS` | `a -> v` | `a = pop(); push(SIN_LUT[(a + 64) & 0xFF])` (`int8` sign-extended to `int16`) |
| `16` | `ABS` | `a -> v` | `a = pop(); push(to_i16(-a) if a < 0 else a)` (note: `ABS(-32768) == -32768`) |
| `17` | `NEG` | `a -> v` | `a = pop(); push(to_i16(-a))` |
| `18` | `SHR1` | `a -> v` | `a = pop(); push(a >> 1)` (signed arithmetic shift right 1, GSU-2 `ASR`) |
| `19` | `SHR2` | `a -> v` | `a = pop(); push(a >> 2)` (signed arithmetic shift right 2, GSU-2 `ASR; ASR`) |
| `20` | `SHL1` | `a -> v` | `a = pop(); push(to_i16(a << 1))` (GSU-2 `ADD Rn, Rn`) |
| `21` | `ADD` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a + b))` |
| `22` | `SUB` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a - b))` |
| `23` | `MUL` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a * b))` (low 16 bits, GSU-2 `LMULT` -> `R4`) |
| `24` | `XOR` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a ^ b))` |
| `25` | `AND` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a & b))` |
| `26` | `OR` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a | b))` |
| `27` | `MIX` | `a b -> v` | `b = pop(); a = pop(); push(to_i16(a + b) >> 1)` (GSU-2 `ADD; ASR`) |
| `28` | `DUP` | `a -> a a` | `push(peek())` |
| `29` | `SWAP` | `a b -> b a` | if `sp >= 2`: swap `S[sp - 1]` and `S[sp - 2]` (no-op if `sp < 2`) |
| `30` | `HALT` | `-> stop` | stop execution; output `COLOR_MAP[peek() & 0xFF]` |
| `31` | `NOP` | `->` | no-op |

If execution reaches `prog_len` without hitting `HALT`, output `COLOR_MAP[peek() & 0xFF]`.

### Vibe Prompt Tokens (LLM Input Only, `32..37`)

| Token | Name | Palette Theme (`4..255`) |
|---:|---|---|
| `32` | `<PLASMA>` | Classic Amiga/Future Crew Neon Rainbow Fire |
| `33` | `<TUNNEL>` | Cyberpunk Acid Void (deep depth contrast) |
| `34` | `<SPIRAL>` | Psychedelic Ultraviolet / Acid Sunset |
| `35` | `<WAVES>` | Bioluminescent Ocean & Aurora |
| `36` | `<RIPPLE>` | Liquid Mercury & Neon Plasma |
| `37` | `<CHECKER>` | Synthwave Vapor Grid |

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIN_LUT[256]` (`int8`)**:
   ```python
   SIN_LUT[i] = round(127.0 * math.sin(2.0 * math.pi * i / 256.0))
   ```
2. **`COLOR_MAP[256]` (`uint8`)**:
   ```python
   COLOR_MAP[i] = 4 + ((i * 252) >> 8)
   ```
3. **`SIGMOID_LUT[256]` (`uint8`)**:
   ```python
   SIGMOID_LUT[u] = round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))
   ```
4. **`TANH_LUT[256]` (`int8`)**:
   ```python
   TANH_LUT[u] = round(127.0 * math.tanh((u - 128) / 32.0))
   ```
5. **`EXP_LUT[256]` (`uint8`, `0..31`)**:
   - Stored verbatim in `demo_llm.bin` (default `T = 0.85`: `round(31.0 * math.exp(-d / 13.6))`, with `EXP_LUT[0] = 31`).
   - Since `top_k = 8`, `31 <= sum_w <= 248 < 256` (fits in `uint8`).
6. **Spatial LUTs (`80 × 64 = 5,120 B` each, `uint8`, row-major `y * 80 + x`)**:
   - Center `(cx_f, cy_f) = (39.5, 31.5)`, `dx = x - 39.5`, `dy = y - 31.5`, `r = math.hypot(dx, dy)`:
   - `RAD_LUT[px]  = min(255, round(r * 5.0))`
   - `ANG_LUT[px]  = round((math.atan2(dy, dx) + math.pi) / (2.0 * math.pi) * 256.0) & 0xFF`
   - `RINV_LUT[px] = min(255, round(1536.0 / (r + 5.0)))`

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM

- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 38`, `M_out = 32`, `top_k = 8`, `min_len = 8`, `max_len = 24`.
- **SRAM State (`< 600 B` total)**:
  - `h[3][96]` (`int8`, `288 B`, zero-initialized before each shader)
  - `x[96]` (`int8`, `96 B`)
  - `tmp[96]` (`int8`, `96 B`, FFN hidden scratch)
  - `z_buf[96]` (`int8`, optional, or compute `z` & `ht` per-dim `i = 0..95` in-place on `h[l][i]`!)
  - `logits[32]` (`int8`, `32 B`)
  - `prog[24]` (`uint8`, `24 B`)

### 5.1 Uniform 1.58-Bit Ternary Matrix-Vector Kernel (`scaled_dot`)

Used by ALL 16 linear projections (`3 × (W_z, W_h, W_o, W_up, W_dn)` + `lm_head`):

- Binary layout of an `M × K` ternary block (`K % 4 == 0`, size `M * (K // 4) + M + 2` bytes):
  1. `W_packed[M * (K // 4)]`: 4 trits per byte, LSB-first (`bits 1:0` = `k+0`, `3:2` = `k+1`, `5:4` = `k+2`, `7:6` = `k+3`).
     - Trit decode: `00 -> 0`, `01 -> +1`, `10 -> -1`, `11 -> 0`.
  2. `bias_i8[M]`: per-row signed `int8` in `[-127, +127]`.
  3. `mult_q15`: per-matrix `uint16` LE in `[0, 32767]`.
- Exact row computation for output row `m in 0..M-1` given `vec[0..K-1]` (`int8` in `[-127, +127]`):
  ```python
  acc = sum(w[m, k] * vec[k] for k in range(K))  # |acc| <= 96 * 127 = 12,192 (exact int16!)
  val = (acc * mult_q15) >> 15                   # exact GSU-2 FMULT; ROL (signed floor div by 32768)
  out = clamp_i8(val + bias_i8[m])               # clamped to [-127, +127]
  ```

### 5.2 Forward Step (`step_token(tok, h) -> logits[32]`)

1. **Embedding Lookup**:
   - `x[k] = EMB[tok, k]` for `k = 0 .. 95` (`int8` in `[-127, +127]`).
2. **For each layer `l = 0 .. 2`**:
   - **MinGRU Gate & Candidate Update** (for `i = 0 .. 95`, exact in-place update of `h[l][i]`):
     ```python
     z_pre = scaled_dot(W_z[l][i], x, mult_z[l], b_z[l][i])       # int8 [-127..127], Q2.5
     h_pre = scaled_dot(W_h[l][i], x, mult_h[l], b_h[l][i])       # int8 [-127..127], Q2.5
     z_u8  = SIGMOID_LUT[z_pre + 128]                              # uint8 [0..255]
     ht_i8 = TANH_LUT[h_pre + 128]                                 # int8  [-127..127]
     num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128   # uint16 <= 65,153
     h[l][i] = clamp_i8((num >> 8) - 128)                          # int8  [-127..127]
     ```
   - **MinGRU Output Residual**:
     - For `j = 0 .. 95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l], mult_o[l], b_o[l][j]))`
     - *(Note: `x[j]` is updated in-place since `W_o` reads `h[l]`, NOT `x`!)*
   - **ReLU FFN Residual**:
     - For `m = 0 .. 95`: `tmp[m] = max(0, scaled_dot(W_up[l][m], x, mult_up[l], b_up[l][m]))`
     - For `j = 0 .. 95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_dn[l][j], tmp, mult_dn[l], b_dn[l][j]))`
     - *(Note: `x[j]` is updated in-place since `W_dn` reads `tmp`, NOT `x`!)*
3. **LM Head**:
   - For `v = 0 .. 31`: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])` (`int8` in `[-127, +127]`).

### 5.3 Deterministic Program Generation (`generate(vibe_id, seed_u16) -> prog`)

1. **Initialize**:
   - `h[l][k] = 0` for all `l in 0..2, k in 0..95`.
   - `rng = (seed_u16 ^ (((vibe_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`
   - If `rng == 0`: `rng = 0xACE1`.
   - `tok = 32 + vibe_id` (`vibe_id in 0..5`).
2. **Autoregressive Loop (`step = 0 .. 23`)**:
   - If `step == 23`: append `30` (`HALT`) to `prog` and break immediately (do NOT run forward step or advance `rng`).
   - Run `logits = step_token(tok, h)` (`int8[32]`).
   - Apply token masks:
     - `logits[31] = -128` (`NOP` never sampled).
     - If `step < 8`: `logits[30] = -128` (`HALT` suppressed before `min_len = 8`).
   - **Top-8 Selection** (`K = 8`, lower token ID wins ties):
     - Initialize `top_idx[0..7] = -1`, `top_val[0..7] = -129`.
     - For `v = 0 .. 31` ascending: insert `(v, logits[v])` into descending `top[0..7]` whenever `logits[v] > top_val[p]` (strict `>`).
   - **Division-Free Weighted Sample**:
     - `max_l = top_val[0]`, `sum_w = 0`.
     - For `i = 0 .. 7`: `w[i] = EXP_LUT[min(255, max_l - top_val[i])]`, `sum_w += w[i]`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8` (exact GSU-2 `UMULT` + `HIB`, `0 <= thresh < sum_w`).
     - `acc = 0`; pick first `i in 0..7` where `(acc := acc + w[i]) > thresh`; `next_tok = top_idx[i]`.
   - Append `next_tok` to `prog`.
   - If `next_tok == 30` (`HALT`): break!
   - Else `tok = next_tok`.

*(Note: `step_token` + sampling runs cleanly 1 token per GSU-2 call so the SNES HUD can stream generated opcode mnemonics live as the LLM writes the shader!)*

---

## 6. `demo_llm.bin` Binary Layout (`60,448 B` = `0xEC20`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"DSFX"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `38` |
| `0x09` | 1 | `uint8` | `m_out` | `32` |
| `0x0A` | 1 | `uint8` | `n_vibes` | `6` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `8` |
| `0x0D` | 1 | `uint8` | `max_len` | `24` |
| `0x0E` | 1 | `uint8` | `vm_width` | `80` |
| `0x0F` | 1 | `uint8` | `vm_height` | `64` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_palettes` | `0x4200` (`16,896`) |
| `0x14` | 2 | `uint16` | `off_emb` | `0x4E00` (`19,968`) |
| `0x16` | 2 | `uint16` | `off_layers` | `0x5C40` (`23,616`) |
| `0x18` | 2 | `uint16` | `off_lm_head` | `0xE8FE` (`59,646`) |
| `0x1A` | 2 | `uint16` | `total_bytes` | `0xEC20` (`60,448`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x1E` | 2 | `uint16` | `flags` | `0` |
| `0x20` | 32 | `uint8[32]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xEC1F`, All 256B LUTs Page-Aligned!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIN_LUT[256]` (`int8`) |
| `0x0200` | `256 B` | `COLOR_MAP[256]` (`uint8`) |
| `0x0300` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0400` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0500` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0600` | `5,120 B` | `RAD_LUT[64 * 80]` (`uint8`) |
| `0x1A00` | `5,120 B` | `ANG_LUT[64 * 80]` (`uint8`) |
| `0x2E00` | `5,120 B` | `RINV_LUT[64 * 80]` (`uint8`) |
| `0x4200` | `3,072 B` | `PALETTES[6][256]` (`uint16` LE SNES `BGR555`) |
| `0x4E00` | `3,648 B` | `EMB[38][96]` (`int8`) |
| `0x5C40` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xE8FE` | `802 B` | `LM_HEAD` (`32 × 96` ternary block) |
| **`0xEC20`** | **`60,448 B`** | **End of file** |
