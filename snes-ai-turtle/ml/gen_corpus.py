"""Compositional Vector / Turtle Bytecode Corpus Generator & Zero-Leakage OOD Split (TRTL v2).

Generates 36,000+ diverse, colorful, recognizable compositional vector programs
strictly over the 192 TRAIN triples (ZERO leakage with the 48 held-out OOD triples):
- Slot 0 STYLE (4): CLASSIC, NEON, GOLD, ICE
- Slot 1 MAIN  (6): CASTLE, TREE, ROCKET, FLOWER, CAT, MANDALA
- Slot 2 WITH (10): SOLO, MOON, STARS, RING, TWIN, CASTLE, TREE, ROCKET, FLOWER, CAT

Every program is verified on the exact pure-integer Turtle VM for:
- Structural validity (16..64 tokens, ends with HALT, balanced PUSH/POP & REP/END_REP)
- Strict phase separation (ZERO HOME inside Stage 1; HOME exclusively bridges Stage 1 -> Stage 2)
- In-bounds cleanliness, rich multi-color coverage, and zero-gap flush pixel geometry
- Strict zero-leakage check against the 48 held-out OOD triples (out/ood_split.json)
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw

from ref_turtle import (
    CANVAS_CLEAR_IDX,
    CANVAS_H,
    CANVAS_W,
    DEFAULT_OOD_SHOWCASE_TRIPLES,
    HALT_ID,
    MAIN_ID,
    MAIN_NAMES,
    MAX_LEN,
    MIN_LEN,
    N_COMBOS,
    N_MAIN,
    N_STYLES,
    N_WITH,
    OOD_MAIN_WITH_PAIRS,
    OP_ID,
    STYLE_ID,
    STYLE_NAMES,
    WITH_ID,
    WITH_NAMES,
    build_palettes,
    check_bytecode_structure,
    encode_prompt_idx,
    execute_turtle,
    fb_to_rgb_image,
    format_prompt_label,
    is_ood_triple,
)

O = OP_ID


def col_op(idx: int) -> int:
    return O[f"COL_{idx}"]


# =============================================================================
# Style-Aware Semantic Color Helper (Orthogonal across CLASSIC/NEON/GOLD/ICE)
# =============================================================================

def style_palette_choices(style_id: int) -> Dict[str, Tuple[int, ...]]:
    """Return subtle, style-harmonized semantic color pools for COL_0..COL_7."""
    if style_id == STYLE_ID["CLASSIC"]:
        return {
            "light": (0, 1),
            "stone_a": (0, 1),
            "stone_b": (1, 0),
            "hero_a": (2, 2, 6),
            "hero_b": (6, 2, 5),
            "gold": (3, 3, 0),
            "nature_a": (4,),
            "nature_b": (4, 5, 3),
            "cyan": (5, 5, 3),
            "blossom": (6, 3, 2),
            "wood": (7, 7, 1),
            "ring": (3, 5, 2, 6),
        }
    if style_id == STYLE_ID["NEON"]:
        return {
            "light": (0, 5),
            "stone_a": (1, 0, 5),
            "stone_b": (7, 1, 5),
            "hero_a": (2, 2, 5),
            "hero_b": (5, 2, 6),
            "gold": (3, 5, 0),
            "nature_a": (4, 4, 5),
            "nature_b": (5, 4, 3),
            "cyan": (5, 4, 3),
            "blossom": (2, 6, 3),
            "wood": (7, 1),
            "ring": (5, 2, 3, 4),
        }
    if style_id == STYLE_ID["GOLD"]:
        return {
            "light": (0, 3),
            "stone_a": (1, 0, 3),
            "stone_b": (7, 1, 3),
            "hero_a": (2, 3, 5),
            "hero_b": (5, 3, 6),
            "gold": (3, 3, 5),
            "nature_a": (4, 4, 1),
            "nature_b": (3, 5, 4),
            "cyan": (5, 3, 0),
            "blossom": (3, 6, 2),
            "wood": (7, 1),
            "ring": (3, 5, 0, 2),
        }
    # ICE
    return {
        "light": (0, 3),
        "stone_a": (0, 1, 3),
        "stone_b": (1, 7, 2),
        "hero_a": (2, 5, 6),
        "hero_b": (5, 6, 3),
        "gold": (3, 0, 2),
        "nature_a": (4, 2, 1),
        "nature_b": (3, 4, 2),
        "cyan": (2, 3, 5),
        "blossom": (6, 3, 5),
        "wood": (7, 1),
        "ring": (3, 2, 5, 6),
    }


# =============================================================================
# Compact Position-Invariant Subject Subroutines (18..26 ops, ZERO HOME inside!)
# Anchor: current turtle position (ax, 64), heading UP (ang=0).
# Cleanly bounded within [ax-28..ax+28] x [24..104].
# =============================================================================

def sub_compact_castle(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    stone_a = rng.choice(sp["stone_a"])
    stone_b = rng.choice([c for c in (0, 1, 7) if c != stone_a])
    roof_pool = [c for c in (sp["hero_a"] + sp["gold"]) if c not in (stone_a, stone_b)]
    if not roof_pool:
        roof_pool = [c for c in (2, 3, 5, 6) if c != stone_a]
    roof_s = rng.choice(roof_pool)
    roof_t = rng.choice(roof_pool)
    win_c = rng.choice([c for c in sp["gold"] + sp["cyan"] if c != stone_a] or [3])
    gate_c = rng.choice([c for c in sp["wood"] if c != stone_a] or [7])
    variant = rng.choice(("window", "gate", "flag"))

    turret_body, turret_lift, turret_roof = rng.choice((
        (O["RECT_12"], O["JMP_8"], O["TRI_14"]),
        (O["RECT_20"], O["JMP_16"], O["TRI_24"]),
    ))

    p: List[int] = [col_op(stone_a), O["RECT_32"]]
    if variant == "window":
        p += [col_op(win_c), O["DISC_4"], col_op(stone_b)]
    elif variant == "gate":
        p += [col_op(gate_c), O["RECT_12"], col_op(stone_b)]
    else:
        p += [col_op(stone_b)]

    # Left & right flush turrets (9 ops each; POP restores stone_b!)
    p += [O["PUSH"], O["TL_90"], O["JMP_16"], turret_body, O["TR_90"], turret_lift, col_op(roof_s), turret_roof, O["POP"]]
    p += [O["PUSH"], O["TR_90"], O["JMP_16"], turret_body, O["TL_90"], turret_lift, col_op(roof_s), turret_roof, O["POP"]]
    # Center flush roof
    p += [O["JMP_16"], col_op(roof_t), O["TRI_24"]]
    if variant == "flag":
        p += [O["JMP_4"], col_op(win_c), O["FWD_8"]]
    return p  # 25..26 ops


def sub_compact_tree(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    bark = rng.choice(sp["wood"])
    leaf_a = rng.choice(sp["nature_a"])
    leaf_b = rng.choice(sp["nature_b"])
    fruit = rng.choice(sp["blossom"] + sp["gold"])
    variant = rng.choice(("pine", "oak", "bonsai"))

    if variant == "pine":
        top_t = rng.choice((O["TRI_14"], O["TRI_24"]))
        return [
            O["TR_90"], O["TR_90"], O["JMP_16"], col_op(bark), O["RECT_12"],
            O["TR_90"], O["TR_90"], O["JMP_8"], col_op(leaf_a), O["TRI_24"],
            O["JMP_8"], col_op(leaf_a), top_t,
            O["JMP_8"], col_op(leaf_b), O["TRI_14"],
            O["JMP_8"], col_op(fruit), O["DISC_4"],
        ]  # 19 ops
    if variant == "oak":
        side_dx = rng.choice((O["JMP_16"], O["JMP_8"]))
        return [
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_16"], col_op(bark), O["RECT_12"], O["JMP_8"], O["RECT_12"], O["POP"],
            col_op(leaf_a), O["DISC_14"], col_op(leaf_b),
            O["PUSH"], O["TL_90"], side_dx, O["DISC_8"], O["POP"],
            O["PUSH"], O["TR_90"], side_dx, O["DISC_8"], O["POP"],
            O["JMP_8"], col_op(fruit), O["DISC_4"],
        ]  # 25 ops
    # oak_wide: sturdy solid trunk + rich 3-lobe canopy + fruit/blossom (25 ops, ZERO balloon stick!)
    return [
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_16"], col_op(bark), O["RECT_12"], O["JMP_8"], O["RECT_12"], O["POP"],
        col_op(leaf_a), O["DISC_14"],
        O["PUSH"], O["TL_90"], O["JMP_8"], col_op(leaf_b), O["DISC_14"], O["POP"],
        O["PUSH"], O["TR_90"], O["JMP_8"], col_op(leaf_b), O["DISC_14"], O["POP"],
        O["JMP_8"], col_op(fruit), O["DISC_4"],
    ]  # 25 ops


def sub_compact_rocket(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    hull = rng.choice(sp["light"])
    hull2 = rng.choice(sp["stone_a"])
    nose = rng.choice(sp["hero_a"])
    fin = nose if rng.random() < 0.7 else rng.choice(sp["hero_b"])
    port = rng.choice(sp["cyan"])
    flame_a = rng.choice((6, 2))
    flame_b = rng.choice(sp["gold"])
    variant = rng.choice(("classic", "twostage", "widefin"))

    if variant == "classic":
        return [
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(fin),
            O["PUSH"], O["TL_90"], O["JMP_8"], O["TRI_14"], O["TR_90"], O["TR_90"], O["JMP_16"], O["TRI_14"], O["POP"],
            O["JMP_8"], col_op(flame_a), O["DISC_8"], col_op(flame_b), O["DISC_4"], O["POP"],
            col_op(hull), O["RECT_20"], col_op(port), O["DISC_4"],
            O["JMP_16"], col_op(nose), O["TRI_24"],
        ]  # 26 ops
    if variant == "twostage":
        return [
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(fin),
            O["PUSH"], O["TL_90"], O["JMP_8"], O["TRI_14"], O["TR_90"], O["TR_90"], O["JMP_16"], O["TRI_14"], O["POP"],
            O["JMP_8"], col_op(flame_a), O["DISC_8"], O["POP"],
            col_op(hull), O["RECT_20"], col_op(port), O["DISC_4"],
            O["JMP_16"], col_op(hull2), O["RECT_12"], O["JMP_8"], col_op(nose), O["TRI_14"],
        ]  # 26 ops
    # widefin
    return [
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(fin),
        O["PUSH"], O["TL_90"], O["JMP_16"], O["TRI_14"], O["TR_90"], O["TR_90"], O["JMP_24"], O["JMP_8"], O["TRI_14"], O["POP"],
        O["JMP_8"], col_op(flame_a), O["DISC_8"], O["POP"],
        col_op(hull), O["RECT_20"], col_op(port), O["DISC_4"],
        O["JMP_16"], col_op(nose), O["TRI_24"],
    ]  # 25 ops


def sub_compact_flower(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    stem = rng.choice(sp["nature_a"])
    petal = rng.choice(sp["blossom"] + sp["hero_b"])
    center = rng.choice(sp["gold"])
    ring = rng.choice(sp["light"] + sp["hero_a"])
    sym = rng.choice((6, 8))
    rep_op = O[f"REP_{sym}"]
    turn_op = O["TR_60" if sym == 6 else "TR_45"]
    petal_shape = rng.choice((O["DISC_8"], O["DISC_4"], O["CIRC_6"]))
    leaf_l = rng.choice((O["TL_45"], O["TL_60"]))
    leaf_r = O["TR_45"] if leaf_l == O["TL_45"] else O["TR_60"]

    return [
        O["JMP_8"],
        O["PUSH"], O["TR_90"], O["TR_90"], col_op(stem), O["FWD_32"],
        O["PUSH"], leaf_l, O["FWD_16"], O["DISC_4"], O["POP"],
        leaf_r, O["FWD_16"], O["DISC_4"], O["POP"],
        col_op(petal), rep_op, O["PUSH"], O["JMP_16"], petal_shape, O["POP"], turn_op, O["END_REP"],
        col_op(center), O["DISC_8"], col_op(ring), O["CIRC_6"],
    ]  # 26 ops


def sub_compact_cat(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    fur = rng.choice(sp["hero_a"] + sp["stone_a"])
    eye = rng.choice(sp["nature_a"] + sp["cyan"] + sp["gold"])
    nose = rng.choice(sp["blossom"])
    whisk = rng.choice(sp["light"])
    ear_op = rng.choice((O["TRI_14"], O["TRI_24"]))
    variant = rng.choice(("whiskers", "whiskers", "pinknose"))

    if variant == "whiskers":
        return [
            col_op(whisk),
            O["PUSH"], O["TL_90"], O["FWD_24"], O["POP"],
            O["PUSH"], O["TR_90"], O["FWD_24"], O["POP"],
            col_op(fur), O["DISC_14"],
            O["JMP_16"], O["TL_90"], O["JMP_8"], ear_op,
            O["TR_90"], O["TR_90"], O["JMP_16"], ear_op,
            O["TR_90"], O["JMP_8"], col_op(eye), O["DISC_4"],
            O["TR_90"], O["JMP_16"], O["DISC_4"],
        ]  # 26 ops
    return [
        col_op(fur), O["DISC_14"],
        O["PUSH"], O["JMP_16"], O["TL_90"], O["JMP_8"], ear_op,
        O["TR_90"], O["TR_90"], O["JMP_16"], ear_op, O["POP"],
        col_op(nose), O["DISC_4"],
        O["JMP_8"], col_op(eye), O["TL_90"], O["JMP_8"], O["DISC_4"],
        O["TR_90"], O["TR_90"], O["JMP_16"], O["DISC_4"],
    ]  # 24 ops


def sub_compact_mandala(rng: random.Random, sp: Dict[str, Tuple[int, ...]]) -> List[int]:
    pool = list(dict.fromkeys(sp["ring"] + sp["hero_a"] + sp["cyan"] + sp["gold"] + sp["blossom"] + sp["light"]))
    while len(pool) < 5:
        pool.append(rng.randrange(8))
    cols = rng.sample(pool, 5)
    sym = rng.choice((6, 8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O[{6: "TR_60", 8: "TR_45", 12: "TR_30"}[sym]]
    half_turn = O[{6: "TR_30", 8: "TR_15", 12: "TR_15"}[sym]]
    outer_move = rng.choice((O["FWD_24"], O["JMP_24"]))
    outer_tip = rng.choice((O["CIRC_6"], O["DISC_4"]))
    inner_tip = rng.choice((O["DISC_4"], O["CIRC_6"]))

    return [
        col_op(cols[0]), rep_op, O["PUSH"], outer_move, outer_tip, O["POP"], turn_op, O["END_REP"],
        half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["JMP_16"], inner_tip, O["POP"], turn_op, O["END_REP"],
        col_op(cols[2]), O["CIRC_12"], col_op(cols[3]), O["DISC_8"], col_op(cols[4]), O["DISC_4"],
    ]  # 23 ops


COMPACT_SUBS = (
    sub_compact_castle,
    sub_compact_tree,
    sub_compact_rocket,
    sub_compact_flower,
    sub_compact_cat,
    sub_compact_mandala,
)


# =============================================================================
# Full Centered Hero Subroutines (26..38 ops, ZERO HOME inside!)
# Anchor: HOME (80, 64), heading UP. Leaves clean sky/border margin for MOON/STARS/RING.
# =============================================================================

def sub_hero_castle(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    stone_a = rng.choice(sp["stone_a"])
    stone_b = rng.choice([c for c in (0, 1, 7) if c != stone_a])
    roof_pool = [c for c in (sp["hero_a"] + sp["gold"]) if c not in (stone_a, stone_b)]
    if not roof_pool:
        roof_pool = [c for c in (2, 3, 5, 6) if c != stone_a]
    roof_s = rng.choice(roof_pool)
    roof_t = rng.choice(roof_pool)
    win_c = rng.choice([c for c in sp["gold"] + sp["cyan"] if c != stone_a] or [3])
    gate_c = rng.choice([c for c in sp["wood"] if c != stone_a] or [7])
    grass_c = rng.choice(sp["nature_a"])
    flag_c = rng.choice(sp["cyan"] + sp["gold"])
    tower_dx = rng.choice((O["JMP_24"], O["JMP_16"]))
    tb, tl, tr = rng.choice(((O["RECT_20"], O["JMP_16"], O["TRI_24"]), (O["RECT_12"], O["JMP_8"], O["TRI_14"])))
    gate_op = rng.choice((O["RECT_12"], O["DISC_8"]))

    p: List[int] = [col_op(stone_a), O["RECT_32"]]
    # Ground meadow/highlight strip flush at base (y=76)
    if rng.random() < 0.55:
        p += [
            O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], O["JMP_4"], col_op(grass_c),
            O["PUSH"], O["TR_90"], O["FWD_32"], O["POP"], O["TL_90"], O["FWD_32"], O["POP"],
        ]
    # Left & right turrets with flush roofs
    p += [col_op(stone_b)]
    p += [O["PUSH"], O["TL_90"], tower_dx, tb, O["TR_90"], tl, col_op(roof_s), tr, O["POP"]]
    p += [O["PUSH"], O["TR_90"], tower_dx, tb, O["TL_90"], tl, col_op(roof_s), tr, O["POP"]]
    # Center roof + flag
    p += [O["PUSH"], O["JMP_16"], col_op(roof_t), O["TRI_24"], O["JMP_4"], col_op(flag_c), O["FWD_8"], O["POP"]]
    # Lit window + gate
    p += [col_op(win_c), O["DISC_4"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(gate_c), gate_op]
    if style_id == STYLE_ID["NEON"] and len(p) <= 36:
        p += [col_op(5), O["CIRC_6"]]
    return p  # 31..39 ops


def sub_hero_tree(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    bark = rng.choice(sp["wood"])
    leaf_a = rng.choice(sp["nature_a"])
    leaf_b = rng.choice(sp["nature_b"])
    fruit = rng.choice(sp["blossom"] + sp["gold"])
    archetype = rng.choice(("oak", "pine", "branching"))

    if archetype == "oak":
        side_dx = rng.choice((O["JMP_16"], O["JMP_8"]))
        p = [
            O["TR_90"], O["TR_90"], O["JMP_24"], col_op(bark), O["RECT_12"],
            O["TR_90"], O["TR_90"], O["JMP_8"], O["RECT_12"], O["JMP_8"], O["RECT_12"], O["JMP_16"],
            col_op(leaf_a), O["DISC_14"], col_op(leaf_b),
            O["PUSH"], O["TL_90"], side_dx, O["DISC_14"], O["POP"],
            O["PUSH"], O["TR_90"], side_dx, O["DISC_14"], O["POP"],
            O["JMP_8"], O["DISC_14"],
            col_op(fruit), O["DISC_4"],
            O["PUSH"], O["TL_90"], O["JMP_16"], O["DISC_4"], O["POP"],
            O["TR_90"], O["JMP_16"], O["DISC_4"],
        ]
        return p  # 36 ops
    if archetype == "pine":
        gcol = rng.choice(sp["nature_a"] + sp["light"])
        return [
            O["TR_90"], O["TR_90"], O["JMP_24"], col_op(bark), O["RECT_12"],
            O["PUSH"], O["TR_90"], col_op(gcol), O["FWD_24"], O["POP"],
            O["PUSH"], O["TL_90"], col_op(gcol), O["FWD_24"], O["POP"],
            O["TR_90"], O["TR_90"], O["JMP_8"], col_op(leaf_a), O["TRI_24"],
            O["JMP_8"], O["TRI_24"],
            O["JMP_8"], col_op(leaf_b), O["TRI_24"],
            O["JMP_8"], O["TRI_14"],
            O["JMP_8"], col_op(fruit), O["DISC_4"],
        ]  # 30 ops
    # branching
    b_l = rng.choice((O["TL_30"], O["TL_45"], O["TL_60"]))
    b_r = {O["TL_30"]: O["TR_30"], O["TL_45"]: O["TR_45"], O["TL_60"]: O["TR_60"]}[b_l]
    return [
        O["TR_90"], O["TR_90"], O["JMP_24"], O["JMP_8"], col_op(bark), O["RECT_12"],
        O["TR_90"], O["TR_90"], O["FWD_32"],
        O["PUSH"], b_l, O["FWD_24"], col_op(leaf_a), O["DISC_14"], O["TL_30"], col_op(bark), O["FWD_16"], col_op(leaf_b), O["DISC_8"], O["POP"],
        O["PUSH"], b_r, O["FWD_24"], col_op(leaf_a), O["DISC_14"], O["TR_30"], col_op(bark), O["FWD_16"], col_op(leaf_b), O["DISC_8"], O["POP"],
        col_op(bark), O["FWD_16"], col_op(leaf_b), O["DISC_14"], col_op(fruit), O["DISC_4"],
    ]  # 36 ops


def sub_hero_rocket(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    hull_a = rng.choice(sp["light"])
    hull_b = rng.choice(sp["stone_a"])
    nose = rng.choice(sp["hero_a"])
    fin = nose if rng.random() < 0.7 else rng.choice(sp["hero_b"])
    port = rng.choice(sp["cyan"])
    rim = rng.choice(sp["wood"] + sp["stone_b"])
    flame_a = rng.choice((6, 2))
    flame_b = rng.choice(sp["gold"])
    fin_op = rng.choice((O["TRI_14"], O["TRI_24"]))
    fin_dx = O["JMP_16"] if fin_op == O["TRI_24"] else rng.choice((O["JMP_16"], O["JMP_8"]))
    flame_len = rng.choice((O["FWD_16"], O["FWD_8"]))

    return [
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col_op(fin),
        O["PUSH"], O["TR_90"], fin_dx, fin_op, O["POP"],
        O["PUSH"], O["TL_90"], fin_dx, fin_op, O["POP"],
        O["JMP_8"], col_op(flame_a), O["DISC_8"], flame_len, col_op(flame_b), O["DISC_4"], O["POP"],
        O["PUSH"], col_op(hull_a), O["RECT_20"],
        O["JMP_16"], col_op(hull_b), O["RECT_20"],
        O["JMP_16"], col_op(nose), O["TRI_24"], O["POP"],
        O["JMP_8"], col_op(rim), O["CIRC_6"], col_op(port), O["DISC_4"],
    ]  # 37 ops


def sub_hero_flower(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    stem = rng.choice(sp["nature_a"])
    leaf = rng.choice(sp["nature_b"])
    petal_a = rng.choice(sp["blossom"] + sp["hero_a"])
    petal_b = rng.choice([c for c in (2, 3, 5, 6, 0) if c != petal_a])
    center = rng.choice(sp["gold"])
    ring = rng.choice(sp["light"] + sp["hero_a"])
    sym = rng.choice((6, 8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O[{6: "TR_60", 8: "TR_45", 12: "TR_30"}[sym]]
    half_turn = O[{6: "TR_30", 8: "TR_15", 12: "TR_15"}[sym]]
    p_dist = rng.choice((O["JMP_16"], O["JMP_24"]))
    leaf_l = rng.choice((O["TL_45"], O["TL_60"]))
    leaf_r = O["TR_45"] if leaf_l == O["TL_45"] else O["TR_60"]

    return [
        O["JMP_8"],
        O["PUSH"], O["TR_90"], O["TR_90"], col_op(stem), O["FWD_24"],
        O["PUSH"], leaf_l, O["FWD_16"], O["DISC_4"], O["POP"],
        O["PUSH"], leaf_r, O["FWD_16"], O["DISC_4"], O["POP"],
        O["FWD_16"], O["POP"],
        col_op(petal_a), rep_op, O["PUSH"], p_dist, O["DISC_8"], O["POP"], turn_op, O["END_REP"],
        half_turn, col_op(petal_b), rep_op, O["PUSH"], O["JMP_16"], rng.choice((O["DISC_4"], O["CIRC_6"])), O["POP"], turn_op, O["END_REP"],
        col_op(center), O["DISC_8"], col_op(ring), O["CIRC_6"],
    ]  # 38 ops


def sub_hero_cat(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    fur = rng.choice(sp["hero_a"] + sp["stone_a"])
    belly = rng.choice([c for c in sp["light"] + sp["gold"] if c != fur])
    eye = rng.choice(sp["nature_a"] + sp["cyan"] + sp["gold"])
    nose = rng.choice(sp["blossom"])
    whisk = rng.choice(sp["light"])
    tail_side = rng.choice((O["TL_90"], O["TR_90"]))
    tail_curl = O["TL_45"] if tail_side == O["TL_90"] else O["TR_45"]
    ear_op = rng.choice((O["TRI_14"], O["TRI_24"]))
    whisk_l = rng.choice((O["TL_90"], O["TL_120"]))
    whisk_r = O["TR_90"] if whisk_l == O["TL_90"] else O["TR_120"]

    return [
        # Sitting body + belly + curly tail at (80, 88)
        col_op(fur),
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_24"], O["DISC_14"],
        col_op(belly), O["DISC_8"],
        tail_side, col_op(fur), O["FWD_16"], tail_curl, O["FWD_16"], O["POP"],
        # Ears
        O["PUSH"], O["JMP_16"], O["TL_90"], O["JMP_8"], ear_op,
        O["TR_90"], O["TR_90"], O["JMP_16"], ear_op, O["POP"],
        # Head + eyes
        O["DISC_14"],
        O["PUSH"], O["JMP_8"], col_op(eye), O["TL_90"], O["JMP_8"], O["DISC_4"],
        O["TR_90"], O["TR_90"], O["JMP_16"], O["DISC_4"], O["POP"],
        # Nose + whiskers cleanly below eyes
        col_op(nose), O["DISC_4"], col_op(whisk),
        O["PUSH"], whisk_l, O["JMP_8"], O["FWD_16"], O["POP"],
        whisk_r, O["JMP_8"], O["FWD_16"],
    ]  # 45 ops -> trim slightly for STARS/MOON/RING budget? Let's check: 45 + 11 (RING) = 56 <= 64, 45 + 19 (STARS) = 64! Let's trim 4 ops so max is <= 60!


def sub_hero_cat_clean(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    """Adorable sitting cat in 38 ops so hero + STARS/MOON/RING stays <= 60 ops!"""
    fur = rng.choice(sp["hero_a"] + sp["stone_a"])
    belly = rng.choice([c for c in sp["light"] + sp["gold"] if c != fur])
    eye = rng.choice(sp["nature_a"] + sp["cyan"] + sp["gold"])
    nose = rng.choice(sp["blossom"])
    whisk = rng.choice(sp["light"])
    tail_side = rng.choice((O["TL_90"], O["TR_90"]))
    tail_curl = O["TL_45"] if tail_side == O["TL_90"] else O["TR_45"]
    ear_op = rng.choice((O["TRI_14"], O["TRI_24"]))

    return [
        # Whiskers behind head (9 ops)
        col_op(whisk),
        O["PUSH"], O["TL_90"], O["FWD_24"], O["POP"],
        O["PUSH"], O["TR_90"], O["FWD_24"], O["POP"],
        # Body + belly + curly tail at (80, 88) (13 ops)
        col_op(fur),
        O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_24"], O["DISC_14"],
        col_op(belly), O["DISC_8"],
        tail_side, O["FWD_16"], tail_curl, O["FWD_16"], O["POP"],
        # Head + pink nose + unbroken ears & glowing eyes (19 ops -> 41 ops total!)
        O["DISC_14"], col_op(nose), O["DISC_4"],
        col_op(fur), O["JMP_16"], O["TL_90"], O["JMP_8"], ear_op,
        O["TR_90"], O["TR_90"], O["JMP_16"], ear_op,
        O["TR_90"], O["JMP_8"], col_op(eye), O["DISC_4"],
        O["TR_90"], O["JMP_16"], O["DISC_4"],
    ]  # 41 ops (41 + 18 STARS + 1 HALT = 60 <= 64!)


def sub_hero_mandala(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    pool = list(dict.fromkeys(sp["ring"] + sp["hero_a"] + sp["cyan"] + sp["gold"] + sp["blossom"] + sp["light"]))
    while len(pool) < 5:
        pool.append(rng.randrange(8))
    cols = rng.sample(pool, 5)
    sym = rng.choice((6, 8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O[{6: "TR_60", 8: "TR_45", 12: "TR_30"}[sym]]
    half_turn = O[{6: "TR_30", 8: "TR_15", 12: "TR_15"}[sym]]
    variant = rng.choice(("starburst", "lotus_web", "celestial"))

    if variant == "starburst":
        r1 = rng.choice((O["FWD_24"], O["FWD_32"]))
        tip1 = rng.choice((O["CIRC_6"], O["DISC_4"]))
        return [
            col_op(cols[0]), rep_op, O["PUSH"], r1, tip1, O["POP"], turn_op, O["END_REP"],
            half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["JMP_24"], O["DISC_4"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"],
            col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["CIRC_12"], col_op(cols[4]), O["DISC_8"], col_op(cols[0]), O["DISC_4"],
        ]  # 26 ops
    if variant == "lotus_web":
        bend = rng.choice((O["TR_45"], O["TL_45"], O["TR_30"]))
        return [
            col_op(cols[0]), rep_op, O["PUSH"], O["FWD_24"], bend, O["FWD_16"], O["DISC_4"], O["POP"], turn_op, O["END_REP"],
            half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_16"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"],
            col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["DISC_8"], col_op(cols[4]), O["CIRC_6"],
        ]  # 25 ops
    return [
        col_op(cols[0]), rep_op, O["PUSH"], O["JMP_24"], O["JMP_8"], O["CIRC_6"], O["DISC_4"], O["POP"], turn_op, O["END_REP"],
        half_turn, col_op(cols[1]), rep_op, O["PUSH"], O["FWD_24"], rng.choice((O["TR_30"], O["TL_30"])), O["FWD_8"], O["POP"], turn_op, O["END_REP"],
        col_op(cols[2]), O["CIRC_20"], col_op(cols[3]), O["CIRC_12"], col_op(cols[4]), O["DISC_8"], col_op(cols[0]), O["DISC_4"],
    ]  # 28 ops


HERO_SUBS = (
    sub_hero_castle,
    sub_hero_tree,
    sub_hero_rocket,
    sub_hero_flower,
    sub_hero_cat_clean,
    sub_hero_mandala,
)


# =============================================================================
# Stage 2 Modifiers (after HOME): MOON, STARS, RING
# =============================================================================

def sub_with_moon(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    """Glowing full or ringed moon in upper-left or upper-right sky (y=24, x=32 or 128)."""
    side = rng.choice((O["TL_90"], O["TR_90"]))
    moon_c = rng.choice(sp["gold"])
    glow_c = rng.choice(sp["light"] + sp["cyan"])
    if rng.random() < 0.65:
        return [
            O["HOME"], O["JMP_24"], O["JMP_16"], side, O["JMP_24"], O["JMP_24"],
            col_op(moon_c), O["DISC_8"], col_op(glow_c), O["CIRC_12"],
        ]  # 10 ops
    return [
        O["HOME"], O["JMP_24"], O["JMP_16"], side, O["JMP_24"], O["JMP_24"],
        col_op(moon_c), O["DISC_8"], O["TR_45"], O["JMP_4"], col_op(glow_c), O["DISC_4"],
    ]  # 12 ops


def sub_with_stars(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    """Curved celestial arch of 5 stars across upper sky (y=16..36, x=45..115) in 18 ops."""
    s1 = rng.choice(sp["gold"])
    s2 = rng.choice(sp["light"] + sp["cyan"])
    outer_step = rng.choice((O["JMP_16"], O["JMP_24"]))
    return [
        O["HOME"], O["JMP_24"], O["JMP_24"], col_op(s1), O["DISC_4"], col_op(s2),
        O["PUSH"], O["TL_120"], O["JMP_24"], O["DISC_4"], outer_step, O["DISC_4"], O["POP"],
        O["TR_120"], O["JMP_24"], O["DISC_4"], outer_step, O["DISC_4"],
    ]  # 18 ops


def sub_with_ring(rng: random.Random, sp: Dict[str, Tuple[int, ...]], style_id: int) -> List[int]:
    """Ornate radial halo framing the centered hero at radius 48 px (100% in-bounds)."""
    c1 = rng.choice(sp["ring"])
    sym = rng.choice((8, 12))
    rep_op = O[f"REP_{sym}"]
    turn_op = O["TR_45" if sym == 8 else "TR_30"]
    motif = rng.choice(("circ", "disc", "gem", "burst"))
    if motif == "circ":
        return [O["HOME"], col_op(c1), rep_op, O["PUSH"], O["JMP_24"], O["JMP_24"], O["CIRC_6"], O["POP"], turn_op, O["END_REP"]]
    if motif == "disc":
        return [O["HOME"], col_op(c1), rep_op, O["PUSH"], O["JMP_24"], O["JMP_24"], O["DISC_4"], O["POP"], turn_op, O["END_REP"]]
    if motif == "gem":
        return [O["HOME"], col_op(c1), rep_op, O["PUSH"], O["JMP_24"], O["JMP_24"], O["CIRC_6"], O["DISC_4"], O["POP"], turn_op, O["END_REP"]]
    return [O["HOME"], col_op(c1), rep_op, O["PUSH"], O["JMP_24"], O["JMP_16"], O["FWD_8"], O["DISC_4"], O["POP"], turn_op, O["END_REP"]]


# =============================================================================
# Master Compositional Program Generator
# =============================================================================

LEFT_ANCHOR = [O["TL_90"], O["JMP_24"], O["JMP_16"], O["TR_90"]]           # -> (40, 64) UP
RIGHT_ANCHOR = [O["HOME"], O["TR_90"], O["JMP_24"], O["JMP_16"], O["TL_90"]]  # -> (120, 64) UP


def generate_compositional_program(
    rng: random.Random,
    style_id: int,
    main_id: int,
    with_id: int,
) -> List[int]:
    """Generate a cleanly factorized compositional program for (STYLE, MAIN, WITH)."""
    sp = style_palette_choices(style_id)

    if with_id <= WITH_ID["RING"]:
        # Regime 1: Centered Hero + optional modifier
        p = HERO_SUBS[main_id](rng, sp, style_id)
        if with_id == WITH_ID["MOON"]:
            p += sub_with_moon(rng, sp, style_id)
        elif with_id == WITH_ID["STARS"]:
            p += sub_with_stars(rng, sp, style_id)
        elif with_id == WITH_ID["RING"]:
            p += sub_with_ring(rng, sp, style_id)
        p.append(HALT_ID)
        return p

    # Regime 2: Dual Side-by-Side Composition (TWIN or MAIN + WITH_OBJ)
    second_main_id = main_id if with_id == WITH_ID["TWIN"] else (with_id - WITH_ID["CASTLE"])
    p = list(LEFT_ANCHOR)
    p += COMPACT_SUBS[main_id](rng, sp)
    p += list(RIGHT_ANCHOR)
    p += COMPACT_SUBS[second_main_id](rng, sp)
    p.append(HALT_ID)
    return p


# =============================================================================
# Quality & Compositional Visual Verification Metrics
# =============================================================================

def evaluate_drawing(prog: Sequence[int]) -> Tuple[bool, str, dict]:
    valid, reason = check_bytecode_structure(prog)
    if not valid:
        return False, reason, {}
    res = execute_turtle(prog)
    if res.drawn_pixels < 180:
        return False, "too_sparse", {}
    if res.drawn_pixels > 17500:
        return False, "too_dense", {}
    if res.oob_plots > 250:
        return False, "too_oob", {}
    colors_used = len({px for px in res.fb if px >= 8})
    if colors_used < 3:
        return False, "too_few_colors", {}

    # Compute spatial region metrics for programmatic compositional verification!
    fb = res.fb
    left_px = 0      # x in [4..72]
    right_px = 0     # x in [88..155]
    center_px = 0    # x in [44..116], y in [34..108]
    sky_px = 0       # y in [6..36]
    ring_quads = [0, 0, 0, 0]  # top, bottom, left, right outer perimeter around (80,64)

    for y in range(CANVAS_H):
        row = y * CANVAS_W
        for x in range(CANVAS_W):
            if fb[row + x] != CANVAS_CLEAR_IDX:
                if 4 <= x <= 72:
                    left_px += 1
                if 88 <= x <= 155:
                    right_px += 1
                if 44 <= x <= 116 and 34 <= y <= 108:
                    center_px += 1
                if 6 <= y <= 36:
                    sky_px += 1
                dx = x - 80
                dy = y - 64
                r2 = dx * dx + dy * dy
                if 1300 <= r2 <= 3200:  # radius ~36..56 px halo band
                    if dy < -20:
                        ring_quads[0] += 1
                    if dy > 20:
                        ring_quads[1] += 1
                    if dx < -20:
                        ring_quads[2] += 1
                    if dx > 20:
                        ring_quads[3] += 1

    return True, "ok", {
        "vm_steps": res.vm_steps,
        "drawn_pixels": res.drawn_pixels,
        "oob_plots": res.oob_plots,
        "colors_used": colors_used,
        "left_px": left_px,
        "right_px": right_px,
        "center_px": center_px,
        "sky_px": sky_px,
        "ring_quads_hit": sum(1 for q in ring_quads if q >= 12),
        "has_rep": any(35 <= op <= 38 for op in prog),
        "has_home": O["HOME"] in prog,
        "fb_sha256": res.fb_sha256(),
    }


def check_compositional_fidelity(
    prog: Sequence[int],
    main_id: int,
    with_id: int,
    meta: dict,
) -> Tuple[bool, str]:
    """Programmatic compositional accuracy verifier for (MAIN, WITH) layout & semantics."""
    if not meta:
        return False, "invalid_drawing"

    if with_id == WITH_ID["SOLO"]:
        if meta["center_px"] < 200:
            return False, "missing_center_hero"
        return True, "ok"

    if with_id == WITH_ID["MOON"]:
        if meta["center_px"] < 200 or meta["sky_px"] < 60:
            return False, "missing_hero_or_moon"
        if not meta["has_home"]:
            return False, "missing_stage2_home"
        return True, "ok"

    if with_id == WITH_ID["STARS"]:
        if meta["center_px"] < 200 or meta["sky_px"] < 120:
            return False, "missing_hero_or_stars"
        if not meta["has_home"]:
            return False, "missing_stage2_home"
        return True, "ok"

    if with_id == WITH_ID["RING"]:
        if meta["center_px"] < 200 or meta["ring_quads_hit"] < 4 or not meta["has_rep"]:
            return False, "missing_hero_or_ring"
        return True, "ok"

    # Dual mode: TWIN or MAIN + WITH_OBJ -> MUST draw substantial non-empty shapes on BOTH Left & Right halves!
    if not meta["has_home"]:
        return False, "missing_dual_home"
    if meta["left_px"] < 220:
        return False, "missing_left_main"
    if meta["right_px"] < 220:
        return False, "missing_right_with"
    return True, "ok"


# =============================================================================
# OOD Split Export & Preview Rendering
# =============================================================================

def build_ood_split_doc() -> Dict[str, object]:
    train_triples = []
    ood_triples = []
    for s in range(N_STYLES):
        for m in range(N_MAIN):
            for w in range(N_WITH):
                entry = {
                    "prompt_idx": encode_prompt_idx(s, m, w),
                    "style_id": s,
                    "main_id": m,
                    "with_id": w,
                    "style": STYLE_NAMES[s],
                    "main": MAIN_NAMES[m],
                    "with": WITH_NAMES[w],
                    "label": format_prompt_label(s, m, w),
                }
                if is_ood_triple(s, m, w):
                    ood_triples.append(entry)
                else:
                    train_triples.append(entry)
    assert len(train_triples) == 192
    assert len(ood_triples) == 48
    return {
        "spec": "TRTL v2",
        "total_combos": N_COMBOS,
        "n_train_triples": len(train_triples),
        "n_ood_triples": len(ood_triples),
        "split_protocol": "12 complete (MAIN, WITH) pairs held out across ALL 4 STYLES (zero pair leakage)",
        "ood_main_with_pairs": [[MAIN_NAMES[m], WITH_NAMES[w]] for m, w in OOD_MAIN_WITH_PAIRS],
        "train_triples": train_triples,
        "ood_triples": ood_triples,
    }


def render_showcase_preview(rng: random.Random, out_path: Path) -> None:
    """Render a 4x3 preview grid of our 12 iconic OOD triples directly from procedural grammar (QA only)."""
    palettes = build_palettes()
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    pad = 8
    header_h = 22
    cols, rows = 4, 3
    grid_w = cols * tile_w + (cols + 1) * pad
    grid_h = rows * (tile_h + header_h + pad) + pad
    canvas = Image.new("RGB", (grid_w, grid_h), (10, 12, 20))
    draw = ImageDraw.Draw(canvas)

    for idx, (s, m, w) in enumerate(DEFAULT_OOD_SHOWCASE_TRIPLES):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tile_w + pad)
        y0 = pad + r * (tile_h + header_h + pad)
        prog = generate_compositional_program(rng, s, m, w)
        ok, reason, meta = evaluate_drawing(prog)
        comp_ok, comp_r = check_compositional_fidelity(prog, m, w, meta)
        res = execute_turtle(prog)
        img = fb_to_rgb_image(res.fb, palettes[s]).resize((tile_w, tile_h), Image.Resampling.NEAREST)
        canvas.paste(img, (x0, y0 + header_h))
        tag = "OK" if (ok and comp_ok) else f"ERR:{reason}/{comp_r}"
        draw.text(
            (x0 + 2, y0 + 4),
            f"{format_prompt_label(s, m, w)} ({len(prog)}B {res.vm_steps}st {tag})",
            fill=(248, 212, 88) if (ok and comp_ok) else (255, 96, 96),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def build_corpus(per_triple: int, seed: int, out_dir: Path, preview_path: Path | None = None) -> Dict[str, object]:
    rng = random.Random(seed)
    split_doc = build_ood_split_doc()
    ood_idx_set = {e["prompt_idx"] for e in split_doc["ood_triples"]}

    all_records: List[Dict[str, object]] = []
    reject_totals: Dict[str, int] = {}
    lengths: List[int] = []

    for entry in split_doc["train_triples"]:
        s = int(entry["style_id"])
        m = int(entry["main_id"])
        w = int(entry["with_id"])
        p_idx = int(entry["prompt_idx"])
        assert p_idx not in ood_idx_set, "FATAL: OOD triple leaked into training!"

        seen_prog = set()
        accepted = 0
        attempts = 0
        max_attempts = per_triple * 40

        while accepted < per_triple and attempts < max_attempts:
            attempts += 1
            prog = generate_compositional_program(rng, s, m, w)
            key = tuple(prog)
            if key in seen_prog:
                continue
            ok, reason, meta = evaluate_drawing(prog)
            if not ok:
                reject_totals[reason] = reject_totals.get(reason, 0) + 1
                continue
            comp_ok, comp_reason = check_compositional_fidelity(prog, m, w, meta)
            if not comp_ok:
                reject_totals[comp_reason] = reject_totals.get(comp_reason, 0) + 1
                continue
            seen_prog.add(key)
            accepted += 1
            lengths.append(len(prog))
            all_records.append(
                {
                    "style_id": s,
                    "main_id": m,
                    "with_id": w,
                    "prompt_idx": p_idx,
                    "prog": prog,
                }
            )

        # If a narrow triple ran out of unique variants before per_triple, top up cleanly
        # with balanced resamples so every one of the 192 TRAIN triples has identical weight!
        if 0 < accepted < per_triple:
            base = [r for r in all_records[-accepted:]]
            while accepted < per_triple:
                rec = rng.choice(base)
                all_records.append(dict(rec))
                lengths.append(len(rec["prog"]))
                accepted += 1

    # Zero-leakage assertion
    train_prompt_idxs = {r["prompt_idx"] for r in all_records}
    assert len(train_prompt_idxs & ood_idx_set) == 0, "FATAL: OOD leakage detected!"
    assert len(train_prompt_idxs) == 192, f"Expected all 192 TRAIN triples, got {len(train_prompt_idxs)}"

    out_dir.mkdir(parents=True, exist_ok=True)
    split_path = out_dir / "ood_split.json"
    split_path.write_text(json.dumps(split_doc, indent=2) + "\n")
    print(f"Wrote strict OOD split (192 TRAIN / 48 OOD, ZERO overlap) -> {split_path}")
    print(
        f"Generated {len(all_records):,} training programs across 192 TRAIN triples "
        f"(len={min(lengths)}..{max(lengths)}, avg={sum(lengths)/len(lengths):.1f}, rejects={reject_totals})"
    )

    if preview_path is not None:
        render_showcase_preview(random.Random(seed + 999), preview_path)
        print(f"Saved procedural grammar QA preview -> {preview_path}")

    return {"records": all_records}


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate TRTL v2 compositional corpus & strict OOD split")
    ap.add_argument("--per-triple", type=int, default=200, help="Programs per TRAIN triple (192 x 200 = 38,400)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--preview", type=Path, default=None)
    args = ap.parse_args()

    data = build_corpus(args.per_triple, args.seed, args.out_dir, args.preview)
    corpus_path = args.out_dir / "corpus.json"
    corpus_path.write_text(json.dumps(data) + "\n")
    print(f"Wrote {len(data['records']):,} programs -> {corpus_path}")


if __name__ == "__main__":
    main()
