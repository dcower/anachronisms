# Timeline for the Anachronistic Computing X launch video (v4).
# 22 bars at 91.60 BPM = 57.6 s, 1080x1080 @ 60 fps.
# Soundtrack: snes-ai-music (WATER style, 91.6 BPM, captured from bsnes).

ALL_16 = [
    Shot("3dgs", "take1/video.mkv", 29.5, 1.0),
    Shot("diffusion", "take1/video.mkv", 30.0, 2.0),
    Shot("cat-fast", "take1/video.mkv", 6.6, 1.0),
    Shot("cat-hq", "take1/video.mkv", 18.0, 1.0),
    Shot("music", "take1/video.mkv", 18.0, 1.0),
    Shot("jit", "take1/video.mkv", 9.0, 1.0),
    Shot("demoscene", "take1/video.mkv", 12.5, 1.0),
    Shot("mesh", "take2/video.mkv", 8.8, 1.0),
    Shot("mixer", "take1/video.mkv", 15.1, 1.0),
    Shot("arcade", "take1/video.mkv", 12.3, 1.0),
    Shot("turtle", "take2/video.mkv", 24.0, 1.0),
    Shot("sketch", "take1/video.mkv", 1.5, 1.0),
    Shot("arc", "take1/video.mkv", 15.8, 1.0),
    Shot("vmu-lm", "take1/video.mkv", 7.8, 1.0),
    Shot("vmu-cats", "take1/video.mkv", 34.0, 6.0),
    Shot("persian386", "take1/video.mkv", 2.8, 1.0),
]

