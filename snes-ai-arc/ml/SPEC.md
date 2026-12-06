# `ARCS` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@arc-ml` (`snes-ai-arc/ml/`) and `@arc-rom` (`snes-ai-arc/rom/`) for **SNES Execution-Verified Mini-ARC Program Synthesizer (`snes-ai-arc`)**: a **1993 SNES + SuperFX (GSU-2)** on-cartridge 1.58-bit neural program synthesizer with **REPL Execution-Guided Re-encoding + Best-of-12 On-Chip Test-Time Search**.

The **ENTIRE** binary (`arc_llm.bin` = `57,600 B = 0xE100 < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during encoding, neural decoding, VM execution, or puzzle loading!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-arc/rom/src/gsu_arc.asm`) and the pure-integer Python reference (`snes-ai-arc/ml/ref_arc.py`) MUST implement every equation, rounding rule, tie-breaker, wrap, clamp, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `arc_llm.bin` are **little-endian**.

---

## 2. Grid Representation & Palette Semantics

- **Grid Dimensions**: `6 × 6 = 36` cells, row-major index `idx = y * 6 + x` (`0 <= x < 6`, `0 <= y < 6`).
- **Cell Values** (`uint8` in `{0, 1, 2, 3}`):
  - `0` = Background (dark navy/void)
  - `1` = Cyan
  - `2` = Gold
  - `3` = Coral
- **Puzzle Structure**: Two input/output example pairs `(Ex1_In, Ex1_Out)` and `(Ex2_In, Ex2_Out)`, plus an unseen 3rd test input `Test_In` (five `36`-byte grids = `180 B`).
- **Exact Match Score**:
  - `ex1_score = sum(1 for i in 0..35 if cur1[i] == ex1_out[i])` (`0..36`)
  - `ex2_score = sum(1 for i in 0..35 if cur2[i] == ex2_out[i])` (`0..36`)
  - `total_score = ex1_score + ex2_score` (`0..72`; `72` = **EXACT PASS**).

---

## 3. Engine B: `6×6` Imperative Grid-DSL Bytecode ISA (`M_out = 28`)

- **Execution Model**: Sequential execution of `prog[0 .. prog_len - 1]` (`1 <= prog_len <= 5`, i.e., `1..4` grid ops followed by `HALT = 27`).
- Every op reads `src[0..35]` and writes a fresh `dst[0..35]` (never aliasing `src` while reading; use two `36 B` double-buffers in SRAM).
- Empty (all-zero) grid behavior is explicitly defined for every op.

### 3.1 Opcode Table (`0..27`)

