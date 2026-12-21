#!/usr/bin/env python3
"""Build snes/games/boss-fight/out/aether_fx.sfc (256 KB SuperFX ROM) with valid SNES checksum."""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"


def patch_checksum(rom: bytearray) -> tuple[int, int]:
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    csum = sum(rom) & 0xFFFF
    comp = csum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, comp, csum)
    return csum, comp


def main() -> None:
    mode3 = "--mode3" in sys.argv
    if mode3:
        subprocess.run([sys.executable, str(ROOT / "gen_boss_assets_mode3.py")], check=True)
        src_asm = ROOT / "src_mode3" / "main.asm"
        sfc_out = OUT / "aether_fx_mode3.sfc"
        sym_out = OUT / "aether_fx_mode3.sym"
    else:
        subprocess.run([sys.executable, str(ROOT / "gen_boss_assets.py")], check=True)
        src_asm = ROOT / "src" / "main.asm"
        sfc_out = OUT / "aether_fx.sfc"
        sym_out = OUT / "aether_fx.sym"

    sfc_tmp = sfc_out.with_suffix(".sfc.tmp")
    cmd = [
        "asar",
        "--symbols=wla",
        f"--symbols-path={sym_out}",
        str(src_asm),
        str(sfc_tmp),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    rom = bytearray(sfc_tmp.read_bytes())
    sfc_tmp.unlink()
    assert len(rom) == 262144, f"Expected 256 KB ROM, got {len(rom)}"
    stamp_bin = (ROOT.parents[2] / "snes/gaussian-splats" / "rom" / "out" / "stamp_luts.bin").read_bytes()
    rom[0x17000 : 0x17000 + len(stamp_bin)] = stamp_bin
    csum, comp = patch_checksum(rom)
    sfc_out.write_bytes(rom)
    print(f"Built {sfc_out} ({len(rom)} B) | Checksum: 0x{csum:04X} | Comp: 0x{comp:04X}")


if __name__ == "__main__":
    main()
