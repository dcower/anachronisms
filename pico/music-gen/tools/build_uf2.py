#!/usr/bin/env python3
"""Build all 3 Raspberry Pi Pico SMUS v2 .uf2 firmware images into pico/music-gen/out/."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


TARGETS = (
    "pico_smus_pwm_mono",
    "pico_smus_pwm_stereo",
    "pico_smus_i2s",
)


def main() -> None:
    pico_dir = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Build Pi Pico SMUS v2 .uf2 images")
    parser.add_argument("--board", default="pico", help="Pico SDK board (pico, pico_w, pico2)")
    parser.add_argument(
        "--sdk",
        default=os.environ.get("PICO_SDK_PATH", str(Path.home() / "pico-sdk")),
        help="Path to raspberrypi/pico-sdk",
    )
    parser.add_argument("--build-dir", type=Path, default=None, help="Optional persistent CMake build dir")
    args = parser.parse_args()

    out_dir = pico_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["PICO_SDK_PATH"] = str(Path(args.sdk).resolve())

    def run_build(bdir: Path) -> None:
        subprocess.run(
            [
                "cmake", "-G", "Ninja",
                "-B", str(bdir),
                "-S", str(pico_dir),
                f"-DPICO_BOARD={args.board}",
            ],
            env=env,
            check=True,
        )
        subprocess.run(["ninja", "-C", str(bdir)], env=env, check=True)

        suffix = "" if args.board == "pico" else f"_{args.board}"
        for t in TARGETS:
            uf2_src = bdir / f"{t}.uf2"
            elf_src = bdir / f"{t}.elf"
            uf2_dst = out_dir / f"{t}{suffix}.uf2"
            shutil.copy2(uf2_src, uf2_dst)
            print(f"Wrote {uf2_dst} ({uf2_dst.stat().st_size:,} B)")
            if shutil.which("arm-none-eabi-size"):
                subprocess.run(["arm-none-eabi-size", str(elf_src)], check=False)

    if args.build_dir is not None:
        run_build(args.build_dir)
    else:
        with tempfile.TemporaryDirectory(prefix="pico_smus_") as tmp:
            run_build(Path(tmp))


if __name__ == "__main__":
    main()
