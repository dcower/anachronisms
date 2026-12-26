# WRONG DECADE — SPC700 Chiptracker ABI (`SPC_ABI.md`)

Owner: `@spc-sound`
Status: **LOCKED v1.3** (v7 Multi-Decade Motifs + `CHORDS_C`/`BASS_C`/`LEAD_C` + 4 Per-Act Synth Patches + LSD Audio Morph + 8-Ch Hardware S-DSP Telemetry)

---

## 1. Timing & Master Clock (Exact 150 BPM)

- **Timer 0:** `$FA = 20` (`8000 Hz / 20 = 400.000 Hz`, 2.5 ms/tick; 4-bit `$FD` holds 40 ms without overflow).
- **Speed 6 at 60 Hz:** 1 row (16th note) = 6 tracker ticks with Timer-0 durations `[7, 7, 6, 7, 7, 6]` = `40 × 2.5 ms = 100.000 ms` exact (`50.000 ms` exact at half-row tick 3 for 32nd-note stutters!).
  - 1 row = `0.100 s` (6 VBlanks)
  - 1 beat = `0.400 s` (24 VBlanks)
  - 1 bar = `1.600 s` (96 VBlanks, 16 rows)
  - Full song = `37.5 bars` = `600 rows` (Bars 1..37 + 8-row Bar 38 tail) = **`60.00 s`** (59.925 s at bsnes 32,040 Hz, matching 3,600 NTSC VBlanks within 24 ms).
- The SPC700 is the master clock; the 65C816 keys all timeline events strictly to `(bar, row)` read from `$2140–$2143`.

---

## 2. ARAM Memory Map (`$0000–$FFFF`, 64 KB)

| ARAM Range | Size | Contents |
| --- | ---: | --- |
| `$0000–$00EF` | 240 B | Zero Page driver state, 8 voice states, LFOs, FX, scratch |
| `$00F0–$00FF` | 16 B | SPC700 Hardware I/O |
| `$0100–$01FF` | 256 B | SPC700 Stack |
| `$0200–$0FFF` | ≤ 3.5 KB | Chiptracker driver (`spc/out/spc_driver.bin`, uploaded via Sony IPL) |
| `$1000–$17FF` | 2,048 B | Live Pattern Unit & Arrangement Buffer (details in §5) |
| `$1800–$18FF` | 256 B | S-DSP Sample Directory (`DIR = $18`, 64 × 4 B) |
| `$1900–$1BFF` | 768 B | Static Driver Tables (`SDSP_PITCH`, `ADSR_TBL`, `VIB_LUT`, `FIR_PRESETS`, `NOISE_TBL`) |
| `$1C00–$53FF` | ~10–14 KB | Pre-Emphasized Chip BRR Soundfont (`spc/out/spc_brr_data.bin`) |
| `$5400–$CFFF` | ~31 KB | Free headroom |
| `$D000–$FFFF` | 12 KB | S-DSP Stereo 8-Tap FIR Echo Ring Buffer (`ESA = $D0`, `EDL = 6`, 96 ms) |

### Boot Upload Sequence (~0.25 s total on 65C816)
1. Wait for `$2140 == $BBAA` (Sony IPL ready).
2. Upload `spc/out/spc_driver.bin` (~3.2 KB) → ARAM `$0200` via standard Sony IPL (`$CC` kick).
3. Jump IPL to `$0200` (`$2141 = $00`, `$2142/$2143 = $0200`).
4. Zero `$2140–$2143` on 65C816, then wait until `$2140 == $00` (driver initialized, S-DSP unmuted, echo cleared). Set `ipc_seq = 0`.
5. Upload `spc/out/spc_soundfont_pack.bin` (`DIR` + `Tables` + `BRR`, ~11.5 KB) → ARAM `$1800` via `CMD_UPLOAD_BULK` (`$06`), and upload `spc/out/spc_order_default.bin` (304 B) → ARAM `$1400` via `CMD_UPLOAD_BULK` (`$06`) (or pre-pack both).
   - Ready! Send `CMD_START` (`$01`) with `start_bar = 1` when Act 0 begins.

---

## 3. CPU ↔ SPC700 Port Protocol (`$2140–$2143`)

