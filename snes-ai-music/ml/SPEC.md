# `SMUS` v1 Binary Contract & Bit-Exact SuperFX + 65C816 + SPC700 Spec

Locked contract between `@music-ml` (`snes-ai-music/ml/`), `@music-rom` (`snes-ai-music/rom/`), and `@music-web` (`snes-ai-music/web/`) for **SNES AI MUSIC (`snes-ai-music`)** — an **infinite, non-repeating, 4-track polyphonic AI music composer** running natively on a 3-CPU 1993 Super Nintendo:

- **SuperFX GSU-2 (21.47 MHz)**: Continuously composes Bar `N+1` ahead of playback via a persistent-state **2-layer `D=64` 1.58-bit MinGRU** (`1.092M` MACs/bar with slot-sliced `LM_HEAD` → **`~0.92 s/bar`** on cycle-accurate `bsnes`, leaving **46%–63% real-time streaming headroom** across all 8 styles from `96` to `140 BPM`!).
- **65C816 (3.58 MHz)**: Drives the 60 FPS live piano-roll & voice-activity HUD, handles live style/creativity switching, and streams each newly generated 24-byte bar packet to the SPC700 over `$2140–$2143` IPC before Bar `N` finishes.
- **Sony SPC700 + S-DSP (32 kHz, 8 BRR Voices + Stereo 8-Tap FIR Echo)**: Decodes Bar `N` into real-time 4-track polyphonic hardware audio (Lead + Bass + 3-voice Chord/Arpeggio + 3-voice Percussion) with zero underruns.

The **ENTIRE** binary (`music_llm.bin` = **`20,198 B = 0x4EE6 < 32,768 B < 65,536 B`**) fits inside a **single GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during infinite composition!

