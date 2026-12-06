"""Generate Dreamcast VMU assets for `r/VMU` (VSSM v2):
1. `icon_data.inc`: 32x32 16-color Dreamcast menu icon (Reddit Snoo + Orangered Upvote Arrow)
2. `font_4x6.inc`: Compact 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)
3. `splash_art.inc`: 48x32 1-bit monochrome boot splash (`r/VMU 512B`, Snoo + Upvote + `A:NEW B:SUB`)
   stored in exact VMU XRAM Bank 0 + Bank 1 layout (192B active pixels)!
"""

from __future__ import annotations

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
    "^": [".#.", "###", ".#.", ".#.", "..."],  # Crisp Upvote Arrow!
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


def generate_rvmu_icon() -> tuple[bytes, bytes]:
    """Generate 32B ARGB4444 palette + 512B 32x32 4bpp r/VMU Orangered Snoo + Upvote icon."""
    palette_vals = [
        0xF112,  # 0: deep midnight slate bg
        0xFF40,  # 1: Reddit Orangered
        0xFF82,  # 2: warm highlight orange
        0xFFFF,  # 3: crisp white
        0xFCCC,  # 4: light gray shadow
        0xF29F,  # 5: Dreamcast / VMU cyan accent
        0xF345,  # 6: bezel gray
    ] + [0xF000] * 9
    pal_bytes = b"".join(v.to_bytes(2, "little") for v in palette_vals)

    grid = [[0 for _ in range(32)] for _ in range(32)]
    # Orangered rounded badge circle
    cx, cy = 15.5, 15.5
    for y in range(32):
        for x in range(32):
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 <= 14.5 ** 2:
                grid[y][x] = 1
            elif d2 <= 15.5 ** 2:
                grid[y][x] = 2
            if x in (0, 31) or y in (0, 31):
                grid[y][x] = 6

    # Crisp white upward upvote arrow on right + Snoo silhouette on left -> unified bold white Snoo face!
    # Antenna
    for x, y in [(16, 10), (17, 9), (18, 8), (19, 7), (20, 7), (21, 7)]:
        grid[y][x] = 3
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx * dx + dy * dy <= 1:
                grid[7 + dy][22 + dx] = 3
    # White oval Snoo head
    for y in range(11, 24):
        for x in range(7, 25):
            nx = (x - 15.5) / 8.2
            ny = (y - 17.5) / 5.6
            if nx * nx + ny * ny <= 1.0:
                grid[y][x] = 3
    # Round white ears
    for ex in (7, 24):
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                if dx * dx + dy * dy <= 4:
                    grid[15 + dy][ex + dx] = 3
    # Orangered eyes
    for ex in (12, 19):
        for dy in (0, 1):
            for dx in (0, 1):
                grid[16 + dy][ex + dx] = 1
    # Smile
    for x, y in [(12, 20), (13, 21), (14, 21), (15, 21), (16, 21), (17, 21), (18, 21), (19, 20)]:
        grid[y][x] = 1
    # Tiny cyan VMU upvote arrow at bottom center
    for x, y in [(15, 25), (16, 25), (14, 26), (15, 26), (16, 26), (17, 26), (15, 27), (16, 27), (15, 28), (16, 28)]:
        grid[y][x] = 5

    bmp = bytearray()
    for y in range(32):
        for x in range(0, 32, 2):
            bmp.append(((grid[y][x] & 0x0F) << 4) | (grid[y][x + 1] & 0x0F))
    assert len(pal_bytes) == 32 and len(bmp) == 512
    return pal_bytes, bytes(bmp)


def generate_splash_48x32() -> bytes:
    """Create crisp 48x32 1-bit monochrome `r/VMU` boot splash bitmap (192B = 32 rows x 6 bytes)."""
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

    # Top border line & Snoo icon on left (x=3..18, y=2..14)
    # Antenna
    for x, y in [(10, 4), (11, 3), (12, 2), (13, 2), (14, 2), (15, 2), (15, 3)]:
        fb[y][x] = 1
    # Ears
    for ex in (4, 16):
        for dy in (0, 1, 2):
            for dx in (0, 1):
                fb[8 + dy][ex + dx] = 1
    # Rounded head outline + fill
    for y in range(5, 14):
        for x in range(5, 16):
            nx = (x - 10.0) / 5.2
            ny = (y - 9.0) / 4.2
            if nx * nx + ny * ny <= 1.0:
                fb[y][x] = 1
    # Cutout eyes & smile (0 inside filled Snoo head!)
    fb[8][8] = 0
    fb[8][12] = 0
    for x in (8, 9, 10, 11, 12):
        fb[11][x] = 0
    fb[10][8] = 0
    fb[10][12] = 0

    # Big bold Upvote Arrow on right (x=39..45, y=3..11)
    for x, y in [
        (42, 3),
        (41, 4), (42, 4), (43, 4),
        (40, 5), (41, 5), (42, 5), (43, 5), (44, 5),
        (39, 6), (40, 6), (41, 6), (42, 6), (43, 6), (44, 6), (45, 6),
        (41, 7), (42, 7), (43, 7),
        (41, 8), (42, 8), (43, 8),
        (41, 9), (42, 9), (43, 9),
        (41, 10), (42, 10), (43, 10),
    ]:
        fb[y][x] = 1

    # Title "R/VMU" in center (x=18, y=3) + "512B" below (x=20, y=10)
    put_text("R/VMU", 18, 3)
    put_text("512B", 20, 10)

    # Inverted banner bar at y=16..22: "2024 SSM"
    for y in range(16, 23):
        for x in range(0, 48):
            fb[y][x] = 1
    put_text("1998 X 2024", 2, 17, invert=True)

    # Bottom controls prompt at y=25..29: "A:NEW B:SUB"
    put_text("A:NEW B:SUB", 2, 25)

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
    pal, bmp = generate_rvmu_icon()
    font = encode_font_4x6()
    splash = generate_splash_48x32()
    (out_dir / "icon_data.inc").write_text(
        "; Auto-generated by gen_assets.py — r/VMU 32x32 16-color icon ($0260..$047F)\n"
        "VMS_ICON_PALETTE:\n" + fmt_bytes(pal) + "\n\n"
        "VMS_ICON_BITMAP:\n" + fmt_bytes(bmp) + "\n"
    )
    (out_dir / "font_4x6.inc").write_text(
        "; Auto-generated by gen_assets.py — 4x6 monochrome bitmap font (ASCII $20..$5F, 192B)\n"
        "FONT_4X6:\n" + fmt_bytes(font, per_line=12) + "\n"
    )
    (out_dir / "splash_art.inc").write_text(
        "; Auto-generated by gen_assets.py — r/VMU 48x32 monochrome boot splash (192B)\n"
        "SPLASH_48X32:\n" + fmt_bytes(splash, per_line=12) + "\n"
    )
    print(f"Wrote icon_data.inc ({len(pal)+len(bmp)}B), font_4x6.inc ({len(font)}B), splash_art.inc ({len(splash)}B)")


if __name__ == "__main__":
    main()