### 3.1 SPC → CPU Live Status & 8-Channel S-DSP Visualizer Telemetry (Non-Blocking 65C816 Reads)

The SPC700 updates `$F4–$F7` on every 60 Hz tick and every command completion. The 65C816 should double-read all 4 ports (`$2140–$2143`) until two consecutive reads match to prevent bus tearing.

**Ports `$2140` & `$2141` (100% UNCHANGED on every tick):**

| Port | Bits | Field | Encoding |
| --- | --- | --- | --- |
| **`$2140`** | `7..4` | `ack_seq` | Rolling 4-bit command/packet acknowledgement (`0..15`). Mirrors CPU `ipc_seq`. |
| **`$2140`** | `3..0` | `row` | Current 16th-note row within bar (`0..15`). Never clobbered! |
| **`$2141`** | `7..0` | `bar` | `0` = stopped/boot, `1..37` = Bars 1..37 (matches storyboard `b1..b37`), `38` = 2-beat tail (`r0..r7`), `$FF` = song finished. |

**Ports `$2142` & `$2143` (3-Phase 60 Hz Rotating Telemetry = 20.0 Hz refresh per packet!):**

Every 60 Hz tick publishes one self-describing 16-bit packet tagged by `$2142[7:6]` (cycling `phase = subtick % 3`: `0` on `subtick 0,3` + IPC acks; `1` on `subtick 1,4`; `2` on `subtick 2,5`). All 8 hardware S-DSP `VxENVX` registers (`$08..$78`) are peak-latched every 60 Hz tick (plus `KON`-latched to `7` so 22 ms hi-hats & 1-tick decrunch blips are never missed!), then cleared upon publish.

| Packet Type | `$2142[7:6]` | `$2142` (`P2`) | `$2143` (`P3`) | Refresh |
| --- | --- | --- | --- | --- |
| **SYNC** (`phase 0`) | `0x` (`bit 7 = 0`) | `[0:1] \| [snare_hit:1 (bit 6)] \| [kick_envx_6b:6 (bits 5..0, 0..63 = V4ENVX>>1, latched 63 on Kick KON)]` | `[lead_seq:2 (bits 7..6)] \| [lead_pitch:6 (bits 5..0: 0=rest, 1..63=MIDI-47)]` | **20 Hz** (always on row downbeat `subtick 0` & half-row `subtick 3`!) |
| **VIZ LO** (`phase 1`) | `10` (`$80`) | `[10:2] \| [V0_Lead:3 (bits 5..3)] \| [V1_EchoDbl:3 (bits 2..0)]` | `[00:2] \| [V2_Arp:3 (bits 5..3)] \| [V3_Bass:3 (bits 2..0)]` | **20 Hz** (`0..7` peak-latched real hardware `ENVX >> 4`) |
| **VIZ HI** (`phase 2`) | `11` (`$C0`) | `[11:2] \| [V4_Kick:3 (bits 5..3)] \| [V5_Snare:3 (bits 2..0)]` | `[00:2] \| [V6_Hats:3 (bits 5..3)] \| [V7_FXBlips:3 (bits 2..0)]` | **20 Hz** (`0..7` peak-latched real hardware `ENVX >> 4`) |

#### Minimal 65C816 NMI Unpack Reference (~35 bytes)
```asm
; After tear-free double-read of $2140..$2143 -> NMI_P0..NMI_P3:
    lda !NMI_P2
    bmi .viz_pkt
    ; SYNC packet (bit 7 == 0):
    and #$3F : asl a : sta !SPC_KICK_ENVX   ; 0..126 (same scale as v1.1!)
    lda !NMI_P2 : asl a : rol a : and #$01 : sta !SPC_SNARE_HIT
    lda !NMI_P3 : and #$3F : sta !SPC_LEAD_PITCH
    lda !NMI_P3 : rol a : rol a : rol a : and #$03 : sta !SPC_LEAD_SEQ
    bra .spc_done
.viz_pkt:
    ; VIZ packet (bit 7 == 1): bit 6 selects bank 0 (V0..V3) vs 4 (V4..V7)
    ldx #$00 : bit #$40 : beq .v_bank : ldx #$04
.v_bank:
    lda !NMI_P2 : lsr a : lsr a : lsr a : and #$07 : sta !VIZ_CH+0,x
    lda !NMI_P2 : and #$07                         : sta !VIZ_CH+1,x
    lda !NMI_P3 : lsr a : lsr a : lsr a : and #$07 : sta !VIZ_CH+2,x
    lda !NMI_P3 : and #$07                         : sta !VIZ_CH+3,x
.spc_done:
```