Every implementation (SuperFX GSU-2 assembly, Python reference `snes-ai-music/ml/ref_music.py`, and browser JS engine) MUST match every equation, table, rounding rule, slot mask, and LFSR step below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_u16(x)`: `x & 0xFFFF` (unsigned 16-bit).
- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement signed 16-bit).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations or hidden states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `music_llm.bin` are **little-endian**.
- **CRC-16/CCITT**: polynomial `0x1021`, initial value `0x0000`, computed over the entire `20,198`-byte file with header bytes `0x1C..0x1D` (`crc16`) set to `0x00, 0x00`.

---

## 2. 8 SNES Musical Styles & Metadata (`STYLE_META[8][16]`)

Each style (`style_id in 0..7`) defines a distinct 16-bit SNES musical world, harmonic mode, groove, default tempo, S-DSP instrument patches, stereo echo profile, and HUD theme colors. All styles live in closely related keys around `C / Am / Dm / F / G / Em`, so switching `style_id` mid-song executes a smooth, musical modulation without resetting the MinGRU hidden state!

| ID | Name | Key / Mode | BPM | `ticks_250hz` (8th) | Bar Dur | Lead Patch | Bass Patch | Chord Patch | Echo (`EFB, EDL, EVOL`) | Mix (`L, B, C, D`) |
|---:|---|---|---:|---:|---:|---|---|---|---|---|
| `0` | `OVERWORLD` | C Major | `124` | `60` | `1.935 s` | `0: PULSE` | `0: TRI_BASS` | `0: STRINGS` | `32, 3, 28` | `116, 108, 72, 92` |
| `1` | `BOSS` | A Min / Phryg | `140` | `54` | `1.714 s` | `1: SAW_GTR` | `1: PICK_BASS` | `1: PWR_STR` | `28, 2, 24` | `120, 114, 78, 108` |
| `2` | `WATER` | D Dorian | `96` | `78` | `2.500 s` | `2: FLUTE` | `2: SUB_SINE` | `2: WET_PAD` | `72, 5, 52` | `108, 104, 84, 56` |
| `3` | `STARLIGHT` | F Lydian | `104` | `72` | `2.308 s` | `3: BELL` | `3: MOOG_BASS` | `3: HARP` | `68, 5, 48` | `110, 100, 86, 62` |
| `4` | `DUNGEON` | A Harm Minor | `108` | `69` | `2.222 s` | `4: ORGAN` | `4: CONTRABASS` | `4: CHOIR` | `64, 4, 46` | `114, 110, 82, 88` |
| `5` | `FOREST` | G Major | `118` | `64` | `2.034 s` | `5: OCARINA` | `5: PIZZ_BASS` | `5: LUTE` | `44, 3, 34` | `114, 102, 78, 76` |
| `6` | `CYBER` | E Minor | `132` | `57` | `1.818 s` | `6: SYNTH` | `6: SAW_BASS` | `6: SYNTH_PAD` | `48, 3, 38` | `118, 114, 80, 104` |
| `7` | `VICTORY` | C Maj + Heroic | `130` | `58` | `1.846 s` | `7: BRASS` | `7: TUBA` | `7: FANFARE` | `40, 3, 32` | `122, 112, 82, 100` |

### `STYLE_META[s]` Exact 16-Byte Record (`0x0700 + s * 16`)
| Offset | Type | Field | Description |
|---:|---|---|---|
| `+0` | `uint8` | `bpm` | Default tempo (`96..140`) |
| `+1` | `uint8` | `ticks_250hz` | SPC700 Timer 0 (`T0TARGET=32`, `250 Hz` = `4.0 ms/tick`) ticks per eighth note: `round(7500 / bpm)` |
| `+2` | `uint8` | `lead_patch` | Lead BRR patch ID (`0..7`) |
| `+3` | `uint8` | `bass_patch` | Bass BRR patch ID (`0..7`) |
| `+4` | `uint8` | `chord_patch` | Chord/Arp BRR patch ID (`0..7`) |
| `+5` | `uint8` | `echo_fb` | S-DSP `EFB` feedback (`0..80`, signed `int8` positive) |
| `+6` | `uint8` | `echo_delay` | S-DSP `EDL` delay (`2..5`, `16 ms × EDL`) |
| `+7` | `uint8` | `echo_vol` | S-DSP `EVOL` wet echo return (`16..56`) |
| `+8` | `uint8` | `lead_vol` | S-DSP nominal Voice 0 volume (`0..127`) |
| `+9` | `uint8` | `bass_vol` | S-DSP nominal Voice 1 volume (`0..127`) |
| `+10` | `uint8` | `chord_vol` | S-DSP nominal Voices 2–4 volume (`0..127`) |
| `+11` | `uint8` | `drum_vol` | S-DSP nominal Voices 5–7 volume (`0..127`) |
| `+12..13` | `uint16` | `accent_bgr555` | SNES BGR555 HUD accent color |
| `+14..15` | `uint16` | `bg_bgr555` | SNES BGR555 HUD backdrop color |

---

## 3. 24-Token 4-Track Polyphonic Bar Representation (`M_out = 80`, `V = 92`)

Every bar lasts **4 beats = 8 eighth-note steps (`s = 0..7`)** and is encoded as **exactly 24 output tokens** (`bar_tokens[0..23]`), emitted chord-first so that Drums, Bass, and Lead Melody stay harmonically locked to the chosen progression.

### 3.1 Fixed 24-Slot Bar Layout & Slot Mask Table (`SLOT_BOUNDS[24][2]`)

| Slot `pos` | Name | Valid Token Range `[lo, hi]` | Count | Musical Meaning |
|---:|---|---|---:|---|
| `0` | `CHORD_H1` | `[0, 15]` | 16 | Beats 1–2 chord (steps `0..3`) |
| `1` | `CHORD_H2` | `[0, 15]` | 16 | Beats 3–4 chord (steps `4..7`) |
| `2` | `ARP_MODE` | `[16, 23]` | 8 | 8-step S-DSP chord/arpeggio voicing pattern (Voices 2–4) |
| `3` | `DYN` | `[24, 27]` | 4 | Bar dynamics (`0=MP, 1=MF, 2=F, 3=FF`) |
| `4..7` | `DRUM_B0..B3` | `[28, 35]` | 8 | Quarter-note beat percussion micro-patterns (beats 1..4 → steps `0..7`, Voices 5–7) |
| `8..15` | `BASS_0..7` | `[36, 51]` | 16 | 8 eighth-note Bass events (Voice 1): `36=HOLD, 37=REST, 38..51=MIDI 40..53 (E2..F3)` |
| `16..23` | `LEAD_0..7` | `[52, 79]` | 28 | 8 eighth-note Lead Melody events (Voice 0): `52=HOLD, 53=REST, 54..79=MIDI 59..84 (B3..C6)` |

### 3.2 Bar Conditioning Prefix Tokens (Input-Only, `80..91`)
- `80..87`: `<STYLE_0> .. <STYLE_7>` (`80 + style_id`)
- `88..91`: `<POS_0> .. <POS_3>` (`88 + phrase_pos`, where `phrase_pos = bar_index & 3`: `0=A, 1=A', 2=B, 3=FILL`)
- Total vocabulary: **`VOCAB_SIZE = 92`**.

