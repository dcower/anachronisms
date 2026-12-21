"""Take 1: unmodified ROM. Live on-cart LLM coding SHMUP -> bot-played 60 FPS SHMUP -> X rules inspector."""
import json, subprocess, sys
from pathlib import Path

P = (Path(__file__).resolve().parents[3] / "snes/code-gen/arcade")
sys.dont_write_bytecode = True
sys.path.insert(0, str(P / "ml")); sys.path.insert(0, str(P / "rom"))
import ref_arcade, verify_rom

play_start = int(sys.argv[1])
out = Path(sys.argv[2])
g = json.loads((P / "ml/out/golden_manifest.json").read_text())["genres"][0]
cfg = ref_arcade.compile_game(g["prog_bytes"])
sim = ref_arcade.ArcadeSim(cfg, 0, g["seed"])
N = 600  # 10 s of play
pads = []; cur = 0
for f in range(N):
    if f % 4 == 0:
        cur = ref_arcade.smart_bot_pad(sim)
    sim.step_frame(cur); pads.append(cur)
holds = verify_rom.pad_schedule_to_holds(pads, play_start)
x = play_start + N
holds.append(f"{x}:{x+2}:X")
total = x + 150
cmd = ["uv", "run", "--offline", "-p", "3.11", "--with", "numpy", str(Path(__file__).resolve().parents[3] / "video/snes_capture.py"),
       str(P / "rom/out/snes_ai_arcade.sfc"), str(out), "--frames", str(total), "--skip", "0"]
for h in holds:
    cmd += ["--hold", h]
print(len(holds), "holds; total", total)
subprocess.run(cmd, check=True)
