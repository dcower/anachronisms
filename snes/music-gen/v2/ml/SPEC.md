# `SMUS` v2 ("SNES AI Symphony") Binary Contract & Bit-Exact SuperFX + 65C816 + SPC700 Spec

Locked contract between `@music-v2-ml` (`snes-ai-music/ml/`), `@music-v2-rom` (`snes-ai-music/rom/`), and `@music-v2-web` (`snes-ai-music/web/`) for **SNES AI Symphony (`SMUS` v2)** — an **infinite, non-repeating, 5-track polyphonic AI orchestral composer with live on-chip SuperFX Vocal Formant / FM BRR Synthesis** running natively on a 3-CPU 1993 Super Nintendo:

- **SuperFX GSU-2 (21.47 MHz)**:
  1. **Engine A (Neural Symphony Composer)**: Continuously composes Bar `N+1` ahead of playback via a persistent-state **2-layer `D=64` 1.58-bit MinGRU** (`1.381M` MACs/bar with slot-sliced `LM_HEAD` → **`~1.16 s/bar`** on cycle-accurate `bsnes`). Drives a full **16-bar macro song arc** (`INTRO -> VERSE -> CHORUS -> VERSE -> BRIDGE -> CHORUS`) with 30 tokens/bar, expressive 16th-note lead articulations, and zero hidden-state resets between bars.
  2. **Engine B (Live On-Chip SuperFX Formant/FM BRR Synthesizer)**: Whenever Bar `N+1` selects an `AI_TIMBRE_VOWEL` (`0..7`: `CHOIR_AAH`, `CHOIR_OOH`, `CHOIR_EEH`, `CHOIR_OHH`, `GLASS_FM`, `WARM_BRASS_SYN`, `HOLLOW_FLUTE`, `CRYSTAL_ARP`), the SuperFX synthesizes a breathing **128-sample harmonic waveform** and encodes it on-chip into **72 bytes (8 blocks) of click-free looping Sony S-DSP BRR** (`> 31 dB` SNR, `0` loop drift) in **`~0.002 s`** (`< 1` VBlank)!
  - **Combined SuperFX time**: **`~1.17 s/bar`**, leaving **`33%–55%` real-time streaming headroom** across all 8 styles (`92–136 BPM`).
- **65C816 (3.58 MHz)**: Drives the 60 FPS live piano-roll, macro-arc section banner, & live AI-BRR waveform oscilloscope HUD; streams each 30-byte bar packet + fresh 72-byte AI BRR patch to the SPC700 over `$2140–$2143` IPC before Bar `N` finishes.
- **Sony SPC700 + S-DSP (32 kHz, 8 BRR Voices + Stereo 8-Tap FIR Echo)**: Decodes Bar `N` into real-time **5-track polyphonic hardware audio**:
  - **Voice 0**: Expressive Lead Melody with 16th-note `VIBRATO`, `GRACE_RUN`, and `SLIDE_SWELL` articulations
  - **Voice 1**: Voice-led Bassline
  - **Voices 2–3**: Lush 2/3-note JRPG Chord / Arpeggio Engine (or Voices 2–4 when Percussion shares 2 voices; exact 8-voice allocation below!)
  - **Voice 4**: **Live AI-Synthesized BRR Vocal Choir / Formant Counter-Voice** (plays the 72-byte patch forged live by SuperFX!)
  - **Voices 5–7**: Crisp Percussion (Kick, Snare/Tom/Rim, Hat/Shaker/Crash)

The **ENTIRE** binary (`music_llm.bin` = **`22,006 B = 0x55F6 < 32,768 B < 65,536 B`**) fits inside a **single GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during infinite composition!