### 3.2 CPU → SPC700 Commands (Unified 4-Bit `ipc_seq` Handshake)

To send ANY packet:
1. Write payload bytes to `$2141`, `$2142`, `$2143` **first**.
2. Increment `ipc_seq = (ipc_seq + 1) & $0F`.
3. Write `(ipc_seq << 4) | cmd_id` to `$2140`.
4. Wait until `($2140 >> 4) == ipc_seq` (~15–30 µs).

| `cmd_id` | Name | `$2141` (`A1`) | `$2142` (`A2`) | `$2143` (`A3`) | Behavior |
| ---: | --- | --- | --- | --- | --- |
| `$01` | `CMD_START` | `start_bar` (`1..38`) | `cfg_flags` (`bit0`: PWM enable, default `1`) | `0` | Reset sequencer to `(start_bar, row=0)` and start playing! |
| `$02` | `CMD_BLIP` | `midi_note` (`48..100`) | `vol` (`0..127`, rec `88`) | `dur_ticks` (`1..6`, rec `2`) | Immediate V7 scale-pitched `PULSE_12` decrunch token blip! |
| `$03` | `CMD_STOP` | `mode` (`0`=hard stop, `1`=fade out) | `0` | `0` | Stop sequencer & silence voices. |
| `$04` | `CMD_SET_FIR` | `fir_mode` (`0`=FLAT, `1`=LOWPASS, `2`=SWEEP_UP, `$FF`=keep) | `echo_cfg` (`0`=NORM, `1`=DEEP, `2`=TAIL, `3`=DRY, `$FF`=keep) | `0` | Override S-DSP FIR filter / sweep and echo profile. |
| `$05` | `CMD_UPLOAD_UNIT` | `aram_dst_lo` | `aram_dst_hi` | `n_triplets` (`1..85`, ≤ 255 B) | Fast 3-B/handshake ARAM write for composed units (< 1.5 ms for 200 B). Auto-sets unit valid flag! |
| `$06` | `CMD_UPLOAD_BULK` | `aram_dst_lo` | `aram_dst_hi` | `0` | Multi-KB boot upload: next packet sends `triplets_lo` (`$2141`), `triplets_hi` (`$2142`), then `N` triplets of 3 B (`$2141–$2143`). |
| `$07` | `CMD_SET_CTRL` | `trans_offset` (signed int8, default `0`) | `voice_mask` (`$FF` = all 8 voices ON) | `0` | Global transpose offset & per-voice enable mask (QA/isolation). |

#### Bulk / Unit Triplet Loop (`CMD $05` and `CMD $06`)
After the command header is acknowledged (`($2140 >> 4) == ipc_seq`):
- For `CMD $06` only: send 1 extra handshake with `$2141 = triplets_lo`, `$2142 = triplets_hi`, `$2143 = 0`, `$2140 = (++ipc_seq << 4)`. Wait for `($2140 >> 4) == ipc_seq`.
- For each triplet `0 .. N-1`:
  - Write 3 data bytes to `$2141`, `$2142`, `$2143`.
  - Increment `ipc_seq = (ipc_seq + 1) & $0F`, write `(ipc_seq << 4)` to `$2140`.
  - Wait for `($2140 >> 4) == ipc_seq`.
- Note: if a unit size is not a multiple of 3, pad 1–2 trailing bytes (all unit slots in §5 have 2+ byte padding or safe alignment!).

---

## 4. Voice Allocation & Pre-Emphasized Chip BRR Soundfont

