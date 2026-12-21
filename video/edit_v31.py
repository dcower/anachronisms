#!/usr/bin/env python3
"""v31 renderer wrapper — 44.75 bars (exact 95.4667 s, 5,728 frames), slower 3DGS swipes, 18fps rotation, longer cat explainers, cherry-picked VMU cat."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import edit_v23

edit_v23.TOTAL_BARS = 44.75
edit_v23.TOTAL_SEC = edit_v23.TOTAL_BARS * edit_v23.BAR      # 95.466667 s exact
edit_v23.TOTAL_FRAMES = int(round(edit_v23.TOTAL_SEC * edit_v23.FPS))  # 5,728 exact frames
edit_v23.DEFAULT_TIMELINE = ROOT / "timeline_v31.py"
edit_v23.DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v31.wav"
edit_v23.DEFAULT_OUT = ROOT / "out" / "anachronistic_v31.mp4"
edit_v23.PROTECTED_OUTPUTS = {f"anachronistic_v{v}.mp4" for v in range(4, 31)}

if __name__ == "__main__":
    edit_v23.main()
