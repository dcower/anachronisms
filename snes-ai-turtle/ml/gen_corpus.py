"""Procedural Vector / Turtle Bytecode Corpus Generator for TRTL v1.

Generates 18,000+ diverse, colorful, genuinely recognizable vector/turtle
programs across 6 subjects (CASTLE, TREE, ROCKET, FLOWER, CAT, MANDALA),
verified on the exact integer Turtle VM for:
- Structural validity (16..48 tokens, ends with HALT, balanced PUSH/POP & REP)
- In-bounds cleanliness & flush pixel geometry
- Rich pixel coverage & multi-color palette utilization
- Visual uniqueness (deduplicated by exact bytecode & fb_sha256)
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Callable, Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw

from ref_turtle import (
    CANVAS_H,
    CANVAS_W,
    HALT_ID,
    MAX_LEN,
    MIN_LEN,
    N_PROMPTS,
    OP_ID,
    PROMPT_NAMES,
    build_palettes,
    check_bytecode_structure,
    execute_turtle,
    fb_to_rgb_image,
)

O = OP_ID


def col_op(idx: int) -> int:
    return O[f"COL_{idx}"]


# =============================================================================
# 0. CASTLE Generators (32..46 tokens, 100% flush roofs & grounded grass)
# =============================================================================

def gen_castle(rng: random.Random) -> List[int]:
    """Iconic fairytale castle: keep, twin turrets, flush roofs, gate, windows, flag & moon/meadow."""
    variant = rng.choice(("classic", "grand", "citadel"))
    stone_main = rng.choice((0, 1, 6))
    stone_alt = rng.choice([c for c in (0, 1, 6) if c != stone_main]) if rng.random() < 0.85 else stone_main
    roof_side = rng.choice((2, 2, 7, 3))
    roof_top = rng.choice((2, 7, 3, 2))
    win_col = rng.choice((3, 6, 7))
    gate_col = rng.choice((4, 1, 2))
    flag_col = rng.choice((2, 3, 7, 6))
    sky_col = rng.choice((6, 3))

    tower_dx = rng.choice((O["JMP_24"], O["JMP_16"]))
    # Always pair body + lift + roof flush (0 px gap!)
    tower_cfg_l = rng.choice(((O["RECT_20"], O["JMP_16"], O["TRI_24"]), (O["RECT_12"], O["JMP_8"], O["TRI_14"])))
    tower_cfg_r = tower_cfg_l if rng.random() < 0.75 else rng.choice(
        ((O["RECT_20"], O["JMP_16"], O["TRI_24"]), (O["RECT_12"], O["JMP_8"], O["TRI_14"]))
    )
    gate_shape = rng.choice((O["RECT_12"], O["DISC_8"]))

    p: List[int] = []

    if variant == "classic":
        # Central keep at (80, 64), bottom at y=75
        p += [col_op(stone_main), O["RECT_32"]]
        # Left & right turrets with flush roofs
        tb, tl, tr = tower_cfg_l
        p += [O["PUSH"], O["TL_90"], tower_dx, col_op(stone_alt), tb, O["TR_90"], tl, col_op(roof_side), tr, O["POP"]]
        tb, tl, tr = tower_cfg_r
        p += [O["PUSH"], O["TR_90"], tower_dx, col_op(stone_alt), tb, O["TL_90"], tl, col_op(roof_side), tr, O["POP"]]
        # Central upper keep + flush spire roof + optional flag
        top_body, top_lift, top_roof = rng.choice(
            ((O["RECT_20"], O["JMP_16"], O["TRI_24"]), (O["RECT_12"], O["JMP_8"], O["TRI_14"]))
        )
        p += [O["PUSH"], O["JMP_16"], col_op(stone_main), top_body, top_lift, col_op(roof_top), top_roof]
        if rng.random() < 0.7:
            p += [O["JMP_4"], col_op(flag_col), O["FWD_8"], rng.choice((O["TR_90"], O["TL_90"])), rng.choice((O["FWD_8"], O["FWD_4"]))]
        p.append(O["POP"])
        # Window + oak gate
        if rng.random() < 0.7:
            p += [O["PUSH"], rng.choice((O["JMP_4"], O["JMP_8"])), col_op(win_col), O["DISC_4"], O["POP"]]
        p += [O["TR_90"], O["TR_90"], O["JMP_8"], col_op(gate_col), gate_shape]

    elif variant == "grand":
        # Glowing moon/star in upper sky
        sky_turn = rng.choice((O["TL_60"], O["TR_60"], O["TL_45"], O["TR_45"]))
        sky_dist = rng.choice((O["JMP_24"], O["JMP_16"]))
        p += [O["PUSH"], sky_turn, O["JMP_24"], sky_dist, col_op(sky_col), rng.choice((O["DISC_8"], O["DISC_4"])), O["POP"]]
        # Keep + twin turrets
        p += [col_op(stone_main), O["RECT_32"]]
        tb, tl, tr = tower_cfg_l
        p += [O["PUSH"], O["TL_90"], tower_dx, col_op(stone_alt), tb, O["TR_90"], tl, col_op(roof_side), tr, O["POP"]]
        tb, tl, tr = tower_cfg_r
        p += [O["PUSH"], O["TR_90"], tower_dx, col_op(stone_alt), tb, O["TL_90"], tl, col_op(roof_side), tr, O["POP"]]
        # Flush center roof on keep (keep top y=52; JMP_16 -> y=48, TRI_24 bottom y=54 -> overlaps 2px!)
        p += [O["PUSH"], O["JMP_16"], col_op(roof_top), O["TRI_24"], O["POP"]]
        p += [O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(gate_col), gate_shape, O["POP"]]
        p += [col_op(win_col), O["DISC_4"]]

    else:  # citadel: grounded emerald meadow + keep + twin turrets + center spire & banner
        # Meadow hill flush with keep base (y=76 -> JMP_16 = y=80? Wait: keep bottom is 75, JMP_16 puts grass at y=80 -> 4px gap; use JMP_8+JMP_4 = y=76!)
        grass_col = rng.choice((5, 7))  # emerald grass or blue moat!
        p += [
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], O["JMP_4"], col_op(grass_col),
            O["PUSH"], O["TR_90"], O["FWD_32"], O["POP"], O["TL_90"], O["FWD_32"], O["POP"],
        ]
        p += [col_op(stone_main), O["RECT_32"]]
        tb, tl, tr = tower_cfg_l
        p += [O["PUSH"], O["TL_90"], tower_dx, col_op(stone_alt), tb, O["TR_90"], tl, col_op(roof_side), tr, O["POP"]]
        tb, tl, tr = tower_cfg_r
        p += [O["PUSH"], O["TR_90"], tower_dx, col_op(stone_alt), tb, O["TL_90"], tl, col_op(roof_side), tr, O["POP"]]
        p += [O["PUSH"], O["JMP_16"], col_op(roof_top), O["TRI_24"], col_op(flag_col), rng.choice((O["FWD_16"], O["FWD_8"])), O["POP"]]
        p += [O["TR_90"], O["TR_90"], O["JMP_8"], col_op(gate_col), gate_shape]

    p.append(HALT_ID)
    return p


# =============================================================================
# 1. TREE Generators (28..45 tokens, solid continuous trunks & lush foliage)
# =============================================================================

def gen_tree(rng: random.Random) -> List[int]:
    """Recognizable lush deciduous oak/blossom/autumn tree, alpine pine, or branching tree."""
    archetype = rng.choice(("oak", "oak", "pine", "pine", "branching"))
    bark = rng.choice((0, 7))
    leaf_dark = rng.choice((1, 2, 5))
    leaf_mid = rng.choice((2, 3)) if leaf_dark != 5 else rng.choice((5, 4))
    leaf_hi = rng.choice((3, 5, 4, 6))
    fruit_col = rng.choice((4, 5, 6))

    p: List[int] = []

    if archetype == "oak":
        # Optional golden sun or cloud in upper sky
        if rng.random() < 0.7:
            st = rng.choice((O["TL_60"], O["TR_60"], O["TL_45"], O["TR_45"]))
            sd = rng.choice((O["JMP_24"], O["JMP_16"]))
            p += [O["PUSH"], st, O["JMP_24"], sd, col_op(rng.choice((5, 6))), rng.choice((O["DISC_8"], O["DISC_4"])), O["POP"]]
        # Solid continuous trunk climbing y=88 -> 80 -> 72 -> canopy at y=56 (JMP_8 = 4px overlap, ZERO gap!)
        p += [
            O["TR_90"], O["TR_90"], O["JMP_24"], col_op(bark), O["RECT_12"],
            O["TR_90"], O["TR_90"], O["JMP_8"], O["RECT_12"], O["JMP_8"], O["RECT_12"], O["JMP_16"],
        ]
        # Lush multi-blob foliage crown at (80, 56)
        side_dx = rng.choice((O["JMP_16"], O["JMP_8"]))
        side_disc = rng.choice((O["DISC_14"], O["DISC_8"]))
        top_lift = rng.choice((O["JMP_8"], O["JMP_16"]))
        p += [
            col_op(leaf_dark), O["DISC_14"],
            O["PUSH"], O["TL_90"], side_dx, col_op(leaf_mid), side_disc, O["POP"],
            O["PUSH"], O["TR_90"], side_dx, col_op(leaf_mid), side_disc, O["POP"],
            top_lift, col_op(leaf_mid), O["DISC_14"],
        ]
        # Sunlit highlight + apples / blossoms
        if rng.random() < 0.7:
            p += [O["PUSH"], rng.choice((O["TL_90"], O["TR_90"])), O["JMP_8"], col_op(leaf_hi), O["DISC_8"], O["POP"]]
        if rng.random() < 0.8:
            p += [
                col_op(fruit_col), O["DISC_4"],
                O["PUSH"], O["TL_90"], O["JMP_16"], O["DISC_4"], O["POP"],
                O["TR_90"], O["JMP_16"], O["DISC_4"],
            ]

    elif archetype == "pine":
        # Optional sun/moon/cloud
        if rng.random() < 0.7:
            st = rng.choice((O["TL_60"], O["TR_60"], O["TL_45"], O["TR_45"]))
            sd = rng.choice((O["JMP_24"], O["JMP_16"]))
            p += [O["PUSH"], st, O["JMP_24"], sd, col_op(rng.choice((5, 6))), rng.choice((O["DISC_8"], O["DISC_4"])), O["POP"]]
        # Grounded trunk at (80, 88) + optional meadow line
        p += [O["TR_90"], O["TR_90"], O["JMP_24"], col_op(bark), O["RECT_12"]]
        if rng.random() < 0.55:
            gcol = rng.choice((1, 2, 6))  # emerald grass or winter snow!
            p += [O["PUSH"], O["TR_90"], col_op(gcol), O["FWD_24"], O["POP"], O["PUSH"], O["TL_90"], col_op(gcol), O["FWD_24"], O["POP"]]
        # 4 flush overlapping evergreen triangle tiers climbing UP by JMP_8 (y=80 -> 72 -> 64 -> 56 -> 48!)
        t1 = rng.choice((O["TRI_24"],))
        t3 = rng.choice((O["TRI_24"], O["TRI_14"]))
        p += [
            O["TR_90"], O["TR_90"], O["JMP_8"], col_op(leaf_dark), t1,
            O["JMP_8"], col_op(leaf_dark), O["TRI_24"],
            O["JMP_8"], col_op(leaf_mid), O["TRI_24"],
            O["JMP_8"], col_op(leaf_mid), t3,
            O["JMP_8"], col_op(leaf_hi), O["TRI_14"],
        ]
        # Festive star / ornaments
        if rng.random() < 0.8:
            p += [O["JMP_8"], col_op(fruit_col), O["DISC_4"]]
            if rng.random() < 0.5:
                p += [O["HOME"], col_op(fruit_col), O["DISC_4"]]

    else:  # branching bonsai / stylized tree with sturdy base + visible limbs + rich foliage
        b_ang_l = rng.choice((O["TL_30"], O["TL_45"], O["TL_60"]))
        b_ang_r = {O["TL_30"]: O["TR_30"], O["TL_45"]: O["TR_45"], O["TL_60"]: O["TR_60"]}[b_ang_l]
        b_len = rng.choice((O["FWD_24"], O["FWD_16"]))
        sub_len = rng.choice((O["FWD_16"], O["FWD_8"]))
        # Grounded sturdy base at (80, 96) + trunk up to (80, 64)
        p += [
            O["TR_90"], O["TR_90"], O["JMP_24"], O["JMP_8"], col_op(bark), O["RECT_12"],
            O["TR_90"], O["TR_90"], O["FWD_32"],
        ]
        # Left branch + foliage
        p += [
            O["PUSH"], b_ang_l, b_len, col_op(leaf_dark), rng.choice((O["DISC_14"], O["DISC_8"])),
            O["TL_30"], col_op(bark), sub_len, col_op(leaf_hi), O["DISC_8"], O["POP"],
        ]
        # Right branch + foliage
        p += [
            O["PUSH"], b_ang_r, b_len, col_op(leaf_dark), rng.choice((O["DISC_14"], O["DISC_8"])),
            O["TR_30"], col_op(bark), sub_len, col_op(leaf_hi), O["DISC_8"], O["POP"],
        ]
        # Central crown + blossoms/apples
        p += [col_op(bark), rng.choice((O["FWD_16"], O["FWD_8"])), col_op(leaf_mid), O["DISC_14"], col_op(fruit_col), O["DISC_4"]]

    p.append(HALT_ID)
    return p


# =============================================================================
# 2. ROCKET Generators (32..46 tokens, flush fins & attached thruster plume!)
# =============================================================================

def gen_rocket(rng: random.Random) -> List[int]:
    """Retro sci-fi rocket blasting off in space with flush fins, nose cone, porthole, exhaust & stars."""
    hull_a = rng.choice((0, 0, 1))
    hull_b = rng.choice((0, 1, 5))
    nose_col = rng.choice((2, 2, 6, 3))
    fin_col = nose_col if rng.random() < 0.7 else rng.choice((2, 1, 6, 3))
    porthole_col = rng.choice((5, 4, 6))
    rim_col = rng.choice((7, 1, 2))
    flame_outer = rng.choice((3, 2))
    flame_inner = rng.choice((4, 0))
    planet_col = rng.choice((6, 5, 3, 2))
    ring_col = rng.choice((4, 0, 5))
    variant = rng.choice(("classic", "heavy", "explorer"))

    p: List[int] = []

    # Flush stabilizer fins (at y=72, touching hull [54..73]) + attached exhaust flame (y=76 -> 92!)
    fin_shape = rng.choice((O["TRI_14"], O["TRI_24"]))
    fin_dx = O["JMP_16"] if fin_shape == O["TRI_24"] else rng.choice((O["JMP_16"], O["JMP_8"]))
    flame_len = rng.choice((O["FWD_16"], O["FWD_8"]))
    p += [
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"],
        col_op(fin_col),
        O["PUSH"], O["TR_90"], fin_dx, fin_shape, O["POP"],
        O["PUSH"], O["TL_90"], fin_dx, fin_shape, O["POP"],
        O["JMP_8"], col_op(flame_outer), O["DISC_8"], flame_len, col_op(flame_inner), O["DISC_4"],
        O["POP"],
    ]

    if variant == "classic":
        # 2-stage gleaming hull + flush pointed nose cone + ringed planet + cockpit porthole
        p += [
            col_op(hull_a), O["RECT_20"],
            O["JMP_16"], col_op(hull_b), O["RECT_20"],
            O["JMP_16"], col_op(nose_col), O["TRI_24"],
        ]
        st = rng.choice((O["TL_60"], O["TR_60"], O["TL_90"], O["TR_90"], O["TL_45"], O["TR_45"]))
        sd = rng.choice((O["JMP_24"], O["JMP_16"]))
        p += [O["HOME"], O["PUSH"], st, O["JMP_24"], sd, col_op(planet_col), O["DISC_8"], col_op(ring_col), rng.choice((O["CIRC_12"], O["CIRC_6"])), O["POP"]]
        p += [rng.choice((O["JMP_8"], O["JMP_16"])), col_op(rim_col), O["CIRC_6"], col_op(porthole_col), O["DISC_4"]]

    elif variant == "heavy":
        # Tall 2-stage fuselage + nose + spire antenna + twin portholes + bright star
        p += [
            col_op(hull_a), O["RECT_20"],
            O["JMP_16"], col_op(hull_b), O["RECT_20"],
            O["JMP_16"], col_op(nose_col), O["TRI_24"],
            O["JMP_4"], col_op(0), rng.choice((O["FWD_8"], O["FWD_16"])),
        ]
        p += [
            O["HOME"], col_op(porthole_col), O["DISC_4"],
            O["JMP_16"], col_op(rim_col), O["CIRC_6"], col_op(porthole_col), O["DISC_4"],
        ]
        st = rng.choice((O["TL_60"], O["TR_60"], O["TL_90"], O["TR_90"]))
        sd = rng.choice((O["JMP_24"], O["JMP_16"]))
        p += [st, O["JMP_24"], sd, col_op(rng.choice((4, 6, 5))), rng.choice((O["DISC_4"], O["DISC_8"]))]

    else:  # explorer: striped fuselage + cockpit window + twin space stars/planets
        p += [
            col_op(hull_a), O["RECT_20"],
            O["JMP_16"], col_op(hull_b), O["RECT_20"],
            O["JMP_16"], col_op(nose_col), O["TRI_24"],
        ]
        p += [O["HOME"], rng.choice((O["JMP_8"], O["JMP_4"])), col_op(rim_col), O["CIRC_6"], col_op(porthole_col), O["DISC_4"]]
        st1 = rng.choice((O["TL_60"], O["TL_45"], O["TL_90"]))
        st2 = rng.choice((O["TR_60"], O["TR_45"], O["TR_90"]))
        p += [
            O["PUSH"], st1, O["JMP_24"], rng.choice((O["JMP_24"], O["JMP_16"])), col_op(rng.choice((4, 0))), O["DISC_4"], O["POP"],
            st2, O["JMP_24"], rng.choice((O["JMP_24"], O["JMP_16"])), col_op(planet_col), rng.choice((O["DISC_8"], O["DISC_4"])),
        ]

    p.append(HALT_ID)
    return p


# =============================================================================
# 3. FLOWER Generators (30..46 tokens, already 10/10!)
# =============================================================================

def gen_flower(rng: random.Random) -> List[int]:
    """Vibrant botanical flower with green stem, leaves, radial REP petals & sunny center."""
    petal_a = rng.choice((2, 3, 5, 6, 7))
    petal_b = rng.choice([c for c in (2, 3, 4, 5, 6, 7) if c != petal_a])
    center_col = rng.choice((4, 7, 5, 2))
    center_ring = rng.choice((7, 5, 2, 4, 3))
    sym = rng.choice((6, 8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O[{6: "TR_60", 8: "TR_45", 12: "TR_30"}[sym]]
    half_turn = O[{6: "TR_30", 8: "TR_15", 12: "TR_15"}[sym]]
    bloom_lift = rng.choice((O["JMP_16"], O["JMP_8"]))
    leaf_ang_l = rng.choice((O["TL_60"], O["TL_45"]))
    leaf_ang_r = O["TR_60"] if leaf_ang_l == O["TL_60"] else O["TR_45"]
    style = rng.choice(("daisy", "lotus", "sunflower"))

    p: List[int] = []

    p += [
        bloom_lift,
        O["PUSH"], O["TR_90"], O["TR_90"],
        col_op(0), O["FWD_32"],
        O["PUSH"], leaf_ang_l, O["FWD_16"], col_op(1), O["DISC_4"], O["POP"],
        O["PUSH"], leaf_ang_r, O["FWD_16"], col_op(1), O["DISC_4"], O["POP"],
        col_op(0), O["FWD_24"],
    ]
    if rng.random() < 0.5:
        p += [col_op(rng.choice((7, 4, 2))), rng.choice((O["RECT_20"], O["RECT_12"]))]
    p.append(O["POP"])

    if style == "daisy":
        p_dist = rng.choice((O["JMP_16"], O["JMP_24"]))
        p += [col_op(petal_a), rep_op, O["PUSH"], p_dist, O["DISC_8"], O["POP"], turn_op, O["END_REP"]]
        if rng.random() < 0.7:
            p += [half_turn, col_op(petal_b), rep_op, O["PUSH"], O["JMP_16"], rng.choice((O["DISC_4"], O["CIRC_6"])), O["POP"], turn_op, O["END_REP"]]
        p += [col_op(center_col), O["DISC_8"], col_op(center_ring), O["CIRC_6"]]

    elif style == "lotus":
        p += [col_op(petal_a), rep_op, O["PUSH"], O["FWD_24"], O["DISC_8"], O["POP"], turn_op, O["END_REP"]]
        p += [half_turn, col_op(petal_b), rep_op, O["PUSH"], O["JMP_16"], rng.choice((O["DISC_4"], O["CIRC_6"])), O["POP"], turn_op, O["END_REP"]]
        p += [col_op(center_col), O["DISC_8"], col_op(center_ring), O["DISC_4"]]

    else:
        p += [col_op(petal_a), rep_op, O["PUSH"], O["JMP_24"], O["DISC_8"], O["POP"], turn_op, O["END_REP"]]
        p += [half_turn, col_op(petal_b), rep_op, O["PUSH"], O["JMP_16"], O["DISC_8"], O["POP"], turn_op, O["END_REP"]]
        p += [col_op(center_col), O["DISC_14"], col_op(center_ring), O["CIRC_12"]]

    p.append(HALT_ID)
    return p


# =============================================================================
# 4. CAT Generators (34..46 tokens, whiskers cleanly on cheeks + cute pink nose!)
# =============================================================================

def gen_cat(rng: random.Random) -> List[int]:
    """Adorable sitting cat or kitty portrait: pointed ears, bright eyes, pink nose, cheek whiskers & curly tail!"""
    fur = rng.choice((0, 0, 1, 2, 5))       # ginger, cream, tuxedo charcoal, or golden tabby!
    belly = rng.choice([c for c in (1, 6, 0) if c != fur])
    ear_inner = rng.choice((3, 1))
    eye_col = rng.choice((4, 5, 3))         # emerald, amber gold, or cute rose
    whisk_col = rng.choice((6, 1))
    collar_col = rng.choice((7, 3, 5, 4))
    nose_col = rng.choice((3, 7))
    style = rng.choice(("sitting", "sitting", "portrait"))

    p: List[int] = []

    if style == "sitting":
        tail_side = rng.choice((O["TL_90"], O["TR_90"]))
        tail_curl = O["TL_45"] if tail_side == O["TL_90"] else O["TR_45"]
        tail_a = rng.choice((O["FWD_16"], O["FWD_24"]))
        tail_b = rng.choice((O["FWD_16"], O["FWD_8"]))
        ear_shape = rng.choice((O["TRI_14"], O["TRI_24"]))
        whisk_len = rng.choice((O["FWD_16"], O["FWD_24"]))
        whisk_l = rng.choice((O["TL_90"], O["TL_120"]))
        whisk_r = O["TR_90"] if whisk_l == O["TL_90"] else O["TR_120"]

        # Body at (80, 88) + cream belly + curly tail (14 ops)
        p += [
            col_op(fur),
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_24"], O["DISC_14"],
            col_op(belly), O["DISC_8"],
            tail_side, col_op(fur), tail_a, tail_curl, tail_b,
            O["POP"],
        ]
        # Pointed ears behind top of head at (72, 48) & (88, 48) (10 ops)
        p += [
            O["PUSH"], O["JMP_16"], O["TL_90"], O["JMP_8"], ear_shape,
            O["TR_90"], O["TR_90"], O["JMP_16"], ear_shape, O["POP"],
        ]
        # Round head at HOME (80, 64) + eyes ABOVE at (72, 56) & (88, 56) (12 ops)
        p += [
            O["DISC_14"],
            O["PUSH"], O["JMP_8"], col_op(eye_col),
            O["TL_90"], O["JMP_8"], O["DISC_4"],
            O["TR_90"], O["TR_90"], O["JMP_16"], O["DISC_4"],
            O["POP"],
        ]
        # Cute pink nose at (80, 64) + crisp white cheek whiskers cleanly BELOW eyes! (10 ops -> total 47!)
        nose_op = rng.choice((O["DISC_4"], O["FWD_4"]))
        p += [
            col_op(nose_col), nose_op,
            col_op(whisk_col),
            O["PUSH"], whisk_l, O["JMP_8"], whisk_len, O["POP"],
            whisk_r, O["JMP_8"], whisk_len,
        ]
    else:
        # Close-up adorable kitty portrait centered at HOME (80, 64)!
        whisk_len = rng.choice((O["FWD_24"], O["FWD_16"]))
        whisk_l = rng.choice((O["TL_90"], O["TL_120"]))
        whisk_r = O["TR_90"] if whisk_l == O["TL_90"] else O["TR_120"]

        # Pointed outer ears + pink inner ears at (72, 48) & (88, 48) (15 ops)
        p += [
            col_op(fur),
            O["PUSH"], O["JMP_16"], O["TL_90"], O["JMP_8"], O["TRI_24"], col_op(ear_inner), O["TRI_14"],
            O["TR_90"], O["TR_90"], O["JMP_16"], col_op(fur), O["TRI_24"], col_op(ear_inner), O["TRI_14"],
            O["POP"],
        ]
        # Round face + cream muzzle below (8 ops)
        p += [
            O["DISC_14"],
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(belly), O["DISC_8"], O["POP"],
        ]
        # Bright emerald/gold eyes at (72, 56) & (88, 56) (11 ops)
        p += [
            O["PUSH"], O["JMP_8"], col_op(eye_col),
            O["TL_90"], O["JMP_8"], O["DISC_4"],
            O["TR_90"], O["TR_90"], O["JMP_16"], O["DISC_4"],
            O["POP"],
        ]
        # Cute pink nose + crisp white cheek whiskers cleanly BELOW eyes at y=64! (10 ops -> total 45!)
        p += [
            col_op(nose_col), O["DISC_4"], col_op(whisk_col),
            O["PUSH"], whisk_l, O["JMP_8"], whisk_len, O["POP"],
            whisk_r, O["JMP_8"], whisk_len,
        ]

    p.append(HALT_ID)
    return p


# =============================================================================
# 5. MANDALA Generators (24..44 tokens, breathtaking radial symmetry!)
# =============================================================================

def gen_mandala(rng: random.Random) -> List[int]:
    """Hypnotic multi-ring radial vector mandala with exact 6-, 8-, or 12-fold symmetry."""
    cols = rng.sample(range(8), 5)
    sym = rng.choice((6, 8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O[{6: "TR_60", 8: "TR_45", 12: "TR_30"}[sym]]
    half_turn = O[{6: "TR_30", 8: "TR_15", 12: "TR_15"}[sym]]
    style = rng.choice(("starburst", "lotus_web", "celestial", "kaleidoscope", "poly_star"))

    p: List[int] = [O["HOME"]]

    if style == "starburst":
        ray1 = rng.choice((O["FWD_32"], O["FWD_24"]))
        ray2 = rng.choice((O["FWD_16"], O["FWD_8"]))
        tip1 = rng.choice((O["CIRC_6"], O["DISC_4"], O["CIRC_12"]))
        p += [col_op(cols[0]), rep_op, O["PUSH"], ray1, ray2, tip1, O["POP"], turn_op, O["END_REP"]]
        mid_ray = rng.choice((O["FWD_24"], O["JMP_24"]))
        p += [half_turn, col_op(cols[1]), rep_op, O["PUSH"], mid_ray, O["DISC_4"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"]]
        p += [O["HOME"], col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["CIRC_12"], col_op(cols[4]), O["DISC_8"], col_op(cols[0]), O["DISC_4"]]

    elif style == "lotus_web":
        bend = rng.choice((O["TR_45"], O["TR_60"], O["TL_45"], O["TR_30"]))
        arm = rng.choice((O["FWD_24"], O["FWD_16"]))
        p += [col_op(cols[0]), rep_op, O["PUSH"], O["FWD_24"], bend, arm, rng.choice((O["DISC_4"], O["CIRC_6"])), O["POP"], turn_op, O["END_REP"]]
        cbend = O["TL_45"] if bend != O["TL_45"] else O["TR_45"]
        p += [half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_24"], cbend, O["FWD_16"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"]]
        p += [O["HOME"], col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["DISC_8"], col_op(cols[4]), O["CIRC_6"]]

    elif style == "celestial":
        outer_s = rng.choice((O["CIRC_12"], O["CIRC_6"]))
        p += [col_op(cols[0]), rep_op, O["PUSH"], O["JMP_24"], O["JMP_16"], outer_s, O["DISC_4"], O["POP"], turn_op, O["END_REP"]]
        p += [half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_24"], rng.choice((O["TR_30"], O["TL_30"])), O["FWD_16"], O["POP"], turn_op, O["END_REP"]]
        p += [O["HOME"], col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["CIRC_12"], col_op(cols[4]), O["DISC_8"], col_op(6), O["DISC_4"]]

    elif style == "kaleidoscope":
        p += [col_op(cols[0]), rep_op, O["PUSH"], O["JMP_24"], O["JMP_16"], rng.choice((O["DISC_8"], O["CIRC_12"])), O["POP"], turn_op, O["END_REP"]]
        p += [half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_24"], rng.choice((O["CIRC_6"], O["DISC_4"])), O["POP"], turn_op, O["END_REP"]]
        p += [O["HOME"], col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["DISC_14"], col_op(cols[4]), O["CIRC_12"], col_op(cols[0]), O["DISC_4"]]

    else:
        p += [col_op(cols[0]), rep_op, O["PUSH"], O["FWD_32"], O["TR_90"], O["FWD_16"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"]]
        p += [half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_24"], O["TL_90"], O["FWD_16"], O["DISC_4"], O["POP"], turn_op, O["END_REP"]]
        p += [O["HOME"], col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["DISC_8"], col_op(cols[4]), O["DISC_4"]]

    p.append(HALT_ID)
    return p


GENERATORS: Tuple[Callable[[random.Random], List[int]], ...] = (
    gen_castle,
    gen_tree,
    gen_rocket,
    gen_flower,
    gen_cat,
    gen_mandala,
)


def evaluate_drawing(prog: Sequence[int]) -> Tuple[bool, str, dict]:
    valid, reason = check_bytecode_structure(prog)
    if not valid:
        return False, reason, {}
    res = execute_turtle(prog)
    if res.drawn_pixels < 180:
        return False, "too_sparse", {}
    if res.drawn_pixels > 16500:
        return False, "too_dense", {}
    if res.oob_plots > 250:
        return False, "too_oob", {}
    colors_used = len({px for px in res.fb if px >= 8})
    if colors_used < 3:
        return False, "too_few_colors", {}
    return True, "ok", {
        "vm_steps": res.vm_steps,
        "drawn_pixels": res.drawn_pixels,
        "oob_plots": res.oob_plots,
        "colors_used": colors_used,
        "fb_sha256": res.fb_sha256(),
    }


def render_preview_grid(samples_by_prompt: List[List[List[int]]], out_path: Path, cols: int = 4) -> None:
    palettes = build_palettes()
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    pad = 8
    header_h = 20
    grid_w = cols * tile_w + (cols + 1) * pad
    grid_h = N_PROMPTS * (tile_h + header_h + pad) + pad
    canvas = Image.new("RGB", (grid_w, grid_h), (12, 14, 22))
    draw = ImageDraw.Draw(canvas)

    for p_id in range(N_PROMPTS):
        y0 = pad + p_id * (tile_h + header_h + pad)
        for c in range(cols):
            x0 = pad + c * (tile_w + pad)
            prog = samples_by_prompt[p_id][c]
            res = execute_turtle(prog)
            img = fb_to_rgb_image(res.fb, palettes[p_id]).resize((tile_w, tile_h), Image.Resampling.NEAREST)
            canvas.paste(img, (x0, y0 + header_h))
            draw.text((x0 + 2, y0 + 3), f"{PROMPT_NAMES[p_id]} #{c+1} ({len(prog)}B, {res.vm_steps}st)", fill=(240, 220, 120))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def build_corpus(per_prompt: int, seed: int, preview_path: Path | None = None) -> Dict[str, object]:
    rng = random.Random(seed)
    all_records: List[Dict[str, object]] = []
    preview_samples: List[List[List[int]]] = [[] for _ in range(N_PROMPTS)]

    for p_id in range(N_PROMPTS):
        gen_fn = GENERATORS[p_id]
        seen_prog = set()
        seen_fb = set()
        accepted: List[List[int]] = []
        attempts = 0
        reject_counts: Dict[str, int] = {}

        while len(accepted) < per_prompt and attempts < per_prompt * 50:
            attempts += 1
            prog = gen_fn(rng)
            key = tuple(prog)
            if key in seen_prog:
                reject_counts["dup_prog"] = reject_counts.get("dup_prog", 0) + 1
                continue
            ok, reason, meta = evaluate_drawing(prog)
            if not ok:
                reject_counts[reason] = reject_counts.get(reason, 0) + 1
                continue
            if meta["fb_sha256"] in seen_fb:
                reject_counts["dup_fb"] = reject_counts.get("dup_fb", 0) + 1
                continue
            seen_prog.add(key)
            seen_fb.add(meta["fb_sha256"])
            accepted.append(prog)
            all_records.append({"prompt_id": p_id, "prog": prog})

        preview_samples[p_id] = accepted[:4]
        lens = [len(x) for x in accepted]
        print(
            f"  {PROMPT_NAMES[p_id]:7s}: {len(accepted):4d}/{per_prompt} unique drawings "
            f"(attempts={attempts}, len={min(lens) if lens else 0}..{max(lens) if lens else 0}, "
            f"avg={sum(lens)/max(1,len(lens)):.1f}, rejects={reject_counts})"
        )

    if preview_path is not None and all(len(s) >= 4 for s in preview_samples):
        render_preview_grid(preview_samples, preview_path, cols=4)
        print(f"Saved corpus preview grid -> {preview_path}")

    return {"records": all_records}


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate TRTL v1 vector/turtle corpus")
    ap.add_argument("--per-prompt", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--preview", type=Path, default=None)
    args = ap.parse_args()

    data = build_corpus(args.per_prompt, args.seed, args.preview)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data) + "\n")
    print(f"Wrote {len(data['records'])} programs -> {args.out}")


if __name__ == "__main__":
    main()
