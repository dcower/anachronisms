"""v20 Timeline (Jeweler's-Loupe Craft, Causal Storytelling & Cohesive Mobile Polish — 112.5 BPM, 36.0 Bars = Exact 76.8000 s).

Contract (#635 + #656):
- 112.5 BPM (1 beat = 32f = 0.5333 s, 1 bar = 128f = 2.1333 s), 36.0 bars = exact 76.8000 s (4,608 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v20.wav (warmed leading Act III Smoke/Pearl/BlueComp closing +11 dB phone jump, smoothed 3DGS_Exp,
  dry b14.50 wooden rim pickup, TP=-2.0 dBTP X-transcode headroom).
- v20 upgrades (#652-#656):
  - Cold Open A: steady full 2.67s top stamp (`SUPER NINTENDO · 1990 · NO 3D GPU` at `stamp_y=12` across BOTH Shot 0 + Shot 1 shatter),
    matching Cold Open B (`stamp_y=12`, full 2.67s) with zero abrupt 1.07s blink-out!
  - Pair B (`Seg 10`): unfroze the 0.90s double-pane stall — `turtle` `19.6 @ 1.08x, end=22.6` (2.11s active + 0.56s hold) &
    `sketch` `1.25 @ 1.20x, end=4.4` (2.17s synthesis + 0.50s glowing gold heart hold).
  - Paired with v20 `shells.py` (in-place opacity Title entrance + 100% opaque ribbon + `64 KB SRAM`, restored 3-VMU Rack `params`,
    deduped Act IV footer + 360px contrast lift, `split_2` header breathing room) and v20 `explainers.py` (causal Mini-ARC `12 tries`
    45.7% -> 73.7% sweep at `Try 3 ✓`, Blue VMU `Bytecode + 1-Bit Piezo` + `568–1,852 Hz`, Bayer `61% · 38 solid dots`, 360px brightness lifts).
"""

BPM = 112.5

# 16 diverse, 100%-complete exhibits for the uncropped 4x4 outro wall (scaled cleanly for full 4.80s living playback!).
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

