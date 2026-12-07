"""Assemble `vmu_bytecode.asm` with `waterbear`, attach `VBC1` weights at $2000,
pad to 512B VMS block boundary, and patch real VMS header data size + CRC-16.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from vmu_emu import calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent
WEIGHTS_OFFSET = 0x2000
MAX_ROM_BYTES = 65536


def build_vms(weights_path: Path, out_vms: Path) -> Path:
    build_dir = ROM_DIR / "build"
    build_dir.mkdir(exist_ok=True)
    kernel_bin = build_dir / "kernel.bin"

    # 1. Regenerate icon, 4x6 font & boot splash includes
    subprocess.run(["uv", "run", str(ROM_DIR / "gen_assets.py")], check=True)

    # 2. Assemble real Sanyo LC8670 machine code via waterbear
    if kernel_bin.exists():
        kernel_bin.unlink()
    res = subprocess.run(
        ["waterbear", "assemble", str(ROM_DIR / "vmu_bytecode.asm"), "-o", str(kernel_bin)],
        cwd=str(ROM_DIR),
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not kernel_bin.exists() or "[ERROR]" in res.stdout:
        raise RuntimeError(f"waterbear assembly failed:\n{res.stdout}\n{res.stderr}")
    kernel = kernel_bin.read_bytes()
    assert len(kernel) <= WEIGHTS_OFFSET, (
        f"Kernel ({len(kernel)}B) exceeds ${WEIGHTS_OFFSET:04X} ({WEIGHTS_OFFSET}B)!"
    )

    # 3. Validate & embed VBC1 weights at exact $2000 offset
    weights = weights_path.read_bytes()
    assert weights[:4] == b"VBC1", f"Bad weights magic: {weights[:4]!r}"
    total_raw = WEIGHTS_OFFSET + len(weights)
    assert total_raw <= MAX_ROM_BYTES, (
        f"Combined ROM ({total_raw}B) exceeds 64 KB single-bank LDC limit ({MAX_ROM_BYTES}B)!"
    )

    # Pad total image to 512-byte VMS block multiple (capped at 65536B = 128 blocks)
    padded_len = ((total_raw + 511) // 512) * 512
    assert padded_len <= MAX_ROM_BYTES
    rom = bytearray(padded_len)
    rom[: len(kernel)] = kernel
    rom[WEIGHTS_OFFSET : WEIGHTS_OFFSET + len(weights)] = weights

    # 4. Patch VMS Game Header at $0200: payload size ($0248..$024B) & CRC-16 ($0246..$0247)
    data_size = padded_len - 0x480
    rom[0x248:0x24C] = data_size.to_bytes(4, "little")
    rom[0x246:0x248] = b"\x00\x00"
    crc = calc_vms_crc16(bytes(rom), zero_offset=0x246)
    rom[0x246:0x248] = crc.to_bytes(2, "little")

    out_vms.parent.mkdir(parents=True, exist_ok=True)
    out_vms.write_bytes(rom)

    info = validate_vms_header(bytes(rom))
    print(
        f"[OK] Built {out_vms}: {info['size_bytes']}B ({info['blocks_512b']} VMU blocks), "
        f"kernel={len(kernel)}B, weights={len(weights)}B, "
        f"CRC-16={info['crc16_stored']} (valid={info['crc16_valid']})"
    )
    return out_vms


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, required=True, help="Path to VBC1 .bin")
    ap.add_argument("--out", type=Path, default=ROM_DIR / "out" / "vmu_bytecode.vms")
    args = ap.parse_args()
    build_vms(args.weights, args.out)


if __name__ == "__main__":
    main()
