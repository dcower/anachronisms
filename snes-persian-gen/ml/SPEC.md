# `PCFX` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Neural Inference Spec

Locked between `@snes-cat-ml` and `@snes-cat-rom` (board `#141`–`#144`) for the **SNES SuperFX (GSU-2) Single-Pass 64×64 Persian Cat Generator** (`snes-persian-gen`).

Both the 21.47 MHz SuperFX GSU-2 assembly engine (`snes-persian-gen/rom/src/gsu_catgan.asm`) and the pure-integer Python reference engine (`snes-persian-gen/ml/ref_infer.py`) MUST execute every equation, rounding rule, clamp, and LUT lookup in this specification **bit-for-bit**.

---

## 1. Architecture Overview (`StyleConvNeXt-R3GAN`, 64×64 RGB)

- **Latent & Conditioning**:
  - `z_dim = 32`, `w_dim = 64`, `map_layers = 3`, `num_classes = 7`
  - SNES selectable coat classes (`coat_id` in `0..5`):
    - `0`: `ANY` (all Persian coats)
    - `1`: `WHITE` (white / cream)
    - `2`: `GINGER` (ginger / golden)
    - `3`: `SILVER` (silver / gray)
    - `4`: `BLACK` (black / smoke)
    - `5`: `CALICO` (calico / bicolor / tabby)
    - (`6`: generic cat, pretrain-only; still present in `class_emb` table)
- **Progressive Synthesis Stages** (`4×4 → 8×8 → 16×16 → 32×32 → 64×64`, `n_stages = 5`):
  - All channel widths `ch` and hidden widths `mid` are multiples of 8 (zero tail handling for 4-output-channel unrolled `UMULT` loops!).
  - Default locked widths:
    - `ch[5]  = (96, 64, 48, 32, 16)`
    - `mid[5] = (192, 128, 72, 32, 16)`
    - `blk[5] = (2, 2, 2, 1, 1)`
- **Uniform `StyleConvNeXtBlock(c, mid)`** (only 1 spatial 3×3 per block → halo = `±1` row):
  1. `h = dw_conv3x3(x)` (`pad=1`, zero-padded border using `a_u8 = 128`)
  2. `h = ChannelRMSNorm_FusedAdaMod(h, fused_gain_q12, fused_shift_q5)` (strictly per-pixel!)
  3. `h = pw1_conv1x1(h)` (`c → mid`, pixel-wise into `<= 192 B` scratch vector)
  4. `h = SILU_LUT[h]` (`256 B` LUT, `uint8 → uint8`)
  5. `h = pw2_conv1x1(h)` (`mid → c`)
  6. `x = clamp_i8(x_i8 + h_i8)` (stored back as `a_u8 = x_i8 + 128`)
- **Stage Transition (`s = 1..4`)**:
  1. `h = up_proj[s](h)` (`1×1`, `ch[s-1] → ch[s]`, applied BEFORE upsample)
  2. `h = bilinear_2x(h)` (exact integer `align_corners=False` 2× upsample directly on `a_u8`)
- **Output Head (at `64×64`)**:
  1. `h = out_norm(h)` (`ChannelRMSNorm` with static `out_norm_gamma_q12[16]`, `shift = 0`)
  2. `h = SILU_LUT[h]`
  3. `rgb = to_rgb(h)` (`1×1`, `16 → 4` padded so 4-ch unroll applies directly; outputs `uint8` `0..255`, channel 3 ignored)
  4. `4×4` Bayer dither → 15-bit SNES `BGR555` → `RGB555_LUT` (`32 KB`) → Mode 3 palette index in `4..255`.

---

## 2. Exact Fixed-Point & Integer Arithmetic

### 2.1 Tensor Representation (HWC Biased Unsigned `uint8`)
- All feature tensors live in **HWC** order `[y, x, c]` as **biased unsigned bytes**:
  - `a_u8 = a_i8 + 128` (`uint8` in `0..255`, zero = `128`).
  - Signed interpretation: `a_i8 = int(a_u8) - 128` in `[-128, +127]`, representing **Q2.5** (`1.0 = 32`, range `[-4.0, +3.96875]`).
- Helper clamps (exact integer):
  - `clamp_i8(v)  = max(-128, min(127, v))`
  - `clamp_u8(v)  = max(0, min(255, v))`
  - `clamp_i16(v) = max(-32768, min(32767, v))`
- All `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `// (1 << k)` and GSU-2 `ASR` / `FMULT`).

