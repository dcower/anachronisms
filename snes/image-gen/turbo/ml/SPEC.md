# `PCFT` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Turbo Persian Cat GAN Spec

Locked between `@gan-fast-ml` and `@gan-fast-rom` (board `#306`–`#310`) for the **Turbo Fast ~4–5s 64×64 SNES SuperFX (GSU-2) Persian Cat Generator** (`snes-persian-fast`), featuring an **instant `16×16` coarse preview (~0.7s)** followed by **16 silky horizontal sharpening strips** into full `64×64` Mode 3 (~4.2–4.6s total).

Both the 21.47 MHz SuperFX GSU-2 assembly engine (`snes-persian-fast/rom/src/gsu_fastgan.asm`) and the pure-integer Python reference engine (`snes-persian-fast/ml/ref_fast.py`) MUST execute every equation, rounding rule, clamp, and LUT lookup in this specification **bit-for-bit**.

---

## 1. Architecture Overview (`TurboFast-PersianGAN`, `16×16` Preview + `2×2` Pixel-Shuffle `64×64`)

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
- **4 Progressive Synthesis Stages (`4×4 → 8×8 → 16×16 → 32×32 → PS2×2 → 64×64`, `n_stages = 4`, `n_strips = 16`)**:
  - Locked widths:
    - `ch[4]  = (64, 32, 32, 32)` (ONLY `32` and `64` → zero-division `ChannelRMSNorm` using purely `>> 5` and `>> 6`, and 100% 4-out-channel unrolled `UMULT` with zero tail handling!)
    - `mid[4] = (0, 0, 0, 32)`
    - `blk[4] = (2, 2, 1, 1)` (6 blocks total: `b0, b1` at `4×4`; `b2, b3` at `8×8`; `b4` at `16×16`; `b5` at `32×32`)
- **Two Uniform Block Variants (controlled by `mid[s]`)**:
  - **`mid[s] == 0` — `DS AdaResBlock(c)`** (stages 0, 1, 2 for blazing-fast `~0.7s` `16×16` preview):
    1. `h = dw_conv3x3(x)` (`pad=1`, zero-padded border using `a_u8 = 128`)
    2. `h = ChannelRMSNorm_FusedAdaMod(h, fused_gain_q12, fused_shift_q5)` (strictly per-pixel!)
    3. `h = SILU_LUT[h]` (`256 B` LUT, `uint8 → uint8`)
    4. `h = pw_out_conv1x1(h)` (`c → c`)
    5. `x = clamp_i8(x_i8 + h_i8)` (stored back as `a_u8 = x_i8 + 128`)
  - **`mid[s] > 0` — `StyleConvNeXtBlock(c, mid)`** (stage 3 at `32×32` for crisp fur & eye detail):
    1. `h = dw_conv3x3(x)` (`pad=1`, zero-padded border using `a_u8 = 128`)
    2. `h = ChannelRMSNorm_FusedAdaMod(h, fused_gain_q12, fused_shift_q5)` (strictly per-pixel!)
    3. `h = pw1_conv1x1(h)` (`c → mid`)
    4. `h = SILU_LUT[h]`
    5. `h = pw2_conv1x1(h)` (`mid → c`)
    6. `x = clamp_i8(x_i8 + h_i8)`
- **Stage Transition (`s = 1..3`)**:
  1. `h = up_proj[s](h)` (`1×1`, `ch[s-1] → ch[s]`, applied BEFORE upsample)
  2. `h = bilinear_2x(h)` (exact integer `align_corners=False` 2× upsample directly on `a_u8`)
- **Instant `16×16` Coarse Preview Head (runs at end of Stage 2, BEFORE `up_proj[3]`)**:
  1. `p = prev_norm(x_16)` (`ChannelRMSNorm` with static `prev_norm_gamma_q12[32]`, `shift = 0`)
  2. `p = SILU_LUT[p]`
  3. `rgb16 = to_rgb_16(p)` (`1×1`, `32 → 4`, `out_mode = 1`, outputs `uint8` `0..255`, channel 3 ignored)
  4. `4×4` Bayer dither at `(y16 & 3, x16 & 3)` → 15-bit SNES `BGR555` → `RGB555_LUT` (`32 KB`) → Mode 3 palette index in `4..255` (`PREV16_IDX[16, 16]`, `256 B`), plotted as `8×8` solid blocks into the `128×128` Mode 3 framebuffer (`FB_BASE`).
