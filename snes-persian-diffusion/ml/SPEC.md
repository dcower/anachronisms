# `PFDF` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Pixel Diffusion Spec

Locked between `@diff-ml` and `@diff-rom` (board `#297`–`#304`) for **Real Multi-Step 64×64 Pixel Diffusion (Rectified Flow) on a 1993 SNES + SuperFX (GSU-2)** (`snes-persian-diffusion`).

Both the 21.47 MHz SuperFX GSU-2 assembly engine (`snes-persian-diffusion/rom/src/gsu_diff.asm`) and the pure-integer Python reference engine (`snes-persian-diffusion/ml/ref_diff.py`) MUST execute every equation, rounding rule, clamp, and LUT lookup in this specification **bit-for-bit**.

---

## 1. Architecture Overview (`Patchified DS-AdaRes U-Net`, 64×64 RGB ↔ 32×32×12)

- **2×2 Space-to-Depth Patchified Diffusion State (`X_STATE`)**:
  - `64×64×3` RGB image is stored natively in `32×32×12` HWC order (`12,288 B` = `12 KB`, biased `uint8 = i8 + 128` in Q2.5 where `1.0 = 32`, range `[-4.0, +3.96875]`).
  - Channel mapping for patch `(py, px)` (`py, px ∈ 0..31`) and sub-pixel `(dy, dx)` (`dy, dx ∈ {0, 1}`, global pixel `y64 = 2*py + dy`, `x64 = 2*px + dx`) and color `ch ∈ {0=R, 1=G, 2=B}`:
    ```python
    c12 = (dy * 2 + dx) * 3 + ch
    # Order: [TL_R, TL_G, TL_B, TR_R, TR_G, TR_B, BL_R, BL_G, BL_B, BR_R, BR_G, BR_B]
    ```
  - This layout allows `PlotStrip` to read 3 contiguous RGB bytes per 64×64 pixel with zero patchify/unpatchify buffer!

- **Coat Conditioning (`num_coats = 6`, identical to `snes-persian-gen`)**:
  - `0`: `ANY` (all Persian coats)
  - `1`: `WHITE` (white / cream)
  - `2`: `GINGER` (ginger / golden)
  - `3`: `SILVER` (silver / gray)
  - `4`: `BLACK` (black / smoke)
  - `5`: `CALICO` (calico / bicolor / tabby)

- **Timestep Conditioning (8 Shared Slots for 6-Step HQ & 4-Step FAST)**:
  - 8 unique timestep slots (`num_t_slots = 8`):
    - `t_slot = 0`: `t = 0/6 = 0.0000` (shared)
    - `t_slot = 1`: `t = 1/6 = 0.1667` (6-step)
    - `t_slot = 2`: `t = 1/4 = 0.2500` (4-step)
    - `t_slot = 3`: `t = 2/6 = 0.3333` (6-step)
    - `t_slot = 4`: `t = 3/6 = 2/4 = 0.5000` (shared)
    - `t_slot = 5`: `t = 4/6 = 0.6667` (6-step)
    - `t_slot = 6`: `t = 3/4 = 0.7500` (4-step)
    - `t_slot = 7`: `t = 5/6 = 0.8333` (6-step)
  - **6-STEP HQ schedule**:
    - `t_slots   = [0, 1, 3, 4, 5, 7]`
    - `alpha_q15 = [5461, 6554, 8192, 10923, 16384, 0]` (`0` = final step!)
  - **4-STEP FAST schedule**:
    - `t_slots   = [0, 2, 4, 6]`
    - `alpha_q15 = [8192, 10923, 16384, 0]` (`0` = final step!)
  - **Pre-baked Ada Tables (`48` tables = `8 t_slots × 6 coats`)**:
    - Zero runtime MLP! Each `(t_slot, coat_id)` entry (`table_idx = t_slot * 6 + coat_id`) is a flat `1,920 B` array of `(int16 gain_q12, int16 shift_q5)` pairs for all 10 blocks (`sum(C) = 480`, `480 × 4 B = 1,920 B <= 2 KB`).

