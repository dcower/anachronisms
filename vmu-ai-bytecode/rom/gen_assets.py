"""Generate Dreamcast VMU assets for `VMU CODE` (VBC1 v1):
1. `icon_data.inc`: 32x32 16-color Dreamcast menu icon (Pocket Code Terminal + Sine Wave)
2. `font_4x6.inc`: Compact 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)
3. `splash_art.inc`: 48x32 1-bit monochrome boot splash (`VMU CODE / 512B AI / A:GEN B:VIBE`)
   stored in canonical 32 rows x 6 bytes layout (192B active pixels)!
"""

from __future__ import annotations

import math
from pathlib import Path

# 3x5 glyphs rendered in a 4x6 cell (bit 3=x0, bit 2=x1, bit 1=x2, bit 0=0 spacing; row 5=0 spacing)
GLYPHS_3X5 = {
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
    "[": [".##", ".#.", ".#.", ".#.", ".##"],
    "\\": ["#..", "#..", ".#.", "..#", "..#"],
    "]": ["##.", ".#.", ".#.", ".#.", "##."],
    "^": [".#.", "#.#", "...", "...", "..."],
    "_": ["...", "...", "...", "...", "###"],
}


def encode_font_4x6() -> bytes:
    out = bytearray()
    for code in range(0x20, 0x60):
        ch = chr(code)
        rows = GLYPHS_3X5.get(ch, GLYPHS_3X5["?"])
        nibbles = []
        for r in range(5):
            bits = 0
            for c in range(3):
                if rows[r][c] == "#":
                    bits |= 1 << (3 - c)
            nibbles.append(bits)
        nibbles.append(0)
        for p in range(0, 6, 2):
            out.append(((nibbles[p] & 0x0F) << 4) | (nibbles[p + 1] & 0x0F))
    assert len(out) == 192
    return bytes(out)


def generate_vmucode_icon() -> tuple[bytes, bytes]:
    """Generate 32B ARGB4444 palette + 512B 32x32 4bpp Dreamcast VMU Code icon."""
    palette_vals = [
        0xF012,  # 0: deep midnight CRT dark
        0xF133,  # 1: CRT dark olive-teal panel
        0xF4F7,  # 2: bright phosphor green (`>_` prompt)
        0xF2B5,  # 3: mid green wave
        0xFF82,  # 4: Dreamcast swirl amber-orange accent
        0xF3AF,  # 5: cyan highlight
        0xF678,  # 6: metallic bezel frame
        0xFFFF,  # 7: crisp white glint
    ] + [0xF000] * 8
    pal_bytes = b"".join(v.to_bytes(2, "little") for v in palette_vals)

    grid = [[0 for _ in range(32)] for _ in range(32)]
    # Bezel & screen interior
    for y in range(32):
        for x in range(32):
            if x in (0, 31) or y in (0, 31):
                grid[y][x] = 6
            elif 2 <= x <= 29 and 2 <= y <= 29:
                grid[y][x] = 1

    # Top-bar indicator dots (Dreamcast orange + cyan)
    for dx in range(3):
        for dy in range(2):
            grid[4 + dy][4 + dx] = 4
            grid[4 + dy][9 + dx] = 5
    for x in range(3, 29):
        grid[7][x] = 6

    # Bold phosphor green `>_` code prompt (y=10..17)
    prompt_pts = [
        (5, 10), (6, 10), (7, 11), (8, 11), (9, 12), (10, 12),
        (11, 13), (10, 14), (9, 14), (8, 15), (7, 15), (6, 16), (5, 16),
        (6, 11), (7, 12), (8, 12), (9, 13), (10, 13), (8, 14), (7, 14), (6, 15),
    ]
    for x, y in prompt_pts:
        grid[y][x] = 2
    # Underscore cursor block
    for y in range(15, 17):
        for x in range(14, 21):
            grid[y][x] = 2
    # Tiny white sparkle on cursor
    grid[15][14] = 7

    # Animated-looking cyan/green shader sine wave along bottom half (y=20..27)
    for x in range(4, 28):
        wy = int(round(23.5 + 3.0 * math.sin((x - 4) * 0.55)))
        grid[wy][x] = 5
        if wy + 1 <= 28:
            grid[wy + 1][x] = 3

    bmp = bytearray()
    for y in range(32):
        for x in range(0, 32, 2):
            bmp.append(((grid[y][x] & 0x0F) << 4) | (grid[y][x + 1] & 0x0F))
    assert len(pal_bytes) == 32 and len(bmp) == 512
    return pal_bytes, bytes(bmp)


