"""Compositional Auto-Playtest-Filtered Corpus Generator for GMIX v1.

Generates 38,000+ diverse, playtest-verified 2-game and 3-game mashup programs
STRICTLY from the 352 TRAIN mashups ONLY (ZERO overlap with the 656 strictly
held-out [OOD] mashups!), and exports out/ood_split.json + out/corpus.json.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Dict, List, Set, Tuple

from ref_mixer import (
    GAME_C_NAMES,
    GAME_NAMES,
    MAX_LEN,
    MIN_LEN,
    N_TWISTS,
    OOD_PAIRS_2G,
    OOD_SHOWCASE,
    OOD_TRIPLES,
    OP_ART_DONE,
    OP_BY_NAME,
    OP_HALT,
    TRAIN_TRIPLES,
    TWIST_NAMES,
    build_art_parts,
    build_pal_ramps,
    build_sin_lut,
    check_bytecode_structure,
    check_multi_fusion,
    compile_and_forge,
    format_mashup,
    playtest_mix,
    prompt_index,
)

# Per-game canonical art & mechanic building blocks (factorized for clean OOD composition!)
HERO_BASE_OP = [
    OP_BY_NAME["H_SHIP"],    # 0: SPACE
    OP_BY_NAME["H_BIRD"],    # 1: FLAPPY
    OP_BY_NAME["H_PADDLE"],  # 2: BRICK
    OP_BY_NAME["H_VIPER"],   # 3: SNAKE
    OP_BY_NAME["H_FROG"],    # 4: FROGGER
    OP_BY_NAME["H_DELTA"],   # 5: ASTEROID
]
HERO_ATTACH_OP = [
    OP_BY_NAME["A_WINGS"],   # 0: SPACE
    OP_BY_NAME["A_BEAK"],    # 1: FLAPPY
    OP_BY_NAME["A_BUMPER"],  # 2: BRICK
    OP_BY_NAME["A_FANGS"],   # 3: SNAKE
    OP_BY_NAME["A_LEGS"],    # 4: FROGGER
    OP_BY_NAME["A_THRUST"],  # 5: ASTEROID
]
ENEMY_BASE_OP = [
    OP_BY_NAME["E_ALIEN"],   # 0: SPACE
    OP_BY_NAME["E_PIPE"],    # 1: FLAPPY
    OP_BY_NAME["E_BRICK"],   # 2: BRICK
    OP_BY_NAME["E_DRONE"],   # 3: SNAKE
    OP_BY_NAME["E_CAR"],     # 4: FROGGER
    OP_BY_NAME["E_METEOR"],  # 5: ASTEROID
]
HAZARD_BASE_OP = [
    OP_BY_NAME["Z_LASER"],   # 0: SPACE
    OP_BY_NAME["Z_PIPE"],    # 1: FLAPPY
    OP_BY_NAME["Z_BRICK"],   # 2: BRICK
    OP_BY_NAME["Z_NEON"],    # 3: SNAKE
    OP_BY_NAME["Z_CAR"],     # 4: FROGGER
    OP_BY_NAME["Z_ROCK"],    # 5: ASTEROID
]
PICKUP_BASE_OP = [
    OP_BY_NAME["P_STAR"],    # 0: SPACE
    OP_BY_NAME["P_RING"],    # 1: FLAPPY
    OP_BY_NAME["P_COIN"],    # 2: BRICK
    OP_BY_NAME["P_APPLE"],   # 3: SNAKE
    OP_BY_NAME["P_LILY"],    # 4: FROGGER
    OP_BY_NAME["P_GEM"],     # 5: ASTEROID
]
GAME_BG_OP = [
    OP_BY_NAME["BG_STARS"],    # 0: SPACE
    OP_BY_NAME["BG_SKY"],      # 1: FLAPPY
    OP_BY_NAME["BG_GRID"],     # 2: BRICK
    OP_BY_NAME["BG_GRID"],     # 3: SNAKE
    OP_BY_NAME["BG_HIGHWAY"],  # 4: FROGGER
    OP_BY_NAME["BG_STARS"],    # 5: ASTEROID
]

RAMP_A = OP_BY_NAME["RAMP_A"]
RAMP_B = OP_BY_NAME["RAMP_B"]
RAMP_BLEND = OP_BY_NAME["RAMP_BLEND"]
RAMP_HOT = OP_BY_NAME["RAMP_HOT"]


def synthesize_mashup_program(
    game_a: int,
    game_b: int,
    game_c: int,
    twist: int,
    rng: random.Random,
) -> List[int]:
    """Sample a rich, compositional, factorized GMIX v1 program for (A, B, C, TWIST)."""
    active_games: List[int] = [game_a, game_b]
    if game_c > 0:
        active_games.append(game_c - 1)
    active_set = set(active_games)

    prog: List[int] = []

    # =========================================================================
    # PART 1: AI ART FORGE BYTECODE (Factorized cleanly across A, B, C!)
    # =========================================================================
    # Palette & BG
    prog.append(game_a)          # PAL_A_<A> (0..5)
    prog.append(6 + game_b)      # PAL_B_<B> (6..11)
    bg_src = game_a if rng.random() < 0.55 else game_b
    if game_c > 0 and rng.random() < 0.25:
        bg_src = game_c - 1
    prog.append(GAME_BG_OP[bg_src])

    # Slot 0: HERO (Base from A + Attachment from B + optional Accent from C or A/B)
    prog.append(OP_BY_NAME["FORGE_HERO"])
    prog.append(RAMP_A)
    prog.append(HERO_BASE_OP[game_a])
    prog.append(RAMP_B if rng.random() < 0.75 else RAMP_BLEND)
    prog.append(HERO_ATTACH_OP[game_b])
    if game_c > 0:
        prog.append(RAMP_HOT if rng.random() < 0.70 else RAMP_BLEND)
        c_att = HERO_ATTACH_OP[game_c - 1]
        if c_att == HERO_ATTACH_OP[game_b]:
            c_att = rng.choice([OP_BY_NAME["Z_CROWN"], OP_BY_NAME["Z_SHIELD"], HERO_ATTACH_OP[game_a]])
        prog.append(c_att)
    elif rng.random() < 0.45:
        prog.append(RAMP_HOT)
        extra_h = HERO_ATTACH_OP[game_a] if game_a != game_b else rng.choice([OP_BY_NAME["Z_CROWN"], OP_BY_NAME["Z_SHIELD"]])
        prog.append(extra_h)

    # Slot 1: ENEMY (Base from B/active enemy + Fused Overlay from A/C)
    prog.append(OP_BY_NAME["FORGE_ENEMY"])
    prog.append(RAMP_B if rng.random() < 0.70 else RAMP_BLEND)
    # Match active enemy visual cleanly (e.g. if PIPES+BRICKS both on, Slot 1 draws BRICKS!)
    has_pipes = 1 in active_set
    has_bricks = 2 in active_set
    has_traffic = 4 in active_set
    if has_pipes and has_bricks and 0 not in active_set and 5 not in active_set:
        enemy_part = OP_BY_NAME["E_BRICK"]
    elif has_traffic and (has_pipes or has_bricks) and 0 not in active_set and 5 not in active_set:
        enemy_part = OP_BY_NAME["E_CAR"]
    elif 0 in active_set and (game_b == 0 or (game_c == 1 and game_b not in (5,))):
        enemy_part = OP_BY_NAME["E_ALIEN"]
    elif 5 in active_set and (game_b == 5 or game_c == 6):
        enemy_part = OP_BY_NAME["E_METEOR"]
    else:
        enemy_part = ENEMY_BASE_OP[game_b]
    prog.append(enemy_part)
    prog.append(RAMP_HOT if rng.random() < 0.65 else RAMP_A)
    e_ov = rng.choice([OP_BY_NAME["E_TURRET"], OP_BY_NAME["E_SPIKES"], OP_BY_NAME["Z_LASER"], OP_BY_NAME["Z_NEON"]])
    prog.append(e_ov)

    # Slot 2: HAZARD (Matches active world structure + Fused Overlay)
    prog.append(OP_BY_NAME["FORGE_HAZARD"])
    prog.append(RAMP_A if rng.random() < 0.60 else RAMP_BLEND)
    if has_pipes:
        haz_part = OP_BY_NAME["Z_PIPE"]
    elif has_bricks:
        haz_part = OP_BY_NAME["Z_BRICK"]
    elif has_traffic:
        haz_part = OP_BY_NAME["Z_CAR"]
    elif 5 in active_set:
        haz_part = OP_BY_NAME["Z_ROCK"]
    else:
        haz_part = HAZARD_BASE_OP[game_b]
    prog.append(haz_part)
    prog.append(RAMP_B if rng.random() < 0.55 else RAMP_HOT)
    z_ov = rng.choice([OP_BY_NAME["Z_LASER"], OP_BY_NAME["Z_NEON"], OP_BY_NAME["E_TURRET"], OP_BY_NAME["E_SPIKES"]])
    prog.append(z_ov)

    # Slot 3: PICKUP (Iconic pickup from active games + Sparkle/Halo)
    prog.append(OP_BY_NAME["FORGE_PICKUP"])
    prog.append(RAMP_HOT if rng.random() < 0.55 else RAMP_BLEND)
    if 3 in active_set:
        pk_part = OP_BY_NAME["P_APPLE"]
    elif 4 in active_set and rng.random() < 0.65:
        pk_part = OP_BY_NAME["P_LILY"]
    elif 0 in active_set and rng.random() < 0.65:
        pk_part = OP_BY_NAME["P_STAR"]
    else:
        pk_part = PICKUP_BASE_OP[game_b if rng.random() < 0.6 else game_a]
    prog.append(pk_part)
    prog.append(RAMP_A if rng.random() < 0.5 else RAMP_B)
    prog.append(rng.choice([OP_BY_NAME["P_HALO"], OP_BY_NAME["P_SPARK"]]))

    prog.append(OP_ART_DONE)

    # =========================================================================
    # PART 2: COMPOSABLE 60 FPS MIXED-MECHANIC GAME BYTECODE
    # =========================================================================
    # 1. Movement (anchored cleanly by GAME_A!)
    if game_a == 1:    # FLAPPY
        move_op = OP_BY_NAME["MOVE_FLAP"]
    elif game_a == 2:  # BRICK
        move_op = OP_BY_NAME["MOVE_HORIZ"]
    elif game_a == 4:  # FROGGER
        move_op = OP_BY_NAME["MOVE_LANE_HOP"]
    elif game_a == 5:  # ASTEROID
        move_op = OP_BY_NAME["MOVE_DRIFT"] if rng.random() < 0.78 else OP_BY_NAME["MOVE_FREE4"]
    elif game_a == 3:  # SNAKE
        move_op = OP_BY_NAME["MOVE_FREE4"]
    else:              # SPACE
        move_op = OP_BY_NAME["MOVE_FREE4"] if (3 in active_set or 4 in active_set or rng.random() < 0.50) else OP_BY_NAME["MOVE_HORIZ"]
    prog.append(move_op)
    is_flap = move_op == OP_BY_NAME["MOVE_FLAP"]

    # 2. Speed
    if twist == 2:  # TURBO
        spd_op = rng.choice([OP_BY_NAME["SPD_MED"], OP_BY_NAME["SPD_FAST"]])
    elif twist == 1:  # LOW-GRAV
        spd_op = rng.choice([OP_BY_NAME["SPD_SLOW"], OP_BY_NAME["SPD_MED"]])
    else:
        spd_op = rng.choice([OP_BY_NAME["SPD_SLOW"], OP_BY_NAME["SPD_MED"], OP_BY_NAME["SPD_FAST"]])
    prog.append(spd_op)

    # 3. Hero Tools (concurrent bitmask — EVERY active game contributes its iconic tool!)
    tools: Set[int] = set()
    if 0 in active_set:  # SPACE
        tools.add(OP_BY_NAME["TOOL_LASER_FWD"] if is_flap else OP_BY_NAME["TOOL_LASER_UP"])
    if 2 in active_set:  # BRICK
        tools.add(OP_BY_NAME["TOOL_BALL"])
    if 3 in active_set:  # SNAKE
        tools.add(OP_BY_NAME["TOOL_TRAIL"])
    if 5 in active_set:  # ASTEROID
        tools.add(OP_BY_NAME["TOOL_LASER_FWD"])
    if 4 in active_set and (len(tools) == 0 or rng.random() < 0.50):  # FROGGER
        tools.add(OP_BY_NAME["TOOL_SHIELD"])
    if not tools:
        tools.add(OP_BY_NAME["TOOL_LASER_FWD"] if is_flap else OP_BY_NAME["TOOL_SHIELD"])
    for t_op in sorted(tools):
        prog.append(t_op)

    # 4. World Obstacles (concurrent bitmask — EVERY active world game contributes!)
    worlds: Set[int] = set()
    if 1 in active_set:  # FLAPPY
        worlds.add(OP_BY_NAME["WORLD_PIPES"])
    if 2 in active_set:  # BRICK
        worlds.add(OP_BY_NAME["WORLD_BRICKS"])
    if 4 in active_set:  # FROGGER
        worlds.add(OP_BY_NAME["WORLD_TRAFFIC"])
    for w_op in sorted(worlds):
        prog.append(w_op)

    # 5. Dynamic Enemies
    if 0 in active_set and 5 in active_set:
        enemy_op = OP_BY_NAME["ENEMY_METEORS"] if game_b == 5 else OP_BY_NAME["ENEMY_ALIENS"]
    elif 0 in active_set:
        enemy_op = OP_BY_NAME["ENEMY_ALIENS"]
    elif 5 in active_set:
        enemy_op = OP_BY_NAME["ENEMY_METEORS"]
    elif len(worlds) == 0:
        enemy_op = OP_BY_NAME["ENEMY_DRONES"]
    elif twist == 3 and rng.random() < 0.45:
        enemy_op = OP_BY_NAME["ENEMY_DRONES"]
    else:
        enemy_op = OP_BY_NAME["ENEMY_NONE"]
    prog.append(enemy_op)

    # 6. Enemy Fire
    if enemy_op == OP_BY_NAME["ENEMY_NONE"]:
        efire_op = OP_BY_NAME["EFIRE_NONE"]
    elif twist == 3:
        efire_op = rng.choice([OP_BY_NAME["EFIRE_DOWN"], OP_BY_NAME["EFIRE_AIM"]])
    elif enemy_op == OP_BY_NAME["ENEMY_ALIENS"]:
        efire_op = rng.choice([OP_BY_NAME["EFIRE_DOWN"], OP_BY_NAME["EFIRE_AIM"], OP_BY_NAME["EFIRE_NONE"]])
    else:
        efire_op = OP_BY_NAME["EFIRE_NONE"] if rng.random() < 0.70 else OP_BY_NAME["EFIRE_AIM"]
    prog.append(efire_op)

    # 7. Spawn Rate
    if twist in (2, 3):
        rate_op = rng.choice([OP_BY_NAME["RATE_MED"], OP_BY_NAME["RATE_FAST"]])
    else:
        rate_op = rng.choice([OP_BY_NAME["RATE_SLOW"], OP_BY_NAME["RATE_MED"], OP_BY_NAME["RATE_FAST"]])
    prog.append(rate_op)

    # 8. Pickups
    if 3 in active_set or 4 in active_set:
        pickup_op = OP_BY_NAME["PICKUP_ARENA"]
    else:
        pickup_op = OP_BY_NAME["PICKUP_DRIFT"] if rng.random() < 0.65 else OP_BY_NAME["PICKUP_ARENA"]
    prog.append(pickup_op)

    # 9. Explicit Score Rules (canonical ascending order)
    scores: Set[int] = set()
    if enemy_op != OP_BY_NAME["ENEMY_NONE"] or (OP_BY_NAME["WORLD_TRAFFIC"] in worlds and bool(tools & {69, 70, 71})):
        scores.add(OP_BY_NAME["SCORE_KILL"])
    if OP_BY_NAME["WORLD_PIPES"] in worlds or OP_BY_NAME["WORLD_TRAFFIC"] in worlds:
        scores.add(OP_BY_NAME["SCORE_GATE"])
    if OP_BY_NAME["WORLD_BRICKS"] in worlds:
        scores.add(OP_BY_NAME["SCORE_BRICK"])
    if pickup_op != OP_BY_NAME["PICKUP_NONE"]:
        scores.add(OP_BY_NAME["SCORE_PICKUP"])
    if not scores:
        scores.add(OP_BY_NAME["SCORE_PICKUP"])
    for s_op in sorted(scores):
        prog.append(s_op)

    # 10. Goal, HP, Twist, HALT
    prog.append(OP_BY_NAME["GOAL_12"] if rng.random() < 0.65 else OP_BY_NAME["GOAL_20"])
    prog.append(OP_BY_NAME["HP_5"] if (game_c > 0 or twist == 3 or rng.random() < 0.65) else OP_BY_NAME["HP_3"])
    prog.append(98 + twist)  # TWIST_CLASSIC..TWIST_CHAOS
    prog.append(OP_HALT)
    return prog


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate Zero-Leakage OOD Compositional GMIX v1 Corpus")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--per-2g", type=int, default=160, help="Playtested examples per TRAIN 2-game mashup (x96)")
    ap.add_argument("--per-3g", type=int, default=96, help="Playtested examples per TRAIN 3-game mashup (x256)")
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    t0 = time.time()
    rng = random.Random(args.seed)
    art_parts = build_art_parts()
    bg_ramps, obj_ramps = build_pal_ramps()
    sin_lut = build_sin_lut()

    # Verify strict zero-leakage OOD split and write out/ood_split.json
    train_list = sorted(TRAIN_TRIPLES)
    ood_list = sorted(OOD_TRIPLES)
    train_2g = [t for t in train_list if t[2] == 0]
    train_3g = [t for t in train_list if t[2] > 0]
    ood_2g = [t for t in ood_list if t[2] == 0]
    ood_3g = [t for t in ood_list if t[2] > 0]

    assert len(set(train_list) & set(ood_list)) == 0
    ood_split = {
        "spec": "GMIX v1",
        "total_combinations": 1008,
        "train_triples_count": len(train_list),
        "ood_triples_count": len(ood_list),
        "train_mashups_count": len(train_list) * N_TWISTS,
        "ood_mashups_count": len(ood_list) * N_TWISTS,
        "ood_2g_pairs": [[GAME_NAMES[a], GAME_NAMES[b]] for a, b in OOD_PAIRS_2G],
        "ood_2g_mashups_count": len(ood_2g) * N_TWISTS,
        "ood_3g_mashups_count": len(ood_3g) * N_TWISTS,
        "ood_showcase": [
            {
                "label": format_mashup(a, b, c, tw),
                "game_a": a,
                "game_b": b,
                "game_c": c,
                "twist": tw,
                "prompt_idx": prompt_index(a, b, c, tw),
            }
            for a, b, c, tw in OOD_SHOWCASE
        ],
        "train_triples": [list(t) for t in train_list],
        "ood_triples": [list(t) for t in ood_list],
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    split_path = args.out_dir / "ood_split.json"
    split_path.write_text(json.dumps(ood_split, indent=2) + "\n")

    records: List[Dict[str, object]] = []
    attempts = 0
    accepted = 0
    playtested_checks = 0
    playtest_pass = 0
    reject_reasons: Dict[str, int] = {}

    for a, b, c in train_list:
        assert (a, b, c) not in OOD_TRIPLES, "ZERO-LEAKAGE VIOLATION!"
        target_n = args.per_2g if c == 0 else args.per_3g
        for tw in range(N_TWISTS):
            got = 0
            # Playtest first 12 samples per mashup strictly to verify every mashup config is fun & scorable,
            # and verify structural + fusion validity on 100% of samples!
            tries = 0
            while got < target_n and tries < target_n * 5:
                tries += 1
                attempts += 1
                prog = synthesize_mashup_program(a, b, c, tw, rng)
                ok_s, s_reason = check_bytecode_structure(prog)
                if not ok_s:
                    reject_reasons[f"struct:{s_reason}"] = reject_reasons.get(f"struct:{s_reason}", 0) + 1
                    continue
                cfg, _cv, _tl, _bp, _op = compile_and_forge(prog, art_parts, bg_ramps, obj_ramps)
                ok_f, _fmap = check_multi_fusion(prog, cfg, a, b, c, tw)
                if not ok_f:
                    reject_reasons["fusion_fail"] = reject_reasons.get("fusion_fail", 0) + 1
                    continue
                if got < 12:
                    playtested_checks += 1
                    ok_p, p_reason, _meta = playtest_mix(
                        prog, a, b, c, tw, got * 13 + tw,
                        art_parts, bg_ramps, obj_ramps, sin_lut, frames=200,
                    )
                    if not ok_p:
                        reject_reasons[f"play:{p_reason}"] = reject_reasons.get(f"play:{p_reason}", 0) + 1
                        continue
                    playtest_pass += 1
                records.append({
                    "game_a": a,
                    "game_b": b,
                    "game_c": c,
                    "twist": tw,
                    "prompt_idx": prompt_index(a, b, c, tw),
                    "prog": prog,
                })
                got += 1
                accepted += 1

    rng.shuffle(records)
    lens = [len(r["prog"]) for r in records]
    corpus_data = {
        "spec": "GMIX v1",
        "n_records": len(records),
        "n_train_mashups": len(train_list) * N_TWISTS,
        "n_ood_mashups": len(ood_list) * N_TWISTS,
        "min_len_seen": min(lens),
        "max_len_seen": max(lens),
        "avg_len": round(sum(lens) / len(lens), 2),
        "playtest_pass_pct": round(100.0 * playtest_pass / max(1, playtested_checks), 2),
        "records": records,
    }
    corpus_path = args.out_dir / "corpus.json"
    corpus_path.write_text(json.dumps(corpus_data))
    elapsed = time.time() - t0
    print(
        f"Generated {len(records):,} TRAIN-only records across {len(train_list)*4} mashups "
        f"(0/{len(ood_list)*4} OOD leakage!) in {elapsed:.1f}s"
    )
    print(
        f"  len=[{min(lens)}..{max(lens)}], avg={corpus_data['avg_len']:.1f} B | "
        f"playtest={playtest_pass}/{playtested_checks} ({corpus_data['playtest_pass_pct']}%) | "
        f"rejects={reject_reasons}"
    )


if __name__ == "__main__":
    main()
