#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) AI Playable Micro-Game Maker ROM builder.

Builds snes-ai-arcade/rom/out/snes_ai_arcade.sfc (128 KB LoROM):
  1. Generates 16-bit 4bpp pixel-art sprites, 6 BG1 arena themes, BG2 HUD font/chrome,
     and 6 256-color Mode 1 CGRAM palettes (tools/gen_sprites.py).
  2. Validates ARCD v1 binary (../ml/out/arcade_llm.bin or --arcd / --synthetic),
     verifying magic, dims, offsets, and CRC16-CCITT, and embeds it cleanly in
     GSU linear Bank $41 (0x10000..0x1FFFF, zero bank crossings!).
  3. Assembles 65C816 + SuperFX GSU-2 code with asar and audits every GSU-2
     I-cache block (asserting <= 512 B per block!).
  4. Patches valid SNES LoROM header size ($07 = 128 KB) & checksum/complement.
"""

from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from pathlib import Path

ROM_DIR = Path(__file__).resolve().parent
SRC_ASM = ROM_DIR / "src" / "main.asm"
OUT_DIR = ROM_DIR / "out"
GEN_SPRITES = ROM_DIR / "tools" / "gen_sprites.py"


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def validate_arcd(raw: bytes) -> bytes:
    assert len(raw) <= 65536, f"ARCD binary too large for Bank $41: {len(raw)} B"
    magic = raw[0:4]
    ver = raw[4]
    assert magic == b"ARCD" and ver == 1, f"Invalid ARCD header: {magic!r} v{ver}"
    nl, dm, dff, vs, mout, ngenres, topk, minl, maxl = struct.unpack_from("<BBBBBBBBB", raw, 5)
    assert (nl, dm, dff, vs, mout, ngenres, topk, minl, maxl) == (3, 96, 96, 86, 80, 6, 8, 24, 40), (
        f"Unexpected ARCD dims: {(nl, dm, dff, vs, mout, ngenres, topk, minl, maxl)}"
    )
    off_luts, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored, _flags = struct.unpack_from(
        "<HHHHHHHH", raw, 0x10
    )
    assert len(raw) == total_b, f"ARCD length mismatch: file={len(raw)} hdr={total_b}"
    assert (off_luts, off_pal, off_emb, off_layers, off_lm) == (
        0x0100, 0x0500, 0x0700, 0x2740, 0xB3FE
    ), f"Unexpected ARCD offsets: {(hex(off_luts), hex(off_pal), hex(off_emb), hex(off_layers), hex(off_lm))}"

    chk = bytearray(raw)
    chk[0x1C] = 0
    chk[0x1D] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"ARCD CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    print(f"Validated ARCD v1: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(arcd_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp pixel-art sprites, BG1 themes, BG2 HUD font & palettes
    subprocess.run([sys.executable, str(GEN_SPRITES), "--out-dir", str(OUT_DIR)], check=True)

    # 2. Validate ARCD v1 binary for Bank $41
    if not arcd_path.exists():
        raise FileNotFoundError(f"ARCD binary not found: {arcd_path}")
    bank41 = validate_arcd(arcd_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code + art base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_ai_arcade.sym"
    tmp_sfc = out_sfc.with_suffix(".sfc.tmp")
    cmd = ["asar", "--symbols=wla", f"--symbols-path={sym_path}", str(SRC_ASM), str(tmp_sfc)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 4. Audit every GSU-2 I-cache block size from symbols (must be <= 512 B!)
    syms: dict[str, tuple[int, int]] = {}
    if sym_path.exists():
        for line in sym_path.read_text().splitlines():
            line = line.strip()
            if ":" in line and " " in line:
                addr_s, name = line.split(" ", 1)
                if ":" in addr_s:
                    b_s, o_s = addr_s.split(":")
                    try:
                        syms[name.strip()] = (int(b_s, 16), int(o_s, 16))
                    except ValueError:
                        pass

    block_pairs = sorted(
        (name, syms[name]) for name in syms if name.startswith("GsuBlock") and name.endswith("Start")
    )
    assert block_pairs, "No GsuBlock*Start symbols found!"
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        assert end_name in syms, f"Missing {end_name}"
        sz = syms[end_name][1] - s_off
        print(f"  GSU-2 {start_name[:-5]:16s}: {sz:3d} / 512 B ({100.0 * sz / 512.0:5.1f}%)")
        assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz} bytes!"

    # 5. Assemble final 128 KB ROM image (64 KB code+art + 64 KB Bank $41 ARCD v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code+art base, got {len(code_rom)} bytes"

    rom_size = 128 * 1024  # 128 KB (1 Mbit!) LoROM
    rom = bytearray(rom_size)
    rom[0x00000:0x10000] = code_rom
    rom[0x10000:0x20000] = bank41

    # Patch ROMSize byte ($7FD7): $07 = 128 KB
    rom[0x7FD7] = 0x07

    # Compute & patch valid SNES LoROM header checksum & complement ($7FDC..$7FDF)
    rom[0x7FDC:0x7FE0] = b"\x00\x00\xFF\xFF"
    checksum = sum(rom) & 0xFFFF
    complement = checksum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, complement, checksum)
    assert (sum(rom) & 0xFFFF) == checksum
    assert (complement ^ checksum) == 0xFFFF

    out_sfc.write_bytes(rom)
    title = rom[0x7FC0:0x7FD5].decode("ascii", errors="replace")
    print(f"Built {out_sfc} ({len(rom):,} bytes = {len(rom) // 1024} KB)")
    print(
        f"  Header: title='{title}' map=0x{rom[0x7FD5]:02X} type=0x{rom[0x7FD6]:02X} "
        f"romSz=0x{rom[0x7FD7]:02X} expRAM=0x{rom[0x7FBD]:02X} (64KB)"
    )
    print(f"  Checksum: 0x{checksum:04X} | Complement: 0x{complement:04X} (VALID)")


def main() -> None:
    ml_dir = ROM_DIR.parent / "ml" / "out"
    trained = ml_dir / "arcade_llm.bin"
    synth = ml_dir / "synthetic_arcade.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--arcd", default=None, help="Path to ARCD v1 binary (default: ../ml/out/arcade_llm.bin or synthetic)")
    ap.add_argument("--synthetic", action="store_true", help="Force using ../ml/out/synthetic_arcade.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_arcade.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.synthetic:
        arcd_path = synth
    elif args.arcd:
        arcd_path = Path(args.arcd)
    elif trained.exists():
        arcd_path = trained
    else:
        arcd_path = synth

    build_rom(arcd_path, Path(args.out))


if __name__ == "__main__":
    main()
