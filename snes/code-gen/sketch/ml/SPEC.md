# `SKTC` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@sketch-ml` (`snes-ai-sketch/ml/`) and `@sketch-rom` (`snes-ai-sketch/rom/`) for **Open-Ended Code-Gen #1 — SNES Residual Error-Guided Sketch-to-Bytecode ("Draw Anything → SNES Writes Bytecode to Code It")**.

The **ENTIRE** binary (`sketch_llm.bin` = **`62,896 B` = `0xF5B0` < `65,536 B`**) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during both neural residual encoding, autoregressive decoding, and live CSG primitive rasterization!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-sketch/rom/src/gsu_sketch.asm`) and the pure-integer Python reference (`snes-ai-sketch/ml/ref_sketch.py`) MUST implement every equation, rounding rule, clamp, tie-break, rasterizer loop, and SmartBeam candidate order below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- `relu_i8(x)`: `x if x > 0 else 0` (`[0, 127]`).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `sketch_llm.bin` are **little-endian**.
- Zero floating-point arithmetic anywhere at inference or rasterization time.

---

## 2. Canvas & Embedded 12 OOD Showcase Presets

- **Canvas Grid**: `16 × 16` binary grid stored in Cart SRAM as `256` bytes (`uint8` values strictly `0` or `1`, row-major `idx = y * 16 + x`, `0 <= x < 16`, `0 <= y < 16`).
  - `TARGET[256]`: User's drawn sketch or loaded preset (`0` = empty, `1` = ink).
  - `RENDERED[256]`: Current AI reconstruction canvas (`0` or `1`), zeroed on `INIT`.
  - `CAND[256]` / `BEST_CANV[256]`: Scratch canvases for on-chip execution verification.
- **Residual Diff Classification** (for live `X` Residual Diff Overlay on SNES):
  - `TARGET=1, RENDERED=1` → **MATCHED** (cyan)
  - `TARGET=1, RENDERED=0` → **MISSING** (emerald)
  - `TARGET=0, RENDERED=1` → **OVERDRAWN** (coral)
  - `TARGET=0, RENDERED=0` → **EMPTY** (dark backdrop)
- **Embedded 12 OOD Presets (`0x0080..0x025F`)**:
  - `PRESET_BITMAPS[12][32]` (`384 B`): 12 iconic never-in-training shapes (`HEART`, `SMILEY`, `HOUSE`, `SWORD`, `STAR`, `CROWN`, `MUG`, `CAT`, `TREE`, `LETTER A`, `INVADER`, `KEY`).
    - Bitpacking per shape (`32 B` = 16 rows × `uint16` LE): for row `y = 0..15`, `lo = bmp[2*y]`, `hi = bmp[2*y + 1]`, `word = lo | (hi << 8)`, pixel `(x, y) = (word >> x) & 1` for `x = 0..15` (LSB-first: bit `0` of `lo` is `x=0`, bit `7` of `hi` is `x=15`).
  - `PRESET_NAMES[12][8]` (`96 B`): 8-byte space-padded uppercase ASCII names (no NUL terminator).

---

## 3. Engine B: `16×16` CSG Drawing Bytecode ISA (`10` Opcodes, `4 B`/Instr)

Each synthesized program contains `1..8` instructions (`MAX_STEPS = 8`, max `32 B` in `PROG_BUF[8][4]`).
Every instruction is **4 bytes**: `(op, x, y, param)`:
- `op` (`uint8`, `0..9`)
- `x` (`uint8`, `0..15`)
- `y` (`uint8`, `0..15`)
- `param` (`uint8`): packed `(p1 << 4) | p2`, where `p1 = (param >> 4) & 0x0F` (`0..15`) and `p2 = param & 0x0F` (`0..15`).

### 3.1 Exact Integer Lookup Tables (`0x0040..0x0069`)

1. **`R2_LUT[16]` (`uint8`)** — 16 discrete squared disc radii:
   `[0, 1, 2, 4, 5, 8, 10, 13, 17, 20, 25, 29, 34, 40, 49, 64]`
2. **`SQ_LUT[16]` (`uint8`)** — exact squares `d * d` for `d = 0..15`:
   `[0, 1, 4, 9, 16, 25, 36, 49, 64, 81, 100, 121, 144, 169, 196, 225]`
3. **`P2_MAX[10]` (`uint8`)** — maximum valid `p2` per opcode:
   `[15, 15, 0, 0, 1, 1, 3, 3, 1, 0]`

### 3.2 Exact Integer Rasterization Semantics (`rasterize(canvas, op, x, y, param)`)

All coordinates are clipped to `0 <= px < 16`, `0 <= py < 16`.

| `op` | Mnemonic | Write | Exact Integer Loop (`p1 = param >> 4`, `p2 = param & 0x0F`) |
|---:|---|---|---|
| `0` | `RECT_ADD` | `1` | `x_end = min(15, x + p1)`, `y_end = min(15, y + p2)`; for `py = y..y_end`, `px = x..x_end`: `canvas[py*16 + px] = 1` |
| `1` | `RECT_SUB` | `0` | Same box `[x..x_end] × [y..y_end]`: `canvas[py*16 + px] = 0` (erase!) |
| `2` | `CIRC_ADD` | `1` | `r2 = R2_LUT[p1]`; for `py = 0..15`: `dy2 = SQ_LUT[abs(py - y)]`; if `dy2 <= r2`: for `px = 0..15`: if `dy2 + SQ_LUT[abs(px - x)] <= r2`: `canvas[py*16 + px] = 1` |
| `3` | `CIRC_SUB` | `0` | Same disc `dy2 + dx2 <= R2_LUT[p1]`: `canvas[py*16 + px] = 0` (erase disc!) |
| `4` | `HLINE_ADD` | `1` | `thick = (p2 & 1) + 1`, `x_end = min(15, x + p1)`, `y_end = min(15, y + thick - 1)`; fill `[x..x_end] × [y..y_end]` with `1` |
| `5` | `VLINE_ADD` | `1` | `thick = (p2 & 1) + 1`, `x_end = min(15, x + thick - 1)`, `y_end = min(15, y + p1)`; fill `[x..x_end] × [y..y_end]` with `1` |
| `6` | `DIAG_R_ADD` | `1` | `thick = (p2 & 3) + 1`; for `i = 0..p1`: `py = y + i`; if `py >= 16`: break; for `t = 0..thick-1`: `px = x + i + t`; if `0 <= px < 16`: `canvas[py*16 + px] = 1` |
| `7` | `DIAG_L_ADD` | `1` | `thick = (p2 & 3) + 1`; for `i = 0..p1`: `py = y + i`; if `py >= 16`: break; for `t = 0..thick-1`: `px = x - i - t`; if `0 <= px < 16`: `canvas[py*16 + px] = 1` |
| `8` | `TRI_ADD` | `1` | `d = p2 & 1`; for `dy = 0..p1`: `py = (y + dy)` if `d == 0` (upright) else `(y - dy)` (inverted); if `0 <= py < 16`: `x0 = max(0, x - dy)`, `x1 = min(15, x + dy)`; for `px = x0..x1`: `canvas[py*16 + px] = 1` |
| `9` | `HALT` | — | No-op; stops execution/synthesis (`x = y = param = 0`) |

---

## 4. Engine A: Pure-Integer 1.58-Bit Residual-to-Bytecode Network

- **Hyperparameters**: `K_IN = 576`, `D = 128`, `N_OPS = 10`, `MAX_STEPS = 8`.
- **SRAM State (`< 2.2 KB` total)**:
  - `TARGET[256]`, `RENDERED[256]`, `CAND[256]`, `BEST_CANV[256]` (`1,024 B`)
  - `v_in[576]` (`int8`, `576 B`)
  - `h[128]`, `s1[128]`, `s2[128]`, `s3[128]`, `s4[128]`, `tmp[128]` (`768 B`)
  - `logits[16]` (`int8`, `16 B`), `PROG_BUF[8][4]` (`32 B`), scalars (`cur_inter`, `cur_union`, `iou_pct`, `step_count`, `done`, `n_cands_tested`).

### 4.1 Uniform 1.58-Bit Ternary Matrix-Vector Kernel (`scaled_dot`)

Identical to `snes-ai-demoscene/ml/SPEC.md` (`FMULT; ROL` hardware kernel) and used by ALL 14 ternary linear blocks (`W_enc1..5`, `W_ar0..3`, `W_head_op/x/y/p1/p2`):

- Binary layout of an `M × K` ternary block (`K % 4 == 0`, size `M * (K // 4) + M + 2` bytes):
  1. `W_packed[M * (K // 4)]`: 4 trits per byte, LSB-first (`bits 1:0 = k+0`, `3:2 = k+1`, `5:4 = k+2`, `7:6 = k+3`).
     - Trit decode: `00 -> 0`, `01 -> +1`, `10 -> -1`, `11 -> 0`.
  2. `bias_i8[M]`: per-row signed `int8` in `[-127, +127]`.
  3. `mult_q15`: per-matrix `uint16` LE in `[0, 32767]`.
- Exact row computation for output row `m in 0..M-1` given `vec[0..K-1]`:
  ```python
  acc = sum(w[m, k] * vec[k] for k in range(K))  # exact int16!
  val = (acc * mult_q15) >> 15                   # exact GSU-2 FMULT; ROL
  out = clamp_i8(val + bias_i8[m])               # clamped to [-127, +127]
  ```
- **Guaranteed `int16` Overflow Safety**:
  - For `W_enc1` (`K = 576`): every `v_in[k] ∈ [-48, +48]` → `|acc| <= 576 * 48 = 27,648 <= 32,767`!
  - For all `K = 128` blocks: every activation `∈ [-127, +127]` → `|acc| <= 128 * 127 = 16,256 <= 32,767`!

### 4.2 Live `576`-Dim Spatial Residual Feature Vector (`build_features(TARGET, RENDERED)`)

Computed freshly from `(TARGET, RENDERED)` at the start of every synthesis step `k`:

1. `v_in[0 .. 255]` (`16×16` signed residual, row-major `y*16 + x`):
   - `r = TARGET[idx] - RENDERED[idx]` (`-1, 0, +1`)
   - `v_in[idx] = r * 48` (`+48` = missing, `0` = matched/empty, `-48` = overdrawn)
2. `v_in[256 .. 511]` (`16×16` target silhouette, row-major `y*16 + x`):
   - `v_in[256 + idx] = +48 if TARGET[idx] == 1 else -48`
3. `v_in[512 .. 527]` (`16` row-sums of missing pixels × 3, `0..48`):
   - `v_in[512 + y] = 3 * count(x in 0..15 : TARGET[y*16+x]==1 and RENDERED[y*16+x]==0)`
4. `v_in[528 .. 543]` (`16` col-sums of missing pixels × 3, `0..48`):
   - `v_in[528 + x] = 3 * count(y in 0..15 : TARGET[y*16+x]==1 and RENDERED[y*16+x]==0)`
5. `v_in[544 .. 559]` (`16` row-sums of overdrawn pixels × 3, `0..48`):
   - `v_in[544 + y] = 3 * count(x in 0..15 : TARGET[y*16+x]==0 and RENDERED[y*16+x]==1)`
6. `v_in[560 .. 575]` (`16` col-sums of overdrawn pixels × 3, `0..48`):
   - `v_in[560 + x] = 3 * count(y in 0..15 : TARGET[y*16+x]==0 and RENDERED[y*16+x]==1)`

### 4.3 Visual Encoder Forward Pass (`encode(v_in) -> h[128]`, runs ONCE per step!)

```python
# Layer 1: 576 -> 128 + ReLU
for i in range(128):
    h[i] = relu_i8(scaled_dot(W_enc1[i], v_in, mult_enc1, b_enc1[i]))

# ResFFN Block 1: 128 -> 128 -> 128
for i in range(128):
    tmp[i] = relu_i8(scaled_dot(W_enc2[i], h, mult_enc2, b_enc2[i]))
for i in range(128):
    h[i] = clamp_i8(h[i] + scaled_dot(W_enc3[i], tmp, mult_enc3, b_enc3[i]))

# ResFFN Block 2: 128 -> 128 -> 128
for i in range(128):
    tmp[i] = relu_i8(scaled_dot(W_enc4[i], h, mult_enc4, b_enc4[i]))
for i in range(128):
    h[i] = clamp_i8(h[i] + scaled_dot(W_enc5[i], tmp, mult_enc5, b_enc5[i]))
```

### 4.4 Autoregressive Transition Step (`ar_step(s_in, emb_row, W_ar) -> s_out[128]`)

Shared exact formula for all 4 autoregressive conditioning steps (`W_ar0` with `EMB_OP[op]`, `W_ar1` with `EMB_X[x]`, `W_ar2` with `EMB_Y[y]`, `W_ar3` with `EMB_P1[p1]`):

```python
for i in range(128):
    tmp[i] = relu_i8(clamp_i8(s_in[i] + emb_row[i]))
for i in range(128):
    s_out[i] = clamp_i8(s_in[i] + scaled_dot(W_ar[i], tmp, mult_ar, b_ar[i]))
```

### 4.5 Deterministic Top-K Selection (Lower Token ID Wins Ties)

Given `logits[0 .. N-1]` (`int8` in `[-127, +127]`) and `K <= N`:
- Initialize `top_idx[0..K-1] = -1`, `top_val[0..K-1] = -129`.
- For `v = 0 .. N-1` ascending:
  - Insert `(v, logits[v])` into descending `top[0..K-1]` at the first position `p` where `logits[v] > top_val[p]` (strict `>`), shifting entries `p..K-2` right by 1.

### 4.6 On-Chip Execution-Verified SmartBeam Rollout (`STEP` Command)

At step `k = step_count` (`0 <= k < 8`):

1. **Early Termination Guard**:
   - Compute `cur_inter = count(RENDERED[i]==1 and TARGET[i]==1)` and `cur_union = count(RENDERED[i]==1 or TARGET[i]==1)`.
   - If `cur_union == 0` (blank sketch) OR `cur_inter == cur_union` (100% exact pixel match!) OR `k >= 8`:
     - If `k < 8`: write `(9, 0, 0, 0)` (`HALT`) to `PROG_BUF[k]`.
     - Set `done = 1`, `iou_pct = 100 if cur_union > 0 else 0`, and return immediately!
2. **Encode Live Residual**:
   - Build `v_in[576]`, run `h = encode(v_in)`.
   - Compute `logits_op[0..9] = scaled_dot(W_head_op, h)`.
3. **SmartBeam Candidate Evaluation (exact fixed deterministic tree, up to 16 candidates)**:
   - Initialize `best_inter = cur_inter`, `best_union = cur_union`, `found = False`.
   - Select `top_ops = topk(logits_op[0..8], K=3)` (note: `HALT=9` excluded from proposals; execution verification decides halting!).
   - Loop `oi = 0..2`, `op = top_ops[oi]`:
     - `s1 = ar_step(h, EMB_OP[op], W_ar0)`
     - `logits_x[0..15] = scaled_dot(W_head_x, s1)`
     - `kx = 2 if oi < 2 else 1`; `top_xs = topk(logits_x[0..15], K=kx)`
     - Loop `xi = 0..kx-1`, `x = top_xs[xi]`:
       - `s2 = ar_step(s1, EMB_X[x], W_ar1)`
       - `logits_y[0..15] = scaled_dot(W_head_y, s2)`
       - `ky = 2 if oi == 0 else 1`; `top_ys = topk(logits_y[0..15], K=ky)`
       - Loop `yi = 0..ky-1`, `y = top_ys[yi]`:
         - `s3 = ar_step(s2, EMB_Y[y], W_ar2)`
         - `logits_p1[0..15] = scaled_dot(W_head_p1, s3)`
         - `kp1 = 2 if (oi == 0 and xi == 0 and yi == 0) else 1`; `top_p1s = topk(logits_p1[0..15], K=kp1)`
         - Loop `pi = 0..kp1-1`, `p1 = top_p1s[pi]`:
           - If `P2_MAX[op] == 0` (`CIRC_ADD` / `CIRC_SUB`):
             - `top_p2s = [0]` (skip `W_ar3` and `W_head_p2`!)
           - Else:
             - `s4 = ar_step(s3, EMB_P1[p1], W_ar3)`
             - `logits_p2[0..P2_MAX[op]] = scaled_dot(W_head_p2[0..P2_MAX[op]], s4)`
             - `top_p2s = topk(logits_p2[0..P2_MAX[op]], K=2)`
           - Loop `p2 in top_p2s`:
             - Copy `RENDERED[0..255]` → `CAND[0..255]`
             - `rasterize(CAND, op, x, y, (p1 << 4) | p2)`
             - Compute `inter`, `union` of `(CAND, TARGET)`
             - **Exact Division-Free Improvement Check** (`uint16`-safe!):
               Candidate strictly beats `(best_inter, best_union)` iff:
               ```python
               if union > 0 and best_inter < best_union:
                   if (inter == union) or (inter * best_union > best_inter * union):
                       best_inter, best_union = inter, union
                       best_cmd = (op, x, y, (p1 << 4) | p2)
                       BEST_CANV[:] = CAND[:]
                       found = True
               ```
               *(Proof of `uint16` safety: whenever `best_inter < best_union <= 256` and `inter < union <= 256`, both `inter <= 255` and `best_inter <= 255`, so `inter * best_union <= 255 * 256 = 65,280 <= 65,535` and `best_inter * union <= 65,280 <= 65,535` — exact unsigned 16-bit comparison, ZERO 32-bit math, ZERO division!)*
4. **Commit Step Result**:
   - If `found`:
     - Write `best_cmd` to `PROG_BUF[k]`
     - Copy `BEST_CANV[0..255]` → `RENDERED[0..255]`
     - `cur_inter = best_inter`, `cur_union = best_union`
     - `iou_pct = (cur_inter * 100) // cur_union` (`0` if `cur_union == 0`)
     - `step_count = k + 1`
     - If `step_count == 8` or `cur_inter == cur_union`: `done = 1`
   - Else (no candidate improved IoU → guaranteed monotonic IoU!):
     - Write `(9, 0, 0, 0)` (`HALT`) to `PROG_BUF[k]`
     - `done = 1` (do not increment `step_count` past `k`? Wait — let's lock: `prog_len = k + 1` includes the `HALT` instruction if `k < 8`, while `rendered_steps = k` is the count of non-HALT drawing primitives committed. Specifically: `PROG_BUF[k] = (9, 0, 0, 0)`, `step_count = k + 1`, `done = 1`!)

---

## 5. SRAM Command API (65C816 ↔ SuperFX GSU-2)

- **`CMD = 0 (INIT)`**:
  - Clear `RENDERED[0..255] = 0`, clear `PROG_BUF[0..31] = 0`.
  - Compute `cur_inter = 0`, `cur_union = count(TARGET[i] == 1)`, `iou_pct = 0`, `step_count = 0`, `done = (1 if cur_union == 0 else 0)`.
- **`CMD = 1 (STEP)`**:
  - If `done == 0` and `step_count < 8`: execute one residual-guided SmartBeam step (Section 4.6).
- **`CMD = 2 (REPLAY)`** (given `replay_n` in `0..8`):
  - Clear `RENDERED[0..255] = 0`.
  - For `i = 0 .. replay_n - 1`: if `PROG_BUF[i].op == 9` (`HALT`), break; else `rasterize(RENDERED, PROG_BUF[i])`.
  - Recompute `cur_inter`, `cur_union`, `iou_pct = (cur_inter * 100) // cur_union` (`0` if `cur_union == 0`).

---

## 6. `sketch_llm.bin` Binary Layout (`62,896 B` = `0xF5B0`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"SKTC"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `d_model` | `128` |
| `0x06` | 1 | `uint8` | `n_ops` | `10` |
| `0x07` | 1 | `uint8` | `max_steps` | `8` |
| `0x08` | 1 | `uint8` | `n_presets` | `12` |
| `0x09` | 1 | `uint8` | `grid_size` | `16` |
| `0x0A` | 2 | `uint16` | `k_in` | `576` (`0x0240`) |
| `0x0C` | 2 | `uint16` | `off_luts` | `0x0040` (`64`) |
| `0x0E` | 2 | `uint16` | `off_presets` | `0x0080` (`128`) |
| `0x10` | 2 | `uint16` | `off_emb` | `0x0280` (`640`) |
| `0x12` | 2 | `uint16` | `off_enc` | `0x1F80` (`8,064`) |
| `0x14` | 2 | `uint16` | `off_ar` | `0xAA0A` (`43,530`) |
| `0x16` | 2 | `uint16` | `off_heads` | `0xEC12` (`60,434`) |
| `0x18` | 2 | `uint16` | `total_bytes` | `0xF5B0` (`62,896`) |
| `0x1A` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` field zeroed) |
| `0x1C` | 2 | `uint16` | `flags` | `0` |
| `0x1E` | 34 | `uint8[34]` | `reserved` | All zeros |

### 6.2 Exact Section Map (`0x0040..0xF5AF`)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `16 B` | `R2_LUT[16]` (`uint8`) |
| `0x0050` | `16 B` | `SQ_LUT[16]` (`uint8`) |
| `0x0060` | `10 B` | `P2_MAX[10]` (`uint8`) |
| `0x006A` | `22 B` | Zero padding |
| `0x0080` | `384 B` | `PRESET_BITMAPS[12][32]` (`uint16` LE × 16 rows per preset) |
| `0x0200` | `96 B` | `PRESET_NAMES[12][8]` (space-padded uppercase ASCII) |
| `0x0260` | `32 B` | Zero padding |
| `0x0280` | `1,280 B` | `EMB_OP[10][128]` (`int8`) |
| `0x0780` | `2,048 B` | `EMB_X[16][128]` (`int8`) |
| `0x0F80` | `2,048 B` | `EMB_Y[16][128]` (`int8`) |
| `0x1780` | `2,048 B` | `EMB_P1[16][128]` (`int8`) |
| `0x1F80` | `18,562 B` | `W_enc1` (`128 × 576` ternary block) |
| `0x6802` | `4,226 B` | `W_enc2` (`128 × 128` ternary block) |
| `0x7884` | `4,226 B` | `W_enc3` (`128 × 128` ternary block) |
| `0x8906` | `4,226 B` | `W_enc4` (`128 × 128` ternary block) |
| `0x9988` | `4,226 B` | `W_enc5` (`128 × 128` ternary block) |
| `0xAA0A` | `4,226 B` | `W_ar0` (`128 × 128`, `OP -> X`) |
| `0xBA8C` | `4,226 B` | `W_ar1` (`128 × 128`, `X -> Y`) |
| `0xCB0E` | `4,226 B` | `W_ar2` (`128 × 128`, `Y -> P1`) |
| `0xDB90` | `4,226 B` | `W_ar3` (`128 × 128`, `P1 -> P2`) |
| `0xEC12` | `332 B` | `W_head_op` (`10 × 128` ternary block) |
| `0xED5E` | `530 B` | `W_head_x` (`16 × 128` ternary block) |
| `0xEF70` | `530 B` | `W_head_y` (`16 × 128` ternary block) |
| `0xF182` | `530 B` | `W_head_p1` (`16 × 128` ternary block) |
| `0xF394` | `530 B` | `W_head_p2` (`16 × 128` ternary block) |
| `0xF5A6` | `10 B` | Zero padding (16-byte alignment) |
| **`0xF5B0`** | **`62,896 B`** | **End of file** |