- **`2×2` Pixel-Shuffle `64×64` Output Head (runs at Stage 3 `32×32` strip-by-strip)**:
  1. `h = out_norm(x_32)` (`ChannelRMSNorm` with static `out_norm_gamma_q12[32]`, `shift = 0`)
  2. `h = SILU_LUT[h]`
  3. `ps12 = to_rgb_ps(h)` (`1×1`, `32 → 12`, `out_mode = 1`, outputs `uint8` `0..255`)
  4. Exact `2×2` Pixel-Shuffle channel layout (`c12 ∈ 0..11`):
     - `c12 = (dy * 2 + dx) * 3 + ch` where `dy ∈ {0, 1}`, `dx ∈ {0, 1}`, `ch ∈ {0=R, 1=G, 2=B}`:
       - `0,1,2`: Top-Left `(2*ry + 0, 2*rx + 0)` RGB
       - `3,4,5`: Top-Right `(2*ry + 0, 2*rx + 1)` RGB
       - `6,7,8`: Bottom-Left `(2*ry + 1, 2*rx + 0)` RGB
       - `9,10,11`: Bottom-Right `(2*ry + 1, 2*rx + 1)` RGB
  5. `4×4` Bayer dither at exact final `(y64 & 3, x64 & 3)` → `BGR555` → `RGB555_LUT` → Mode 3 palette index in `4..255`, plotted `2×2` into `FB_BASE`.

---

## 2. Exact Fixed-Point & Integer Arithmetic

Identical bit-for-bit to `PCFX` v1 (`snes-persian-gen/ml/SPEC.md`):

### 2.1 Tensor Representation (HWC Biased Unsigned `uint8`)
- All feature tensors live in **HWC** order `[y, x, c]` as **biased unsigned bytes**:
  - `a_u8 = a_i8 + 128` (`uint8` in `0..255`, zero = `128`).
  - Signed interpretation: `a_i8 = int(a_u8) - 128` in `[-128, +127]`, representing **Q2.5** (`1.0 = 32`, range `[-4.0, +3.96875]`).
- Helper clamps:
  - `clamp_i8(v)  = max(-128, min(127, v))`
  - `clamp_u8(v)  = max(0, min(255, v))`
  - `clamp_i16(v) = max(-32768, min(32767, v))`
- All `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `// (1 << k)` and GSU-2 `ASR` / `FMULT`).

### 2.2 Deterministic PRNG (`(seed_u16, coat_id) → z[32]`)
- Initial 16-bit state: `state = (seed_u16 ^ 0xACE1) & 0xFFFF`
- For `i = 0 .. z_dim - 1`:
  1. `state = (state * 25173 + 13849) & 0xFFFF`
  2. `z_u8[i] = GAUSS_LUT[state >> 8]`

### 2.3 Exact `UMULT` Conv / Linear + `FMULT` Requantize
Uniform for `map_fc`, `ada_proj`, `up_proj`, `dw_conv3x3`, `pw_out`, `pw1`, `pw2`, `to_rgb_16`, and `to_rgb_ps`:
- Weights stored as biased unsigned bytes: `w_u8 = w_i8 + 128` (`w_i8 in [-127, +127]`).
- Per-output-channel parameters:
  - `bias_folded[co]` (`int32`): `bias_raw[co] - 128 * sum_k(w_i8[co, k])`
  - `mult_q15[co]` (`int16` in `[0, 32767]`)
- Per-layer parameter: `pre_shift` (`int8` in `[-4, +8]`)
- Exact accumulation over `K` taps (`K = C_in` for `1×1`/Linear, `K = 9` for `dw_conv3x3`):
  ```python
  sum_aw = sum(int(a_u8[k]) * int(w_u8[co, k]) for k in range(K))  # uint32
  sum_a  = sum(int(a_u8[k]) for k in range(K))                     # uint32
  acc_i32 = sum_aw - (sum_a << 7) + bias_folded[co]                # exact int32
  ```
  *(Border taps outside `[0, H-1] × [0, W-1]` use `a_u8 = 128`.)*
