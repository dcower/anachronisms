# SUPER FX2 // AI SYMPHONY

A bootable **256 KB 1993 Super Nintendo (SNES) + SuperFX (GSU-2) + Sony SPC700/S-DSP** cartridge (`SMUS` v2) that composes, synthesizes, and performs infinite, non-repeating 5-track orchestral 16-bit music directly on console hardware. All three processors execute concurrently:

- **SuperFX GSU-2 (21.47 MHz)** runs two engines back-to-back ahead of every bar (`~1.15 s/bar` on `bsnes`): a pure-integer **2-layer `D=64` 1.58-bit MinGRU** (`22.0 KB` in single Bank `$41`) driving a **16-bar macro song arc** (`INTRO -> VERSE -> CHORUS -> VERSE -> BRIDGE -> CHORUS`) with persistent hidden state in cartridge SRAM, plus an **on-chip Formant / FM BRR Synthesizer** that generates a fresh 128-sample harmonic waveform and encodes it into **72 bytes of looping Sony S-DSP BRR** every bar.
- **Ricoh 5A22 / 65C816 (3.58 MHz)** loads the SPC700 driver and **37.7 KB multi-cycle SNES Soundfont** at boot, then runs its entire 60 FPS 5-track Mode 1 tracker HUD and IPC streamer out of Work RAM (`$7E:0200`) while SuperFX holds the cartridge bus (`RON=1, RAN=1`), delivering both each 30-token bar and its freshly forged 72-byte AI BRR patch to the audio subsystem before the downbeat.
- **Sony SPC700 + S-DSP (32 kHz)** performs all 8 hardware BRR voices through a warm 8-tap FIR stereo echo processor: expressive Lead with 16th-note grace runs, portamento pitch slides, and delayed vibrato LFO; voice-led Bass; stereo-panned multi-cycle Chords/Arpeggios; a double-buffered **Live AI BRR Vocal Choir / Counter-Voice** on Voice 4 (`SRCN 30/31` ping-pong); and 6-piece studio percussion.

![Live 3-CPU SNES AI Symphony Tracker Showcase on bsnes](rom/out/music_showcase_bsnes.gif)

*Captured directly from `snes_ai_music.sfc` running on `bsnes`: the glowing sprite playhead tracks Bar `N` across Lead, Live AI BRR Choir (`VOX`), Chords, Bass, and Drums while the SuperFX (`[G]` LED) composes Bar `N+1` and forges its 72-byte vocal timbre ahead of playback, smoothly morphing styles on live `L/R` controller presses without resetting the recurrent hidden state.*

![Four Musical Styles Running Natively on bsnes](rom/out/music_grid_bsnes.png)

*Four styles captured natively during `CHORUS` bars on `bsnes` (`OVERWORLD` 120 BPM, `BOSS` 136 BPM, `WATER` 92 BPM, and `STARLIGHT` 100 BPM), showing the active macro song section, 5-track dual-bar piano roll, live `AI BRR` vocal formant badge, 5-channel VU meters, active 16th-note lead articulation (`STR / VIB / GRC / SLD`), and per-style 15-bit BGR555 theme.*

## Hardware Audio Captures (`bsnes` S-DSP)

Recorded straight from the emulated Sony S-DSP stereo output of `snes_ai_music.sfc` on `bsnes` with no post-processing:

- [`rom/out/music_bsnes_overworld.wav`](rom/out/music_bsnes_overworld.wav) — Full 16-bar macro arc (`31.9 s`) of **OVERWORLD** (`120 BPM`, C Major, Multi-Cycle Pulse Lead + Finger Bass + Symphonic Strings + Live AI Choir).
- [`rom/out/music_bsnes_boss.wav`](rom/out/music_bsnes_boss.wav) — Full 16-bar macro arc (`28.2 s`) of **BOSS** (`136 BPM`, A Minor/Phrygian, Overdriven Guitar + Pick Bass + Marcato Strings, fastest tempo stress test).
- [`rom/out/music_bsnes_water.wav`](rom/out/music_bsnes_water.wav) — 12-bar macro arc (`31.5 s`) of **WATER** (`92 BPM`, D Dorian, Breath-Chiff Concert Flute + Sub Bass + Glassy Pad + Cathedral Echo + Live AI Choir).
- [`rom/out/music_bsnes_morph.wav`](rom/out/music_bsnes_morph.wav) — 12 continuous bars (`25.9 s`) morphing live from **OVERWORLD -> BOSS -> WATER** via real controller `R` presses with zero hidden-state reset.

## Three-CPU Parallel Architecture

