"""v15 Timeline (Viral Frame-0 Hero Mario Match-Cut, Cascading 386 Wall, Dieter Rams 3-Up Color Lock, Peak Arcade & soundtrack_v15.wav).

Contract (#514 + #608):
- 126.0 BPM, 28.0 bars = 53.3333 s (exact 3,200 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v15.wav (Act II 2-stage counter-hook, Act III OP-1 Rhodes/kalimba phone warmth, balanced Blue Solo).
- v15 upgrades:
  - P0 Viral Frame 0 Hero Mario (`3dgs/take2 @ 0.0s`, dynamic 3D lighting sweep -> zero-jump frontal shatter at b0.50!).
  - Cold Open C spec badge -> "106K PARAMS • 1998" (kills duplicate "512 BYTES", flashes 106K-to-512B ratio in first 3.5s!).
  - Title Triptych Col 1 (`persian386 @ src=0.0`) live-denoises alongside live SNES Mixer & VMU plasma.
  - Solo 386 front-loads ~0.40s crisp RGB static + smooth 8-step convergence paired with animated cascading 8 MB Memory Wall bars.
  - 3-Up SNES reordered left-to-right to exact cyan -> purple -> gold speed order (`TURBO GAN | HQ GAN | DIFFUSION`, silver cat centered!).
  - Seg 12 Arcade upgraded to peak-action 2-shot (0.21s ruleset finish -> 0.74s full-screen gems/meteors/lasers + live green RULE!).
  - Outro `b27.50` specular gold light sheen synced to final Am9 + glassy chime.
"""

# 16 diverse, 100%-complete exhibits for the uncropped 4x4 outro wall (BOTH 3DGS SNES games featured on Row 1!).
ALL_16 = [
    Shot("3dgs", "take1/video.mkv", 0.0, 1.5),
    Shot("proto-tube", "take2/video.mkv", 12.8, 1.0),
    Shot("proto-boss", "take1/video.mkv", 10.6, 1.0),
    Shot("arc", "take1/video.mkv", 15.8, 0.5, end=17.4),
    Shot("music", "take1/video.mkv", 18.0, 1.0),
    Shot("jit", "take1/video.mkv", 9.2, 1.0),
    Shot("demoscene", "take1/video.mkv", 22.0, 0.8, end=24.6),
    Shot("mesh", "take2/video.mkv", 7.5, 1.0),
    Shot("mixer", "take2/video.mkv", 14.5, 1.0),
    Shot("arcade", "take1/video.mkv", 12.3, 1.0),
    Shot("turtle", "take2/video.mkv", 21.2, 0.5, end=22.9),
    Shot("sketch", "take1/video.mkv", 1.5, 1.0),
    Shot("vmu-lm", "take1/video.mkv", 6.8, 0.5, end=7.5),
    Shot("vmu-cats", "take1/video.mkv", 59.0, 1.0, end=62.0),
    Shot("vmu-code", "take1/video.mkv", 4.3, 1.0, end=5.9),
    Shot("persian386", "steps", 6.0, 1.0),
]

IMPACTS = [
    (0.50,  "shatter"),     # 0.952s: Frontal Mario active splat detonation + granular scatter burst
    (12.00, "mixer_go"),    # 22.857s: Mixer PHASE 1 -> PHASE 2 emerald tally flare + power-on ping
    (14.65, "arc_pass"),    # 27.905s: Mini-ARC VERIFIED 72/72! emerald border pulse + chime
    (17.54, "ram_thud"),    # 33.410s: Doubled 1.90s RAM Collapse 512 B mechanical thud + VMU piezo lock
    (24.00, "tube_laser"),  # 45.714s: Specimen Tube feathered Gaussian cyan laser bloom + shimmer
    (26.25, "boss_boom"),   # 50.000s: Destructible 3DGS Boss peak core shatter + sub-boom
]

