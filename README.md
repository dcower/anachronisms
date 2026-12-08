# Anachronistic Computing

**Live Gallery:** [dcower.com/anachronisms](https://dcower.com/anachronisms/)

Interactive browser exhibits running modern generative models, 3D Gaussian splatting, infinite 3-CPU AI symphony & music, pixel diffusion, and self-executing code synthesizers natively on 1991 Intel 80386 MS-DOS, 1993 Super Nintendo (SNES + SuperFX GSU-2) cartridges, and 1998 Sega Dreamcast VMU binaries—all using pure integer arithmetic, real hardware captures, and bootable binaries / ROMs.

## Exhibits

### 1991 Intel 80386 — MS-DOS

| Exhibit | Live Demo | Hardware Target | Summary |
| :--- | :--- | :--- | :--- |
| [PERSIAN386 — Pure-Integer Image Gen](386/image-gen/) | [Launch](https://dcower.com/anachronisms/386/image-gen/) | Intel 80386 · No FPU · MS-DOS 8 MB RAM | 27 pure-integer models across 4 paradigms (Pixel Diffusion / Rectified Flow, Latent DiT, Single-Pass R3GAN, MaskGIT + VQGAN) built for a 1991 386 under MS-DOS with VGA Mode 13h and a 97 KB WebAssembly browser demo. |

### 1993 SNES SuperFX — Visuals & Audio

| Ex. | Exhibit | Live Demo | Hardware Target | Summary |
| :--- | :--- | :--- | :--- | :--- |
| **01** | [Infinite 5-Track AI Symphony (v2)](snes/music-gen/v2/) | [Launch](https://dcower.com/anachronisms/snes/music-gen/v2/) | GSU-2 + 65C816 + Sony SPC700 · 256 KB ROM | Dual-engine 3-CPU composer: a 21.5 KB SuperFX model plans 16-bar macro song arcs and forges a fresh 72-byte vocal formant BRR patch every bar alongside a 36.8 KB multi-cycle SNES soundfont with 16th-note vibrato and stereo echo. |
| **02** | [Infinite 4-Track AI Music (v1 Classic)](snes/music-gen/v1/) | [Launch](https://dcower.com/anachronisms/snes/music-gen/v1/) | GSU-2 + 65C816 + Sony SPC700 · 128 KB ROM | Original 3-CPU chiptune release: SuperFX composes Bar `N+1` in `0.88s`, the 65C816 renders a 60 FPS piano roll, and the SPC700 + S-DSP plays 29 BRR instruments with stereo FIR echo across 8 morphing styles. |
| **03** | [3D Gaussian Splatting + 6 VFX](snes/gaussian-splats/) | [Launch](https://dcower.com/anachronisms/snes/gaussian-splats/) | GSU-2 21.47 MHz · 256 KB ROM · Mode 3 | Fixed-point 3D Gaussian splats rendered on the SuperFX chip with depth bucketing, Bayer-dithered `PLOT` calls, and 6 live effects (`Relight`, `Twist`, `Wobble`, `Shatter`, `Slice`, `Morph`). |
| **04** | [Turbo Persian Cat GAN](snes/image-gen/turbo/) | [Launch](https://dcower.com/anachronisms/snes/image-gen/turbo/) | GSU-2 21.47 MHz · 256 KB ROM · 1.28s Preview | Depthwise-separable neural image generator tuned for 1-cycle `UMULT` throughput, snapping a `16×16` preview in `1.28s` before sharpening to `64×64` in `5.2s`. |
| **05** | [HQ Persian Cat GAN](snes/image-gen/hq/) | [Launch](https://dcower.com/anachronisms/snes/image-gen/hq/) | GSU-2 21.47 MHz · 32-Slice Window · Mode 3 | Full-channel `64×64` generator that fits inside 64 KB of cart SRAM by streaming 32 overlapping horizontal slices directly down the Mode 3 framebuffer in `16.3s`. |
| **06** | [Multi-Step Pixel Diffusion](snes/image-gen/diffusion/) | [Launch](https://dcower.com/anachronisms/snes/image-gen/diffusion/) | GSU-2 21.47 MHz · 64×64 Rectified Flow U-Net | Iterative Rectified Flow pixel diffusion running directly on the SuperFX chip, denoising pure RGB static step by step in SRAM into `64×64` Persian cats. |

### 1993 SNES SuperFX — Code-Gen

| Ex. | Exhibit | Live Demo | Hardware Target | Summary |
| :--- | :--- | :--- | :--- | :--- |
| **07** | [AI Game + Art Mixer](snes/code-gen/game-mixer/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/game-mixer/) | GSU-2 + 65C816 · 128 KB ROM · 60 FPS | Blends 2 or 3 classic arcade genres plus a twist across 1,008 combinations (656 held-out), generating custom `16×16` 4bpp sprites and playable 60 FPS bytecode live. |
| **08** | [AI Conceptual Fusion Vector Artist](snes/code-gen/turtle/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/turtle/) | GSU-2 · 128 KB ROM · 56-Opcode Turtle VM | Synthesizes 56-opcode turtle bytecode with `MIRROR_X` symmetry across 1,280 Subject/Element/Form/Accent combinations and sketches stroke by stroke. |
| **09** | [Draw Anything → Residual Vector Synth](snes/code-gen/sketch/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/sketch/) | GSU-2 · 128 KB ROM · Live 16×16 Sketchpad | Compares a user-painted `16×16` canvas against its current reconstruction and emits compact `ADD`/`SUB` vector opcodes iteratively on-chip. |
| **10** | [Execution-Verified Mini-ARC Solver](snes/code-gen/arc/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/arc/) | GSU-2 · 128 KB ROM · Best-of-12 Search | Samples up to 12 candidate grid programs per puzzle, executes each against demonstration pairs on-chip, and includes an interactive `6×6` puzzle editor. |
| **11** | [AI Star-Fox 3D Mesh Coder](snes/code-gen/3d-cad/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/3d-cad/) | GSU-2 · 128 KB ROM · 52-Opcode 3D CSG | Generates compact 52-opcode 3D CSG programs and compiles vertex and face lists straight into Cart SRAM for a `15–20 FPS` flat-shaded and wireframe viewer. |
| **12** | [Zero-VM Self-Modifying Raw SuperFX JIT](snes/code-gen/machine-code/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/machine-code/) | GSU-2 · 128 KB ROM · `$70:0130` SRAM JIT | Emits native GSU-2 machine instructions directly into Cart SRAM, flushes the instruction cache, and jumps straight into the generated routine at `15–20 FPS`. |
| **13** | [Stack-VM AI Demoscene Shader Coder](snes/code-gen/shaders/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/shaders/) | GSU-2 · 128 KB ROM · Mode 3 Shaders | Emits stack-VM fragment shaders—plasma fields, polar tunnels, moiré waves, and interference patterns—and evaluates them across 256-color Mode 3 palettes. |
| **14** | [AI 60 FPS Micro-Game Coder](snes/code-gen/arcade/) | [Launch](https://dcower.com/anachronisms/snes/code-gen/arcade/) | GSU-2 + 65C816 · 128 KB ROM · 6 Genres | Synthesizes fresh arcade rulesets across 6 classic genres on hardware and boots them at 60 FPS alongside an interactive rules inspector. |

### 1998 Sega Dreamcast VMU

| Ex. | Exhibit | Live Demo | Hardware Target | Summary |
| :--- | :--- | :--- | :--- | :--- |
| **15** | [r/VMU — 512-Byte Language Model](vmu/smol-language-model/) | [Launch](https://dcower.com/anachronisms/vmu/smol-language-model/) | LC8670 600 kHz · 469 / 512 B RAM · `vmu_ssm.vms` | Boots the 59 KB `vmu_ssm.vms` binary on an emulated Sanyo LC8670 CPU, running a 3-layer 1.58-bit MinGRU on a `48×32` olive LCD with a live 512-byte RAM map. |
| **16** | [CAT512 — 512-Byte Persian Cat Generator](vmu/image-gen/) | [Launch](https://dcower.com/anachronisms/vmu/image-gen/) | LC8670 600 kHz · 466 / 512 B RAM · `vmu_cats.vms` | Autoregressive visual token generator booting `vmu_cats.vms` to stream `48×32` 1-bit Atkinson-dithered Persian cat portraits inside 466 bytes of RAM. |
| **17** | [VMU CODE — Shader + Piezo Bytebeat Synth](vmu/code-gen/) | [Launch](https://dcower.com/anachronisms/vmu/code-gen/) | LC8670 600 kHz · 486 / 512 B RAM · `vmu_bytecode.vms` | Streams 9–16 byte stack-VM programs into VMU RAM and executes them as `48×32` Bayer-dithered shaders paired with live 1-bit Timer-1 piezo bytebeat audio. |

## Hardware Summary

| Platform & Track | Clock & CPU | Memory & Cache | Display & Audio |
| :--- | :--- | :--- | :--- |
| **1991 Intel 80386 · MS-DOS** | `33 MHz` 32-bit 80386DX · No 80387 FPU | `8 MB` RAM · Static activation pool | `320×200` VGA Mode 13h (256 colors) |
| **1993 SNES SuperFX · Visuals & Audio** | `21.47 MHz` 16-bit GSU-2 · `3.58 MHz` 65C816 · `1.024 MHz` Sony SPC700 | `64 KB` Cart SRAM · `512 B` GSU I-Cache · `64 KB` Audio RAM | `256×224` Mode 3 (256 colors) · 8-channel BRR S-DSP stereo |
| **1993 SNES SuperFX · Code-Gen** | `21.47 MHz` 16-bit GSU-2 · `3.58 MHz` 65C816 | `64 KB` Cart SRAM · `128 KB` LoROM · `512 B` GSU I-Cache | Mode 1 / Mode 3 · `15–60 FPS` |
| **1998 Dreamcast VMU** | `~600 kHz` 8-bit Sanyo LC8670 | `512 B` Work RAM · `<= 64 KB` single-bank Flash | `48×32` 1-bit monochrome LCD · Timer-1 piezo buzzer |

## Running Locally & Building

Each exhibit folder is self-contained with its own `ml/` training/export scripts, `rom/` assembly & verification tools, and `web/` browser demo:

```bash
# Serve the full gallery and interactive browser exhibits locally
uv run python -m http.server 8000
# Open http://localhost:8000/

# Verify shared Dreamcast VMU frontend primitives are in sync
uv run shared/sync.py --check
```

For per-exhibit ROM assembly (`rom/build.py` / `rom/build_rom.py`), emulator media capture, and model training pipelines, see the `README.md` inside each exhibit directory.