### 4.1 8-Voice Channel Map
| Voice | Role | Instrument / Behavior |
| ---: | --- | --- |
| **V0** | Lead | `PULSE_25` (SRCN 3) with 60 Hz PWM sweep (`PULSE_12..PULSE_50`), delayed vibrato (after 6 ticks, ~6 Hz), `1xx`/`2xx` slides, `3xx` portamento, `E9x` stutter. Slightly right-center (`L=95%, R=100%`). |
| **V1** | Fake Echo / Octave Double | Bars 1–23: automatic copy of V0 **3 rows late** at −6 dB, panned **R** (`L=35%, R=100%`). Bars 24–38 (`OCT_DBL`): real-time **+12 octave double** of V0 (or `COUNTER` line) panned **R**. |
| **V2** | Arp | `PULSE_12` (SRCN 1), 60 Hz `0xy` chord arpeggiator (`root → root+x → root+y` every tick = 20 Hz keygen chirp!), panned **L** (`L=100%, R=35%`). Sidechain-ducked −6 dB for 2 ticks on kick! |
| **V3** | Bass | `SLAP_BASS` (SRCN 11) / `SAW_64` (8) / `SINE_64` (10) in breakdown. 16th octave bounce, dead **center** (`L=100%, R=100%`). Sidechain-ducked −6 dB for 2 ticks on kick! |
| **V4** | Kick | `KICK_909` (SRCN 12), center (`L=100%, R=100%`). Live `V4ENVX` published to `$2142`. |
| **V5** | Snare | `SNARE_SNAP` (SRCN 13) + S-DSP hardware noise layer (preempts V6 noise clock on snare rows). |
| **V6** | Hats | S-DSP hardware noise (`NON` bit 6, high noise clock `FLG` `$1C–$1F`, ultra-tight ADSR). Yields cleanly to V5 snare noise on snare rows; also plays `OPEN_HAT` (SRCN 17) BRR on open-hat rows. |
| **V7** | FX / Blips | `CRASH_CYM` (14), `TOM_SWEEP` (15), `KEY_STAB` (16), hardware-noise risers (noise clock sweep `$08 → $1E`), and `CMD_BLIP` scale-pitched `PULSE_12` decrunch token blips! |

### 4.2 SRCN Soundfont Directory (`DIR = $18`, `$1800`)
| SRCN | Name | Samples | Loop | Native Period | Size | Notes |
| ---: | --- | ---: | --- | ---: | ---: | --- |
| `0..7` | `PULSE_06..PULSE_50` | 32 | 0 | 32 (1 kHz) | 8 × 18 B = 144 B | Pre-emphasized 6.25%..50% duty pulse waves (Filter 0 for clean SRCN-swap PWM) |
| `8` | `SAW_64` | 64 | 0 | 64 (500 Hz) | 36 B | Pre-emphasized chip sawtooth |
| `9` | `TRI_64` | 64 | 0 | 64 (500 Hz) | 36 B | Crunchy NES-style triangle |
| `10` | `SINE_64` | 64 | 0 | 64 (500 Hz) | 36 B | Clean sub-sine (Act III breakdown) |
| `11` | `SLAP_BASS` | 640 | 576 | 64 (500 Hz) | 360 B | Slap/pluck transient → pre-emphasized saw loop |
| `12` | `KICK_909` | 2,048 | — | 32 kHz | 1,152 B | Pitch-swept 909/C64 kick + punch click |
| `13` | `SNARE_SNAP` | 2,688 | — | 32 kHz | 1,512 B | Tight snare body + pre-emphasized snap |
| `14` | `CRASH_CYM` | 5,376 | — | 16 kHz | 3,024 B | Bright shimmering crash cymbal |
| `15` | `TOM_SWEEP` | 1,408 | — | 32 kHz | 792 B | Pitch-swept electronic tom (pitched hi/mid/lo) |
| `16` | `KEY_STAB` | 3,584 | — | 24 kHz | 2,016 B | Bright chip minor chord stab (b24 & b37) |
| `17` | `OPEN_HAT` | 2,048 | — | 24 kHz | 1,152 B | Metallic open hi-hat (B-section off-beats) |
| **Total** | | | | | **10,260 B** | (~10.0 KB BRR; total pack w/ DIR+Tables = ~11.0 KB) |

---

## 5. Live Pattern Unit Buffer Layout (`$1000–$17FF`, 2,048 B)

All composed units from MinGRU (detokenized by 65C816/GSU) are uploaded directly to their fixed ARAM slots via `CMD_UPLOAD_UNIT` (`$05`). Every slot is padded to a multiple of 3 bytes (≥ 18 B alignment) so 3-byte triplet uploads never overwrite adjacent slots.

