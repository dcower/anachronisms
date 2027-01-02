# PICO AI SYMPHONY (`SMUS` v2)

A standalone **Raspberry Pi Pico (RP2040 / RP2350)** port of the **Infinite 5-Track AI Symphony (`SMUS` v2)** — running the exact bit-for-bit **2-layer `D=64` 1.58-bit MinGRU** (`22.0 KB`), on-chip **72-byte Sony BRR vocal formant synthesizer**, **30-instrument multi-cycle SNES soundfont** (`37.7 KB`), and a **32 kHz 8-voice Sony S-DSP software synthesizer with 8-tap FIR stereo echo** directly on bare-metal Pico hardware.

## Dual-Core Architecture

| Core | Role | Footprint & Timing |
|---|---|---|
| **Core 0** (`src/main_pico.c`, `src/smus_engine.c`, `src/grove_io.c`) | Runs **Engine A** (1.58-bit MinGRU, 1.38M ternary MACs/bar) + **Engine B** (128-sample vocal formant synth & 72-byte Sony BRR encoder) ahead of every bar, polls **Grove** buttons/rotary/I2C display, pulses the beat LED, and serves the **USB Serial** tracker console. | `~60–85 ms/bar` @ `128 MHz` (`>95%` real-time headroom even at 136 BPM Boss!) |
| **Core 1** (`src/sdsp_emu.c`, `src/audio_pwm.c` / `src/audio_i2s.c`) | Dedicated real-time **32 kHz 8-voice Sony S-DSP** mixer: decodes all 30 multi-cycle BRR instruments + double-buffered live AI BRR choir (`SRCN 30/31`), hardware 11-bit ADSR envelopes, 250 Hz 16th-note articulations (5.2 Hz vibrato, grace runs, portamento slides, choir swells), and 8-tap FIR stereo echo → chained ping-pong DMA. | `157 KB / 264 KB` SRAM · `125 KB / 2 MB` Flash · `0` audio glitches |

All model weights and BRR samples are generated directly from the canonical SNES artifacts in [`../../snes/music-gen/v2/`](../../snes/music-gen/v2/) via [`tools/gen_assets.py`](tools/gen_assets.py).

---

## Hardware Guide: What Do You Need?

The Raspberry Pi Pico has **no built-in DAC or speaker**, so you need an audio output path. Three ready-to-flash `.uf2` firmware builds are included so you can start immediately with a **Seeed Studio Grove Kit** and optionally upgrade to a $4 I2S DAC later.

### Option 1 — Zero Extra Hardware (Try Today with Pico + Grove Kit)

If your Grove kit includes a **Grove - Passive Buzzer** (standard in the *Grove Starter Kit for Raspberry Pi Pico*) or a **Grove - Speaker / Speaker Plus**:

1. Mount the Pico on the **Grove Shield for Pi Pico** (or wire `GP18`, `3V3`, `GND` directly).
2. Plug the **Grove Passive Buzzer** (or **Grove Speaker**) into port **`D18`** (`GP18`).
3. Flash **`pico_smus_pwm_mono.uf2`** (64 kHz ultrasonic 11-bit noise-shaped PWM).

> **Note:** A passive buzzer will play the full 8-voice polyphonic mix immediately so you can verify everything works, though piezos roll off bass below ~400 Hz and sound tinny. (Must be a *passive* buzzer, not an *active* single-tone buzzer.) A **Grove Speaker** sounds much fuller.

### Option 2 — Stereo Headphones / Powered Speakers over PWM (~$1–$2 in parts)

For warm, full-range stereo audio without buying a DAC board, wire a simple RC low-pass filter + DC-blocking cap from **`GP18` (Left)** and **`GP19` (Right)** to a 3.5 mm stereo jack (or powered computer speakers) and flash **`pico_smus_pwm_stereo.uf2`**:

```text
GP18 (Left)  ──[ 1 kΩ ]──┬──[ 10 µF + ]──> TRS Tip (Left)
                         │
                     [ 10 nF ]
                         │
                        GND ──────────────> TRS Sleeve (GND)

GP19 (Right) ──[ 1 kΩ ]──┬──[ 10 µF + ]──> TRS Ring (Right)
                         │
                     [ 10 nF ]
                         │
                        GND
```

*(The firmware uses 64 kHz 11-bit PWM with 1st-order error-diffusion noise shaping — the 1 kΩ + 10 nF RC filter cuts off around 16 kHz, cleanly removing the ultrasonic 64 kHz carrier.)*

### Option 3 — Best Sound Quality: I2S Stereo DAC (~$4–$6, Recommended Upgrade)

For crystal-clear, studio-grade 16-bit 32 kHz stereo output straight to headphones or speakers, grab any standard I2S breakout and flash **`pico_smus_i2s.uf2`**:

- **PCM5102A I2S DAC module (~$3–$5)** — Has a built-in 3.5 mm stereo headphone/line-out jack. Wire 3 signal pins + power:
  - `VIN / VCC` → `3V3` (or `VBUS` 5V depending on board)
  - `GND` → `GND` (also tie `SCK` to `GND` on purple PCM5102A boards so its internal PLL locks!)
  - `DIN` → **`GP2`**
  - `BCK` → **`GP3`**
  - `LCK / LRCK` → **`GP4`**