- **U-Net Topology (10 Uniform `DS AdaResBlocks`, `~3.51M MACs/step`)**:
  - Channel widths: `C32 = 16`, `C16 = 32`, `C8 = 48`, `C4 = 96` (all multiples of 4 and in `{16, 32, 48, 96}` for zero-division `ChannelRMSNorm` and 4-ch unrolled `UMULT`!).
  - Uniform **`DS AdaResBlock(C)`** (`blk_id = 0..9`):
    1. `h = DW3x3(x)` (`pad=1`, zero-pad using `a_u8 = 128`)
    2. `h = ChannelRMSNorm_FusedAdaMod(h, gain_q12, shift_q5)` (strictly per-pixel!)
    3. `h = SILU_LUT[h]` (`256 B` LUT, `uint8 → uint8`)
    4. `h = PW1x1(h)` (`C → C`, `out_mode=0`)
    5. `out = ResAdd(x, h)` (`clamp_i8((x - 128) + (h - 128)) + 128`)
  - Learned spatial priors (zero-MAC `ResAdd` right after `down8` and `down4`):
    - `pos_8x8_u8`: `uint8[8, 8, 48]` (`3,072 B`, biased `i8 + 128`)
    - `pos_4x4_u8`: `uint8[4, 4, 96]` (`1,536 B`, biased `i8 + 128`)
  - Exact execution graph per denoising step:
    1. **`V_CMD = 1` (Style Copy + Encoder `32→16→8→4`)**:
       - Copy `ADA_TABLES[t_slot * 6 + coat_id]` (`1,920 B`) into SRAM `STYLE_BUF`.
       - `h = stem32(X_STATE)` (`PW 12→16`, `32×32`)
       - `h = blk0(h)` (`DS AdaResBlock(16)`, `32×32`) → save **`SKIP32`** (`32×32×16`, `16 KB`)
       - `h = AvgPool2x2(h)` (`16×16×16`) → `h = down16(h)` (`PW 16→32`, `16×16`)
       - `h = blk1(h)` (`DS AdaResBlock(32)`, `16×16`) → save **`SKIP16`** (`16×16×32`, `8 KB`)
       - `h = AvgPool2x2(h)` (`8×8×32`) → `h = down8(h)` (`PW 32→48`, `8×8`)
       - `h = ResAdd(h, pos_8x8_u8)` (`8×8×48`)
       - `h = blk2(h)` → `h = blk3(h)` (`2× DS AdaResBlock(48)`, `8×8`) → save **`SKIP8`** (`8×8×48`, `3 KB`)
       - `h = AvgPool2x2(h)` (`4×4×48`) → `h = down4(h)` (`PW 48→96`, `4×4`)
       - `h = ResAdd(h, pos_4x4_u8)` (`4×4×96`) → hand off to `V_CMD = 2`.
    2. **`V_CMD = 2` (Bottleneck `4×4` + Global Decoder `8→16`)**:
       - `h = blk4(h)` → `h = blk5(h)` (`2× DS AdaResBlock(96)`, `4×4`)
       - `h = up8(h)` (`PW 96→48`, `4×4`) → `h = Bilinear2x(h)` (`8×8×48`) → `h = ResAdd(h, SKIP8)`
       - `h = blk6(h)` → `h = blk7(h)` (`2× DS AdaResBlock(48)`, `8×8`)
       - `h = up16(h)` (`PW 48→32`, `8×8`) → `h = Bilinear2x(h)` (`16×16×32`) → `h = ResAdd(h, SKIP16)`
       - `h = blk8(h)` (`DS AdaResBlock(32)`, `16×16`)
       - `RES16_DEC = up32(h)` (`PW 32→16`, `16×16×16`, `4 KB`).
    3. **`V_CMD = 3` (Live 8-Strip Decoder Scan-Wave, `strip = 0..7`)**:
       - Each strip produces `4` rows at `32×32` (`y32_lo = 4*strip`, `y32_hi = 4*strip + 3`) = `8` rows at `64×64` (`y64 ∈ [8*strip .. 8*strip + 7]`):
       - Input halo window: `y32_in_lo = max(0, y32_lo - 1)`, `y32_in_hi = min(31, y32_hi + 1)` (`5..6` rows, `<= 3,072 B`).
       - `s_in = Bilinear2x(RES16_DEC, rows=[y32_in_lo..y32_in_hi])`
       - `s_in = ResAdd(s_in, SKIP32[y32_in_lo..y32_in_hi])`
       - `s_out = blk9(s_in, out_rows=[y32_lo..y32_hi])` (`DW3x3` uses `s_in` with true image border pad `128` ONLY at `y32 == 0` / `y32 == 31`, then `RMSNorm+Ada → SiLU → PW1x1 → ResAdd(s_in[y32_lo..y32_hi])`)
       - `s_out = out_norm(s_out)` (`ChannelRMSNorm` with static `out_norm_gamma_q12[16]`, `shift = 0`)
       - `s_out = SILU_LUT[s_out]`
       - `pred_u8 = head(s_out)` (`PW 16→12`, `out_mode=1`, values in `0..255` representing `x1_hat ∈ [-1, +1]`)
       - Exact Rectified Flow update in-place on `X_STATE[y32_lo..y32_hi]` + unpatchify + `4×4` Bayer + `RGB555_LUT` + `2×2 PLOT` into `FB_BASE`!

