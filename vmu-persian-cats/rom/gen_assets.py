"""Generate Dreamcast VMU assets for `CAT512` (512B Persian Cat Generator):
1. `icon_data.inc`: 32x32 16-color Dreamcast menu icon (fluffy Persian cat portrait)
2. `font_4x6.inc`: Compact 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)
3. `splash_art.inc`: 48x32 1-bit monochrome boot splash (cute Persian cat face +
   `CAT512` + `PERSIAN CAT` banner + `A:NEW B:COAT`), 192B row-major MSB-first.
"""

from __future__ import annotations

from pathlib import Path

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
    "^": [".#.", "###", ".#.", ".#.", "..."],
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


def generate_persian_cat_icon() -> tuple[bytes, bytes, list[list[int]], list[int]]:
    """Generate 32B ARGB4444 palette + 512B 32x32 4bpp Dreamcast menu icon (fluffy Persian cat)."""
    palette_vals = [
        0xF235,  # 0: deep slate-blue backdrop
        0xF346,  # 1: bezel border
        0xF468,  # 2: soft indigo halo
        0xFFFF,  # 3: fluffy white fur highlight
        0xFFED,  # 4: warm cream Persian fur
        0xFDCB,  # 5: soft tan fur shading / ruff
        0xF975,  # 6: warm fur outline / whiskers
        0xFF9A,  # 7: cute pink inner ear & button nose
        0xFF92,  # 8: rich amber-gold Persian iris
        0xF112,  # 9: deep pupil & mouth line
        0xFE52,  # 10: Dreamcast orange corner accent
    ] + [0xF000] * 5
    pal_bytes = b"".join(v.to_bytes(2, "little") for v in palette_vals)

    grid = [[0 for _ in range(32)] for _ in range(32)]

    # Rounded badge backdrop + subtle Dreamcast bezel
    for y in range(32):
        for x in range(32):
            d2 = (x - 15.5) ** 2 + (y - 15.5) ** 2
            if d2 <= 14.5 ** 2:
                grid[y][x] = 2
            if x in (0, 31) or y in (0, 31):
                grid[y][x] = 1

    # Fluffy Persian cat mane / neck ruff (bottom)
    for y in range(21, 30):
        for x in range(5, 27):
            nx = (x - 15.5) / 10.2
            ny = (y - 25.5) / 4.8
            if nx * nx + ny * ny <= 1.0:
                grid[y][x] = 5 if y >= 26 else 4

    # Short, rounded, wide-set fluffy Persian ears
    for y in range(6, 14):
        t = (y - 6) / 7.0
        lx0 = int(round(6 - t * 1.2))
        lx1 = int(round(8 + t * 4.0))
        for x in range(lx0, lx1 + 1):
            grid[y][x] = 4 if y > 7 else 3
            grid[y][31 - x] = 4 if y > 7 else 3

    # Pink inner ears
    for y in range(8, 12):
        t = (y - 8) / 3.0
        for x in range(7, int(round(8 + t * 2.2)) + 1):
            grid[y][x] = 7
            grid[y][31 - x] = 7

    # Wide round fluffy Persian face + cheek fluff
    for y in range(9, 26):
        for x in range(4, 28):
            nx = (x - 15.5) / 11.2
            ny = (y - 17.5) / 8.0
            d = nx * nx + ny * ny
            if d <= 1.0:
                if d > 0.84:
                    grid[y][x] = 5
                elif y < 14 or (11 <= x <= 20 and y >= 19):
                    grid[y][x] = 3
                else:
                    grid[y][x] = 4

    # Little fluffy cheek tufts left & right
    for y in (15, 17, 19, 21):
        grid[y][3] = 4
        grid[y][28] = 4
    for y in (16, 18, 20):
        grid[y][4] = 3
        grid[y][27] = 3

    # Big round symmetric amber-gold Persian eyes (wide-set)
    for ex in (10, 21):
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                if abs(dx) + abs(dy) <= 3:
                    grid[16 + dy][ex + dx] = 8
        # Centered 3x3 dark pupil with rounded corners
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                grid[16 + dy][ex + dx] = 9
        # Crisp white catchlight (top-left of each eye)
        grid[15][ex - 1] = 3

    # Cute flat Persian button nose (pink triangle between lower eyes)
    for x, y in [(15, 19), (16, 19), (14, 19), (17, 19), (15, 20), (16, 20)]:
        grid[y][x] = 7

    # Sweet ':3' mouth
    for x, y in [(13, 21), (14, 22), (15, 21), (16, 21), (17, 22), (18, 21)]:
        grid[y][x] = 9

    # Subtle whisker lines
    for x, y in [(5, 19), (6, 19), (7, 20), (5, 21), (6, 21),
                 (26, 19), (25, 19), (24, 20), (26, 21), (25, 21)]:
        grid[y][x] = 6

    # Tiny Dreamcast orange dot accents in corners
    for x, y in [(2, 2), (29, 2), (2, 29), (29, 29)]:
        grid[y][x] = 10

    bmp = bytearray()
    for y in range(32):
        for x in range(0, 32, 2):
            bmp.append(((grid[y][x] & 0x0F) << 4) | (grid[y][x + 1] & 0x0F))
    assert len(pal_bytes) == 32 and len(bmp) == 512
    return pal_bytes, bytes(bmp), grid, palette_vals