- **MAX98357A I2S Class-D Amp (~$4–$6)** + any `4Ω`/`8Ω` 3W speaker — Drives a small speaker loudly with no external amp (`DIN=GP2`, `BCLK=GP3`, `LRC=GP4`).
- **Pimoroni Pico Audio Pack (~$15)** — Snaps directly onto Pico headers; rebuild with `-DSMUS_I2S_DATA_PIN=9 -DSMUS_I2S_CLOCK_BASE=10` (or edit [`src/pico_config.h`](src/pico_config.h)).

---

## Grove Seeed Studio Kit Plug-and-Play Map

All Grove controls & displays are **optional and auto-detected** — none conflict with either PWM or I2S audio!

| Grove Shield Port | Pico GPIO | Module | Behavior |
|---|---|---|---|
| **`D18`** | `GP18` (`GP19`) | **Grove Passive Buzzer** or **Grove Speaker** | PWM Audio Output (`pico_smus_pwm_mono.uf2` or `pwm_stereo.uf2`) |
| **`D16`** | `GP16` | **Grove Button** | Short press: morph next Style · Double press: fresh LFSR seed · Long press (>650 ms): cycle Echo (`STY / CTH / DRY`) |
| **`D20`** | `GP20` | **Grove Button** *(optional 2nd)* | Short press: cycle Temperature (`PUR / BAL / CRE / WLD`) · Long press: Pause / Resume |
| **`A0`** | `GP26` (ADC0) | **Grove Rotary Angle Sensor** | Auto-detected at boot (floating pins ignored). Controls Sampling Temperature by default (switchable to Style or Volume via USB serial `'a'`) |
| **`I2C0`** or **`I2C1`** | `GP8/9` or `GP6/7` | **Grove 16×2 LCD** (`0x3E`, optional RGB `0x62`) **or** **Grove 0.96" OLED** (SSD1306 `0x3C`) | Auto-probed on both I2C buses at boot! Displays live Style, Section (`INT/VRS/CHR/BRG`), Chord, AI Vocal Timbre, BPM, and step playhead (RGB LCD tints backlight to each SNES style's theme color!) |
| *(Onboard)* | `GP25` | Pico LED | Pulses in sync with downbeats and percussion |

---

## USB Serial Interactive Console (Zero Extra Hardware)

Plug the Pico into your computer over USB and open a serial terminal (`screen /dev/ttyACM0 115200`, `minicom`, `tio`, or PuTTY) to see live bar-by-bar composition telemetry and control everything from your keyboard:

| Key | Action |
|---|---|
| `0`–`7` | Morph smoothly to style (`0=OVERWORLD, 1=BOSS, 2=WATER, 3=STARLIGHT, 4=DUNGEON, 5=FOREST, 6=CYBER, 7=VICTORY`) |
| `n` / `p` | Next / previous musical style (zero hidden-state reset) |
| `j` | Toggle **Auto-Radio Jukebox** (ON by default: boots with a hardware-random seed & style, and launches a fresh song in a new style every 16-bar arc) |
| `t` | Cycle sampling temperature (`PUR` 0.45 / `BAL` 0.70 / `CRE` 0.95 / `WLD` 1.25) |
| `e` | Cycle S-DSP stereo echo (`STYLE` / `CATHEDRAL` / `OFF`) |
| `k` | Cycle key transpose (`0, +2, +5, +7, -3, -2`) |
| `l` / `b` / `c` / `d` / `v` | Mute / unmute Lead, Bass, Chords, Drums, AI Vocal Choir |
| `r` | Increment LFSR seed and start a fresh musical motif |
| `Space` | Pause / resume |
| `+` / `-` | Master volume up / down |
| `a` | Cycle Grove Rotary (`A0`) role (`TEMP` / `STYLE` / `VOLUME`) |

---

## Flashing & Building

### Drag-and-Drop Flashing
1. Hold the **BOOTSEL** button on your Pi Pico while plugging in USB (it mounts as a `RPI-RP2` drive).
2. Drag and drop the `.uf2` matching your audio setup onto `RPI-RP2` (`pico_smus_pwm_mono.uf2`, `pico_smus_pwm_stereo.uf2`, or `pico_smus_i2s.uf2`).
3. It reboots immediately and starts composing & playing infinite 16-bit symphonies!

### Building from Source

Requires `arm-none-eabi-gcc`, `cmake`, `ninja` (or `make`), Python 3, and [`pico-sdk`](https://github.com/raspberrypi/pico-sdk):

```bash
export PICO_SDK_PATH=/path/to/pico-sdk

# Build all 3 firmware variants for Raspberry Pi Pico (RP2040):
cmake -G Ninja -B build -S pico/music-gen -DPICO_BOARD=pico
ninja -C build

# Or for Raspberry Pi Pico 2 (RP2350):
cmake -G Ninja -B build-pico2 -S pico/music-gen -DPICO_BOARD=pico2
ninja -C build-pico2
```

### Host Bit-Exact Verification & WAV Test

Verify that the C MinGRU engine, Engine B 72-byte BRR synthesizer, and 32 kHz S-DSP emulator match `snes/music-gen/v2/ml/out/golden_manifest.json` bit-for-bit on your host machine:

```bash
uv run --with numpy --with pillow pico/music-gen/tests/run_verify.py
```