Every implementation (SuperFX GSU-2 assembly, Python reference `snes-ai-music/ml/ref_music.py`, and browser JS engine) MUST match every equation, table, rounding rule, slot mask, LFSR step, and 72-byte BRR synthesizer output below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_u16(x)`: `x & 0xFFFF` (unsigned 16-bit).
- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement signed 16-bit).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations or hidden states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `music_llm.bin` are **little-endian**.
- **CRC-16/CCITT**: polynomial `0x1021`, initial value `0x0000`, computed over the entire `22,006`-byte file with header bytes `0x1C..0x1D` (`crc16`) set to `0x00, 0x00`.

---

## 2. 8 SNES Musical Styles & Metadata (`STYLE_META[8][16]`)

All 8 styles inhabit closely related JRPG tonal worlds around `C / Am / Dm / F / G / Em`, so switching `style_id` live mid-song modulates seamlessly without resetting the MinGRU hidden state!

| ID | Name | Key / Mode | BPM | `ticks_250hz` (8th) | Bar Dur | Headroom | Lead Patch | Bass Patch | Chord Patch | Echo (`EFB, EDL, EVOL`) | Mix (`L, B, C, D`) |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|---|
| `0` | `OVERWORLD` | C Major | `120` | `62` | `2.000 s` | `41%` | `0: PULSE` | `0: TRI_BASS` | `0: STRINGS` | `36, 3, 30` | `116, 108, 72, 90` |
| `1` | `BOSS` | A Min / Phryg | `136` | `55` | `1.765 s` | `33%` | `1: SAW_GTR` | `1: PICK_BASS` | `1: PWR_STR` | `30, 2, 26` | `120, 114, 78, 106` |
| `2` | `WATER` | D Dorian | `92` | `82` | `2.609 s` | `55%` | `2: FLUTE` | `2: SUB_SINE` | `2: WET_PAD` | `74, 5, 54` | `108, 104, 84, 54` |
| `3` | `STARLIGHT` | F Lydian | `100` | `75` | `2.400 s` | `51%` | `3: BELL` | `3: MOOG_BASS` | `3: HARP` | `70, 5, 50` | `110, 100, 86, 60` |
| `4` | `DUNGEON` | A Harm Minor | `104` | `72` | `2.308 s` | `49%` | `4: ORGAN` | `4: CONTRABASS` | `4: CHOIR` | `66, 4, 48` | `114, 110, 82, 86` |
| `5` | `FOREST` | G Major | `114` | `66` | `2.105 s` | `44%` | `5: OCARINA` | `5: PIZZ_BASS` | `5: LUTE` | `46, 3, 36` | `114, 102, 78, 74` |
| `6` | `CYBER` | E Minor | `128` | `59` | `1.875 s` | `37%` | `6: SYNTH` | `6: SAW_BASS` | `6: SYNTH_PAD` | `50, 3, 40` | `118, 114, 80, 102` |
| `7` | `VICTORY` | C Maj + Heroic | `126` | `60` | `1.905 s` | `38%` | `7: BRASS` | `7: TUBA` | `7: FANFARE` | `42, 3, 34` | `122, 112, 82, 98` |

### `STYLE_META[s]` Exact 16-Byte Record (`0x0800 + s * 16`)
| Offset | Type | Field | Description |
|---:|---|---|---|
| `+0` | `uint8` | `bpm` | Default tempo (`92..136`) |
| `+1` | `uint8` | `ticks_250hz` | SPC700 Timer 0 (`T0TARGET=32`, `250 Hz` = `4.0 ms/tick`) ticks per eighth note: `round(7500 / bpm)` |
| `+2` | `uint8` | `lead_patch` | Lead BRR patch ID (`0..7`) |
| `+3` | `uint8` | `bass_patch` | Bass BRR patch ID (`0..7`) |
| `+4` | `uint8` | `chord_patch` | Chord/Arp BRR patch ID (`0..7`) |
| `+5` | `uint8` | `echo_fb` | S-DSP `EFB` feedback (`0..80`, signed `int8` positive) |
| `+6` | `uint8` | `echo_delay` | S-DSP `EDL` delay (`2..5`, `16 ms × EDL`) |
| `+7` | `uint8` | `echo_vol` | S-DSP `EVOL` wet echo return (`16..56`) |
| `+8` | `uint8` | `lead_vol` | S-DSP nominal Voice 0 volume (`0..127`) |
| `+9` | `uint8` | `bass_vol` | S-DSP nominal Voice 1 volume (`0..127`) |
| `+10` | `uint8` | `chord_vol` | S-DSP nominal Chord/Arp volume (`0..127`) |
| `+11` | `uint8` | `drum_vol` | S-DSP nominal Percussion volume (`0..127`) |
| `+12..13` | `uint16` | `accent_bgr555` | SNES BGR555 HUD accent color |
| `+14..15` | `uint16` | `bg_bgr555` | SNES BGR555 HUD backdrop color |

---

## 3. 30-Token 5-Track Orchestral Bar Representation (`M_out = 96`, `V = 112`)

Every bar lasts **4 beats = 8 eighth-note steps (`s = 0..7`)** (with 16th-note expressive subdivisions controlled by `LEAD_EXPR_B0..B3`) and is encoded as **exactly 30 output tokens** (`bar_tokens[0..29]`).

### 3.1 16-Bar Macro Song Arc (`SONG_ARC_SECTION[16]`, `SONG_ARC_POS[16]` at `0x0148..0x0167`)

Infinite playback cycles `arc_idx = bar_index & 15` through a realistic 16-bar JRPG song architecture while keeping the MinGRU hidden state persistent across cycles so every chorus & verse evolves organically:

| `arc_idx` | `0` | `1` | `2` | `3` | `4` | `5` | `6` | `7` | `8` | `9` | `10` | `11` | `12` | `13` | `14` | `15` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `section_id` | `0` | `0` | `1` | `1` | `1` | `1` | `2` | `2` | `2` | `2` | `1` | `1` | `3` | `3` | `2` | `2` |
| Section | `INT` | `INT` | `VRS` | `VRS` | `VRS` | `VRS` | `CHR` | `CHR` | `CHR` | `CHR` | `VRS` | `VRS` | `BRG` | `BRG` | `CHR` | `CHR` |
| `phrase_pos` | `0` | `3` | `0` | `1` | `2` | `3` | `0` | `1` | `2` | `3` | `0` | `3` | `0` | `3` | `2` | `3` |

- `section_id`: `0 = INTRO`, `1 = VERSE`, `2 = CHORUS`, `3 = BRIDGE`
- `phrase_pos`: `0 = A`, `1 = A'`, `2 = B`, `3 = TURNAROUND/FILL`

