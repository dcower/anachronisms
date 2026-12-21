#!/usr/bin/env python3
"""v26 renderer wrapper — delegates to edit_v23.py with timeline_v26.py, soundtrack_v24.wav, anachronistic_v26.mp4."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import edit_v23

edit_v23.DEFAULT_TIMELINE = ROOT / "timeline_v26.py"
edit_v23.DEFAULT_AUDIO = ROOT / "out" / "soundtrack_v24.wav"
edit_v23.DEFAULT_OUT = ROOT / "out" / "anachronistic_v26.mp4"
edit_v23.PROTECTED_OUTPUTS = {f"anachronistic_v{v}.mp4" for v in range(4, 26)}

if __name__ == "__main__":
    edit_v23.main()
