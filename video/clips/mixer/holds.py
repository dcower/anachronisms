import sys, json
from pathlib import Path
P = (Path(__file__).resolve().parents[3] / "snes/code-gen/game-mixer")
sys.path.insert(0, str(P/"ml")); sys.path.insert(0, str(P/"rom/tools"))
import ref_mixer
from capture_showcase import smart_bot_pads, pad_schedule_to_holds, make_nav
model = ref_mixer.GMIXModel.unpack((P/"ml/out/mixer_llm.bin").read_bytes())
cases = json.loads((P/"ml/out/golden_manifest.json").read_text())["cases"]
take = sys.argv[1]
if take == "1":
    c = cases[0]; play0 = 760; n = 900
    holds = [f"{play0-8}:{play0-6}:START"] + pad_schedule_to_holds(smart_bot_pads(model, c, n), play0)
    insp = play0 + n
    holds += [f"{insp}:{insp+2}:X"]
    total = insp + 150
else:
    ci = int(take)
    c = cases[ci]
    tup = (c["game_a"], c["game_b"], c["game_c"], c["twist"])
    nav, nav_end = make_nav(model.ood_showcase.index(tup), seed=int(c.get("seed", 0)))
    play_s = nav_end + 760; n = 720
    holds = nav + [f"{play_s-8}:{play_s-6}:START"] + pad_schedule_to_holds(smart_bot_pads(model, c, n), play_s)
    total = play_s + n
print(json.dumps({"case": [c["game_a"], c["game_b"], c["game_c"], c["twist"]], "total": total, "holds": holds}))