---

## 2. Exact Fixed-Point & Integer Arithmetic

### 2.1 Tensor Representation & Clamps
- Feature tensors are HWC `[y, x, c]` biased unsigned bytes `a_u8 = a_i8 + 128` (`0..255`, zero = `128`), where `a_i8 = a_u8 - 128` represents **Q2.5** (`1.0 = 32`, range `[-4.0, +3.96875]`).
- Exact clamps:
  - `clamp_i8(v)  = max(-128, min(127, v))`
  - `clamp_u8(v)  = max(0, min(255, v))`
  - `clamp_i16(v) = max(-32768, min(32767, v))`
- All `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `// (1 << k)` and GSU-2 `ASR` / `FMULT`).

### 2.2 Step 0 Noise PRNG (`V_CMD = 0`: `seed_u16 → X_STATE[32, 32, 12]`)
- Initial 16-bit state: `state = (seed_u16 ^ 0xACE1) & 0xFFFF`
- For flat byte index `i = 0 .. 12287` (`X_STATE` in HWC order `py=0..31, px=0..31, c12=0..11`):
  ```python
  state = (state * 25173 + 13849) & 0xFFFF
  X_STATE[i] = GAUSS_LUT[state >> 8]
  ```
- Step 0 display RGB8 for each byte `x_u8 = X_STATE[py, px, c12]`:
  ```python
  rgb8 = clamp_u8(((int(x_u8) - 128) << 2) + 128)
  ```
- Plot all `64×64` pixels via `4×4` Bayer → `BGR555` → `RGB555_LUT` → `2×2 PLOT`.

### 2.3 Exact `UMULT` Conv (`PWLayer` & `DWLayer`) + `FMULT + ADC 0` Requantize
Identical to `PCFX` v1 (`snes-persian-gen/ml/SPEC.md` §2.3):
- Weights stored as biased unsigned bytes: `w_u8 = w_i8 + 128` (`w_i8 ∈ [-127, +127]`).
- Per-output-channel: `bias_folded[co]` (`int32`), `mult_q15[co]` (`int16` in `[0, 32767]`).
- Per-layer: `pre_shift` (`int8` in `[-4, +8]`), `out_mode` (`0` = `int8+128`, `1` = `uint8` `0..255`).
- Exact accumulation over `K` taps (`K = C_in` for PW, `K = 9` for DW3x3 with border pad `a_u8 = 128`):
  ```python
  sum_aw = sum(int(a_u8[k]) * int(w_u8[co, k]) for k in range(K))
  sum_a  = sum(int(a_u8[k]) for k in range(K))
  acc_i32 = sum_aw - (sum_a << 7) + bias_folded[co]
  if pre_shift >= 0:
      v16 = clamp_i16(acc_i32 >> pre_shift)
  else:
      v16 = clamp_i16(acc_i32 << (-pre_shift))
  y = (v16 * int(mult_q15[co]) + 32768) >> 16
  out_u8 = (clamp_i8(y) + 128) if out_mode == 0 else clamp_u8(y)
  ```

### 2.4 Exact Channel-RMSNorm + Fused AdaMod
Identical to `PCFX` v1 (§2.5):
- For each pixel with `C ∈ {16, 32, 48, 96}` channels `h_i8[c] = int(h_u8[c]) - 128`:
  1. `sum_sq = sum(h_i8[c] * h_i8[c] for c in range(C))`
  2. Exact division-free `mean_sq`:
     - `C == 16`: `sum_sq >> 4`
     - `C == 32`: `sum_sq >> 5`
     - `C == 48`: `((sum_sq >> 5) * 21845) >> 15`
     - `C == 96`: `((sum_sq >> 6) * 21845) >> 15`
  3. `inv_rms_q11 = INVSQRT_LO[mean_sq]` if `mean_sq < 256` else `INVSQRT_HI[min(255, mean_sq >> 6)]`
  4. Per channel `c = 0 .. C - 1`:
     ```python
     h_norm_q8 = ((h_i8[c] << 8) * inv_rms_q11) >> 16          # SWAP + FMULT
     y = ((h_norm_q8 * gain_q12[c]) >> 15) + shift_q5[c]       # FMULT; ROL + ADD
     out_u8[c] = clamp_i8(y) + 128
     ```
     *(For `out_norm`, `gain_q12[c] = out_norm_gamma_q12[c]` and `shift_q5[c] = 0`.)*

