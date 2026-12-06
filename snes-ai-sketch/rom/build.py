#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) AI Sketch Coder ROM builder.

Builds snes-ai-sketch/rom/out/snes_ai_sketch.sfc (128 KB LoROM):
  1. Generates 4bpp Mode 1 HUD font/chrome, OBJ cursor sprites & 256-color CGRAM
     (tools/gen_hud.py).
  2. Validates SKTC v1 binary (../ml/out/sketch_llm.bin, --sktc, --synthetic,
     or --ui-preview blank bank) and embeds it in GSU linear Bank $41
     (0x10000..0x1FFFF, zero bank crossings!).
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
GEN_HUD = ROM_DIR / "tools" / "gen_hud.py"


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


def validate_sktc(raw: bytes) -> bytes:
    assert len(raw) == 0xF5B0, f"Expected 62,896 B (0xF5B0) SKTC v1, got {len(raw)} B"
    hdr = struct.unpack_from("<4sBBBBBBHHHHHHHHHH", raw, 0)
    (
        magic, ver, d_model, n_ops, max_steps, n_presets, grid_size, k_in,
        off_luts, off_presets, off_emb, off_enc, off_ar, off_heads,
        total_bytes, crc_stored, flags,
    ) = hdr
    assert magic == b"SKTC" and ver == 1, f"Invalid SKTC header: {magic!r} v{ver}"
    assert (d_model, n_ops, max_steps, n_presets, grid_size, k_in) == (128, 10, 8, 12, 16, 576), (
        f"Unexpected SKTC dims: {(d_model, n_ops, max_steps, n_presets, grid_size, k_in)}"
    )
    assert (off_luts, off_presets, off_emb, off_enc, off_ar, off_heads, total_bytes) == (
        0x0040, 0x0080, 0x0280, 0x1F80, 0xAA0A, 0xEC12, 0xF5B0
    ), f"Unexpected SKTC offsets: {hdr[8:15]}"
    chk = bytearray(raw)
    chk[0x1A] = 0
    chk[0x1B] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"SKTC CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    print(f"Validated SKTC v1: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")
    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(sktc_path: Path | None, out_sfc: Path, ui_preview: bool = False) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate Mode 1 4bpp HUD, OBJ cursor & CGRAM palettes
    subprocess.run([sys.executable, str(GEN_HUD), "--out-dir", str(OUT_DIR)], check=True)

    # 2. Load/validate SKTC v1 binary for Bank $41
    if ui_preview:
        print("UI preview mode: using blank 64 KB Bank $41")
        bank41 = bytes(65536)
    else:
        assert sktc_path is not None and sktc_path.exists(), f"SKTC binary not found: {sktc_path}"
        bank41 = validate_sktc(sktc_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code+art base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_ai_sketch.sym"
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

    # 5. Assemble final 128 KB ROM image (64 KB code+art + 64 KB Bank $41 SKTC v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code+art base, got {len(code_rom)} bytes"

    rom_size = 128 * 1024  # 128 KB (1 Mbit) LoROM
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
    trained = ml_dir / "sketch_llm.bin"
    synth = ml_dir / "synthetic_sketch.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--sktc", default=None, help="Path to SKTC v1 binary")
    ap.add_argument("--synthetic", action="store_true", help="Force ../ml/out/synthetic_sketch.bin")
    ap.add_argument("--ui-preview", action="store_true", help="Build UI preview with blank Bank $41")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_sketch.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.ui_preview:
        build_rom(None, Path(args.out), ui_preview=True)
        return

    if args.synthetic:
        sktc = synth
    elif args.sktc:
        sktc = Path(args.sktc)
    elif trained.exists():
        sktc = trained
    else:
        sktc = synth
    build_rom(sktc, Path(args.out))


if __name__ == "__main__":
    main()