TIMELINE = [
    # 0-1.5: Cold open — 3D Gaussian Splatting on SNES
    Seg(
        bars=1.5,
        shots=[
            Shot("3dgs", "take1/video.mkv", 8.0, 1.8),
            Shot("3dgs", "take1/video.mkv", 13.7, 1.8),
            Shot("3dgs", "take1/video.mkv", 29.6, 1.8),
            Shot("3dgs", "take1/video.mkv", 35.0, 1.8),
        ],
        caption="3D Gaussian Splatting",
        detail="1,532 splats",
        kicker="SNES",
    ),

    # 1.5-3: Title card over live 4x4 grid
    Seg(
        bars=1.5,
        layout="card",
        shots=ALL_16,
        card_text=[
            ("ANACHRONISTIC COMPUTING", F_MONO, 22, ACCENT, W // 2, 410, "mm"),
            ("Modern ML on", F_SANS_BOLD, 78, FG, W // 2, 502, "mm"),
            ("1990s hardware.", F_SANS_BOLD, 78, FG, W // 2, 592, "mm"),
            ("SNES · Dreamcast VMU · Intel 386", F_MONO, 22, FG2, W // 2, 676, "mm"),
        ],
    ),

    # 3-4.5: Rectified-flow pixel diffusion on SNES
    Seg(
        bars=1.5,
        shots=[Shot("diffusion", "take1/video.mkv", 1.5, 9.5)],
        caption="Rectified-Flow Diffusion",
        detail="188 KB",
        kicker="SNES",
    ),

    # 4.5-6: Progressive 8-step Rectified-Flow Diffusion on 386 PC (real step_00..step_08 + 128x128 final!)
    Seg(
        bars=1.5,
        shots=[Shot("persian386", "take1/video.mkv", 0.0, 1.15)],
        caption="Rectified-Flow Diffusion",
        detail="9.3M params",
        kicker="386",
    ),

    # 6-7: GAN Image Gen on SNES (5.2s turbo)
    Seg(
        bars=1,
        shots=[Shot("cat-fast", "take1/video.mkv", 1.5, 3.0)],
        caption="GAN Image Gen (5.2s)",
        detail="66K params",
        kicker="SNES",
    ),

    # 7-7.75: 32-Slice GAN Image Gen on SNES
    Seg(
        bars=0.75,
        shots=[Shot("cat-hq", "take1/video.mkv", 5.0, 7.5)],
        caption="32-Slice GAN Image Gen",
        detail="214K params",
        kicker="SNES",
    ),

    # 7.75-8.75: 3D Gaussian Splatting (VFX pass) — same name as original!
    Seg(
        bars=1,
        shots=[
            Shot("3dgs", "take2/video.mkv", 15.6, 2.5),
            Shot("3dgs", "take2/video.mkv", 27.5, 2.0),
            Shot("3dgs", "take2/video.mkv", 33.8, 1.5),
            Shot("3dgs", "take2/video.mkv", 39.8, 1.5),
        ],
        caption="3D Gaussian Splatting",
        detail="1,532 splats",
        kicker="SNES",
    ),

    # 8.75-9.75: Music Gen (MinGRU + BRR Synth) — no "3-CPU"!
    Seg(
        bars=1,
        shots=[
            Shot("music", "take1/video.mkv", 18.0, 1.0),
            Shot("music", "take1/video.mkv", 32.0, 1.0),
        ],
        caption="Music Gen (MinGRU + BRR Synth)",
        detail="22 KB",
        kicker="SNES",
    ),

    # 9.75-11.25: Self-Modifying JIT on SNES SuperFX
    Seg(
        bars=1.5,
        shots=[
            Shot("jit", "take1/video.mkv", 9.0, 1.5),
            Shot("jit", "take1/video.mkv", 15.0, 1.5),
            Shot("jit", "take1/video.mkv", 21.0, 1.5),
        ],
        caption="Self-Modifying JIT",
        detail="62 KB LM",
        kicker="SNES",
    ),

    # 11.25-12: AI Demoscene Shader Coder on SNES
    Seg(
        bars=0.75,
        shots=[
            Shot("demoscene", "take1/video.mkv", 12.2, 1.5),
            Shot("demoscene", "take1/video.mkv", 16.0, 1.5),
        ],
        caption="AI Demoscene Shader Coder",
        detail="146K params",
        kicker="SNES",
    ),

    # 12-13.25: AI 3D CSG Polygon Coder
    Seg(
        bars=1.25,
        shots=[
            Shot("mesh", "take2/video.mkv", 8.8, 1.5),
            Shot("mesh", "take2/video.mkv", 20.0, 1.5),
            Shot("mesh", "take2/video.mkv", 31.2, 1.5),
        ],
        caption="AI 3D CSG Polygon Coder",
        detail="150K params",
        kicker="SNES",
    ),

    # 13.25-14.5: AI Game + 4bpp Sprite Synth
    Seg(
        bars=1.25,
        shots=[
            Shot("mixer", "take1/video.mkv", 6.5, 2.5),
            Shot("mixer", "take1/video.mkv", 15.0, 1.0),
        ],
        caption="AI Game + Sprite Synth",
        detail="162K params",
        kicker="SNES",
    ),

    # 14.5-15.25: AI 60 FPS Arcade Ruleset Gen
    Seg(
        bars=0.75,
        shots=[Shot("arcade", "take1/video.mkv", 12.0, 1.0)],
        caption="AI 60 FPS Arcade Ruleset Gen",
        detail="156K params",
        kicker="SNES",
    ),

    # 15.25-16: AI Vector Turtle Bytecode
    Seg(
        bars=0.75,
        shots=[Shot("turtle", "take2/video.mkv", 22.0, 3.0)],
        caption="AI Vector Turtle Bytecode",
        detail="153K params",
        kicker="SNES",
    ),

    # 16-16.75: Residual Vector Synth
    Seg(
        bars=0.75,
        shots=[Shot("sketch", "take1/video.mkv", 1.2, 2.5)],
        caption="Residual Vector Synth",
        detail="63 KB LM",
        kicker="SNES",
    ),

    # 16.75-17.5: Best-of-12 Program Synth (Mini-ARC)
    Seg(
        bars=0.75,
        shots=[Shot("arc", "take1/video.mkv", 2.4, 4.0)],
        caption="Best-of-12 Program Synth",
        detail="58 KB LM",
        kicker="SNES",
    ),

    # 17.5-18.75: MinGRU Language Model (491 B RAM) on VMU
    Seg(
        bars=1.25,
        shots=[
            Shot("vmu-lm", "take1/video.mkv", 5.5, 1.0),
            Shot("vmu-lm", "take1/video.mkv", 12.2, 1.0),
        ],
        caption="MinGRU Language Model",
        detail="106K params",
        kicker="VMU",
    ),

    # 18.75-19.5: MinGRU Autoregressive Tile Gen (no "cat"!)
    Seg(
        bars=0.75,
        shots=[Shot("vmu-cats", "take1/video.mkv", 12.0, 23.0)],
        caption="MinGRU Tile Gen (466 B RAM)",
        detail="45 KB",
        kicker="VMU",
    ),

    # 19.5-20.25: MinGRU Shader VM + Bytebeat
    Seg(
        bars=0.75,
        shots=[
            Shot("vmu-code", "take1/video.mkv", 3.5, 1.0),
            Shot("vmu-code", "take1/video.mkv", 10.5, 1.0),
        ],
        caption="MinGRU Shader VM + Bytebeat",
        detail="24 KB",
        kicker="VMU",
    ),

    # 20.25-21: Unreleased 3DGS game prototypes
    Seg(
        bars=0.375,
        shots=[Shot("proto-tube", "take1/video.mkv", 5.0, 1.5)],
        caption="3DGS Specimen Tube",
        detail="Prototype",
        kicker="SNES",
    ),
    Seg(
        bars=0.375,
        shots=[Shot("proto-boss", "take1/video.mkv", 2.0, 1.5)],
        caption="Destructible 3DGS Boss",
        detail="Prototype",
        kicker="SNES",
    ),

    # 21-22: Outro — https://dcower.com/anachronisms
    Seg(
        bars=1,
        layout="card",
        shots=ALL_16,
        card_text=[
            ("ANACHRONISTIC COMPUTING", F_MONO, 22, ACCENT, W // 2, 468, "mm"),
            ("dcower.com/anachronisms", F_SANS_BOLD, 62, FG, W // 2, 556, "mm"),
        ],
    ),
]
