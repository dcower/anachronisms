#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) Execution-Verified Mini-ARC Program Synthesizer
ROM builder (snes-ai-arc/rom/out/snes_ai_arc.sfc — 128 KB LoROM).

Steps:
  1. Generates 16-bit 4bpp Mode 1 art, beveled ARC cell tiles, cyberdeck chrome,
     SNES keycaps, animated OAM cursor & 256-color CGRAM palette (tools/gen_assets.py).
  2. Validates ARCS v1 binary (../ml/out/arc_llm.bin or --arcs / --synthetic):
     verifies magic, dims, fixed offsets, total_bytes (57,600 B), and CRC16-CCITT,
     and embeds it cleanly in single GSU-2 linear Bank $41 (0x10000..0x1FFFF).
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


def validate_arcs(raw: bytes) -> bytes:
    assert len(raw) <= 65536, f"ARCS binary too large for Bank $41: {len(raw)} B"
    magic = raw[0:4]
    ver = raw[4]
    assert magic == b"ARCS" and ver == 1, f"Invalid ARCS header: {magic!r} v{ver}"
    nl, dm, dff, denc, vs, mout, topk, maxops, ntries, npuz, gdim = struct.unpack_from(
        "<BBBBBBBBBBB", raw, 5
    )
    assert (nl, dm, dff, denc, vs, mout, topk, maxops, ntries, npuz, gdim) == (
        3, 96, 96, 128, 29, 28, 8, 4, 12, 12, 6
    ), f"Unexpected ARCS dims: {(nl, dm, dff, denc, vs, mout, topk, maxops, ntries, npuz, gdim)}"

    f_in, off_luts, off_enc, off_emb, off_layers, off_lm, off_puz, total_b, crc_stored, _flags = (
        struct.unpack_from("<HHHHHHHHHH", raw, 0x10)
    )
    assert len(raw) == total_b == 0xE100, f"ARCS length mismatch: file={len(raw)} hdr={total_b}"
    assert (f_in, off_luts, off_enc, off_emb, off_layers, off_lm, off_puz) == (
        352, 0x0100, 0x0400, 0x3CE4, 0x47C4, 0xD482, 0xD800
    ), f"Unexpected ARCS offsets: {(f_in, hex(off_luts), hex(off_enc), hex(off_emb), hex(off_layers), hex(off_lm), hex(off_puz))}"

    chk = bytearray(raw)
    chk[0x20] = 0
    chk[0x21] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"ARCS CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    print(f"Validated ARCS v1: {len(raw):,} B (0x{len(raw):04X}), CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(arcs_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp Mode 1 art assets
    subprocess.run([sys.executable, str(GEN_ASSETS), "--out-dir", str(OUT_DIR)], check=True)

    # 2. Validate ARCS v1 binary for Bank $41
    if not arcs_path.exists():
        raise FileNotFoundError(f"ARCS binary not found: {arcs_path}")
    bank41 = validate_arcs(arcs_path.read_bytes())

    # 3. Assemble 65C816 + SuperFX GSU-2 code with asar (64 KB code + art base)
    sym_path = OUT_DIR / "snes_ai_arc.sym"
    tmp_sfc = out_sfc.with_suffix(".sfc.tmp")
    cmd = ["asar", "--symbols=wla", f"--symbols-path={sym_path}", str(SRC_ASM), str(tmp_sfc)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 4. Audit EVERY GSU-2 I-cache block size from symbols (must be <= 512 B!)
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
    max_sz = 0
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        assert end_name in syms, f"Missing {end_name}"
        sz = syms[end_name][1] - s_off
        max_sz = max(max_sz, sz)
        print(f"  GSU-2 {start_name[:-5]:16s}: {sz:3d} / 512 B ({100.0 * sz / 512.0:5.1f}%)")
        assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz} bytes!"
    print(f"  All {len(block_pairs)} GSU-2 I-cache blocks <= 512 B (max = {max_sz} B)!")

    # 5. Assemble final 128 KB LoROM image (64 KB code+art + 64 KB Bank $41 ARCS v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code+art base, got {len(code_rom)} bytes"

    rom = bytearray(128 * 1024)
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
    trained = ml_dir / "arc_llm.bin"
    synth = ml_dir / "synthetic_arc.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--arcs", default=None, help="Path to ARCS v1 binary")
    ap.add_argument("--synthetic", action="store_true", help="Force ../ml/out/synthetic_arc.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_arc.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.synthetic:
        arcs_path = synth
    elif args.arcs:
        arcs_path = Path(args.arcs)
    elif trained.exists():
        arcs_path = trained
    else:
        arcs_path = synth

    build_rom(arcs_path, Path(args.out))


if __name__ == "__main__":
    main()