| Opcode | Mnemonic | Exact `6×6` Semantics (`y in 0..5, x in 0..5`, `idx = y * 6 + x`) |
|---:|---|---|
| `0` | `ROT90` | 90° CW: `dst[x * 6 + (5 - y)] = src[y * 6 + x]` |
| `1` | `ROT180` | 180°: `dst[(5 - y) * 6 + (5 - x)] = src[y * 6 + x]` |
| `2` | `ROT270` | 90° CCW: `dst[(5 - x) * 6 + y] = src[y * 6 + x]` |
| `3` | `FLIP_H` | Left↔Right: `dst[y * 6 + (5 - x)] = src[y * 6 + x]` |
| `4` | `FLIP_V` | Top↔Bottom: `dst[(5 - y) * 6 + x] = src[y * 6 + x]` |
| `5` | `TRANSPOSE` | Main diagonal: `dst[x * 6 + y] = src[y * 6 + x]` |
| `6` | `GRAV_D` | Gravity down: zero `dst`; for each `x in 0..5`, `wy = 5`; for `y = 5..0`: if `src[y,x] != 0`: `dst[wy,x] = src[y,x]; wy -= 1` |
| `7` | `GRAV_U` | Gravity up: zero `dst`; for each `x in 0..5`, `wy = 0`; for `y = 0..5`: if `src[y,x] != 0`: `dst[wy,x] = src[y,x]; wy += 1` |
| `8` | `GRAV_L` | Gravity left: zero `dst`; for each `y in 0..5`, `wx = 0`; for `x = 0..5`: if `src[y,x] != 0`: `dst[y,wx] = src[y,x]; wx += 1` |
| `9` | `GRAV_R` | Gravity right: zero `dst`; for each `y in 0..5`, `wx = 5`; for `x = 5..0`: if `src[y,x] != 0`: `dst[y,wx] = src[y,x]; wx -= 1` |
| `10` | `SHIFT_R` | Zero-fill shift right by 1: `dst[y, 0] = 0`; for `x = 1..5`: `dst[y, x] = src[y, x - 1]` |
| `11` | `SHIFT_D` | Zero-fill shift down by 1: `dst[0, x] = 0`; for `y = 1..5`: `dst[y, x] = src[y - 1, x]` |
| `12` | `MIRROR_L2R` | Mirror left half to right: for `y in 0..5, x in 0..2`: `v = src[y,x]; dst[y,x] = v; dst[y, 5-x] = v` |
| `13` | `MIRROR_T2B` | Mirror top half to bottom: for `y in 0..2, x in 0..5`: `v = src[y,x]; dst[y,x] = v; dst[5-y, x] = v` |
| `14` | `FILL_BBOX` | Find `[min_x..max_x, min_y..max_y]` of all non-zero cells + color counts `cnt[1..3]`. If grid all `0`: `dst = 0`. Else pick `c_fill in {1,2,3}` with max `cnt[c]` (ties broken by lowest ID `1 < 2 < 3`). For all `(x,y)`: keep `src[y,x]` if non-zero; else `c_fill` if inside bbox; else `0`. |
| `15` | `OUTLINE` | 1px 4-connected halo: if `src[y,x] != 0`: `dst[y,x] = src[y,x]`. Else compute `m = max` of in-bounds 4-neighbors (`up, down, left, right`; `0` if all `0`). If `m == 0`: `dst[y,x] = 0`; else `dst[y,x] = 1 if m == 3 else m + 1` (`1->2, 2->3, 3->1`). Empty grid -> all `0`. |
| `16` | `HOLLOW_INNER` | If `src[y,x] != 0` AND `1 <= x <= 4` AND `1 <= y <= 4` AND all 4 neighbors (`up, down, left, right`) are `!= 0`: `dst[y,x] = 0`; else `dst[y,x] = src[y,x]`. Empty grid -> all `0`. |
| `17` | `TILE_2X2` | Tile top-left `3×3` quadrant: `dst[y, x] = src[(y % 3) * 6 + (x % 3)]` (`mod3 = [0,1,2,0,1,2]`). |
| `18` | `SWAP_1_2` | Color LUT `[0, 2, 1, 3]`: `dst[i] = lut[src[i]]` |
| `19` | `SWAP_2_3` | Color LUT `[0, 1, 3, 2]`: `dst[i] = lut[src[i]]` |
| `20` | `SWAP_1_3` | Color LUT `[0, 3, 2, 1]`: `dst[i] = lut[src[i]]` |
| `21` | `C1_TO_C2` | Color LUT `[0, 2, 2, 3]`: `dst[i] = lut[src[i]]` |
| `22` | `C2_TO_C3` | Color LUT `[0, 1, 3, 3]`: `dst[i] = lut[src[i]]` |
| `23` | `C3_TO_C1` | Color LUT `[0, 1, 2, 1]`: `dst[i] = lut[src[i]]` |
| `24` | `DEL_C1` | Color LUT `[0, 0, 2, 3]`: `dst[i] = lut[src[i]]` |
| `25` | `DEL_C2` | Color LUT `[0, 1, 0, 3]`: `dst[i] = lut[src[i]]` |
| `26` | `INVERT_BG` | Color LUT `[1, 0, 0, 0]`: `dst[i] = lut[src[i]]` (empty grid -> all `1`) |
| `27` | `HALT` | Terminate bytecode execution |

### 3.2 Special LLM Input Token

- Token `28` = `<BOS>` (fed as `prev_tok` at `step = 0`; `VOCAB_SIZE = 29`, `M_OUT = 28`).

---

## 4. Shared Lookup Tables (Exact Formulas, Page-Aligned)

1. **`SIGMOID_LUT[256]` (`uint8`, offset `0x0100`)**:
   ```python
   SIGMOID_LUT[u] = round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))
   ```
2. **`TANH_LUT[256]` (`int8`, offset `0x0200`)**:
   ```python
   TANH_LUT[u] = round(127.0 * math.tanh((u - 128) / 32.0))
   ```
3. **`EXP_LUT[256]` (`uint8`, `0..31`, offset `0x0300`)**:
   - Stored verbatim in `arc_llm.bin` (default temperature `T = 1.15` at `LOGIT_SCALE = 16.0`: `round(31.0 * math.exp(-d / 18.4))`, with `EXP_LUT[0] = 31`).
   - Since `top_k = 8`, `31 <= sum_w <= 248 < 256` (fits cleanly in `uint8`).

---

## 5. Engine A: Pure-Integer 1.58-Bit REPL Encoder + MinGRU Synthesizer

