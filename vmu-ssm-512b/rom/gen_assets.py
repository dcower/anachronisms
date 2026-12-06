"""Generate Dreamcast VMU assets (`assets.inc`) for waterbear LC8670 assembly:
1. 32x32 16-color Dreamcast Spiral + Neural SSM icon (palette + 512B 4bpp bitmap)
2. Compact 4x6 pixel bitmap font (ASCII 0x20..0x5F, 64 glyphs x 3 bytes = 192 bytes)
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
        nibbles.append(0)  # row 5 blank spacing
        # Pack 2 rows per byte: high nibble = even row, low nibble = odd row
        for p in range(0, 6, 2):
            out.append(((nibbles[p] & 0x0F) << 4) | (nibbles[p + 1] & 0x0F))
    assert len(out) == 64 * 3 == 192
    return bytes(out)


def generate_vmu_icon() -> tuple[bytes, bytes]:
    """Generate 32B ARGB4444 palette + 512B 32x32 4bpp Dreamcast Spiral + SSM icon."""
    # Palette: 16 entries, 16-bit LE ARGB4444
    palette_vals = [
        0xF122,  # 0: deep slate bg
        0xFF62,  # 1: Dreamcast orange
        0xFFA4,  # 2: warm highlight orange
        0xF2AF,  # 3: neural cyan
        0xFFEF,  # 4: crisp white
        0xF345,  # 5: bezel gray
    ] + [0xF000] * 10
    pal_bytes = b"".join(v.to_bytes(2, "little") for v in palette_vals)

    grid = [[0 for _ in range(32)] for _ in range(32)]
    # Rounded border
    for y in range(32):
        for x in range(32):
            if x in (0, 31) or y in (0, 31):
                grid[y][x] = 5
    # Classic Dreamcast-inspired Archimedean spiral in orange
    cx, cy = 15.5, 15.5
    for step in range(420):
        t = step * 0.045
        r = 1.4 + 0.72 * t
        if r > 12.2:
            break
        x = cx + r * math.cos(t)
        y = cy + r * math.sin(t)
        ix, iy = int(round(x)), int(round(y))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                nx, ny = ix + dx, iy + dy
                if 2 <= nx < 30 and 2 <= ny < 30 and dx * dx + dy * dy <= 1:
                    grid[ny][nx] = 1 if (dx == 0 and dy == 0) else 2
    # 4 cyan neural state nodes around corners
    for nx, ny in [(5, 5), (26, 5), (5, 26), (26, 26)]:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                grid[ny + dy][nx + dx] = 3
        grid[ny][nx] = 4

    bmp = bytearray()
    for y in range(32):
        for x in range(0, 32, 2):
            bmp.append(((grid[y][x] & 0x0F) << 4) | (grid[y][x + 1] & 0x0F))
    assert len(pal_bytes) == 32 and len(bmp) == 512
    return pal_bytes, bytes(bmp)


def fmt_bytes(data: bytes, per_line: int = 16) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = data[i : i + per_line]
        lines.append("    .byte " + ", ".join(f"${b:02X}" for b in chunk))
    return "\n".join(lines)


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    pal, bmp = generate_vmu_icon()
    font = encode_font_4x6()
    (out_dir / "icon_data.inc").write_text(
        "; Auto-generated by gen_assets.py — VMS 32x32 16-color icon (at $0260..$047F)\n"
        "VMS_ICON_PALETTE:\n" + fmt_bytes(pal) + "\n\n"
        "VMS_ICON_BITMAP:\n" + fmt_bytes(bmp) + "\n"
    )
    (out_dir / "font_4x6.inc").write_text(
        "; Auto-generated by gen_assets.py — 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)\n"
        "FONT_4X6:\n" + fmt_bytes(font, per_line=12) + "\n"
    )
    old = out_dir / "assets.inc"
    if old.exists():
        old.unlink()
    print(f"Wrote icon_data.inc ({len(pal)+len(bmp)}B) and font_4x6.inc ({len(font)}B)")


if __name__ == "__main__":
    main()
