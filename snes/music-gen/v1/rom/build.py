#!/usr/bin/env python3
"""Reproducible 3-CPU SNES + SuperFX + Sony SPC700/S-DSP AI Music ROM Builder.

Builds snes-ai-music/rom/out/snes_ai_music.sfc (128 KB LoROM):
  1. Synthesizes & BRR-encodes 29 SNES instruments (gen_brr.py -> spc_brr_*.bin).
  2. Generates 256 4bpp Mode 1 Tracker HUD tiles (gen_hud.py -> hud_assets.bin).
  3. Validates SMUS v1 binary (../ml/out/music_llm.bin = 20,198 B, CRC16-CCITT)
     and packs ARAM music/ADSR tables (spc_tables.bin = 448 B for ARAM $0D00).
  4. Assembles Sony SPC700 sound driver natively via `asar` (`arch spc700`).
  5. Assembles 65C816 + SuperFX GSU-2 code via `asar` and audits EVERY GSU-2
     I-cache block (asserting <= 512 B per block!) and WRAM engine size.
  6. Assembles final 128 KB ROM (64 KB code/BRR + 64 KB Bank $41 SMUS v1) and
     patches valid SNES LoROM header size ($07) & checksum/complement.
"""

from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from pathlib import Path

ROM_DIR = Path(__file__).resolve().parent
SRC_DIR = ROM_DIR / "src"
OUT_DIR = ROM_DIR / "out"
TOOLS_DIR = ROM_DIR / "tools"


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