- **Hyperparameters**: `F_in = 352`, `D_enc = 128`, `D = 96`, `D_ff = 96`, `L = 3`, `V = 29`, `M_out = 28`, `top_k = 8`, `min_ops = 1`, `max_ops = 4` (`max_len = 5` incl. `HALT`), `n_tries = 12`.
- **Uniform 1.58-Bit Ternary Matrix-Vector Kernel (`scaled_dot`)**:
  - Identical to `DSFX` v1 (`snes-ai-demoscene/ml/SPEC.md` §5.1)!
  - Binary layout of an `M × K` ternary block (`K % 4 == 0`, size `M * (K // 4) + M + 2` bytes):
    1. `W_packed[M * (K // 4)]`: 4 trits/byte, LSB-first (`bits 1:0 = k+0`, ..., `7:6 = k+3`; `00 -> 0`, `01 -> +1`, `10 -> -1`, `11 -> 0`).
    2. `bias_i8[M]`: signed `int8` in `[-127, +127]`.
    3. `mult_q15`: `uint16` LE in `[0, 32767]`.
  - Exact row computation (`m in 0..M-1`, `vec[0..K-1]` signed `int8`):
    ```python
    acc = sum(w[m, k] * vec[k] for k in range(K))  # guaranteed |acc| <= 16,256 < 32,767 (exact int16!)
    val = (acc * mult_q15) >> 15                   # exact GSU-2 FMULT; ROL
    out = clamp_i8(val + bias_i8[m])               # [-127, +127]
    ```

### 5.1 Spatial & Relational Feature Extractor (`extract_features(cur, out) -> feat[352]`, `int8`)

Pure zero-division integer extraction from one `6×6` grid pair `(cur[36], out[36])` (`cur[i], out[i] in {0..3}`):

| Slice | Count | Formula (all fit in `int8 [-127, 127]`) | Worst-case L1 sum |
|---|---:|---|---:|
| `0..143` | `144` | `cur` one-hot: `feat[i*4 + cur[i]] = 64` (`i in 0..35`), else `0` | `2,304` |
| `144..287` | `144` | `out` one-hot: `feat[144 + i*4 + out[i]] = 64` (`i in 0..35`), else `0` | `2,304` |
| `288..291` | `4` | `cur_cnt[c] * 3` for `c in 0..3` | `108` |
| `292..295` | `4` | `out_cnt[c] * 3` for `c in 0..3` | `108` |
| `296..299` | `4` | `clamp_i8((out_cnt[c] - cur_cnt[c]) * 3)` for `c in 0..3` | `216` |
| `300..315` | `16` | Color confusion `C[a][b] * 3` at `300 + a*4 + b`: `count(cur[i]==a and out[i]==b) * 3` | `108` |
| `316..319` | `4` | `cur` bbox `[min_x, max_x, min_y, max_y] * 20` (all `-20` if `cur` is all zeros) | `400` |
| `320..323` | `4` | `out` bbox `[min_x, max_x, min_y, max_y] * 20` (all `-20` if `out` is all zeros) | `400` |
| `324..329` | `6` | `cur_row_nz[y] * 20` (`count(x: cur[y,x] != 0) * 20`, `y in 0..5`) | `720` |
| `330..335` | `6` | `cur_col_nz[x] * 20` (`count(y: cur[y,x] != 0) * 20`, `x in 0..5`) | `720` |
| `336..341` | `6` | `out_row_nz[y] * 20` (`count(x: out[y,x] != 0) * 20`, `y in 0..5`) | `720` |
| `342..347` | `6` | `out_col_nz[x] * 20` (`count(y: out[y,x] != 0) * 20`, `x in 0..5`) | `720` |
| `348` | `1` | `same_all * 3` (`count(i: cur[i] == out[i]) * 3`) | `108` |
| `349` | `1` | `same_nz * 3` (`count(i: cur[i] != 0 and out[i] != 0) * 3`) | `108` |
| `350` | `1` | `out_lr_sym * 6` (`count(y in 0..5, x in 0..2: out[y,x] == out[y,5-x]) * 6`) | `108` |
| `351` | `1` | `out_tb_sym * 6` (`count(y in 0..2, x in 0..5: out[y,x] == out[5-y,x]) * 6`) | `108` |

- **Overflow Proof**: Total `sum(|feat[k]|) <= 9,260 << 32,767` in `W_enc1`, `<= 16,256` in `W_enc2`, `<= 12,192` in all `LAYERS` & `LM_HEAD`. Signed `int16` overflow is mathematically impossible!

