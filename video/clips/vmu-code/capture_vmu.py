#!/usr/bin/env python3
"""Capture raw 48x32 VMU LCD video.mkv from vmu_bytecode.vms using the project's cycle-accurate C emulator."""
import subprocess
import sys
from pathlib import Path
import numpy as np

REPO = Path(__file__).resolve().parents[3]
ROM_DIR = REPO / "vmu/code-gen" / "rom"
sys.path.insert(0, str(ROM_DIR))
from vmu_emu import BTN_A, VMUEmulator

BG_LCD = np.array([158, 179, 147], np.uint8)
FG_LCD = np.array([24, 38, 28], np.uint8)

def lcd_rgb(emu) -> np.ndarray:
    px = np.array(emu.get_lcd_pixels(), np.uint8)  # 32x48
    return np.where(px[..., None] > 0, FG_LCD, BG_LCD).astype(np.uint8)

def main():
    out_dir = REPO / "video" / "clips" / "vmu-code" / "take1"
    out_dir.mkdir(parents=True, exist_ok=True)
    rom = (ROM_DIR / "out" / "vmu_bytecode.vms").read_bytes()
    emu = VMUEmulator(rom)
    # Boot past splash
    emu.run(2_000_000)

    fps = 30
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "48x32", "-r", str(fps), "-i", "-", "-c:v", "ffv1", "-pix_fmt", "bgr0",
         str(out_dir / "video.mkv")],
        stdin=subprocess.PIPE,
    )
    n_frames = 0
    # Capture 4 different generated shaders, pressing A to switch each time
    for prog_idx in range(4):
        emu.set_buttons(BTN_A)
        emu.run(500_000)
        emu.set_buttons(0)
        # Step animation frames (run chunks of cycles between LCD snapshots)
        for _ in range(90):
            emu.run(180_000)
            ff.stdin.write(lcd_rgb(emu).tobytes())
            n_frames += 1
    ff.stdin.close()
    ff.wait()
    print(f"vmu-code: wrote {n_frames} frames ({n_frames/fps:.1f}s) to {out_dir / 'video.mkv'}")

if __name__ == "__main__":
    main()
