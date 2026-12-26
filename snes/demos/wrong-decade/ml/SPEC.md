# `WRONG DECADE` — Chiptune MinGRU Binary ABI & Pattern Unit Contract (`ml/SPEC.md`)

Owner: `@chip-ml`  
Status: **LOCKED v1.1** (v3 music hillclimb + 100% GSU-composed 4-bar `OUTRO` & `CHORDS_OUTRO` — aligned byte-for-byte with `spc/SPC_ABI.md` and `@snes-engine` SRAM `$F600–$FFFF` / Bank `$04` `$42:0000`)

---

## 1. Architecture & Real-Time SuperFX Compute Budget

- **Model (`CHIP` v1)**: 2-layer persistent-state **1.58-bit Ternary MinGRU + ReLU FFN** (`L=2, D=64, D_ff=32, V=112, M_out=96, TOP_K=8, N_TEMPS=4`), **NO BRR forge** (static chip soundfont in ARAM).
- **Why `D_ff = 32` with direct MinGRU residual (`x += h[l]`, no `W_o`)?**
  - Matches Feng et al. (2024) MinGRU directly while cutting per-layer MACs from `20,480` (v2's 5 `64×64` matrices → `2.09 f/tok`) down to **`12,288` MACs/layer** (4 matrices: `W_z[64×64]`, `W_h[64×64]`, `W_up[32×64]`, `W_dn[64×32]`).
  - **2-layer forward pass**: `2 × 12,288 = 24,576` ternary MACs.
  - **Slot-sliced `LM_HEAD`**: average `16 × 64 = 1,024` MACs (max `24 × 64 = 1,536` MACs).
  - **Total per token**: `24,576` MACs (prefix) / `~25,600` MACs (emitted token).
  - **Projected `bsnes` GSU-2 speed** (using `snes/music-gen/v2`'s measured `20,014` effective MACs/frame on `bsnes`):
    - Prefix step (`M_CMD=1`): **`1.23 frames/token`**
    - Sample step (`M_CMD=2`): **`1.28–1.31 frames/token`** (+ ~`0.04` f 65C816 Writing Bars + blip handshake → **`~1.35 frames/token`**, beating the **`≤ 1.60 f/tok`** gate with >15% headroom!).
- **ROM Size (Bank `$04`, GSU linear `ROMBR = $42` @ `$42:0000`)**:
  - `ml/out/chiptune_weights.bin`: **`17,202 B` (`0x4332`, `16.8 KB`)**
  - `ml/out/vocab_tables.bin`: **`1,024 B` (`0x0400`, `1.0 KB`)** (place at `$42:4400` or in Bank `$04` right after weights)
  - `ml/out/seed_table.bin`: **`32 B`** (`16 × uint16 LE`, curated seeds; Seed 0 = X-capture default)
  - Combined Bank `$04` footprint: **`18,258 B` (`17.8 KB` ≤ 32 KB single LoROM bank!)**

---

## 2. Exact Integer Arithmetic & Bit-Exact Forward Pass

All implementations (SuperFX GSU-2 assembly and `ml/ref_chiptune.py`) MUST match bit-for-bit:

- `clamp_i8(x) = max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/hidden states).
- Arithmetic right shift `>>` on signed 16-bit ints (GSU-2 `FMULT; ROL`).
- **CRC-16/CCITT**: poly `0x1021`, init `0x0000`, computed over the full file with header `crc16` (`0x1C..0x1D`) zeroed.

### 2.1 Uniform Ternary Block (`M × K`, `K ∈ {64, 32}`)
- Byte size: `M * (K // 4) + M + 2`:
  - Weights: `M` rows × `(K // 4)` bytes, 4 trits/byte LSB-first (`00 → 0`, `01 → +1`, `10 → -1`, `11 → 0`).
  - Biases: `M` bytes (`int8` in `[-127, 127]`).
  - Scale: `2` bytes (`uint16 LE` `mult_q15` in `[1, 32767]`).
- Exact row dot product (`scaled_dot_row`):
  ```python
  acc = sum(w[m, k] * vec[k] for k in range(K))   # exact int16 sum
  val = (acc * mult_q15) >> 15                    # GSU-2: from r4 : fmult ; rol
  out = clamp_i8(val + bias_i8[m])
  ```

### 2.2 Per-Token Forward Pass (`forward_layers(tok, h) -> x[64]`)
1. Copy `x[0..63] = EMB[tok][0..63]` (`int8`).
2. For `l = 0, 1`:
   - `z_pre[0..63] = W_z[l](x)` (`64 × 64`, `K=64`, mode `plain`)
   - `h_pre[0..63] = W_h[l](x)` (`64 × 64`, `K=64`, mode `plain`)
   - In-place MinGRU update on `h[l][0..63]`:
     ```python
     z_u8  = SIGMOID_LUT[z_pre[i] + 128]         # uint8 [0..255]
     ht_i8 = TANH_LUT[h_pre[i] + 128]            # int8  [-127..127]
     num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
     h[l][i] = clamp_i8((num >> 8) - 128)
     ```
   - **Direct MinGRU residual (NO `W_o` MatVec!)**:
     ```python
     x[i] = clamp_i8(x[i] + h[l][i])             # for i in 0..63
     ```
   - **ReLU FFN (`64 → 32 → 64`)**:
     - `tmp[0..31] = ReLU(W_up[l](x))` (`32 × 64`, `K=64`, mode `relu`)
     - `x[0..63] = clamp_i8(x[0..63] + W_dn[l](tmp))` (`64 × 32`, `K=32`, mode `res_add`)
3. Return `x[0..63]`.

### 2.3 Slot-Sliced `LM_HEAD` & Top-8 Galois-LFSR Sampler
Given `[lo, hi]` (`0 <= lo <= hi < 96`) and `temp_idx` (`0..3`, default `1` = `T=0.72`):
1. Compute `logits[v] = scaled_dot_row(LM_HEAD[v], x)` **strictly for `v in lo..hi`**.
2. Find top `k_lim = min(8, hi - lo + 1)` tokens over `v = lo..hi` ascending (strict `>`, lower token ID wins ties).
3. `w[i] = EXP_LUTS[temp_idx][min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
4. Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
5. `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
6. Write `M_OUT_TOK = chosen`, update `M_TOK = chosen`.

### 2.4 Lookup Table Formulas
- `SIGMOID_LUT[u]` (`uint8`, `u=0..255`): `round(255.0 / (1.0 + exp(-(u - 128) / 32.0)))`
- `TANH_LUT[u]` (`int8`, `u=0..255`): `round(127.0 * tanh((u - 128) / 32.0))`
- `EXP_LUTS[t][d]` (`uint8`, `d=0..255`, `T = [0.50, 0.72, 0.90, 1.15]`): `round(31.0 * exp(-d / (16.0 * T)))`, `EXP_LUTS[t][0] = 31`.

### 2.5 Session Initialization (`INIT_SESSION`)
- Zero `h[0][0..63]` and `h[1][0..63]` (`128 B` at SRAM `$F600–$F67F`).
- `rng = (seed_u16 ^ 0x9E37) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
- Zero `M_STEP_CNT = 0`.

---

## 3. One-Token-Per-Launch GSU Protocol & SRAM Layout (`$F600–$FFFF`)

Every GSU launch executes **exactly ONE token** and executes `STOP`, letting the 65C816 immediately read `h[1][0..63]` (`$F640–$F67F`) to update the 192-line **Writing Bars** HDMA table (Trick A) and send `CMD_BLIP` (`$02`) to SPC700!

### 3.1 Exclusive Cart SRAM Map (`$70:F600–$70:FFFF`, 2,560 B)

| SRAM Range | Size | Symbol | Contents |
| --- | ---: | --- | --- |
| `$F600–$F63F` | 64 B | `LLM_H0` | Persistent Layer-0 hidden state `h[0][0..63]` (`int8`) |
| `$F640–$F67F` | 64 B | `LLM_H1` | Persistent Layer-1 hidden state `h[1][0..63]` (`int8`) — **read by 65C816 for Writing Bars!** |
| `$F680–$F69F` | 32 B | `M_*` | **CPU ↔ GSU Mailbox** (see §3.2) |
| `$F6A0–$F6FF` | 96 B | `V_*` | GSU internal scratch (`V_RET`, `V_LAYER`, `V_WPTR`, `V_K_BYTES`, etc.) |
| `$F700–$F73F` | 64 B | `LLM_X` | Current activation `x[64]` (`int8`) |
| `$F740–$F77F` | 64 B | `LLM_TMP` | `z_pre[64]` / FFN `tmp[32]` (`int8`) |
| `$F780–$F7BF` | 64 B | `LLM_ZTMP` | `h_pre[64]` (`int8`) |
| `$F7C0–$F81F` | 96 B | `LLM_LOGITS` | `logits[96]` (`int8`, only `[M_LO..M_HI]` written) |
| `$F820–$F85F` | 64 B | `TOP_*` | `TOP_IDX[8]` (16 B), `TOP_VAL[8]` (16 B), `TOP_W[8]` (16 B), 16 B spare |
| `$F860–$F9FF` | 416 B | — | Free GSU scratch headroom |
| `$FA00–$FBFF` | 512 B | `TOK_RING` | 65C816 generated token history ring (all ≤170 tokens of session) |
| `$FC00–$FFFF` | 1,024 B | `UNIT_STAGE` | 65C816 decoded pattern staging buffer (ready for `CMD_UPLOAD_UNIT` triplets) |

### 3.2 CPU ↔ GSU Mailbox (`$F680–$F69F`, all `uint16 LE`)

| Addr | Name | Direction | Description |
| --- | --- | --- | --- |
| `$F680` | `M_CMD` | CPU → GSU | `0 = INIT_SESSION`, `1 = STEP_PREFIX` (layers only, no `LM_HEAD`/LFSR), `2 = STEP_SAMPLE` (layers + sliced `LM_HEAD` + Top-8 sample) |
| `$F682` | `M_SEED` | CPU → GSU | 16-bit seed (used by `M_CMD = 0`) |
| `$F684` | `M_RNG` | GSU state | Persistent 16-bit Galois LFSR state |
| `$F686` | `M_TOK` | CPU ↔ GSU | Input token (`0..111`) for `M_CMD = 1` or `2`. On `M_CMD = 2`, GSU overwrites `M_TOK = M_OUT_TOK` on completion! |
| `$F688` | `M_LO` | CPU → GSU | Inclusive lower token bound (`0..95`) for `M_CMD = 2` |
| `$F68A` | `M_HI` | CPU → GSU | Inclusive upper token bound (`M_LO..95`) for `M_CMD = 2` |
| `$F68C` | `M_TEMP` | CPU → GSU | Temperature LUT index (`0..3`, default `1` = `T=0.72`) |
| `$F68E` | `M_OUT_TOK` | GSU → CPU | Sampled output token (`M_LO..M_HI`) written by `M_CMD = 2` |
| `$F690` | `M_DONE` | GSU → CPU | Cleared to `0` at GSU entry, set to `1` immediately before `STOP` |
| `$F692` | `M_STEP_CNT` | GSU → CPU | Total `forward_layers` steps executed in session |

---

## 4. Compact Token Vocabulary (`M_out = 96`, `V = 112`)

Every song is composed in **A natural/harmonic minor** (transposed **+2 semitones → B minor** by SPC700 from Bar 24 onward).

### 4.1 Output Tokens (`0..95`)

| Range | Count | Class | Exact Meaning |
| --- | ---: | --- | --- |
| **`0..11`** | 12 | `CHORD` | Keygen A-minor chords + `0xy` arp byte (see §4.2: `0x37` min, `0x47` maj, `0x57` sus4, `0x0C` oct!) |
| **`12..14`** | 3 | `ARP_STYLE` | Direct `ARP_CFG` style (`12→0`: 16th gate, `13→1`: 8th gate, `14→2`: sustained) |
| **`15`** | 1 | `RESERVED` | Never sampled (excluded from all `[lo, hi]` ranges) |
| **`16..31`** | 16 | `BASS_WORD` | 16 corpus-derived 4-row (1-beat) chord-relative 16th bass patterns (table in `vocab_tables.bin`) |
| **`32..47`** | 16 | `DRUM_GROOVE` | 16 corpus-derived 4-row (1-beat) groove drum bitmasks (native `SPC_ABI.md §5.1` bytes) |
| **`48..55`** | 8 | `DRUM_FILL` | 8 corpus-derived 4-row (1-beat) snare/tom/crash fill bitmasks (native `SPC_ABI.md §5.1` bytes) |
| **`56..79`** | 24 | `MEL_PITCH` | `56 = REST ($01)`, `57..79 = 23 MIDI pitches` spanning `C4 (60)..E6 (88)` (see §4.3) |
| **`80..95`** | 16 | `MEL_DUR_FX` | 16 `(dur_rows, spc_fx_byte)` pairs (`dur ∈ {1,2,3,4,6,8}`, straight/stacc/vib/slide/retrig, see §4.4) |

### 4.2 Chord Table (`CHORD_TABLE[12]`, tokens `0..11`)

| Tok | Name | `arp_root_midi` | `arp_xy` | `bass_root_midi` | Notes (base A minor) |
| ---: | --- | ---: | ---: | ---: | --- |
| `0` | `Am` | `57` (`A3`) | `$37` | `45` (`A2`) | A, C, E (`i`) |
| `1` | `F` | `53` (`F3`) | `$47` | `41` (`F2`) | F, A, C (`VI`) |
| `2` | `C` | `60` (`C4`) | `$47` | `36` (`C2`) | C, E, G (`III`) |
| `3` | `G` | `55` (`G3`) | `$47` | `43` (`G2`) | G, B, D (`VII`) |
| `4` | `Dm` | `50` (`D3`) | `$37` | `38` (`D2`) | D, F, A (`iv`) |
| `5` | `Em` | `52` (`E3`) | `$37` | `40` (`E2`) | E, G, B (`v`) |
| `6` | `E` | `52` (`E3`) | `$47` | `40` (`E2`) | E, G#, B (`V` harmonic minor!) |
| `7` | `Esus4` | `52` (`E3`) | `$57` | `40` (`E2`) | E, A, B (`Vsus4`) |
| `8` | `Am_oct` | `57` (`A3`) | `$0C` | `45` (`A2`) | A3–A4 60 Hz octave chirp! |
| `9` | `G_oct` | `55` (`G3`) | `$0C` | `43` (`G2`) | G3–G4 60 Hz octave chirp! |
| `10` | `Asus4` | `57` (`A3`) | `$57` | `45` (`A2`) | A, D, E (`isus4`) |
| `11` | `C_oct` | `60` (`C4`) | `$0C` | `36` (`C2`) | C4–C5 60 Hz octave chirp! |

### 4.3 Melody Pitch Table (`PITCH_TABLE[24]`, tokens `56..79`)
- `56` → `$01` (`REST / KOFF` in `SPC_ABI.md §5.2`)
- `57..79` → MIDI `[60, 62, 64, 65, 66, 67, 68, 69, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 83, 84, 86, 88]`
  (`C4, D4, E4, F4, F#4, G4, G#4, A4, B4, C5, C#5, D5, D#5, E5, F5, F#5, G5, G#5, A5, B5, C6, D6, E6`).
- Max pitch `E6 (88)`: even with `+2` key change (`F#6 = 90`) and `+12` V1 octave double (`F#7 = 102`), 32-sample pulse S-DSP `VxPITCH = 12,124 <= 16,383` (100% hardware-safe!).

### 4.4 Melody Duration + FX Table (`DUR_FX_TABLE[16]`, tokens `80..95`)

Direct `SPC_ABI.md §5.2` `(dur_rows, fx_byte)` pairs:

| Tok | `dur_rows` | `spc_fx` | Musical Articulation |
| ---: | ---: | ---: | --- |
| `80` | `1` | `$00` | 16th note, straight |
| `81` | `2` | `$00` | 8th note, straight |
| `82` | `3` | `$00` | Dotted-8th, straight (keygen syncopation) |
| `83` | `4` | `$00` | Quarter note, straight |
| `84` | `6` | `$00` | Dotted-quarter, straight (driver delayed vibrato) |
| `85` | `8` | `$00` | Half note, straight (driver delayed vibrato) |
| `86` | `2` | `$E5` | Staccato 8th (`EC5` crisp 5-tick cut) |
| `87` | `1` | `$E3` | Crisp 32nd chip chirp (`EC3` 3-tick cut) |
| `88` | `3` | `$44` | Dotted-8th + immediate vibrato (`4xy` depth 4) |
| `89` | `4` | `$45` | Quarter + vibrato (`4xy` depth 5) |
| `90` | `6` | `$46` | Dotted-quarter + rich vibrato (`4xy` depth 6) |
| `91` | `8` | `$46` | Half note + rich vibrato (`4xy` depth 6) |
| `92` | `2` | `$36` | Fast 8th tone portamento (`3xx` speed 6) |
| `93` | `4` | `$34` | Smooth quarter tone portamento (`3xx` speed 4) |
| `94` | `6` | `$33` | Soaring dotted-quarter portamento (`3xx` speed 3) |
| `95` | `2` | `$93` | 8th with `E93` 32nd-note retrigger sparkle |

- **REST rule**: When sampled `pitch_tok == 56` (`REST`), restrict `DUR_FX` sampling to `[80, 85]` and emit `fx = $00`.
- **Bar boundary & event-cap rule (100% deterministic!)**:
  For each melody bar (`row = 0`, `ev = 0`), repeat while `row < 16`:
  1. Sample `pitch_tok ∈ [56, 79]` (note: on `ev == 0` of Bar 0 of a unit, or if `ev == max_events - 1` and `row == 0`, still `[56, 79]`).
  2. Sample `dur_tok ∈ ([80, 85] if pitch_tok == 56 else [80, 95])`.
  3. Let `(d, fx) = DUR_FX_TABLE[dur_tok - 80]`.
     - If `ev == max_events - 1`: `eff_dur = 16 - row` (final allowed event finishes the bar cleanly!).
     - Else: `eff_dur = min(d, 16 - row)`.
  4. Write row `row`: `(PITCH_TABLE[pitch_tok - 56], $00 if pitch_tok == 56 else fx)`.
  5. Write rows `row+1 .. row+eff_dur-1`: `($00, $00)` (`HOLD` / sustain).
  6. `row += eff_dur; ev += 1`.

### 4.5 Conditioning Prefix Tokens (Input-Only, `96..111`)

| Tok | Name | Tok | Name |
| ---: | --- | ---: | --- |
| `96` | `<ROLE_CHORDS_A>` | `104` | `<ROLE_LEAD_A>` |
| `97` | `<ROLE_CHORDS_B>` | `105` | `<ROLE_LEAD_B>` |
| `98` | `<ROLE_ARP>` | `106` | `<ROLE_LEAD_AP>` |
| `99` | `<ROLE_BASS_A>` | `107` | `<ROLE_COUNTER>` |
| `100` | `<ROLE_BASS_B>` | `108` | `<ROLE_OUTRO>` |
| `101` | `<ROLE_DRUMS_A>` | `109` | `<BOS>` (session start) |
| `102` | `<ROLE_DRUMS_B>` | `110` | `<RESERVED_110>` |
| `103` | `<ROLE_DRUM_FILL>` | `111` | `<RESERVED_111>` |

---

## 5. Exact 4-Window Composition Schedule & SPC700 ARAM Uploads

All 4 windows form **one continuous autoregressive MinGRU stream** (zero hidden-state resets between windows!). Whenever the next token in the stream is a fixed conditioning token (`<ROLE_*>` or a bar's chord token `CH[b]`), the 65C816 commits the previous token via `M_CMD=1 (STEP_PREFIX)` and loads the conditioning token into `M_TOK`. Whenever the next token is sampled, the 65C816 runs `M_CMD=2 (STEP_SAMPLE)`.

| Window | Avail Frames | Units Composed (in order) | Spec (`[lo..hi]`, count / cap) | Emitted Toks (Typ / Cap) | Total Steps (Typ / Cap) | Est. Frames @ 1.35 (Typ / Cap) | SPC700 ARAM Upload (`CMD $05`) |
| --- | ---: | --- | --- | ---: | ---: | ---: | --- |
| **W1: Bar 1 DECRUNCH** | **96** | `CHORDS_A`<br>`CHORDS_B`<br>`ARP_CFG`<br>`BASS_A`<br>`DRUMS_A`<br>`DRUMS_FILL`<br>`LEAD_A` b0–1 | `4 × [0..11]`<br>`4 × [0..11]`<br>`2 × [12..14]`<br>`4 × [16..31]`<br>`4 × [32..47]`<br>`4 × [32..55]`<br>`2 bars × cap 7 ev` (`CH_A[0..1]` ctx) | `44 / 50` | `53 / 60` | `72.3 / 81.9 f` | `$1000` (6 tr)<br>`$1012` (6 tr)<br>`$1024` (1 tr)<br>`$1040` (22 tr)<br>`$10C8` (22 tr)<br>`$1150` (6 tr)<br>*(stage b0–1 in SRAM)* |
| **W2: Bar 2 FISSION** | **~55** | `LEAD_A` b2–3 | `2 bars × cap 7 ev` (`CH_A[2..3]` ctx) | `22 / 28` | `25 / 31` | `34.1 / 42.3 f` | `$1180` (43 tr, full 4-bar `LEAD_A`, ready 4 bars before b7!) |
| **W3: Bar 11 FREEZE #1** | **96** | `BASS_B`<br>`DRUMS_B`<br>`LEAD_B` b0–3 | `4 × [16..31]` (done ~f7!)<br>`4 × [32..47]` (done ~f14!)<br>`4 bars × cap 6 ev` (`CH_B[0..3]` ctx) | `46 / 56` | `54 / 64` | `73.7 / 87.4 f` | `$1084` (22 tr)<br>`$110C` (22 tr)<br>`$1204` (43 tr) |
| **W4: Bar 23 FREEZE #2** | **96** | `LEAD_AP` b3<br>`COUNTER` b0–1<br>`OUTRO` b0–3 | `1 bar × cap 5 ev` (`CH_A[3]` ctx)<br>`2 bars × cap 3,3 ev` (`CH_A[2..3]` ctx)<br>`4 bars × cap 4,4,4,5 ev` (`CH_A[0..3]` ctx) | `48 / 56` | `57 / 66` | `77.8 / 90.1 f` | `$1288` (43 tr: `LEAD_A[0..2]+LEAD_AP[3]`)<br>`$130C` (22 tr)<br>`$1350` (43 tr: 4-bar `OUTRO`!) |
| **TOTAL** | **343** | **All 13 units** | | **`160 / 190`** | **`189 / 221`** | **`258.0 / 301.7 f`** | **All ≤ 129 B (< 0.8 ms/upload), 100% GSU-composed Outro!** |

### 5.1 Detokenization Rules (65C816 → `SPC_ABI.md §5` ARAM Buffers)
- **`CHORDS_A` (`$1000`, 16 B)** / **`CHORDS_B` (`$1012`, 16 B)**:
  For `b = 0..3`, look up `(arp_root, arp_xy) = CHORD_TABLE[ch[b]]` and write `(arp_root, arp_xy)` to half-bars `2*b` and `2*b + 1` (1 chord/bar).
- **`ARP_CFG` (`$1024`, 3 B)**:
  Write `[arp_tok_A - 12, arp_tok_B - 12, 0]`.
- **`BASS_A` (`$1040`, 64 B)** / **`BASS_B` (`$1084`, 64 B)**:
  For `b = 0..3`, look up `root = CHORD_BASS_ROOT[ch[b]]` and `third = (arp_xy >> 4)` (if `arp_xy == $0C`, `third = 3` for Am else `4`). For beat `bt = 0..3`, sub-row `s = 0..3`: read `code = BASS_WORDS[bt_tok[bt] - 16][s]`, `acc = code & $80`, `v = code & $7F`:
  - `v == 0` → `$00` (HOLD)
  - `v == 1` → `$01` (REST)
  - `v == 26` → `(root + third) | acc`
  - `2 <= v <= 25` → `(root + (v - 2)) | acc`
- **`DRUMS_A` (`$10C8`, 64 B)** / **`DRUMS_B` (`$110C`, 64 B)** / **`DRUMS_FILL` (`$1150`, 16 B)**:
  - `DRUMS_FILL[0..15]`: copy 4 bytes × 4 beats from `DRUM_WORDS[tok - 32]` (indices `0..23`).
  - `DRUMS_A[0..63]` (and `DRUMS_B[0..63]`):
    - Bars `0, 1, 2` (rows `0..47`): repeat the 16-byte groove 3 times; OR `$10` (`CRASH`) onto row `0`.
    - Bar `3` (rows `48..63`): rows `48..55` = groove rows `0..7`; rows `56..63` = `DRUMS_FILL[8..15]` (automatic 2-beat fill every 4th bar!).
- **`LEAD_A` (`$1180`, 128 B)**, **`LEAD_B` (`$1204`, 128 B)**, **`COUNTER` (`$130C`, 64 B)**, **`OUTRO` (`$1350`, 64 B)**:
  Decoded per §4.4 directly into 32 B/bar `(note, fx)` rows.
- **`LEAD_AP` (`$1288`, 128 B)**:
  Bytes `0..95` = copy of `LEAD_A` bars `0..2`; bytes `96..127` = decoded 1-bar `LEAD_AP` climax bar-4 variation!
- **Audible Decrunch Token Blip (`CMD_BLIP = $02`)**:
  For every emitted token `tok` during W1 (Bar 1 DECRUNCH):
  - If `57 <= tok <= 79`: `blip_midi = PITCH_TABLE[tok - 56]`
  - Else: `blip_midi = BLIP_SCALE_LUT[tok & 15]` (A-minor pentatonic/scale pitches `A4..E6` in `vocab_tables.bin`).
  - Send `CMD_BLIP(blip_midi, vol=88, dur=2)`.

---

## 6. Binary File Layouts (Bank `$04`, `ROMBR = $42`)

### 6.1 `ml/out/chiptune_weights.bin` (`17,202 B = 0x4332`)

All offsets below are relative to file start (`$42:0000` in GSU linear addressing, `$04:8000` in 65C816 LoROM).

| Offset | End | Size | Contents |
| --- | --- | ---: | --- |
| `0x0000` | `0x0040` | `64 B` | Header (`CHIP` v1, see §6.2) |
| `0x0040` | `0x0100` | `192 B` | Zero padding (256-byte page alignment for LUTs) |
| `0x0100` | `0x0200` | `256 B` | `SIGMOID_LUT[256]` (`uint8`, page-aligned) |
| `0x0200` | `0x0300` | `256 B` | `TANH_LUT[256]` (`int8`, page-aligned) |
| `0x0300` | `0x0700` | `1,024 B` | `EXP_LUTS[4][256]` (`uint8`, `T = 0.50, 0.72, 0.90, 1.15`, page-aligned) |
| `0x0700` | `0x2300` | `7,168 B` | `EMB[112][64]` (`int8`, stride 64 B = `tok << 6`, page-aligned) |
| `0x2300` | `0x3CD0` | `6,608 B` | `LAYERS[2]` (`2 × 3,304 B`, each: `W_z[64×64]=1,090`, `W_h[64×64]=1,090`, `W_up[32×64]=546`, `W_dn[64×32]=578`) |
| `0x3CD0` | `0x4332` | `1,634 B` | `LM_HEAD[96×64]` (`96×16 = 1,536 B` weights + `96 B` bias + `2 B` `mult_q15`) |
| **Total** | **`0x4332`** | **`17,202 B`** | Single-bank, zero bank crossings |

#### Per-Layer Sub-Offsets (relative to `LBASE = 0x2300 + l * 3304`)
| Matrix | Shape (`M × K`) | `K_BYTES` | Rel Offset | Weights | Bias | `mult_q15` | Size |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `W_z` | `64 × 64` | `16` | `+0` | `+0` | `+1024` | `+1088` | `1,090 B` |
| `W_h` | `64 × 64` | `16` | `+1090` | `+1090` | `+2114` | `+2178` | `1,090 B` |
| `W_up` | `32 × 64` | `16` | `+2180` | `+2180` | `+2692` | `+2724` | `546 B` |
| `W_dn` | `64 × 32` | `8` | `+2726` | `+2726` | `+3238` | `+3302` | `578 B` |

### 6.2 `chiptune_weights.bin` Header (`64 B`, `<4sBBBBBBBBBBBBHHHHHHHHH18x`)

| Off | Size | Type | Field | Value |
| ---: | ---: | --- | --- | --- |
| `0x00` | 4 | `char[4]` | `magic` | `"CHIP"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `2` |
| `0x06` | 1 | `uint8` | `d_model` | `64` |
| `0x07` | 1 | `uint8` | `d_ff` | `32` |
| `0x08` | 1 | `uint8` | `vocab_size` | `112` |
| `0x09` | 1 | `uint8` | `m_out` | `96` |
| `0x0A` | 1 | `uint8` | `top_k` | `8` |
| `0x0B` | 1 | `uint8` | `n_temps` | `4` |
| `0x0C` | 1 | `uint8` | `default_temp` | `1` (`T=0.72`) |
| `0x0D` | 1 | `uint8` | `n_chords` | `12` |
| `0x0E` | 1 | `uint8` | `n_bass_words` | `16` |
| `0x0F` | 1 | `uint8` | `n_drum_words` | `24` |
| `0x10` | 2 | `uint16` | `off_sigmoid` | `0x0100` |
| `0x12` | 2 | `uint16` | `off_tanh` | `0x0200` |
| `0x14` | 2 | `uint16` | `off_exp` | `0x0300` |
| `0x16` | 2 | `uint16` | `off_emb` | `0x0700` |
| `0x18` | 2 | `uint16` | `off_layers` | `0x2300` |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0x3CD0` |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (zeroed during calc) |
| `0x1E` | 2 | `uint16` | `total_bytes` | `0x4332` (`17,202`) |
| `0x20` | 2 | `uint16` | `flags` | `0` |
| `0x22..0x3F` | 30 | `uint8[30]` | `reserved` | All `0` |

### 6.3 `ml/out/vocab_tables.bin` (`1,024 B = 0x0400`)

| Offset | End | Size | Contents |
| --- | --- | ---: | --- |
| `0x0000` | `0x0024` | `36 B` | `CHORD_TABLE[12][3]`: `(arp_root_midi, arp_xy, bass_root_midi)` |
| `0x0024` | `0x003C` | `24 B` | `PITCH_TABLE[24]`: `$01` (REST) + 23 MIDI notes `60..88` |
| `0x003C` | `0x005C` | `32 B` | `DUR_FX_TABLE[16][2]`: `(dur_rows, spc_fx_byte)` |
| `0x005C` | `0x006C` | `16 B` | `BLIP_SCALE_LUT[16]`: A-minor decrunch blip MIDI notes (`69..88`) |
| `0x006C` | `0x0080` | `20 B` | Reserved zeros |
| `0x0080` | `0x00C0` | `64 B` | `BASS_WORDS[16][4]`: 16 corpus-derived 4-row bass beat patterns (encoded per §5.1) |
| `0x00C0` | `0x0120` | `96 B` | `DRUM_WORDS[24][4]`: 16 groove + 8 fill 4-row drum patterns (native `SPC_ABI.md §5.1` bytes) |
| `0x0120` | `0x0250` | `304 B` | `BAR_ORDER_DEFAULT[38][8]`: 38-bar song arrangement table (aligned with `SPC_ABI.md` `$1400`) |
| `0x0250` | `0x03FE` | `430 B` | Reserved zeros |
| `0x03FE` | `0x0400` | `2 B` | `crc16` (CRC-16/CCITT over `0x0000..0x03FD`) |

### 6.4 `ml/out/seed_table.bin` (`32 B`)
- `16 × uint16 LE` curated seeds (`seed[0]` = default boot / X-video take; `SELECT` cycles `0..15`; `X` uses hardware frame-counter random seed).

### 6.5 `ml/out/golden_vectors.json` & `ml/out/seed0_song.json`
- `golden_vectors.json`: Bit-exact trace for `seed[0]` (and `seed=0x1993`) containing every step's `cmd`, `in_tok`, `[lo, hi]`, `out_tok`, `rng_after`, full `h[0][64]` & `h[1][64]`, `state_crc16`, plus all final decoded ARAM unit byte arrays (`CHORDS_A`..`OUTRO`) for 100% automated `bsnes` GSU verification!
- `seed0_song.json`: Complete decoded 37.5-bar song for `seed[0]` in exact `SPC_ABI.md §5` ARAM hex/byte arrays + human-readable bar-by-bar tracker dump so `@spc-sound` can test it immediately on `bsnes`!
