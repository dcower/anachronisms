"""v25 Timeline (Polished Accurate ML/LLM Captions + SNES SPC700 Chiptune Score — 112.5 BPM, 33.75 Bars = 72.0000 s).

Applies all user caption & clarity refinements:
- Uses `LLM` consistently (no vague "Language Model" or "neural model" or blanket "AI").
- Cold Open A includes truthful SuperFX hardware FPS (`1,532 SPLATS · ~10 FPS`).
- Explainer #1: `SNES Gaussian Splats Walkthrough`.
- Solo 386: `Diffusion Image Gen on Intel 386` (no `1989`).
- JIT Explainer: `LLM Generates Raw SNES Machine Code` (accurate verb — no compiler pass).
- Pair B: `Vector Art & Vision-to-Code on SNES` (`Vector Art LLM` | `Vision-to-Code Model`).
- SNES Music: `MinGRU Music Gen on SNES` (accurate architecture, no `Live`).
- 512 B RAM chart explicitly frames WHY: `Dreamcast VMU · 512 Bytes` / `Next: 3 models running on a 1998 memory card`.
- VMU Code: `LLM -> Code -> Visuals & Synth` (explicit flow).
- 3-VMU Rack: `All 3 VMU Demos · 512 Bytes Each`.
- Specimen Tube: `3DGS Specimen Tube on SNES` (dropped filler `Demo`).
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
        top_stamp="SUPER NINTENDO · 1990 · NO 3D GPU",
        stamp_y=12,
    ),

    Seg(
        bars=1.25,
        layout="cold_open_vmu",
        shots=[Shot("vmu-lm", "take1/video.mkv", 8.55, 0.92, end=11.0)],
        caption="LLM on Dreamcast VMU",
        spec="106K PARAMS · 1998",
        platform="VMU",
        top_stamp="512 BYTES OF RAM · DREAMCAST VMU",
        stamp_y=12,
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & IMAGE GEN (2.50 - 8.00 bars = 11.73s)
    Seg(
        bars=2.00,
        layout="explainer_3dgs",
        caption="SNES Gaussian Splats Walkthrough",
        spec="SUPERFX · STAR FOX CHIP",
        platform="SNES",
    ),

    Seg(
        bars=1.75,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="Diffusion Image Gen on Intel 386",
        spec="9.4M PARAMS · 8 MB RAM",
        platform="386",
    ),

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

    # ------------------------------------------------------------------ ACT II: ON-CHIP CODE-GEN, VISION & GAMES (8.00 - 18.00 bars = 21.33s)
    Seg(
        bars=1.75,
        layout="explainer_jit",
        caption="LLM Generates Raw SNES Machine Code",
        spec="148K PARAMS · 43 B",
        platform="SNES",
    ),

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

    Seg(
        bars=1.75,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.53, end=16.6)],
        caption="Test-Time Code-Gen Solver on SNES",
        spec="203K PARAMS · 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC BREATHER (18.00 - 20.75 bars = 5.87s)
    Seg(
        bars=2.75,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="MinGRU Music Gen on SNES",
        spec="55K PARAMS · SPC700",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT III: 512 BYTES — DREAMCAST VMU (20.75 - 28.00 bars = 15.47s)
    Seg(
        bars=1.25,
        layout="slam_card",
        slam_lines=("Dreamcast VMU · 512 Bytes", "Next: 3 models running on a 1998 memory card"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
        trans_in="fade_black",
    ),

    Seg(
        bars=2.00,
        layout="explainer_vmu",
        caption="MinGRU LLM on Dreamcast VMU",
        spec="106K PARAMS · 491 B RAM",
        platform="VMU",
    ),

    Seg(
        bars=1.25,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 30.8, end=60.5)],
        caption="Autoregressive Image Gen on VMU",
        spec="129K PARAMS · 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    Seg(
        bars=1.50,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.85, 0.97, end=5.95)],
        caption="LLM -> Code -> Visuals & Synth",
        spec="79K PARAMS · 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    Seg(
        bars=1.25,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 1.80, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 32.0, 16.5, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.20, 0.65, end=5.95),
        ],
        caption="All 3 VMU Demos · 512 Bytes Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: 3DGS DEMOS & OUTRO (28.00 - 33.75 bars = 12.27s)
    Seg(
        bars=1.50,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.8, 1.20, end=15.7)],
        caption="3DGS Specimen Tube on SNES",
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
        caption="Destructible 3DGS Boss on SNES",
        spec="576 SPLATS · 15–20 FPS",
        platform="SNES",
    ),

    Seg(
        bars=2.25,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