# ZERO fake After Effects impact punches pasted onto authentic ROM captures!
IMPACTS = []

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.00 - 2.50 bars = 5.33s)
    # 0.00 - 1.25 (2.67s): Hero Mario 3DGS — full 2.67s steady pure hardware stamp at stamp_y=12 across BOTH Shot 0 + Shot 1 shatter!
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

    # 1.25 - 2.50 (2.67s): Deadpan Contrast — 1.77s near-real-time R/ELI5 typing -> 0.90s deadpan pause!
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

    # ------------------------------------------------------------------ TITLE (2.50 - 4.00 bars = 3.20s)
    # 2.50 - 4.00 (3.20s): Chronological Title Triptych — calm in-place opacity entrance, 100% opaque ribbon, 64 KB SRAM, zero bleed!
    Seg(
        bars=1.50,
        layout="title_triptych",
        shots=[
            Shot("persian386", "steps", 0.0, 1.0),
            Shot("mixer", "take2/video.mkv", 14.5, 1.0),
            Shot("vmu-code", "take1/video.mkv", 4.20, 0.55, end=5.95),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & IMAGE GEN (4.00 - 9.50 bars = 11.73s)
    # 4.00 - 6.00 (4.27s): Explainer #1 — Simulating 3D Transparency (compact 25/50/75% Bayer scale + `61% · 38 solid dots`)
    Seg(
        bars=2.00,
        layout="explainer_3dgs",
        caption="Simulating 3D Transparency",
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

    # 7.75 - 9.50 (3.73s): 3-Up SNES AI Image Gen — calmer staggered convergence (2.19s -> 2.49s -> 2.82s) + 0.91s hold!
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

    # ------------------------------------------------------------------ ACT II: AI WRITING CODE & GAMES (9.50 - 19.50 bars = 21.33s)
    # 9.50 - 11.25 (3.73s): Explainer #3 — Native SuperFX Machine Code (deduped title, 43+87=130 B cache math, +2px brighter footer!)
    Seg(
        bars=1.75,
        layout="explainer_jit",
        caption="Native SuperFX Machine Code",
        spec="148K PARAMS · 43 B",
        platform="SNES",
    ),

    # 11.25 - 12.50 (2.67s): Fullscreen JIT Native Execution at REAL-TIME 1.0x (15 FPS matches both ROM HUDs!)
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

    # 12.50 - 13.75 (2.67s): AI Code Pair A — Shader Coder | 3D Model (360° spacecraft spin + breathing header + plain-English footers!)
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

    # 13.75 - 15.00 (2.67s): AI Code Pair B — Vector Art | Draw-to-Code (both panes kinetically alive 81% -> poised ~0.52s settle!)
    Seg(
        bars=1.25,
        layout="split_2",
        shots=[
            Shot("turtle", "take2/video.mkv", 19.6, 1.08, end=22.6),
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

    # 15.00 - 16.75 (3.73s): AI Game Mixer (Act II harmonic shift @ b15.00 after dry b14.50 rim pickup!)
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

    # 16.75 - 17.75 (2.13s): AI Arcade — differentiated caption matching RULE: ON_TOUCH_SCR!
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

    # 17.75 - 19.50 (3.73s): SNES Mini-ARC Puzzles — causal 45.7% resting -> 73.7% sweep right at pivot=0.770 (`VERIFIED 72/72!`)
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
    # 22.25 - 23.50 (2.67s): Quiet 512 Bytes Scale Card (360px lifted contrast + 4 dry mechanical clicks!)
    Seg(
        bars=1.25,
        layout="slam_card",
        slam_lines=("512 Bytes of RAM", "Dreamcast VMU · 1998"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
        trans_in="fade_black",
    ),

    # 23.50 - 25.50 (4.27s): Smoke VMU — Live RAM Map (lifted 16px mobile takeaway lines + warmed phone audio!)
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

    # 26.75 - 28.25 (3.20s): Blue VMU — `Bytecode + 1-Bit Piezo`, `568–1,852 Hz`, <0.5f locked b27.35 piezo solo!
    Seg(
        bars=1.50,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.85, 0.97, end=5.95)],
        caption="AI Writes Live Visuals & Sound",
        spec="79K PARAMS · 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 28.25 - 29.50 (2.67s): 3-VMU Bench Trio — restored explicit `params` units + zero bytecode bleed (`src=4.20`)!
    Seg(
        bars=1.25,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 1.80, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 30.0, 16.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.20, 0.65, end=5.95),
        ],
        caption="Three Models · 512 Bytes Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: PLAYABLE 3D SPLAT GAMES & OUTRO (29.50 - 36.00 bars = 13.87s)
    # 29.50 - 30.25 (1.60s): Matte Chapter Card — Playable 3D Splat Games (deduped footer + 360px +20% micro-eyebrow lift!)
    Seg(
        bars=0.75,
        layout="slam_card",
        slam_lines=("Playable 3D Splat Games", "Real SNES Cartridges · 15–20 fps"),
        slam_variant="proto_blueprint",
        accent=(226, 184, 87),
        trans_in="fade_black",
    ),

    # 30.25 - 31.75 (3.20s): 3D Splat Specimen Tube — spacious half-time audio bed + near-real-time 1.20x parallax!
    Seg(
        bars=1.50,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.8, 1.20, end=15.7)],
        caption="3D Splat Specimen Tube",
        spec="580 SPLATS · 20 FPS",
        platform="SNES",
    ),

    # 31.75 - 33.75 (4.27s): Destructible 3D Splat Boss — rhythmic lift @ b31.75, cuts to Outro at PEAK golden splat shrapnel!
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

    # 33.75 - 36.00 (4.80s): Outro — 0.67s living wall -> 0.53s calm fade -> 3.60s steady matte dcower.com/anachronisms hold!
    Seg(
        bars=2.25,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
