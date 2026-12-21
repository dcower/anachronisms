#!/usr/bin/env python3
"""v29 renderer wrapper — 38.50 bars (exact 82.1333 s, 4,928 frames), generous dwell time on all 7 explainers."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import edit_v23

edit_v23.TOTAL_BARS = 38.50
edit_v23.TOTAL_SEC = edit_v23.TOTAL_BARS * edit_v23.BAR      # 82.133333 s exact
edit_v23.TOTAL_FRAMES = int(round(edit_v23.TOTAL_SEC * edit_v23.FPS))  # 4,928 exact frames
edit_v23.DEFAULT_TIMELINE = ROOT / "timeline_v29.py"
edit_v23.DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v29.wav"
edit_v23.DEFAULT_OUT = ROOT / "out" / "anachronistic_v29.mp4"
edit_v23.PROTECTED_OUTPUTS = {f"anachronistic_v{v}.mp4" for v in range(4, 29)}

if __name__ == "__main__":
    edit_v23.main()