def generate_splash_48x32() -> tuple[bytes, list[list[int]]]:
    """Create crisp 48x32 1-bit monochrome Persian Cat boot splash (192B = 32 rows x 6 bytes)."""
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

    # Cute 1-bit Persian cat face pixel art on left (19x15, placed at x=1..19, y=1..15)
    cat_art = [
        "..##...........##..",
        ".####.........####.",
        ".##.##.#####.##.##.",
        ".#################.",
        ".####.........####.",
        "###.............###",
        "##..###.....###..##",
        "#...#.#.....#.#...#",
        "##..###.###.###..##",
        ".##.....###.....##.",
        "###..##..#..##..###",
        ".##...###.###...##.",
        "..###.........###..",
        "...#############...",
        ".....#########.....",
    ]
    for r, row_str in enumerate(cat_art):
        for c, ch in enumerate(row_str):
            if ch == "#":
                fb[1 + r][1 + c] = 1

    # Title on right side: "CAT512" (y=3) and "VMU AI" (y=10)
    put_text("CAT512", 22, 3)
    put_text("VMU AI", 22, 10)

    # Crisp divider-framed banner: y=17 & y=25 dividers, "PERSIAN CAT" at y=19..23
    for x in range(0, 48):
        fb[17][x] = 1
        fb[25][x] = 1
    put_text("PERSIAN CAT", 2, 19, invert=False)

    # Bottom controls prompt at y=27..31: "A:NEW B:COAT" (x=1..47)
    put_text("A:NEW B:COAT", 1, 27)

    out = bytearray()
    for y in range(32):
        for col in range(6):
            b = 0
            for bit in range(8):
                if fb[y][col * 8 + bit]:
                    b |= 0x80 >> bit
            out.append(b)
    assert len(out) == 192
    return bytes(out), fb


def fmt_bytes(data: bytes, per_line: int = 16) -> str:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = data[i : i + per_line]
        lines.append("    .byte " + ", ".join(f"${b:02X}" for b in chunk))
    return "\n".join(lines)


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    pal, bmp, _, _ = generate_persian_cat_icon()
    font = encode_font_4x6()
    splash, _ = generate_splash_48x32()
    (out_dir / "icon_data.inc").write_text(
        "; Auto-generated by gen_assets.py — Persian Cat 32x32 16-color icon ($0260..$047F)\n"
        "VMS_ICON_PALETTE:\n" + fmt_bytes(pal) + "\n\n"
        "VMS_ICON_BITMAP:\n" + fmt_bytes(bmp) + "\n"
    )
    (out_dir / "font_4x6.inc").write_text(
        "; Auto-generated by gen_assets.py — 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)\n"
        "FONT_4X6:\n" + fmt_bytes(font, per_line=12) + "\n"
    )
    (out_dir / "splash_art.inc").write_text(
        "; Auto-generated by gen_assets.py — CAT512 48x32 monochrome boot splash (192B)\n"
        "SPLASH_48X32:\n" + fmt_bytes(splash, per_line=12) + "\n"
    )
    print(f"Wrote icon_data.inc ({len(pal)+len(bmp)}B), font_4x6.inc ({len(font)}B), splash_art.inc ({len(splash)}B)")


if __name__ == "__main__":
    main()