### 3.2 Fixed 30-Slot Bar Layout & Slot Mask Table (`SLOT_BOUNDS[30][2]`, `0x00C0..0x00FB`)

| Slot `pos` | Name | Valid Range `[lo, hi]` | Count | Musical Meaning |
|---:|---|---|---:|---|
| `0` | `CHORD_H1` | `[0, 15]` | 16 | Beats 1–2 lush JRPG chord (steps `0..3`) |
| `1` | `CHORD_H2` | `[0, 15]` | 16 | Beats 3–4 lush JRPG chord (steps `4..7`) |
| `2` | `ARP_MODE` | `[16, 23]` | 8 | 8-step S-DSP chord/arpeggio voicing pattern |
| `3` | `DYN_GROOVE` | `[24, 27]` | 4 | Bar energy/dynamics tier (`0=PP/Intimate, 1=MP/Flow, 2=MF/Drive, 3=FF/Soaring`) |
| `4` | `AI_TIMBRE_VOWEL` | `[28, 35]` | 8 | Live SuperFX-synthesized 128-sample BRR vocal/synth timbre (`0..7`) |
| `5` | `AI_VOICE_ROLE` | `[36, 39]` | 4 | Live AI BRR vocal/synth voice arrangement role (`0..3`) |
| `6..9` | `DRUM_B0..B3` | `[40, 47]` | 8 | Quarter-note beat percussion micro-patterns (beats `1..4` → steps `0..7`) |
| `10..17` | `BASS_0..7` | `[48, 63]` | 16 | 8 eighth-note Bass events: `48=HOLD, 49=REST, 50..63=MIDI 40..53 (E2..F3)` |
| `18..25` | `LEAD_0..7` | `[64, 91]` | 28 | 8 eighth-note Lead events: `64=HOLD, 65=REST, 66..91=MIDI 59..84 (B3..C6)` |
| `26..29` | `LEAD_EXPR_B0..B3` | `[92, 95]` | 4 | Beat-level expressive 16th-note Lead articulation (`0=STRAIGHT, 1=VIBRATO, 2=GRACE_RUN, 3=SLIDE_SWELL`) |

### 3.3 Bar Conditioning Prefix Tokens (Input-Only, `96..111`)
- `96..103`: `<STYLE_0> .. <STYLE_7>` (`96 + style_id`)
- `104..107`: `<SECTION_0> .. <SECTION_3>` (`104 + section_id`: `INTRO, VERSE, CHORUS, BRIDGE`)
- `108..111`: `<POS_0> .. <POS_3>` (`108 + phrase_pos`: `A, A', B, FILL`)
- Total vocabulary: **`VOCAB_SIZE = 112`**.

### 3.4 Lush JRPG Chord Table (`CHORD_NOTES[16][3]` at `0x0040`, `CHORD_ROOT_PC[16]` at `0x0168`)

Voiced tightly in the warm middle register (`D3..E4`, MIDI `50..64`) for zero low-end mud against Bass (`E2..F3`) and crisp harmonic color (`add9`, `m7`, `maj7`, `G/B` inversion, `Esus4`):

| Token | Chord | Voiced MIDI `[n0, n1, n2]` | Voiced Notes | `CHORD_ROOT_PC` | Color / Role |
|---:|---|---|---|---:|---|
| `0` | `Cadd9` | `[52, 55, 62]` | `E3, G3, D4` | `0 (C)` | Lush Chrono Trigger `C(add9)` over `C` bass |
| `1` | `Dm7` | `[53, 57, 60]` | `F3, A3, C4` | `2 (D)` | Warm `Dm7` over `D` bass |
| `2` | `Em7` | `[55, 59, 62]` | `G3, B3, D4` | `4 (E)` | Airy `Em7` over `E` bass |
| `3` | `Fmaj7` | `[53, 57, 64]` | `F3, A3, E4` | `5 (F)` | Dreamy JRPG `Fmaj7` shimmer |
| `4` | `G` | `[55, 59, 62]` | `G3, B3, D4` | `7 (G)` | Bright heroic `G` major |
| `5` | `Am7` | `[55, 60, 64]` | `G3, C4, E4` | `9 (A)` | Lush `Am7` over `A` bass |
| `6` | `Bb` | `[53, 58, 62]` | `F3, Bb3, D4` | `10 (Bb)` | Smooth 2nd-inv `Bb` |
| `7` | `D` | `[54, 57, 62]` | `F#3, A3, D4` | `2 (D)` | Radiant `D` major |
| `8` | `E` | `[52, 56, 59]` | `E3, G#3, B3` | `4 (E)` | Dramatic dominant `E` major |
| `9` | `A` | `[52, 57, 61]` | `E3, A3, C#4` | `9 (A)` | Heroic secondary dominant `A` |
| `10` | `Bm7` | `[54, 59, 62]` | `F#3, B3, D4` | `11 (B)` | Smooth `Bm` / `Bm7` |
| `11` | `Fm` | `[53, 56, 60]` | `F3, Ab3, C4` | `5 (F)` | Nostalgic borrowed minor `iv` (`Fm`) |
| `12` | `Ab` | `[56, 60, 63]` | `Ab3, C4, Eb4` | `8 (Ab)` | Epic `bVI` fanfare / gothic chord |
| `13` | `Cm` | `[55, 60, 63]` | `G3, C4, Eb4` | `0 (C)` | Dramatic minor `Cm` |
| `14` | `G/B` | `[50, 55, 59]` | `D3, G3, B3` | `11 (B)` | Iconic JRPG descending bass `C -> G/B -> Am7`! |
| `15` | `Esus4` | `[52, 57, 59]` | `E3, A3, B3` | `4 (E)` | Suspended tension resolving to `E` |

