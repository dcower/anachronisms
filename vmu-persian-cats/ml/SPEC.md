# VMU 512-Byte Visual MinGRU Binary & Integer Math Specification (`VCAT` v1)

Locked contract between `vmu-persian-cats/ml/` and `vmu-persian-cats/rom/` for running a **24-Token VQ-Tile 3-Layer MinGRU + Multi-Tile ReLU FFN** Persian Cat Generator natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670, strictly `<= 512 B` WRAM, `<= 64 KB` single-bank `LDC` Flash ROM with `vmu_cats.bin` loaded at `WEIGHTS_BASE = $1800`, up to `59,392 B`).

Header offsets `0x00..0x1B` intentionally mirror `VSSM v3` (`vmu-ssm-512b`) for zero-friction LC8670 kernel reuse, extended with:
1. A **`256 × 8 B = 2,048 B`** 1-bit `8×8` visual tile codebook (`off_codebook` at `0x0A`), copied directly into VMU LCD XRAM.
2. A **`24`-position INT4 LUT spatial embedding table** (`off_pos` at `0x1C`, `16 + 24 × 32 = 784 B`) added to `x` at tile step `p = 0..23` with **0 B extra WRAM**.
3. An output-only **`M_tiles = 256`** INT4 sign-magnitude `lm_head` (`M_tiles` at `0x1E`), predicting tile IDs `0..255` exclusively so every sampled token is a valid `u8` tile ID.

---

## 1. WRAM Budget (512 Bytes Strict)

- **Bank 1 (`0x00..0xFF`, 256 B, dedicated to neural engine)**:
  - `0x00..0x0F` (16 B): Bank-1 indirect registers `R0..R3` + hot inner-loop scratch.
  - `0x10..0x4F` (64 B): `h[0]` (`int8[64]`)
  - `0x50..0x8F` (64 B): `h[1]` (`int8[64]`)
  - `0x90..0xCF` (64 B): `x` (`int8[64]`)
  - `0xD0..0xFF` (48 B): `tmp` (`int8[48]`, reused across `n_ffn` sequential 48-wide FFN tiles -> zero extra WRAM).
- **Bank 0 (`0x00..0xFF`, 256 B)**:
  - `0x00..0x7F`: Config, pointers, PRNG, coat mode, temp, tile cursor `p (0..23)`, Top-12 sampling buffer (`u8[12]` tile IDs + `int8[12]` logits = 24 B), UI/LCD/buzzer state.
  - `0x80..0x9F` (32 B): Hardware CPU stack (SP starts at `0x7F`, grows upward; peak ~12 B).
  - `0xA0..0xBF` (32 B): Extended config (`V_H`, `n_ffn`, `flags`, `n_pos`, `PTR_POS`, `M_tiles`, etc.).
  - `0xC0..0xFF` (64 B): `h[2]` (`int8[64]`, Layer 2 persistent MinGRU hidden state -> **192 B total SSM state**).
- **XRAM (LCD Framebuffer)**:
  - Banks 0 & 1 (`192 B` active pixels across `48×32`), updated immediately after each tile `p = 0..23`.
  - `VTRBF`: **0 B (strictly unused)**.

---

## 2. `vmu_cats.bin` Binary Layout (Little-Endian, Loaded at `$1800`)

Maximum size: `59,392` bytes (`$1800..$FFFF`, single-bank `LDC` addressable).

### 32-Byte Header (`0x00..0x1F`)

Struct format: `<4sBBBBHHHHHHHHBBBBHH`

