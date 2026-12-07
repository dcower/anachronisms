# `SJIT` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Raw Machine-Code JIT Spec

Locked contract between `@jit-ml` (`snes-ai-jit/ml/`) and `@jit-rom` (`snes-ai-jit/rom/`) for the **1993 SNES + SuperFX (GSU-2) Zero-VM Self-Modifying Raw Machine-Code JIT** (`snes-ai-jit`).

Unlike a bytecode virtual machine, the on-cartridge 1.58-bit MinGRU LLM **emits actual raw 1993 SuperFX (GSU-2) machine-code bytes** directly into Cart SRAM (`$70:0100..`), appends the native hardware `COLOR`/`PLOT`/`LOOP`/`RPIX`/`STOP` epilogue, and jumps `PBR = $70`, `R15 = $0100` straight into its own AI-generated machine code inside **ONE single 512-byte GSU-2 I-cache block**. Zero interpreter, zero VM dispatch, zero bank crossings.

The **ENTIRE** binary (`jit_llm.bin` = `62,184 B < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)**.

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-jit/rom/src/gsu_jit.asm`) and the pure-integer Python reference (`snes-ai-jit/ml/ref_jit.py`) MUST implement every equation, opcode byte, rounding rule, wrap, clamp, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `to_i8(x)`: `x &= 0xFF; return x - 256 if x >= 128 else x` (low byte interpreted as signed 8-bit, matching GSU-2 `MULT` and `GETBS`).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for LLM activations/states).
- Signed right shifts `>>` are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- `HIB` (`0xC0`) is **unsigned high-byte extraction**: `R0 = (R0 & 0xFFFF) >> 8` (`0..255`, upper byte cleared to `0x00`).
- All multi-byte fields in `jit_llm.bin` are **little-endian**.

---

## 2. Mode 3 Viewport & Palettes

- **JIT Native Resolution**: `W = 80`, `H = 64` (`5,120` pixels, row-major `px = y * 80 + x`, `0 <= x < 80`, `0 <= y < 64`).
- **SNES Display**: Each pixel is stored to `VM_RAW_FB[px]` and flushed `2×2` per scanline via hardware `COLOR; PLOT; PLOT` into a `160×128` 256-color Mode 3 framebuffer (`SCBR=$01`, `$70:0400..$70:53FF`), with `BG2` HUD displaying live emitted hex bytes & GSU-2 assembly disassembly.
- **CGRAM Palette Reservation** (`PALETTES[vibe][0..255]`, `uint16` LE SNES `BGR555`):
  - `0 = 0x1041` (`#080A10` dark backdrop)
  - `1 = 0x7FFF` (`#F8F8F8` HUD white)
  - `2 = 0x273F` (`#F8C848` HUD gold)
  - `3 = 0x45EE` (`#707888` HUD muted gray)
  - `4..255`: **252 curated cyclic demoscene colors** per prompt (`0:PLASMA`, `1:VORTEX`, `2:TUNNEL`, `3:MOIRE`, `4:WARP`, `5:NEBULA`).
- **Color Output Mapping**: After the JIT body completes for a pixel, `R0` maps to Mode 3 palette index via `COLOR_MAP[R0 & 0xFF]` (strictly `4..255`):
  ```python
  COLOR_MAP[i] = 4 + ((i * 252) >> 8)   # for i in 0..255
  ```
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `5,120`-byte `uint8` array `[fb[y * 80 + x] for y in range(64) for x in range(80)]` of Mode 3 palette indices (`4..255`).

---

## 3. Native SuperFX GSU-2 Machine-Code JIT Contract (Zero VM)

### 3.1 Execution Architecture (`$70:0100..$70:02FF`, Single 512B I-Cache Block)

When the LLM finishes generating `prog[0 .. prog_len - 1]` (`10 <= prog_len <= 28`, ending in token `39 = HALT`), the on-chip emitter assembles a complete self-contained SuperFX machine-code frame kernel directly in Cart SRAM starting at `$70:0100` (16-byte aligned for `CACHE`):