### 3.5 Exact Arpeggio / Voicing Pattern Table (`ARP_PATTERNS[8][8]`, `0x0070..0x00AF`)

Each byte `cmd = ARP_PATTERNS[arp_mode][step]` (`arp_mode = bar[2] - 16`, `step in 0..7`) uses `chord = bar[0]` for `step < 4` and `chord = bar[1]` for `step >= 4`:
- `cmd == 0x10`: **HOLD** (keep currently ringing chord voices; if `step == 4` and `bar[1] != bar[0]`, retrigger `0x07` on the new chord).
- `cmd == 0x00`: **REST** (release chord voices).
- Otherwise: let `oct = 12 if (cmd & 0x08) else 0`:
  - `bit 0 (0x01)`: trigger `notes[0] + oct`
  - `bit 1 (0x02)`: trigger `notes[1] + oct`
  - `bit 2 (0x04)`: trigger `notes[2] + oct`

| Token | Name | Steps `0..7` (hex) | Feel |
|---:|---|---|---|
| `16` | `SWELL_PAD` | `07 10 10 10 07 10 10 10` | Lush sustained half-bar strings/pad |
| `17` | `HARP_SWEEP` | `01 02 04 09 01 02 04 09` | Classic JRPG rising harp sweep |
| `18` | `WAVE_SHIMMER` | `01 02 04 09 04 02 04 02` | Flowing water/starlight wave arp |
| `19` | `SHIMMER_16` | `01 02 04 09 0A 0C 04 02` | Sparkling upper-octave harp shimmer (`+12` on steps `3..5`!) |
| `20` | `GALLOP` | `01 04 09 04 01 04 09 04` | Driving Boss/Cyber power-5th chug |
| `21` | `WALTZ_SWAY` | `01 06 10 06 01 06 10 06` | Gentle waltzing root + upper dyad |
| `22` | `COUNTER_PLUCK` | `00 04 02 09 00 04 02 06` | Expressive offbeat lute/counterpoint pluck |
| `23` | `HERO_COMP` | `07 00 06 00 07 10 06 00` | Crisp heroic orchestral comping |

### 3.6 Dynamics (`DYN_GROOVE`, `24..27`), Drums (`40..47`), AI Voice Role (`36..39`), and Lead Expression (`92..95`)

- **`DYN_VOL_SCALE[4]` (`0x08E0..0x08E3`)**: `[78, 98, 114, 127]` (`PP/Intimate`, `MP/Flow`, `MF/Drive`, `FF/Soaring`) — clear macro dynamic contrast between `INTRO`/`BRIDGE` and `CHORUS`!
- **`DRUM_BEATS[8][2]` (`0x00B0..0x00BF`)**: Bitmask `0x01=KICK, 0x02=SNARE, 0x04=HAT/SHAKER, 0x08=CRASH, 0x10=TOM, 0x20=RIMSHOT`:

| Token | Name | `sub=0` | `sub=1` | Musical Role |
|---:|---|---:|---:|---|
| `40` | `D_REST` | `0x00` | `0x00` | Silence / ambient space |
| `41` | `D_SHAKER_RIM` | `0x24` (`Rim+Shk`) | `0x04` (`Shk`) | Delicate Intro/Water/Bridge rimshot + shaker |
| `42` | `D_KICK_HAT` | `0x05` (`K+H`) | `0x04` (`H`) | Crisp kick + 8th hat |
| `43` | `D_SNARE_HAT` | `0x06` (`S+H`) | `0x04` (`H`) | Classic JRPG snare backbeat + hat |
| `44` | `D_KICK_DBL` | `0x05` (`K+H`) | `0x05` (`K+H`) | Driving double-kick Boss/Cyber/Chorus |
| `45` | `D_SNARE_TOM` | `0x06` (`S+H`) | `0x10` (`T`) | Snare + tom fill |
| `46` | `D_TOM_ROLL` | `0x10` (`T`) | `0x12` (`S+T`) | Turnaround tom/snare roll |
| `47` | `D_CRASH_KICK` | `0x09` (`K+C`) | `0x04` (`H`) | Section-launch crash + kick |