### 2.2 Deterministic PRNG (`(seed_u16, coat_id) → z[32]`)
- Initial 16-bit state: `state = (seed_u16 ^ 0xACE1) & 0xFFFF`
- For `i = 0 .. z_dim - 1`:
  1. `state = (state * 25173 + 13849) & 0xFFFF`
  2. `z_u8[i] = GAUSS_LUT[state >> 8]`
- `GAUSS_LUT[256]` (`uint8`, `a_i8 + 128`): exact inverse-normal quantile table:
  ```python
  # For i in 0..255: p = (i + 0.5) / 256.0, val = erfinv(2*p - 1) * sqrt(2)
  # GAUSS_LUT[i] = clamp_i8(round(val * 32.0)) + 128
  ```

### 2.3 Exact `UMULT` Conv / Linear + `FMULT` Requantize
Uniform for `map_fc`, `ada_proj`, `up_proj`, `dw_conv3x3`, `pw1`, `pw2`, and `to_rgb`:
- Weights stored as biased unsigned bytes: `w_u8 = w_i8 + 128` (`w_i8 in [-127, +127]`).
- Per-output-channel parameters:
  - `bias_folded[co]` (`int32`): `bias_raw[co] - 128 * sum_k(w_i8[co, k])`
  - `mult_q15[co]` (`int16` in `[0, 32767]`)
- Per-layer parameter:
  - `pre_shift` (`int8` in `[-4, +8]`)
- Exact accumulation over `K` taps (`K = C_in` for `1×1`/Linear, `K = 9` for `dw_conv3x3`):
  ```python
  sum_aw = sum(int(a_u8[k]) * int(w_u8[co, k]) for k in range(K))  # uint32
  sum_a  = sum(int(a_u8[k]) for k in range(K))                     # uint32
  acc_i32 = sum_aw - (sum_a << 7) + bias_folded[co]                # exact int32
  ```
  *(For `dw_conv3x3` border taps outside `[0, H-1] × [0, W-1]`, use `a_u8 = 128`, so `bias_folded[co]` stays constant everywhere!)*
- Exact `FMULT + ADC 0` requantization:
  ```python
  if pre_shift >= 0:
      v16 = clamp_i16(acc_i32 >> pre_shift)
  else:
      v16 = clamp_i16(acc_i32 << (-pre_shift))
  y = (v16 * int(mult_q15[co]) + 32768) >> 16   # exact GSU-2 FMULT + ADC #0
  ```
  - Hidden layers (`out_mode = 0`): `out_u8 = clamp_i8(y) + 128`
  - Output RGB (`out_mode = 1`, `to_rgb` only): `out_u8 = clamp_u8(y)` (`0..255`, where `y = round((rgb_float + 1.0) * 127.5)` is folded into `bias_raw` and `mult_q15`!)

### 2.4 Mapping Network, Class Embedding & Truncation
1. `h_u8 = map_fc[0](z_u8)` (`32 → 64`)
2. Add class embedding (`class_emb_i8[coat_id, i]`):
   `h_u8[i] = clamp_i8((h_u8[i] - 128) + class_emb_i8[coat_id, i]) + 128`
3. For `l = 1 .. map_layers - 1`:
   - `h_u8[i] = SILU_LUT[h_u8[i]]`
   - `h_u8 = map_fc[l](h_u8)` (`64 → 64`)
4. Truncation (`trunc_psi_q15` in `[0, 32767]`, `round(trunc_psi * 32768)`):
   ```python
   diff = (h_u8[i] - 128) - w_avg_i8[i]                         # int16
   w_i8 = clamp_i8(w_avg_i8[i] + ((diff * trunc_psi_q15) >> 15)) # exact FMULT; ROL
   w_silu_u8[i] = SILU_LUT[w_i8 + 128]
   ```
5. Precompute fused per-block style parameters ONCE per cat (for all 8 blocks):
   - `ada_u8 = ada_proj(w_silu_u8)` (`64 → 2*C`, first `C` = `shift`, next `C` = `scale`)
   - For `c = 0 .. C - 1`:
     - `fused_shift_q5[c] = int16(ada_u8[c] - 128)` (`Q10.5`)
     - `scale_i8 = int16(ada_u8[C + c] - 128)` (`Q2.5`)
     - `fused_gain_q12[c] = clamp_i16((int32(norm_gamma_q12[c]) * int32(32 + scale_i8)) >> 5)` (`Q3.12`)

