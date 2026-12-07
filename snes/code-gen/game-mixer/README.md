# SUPER FX2 // AI GAME MIXER (`snes-game-mixer`)

A bootable **128 KB 1993 Super Nintendo (SNES) + SuperFX (GSU-2 @ 21.47 MHz)** cartridge (`rom/out/snes_game_mixer.sfc`) running an on-chip **1.58-bit MinGRU language model** that fuses any combination of **up to 3 classic mini-games + a twist** (`1,008` total combinations across `6 × 6 × 7 × 4` slots) into:

1. **Custom Procedural 16×16 4bpp SNES OAM Sprites & Blended Palettes** (`HERO`, `ENEMY`, `HAZARD`, `PICKUP`), rasterized live by the SuperFX into Cart SRAM and DMA-uploaded directly into SNES OBJ VRAM, and
2. **Playable 60.0 FPS Multi-Mechanic Game Bytecode**, compiled and executed natively on the 3.58 MHz 65C816 in Mode 1 + OAM.

![Real bsnes showcase — Live AI Art Forge, 60 FPS OOD mashups, Code + Art Inspector & 4-Slot Mixer Bar](rom/out/mixer_showcase_bsnes.gif)

![6 Strictly Held-Out OOD Mashups captured live on cycle-accurate bsnes](rom/out/mixer_grid_bsnes.png)

## How It Works

### 4-Slot Combinatorial Game Mixer (`1,008` Mashups, `656` Strictly Held-Out `[OOD]`)
- **Slot 1 (`GAME A`)**: `SPACE`, `FLAPPY`, `BRICK`, `SNAKE`, `FROGGER`, `ASTEROID`
- **Slot 2 (`GAME B`)**: `SPACE`, `FLAPPY`, `BRICK`, `SNAKE`, `FROGGER`, `ASTEROID`
- **Slot 3 (`GAME C`)**: `NONE`, `SPACE`, `FLAPPY`, `BRICK`, `SNAKE`, `FROGGER`, `ASTEROID`
- **Slot 4 (`TWIST`)**: `CLASSIC`, `LOW-GRAV`, `TURBO`, `CHAOS`

Only `352` combinations appear in training (`38,976` playtested programs); the remaining **`656` combinations (`65.1%`)** — including 12 complete 2-game pairs (`FLAPPY+SPACE`, `SNAKE+FROGGER`, `BRICK+SPACE`, `FLAPPY+BRICK`, `SPACE+SNAKE`, etc.) and `608` 3-game triples (`FLAPPY+SPACE+BRICK`, `SNAKE+FROGGER+SPACE`, `BRICK+ASTEROID+FLAPPY`, `SPACE+SNAKE+FROGGER`, etc.) — are strictly held out (`0` training overlap). A 126-byte `OOD_MASK` embedded in Bank `$41` lights up the **`[OOD MASHUP]`** badge on the SNES screen whenever a held-out combination is selected.

### Dual-Processor Cartridge Architecture (`128 KB` LoROM, `64 KB` SRAM)
- **Bank `$41` (`mixer_llm.bin`, `54,920 B = 0xD688`, `CRC16 = 0x66CE`)**: Single 64 KB linear SuperFX bank holding `OOD_MASK[126]`, curated `OOD_SHOWCASE[16][4]`, page-aligned `SIGMOID/TANH/EXP/SIN` LUTs, `PAL_RAMPS` (`BG_RAMP[6][8]` + `OBJ_RAMP[6][4]` in SNES `BGR555`), `ART_PARTS[36][64]` (`16×16` 2bpp modular pixel-art stamps), `EMB[127][96]`, 3-layer 1.58-bit MinGRU weights (`L=3, D=96, D_ff=96`), and `LM_HEAD[104][96]`. Zero bank crossings during generation or sprite forging.
- **SuperFX GSU-2 Engine A (`rom/src/gsu_mixer.asm`, 8 I-cache blocks, max `370 / 512 B`)**:
  - 3-token prompt prefill (`GAME_A -> GAME_B -> GAME_C`) + autoregressive token generation from `TWIST` using uniform 1.58-bit ternary `FMULT; ROL` matvecs and Top-8 `EXP_LUT` + 16-bit Galois LFSR sampling.
  - **Live AI Art Forge**: Interprets Part 1 opcodes (`0..59`) to layer modular 2bpp parts onto four `16×16` chunky SRAM canvases (`$70:0800..$70:0BFF`), applies a single-pass 4-neighbor 1px dark ink outline, and packs exact `4 × 128 B = 512 B` SNES 4bpp planar OBJ tiles into `$70:0600..$70:07FF` for live VBlank DMA to OBJ VRAM `$4000`.
