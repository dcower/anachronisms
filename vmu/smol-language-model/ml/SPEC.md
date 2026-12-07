# VMU 512-Byte SSM Binary & Integer Math Specification (`VSSM` v3 — `r/VMU`)

Locked contract between `vmu-ssm-512b/ml/` and `vmu-ssm-512b/rom/` for running a 2024 **3-layer MinGRU + Dual-Tile ReLU FFN** State-Space Language Model natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670, strictly `<=512 B` WRAM, `<=64 KB` single-bank `LDC` Flash ROM loaded at `WEIGHTS_BASE = $1800`, up to `59,392 B` weights).

## 1. WRAM Budget (512 Bytes Strict)

- **Bank 1 (`0x00..0xFF`, 256B, dedicated to SSM)**:
  - `0x00..0x0F` (16B): Bank-1 indirect registers `R0..R3` + hot inner-loop vars.
  - `0x10..0x4F` (64B): `h[0]` (`int8[64]`)
  - `0x50..0x8F` (64B): `h[1]` (`int8[64]`)
  - `0x90..0xCF` (64B): `x` (`int8[64]`)
  - `0xD0..0xFF` (48B): `tmp` (`int8[48]`, reused across `n_ffn` sequential 48-wide FFN tiles -> **zero extra WRAM** for 96–144 FFN neurons/layer!)
- **Bank 0 (`0x00..0xFF`, 256B)**:
  - `0x00..0xBF`: UI/buttons/LCD/buzzer state, 16-bit LFSR RNG, Top-12 sampling buffer (`u16[12]` token IDs + `int8[12]` logits = 36B), hardware stack.
  - `0xC0..0xFF` (64B): `h[2]` (`int8[64]`, Layer 2 hidden state -> **192 B total constant-size SSM state** across 3 layers).

## 2. `ssm_weights.bin` Binary Layout (Little-Endian, Loaded at `$1800`)

Maximum size: `59,392` bytes (`$1800..$FFFF`, single-bank `LDC` addressable).

### 32-Byte Header (`0x00..0x1F`)

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0x00` | 4 | `magic` | ASCII `"VSSM"` |
| `0x04` | 1 | `ver` | `3` (backward-compatible reader also supports `1` and `2`) |
| `0x05` | 1 | `L` | Number of MinGRU+FFN layers (`1..3`, shipped `3`) |
| `0x06` | 1 | `D` | Hidden state / model dim (`% 4 == 0`, shipped `64`) |
| `0x07` | 1 | `D_ff` | Width per FFN tile (`% 4 == 0`, shipped `48`) |
| `0x08` | 2 | `V` | Vocabulary size (`u16 LE`, e.g. `384`, `448`, or `512`) |
| `0x0A` | 2 | `off_vocab` | Offset from file start to vocab table (`V * tok_bytes` bytes) |
| `0x0C` | 2 | `off_luts` | Offset from file start to LUT block (`768` bytes) |
| `0x0E` | 2 | `off_emb` | Offset from file start to INT4 embedding block (`16 + V * (D/2)` bytes) |
| `0x10` | 2 | `off_layers` | Offset from file start to `L` layer blocks |
| `0x12` | 2 | `off_lm_head` | Offset from file start to INT4 LM head block |
| `0x14` | 2 | `total_bytes` | Total byte length of `ssm_weights.bin` (`<= 59,392`) |
| `0x16` | 2 | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` field zeroed during calc) |
| `0x18` | 1 | `top_k` | Top-K sampling width (`12`) |
| `0x19` | 1 | `tok_bytes` | Bytes per vocab entry (`6` or `8`) |
| `0x1A` | 1 | `n_ffn` | Sequential 48-wide ReLU FFN blocks per layer (`2` -> 96 FFN neurons/layer) |
| `0x1B` | 1 | `flags` | `0x03`: bit 0 = INT4 `emb` with 16B LUT, bit 1 = INT4 sign-mag `lm_head` |
| `0x1C` | 4 | `reserved` | All zeros |

### Sections

1. **Vocab (`off_vocab`, `V * tok_bytes` bytes)**:
   - Null-padded ASCII (`0x00` terminates string; non-printing control tokens start with `0x00`).
   - `0 = <ANY>`, `1 = <EOS>`, `2 = '\n'`, `3 = ' '`, `4 = <ASKRED>`, `5 = <AITA>`, `6 = <ELI5>`, `7 = <DADJOK>`, `8..51` = 44 single ASCII chars, `52..V-1` = whole-word BPE merges (`<= tok_bytes` ASCII bytes).