### 2.5 Exact Channel-RMSNorm + Fused StyleMod (Zero Shift Loops!)
For each pixel `(y, x)` with `C` channels `h_u8[0..C-1]` (`h_i8[c] = h_u8[c] - 128`):
1. `sum_sq = sum(h_i8[c] * h_i8[c] for c in range(C))` (exact `int32`)
2. Exact `mean_sq` (no division):
   - `C == 16`: `mean_sq = sum_sq >> 4`
   - `C == 32`: `mean_sq = sum_sq >> 5`
   - `C == 64`: `mean_sq = sum_sq >> 6`
   - `C == 48`: `mean_sq = ((sum_sq >> 5) * 21845) >> 15` (`FMULT; ROL`)
   - `C == 96`: `mean_sq = ((sum_sq >> 6) * 21845) >> 15` (`FMULT; ROL`)
3. Lookup `inv_rms_q11` (`int16`):
   - If `mean_sq < 256`: `inv_rms_q11 = INVSQRT_LO[mean_sq]`
   - Else: `inv_rms_q11 = INVSQRT_HI[min(255, mean_sq >> 6)]`
4. Per channel `c = 0 .. C - 1`:
   - `h_norm_q8 = ((h_i8[c] << 8) * inv_rms_q11) >> 16` (exact `SWAP` + `FMULT`)
   - `y = ((h_norm_q8 * fused_gain_q12[c]) >> 15) + fused_shift_q5[c]` (exact `FMULT; ROL` + `ADD`)
   - `out_u8[c] = clamp_i8(y) + 128`
   *(For `out_norm`, use static `out_norm_gamma_q12[c]` and `fused_shift_q5[c] = 0`.)*

### 2.6 Exact Integer Bilinear 2× Upsample (`align_corners=False`)
Operating directly on `a_u8` (`0..255`):
- Source tensor has height `H`, width `W`. Output has height `2H`, width `2W`.
- For output row `yo` (`0..2H-1`):
  - `yi0 = yo >> 1` (weight `3`)
  - `yi1 = max(0, yi0 - 1)` if `(yo & 1) == 0` else `min(H - 1, yi0 + 1)` (weight `1`)
- For output col `xo` (`0..2W-1`):
  - `xi0 = xo >> 1` (weight `3`)
  - `xi1 = max(0, xi0 - 1)` if `(xo & 1) == 0` else `min(W - 1, xi0 + 1)` (weight `1`)
- For each channel `c`:
  ```python
  p00 = src[yi0, xi0, c]; p01 = src[yi0, xi1, c]
  p10 = src[yi1, xi0, c]; p11 = src[yi1, xi1, c]
  dst[yo, xo, c] = (9 * p00 + 3 * p01 + 3 * p10 + p11 + 8) >> 4
  ```

### 2.7 Exact Residual Add
- `x_out_u8 = clamp_i8((x_u8 - 128) + (h_u8 - 128)) + 128`

### 2.8 Exact 4×4 Bayer Dither & Mode 3 Palette Lookup
- `BAYER4[4][4]` (pre-shifted `>> 1` to `0..7`):
  ```python
  BAYER4_D3 = [
      [0, 4, 1, 5],
      [6, 2, 7, 3],
      [1, 5, 0, 4],
      [7, 3, 6, 2],
  ]
  ```
- For pixel `(y, x)` (`0..63`) with `to_rgb` output `(r8, g8, b8)` (`uint8` `0..255`):
  ```python
  d = BAYER4_D3[y & 3][x & 3]
  r5 = min(31, (r8 + d) >> 3)
  g5 = min(31, (g8 + d) >> 3)
  b5 = min(31, (b8 + d) >> 3)
  bgr555 = (b5 << 10) | (g5 << 5) | r5
  mode3_idx = RGB555_LUT[bgr555]  # in 4..255
  ```
