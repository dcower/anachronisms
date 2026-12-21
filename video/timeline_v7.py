"""v7 Timeline (Director's Cut) for the Anachronistic Computing X launch video.

Contract (#514 + #527 + #536):
- 126.0 BPM, 28.0 bars = 53.3333 s (exact 3,200 frames @ 60 fps), 1080x1080.
- Reuses mastered 10/10 video/out/soundtrack_v6.wav directly (zero re-scoring).
- v7 surgical polish:
  1. Iconic clean 3D spinning Mario on frame 0 (3dgs/take1 @ 0.0, 2.6x) for crisp X thumbnail.
  2. Active frame-0 cat-hq (10.2, 2.50x) in GAN Duel syncing READY with cat-fast at 2.35s.
  3. Diverse, 100% complete 4x4 Outro Wall (vmu-code replaces duplicate cat-fast; Row 4 = VMU LM/Cats/Code + 386;
     sharp diffusion @ 33.8s and cursor-free vmu-cats @ 59.0s from frame 0).
"""

# 16 bright, diverse, 100%-complete exhibits for the uncropped 4x4 outro wall:
# Row 1: 3dgs, diffusion (sharp), arc, cat-hq (finished)
# Row 2: music, jit, demoscene, mesh
# Row 3: mixer, arcade, turtle, sketch (heart)
# Row 4: vmu-lm, vmu-cats (cursor-free), vmu-code (live 1-bit plasma), persian386
ALL_16 = [
    Shot("3dgs", "take1/video.mkv", 0.0, 1.5),
    Shot("diffusion", "take1/video.mkv", 33.8, 0.5, end=37.0),
    Shot("arc", "take1/video.mkv", 15.8, 0.5, end=17.4),
    Shot("cat-hq", "take1/video.mkv", 15.4, 0.7, end=17.6),
    Shot("music", "take1/video.mkv", 18.0, 1.0),
    Shot("jit", "take1/video.mkv", 9.2, 1.0),
    Shot("demoscene", "take1/video.mkv", 22.0, 0.8, end=24.6),
    Shot("mesh", "take2/video.mkv", 7.5, 1.0),
    Shot("mixer", "take2/video.mkv", 14.5, 1.0),
    Shot("arcade", "take1/video.mkv", 12.3, 1.0),
    Shot("turtle", "take2/video.mkv", 21.2, 0.5, end=22.9),
    Shot("sketch", "take1/video.mkv", 1.5, 1.0),
    Shot("vmu-lm", "take1/video.mkv", 6.0, 1.0),
    Shot("vmu-cats", "take1/video.mkv", 59.0, 1.0, end=62.0),
    Shot("vmu-code", "take1/video.mkv", 4.3, 1.0, end=5.9),
    Shot("persian386", "steps", 6.0, 1.0),  # crisp golden cat (step_06..08 -> final.bmp) from frame 0!
]

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.0 - 3.0)
    # 0.0 - 1.5: Cold Open A — Crisp iconic 3D spinning Mario (8x macro, zero gray border) -> shatter -> morph to Link
    Seg(
        bars=1.5,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take1/video.mkv", 0.0, 2.6, end=3.0, crop=(58, 46, 198, 174)),
            Shot("3dgs", "take2/video.mkv", 24.8, 2.3, end=27.1),
            Shot("3dgs", "take2/video.mkv", 37.8, 2.7, end=40.5),
        ],
        cuts=[2, 4],
        caption="3D Gaussian Splatting",
        spec="1,532 SPLATS",
        platform="SNES",
        top_stamp="3D GAUSSIAN SPLATTING • SUPER NINTENDO",
    ),

    # 1.5 - 2.0: Cold Open B — Twin lasers blasting Destructible 3DGS Boss (stamp_y=114 clears P1 HP bar!)
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("proto-boss", "take1/video.mkv", 10.0, 2.0, end=12.1)],
        caption="Destructible 3DGS Boss",
        spec="21 MHz GSU-2",
        platform="SNES",
        top_stamp="REAL CARTRIDGE ROMS • NO CLOUD",
        stamp_y=114,
    ),

    # 2.0 - 3.0: Kinetic Title Slam — bright 3-column hardware triptych (SNES | 386 | VMU)
    Seg(
        bars=1.0,
        layout="title_triptych",
        shots=[
            Shot("jit", "take1/video.mkv", 9.2, 1.4),
            Shot("persian386", "steps", 3.0, 1.0),
            Shot("vmu-lm", "take1/video.mkv", 5.8, 1.2),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & GEN (3.0 - 8.0)
    # 3.0 - 4.5: Explainer #1 — 3DGS 4-Pass Bayer Wipe + 12x Single-Splat Loupe (handoff at 0.52)
    Seg(
        bars=1.5,
        layout="explainer_3dgs",
        caption="No GPU. No Alpha. 4×4 Bayer",
        spec="0 FLOATS",
        platform="SNES",
    ),

    # 4.5 - 6.5: Diffusion Showdown (SNES vs 386) + Explainer #2 (8 MB DOS Wall -> NF4-blk36)
    # Both SNES & 386 start at pure noise at bar 4.5 and resolve on the exact same frame (t=0.825, 11.71s) + 0.67s hold!
    Seg(
        bars=2.0,
        layout="diffusion_duel",
        shots=[
            Shot("diffusion", "take1/video.mkv", 3.0, 10.05, end=34.6),
            Shot("persian386", "steps", 0.0, 1.0),
        ],
        tags=["SNES · 188 KB · 64x64", "INTEL 386 · 9.3M · NF4-BLK36"],
        caption="Rectified-Flow Diffusion",
        spec="188 KB VS 9.3M",
        platform="386",
        trans_in="crt_collapse",
    ),

    # 6.5 - 8.0: GAN Split-Screen Duel — both start visually active (visible cat ears on frame 0!) & lock READY at 2.35s
    Seg(
        bars=1.5,
        layout="split_2",
        shots=[
            Shot("cat-fast", "take1/video.mkv", 1.30, 2.19, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 10.2, 2.50, end=16.1),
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

    # 10.5 - 12.5: AI Coding 2x2 Blitz (1 quad ignites per beat; mesh pops fast, sketch holds IOU 100% for 0.65s!)
    Seg(
        bars=2.0,
        layout="quad_2x2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.15, end=24.6),
            Shot("mesh", "take2/video.mkv", 4.2, 2.2, end=10.8),
            Shot("turtle", "take2/video.mkv", 20.8, 0.75, end=22.9),
            Shot("sketch", "take2/video.mkv", 4.0, 2.0, end=7.5),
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

    # 14.0 - 14.5: AI 60 FPS Arcade Ruleset snap cut (0.24s code flash -> 0.71s active SHMUP!)
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("arcade", "take1/video.mkv", 5.7, 3.7, end=9.4)],
        caption="AI Arcade Ruleset Gen",
        spec="156K • 60 FPS",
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
    # 16.0 - 18.0: DIEGETIC SNES MUSIC WINDOW — live spectrum analyzer + bar 17.0 playhead/VU punch-in!
    Seg(
        bars=2.0,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Music Gen (MinGRU + BRR)",
        spec="22 KB • RAW AUDIO",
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
        caption="MinGRU Language Model",
        spec="106K • 491 B RAM",
        platform="VMU",
        trans_in="lcd_wipe",
    ),

    # 21.0 - 22.0: VMU Tile Gen (466 B RAM) — finishes cat at bar 21.65 + 0.35-bar hold
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("vmu-cats", "take1/video.mkv", 12.0, 39.2, end=60.5)],
        caption="MinGRU Autoregressive Tile Gen",
        spec="45 KB • 466 B RAM",
        platform="VMU",
    ),

    # 22.0 - 23.0: VMU AI Shader Code Gen + Bytebeat — plasma launches DEAD-ON bar 22.50 (42.857s)!
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.245, 1.95, end=5.95)],
        caption="AI Shader Code Gen + Bytebeat",
        spec="24 KB • 512 B RAM",
        platform="VMU",
    ),

    # 23.0 - 23.5: 3-VMU Side-by-Side Hardware Wall (all 3 actively animating — fresh R/DADJOK +74 on left!)
    Seg(
        bars=0.5,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 12.0, 3.2, end=15.3),
            Shot("vmu-cats", "take1/video.mkv", 24.0, 42.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.3, 1.8, end=5.9),
        ],
        caption="3 Neural Nets • 512 B Each",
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

    # 25.0 - 26.5: Destructible 3DGS Boss — big Phase 1 boss + full-screen splat burst dead-on bar 26.25 boom!
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 10.3, 1.6, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 22.1, 2.05, end=25.6),
        ],
        cuts=[2.5],
        caption="Destructible 3DGS Boss",
        spec="UNRELEASED",
        platform="SNES",
    ),

    # 26.5 - 28.0: Outro — 100% bright diverse uncropped 4x4 live wall -> feathered vignette -> dcower.com/anachronisms
    Seg(
        bars=1.5,
        layout="outro_wall",
        shots=ALL_16,
    ),
]
