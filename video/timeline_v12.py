"""v12 Timeline (70% Explainer Declutter, Plain-English + ML-Precision Copy, 19/19 Exhibits Live via 3-Up SNES Image Gen).

Contract (#514 + #582):
- 126.0 BPM, 28.0 bars = 53.3333 s (exact 3,200 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v10.wav (locked 10/10 beat-grid timing while isolating the v12 copy/declutter leap).
- v12 upgrades:
  - Seg 6 upgraded from 2-up to 3-up (`split_3`): Diffusion (54K) | Turbo GAN (66K) | HQ GAN (214K) -> ALL 19/19 exhibits live!
  - Fixed Seg 6 `cat-hq` completion (`end=16.8, speed=2.85`) -> zero unfinished bottom black bar.
  - Seg 9 Quad 4 `sketch` swapped to glowing cyan->gold pixel heart (`take1 @ 1.2s, end=4.4s`).
  - Seg 1 Cold Open `stamp_y=18` + `1.022x` recoil -> guaranteed Mario cap headroom.
  - Seg 18 `vmu_rack` & Seg 22 `ALL_16` nudged so `vmu-lm` and `vmu-cats` complete cleanly without mid-word cutoffs or cursors.
  - Plain-English + ML-accurate captions/specs across all 22 segments (Star Fox chip anchor, zero cryptic jargon, zero `(SNES Game)` parens).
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
    Shot("vmu-lm", "take1/video.mkv", 6.8, 1.0),
    Shot("vmu-cats", "take1/video.mkv", 59.0, 1.0, end=62.0),
    Shot("vmu-code", "take1/video.mkv", 4.3, 1.0, end=5.9),
    Shot("persian386", "steps", 6.0, 1.0),
]

IMPACTS = [
    (0.50,  "shatter"),     # 0.952s: Mario active splat detonation + granular scatter burst
    (13.00, "mixer_go"),    # 24.762s: Mixer PHASE 1 -> PHASE 2 emerald tally flare + power-on ping
    (15.65, "arc_pass"),    # 29.810s: ARC VERIFIED 72/72! emerald border pulse + chime
    (18.18, "ram_thud"),    # 34.629s: RAM Collapse Ladder 512 B mechanical thud + VMU piezo lock
    (24.50, "tube_laser"),  # 46.667s: Specimen Tube feathered Gaussian cyan laser bloom + shimmer
    (26.25, "boss_boom"),   # 50.000s: Destructible 3DGS Boss SNES BG-scroll shake + sub-boom
]

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.0 - 3.0)
    # 0.0 - 1.5: Continuous Spin -> Active Detonation -> Reform-as-Link in 7.5x macro
    Seg(
        bars=1.5,
        layout="cold_open_3dgs",
        shots=[
            Shot("3dgs", "take1/video.mkv", 0.0, 2.6, end=3.0, crop=(58, 48, 198, 176)),
            Shot("3dgs", "take2/video.mkv", 23.4, 2.95, end=26.3, crop=(50, 48, 206, 176)),
            Shot("3dgs", "take2/video.mkv", 37.8, 2.7, end=40.5, crop=(56, 48, 200, 176)),
        ],
        cuts=[2, 4],
        caption="3D Gaussian Splatting",
        spec="1,532 SPLATS",
        platform="SNES",
        top_stamp="3D GAUSSIAN SPLATTING • SUPER NINTENDO",
        stamp_y=18,
    ),

    # 1.5 - 2.0: Cold Open B — Twin lasers blasting Destructible 3DGS Boss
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

    # 2.0 - 3.0: Chronological Title Triptych — [1989 Intel 386 | 1990 Super Nintendo | 1998 Dreamcast VMU]
    Seg(
        bars=1.0,
        layout="title_triptych",
        shots=[
            Shot("persian386", "steps", 3.0, 1.0),
            Shot("mixer", "take2/video.mkv", 14.5, 1.0),
            Shot("vmu-lm", "take1/video.mkv", 6.8, 1.0),
        ],
    ),

    # ------------------------------------------------------------------ ACT I: GRAPHICS & GEN (3.0 - 8.0)
    # 3.0 - 4.5: Explainer #1 — Decluttered 3DGS Bayer Trick + Star Fox Chip anchor!
    Seg(
        bars=1.5,
        layout="explainer_3dgs",
        caption="Faking 3D Shading Without a GPU",
        spec="SUPERFX • STAR FOX CHIP",
        platform="SNES",
    ),

    # 4.5 - 6.5: SOLO Intel 386 Diffusion + Honest 8 MB MS-DOS Memory Wall (7.22 / 8.00 MB!)
    Seg(
        bars=2.0,
        layout="solo_386",
        shots=[Shot("persian386", "steps", 0.0, 1.0)],
        caption="1989 PC Diffusion Image Gen",
        spec="9.4M PARAMS • 8 MB RAM",
        platform="386",
        trans_in="crt_collapse",
    ),

    # 6.5 - 8.0: NEW 3-UP SNES AI Image Generation — ALL 19/19 exhibits represented, ALL 3 lock READY!
    Seg(
        bars=1.5,
        layout="split_3",
        shots=[
            Shot("diffusion", "take1/video.mkv", 3.0, 12.6, end=34.6),
            Shot("cat-fast", "take1/video.mkv", 1.30, 2.25, end=6.45),
            Shot("cat-hq", "take1/video.mkv", 10.2, 2.85, end=16.8),
        ],
        tags=[
            "DIFFUSION · 54K PARAMS",
            "TURBO GAN · 66K PARAMS",
            "HQ GAN · 214K PARAMS",
        ],
        header_text="3 AI IMAGE MODELS  ·  ALL ON SNES",
        caption="SNES AI Image Generation",
        spec="100% ON-CHIP",
        platform="SNES",
        trans_in="crt_collapse",
    ),

    # ------------------------------------------------------------------ ACT II: AI CODERS (8.0 - 16.0)
    # 8.0 - 9.5: Explainer #3 — Decluttered Self-Modifying SuperFX Machine Code
    Seg(
        bars=1.5,
        layout="explainer_jit",
        caption="AI Writes Raw SNES Machine Code",
        spec="148K PARAMS • 43 B",
        platform="SNES",
        trans_in="sram_glint",
    ),

    # 9.5 - 10.5: Full-screen JIT Vortex + Tunnel execution in Cart SRAM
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

    # 10.5 - 12.5: 4 AIs Writing Live Code 2x2 Blitz (with glowing cyan->gold pixel heart on Quad 4!)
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
            "AI SHADER CODER · 146K",
            "AI 3D MODEL CODER · 150K",
            "AI VECTOR ART · 153K",
            "DRAW-TO-CODE AI · 223K",
        ],
        caption="4 AIs Writing Live Code",
        spec="4 SNES ROMS",
        platform="SNES",
    ),

    # 12.5 - 14.0: AI Invents a Playable Game with PVM Broadcast Tally Phase Pill!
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

    # 14.0 - 14.5: AI-Generated Arcade Games snap cut
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("arcade", "take1/video.mkv", 5.7, 3.7, end=9.4)],
        caption="AI-Generated Arcade Games",
        spec="156K PARAMS • 60 FPS",
        platform="SNES",
    ),

    # 14.5 - 16.0: SNES Solving ARC-AGI Puzzles — exact b15.65 3-way hit + 73.7%!
    Seg(
        bars=1.5,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.98, end=16.6)],
        caption="SNES Solving ARC-AGI Puzzles",
        spec="203K PARAMS • 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC AUDIO BRIDGE (16.0 - 18.0)
    # 16.0 - 18.0: Live AI Music on SNES — bold SOUND ON pill + bar 17.0 tracker zoom!
    Seg(
        bars=2.0,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Live AI Music on SNES",
        spec="55K MinGRU • RAW AUDIO",
        platform="SNES",
        trans_in="audio_relay",
    ),

    # ------------------------------------------------------------------ ACT III: COLOR-CODED 512 B VMU BENCH (18.0 - 23.5)
    # 18.0 - 18.5: Animated 4-rung Memory Collapse Ladder (80 GB -> 8 MB -> 64 KB -> 512 B!)
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("NOW SHRINK IT TO 512 BYTES OF RAM.", "1998 DREAMCAST MEMORY CARD · 8-BIT"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
    ),

    # 18.5 - 21.0: SMOKE VMU + Decluttered 512 B RAM X-Ray
    Seg(
        bars=2.5,
        layout="explainer_vmu",
        caption="Language Model on a Memory Card",
        spec="106K PARAMS • 491 B RAM",
        platform="VMU",
        trans_in="lcd_wipe",
    ),

    # 21.0 - 22.0: PEARL WHITE VMU + Live 24-Tile Stream
    Seg(
        bars=1.0,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 45.6, end=60.5)],
        caption="AI Image Gen in 512 Bytes",
        spec="129K PARAMS • 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 22.0 - 23.0: TRANSLUCENT BLUE VMU + Strictly-Gated 1-Bit Beeper Scope
    Seg(
        bars=1.0,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.245, 1.95, end=5.95)],
        caption="AI Writes Live Visuals + Sound",
        spec="79K PARAMS • 486 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 23.0 - 23.5: ALL THREE SHELLS (Smoke + Pearl + Blue) UNITE — complete joke + finished cursor-free cat!
    Seg(
        bars=0.5,
        layout="vmu_rack",
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 13.2, 2.8, end=15.6),
            Shot("vmu-cats", "take1/video.mkv", 44.0, 26.0, end=60.5),
            Shot("vmu-code", "take1/video.mkv", 4.3, 1.8, end=5.9),
        ],
        caption="3 Neural Nets • 512 B Each",
        spec="1998 MEMORY CARD",
        platform="VMU",
    ),

    # ------------------------------------------------------------------ ACT IV: PLAYABLE SNES 3DGS GAMES & OUTRO (23.5 - 28.0)
    # 23.5 - 24.0: SuperFX 3D Gaussian Splatting Playable Games Slam Card!
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("NOW PUT 3DGS IN REAL SNES GAMES.", "PLAYABLE SUPERFX CARTRIDGES · 15–20 FPS"),
        slam_variant="proto_blueprint",
        accent=(226, 184, 87),
    ),

    # 24.0 - 25.0: Specimen Tube • 3DGS Game
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.5, 2.15, end=15.7)],
        caption="Specimen Tube • 3DGS Game",
        spec="580 SPLATS • 20 FPS",
        platform="SNES",
        trans_in="snes_mosaic",
    ),

    # 25.0 - 26.5: Destructible 3DGS Boss
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("proto-boss", "take1/video.mkv", 10.3, 1.6, end=12.3),
            Shot("proto-boss", "take1/video.mkv", 22.1, 2.05, end=25.6),
        ],
        cuts=[2.5],
        caption="Destructible 3DGS Boss",
        spec="576 SPLATS • DESTRUCT",
        platform="SNES",
    ),

    # 26.5 - 28.0: Outro — 3-frame Bayer bloom -> 100% 16-demo Wall (incl. BOTH 3DGS games!) -> dcower.com/anachronisms
    Seg(
        bars=1.5,
        layout="outro_wall",
        shots=ALL_16,
        trans_in="bayer_bloom",
    ),
]
