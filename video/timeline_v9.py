"""v9 Timeline (Tactile Hardware Foley, Cinema Kinetics & Authentic Hardware Transitions).

Contract (#514 + #550):
- 126.0 BPM, 28.0 bars = 53.3333 s (exact 3,200 frames @ 60 fps), 1080x1080.
- Soundtrack: video/out/soundtrack_v9.wav (studio analog-electro master + 15+ frame-locked retro-silicon foley layers).
- v9 leaps:
  1. Continuous Spin -> Detonate -> Reform-as-Link Cold Open (Shot 2 starts intact @ 23.4s, explodes across b0.5->1.0!).
  2. Clean Tile-01 1:1 Pearl VMU Sweep (vmu-cats @ 3.0s, 45.6x -> both LCD & 6x4 grid draw 01..24 in lockstep!).
  3. Unified 548x900 Act III telemetry grid + physical 4-frame trans_vmu_swap bench slides (Smoke -> Pearl -> Blue!).
  4. Hardware transitions at every major act pivot (crt_collapse, sram_glint, audio_relay, lcd_wipe, vmu_swap, snes_mosaic, bayer_bloom).
  5. 6 frame-locked cinema-kinetic impact punches (shatter, mixer_go, arc_pass, ram_thud, tube_laser, boss_boom) + 2x2 ignition flares + kick-locked PVM tally LED pulse.
"""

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
    Shot("persian386", "steps", 6.0, 1.0),
]

# Frame-locked global impact punches (bar_pos, shells.apply_impact_punch mode)
IMPACTS = [
    (0.50,  "shatter"),     # 0.952s: Mario active splat detonation + granular scatter burst
    (13.00, "mixer_go"),    # 24.762s: Mixer PHASE 1 -> PHASE 2 emerald tally flare + power-on ping
    (15.65, "arc_pass"),    # 29.810s: ARC VERIFIED 72/72! emerald border pulse + chime
    (18.18, "ram_thud"),    # 34.629s: RAM Collapse Ladder 512 B mechanical thud + VMU piezo lock
    (24.50, "tube_laser"),  # 46.667s: Specimen Tube cyan laser slice phosphor bloom + shimmer
    (26.25, "boss_boom"),   # 50.000s: Destructible 3DGS Boss SNES BG-scroll shake + sub-boom
]