def generate_splash_48x32() -> bytes:
    """Create crisp 48x32 1-bit monochrome boot splash:
      Row 0..8:   Inverted banner `> VMU CODE <`
      Row 10..16: `  512B  AI  ` + subtle dithering bars
      Row 18..23: Mini 1-bit plasma sine waveform divider
      Row 25..30: `A:GEN B:VIBE`
    """
    fb = [[0 for _ in range(48)] for _ in range(32)]

    def put_text(text: str, x0: int, y0: int, invert: bool = False) -> None:
        for i, ch in enumerate(text):
            rows = GLYPHS_3X5.get(ch.upper(), GLYPHS_3X5[" "])
            for r in range(5):
                for c in range(3):
                    px = x0 + i * 4 + c
                    py = y0 + r
                    if 0 <= px < 48 and 0 <= py < 32:
                        val = 1 if rows[r][c] == "#" else 0
                        fb[py][px] = (1 - val) if invert else val

    # Top title banner (y=0..8): crisp framed "> VMU CODE <"
    for x in range(0, 48):
        fb[0][x] = 1
        fb[8][x] = 1
    put_text("> VMU CODE <", 1, 2)

    # Middle title line (y=11..15): "512B AI" centered with corner accents
    put_text("512B  AI", 8, 11)

    # Decorative 1-bit shader sine wave (y=18..22)
    for x in range(1, 47):
        wy = int(round(20.0 + 1.8 * math.sin((x - 1) * 0.36)))
        fb[wy][x] = 1
        if wy + 1 <= 22 and (x & 1) == 0:
            fb[wy + 1][x] = 1

    # Bottom controls prompt (y=25..29): "A:GEN B:VIBE"
    put_text("A:GEN B:VIBE", 1, 25)

    out = bytearray()
    for y in range(32):
        for col in range(6):
            b = 0
            for bit in range(8):
                if fb[y][col * 8 + bit]:
                    b |= 0x80 >> bit
            out.append(b)
    assert len(out) == 192
    return bytes(out)


def fmt_bytes(data: bytes, per_line: int = 16) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = data[i : i + per_line]
        lines.append("    .byte " + ", ".join(f"${b:02X}" for b in chunk))
    return "\n".join(lines)


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    pal, bmp = generate_vmucode_icon()
    font = encode_font_4x6()
    splash = generate_splash_48x32()
    (out_dir / "icon_data.inc").write_text(
        "; Auto-generated by gen_assets.py — VMU CODE 32x32 16-color icon ($0260..$047F)\n"
        "VMS_ICON_PALETTE:\n" + fmt_bytes(pal) + "\n\n"
        "VMS_ICON_BITMAP:\n" + fmt_bytes(bmp) + "\n"
    )
    (out_dir / "font_4x6.inc").write_text(
        "; Auto-generated by gen_assets.py — 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)\n"
        "FONT_4X6:\n" + fmt_bytes(font, per_line=12) + "\n"
    )
    (out_dir / "splash_art.inc").write_text(
        "; Auto-generated by gen_assets.py — VMU CODE 48x32 monochrome boot splash (192B)\n"
        "SPLASH_48X32:\n" + fmt_bytes(splash, per_line=12) + "\n"
    )
    print(f"Wrote icon_data.inc ({len(pal)+len(bmp)}B), font_4x6.inc ({len(font)}B), splash_art.inc ({len(splash)}B)")


if __name__ == "__main__":
    main()
