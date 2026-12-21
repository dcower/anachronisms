#!/usr/bin/env python3
"""v27 renderer wrapper — 32.50 bars (exact 69.3333 s, 4,160 frames), zero interstitial slides."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import edit_v23

edit_v23.TOTAL_BARS = 32.50
edit_v23.TOTAL_SEC = edit_v23.TOTAL_BARS * edit_v23.BAR      # 69.333333 s exact
edit_v23.TOTAL_FRAMES = int(round(edit_v23.TOTAL_SEC * edit_v23.FPS))  # 4,160 exact frames
edit_v23.DEFAULT_TIMELINE = ROOT / "timeline_v27.py"
edit_v23.DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v27.wav"
edit_v23.DEFAULT_OUT = ROOT / "out" / "anachronistic_v27.mp4"
edit_v23.PROTECTED_OUTPUTS = {f"anachronistic_v{v}.mp4" for v in range(4, 27)}

if __name__ == "__main__":
    edit_v23.main()