TIMELINE = [
    # ------------------------------------------------------------------ 3-ERA COLD OPEN (0.0 - 2.0)
    # 0.0 - 1.0: Frontal Hero Mario (`Y000`) dynamic 3D lighting sweep -> Zero-Jump Frontal Shatter Detonation!
    Seg(
        bars=1.0,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take2/video.mkv", 0.0, 2.8, end=2.7, crop=(50, 48, 206, 176)),
            Shot("3dgs", "take2/video.mkv", 23.4, 2.95, end=26.3, crop=(50, 48, 206, 176)),
        ],
        cuts=[2],
        caption="3D Gaussian Splatting",
        spec="1,532 SPLATS",
        platform="SNES",
        top_stamp="3D GAUSSIAN SPLATTING • SUPER NINTENDO",
        stamp_y=18,
    ),

    # 1.0 - 1.5: Cold Open B — Twin lasers blasting Destructible 3DGS Boss
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("proto-boss", "take1/video.mkv", 10.0, 2.0, end=12.1)],
        caption="Destructible 3D Boss",
        spec="21 MHz SUPERFX",
        platform="SNES",
        top_stamp="REAL CARTRIDGE ROMS • NO CLOUD",
        stamp_y=114,
    ),

    # 1.5 - 2.0: Cold Open C — 0.95s Shock-Tease: Translucent Smoke VMU live-typing Reddit AITA (106K params in 512 B!)
    Seg(
        bars=0.5,
        layout="cold_open_vmu",
        shots=[Shot("vmu-lm", "take1/video.mkv", 5.2, 2.5, end=7.5)],
        caption="Language Model on a Memory Card",
        spec="106K PARAMS • 1998",
        platform="VMU",
        top_stamp="AND A LANGUAGE MODEL IN 512 BYTES",
        stamp_y=18,
    ),

    # 2.0 - 3.0: Chronological Title Triptych — ALL 3 ERAS LIVE-ANIMATE TOGETHER!
    Seg(
        bars=1.0,
        layout="title_triptych",
        shots=[
            Shot("persian386", "steps", 0.0, 1.0),
            Shot("mixer", "take2/video.mkv", 14.5, 1.0),
            Shot("vmu-code", "take1/video.mkv", 4.3, 1.4, end=5.9),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & GEN (3.0 - 7.0)
    # 3.0 - 4.5: Explainer #1 — Decluttered 3DGS Bayer Trick + Star Fox Chip anchor!
    Seg(
        bars=1.5,
        layout="explainer_3dgs",
        caption="Faking 3D Shading Without a GPU",
        spec="SUPERFX • STAR FOX CHIP",
        platform="SNES",
    ),

    # 4.5 - 6.0: SOLO Intel 386 Diffusion + Animated Cascading 8 MB Memory Wall (front-loaded RGB static -> 8-step convergence!)
    Seg(
        bars=1.5,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="1989 PC Diffusion Image Gen",
        spec="9.4M PARAMS • 8 MB RAM",
        platform="386",
        trans_in="crt_collapse",
    ),

    # 6.0 - 7.0: 3-UP SNES AI Image Generation — Dieter Rams Cyan -> Purple -> Gold Order (silver cat centered!)
    Seg(
        bars=1.0,
        layout="split_3",
        shots=[
            Shot("cat-fast", "take1/video.mkv", 1.30, 3.55, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 10.2, 4.55, end=16.8),
            Shot("diffusion", "take1/video.mkv", 3.0, 21.8, end=34.6),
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
        trans_in="crt_collapse",
    ),

    # ------------------------------------------------------------------ ACT II: AI CODERS (7.0 - 15.0)
    # 7.0 - 8.5: Explainer #3 — Decluttered Self-Modifying SuperFX Machine Code (bright 360px MEANING column!)
    Seg(
        bars=1.5,
        layout="explainer_jit",
        caption="AI Writes Raw SNES Machine Code",
        spec="148K PARAMS • 43 B",
        platform="SNES",
        trans_in="sram_glint",
    ),

    # 8.5 - 9.5: Full-screen JIT Vortex + Tunnel execution in Cart SRAM
    Seg(
        bars=1.0,
        layout="single",
        shots=[
            Shot("jit", "take1/video.mkv", 9.1, 1.4),
            Shot("jit", "take1/video.mkv", 14.4, 1.4),
        ],
        cuts=[2],
        caption="AI Writes Raw SNES Machine Code",
        spec="RUNS NATIVE • 20 FPS",
        platform="SNES",
    ),

    # 9.5 - 11.5: Live AI Code Generation 2x2 Blitz (explicit PARAMS + glowing pixel heart on Quad 4!)
    Seg(
        bars=2.0,
        layout="quad_2x2",
        shots=[
            Shot("demoscene", "take1/video.mkv", 20.2, 1.15, end=24.6),
            Shot("mesh", "take2/video.mkv", 4.2, 2.2, end=10.8),
            Shot("turtle", "take2/video.mkv", 20.8, 0.75, end=22.9),
            Shot("sketch", "take1/video.mkv", 1.2, 1.85, end=4.4),
        ],
        tags=[
            "AI SHADER CODER · 146K PARAMS",
            "AI 3D MODEL · 150K PARAMS",
            "AI VECTOR ART · 153K PARAMS",
            "DRAW-TO-CODE · 223K PARAMS",
        ],
        caption="Live AI Code Generation",
        spec="4 SNES ROMS",
        platform="SNES",
    ),

    # 11.5 - 13.0: AI Invents a Playable Game (Act II Pt 2 counter-hook + Phase 2 dead-on b12.00 mixer_go!)
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("mixer", "take2/video.mkv", 8.5, 4.7, end=13.1),
            Shot("mixer", "take2/video.mkv", 14.0, 1.0),
        ],
        cuts=[2],
        phase_pills=[
            ("1. AI INVENTS ART + CODE", (226, 184, 87)),
            ("2. PLAYABLE AT 60 FPS", (74, 222, 128)),
        ],
        caption="AI Invents a Playable Game",
        spec="162K PARAMS • 60 FPS",
        platform="SNES",
    ),

    # 13.0 - 13.5: AI-Generated Arcade Games — Peak-Action 2-Shot (0.21s ruleset finish -> 0.74s dense gems/meteors/lasers!)
    Seg(
        bars=0.5,
        layout="single",
        shots=[
            Shot("arcade", "take1/video.mkv", 6.1, 2.0, end=6.6),
            Shot("arcade", "take1/video.mkv", 11.8, 1.6, end=13.5),
        ],
        cuts=[0.45],
        caption="AI-Generated Arcade Games",
        spec="156K PARAMS • 60 FPS",
        platform="SNES",
    ),

    # 13.5 - 15.0: SNES Solving Mini-ARC Puzzles (honest 6x6 Mini-ARC, exact b14.65 3-way hit + 73.7%!)
    Seg(
        bars=1.5,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.98, end=16.6)],
        caption="SNES Solving Mini-ARC Puzzles",
        spec="203K PARAMS • 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC AUDIO BRIDGE (15.0 - 17.0)
    # 15.0 - 17.0: Live AI Music on SNES — bold SOUND ON pill + bar 16.0 tracker zoom!
    Seg(
        bars=2.0,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Live AI Music on SNES",
        spec="55K PARAMS • RAW AUDIO",
        platform="SNES",
        trans_in="audio_relay",
    ),

    # ------------------------------------------------------------------ ACT III: COLOR-CODED 512 B VMU BENCH (17.0 - 23.0)
    # 17.0 - 18.0: DOUBLED 1.90s Animated 4-rung Memory Collapse Ladder (rungs 0.00/0.18/0.36/0.54 -> b17.54 lock!)
    Seg(
        bars=1.0,
        layout="slam_card",
        slam_lines=("NOW SHRINK IT TO 512 BYTES OF RAM.", "1998 DREAMCAST MEMORY CARD · 8-BIT"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
    ),

    # 18.0 - 20.0: SMOKE VMU + 512 B RAM X-Ray (bold 360px emerald hero banner + OP-1 Rhodes/kalimba warmth!)
    Seg(
        bars=2.0,
        layout="explainer_vmu",
        caption="Language Model on a Memory Card",
        spec="106K PARAMS • 491 B RAM",
        platform="VMU",
        trans_in="lcd_wipe",
    ),

    # 20.0 - 21.0: PEARL WHITE VMU + Live 24-Tile Stream (24/24 @ b20.66)
    Seg(
        bars=1.0,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 45.6, end=60.5)],
        caption="AI Image Gen in 512 Bytes",
        spec="129K PARAMS • 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 21.0 - 22.0: TRANSLUCENT BLUE VMU + 1-Bit Piezo Scope (balanced naked Bytebeat solo flips dead-on b21.50!)
    Seg(
        bars=1.0,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.245, 1.95, end=5.95)],
        caption="AI Writes Live Visuals + Sound",
        spec="79K PARAMS • 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 22.0 - 23.0: DOUBLED 1.90s 3-VMU Rack (Smoke + Pearl + Blue unite cleanly as snare roll builds!)
    Seg(
        bars=1.0,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 11.8, 2.2, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 30.0, 20.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.3, 1.4, end=5.9),
        ],
        caption="3 Neural Nets • 512 B Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: PLAYABLE SNES 3DGS GAMES & OUTRO (23.0 - 28.0)
    # 23.0 - 23.5: SuperFX 3D Gaussian Splatting Playable Games Slam Card!
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("NOW PUT 3DGS IN REAL SNES GAMES.", "PLAYABLE SUPERFX CARTRIDGES · 15–20 FPS"),
        slam_variant="proto_blueprint",
        accent=(226, 184, 87),
    ),

    # 23.5 - 24.5: Specimen Tube • 3DGS Game (TRON Finale Drop @ b23.50, cyan laser @ b24.00!)
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.5, 2.15, end=15.7)],
        caption="Specimen Tube • 3DGS Game",
        spec="580 SPLATS • 20 FPS",
        platform="SNES",
        trans_in="snes_mosaic",
    ),

    # 24.5 - 26.5: BIGGER 2.0-Bar Destructible 3DGS Boss Climax (core detonation dead-on b26.25 boss_boom!)
    Seg(
        bars=2.0,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 9.0, 1.98, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 20.7, 2.10, end=25.6),
        ],
        cuts=[3.5],
        caption="Destructible 3DGS Boss",
        spec="576 SPLATS • 15–20 FPS",
        platform="SNES",
    ),

    # 26.5 - 28.0: Outro — 3-frame Bayer bloom -> 100% 16-demo Wall -> dcower.com/anachronisms (+ b27.50 gold sheen!)
    Seg(
        bars=1.5,
        layout="outro_wall",
        shots=ALL_16,
        trans_in="bayer_bloom",
    ),
]