- **`AI_VOICE_ROLE` (`bar[5] - 36` in `0..3`) — Exact Deterministic Choir/Formant Note Rule**:
  Define `to_choir(m) = m + 12 if m < 60 else (m - 12 if m > 79 else m)` (strictly inside MIDI `60..76` = `C4..E5`, where 128-sample BRR S-DSP pitch `SDSP_PITCH[midi - 40] << 1` is `4,291..10,810 <= 16,383`!):
  - `0: OFF` — AI BRR voice silent/released (breathing room during sparse verses/intros).
  - `1: SUSTAINED_HARMONY` — holds `to_choir(CHORD_NOTES[c1][2])` over steps `0..3`, and transitions to `to_choir(CHORD_NOTES[c2][2])` on step `4` if `c2 != c1` (otherwise sustains full bar).
  - `2: SOARING_COUNTER` — sings a 4-note chord-locked vocal counter-melody (2 steps each):
    - Step `0`: `to_choir(CHORD_NOTES[c1][1])`
    - Step `2`: `to_choir(CHORD_NOTES[c1][2])`
    - Step `4`: `to_choir(CHORD_NOTES[c2][0] + 12)`
    - Step `6`: `to_choir(CHORD_NOTES[c2][1])`
  - `3: CHOIR_SWELL` — dramatic cathedral swell entering softly and crescendoing on step `0` at `to_choir(CHORD_NOTES[c1][2])` (steps `0..3`) and step `4` at `to_choir(CHORD_NOTES[c2][1])` (steps `4..7`) into deep stereo echo!

- **`LEAD_EXPR_B0..B3` (`bar[26 + beat] - 92` in `0..3`, beat `b in 0..3` covers eighth-note steps `2*b` and `2*b + 1`)**:
  - `0: STRAIGHT` — clean natural articulation.
  - `1: VIBRATO` — delayed ~6 Hz pitch vibrato (`±18 cents`, ramping in after 60 ms) on held/sustained notes in this beat.
  - `2: GRACE_RUN` — expressive 16th-note passing/grace ornament on the 2nd 16th of step `2*b` (halfway between step `2*b` and step `2*b+1`), stepping smoothly toward step `2*b+1`'s pitch (midpoint or diatonic upper neighbor `+2` semitones if holding)!
  - `3: SLIDE_SWELL` — smooth 16th-note legato pitch portamento sliding into step `2*b`'s pitch from the previous lead pitch (or `-2` semitones if after a rest) + gentle dynamic swell!

### 3.7 S-DSP 8-Voice Hardware Allocation & Pitch Table (`SDSP_PITCH[48]`, `0x0880..0x08DF`)

- `SDSP_PITCH[midi - 40] = int(round(440.0 * 2**((midi - 69)/12) * 64 * 4096 / 32000))` for `midi in 40..87` (64-sample periodic BRR instruments, `F_native = 500 Hz`).
- For the **128-sample Live AI BRR Voice** (`F_native = 250 Hz`), S-DSP hardware pitch is simply **`SDSP_PITCH[midi - 40] << 1`** (for `midi in 52..79`: `2,702..12,854 <= 16,383`, strictly valid 14-bit S-DSP pitch!).
- **Clean 8-Voice S-DSP Channel Map**:
  - `V0`: Lead Melody (with 16th-note `LEAD_EXPR` pitch/vol LFOs)
  - `V1`: Bassline
  - `V2, V3`: Chord / Arp Voices (note: on 3-note block chords `0x07`, `V2` plays `n0`, `V3` plays `n2`, and if `AI_VOICE_ROLE == OFF`, `V4` plays `n1`; when `AI_VOICE_ROLE != OFF`, `V4` is dedicated to the live SuperFX-synthesized AI Vocal/Formant BRR patch while `V2+V3` play the rich open chord dyad `n0 + n1`/`n2`!)
  - `V4`: **Live AI-Synthesized BRR Vocal Choir / Formant Voice** (streaming fresh 72-byte BRR directly into ARAM!)
  - `V5`: Kick Drum
  - `V6`: Snare / Tom / Rimshot
  - `V7`: Hi-Hat / Shaker / Crash

---

## 4. Engine B: Pure-Integer On-Chip SuperFX Formant/FM BRR Synthesizer

Given `timbre_id in 0..7` (`bar[4] - 28`) and `bar_idx >= 0`, the SuperFX executes `synth_ai_brr_patch(timbre_id, bar_idx) -> bytes[72]` in **`~0.002 s`** (`< 1` VBlank) using **strictly 16-bit integer arithmetic** (zero floating point, zero 32-bit multiplies, zero divisions!).

### 4.1 Formant Harmonic Table (`AI_FORMANT_HARM[8][8]` at `0x0100`, `BREATH_LFO[8]` at `0x0140`, `SIN128[128]` at `0x0180`)

Phase-balanced signed `int8` harmonic weights for `k = 1..8` (identical formant magnitudes `|w[k]|`, low crest factor → **`31.6–41.0 dB` decoded BRR SNR** with **zero loop drift**!):

