# VMU 512-Byte SSM Binary & Integer Math Specification (`VSSM` v4.0 — `r/VMU`)

Locked contract between `vmu-ssm-512b/ml/` and `vmu-ssm-512b/rom/` for running a **3-layer ALL-INT4 MinGRU + Dual-Tile SiLU-4x FFN** State-Space Language Model (`VSSM v4.0`) natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670, strictly `<= 512 B` WRAM with `0 B VTRBF`, `<= 64 KB` single-bank `LDC` Flash ROM with `WEIGHTS_BASE = $1800`, up to `59,392 B` weights).

Backward-compatible reference reader (`ml/ref_infer.py`) also supports `VSSM` v1, v2, and v3 binaries.

## 1. WRAM Budget (512 Bytes Strict, `0 B VTRBF`)

- **Bank 1 (`0x00..0xFF`, 256 B, dedicated to SSM)**:
  - `0x00..0x0F` (16 B): Bank-1 indirect registers `R0..R3`, hot INT4 dot-product vars, lossless sign-mag packing scratch (`SM_LSB0..7`).
  - `0x10..0x4F` (64 B): `h[0]` (`int8[64]`, Layer 0 persistent SSM state)
  - `0x50..0x8F` (64 B): `h[1]` (`int8[64]`, Layer 1 persistent SSM state)
  - `0x90..0xCF` (64 B): `x` (`int8[64]`, active residual stream)
  - `0xD0..0xFF` (48 B): `tmp` (`int8[48]`, reused across `n_ffn=2` sequential 48-wide FFN tiles -> 96 FFN neurons/layer with zero extra WRAM)
- **Bank 0 (`0x00..0xFF`, 256 B)**:
  - `0x00..0x7F` (128 B): UI/buttons/LCD/buzzer state, 16-bit LFSR RNG, Top-12 sampling buffers (`TOP_TOK0[12]`, `TOP_LOG0[12]`), matvec & MinGRU gate temporaries.
  - `0x80..0x9F` (32 B): Hardware stack (`SP` init `$7F`, peak depth `13 B`, `19 B` margin).
  - `0xA0..0xBF` (32 B): `v4` config/flags, `TOP_TOK_H0[12]`, shared 6-byte 4-token history ring (`HIST` powering both `k=3` Layer-0 conv and 4-token repetition penalty).
  - `0xC0..0xFF` (64 B): `h[2]` (`int8[64]`, Layer 2 persistent SSM state -> `192 B` total constant-size recurrent state across 3 layers).

## 2. `ssm_weights.bin` Binary Layout (Little-Endian, Loaded at `$1800`)

Maximum size at `$1800`: `59,392` bytes (`$1800..$FFFF`, single-bank `LDC` addressable). Shipped `v4.0` binary is `59,339` bytes (`+53 B` headroom).

