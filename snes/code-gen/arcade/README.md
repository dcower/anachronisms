# Super FX² // AI Playable Micro-Game Maker

A bootable **1993 Super Nintendo + SuperFX (GSU-2)** cartridge ROM (`128 KB` LoROM, `64 KB` cart SRAM) that invents brand-new playable arcade games right on the cartridge—then lets you immediately play them at a locked **60 FPS** with real SNES hardware sprites.

Nothing is pre-generated or streamed from a host computer. Pick one of six arcade genres (`SHMUP`, `DODGER`, `CATCHER`, `ARENA`, `BREAKER`, or `RUNNER`) and press **A**: an on-chip **1.58-bit MinGRU language model** running on the 21.47 MHz SuperFX coprocessor streams 24–40 bytes of executable game-rule bytecode live onto the screen (~7–8 seconds on cycle-accurate `bsnes`). The moment the model emits `HALT`, the main 65C816 CPU compiles those rules into active controls, gravity, enemy AI, bullet emitters, collision triggers, and win/loss goals, and launches straight into a 60 FPS Mode 1 arcade game.

Press **X** at any time mid-game to pause and inspect the AI-written ruleset—every rule clause that has fired during your run lights up in green, with the most recently triggered rule marked by an arrow.

![Six AI-invented 60 FPS SNES micro-games running natively on cycle-accurate bsnes](rom/out/arcade_grid_bsnes.png)

![Live on-cartridge game-code generation, 60 FPS gameplay across all six genres, and the X-pause AI code inspector in bsnes](rom/out/arcade_showcase_bsnes.gif)

## Interactive Browser Demo

Open [`index.html`](index.html) over any local static server (for example `python3 -m http.server` from the repo root, then visit `/snes-ai-arcade/`) to run the pure-integer JavaScript port of both engines directly from [`ml/out/arcade_llm.bin`](ml/out/arcade_llm.bin):

- **Playable 60 FPS Handheld Deck**: Switch across all six arcade genres (`SHMUP`, `DODGER`, `CATCHER`, `ARENA`, `BREAKER`, `RUNNER`), step seeds or invent new games (`A`), play with keyboard (`Arrows`/`WASD`, `Space`/`Z`, `X`, `Enter`/`R`) or the clickable/touch SNES gamepad, or toggle **Auto-Bot** and **Scanlines**.
- **Live RPG Rules Inspector**: Displays the AI-written bytecode syntax-colored into readable rules (`MOVE`, `SPEED`, `HAZARD`, `GOAL`, `PALETTE`, `SCORING`) with live emerald `▶` highlights as rules trigger, plus an `X`-pause overlay inside the viewport.
- **Visual Pipeline & Assembly Walkthrough**: Explore the 4-stage synthesis-to-gameplay pipeline, scrub the Top-8 `EXP_LUT` token sampler, and step through verbatim excerpts from `rom/src/gsu_arcade.asm` and `rom/src/game_engine.asm`.

## Controls

| Button | Action |
| --- | --- |
| **D-Pad** | Move your ship, bot, paddle, or runner (`Up` also jumps in runner games) |
| **B / Y** | Primary action (shoot up, shoot right, auto-aim shot, dash, energy shield, or jump) |
| **A** | Invent and launch a brand-new micro-game (`seed + 1`) |
| **L / R** or **SELECT** | Switch genre (`SHMUP`, `DODGER`, `CATCHER`, `ARENA`, `BREAKER`, `RUNNER`) and invent a game |
| **X** | Pause mid-game and open the live **AI Game Rules Inspector** (green = fired rules, gold = rule clauses) |
| **START** | Restart the current AI-generated game from frame 0 |

Controller presses are latched at 60 Hz inside a WRAM NMI handler even while the SuperFX owns the cartridge bus, so switching genres or requesting a new game mid-generation responds immediately on the next token.

## How It Fits on 1993 Hardware