### 2.5 Exact `AvgPool2x2`, `Bilinear2x`, and `ResAdd`
- **`AvgPool2x2`** (`H×W×C → (H/2)×(W/2)×C`, directly on `a_u8`):
  ```python
  dst[y, x, c] = (int(src[2*y, 2*x, c]) + int(src[2*y, 2*x+1, c])
                + int(src[2*y+1, 2*x, c]) + int(src[2*y+1, 2*x+1, c]) + 2) >> 2
  ```
- **`Bilinear2x`** (`align_corners=False`, directly on `a_u8`, identical to `PCFX` v1 §2.6):
  ```python
  yi0 = yo >> 1
  yi1 = max(0, yi0 - 1) if (yo & 1) == 0 else min(H - 1, yi0 + 1)
  xi0 = xo >> 1
  xi1 = max(0, xi0 - 1) if (xo & 1) == 0 else min(W - 1, xi0 + 1)
  dst[yo, xo, c] = (9*p00 + 3*p01 + 3*p10 + p11 + 8) >> 4
  ```
- **`ResAdd`**:
  ```python
  out_u8 = clamp_i8((int(a_u8) - 128) + (int(b_u8) - 128)) + 128
  ```

### 2.6 Exact Integer Rectified Flow Step Update (`V_CMD = 3`)
For each byte `c12 ∈ 0..11` of patch `(py, px)` (`py ∈ [y32_lo..y32_hi]`, `px ∈ 0..31`), given `x_u8 = X_STATE[py, px, c12]` and `p_u8 = pred_u8[py - y32_lo, px, c12]`:
- **Final Step (`alpha_q15 == 0`)**:
  ```python
  rgb8 = p_u8                                              # full 8-bit x1_hat!
  X_STATE[py, px, c12] = clamp_i8((int(p_u8) - 128 + 2) >> 2) + 128
  ```
- **Intermediate Step (`alpha_q15 > 0`, e.g. `5461, 6554, 8192, 10923, 16384`)**:
  ```python
  xt_q7   = (int(x_u8) - 128) << 2                         # int16 in [-512, +508]
  x1_q7   = int(p_u8) - 128                                # int16 in [-128, +127]
  diff_q7 = x1_q7 - xt_q7                                  # int16 in [-636, +639]
  delta_q7 = (diff_q7 * alpha_q15) >> 15                   # exact GSU-2 FMULT; ROL
  xn_q7   = xt_q7 + delta_q7                               # int16
  X_STATE[py, px, c12] = clamp_i8((xn_q7 + 2) >> 2) + 128
  rgb8 = clamp_u8(xn_q7 + 128)
  ```

### 2.7 Exact 4×4 Bayer Dither & Mode 3 Palette Lookup
Identical to `PCFX` v1 (§2.8):
```python
BAYER4_D3 = [
    [0, 4, 1, 5],
    [6, 2, 7, 3],
    [1, 5, 0, 4],
    [7, 3, 6, 2],
]
d = BAYER4_D3[y64 & 3][x64 & 3]
r5 = min(31, (r8 + d) >> 3)
g5 = min(31, (g8 + d) >> 3)
b5 = min(31, (b8 + d) >> 3)
bgr555 = (b5 << 10) | (g5 << 5) | r5
mode3_idx = RGB555_LUT[bgr555]  # in 4..255
```
CGRAM reservation (`palette[256]`, `uint16` LE SNES `BGR555`):
- `0 = 0x1041`, `1 = 0x7FFF`, `2 = 0x273F`, `3 = 0x45EE` (HUD; WRAM HDMA swaps `4..15` outside viewport!)
- `4..255` (`252` colors): k-means optimal Persian cat palette.

---

