# VMU 512-Byte SSM Binary & Integer Math Specification (`VSSM` v1)

Locked contract between `vmu-ssm-512b/ml/` and `vmu-ssm-512b/rom/` for running a 2024 **MinGRU + ReLU FFN** language model with **BitNet b1.58 (2-bit ternary)** weights natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670, 512B WRAM, <=64 KB single-bank `LDC` Flash).

## 1. WRAM Budget (512 Bytes Strict)

- **Bank 0 (`0x00..0xFF`, 256B)**: Indirect regs, UI/buttons/LCD/buzzer state, 16-bit LFSR RNG, top-4 sampling buffer (8B), hardware stack.
- **Bank 1 (`0x00..0xFF`, 256B, dedicated to SSM)**:
  - `0x00..0x0F` (16B): Bank-1 indirect registers `R0..R3` + hot matvec inner-loop vars (zero bank switches in inner loop).
  - `0x10 .. 0x10 + D - 1`: `h[0]` (`int8[D]`)
  - `0x10 + D .. 0x10 + 2*D - 1`: `h[1]` (`int8[D]`, if `L == 2`)
  - `0x10 + L*D .. 0x10 + (L+1)*D - 1`: `x` (`int8[D]`)
  - `0x10 + (L+1)*D .. 0x10 + (L+1)*D + D_ff - 1`: `tmp` (`int8[D_ff]`)
  - Constraint: `(L + 1) * D + D_ff <= 240`, `L <= 2`, `D % 4 == 0`, `D_ff % 4 == 0`, `V <= 128`.

## 2. `ssm_weights.bin` Binary Layout (Little-Endian, Loaded at `0x2000`)

Maximum size: `57,344` bytes (`0x2000..0xFFFF`, single-bank `LDC` addressable).

### 32-Byte Header (`0x00..0x1F`)

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0x00` | 4 | `magic` | ASCII `"VSSM"` |
| `0x04` | 1 | `ver` | `1` |
| `0x05` | 1 | `L` | Number of MinGRU+FFN layers (`1` or `2`) |
| `0x06` | 1 | `D` | Hidden state / model dim (`% 4 == 0`, e.g. `48` or `64`) |
| `0x07` | 1 | `D_ff` | FFN hidden dim (`% 4 == 0`, e.g. `48`) |
| `0x08` | 1 | `V` | Vocabulary size (`<= 128`, default `128`) |
| `0x09` | 1 | `flags` | `0` (reserved) |
| `0x0A` | 2 | `off_vocab` | Offset from file start to vocab table (`V * 4` bytes) |
| `0x0C` | 2 | `off_luts` | Offset from file start to LUT block (`768` bytes) |
| `0x0E` | 2 | `off_emb` | Offset from file start to embedding table (`V * D` `int8`) |
| `0x10` | 2 | `off_layers` | Offset from file start to `L` layer blocks |
| `0x12` | 2 | `off_lm_head` | Offset from file start to LM head matrix block |
| `0x14` | 2 | `total_bytes` | Total byte length of `ssm_weights.bin` |
| `0x16` | 2 | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` field zeroed during calc) |
| `0x18` | 8 | `reserved` | All zeros |

### Sections

1. **Vocab (`off_vocab`, `V * 4` bytes)**:
   - Fixed 4 bytes per token, null-padded ASCII (`0x00` terminates string).
   - `0 = <BOS>`, `1 = <EOS>`, `2 = '\n'`, `3 = ' '`, `4..47` = single ASCII chars (`A-Z`, `0-9`, `.,!?'":-`), `48..127` = 2–4 char BPE merges.