### 32-Byte Header (`0x00..0x1F`)

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0x00` | 4 | `magic` | ASCII `"VSSM"` |
| `0x04` | 1 | `ver` | `4` |
| `0x05` | 1 | `L` | Number of MinGRU+FFN layers (`3`) |
| `0x06` | 1 | `D` | Model/state dimension (`64`, `% 4 == 0`) |
| `0x07` | 1 | `D_ff` | Width per FFN tile (`48`, `% 4 == 0`) |
| `0x08` | 2 | `V` | Vocabulary size (`u16 LE`, `448`) |
| `0x0A` | 2 | `off_vocab` | Offset from file start to vocab table (`V * tok_bytes` bytes) |
| `0x0C` | 2 | `off_luts` | Offset from file start to LUT block (`1,280` bytes when `b6` & `b7` set) |
| `0x0E` | 2 | `off_emb` | Offset from file start to `EMB_LUT[16]` (`16` bytes when weight-tied) |
| `0x10` | 2 | `off_layers` | Offset from file start to `L` layer blocks |
| `0x12` | 2 | `off_lm_head` | Offset from file start to weight-tied INT4 LM head block |
| `0x14` | 2 | `total_bytes` | Total byte length of `ssm_weights.bin` (`59,339`) |
| `0x16` | 2 | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed during calc) |
| `0x18` | 1 | `top_k` | Top-K sampling width (`12`) |
| `0x19` | 1 | `tok_bytes` | Fixed ASCII bytes per vocab entry (`8`) |
| `0x1A` | 1 | `n_ffn` | Sequential 48-wide FFN tiles per layer (`2` -> 96 neurons/layer) |
| `0x1B` | 1 | `flags` | `0xFF`: `b0` INT4 emb, `b1` INT4 lm_head, `b2` weight-tied Emb+LM, `b3` INT4 MinGRU, `b4` INT4 FFN up, `b5` INT4 FFN dn, `b6` L1 Pre-Norm, `b7` FFN `ACT_LUT` |
| `0x1C` | 1 | `flags2` | `0x36`: `b1` `k=3` Layer-0 conv, `b2` diag state feedback, `b4` `CUR_COL`/`CUR_ROW` pos emb, `b5` per-row `scale_u8` on `lm_head` (`b0` GLU, `b3` h_init, `b6` per-row layer scales unused in shipped `v4.0`) |
| `0x1D` | 1 | `decode_cfg` | `0x03`: `b0` 4×12 word-wrap & special-token guard, `b1` 4-token repetition penalty on `v>=52`, `b7..b2` `rep_pen>>2` (`0` -> `24` ticks = `1.5` nats). Raw logits untouched for BPC. |
| `0x1E` | 2 | `off_extra` | Offset from file start to extra block (`conv_w1[D]`, `conv_w2[D]`, `pos_lut[16]`, `col_emb[12*D/2]`, `row_emb[4*D/2]`) |

### Sections

1. **Vocab (`off_vocab`, `V * tok_bytes` = `3,584` B)**:
   - Fixed-width NUL-padded ASCII (`0 = <ANY>`, `1 = <EOS>`, `2 = '\n'`, `3 = ' '`, `4..7 = <ASKRED>/<AITA>/<ELI5>/<DADJOK>`, `8..51 = 44 single ASCII chars`, `52..447 = 396 pruned-BPE Viterbi tokens`).
2. **LUTs (`off_luts`, `1,280` B)**:
   - `SIGMOID_LUT[256]` (`u8`): `round(255 / (1 + exp(-(u - 128) / 32)))`.
   - `TANH_LUT[256]` (`i8`): `round(127 * tanh((u - 128) / 32))`.
   - `EXP_LUT[256]` (`u8`, `0..21`): `round(21 * exp(-u / 16))`.
   - `INV_NORM_LUT[256]` (`u8`, Q2.6 `64 == 1.0x`, `1..255`): `clamp(round(64 * 3072 / (idx * 32 + 16)), 1, 255)` (`idx == 0 -> 255`).
   - `ACT_LUT[256]` (`i8`, `SiLU-4x`): `round(127 * x / (1 + exp(-4 * x)))` where `x = clamp(u - 128, -127, 127) / 127`.
3. **Weight-Tied `EMB_LUT` (`off_emb`, `16` B when `flags & 0x04`)**:
   - `EMB_LUT[16]` (`i8[-127..127]`, `EMB_LUT[8] == EMB_LUT[0]`). `load_embedding(tok)` reads the `D/2 = 32` packed sign-magnitude nibble bytes from `off_lm_head + tok * 32` and indexes `EMB_LUT[nib]` (low nibble = `k+0`, high nibble = `k+1`).
4. **Per-Layer ALL-INT4 Blocks (`off_layers`, `L = 3` × `12,846` B = `38,538` B)**:
   - Each `M × K` INT4 block: `W[M*(K/2)]` sign-magnitude nibbles (`0..7 -> 0..+7, 8 -> 0, 9..15 -> -1..-7`), `b[M]` (`i8`), `scale_u8` (`1..255`), `shift_u8` (`8..15`).
   - Layer order: `W_z (64×64)`, `W_h (64×64)`, `u_z[64]` (`i8`), `u_h[64]` (`i8`), `W_o (64×64)`, followed by `n_ffn = 2` pairs `(W_up (48×64), W_dn (64×48))`.
5. **Weight-Tied INT4 LM Head w/ Per-Row `scale_u8` (`off_lm_head`, `15,233` B)**:
   - `W_lm[448 * 32]` (`14,336` B) + `b_lm[448]` (`i8`) + `scale_u8[448]` (`u8`) + `shift_u8` (`1` B).
6. **Extra Block (`off_extra`, `656` B)**:
   - `conv_w1[64]` (`i8`), `conv_w2[64]` (`i8`), `pos_lut[16]` (`i8`), `col_emb[12 * 32]` (packed INT4 nibbles), `row_emb[4 * 32]` (packed INT4 nibbles).

## 3. Bit-Exact Integer Inference Semantics (`v4.0`)

1. **Shared `mul_i8_q7(a, b)`**: `0` if `a == 0 or b == 0`, else `sign(a*b) * ((abs(a) * abs(b)) >> 7)`.
2. **Unified INT4 MatMul (symmetric on-the-fly halving, zero overflow)**:
   - `x_s = sign(vec[k]) * (abs(vec[k]) >> 1)` (`-63..+63`, leaves `vec` intact in WRAM; `|acc| <= 64*7*63 = 28,224 <= 32,767`).
   - `acc = sum_k w4[k] * x_s[k]`; `q = (abs(acc) * eff_sc) >> eff_sh`; `val = -q if acc < 0 else q`; return `clamp(val + bias_i8, -127, 127)`.
3. **Scale-Folded Dynamic L1 Pre-Norm (`0 B` WRAM)**:
   - `s = sum_k abs(x[k])` (`0..8128`), `g = INV_NORM_LUT[min(255, s >> 5)]`.
   - `prod = scale_u8 * g; sh = shift_u8 + 6; while prod > 255 and sh > 8: prod >>= 1; sh -= 1; while sh > 15: prod >>= 1; sh -= 1; eff_sc = clamp(prod, 1, 255); eff_sh = sh`.
   - Applied before `W_z`, `W_h`, each `W_up`, and `W_lm` (not `W_o` or `W_dn`).
4. **Input Conditioning (`k=3` Conv + `CUR_COL`/`CUR_ROW` Pos Emb)**:
   - Load `x = emb[tok_t]` from `W_lm` via `EMB_LUT`.
   - If `len(hist) >= 1`: `x[k] = clamp(x[k] + mul_i8_q7(conv_w1[k], emb[hist[-1]][k]), -127, 127)`.
   - If `len(hist) >= 2`: `x[k] = clamp(x[k] + mul_i8_q7(conv_w2[k], emb[hist[-2]][k]), -127, 127)`.
   - Push `tok_t` into 4-entry `hist`, advance `(col, row)` by `tok_t` (`col in 0..12`, `row in 0..3`), set `c_idx = 0 if col >= 12 else col`, `r_idx = min(3, row + (1 if col >= 12 else 0))`, and add `x[k] = clamp(clamp(x[k] + col_emb[c_idx][k], -127, 127) + row_emb[r_idx][k], -127, 127)`.
5. **MinGRU w/ Diagonal State Feedback + Dual-Tile `SiLU-4x` FFN**:
   - `pre_z = clamp(dot(W_z, x) + mul_i8_q7(u_z[i], h[l][i]), -127, 127)`, same for `pre_h`.
   - `z = SIGMOID_LUT[pre_z ^ 0x80]`, `ht = TANH_LUT[pre_h ^ 0x80]`, `h[l][i] = to_i8((((255 - z) * (h[l][i]^0x80) + z * (ht^0x80) + 128) >> 8) ^ 0x80)`.
   - `x[j] = clamp(x[j] + dot(W_o, h[l]), -127, 127)`.
   - For `f = 0..1`: `tmp[m] = ACT_LUT[dot(W_up, x) ^ 0x80]`, `x[j] = clamp(x[j] + dot(W_dn, tmp), -127, 127)`.
6. **Top-12 Sampling w/ `decode_cfg = 0x03`**:
   - Raw `lm_head` logits are evaluated directly for BPC. During Top-12 selection: `b0` filters illegal control tokens, leading spaces at `col=0`, blank lines (`\n` at `col=0`), 5th-line spills (`\n` at `row>=3`), and col-12 overflows (`col + len(tok) > 12`); `b1` subtracts `rep_pen = 24` (`1.5` nats, clamped `[-127, 127]`) for any `v >= 52` in `hist`. Unfilled slots (`-128`) get sampling weight `0`.
