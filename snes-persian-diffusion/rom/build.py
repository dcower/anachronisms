#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) Persian Cat Diffuser ROM builder.

Builds snes-persian-diffusion/rom/out/snes_persian_diff.sfc:
  1. Generates 4bpp HUD font, CRT chrome, step LEDs & mode pills (out/hud_font.bin).
  2. Parses PFDF v1 binary (../ml/out/persian_diff_snes.bin or --pfdf), bank-aligns
     all 79 records (28 layers, pos_8x8, pos_4x4, out_norm_gamma, 48 Ada tables) into
     GSU linear banks $42..$47 so NO record straddles a 64 KB bank boundary, and packs
     Bank $41 (34,848 B LUTs + 79-entry Pointer Table at $41:$8940).
  3. Assembles 65C816 + SuperFX GSU-2 code with asar (verifying every I-cache block <= 512 B).
  4. Embeds Bank $41 + bank-aligned weights, sets valid SNES LoROM header size & checksum.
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

# Exact PFDF v1 layer record types (rec_id 0..27): False=PW, True=DW
REC_IS_DW = [
    False,        # 0:  stem32 (12->16)
    True, False,  # 1,2: blk0 (enc32, 16)
    False,        # 3:  down16 (16->32)
    True, False,  # 4,5: blk1 (enc16, 32)
    False,        # 6:  down8 (32->48)
    True, False,  # 7,8: blk2 (enc8_0, 48)
    True, False,  # 9,10: blk3 (enc8_1, 48)
    False,        # 11: down4 (48->96)
    True, False,  # 12,13: blk4 (bot4_0, 96)
    True, False,  # 14,15: blk5 (bot4_1, 96)
    False,        # 16: up8 (96->48)
    True, False,  # 17,18: blk6 (dec8_0, 48)
    True, False,  # 19,20: blk7 (dec8_1, 48)
    False,        # 21: up16 (48->32)
    True, False,  # 22,23: blk8 (dec16, 32)
    False,        # 24: up32 (32->16)
    True, False,  # 25,26: blk9 (dec32, 16)
    False,        # 27: head (16->12, out_mode=1)
]
assert len(REC_IS_DW) == 28


def parse_and_pack_pfdf(raw: bytes) -> tuple[bytes, bytes, int]:
    """Parse PFDF v1, pack Bank $41 (64 KB) + bank-aligned weights ($42..), returning
    (bank41_64k, weights_banks_bytes, rom_size_bytes)."""
    assert len(raw) >= 64 and raw[:4] == b"PFDF", "Invalid PFDF magic"
    ver, flags = struct.unpack_from("<HH", raw, 4)
    assert ver == 1, f"Unsupported PFDF version {ver}"
    num_coats, num_t_slots, num_blocks, num_records = struct.unpack_from("<4B", raw, 8)
    ch = struct.unpack_from("<4B", raw, 12)
    blk_enc = struct.unpack_from("<4B", raw, 16)
    blk_dec = struct.unpack_from("<4B", raw, 20)
    style_bytes, res0 = struct.unpack_from("<HH", raw, 24)
    lut_off, w_off, ada_off, total_bytes = struct.unpack_from("<IIII", raw, 28)

    assert total_bytes == len(raw), f"total_bytes {total_bytes} != file len {len(raw)}"
    assert (num_coats, num_t_slots, num_blocks, num_records) == (6, 8, 10, 28), (
        f"Unexpected header counts: {(num_coats, num_t_slots, num_blocks, num_records)}"
    )
    assert ch == (16, 32, 48, 96) and blk_enc == (1, 1, 2, 2) and blk_dec == (1, 1, 2, 0), (
        f"Unexpected U-Net dims: ch={ch} enc={blk_enc} dec={blk_dec}"
    )
    assert style_bytes == 1920 and res0 == 0

    lut_blob = raw[lut_off:w_off]
    assert len(lut_blob) == 34848, f"Expected 34848B LUT blob, got {len(lut_blob)}"

    # Walk Weights section in exact SPEC.md §4.3 order
    o = w_off

    def take(n: int) -> bytes:
        nonlocal o
        chunk = raw[o : o + n]
        assert len(chunk) == n, f"Truncated PFDF at offset {o} (wanted {n})"
        o += n
        return chunk

    def take_pw() -> bytes:
        c_in, c_out, _ps, _om, res = struct.unpack_from("<HHbBH", raw, o)
        assert res == 0 and c_out % 4 == 0, f"Invalid PW header at {o}: {(c_in, c_out, res)}"
        sz = 8 + c_out * 4 + c_out * 2 + c_out * c_in
        return take(sz)

    def take_dw() -> bytes:
        c, k, _ps, _om, res = struct.unpack_from("<HHbBH", raw, o)
        assert k == 9 and res == 0, f"Invalid DW header at {o}: {(c, k, res)}"
        sz = 8 + c * 4 + c * 2 + c * 9
        return take(sz)

    # Record ID table (79 records total, fixed IDs matching gsu_diff.asm!):
    #   0..27 : 28 layer records (stem32 .. head)
    #   28    : pos_8x8_u8 (3,072 B)
    #   29    : pos_4x4_u8 (1,536 B)
    #   30    : out_norm_gamma_q12 (32 B)
    #   31..78: 48 pre-baked Ada tables (1,920 B each: idx = t_slot * 6 + coat_id)
    records: list[bytes] = [b""] * 79
    records[28] = take(8 * 8 * 48)
    records[29] = take(4 * 4 * 96)
    records[30] = take(16 * 2)

    for rec_id, is_dw in enumerate(REC_IS_DW):
        records[rec_id] = take_dw() if is_dw else take_pw()

    assert o == ada_off, f"Weights end {o} != ada_offset {ada_off}"

    n_ada = num_t_slots * num_coats
    assert n_ada == 48
    for idx in range(n_ada):
        records[31 + idx] = take(style_bytes)

    assert o == len(raw), f"Unconsumed bytes at end of PFDF: {o} != {len(raw)}"

    # Bank-align every record inside GSU linear banks $42..$47 (64 KB per bank)
    weight_banks = bytearray()
    ptr_table = bytearray()  # 79 x (bank: u16, addr: u16)
    cur_bank = 0x42
    cur_off = 0

    for rec_id, rec in enumerate(records):
        assert len(rec) <= 65536, f"Record {rec_id} ({len(rec)}B) exceeds 64 KB GSU bank!"
        if cur_off + len(rec) > 65536:
            weight_banks.extend(b"\x00" * (65536 - cur_off))
            cur_bank += 1
            cur_off = 0
        ptr_table.extend(struct.pack("<HH", cur_bank, cur_off))
        weight_banks.extend(rec)
        cur_off += len(rec)

    if cur_off > 0:
        weight_banks.extend(b"\x00" * (65536 - cur_off))

    n_weight_banks = len(weight_banks) // 65536
    total_banks_needed = 2 + n_weight_banks  # $40 (code) + $41 (LUTs) + weights
    rom_size = 512 * 1024
    while rom_size < total_banks_needed * 65536:
        rom_size *= 2
    assert rom_size <= 2 * 1024 * 1024, f"Packed ROM ({rom_size}B) exceeds 2 MB SuperFX limit!"

    # Build Bank $41 (64 KB):
    #   $0000..$881F (34,848 B): LUT blob
    #   $8940..$8A7B (316 B):    79 x (bank: u16, addr: u16) pointer table
    bank41 = bytearray(65536)
    bank41[0 : len(lut_blob)] = lut_blob
    bank41[0x8940 : 0x8940 + len(ptr_table)] = ptr_table

    print(
        f"Packed PFDF v1: {len(raw):,} B -> {n_weight_banks} weight banks "
        f"(${0x42:02X}..${0x42 + n_weight_banks - 1:02X}, {len(weight_banks) // 1024} KB), "
        f"target ROM = {rom_size // 1024} KB"
    )
    return bytes(bank41), bytes(weight_banks), rom_size