### 3.3 Exact Chord Table (`CHORD_NOTES[16][3]`, `0x0040..0x006F`)

| Token | Chord | MIDI `[root, 3rd, 5th]` | Notes |
|---:|---|---|---|
| `0` | `C` | `[48, 52, 55]` | `C3, E3, G3` |
| `1` | `Dm` | `[50, 53, 57]` | `D3, F3, A3` |
| `2` | `Em` | `[52, 55, 59]` | `E3, G3, B3` |
| `3` | `F` | `[53, 57, 60]` | `F3, A3, C4` |
| `4` | `G` | `[55, 59, 62]` | `G3, B3, D4` |
| `5` | `Am` | `[57, 60, 64]` | `A3, C4, E4` |
| `6` | `Bb` | `[58, 62, 65]` | `Bb3, D4, F4` |
| `7` | `D` | `[50, 54, 57]` | `D3, F#3, A3` |
| `8` | `E` | `[52, 56, 59]` | `E3, G#3, B3` |
| `9` | `A` | `[57, 61, 64]` | `A3, C#4, E4` |
| `10` | `Bm` | `[59, 62, 66]` | `B3, D4, F#4` |
| `11` | `Fm` | `[53, 56, 60]` | `F3, Ab3, C4` |
| `12` | `Ab` | `[56, 60, 63]` | `Ab3, C4, Eb4` |
| `13` | `Cm` | `[48, 51, 55]` | `C3, Eb3, G3` |
| `14` | `Bdim` | `[59, 62, 65]` | `B3, D4, F4` |
| `15` | `Esus4` | `[52, 57, 59]` | `E3, A3, B3` |

### 3.4 Exact Arpeggio / Chord Pattern Table (`ARP_PATTERNS[8][8]`, `0x0070..0x00AF`)

Each byte `cmd = ARP_PATTERNS[arp_mode][step]` (`arp_mode = bar[2] - 16`, `step in 0..7`) controls S-DSP Voices 2, 3, 4 on eighth-note `step`, using `chord = bar[0]` for `step < 4` and `chord = bar[1]` for `step >= 4`:
- If `cmd == 0x10`: **HOLD** (keep currently sounding chord voices ringing; except if `step == 4` and `bar[1] != bar[0]`, retrigger full triad `0x07` on the new chord!).
- If `cmd == 0x00`: **REST** (key-off Voices 2–4).
- Otherwise (trigger mask on `notes = CHORD_NOTES[chord]`):
  - `bit 0 (0x01)`: trigger Voice 2 at `notes[0]` (or `notes[0] + 12` if `bit 3 (0x08)` is set!)
  - `bit 1 (0x02)`: trigger Voice 3 at `notes[1]`
  - `bit 2 (0x04)`: trigger Voice 4 at `notes[2]`
  - Voices whose bits are `0` in a non-hold trigger step are keyed off (or gently released on S-DSP ADSR) so single-note arpeggios ring cleanly through stereo echo!

| Token | Mode | Steps `0..7` (hex bytes) | Feel |
|---:|---|---|---|
| `16` | `PAD_HOLD` | `07 10 10 10 07 10 10 10` | Lush sustained half-bar strings/pad |
| `17` | `ARP_UP` | `01 02 04 09 01 02 04 09` | Classic JRPG rising harp/bell arp (`R-3-5-8`) |
| `18` | `ARP_UPDOWN` | `01 02 04 09 04 02 04 02` | Flowing water/starlight wave arp |
| `19` | `PULSE_OFF` | `00 07 00 07 00 07 00 07` | Upbeat off-beat chord stabs |
| `20` | `GALLOP` | `01 04 09 04 01 04 09 04` | Driving Boss/Cyber power-5th chug |
| `21` | `SWAY` | `01 06 10 06 01 06 10 06` | Gentle pastoral/aquatic root + upper dyad |
| `22` | `STACCATO` | `07 00 06 00 07 00 06 00` | Crisp rhythmic comping |
| `23` | `SHIMMER` | `07 10 02 04 09 10 04 02` | Warm block chord + sparkling upper arp |

### 3.5 Exact Dynamics (`DYN`, `24..27`) & Drum Micro-Patterns (`DRUM_BEATS[8][2]`, `0x00B0..0x00BF`)

