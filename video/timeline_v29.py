"""v29 Timeline (Expanded Breathing Room on All 7 Explainers — 112.5 BPM, 38.50 Bars = Exact 82.1333 s).

Every hardware walkthrough / explainer gets generous dwell time so viewers can actually read and watch
each step unfold:
- SNES Gaussian Splats Walkthrough:  2.00b -> 3.50b (7.47 s)
- Diffusion Image Gen on Intel 386:  1.75b -> 2.50b (5.33 s)
- LLM Generates Raw SNES Machine Code: 1.75b -> 2.75b (5.87 s)
- Test-Time Code-Gen Solver on SNES: 1.75b -> 2.25b (4.80 s)
- MinGRU LLM on Dreamcast VMU:       2.00b -> 3.00b (6.40 s)
- Autoregressive Image Gen on VMU:   1.25b -> 2.00b (4.27 s)
- LLM -> Code -> Visuals & Synth:    1.50b -> 2.00b (4.27 s, live_t0=0.55 -> 2.35s codegen + 1.92s solo)
"""

BPM = 112.5

ALL_16 = [
    Shot("3dgs", "take2/video.mkv", 1.40, 0.80, end=5.30),
    Shot("proto-tube", "take2/video.mkv", 12.2, 0.73, end=15.7),
    Shot("proto-boss", "take1/video.mkv", 10.2, 0.85, end=14.5),
    Shot("arc", "take1/video.mkv", 15.8, 0.33, end=17.4),
    Shot("music", "take1/video.mkv", 18.0, 1.0),
    Shot("jit", "take1/video.mkv", 9.2, 1.0),
    Shot("demoscene", "take1/video.mkv", 19.5, 0.85, end=24.6),
    Shot("mesh", "take2/video.mkv", 7.5, 1.0),
    Shot("mixer", "take2/video.mkv", 14.5, 1.0),
    Shot("arcade", "take1/video.mkv", 12.0, 1.0),
    Shot("turtle", "take2/video.mkv", 20.0, 0.60, end=22.9),
    Shot("sketch", "take1/video.mkv", 1.5, 0.70, end=4.8),
    Shot("vmu-lm", "take1/video.mkv", 6.8, 0.14, end=7.5),
    Shot("vmu-cats", "take1/video.mkv", 59.0, 0.60, end=62.0),
    Shot("vmu-code", "take1/video.mkv", 4.20, 0.36, end=5.95),
    Shot("persian386", "steps", 6.0, 1.0),
]