## 3. Shared Lookup Tables (Exact Python Formulas)
Identical to `PCFX` v1 (§4):
1. `SILU_LUT[256]` (`uint8`): `clamp_i8(round((x / (1 + exp(-x))) * 32.0)) + 128` for `x = (u - 128) / 32.0`.
2. `GAUSS_LUT[256]` (`uint8`): `clamp_i8(round(erfinv(2 * ((i + 0.5)/256) - 1) * sqrt(2) * 32.0)) + 128`.
3. `INVSQRT_LO[256]` (`int16` LE): `min(32767, round(2048.0 * 32.0 / sqrt(m + 0.1024)))`.
4. `INVSQRT_HI[256]` (`int16` LE): `min(32767, round(2048.0 * 32.0 / sqrt(idx * 64 + 32 + 0.1024)))`.
5. `BAYER4_DUP[32]` (`uint8`): `BAYER4_D3` flattened (`16 B`) repeated twice.

---

## 4. `PFDF` v1 Binary File Format (`out/persian_diff_snes.bin`, Little-Endian)

### 4.1 Header (`64 bytes`, offset `0`)
| Offset | Size | Type | Field | Notes |
| --- | --- | --- | --- | --- |
| `0` | 4 | `char[4]` | `magic` | `"PFDF"` (`0x50 0x46 0x44 0x46`) |
| `4` | 2 | `uint16` | `version` | `1` |
| `6` | 2 | `uint16` | `flags` | `0` |
| `8` | 1 | `uint8` | `num_coats` | `6` (`0..5`: ANY, WHITE, GINGER, SILVER, BLACK, CALICO) |
| `9` | 1 | `uint8` | `num_t_slots` | `8` (`0..7` shared across 6-step & 4-step) |
| `10` | 1 | `uint8` | `num_blocks` | `10` (`blk_id 0..9`) |
| `11` | 1 | `uint8` | `num_records` | `28` (`rec_id 0..27`) |
| `12` | 4 | `uint8[4]` | `ch[4]` | `[16, 32, 48, 96]` (`32×32, 16×16, 8×8, 4×4`) |
| `16` | 4 | `uint8[4]` | `blk_enc[4]` | `[1, 1, 2, 2]` (enc32, enc16, enc8, bot4) |
| `20` | 4 | `uint8[4]` | `blk_dec[4]` | `[1, 1, 2, 0]` (dec32, dec16, dec8, unused) |
| `24` | 2 | `uint16` | `style_bytes` | `1920` (`sum(C) * 4` bytes per `(t_slot, coat)` table) |
| `26` | 2 | `uint16` | `reserved0` | `0` |
| `28` | 4 | `uint32` | `lut_offset` | `64` |
| `32` | 4 | `uint32` | `weights_offset` | `34912` (`64 + 34848`) |
| `36` | 4 | `uint32` | `ada_offset` | Byte offset of `ADA_TABLES[48]` |
| `40` | 4 | `uint32` | `total_bytes` | Total file length in bytes |
| `44` | 20 | `uint8[20]` | `reserved1` | Zero-padded |

### 4.2 LUT Section (`34,848 bytes`, at `lut_offset = 64`)
Maps directly to SNES Bank `$41` (`$41:0000..$41:881F`, IDENTICAL to `PCFX` v1!):
| Rel Offset | Size | Type | Table |
| --- | --- | --- | --- |
| `0x0000` | `32,768 B` | `uint8[32768]` | `RGB555_LUT` (indexed by BGR555, values `4..255`) |
| `0x8000` | `512 B` | `uint16[256]` | `CGRAM_PAL` (SNES BGR555; `0..3` HUD, `4..255` cats) |
| `0x8200` | `256 B` | `uint8[256]` | `SILU_LUT` (`a_u8 → a_u8`) |
| `0x8300` | `256 B` | `uint8[256]` | `GAUSS_LUT` (`idx → z_u8`) |
| `0x8400` | `512 B` | `int16[256]` | `INVSQRT_LO` |
| `0x8600` | `512 B` | `int16[256]` | `INVSQRT_HI` |
| `0x8800` | `32 B` | `uint8[32]` | `BAYER4_DUP` (`16 B` repeated twice) |

### 4.3 Weights Section (at `weights_offset = 34,912`, `~55 KB` — fits inside ONE 64 KB ROM Bank `$42`!)
1. Static arrays:
   - `pos_8x8_u8`: `uint8[8, 8, 48]` (`3,072 B`, HWC biased `i8 + 128`)
   - `pos_4x4_u8`: `uint8[4, 4, 96]` (`1,536 B`, HWC biased `i8 + 128`)
   - `out_norm_gamma_q12`: `int16[16]` (`32 B`)