TIMELINE = [
    # ------------------------------------------------------------------ COLD OPEN (0.0 - 3.0)
    # 0.0 - 1.5: Continuous Spin -> Active Detonation (23.4s, 2.95x) -> Reform-as-Link in 7.5x edge-to-edge macro!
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

    # 2.0 - 3.0: Kinetic Title Slam — bright 3-column hardware triptych (1990 SNES | 1991 386 | 1998 VMU)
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

    # 6.5 - 8.0: GAN Split-Screen Duel — both start active & lock READY at 2.35s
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
    # 8.0 - 9.5: Explainer #3 — Self-Modifying JIT ($70:0130 -> PBR <- $70) entered via GSU-2 SRAM bank-switch glint!
    Seg(
        bars=1.5,
        layout="explainer_jit",
        caption="Self-Modifying GSU-2 JIT",
        spec="62 KB LM",
        platform="SNES",
        trans_in="sram_glint",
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

    # 10.5 - 12.5: AI Coding 2x2 Blitz (1 quad ignites per beat w/ 3-frame white-gold ignition flares!)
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

    # 12.5 - 14.0: AI Game + 4bpp Sprite Forge with PVM Broadcast Tally Phase Pill + b13.00 emerald flare!
    Seg(
        bars=1.5,
        layout="single",
        shots=[
            Shot("mixer", "take2/video.mkv", 8.5, 4.7, end=13.1),
            Shot("mixer", "take2/video.mkv", 14.0, 1.0),
        ],
        cuts=[2],
        phase_pills=[
            ("PHASE 1 • AI FORGES 4BPP SPRITES + CODE", (226, 184, 87)),
            ("PHASE 2 • LIVE 60 FPS AI GAME", (74, 222, 128)),
        ],
        caption="AI Game + Sprite Forge",
        spec="162K PARAMS",
        platform="SNES",
    ),

    # 14.0 - 14.5: AI 60 FPS Arcade Ruleset snap cut
    Seg(
        bars=0.5,
        layout="single",
        shots=[Shot("arcade", "take1/video.mkv", 5.7, 3.7, end=9.4)],
        caption="AI Arcade Ruleset Gen",
        spec="156K • 60 FPS",
        platform="SNES",
    ),

    # 14.5 - 16.0: Test-Time ARC Solver — exact b15.65 3-way hit + emerald border pulse!
    Seg(
        bars=1.5,
        layout="arc_with_strip",
        shots=[Shot("arc", "take1/video.mkv", 11.4, 1.98, end=16.6)],
        caption="Test-Time ARC Solver",
        spec="PASS@12 73.7%",
        platform="SNES",
    ),

    # ------------------------------------------------------------------ DIEGETIC AUDIO BRIDGE (16.0 - 18.0)
    # 16.0 - 18.0: DIEGETIC SNES MUSIC WINDOW — entered via 3-frame S-DSP audio relay transition!
    Seg(
        bars=2.0,
        layout="snes_music",
        shots=[Shot("music", "take1/video.mkv", 17.5, 1.0)],
        caption="Music Gen (MinGRU + BRR)",
        spec="22 KB • RAW AUDIO",
        platform="SNES",
        trans_in="audio_relay",
    ),

    # ------------------------------------------------------------------ ACT III: COLOR-CODED 512 B VMU BENCH (18.0 - 23.5)
    # 18.0 - 18.5: Animated 4-rung Memory Collapse Ladder (114.3ms mechanical cascade -> b18.18 512 B thud + piezo!)
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("NOW SHRINK IT TO 512 BYTES OF RAM.", "DREAMCAST VMU · 8-BIT LC8670"),
        slam_variant="ram_collapse",
        accent=(232, 93, 34),
    ),

    # 18.5 - 21.0: SMOKE VMU + 512 B WRAM X-Ray (unified 548x900 right bay!)
    Seg(
        bars=2.5,
        layout="explainer_vmu",
        caption="MinGRU Language Model",
        spec="106K • 491 B RAM",
        platform="VMU",
        trans_in="lcd_wipe",
    ),

    # 21.0 - 22.0: PEARL WHITE VMU + Live 24-Tile Stream (starts clean on Tile 01 @ 3.0s, 45.6x -> locks 24/24 @ b21.66!)
    Seg(
        bars=1.0,
        layout="vmu_tiles_split",
        shots=[Shot("vmu-cats", "take1/video.mkv", 3.0, 45.6, end=60.5)],
        caption="MinGRU Autoregressive Tile Gen",
        spec="45 KB • 466 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 22.0 - 23.0: TRANSLUCENT BLUE VMU + Live Codegen & Strictly-Gated T1 Piezo Scope (plasma dead-on b22.50!)
    Seg(
        bars=1.0,
        layout="vmu_code_split",
        shots=[Shot("vmu-code", "take1/video.mkv", 2.245, 1.95, end=5.95)],
        caption="AI Shader Code Gen + Bytebeat",
        spec="24 KB • 512 B RAM",
        platform="VMU",
        trans_in="vmu_swap",
    ),

    # 23.0 - 23.5: ALL THREE SHELLS (Smoke + Pearl + Blue) UNITE in the 3-VMU Rack!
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
    # 23.5 - 24.0: Live Animated GSU-2 Mode-3 Splat Coordinate Reticle Blueprint Slam Card!
    Seg(
        bars=0.5,
        layout="slam_card",
        slam_lines=("PLUS TWO UNRELEASED SNES 3DGS PROTOTYPES.", "REAL SUPER FX2 CARTRIDGE ROMS"),
        slam_variant="proto_blueprint",
        accent=(226, 184, 87),
    ),

    # 24.0 - 25.0: 3DGS Specimen Tube (cyan laser slice + tube bloom at b24.50!)
    Seg(
        bars=1.0,
        layout="single",
        shots=[Shot("proto-tube", "take2/video.mkv", 11.5, 2.15, end=15.7)],
        caption="3DGS Specimen Tube",
        spec="UNRELEASED",
        platform="SNES",
        trans_in="snes_mosaic",
    ),

    # 25.0 - 26.5: Destructible 3DGS Boss — SNES BG-scroll explosion shake dead-on b26.25 boom!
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

    # 26.5 - 28.0: Outro — 3-frame white-gold Bayer bloom bursting out of Boss explosion into 100% 16-demo Wall!
    Seg(
        bars=1.5,
        layout="outro_wall",
        shots=ALL_16,
        trans_in="bayer_bloom",
    ),
]
