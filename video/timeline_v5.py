"""v5 Timeline for the Anachronistic Computing X launch video.

Contract (#514):
- 126.0 BPM, 28.0 bars = 53.3333 s (exact 3,200 frames @ 60 fps), 1080x1080.
- Every segment boundary lands strictly on 0.5-bar increments (Beat 1 or Beat 3).
- Zero frozen tails, zero black resets, zero dead cells in ALL_16.
- Soundtrack: video/out/soundtrack_v5.wav (126.0 BPM, 28.0 bars, diegetic SNES + VMU windows).
"""

# 16 live exhibits for the bright 4x4 outro wall (every cell verified active & bright across 2.86s).
ALL_16 = [
    Shot("3dgs", "take2/video.mkv", 0.5, 1.0),
    Shot("diffusion", "take1/video.mkv", 31.0, 1.5, end=35.5),
    Shot("cat-fast", "take1/video.mkv", 4.2, 0.7, end=6.45),
    Shot("cat-hq", "take1/video.mkv", 14.5, 1.0, end=17.6),
    Shot("music", "take1/video.mkv", 18.0, 1.0),
    Shot("jit", "take1/video.mkv", 9.2, 1.0),
    Shot("demoscene", "take1/video.mkv", 22.0, 0.8, end=24.6),
    Shot("mesh", "take2/video.mkv", 7.5, 1.0),
    Shot("mixer", "take2/video.mkv", 14.5, 1.0),
    Shot("arcade", "take1/video.mkv", 12.3, 1.0),
    Shot("turtle", "take2/video.mkv", 21.2, 0.5, end=22.9),
    Shot("sketch", "take2/video.mkv", 5.5, 0.8, end=7.5),
    Shot("arc", "take1/video.mkv", 15.8, 0.5, end=17.4),
    Shot("vmu-lm", "take1/video.mkv", 6.0, 1.0),
    Shot("vmu-cats", "take1/video.mkv", 48.0, 4.0, end=60.5),
    Shot("persian386", "steps", 0.0, 1.0),  # progressive step_02..08 -> final.bmp
]

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.0 - 3.0)
    # 0.0 - 1.5: Cold Open A — 8x macro Bayer Mario -> shatter into splats -> morph to Link
    Seg(
        bars=1.5,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take2/video.mkv", 0.5, 1.0, end=1.6, crop=(58, 42, 198, 174)),
            Shot("3dgs", "take2/video.mkv", 24.8, 2.3, end=27.1),
            Shot("3dgs", "take2/video.mkv", 37.8, 2.7, end=40.5),
        ],
        cuts=[2, 4],
        caption="3D Gaussian Splatting",
        spec="1,532 SPLATS",
        platform="SNES",
        top_stamp="3D GAUSSIAN SPLATTING · SUPER NINTENDO",
    ),

    # 1.5 - 2.0: Cold Open B — Twin lasers blasting Destructible 3DGS Boss
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("proto-boss", "take1/video.mkv", 10.0, 2.0, end=12.1)],
        caption="Destructible 3DGS Boss",
        spec="21 MHz GSU-2",
        platform="SNES",
        top_stamp="REAL CARTRIDGE ROMS · NO CLOUD",
    ),

    # 2.0 - 3.0: Kinetic Title Slam — bright 3-column hardware triptych (SNES | 386 | VMU)
    Seg(
        bars=1.0,
        layout="title_triptych",
        shots=[
            Shot("jit", "take1/video.mkv", 9.2, 1.4),
            Shot("persian386", "steps", 0.0, 1.0),
            Shot("vmu-lm", "take1/video.mkv", 5.8, 1.2),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & GEN (3.0 - 8.0)
    # 3.0 - 4.5: Explainer #1 — 3DGS 4-Pass Bayer Wipe + 12x Single-Splat Loupe
    Seg(
        bars=1.5,
        layout="explainer_3dgs",
        caption="No GPU. No Alpha. 4x4 Bayer",
        spec="0 FLOATS",
        platform="SNES",
    ),

    # 4.5 - 6.5: Diffusion Showdown (SNES vs 386) + Explainer #2 (8 MB DOS Wall -> NF4-blk36)
    # Synced to 1000 Hz IBM POST beep at bar 4.5! Both converge in lockstep at bar 6.15 + 0.35-bar hold.
    Seg(
        bars=2.0,
        layout="diffusion_duel",
        shots=[
            Shot("diffusion", "take1/video.mkv", 23.5, 3.55, end=34.6),
            Shot("persian386", "steps", 0.0, 1.0),
        ],
        tags=["SNES · 188 KB · 64x64", "386 · 9.3M · NO FPU · 128x128"],
        caption="Rectified-Flow Diffusion",
        spec="188 KB vs 9.3M",
        platform="386",
        trans_in="crt_collapse",
    ),

    # 6.5 - 8.0: GAN Split-Screen Duel — Turbo 5.2s vs 32-Slice HQ (synced finish bar 7.65 + hold)
    Seg(
        bars=1.5,
        layout="split_2",
        shots=[
            Shot("cat-fast", "take1/video.mkv", 1.4, 2.30, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 7.5, 3.93, end=16.1),
        ],
        tags=["TURBO GAN · 5.2s · 66K", "32-SLICE GAN · 214K"],
        caption="SNES GAN Image Gen",
        spec="66K / 214K",
        platform="SNES",
        trans_in="crt_collapse",
    ),

    # ------------------------------------------------------------------ ACT II: AI CODERS (8.0 - 16.0)
    # 8.0 - 9.5: Explainer #3 — Self-Modifying JIT ($70:0130 -> PBR <- $70 -> live stepper)
    Seg(
        bars=1.5,
        layout="explainer_jit",
        caption="Self-Modifying GSU-2 JIT",
        spec="62 KB LM",
        platform="SNES",
    ),

    # 9.5 - 10.5: Full-screen JIT Vortex + Tunnel execution
    Seg(
        bars=1.0,
        layout="single",
        shots=[
            Shot("jit", "take1/video.mkv", 9.1, 1.4),
            Shot("jit", "take1/video.mkv", 14.4, 1.4),
        ],
        cuts=[2],
        caption="Self-Modifying GSU-2 JIT",
        spec="PBR = $70",
        platform="SNES",
    ),

    # 10.5 - 12.5: AI Coding 2x2 Blitz (1 quad ignites per beat, then all 4 run live!)
    Seg(
        bars=2.0,
        layout="quad_2x2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.15, end=24.6),
            Shot("mesh", "take2/video.mkv", 3.2, 2.2, end=10.8),
            Shot("turtle", "take2/video.mkv", 20.8, 0.75, end=22.9),
            Shot("sketch", "take2/video.mkv", 2.5, 2.1, end=7.5),
        ],
        tags=[
            "SHADER ASM · 146K",
            "3D CSG MESH · 150K",
            "VECTOR TURTLE · 153K",
            "RESIDUAL SKETCH · 63 KB",
        ],
        caption="AI Code Generation Blitz",
        spec="4 LIVE ROMS",
        platform="SNES",
    ),

    # 12.5 - 14.0: AI Game + 4bpp Sprite Forge (0.5 bar forge -> 1.0 bar 60 FPS Snake+Frogger+Space)
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("mixer", "take2/video.mkv", 8.5, 4.7, end=13.1),
            Shot("mixer", "take2/video.mkv", 14.0, 1.0),
        ],
        cuts=[2],
        caption="AI Game + Sprite Forge",
        spec="162K PARAMS",
        platform="SNES",
    ),

    # 14.0 - 14.5: AI 60 FPS Arcade Ruleset snap cut
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("arcade", "take1/video.mkv", 4.8, 3.5, end=8.4)],
        caption="AI Arcade Ruleset Gen",
        spec="156K · 60 FPS",
        platform="SNES",
    ),

    # 14.5 - 16.0: Test-Time ARC Solver — VERIFIED 72/72! + TRY 3 + audio chime ALL hit on exact bar 15.65!
    Seg(
        bars=1.5,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.98, end=16.6)],
        caption="Test-Time ARC Solver",
        spec="PASS@12 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC AUDIO BRIDGE (16.0 - 18.0)
    # 16.0 - 18.0: DIEGETIC SNES MUSIC WINDOW — exact 1:1 lockstep with raw music/take1/audio.wav @ 17.5s
    Seg(
        bars=2.0,
        layout="single",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="AI Music Gen · Live SPC700",
        spec="22 KB · RAW AUDIO",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ ACT III: 512 BYTES OF RAM (18.0 - 23.5)
    # 18.0 - 18.5: Pattern Interrupt Slam Card (silence + single VMU piezo click!)
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("NOW SHRINK IT TO 512 BYTES OF RAM.", "DREAMCAST VMU · 8-BIT LC8670"),
        accent=(232, 93, 34),
    ),

    # 18.5 - 21.0: VMU LLM + Explainer #4 (Translucent Smoke VMU + 512 B WRAM X-Ray + OOM Wall)
    Seg(
        bars=2.5,
        layout="explainer_vmu",
        caption="VMU Language Model",
        spec="491 / 512 B RAM",
        platform="VMU",
        trans_in="lcd_wipe",
    ),

    # 21.0 - 22.0: VMU Tile Gen (466 B RAM) — finishes cat at bar 21.65 + 0.35-bar hold
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("vmu-cats", "take1/video.mkv", 12.0, 39.2, end=60.5)],
        caption="Autoregressive Tile Gen",
        spec="466 B RAM",
        platform="VMU",
    ),

    # 22.0 - 23.0: VMU Shader VM + Real Timer-1 Piezo Bytebeat Riser
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("vmu-code", "take1/video.mkv", 1.2, 2.47, end=5.9)],
        caption="VMU Shader VM + Bytebeat",
        spec="24 KB · PIEZO",
        platform="VMU",
    ),

    # 23.0 - 23.5: 3-VMU Side-by-Side Hardware Wall
    Seg(
        bars=0.5,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 6.5, 1.0),
            Shot("vmu-cats", "take1/video.mkv", 50.0, 11.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.3, 1.5, end=5.9),
        ],
        caption="3 Neural Nets · 512 B Each",
        spec="LC8670 8-BIT",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: PROTOTYPES & OUTRO (23.5 - 28.0)
    # 23.5 - 24.0: Climax Slam Card
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("PLUS TWO UNRELEASED SNES 3DGS PROTOTYPES.", "REAL SUPER FX2 CARTRIDGE ROMS"),
        accent=(226, 184, 87),
    ),

    # 24.0 - 25.0: 3DGS Specimen Tube (cyan laser slice hits bar 24.50 audio shimmer!) — full beat drops back in!
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.5, 2.15, end=15.7)],
        caption="3DGS Specimen Tube",
        spec="UNRELEASED",
        platform="SNES",
        trans_in="snes_mosaic",
    ),

    # 25.0 - 26.5: Destructible 3DGS Boss — Phase 1->2 + Exploding Splats synced to bar 26.25 crash + sub-boom!
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 9.5, 2.2, end=12.2),
            Shot("proto-boss", "take1/video.mkv", 21.8, 2.10, end=25.3),
        ],
        cuts=[2.5],
        caption="Destructible 3DGS Boss",
        spec="UNRELEASED",
        platform="SNES",
    ),

    # 26.5 - 28.0: Outro — 100% bright 4x4 live wall -> feathered vignette -> dcower.com/anachronisms
    Seg(
        bars=1.5,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