| Offset | Size | Field | Type | Description |
|---:|---:|---|---|---|
| `0x00` | 4 | `magic` | `char[4]` | ASCII `"VCAT"` |
| `0x04` | 1 | `ver` | `u8` | `1` |
| `0x05` | 1 | `L` | `u8` | Number of MinGRU+FFN layers (`1..3`, shipped `3`) |
| `0x06` | 1 | `D` | `u8` | Model/state dim (`% 4 == 0`, shipped `64`) |
| `0x07` | 1 | `D_ff` | `u8` | FFN tile width (`% 4 == 0`, shipped `48`) |
| `0x08` | 2 | `V` | `u16 LE` | Input embedding vocab size (`264`: `0..255` tiles + `256..261` coats + `262..263` reserved) |
| `0x0A` | 2 | `off_codebook` | `u16 LE` | Offset from file start to tile codebook (`M_tiles * 8 = 2,048` B) |
| `0x0C` | 2 | `off_luts` | `u16 LE` | Offset from file start to LUT block (`768` B: `SIGMOID[256]`, `TANH[256]`, `EXP[256]`) |
| `0x0E` | 2 | `off_emb` | `u16 LE` | Offset from file start to INT4 token embeddings (`16 + V * (D/2)` B) |
| `0x10` | 2 | `off_layers` | `u16 LE` | Offset from file start to `L` layer blocks |
| `0x12` | 2 | `off_lm_head` | `u16 LE` | Offset from file start to INT4 sign-mag LM head (`M_tiles` output rows) |
| `0x14` | 2 | `total_bytes` | `u16 LE` | Total byte length of `vmu_cats.bin` (`<= 59,392`) |
| `0x16` | 2 | `crc16` | `u16 LE` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, bytes `0x16..0x17` zeroed during calc) |
| `0x18` | 1 | `top_k` | `u8` | Top-K sampling width (`12`) |
| `0x19` | 1 | `n_pos` | `u8` | Number of spatial tile positions (`24` = `6×4` grid in raster order `p=0..23`) |
| `0x1A` | 1 | `n_ffn` | `u8` | Sequential 48-wide ReLU FFN blocks per layer (`2`, `3`, or `4`; read dynamically) |
| `0x1B` | 1 | `flags` | `u8` | `0x07`: bit 0 = INT4 `emb` + `EMB_LUT`, bit 1 = INT4 sign-mag `lm_head`, bit 2 = INT4 `pos_emb` + `POS_LUT` |
| `0x1C` | 2 | `off_pos` | `u16 LE` | Offset from file start to INT4 spatial pos embeddings (`16 + n_pos * (D/2)` B) |
| `0x1E` | 2 | `M_tiles` | `u16 LE` | Number of visual tiles & `lm_head` output rows (`256`; tile IDs `0..255`) |

### Token ID Map (`V = 264`, Output `M_tiles = 256`)

| Token ID | Meaning | Usage |
|---:|---|---|
| `0..255` | Visual `8×8` 1-bit tiles | Both input (steps `p = 1..23`) and `lm_head` output (`0..255`) |
| `256` | `<ANY>` | Start token at `p = 0` (unconditioned / all coats) |
| `257` | `<WHITE>` | Start token at `p = 0` (`white/cream`, dataset coat `0`) |
| `258` | `<GINGER>` | Start token at `p = 0` (`ginger/golden`, dataset coat `1`) |
| `259` | `<SILVER>` | Start token at `p = 0` (`silver/gray`, dataset coat `2`) |
| `260` | `<BLACK>` | Start token at `p = 0` (`black/smoke`, dataset coat `3`) |
| `261` | `<CALICO>` | Start token at `p = 0` (`calico/bicolor/tabby`, dataset coat `4`) |
| `262..263` | Reserved | Unused padding |

### Sections (Physical File Order)

1. **Tile Codebook (`off_codebook`, `M_tiles × 8 = 2,048` bytes)**:
   - Tile `t` (`0..255`) occupies 8 consecutive bytes at `off_codebook + t * 8`: rows `r = 0..7` (top to bottom).
   - Bit 7 (`0x80`) = leftmost pixel (`dx = 0`), bit 0 (`0x01`) = rightmost pixel (`dx = 7`).
   - Polarity: `1` = dark LCD pixel ON, `0` = light olive LCD pixel OFF (native VMU XRAM polarity).
   - Tile position `p` (`0..23`) maps to `tile_row = p // 6` (`0..3`), `col = p % 6` (`0..5`), covering pixel rows `y = tile_row * 8 + r` (`r = 0..7`) and pixel columns `x = col * 8 .. col * 8 + 7`.