| Processor | Clock / Memory | Role During Playback |
|---|---|---|
| **SuperFX GSU-2** (`rom/src/gsu_music.asm`) | 21.47 MHz · 64 KB SRAM + Bank `$41` | **Engine A** runs a 2-layer `D=64` 1.58-bit MinGRU + ReLU FFN (`22,006 B` single-bank weight pack, 10 I-cache blocks all `<= 319 / 512 B`) with persistent 128-byte hidden state `h[2][64]` in cartridge SRAM (`$70:0200`). **Engine B** synthesizes a 128-sample breathing vocal formant / FM waveform in pure 16-bit integer math and encodes 8 blocks (`72 B`) of click-free looping Sony BRR directly into SRAM. Combined bar time: `69` frames (`1.148 s`) on `bsnes`. |
| **Ricoh 5A22 (65C816)** (`rom/src/main.asm`, `render_hud.asm`) | 3.58 MHz · 128 KB WRAM + Bank `$42` | Boots the SPC700 via Sony IPL (`$2140–$2143`) and streams the `37,728 B` multi-cycle BRR Soundfont from Bank `$42` using a 3-byte-per-handshake bulk loader, then relocates its 60 FPS loop (`3,938 B`) into WRAM (`$7E:0200`) to drive the 5-track Mode 1 HUD, OAM playhead, joypad input, and double-buffered bar + 72-byte BRR IPC transfers while SuperFX owns the cartridge bus (`RON=1, RAN=1`). |
| **Sony SPC700 + S-DSP** (`rom/src/spc_driver.asm`) | 1.024 MHz / 32 kHz · 64 KB ARAM | Autonomous 8-voice sequencer (`2,860 B` native `arch spc700` driver) clocked at `250 Hz` by Timer 0. Drives multi-cycle attack+loop instruments (`30` static BRR instruments in `$1400..$A75F` + double-buffered `SRCN 30/31` live AI BRR slots at `$1300/$1380`), 16th-note lead grace runs, portamento slides, delayed 5.2 Hz pitch-proportional vibrato, cathedral choir swells, and warm 8-tap FIR stereo echo (`ESA=$D0`, 12 KB ring buffer). |

### Multi-Cycle SNES Soundfont & Live AI BRR Synthesis

- **30 Multi-Cycle Hardware Instruments (`37,728 B`, ARAM `$1400..$A75F`)**: Every pitched Lead (`SRCN 0..7`), Bass (`SRCN 8..15`), and Chord/Arp (`SRCN 16..23`) instrument pairs a `1,152–1,920`-sample acoustic attack transient (breath-chiff flute, Karplus-Strong harp/lute/pizzicato plucks, bowed strings swell, lip-buzz French horn flare, FM bell clang, palm-mute rock guitar pick, pipe-organ chiff) with a seamless exact-integer-period `512–768`-sample loop tail (`N_period = 64`, `F_native = 500 Hz`, zero loop drift via Filter-0 loop-entry blocks) plus 6 studio one-shot drums (`SRCN 24..29`: Kick, Snare, Closed Hat, Crash, Concert Tom, Rimshot/Shaker). Metadata is exported to [`rom/out/spc_soundfont_meta.json`](rom/out/spc_soundfont_meta.json) so the browser synth can decode the identical `spc_brr_data.bin` sample bank.
- **Double-Buffered Live AI Choir (`SRCN 30` @ `$1300`, `SRCN 31` @ `$1380`)**: Each bar selects one of 8 vocal/synth formants (`AAH`, `OOH`, `EEH`, `OHH`, `GLASS`, `BRASS`, `FLUTE`, `CRYS`) and an arrangement role (`OFF`, `HARM`, `CNTR`, `SWEL`). SuperFX synthesizes the 72-byte BRR patch on-chip and the 65C816 uploads it into the inactive ARAM slot in under `1 ms` so Voice 4 transitions smoothly on the downbeat without glitching a ringing note.

### Real-Time Infinite Streaming Budget (`bsnes`)

Each bar encodes 4 beats (8 eighth-note steps plus beat-level 16th-note expression) as 30 slot-bounded tokens preceded by a 3-token conditioning prefix (`<STYLE>`, `<SECTION>`, `<BAR_IN_PHRASE>`) and tail state commit (`1,380,864` ternary MACs/bar + live 72-byte BRR synthesis = `69` frames / `1.148 s` on `bsnes`):