| ID | Timbre Name | Formant / Acoustic Target | `k=1` | `k=2` | `k=3` | `k=4` | `k=5` | `k=6` | `k=7` | `k=8` |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `0` | `CHOIR_AAH` | JRPG "Aah" (`F1≈700Hz, F2≈1200Hz`) | `48` | `-72` | `96` | `-54` | `46` | `-18` | `8` | `-4` |
| `1` | `CHOIR_OOH` | Angelic "Ooh" (`F1≈320Hz, F2≈750Hz`) | `112` | `-44` | `54` | `-14` | `6` | `-2` | `0` | `0` |
| `2` | `CHOIR_EEH` | Crystalline "Eeh" (`F1≈300Hz, F2≈2200Hz`) | `104` | `-24` | `12` | `-8` | `14` | `-28` | `52` | `-42` |
| `3` | `CHOIR_OHH` | Cathedral "Ohh" (`F1≈450Hz, F2≈900Hz`) | `76` | `-98` | `66` | `-34` | `12` | `-4` | `2` | `0` |
| `4` | `GLASS_FM` | Shimmering FM bell/crystal | `96` | `14` | `-56` | `8` | `36` | `-6` | `-24` | `16` |
| `5` | `WARM_BRASS_SYN` | Lush poly-synth brass pad | `74` | `-82` | `60` | `-44` | `28` | `-18` | `10` | `-6` |
| `6` | `HOLLOW_FLUTE` | Woody resonant wind formant | `112` | `-12` | `46` | `-6` | `16` | `-2` | `6` | `0` |
| `7` | `CRYSTAL_ARP` | Sparkling harmonic overtone wave | `82` | `-58` | `40` | `-48` | `16` | `-32` | `14` | `-26` |

- `BREATH_LFO[8]` (`int8`): `[0, 2, 4, 2, 0, -2, -4, -2]`
- `SIN128[i]` (`int8`, `i = 0..127`): `clamp_i8(int(round(127.0 * math.sin(2.0 * math.pi * i / 128.0))))`

### 4.2 Exact Bit-Identical Synthesis & Sony BRR Encoding Algorithm

1. **Bar-Breathing Harmonic Weights (`w[0..7]`)**:
   ```python
   w[0] = AI_FORMANT_HARM[timbre_id][0]
   for j in range(1, 8):
       bw = AI_FORMANT_HARM[timbre_id][j]
       w[j] = clamp_i8(bw + BREATH_LFO[(bar_idx + j) & 7]) if bw != 0 else 0
   ```
2. **128-Sample Additive Formant Waveform (`pcm[0..127]` in `[-14336, +14336]`)**:
   ```python
   for i in range(128):
       acc = 0
       for j in range(8):
           acc += w[j] * SIN128[((j + 1) * i) & 127]
       s = acc >> 1
       pcm[i] = max(-14336, min(14336, s))
   ```
3. **8-Block Click-Free Sony S-DSP BRR Encoder (`72 bytes`)**:
   - **Block `b = 0` (Samples `0..15`, Filter 0 → 100% Stateless Click-Free Loop Entry!)**:
     - `peak = max(abs(pcm[i]) for i in range(16))`
     - Smallest `shift in 0..12` with `((7 << shift) >> 1) >= peak`.
     - `header = (shift << 4) | 0x02` (`filter=0, loop=1, end=0`).
     - For `m = 0..15`:
       - `q = (pcm[m] << 1)` if `shift == 0` else (`pcm[m]` if `shift == 1` else `(pcm[m] + (1 << (shift - 2))) >> (shift - 1)`)
       - `q = max(-8, min(7, q))`
       - `old1 = (q << shift) >> 1`
     - Pack `16` signed 4-bit nibbles `q & 0xF` (MSB nibble = even sample, LSB nibble = odd sample) into `8` bytes.
   - **Blocks `b = 1..7` (Samples `16*b .. 16*b+15`, Filter 1 with 16-bit L1 Shift Search → `> 31 dB` SNR!)**:
     - S-DSP Filter-1 predictor: `pred(old1) = old1 + ((-old1) >> 4)`.
     - Search `shift` ascending from `4` to `12` (`best_err = 0x7FFF`):
       - Start with `cur_old1 = prev_block_old1`, `err = 0`, `ok = True`.
       - For `m = 0..15`, `x = pcm[16*b + m]`:
         - `pred = cur_old1 + ((-cur_old1) >> 4)`
         - `diff = x - pred`
         - `q = max(-8, min(7, (diff + (1 << (shift - 2))) >> (shift - 1)))`
         - `dec = pred + ((q << shift) >> 1)`
         - If `dec < -16384 or dec > 16383`: `ok = False; break`
         - `err = min(0x7FFF, err + (abs(x - dec) >> 2))`
         - `cur_old1 = dec`
       - Strict `<` update: if `ok and err < best_err`: keep `(shift, nibs, cur_old1)`.
     - `header = (best_shift << 4) | (1 << 2) | 0x02 | (0x01 if b == 7 else 0x00)` (`filter=1, loop=1, end=(b==7)`).
     - Advance `prev_block_old1 = best_end_old1` and pack the `8` nibble bytes.

Because Block `0` uses `Filter 0`, when S-DSP loops from Block `7` (`END=1, LOOP=1`) back to Block `0`, `old1` is ignored on Block `0`, guaranteeing **bit-exact zero drift across infinite loops** and **zero clicks**!

---

## 5. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`, `0x0200`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`, `0x0300`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUTS[4][256]` (`uint8`, `0..31`, `0x0400..0x07FF`)**:
   For `t_idx, temp` in `[(0, 0.45), (1, 0.70), (2, 0.95), (3, 1.25)]`:
   `EXP_LUTS[t_idx][d] = round(31.0 * math.exp(-d / (16.0 * temp)))`, with `EXP_LUTS[t_idx][0] = 31`.

---

