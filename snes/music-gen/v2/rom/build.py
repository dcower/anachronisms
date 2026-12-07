#!/usr/bin/env python3
"""Reproducible 3-CPU SNES + SuperFX + Sony SPC700/S-DSP AI Symphony Builder (SMUS v2).

Builds snes-ai-music/rom/out/snes_ai_music.sfc (256 KB LoROM):
  1. Synthesizes & BRR-encodes the 30-instrument Multi-Cycle ~38 KB SNES Soundfont
     + 2 double-buffered Live AI Choir slots (gen_brr.py -> spc_brr_*, spc_soundfont_meta.json).
  2. Generates 256 4bpp Mode 1 Tracker HUD tiles (gen_hud.py -> hud_assets.bin).
  3. Validates SMUS v2 binary (../ml/out/music_llm.bin = 22,006 B, CRC16-CCITT)
     and packs 512 B ARAM music/pitch/vibrato/ADSR tables (spc_tables.bin -> ARAM $1080).
  4. Assembles Sony SPC700 sound driver natively via `asar` (`arch spc700`).
  5. Assembles 65C816 + SuperFX GSU-2 code via `asar` and audits EVERY GSU-2
     I-cache block (asserting <= 512 B per block!) and WRAM engine size.
  6. Assembles final 256 KB LoROM image:
       - $00000..$0FFFF (64 KB): Bank $00 (65C816/HUD/SPC) + Bank $01 (GSU-2 Engine A+B)
       - $10000..$1FFFF (64 KB): Bank $41 (SMUS v2 22,006 B model weights & tables)
       - $20000..$2FFFF (64 KB): Bank $42 (~38 KB Multi-Cycle BRR Soundfont)
       - $30000..$3FFFF (64 KB): Bank $43 (clean zero padding to 256 KB power-of-2)
     Patches valid SNES LoROM header size ($08 = 256 KB) & checksum/complement.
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


def validate_smus_v2(raw: bytes) -> bytes:
    assert len(raw) == 0x55F6, f"Expected 22,006 B SMUS v2, got {len(raw)} B"
    fields = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHHHHHHBBBBH", raw, 0)
    (
        magic, ver, nl, dm, dff, vocab, mout, nstyles, nsec, nppos, tbar, topk, ntemps,
        off_mt, off_luts, off_sm, off_emb, off_layers, off_lm, crc_stored, total_b,
        off_pitch, off_sb, off_fmt, off_sin, off_arc,
        midi_base, n_pitches, n_ai, arc_len, _flags,
    ) = fields
    assert magic == b"SMUS" and ver == 2, f"Invalid SMUS v2 header: {magic!r} v{ver}"
    assert (nl, dm, dff, vocab, mout, nstyles, nsec, nppos, tbar, topk, ntemps) == (
        2, 64, 64, 112, 96, 8, 4, 4, 30, 8, 4
    ), f"Unexpected SMUS v2 dims: {fields[2:13]}"
    assert (off_mt, off_luts, off_sm, off_emb, off_layers, off_lm, total_b, off_pitch, off_sb, off_fmt, off_sin, off_arc) == (
        0x0040, 0x0200, 0x0800, 0x0900, 0x2500, 0x4F94, 0x55F6, 0x0880, 0x00C0, 0x0100, 0x0180, 0x0148
    ), f"Unexpected SMUS v2 offsets: {fields[13:26]}"
    assert (midi_base, n_pitches, n_ai, arc_len) == (40, 48, 8, 16)

    chk = bytearray(raw)
    chk[0x1C] = 0
    chk[0x1D] = 0
    crc_calc = crc16_ccitt(bytes(chk))
    assert crc_calc == crc_stored, f"SMUS v2 CRC16 mismatch: calc=0x{crc_calc:04X}, stored=0x{crc_stored:04X}"
    print(f"Validated SMUS v2: {len(raw):,} B, CRC16=0x{crc_stored:04X} (fits ONE GSU-2 Bank $41!)")

    bank41 = bytearray(65536)
    bank41[: len(raw)] = raw
    return bytes(bank41)


def pack_spc_tables(smus_raw: bytes, adsr_raw: bytes, out_path: Path) -> None:
    """Pack exact 512-byte ARAM $1080..$127F table block for spc_driver.asm."""
    assert len(adsr_raw) == 64
    tbl = bytearray(512)
    # $1080..$10AF (48 B): CHORD_NOTES[16][3]
    tbl[0x000:0x030] = smus_raw[0x0040:0x0070]
    # $10B0..$10EF (64 B): ARP_PATTERNS[8][8]
    tbl[0x030:0x070] = smus_raw[0x0070:0x00B0]
    # $10F0..$10FF (16 B): DRUM_BEATS[8][2]
    tbl[0x070:0x080] = smus_raw[0x00B0:0x00C0]
    # $1100..$117F (128 B): STYLE_META[8][16]
    tbl[0x080:0x100] = smus_raw[0x0800:0x0880]
    # $1180..$11DF (96 B): SDSP_PITCH[48] uint16 LE
    tbl[0x100:0x160] = smus_raw[0x0880:0x08E0]
    # $11E0..$11E3 (4 B): DYN_VOL_SCALE[4]
    tbl[0x160:0x164] = smus_raw[0x08E0:0x08E4]
    # $11E4..$11F3 (16 B): VIB_LUT[16] signed int8 (~+-18.5 cents pitch-proportional vibrato!)
    vib_lut = [0, 8, 16, 20, 22, 20, 16, 8, 0, -8, -16, -20, -22, -20, -16, -8]
    tbl[0x164:0x174] = bytes(v & 0xFF for v in vib_lut)
    # $1200..$123F (64 B): ADSR_TBL[32][2]
    tbl[0x180:0x1C0] = adsr_raw
    out_path.write_bytes(tbl)
    print(f"Packed SPC700 ARAM tables: {out_path} ({len(tbl)} B -> ARAM $1080..$127F)")


def build_rom(smus_path: Path, out_sfc: Path, skip_brr: bool = False) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 30 Multi-Cycle BRR Soundfont instruments + 2 AI Choir slots & HUD tiles
    if not skip_brr or not (OUT_DIR / "spc_brr_data.bin").exists():
        subprocess.run([sys.executable, str(TOOLS_DIR / "gen_brr.py"), "--out-dir", str(OUT_DIR)], check=True)
    subprocess.run([sys.executable, str(TOOLS_DIR / "gen_hud.py"), "--out", str(OUT_DIR / "hud_assets.bin")], check=True)

    brr_data = (OUT_DIR / "spc_brr_data.bin").read_bytes()
    assert len(brr_data) % 3 == 0 and len(brr_data) <= 48128, f"Invalid BRR Soundfont size: {len(brr_data)} B"
    triplets = len(brr_data) // 3
    (OUT_DIR / "spc_brr_triplets.bin").write_bytes(struct.pack("<H", triplets))

    # 2. Validate SMUS v2 binary and pack SPC700 ARAM tables
    if not smus_path.exists():
        raise FileNotFoundError(f"SMUS v2 binary not found: {smus_path}")
    smus_raw = smus_path.read_bytes()
    bank41 = validate_smus_v2(smus_raw)
    pack_spc_tables(smus_raw, (OUT_DIR / "spc_adsr_tbl.bin").read_bytes(), OUT_DIR / "spc_tables.bin")

    # 3. Assemble Sony SPC700 sound driver natively via asar (arch spc700)
    spc_asm = SRC_DIR / "spc_driver.asm"
    spc_bin = OUT_DIR / "spc_driver.bin"
    subprocess.run(["asar", str(spc_asm), str(spc_bin)], check=True)
    spc_sz = spc_bin.stat().st_size
    print(f"Assembled Sony SPC700 driver: {spc_sz:,} B (ARAM $0200..${0x0200 + spc_sz - 1:04X})")
    assert 0x0200 + spc_sz < 0x0F00, f"SPC driver spilled into $0F00 bar buffers: {spc_sz} B!"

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

    # 6. Assemble final 256 KB LoROM image:
    #    - 0x00000..0x0FFFF: 64 KB code/HUD/SPC/GSU-2
    #    - 0x10000..0x1FFFF: 64 KB Bank $41 SMUS v2 (22,006 B)
    #    - 0x20000..0x2FFFF: 64 KB Bank $42 Multi-Cycle BRR Soundfont (~38 KB)
    #    - 0x30000..0x3FFFF: 64 KB Bank $43 zero padding (exact 256 KB power-of-2)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) == 0x10000, f"Expected 64 KB code base, got {len(code_rom)} bytes"

    bank42 = bytearray(65536)
    bank42[: len(brr_data)] = brr_data

    rom = bytearray(256 * 1024)
    rom[0x00000:0x10000] = code_rom
    rom[0x10000:0x20000] = bank41
    rom[0x20000:0x30000] = bank42

    # Patch ROMSize ($7FD7 = $08 = 256 KB) and valid SNES LoROM checksum/complement
    rom[0x7FD7] = 0x08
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
    print(f"  Soundfont: {len(brr_data):,} B ({triplets} triplets) in Bank $42 -> ARAM $1400")
    print(f"  Checksum: 0x{checksum:04X} | Complement: 0x{complement:04X} (VALID)")


def main() -> None:
    default_smus = ROM_DIR.parent / "ml" / "out" / "music_llm.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--smus", default=str(default_smus), help="Path to SMUS v2 binary")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_ai_music.sfc"), help="Output .sfc ROM path")
    ap.add_argument("--skip-brr", action="store_true", help="Reuse existing spc_brr_data.bin if present")
    args = ap.parse_args()
    build_rom(Path(args.smus), Path(args.out), skip_brr=args.skip_brr)


if __name__ == "__main__":
    main()