- Exact `FMULT + ADC 0` requantization:
  ```python
  v16 = clamp_i16(acc_i32 >> pre_shift) if pre_shift >= 0 else clamp_i16(acc_i32 << (-pre_shift))
  y = (v16 * int(mult_q15[co]) + 32768) >> 16
  ```
  - Hidden layers (`out_mode = 0`): `out_u8 = clamp_i8(y) + 128`
  - Output RGB (`out_mode = 1`, `to_rgb_16` & `to_rgb_ps`): `out_u8 = clamp_u8(y)` (`0..255`)

### 2.4 Mapping Network, Class Embedding & Truncation
1. `h_u8 = map_fc[0](z_u8)` (`32 → 64`)
2. Add class embedding: `h_u8[i] = clamp_i8((h_u8[i] - 128) + class_emb_i8[coat_id, i]) + 128`
3. For `l = 1 .. map_layers - 1`: `h_u8 = map_fc[l](SILU_LUT[h_u8])` (`64 → 64`)
4. Truncation (`trunc_psi_q15` in `[0, 32767]`):
   ```python
   diff = (h_u8[i] - 128) - w_avg_i8[i]
   w_i8 = clamp_i8(w_avg_i8[i] + ((diff * trunc_psi_q15) >> 15))
   w_silu_u8[i] = SILU_LUT[w_i8 + 128]
   ```
5. Precompute fused per-block style parameters ONCE per cat (for all 6 blocks, total `STYLE_BUF = 1,024 B`):
   - `ada_u8 = ada_proj(w_silu_u8)` (`64 → 2*C`, first `C` = `shift`, next `C` = `scale`)
   - `fused_shift_q5[c] = int16(ada_u8[c] - 128)`
   - `fused_gain_q12[c] = clamp_i16((int32(norm_gamma_q12[c]) * int32(32 + (ada_u8[C + c] - 128))) >> 5)`

### 2.5 Exact Channel-RMSNorm + Fused StyleMod (Pure Bit-Shift, Zero Division!)
For each pixel `(y, x)` with `C` channels `h_u8[0..C-1]` (`h_i8[c] = h_u8[c] - 128`):
1. `sum_sq = sum(h_i8[c] * h_i8[c] for c in range(C))` (exact `int32`)
2. Exact `mean_sq`:
   - `C == 32`: `mean_sq = sum_sq >> 5`
   - `C == 64`: `mean_sq = sum_sq >> 6`
   - *(Optional fallback for other widths: `16 -> >>4`, `24 -> ((sum_sq>>4)*21845)>>15`, `48 -> ((sum_sq>>5)*21845)>>15`)*
3. Lookup `inv_rms_q11` (`int16`):
   - If `mean_sq < 256`: `inv_rms_q11 = INVSQRT_LO[mean_sq]`
   - Else: `inv_rms_q11 = INVSQRT_HI[min(255, mean_sq >> 6)]`
4. Per channel `c = 0 .. C - 1`:
   - `h_norm_q8 = ((h_i8[c] << 8) * inv_rms_q11) >> 16`
   - `y = ((h_norm_q8 * fused_gain_q12[c]) >> 15) + fused_shift_q5[c]`
   - `out_u8[c] = clamp_i8(y) + 128`
   *(For `prev_norm` and `out_norm`, use static `gamma_q12[c]` and `fused_shift_q5[c] = 0`.)*

### 2.6 Exact Integer Bilinear 2× Upsample (`align_corners=False`)
- Identical to `PCFX` v1:
  - `yi0 = yo >> 1`, `yi1 = max(0, yi0 - 1)` if `(yo & 1) == 0` else `min(H - 1, yi0 + 1)`
  - `xi0 = xo >> 1`, `xi1 = max(0, xi0 - 1)` if `(xo & 1) == 0` else `min(W - 1, xi0 + 1)`
  - `dst[yo, xo, c] = (9 * p00 + 3 * p01 + 3 * p10 + p11 + 8) >> 4`