| Unit Slot | ARAM Addr | Size | Triplets | Valid Bit | Format |
| --- | --- | ---: | ---: | ---: | --- |
| `CHORDS_A` | `$1000` | 16 B (+2 pad) | 6 | bit 0 | 8 half-bars × `(root_midi, arp_xy)` (e.g. `57, $37` = Am) |
| `CHORDS_B` | `$1012` | 16 B (+2 pad) | 6 | bit 1 | 8 half-bars × `(root_midi, arp_xy)` |
| `ARP_CFG` | `$1024` | 3 B | 1 | — | `[arp_style_A, arp_style_B, reserved]` (`0`=16th gate, `1`=8th gate, `2`=sustained) |
| `UNIT_VALID` | `$1030` | 2 B | — | — | Driver-maintained bitmask; missing B/A′/Outro units automatically fall back to A counterparts! |
| `BASS_A` | `$1040` | 64 B (+2 pad) | 22 | bit 2 | 64 rows × 1 B (`$00`=HOLD, `$01`=REST, `$20..$7F`=MIDI, `bit7`=accent) |
| `BASS_B` | `$1084` | 64 B (+2 pad) | 22 | bit 3 | 64 rows × 1 B (fallback → `BASS_A` if not uploaded) |
| `DRUMS_A` | `$10C8` | 64 B (+2 pad) | 22 | bit 4 | 64 rows × 1 B bitmask (see §5.1) |
| `DRUMS_B` | `$110C` | 64 B (+2 pad) | 22 | bit 5 | 64 rows × 1 B bitmask (fallback → `DRUMS_A`) |
| `DRUMS_FILL` | `$1150` | 16 B (+2 pad) | 6 | bit 6 | 16 rows × 1 B bitmask |
| `LEAD_A` | `$1180` | 128 B (+1 pad) | 43 | bit 7 | 64 rows × `(note, fx)` (see §5.2) |
| `LEAD_B` | `$1204` | 128 B (+1 pad) | 43 | bit 8 | 64 rows × `(note, fx)` (fallback → `LEAD_A`) |
| `LEAD_AP` / `LEAD_LSD` | `$1288` | 128 B (+1 pad) | 43 | bit 9 | 64 rows × `(note, fx)` (Act IV `b24–27` 128-D `h(α)` LSD interpolated 4-bar lead!) |
| `COUNTER` | `$130C` | 64 B (+2 pad) | 22 | bit 10 | 32 rows × `(note, fx)` (optional 2-bar countermelody) |
| `OUTRO` | `$1350` | 128 B (+1 pad) | 43 | bit 11 | 64 rows × `(note, fx)` (4-bar GSU-composed finale, Bars 32–35 + b36 reprise) |
| `CHORDS_OUTRO` | `$13D4` | 16 B (+2 pad) | 6 | bit 12 | 8 half-bars × `(root_midi, arp_xy)` (unit `2`, fallback → `CHORDS_A`) |
| `CHORDS_C` | `$1540` | 16 B (+2 pad) | 6 | bit 13 | 8 half-bars × `(root_midi, arp_xy)` (Act III `2029` T-800, unit `3`, fallback → `CHORDS_A`) |
| `BASS_C` | `$1554` | 64 B (+2 pad) | 22 | bit 14 | 64 rows × 1 B (Act III `2029` T-800 dark bass, unit `3`, fallback → `BASS_A`) |
| `LEAD_C` | `$1598` | 128 B (+1 pad) | 43 | bit 15 | 64 rows × `(note, fx)` (Act III `2029` T-800 cyber-industrial lead, unit `5`, fallback → `LEAD_A`) |
| `BAR_ORDER` | **`$1620`** | **360 B (exact)** | **120** | — | **v9: 45 bars × 8 B arrangement table (Bars 1..45, `44.5 bars = 71.20 s` @ 150 BPM!)** |

