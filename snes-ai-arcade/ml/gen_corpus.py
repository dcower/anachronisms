"""Auto-Playtest-Filtered Procedural Micro-Game Corpus Generator (ARCD v1).

Generates 18,000+ diverse, genuinely playable 60 FPS micro-games across all 6 genres
(SHMUP, DODGER, CATCHER, ARENA, BREAKER, RUNNER), filtering every single candidate
through the headless 180-frame smart-bot vs idle-player playtester in ref_arcade.py!
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from ref_arcade import (
    GENRE_NAMES,
    N_GENRES,
    OP_ID,
    playtest_game,
)

ALL_BGS = ["BG_STARS", "BG_GRID", "BG_SUNSET", "BG_MATRIX", "BG_CAVE", "BG_OCEAN"]
ALL_PALS = ["PAL_NEON", "PAL_FIRE", "PAL_MINT", "PAL_GOLD", "PAL_CYBER", "PAL_ROYAL"]


def encode(ops: Sequence[str]) -> List[int]:
    return [OP_ID[o] for o in ops]


def sample_shmup(rng: random.Random) -> List[str]:
    mode = rng.choices(["vert", "side", "galaga", "grav"], weights=[45, 22, 21, 12])[0]
    bg = rng.choice(["BG_STARS", "BG_GRID", "BG_SUNSET", "BG_MATRIX", "BG_CAVE", "BG_OCEAN"])
    pal = rng.choice(ALL_PALS)
    bounds = rng.choice(["BOUNDS_CLAMP", "BOUNDS_WRAP"])
    spd = rng.choice(["SPD_MED", "SPD_FAST", "SPD_SLOW"])
    player = rng.choice(["PLAYER_SHIP", "PLAYER_BOT"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "vert":
        grav = "GRAV_NONE"
        ctrl = rng.choice(["CTRL_FREE4", "CTRL_HORIZ"])
        act = rng.choice(["ACT_SHOOT_UP", "ACT_SHOOT_AIM"])
        ea_spr = rng.choice(["SPR_ALIEN", "SPR_DRONE", "SPR_ORB", "SPR_METEOR"])
        ea_spn = rng.choice(["SPAWN_TOP", "SPAWN_RAIN"])
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_SINE", "AI_SWOOP", "AI_FALL"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN", "FIRE_AIM", "FIRE_SPREAD"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        if rng.random() < 0.25:
            ea_rules.append("ON_MISS_HURT")

        if rng.random() < 0.72:
            eb_spr = rng.choice(["SPR_DRONE", "SPR_METEOR", "SPR_ALIEN", "SPR_ORB"])
            eb_spn = rng.choice(["SPAWN_TOP", "SPAWN_EDGE"])
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = rng.choice(["AI_SWOOP", "AI_FALL", "AI_SINE", "AI_BOUNCE"])
            eb_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN", "FIRE_AIM"])
            eb_rules = [rng.choice(["ON_SHOT_KILL", "ON_SHOT_BOUNCE"]), "ON_TOUCH_HURT"]
        else:
            eb_spr = "SPR_GEM"
            eb_spn = "SPAWN_TOP"
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = rng.choice(["AI_FALL", "AI_SINE"])
            eb_fire = "FIRE_NONE"
            eb_rules = ["ON_TOUCH_SCORE"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    elif mode == "side":
        grav = "GRAV_NONE"
        ctrl = "CTRL_FREE4"
        act = rng.choice(["ACT_SHOOT_RIGHT", "ACT_SHOOT_AIM"])
        ea_spr = rng.choice(["SPR_DRONE", "SPR_ALIEN", "SPR_METEOR"])
        ea_spn = "SPAWN_RIGHT"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_SINE", "AI_SCROLL_L"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_AIM"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]

        eb_spr = rng.choice(["SPR_ORB", "SPR_ALIEN", "SPR_GEM"])
        eb_spn = "SPAWN_RIGHT"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_SINE", "AI_SCROLL_L"])
        eb_fire = "FIRE_NONE" if eb_spr == "SPR_GEM" else rng.choice(["FIRE_NONE", "FIRE_AIM"])
        eb_rules = ["ON_TOUCH_SCORE"] if eb_spr == "SPR_GEM" else ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    elif mode == "galaga":
        grav = "GRAV_NONE"
        ctrl = rng.choice(["CTRL_HORIZ", "CTRL_FREE4"])
        act = rng.choice(["ACT_SHOOT_UP", "ACT_SHOOT_AIM"])
        ea_spr = rng.choice(["SPR_ALIEN", "SPR_DRONE", "SPR_BLOCK"])
        ea_spn = "SPAWN_GRID"
        ea_rate = "RATE_SLOW"
        ea_ai = "AI_STATIC"
        ea_fire = rng.choice(["FIRE_DOWN", "FIRE_AIM", "FIRE_NONE"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]

        eb_spr = rng.choice(["SPR_DRONE", "SPR_ORB", "SPR_METEOR"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_SWOOP", "AI_SINE", "AI_FALL"])
        eb_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN"])
        eb_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_CLEAR_ALL", "GOAL_SCORE_20"])

    else:  # grav lander shooter
        grav = "GRAV_LOW"
        ctrl = "CTRL_FREE4"
        act = rng.choice(["ACT_SHOOT_AIM", "ACT_SHOOT_UP"])
        ea_spr = rng.choice(["SPR_ALIEN", "SPR_ORB", "SPR_DRONE"])
        ea_spn = rng.choice(["SPAWN_TOP", "SPAWN_EDGE"])
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_SINE", "AI_FALL", "AI_BOUNCE"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN", "FIRE_AIM"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]

        eb_spr = rng.choice(["SPR_METEOR", "SPR_GEM"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = "AI_FALL"
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_SCORE"] if eb_spr == "SPR_GEM" else ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


def sample_dodger(rng: random.Random) -> List[str]:
    mode = rng.choices(["storm", "orbit", "crossfire"], weights=[50, 25, 25])[0]
    bg = rng.choice(ALL_BGS)
    pal = rng.choice(ALL_PALS)
    grav = "GRAV_NONE"
    bounds = rng.choice(["BOUNDS_CLAMP", "BOUNDS_WRAP"])
    spd = rng.choice(["SPD_MED", "SPD_FAST"])
    player = rng.choice(["PLAYER_SHIP", "PLAYER_BOT"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "storm":
        ctrl = "CTRL_FREE4"
        act = rng.choice(["ACT_DASH", "ACT_SHIELD", "ACT_NONE"])
        ea_spr = rng.choice(["SPR_METEOR", "SPR_SPIKE", "SPR_ORB"])
        ea_spn = rng.choice(["SPAWN_RAIN", "SPAWN_TOP"])
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_FALL", "AI_SWOOP", "AI_SINE"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN"])
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        if rng.random() < 0.55:
            eb_spr = "SPR_GEM"
            eb_spn = "SPAWN_TOP"
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = rng.choice(["AI_FALL", "AI_SINE"])
            eb_fire = "FIRE_NONE"
            eb_rules = ["ON_TOUCH_SCORE"]
        else:
            eb_spr = rng.choice(["SPR_DRONE", "SPR_ORB", "SPR_METEOR"])
            eb_spn = rng.choice(["SPAWN_RIGHT", "SPAWN_TOP"])
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = "AI_SCROLL_L" if eb_spn == "SPAWN_RIGHT" else rng.choice(["AI_SWOOP", "AI_FALL"])
            eb_fire = rng.choice(["FIRE_NONE", "FIRE_AIM"])
            eb_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]
        goal = rng.choice(["GOAL_SURVIVE_15S", "GOAL_SCORE_10", "GOAL_SCORE_20"])

    elif mode == "orbit":
        ctrl = "CTRL_ORBIT"
        act = rng.choice(["ACT_DASH", "ACT_SHIELD", "ACT_NONE"])
        ea_spr = rng.choice(["SPR_METEOR", "SPR_ORB", "SPR_ALIEN"])
        ea_spn = rng.choice(["SPAWN_TOP", "SPAWN_RAIN"])
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_FALL", "AI_SINE", "AI_SWOOP"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN", "FIRE_AIM"])
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        eb_spr = rng.choice(["SPR_GEM", "SPR_DRONE"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_FALL", "AI_SINE"])
        eb_fire = "FIRE_NONE" if eb_spr == "SPR_GEM" else rng.choice(["FIRE_NONE", "FIRE_RING"])
        eb_rules = ["ON_TOUCH_SCORE"] if eb_spr == "SPR_GEM" else ["ON_TOUCH_HURT", "ON_MISS_SCORE"]
        goal = rng.choice(["GOAL_SURVIVE_15S", "GOAL_SCORE_10"])

    else:  # crossfire
        ctrl = "CTRL_FREE4"
        act = rng.choice(["ACT_DASH", "ACT_SHIELD"])
        ea_spr = rng.choice(["SPR_SPIKE", "SPR_METEOR", "SPR_DRONE"])
        ea_spn = "SPAWN_RIGHT"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_SCROLL_L", "AI_SINE"])
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        eb_spr = rng.choice(["SPR_METEOR", "SPR_ORB", "SPR_GEM"])
        eb_spn = rng.choice(["SPAWN_TOP", "SPAWN_RAIN"])
        eb_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        eb_ai = rng.choice(["AI_FALL", "AI_SWOOP"])
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_SCORE"] if eb_spr == "SPR_GEM" else ["ON_TOUCH_HURT", "ON_MISS_SCORE"]
        goal = rng.choice(["GOAL_SURVIVE_15S", "GOAL_SCORE_20"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


def sample_catcher(rng: random.Random) -> List[str]:
    mode = rng.choices(["classic", "free", "hybrid"], weights=[55, 25, 20])[0]
    bg = rng.choice(ALL_BGS)
    pal = rng.choice(ALL_PALS)
    grav = "GRAV_NONE"
    bounds = rng.choice(["BOUNDS_CLAMP", "BOUNDS_WRAP"])
    spd = rng.choice(["SPD_MED", "SPD_FAST"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "classic":
        ctrl = "CTRL_HORIZ"
        act = rng.choice(["ACT_DASH", "ACT_SHIELD", "ACT_NONE"])
        player = rng.choice(["PLAYER_PADDLE", "PLAYER_BOT", "PLAYER_SHIP"])
        ea_spr = rng.choice(["SPR_GEM", "SPR_ORB"])
        ea_spn = rng.choice(["SPAWN_TOP", "SPAWN_RAIN"])
        ea_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        ea_ai = rng.choice(["AI_FALL", "AI_SINE"])
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_SCORE", "ON_MISS_HURT"]

        eb_spr = rng.choice(["SPR_SPIKE", "SPR_METEOR", "SPR_ALIEN"])
        eb_spn = rng.choice(["SPAWN_TOP", "SPAWN_RAIN"])
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_FALL", "AI_SWOOP", "AI_SINE"])
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_HURT"]
        if rng.random() < 0.45:
            eb_rules.append("ON_MISS_SCORE")
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    elif mode == "free":
        ctrl = "CTRL_FREE4"
        act = rng.choice(["ACT_DASH", "ACT_SHIELD"])
        player = rng.choice(["PLAYER_BOT", "PLAYER_SHIP"])
        ea_spr = rng.choice(["SPR_GEM", "SPR_ORB"])
        ea_spn = "SPAWN_TOP"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_FALL", "AI_SINE", "AI_BOUNCE"])
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_SCORE"] if ea_ai == "AI_BOUNCE" else ["ON_TOUCH_SCORE", "ON_MISS_HURT"]

        eb_spr = rng.choice(["SPR_DRONE", "SPR_METEOR", "SPR_SPIKE"])
        eb_spn = rng.choice(["SPAWN_EDGE", "SPAWN_TOP"])
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_CHASE", "AI_FALL", "AI_BOUNCE"])
        eb_fire = rng.choice(["FIRE_NONE", "FIRE_AIM"])
        eb_rules = ["ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    else:  # hybrid shoot hazards + catch gems
        ctrl = "CTRL_HORIZ"
        act = rng.choice(["ACT_SHOOT_UP", "ACT_SHOOT_AIM"])
        player = rng.choice(["PLAYER_SHIP", "PLAYER_PADDLE"])
        ea_spr = "SPR_GEM"
        ea_spn = "SPAWN_TOP"
        ea_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        ea_ai = rng.choice(["AI_FALL", "AI_SINE"])
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_SCORE", "ON_MISS_HURT"]

        eb_spr = rng.choice(["SPR_ALIEN", "SPR_METEOR", "SPR_DRONE"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_FALL", "AI_SWOOP"])
        eb_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN"])
        eb_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


def sample_arena(rng: random.Random) -> List[str]:
    mode = rng.choices(["twinstick", "orbit", "gladiator"], weights=[55, 25, 20])[0]
    bg = rng.choice(ALL_BGS)
    pal = rng.choice(ALL_PALS)
    grav = "GRAV_NONE"
    bounds = rng.choice(["BOUNDS_CLAMP", "BOUNDS_WRAP"])
    spd = rng.choice(["SPD_MED", "SPD_FAST"])
    player = rng.choice(["PLAYER_BOT", "PLAYER_SHIP"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "twinstick":
        ctrl = "CTRL_FREE4"
        act = "ACT_SHOOT_AIM"
        ea_spr = rng.choice(["SPR_DRONE", "SPR_ALIEN", "SPR_ORB"])
        ea_spn = "SPAWN_EDGE"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_CHASE", "AI_BOUNCE"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_AIM", "FIRE_RING"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]

        if rng.random() < 0.70:
            eb_spr = rng.choice(["SPR_ORB", "SPR_METEOR", "SPR_ALIEN"])
            eb_spn = "SPAWN_EDGE"
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = rng.choice(["AI_BOUNCE", "AI_CHASE"])
            eb_fire = rng.choice(["FIRE_NONE", "FIRE_SPREAD", "FIRE_RING"])
            eb_rules = [rng.choice(["ON_SHOT_KILL", "ON_SHOT_BOUNCE"]), "ON_TOUCH_HURT"]
        else:
            eb_spr = "SPR_GEM"
            eb_spn = "SPAWN_TOP"
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = "AI_FALL"
            eb_fire = "FIRE_NONE"
            eb_rules = ["ON_TOUCH_SCORE"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20", "GOAL_SURVIVE_15S"])

    elif mode == "orbit":
        ctrl = "CTRL_ORBIT"
        act = "ACT_SHOOT_AIM"
        ea_spr = rng.choice(["SPR_DRONE", "SPR_ALIEN", "SPR_ORB"])
        ea_spn = "SPAWN_EDGE"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = rng.choice(["AI_CHASE", "AI_BOUNCE"])
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_AIM", "FIRE_RING"])
        ea_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]

        eb_spr = rng.choice(["SPR_METEOR", "SPR_ALIEN", "SPR_ORB"])
        eb_spn = rng.choice(["SPAWN_TOP", "SPAWN_EDGE"])
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_SWOOP", "AI_BOUNCE", "AI_SINE"])
        eb_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN"])
        eb_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    else:  # gladiator shield bash
        ctrl = "CTRL_FREE4"
        act = "ACT_SHIELD"
        ea_spr = rng.choice(["SPR_DRONE", "SPR_ALIEN"])
        ea_spn = "SPAWN_EDGE"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = "AI_CHASE"
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_HURT"]

        eb_spr = "SPR_GEM"
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_FALL", "AI_BOUNCE"])
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_SCORE"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SURVIVE_15S"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


def sample_breaker(rng: random.Random) -> List[str]:
    mode = rng.choices(["classic", "laser", "juggle"], weights=[52, 28, 20])[0]
    bg = rng.choice(ALL_BGS)
    pal = rng.choice(ALL_PALS)
    grav = "GRAV_NONE"
    bounds = rng.choice(["BOUNDS_CLAMP", "BOUNDS_WRAP"])
    ctrl = "CTRL_HORIZ"
    spd = rng.choice(["SPD_MED", "SPD_FAST"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "classic":
        act = rng.choice(["ACT_NONE", "ACT_DASH"])
        player = "PLAYER_PADDLE"
        ea_spr = rng.choice(["SPR_BLOCK", "SPR_GEM", "SPR_ALIEN"])
        ea_spn = "SPAWN_GRID"
        ea_rate = "RATE_SLOW"
        ea_ai = "AI_STATIC"
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_NONE", "FIRE_DOWN"])
        ea_rules = ["ON_SHOT_KILL"]

        eb_spr = rng.choice(["SPR_ORB", "SPR_METEOR"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED", "RATE_FAST"])
        eb_ai = "AI_BOUNCE"
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_BOUNCE", "ON_MISS_HURT"]
        goal = rng.choice(["GOAL_CLEAR_ALL", "GOAL_SCORE_10"])

    elif mode == "laser":
        act = rng.choice(["ACT_SHOOT_UP", "ACT_SHOOT_AIM"])
        player = rng.choice(["PLAYER_PADDLE", "PLAYER_SHIP"])
        ea_spr = rng.choice(["SPR_BLOCK", "SPR_ALIEN", "SPR_DRONE"])
        ea_spn = "SPAWN_GRID"
        ea_rate = "RATE_SLOW"
        ea_ai = "AI_STATIC"
        ea_fire = rng.choice(["FIRE_NONE", "FIRE_DOWN", "FIRE_AIM"])
        ea_rules = ["ON_SHOT_KILL"]

        eb_spr = rng.choice(["SPR_ORB", "SPR_METEOR"])
        eb_spn = "SPAWN_TOP"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = "AI_BOUNCE"
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_BOUNCE", "ON_MISS_HURT"]
        goal = rng.choice(["GOAL_CLEAR_ALL", "GOAL_SCORE_10"])

    else:  # paddle juggle
        act = rng.choice(["ACT_DASH", "ACT_NONE"])
        player = "PLAYER_PADDLE"
        ea_spr = rng.choice(["SPR_ORB", "SPR_METEOR"])
        ea_spn = "SPAWN_TOP"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = "AI_BOUNCE"
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_BOUNCE", "ON_MISS_HURT"]

        if rng.random() < 0.65:
            eb_spr = "SPR_GEM"
            eb_spn = "SPAWN_TOP"
            eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
            eb_ai = rng.choice(["AI_FALL", "AI_SINE"])
            eb_fire = "FIRE_NONE"
            eb_rules = ["ON_TOUCH_SCORE"]
        else:
            eb_spr = rng.choice(["SPR_SPIKE", "SPR_METEOR"])
            eb_spn = "SPAWN_TOP"
            eb_rate = "RATE_SLOW"
            eb_ai = "AI_FALL"
            eb_fire = "FIRE_NONE"
            eb_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SURVIVE_15S"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


def sample_runner(rng: random.Random) -> List[str]:
    mode = rng.choices(["classic", "rungun", "canyon"], weights=[52, 28, 20])[0]
    bg = rng.choice(ALL_BGS)
    pal = rng.choice(ALL_PALS)
    grav = rng.choice(["GRAV_LOW", "GRAV_MED", "GRAV_HIGH"])
    bounds = "BOUNDS_CLAMP"
    ctrl = "CTRL_JUMP"
    spd = rng.choice(["SPD_SLOW", "SPD_MED", "SPD_FAST"])
    player = rng.choice(["PLAYER_RUNNER", "PLAYER_BOT"])
    hp = rng.choice(["HP_3", "HP_5"])

    if mode == "classic":
        act = rng.choice(["ACT_NONE", "ACT_DASH", "ACT_SHIELD"])
        ea_spr = rng.choice(["SPR_SPIKE", "SPR_METEOR", "SPR_BLOCK"])
        ea_spn = "SPAWN_RIGHT"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = "AI_SCROLL_L"
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        eb_spr = rng.choice(["SPR_GEM", "SPR_ORB"])
        eb_spn = "SPAWN_RIGHT"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_SCROLL_L", "AI_SINE"])
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_SCORE"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20", "GOAL_SURVIVE_15S"])

    elif mode == "rungun":
        act = rng.choice(["ACT_SHOOT_RIGHT", "ACT_SHOOT_AIM"])
        ea_spr = rng.choice(["SPR_SPIKE", "SPR_METEOR"])
        ea_spn = "SPAWN_RIGHT"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = "AI_SCROLL_L"
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        eb_spr = rng.choice(["SPR_DRONE", "SPR_ALIEN", "SPR_ORB"])
        eb_spn = "SPAWN_RIGHT"
        eb_rate = rng.choice(["RATE_SLOW", "RATE_MED"])
        eb_ai = rng.choice(["AI_SINE", "AI_SCROLL_L"])
        eb_fire = rng.choice(["FIRE_NONE", "FIRE_AIM"])
        eb_rules = ["ON_SHOT_KILL", "ON_TOUCH_HURT"]
        goal = rng.choice(["GOAL_SCORE_10", "GOAL_SCORE_20"])

    else:  # canyon double hazard
        act = rng.choice(["ACT_SHIELD", "ACT_NONE", "ACT_DASH"])
        ea_spr = rng.choice(["SPR_SPIKE", "SPR_BLOCK"])
        ea_spn = "SPAWN_RIGHT"
        ea_rate = rng.choice(["RATE_MED", "RATE_FAST"])
        ea_ai = "AI_SCROLL_L"
        ea_fire = "FIRE_NONE"
        ea_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]

        eb_spr = rng.choice(["SPR_METEOR", "SPR_ORB"])
        eb_spn = "SPAWN_TOP"
        eb_rate = "RATE_SLOW"
        eb_ai = "AI_FALL"
        eb_fire = "FIRE_NONE"
        eb_rules = ["ON_TOUCH_HURT", "ON_MISS_SCORE"]
        goal = rng.choice(["GOAL_SURVIVE_15S", "GOAL_SCORE_10"])

    return [
        bg, pal, grav, bounds,
        ctrl, spd, act, player,
        "ENT_A", ea_spr, ea_spn, ea_rate, ea_ai, ea_fire, *ea_rules,
        "ENT_B", eb_spr, eb_spn, eb_rate, eb_ai, eb_fire, *eb_rules,
        goal, hp, "HALT",
    ]


GENRE_SAMPLERS = [
    sample_shmup,
    sample_dodger,
    sample_catcher,
    sample_arena,
    sample_breaker,
    sample_runner,
]


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate auto-playtest-filtered ARCD v1 corpus")
    ap.add_argument("--per-genre", type=int, default=3000, help="Kept games per genre (default 3000 -> 18,000 total)")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    t0 = time.time()
    records: List[Dict[str, object]] = []
    stats: Dict[str, Dict[str, object]] = {}

    for gid in range(N_GENRES):
        sampler = GENRE_SAMPLERS[gid]
        seen = set()
        kept = 0
        tried = 0
        rejects: Dict[str, int] = {}
        while kept < args.per_genre:
            tried += 1
            ops = sampler(rng)
            prog = encode(ops)
            key = tuple(prog)
            if key in seen:
                if tried > args.per_genre * 40:
                    # Allow controlled repeats only if combinatorial space saturates
                    pass
                else:
                    continue
            pt_seed = (gid * 97 + tried) & 0xFFFF
            ok, reason, _meta = playtest_game(prog, gid, pt_seed, frames=180)
            if not ok:
                rejects[reason] = rejects.get(reason, 0) + 1
                continue
            seen.add(key)
            records.append({"genre_id": gid, "prog": prog})
            kept += 1

        pass_rate = 100.0 * kept / max(1, tried)
        stats[GENRE_NAMES[gid]] = {
            "kept": kept,
            "unique": len(seen),
            "tried": tried,
            "pass_rate_pct": round(pass_rate, 1),
            "rejects": rejects,
        }
        print(
            f"[{GENRE_NAMES[gid]:7s}] kept={kept:4d} unique={len(seen):4d} "
            f"tried={tried:5d} ({pass_rate:5.1f}% pass) rejects={rejects}"
        )

    rng.shuffle(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "spec": "ARCD v1",
        "total": len(records),
        "per_genre": args.per_genre,
        "stats": stats,
        "records": records,
    }
    args.out.write_text(json.dumps(payload))
    print(f"Wrote {len(records):,} playtest-verified games to {args.out} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
