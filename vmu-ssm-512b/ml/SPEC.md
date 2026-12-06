# VMU 512-Byte SSM Binary & Integer Math Specification (`VSSM` v2 — `r/VMU`)

Locked contract between `vmu-ssm-512b/ml/` and `vmu-ssm-512b/rom/` for running a 2024 **3-layer MinGRU + ReLU FFN** language model with **BitNet b1.58 (2-bit ternary)** weights natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670, 512B WRAM, <=64 KB single-bank `LDC` Flash), trained on real human-written Reddit titles (`r/ASKRED`, `r/AITA`, `r/ELI5`, `r/DADJOK`).

## 1. WRAM Budget (512 Bytes Strict)

- **Bank 1 (`0x00..0xFF`, 256B, dedicated to SSM)**:
  - `0x00..0x0F` (16B): Bank-1 indirect registers `R0..R3` + hot matvec inner-loop vars.
  - `0x10..0x4F` (64B): `h[0]` (`int8[64]`)
  - `0x50..0x8F` (64B): `h[1]` (`int8[64]`)
  - `0x90..0xCF` (64B): `x` (`int8[64]`)
  - `0xD0..0xFF` (48B): `tmp` (`int8[48]`, `D_ff=48`)
- **Bank 0 (`0x00..0xFF`, 256B)**:
  - `0x00..0xBF`: Indirect regs, UI/buttons/LCD/buzzer state, 16-bit LFSR RNG, Top-12 sampling buffer (24B), hardware stack.
  - `0xC0..0xFF` (64B): `h[2]` (`int8[64]`, Layer 2 hidden state -> **192 B total constant-size SSM state** across 3 layers!).

## 2. `ssm_weights.bin` Binary Layout (Little-Endian, Loaded at `$2000`)

Maximum size: `57,344` bytes (`$2000..$FFFF`, single-bank `LDC` addressable).

### 32-Byte Header (`0x00..0x1F`)

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0x00` | 4 | `magic` | ASCII `"VSSM"` |
| `0x04` | 1 | `ver` | `2` |
| `0x05` | 1 | `L` | Number of MinGRU+FFN layers (`1..3`, shipped `3`) |
| `0x06` | 1 | `D` | Hidden state / model dim (`% 4 == 0`, shipped `64`) |
| `0x07` | 1 | `D_ff` | FFN hidden dim (`% 4 == 0`, shipped `48`) |
| `0x08` | 1 | `V` | Vocabulary size (`<= 255`, shipped `255`) |
| `0x09` | 1 | `tok_bytes` | Bytes per vocab entry (`6`; `0` defaults to `4` for v1 compat) |
| `0x0A` | 2 | `off_vocab` | Offset from file start to vocab table (`V * tok_bytes` bytes) |
| `0x0C` | 2 | `off_luts` | Offset from file start to LUT block (`768` bytes) |
| `0x0E` | 2 | `off_emb` | Offset from file start to embedding table (`V * D` `int8`) |
| `0x10` | 2 | `off_layers` | Offset from file start to `L` layer blocks |
| `0x12` | 2 | `off_lm_head` | Offset from file start to LM head matrix block |
| `0x14` | 2 | `total_bytes` | Total byte length of `ssm_weights.bin` |
| `0x16` | 2 | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` field zeroed during calc) |
| `0x18` | 1 | `top_k` | Top-K sampling width (`12`; `0` defaults to `4` for v1 compat) |
| `0x19` | 7 | `reserved` | All zeros |

### Sections

1. **Vocab (`off_vocab`, `V * tok_bytes` = `255 * 6 = 1,530` bytes)**:
   - Fixed 6 bytes per token, null-padded ASCII (`0x00` terminates string; non-printing control tokens start with `0x00`).
   - `0 = <ANY>` (default `<BOS>`)
   - `1 = <EOS>` (stop generation)
   - `2 = '\n'`, `3 = ' '`
   - `4 = <ASKRED>` (`r/ASKRED`), `5 = <AITA>` (`r/AITA`), `6 = <ELI5>` (`r/ELI5`), `7 = <DADJOK>` (`r/DADJOK`)
   - `8..51` = 44 single ASCII chars (`A-Z`, `0-9`, `.,!?'":-`)
   - `52..254` = 203 learned BPE merges (`<= 6` ASCII bytes/token, never crossing `\n`).
