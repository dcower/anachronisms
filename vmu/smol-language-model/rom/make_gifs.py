"""Capture authentic, frame-by-frame animated GIFs directly from real Sanyo LC8670
emulator execution of `vmu_ssm.vms` (`r/VMU`).

ZERO fakes: every single pixel and every `GAME`/`FLSH` icon state in every frame
is read directly from the emulated Dreamcast VMU's 192-byte XRAM framebuffer.

Outputs (in `vmu-ssm-512b/rom/out/gifs/`):
  1. `rvmu_demo.gif`: Hero reel — cold boot Snoo+Upvote splash -> live token-by-token
     streaming across all 4 subreddits (`r/ASKRED`, `r/AITA`, `r/ELI5`, `r/DADJOK`)
     with blinking cursor, `FLSH` icon pulse, and a live `Up` Upvote flash!
  2. `rvmu_4subs.gif`: 2x2 synchronized animated VMU LCD grid streaming 1 post per
     subreddit side-by-side.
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

# Fixed 6-color GIF palette (razor-sharp nearest-neighbor pixel art, tiny file size!)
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

    # Recessed VMU LCD glass
    draw.rounded_rectangle(
        [pad_x - 6, pad_top - 6, pad_x + w_lcd + 5, pad_top + h_lcd + icon_h + 2],
        radius=6,
        fill=BG_LCD,
        outline=BORDER,
        width=2,
    )

    # 48x32 1-bit pixel matrix with subtle retro LCD sub-grid
    gap = 1 if scale >= 5 else 0
    for y in range(32):
        y0 = pad_top + y * scale
        y1 = y0 + scale - 1 - gap
        for x in range(48):
            x0 = pad_x + x * scale
            x1 = x0 + scale - 1 - gap
            col = FG_LCD if px[y][x] else GRID_LCD
            draw.rectangle([x0, y0, x1, y1], fill=col)

    # Bottom 4 Dreamcast VMU hardware status icons (XRAM Bank 2)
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


def find_stream_hooks(rom_bytes: bytes) -> Tuple[int, int, int]:
    """Locate exact PCs in `vmu_ssm.asm` for capturing live streaming frames:
      - `pre_step_pc`: right at `callf ssm_step` (blinking cursor ON + FLSH icon LIT!)
      - `post_render_pc`: right after `callf render_token` (new token chars drawn!)
      - `upv_flash_pc`: right at `mov #$C4, BUZZ_PITCH` inside `.karma_ok` (UPV_FLASH=1!)
    """
    pat_flash_on = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20])
    idx = rom_bytes.find(pat_flash_on)
    assert idx != -1, "Could not locate callf ssm_step"
    pre_step_pc = idx + len(pat_flash_on) - 1  # PC of `callf ssm_step`

    # After `callf ssm_step`, `render_token` is called right before checking CHAR_COUNT == 192 (or 48)
    idx2 = -1
    for cap in (192, 48):
        pat_after_render = bytes([0x02, 0x64, 0x31, cap])  # `ld CHAR_COUNT ($64); be #cap, ...`
        idx2 = rom_bytes.find(pat_after_render, pre_step_pc)
        if idx2 != -1:
            break
    assert idx2 != -1, "Could not locate post-render_token check"
    post_render_pc = idx2

    # Inside `.karma_ok`: `mov #$C4, BUZZ_PITCH ($69)` -> `22 69 C4`
    pat_upv = bytes([0x22, 0x69, 0xC4])
    idx3 = rom_bytes.find(pat_upv)
    assert idx3 != -1, "Could not locate Upvote flash hook"
    upv_flash_pc = idx3

    return pre_step_pc, post_render_pc, upv_flash_pc


def record_single_post(
    rom_bytes: bytes,
    hooks: Tuple[int, int, int],
    sub_idx: int,
    seed: int,
    temp_mul: int,
    scale: int = 6,
    do_upvote: bool = False,
) -> List[Tuple[Image.Image, int]]:
    """Run real LC8670 execution for one post, returning list of `(PIL_RGB_frame, duration_ms)`."""
    pre_step_pc, post_render_pc, upv_flash_pc = hooks
    frames: List[Tuple[Image.Image, int]] = []

    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2  # boot through splash
    emu.state.ram[0][0x5E] = seed & 0xFF
    emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
    emu.state.ram[0][0x60] = temp_mul & 0xFF
    emu.state.ram[0][0x61] = sub_idx & 0xFF
    emu.set_buttons(BTN_A)

    # Capture frame-by-frame as the LC8670 computes each token and draws it to XRAM
    for _ in range(52):
        # 1. Run until `callf ssm_step` -> cursor ON + FLSH icon LIT!
        st = emu.run(12_000_000, stop_pc=pre_step_pc)
        if st == 2:
            break
        assert st == 1
        frames.append((render_vmu_frame(emu, scale=scale), 95))
        emu.step()

        # 2. Run through `ssm_step` + `render_token` -> stop right after characters are drawn
        st = emu.run(12_000_000, stop_pc=post_render_pc)
        if st == 2:
            break
        assert st == 1
        frames.append((render_vmu_frame(emu, scale=scale), 115))
        emu.step()

    # Finish generation cleanly to idle HALT
    if not emu.state.halted:
        assert emu.run(5_000_000) == 2
    emu.set_buttons(0)
    emu.run(500)

    # Final completed post frame
    frames.append((render_vmu_frame(emu, scale=scale), 900 if do_upvote else 1500))

    # Optional live `Up` Upvote animation (real P3 BTN_UP -> karma+1 + inverted `^` flash!)
    if do_upvote:
        emu.set_buttons(BTN_UP)
        st = emu.run(500_000, stop_pc=upv_flash_pc)
        assert st == 1
        frames.append((render_vmu_frame(emu, scale=scale), 220))  # Inverted `^` flash!
        emu.step()
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        frames.append((render_vmu_frame(emu, scale=scale), 1300))  # Incremented karma!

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


def build_4subs_grid_gif(
    rom_bytes: bytes,
    hooks: Tuple[int, int, int],
    specs: List[Tuple[int, int, int, bool]],
    out_path: Path,
    scale: int = 5,
) -> int:
    """Build synchronized 2x2 animated VMU LCD grid streaming all 4 subreddits side-by-side."""
    all_seqs = [
        record_single_post(rom_bytes, hooks, sub_idx, seed, temp, scale=scale, do_upvote=upv)
        for sub_idx, seed, temp, upv in specs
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
        frame_dur = max(durs) if durs else 120
        if i == max_len - 1:
            frame_dur = 1800
        grid_frames.append((canvas, frame_dur))

    return save_gif(grid_frames, out_path)


def generate_all_gifs(
    vms_path: Path,
    out_dir: Path,
    specs: List[Tuple[int, int, int, bool]],
) -> None:
    rom_bytes = vms_path.read_bytes()
    hooks = find_stream_hooks(rom_bytes)

    # 1. Hero sequential demo GIF: Boot Splash -> all 4 subreddits live streaming + Upvote!
    emu_sp = VMUEmulator(rom_bytes)
    assert emu_sp.run(500_000) == 2
    demo_frames: List[Tuple[Image.Image, int]] = [(render_vmu_frame(emu_sp, scale=6), 1400)]

    for sub_idx, seed, temp, do_upv in specs:
        demo_frames.extend(
            record_single_post(rom_bytes, hooks, sub_idx, seed, temp, scale=6, do_upvote=do_upv)
        )
    save_gif(demo_frames, out_dir / "rvmu_demo.gif")

    # 2. 2x2 Synchronized 4-subreddit animated LCD grid
    build_4subs_grid_gif(rom_bytes, hooks, specs, out_dir / "rvmu_4subs.gif", scale=5)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vms", type=Path, default=ROM_DIR / "out" / "vmu_ssm.vms")
    ap.add_argument("--out-dir", type=Path, default=ROM_DIR / "out" / "gifs")
    ap.add_argument(
        "--specs",
        type=str,
        default="0:0x295C:2:1,1:0xCAFE:4:0,2:0x1998:2:0,3:0x730D:2:0",
        help="Comma-separated sub_idx:seed_hex:temp:upvote tuples",
    )
    args = ap.parse_args()

    specs = []
    for item in args.specs.split(","):
        s, sd, t, u = item.split(":")
        specs.append((int(s), int(sd, 0), int(t), bool(int(u))))
    generate_all_gifs(args.vms, args.out_dir, specs)


if __name__ == "__main__":
    main()
