# SUPER FX2 // AI MUSIC

A bootable **128 KB 1993 Super Nintendo (SNES) + SuperFX (GSU-2) + Sony SPC700/S-DSP** cartridge that composes and performs infinite, non-repeating 4-track polyphonic 16-bit music directly on console hardware. All three processors run concurrently: the **21.47 MHz SuperFX** generates Bar `N+1` via a pure-integer **1.58-bit MinGRU** model (`~0.88 s/bar` on `bsnes`), the **3.58 MHz 65C816** executes out of Work RAM at 60 FPS to drive the scrolling Mode 1 tracker HUD and stream bars over `$2140–$2143` IPC, and the **Sony SPC700 + S-DSP** renders 8 voices of BRR-encoded hardware instruments through a stereo 8-tap FIR echo processor with zero underruns.

![Live 3-CPU SNES AI Music Tracker Showcase on bsnes](rom/out/music_showcase_bsnes.gif)

*Captured directly from `snes_ai_music.sfc` running on `bsnes`: the glowing playhead tracks Bar `N` in real time across Lead, Chords, Bass, and Drums while the SuperFX (`[G]` LED) composes Bar `N+1` ahead of playback and smoothly morphs styles on live `L/R` controller input without resetting the recurrent hidden state.*

![Four Musical Styles Running Natively on bsnes](rom/out/music_grid_bsnes.png)

*Four styles captured directly on `bsnes` (`OVERWORLD` 124 BPM, `BOSS` 140 BPM, `WATER` 96 BPM, and `STARLIGHT` 104 BPM), each with its own S-DSP BRR instrument patches, stereo FIR echo profile, and 15-bit BGR555 tracker theme.*

## Hardware Audio Captures (`bsnes` S-DSP)

Recorded straight from the emulated Sony S-DSP stereo output of `snes_ai_music.sfc` on `bsnes` with no post-processing:

- [`rom/out/music_bsnes_overworld.wav`](rom/out/music_bsnes_overworld.wav) — 8 continuous bars of **OVERWORLD** (`124 BPM`, C Major, Pulse Lead + Tri Bass + Strings).
- [`rom/out/music_bsnes_boss.wav`](rom/out/music_bsnes_boss.wav) — 8 continuous bars of **BOSS** (`140 BPM`, A Minor/Phrygian, Saw Guitar + Pick Bass + Power Strings, fastest tempo stress test).
- [`rom/out/music_bsnes_morph.wav`](rom/out/music_bsnes_morph.wav) — 12 continuous bars morphing live from **OVERWORLD -> BOSS -> WATER** via real controller `R` presses with zero hidden-state reset.

## Three-CPU Parallel Architecture

| Processor | Clock / Memory | Role During Playback |
|---|---|---|
| **SuperFX GSU-2** (`rom/src/gsu_music.asm`) | 21.47 MHz · 64 KB SRAM + Bank `$41` | Runs a 2-layer `D=64` 1.58-bit MinGRU + ReLU FFN (`20.2 KB` single-bank weight pack, 6 I-cache blocks all `<= 319 / 512 B`) with persistent 128-byte hidden state `h[2][64]` in cartridge SRAM (`$70:0200`). Composes each 24-token bar in `53` frames (`0.88 s`) ahead of playback. |
| **Ricoh 5A22 (65C816)** (`rom/src/main.asm`, `render_hud.asm`) | 3.58 MHz · 128 KB WRAM | Uploads the SPC700 driver and BRR instrument bank via the Sony IPL boot ROM protocol on power-on, then relocates its entire 60 FPS loop (`3,127 B`) into WRAM (`$7E:0200`) so it keeps rendering the Mode 1 piano roll, VU meters, smooth sprite playhead, and joypad controls while SuperFX owns the cartridge bus (`RON=1, RAN=1`). |
| **Sony SPC700 + S-DSP** (`rom/src/spc_driver.asm`) | 1.024 MHz / 32 kHz · 64 KB ARAM | Autonomous 8-voice sequencer (`1,713 B` native `arch spc700` driver) clocked by hardware Timer 0 (`250 Hz`). Decodes double-buffered bars across Voice 0 (Lead), Voice 1 (Bass), Voices 2–4 (3-voice Chord/Arp), and Voices 5–7 (Kick, Snare/Tom, Hi-Hat/Crash) using 29 encoded 9-byte BRR instruments (`5,976 B`) and hardware 8-tap FIR stereo echo (`ESA=$D0`, 12 KB ring buffer). |

### Real-Time Infinite Streaming Budget

Every bar encodes 4 beats (8 eighth-note steps) as 24 slot-bounded tokens (half-bar chords, arpeggio pattern, bar dynamics, 4 quarter-beat drum micro-patterns, 8 bass steps, and 8 lead steps) plus a 2-token bar conditioning prefix (`<STYLE>`, `<PHRASE_POS>`) and tail state commit on the final lead note. Because `LM_HEAD` only evaluates the active slot's token slice, each bar requires `1,092,352` ternary MACs (`~0.88 s` on cycle-accurate `bsnes`):