### 2.7 Exact Residual Add & 4×4 Bayer Dither → Mode 3 Palette Lookup
- Residual add: `x_out_u8 = clamp_i8((x_u8 - 128) + (h_u8 - 128)) + 128`
- `BAYER4_D3 = [[0,4,1,5],[6,2,7,3],[1,5,0,4],[7,3,6,2]]`
- For any `(y, x)` and `(r8, g8, b8)`:
  ```python
  d = BAYER4_D3[y & 3][x & 3]
  r5 = min(31, (r8 + d) >> 3)
  g5 = min(31, (g8 + d) >> 3)
  b5 = min(31, (b8 + d) >> 3)
  mode3_idx = RGB555_LUT[(b5 << 10) | (g5 << 5) | r5]  # in 4..255
  ```
- CGRAM Reservation (`palette[256]`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` backdrop), `1 = 0x7FFF` (`#F8F8F8` HUD white), `2 = 0x273F` (`#F8C848` HUD gold), `3 = 0x45EE` (`#707888` HUD muted gray), `4..255`: 252-color k-means Persian cat palette.

---

## 3. Two-Phase Execution & 16-Strip Tiling Geometry (`64 KB` Single-Bank SRAM)

1. **`V_CMD = 0` — Global Preview Phase (`~0.82M` MACs, `~0.7s` on 21.47 MHz GSU-2)**:
   - Run PRNG → Mapping MLP → Truncation → Precompute fused `(gain_q12, shift_q5)` for all 6 blocks (`1,024 B` in `STYLE_BUF`).
   - Run Stage 0 (`4×4×64`, 2 DS blocks) → `up_proj[1]` + `Bilinear2x` → Stage 1 (`8×8×32`, 2 DS blocks) → `up_proj[2]` + `Bilinear2x` → Stage 2 (`16×16×32`, 1 DS block).
   - Store Stage 2 output (`16×16×32`, `8 KB`) in `RES16_BUF` (`$4400..$63FF`).
   - Run **Instant `16×16` Preview Head**: `prev_norm → SILU_LUT → to_rgb_16(32→4)` → `4×4` Bayer at `(y16 & 3, x16 & 3)` → `RGB555_LUT` → write `256 B` indices to `PREV16_IDX` (`$6C00`) and `8×8`-block `PLOT` into `FB_BASE` (`$0400..$43FF`).
   - Stop GSU (`STOP`). 65C816 immediately DMAs the full `16 KB` chunky cat preview to Mode 3 VRAM!
2. **`V_CMD = 1` — Progressive Sharpening Phase (`strip = 0..15`, `~0.22s/strip`)**:
   - **On `strip == 0` only**: run `up_proj[3]` (`32→32`) on `RES16_BUF` (`$4400` → `$7000`, then copy `8 KB` back to `$4400`) so `RES16_BUF` holds the projected `16×16×32` tensor for all 16 strips.
   - For each `strip ∈ 0..15` (emitting **2 rows** of `32×32` = **4 rows** of `64×64` = **8 screen rows** = 1 VRAM tile row `ty = strip`):
     - `y32_lo = 2 * strip`, `y32_hi = y32_lo + 1` (2 rows of `32×32`)
     - `y32_in_lo = max(0, y32_lo - 1)`, `y32_in_hi = min(31, y32_hi + 1)` (`3..4` rows `<= 4 KB`)
     - `Bilinear2x(RES16_BUF)` fills `[y32_in_lo .. y32_in_hi]` (`<= 4 KB`).
     - Stage 3 ConvNeXt block (`blk 5`) runs `dw3x3` on `[y32_in_lo .. y32_in_hi]` producing `[y32_lo .. y32_hi]` (`2 KB`, with zero-pad ONLY at `y == 0` / `y == 31`), then `rmsnorm_ada → pw1 → SILU_LUT → pw2 + res` on `[y32_lo .. y32_hi]` (**ZERO duplicate PW/norm work across strips!**).
     - Output head runs `out_norm → SILU_LUT → to_rgb_ps(32→12, out_mode=1)` (`2 × 32 × 12 = 768 B`).
     - Unpack `2×32×12 → 4×64×3`, apply `4×4` Bayer at `(y64 & 3, x64 & 3)` → `RGB555_LUT` → write `256 B` to `STRIP_IDX` (`$6D00`) + `2×2 PLOT` into tile row `ty = strip` of `FB_BASE`.
     - Stop GSU (`STOP`). 65C816 DMAs the `1 KB` tile row to VRAM in **1 VBlank**!
- Because `ChannelRMSNorm`, `PW 1×1`, `SiLU`, and `to_rgb_ps` are 100% spatial-local, 16-strip execution is **100% bit-identical** to full-frame execution.

---

## 4. Shared Lookup Tables (Identical to `PCFX` v1)

1. `SILU_LUT[256]` (`uint8`): `clamp_i8(round((x / (1 + exp(-x))) * 32)) + 128` for `x = (u - 128) / 32`.
2. `GAUSS_LUT[256]` (`uint8`): `clamp_i8(round(erfinv(2*(i+0.5)/256 - 1)*sqrt(2) * 32)) + 128`.
3. `INVSQRT_LO[256]` (`int16` LE): `min(32767, round(2048 * 32 / sqrt(m + 0.1024)))`.
4. `INVSQRT_HI[256]` (`int16` LE): `min(32767, round(2048 * 32 / sqrt(idx*64 + 32 + 0.1024)))`.
5. `BAYER4_D3[32]` (`uint8`): 16-byte `4×4` Bayer table repeated twice.

---

## 5. `PCFT` v1 Binary File Format (`out/persian_fast_snes.bin`, Little-Endian)

### 5.1 Header (`64 bytes`, offset `0`)
| Offset | Size | Type | Field | Notes |
| --- | --- | --- | --- | --- |
| `0` | 4 | `char[4]` | `magic` | `"PCFT"` (`0x50 0x43 0x46 0x54`) |
| `4` | 2 | `uint16` | `version` | `1` |
| `6` | 2 | `uint16` | `flags` | `0` |
| `8` | 1 | `uint8` | `z_dim` | `32` |
| `9` | 1 | `uint8` | `w_dim` | `64` |
| `10` | 1 | `uint8` | `map_layers` | `3` |
| `11` | 1 | `uint8` | `num_classes` | `7` (`0..5` exposed in SNES UI) |
| `12` | 1 | `uint8` | `n_stages` | `4` |
| `13` | 1 | `uint8` | `n_strips` | `16` |
| `14` | 2 | `uint16` | `trunc_psi_q15` | `round(trunc_psi * 32768)` (e.g. `23593` for `0.72`) |
| `16` | 4 | `uint8[4]` | `ch[4]` | `[64, 32, 32, 32]` |
| `20` | 4 | `uint8[4]` | `mid[4]` | `[0, 0, 0, 32]` |
| `24` | 4 | `uint8[4]` | `blk[4]` | `[2, 2, 1, 1]` |
| `28` | 4 | `uint8[4]` | `reserved0` | `[0, 0, 0, 0]` |
| `32` | 4 | `uint32` | `lut_offset` | Byte offset of LUT section (`64`) |
| `36` | 4 | `uint32` | `weights_offset` | Byte offset of Weights section (`34,912`) |
| `40` | 4 | `uint32` | `total_bytes` | Total file length in bytes |
| `44` | 20 | `uint8[20]` | `reserved1` | Zero-padded |

### 5.2 LUT Section (`34,848 bytes`, at `lut_offset = 64`)
Maps directly to SNES Bank `$41` (`$41:0000..$41:881F`), **identical offsets to `PCFX` v1**:
| Rel Offset | Size | Type | Table |
| --- | --- | --- | --- |
| `0x0000` | `32,768 B` | `uint8[32768]` | `RGB555_LUT` (indexed by BGR555, values `4..255`) |
| `0x8000` | `512 B` | `uint16[256]` | `CGRAM_PAL` (SNES BGR555; `0..3` HUD, `4..255` cats) |
| `0x8200` | `256 B` | `uint8[256]` | `SILU_LUT` (`a_u8 → a_u8`) |
| `0x8300` | `256 B` | `uint8[256]` | `GAUSS_LUT` (`idx → z_u8`) |
| `0x8400` | `512 B` | `int16[256]` | `INVSQRT_LO` |
| `0x8600` | `512 B` | `int16[256]` | `INVSQRT_HI` |
| `0x8800` | `32 B` | `uint8[32]` | `BAYER4_D3` (`16 B` repeated twice) |

### 5.3 Weights Section (at `weights_offset = 34,912`, **38 compact records, all `<= 9 KB`**)
Layer record formats (`PWLayer` and `DWLayer`) are **100% identical to `PCFX` v1**:
- **`PWLayer`**: `uint16 c_in`, `uint16 c_out`, `int8 pre_shift`, `uint8 out_mode`, `uint16 reserved(0)` + `int32 bias_folded[C_out]` + `int16 mult_q15[C_out]` + `uint8 weights[C_out/4, C_in, 4]` (4-out-channel interleaved!).
- **`DWLayer`**: `uint16 c`, `uint16 k(9)`, `int8 pre_shift`, `uint8 out_mode(0)`, `uint16 reserved(0)` + `int32 bias_folded[C]` + `int16 mult_q15[C]` + `uint8 weights[C, 9]`.

#### Sequential Order of All 38 Records in Weights Section
| Rec ID | Name | Format / Size |
| --- | --- | --- |
| `0` | `class_emb_i8` | `int8[7, 64]` (`448 B`) |
| `1` | `w_avg_i8` | `int8[64]` (`64 B`) |
| `2..4` | `map_fc[0..2]` | `PWLayer` (`32→64`, `64→64`, `64→64`) |
| `5` | `const_4x4_u8` | `uint8[4, 4, 64]` (`1,024 B`, HWC biased `a_i8 + 128`) |
| `6..9` | Stage 0 Block 0 (`4×4`, `C=64`, `mid=0`) | `dw(64)`, `norm_gamma_q12[64]`, `ada_proj(64→128)`, `pw_out(64→64)` |
| `10..13` | Stage 0 Block 1 (`4×4`, `C=64`, `mid=0`) | `dw(64)`, `norm_gamma_q12[64]`, `ada_proj(64→128)`, `pw_out(64→64)` |
| `14` | `up_proj[1]` | `PWLayer(64→32)` |
| `15..18` | Stage 1 Block 2 (`8×8`, `C=32`, `mid=0`) | `dw(32)`, `norm_gamma_q12[32]`, `ada_proj(64→64)`, `pw_out(32→32)` |
| `19..22` | Stage 1 Block 3 (`8×8`, `C=32`, `mid=0`) | `dw(32)`, `norm_gamma_q12[32]`, `ada_proj(64→64)`, `pw_out(32→32)` |
| `23` | `up_proj[2]` | `PWLayer(32→32)` |
| `24..27` | Stage 2 Block 4 (`16×16`, `C=32`, `mid=0`) | `dw(32)`, `norm_gamma_q12[32]`, `ada_proj(64→64)`, `pw_out(32→32)` |
| `28` | `up_proj[3]` | `PWLayer(32→32)` |
| `29..33` | Stage 3 Block 5 (`32×32`, `C=32`, `mid=32`) | `dw(32)`, `norm_gamma_q12[32]`, `ada_proj(64→64)`, `pw1(32→32)`, `pw2(32→32)` |
| `34` | `prev_norm_gamma_q12` | `int16[32]` (`64 B`) |
| `35` | `to_rgb_16` | `PWLayer(32→4, out_mode=1)` (ch 3 zero-padded & ignored) |
| `36` | `out_norm_gamma_q12` | `int16[32]` (`64 B`) |
| `37` | `to_rgb_ps` | `PWLayer(32→12, out_mode=1)` (`c12 = (dy*2+dx)*3 + ch`) |

Total binary size: **~106 KB** (easily fits in a **256 KB** SNES SuperFX LoROM cartridge!).
