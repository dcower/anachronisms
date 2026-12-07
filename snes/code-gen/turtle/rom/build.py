#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) True Conceptual Fusion Turtle ROM builder.

Builds snes-ai-turtle/rom/out/snes_ai_turtle.sfc (128 KB LoROM):
  1. Generates 4bpp HUD font, studio chrome tiles, 8bpp BG1 panels, and
     8-direction glowing OBJ turtle cursor sprites (out/hud_assets.bin).
  2. Validates TRTL v3 binary (../ml/out/turtle_llm.bin or --trtl), verifying
     magic, dims, offsets, OOD bitmap (384/1,280), and CRC16-CCITT, and embeds
     it cleanly in GSU linear Bank $41 (0x10000..0x1FFFF, zero bank crossings!).
  3. Assembles 65C816 + SuperFX GSU-2 code with asar and audits every GSU-2
     I-cache block (asserting <= 512 B per block!) and WRAM NMI code size.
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


def validate_trtl(raw: bytes) -> bytes:
    assert len(raw) == 0xB738, f"Expected 46,904 B TRTL v3, got {len(raw)} B"
    fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHBBBBHHHH20s", raw, 0)
    magic, ver, nl, dm, dff, vs, mout, nelems, tk, minl, maxl, w, h = fields[:13]
    off_luts, off_pal, off_emb, off_layers, off_lm, total_b, crc_stored, _flags = fields[13:21]
    n_subj, n_form, n_acc, _pad, max_vm_steps, off_ood_mask, off_ood_show, off_ood_seeds = fields[21:29]
    assert magic == b"TRTL" and ver == 3, f"Invalid TRTL header: {magic!r} v{ver}"
    assert (nl, dm, dff, vs, mout, nelems, tk, minl, maxl, w, h) == (
        3, 96, 96, 82, 56, 8, 8, 16, 64, 160, 128
    ), f"Unexpected TRTL v3 dims: {fields[2:13]}"
    assert (n_subj, n_form, n_acc, max_vm_steps) == (10, 4, 4, 640), (
        f"Unexpected TRTL v3 counts: {fields[21:26]}"
    )
    assert (off_luts, off_pal, off_emb, off_layers, off_lm, total_b) == (
        0x0100, 0x0430, 0x0600, 0x2500, 0xB1BE, 0xB738
    ), f"Unexpected TRTL v3 offsets: {fields[13:19]}"
    assert (off_ood_mask, off_ood_show, off_ood_seeds) == (
        0x0530, 0x05D0, 0x05F0
    ), f"Unexpected TRTL v3 OOD offsets: {fields[26:29]}"

    chk = bytearray(raw)
    chk[0x1C] = 0
    chk[0x1D] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"TRTL CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"
    ood_bits = sum(bin(b).count("1") for b in raw[0x0530:0x05D0])
    print(
        f"Validated TRTL v3: {len(raw):,} B, CRC16=0x{crc_stored:04X}, "
        f"OOD={ood_bits}/1280 (fits ONE GSU-2 Bank $41!)"
    )

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def build_rom(trtl_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp HUD font, chrome & 8-dir glowing OBJ turtle cursor sprites
    hud_bin = OUT_DIR / "hud_assets.bin"
    subprocess.run([sys.executable, str(GEN_ASSETS), "--out", str(hud_bin)], check=True)

    # 2. Validate TRTL v3 binary for Bank $41
    if not trtl_path.exists():
        raise FileNotFoundError(f"TRTL binary not found: {trtl_path}")
    bank41 = validate_trtl(trtl_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_ai_turtle.sym"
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

    if "WramCodeSrc" in syms and "WramCodeEnd" in syms:
        wram_sz = syms["WramCodeEnd"][1] - syms["WramCodeSrc"][1]
        print(f"  WRAM NMI+GSU code   : {wram_sz:3d} / 1024 B ($0200..${0x0200 + wram_sz - 1:04X})")
        assert wram_sz <= 0x0400, f"WRAM code spilled into $0600 staging buffers: {wram_sz} B!"

    block_pairs = sorted(
        ((name, syms[name]) for name in syms if name.startswith("GsuBlock") and name.endswith("Start")),
        key=lambda kv: int(kv[0][len("GsuBlock") : -len("Start")]),
    )
    assert block_pairs, "No GsuBlock*Start symbols found!"
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        assert end_name in syms, f"Missing {end_name}"
        sz = syms[end_name][1] - s_off
        print(f"  GSU-2 {start_name[:-5]:16s}: {sz:3d} / 512 B ({100.0 * sz / 512.0:5.1f}%)")
        assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz} bytes!"

    # 5. Assemble final 128 KB ROM image (64 KB code + 64 KB Bank $41 TRTL v3)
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
    trained = ml_dir / "turtle_llm.bin"
    synth = ml_dir / "synthetic_turtle.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--trtl", default=None, help="Path to TRTL v3 binary (default: ../ml/out/turtle_llm.bin or synthetic)")
    ap.add_argument("--synthetic", action="store_true", help="Force using ../ml/out/synthetic_turtle.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_turtle.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.synthetic:
        trtl_path = synth
    elif args.trtl:
        trtl_path = Path(args.trtl)
    elif trained.exists():
        trtl_path = trained
    else:
        trtl_path = synth

    build_rom(trtl_path, Path(args.out))


if __name__ == "__main__":
    main()