| Style | Mode | Tempo | Bar Duration | SuperFX Compute (`bsnes`) | Real-Time Headroom |
|---|---|---:|---:|---:|---:|
| **OVERWORLD** | C Major | `124 BPM` | `1.93 s` | `0.88 s` (`53` frames) | `54.3%` |
| **BOSS** | A Min / Phrygian | `140 BPM` | `1.71 s` | `0.88 s` (`53` frames) | `48.5%` |
| **WATER** | D Dorian | `96 BPM` | `2.50 s` | `0.88 s` (`53` frames) | `64.7%` |
| **STARLIGHT** | F Lydian | `104 BPM` | `2.30 s` | `0.88 s` (`53` frames) | `61.6%` |
| **DUNGEON** | A Harmonic Minor | `108 BPM` | `2.21 s` | `0.88 s` (`53` frames) | `60.2%` |
| **FOREST** | G Major | `118 BPM` | `2.05 s` | `0.88 s` (`53` frames) | `56.9%` |
| **CYBER** | E Minor | `132 BPM` | `1.83 s` | `0.88 s` (`53` frames) | `51.8%` |
| **VICTORY** | C Major Fanfare | `130 BPM` | `1.85 s` | `0.88 s` (`53` frames) | `52.3%` |

While the SPC700 plays Bar `N` from Buffer A, SuperFX composes Bar `N+1` in the first half of the bar and the 65C816 uploads the 32-byte packet to Buffer B in under 1 ms over `$2140–$2143`. On step 0 of the next bar, the SPC700 atomically flips buffers, updates tempo/patches/echo if the style changed, and frees Buffer A so the 65C816 immediately kicks SuperFX for Bar `N+2`. Across all 8 styles—including the 140 BPM `BOSS` stress test and 12-bar live style morphs—playback sustains zero buffer underruns on both `bsnes` and `snes9x`.

## Controls

| SNES Button | Action |
|---|---|
| `L` / `R` | Morph smoothly to the previous / next musical style on the upcoming bar (zero hidden-state reset) |
| `Up` / `Down` | Cycle sampling temperature (`PUR` 0.45 / `BAL` 0.70 / `CRE` 0.95 / `WLD` 1.25) |
| `SELECT` | Cycle key transpose (`C`, `D`, `F`, `G`, `A`, `Bb`) in real time |
| `Y` | Cycle track mute/solo mix (`ALL`, `NODRM`, `NOLAD`, `LD+BS`, `CH+DR`, `DRUMS`) |
| `X` | Cycle S-DSP hardware stereo echo (`STY` style preset / `CATH` cathedral / `OFF` dry) |
| `A` | Increment LFSR seed and start a fresh musical motif |
| `START` | Pause / resume playback cleanly |

## Interactive Browser Studio

Open [`index.html`](index.html) over a local HTTP server (`uv run -m http.server 8000 --directory snes-ai-music`) to run the same integer 1.58-bit MinGRU directly on `ml/out/music_llm.bin` with an interactive 8-voice Web Audio S-DSP synthesizer, live style morphing, 3-CPU timeline, hidden-state inspector, and assembly tour.

## Repository Layout

- [`index.html`](index.html) + [`web/`](web/) — Standalone interactive browser studio (`music_engine.js`, `sdsp_synth.js`, `app.js`, `explainer.js`, `code_tour.js`, `styles.css`).
- [`ml/`](ml/) — Symbolic corpus generator, 1.58-bit QAT MinGRU trainer, pure-integer reference engine (`ref_music.py`), spec (`SPEC.md`), and exported single-bank weights (`out/music_llm.bin`).
- [`rom/`](rom/) — 65C816 WRAM engine (`src/main.asm`, `src/render_hud.asm`), SuperFX GSU-2 MinGRU engine (`src/gsu_music.asm`), native Sony SPC700 driver (`src/spc_driver.asm`), BRR instrument encoder (`tools/gen_brr.py`), Mode 1 tile generator (`tools/gen_hud.py`), libretro audio/video runner (`tools/snes_audio_runner.c`), ROM builder (`build.py`), hardware verifier (`verify_rom.py`), showcase capturer (`tools/capture_showcase.py`), and bootable 128 KB cartridge (`out/snes_ai_music.sfc`).

## Building & Verifying

Requires [`asar`](https://github.com/RPGHacker/asar), `clang`, and [`uv`](https://docs.astral.sh/uv/):

```bash
# 1. Build the 128 KB 3-CPU SNES cartridge (rom/out/snes_ai_music.sfc)
uv run snes-ai-music/rom/build.py

# 2. Compile the headless libretro audio/video test runner
clang -O2 -Wall -Wextra -o snes-ai-music/rom/tools/snes_audio_runner \
  snes-ai-music/rom/tools/snes_audio_runner.c -lm -ldl

# 3. Verify token/state parity, zero-underrun streaming, controls, and stereo S-DSP audio on bsnes & snes9x
uv run --with numpy snes-ai-music/rom/verify_rom.py

# 4. Recapture bsnes showcase GIF, 4-panel collage, and stereo S-DSP WAV recordings
uv run --with pillow snes-ai-music/rom/tools/capture_showcase.py
```

Load `snes-ai-music/rom/out/snes_ai_music.sfc` in `bsnes`, `Mesen`, `Ares`, `Snes9x`, or on original SNES hardware via FXPAK Pro.

## Disclaimer

This is an independent, non-commercial hobbyist research project and is not affiliated with, endorsed by, or sponsored by Nintendo Co., Ltd. or Sony Group Corporation. Super Nintendo Entertainment System, SNES, and SuperFX are trademarks or registered trademarks of Nintendo Co., Ltd. Sony and SPC700 are trademarks or registered trademarks of Sony Group Corporation.
