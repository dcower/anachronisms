"""v18 Timeline (Extended 76.80 s Breathing-Room & Anti-Cheese Overhaul — 112.5 BPM, 36.0 Bars = Exact 4,608 Frames).

Contract (#635 + #636):
- 112.5 BPM (1 beat = 32f = 0.5333 s, 1 bar = 128f = 2.1333 s), 36.0 bars = exact 76.8000 s (4,608 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v18.wav (dry analog hardware-electronic, 5 strictly physical foley cues, 5.87s real SPC700 music,
  1.92s clean naked 1-bit VMU Bytebeat solo @ b27.35, warm Am9 Rhodes/Juno natural decay over Outro).
- Aesthetic North Star: Analogue Pocket / Teenage Engineering Field / deadpan hardware documentary.
  - ZERO fake impact punches (IMPACTS = []), ZERO exclamation marks, ZERO em-dash headlines, ZERO gimmicky transitions.
  - Boss spoiler cut from Cold Open -> calm 2-beat contrast (Hero Mario 3DGS -> R/ELI5 on 512 B VMU).
  - Cramped 2x2 Quad split into two spacious 2-Up pairs (Shader | 3D Model, then Vector Art | Draw-to-Code).
  - Near-real-time hardware playback (1.0x JIT, 1.0x Mixer Play, 1.0x Arcade SHMUP, 1.0x 5.87s SNES Music, 1.20x Tube, 1.35x Boss).
  - Calm 4.80s Outro (1.6s living 16-demo wall -> smooth fade -> 3.2s steady matte dcower.com/anachronisms hold).
"""

BPM = 112.5

# 16 diverse, 100%-complete exhibits for the uncropped 4x4 outro wall (scaled cleanly for full 4.80s living playback!).
ALL_16 = [
    Shot("3dgs", "take2/video.mkv", 1.40, 0.80, end=5.30),
    Shot("proto-tube", "take2/video.mkv", 12.2, 0.80, end=15.7),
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
    Shot("vmu-code", "take1/video.mkv", 4.0, 0.40, end=5.95),
    Shot("persian386", "steps", 6.0, 1.0),
]