### 5.1 Drum Row Bitmask (`DRUMS_A`, `DRUMS_B`, `DRUMS_FILL`)
- `bit 0` (`$01`): Kick (`KICK_909`, V4; triggers −6 dB sidechain duck on Bass & Arp for 2 ticks)
- `bit 1` (`$02`): Snare (`SNARE_SNAP` + HW noise, V5; preempts V6 noise hat on this row)
- `bit 2` (`$04`): Closed Hat (HW noise, V6)
- `bit 3` (`$08`): Open Hat (`OPEN_HAT`, V6)
- `bit 4` (`$10`): Crash (`CRASH_CYM`, V7)
- `bit 5` (`$20`): Tom High (`TOM_SWEEP` @ `$1300`, V7)
- `bit 6` (`$40`): Tom Mid (`TOM_SWEEP` @ `$0E00`, V7)
- `bit 7` (`$80`): Tom Low (`TOM_SWEEP` @ `$0A00`, V7)

### 5.2 Lead Row Format (`(note, fx)`, 2 bytes/row)
- `note`: `$00` = HOLD, `$01` = REST (KOFF), `$20..$7F` = MIDI note (32..127; e.g. A4=69, E6=88).
- `fx`:
  - `$00`: Default (PWM sweep + delayed vibrato after 6 ticks)
  - `$11..$1F`: `1xx` Pitch Slide Up (`x × 8` S-DSP pitch units/tick)
  - `$21..$2F`: `2xx` Pitch Slide Down (`x × 8` S-DSP pitch units/tick)
  - `$31..$3F`: `3xx` Tone Portamento to `note` at speed `x` (legato, no KOFF/KON)
  - `$41..$4F`: `4xy` Immediate Vibrato (depth `x`)
  - `$91..$9F`: `E9x` Retrigger every `x` ticks (`$92` = ticks 0,2,4; `$93` = ticks 0,3)
  - `$C0..$CF`: `Cxx` Volume (`x × 8`)
  - `$D1..$D5`: `EDx` Note Delay by `x` ticks
  - `$E1..$E5`: `ECx` Note Cut after `x` ticks
  - `$F0..$F7`: Force Pulse Duty SRCN (`0..7` = 6.25%..50%)

---

## 6. S-DSP FIR Filter Presets, Per-Row Sweeps & v9 Double-Reveal Mechanics
- `FIR_FLAT` (`0`): `[127, 0, 0, 0, 0, 0, 0, 0]` (`MVOL=$40`, crisp bright chiptune slapback)
- `FIR_LOWPASS` (`1`): `[10, 20, 32, 36, 20, 8, 1, 0]` (`MVOL=$20` + `ECHO_DEEP`, flat-2D stillness `b3` & velvet Twist Break `b23–29`)
- `FIR_SWEEP_UP` (`2`): 16-step glide from step 4 → `FIR_FLAT` (`MVOL=$31..$40`, Bar 5 Dolly-Zoom surge & Bar 19 `2029` T-800 `Am→Dm` arrival!)
- `FIR_KEEP` (`3`): preserve current FIR & MVOL
- `FIR_SWEEP_DOWN` (`4`): 16-step glide from `FIR_FLAT` → `FIR_LOWPASS` (`MVOL=$40..$22`, Bar 2 flat-2D ease-in & Bar 22 MRI laser scan gliding into Bar 23 Twist Break!)
- **Bar 29 `r8..15` (`0.8 s` Anechoic Vacuum):** Driver automatically cuts all voices + zeros `MVOL`/`EVOL` (`SetMvolEcho(0)` + `KOFF $FF`) on `b29 r8`, restoring cleanly on `b30 r0`!
- **Bar 30 (`OH SHIT` Slam + Acid Riser):** `r0..7` colossal `CRASH + Am KEY_STAB + KICK + LOW TOM + SAW_64 A2 growl drone`; `r8..14` accelerating snare roll + rising `A2→A5` Am hyperspace arp + hardware noise riser; `r15` breath → `b31.0` `+2 Bm` `LEAD_LSD` explosion!
- **`!BAR_PATCH[45]` @ `$1B40`:** 5 synth banks (`$00`=1975 Analog PWM, `$10`=1994 Bright Arcade, `$20`=2029 T-800 `SAW_64`, `$30`=LSD 30 Hz Acid PWM, `$40`=Soft Velvet `TRI_64` for `b2–3` & `b23–29`!).
