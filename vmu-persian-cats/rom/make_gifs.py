"""Capture authentic, frame-by-frame animated GIFs directly from real Sanyo LC8670
emulator execution of `vmu_cats.vms` (`CAT512`).

ZERO fakes: every single pixel and every `GAME`/`FLSH` icon state in every frame
is read directly from the emulated Dreamcast VMU's 192-byte XRAM framebuffer.

Outputs (in `vmu-persian-cats/rom/out/gifs/`):
  1. `vmu_cats_demo.gif`: Hero reel — cold boot Persian cat splash -> live tile-by-tile
     generation across 4 Persian cats (showing active 8x8 tile box + `FLSH` icon pulse
     as the LC8670 synthesizes each tile, plus a live `Up` COAT/SEED/TEMP HUD toggle!).
  2. `vmu_cats_grid.gif`: 2x2 synchronized animated VMU LCD grid generating 4 distinct
     Persian cats side-by-side tile-by-tile.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw
from vmu_emu import BTN_A, BTN_UP, VMUEmulator

ROM_DIR = Path(__file__).resolve().parent

# Authentic reflective olive-green 1998 Sega Dreamcast VMU LCD palette
BG_LCD   = (158, 179, 147)
FG_LCD   = (24, 38, 28)
GRID_LCD = (146, 167, 136)
BEZEL    = (42, 49, 58)
BORDER   = (90, 104, 88)
ICON_OFF = (134, 155, 124)

GIF_PALETTE_COLORS = [BEZEL, BORDER, BG_LCD, GRID_LCD, FG_LCD, ICON_OFF]


def render_vmu_frame(emu: VMUEmulator, scale: int = 6) -> Image.Image:
    """Render current 48x32 XRAM LCD + XBNK 2 hardware icons to a crisp PIL RGB image."""
    px = emu.get_lcd_pixels()
    icons = emu.get_icons()

    w_lcd = 48 * scale
    h_lcd = 32 * scale
    pad_x = 14
    pad_top = 14
    icon_h = 20
    pad_bot = 12
    W = w_lcd + 2 * pad_x
    H = h_lcd + pad_top + icon_h + pad_bot

    img = Image.new("RGB", (W, H), BEZEL)
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [pad_x - 6, pad_top - 6, pad_x + w_lcd + 5, pad_top + h_lcd + icon_h + 2],
        radius=6,
        fill=BG_LCD,
        outline=BORDER,
        width=2,
    )

    gap = 1 if scale >= 5 else 0
    for y in range(32):
        y0 = pad_top + y * scale
        y1 = y0 + scale - 1 - gap
        for x in range(48):
            x0 = pad_x + x * scale
            x1 = x0 + scale - 1 - gap
            col = FG_LCD if px[y][x] else GRID_LCD
            draw.rectangle([x0, y0, x1, y1], fill=col)

    labels = [
        ("FILE", icons["file"]),
        ("GAME", icons["game"]),
        ("CLK",  icons["clock"]),
        ("FLSH", icons["flash"]),
    ]
    iy = pad_top + h_lcd + 5
    step = w_lcd // 4
    for idx, (lbl, active) in enumerate(labels):
        ix = pad_x + idx * step + 6
        col = FG_LCD if active else ICON_OFF
        draw.rectangle([ix, iy + 2, ix + 8, iy + 10], outline=col, fill=col if active else None, width=1)
        draw.text((ix + 12, iy + 1), lbl, fill=col)

    return img


def to_paletted(img: Image.Image) -> Image.Image:
    """Quantize an RGB VMU frame cleanly onto our exact 6-color palette (zero dithering)."""
    pal_img = Image.new("P", (1, 1))
    flat = []
    for r, g, b in GIF_PALETTE_COLORS:
        flat.extend([r, g, b])
    flat.extend([0] * (768 - len(flat)))
    pal_img.putpalette(flat)
    return img.quantize(palette=pal_img, dither=Image.Dither.NONE)


def find_stream_hooks(rom_bytes: bytes) -> Tuple[int, int]:
    """Locate exact PCs in `vmu_cats.asm` for capturing live tile-by-tile frames:
      - `pre_step_pc`: right at `callf ssm_step` (8x8 scanning box ON + FLSH icon LIT!)
      - `post_blit_pc`: right after `callf blit_tile_8x8` (freshly generated 8x8 tile drawn!)
    """
    pat_flash_on = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20])
    idx = rom_bytes.find(pat_flash_on)
    assert idx != -1, "Could not locate callf ssm_step"
    pre_step_pc = idx + len(pat_flash_on) - 1

    # Right after `callf blit_tile_8x8`: `ld TILE_POS ($63); and #$07` -> `02 63 E1 07`
    pat_after_blit = bytes([0x02, 0x63, 0xE1, 0x07])
    idx2 = rom_bytes.find(pat_after_blit, pre_step_pc)
    assert idx2 != -1, "Could not locate post-blit hook"
    post_blit_pc = idx2

    return pre_step_pc, post_blit_pc


def record_single_cat(
    rom_bytes: bytes,
    hooks: Tuple[int, int],
    coat_idx: int,
    seed: int,
    temp_mul: int,
    scale: int = 6,
    show_hud: bool = False,
) -> List[Tuple[Image.Image, int]]:
    """Run real LC8670 execution for one 24-tile cat, returning `(PIL_RGB_frame, duration_ms)`."""
    pre_step_pc, post_blit_pc = hooks
    frames: List[Tuple[Image.Image, int]] = []

    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2  # boot through splash
    emu.state.ram[0][0x5E] = seed & 0xFF
    emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
    emu.state.ram[0][0x60] = temp_mul & 0xFF
    emu.state.ram[0][0x61] = coat_idx & 0xFF
    emu.set_buttons(BTN_A)

    # Capture frame-by-frame across all 24 tiles (6x4 grid)
    for _ in range(24):
        st = emu.run(10_000_000, stop_pc=pre_step_pc)
        assert st == 1, f"Failed to reach pre_step_pc (st={st})"
        frames.append((render_vmu_frame(emu, scale=scale), 70))
        emu.step()

        st = emu.run(10_000_000, stop_pc=post_blit_pc)
        assert st == 1, f"Failed to reach post_blit_pc (st={st})"
        frames.append((render_vmu_frame(emu, scale=scale), 90))
        emu.step()

    assert emu.run(2_000_000) == 2
    emu.set_buttons(0)
    emu.run(500)

    # Hold final clean 48x32 Persian cat portrait
    frames.append((render_vmu_frame(emu, scale=scale), 1100 if show_hud else 1600))

    # Optional live `Up` HUD toggle (briefly show `COAT SEED TEMP` banner, then cleanly restore!)
    if show_hud:
        emu.set_buttons(BTN_UP)
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        frames.append((render_vmu_frame(emu, scale=scale), 950))

        emu.set_buttons(BTN_UP)
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        frames.append((render_vmu_frame(emu, scale=scale), 1100))

    return frames


def save_gif(frames: List[Tuple[Image.Image, int]], out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pal_frames = [to_paletted(im) for im, _ in frames]
    durations = [d for _, d in frames]
    pal_frames[0].save(
        out_path,
        save_all=True,
        append_images=pal_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=1,
    )
    size = out_path.stat().st_size
    print(f"[OK] Wrote {out_path} ({len(frames)} frames, {size:,} bytes = {size/1024:.1f} KB)")
    return size


def build_grid_gif(
    rom_bytes: bytes,
    hooks: Tuple[int, int],
    specs: List[Tuple[int, int, int, bool]],
    out_path: Path,
    scale: int = 5,
) -> int:
    """Build synchronized 2x2 animated VMU LCD grid generating 4 Persian cats tile-by-tile."""
    all_seqs = [
        record_single_cat(rom_bytes, hooks, coat, seed, temp, scale=scale, show_hud=False)
        for coat, seed, temp, _ in specs[:4]
    ]
    max_len = max(len(s) for s in all_seqs)
    w, h = all_seqs[0][0][0].size
    gap = 8
    W = w * 2 + gap * 3
    H = h * 2 + gap * 3

    grid_frames: List[Tuple[Image.Image, int]] = []
    for i in range(max_len):
        canvas = Image.new("RGB", (W, H), BEZEL)
        durs = []
        for idx, seq in enumerate(all_seqs):
            im, dur = seq[min(i, len(seq) - 1)]
            gx = gap + (idx % 2) * (w + gap)
            gy = gap + (idx // 2) * (h + gap)
            canvas.paste(im, (gx, gy))
            if i < len(seq):
                durs.append(dur)
        frame_dur = max(durs) if durs else 90
        if i == max_len - 1:
            frame_dur = 2000
        grid_frames.append((canvas, frame_dur))

    return save_gif(grid_frames, out_path)


def generate_all_gifs(
    vms_path: Path,
    out_dir: Path,
    specs: List[Tuple[int, int, int, bool]],
) -> None:
    rom_bytes = vms_path.read_bytes()
    hooks = find_stream_hooks(rom_bytes)

    # 1. Hero sequential demo GIF: Boot Splash -> 4 live tile-by-tile Persian cats!
    emu_sp = VMUEmulator(rom_bytes)
    assert emu_sp.run(500_000) == 2
    demo_frames: List[Tuple[Image.Image, int]] = [(render_vmu_frame(emu_sp, scale=6), 1400)]

    for coat_idx, seed, temp, show_hud in specs:
        demo_frames.extend(
            record_single_cat(rom_bytes, hooks, coat_idx, seed, temp, scale=6, show_hud=show_hud)
        )
    save_gif(demo_frames, out_dir / "vmu_cats_demo.gif")

    # 2. 2x2 Synchronized tile-by-tile animated Persian cat reveal grid
    build_grid_gif(rom_bytes, hooks, specs, out_dir / "vmu_cats_grid.gif", scale=5)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vms", type=Path, default=ROM_DIR / "out" / "vmu_cats.vms")
    ap.add_argument("--out-dir", type=Path, default=ROM_DIR / "out" / "gifs")
    ap.add_argument(
        "--specs",
        type=str,
        default="1:0x4C3C:4:1,2:0x1998:4:0,4:0x1998:2:0,5:0x0100:4:0",
        help="Comma-separated coat_idx:seed_hex:temp:show_hud tuples",
    )
    args = ap.parse_args()

    specs = []
    for item in args.specs.split(","):
        c, sd, t, h = item.split(":")
        specs.append((int(c), int(sd, 0), int(t), bool(int(h))))
    generate_all_gifs(args.vms, args.out_dir, specs)


if __name__ == "__main__":
    main()