IMPACTS = []

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.00 - 2.50 bars = 5.33s)
    Seg(
        bars=1.25,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take2/video.mkv", 1.40, 1.50, end=3.35, crop=(50, 48, 206, 176)),
            Shot("3dgs", "take2/video.mkv", 22.85, 2.10, end=26.3, crop=(50, 48, 206, 176)),
        ],
        cuts=[2],
        caption="3D Gaussian Splatting on SNES",
        spec="1,532 SPLATS · ~10 FPS",
        platform="SNES",
        top_stamp="SUPER NINTENDO · 21 MHz SUPERFX · 64 KB RAM",
        stamp_y=12,
    ),

    Seg(
        bars=1.25,
        layout="cold_open_vmu",
        shots=[Shot("vmu-lm", "take1/video.mkv", 8.55, 0.92, end=11.0)],
        caption="LLM on Dreamcast VMU",
        spec="106K PARAMS · 512 B RAM",
        platform="VMU",
        top_stamp="DREAMCAST VMU · 600 kHz 8-BIT CPU · 512 B RAM",
        stamp_y=12,
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & IMAGE GEN (2.50 - 10.25 bars = 16.53s)
    # 2.50 - 6.00 (7.47s): SNES Gaussian Splats Walkthrough (Points -> Depth -> Discs -> Dither -> Bayer Blend!)
    Seg(
        bars=3.50,
        layout="explainer_3dgs",
        caption="SNES Gaussian Splats Walkthrough",
        spec="SUPERFX · STAR FOX CHIP",
        platform="SNES",
    ),

    # 6.00 - 8.50 (5.33s): Diffusion Image Gen on Intel 386 + 8 MB Memory Wall
    Seg(
        bars=2.50,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="Diffusion Image Gen on Intel 386",
        spec="9.4M PARAMS · 8 MB RAM",
        platform="386",
    ),

    # 8.50 - 10.25 (3.73s): 3-Up SNES Image Gen
    Seg(
        bars=1.75,
        layout="split_3",
        shots=[
            Shot("cat-fast", "take1/video.mkv", 1.30, 2.35, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 10.2, 2.65, end=16.8),
            Shot("diffusion", "take1/video.mkv", 3.0, 11.2, end=34.6),
        ],
        tags=[
            "TURBO GAN · 66K PARAMS",
            "HQ GAN · 214K PARAMS",
            "DIFFUSION · 54K PARAMS",
        ],
        header_text="2 GANs + 1 Diffusion Model · All on SNES",
        caption="GAN & Diffusion Image Gen on SNES",
        spec="64 KB SRAM · 3 ROMS",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT II: ON-CHIP CODE-GEN, VISION & GAMES (10.25 - 21.75 bars = 24.53s)
    # 10.25 - 13.00 (5.87s): LLM Generates Raw SNES Machine Code (slowed down for full opcode legibility!)
    Seg(
        bars=2.75,
        layout="explainer_jit",
        caption="LLM Generates Raw SNES Machine Code",
        spec="148K PARAMS · SUPERFX",
        platform="SNES",
    ),

    # 13.00 - 14.25 (2.67s): Fullscreen JIT
    Seg(
        bars=1.25,
        layout="single",
        shots=[
            Shot("jit", "take1/video.mkv", 9.1, 1.0),
            Shot("jit", "take1/video.mkv", 14.4, 1.0),
        ],
        cuts=[2.5],
        caption="Self-Modifying JIT LLM on SNES",
        spec="REAL-TIME · 15 FPS",
        platform="SNES",
    ),

    # 14.25 - 15.50 (2.67s): Pair A — Shader & 3D Mesh
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.0, end=24.6),
            Shot("mesh", "take2/video.mkv", 4.75, 1.65, end=9.8),
        ],
        tags=[
            "Shader LLM · 146K params",
            "3D Mesh LLM · 150K params",
        ],
        footers=[
            "Writes shader bytecode on-chip",
            "Writes 3D mesh code on-chip",
        ],
        header_text="SUPERFX 21.4 MHz · 64 KB SRAM",
        caption="Shader & 3D Mesh Code-Gen on SNES",
        spec="146K · 150K PARAMS",
        platform="SNES",
    ),

    # 15.50 - 16.75 (2.67s): Pair B — Vector Art & Vision-to-Code
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("turtle", "take2/video.mkv", 20.65, 0.62, end=22.4),
            Shot("sketch", "take1/video.mkv", 1.25, 1.20, end=4.4),
        ],
        tags=[
            "Vector Art LLM · 153K params",
            "Vision-to-Code Model · 223K params",
        ],
        footers=[
            "LLM writes vector art programs on-chip",
            "Encodes D-pad sketch, generates vector code",
        ],
        header_text="SUPERFX 21.4 MHz · 64 KB SRAM",
        caption="Vector Art & Vision-to-Code on SNES",
        spec="153K · 223K PARAMS",
        platform="SNES",
    ),

    # 16.75 - 18.50 (3.73s): SNES LLM Generates Sprites & Code
    Seg(
        bars=1.75,
        layout="single",
        shots=[
            Shot("mixer", "take2/video.mkv", 9.35, 2.8, end=13.1),
            Shot("mixer", "take2/video.mkv", 14.0, 1.0),
        ],
        cuts=[2.5],
        phase_pills=[
            ("Generating sprites & code", (226, 184, 87)),
            ("Running on SNES · 60 fps", (74, 222, 128)),
        ],
        caption="SNES LLM Generates Sprites & Code",
        spec="162K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 18.50 - 19.50 (2.13s): SNES LLM Writes Playable Games
    Seg(
        bars=1.00,
        layout="single",
        shots=[
            Shot("arcade", "take1/video.mkv", 5.5, 1.45, end=6.6),
            Shot("arcade", "take1/video.mkv", 11.8, 1.0, end=13.5),
        ],
        cuts=[1.4],
        caption="SNES LLM Writes Playable Games",
        spec="156K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 19.50 - 21.75 (4.80s): Test-Time Code-Gen Solver on SNES (speed 1.19x locks VERIFIED 72/72! right at pivot=0.770!)
    Seg(
        bars=2.25,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.19, end=16.6)],
        caption="Test-Time Code-Gen Solver on SNES",
        spec="203K PARAMS · 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC BREATHER (21.75 - 24.50 bars = 5.87s)
    Seg(
        bars=2.75,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="MinGRU Music Gen on SNES",
        spec="55K PARAMS · SPC700",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT III: DREAMCAST VMU (24.50 - 32.75 bars = 17.60s)
    # 24.50 - 27.50 (6.40s): MinGRU LLM on Dreamcast VMU + Live 512 B RAM Map (generous reading time!)
    Seg(
        bars=3.00,
        layout="explainer_vmu",
        caption="MinGRU LLM on Dreamcast VMU",
        spec="106K PARAMS · 491 B RAM",
        platform="VMU",
        trans_in="fade_black",
    ),

    # 27.50 - 29.50 (4.27s): Autoregressive Image Gen on VMU (unhurried 24-tile stream!)
    Seg(
        bars=2.00,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 19.2, end=60.5)],
        caption="Autoregressive Image Gen on VMU",
        spec="129K PARAMS · 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 29.50 - 31.50 (4.27s): LLM -> Code -> Visuals & Synth (2.35s bytecode read + 1.92s naked 1-bit Bytebeat solo!)
    Seg(
        bars=2.00,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.85, 0.53, end=5.95)],
        caption="LLM -> Code -> Visuals & Synth",
        spec="79K PARAMS · 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
        live_t0=0.55,
        wav_offset_s=1.066667,
    ),

    # 31.50 - 32.75 (2.67s): All 3 Dreamcast VMU Demos
    Seg(
        bars=1.25,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 1.80, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 32.0, 16.5, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.20, 0.65, end=5.95),
        ],
        caption="All 3 Dreamcast VMU Demos",
        spec="600 kHz · 512 B RAM",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: 3DGS GAME DEMOS & OUTRO (32.75 - 38.50 bars = 12.27s)
    Seg(
        bars=1.50,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.8, 1.20, end=15.7)],
        caption="3DGS Game Demo: Specimen Tube",
        spec="580 SPLATS · 20 FPS",
        platform="SNES",
    ),

    Seg(
        bars=2.00,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 9.8, 1.45, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 21.6, 1.28, end=25.20),
        ],
        cuts=[2.8],
        caption="3DGS Game Demo: Boss Fight",
        spec="576 SPLATS · 15–20 FPS",
        platform="SNES",
    ),

    Seg(
        bars=2.25,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