- **65C816 Engine B (`rom/src/game_engine.asm`, `rom/src/render_hud.asm`)**:
  - Compiles Part 2 opcodes (`61..101`) into concurrent movement (`FLAP`, `HORIZ`, `FREE4`, `LANE_HOP`, `DRIFT`), hero tools (`LASER_UP`, `LASER_FWD/AIM`, `ENERGY_BALL`, `NEON_TRAIL`, `SHIELD`), world obstacles (`PIPES`, `BRICKS`, `TRAFFIC`), enemies (`ALIENS`, `METEORS`, `DRONES`), pickups, and twist modifiers — all running concurrently at locked **60.0 FPS** in Q8.8 fixed-point with zero hardware division.
  - Dynamically blends `BG_RAMP[pal_a]` + `BG_RAMP[pal_b]` and `OBJ_RAMP[pal_a]` + `OBJ_RAMP[pal_b]` via zero-division `BGR555` halving into CGRAM.

## Controls

| Button | Action |
|---|---|
| **D-Pad** | Move / steer / hop (or flap with `Up` / `B` in `MOVE_FLAP`) |
| **B / Y** | Action (flap / fire lasers / activate energy shield) |
| **SELECT** | Open/toggle the **4-Slot Game Mixer Bar** (`L/R` pick slot, `Up/Down` cycle game or twist, `Y` jump to next curated `[OOD]` showcase, `A` Mix & Play) |
| **X** | Pause & open the beveled **Code + Fused Art Inspector** (shows all 4 AI-forged 16×16 sprites + syntax-colored bytecode with green `▶` fired-rule highlights) |
| **START** | Restart current mashup from frame 0 |
| **A** *(in-game)* | Re-mix current combination with `seed + 1` |

## Hardware & OOD Verification

- **Strict Zero-Leakage OOD Eval (`224` unseen rollouts across held-out 2-game & 3-game mashups)**: `100.0%` valid bytecode (`224/224`), `99.55%` bot-playable (`100.0%` on all 48 held-out 2-game pairs, `99.2%` on 3-game triples), `100.0%` novelty.
- **Verified on `bsnes` & `snes9x` (`rom/verify_rom.py`)**: Tested across 8 strictly held-out `[OOD]` 2-game & 3-game mashups (`FLAPPY+SPACE`, `FLAPPY+SPACE+BRICK [TURBO]`, `SNAKE+FROGGER`, `SNAKE+FROGGER+SPACE [CHAOS]`, `BRICK+SPACE`, `BRICK+ASTEROID+FLAPPY [LOW-GRAV]`, `FLAPPY+BRICK`, `SPACE+SNAKE+FROGGER`) — generated bytecode, forged 4bpp OAM sprites, fused palettes, gameplay physics, and rendered `256×224` PPU output all match the reference engine across all joypad controls.

## Interactive Browser Demo

Open [`index.html`](./index.html) over any local HTTP server (for example, `uv run python -m http.server 8000` from the repo root, then visit `http://localhost:8000/snes-game-mixer/`) to play the full SNES AI Game Mixer directly in the browser:

- Loads `ml/out/mixer_llm.bin` natively in `web/gmix.js`, running the 1.58-bit MinGRU generator, the SuperFX AI Art Forge (4× `16×16` 4bpp OAM sprites + fused 15-bit palette), and the 60 FPS multi-mechanic Engine B game loop across all 1,008 combinations (including 656 strictly held-out `[OOD]` mashups).
- Includes a 4-slot Game Mixer Bar, one-tap `Try Unseen [OOD]` cycling, keyboard + touch SNES controller, live AI-Forged Sprite & Rules Inspector with glowing rule highlights, an interactive Visual Pipeline + Art Forge Stepper, and a verbatim assembly walkthrough of `rom/src/gsu_mixer.asm` and `rom/src/game_engine.asm`.

## Reproducible Build & Verification

```bash
# Build 128 KB SNES + SuperFX cartridge (requires asar)
uv run snes-game-mixer/rom/build.py

# Run bsnes + snes9x hardware verification across 8 OOD mashups
uv run --with pillow --with numpy snes-game-mixer/rom/verify_rom.py --cases 8

# Re-capture real bsnes showcase GIF and 6-mashup OOD collage
uv run --with pillow --with numpy snes-game-mixer/rom/tools/capture_showcase.py
```

---

*Disclaimer: Super Nintendo Entertainment System (SNES) and SuperFX are trademarks of Nintendo Co., Ltd. This is an independent non-commercial research and homebrew demonstration, not affiliated with or endorsed by Nintendo.*
