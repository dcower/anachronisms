"""v23 Timeline (Zero Title/Chapter Slides — 112.5 BPM, 33.75 Bars = Exact 72.0000 s).

Removes the two AI-slop interstitial text slides (`title_triptych` "MODERN AI · 1990s SILICON" and
`slam_card` `proto_blueprint` "Playable 3D Splat Games") so the video flows straight from demo to demo:
- 112.5 BPM (1 beat = 32f = 0.5333 s, 1 bar = 128f = 2.1333 s), 33.75 bars = exact 72.0000 s (4,320 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v23.wav (bar-locked 33.75-bar linear EBU R128 master).
- All 19 exhibits preserved intact with zero shakes, zero flickers, and zero interstitial title cards.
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
    # 0.00 - 1.25 (2.67s): Hero Mario 3DGS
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
        top_stamp="SUPER NINTENDO · 1990 · NO 3D GPU",
        stamp_y=12,
    ),

    # 1.25 - 2.50 (2.67s): Deadpan Contrast — Dreamcast VMU R/ELI5
    Seg(
        bars=1.25,
        layout="cold_open_vmu",
        shots=[Shot("vmu-lm", "take1/video.mkv", 8.55, 0.92, end=11.0)],
        caption="Language Model on a Memory Card",
        spec="106K PARAMS · 1998",
        platform="VMU",
        top_stamp="512 BYTES OF RAM · DREAMCAST VMU",
        stamp_y=12,
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & IMAGE GEN (2.50 - 8.00 bars = 11.73s)
    # 2.50 - 4.50 (4.27s): Explainer #1 — Simulating 3D Transparency (straight from Cold Open!)
    Seg(
        bars=2.00,
        layout="explainer_3dgs",
        caption="Simulating 3D Transparency",
        spec="SUPERFX · STAR FOX CHIP",
        platform="SNES",
    ),

    # 4.50 - 6.25 (3.73s): Solo 1989 Intel 386 Diffusion + 8 MB Memory Wall
    Seg(
        bars=1.75,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="1989 PC Diffusion Image Gen",
        spec="9.4M PARAMS · 8 MB RAM",
        platform="386",
    ),

    # 6.25 - 8.00 (3.73s): 3-Up SNES AI Image Gen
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
        header_text="3 AI Image Models · All on SNES",
        caption="SNES AI Image Generation",
        spec="64 KB SRAM · 3 ROMS",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT II: AI WRITING CODE & GAMES (8.00 - 18.00 bars = 21.33s)
    # 8.00 - 9.75 (3.73s): Explainer #3 — Native SuperFX Machine Code
    Seg(
        bars=1.75,
        layout="explainer_jit",
        caption="Native SuperFX Machine Code",
        spec="148K PARAMS · 43 B",
        platform="SNES",
    ),

    # 9.75 - 11.00 (2.67s): Fullscreen JIT Native Execution (REAL-TIME 1.0x)
    Seg(
        bars=1.25,
        layout="single",
        shots=[
            Shot("jit", "take1/video.mkv", 9.1, 1.0),
            Shot("jit", "take1/video.mkv", 14.4, 1.0),
        ],
        cuts=[2.5],
        caption="Native SuperFX Machine Code",
        spec="REAL-TIME · 15 FPS",
        platform="SNES",
    ),

    # 11.00 - 12.25 (2.67s): AI Code Pair A — Shader Coder | 3D Model
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.0, end=24.6),
            Shot("mesh", "take2/video.mkv", 4.75, 1.65, end=9.8),
        ],
        tags=[
            "AI Shader Coder · 146K params",
            "AI 3D Model · 150K params",
        ],
        footers=[
            "Writes live pixel shaders on-chip",
            "Builds spinning 3D meshes in code",
        ],
        header_text="SUPERFX 21.4 MHz · 64 KB SRAM",
        caption="AI Shaders & 3D Models",
        spec="146K · 150K PARAMS",
        platform="SNES",
    ),

    # 12.25 - 13.50 (2.67s): AI Code Pair B — Vector Art | Draw-to-Code
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("turtle", "take2/video.mkv", 20.65, 0.62, end=22.4),
            Shot("sketch", "take1/video.mkv", 1.25, 1.20, end=4.4),
        ],
        tags=[
            "AI Vector Art · 153K params",
            "Draw-to-Code · 223K params",
        ],
        footers=[
            "Generates vector art programs",
            "Turns a hand-drawn sketch into code",
        ],
        header_text="SUPERFX 21.4 MHz · 64 KB SRAM",
        caption="AI Vector Art & Draw-to-Code",
        spec="153K · 223K PARAMS",
        platform="SNES",
    ),

    # 13.50 - 15.25 (3.73s): AI Game Mixer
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
        caption="AI Combines Classic Game Genres",
        spec="162K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 15.25 - 16.25 (2.13s): AI Arcade
    Seg(
        bars=1.00,
        layout="single",
        shots=[
            Shot("arcade", "take1/video.mkv", 5.5, 1.45, end=6.6),
            Shot("arcade", "take1/video.mkv", 11.8, 1.0, end=13.5),
        ],
        cuts=[1.4],
        caption="AI Invents New Arcade Rules",
        spec="156K PARAMS · 60 FPS",
        platform="SNES",
    ),

    # 16.25 - 18.00 (3.73s): SNES Mini-ARC Puzzles
    Seg(
        bars=1.75,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.53, end=16.6)],
        caption="SNES Solving Mini-ARC Puzzles",
        spec="203K PARAMS · 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC BREATHER (18.00 - 20.75 bars = 5.87s)
    # 18.00 - 20.75 (5.87s): Live AI Music on SNES — raw unedited SPC700
    Seg(
        bars=2.75,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Live AI Music on SNES",
        spec="55K PARAMS · RAW AUDIO",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT III: 512 BYTES — DREAMCAST VMU (20.75 - 28.00 bars = 15.47s)
    # 20.75 - 22.00 (2.67s): 512 Bytes of RAM Logarithmic Memory Scale Chart
    Seg(
        bars=1.25,
        layout="slam_card",
        slam_lines=("512 Bytes of RAM", "Dreamcast VMU · 1998"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
        trans_in="fade_black",
    ),

    # 22.00 - 24.00 (4.27s): Smoke VMU — Live RAM Map
    Seg(
        bars=2.00,
        layout="explainer_vmu",
        caption="Language Model on a Memory Card",
        spec="106K PARAMS · 491 B RAM",
        platform="VMU",
    ),

    # 24.00 - 25.25 (2.67s): Pearl VMU — 1:1 24-Tile Stream
    Seg(
        bars=1.25,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 30.8, end=60.5)],
        caption="AI Image Gen in 512 Bytes",
        spec="129K PARAMS · 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 25.25 - 26.75 (3.20s): Blue VMU — Bytecode + 1-Bit Piezo
    Seg(
        bars=1.50,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.85, 0.97, end=5.95)],
        caption="AI Writes Live Visuals & Sound",
        spec="79K PARAMS · 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 26.75 - 28.00 (2.67s): 3-VMU Bench Trio (cursor-free finished Pearl cat hold)
    Seg(
        bars=1.25,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 1.80, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 32.0, 16.5, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.20, 0.65, end=5.95),
        ],
        caption="Three Models · 512 Bytes Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: 3D SPLAT DEMOS & OUTRO (28.00 - 33.75 bars = 12.27s)
    # 28.00 - 29.50 (3.20s): 3D Splat Specimen Tube (straight from 3-VMU Rack!)
    Seg(
        bars=1.50,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.8, 1.20, end=15.7)],
        caption="3D Splat Specimen Tube",
        spec="580 SPLATS · 20 FPS",
        platform="SNES",
    ),

    # 29.50 - 31.50 (4.27s): Destructible 3D Splat Boss
    Seg(
        bars=2.00,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 9.8, 1.45, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 21.6, 1.28, end=25.20),
        ],
        cuts=[2.8],
        caption="Destructible 3D Splat Boss",
        spec="576 SPLATS · 15–20 FPS",
        platform="SNES",
    ),

    # 31.50 - 33.75 (4.80s): Outro — 16-demo living wall -> dcower.com/anachronisms
    Seg(
        bars=2.25,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