- `DYN_VOL_SCALE[4]` (`0x07E0..0x07E3`): `[96, 112, 124, 127]` (`uint8`, `0..127` multiplier applied via `(vol * scale) >> 7`).
- `DRUM_BEATS[d][sub]` (`d = bar[4 + beat] - 28`, `beat in 0..3`, `sub in {0, 1}`, `step = beat * 2 + sub`):
  - Bitmask: `0x01 = KICK` (Voice 5), `0x02 = SNARE` (Voice 6), `0x04 = CH_HAT` (Voice 7), `0x08 = CRASH/OH_HAT` (Voice 7), `0x10 = TOM` (Voice 6).

| Token | Name | `sub=0` | `sub=1` | Musical Role |
|---:|---|---:|---:|---|
| `28` | `D_REST` | `0x00` | `0x00` | Silence / ambient space |
| `29` | `D_KICK_HAT` | `0x05` (`K+H`) | `0x04` (`H`) | Driving downbeat kick + 8th hat |
| `30` | `D_SNARE_HAT` | `0x06` (`S+H`) | `0x04` (`H`) | Classic snare backbeat + 8th hat |
| `31` | `D_KICK_DBL` | `0x05` (`K+H`) | `0x05` (`K+H`) | Double-kick Boss/Cyber drive |
| `32` | `D_SNARE_TOM` | `0x06` (`S+H`) | `0x10` (`T`) | Snare + tom fill |
| `33` | `D_TOM_ROLL` | `0x10` (`T`) | `0x12` (`S+T`) | Bar-4 turnaround tom/snare roll |
| `34` | `D_CRASH_KICK` | `0x09` (`K+C`) | `0x04` (`H`) | Phrase-start crash + kick |
| `35` | `D_HAT_SYNC` | `0x04` (`H`) | `0x05` (`K+H`) | Syncopated offbeat kick / light groove |

### 3.6 Exact S-DSP Hardware Pitch Table (`SDSP_PITCH[48]`, `0x0780..0x07DF`)