1. **Fixed Frame Prologue**: `CACHE`, `RAMB=0`, `ROMB=$41`, `CMODE=$01`, initialize `R9=$0100` (`OFF_SIN`), `R10=$0200` (`OFF_COS`), `R3=t` (`int16`), `y=0`, `R11=0` (`px=0`), set row registers (`R1=0`, `R2=y`, `R4=-40`, `R5=y-32`, `R12=80`, `R13=.px_top`).
2. **Per-Pixel Entry (`.px_top`)**: Zero working registers `R0 = 0`, `R7 = 0`, `R8 = 0` (`SUB R0; MOVE R7, R0; MOVE R8, R0` = 5 bytes).
3. **AI-Emitted Raw GSU-2 Machine Code Body**: For each token `tok` in `prog` prior to `HALT` (`39`), copy `EMIT_TBL[tok].len` raw bytes (`EMIT_TBL[tok].bytes[0..len-1]`) verbatim into Cart SRAM!
   - Maximum body tokens = `27`; worst-case emitted body size = `27 × 6 = 162 B` (typical `45–85 B`).
4. **Fixed Per-Pixel Epilogue & Row 2×2 `PLOT` Flush**:
   - `LOB; IWT R6, #OFF_CMAP; TO R14; ADD R6; GETB` -> `R0 = COLOR_MAP[R0 & 0xFF]`.
   - Store `R0` to `VM_RAW_FB[R11]`; `INC R11; INC R1; INC R4; LOOP; NOP`.
   - Flush 80-pixel row `2×2` via hardware `COLOR; PLOT; PLOT; LOOP` for scanlines `2*y` and `2*y+1`.
   - Advance `y = 0..63`; finish with `RPIX; STOP; NOP`.
5. **Total SRAM Kernel Size**: `<= 320 B << 512 B` I-cache, **100% crash-proof & memory-safe by construction**.
6. **Direct Silicon Execution**: 65C816 launches the AI-written machine code with `PBR = $70`, `R15 = $0100`!

### 3.2 Register Contract Inside `.px_top`

| Register | Role | Access by AI Machine Code | Initial Value Per Pixel |
|---|---|---|---|
| `R0` | Primary accumulator & pixel color output | **Read / Write** | `0` |
| `R1` | `x` (`0..79`) | Read-only | `x` |
| `R2` | `y` (`0..63`) | Read-only | `y` |
| `R3` | `t` (`to_i16(t_raw)`) | Read-only | `t` |
| `R4` | `cx = x - 40` (`-40..+39`) | Read-only | `x - 40` |
| `R5` | `cy = y - 32` (`-32..+31`) | Read-only | `y - 32` |
| `R6` | Epilogue scratch | Untouched | — |
| `R7` | Temp A | **Read / Write** | `0` |
| `R8` | Temp B | **Read / Write** | `0` |
| `R9` | `OFF_SIN` (`$0100` in Bank `$41`) | Read-only | `$0100` |
| `R10` | `OFF_COS` (`$0200` in Bank `$41`) | Read-only | `$0200` |
| `R11` | `px = y * 80 + x` (`0..5119`) | Read-only | `px` |
| `R12` | Hardware `LOOP` counter (`80..1`) | Untouched | `80 - x` |
| `R13` | Hardware `LOOP` target (`.px_top`) | Untouched | `.px_top` |
| `R14` | ROM LUT fetch pointer (`ROMB=$41`) | Transient (LUT macros) | — |
| `R15` | Program Counter (in `$70:0100..$70:02FF`) | Hardware | — |

### 3.3 40-Token Raw SuperFX GSU-2 Machine Code Vocabulary (`M_out = 40`)

Every emitted byte sequence is verified verbatim against `asar 1.91` (`arch superfx`), contains **zero branches**, **zero SRAM writes**, and **always terminates with `ALT1=ALT2=B=0, Sreg=Dreg=R0`**:

| ID | Mnemonic | Raw GSU-2 Assembly | Raw Hex Bytes | Len | Exact 16-bit Semantics |
|---:|---|---|---|---:|---|
| `0` | `LD_X` | `MOVE R0, R1` | `21 10` | 2 | `R0 = R1` (`x`) |
| `1` | `LD_Y` | `MOVE R0, R2` | `22 10` | 2 | `R0 = R2` (`y`) |
| `2` | `LD_T` | `MOVE R0, R3` | `23 10` | 2 | `R0 = R3` (`t`) |
| `3` | `LD_CX` | `MOVE R0, R4` | `24 10` | 2 | `R0 = R4` (`x - 40`) |
| `4` | `LD_CY` | `MOVE R0, R5` | `25 10` | 2 | `R0 = R5` (`y - 32`) |
| `5` | `LD_RAD` | `IWT R0,#$0700; TO R14; ADD R11; GETB` | `F0 00 07 1E 5B EF` | 6 | `R0 = RAD_LUT[px]` (`0..255`) |
| `6` | `LD_ANG` | `IWT R0,#$1B00; TO R14; ADD R11; GETB` | `F0 00 1B 1E 5B EF` | 6 | `R0 = ANG_LUT[px]` (`0..255`) |
| `7` | `LD_RINV` | `IWT R0,#$2F00; TO R14; ADD R11; GETB` | `F0 00 2F 1E 5B EF` | 6 | `R0 = RINV_LUT[px]` (`0..255`) |
| `8` | `ST_A` | `MOVE R7, R0` | `20 17` | 2 | `R7 = R0` |
| `9` | `ST_B` | `MOVE R8, R0` | `20 18` | 2 | `R8 = R0` |
| `10` | `LD_A` | `MOVE R0, R7` | `27 10` | 2 | `R0 = R7` |
| `11` | `LD_B` | `MOVE R0, R8` | `28 10` | 2 | `R0 = R8` |
| `12` | `ADD_X` | `ADD R1` | `51` | 1 | `R0 = to_i16(R0 + R1)` |
| `13` | `ADD_Y` | `ADD R2` | `52` | 1 | `R0 = to_i16(R0 + R2)` |
| `14` | `ADD_T` | `ADD R3` | `53` | 1 | `R0 = to_i16(R0 + R3)` |
| `15` | `ADD_CX` | `ADD R4` | `54` | 1 | `R0 = to_i16(R0 + R4)` |
| `16` | `ADD_CY` | `ADD R5` | `55` | 1 | `R0 = to_i16(R0 + R5)` |
| `17` | `ADD_A` | `ADD R7` | `57` | 1 | `R0 = to_i16(R0 + R7)` |
| `18` | `ADD_B` | `ADD R8` | `58` | 1 | `R0 = to_i16(R0 + R8)` |
| `19` | `SUB_X` | `SUB R1` | `61` | 1 | `R0 = to_i16(R0 - R1)` |
| `20` | `SUB_Y` | `SUB R2` | `62` | 1 | `R0 = to_i16(R0 - R2)` |
| `21` | `SUB_T` | `SUB R3` | `63` | 1 | `R0 = to_i16(R0 - R3)` |
| `22` | `SUB_A` | `SUB R7` | `67` | 1 | `R0 = to_i16(R0 - R7)` |
| `23` | `SUB_B` | `SUB R8` | `68` | 1 | `R0 = to_i16(R0 - R8)` |
| `24` | `XOR_A` | `XOR R7` | `3D C7` | 2 | `R0 = to_i16(R0 ^ R7)` |
| `25` | `XOR_B` | `XOR R8` | `3D C8` | 2 | `R0 = to_i16(R0 ^ R8)` |
| `26` | `XOR_X` | `XOR R1` | `3D C1` | 2 | `R0 = to_i16(R0 ^ R1)` |
| `27` | `XOR_Y` | `XOR R2` | `3D C2` | 2 | `R0 = to_i16(R0 ^ R2)` |
| `28` | `AND_A` | `AND R7` | `77` | 1 | `R0 = to_i16(R0 & R7)` |
| `29` | `SHL1` | `ADD R0` | `50` | 1 | `R0 = to_i16(R0 << 1)` |
| `30` | `ASR` | `ASR` | `96` | 1 | `R0 = R0 >> 1` (signed) |
| `31` | `HIB` | `HIB` | `C0` | 1 | `R0 = (R0 & 0xFFFF) >> 8` (`0..255`) |
| `32` | `MUL_3` | `MULT #3` | `3E 83` | 2 | `R0 = to_i16(to_i8(R0) * 3)` |
| `33` | `MUL_A` | `MULT R7` | `87` | 1 | `R0 = to_i16(to_i8(R0) * to_i8(R7))` |
| `34` | `MUL_B` | `MULT R8` | `88` | 1 | `R0 = to_i16(to_i8(R0) * to_i8(R8))` |
| `35` | `SIN` | `LOB; TO R14; ADD R9; GETBS` | `9E 1E 59 3F EF` | 5 | `R0 = SIN_LUT[R0 & 0xFF]` (`-127..+127`) |
| `36` | `COS` | `LOB; TO R14; ADD R10; GETBS` | `9E 1E 5A 3F EF` | 5 | `R0 = COS_LUT[R0 & 0xFF]` (`-127..+127`) |
| `37` | `MIX_A` | `ADD R7; ASR` | `57 96` | 2 | `R0 = to_i16(R0 + R7) >> 1` |
| `38` | `MIX_B` | `ADD R8; ASR` | `58 96` | 2 | `R0 = to_i16(R0 + R8) >> 1` |
| `39` | `HALT` | *(ends JIT body -> epilogue)* | *(0 B)* | 0 | Terminate body emission & append epilogue |

