# PICO CHQ2-S — 806K-Parameter Polyphonic Chiptune Transformer on Raspberry Pi Pico

A bare-metal dual-core **Raspberry Pi Pico (RP2040 / RP2350)** port of your GRPO RL-tuned **CHQ2-S** polyphonic chiptune Transformer ([`chiptune_chq2_s.bin`](../../snes/demos/wrong-decade/chiptune/chiptune_chq2_s.bin), trained on 4,294 real XM/MOD + NES-MDB songs) paired with the **18-instrument `WRONG DECADE` Chip BRR Soundfont** and 8-mode Keygen Arpeggiator.

## Architecture & Real-Time Engineering

| Subsystem | Implementation | Budget on RP2040 (`256 MHz` @ `1.20V`) |
|---|---|---|
| **Core 0 — CHQ2-S Transformer** (`src/chq2_engine.c`) | 4-layer `D=128`, 4-head RoPE + SwiGLU Transformer (`806,016` params, quantized per-row to **2-row SWAR INT4** — `390 KB` weights, `0.9980` cosine similarity & exact top-1 match vs FP32 JS). An SRAM-resident Thumb-1 SWAR kernel streams weights continuously through RP2040's hardware **`XIP_STREAM` FIFO** (bypassing XIP cache so `chq2_forward_step` stays hot in cache) while computing **2 rows per single-cycle `muls`** (`~3.75 cyc/MAC`, saturating QSPI Flash bandwidth). 176-token INT8 KV cache, Q14 RoPE LUT, fast `exp`/`SiLU` LUTs. | `563 KB / 2 MB` Flash · `250 KB / 264 KB` SRAM · `~1.3 s/bar` (`132 BPM` bar = `1.82 s`) |
| **Core 0 — Adaptive 4-Bar Ring & Auto-Radio** (`src/main_pico.c`) | Pre-buffers 3 bars (~5.5 s) at boot and keeps up to 4 bars (~7.3 s) ahead of Core 1 with non-stalling KV compaction (fast 4-token prompt replay `~70 ms` between bars; pins Hook A motif on 4-bar phrase boundaries when queue ≥ 3). Boots with hardware ROSC RNG (`get_rand_32()`) and launches a fresh song across `KEYGEN` / `NES` / `DEMO` × `MINOR` / `MAJOR` every 32-bar arc. | `0` underruns |
| **Core 1 — 100% SRAM 32 kHz 10-Voice Chip Synth** (`src/chip_synth.c`) | Entire 18-instrument `WRONG DECADE` BRR soundfont (`20 KB`: 12 pitched waves as `int16_t` + 6 drums as `int8_t`), lookup tables, mixer, and DMA/PWM/I2S loops live **100% in SRAM** (`__not_in_flash_func`), making zero Flash reads during playback so Core 0 owns 100% of the QSPI bus. 16th-note 6-tick tracker, 8-mode Keygen Arpeggiator (`TRILL_16`, `TRILL_8`, `MEL_UP`, `MEL_UPDN`, `OCT_BNC`, `CHORD_8`, `SHIMMER`), vibrato/slide/cut/retrig FX, 15-bit LFSR noise drums, kick sidechain ducking, breakdown lowpass, and stereo echo. | `12-bit 64 kHz` noise-shaped PWM or exact `16-bit 32 kHz` PIO I2S (`clkdiv = 125.0`) |

## Ready-to-Flash Firmware (`pico/chiptune/out/`)

| Firmware | Audio Hardware |
|---|---|
| [`out/pico_chq2_pwm_mono.uf2`](out/pico_chq2_pwm_mono.uf2) | **Grove Passive Buzzer** or **Grove Speaker** plugged straight into **`D18`** (`GP18`) |
| [`out/pico_chq2_pwm_stereo.uf2`](out/pico_chq2_pwm_stereo.uf2) | **Stereo RC-filtered PWM** on **`GP18` (Left)** + **`GP19` (Right)** to headphones / speakers |
| [`out/pico_chq2_i2s.uf2`](out/pico_chq2_i2s.uf2) | **16-bit Stereo I2S DAC** (**PCM5102A** / **MAX98357A**) on `DIN=GP2`, `BCK=GP3`, `LRCK=GP4` |

Flash via `picotool` (works even when macOS blocks USB drives):
```bash
picotool load -v -x pico/chiptune/out/pico_chq2_pwm_mono.uf2
```

## Grove Seeed Studio Kit & USB Serial Controls

Uses the exact same Grove Shield pinout as [`pico/music-gen/`](../music-gen/):
- **`D18` (`GP18`)**: Grove Passive Buzzer / Grove Speaker (PWM audio)
- **`D16` (`GP16`)**: Grove Button — Short: next style (`KEYGEN → NES → DEMO`) · Double: new random song · Long: cycle echo (`SLAPBACK / DEEP / DRY`)
- **`D20` (`GP20`)**: Optional 2nd Grove Button — Short: cycle temp (`PUR / BAL / CRE / WLD`) · Long: Pause / Resume
- **`A0` (`GP26`)**: Grove Rotary Angle Sensor — Auto-detected; controls Temp (switchable to BPM or Volume via USB serial `'o'`)
- **`I2C0` (`GP8/9`) or `I2C1` (`GP6/7`)**: Auto-detected Grove 16×2 LCD / RGB LCD or Grove 0.96" SSD1306 OLED
- **USB Serial (`115200` baud)**: Live bar telemetry (`gen_ms`, `tokens`, queue depth `Q=x/4`, underruns `ur`) + keyboard controls:
  - `0`=`KEYGEN`, `1`=`NES`, `2`=`DEMO`, `m`=Minor/Major, `j`=Toggle Auto-Radio, `t`=Temp, `e`=Echo, `b`/`B`=BPM -/+, `k`=Transpose, `l/h/a/s/d`=Mute Lead/Harm/Arp/Bass/Drums, `r`=New Song, `Space`=Pause, `+/-`=Volume, `o`=Rotary mode.

## Building & Host Verification

```bash
# Verify INT8 C engine parity against FP32 Node.js reference & render 32 kHz stereo WAVs
python3 pico/chiptune/tests/run_verify.py

# Rebuild all 3 Pi Pico .uf2 images
python3 pico/chiptune/tools/build_uf2.py --sdk /path/to/pico-sdk
```
