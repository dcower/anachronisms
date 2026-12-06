"""Dataset preprocessing, framing/dithering ablation, and olive-LCD renderer for VCAT v1.

Loads aligned 64x64 cat datasets from /Users/dcower/diffusion/data_v2/:
  - cats_aligned_64.npy          (15,472 general aligned cats, pretraining)
  - persian_aligned_64.npy       ( 1,202 real aligned Persian cats)
  - persian_coat_labels_64.npy   ( 1,202 coat labels 0..4)
  - synth_persian_aligned_64.npy ( 1,033 synthetic aligned Persian cats)
  - synth_coat_labels_64.npy     ( 1,033 coat labels 0..4)

Converts RGB 64x64 portraits into crisp 48x32 1-bit VMU LCD bitmaps (1=dark ON,
0=light olive OFF) and supports visual inspection contact sheets.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

DATA_DIR = Path("/Users/dcower/diffusion/data_v2")
OUT_DIR = Path(__file__).resolve().parent / "out"
CACHE_DIR = OUT_DIR / "cache"

COAT_LABEL_NAMES = ["WHITE", "GINGER", "SILVER", "BLACK", "CALICO"]

# Authentic Dreamcast VMU olive-green monochrome LCD palette
VMU_BG_RGB = (158, 178, 134)     # pixel = 0 (olive LCD off)
VMU_FG_RGB = (28, 38, 28)        # pixel = 1 (dark LCD ink on)
VMU_GRID_RGB = (146, 166, 122)   # subtle LCD sub-pixel grid line
VMU_FRAME_RGB = (44, 56, 42)     # bezel border

BAYER_4X4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float32,
    )
    + 0.5
) / 16.0


def render_vmu_lcd_image(
    bits_32x48: np.ndarray,
    scale: int = 5,
    grid: bool = True,
) -> Image.Image:
    """Render (32, 48) binary array (1=dark ON, 0=light olive OFF) as olive VMU LCD."""
    assert bits_32x48.shape == (32, 48)
    H, W = 32 * scale, 48 * scale
    canvas = np.zeros((H, W, 3), dtype=np.uint8)
    canvas[:, :] = VMU_GRID_RGB if grid else VMU_BG_RGB

    for y in range(32):
        y0 = y * scale
        y1 = y0 + (scale - 1 if (grid and scale >= 4) else scale)
        for x in range(48):
            x0 = x * scale
            x1 = x0 + (scale - 1 if (grid and scale >= 4) else scale)
            canvas[y0:y1, x0:x1] = VMU_FG_RGB if bits_32x48[y, x] else VMU_BG_RGB
    return Image.fromarray(canvas, mode="RGB")


def make_contact_sheet(
    images_bits: Sequence[np.ndarray],
    labels: Optional[Sequence[str]] = None,
    cols: int = 4,
    scale: int = 4,
    title: str = "",
) -> Image.Image:
    """Build a crisp olive-LCD contact sheet PNG from (32, 48) 1-bit arrays."""
    n = len(images_bits)
    rows = (n + cols - 1) // cols
    cell_w = 48 * scale
    cell_h = 32 * scale
    pad = 10
    lbl_h = 18 if labels is not None else 0
    hdr_h = 26 if title else 0

    total_w = cols * (cell_w + pad) + pad
    total_h = hdr_h + rows * (cell_h + lbl_h + pad) + pad
    sheet = Image.new("RGB", (total_w, total_h), (26, 32, 26))
    draw = ImageDraw.Draw(sheet)

    if title:
        draw.text((pad, 6), title, fill=(210, 228, 190))

    for i, bits in enumerate(images_bits):
        r = i // cols
        c = i % cols
        x0 = pad + c * (cell_w + pad)
        y0 = hdr_h + pad + r * (cell_h + lbl_h + pad)
        # Bezel border
        draw.rectangle([x0 - 2, y0 - 2, x0 + cell_w + 1, y0 + cell_h + 1], fill=VMU_FRAME_RGB)
        lcd = render_vmu_lcd_image(bits, scale=scale, grid=True)
        sheet.paste(lcd, (x0, y0))
        if labels is not None and i < len(labels):
            draw.text((x0 + 2, y0 + cell_h + 3), labels[i], fill=(195, 215, 175))
    return sheet


def _rgb_to_luma(img_rgb: np.ndarray) -> np.ndarray:
    """Perceptual luma in [0, 1] float32 (1=bright/white, 0=dark/black)."""
    f = img_rgb.astype(np.float32) / 255.0
    return 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]


def _local_contrast_boost(luma: np.ndarray, strength: float = 0.55, unsharp: float = 0.75) -> np.ndarray:
    """Boost local facial features (eyes, nose, ear edges) while preserving global coat brightness."""
    pil = Image.fromarray(np.clip(luma * 255.0, 0, 255).astype(np.uint8), mode="L")
    # Medium-radius blur for local background / coat tone
    local_mean = np.asarray(pil.filter(ImageFilter.GaussianBlur(radius=4.0)), dtype=np.float32) / 255.0
    # Fine-radius blur for unsharp mask
    fine_blur = np.asarray(pil.filter(ImageFilter.GaussianBlur(radius=1.0)), dtype=np.float32) / 255.0

    # Local contrast enhancement: amplify deviations from local mean (makes eyes & nose pop!)
    detail_med = luma - local_mean
    detail_fine = luma - fine_blur

    # Gentle adaptive tone curve: pull extreme dark black cats up slightly so fur has texture
    # while keeping white cats bright and black cats unmistakably dark!
    mean_lum = float(luma.mean())
    if mean_lum < 0.26:
        # Dark/black coat: lift mid-shadows slightly so glowing eyes + fur texture survive 1-bit
        base = np.power(np.clip(luma, 0.0, 1.0), 0.78)
    elif mean_lum > 0.72:
        # Very bright white coat: gentle gamma pull so facial contours & nose stay crisp
        base = np.power(np.clip(luma, 0.0, 1.0), 1.15)
    else:
        base = luma

    out = base + strength * detail_med + unsharp * detail_fine
    return np.clip(out, 0.0, 1.0)


def frame_cat_to_48x32(
    rgb64: np.ndarray,
    framing: str = "wide38_oval",
    shift_x: int = 0,
    shift_y: int = 0,
    bright_delta: float = 0.0,
    contrast_mult: float = 1.0,
    hflip: bool = False,
) -> np.ndarray:
    """Convert 64x64x3 uint8 cat face to 32x48 float32 luma in [0, 1] (1=light olive, 0=dark ink)."""
    if hflip:
        rgb64 = rgb64[:, ::-1, :]

    luma64 = _rgb_to_luma(rgb64)
    # Apply local contrast boost at 64x64 BEFORE downsampling so eyes/nose stay super sharp!
    luma64 = _local_contrast_boost(luma64, strength=0.60, unsharp=0.80)

    if bright_delta != 0.0 or contrast_mult != 1.0:
        m = float(luma64.mean())
        luma64 = np.clip((luma64 - m) * contrast_mult + m + bright_delta, 0.0, 1.0)

    pil64 = Image.fromarray(np.clip(luma64 * 255.0, 0, 255).astype(np.uint8), mode="L")

    # Background canvas is bright olive LCD (1.0 = pixel OFF)
    canvas = np.ones((32, 48), dtype=np.float32)

    if framing == "sq32_margin":
        # Pure 32x32 centered horizontally (cols 1..4 = x 8..39), crisp light margins
        # Shift y slightly (-1px) so eyes (0.47*32=15 -> 14) sit cleanly in upper/mid rows
        crop = pil64.crop((0, 2, 64, 64))
        small = np.asarray(crop.resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        x0 = 8 + shift_x
        y0 = 0 + shift_y
        _blit_with_clip(canvas, small, x0, y0)

    elif framing == "wide38_oval":
        # 38x32 gentle wide portrait (1.18x width) centered at x=5..42 with soft feathered sides
        # Keeps ears + full chin intact while filling 80% of the 48x32 VMU LCD!
        crop = pil64.crop((0, 2, 64, 63))
        small = np.asarray(crop.resize((38, 32), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        # Soft feather on outer 3px left/right edges into light olive LCD background
        yy, xx = np.mgrid[0:32, 0:38].astype(np.float32)
        dx = np.abs((xx - 18.5) / 18.5)
        dy = (yy - 16.5) / 16.5
        # Keep top ears crisp, feather lower/side edges gently into oval portrait
        side_mask = np.clip((1.04 - dx) / 0.16, 0.0, 1.0)
        # Blend only very edge corners toward light olive (1.0)
        corner_r = np.sqrt((dx * 0.96) ** 2 + (np.maximum(0.0, -dy) * 0.65) ** 2)
        mask = np.minimum(side_mask, np.clip((1.12 - corner_r) / 0.18, 0.0, 1.0))
        feathered = small * mask + 1.0 * (1.0 - mask)
        _blit_with_clip(canvas, feathered, 5 + shift_x, shift_y)

    elif framing == "wide42_soft":
        # 42x32 portrait centered at x=3..44, feathered 3px sides
        crop = pil64.crop((0, 3, 64, 62))
        small = np.asarray(crop.resize((42, 32), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        xx = np.arange(42, dtype=np.float32)[None, :]
        dx = np.abs((xx - 20.5) / 20.5)
        side_mask = np.clip((1.03 - dx) / 0.14, 0.0, 1.0)
        feathered = small * side_mask + 1.0 * (1.0 - side_mask)
        _blit_with_clip(canvas, feathered, 3 + shift_x, shift_y)

    elif framing == "full48_edge":
        # 40x32 face centered + mirrored/faded fluff into outer 4px edges (fills entire 48x32)
        crop = pil64.crop((0, 2, 64, 63))
        small = np.asarray(crop.resize((48, 32), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
        _blit_with_clip(canvas, small, shift_x, shift_y)

    else:
        raise ValueError(f"Unknown framing: {framing}")

    return np.clip(canvas, 0.0, 1.0)


def _blit_with_clip(dst: np.ndarray, src: np.ndarray, x0: int, y0: int) -> None:
    H, W = dst.shape
    sh, sw = src.shape
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    dx1 = min(W, x0 + sw)
    dy1 = min(H, y0 + sh)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sx0 = dx0 - x0
    sy0 = dy0 - y0
    dst[dy0:dy1, dx0:dx1] = src[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]


def dither_atkinson(luma: np.ndarray, threshold: float = 0.50) -> np.ndarray:
    """Atkinson error-diffusion dithering (Bill Atkinson, 1984 MacPaint).

    Diffuses 6/8 of quantization error to 6 neighbors, preserving crisp highlights,
    deep blacks, and sharp eye/nose silhouettes on 1-bit displays.
    Returns (H, W) uint8 with 1 = dark pixel ON, 0 = light olive OFF.
    """
    H, W = luma.shape
    buf = luma.astype(np.float32).copy()
    out = np.zeros((H, W), dtype=np.uint8)
    for y in range(H):
        for x in range(W):
            old = buf[y, x]
            new_luma = 1.0 if old >= threshold else 0.0
            out[y, x] = 0 if new_luma >= 0.5 else 1  # 1 = dark ON
            err = (old - new_luma) * 0.125  # 1/8
            if x + 1 < W:
                buf[y, x + 1] += err
            if x + 2 < W:
                buf[y, x + 2] += err
            if y + 1 < H:
                if x - 1 >= 0:
                    buf[y + 1, x - 1] += err
                buf[y + 1, x] += err
                if x + 1 < W:
                    buf[y + 1, x + 1] += err
            if y + 2 < H:
                buf[y + 2, x] += err
    return out


def dither_floyd_steinberg(luma: np.ndarray, threshold: float = 0.50) -> np.ndarray:
    """Classic Floyd-Steinberg error diffusion. Returns 1 = dark ON, 0 = light OFF."""
    H, W = luma.shape
    buf = luma.astype(np.float32).copy()
    out = np.zeros((H, W), dtype=np.uint8)
    for y in range(H):
        for x in range(W):
            old = buf[y, x]
            new_luma = 1.0 if old >= threshold else 0.0
            out[y, x] = 0 if new_luma >= 0.5 else 1
            err = old - new_luma
            if x + 1 < W:
                buf[y, x + 1] += err * (7.0 / 16.0)
            if y + 1 < H:
                if x - 1 >= 0:
                    buf[y + 1, x - 1] += err * (3.0 / 16.0)
                buf[y + 1, x] += err * (5.0 / 16.0)
                if x + 1 < W:
                    buf[y + 1, x + 1] += err * (1.0 / 16.0)
    return out


def dither_bayer(luma: np.ndarray) -> np.ndarray:
    """Ordered 4x4 Bayer dithering. Returns 1 = dark ON, 0 = light OFF."""
    H, W = luma.shape
    thresh = np.tile(BAYER_4X4, (H // 4 + 1, W // 4 + 1))[:H, :W]
    return (luma < thresh).astype(np.uint8)


def convert_cat_1bit(
    rgb64: np.ndarray,
    framing: str = "wide38_oval",
    dither: str = "atkinson",
    shift_x: int = 0,
    shift_y: int = 0,
    bright_delta: float = 0.0,
    contrast_mult: float = 1.0,
    hflip: bool = False,
) -> np.ndarray:
    luma = frame_cat_to_48x32(
        rgb64,
        framing=framing,
        shift_x=shift_x,
        shift_y=shift_y,
        bright_delta=bright_delta,
        contrast_mult=contrast_mult,
        hflip=hflip,
    )
    if dither == "atkinson":
        return dither_atkinson(luma)
    if dither == "floyd":
        return dither_floyd_steinberg(luma)
    if dither == "bayer":
        return dither_bayer(luma)
    raise ValueError(f"Unknown dither: {dither}")


def bits_to_tiles_64bit(bits_32x48: np.ndarray) -> np.ndarray:
    """Split (32, 48) binary array into (24, 64) uint8 tile bit vectors (raster order p=0..23)."""
    # Reshape (4, 8, 6, 8) -> (4, 6, 8, 8) -> (24, 64)
    return bits_32x48.reshape(4, 8, 6, 8).transpose(0, 2, 1, 3).reshape(24, 64)


def pack_tile_bytes(tile_64: np.ndarray) -> bytes:
    """Pack (64,) binary tile (row-major, 1=dark ON) into 8 bytes MSB-first."""
    return bytes(np.packbits(tile_64.astype(np.uint8)))


def run_comparison(out_png: Path) -> None:
    """Generate a visual comparison sheet of framing x dithering across all 5 coat classes."""
    real_imgs = np.load(DATA_DIR / "persian_aligned_64.npy")
    real_coats = np.load(DATA_DIR / "persian_coat_labels_64.npy")
    synth_imgs = np.load(DATA_DIR / "synth_persian_aligned_64.npy")
    synth_coats = np.load(DATA_DIR / "synth_coat_labels_64.npy")

    # Pick 6 diverse Persian cats: 1 of each coat (5) + 1 extra white/calico
    samples: List[Tuple[str, np.ndarray]] = []
    for c in range(5):
        idx = int(np.where(synth_coats == c)[0][2])
        samples.append((f"S:{COAT_LABEL_NAMES[c]}", synth_imgs[idx]))
    # Plus 3 real Persian cats (white, black, calico)
    for c in (0, 3, 4):
        idx = int(np.where(real_coats == c)[0][1])
        samples.append((f"R:{COAT_LABEL_NAMES[c]}", real_imgs[idx]))

    configs = [
        ("sq32_margin", "atkinson"),
        ("wide38_oval", "atkinson"),
        ("wide42_soft", "atkinson"),
        ("full48_edge", "atkinson"),
        ("wide38_oval", "floyd"),
        ("wide38_oval", "bayer"),
    ]

    bits_list: List[np.ndarray] = []
    labels: List[str] = []
    for framing, dither in configs:
        for s_name, rgb in samples:
            bits_list.append(convert_cat_1bit(rgb, framing=framing, dither=dither))
            labels.append(f"{framing[:6]}/{dither[:3]} {s_name}")

    sheet = make_contact_sheet(
        bits_list,
        labels=labels,
        cols=len(samples),
        scale=4,
        title="VMU 48x32 1-Bit Framing x Dithering Comparison (8 Cats x 6 Modes)",
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    print(f"Saved comparison sheet: {out_png} ({sheet.size[0]}x{sheet.size[1]})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare", action="store_true", help="Render framing x dithering comparison PNG")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "dither_compare.png")
    args = ap.parse_args()
    if args.compare:
        run_comparison(args.out)