### Prompt Tokens (LLM Input Only, `40..45`)

| Token | Name | Palette Theme (`4..255`) |
|---:|---|---|
| `40` | `<PLASMA>` | Classic Amiga/Future Crew Neon Rainbow Fire |
| `41` | `<VORTEX>` | Psychedelic Ultraviolet / Electric Vortex |
| `42` | `<TUNNEL>` | Cyberpunk Acid Void (high-contrast 3D depth) |
| `43` | `<MOIRE>` | Laser Interference Cyan / Magenta / Gold |
| `44` | `<WARP>` | Bioluminescent Liquid Chrome & Aurora |
| `45` | `<NEBULA>` | Deep-Space Solar Flare & Cosmic Violet |

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIN_LUT[256]` (`int8`, `0x0100`)**:
   ```python
   SIN_LUT[i] = round(127.0 * math.sin(2.0 * math.pi * i / 256.0))
   ```
2. **`COS_LUT[256]` (`int8`, `0x0200`)**:
   ```python
   COS_LUT[i] = SIN_LUT[(i + 64) & 0xFF]
   ```
3. **`COLOR_MAP[256]` (`uint8`, `0x0300`)**:
   ```python
   COLOR_MAP[i] = 4 + ((i * 252) >> 8)
   ```
4. **`SIGMOID_LUT[256]` (`uint8`, `0x0400`)**:
   ```python
   SIGMOID_LUT[u] = round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))
   ```
5. **`TANH_LUT[256]` (`int8`, `0x0500`)**:
   ```python
   TANH_LUT[u] = round(127.0 * math.tanh((u - 128) / 32.0))
   ```
6. **`EXP_LUT[256]` (`uint8`, `0..31`, `0x0600`)**:
   - Stored verbatim in `jit_llm.bin` (default `T = 0.85`: `round(31.0 * math.exp(-d / 13.6))`, with `EXP_LUT[0] = 31`).
7. **Spatial LUTs (`80 × 64 = 5,120 B` each, `uint8`, row-major `y * 80 + x`)**:
   - Center `(cx_f, cy_f) = (39.5, 31.5)`, `dx = x - 39.5`, `dy = y - 31.5`, `r = math.hypot(dx, dy)`:
   - `RAD_LUT[px]  = min(255, round(r * 5.0))` (`0x0700`)
   - `ANG_LUT[px]  = round((math.atan2(dy, dx) + math.pi) / (2.0 * math.pi) * 256.0) & 0xFF` (`0x1B00`)
   - `RINV_LUT[px] = min(255, round(1536.0 / (r + 5.0)))` (`0x2F00`)
8. **`EMIT_TBL[40][8]` (`320 B`, `0x4300`)**:
   - Entry `tok` (`0..39`) at `0x4300 + tok * 8`:
     - byte `0`: `len` (`0..6`)
     - bytes `1..6`: raw GSU-2 machine-code bytes (zero-padded)
     - byte `7`: `0` (reserved)

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM

- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 46`, `M_out = 40`, `top_k = 8`, `min_len = 10`, `max_len = 28`.
- Identical bit-exact pure-integer 1.58-bit MinGRU + ReLU FFN kernel to `DSFX` v1:
  - 4 trits/byte LSB-first (`00=0, 01=+1, 10=-1, 11=0`), `scaled_dot`: `clamp_i8(((acc * mult_q15) >> 15) + bias_i8[m])`.
  - MinGRU gate update:
    ```python
    z_u8  = SIGMOID_LUT[z_pre + 128]
    ht_i8 = TANH_LUT[h_pre + 128]
    num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
    h[l][i] = clamp_i8((num >> 8) - 128)
    ```
  - `W_o` residual in-place on `x`, ReLU `W_up` -> `tmp`, `W_dn` residual in-place on `x`, `LM_HEAD` (`40 × 96` -> `logits[40]`).