## 6. Engine A: Pure-Integer Persistent-State 1.58-Bit MinGRU (`L=2, D=64, D_ff=64`)

### 6.1 Uniform 1.58-Bit Ternary `scaled_dot_row` (`K = 64` Everywhere!)

Identical to `SMUS` v1 (`M * 16 + M + 2` bytes per `M × 64` block):
```python
acc = sum(w[m, k] * vec[k] for k in range(64))
val = (acc * mult_q15) >> 15
out = clamp_i8(val + bias_i8[m])
```

### 6.2 Forward Pass (`forward_layers(tok, h) -> x[64]`, `step_token(tok, h, lo, hi)`)

Identical to `SMUS` v1 across `L = 2` layers (`D = 64, D_ff = 64`), with `LM_HEAD` now `96 × 64` and evaluated strictly on `[lo..hi]` from `SLOT_BOUNDS[pos]`.

### 6.3 Infinite Persistent-State Streaming Protocol (`init_session`, `generate_bar`)

- **Session Initialization (`init_session(seed_u16)`)** — called ONCE on boot or explicit Reset (NEVER between bars!):
  - Zero `h[2][64]` (`128 B` persistent hidden state in Cart SRAM).
  - `rng = (seed_u16 ^ 0x9E37) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
- **Per-Bar Generation (`generate_bar(style_id, section_id, phrase_pos, temp_idx, h, rng) -> (bar_tokens[30], rng)`)**:
  1. **Bar Conditioning Step 0 (Prefix-Only)**: `forward_layers(96 + style_id, h)` (updates `h`, skips `LM_HEAD`, no LFSR step).
  2. **Bar Conditioning Step 1 (Prefix-Only)**: `forward_layers(104 + (section_id & 3), h)` (updates `h`, skips `LM_HEAD`, no LFSR step).
  3. Set `tok = 108 + (phrase_pos & 3)` (`BAR_IN_PHRASE_TOK`).
  4. Select `exp_lut = EXP_LUTS[temp_idx & 3]`.
  5. For `pos = 0..29`:
     - `(lo, hi) = SLOT_BOUNDS[pos]`.
     - Run `logits = step_token(tok, h, lo=lo, hi=hi)`.
     - **Top-8 Selection** strictly over `v = lo..hi` ascending (strict `>`, lower token ID wins ties; keeps `min(8, hi - lo + 1)` candidates).
     - `w[i] = exp_lut[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once (`lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`).
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - `bar_tokens[pos] = next_tok`; `tok = next_tok`.
  6. **Bar Tail State Commit**: `forward_layers(bar_tokens[29], h)` (commits final slot into persistent `h` so Bar `N+1` seamlessly continues!).
  7. Return `(bar_tokens, rng)`.
- **Macro-Arc Streaming Helper (`generate_stream`)**:
  For bar `bar_idx = 0, 1, 2, ...`:
  `arc_idx = bar_idx & 15`, `section_id = SONG_ARC_SECTION[arc_idx]`, `phrase_pos = SONG_ARC_POS[arc_idx]`.
  After generating `bar_tokens[0..29]`, SuperFX calls `synth_ai_brr_patch(bar_tokens[4] - 28, bar_idx)` to forge the live 72-byte BRR patch for Voice 4!

### 6.4 Exact Real-Time Compute Budget on 21.47 MHz SuperFX (GSU-2)

- Layer pass (`L = 2, D = 64, D_ff = 64`): `2 × 5 × 64 × 64 = 40,960` ternary MACs.
- Per bar: `33` layer passes (`2` prefix + `30` generation + `1` tail commit) = `1,351,680` MACs.
- Slot-sliced `LM_HEAD`: `456 × 64 = 29,184` MACs (`84%` reduction vs full `LM_HEAD`!).
- **Total Neural MACs/bar**: **`1,380,864` MACs/bar** (`~1.164 s/bar` at `1.186M` MACs/s on `bsnes`).
- **On-chip BRR Formant Synth**: `1,024` 8×8 `MULT`s + ~`2,000` 16-bit BRR encode ops = **`~0.002 s/bar`**.
- **Total Bar Budget**: **`~1.17 s/bar`** → **`33%` headroom at `136 BPM` (Boss), `41%` at `120 BPM` (Overworld), `55%` at `92 BPM` (Water)**!

---

## 7. `music_llm.bin` Binary Layout (`22,006 B = 0x55F6`, Single Bank `$41`)

### 7.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`SMUS` v2) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"SMUS"` |
| `0x04` | 1 | `uint8` | `version` | `2` |
| `0x05` | 1 | `uint8` | `n_layers` | `2` |
| `0x06` | 1 | `uint8` | `d_model` | `64` |
| `0x07` | 1 | `uint8` | `d_ff` | `64` |
| `0x08` | 1 | `uint8` | `vocab_size` | `112` |
| `0x09` | 1 | `uint8` | `m_out` | `96` |
| `0x0A` | 1 | `uint8` | `n_styles` | `8` |
| `0x0B` | 1 | `uint8` | `n_sections` | `4` |
| `0x0C` | 1 | `uint8` | `n_phrase_pos` | `4` |
| `0x0D` | 1 | `uint8` | `tokens_per_bar` | `30` |
| `0x0E` | 1 | `uint8` | `top_k` | `8` |
| `0x0F` | 1 | `uint8` | `n_temps` | `4` |
| `0x10` | 2 | `uint16` | `off_music_tables` | `0x0040` (`64`) |
| `0x12` | 2 | `uint16` | `off_luts` | `0x0200` (`512`) |
| `0x14` | 2 | `uint16` | `off_style_meta` | `0x0800` (`2,048`) |
| `0x16` | 2 | `uint16` | `off_emb` | `0x0900` (`2,304`) |
| `0x18` | 2 | `uint16` | `off_layers` | `0x2500` (`9,472`) |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0x4F94` (`20,372`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (bytes `0x1C..0x1D` zeroed) |
| `0x1E` | 2 | `uint16` | `total_bytes` | `0x55F6` (`22,006`) |
| `0x20` | 2 | `uint16` | `off_sdsp_pitch` | `0x0880` (`2,176`) |
| `0x22` | 2 | `uint16` | `off_slot_bounds` | `0x00C0` (`192`) |
| `0x24` | 2 | `uint16` | `off_formant_tables` | `0x0100` (`256`) |
| `0x26` | 2 | `uint16` | `off_sin128` | `0x0180` (`384`) |
| `0x28` | 2 | `uint16` | `off_song_arc` | `0x0148` (`328`) |
| `0x2A` | 1 | `uint8` | `midi_base` | `40` (`E2`) |
| `0x2B` | 1 | `uint8` | `n_pitches` | `48` (`MIDI 40..87`) |
| `0x2C` | 1 | `uint8` | `n_ai_timbres` | `8` |
| `0x2D` | 1 | `uint8` | `arc_len` | `16` |
| `0x2E` | 2 | `uint16` | `flags` | `0` |
| `0x30..0x3F` | 16 | `uint8[16]` | `reserved` | All `0` |

### 7.2 Section Map Summary

| Offset | End | Size | Contents |
|---:|---:|---:|---|
| `0x0000` | `0x0040` | `64 B` | Header (`SMUS` v2) |
| `0x0040` | `0x0070` | `48 B` | `CHORD_NOTES[16][3]` (`uint8` MIDI voiced JRPG chords) |
| `0x0070` | `0x00B0` | `64 B` | `ARP_PATTERNS[8][8]` (`uint8` voice trigger/hold/octave masks) |
| `0x00B0` | `0x00C0` | `16 B` | `DRUM_BEATS[8][2]` (`uint8` percussion bitmasks) |
| `0x00C0` | `0x00FC` | `60 B` | `SLOT_BOUNDS[30][2]` (`uint8` `(lo, hi)` per bar slot) |
| `0x00FC` | `0x0100` | `4 B` | Padding zeros |
| `0x0100` | `0x0140` | `64 B` | `AI_FORMANT_HARM[8][8]` (`int8` harmonic weights `k=1..8`) |
| `0x0140` | `0x0148` | `8 B` | `BREATH_LFO[8]` (`int8` bar-breathing LFO) |
| `0x0148` | `0x0158` | `16 B` | `SONG_ARC_SECTION[16]` (`uint8` 16-bar macro song sections) |
| `0x0158` | `0x0168` | `16 B` | `SONG_ARC_POS[16]` (`uint8` 16-bar phrase positions) |
| `0x0168` | `0x0178` | `16 B` | `CHORD_ROOT_PC[16]` (`uint8` chord bass root pitch class `0..11`) |
| `0x0178` | `0x0180` | `8 B` | Padding zeros |
| `0x0180` | `0x0200` | `128 B` | `SIN128[128]` (`int8` full-cycle sine LUT for BRR synth) |
| `0x0200` | `0x0300` | `256 B` | `SIGMOID_LUT[256]` (`uint8`, page-aligned) |
| `0x0300` | `0x0400` | `256 B` | `TANH_LUT[256]` (`int8`, page-aligned) |
| `0x0400` | `0x0800` | `1,024 B` | `EXP_LUTS[4][256]` (`uint8`, `T = 0.45, 0.70, 0.95, 1.25`) |
| `0x0800` | `0x0880` | `128 B` | `STYLE_META[8][16]` (BPM, Timer0, patches, echo, mix, BGR555 theme) |
| `0x0880` | `0x08E0` | `96 B` | `SDSP_PITCH[48]` (`uint16` LE 14-bit `VxPITCH` for MIDI `40..87`) |
| `0x08E0` | `0x08E4` | `4 B` | `DYN_VOL_SCALE[4]` (`[78, 98, 114, 127]`) |
| `0x08E4` | `0x0900` | `28 B` | Padding zeros |
| `0x0900` | `0x2500` | `7,168 B` | `EMB[112][64]` (`int8`, page-aligned) |
| `0x2500` | `0x4F94` | `10,900 B` | `LAYERS[2]` (`2 × 5,450 B`: `W_z, W_h, W_o, W_up, W_dn`) |
| `0x4F94` | `0x55F6` | `1,634 B` | `LM_HEAD` (`96 × 64` ternary block) |
| **Total** | **`0x55F6`** | **`22,006 B`** | Single-bank `music_llm.bin` (`21.5 KB`, zero bank crossings!) |