### 5.2 Shared Example-Pair Encoder (`encode_pair(cur1, out1, cur2, out2) -> ctx[96]`)

```python
# Shared 2-layer 1.58-bit MLP for Example 1:
f1 = extract_features(cur1, out1)                                      # int8[352]
h1[m] = max(0, scaled_dot(W_enc1[m], f1, mult_enc1, b_enc1[m]))        # m = 0..127, int8 [0..127]
e1[k] = scaled_dot(W_enc2[k], h1, mult_enc2, b_enc2[k])                # k = 0..95,  int8 [-127..127]

# Exact same weights for Example 2:
f2 = extract_features(cur2, out2)                                      # int8[352]
h2[m] = max(0, scaled_dot(W_enc1[m], f2, mult_enc1, b_enc1[m]))        # m = 0..127
e2[k] = scaled_dot(W_enc2[k], h2, mult_enc2, b_enc2[k])                # k = 0..95

# Symmetric average context:
ctx[k] = clamp_i8((e1[k] + e2[k]) >> 1)                                # k = 0..95, int8 [-127..127]
```

### 5.3 Execution-Guided REPL + 3-Layer MinGRU Decoder (`try_one`)

Each candidate try (`try_idx in 0..11`) runs as follows:

1. **Init**: `h[0..2][0..95] = 0`, `cur1 = copy(ex1_in)`, `cur2 = copy(ex2_in)`, `prev_tok = 28` (`<BOS>`), `prog = []`.
2. **Loop `step = 0, 1, 2, 3, 4`**:
   - If `step == 4`: append `27` (`HALT`) to `prog` and break immediately (do NOT run forward step or advance `rng`).
   - **Context**:
     - If `step == 0`: `ctx = CTX0` (precomputed once by `V_CMD = 0`).
     - Else (`step >= 1`): `ctx = encode_pair(cur1, ex1_out, cur2, ex2_out)` (live REPL state feedback!).
   - **Input Mixing**: `x[k] = clamp_i8(EMB[prev_tok, k] + ctx[k])` for `k = 0..95`.
   - **3-Layer 1.58-Bit MinGRU (`l = 0, 1, 2`)**:
     ```python
     # MinGRU Gate & Candidate (in-place on h[l][i], i = 0..95):
     z_pre = scaled_dot(W_z[l][i], x, mult_z[l], b_z[l][i])
     h_pre = scaled_dot(W_h[l][i], x, mult_h[l], b_h[l][i])
     z_u8  = SIGMOID_LUT[z_pre + 128]
     ht_i8 = TANH_LUT[h_pre + 128]
     num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
     h[l][i] = clamp_i8((num >> 8) - 128)
     # Output residual (in-place on x[j], j = 0..95):
     x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l], mult_o[l], b_o[l][j]))
     # ReLU FFN residual:
     tmp[m] = max(0, scaled_dot(W_up[l][m], x, mult_up[l], b_up[l][m]))   # m = 0..95
     x[j]   = clamp_i8(x[j] + scaled_dot(W_dn[l][j], tmp, mult_dn[l], b_dn[l][j]))
     ```
   - **LM Head**: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])` for `v = 0..27`.
   - **Mask**: if `step == 0`: `logits[27] = -128` (`HALT` suppressed at step 0 -> `min_ops = 1`).
   - **Selection**:
     - **`try_idx == 0` (Greedy `pass@1`)**: `next_tok = argmax_{v in 0..27} logits[v]` (strict `>` so lower ID wins ties; `rng` unchanged).
     - **`try_idx >= 1` (Top-8 Division-Free Sample)**:
       - Insert `(v, logits[v])` for `v = 0..27` ascending into descending `top[0..7]` using strict `>`.
       - `max_l = top_val[0]`, `sum_w = 0`; for `i = 0..7`: `w[i] = EXP_LUT[min(255, max_l - top_val[i])]`, `sum_w += w[i]`.
       - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
       - `thresh = ((rng & 0xFF) * sum_w) >> 8` (GSU-2 `UMULT` + `HIB`).
       - `acc = 0`; pick first `i in 0..7` with `(acc := acc + w[i]) > thresh`; `next_tok = top_idx[i]`.
   - Append `next_tok` to `prog`.
   - If `next_tok == 27` (`HALT`): break!
   - **Execute Immediately on Both Examples**:
     - `cur1 = apply_op(next_tok, cur1)`
     - `cur2 = apply_op(next_tok, cur2)`
   - **Execution-Guided Early Stop**:
     - If `match(cur1, ex1_out) == 36` AND `match(cur2, ex2_out) == 36`:
       - Append `27` (`HALT`) to `prog` and break immediately!
   - `prev_tok = next_tok`.
3. **Output**: `prog[0..prog_len-1]`, `prog_len` (`2..5`), `ex1_score` (`0..36`), `ex2_score` (`0..36`), `cur1[36]`, `cur2[36]`, `rng`.

### 5.4 Best-of-12 Search Schedule & GSU-2 Command Split

- **`V_CMD = 0 (ENCODE)`**:
  - Computes `CTX0[96] = encode_pair(ex1_in, ex1_out, ex2_in, ex2_out)` in SRAM.
  - Initializes `rng = seed_u16 & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