- **Deterministic Generation (`generate(vibe_id, seed_u16) -> prog`)**:
  1. Zero `h[3][96]`.
  2. `rng = (seed_u16 ^ (((vibe_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
  3. `tok = 40 + vibe_id` (`vibe_id in 0..5`).
  4. For `step = 0 .. 27`:
     - If `step == 27`: append `39` (`HALT`) and break immediately (do NOT run forward step or advance `rng`).
     - Run `logits = step_token(tok, h)` (`int8[40]`).
     - If `step < 10`: `logits[39] = -128` (`HALT` suppressed before `min_len = 10`).
     - Top-8 selection (`v = 0..39` ascending, strict `>` so lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR (`poly 0xB400`) once; `thresh = ((rng & 0xFF) * sum_w) >> 8`.
     - Pick first `i in 0..7` where `(acc += w[i]) > thresh`; append `next_tok` to `prog`.
     - If `next_tok == 39` (`HALT`): break! Else `tok = next_tok`.

---

## 6. `jit_llm.bin` Binary Layout (`62,184 B` = `0xF2E8`, Single GSU-2 Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"SJIT"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `46` |
| `0x09` | 1 | `uint8` | `m_out` | `40` |
| `0x0A` | 1 | `uint8` | `n_vibes` | `6` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `10` |
| `0x0D` | 1 | `uint8` | `max_len` | `28` |
| `0x0E` | 1 | `uint8` | `vm_width` | `80` |
| `0x0F` | 1 | `uint8` | `vm_height` | `64` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_emit_tbl` | `0x4300` (`17,152`) |
| `0x14` | 2 | `uint16` | `off_palettes` | `0x4500` (`17,664`) |
| `0x16` | 2 | `uint16` | `off_emb` | `0x5100` (`20,736`) |
| `0x18` | 2 | `uint16` | `off_layers` | `0x6240` (`25,152`) |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0xEEFE` (`61,182`) |
| `0x1C` | 2 | `uint16` | `total_bytes` | `0xF2E8` (`62,184`) |
| `0x1E` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x20` | 32 | `uint8[32]` | `reserved` | All zeros |

### 6.2 Sections (`0x0040..0xF2E7`, All LUTs Page-Aligned!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIN_LUT[256]` (`int8`) |
| `0x0200` | `256 B` | `COS_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `COLOR_MAP[256]` (`uint8`) |
| `0x0400` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0500` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0600` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0700` | `5,120 B` | `RAD_LUT[64 * 80]` (`uint8`) |
| `0x1B00` | `5,120 B` | `ANG_LUT[64 * 80]` (`uint8`) |
| `0x2F00` | `5,120 B` | `RINV_LUT[64 * 80]` (`uint8`) |
| `0x4300` | `320 B` | `EMIT_TBL[40][8]` (raw GSU-2 machine-code byte table) |
| `0x4440` | `192 B` | Zero padding |
| `0x4500` | `3,072 B` | `PALETTES[6][256]` (`uint16` LE SNES `BGR555`) |
| `0x5100` | `4,416 B` | `EMB[46][96]` (`int8`) |
| `0x6240` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xEEFE` | `1,002 B` | `LM_HEAD` (`40 × 96` ternary block) |
| **`0xF2E8`** | **`62,184 B`** | **End of file (`3,352 B` spare in Bank `$41`)** |
