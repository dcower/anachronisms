#!/usr/bin/env python3
"""Reproducible SNES SuperFX (GSU-2) Turbo Fast Persian Cat GAN ROM builder.

Builds snes-persian-fast/rom/out/snes_persian_fast.sfc:
  1. Generates 4bpp HUD font, chrome & [FAST] pill tiles (out/hud_font.bin).
  2. Parses PCFT v1 binary (../ml/out/persian_fast_snes.bin or --pcft), maps the
     38 sequential weight records into a fixed-ID Bank $41 pointer table (0..43),
     bank-aligns every record into GSU linear banks $42.. so NO record straddles
     a 64 KB boundary, and packs Bank $41 (LUTs + Model Config + Pointer Table).
  3. Assembles 65C816 + SuperFX GSU-2 code with asar (verifying every I-cache block <= 512 B).
  4. Embeds Bank $41 + bank-aligned weights, sets valid SNES LoROM header size (256 KB / 512 KB)
     and valid LoROM checksum & complement.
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


def parse_and_pack_pcft(raw: bytes) -> tuple[bytes, bytes, int]:
    """Parse PCFT v1, pack Bank $41 (64 KB) + bank-aligned weights ($42..), returning
    (bank41_64k, weights_banks_bytes, rom_size_bytes)."""
    assert len(raw) >= 64 and raw[:4] == b"PCFT", "Invalid PCFT magic"
    ver, flags = struct.unpack_from("<HH", raw, 4)
    assert ver == 1, f"Unsupported PCFT version {ver}"
    z_dim, w_dim, map_layers, num_classes, n_stages, n_strips, trunc_psi_q15 = struct.unpack_from(
        "<BBBBBBH", raw, 8
    )
    ch = struct.unpack_from("<4B", raw, 16)
    mid = struct.unpack_from("<4B", raw, 20)
    blk = struct.unpack_from("<4B", raw, 24)
    lut_off, w_off, total_bytes = struct.unpack_from("<III", raw, 32)
    assert total_bytes == len(raw), f"total_bytes {total_bytes} != file len {len(raw)}"
    assert (z_dim, w_dim, map_layers, n_stages, n_strips) == (32, 64, 3, 4, 16), (
        f"Header dims mismatch: {(z_dim, w_dim, map_layers, n_stages, n_strips)}"
    )
    assert ch == (64, 32, 32, 32) and mid == (0, 0, 0, 32) and blk == (2, 2, 1, 1), (
        f"Stage dims mismatch: ch={ch} mid={mid} blk={blk}"
    )

    lut_blob = raw[lut_off:w_off]
    assert len(lut_blob) == 34848, f"Expected 34848B LUT blob, got {len(lut_blob)}"

    # Walk Weights section in exact SPEC.md §5.3 order (38 records)
    o = w_off

    def take(n: int) -> bytes:
        nonlocal o
        chunk = raw[o : o + n]
        assert len(chunk) == n
        o += n
        return chunk

    def take_pw() -> bytes:
        c_in, c_out, _ps, _om, res = struct.unpack_from("<HHbBH", raw, o)
        assert res == 0 and c_out % 4 == 0
        sz = 8 + c_out * 4 + c_out * 2 + c_out * c_in
        return take(sz)

    def take_dw() -> bytes:
        c, k, _ps, _om, res = struct.unpack_from("<HHbBH", raw, o)
        assert k == 9 and res == 0
        sz = 8 + c * 4 + c * 2 + c * 9
        return take(sz)

    # Fixed Bank $41 Record ID table (44 slots matching gsu_fastgan.asm!):
    #   0: class_emb_i8
    #   1: w_avg_i8
    #   2..4: map_fc[0..2]
    #   5: const_4x4_u8
    #   6..8: up_proj[1..3]
    #   9: unused
    #   10..39: 6 blocks x 5 slots (dw, norm_gamma, ada_proj, pw_out/pw1, [unused/pw2])
    #   40: prev_norm_gamma_q12
    #   41: to_rgb_16
    #   42: out_norm_gamma_q12
    #   43: to_rgb_ps
    records: list[bytes | None] = [None] * 44
    records[0] = take(num_classes * w_dim)
    records[1] = take(w_dim)
    for l in range(map_layers):
        records[2 + l] = take_pw()
    records[5] = take(16 * ch[0])

    bi = 0
    for s in range(n_stages):
        if s > 0:
            records[6 + (s - 1)] = take_pw()
        for _ in range(blk[s]):
            base_id = 10 + bi * 5
            records[base_id + 0] = take_dw()
            records[base_id + 1] = take(ch[s] * 2)
            records[base_id + 2] = take_pw()
            if mid[s] == 0:
                records[base_id + 3] = take_pw()
            else:
                records[base_id + 3] = take_pw()
                records[base_id + 4] = take_pw()
            bi += 1
    assert bi == 6
    records[40] = take(ch[2] * 2)
    records[41] = take_pw()
    records[42] = take(ch[3] * 2)
    records[43] = take_pw()
    assert o == len(raw), f"Unconsumed bytes at end of PCFT: {o} != {len(raw)}"

    # Bank-align every non-empty record inside GSU linear banks $42..$5F (64 KB per bank)
    weight_banks = bytearray()
    ptr_table = bytearray()  # 44 x (bank: u16, addr: u16)
    cur_bank = 0x42
    cur_off = 0

    for rec_id, rec in enumerate(records):
        if rec is None:
            ptr_table.extend(struct.pack("<HH", 0, 0))
            continue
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
    rom_size = 256 * 1024
    while rom_size < total_banks_needed * 65536:
        rom_size *= 2
    assert rom_size <= 2 * 1024 * 1024, f"Packed ROM ({rom_size}B) exceeds 2 MB SuperFX limit!"

    # Build Bank $41 (64 KB):
    #   $0000..$881F (34,848 B): LUT blob
    #   $8900..$893F (64 B): Global model config (16-bit LE words)
    #   $8940..$89EF (176 B): 44 x (bank: u16, addr: u16) pointer table
    bank41 = bytearray(65536)
    bank41[0 : len(lut_blob)] = lut_blob
    cfg_words = [
        trunc_psi_q15, z_dim, w_dim, map_layers, num_classes, n_stages, n_strips,
        *ch, *mid, *blk,
    ]
    struct.pack_into(f"<{len(cfg_words)}H", bank41, 0x8900, *cfg_words)
    bank41[0x8940 : 0x8940 + len(ptr_table)] = ptr_table

    print(
        f"Packed PCFT v1: {len(raw):,} B -> {n_weight_banks} weight banks "
        f"(${0x42:02X}..${0x42 + n_weight_banks - 1:02X}, {len(weight_banks)//1024} KB), "
        f"target ROM = {rom_size // 1024} KB"
    )
    return bytes(bank41), bytes(weight_banks), rom_size


def build_rom(pcft_path: Path, out_sfc: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Generate 4bpp HUD font & [FAST] badge
    hud_bin = OUT_DIR / "hud_font.bin"
    subprocess.run([sys.executable, str(GEN_HUD), "--out", str(hud_bin)], check=True)

    # 2. Parse & bank-align PCFT v1
    if not pcft_path.exists():
        raise FileNotFoundError(f"PCFT binary not found: {pcft_path}")
    bank41, weight_banks, rom_size = parse_and_pack_pcft(pcft_path.read_bytes())

    # 3. Assemble 65C816 + GSU-2 code with asar (64 KB code base: Bank $00 + Bank $01)
    sym_path = OUT_DIR / "snes_persian_fast.sym"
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

    # Patch ROMSize byte ($7FD7): $08=256KB, $09=512KB, $0A=1MB, $0B=2MB
    rom_size_code = {256 * 1024: 0x08, 512 * 1024: 0x09, 1024 * 1024: 0x0A, 2048 * 1024: 0x0B}[rom_size]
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
    ml_pcft = ROM_DIR.parent / "ml" / "out" / "persian_fast_snes.bin"
    synth_pcft = ROM_DIR.parent / "ml" / "out" / "synthetic_fast.bin"
    ap = argparse.ArgumentParser()
    ap.add_argument("--pcft", default=None, help="Path to PCFT v1 binary")
    ap.add_argument("--out", default=str(OUT_DIR / "snes_persian_fast.sfc"), help="Output .sfc ROM path")
    args = ap.parse_args()

    if args.pcft:
        pcft_path = Path(args.pcft)
    elif ml_pcft.exists():
        pcft_path = ml_pcft
    else:
        pcft_path = synth_pcft

    build_rom(pcft_path, Path(args.out))


if __name__ == "__main__":
    main()