| Style | Mode | Tempo | Bar Duration | SuperFX Compute (`bsnes`) | Real-Time Headroom |
|---|---|---:|---:|---:|---:|
| **OVERWORLD** | C Major | `120 BPM` | `1.98 s` | `1.15 s` (`69` frames) | `42.0%` |
| **BOSS** | A Min / Phrygian | `136 BPM` | `1.75 s` | `1.15 s` (`69` frames) | `34.3%` |
| **WATER** | D Dorian | `92 BPM` | `2.61 s` | `1.15 s` (`69` frames) | `56.1%` |
| **STARLIGHT** | F Lydian | `100 BPM` | `2.41 s` | `1.15 s` (`69` frames) | `52.4%` |
| **DUNGEON** | A Harmonic Minor | `104 BPM` | `2.31 s` | `1.15 s` (`69` frames) | `50.4%` |
| **FOREST** | G Major | `114 BPM` | `2.11 s` | `1.15 s` (`69` frames) | `45.7%` |
| **CYBER** | E Minor | `128 BPM` | `1.90 s` | `1.15 s` (`69` frames) | `39.5%` |
| **VICTORY** | C Major Fanfare | `126 BPM` | `1.93 s` | `1.15 s` (`69` frames) | `40.5%` |

## Controls

| SNES Button | Action |
|---|---|
| `L` / `R` | Morph smoothly to the previous / next musical style on the upcoming bar (zero hidden-state reset) |
| `Up` / `Down` | Cycle sampling temperature (`PUR` 0.45 / `BAL` 0.70 / `CRE` 0.95 / `WLD` 1.25) |
| `SELECT` | Cycle key transpose (`C`, `D`, `F`, `G`, `A`, `BB`) in real time |
| `Y` | Cycle 5-track mute/solo mix (`ALL`, `NDRM`, `NLD`, `VOX`, `CHDR`, `DRM`) |
| `X` | Cycle S-DSP hardware stereo echo (`STY` style preset / `CTH` cathedral / `OFF` dry) |
| `A` | Increment LFSR seed and start a fresh musical motif |
| `START` | Pause / resume playback cleanly |

## Interactive Browser Studio

Open [`index.html`](index.html) over a local HTTP server (`uv run -m http.server 8000 --directory snes-ai-music`) to run the same integer `SMUS` v2 MinGRU and live BRR synthesizer directly on `ml/out/music_llm.bin` and `rom/out/spc_brr_data.bin` in Web Audio.

## Repository Layout

- [`index.html`](index.html) + [`web/`](web/) — Standalone interactive browser studio (`music_engine.js`, `sdsp_synth.js`, `app.js`, `explainer.js`, `code_tour.js`, `styles.css`).
- [`ml/`](ml/) — Macro-arc symbolic symphony generator, 1.58-bit QAT MinGRU trainer, pure-integer reference engine (`ref_music.py`), `SMUS` v2 spec (`SPEC.md`), and exported single-bank weights (`out/music_llm.bin`, `22,006 B`).
- [`rom/`](rom/) — 65C816 WRAM engine (`src/main.asm`, `src/render_hud.asm`), SuperFX GSU-2 Engine A + Engine B BRR synth (`src/gsu_music.asm`), native Sony SPC700 driver (`src/spc_driver.asm`), multi-cycle Soundfont encoder (`tools/gen_brr.py`), Mode 1 tile generator (`tools/gen_hud.py`), libretro audio/video runner (`tools/snes_audio_runner.c`), 256 KB ROM builder (`build.py`), hardware verifier (`verify_rom.py`), showcase capturer (`tools/capture_showcase.py`), Soundfont metadata (`out/spc_soundfont_meta.json`), and bootable 256 KB cartridge (`out/snes_ai_music.sfc`).

## Building & Verifying

Requires [`asar`](https://github.com/RPGHacker/asar), `clang`, and [`uv`](https://docs.astral.sh/uv/):

```bash
# 1. Build the 256 KB 3-CPU SNES cartridge (rom/out/snes_ai_music.sfc + 37.7 KB Soundfont)
uv run --with numpy --with pillow snes-ai-music/rom/build.py

# 2. Compile the headless libretro audio/video test runner
clang -O2 -Wall -Wextra -o snes-ai-music/rom/tools/snes_audio_runner \
  snes-ai-music/rom/tools/snes_audio_runner.c -lm -ldl

# 3. Verify Engine A tokens/states, Engine B 72-byte BRR synthesis, 16-bar macro arcs, controls & stereo audio on bsnes & snes9x
uv run --with numpy --with pillow snes-ai-music/rom/verify_rom.py

# 4. Recapture bsnes showcase GIF, 4-panel HUD collage, and 4 stereo S-DSP WAV recordings
uv run --with numpy --with pillow snes-ai-music/rom/tools/capture_showcase.py
```

Load `snes-ai-music/rom/out/snes_ai_music.sfc` in `bsnes`, `Mesen`, `Ares`, `Snes9x`, or on original SNES hardware via FXPAK Pro.

## Disclaimer

This is an independent, non-commercial hobbyist research project and is not affiliated with, endorsed by, or sponsored by Nintendo Co., Ltd. or Sony Group Corporation. Super Nintendo Entertainment System, SNES, and SuperFX are trademarks or registered trademarks of Nintendo Co., Ltd. Sony and SPC700 are trademarks or registered trademarks of Sony Group Corporation.
