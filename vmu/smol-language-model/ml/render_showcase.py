"""Generate deterministic 24-sample r/VMU showcase and 2x2 48x32 VMU LCD preview grid.

Renders exact 48x32 1-bit monochrome LCD bitmaps using the same 4x6 bitmap font
as `vmu-ssm-512b/rom/gen_assets.py` + `vmu_ssm.asm`, driven strictly by the
pure-integer `ref_infer.py` engine and `out/ssm_weights.bin`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw

from corpus import AITA_ID, ASKRED_ID, DADJOK_ID, ELI5_ID, SUBREDDIT_LABELS
from ref_infer import VMUIntegerEngine, VSSMModel

# Exact 3x5 glyph set inside 4x6 cell (identical to vmu-ssm-512b/rom/gen_assets.py)
GLYPHS_3X5: Dict[str, List[str]] = {
    " ": ["...", "...", "...", "...", "..."],
    "!": [".#.", ".#.", ".#.", "...", ".#."],
    '"': ["#.#", "#.#", "...", "...", "..."],
    "#": ["#.#", "###", "#.#", "###", "#.#"],
    "$": [".##", "##.", ".#.", ".##", "##."],
    "%": ["#.#", "..#", ".#.", "#..", "#.#"],
    "&": [".#.", "#.#", ".#.", "#.#", ".##"],
    "'": [".#.", ".#.", "...", "...", "..."],
    "(": ["..#", ".#.", ".#.", ".#.", "..#"],
    ")": ["#..", ".#.", ".#.", ".#.", "#.."],
    "*": ["#.#", ".#.", "###", ".#.", "#.#"],
    "+": ["...", ".#.", "###", ".#.", "..."],
    ",": ["...", "...", "...", ".#.", "#.."],
    "-": ["...", "...", "###", "...", "..."],
    ".": ["...", "...", "...", "...", ".#."],
    "/": ["..#", "..#", ".#.", "#..", "#.."],
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"],
    "3": ["###", "..#", "###", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"],
    "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"],
    "7": ["###", "..#", "..#", ".#.", ".#."],
    "8": ["###", "#.#", "###", "#.#", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
    ":": ["...", ".#.", "...", ".#.", "..."],
    ";": ["...", ".#.", "...", ".#.", "#.."],
    "<": ["..#", ".#.", "#..", ".#.", "..#"],
    "=": ["...", "###", "...", "###", "..."],
    ">": ["#..", ".#.", "..#", ".#.", "#.."],
    "?": ["###", "..#", ".##", "...", ".#."],
    "@": [".##", "#.#", "###", "#..", ".##"],
    "A": [".#.", "#.#", "###", "#.#", "#.#"],
    "B": ["##.", "#.#", "##.", "#.#", "##."],
    "C": [".##", "#..", "#..", "#..", ".##"],
    "D": ["##.", "#.#", "#.#", "#.#", "##."],
    "E": ["###", "#..", "##.", "#..", "###"],
    "F": ["###", "#..", "##.", "#..", "#.."],
    "G": [".##", "#..", "#.#", "#.#", ".##"],
    "H": ["#.#", "#.#", "###", "#.#", "#.#"],
    "I": ["###", ".#.", ".#.", ".#.", "###"],
    "J": ["..#", "..#", "..#", "#.#", ".#."],
    "K": ["#.#", "#.#", "##.", "#.#", "#.#"],
    "L": ["#..", "#..", "#..", "#..", "###"],
    "M": ["#.#", "###", "###", "#.#", "#.#"],
    "N": ["###", "#.#", "#.#", "#.#", "#.#"],
    "O": [".#.", "#.#", "#.#", "#.#", ".#."],
    "P": ["##.", "#.#", "##.", "#..", "#.."],
    "Q": [".#.", "#.#", "#.#", ".##", "..#"],
    "R": ["##.", "#.#", "##.", "#.#", "#.#"],
    "S": [".##", "#..", ".#.", "..#", "##."],
    "T": ["###", ".#.", ".#.", ".#.", ".#."],
    "U": ["#.#", "#.#", "#.#", "#.#", "###"],
    "V": ["#.#", "#.#", "#.#", "#.#", ".#."],
    "W": ["#.#", "#.#", "###", "###", "#.#"],
    "X": ["#.#", "#.#", ".#.", "#.#", "#.#"],
    "Y": ["#.#", "#.#", ".#.", ".#.", ".#."],
    "Z": ["###", "..#", ".#.", "#..", "###"],
    "^": [".#.", "###", ".#.", ".#.", "..."],
}

# Authentic Dreamcast VMU reflective monochrome LCD palette
LCD_BG = (176, 196, 152)       # reflective olive-sage LCD glass
LCD_OFF = (164, 184, 140)      # subtle unlit pixel tint
LCD_ON = (32, 46, 28)          # dark liquid-crystal ink
BEZEL_OUTER = (28, 34, 44)     # Dreamcast dark slate surround
BEZEL_INNER = (118, 134, 102)  # recessed LCD shadow border


def render_vmu_48x32_bits(header: str, body_text: str) -> List[List[int]]:
    """Render exact 48x32 1-bit VMU framebuffer: Row 0 header, y=6 divider, Rows 1-4 body."""
    fb = [[0] * 48 for _ in range(32)]

    def draw_char(ch: str, cx: int, cy: int) -> None:
        glyph = GLYPHS_3X5.get(ch.upper(), GLYPHS_3X5["?"])
        for r in range(5):
            for c in range(3):
                if glyph[r][c] == "#":
                    px, py = cx + c, cy + r
                    if 0 <= px < 48 and 0 <= py < 32:
                        fb[py][px] = 1

    # Row 0 (y=0..4): subreddit + karma header (max 12 chars)
    for col, ch in enumerate(header[:12]):
        draw_char(ch, col * 4, 0)

    # 1px horizontal divider at y=6
    for x in range(48):
        fb[6][x] = 1

    # Rows 1..4 (y=8, 14, 20, 26): generated title
    lines = body_text.split("\n")[:4]
    for row_idx, line in enumerate(lines):
        y0 = 8 + row_idx * 6
        for col, ch in enumerate(line[:12]):
            draw_char(ch, col * 4, y0)
    return fb


def render_lcd_tile(header: str, body_text: str, scale: int = 7) -> Image.Image:
    fb = render_vmu_48x32_bits(header, body_text)
    pad = 14
    w = 48 * scale + pad * 2
    h = 32 * scale + pad * 2
    img = Image.new("RGB", (w, h), BEZEL_OUTER)
    draw = ImageDraw.Draw(img)

    # Recessed LCD glass border
    draw.rectangle([pad - 4, pad - 4, pad + 48 * scale + 3, pad + 32 * scale + 3], fill=BEZEL_INNER)
    draw.rectangle([pad - 1, pad - 1, pad + 48 * scale, pad + 32 * scale], fill=LCD_BG)

    # Draw 48x32 pixel grid with crisp 1px LCD sub-gap
    for y in range(32):
        for x in range(48):
            x0 = pad + x * scale
            y0 = pad + y * scale
            color = LCD_ON if fb[y][x] else LCD_OFF
            draw.rectangle([x0, y0, x0 + scale - 2, y0 + scale - 2], fill=color)
    return img


def main() -> None:
    ml_dir = Path(__file__).resolve().parent
    out_dir = ml_dir / "out"
    vssm = VSSMModel.from_file(out_dir / "ssm_weights.bin")
    eng = VMUIntegerEngine(vssm)

    # 24 deterministic unseen samples: 5 BAL (temp_mul=2) + 1 CALM (temp_mul=4) per subreddit
    bal_seeds: Dict[int, List[int]] = {
        ASKRED_ID: [0x295C, 0x484B, 0x673A, 0x8629, 0x01E5],
        AITA_ID:   [0x2D4D, 0x4C3C, 0x6B2B, 0xA909, 0x43B4],
        ELI5_ID:   [0x1998, 0x313E, 0x502D, 0x8E0B, 0xEAD8],
        DADJOK_ID: [0x352F, 0x541E, 0x730D, 0xCFDA, 0xEEC9],
    }
    calm_seeds: Dict[int, int] = {
        ASKRED_ID: 0xDF05,
        AITA_ID:   0xD003,
        ELI5_ID:   0x010D,
        DADJOK_ID: 0x020E,
    }

    showcase: Dict[str, List[Dict[str, object]]] = {"BAL": [], "CALM": []}
    for sub_id in (ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID):
        label = SUBREDDIT_LABELS[sub_id]
        for seed in bal_seeds[sub_id]:
            r = eng.generate(seed=seed, temp_mul=2, start_tok=sub_id, max_chars=48, max_steps=48)
            showcase["BAL"].append(
                {
                    "subreddit": label,
                    "start_tok": sub_id,
                    "seed": f"0x{seed:04X}",
                    "temp_mul": 2,
                    "state_crc16": f"0x{r['final_state_crc16']:04X}",
                    "text": r["text"],
                }
            )
        cseed = calm_seeds[sub_id]
        rc = eng.generate(seed=cseed, temp_mul=4, start_tok=sub_id, max_chars=48, max_steps=48)
        showcase["CALM"].append(
            {
                "subreddit": label,
                "start_tok": sub_id,
                "seed": f"0x{cseed:04X}",
                "temp_mul": 4,
                "state_crc16": f"0x{rc['final_state_crc16']:04X}",
                "text": rc["text"],
            }
        )

    # Render 2x2 authentic 48x32 VMU LCD preview grid (1 per subreddit from the exact v3.4 samples above)
    grid_picks: List[Tuple[str, int, int, int]] = [
        ("R/ASKRED ^42", ASKRED_ID, 0x295C, 2),
        ("R/AITA   ^89", AITA_ID,   0xA909, 2),
        ("R/ELI5   ^64", ELI5_ID,   0x010D, 4),
        ("R/DADJOK ^74", DADJOK_ID, 0x730D, 2),
    ]
    tiles = []
    for header, sub_id, seed, tm in grid_picks:
        r = eng.generate(seed=seed, temp_mul=tm, start_tok=sub_id, max_chars=48, max_steps=48)
        tiles.append(render_lcd_tile(header, str(r["text"]), scale=7))

    gap = 12
    tw, th = tiles[0].size
    grid = Image.new("RGB", (tw * 2 + gap * 3, th * 2 + gap * 3), (18, 22, 29))
    positions = [
        (gap, gap),
        (tw + gap * 2, gap),
        (gap, th + gap * 2),
        (tw + gap * 2, th + gap * 2),
    ]
    for tile, pos in zip(tiles, positions):
        grid.paste(tile, pos)

    grid_path = out_dir / "vmu_samples_grid.png"
    grid.save(grid_path)
    print(f"Saved 2x2 48x32 VMU LCD grid: {grid_path} ({grid.size[0]}x{grid.size[1]})")
    print(json.dumps(showcase, indent=2))


if __name__ == "__main__":
    main()
