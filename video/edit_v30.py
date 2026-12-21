#!/usr/bin/env python3
"""v30 renderer wrapper — 41.50 bars (exact 88.5333 s, 5,312 frames), Vision Pro + VFX opener & full-screen 3DGS swipes."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import edit_v23

edit_v23.TOTAL_BARS = 41.50
edit_v23.TOTAL_SEC = edit_v23.TOTAL_BARS * edit_v23.BAR      # 88.533333 s exact
edit_v23.TOTAL_FRAMES = int(round(edit_v23.TOTAL_SEC * edit_v23.FPS))  # 5,312 exact frames
edit_v23.DEFAULT_TIMELINE = ROOT / "timeline_v30.py"
edit_v23.DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v30.wav"
edit_v23.DEFAULT_OUT = ROOT / "out" / "anachronistic_v30.mp4"
edit_v23.PROTECTED_OUTPUTS = {f"anachronistic_v{v}.mp4" for v in range(4, 30)}

if __name__ == "__main__":
    edit_v23.main()