def build_rom(pfdf_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp HUD font & chrome tiles
    hud_bin = OUT_DIR / "hud_font.bin"
    subprocess.run([sys.executable, str(GEN_HUD), "--out", str(hud_bin)], check=True)

    # 2. Parse & bank-align PFDF v1
    if not pfdf_path.exists():
        raise FileNotFoundError(f"PFDF binary not found: {pfdf_path}")
    bank41, weight_banks, rom_size = parse_and_pack_pfdf(pfdf_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_persian_diff.sym"
    tmp_sfc = out_sfc.with_suffix(".sfc.tmp")
    cmd = ["asar", "--symbols=wla", f"--symbols-path={sym_path}", str(SRC_ASM), str(tmp_sfc)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 4. Audit every GSU-2 I-cache block size from symbols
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
    for start_name, (_sb, s_off) in block_pairs:
        end_name = start_name[: -len("Start")] + "End"
        if end_name in syms:
            sz = syms[end_name][1] - s_off
            print(f"  GSU-2 {start_name[:-5]:24s}: {sz:3d} / 512 B ({100.0 * sz / 512.0:5.1f}%)")
            assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz} bytes!"

    # 5. Assemble final ROM image (code + Bank $41 + bank-aligned weights)
    code_rom = tmp_sfc.read_bytes()
    tmp_sfc.unlink()
    assert len(code_rom) <= 0x10000, f"Code banks exceeded 64 KB: {len(code_rom)} bytes"

    rom = bytearray(rom_size)
    rom[0 : len(code_rom)] = code_rom
    rom[0x10000 : 0x20000] = bank41
    rom[0x20000 : 0x20000 + len(weight_banks)] = weight_banks

    # Patch ROMSize byte ($7FD7): $09=512KB, $0A=1MB, $0B=2MB
    rom_size_code = {512 * 1024: 0x09, 1024 * 1024: 0x0A, 2048 * 1024: 0x0B}[rom_size]
    rom[0x7FD7] = rom_size_code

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
    ml_pfdf = ROM_DIR.parent / "ml" / "out" / "persian_diff_snes.bin"
    synth_pfdf = ROM_DIR.parent / "ml" / "out" / "synthetic_diff.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--pfdf", default=None, help="Path to PFDF v1 binary")
    ap.add_argument("--synthetic", action="store_true", help="Use ../ml/out/synthetic_diff.bin")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_persian_diff.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.synthetic:
        pfdf_path = synth_pfdf
    elif args.pfdf:
        pfdf_path = Path(args.pfdf)
    elif ml_pfdf.exists():
        pfdf_path = ml_pfdf
    elif synth_pfdf.exists():
        pfdf_path = synth_pfdf
    else:
        raise FileNotFoundError(f"Neither {ml_pfdf} nor {synth_pfdf} found yet!")

    build_rom(pfdf_path, Path(args.out))


if __name__ == "__main__":
    main()
