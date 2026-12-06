"""Capture authentic Sanyo LC8670 animated GIF & 4-vibe screenshot grid for `VMU CODE`.

Every LCD frame is rendered directly from the real `vmu_bytecode.vms` ROM executing
on the cycle-accurate C Sanyo LC8670 emulator (`lc8670_emu.c`).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

from verify_golden import read_syms
from vmu_emu import BTN_A, BTN_UP, VMUEmulator

ROM_DIR = Path(__file__).resolve().parent
ML_DIR = ROM_DIR.parent / "ml"
BRAIN_DIR = Path("/Users/dcower/.gemini/antigravity/brain/199ee2f9-d8ef-413e-8e73-4ec01f93b99c")

# Authentic reflective olive-green Dreamcast VMU LCD palette
BG_LCD = (158, 179, 147)
FG_LCD = (24, 38, 28)
GRID_LCD = (146, 167, 136)
BEZEL = (34, 41, 50)
PANEL_BG = (22, 27, 34)
BORDER = (86, 102, 84)
TEXT_FG = (224, 236, 220)
TEXT_MUTED = (148, 168, 152)
ACCENT = (116, 214, 152)


def render_vmu_frame(emu: VMUEmulator, scale: int = 6, footer: str = "") -> Image.Image:
    """Render current 48x32 VMU LCD + hardware icons inside a clean dark bezel."""
    px = emu.get_lcd_pixels()
    icons = emu.get_icons()
    w_lcd = 48 * scale
    h_lcd = 32 * scale
    pad = 12
    icon_h = 22
    foot_h = 22 if footer else 0
    W = w_lcd + pad * 2
    H = h_lcd + pad * 2 + icon_h + foot_h

    img = Image.new("RGB", (W, H), BEZEL)
    draw = ImageDraw.Draw(img)

    # Olive LCD glass
    draw.rounded_rectangle(
        [pad - 3, pad - 3, pad + w_lcd + 2, pad + h_lcd + icon_h + 2],
        radius=5,
        fill=BG_LCD,
        outline=BORDER,
        width=2,
    )

    # 48x32 pixel matrix with subtle LCD sub-pixel grid
    for y in range(32):
        y0 = pad + y * scale
        row = px[y]
        for x in range(48):
            x0 = pad + x * scale
            color = FG_LCD if row[x] else BG_LCD
            draw.rectangle([x0, y0, x0 + scale - 1, y0 + scale - 1], fill=color)
            if not row[x] and scale >= 5:
                draw.line([(x0, y0 + scale - 1), (x0 + scale - 1, y0 + scale - 1)], fill=GRID_LCD)
                draw.line([(x0 + scale - 1, y0), (x0 + scale - 1, y0 + scale - 1)], fill=GRID_LCD)

    # Hardware XRAM Bank 2 icons (FILE / GAME / CLK / FLSH)
    iy = pad + h_lcd + 6
    labels = [("FILE", icons["file"]), ("GAME", icons["game"]), ("CLK", icons["clock"]), ("FLSH", icons["flash"])]
    for i, (lbl, on) in enumerate(labels):
        ix = pad + 8 + i * (w_lcd // 4)
        col = FG_LCD if on else (128, 148, 118)
        draw.rectangle([ix, iy + 2, ix + 8, iy + 10], outline=col, fill=col if on else None)
        draw.text((ix + 12, iy + 1), lbl, fill=col)

    if footer:
        draw.text((pad, pad + h_lcd + icon_h + 7), footer, fill=TEXT_FG)

    return img


def capture_demo_and_grid(
    rom_path: Path,
    golden_path: Path,
    out_gif: Path,
    out_grid: Path,
    out_ss_dir: Path,
) -> None:
    rom = rom_path.read_bytes()
    syms = read_syms(rom)
    golden = json.loads(golden_path.read_text())

    # Pick one iconic golden case per vibe (PLASMA, RADAR, WAVES, MATRIX)
    vibe_order = ["PLASMA", "RADAR", "WAVES", "MATRIX"]
    picked: Dict[str, Dict] = {}
    for case in golden["cases"]:
        v = case["vibe"]
        if v not in picked:
            picked[v] = case
    cases = [picked[v] for v in vibe_order if v in picked]
    assert len(cases) == 4, f"Expected all 4 vibes in golden_tests.json, got {list(picked)}"

    out_gif.parent.mkdir(parents=True, exist_ok=True)
    out_grid.parent.mkdir(parents=True, exist_ok=True)
    out_ss_dir.mkdir(parents=True, exist_ok=True)

    gif_frames: List[Image.Image] = []
    gif_durs: List[int] = []

    # 1. Boot Splash
    emu = VMUEmulator(rom)
    assert emu.run(500_000) == 2
    splash_img = render_vmu_frame(emu, scale=6, footer="BOOT SPLASH | 486/512B WRAM")
    emu.save_lcd_png(out_ss_dir / "vmu_bytecode_splash.png", scale=8, bezel=True)
    emu.save_lcd_png(BRAIN_DIR / "vmu_bytecode_splash.png", scale=8, bezel=True)
    gif_frames.append(splash_img)
    gif_durs.append(1200)

    grid_tiles: List[Tuple[str, str, Image.Image]] = []

    for ci, case in enumerate(cases):
        vibe_id = int(case["vibe_id"])
        vibe = case["vibe"]
        seed = int(case["seed"])
        temp_mul = int(case["temp_mul"])
        asm_str = case["asm"]
        prog_len = len(case["prog"])

        emu = VMUEmulator(rom)
        assert emu.run(500_000) == 2

        emu.state.ram[0][0x5E] = seed & 0xFF
        emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
        emu.state.ram[0][0x60] = temp_mul & 0xFF
        emu.state.ram[0][0x61] = vibe_id & 0xFF
        emu.set_buttons(BTN_A)

        # Capture token-by-token LLM bytecode writing!
        step_idx = 0
        while True:
            rc = emu.run(5_000_000, stop_pc=syms["after_ssm_step"])
            emu.set_buttons(0)
            if rc != 1:
                break
            # Advance a tiny bit past after_ssm_step so draw_opcode_mnem renders the token!
            emu.step()
            # Run until next after_ssm_step or gen_done_hook? Even cleaner: stop right before next ssm_step
            # Actually after_ssm_step is right before storing/drawing; let's capture AFTER drawing by running
            # to the next after_ssm_step or gen_done_hook, so every step shows the previous token cleanly!
            if step_idx > 0:
                gif_frames.append(
                    render_vmu_frame(emu, scale=6, footer=f"AI WRITING {vibe} ({step_idx}B)...")
                )
                gif_durs.append(110)
            step_idx += 1
            if step_idx >= prog_len:
                break
            # Check if we just generated HALT (27)
            if emu.read_ram(0, 0x62) == 27:
                break

        # Finish to gen_done_hook -> full written bytecode visible!
        assert emu.run(3_000_000, stop_pc=syms["gen_done_hook"]) == 1
        gif_frames.append(
            render_vmu_frame(emu, scale=6, footer=f"{vibe} #{seed:04X} | {prog_len}B WRITTEN!")
        )
        gif_durs.append(650)

        if ci == 0:
            emu.save_lcd_png(out_ss_dir / "vmu_bytecode_codegen.png", scale=8, bezel=True)
            emu.save_lcd_png(BRAIN_DIR / "vmu_bytecode_codegen.png", scale=8, bezel=True)

        emu.step()

        # Execute live animated shader for 20 frames (t = 0 .. 19)!
        n_anim = 20
        saved_tile = None
        for t in range(n_anim):
            assert emu.run(2_000_000, stop_pc=syms["frame_done_hook"]) == 1
            t1lr = emu.read_ram(0, 0xBC)
            freq_hz = int(round((32768.0 / 6.0) / max(1, 256 - t1lr)))
            frame_img = render_vmu_frame(
                emu, scale=6, footer=f"{vibe} LIVE t={t:02d} | PIEZO {freq_hz:3d}Hz"
            )
            gif_frames.append(frame_img)
            gif_durs.append(110)

            if t == 4:
                saved_tile = render_vmu_frame(emu, scale=6)
                emu.save_lcd_png(out_ss_dir / f"vmu_shader_{vibe.lower()}.png", scale=8, bezel=True)

            # On RADAR (ci == 1), demonstrate live Up-button Disasm View toggle at t=10!
            if ci == 1 and t == 10:
                emu.step()
                emu.set_buttons(BTN_UP)
                assert emu.run(2_000_000) == 2
                emu.set_buttons(0)
                dis_img = render_vmu_frame(emu, scale=6, footer=f"UP: DISASM ({prog_len}B CODE)")
                gif_frames.append(dis_img)
                gif_durs.append(950)
                emu.save_lcd_png(out_ss_dir / "vmu_bytecode_disasm.png", scale=8, bezel=True)
                emu.save_lcd_png(BRAIN_DIR / "vmu_bytecode_disasm.png", scale=8, bezel=True)
                # Release Up button cleanly so PREV_P3 updates to $FF, then press Up again!
                emu.set_buttons(0)
                assert emu.run(500_000) == 2
                emu.set_buttons(BTN_UP)
                assert emu.run(2_000_000, stop_pc=syms["frame_done_hook"]) == 1
                emu.set_buttons(0)

            emu.step()

        assert saved_tile is not None
        grid_tiles.append((f"{vibe} #{seed:04X} ({prog_len}B)", asm_str, saved_tile))

    # Save animated hero GIF (optimized palette)
    pal_frames = [f.convert("P", palette=Image.ADAPTIVE, colors=32) for f in gif_frames]
    pal_frames[0].save(
        out_gif,
        save_all=True,
        append_images=pal_frames[1:],
        duration=gif_durs,
        loop=0,
        optimize=True,
    )
    print(f"[OK] Saved hero GIF {out_gif} ({len(gif_frames)} frames, {out_gif.stat().st_size // 1024} KB)")

    # Build 2x2 4-vibe grid PNG with bytecode captions!
    tw, th = grid_tiles[0][2].size
    cap_h = 34
    gap = 14
    header_h = 36
    grid_w = gap + tw * 2 + gap * 2
    grid_h = header_h + gap + (th + cap_h) * 2 + gap * 2
    grid = Image.new("RGB", (grid_w, grid_h), PANEL_BG)
    gdraw = ImageDraw.Draw(grid)
    gdraw.text(
        (gap, 12),
        "VMU CODE (1998 Dreamcast VMU | 486B WRAM) - AI-Written Bytecode Shaders",
        fill=ACCENT,
    )

    for i, (title, asm_str, tile) in enumerate(grid_tiles):
        r, c = divmod(i, 2)
        x0 = gap + c * (tw + gap)
        y0 = header_h + gap + r * (th + cap_h + gap)
        grid.paste(tile, (x0, y0))
        gdraw.text((x0 + 4, y0 + th + 4), title, fill=TEXT_FG)
        # Truncate or wrap bytecode asm cleanly
        asm_line = asm_str if len(asm_str) <= 46 else asm_str[:43] + "..."
        gdraw.text((x0 + 4, y0 + th + 18), asm_line, fill=TEXT_MUTED)

    grid.save(out_grid)
    grid.save(BRAIN_DIR / "vmu_bytecode_4vibe_grid.png")
    print(f"[OK] Saved 4-vibe grid PNG {out_grid} & {BRAIN_DIR / 'vmu_bytecode_4vibe_grid.png'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vms", type=Path, default=ROM_DIR / "out" / "vmu_bytecode.vms")
    ap.add_argument("--golden", type=Path, default=ML_DIR / "out" / "golden_tests.json")
    ap.add_argument("--out-gif", type=Path, default=ROM_DIR / "out" / "gifs" / "vmu_bytecode_demo.gif")
    ap.add_argument("--out-grid", type=Path, default=ROM_DIR / "out" / "screenshots" / "vmu_bytecode_4vibe_grid.png")
    ap.add_argument("--out-ss", type=Path, default=ROM_DIR / "out" / "screenshots")
    args = ap.parse_args()
    capture_demo_and_grid(args.vms, args.golden, args.out_gif, args.out_grid, args.out_ss)


if __name__ == "__main__":
    main()