2. 28 Layer records (`rec_id = 0..27`) in exact execution order, using `PCFX` v1 `PWLayer` / `DWLayer` record format (`8 B` header + `int32 bias_folded` + `int16 mult_q15` + `uint8 weights`):
   - `PWLayer`: `uint16 c_in, uint16 c_out, int8 pre_shift, uint8 out_mode, uint16 reserved(0)` + `bias_folded[C_out]` + `mult_q15[C_out]` + `weights[C_out/4, C_in, 4]` (**4-out-ch interleaved!**)
   - `DWLayer`: `uint16 c, uint16 k(9), int8 pre_shift, uint8 out_mode(0), uint16 reserved(0)` + `bias_folded[C]` + `mult_q15[C]` + `weights[C, 9]` (row-major `dy∈{-1,0,+1}, dx∈{-1,0,+1}`)
   - Exact `rec_id` table:
     | `rec_id` | Name | Type | Shape |
     | --- | --- | --- | --- |
     | `0` | `stem32` | PW | `12 → 16` (`out_mode=0`) |
     | `1, 2` | `blk0` (`enc32`) | DW, PW | `16`, `16 → 16` |
     | `3` | `down16` | PW | `16 → 32` |
     | `4, 5` | `blk1` (`enc16`) | DW, PW | `32`, `32 → 32` |
     | `6` | `down8` | PW | `32 → 48` |
     | `7, 8` | `blk2` (`enc8_0`) | DW, PW | `48`, `48 → 48` |
     | `9, 10` | `blk3` (`enc8_1`) | DW, PW | `48`, `48 → 48` |
     | `11` | `down4` | PW | `48 → 96` |
     | `12, 13` | `blk4` (`bot4_0`) | DW, PW | `96`, `96 → 96` |
     | `14, 15` | `blk5` (`bot4_1`) | DW, PW | `96`, `96 → 96` |
     | `16` | `up8` | PW | `96 → 48` |
     | `17, 18` | `blk6` (`dec8_0`) | DW, PW | `48`, `48 → 48` |
     | `19, 20` | `blk7` (`dec8_1`) | DW, PW | `48`, `48 → 48` |
     | `21` | `up16` | PW | `48 → 32` |
     | `22, 23` | `blk8` (`dec16`) | DW, PW | `32`, `32 → 32` |
     | `24` | `up32` | PW | `32 → 16` |
     | `25, 26` | `blk9` (`dec32`) | DW, PW | `16`, `16 → 16` |
     | `27` | `head` | PW | `16 → 12` (`out_mode=1`, `0..255`) |

### 4.4 Pre-Baked Ada Section (`92,160 bytes`, at `ada_offset`)
- `48` independent fixed-size `1,920 B` records (`idx = t_slot * 6 + coat_id`, `t_slot ∈ 0..7`, `coat_id ∈ 0..5`):
  - Bank-aligning note for `build.py`: each `1,920 B` record is self-contained and non-straddling (`0..23` = `46,080 B` fits cleanly inside Bank `$43`, `24..47` = `46,080 B` fits cleanly inside Bank `$44`, or each of the 48 `1,920 B` records can be placed via `LoadRecPtr`!).
  - Concatenation of `blk 0..9` style slices (`[16, 32, 48, 48, 96, 96, 48, 48, 32, 16]` channels).
  - Each channel is `4 B`: `int16 gain_q12`, `int16 shift_q5` (little-endian, matching `STYLE_BUF` directly!).
  - Exact byte offsets inside `STYLE_BUF` (`$C800`):
    - `blk0`: `+0` (`64 B`), `blk1`: `+64` (`128 B`), `blk2`: `+192` (`192 B`), `blk3`: `+384` (`192 B`),
    - `blk4`: `+576` (`384 B`), `blk5`: `+960` (`384 B`), `blk6`: `+1344` (`192 B`), `blk7`: `+1536` (`192 B`),
    - `blk8`: `+1728` (`128 B`), `blk9`: `+1856` (`64 B`). Total = `1,920 B`.

Total `PFDF` v1 binary size: **`~183 KB`** (fits cleanly in a **512 KB LoROM cartridge**, 4 data banks `$41..$44`, zero bank crossings!).