def validate_smus(raw: bytes) -> bytes:
    assert len(raw) == 0x4EE6, f"Expected 20,198 B SMUS v1, got {len(raw)} B"
    fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHHHBBH", raw, 0)
    magic, ver, nl, dm, dff, vocab, mout, nstyles, nppos, tbar, sbar, topk, ntemps = fields[:13]
    off_mt, off_luts, off_sm, off_emb, off_layers, off_lm, crc_stored, total_b, off_pitch, off_sb = fields[13:23]
    assert magic == b"SMUS" and ver == 1, f"Invalid SMUS header: {magic!r} v{ver}"
    assert (nl, dm, dff, vocab, mout, nstyles, nppos, tbar, sbar, topk, ntemps) == (
        2, 64, 64, 92, 80, 8, 4, 24, 8, 8, 4
    ), f"Unexpected SMUS v1 dims: {fields[2:13]}"
    assert (off_mt, off_luts, off_sm, off_emb, off_layers, off_lm, total_b, off_pitch, off_sb) == (
        0x0040, 0x0100, 0x0700, 0x0800, 0x1F00, 0x4994, 0x4EE6, 0x0780, 0x00C0
    ), f"Unexpected SMUS v1 offsets: {fields[13:23]}"

    chk = bytearray(raw)
    chk[0x1C] = 0
    chk[0x1D] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"SMUS CRC16 mismatch: calc=0x{crc_calc:04X}, stored=0x{crc_stored:04X}"
    print(f"Validated SMUS v1: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def pack_spc_tables(smus_raw: bytes, adsr_raw: bytes, out_path: Path) -> None:
    """Pack exact 448-byte ARAM $0D00..$0EBF table block for spc_driver.asm."""
    assert len(adsr_raw) == 64
    tbl = bytearray(448)
    # $0D00..$0D2F (48 B): CHORD_NOTES[16][3]
    tbl[0x000:0x030] = smus_raw[0x0040:0x0070]
    # $0D30..$0D6F (64 B): ARP_PATTERNS[8][8]
    tbl[0x030:0x070] = smus_raw[0x0070:0x00B0]
    # $0D70..$0D7F (16 B): DRUM_BEATS[8][2]
    tbl[0x070:0x080] = smus_raw[0x00B0:0x00C0]
    # $0D80..$0DFF (128 B): STYLE_META[8][16]
    tbl[0x080:0x100] = smus_raw[0x0700:0x0780]
    # $0E00..$0E5F (96 B): SDSP_PITCH[48] uint16 LE
    tbl[0x100:0x160] = smus_raw[0x0780:0x07E0]
    # $0E60..$0E63 (4 B): DYN_VOL_SCALE[4]
    tbl[0x160:0x164] = smus_raw[0x07E0:0x07E4]
    # $0E80..$0EBF (64 B): ADSR_TBL[32][2]
    tbl[0x180:0x1C0] = adsr_raw
    out_path.write_bytes(tbl)
    print(f"Packed SPC700 ARAM tables: {out_path} ({len(tbl)} B -> ARAM $0D00..$0EBF)")


def build_rom(smus_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 29 BRR instruments & Mode 1 Tracker HUD tiles
    subprocess.run([sys.executable, str(TOOLS_DIR / "gen_brr.py"), "--out-dir", str(OUT_DIR)], check=True)
    subprocess.run([sys.executable, str(TOOLS_DIR / "gen_hud.py"), "--out", str(OUT_DIR / "hud_assets.bin")], check=True)

    # 2. Validate SMUS v1 binary and pack SPC700 ARAM tables
    if not smus_path.exists():
        raise FileNotFoundError(f"SMUS binary not found: {smus_path}")
    smus_raw = smus_path.read_bytes()
    bank41 = validate_smus(smus_raw)
    pack_spc_tables(smus_raw, (OUT_DIR / "spc_adsr_tbl.bin").read_bytes(), OUT_DIR / "spc_tables.bin")

    # 3. Assemble Sony SPC700 sound driver natively via asar (arch spc700)
    spc_asm = SRC_DIR / "spc_driver.asm"
    spc_bin = OUT_DIR / "spc_driver.bin"
    subprocess.run(["asar", str(spc_asm), str(spc_bin)], check=True)
    spc_sz = spc_bin.stat().st_size
    print(f"Assembled Sony SPC700 driver: {spc_sz:,} B (ARAM $0200..${0x0200 + spc_sz - 1:04X})")
    assert 0x0200 + spc_sz < 0x0C00, f"SPC driver spilled into $0C00 bar buffers: {spc_sz} B!"

    # 4. Assemble 65C816 + SuperFX GSU-2 code via asar
    sym_path = OUT_DIR / "snes_ai_music.sym"
    tmp_sfc = out_sfc.with_suffix(".sfc.tmp")
    cmd = ["asar", "--symbols=wla", f"--symbols-path={sym_path}", str(SRC_DIR / "main.asm"), str(tmp_sfc)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 5. Audit WRAM parallel engine size and EVERY GSU-2 I-cache block (must be <= 512 B!)
    syms: dict[str, tuple[int, int]] = {}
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

    assert "WramCodeSrc" in syms and "WramCodeEnd" in syms
    wram_sz = syms["WramCodeEnd"][1] - syms["WramCodeSrc"][1]
    print(f"  WRAM 65C816 engine  : {wram_sz:4d} / 7168 B ($0200..${0x0200 + wram_sz - 1:04X})")
    assert wram_sz <= 0x1C00, f"WRAM engine collided with stack ($1E00): {wram_sz} B!"

    block_pairs = sorted(
        ((name, syms[name]) for name in syms if name.startswith("GsuBlock") and name.endswith("Start")),
        key=lambda kv: int(kv[0][len("GsuBlock") : -len("Start")]),
    )
    assert block_pairs, "No GsuBlock*Start symbols found!"
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        assert end_name in syms, f"Missing {end_name}"
        sz = syms[end_name][1] - s_off
        print(f"  GSU-2 {start_name[:-5]:14s}: {sz:4d} /  512 B ({100.0 * sz / 512.0:5.1f}%)")
        assert sz <= 512, f"{start_name[:-5]} exceeded 512 B I-cache: {sz} bytes!"

    # 6. Assemble final 128 KB LoROM image (64 KB code/BRR + 64 KB Bank $41 SMUS v1)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code base, got {len(code_rom)} bytes"

    rom = bytearray(128 * 1024)
    rom[0x00000:0x10000] = code_rom
    rom[0x10000:0x20000] = bank41

    # Patch ROMSize ($7FD7 = $07 = 128 KB) and valid SNES LoROM checksum/complement
    rom[0x7FD7] = 0x07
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
    default_smus = ROM_DIR.parent / "ml" / "out" / "music_llm.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--smus", default=str(default_smus), help="Path to SMUS v1 binary")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_music.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()
    build_rom(Path(args.smus), Path(args.out))


if __name__ == "__main__":
    main()