For looping periodic BRR instrument samples with **`N_loop = 64` samples/cycle** (4 BRR blocks = 36 bytes, native `F_native = 32,000 / 64 = 500.0 Hz` at `VxPITCH = 0x1000`):
```python
freq_hz = 440.0 * (2.0 ** ((midi - 69) / 12.0))
sdsp_pitch[midi - 40] = int(round(freq_hz * 64.0 * 4096.0 / 32000.0))  # midi in 40..87
```
*(All 48 entries fall cleanly in `[675, 10195]`, strictly inside S-DSP's 14-bit range `0..16383` with `< 2.5 cents` max tuning error even on the lowest bass note `E2`! For `32`-sample BRR waves, shift `>> 1`.)*

---

## 4. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`, `0x0100`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`, `0x0200`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUTS[4][256]` (`uint8`, `0..31`, `0x0300..0x06FF`)**:
   For `t_idx, temp` in `[(0, 0.45), (1, 0.70), (2, 0.95), (3, 1.25)]`:
   `EXP_LUTS[t_idx][d] = round(31.0 * math.exp(-d / (16.0 * temp)))`, with `EXP_LUTS[t_idx][0] = 31`.

---

## 5. Engine A: Pure-Integer Persistent-State 1.58-Bit MinGRU (`L=2, D=64, D_ff=64`)

### 5.1 Uniform 1.58-Bit Ternary `scaled_dot_row` (`K = 64` Everywhere!)

Every ternary linear block (`M × 64`, size `M * 16 + M + 2` bytes) stores:
1. `W_packed[M * 16]`: 4 trits/byte LSB-first (`00 -> 0`, `01 -> +1`, `10 -> -1`, `11 -> 0`).
2. `bias_i8[M]`: signed `int8` in `[-127, +127]`.
3. `mult_q15`: `uint16` LE in `[0, 32767]`.

Exact row math (identical to `TRTL` v3 & `GMIX` v1 — single-cycle GSU-2 `FMULT; ROL`):
```python
acc = sum(w[m, k] * vec[k] for k in range(64))
val = (acc * mult_q15) >> 15
out = clamp_i8(val + bias_i8[m])
```

### 5.2 Forward Pass (`forward_layers(tok, h) -> x[64]`, `step_token(tok, h, lo, hi)`)

1. `x[k] = EMB[tok, k]` for `k = 0..63`.
2. For `l = 0..1`:
   - For `i = 0..63`:
     ```python
     z_pre = scaled_dot_row(W_z[l][i], x, mult_z[l], b_z[l][i])
     h_pre = scaled_dot_row(W_h[l][i], x, mult_h[l], b_h[l][i])
     z_u8  = SIGMOID_LUT[z_pre + 128]
     ht_i8 = TANH_LUT[h_pre + 128]
     num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
     h[l][i] = clamp_i8((num >> 8) - 128)
     ```
   - For `j = 0..63`: `x[j] = clamp_i8(x[j] + scaled_dot_row(W_o[l][j], h[l], mult_o[l], b_o[l][j]))`
   - For `m = 0..63`: `tmp[m] = max(0, scaled_dot_row(W_up[l][m], x, mult_up[l], b_up[l][m]))`
   - For `j = 0..63`: `x[j] = clamp_i8(x[j] + scaled_dot_row(W_dn[l][j], tmp, mult_dn[l], b_dn[l][j]))`
3. (On token-emission steps only) For `v` in `lo..hi` (inclusive, from `SLOT_BOUNDS[pos]`):
   - `logits[v] = scaled_dot_row(W_lm[v], x, mult_lm, b_lm[v])` (all other `v` are `-128`).
   *(Computing only rows `lo..hi` is 100% bit-exact with computing all 80 rows and masking, and cuts `LM_HEAD` compute by 78%!)*

### 5.3 Infinite Persistent-State Streaming Protocol (`init_session`, `generate_bar`)

- **Session Initialization (`init_session(seed_u16)`)** — called ONCE on boot or explicit Reset (NEVER between bars!):
  - Zero `h[2][64]` (`128 B` persistent hidden state in Cart SRAM!).
  - `rng = (seed_u16 ^ 0x9E37) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
  - `bar_index = 0`.
- **Per-Bar Generation (`generate_bar(style_id, phrase_pos, temp_idx, h, rng) -> (bar_tokens[24], rng)`)**:
  1. **Bar Conditioning Step 0 (Prefix-Only)**: `forward_layers(80 + style_id, h)` (updates persistent `h`, skips `LM_HEAD`, does NOT advance `rng`).
  2. Set `tok = 88 + (phrase_pos & 3)` (`PHRASE_POS_TOK`).
  3. Select `exp_lut = EXP_LUTS[temp_idx & 3]`.
  4. For `pos = 0..23`:
     - `(lo, hi) = SLOT_BOUNDS[pos]`.
     - Run `x = forward_layers(tok, h)` and compute `logits[v]` for `v in lo..hi` (all other entries `-128`).
     - **Top-8 Selection**: scan `v = lo..hi` ascending; maintain up to `8` highest `(val, v)` pairs (strict `>`, lower token ID wins ties; if `hi - lo + 1 < 8`, e.g. `DYN` with 4 tokens, keep `hi - lo + 1` candidates).
     - Compute weights `w[i] = exp_lut[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once:
       ```python
       lsb = rng & 1
       rng >>= 1
       if lsb:
           rng ^= 0xB400
       ```
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - `bar_tokens[pos] = next_tok`; `tok = next_tok`.
  5. **Bar Tail State Commit**: `forward_layers(bar_tokens[23], h)` (commits final Lead step `LEAD_7` into persistent `h` so Bar `N+1` seamlessly continues from the exact closing note of Bar `N`!).
  6. Return `(bar_tokens, rng)`.

### 5.4 Exact Real-Time Compute Budget on 21.47 MHz SuperFX (GSU-2)

- Layer pass (`L = 2, D = 64, D_ff = 64`): `2 × 5 × 64 × 64 = 40,960` ternary MACs.
- Per bar: `26` layer passes (`1` style prefix + `24` generation steps + `1` tail commit) = `1,064,960` MACs.
- Slot-sliced `LM_HEAD`: `(16 + 16 + 8 + 4 + 4×8 + 8×16 + 8×28) × 64 = 428 × 64 = 27,392` MACs (full `LM_HEAD`: `122,880` MACs).
- **Total MACs/bar**: **`1,092,352` MACs/bar** (slot-sliced) / `1,187,840` MACs/bar (full `LM_HEAD`).
- At measured `bsnes` GSU-2 throughput (`~1.186M` ternary MACs/sec, ~`18.1` cycles/MAC at 21.47 MHz):
  - **Bar generation time**: **`~0.92 s/bar`** (`~55` frames) slot-sliced / `~1.00 s/bar` (`~60` frames) full.
  - **Streaming headroom**: **`46%`** at `140 BPM` (`BOSS`, `1.714 s/bar`), **`52%`** at `124 BPM` (`OVERWORLD`, `1.935 s/bar`), **`63%`** at `96 BPM` (`WATER`, `2.500 s/bar`).

---

## 6. `music_llm.bin` Binary Layout (`20,198 B = 0x4EE6`, Single Bank `$41`)

### 6.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`SMUS` v1) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"SMUS"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `2` |
| `0x06` | 1 | `uint8` | `d_model` | `64` |
| `0x07` | 1 | `uint8` | `d_ff` | `64` |
| `0x08` | 1 | `uint8` | `vocab_size` | `92` |
| `0x09` | 1 | `uint8` | `m_out` | `80` |
| `0x0A` | 1 | `uint8` | `n_styles` | `8` |
| `0x0B` | 1 | `uint8` | `n_phrase_pos` | `4` |
| `0x0C` | 1 | `uint8` | `tokens_per_bar` | `24` |
| `0x0D` | 1 | `uint8` | `steps_per_bar` | `8` |
| `0x0E` | 1 | `uint8` | `top_k` | `8` |
| `0x0F` | 1 | `uint8` | `n_temps` | `4` |
| `0x10` | 2 | `uint16` | `off_music_tables` | `0x0040` (`64`) |
| `0x12` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x14` | 2 | `uint16` | `off_style_meta` | `0x0700` (`1,792`) |
| `0x16` | 2 | `uint16` | `off_emb` | `0x0800` (`2,048`) |
| `0x18` | 2 | `uint16` | `off_layers` | `0x1F00` (`7,936`) |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0x4994` (`18,836`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (bytes `0x1C..0x1D` zeroed) |
| `0x1E` | 2 | `uint16` | `total_bytes` | `0x4EE6` (`20,198`) |
| `0x20` | 2 | `uint16` | `off_sdsp_pitch` | `0x0780` (`1,920`) |
| `0x22` | 2 | `uint16` | `off_slot_bounds` | `0x00C0` (`192`) |
| `0x24` | 1 | `uint8` | `midi_base` | `40` (`E2`) |
| `0x25` | 1 | `uint8` | `n_pitches` | `48` (`MIDI 40..87`) |
| `0x26` | 2 | `uint16` | `flags` | `0` |
| `0x28..0x3F` | 24 | `uint8[24]` | `reserved` | All `0` |

### 6.2 Section Map Summary

| Offset | End | Size | Contents |
|---:|---:|---:|---|
| `0x0000` | `0x0040` | `64 B` | Header (`SMUS` v1) |
| `0x0040` | `0x0070` | `48 B` | `CHORD_NOTES[16][3]` (`uint8` MIDI) |
| `0x0070` | `0x00B0` | `64 B` | `ARP_PATTERNS[8][8]` (`uint8` voice trigger/hold masks) |
| `0x00B0` | `0x00C0` | `16 B` | `DRUM_BEATS[8][2]` (`uint8` percussion bitmasks) |
| `0x00C0` | `0x00F0` | `48 B` | `SLOT_BOUNDS[24][2]` (`uint8` `(lo, hi)` per bar slot) |
| `0x00F0` | `0x0100` | `16 B` | Padding zeros |
| `0x0100` | `0x0200` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `0x0300` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `0x0700` | `1,024 B` | `EXP_LUTS[4][256]` (`uint8`, `T = 0.45, 0.70, 0.95, 1.25`) |
| `0x0700` | `0x0780` | `128 B` | `STYLE_META[8][16]` (BPM, Timer0, patches, echo, mix, BGR555 theme) |
| `0x0780` | `0x07E0` | `96 B` | `SDSP_PITCH[48]` (`uint16` LE 14-bit `VxPITCH` for MIDI `40..87`) |
| `0x07E0` | `0x07E4` | `4 B` | `DYN_VOL_SCALE[4]` (`[96, 112, 124, 127]`) |
| `0x07E4` | `0x0800` | `28 B` | Padding zeros |
| `0x0800` | `0x1F00` | `5,888 B` | `EMB[92][64]` (`int8`) |
| `0x1F00` | `0x4994` | `10,900 B` | `LAYERS[2]` (`2 × 5,450 B`: `W_z, W_h, W_o, W_up, W_dn`) |
| `0x4994` | `0x4EE6` | `1,362 B` | `LM_HEAD` (`80 × 64` ternary block) |
| **Total** | **`0x4EE6`** | **`20,198 B`** | Single-bank `music_llm.bin` (`19.7 KB`, zero bank crossings!) |