2. **LUTs (`off_luts`, 768 bytes)**:
   - `SIGMOID_LUT[256]` (`uint8`): `round(255 / (1 + exp(-(u - 128) / 32)))`.
   - `TANH_LUT[256]` (`int8`): `round(127 * tanh((u - 128) / 32))`.
   - `EXP_LUT[256]` (`uint8`, `0..21`): `round(21 * exp(-d / 16))` (`sum(w[0..11]) <= 252` in `uint8`).
3. **INT4 Embeddings (`off_emb`, `16 + V * (D/2)` bytes when `flags & 1`)**:
   - `EMB_LUT[16]` (`int8[16]` in `-127..127`) immediately followed by `emb[V * (D/2)]` packed nibbles: low nibble (`bits 3:0`) = `k+0`, high nibble (`bits 7:4`) = `k+1`; `x[k] = EMB_LUT[nib]`.
4. **Per-Layer Ternary Blocks (`off_layers`, `L` times)**:
   - Each `M x K` ternary block: `W[M*(K/4)]` (4 trits/byte LSB-first: `00=0, 01=+1, 10=-1, 11=0`) + `b[M]` (`i8`) + `scale_u8` (`1..255`) + `shift_u8` (`8..15`).
   - Layer order: `W_z (D×D)`, `W_h (D×D)`, `W_o (D×D)`, followed by `n_ffn` sequential pairs `(W_up (D_ff×D), W_dn (D×D_ff))`.
5. **INT4 Sign-Magnitude LM Head (`off_lm_head`, when `flags & 2`)**:
   - `W_lm[V * (D/2)]` packed sign-magnitude nibbles (low = `k+0`, high = `k+1`): `sign = (nib >> 3) & 1`, `wmag = nib & 7` (`0..7 -> 0..+7`, `8 -> 0`, `9..15 -> -1..-7`), followed by `b_lm[V]` (`i8`), `scale_u8` (`1..255`), `shift_u8` (`8..15`).

## 3. Bit-Exact Integer Inference Semantics

1. **Ternary `scaled_dot(W_row, vec, scale_u8, shift_u8, bias_i8) -> int8`**:
   - `acc = sum_{k=0}^{K-1} w[k] * vec[k]` (signed 16-bit).
   - `mag = -acc if acc < 0 else acc`, `q = (mag * scale_u8) >> shift_u8`, `val = -q if acc < 0 else q`, return `clamp(val + bias_i8, -127, 127)`.
2. **MinGRU + Multi-Tile FFN Layer (`l = 0..L-1`)**:
   - MinGRU fused in-place on `h[l]`: `h[l][i] = to_i8((((255 - z) * (h[l][i]^0x80) + z * (ht^0x80) + 128) >> 8) ^ 0x80)`.
   - Residual `W_o` in-place on `x`: `x[j] = clamp(x[j] + dot(W_o[l][j], h[l]), -127, 127)`.
   - For `f = 0 .. n_ffn - 1`: `tmp[m] = max(0, dot(W_up[l][f][m], x))`, `x[j] = clamp(x[j] + dot(W_dn[l][f][j], tmp), -127, 127)`.
3. **INT4 LM Head (`flags & 2`)**:
   - Pre-shift `x` in-place once: `x_s7[k] = x[k] >> 1` (two's complement arithmetic shift right 1, range `-64..+63`, guaranteeing `|acc| <= 64 * 7 * 64 = 28,672 <= 32,767`, zero signed 16-bit overflow!).
   - For `v = 0 .. V-1`: `acc = sum_{k=0}^{D-1} w4[v, k] * x_s7[k]`; `mag = abs(acc)`; `q = (mag * scale_u8) >> shift_u8`; `val = -q if acc < 0 else q`; `logit = clamp(val + b_lm[v], -127, 127)`.
4. **Top-12 Sampling**: identical to v2 (`u16` token IDs, lower `v` wins ties, 16-bit Galois LFSR `0xB400`, `thresh = ((rng & 0xFF) * sum(w)) >> 8`).
