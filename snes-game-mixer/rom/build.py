#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) AI Game Mixer ROM builder.

Builds snes-game-mixer/rom/out/snes_game_mixer.sfc (128 KB LoROM):
  1. Generates static 16-bit 4bpp assets (tools/gen_assets.py).
  2. Validates GMIX v1 binary (../ml/out/mixer_llm.bin or --gmix / --synthetic),
     verifying magic, dims, offsets, and CRC16-CCITT, and embeds it in ONE
     single 64 KB GSU-2 linear bank (ROMB=$41, 0x10000..0x1FFFF).
  3. Assembles 65C816 + SuperFX GSU-2 code with asar and audits EVERY GSU-2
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


def validate_gmix(raw: bytes) -> bytes:
    assert len(raw) <= 65536, f"GMIX binary too large for Bank $41: {len(raw)} B"
    magic = raw[0:4]
    ver = raw[4]
    assert magic == b"GMIX" and ver == 1, f"Invalid GMIX header: {magic!r} v{ver}"
    dims = struct.unpack_from("<11B", raw, 5)
    assert dims == (3, 96, 96, 127, 104, 6, 4, 8, 28, 56, 36), f"Unexpected GMIX dims: {dims}"
    offs = struct.unpack_from("<10H", raw, 0x10)
    off_ood, off_luts, off_pals, off_art, off_emb, off_layers, off_lm, total_b, crc_stored, _flags = offs
    assert len(raw) == total_b == 0xD688, f"GMIX length mismatch: file={len(raw)} hdr={total_b}"
    assert (off_ood, off_luts, off_pals, off_art, off_emb, off_layers, off_lm) == (
        0x0040, 0x0100, 0x0500, 0x0600, 0x1000, 0x3FA0, 0xCC5E
    ), f"Unexpected GMIX offsets: {[hex(x) for x in offs[:7]]}"

    chk = bytearray(raw)
    chk[0x20] = 0
    chk[0x21] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"GMIX CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    print(f"Validated GMIX v1: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(gmix_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate static 4bpp SNES assets
    subprocess.run([sys.executable, str(GEN_ASSETS), "--out-dir", str(OUT_DIR)], check=True)

    # 2. Validate GMIX v1 binary
    if not gmix_path.exists():
        raise FileNotFoundError(f"GMIX binary not found: {gmix_path}")
    bank41 = validate_gmix(gmix_path.read_bytes())

    # 3. Assemble 65C816 + SuperFX GSU-2 with asar
    sym_path = OUT_DIR / "snes_game_mixer.sym"
    tmp_sfc = out_sfc.with_suffix(".sfc.tmp")
    cmd = ["asar", "--symbols=wla", f"--symbols-path={sym_path}", str(SRC_ASM), str(tmp_sfc)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 4. Audit EVERY GSU-2 I-cache block size (assert <= 512 B!)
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

    # 5. Assemble final 128 KB ROM (64 KB code+art + 64 KB Bank $41 GMIX v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code+art base, got {len(code_rom)} B"

    rom = bytearray(128 * 1024)
    rom[0x00000:0x10000] = code_rom
    rom[0x10000:0x20000] = bank41
    rom[0x7FD7] = 0x07  # 128 KB

    # Patch SNES LoROM checksum & complement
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
    trained = ml_dir / "mixer_llm.bin"
    synth = ml_dir / "synthetic_mixer.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--gmix", default=None, help="Path to GMIX v1 binary")
    ap.add_argument("--synthetic", action="store_true", help="Force synthetic_mixer.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_game_mixer.sfc"), help="Output .sfc path")
    args = ap.parse_args()

    if args.synthetic:
        gmix_path = synth
    elif args.gmix:
        gmix_path = Path(args.gmix)
    elif trained.exists():
        gmix_path = trained
    else:
        gmix_path = synth

    build_rom(gmix_path, Path(args.out))


if __name__ == "__main__":
    main()