2. **LUTs (`off_luts`, 768 bytes)**:
   - `SIGMOID_LUT[256]` (`uint8`): `round(255 / (1 + exp(-(u - 128) / 32)))` for `u in 0..255`.
   - `TANH_LUT[256]` (`int8`, two's complement): `round(127 * tanh((u - 128) / 32))` for `u in 0..255`.
   - `EXP_LUT[256]` (`uint8`, `0..21`): `round(21 * exp(-d / 16))` for `d in 0..255` (so `sum(w[0..11]) <= 252 <= 255` fits in `uint8`).
3. **Embeddings (`off_emb`, `V * D` bytes)**: Row-major `int8` (`-127..127`), Q0.7 activations.
4. **Ternary Matrix Block (`M x K`)**:
   - `W`: `M * (K / 4)` bytes, row-major, 4 trits/byte LSB-first (`00=0, 01=+1, 10=-1, 11=0`).
   - `b`: `M` bytes (`int8`, `-127..127`), `scale_u8` (`1..255`), `shift_u8` (`8..15`).
5. **Per-Layer Order (`L` times at `off_layers`)**: `W_z (D x D)`, `W_h (D x D)`, `W_o (D x D)`, `W_up (D_ff x D)`, `W_dn (D x D_ff)`.
6. **LM Head (`off_lm_head`)**: `W_lm (V x D)`.

## 3. Bit-Exact Integer Inference Semantics

1. **`scaled_dot(W_row, vec, scale_u8, shift_u8, bias_i8) -> int8`**:
   - `acc = sum_{k=0}^{K-1} w[k] * vec[k]` (signed 16-bit).
   - `mag = -acc if acc < 0 else acc`, `q = (mag * scale_u8) >> shift_u8`, `val = -q if acc < 0 else q`.
   - Return `clamp(val + bias_i8, -127, 127)`.
2. **Token Step (`tok -> next_tok`)**:
   - Load `x[0..D-1] = emb[tok][0..D-1]`.
   - For `l = 0 .. L-1`:
     - MinGRU in-place on `h[l]`: `z = SIGMOID_LUT[(pre_z & 0xFF) ^ 0x80]`, `ht = TANH_LUT[(pre_h & 0xFF) ^ 0x80]`, `h[l][i] = to_i8((((255 - z) * (h[l][i]^0x80) + z * (ht^0x80) + 128) >> 8) ^ 0x80)`.
     - Residual `W_o` in-place on `x`: `x[j] = clamp(x[j] + dot(W_o[l][j], h[l]), -127, 127)`.
     - ReLU FFN: `tmp[m] = max(0, dot(W_up[l][m], x))`, `x[j] = clamp(x[j] + dot(W_dn[l][j], tmp), -127, 127)`.
   - LM Head + Streaming Top-K (`top_k = 12`): strictly greater (`logit > top_val[k]`) shifts down (lower `v` wins ties).
3. **Top-K Temperature Sampling**:
   - `temp_mul == 0`: return `top_tok[0]` (do NOT advance LFSR).
   - `temp_mul in {1, 2, 4}`:
     - If `rng == 0`, set `rng = 0xACE1`.
     - `rng = ((rng >> 1) ^ (0xB400 if (rng & 1) else 0)) & 0xFFFF`.
     - For `k = 0..top_k-1`: `w[k] = EXP_LUT[min(255, (top_val[0] - top_val[k]) * temp_mul)]`.
     - `total = sum(w[0..top_k-1])` (`uint8`, `<= 252`), `thresh = ((rng & 0xFF) * total) >> 8`.
     - Return first `top_tok[k]` where cumulative `sum(w[0..k]) > thresh`.
4. **Generation Loop**:
   - Zero `h[0..L-1]`, set `rng = seed if seed != 0 else 0xACE1`, set `tok = start_tok` (`0=<ANY>, 4=<ASKRED>, 5=<AITA>, 6=<ELI5>, 7=<DADJOK>`), `rendered = 0`.
   - Repeat up to 48 steps: `tok = step(tok, temp_mul)`; if `tok == 1 (<EOS>)` break; emit non-null bytes of `vocab[tok]` until `rendered == 48` (Rows 1–4 of 12×5 VMU LCD below Row 0 subreddit header).