# ZERO fake After Effects impact punches pasted onto authentic ROM captures!
IMPACTS = []

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.00 - 2.50 bars = 5.33s)
    # 0.00 - 1.25 (2.67s): Deadpan Hero Mario 3DGS — 1.07s sculpted FX:LIGHT -> 1.60s calm sub-pixel shatter!
    Seg(
        bars=1.25,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take2/video.mkv", 1.40, 1.50, end=3.35, crop=(50, 48, 206, 176)),
            Shot("3dgs", "take2/video.mkv", 22.85, 2.10, end=26.3, crop=(50, 48, 206, 176)),
        ],
        cuts=[2],
        caption="3D Gaussian Splatting",
        spec="1,532 SPLATS",
        platform="SNES",
        top_stamp="3D GAUSSIAN SPLATTING · SUPER NINTENDO",
        stamp_y=18,
    ),

    # 1.25 - 2.50 (2.67s): Deadpan Contrast — Smoke VMU calmly typing R/ELI5 "WHY DOES SLEEP BRAIN WORK?" + deadpan pause!
    Seg(
        bars=1.25,
        layout="cold_open_vmu",
        shots=[Shot("vmu-lm", "take1/video.mkv", 8.55, 1.30, end=11.0)],
        caption="Language Model on a Memory Card",
        spec="106K PARAMS · 1998",
        platform="VMU",
        top_stamp="LANGUAGE MODEL · 512 BYTES OF RAM",
        stamp_y=18,
    ),

    # ------------------------------------------------------------------ TITLE (2.50 - 4.00 bars = 3.20s)
    # 2.50 - 4.00 (3.20s): Chronological Title Triptych — ALL 3 ERAS LIVE-ANIMATE CLEANLY!
    Seg(
        bars=1.50,
        layout="title_triptych",
        shots=[
            Shot("persian386", "steps", 0.0, 1.0),
            Shot("mixer", "take2/video.mkv", 14.5, 1.0),
            Shot("vmu-code", "take1/video.mkv", 4.0, 0.60, end=5.95),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & IMAGE GEN (4.00 - 9.50 bars = 11.73s)
    # 4.00 - 6.00 (4.27s): Explainer #1 — 3DGS Bayer Trick (1.96s pipeline + 2.31s calm 12x loupe!)
    Seg(
        bars=2.00,
        layout="explainer_3dgs",
        caption="Faking 3D Shading Without a GPU",
        spec="SUPERFX · STAR FOX CHIP",
        platform="SNES",
    ),

    # 6.00 - 7.75 (3.73s): Solo 1989 Intel 386 Diffusion + Matte 8 MB Memory Wall (1.0s hold on final 128x128 cat!)
    Seg(
        bars=1.75,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="1989 PC Diffusion Image Gen",
        spec="9.4M PARAMS · 8 MB RAM",
        platform="386",
    ),

    # 7.75 - 9.50 (3.73s): 3-Up SNES AI Image Gen — Staggered convergence (1.58s -> 2.00s -> 2.40s) + 1.33s quiet hold!
    Seg(
        bars=1.75,
        layout="split_3",
        shots=[
            Shot("cat-fast", "take1/video.mkv", 1.30, 2.85, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 10.2, 3.15, end=16.8),
            Shot("diffusion", "take1/video.mkv", 3.0, 12.7, end=34.6),
        ],
        tags=[
            "TURBO GAN · 66K PARAMS",
            "HQ GAN · 214K PARAMS",
            "DIFFUSION · 54K PARAMS",
        ],
        header_text="3 AI IMAGE MODELS  ·  ALL ON SNES",
        caption="SNES AI Image Generation",
        spec="100% ON-CHIP",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT II: AI WRITING CODE & GAMES (9.50 - 19.50 bars = 21.33s)
    # 9.50 - 11.25 (3.73s): Explainer #3 — Native SuperFX Machine Code (clean hardware readout + readable opcodes)
    Seg(
        bars=1.75,
        layout="explainer_jit",
        caption="Native SuperFX Machine Code",
        spec="148K PARAMS · 43 B",
        platform="SNES",
    ),

    # 11.25 - 12.50 (2.67s): Fullscreen JIT Native Execution at REAL-TIME 1.0x (Vortex -> Tunnel)
    Seg(
        bars=1.25,
        layout="single",
        shots=[
            Shot("jit", "take1/video.mkv", 9.1, 1.0),
            Shot("jit", "take1/video.mkv", 14.4, 1.0),
        ],
        cuts=[2.5],
        caption="Native SuperFX Machine Code",
        spec="REAL-TIME · 20 FPS",
        platform="SNES",
    ),

    # 12.50 - 13.75 (2.67s): AI Code Pair A (Spacious Dual-SNES PVM: Shader Coder | 3D Model)
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.0, end=24.6),
            Shot("mesh", "take2/video.mkv", 4.2, 1.5, end=10.8),
        ],
        tags=[
            "AI Shader Coder · 146K params",
            "AI 3D Model · 150K params",
        ],
        header_text="AI CODE GENERATION  ·  SUPERFX",
        caption="Live AI Code Generation",
        spec="SNES CARTRIDGES",
        platform="SNES",
    ),

    # 13.75 - 15.00 (2.67s): AI Code Pair B (Spacious Dual-SNES PVM: Vector Art | Draw-to-Code Pixel Heart)
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("turtle", "take2/video.mkv", 20.8, 0.78, end=22.9),
            Shot("sketch", "take1/video.mkv", 1.2, 1.25, end=4.4),
        ],
        tags=[
            "AI Vector Art · 153K params",
            "Draw-to-Code · 223K params",
        ],
        header_text="AI CODE GENERATION  ·  SUPERFX",
        caption="Live AI Code Generation",
        spec="SNES CARTRIDGES",
        platform="SNES",
    ),

    # 15.00 - 16.75 (3.73s): AI Game Mixer — 1.33s readable sprite/code forge -> 2.40s real-time 1.0x 60 FPS play!
    Seg(
        bars=1.75,
        layout="single",
        shots=[
            Shot("mixer", "take2/video.mkv", 9.35, 2.8, end=13.1),
            Shot("mixer", "take2/video.mkv", 14.0, 1.0),
        ],
        cuts=[2.5],
        phase_pills=[
            ("Forging sprites & code", (226, 184, 87)),
            ("Live 60 fps", (74, 222, 128)),
        ],
        caption="AI Invents a Playable Game",
        spec="162K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 16.75 - 17.75 (2.13s): AI-Generated Arcade Games — 0.75s readable ruleset -> 1.38s real-time 1.0x SHMUP!
    Seg(
        bars=1.00,
        layout="single",
        shots=[
            Shot("arcade", "take1/video.mkv", 5.5, 1.45, end=6.6),
            Shot("arcade", "take1/video.mkv", 11.8, 1.0, end=13.5),
        ],
        cuts=[1.4],
        caption="AI-Generated Arcade Games",
        spec="156K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 17.75 - 19.50 (3.73s): SNES Mini-ARC Puzzles — calm 3-try progression + 0.90s hold on Verified 72/72!
    Seg(
        bars=1.75,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.53, end=16.6)],
        caption="SNES Solving Mini-ARC Puzzles",
        spec="203K PARAMS · 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC BREATHER (19.50 - 22.25 bars = 5.87s)
    # 19.50 - 22.25 (5.87s): Live AI Music on SNES — full unedited 1.0x SPC700 musical phrase!
    Seg(
        bars=2.75,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Live AI Music on SNES",
        spec="55K PARAMS · RAW AUDIO",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT III: 512 BYTES — DREAMCAST VMU (22.25 - 29.50 bars = 15.47s)
    # 22.25 - 23.50 (2.67s): Quiet 512 Bytes Scale Card (4-frame fade_black breath + 4 dry mechanical clicks!)
    Seg(
        bars=1.25,
        layout="slam_card",
        slam_lines=("512 Bytes of RAM", "Dreamcast VMU · 1998"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
        trans_in="fade_black",
    ),

    # 23.50 - 25.50 (4.27s): Smoke VMU — Unhurried r/AITA Language Model + Matte 512 B RAM X-Ray
    Seg(
        bars=2.00,
        layout="explainer_vmu",
        caption="Language Model on a Memory Card",
        spec="106K PARAMS · 491 B RAM",
        platform="VMU",
    ),

    # 25.50 - 26.75 (2.67s): Pearl VMU — Calmer 24-Tile Stream + 0.80s crisp hold (calm 6f bench slide!)
    Seg(
        bars=1.25,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 30.8, end=60.5)],
        caption="AI Image Gen in 512 Bytes",
        spec="129K PARAMS · 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 26.75 - 28.25 (3.20s): Blue VMU — 1.28s compile -> 1.92s clean raw 1-bit piezo solo @ b27.35 (live_t0=0.40)!
    Seg(
        bars=1.50,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.82, 0.98, end=5.95)],
        caption="AI Writes Live Visuals & Sound",
        spec="79K PARAMS · 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 28.25 - 29.50 (2.67s): 3-VMU Bench Trio — readable third joke + finished cat + zero-freeze plasma!
    Seg(
        bars=1.25,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 1.80, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 30.0, 16.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.0, 0.73, end=5.95),
        ],
        caption="Three Models · 512 Bytes Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: PLAYABLE SNES 3DGS GAMES & OUTRO (29.50 - 36.00 bars = 13.87s)
    # 29.50 - 30.25 (1.60s): Quiet Matte Chapter Card (4-frame fade_black breath, zero CAD reticle!)
    Seg(
        bars=0.75,
        layout="slam_card",
        slam_lines=("Playable SNES 3DGS", "SuperFX Cartridges · 15–20 fps"),
        slam_variant="proto_blueprint",
        accent=(226, 184, 87),
        trans_in="fade_black",
    ),

    # 30.25 - 31.75 (3.20s): Specimen Tube — near-real-time 1.20x SuperFX 3DGS gameplay!
    Seg(
        bars=1.50,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.8, 1.20, end=15.7)],
        caption="Specimen Tube · 3DGS Game",
        spec="580 SPLATS · 20 FPS",
        platform="SNES",
    ),

    # 31.75 - 33.75 (4.27s): Unspoiled Destructible 3DGS Boss — near-real-time 1.35x twin lasers + weighty shatter!
    Seg(
        bars=2.00,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 9.8, 1.45, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 21.8, 1.35, end=25.6),
        ],
        cuts=[2.8],
        caption="Destructible 3DGS Boss",
        spec="576 SPLATS · 15–20 FPS",
        platform="SNES",
    ),

    # 33.75 - 36.00 (4.80s): Outro — 1.6s living 16-demo wall -> calm fade -> 3.2s steady matte dcower.com/anachronisms hold!
    Seg(
        bars=2.25,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
