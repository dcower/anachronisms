#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) AI 3D Star-Fox Mesh Coder ROM builder.

Builds snes-ai-3d/rom/out/snes_ai_3d.sfc (128 KB LoROM):
  1. Generates 4bpp HUD font, chrome tiles, and Star-Fox Arwing emblem (out/hud_assets.bin).
  2. Validates M3D1 v1 binary (../ml/out/mesh3d_llm.bin or --m3d1 / --synthetic),
     verifying magic, dims, offsets, and CRC16-CCITT, and embeds it cleanly in
     single GSU-2 linear Bank $41 (0x10000..0x1FFFF, zero bank crossings!).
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
GEN_ASSETS = ROM_DIR / "tools" / "gen_assets.py"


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


def validate_m3d1(raw: bytes) -> bytes:
    assert len(raw) == 0xB994, f"Expected 47,508 B M3D1 v1, got {len(raw)} B"
    fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHBBB", raw, 0)
    magic, ver, nl, dm, dff, vs, mout, nprompt, tk, minl, maxl, w, h = fields[:13]
    off_luts, off_prims, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored = fields[13:21]
    mv, mt, npr = fields[21:24]
    assert magic == b"M3D1" and ver == 1, f"Invalid M3D1 header: {magic!r} v{ver}"
    assert (nl, dm, dff, vs, mout, nprompt, tk, minl, maxl, w, h) == (
        3, 96, 96, 58, 52, 6, 8, 16, 48, 160, 128
    ), f"Unexpected M3D1 dims: {fields[2:13]}"
    assert (off_luts, off_prims, off_pal, off_emb, off_layers, off_lm, total_b) == (
        0x0100, 0x0A30, 0x0D00, 0x1200, 0x27C0, 0xB47E, 0xB994
    ), f"Unexpected M3D1 offsets: {fields[13:20]}"
    assert (mv, mt, npr) == (160, 160, 7), f"Unexpected M3D1 mesh caps: {(mv, mt, npr)}"

    chk = bytearray(raw)
    chk[0x1E] = 0
    chk[0x1F] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"M3D1 CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    print(f"Validated M3D1 v1: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(m3d1_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp HUD font, chrome & Arwing emblem
    hud_bin = OUT_DIR / "hud_assets.bin"
    subprocess.run([sys.executable, str(GEN_ASSETS), "--out", str(hud_bin)], check=True)

    # 2. Validate M3D1 v1 binary for Bank $41
    if not m3d1_path.exists():
        raise FileNotFoundError(f"M3D1 binary not found: {m3d1_path}")
    bank41 = validate_m3d1(m3d1_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_ai_3d.sym"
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
        ((name, syms[name]) for name in syms if name.startswith("GsuBlock") and name.endswith("Start")),
        key=lambda kv: kv[1][1],
    )
    assert block_pairs, "No GsuBlock*Start symbols found!"
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        assert end_name in syms, f"Missing {end_name}"
        sz = syms[end_name][1] - s_off
        print(f"  GSU-2 {start_name[:-5]:16s} (${s_off:04X}): {sz:3d} / 512 B ({100.0 * sz / 512.0:5.1f}%)")
        assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz} bytes!"

    # 5. Assemble final 128 KB ROM image (64 KB code + 64 KB Bank $41 M3D1 v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code base, got {len(code_rom)} bytes"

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
    trained = ml_dir / "mesh3d_llm.bin"
    synth = ml_dir / "synthetic_mesh3d.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--m3d1", default=None, help="Path to M3D1 v1 binary")
    ap.add_argument("--synthetic", action="store_true", help="Force using ../ml/out/synthetic_mesh3d.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_3d.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.synthetic:
        m3d1_path = synth
    elif args.m3d1:
        m3d1_path = Path(args.m3d1)
    elif trained.exists():
        m3d1_path = trained
    else:
        m3d1_path = synth

    build_rom(m3d1_path, Path(args.out))


if __name__ == "__main__":
    main()