2. **LUTs (`off_luts`, `768` bytes)**:
   - `SIGMOID_LUT[256]` (`uint8`): `round(255 / (1 + exp(-(u - 128) / 32)))`.
   - `TANH_LUT[256]` (`int8`): `round(127 * tanh((u - 128) / 32))`.
   - `EXP_LUT[256]` (`uint8`, `0..21`): `round(21 * exp(-u / 16))` (`sum(w[0..11]) <= 252` fits in `uint8`).
3. **INT4 Token Embeddings (`off_emb`, `16 + V * (D/2)` bytes when `flags & 1`)**:
   - `EMB_LUT[16]` (`int8[16]` in `-127..127`), immediately followed by `emb[V * (D/2)]` packed nibbles: low nibble (`bits 3:0`) = `k+0`, high nibble (`bits 7:4`) = `k+1`; `e[k] = EMB_LUT[nib]`.
4. **INT4 Spatial Positional Embeddings (`off_pos`, `16 + n_pos * (D/2)` bytes when `flags & 4`)**:
   - `POS_LUT[16]` (`int8[16]` in `-127..127`), immediately followed by `pos[n_pos * (D/2)]` packed nibbles (same low=`k+0`, high=`k+1` packing); `pe[k] = POS_LUT[nib]`.
5. **Per-Layer Ternary Blocks (`off_layers`, `L` times)**:
   - Identical to `VSSM v3`: each `M × K` ternary block is `W[M*(K/4)]` (4 trits/byte LSB-first: `00=0, 01=+1, 10=-1, 11=0`) + `b[M]` (`i8`) + `scale_u8` (`1..255`) + `shift_u8` (`8..15`).
   - Order per layer: `W_z (D×D)`, `W_h (D×D)`, `W_o (D×D)`, then `n_ffn` sequential pairs `(W_up (D_ff×D), W_dn (D×D_ff))`.
6. **INT4 Sign-Magnitude LM Head (`off_lm_head`, `M_tiles = 256` rows when `flags & 2`)**:
   - `W_lm[M_tiles * (D/2)]` packed sign-magnitude nibbles (low=`k+0`, high=`k+1`: `0..7 -> 0..+7`, `8 -> 0`, `9..15 -> -1..-7`), followed by `b_lm[M_tiles]` (`i8`), `scale_u8` (`1..255`), `shift_u8` (`8..15`).

---

## 3. Bit-Exact Integer Inference Semantics

Given `(seed: u16, temp_mul: u8, start_tok: u16 in 256..261)`:

1. **Reset**:
   - Zero `h[0..L-1][0..D-1] = 0`.
   - `rng = seed if (seed & 0xFFFF) != 0 else 0xACE1`.
   - `tok = start_tok`.