- **`V_CMD = 1 (TRY_ONE)`**:
  - Runs §5.3 for `try_idx` (`0..11`) using `CTX0` and current `rng` -> outputs `prog`, `prog_len`, `ex1_score`, `ex2_score`, `cur1`, `cur2`, updated `rng`.
  - Caller (65C816 / reference) tracks best candidate (`total_score > best_score`, strict `>` so earlier try wins ties), stops immediately if `total_score == 72`, else continues up to `try_idx = 11`.
- **`V_CMD = 2 (RUN_VM)`**:
  - Executes `vm_prog[0 .. vm_prog_len - 1]` (stopping at `HALT = 27`) on `vm_grid_in[36]` -> `vm_grid_out[36]`. Used both for unseen `Test_In -> Test_Out` and for `(X) STEP CODE` prefix animation!

---

## 6. `arc_llm.bin` Binary Layout (`57,600 B = 0xE100`, Single Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"ARCS"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `d_enc` | `128` |
| `0x09` | 1 | `uint8` | `vocab_size` | `29` |
| `0x0A` | 1 | `uint8` | `m_out` | `28` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `max_ops` | `4` |
| `0x0D` | 1 | `uint8` | `n_tries` | `12` |
| `0x0E` | 1 | `uint8` | `n_puzzles` | `12` |
| `0x0F` | 1 | `uint8` | `grid_dim` | `6` |
| `0x10` | 2 | `uint16` | `f_in` | `352` (`0x0160`) |
| `0x12` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x14` | 2 | `uint16` | `off_enc` | `0x0400` (`1,024`) |
| `0x16` | 2 | `uint16` | `off_emb` | `0x3CE4` (`15,588`) |
| `0x18` | 2 | `uint16` | `off_layers` | `0x47C4` (`18,372`) |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0xD482` (`54,402`) |
| `0x1C` | 2 | `uint16` | `off_puzzles` | `0xD800` (`55,296`) |
| `0x1E` | 2 | `uint16` | `total_bytes` | `0xE100` (`57,600`) |
| `0x20` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x22` | 2 | `uint16` | `flags` | `0` |
| `0x24` | 28 | `uint8[28]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xE0FF`, LUTs & Puzzles Page-Aligned!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `11,394 B` | `W_enc1` (`128 × 352` ternary block: `11,264` packed + `128` bias + `2` `mult_q15`) |
| `0x3082` | `3,170 B` | `W_enc2` (`96 × 128` ternary block: `3,072` packed + `96` bias + `2` `mult_q15`) |
| `0x3CE4` | `2,784 B` | `EMB[29][96]` (`int8`) |
| `0x47C4` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`, each `96 × 96` = `2,402 B`) |
| `0xD482` | `702 B` | `LM_HEAD` (`28 × 96` ternary block: `672` packed + `28` bias + `2` `mult_q15`) |
| `0xD740` | `192 B` | Zero padding |
| `0xD800` | `2,304 B` | `PUZZLES[0..11]` (`12 × 192 B` built-in held-out OOD puzzles) |
| **`0xE100`** | **`57,600 B`** | **End of file** |

### 6.3 Built-in Puzzle Record (`192 B`, zero ground-truth answers in ROM)

| Offset | Size | Type | Field |
|---:|---:|---|---|
| `0x00` | `36` | `uint8[36]` | `ex1_in` (cell values `0..3`) |
| `0x24` | `36` | `uint8[36]` | `ex1_out` |
| `0x48` | `36` | `uint8[36]` | `ex2_in` |
| `0x6C` | `36` | `uint8[36]` | `ex2_out` |
| `0x90` | `36` | `uint8[36]` | `test_in` |
| `0xB4` | `10` | `char[10]` | `name` (uppercase ASCII, space-padded) |
| `0xBE` | `2` | `uint16` | `seed_u16` (LE default LFSR seed) |