- CGRAM Reservation (`palette[256]`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` backdrop)
  - `1 = 0x7FFF` (`#F8F8F8` HUD white)
  - `2 = 0x273F` (`#F8C848` HUD gold)
  - `3 = 0x45EE` (`#707888` HUD muted gray)
  - `4..255` (`252` colors): k-means optimal Persian cat palette.

---

## 3. Overlap Strip-Tiling Geometry (`64 KB` Single-Bank SRAM)

1. Run **Mapping + Ada precompute**, then **Stages 0 (`4×4`) → 1 (`8×8`) → 2 (`16×16`) → `up_proj[3]` (`16×16×32`, `8 KB`)** ONCE globally.
2. Stream **`strip = 0 .. 7`**, each emitting **8 output rows** `y64 in [8*strip .. 8*strip + 7]`:
   - `y64_lo = 8 * strip`, `y64_hi = y64_lo + 7` (8 output rows)
   - Stage 4 `dw3x3` input window: `y64_in_lo = max(0, y64_lo - 1)`, `y64_in_hi = min(63, y64_hi + 1)` (`<= 10` rows, `<= 10 KB`)
   - Stage 3 output window needed by `bilinear_2x(32→64)`:
     - `y32_out_lo = max(0, (y64_in_lo - 1) >> 1)`
     - `y32_out_hi = min(31, (y64_in_hi + 1) >> 1)` (`<= 6` rows, `<= 6 KB`)
   - Stage 3 `dw3x3` input window:
     - `y32_in_lo = max(0, y32_out_lo - 1)`
     - `y32_in_hi = min(31, y32_out_hi + 1)` (`<= 8` rows, `<= 8 KB`)
   - Bilinear `16→32` fills `[y32_in_lo .. y32_in_hi]` directly from the resident `16×16×32` (`8 KB`) buffer!
   - Stage 3 runs `dw3x3` on `[y32_in_lo .. y32_in_hi]` producing `[y32_out_lo .. y32_out_hi]` (with zero-pad ONLY at true image top `y == 0` / bottom `y == 31`!), then `norm+ada → pw1 → silu → pw2 + res` on `[y32_out_lo .. y32_out_hi]`, then `up_proj[4]` (`32→16`) on `[y32_out_lo .. y32_out_hi]` (`<= 3 KB`).
   - Bilinear `32→64` fills `[y64_in_lo .. y64_in_hi]` (`<= 10 KB`), Stage 4 runs `dw3x3` producing `[y64_lo .. y64_hi]` (`8 KB`), then `norm+ada → pw1 → silu → pw2 + res → out_norm → silu → to_rgb → Bayer → RGB555_LUT` emitting the exact `8 × 64` Mode 3 strip!
- Because `ChannelRMSNorm`, `PW 1×1`, `SiLU`, and `to_rgb` are 100% spatial-local, strip-tiled output is **100% bit-identical** to full-frame execution.

---

## 4. Shared Lookup Tables (Exact Python Formulas)

1. **`SILU_LUT[256]` (`uint8`)**:
   ```python
   for u in range(256):
       x = (u - 128) / 32.0
       y = x / (1.0 + math.exp(-x))
       SILU_LUT[u] = clamp_i8(round(y * 32.0)) + 128
   ```
2. **`GAUSS_LUT[256]` (`uint8`)**:
   ```python
   # Uses math.erfinv (or scipy/torch icdf) on p = (i + 0.5) / 256.0
   for i in range(256):
       z = normal_icdf((i + 0.5) / 256.0)
       GAUSS_LUT[i] = clamp_i8(round(z * 32.0)) + 128
   ```
3. **`INVSQRT_LO[256]` & `INVSQRT_HI[256]` (`int16` LE, `1,024 B` total)**:
   ```python
   # eps_int = 0.1024 (equivalent to eps = 1e-4 in real^2 * 1024)
   for m in range(256):
       INVSQRT_LO[m] = min(32767, round(2048.0 * 32.0 / math.sqrt(m + 0.1024)))
   for idx in range(256):
       m_mid = idx * 64 + 32  # midpoint of [idx*64 .. idx*64+63]
       INVSQRT_HI[idx] = min(32767, round(2048.0 * 32.0 / math.sqrt(m_mid + 0.1024)))
   ```
   *(Note: `INVSQRT_HI` is only indexed for `idx >= 4`, i.e. `mean_sq >= 256`, where midpoint error is `< 0.8%`.)*

---

## 5. `PCFX` v1 Binary File Format (`out/persian_snes.bin`, Little-Endian)

### 5.1 Header (`64 bytes`, offset `0`)
| Offset | Size | Type | Field | Notes |
| --- | --- | --- | --- | --- |
| `0` | 4 | `char[4]` | `magic` | `"PCFX"` (`0x50 0x43 0x46 0x58`) |
| `4` | 2 | `uint16` | `version` | `1` |
| `6` | 2 | `uint16` | `flags` | `0` |
| `8` | 1 | `uint8` | `z_dim` | `32` |
| `9` | 1 | `uint8` | `w_dim` | `64` |
| `10` | 1 | `uint8` | `map_layers` | `3` |
| `11` | 1 | `uint8` | `num_classes` | `7` (`0..5` exposed in SNES UI) |
| `12` | 1 | `uint8` | `n_stages` | `5` |
| `13` | 1 | `uint8` | `reserved0` | `0` |
| `14` | 2 | `uint16` | `trunc_psi_q15` | `round(trunc_psi * 32768)` (e.g. `23593` for `0.72`) |
| `16` | 5 | `uint8[5]` | `ch[5]` | `[96, 64, 48, 32, 16]` |
| `21` | 5 | `uint8[5]` | `mid[5]` | `[192, 128, 72, 32, 16]` |
| `26` | 5 | `uint8[5]` | `blk[5]` | `[2, 2, 2, 1, 1]` |
| `31` | 1 | `uint8` | `reserved1` | `0` |
| `32` | 4 | `uint32` | `lut_offset` | Byte offset of LUT section (`64`) |
| `36` | 4 | `uint32` | `weights_offset` | Byte offset of Weights section (`34,912`) |
| `40` | 4 | `uint32` | `total_bytes` | Total file length in bytes |
| `44` | 20 | `uint8[20]` | `reserved2` | Zero-padded |

### 5.2 LUT Section (`34,848 bytes`, at `lut_offset = 64`)
Maps directly to SNES Bank `$41` (`$41:0000..$41:881F`):
| Rel Offset | Size | Type | Table |
| --- | --- | --- | --- |
| `0x0000` | `32,768 B` | `uint8[32768]` | `RGB555_LUT` (indexed by BGR555, values `4..255`) |
| `0x8000` | `512 B` | `uint16[256]` | `CGRAM_PAL` (SNES BGR555; `0..3` HUD, `4..255` cats) |
| `0x8200` | `256 B` | `uint8[256]` | `SILU_LUT` (`a_u8 → a_u8`) |
| `0x8300` | `256 B` | `uint8[256]` | `GAUSS_LUT` (`idx → z_u8`) |
| `0x8400` | `512 B` | `int16[256]` | `INVSQRT_LO` |
| `0x8600` | `512 B` | `int16[256]` | `INVSQRT_HI` |
| `0x8800` | `32 B` | `uint8[32]` | `BAYER4_D3` (`16 B` repeated twice for wrap-free indexing) |

### 5.3 Weights Section (at `weights_offset = 34,912`)
All records are tightly packed in deterministic execution order. Every single record is `<= 36 KB` (well under a single 64 KB GSU-2 bank; `build.py` may optionally bank-align records into `$42..$5F` and emit a pointer table, or walk sequentially if non-straddling):

#### Layer Record Formats
- **`PWLayer` (Linear / 1×1 Conv, `C_in → C_out`, `C_out % 4 == 0`)**:
  - `uint16 c_in`, `uint16 c_out`, `int8 pre_shift`, `uint8 out_mode` (`0=int8+128`, `1=uint8`), `uint16 reserved(0)` (`8 B` header)
  - `int32 bias_folded[C_out]` (`4 * C_out` B)
  - `int16 mult_q15[C_out]` (`2 * C_out` B)
  - `uint8 weights[C_out/4, C_in, 4]` (`C_out * C_in` B, **4-out-channel interleaved**!)
- **`DWLayer` (Depthwise 3×3 Conv, `C → C`)**:
  - `uint16 c`, `uint16 k(9)`, `int8 pre_shift`, `uint8 out_mode(0)`, `uint16 reserved(0)` (`8 B` header)
  - `int32 bias_folded[C]` (`4 * C` B)
  - `int16 mult_q15[C]` (`2 * C` B)
  - `uint8 weights[C, 9]` (`9 * C` B, row-major `dy in {-1,0,+1}, dx in {-1,0,+1}`)

#### Sequential Order in Weights Section
1. `class_emb_i8`: `int8[num_classes, w_dim]` (`448 B`)
2. `w_avg_i8`: `int8[w_dim]` (`64 B`)
3. `map_fc[0 .. map_layers - 1]`: `PWLayer` (`32→64`, `64→64`, `64→64`)
4. `const_4x4_u8`: `uint8[4, 4, ch[0]]` (`1,536 B`, HWC biased `a_i8 + 128`)
5. For `s = 0 .. n_stages - 1`:
   - If `s > 0`: `up_proj[s]` (`PWLayer`, `ch[s-1] → ch[s]`)
   - For `b = 0 .. blk[s] - 1`:
     - `dw_conv`: `DWLayer(ch[s])`
     - `norm_gamma_q12`: `int16[ch[s]]`
     - `ada_proj`: `PWLayer(w_dim → 2 * ch[s])`
     - `pw1`: `PWLayer(ch[s] → mid[s])`
     - `pw2`: `PWLayer(mid[s] → ch[s])`
6. `out_norm_gamma_q12`: `int16[ch[4]]` (`32 B`)
7. `to_rgb`: `PWLayer(ch[4] → 4, out_mode=1)` (channel 3 zero-padded and ignored)

Total file size: **~250 KB** (easily fits in a 512 KB or 1 MB SNES SuperFX cartridge!).