2. **Tile Loop (`p = 0 .. n_pos - 1`, i.e. `0..23`)**:
   - **Embed + Spatial Position**:
     - Load `x[k] = EMB_LUT[emb_nib(tok, k)]` for `k = 0..D-1`.
     - If `flags & 4`: `x[k] = clamp_i8(x[k] + POS_LUT[pos_nib(p, k)])` for `k = 0..D-1`, where `clamp_i8(v) = max(-127, min(127, v))`.
   - **MinGRU + Multi-Tile FFN (`l = 0 .. L-1`)** (identical to `VSSM v3`):
     - `scaled_dot(W_row, vec, scale_u8, shift_u8, bias_i8)`:
       - `acc = sum_{k=0}^{K-1} w[k] * vec[k]` (signed 16-bit).
       - `mag = -acc if acc < 0 else acc`; `q = (mag * scale_u8) >> shift_u8`; `val = -q if acc < 0 else q`; return `clamp_i8(val + bias_i8)`.
     - MinGRU fused in-place on `h[l]`:
       - `z = SIGMOID_LUT[(pre_z & 0xFF) ^ 0x80]`, `ht = TANH_LUT[(pre_h & 0xFF) ^ 0x80]`.
       - `h[l][i] = to_i8((((255 - z) * ((h[l][i] & 0xFF) ^ 0x80) + z * ((ht & 0xFF) ^ 0x80) + 128) >> 8) ^ 0x80)`.
     - Residual `W_o` in-place on `x`: `x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l]))`.
     - For `f = 0 .. n_ffn - 1`:
       - `tmp[m] = max(0, scaled_dot(W_up[l][f][m], x))`
       - `x[j] = clamp_i8(x[j] + scaled_dot(W_dn[l][f][j], tmp))`
   - **INT4 Sign-Magnitude LM Head (`v = 0 .. M_tiles - 1`)**:
     - Pre-shift `x` in-place: `x_s7[k] = x[k] >> 1` (two's complement arithmetic shift right 1, `-64..+63`; guarantees `|acc| <= 64*7*64 = 28,672 <= 32,767`, zero 16-bit overflow).
     - For `v = 0 .. M_tiles - 1`: `acc = sum_{k=0}^{D-1} w4[v, k] * x_s7[k]`, scale & clamp with `b_lm[v]`, insert `(v, logit)` into Top-12 (strictly greater `logit > top_val[k]` inserts, so lower `v` wins ties).
   - **Top-12 Integer Sampling**:
     - If `temp_mul == 0`: `next_tok = top_tok[0]` (do NOT advance `rng`).
     - Else:
       - If `rng == 0`: `rng = 0xACE1`.
       - `rng = ((rng >> 1) ^ (0xB400 if (rng & 1) else 0)) & 0xFFFF`.
       - `w[k] = EXP_LUT[min(255, (top_val[0] - top_val[k]) * temp_mul)]`, `total = sum(w[0..11])`.
       - `thresh = ((rng & 0xFF) * total) >> 8`.
       - Pick first `k` where `cum_w > thresh` (fallback `top_tok[0]`).
   - **Blit & Advance**:
     - Copy 8 bytes `codebook[next_tok][0..7]` to LCD tile `(tile_row = p // 6, col = p % 6)`.
     - `tok = next_tok`.

---

## 4. Canonical LCD Framebuffer Hash (`lcd_sha256`)

For bit-exact cross-verification between `ref_infer.py` and `lc8670_emu`:
- Pack the `48×32` 1-bit LCD as 192 raw bytes in scanline order (`y = 0..31`, `col = 0..5`, MSB-first, `1 = dark ON`, `0 = olive OFF`), without XRAM's 4-byte bank-gap padding:
  `fb[y * 6 + col] = codebook[tiles[(y // 8) * 6 + col] * 8 + (y % 8)]`.
- `lcd_sha256 = sha256(fb).hexdigest()`.

## 5. Size Budget (`L = 3, D = 64, D_ff = 48, V = 264, M_tiles = 256`)

| Component | `n_ffn = 2` | `n_ffn = 3` | `n_ffn = 4` |
|---|---:|---:|---:|
| Header | 32 B | 32 B | 32 B |
| Tile Codebook (`256 × 8`) | 2,048 B | 2,048 B | 2,048 B |
| LUTs (`SIGMOID`, `TANH`, `EXP`) | 768 B | 768 B | 768 B |
| INT4 Token Emb (`16 + 264 × 32`) | 8,464 B | 8,464 B | 8,464 B |
| INT4 Pos Emb (`16 + 24 × 32`) | 784 B | 784 B | 784 B |
| `L = 3` Ternary Layers | 19,722 B | 24,678 B | 29,634 B |
| INT4 Sign-Mag LM Head (`256 × 32 + 258`) | 8,450 B | 8,450 B | 8,450 B |
| **Total `vmu_cats.bin`** | **40,268 B** | **45,224 B** | **50,180 B** |
| **Headroom under `59,392 B` (`$1800..$FFFF`)** | **19,124 B** | **14,168 B** | **9,212 B** |