2. **LUTs (`off_luts`, 768 bytes)**:
   - `SIGMOID_LUT[256]` (`uint8`): `round(255 / (1 + exp(-(u - 128) / 32)))` for `u in 0..255`.
   - `TANH_LUT[256]` (`int8`, two's complement): `round(127 * tanh((u - 128) / 32))` for `u in 0..255`.
   - `EXP_LUT[256]` (`uint8`, `0..63`): `round(255 * exp(-d / 16)) >> 2` for `d in 0..255`.
3. **Embeddings (`off_emb`, `V * D` bytes)**:
   - Row-major `int8` (`-127..127`), Q0.7 activations.
4. **Ternary Matrix Block (`M x K`)**:
   - `W`: `M * (K / 4)` bytes, row-major. Each byte packs 4 trits LSB-first (`bits 1:0 = k+0`, `3:2 = k+1`, `5:4 = k+2`, `7:6 = k+3`): `00 = 0`, `01 = +1`, `10 = -1`, `11 = 0`.
   - `b`: `M` bytes (`int8`, `-127..127`).
   - `scale_u8`: 1 byte (`uint8`, `1..255`).
   - `shift_u8`: 1 byte (`uint8`, `8..15`).
5. **Per-Layer Order (`L` times at `off_layers`)**:
   - `W_z (D x D)`, `W_h (D x D)`, `W_o (D x D)`, `W_up (D_ff x D)`, `W_dn (D x D_ff)`.
6. **LM Head (`off_lm_head`)**:
   - `W_lm (V x D)`.

## 3. Bit-Exact Integer Inference Semantics

1. **`scaled_dot(W_row, vec, scale_u8, shift_u8, bias_i8) -> int8`**:
   - `acc = sum_{k=0}^{K-1} w[k] * vec[k]` (signed 16-bit; `|acc| <= K * 127 <= 8128`).
   - `mag = -acc if acc < 0 else acc` (`uint16`).
   - `q = (mag * scale_u8) >> shift_u8` (unsigned floor shift).
   - `val = -q if acc < 0 else q` (signed int).
   - Return `clamp(val + bias_i8, -127, 127)`.
2. **Token Step (`tok -> next_tok`)**:
   - Load `x[0..D-1] = emb[tok][0..D-1]`.
   - For `l = 0 .. L-1`:
     - **MinGRU (fused in-place on `h[l]`)**: for `i = 0 .. D-1`:
       - `pre_z = scaled_dot(W_z[l][i], x, ...)` (`int8`)
       - `pre_h = scaled_dot(W_h[l][i], x, ...)` (`int8`)
       - `z = SIGMOID_LUT[(pre_z & 0xFF) ^ 0x80]` (`uint8`)
       - `ht = TANH_LUT[(pre_h & 0xFF) ^ 0x80]` (`int8`)
       - `h_u = (h[l][i] & 0xFF) ^ 0x80`, `ht_u = (ht & 0xFF) ^ 0x80`
       - `h[l][i] = to_i8((((255 - z) * h_u + z * ht_u + 128) >> 8) ^ 0x80)`
     - **Output projection + residual (in-place on `x`)**: for `j = 0 .. D-1`:
       - `x[j] = clamp(x[j] + scaled_dot(W_o[l][j], h[l], ...), -127, 127)`
     - **ReLU FFN + residual**:
       - For `m = 0 .. D_ff-1`: `tmp[m] = max(0, scaled_dot(W_up[l][m], x, ...))`
       - For `j = 0 .. D-1`: `x[j] = clamp(x[j] + scaled_dot(W_dn[l][j], tmp, ...), -127, 127)`
   - **LM Head + Streaming Top-4**:
     - Init `top_tok = [0,0,0,0]`, `top_val = [-128,-128,-128,-128]`.
     - For `v = 0 .. V-1`: compute `logit = scaled_dot(W_lm[v], x, ...)`; insert strictly greater (`logit > top_val[k]`) into descending top-4 (lower `v` wins ties).
3. **Top-4 Temperature Sampling**:
   - `temp_mul == 0`: return `top_tok[0]` (do NOT advance LFSR).
   - `temp_mul in {1, 2, 4}`:
     - If `rng == 0`, set `rng = 0xACE1`.
     - `rng = (rng >> 1) ^ (0xB400 if (rng & 1) else 0)`.
     - For `k = 0..3`: `w[k] = EXP_LUT[min(255, (top_val[0] - top_val[k]) * temp_mul)]` (`0..63`).
     - `total = w[0] + w[1] + w[2] + w[3]` (`uint8`, `63..252`).
     - `thresh = ((rng & 0xFF) * total) >> 8` (`uint8`).
     - Return first `top_tok[k]` where `sum(w[0..k]) > thresh`.
4. **Generation Loop**:
   - Zero `h`, set `rng = seed if seed != 0 else 0xACE1`, set `tok = 0 (<BOS>)`, `rendered = 0`.
   - Repeat up to 60 steps: `tok = step(tok, temp_mul)`; if `tok == 1 (<EOS>)` break; emit non-null bytes of `vocab[tok]` until `rendered == 60`.