- **One 64 KB ROM bank for the entire AI**: All 1.58-bit ternary MinGRU weights (`L = 3, D = 96`, 80 game-rule opcodes + 6 genre tokens), four page-aligned math lookup tables (`SIGMOID`, `TANH`, `EXP`, `SIN`), and theme color tables pack into **48,080 bytes** inside a single SuperFX linear ROM bank (`$41`). Generation never crosses a ROM bank boundary, and all five SuperFX code blocks sit comfortably under the 512-byte GSU-2 instruction cache limit (`82–323 B` each).
- **Zero-float ternary inference on SuperFX**: Four ternary weights (`-1, 0, +1`) pack into each ROM byte LSB-first so zero weights skip cartridge SRAM reads completely. Row scaling uses hardware `FMULT; ROL`, the MinGRU hidden-state update uses single-cycle `UMULT` + `HIB`, and Top-8 sampling chooses the next game-rule opcode via a 16-bit Galois LFSR with zero division.
- **Locked 60 FPS Mode 1 + OAM gameplay on the 65C816**: Once the SuperFX finishes writing the bytecode into cartridge SRAM, the 3.58 MHz Ricoh 5A22 compiles it into an active configuration and steps the entire arcade engine in pure 16-bit fixed-point Q8.8 arithmetic—zero multiplication and zero division—driving hardware 16×16 and 8×8 4bpp OAM sprites, 6 scrolling Mode 1 arena themes (`STARS`, `GRID`, `SUNSET`, `MATRIX`, `CAVE`, `OCEAN`), 6 full 256-color palettes, particle bursts, and a 4-row incremental HUD bar DMA so even brick-breaker waves with 16 active entities and dozens of bullets stay locked at 60 FPS.
- **Auto-playtest-filtered training**: The on-cartridge model was trained with quantization-aware training on an auto-playtested corpus of micro-games filtered by a headless bot (keeping only responsive, visually lively, challenging games), achieving **100% valid syntax** and **99.2% bot-verified playable games** on unseen seeds—every one unique and novel.

## Building & Running

Requires [`asar`](https://github.com/RPGHacker/asar) and [`uv`](https://docs.astral.sh/uv/).

```bash
# Assemble snes_ai_arcade.sfc (128 KB) with 4bpp pixel-art sprites and trained ml/out/arcade_llm.bin
uv run --with pillow snes-ai-arcade/rom/build.py

# Run the cartridge verification suite on cycle-accurate bsnes and snes9x
uv run --with pillow --with numpy snes-ai-arcade/rom/verify_rom.py

# Regenerate the real bsnes showcase GIF and 6-genre collage PNG
uv run --with pillow --with numpy snes-ai-arcade/rom/tools/capture_showcase.py
```

Open `rom/out/snes_ai_arcade.sfc` in any accurate SuperFX-capable SNES emulator (`bsnes`, `Mesen`, `Ares`, `Snes9x`) or on real SNES hardware via an FXPAK PRO / SD2SNES flash cart.

## Directory Layout

- [`ml/`](ml/) — Auto-playtest-filtered micro-game corpus generator (`gen_corpus.py`), quantization-aware 1.58-bit MinGRU trainer (`train_arcade_llm.py`), pure-integer reference simulator & bot playtester (`ref_arcade.py`), binary spec (`SPEC.md`), and trained `out/arcade_llm.bin`.
- [`rom/src/main.asm`](rom/src/main.asm) — Ricoh 5A22 (65C816) Mode 1 PPU setup, 60 Hz WRAM joypad latch & SuperFX launcher, and live coding / 60 FPS play / `X` inspector state machine.
- [`rom/src/gsu_arcade.asm`](rom/src/gsu_arcade.asm) — SuperFX GSU-2 assembly for the 3-layer 1.58-bit MinGRU game-coding model.
- [`rom/src/game_engine.asm`](rom/src/game_engine.asm) — 65C816 bytecode compiler and deterministic 60 FPS Q8.8 fixed-point arcade physics, spawners, enemy AI, bullet emitters, and collision rules.
- [`rom/src/render_hud.asm`](rom/src/render_hud.asm) — Hardware OAM sprite renderer, 6 scrolling Mode 1 arena themes, live triggered-rule HUD flash bar, and syntax-highlighted `X` Code Inspector.
- [`rom/tools/gen_sprites.py`](rom/tools/gen_sprites.py) — Procedural 16-bit 4bpp pixel-art sprite, arena background, drop-shadow HUD font, and palette generator.
- [`rom/build.py`](rom/build.py), [`rom/verify_rom.py`](rom/verify_rom.py), & [`rom/tools/capture_showcase.py`](rom/tools/capture_showcase.py) — Reproducible ROM builder, I-cache audit, headless `bsnes`/`snes9x` verification suite, and showcase capture tool.

---

*Independent research & hobby project. Not affiliated with or endorsed by Nintendo. Super Nintendo Entertainment System (SNES) and Super FX are trademarks of Nintendo.*
