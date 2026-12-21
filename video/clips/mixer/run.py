from pathlib import Path
import json, subprocess, sys
t, out = sys.argv[1], sys.argv[2]
d = json.load(open(f"holds_{t}.json"))
cmd = ["uv","run","--offline","-p","3.11","--with","numpy",str(Path(__file__).resolve().parents[3] / "video/snes_capture.py"),
       str(Path(__file__).resolve().parents[3] / "snes/code-gen/game-mixer/rom/out/snes_game_mixer.sfc"), out, "--frames", str(d["total"]), "--skip", "0"]
for h in d["holds"]: cmd += ["--hold", h]
subprocess.run(cmd, check=True)
