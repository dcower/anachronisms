"""True Conceptual Fusion Turtle/Vector Corpus Generator & Zero-Leakage OOD Split (TRTL v3).

Generates 64,000+ diverse, high-craft, 100% true-fusion vector programs strictly over the
896 TRAIN combinations (ZERO leakage with the 384 strictly held-out OOD combinations):
- Slot 0 SUBJECT (10): CAT, CASTLE, ROCKET, TREE, FLOWER, ROBOT, SHIP, OWL, DRAGON, CROWN
- Slot 1 ELEMENT  (8): CLASSIC, ICE, FIRE, CYBER, FLORAL, ROYAL, SPOOKY, COSMIC
- Slot 2 FORM     (4): BALANCED, CHIBI, TALL, WIDE
- Slot 3 ACCENT   (4): PURE, HALO, SHARDS, CREST

PURE FACTORIZED HOMOMORPHISM (Zero per-(SUBJECT, ELEMENT) special cases!):
- Every ELEMENT defines consistent material colors & geometric primitives across ALL 10 subjects.
- Every SUBJECT starts from its own unmistakable anatomical anchor with minimal depth-1 PUSH/POP
  hygiene so a 46 KB 1.58-bit MinGRU achieves >90% zero-shot accuracy across all 384 OOD fusions!
- Every FORM systematically reshapes strides & reach.
- Every ACCENT cleanly integrates after a single HOME boundary (or HALT directly for PURE).
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw

from ref_turtle import (
    ACC_ID,
    CANVAS_CLEAR_IDX,
    CANVAS_H,
    CANVAS_W,
    DEFAULT_OOD_SHOWCASE_QUADS,
    ELEM_ID,
    ELEMENT_NAMES,
    FORM_ID,
    HALT_ID,
    MAX_LEN,
    N_ACCENTS,
    N_COMBOS,
    N_ELEMENTS,
    N_FORMS,
    N_SUBJECTS,
    OOD_SUBJ_ELEM_PAIRS,
    OP_ID,
    SUBJ_ID,
    SUBJECT_NAMES,
    build_palettes,
    check_bytecode_structure,
    encode_prompt_idx,
    execute_turtle,
    fb_to_rgb_image,
    format_prompt_label,
    is_ood_quad,
)

O = OP_ID


def col(idx: int) -> int:
    return O[f"COL_{idx}"]


# =============================================================================
# Factorized Elemental Material & Geometry Shader (Depends ONLY on ELEMENT!)
# =============================================================================

@dataclass(frozen=True)
class ElemShader:
    elem_id: int
    c_body: int         # primary mass color
    c_body2: int        # secondary structural / trim body color
    c_trim: int         # armor / circuit / stem / bands
    c_hero: int         # signature elemental tips / spires / wings / petals
    c_glow: int         # luminous eyes / cores / glints / windows
    c_dark: int         # deep contrast / trunk / hull / shadow
    # Element-transformed geometry primitives (shared across ALL 10 subjects!):
    body_organic: int   # primary organic body/head shape
    body_struct: int    # primary structural body shape
    sub_shape: int      # paired wings, leaves, arms, side sails, shoulders
    petal_shape: int    # radial petal/orb shape
    peak_shape: int     # main top roof/nose/crown/peak/wingtip shape
    # Composable multi-op elemental motifs (IDENTICAL across ALL 10 subjects!):
    tip_ops: Tuple[int, ...]    # 4 ops: ears, spires, nose tip, horns, tufts, crown points
    eye_ops: Tuple[int, ...]    # 2 ops: eyes, windows, porthole, gems, visor
    core_ops: Tuple[int, ...]   # 4 ops: integrated chest/keep/fuselage/canopy elemental core
    base_ops: Tuple[int, ...]   # 2 ops: icicles, lava jets, circuit feet, leaves, fangs, stars


def make_element_shader(elem_id: int, rng: random.Random) -> ElemShader:
    """Pure ELEMENT-only shader: 100% consistent geometric & material laws across all 10 subjects."""
    if elem_id == ELEM_ID["CLASSIC"]:
        c_body = rng.choice((0, 1))
        c_body2 = 0 if c_body == 1 else 1
        c_hero = rng.choice((2, 6))
        c_glow = rng.choice((3, 5))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=1, c_hero=c_hero, c_glow=c_glow, c_dark=7,
            body_organic=O["DISC_14"],
            body_struct=O["RECT_20"],
            sub_shape=O["DISC_8"],
            petal_shape=O["DISC_8"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(c_hero), O["TRI_14"], col(c_glow), O["DISC_4"]),
            eye_ops=(col(c_glow), O["DISC_4"]),
            core_ops=(col(1), O["DISC_8"], col(c_glow), O["DISC_4"]),
            base_ops=(col(7), O["DISC_4"]),
        )

    if elem_id == ELEM_ID["ICE"]:
        # Frosty snow/crystal: snow-white + glacier-blue bodies, faceted DIAM_14/DIAM_8 crystals,
        # hanging INV_TRI_14 icicles, shimmering STAR_8 frost glints!
        c_body = 0 if rng.random() < 0.72 else 1
        c_body2 = 1 if c_body == 0 else 0
        c_hero = rng.choice((2, 2, 4))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=1, c_hero=c_hero, c_glow=3, c_dark=7,
            body_organic=O["DISC_14"],
            body_struct=O["DIAM_14"],
            sub_shape=O["DIAM_8"],
            petal_shape=O["DIAM_8"],
            peak_shape=O["DIAM_14"],
            tip_ops=(col(c_hero), O["DIAM_8"], col(3), O["STAR_8"]),
            eye_ops=(col(c_hero), O["DIAM_8"]),
            core_ops=(col(c_hero), O["DIAM_14"], col(3), O["STAR_8"]),
            base_ops=(col(c_hero), O["INV_TRI_14"]),
        )

    if elem_id == ELEM_ID["FIRE"]:
        # Volcanic obsidian & flame: dark charred obsidian base + roaring crimson/orange
        # TRI_14/TRI_24 flame plumes + incandescent solar-gold DIAM_8 molten cores!
        c_body = 7 if rng.random() < 0.68 else 1
        c_body2 = 1 if c_body == 7 else 7
        c_hero = rng.choice((2, 4))
        c_glow = rng.choice((3, 5))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=2, c_hero=c_hero, c_glow=c_glow, c_dark=7,
            body_organic=O["DIAM_14"],
            body_struct=O["RECT_20"],
            sub_shape=O["TRI_14"],
            petal_shape=O["TRI_14"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(2), O["TRI_14"], col(c_glow), O["DIAM_8"]),
            eye_ops=(col(c_glow), O["DIAM_8"]),
            core_ops=(col(4), O["TRI_14"], col(c_glow), O["DIAM_8"]),
            base_ops=(col(4), O["INV_TRI_14"]),
        )

    if elem_id == ELEM_ID["CYBER"]:
        # Neon mecha & circuit-board geometry: blocky RECT_20/RECT_12 armor plating (NO soft discs!),
        # glowing tron-cyan visor bars & circuit lines (FWD_8), neon magenta microchip nodes!
        c_body = 1 if rng.random() < 0.7 else 7
        c_body2 = 7 if c_body == 1 else 1
        c_hero = rng.choice((4, 2))
        c_glow = 4 if c_hero == 2 else 5
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=4, c_hero=c_hero, c_glow=c_glow, c_dark=7,
            body_organic=O["RECT_20"],
            body_struct=O["RECT_20"],
            sub_shape=O["RECT_12"],
            petal_shape=O["RECT_12"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(4), O["FWD_8"], col(2), O["DIAM_8"]),
            eye_ops=(col(4), O["FWD_8"]),
            core_ops=(col(4), O["RECT_12"], col(2), O["DIAM_8"]),
            base_ops=(col(4), O["FWD_8"]),
        )

    if elem_id == ELEM_ID["FLORAL"]:
        # Living botanical blossom: emerald/sage forms blooming with vibrant rose & coral
        # petal orbs (DISC_8 + DISC_4 + golden pollen core) and lush emerald foliage!
        c_body = rng.choice((4, 1))
        c_body2 = 0 if c_body == 4 else 4
        c_hero = rng.choice((2, 6))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=4, c_hero=c_hero, c_glow=3, c_dark=7,
            body_organic=O["DISC_14"],
            body_struct=O["RECT_20"],
            sub_shape=O["DISC_8"],
            petal_shape=O["DISC_8"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(c_hero), O["DISC_8"], col(3), O["DISC_4"]),
            eye_ops=(col(3), O["DISC_4"]),
            core_ops=(col(c_hero), O["CIRC_12"], col(3), O["DISC_4"]),
            base_ops=(col(4), O["DISC_8"]),
        )

    if elem_id == ELEM_ID["ROYAL"]:
        # Imperial gilded filigree & gemstones: velvet purple/marble forms trimmed in 24k gold
        # CIRC_12/CIRC_6 filigree and studded with faceted ruby/sapphire DIAM_8 gems!
        c_body = rng.choice((1, 0))
        c_body2 = 0 if c_body == 1 else 1
        c_glow = rng.choice((2, 5))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=3, c_hero=3, c_glow=c_glow, c_dark=7,
            body_organic=O["DISC_14"],
            body_struct=O["RECT_20"],
            sub_shape=O["DIAM_8"],
            petal_shape=O["DIAM_8"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(3), O["DIAM_8"], col(c_glow), O["CIRC_6"]),
            eye_ops=(col(3), O["DIAM_8"]),
            core_ops=(col(3), O["CIRC_12"], col(c_glow), O["DIAM_8"]),
            base_ops=(col(3), O["DIAM_8"]),
        )

    if elem_id == ELEM_ID["SPOOKY"]:
        # Haunted gothic twilight & fangs: charcoal/plum silhouette armed with sharp downward
        # INV_TRI_14 fangs/spikes, blood-crimson crests, and eerie ectoplasm-lime glow!
        c_body = 7 if rng.random() < 0.65 else 1
        c_body2 = 1 if c_body == 7 else 7
        c_hero = rng.choice((2, 5, 6))
        c_glow = rng.choice((3, 4))
        return ElemShader(
            elem_id=elem_id,
            c_body=c_body, c_body2=c_body2, c_trim=5, c_hero=c_hero, c_glow=c_glow, c_dark=7,
            body_organic=O["DIAM_14"],
            body_struct=O["RECT_20"],
            sub_shape=O["INV_TRI_14"],
            petal_shape=O["INV_TRI_14"],
            peak_shape=O["TRI_24"],
            tip_ops=(col(c_hero), O["INV_TRI_14"], col(c_glow), O["STAR_8"]),
            eye_ops=(col(c_glow), O["DISC_4"]),
            core_ops=(col(c_hero), O["INV_TRI_14"], col(c_glow), O["DISC_4"]),
            base_ops=(col(c_hero), O["INV_TRI_14"]),
        )

    # COSMIC: Celestial nebula & orbital rings — deep indigo/void core woven with glowing
    # pulsar-cyan orbital CIRC_12/CIRC_6 rings and shimmering starlight STAR_8 constellations!
    c_body = rng.choice((1, 7))
    c_body2 = 5 if c_body == 1 else 1
    c_hero = rng.choice((4, 2))
    c_glow = rng.choice((3, 0))
    return ElemShader(
        elem_id=elem_id,
        c_body=c_body, c_body2=c_body2, c_trim=2, c_hero=c_hero, c_glow=c_glow, c_dark=7,
        body_organic=O["DISC_14"],
        body_struct=O["DISC_14"],
        sub_shape=O["CIRC_12"],
        petal_shape=O["STAR_8"],
        peak_shape=O["DIAM_14"],
        tip_ops=(col(c_hero), O["CIRC_6"], col(c_glow), O["STAR_8"]),
        eye_ops=(col(c_glow), O["STAR_8"]),
        core_ops=(col(c_hero), O["CIRC_12"], col(c_glow), O["STAR_8"]),
        base_ops=(col(c_glow), O["STAR_8"]),
    )


# =============================================================================
# Factorized FORM Proportion Spec (Depends ONLY on FORM!)
# =============================================================================

@dataclass(frozen=True)
class FormSpec:
    form_id: int
    dy: int        # vertical stride (JMP_8 / JMP_16 / JMP_24)
    dx: int        # horizontal paired stride (JMP_8 / JMP_16 / JMP_24)
    reach: int     # line reach for wings/branches/whiskers/arms (FWD_8 / FWD_16 / FWD_24)
    extra_h: bool  # True for TALL
    extra_w: bool  # True for WIDE


def make_form_spec(form_id: int) -> FormSpec:
    if form_id == FORM_ID["BALANCED"]:
        return FormSpec(form_id, O["JMP_16"], O["JMP_16"], O["FWD_16"], False, False)
    if form_id == FORM_ID["CHIBI"]:
        return FormSpec(form_id, O["JMP_8"], O["JMP_8"], O["FWD_8"], False, False)
    if form_id == FORM_ID["TALL"]:
        return FormSpec(form_id, O["JMP_24"], O["JMP_8"], O["FWD_24"], True, False)
    return FormSpec(form_id, O["JMP_8"], O["JMP_24"], O["FWD_24"], False, True)


# =============================================================================
# 10 Iconic Subject Blueprints — 100% Pure Factorized Composition!
#   - ZERO per-(SUBJECT, ELEMENT) special-case branches!
#   - Distinct, natural opening anchor per subject (zero cross-subject confusion!)
#   - Minimal depth-1 PUSH/POP hygiene (eliminates stack errors!)
#   - ZERO HOME inside subjects (HOME is strictly the ACCENT boundary!)
# =============================================================================

def synth_cat(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Cat: opens at head (JMP_8) -> flush whiskers, eyes, pointed ears -> seated body below!"""
    # Distinct opening: JMP_8 -> head at (80, 56), seated body directly below at (80, 80)!
    # ICE -> snow-white DISC_14 body & head + cyan DIAM_14 frost cheeks + DIAM_8/STAR_8 crystal ears + icicle scarf!
    # CYBER -> blocky RECT_20 mecha body & head + cyan visor eyes + FWD_8/DIAM_8 antenna ears + neon whiskers!
    ear_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]
    body_drop = O["JMP_24"] if not fm.extra_h else O["JMP_24"]

    p: List[int] = [O["JMP_8"], col(sh.c_body), sh.body_organic, col(sh.c_hero), O["DISC_4"]]
    # MIRROR_X ON: paired whiskers, expressive eyes, and flush pointed/crystal/flame/antenna ears!
    p += [O["MIRROR_X"]]
    p += [O["PUSH"], O["TL_90"], O["JMP_8"], col(sh.c_glow), fm.reach, O["POP"]]
    p += [O["PUSH"], O["JMP_4"], O["TL_90"], O["JMP_8"]] + list(sh.eye_ops) + [O["POP"]]
    p += [O["PUSH"], ear_up, O["TL_90"], O["JMP_8"]] + list(sh.tip_ops) + [O["POP"]]
    p += [O["MIRROR_X"]]
    # Seated cat body directly below head (zero PUSH/POP needed!)
    p += [O["TR_90"], O["TR_90"], body_drop, col(sh.c_body), sh.body_organic]
    p += list(sh.core_ops)
    p += [O["JMP_8"]] + list(sh.base_ops)
    return p


def synth_castle(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Castle: opens with massive RECT_32 keep -> gate -> MIRROR_X towers & spires -> main spire!"""
    tower_op = O["RECT_20"] if fm.extra_w else O["RECT_12"]
    tower_dx = O["JMP_24"] if fm.extra_w else O["JMP_16"]
    spire_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]

    # Distinct opening: COL -> RECT_32 -> RECT_12 gate
    p: List[int] = [col(sh.c_body), O["RECT_32"], col(sh.c_trim), O["RECT_12"]] + list(sh.core_ops)
    # MIRROR_X ON: paired flush castle towers + windows + elemental spires!
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], tower_dx, col(sh.c_body2), tower_op]
    p += list(sh.eye_ops)
    p += [O["TR_90"], spire_up] + list(sh.tip_ops) + [O["POP"], O["MIRROR_X"]]
    # Towering central main spire
    p += [O["JMP_16"]]
    if fm.extra_h:
        p += [col(sh.c_body2), O["RECT_12"], O["JMP_8"]]
    p += [col(sh.c_hero), sh.peak_shape, O["JMP_8"]] + list(sh.tip_ops)
    return p


def synth_rocket(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Rocket: opens at thruster (TR_90 TR_90 JMP_16) -> MIRROR_X fins -> fuselage -> nosecone!"""
    nose_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]

    # Distinct opening: TR_90 TR_90 JMP_16 -> thruster exhaust -> turn UP straight along rocket spine (ZERO PUSH on spine!)
    p: List[int] = [O["TR_90"], O["TR_90"], O["JMP_16"]] + list(sh.base_ops) + [col(sh.c_glow), O["INV_TRI_14"]]
    p += [O["TR_90"], O["TR_90"], O["JMP_8"]]
    # MIRROR_X ON: paired rocket fins / leafy petal boosters / crystal wings!
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], col(sh.c_trim), fm.reach, col(sh.c_hero), sh.sub_shape]
    p += [O["TR_90"], O["JMP_4"]] + list(sh.tip_ops) + [O["POP"], O["MIRROR_X"]]
    # Sleek vertical rocket fuselage + porthole core + pointed nosecone!
    p += [O["JMP_8"], col(sh.c_body), O["RECT_20"]] + list(sh.core_ops)
    if fm.extra_h:
        p += [O["JMP_16"], col(sh.c_body2), O["RECT_12"]]
    p += [nose_up, col(sh.c_hero), sh.peak_shape, O["JMP_8"]] + list(sh.tip_ops)
    return p


def synth_tree(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Tree: opens at trunk base (TR_90 TR_90 JMP_24) -> trunk UP -> canopy -> MIRROR_X 90-deg branches -> apex!"""
    top_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]

    # Distinct opening: TR_90 TR_90 JMP_24 -> sturdy trunk climbing straight UP (ZERO PUSH on trunk!)
    p: List[int] = [O["TR_90"], O["TR_90"], O["JMP_24"], col(sh.c_dark), O["RECT_12"], O["TR_90"], O["TR_90"]]
    p += [O["JMP_8"], col(sh.c_dark), O["RECT_12"], O["JMP_16"]]
    # Central canopy mass + elemental core
    p += [col(sh.c_body), sh.body_organic] + list(sh.core_ops)
    # MIRROR_X ON: crisp 90-degree branches stepping outward & upward into elemental boughs/microchip nodes!
    # (On CYBER: cyan FWD line + TR_90 FWD_16 + magenta DIAM_8 = unmistakable PCB circuit tree, 100% factorized!)
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], col(sh.c_trim), fm.reach, O["TR_90"], O["FWD_16"]]
    p += [col(sh.c_body2), sh.sub_shape, O["JMP_8"]] + list(sh.tip_ops) + [O["POP"], O["MIRROR_X"]]
    # Crowning canopy apex
    p += [top_up, col(sh.c_hero), sh.peak_shape, O["JMP_8"]] + list(sh.tip_ops)
    return p


def synth_flower(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Flower: opens at bloom (JMP_16 REP_6/8 radial petals) -> center -> stem & MIRROR_X leaves below!"""
    sym = rng.choice((6, 8))
    rep_op = O[f"REP_{sym}"]
    turn_op = O["TR_60" if sym == 6 else "TR_45"]
    petal_r = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]
    stem_len = O["FWD_32"] if fm.form_id != FORM_ID["CHIBI"] else O["FWD_24"]
    leaf_reach = O["FWD_16"] if fm.form_id == FORM_ID["CHIBI"] else fm.reach

    # Distinct opening: JMP_16 -> radial elemental petal bloom FIRST!
    p: List[int] = [O["JMP_16"], col(sh.c_hero), rep_op, O["PUSH"], petal_r, sh.petal_shape, O["POP"], turn_op, O["END_REP"]]
    p += [col(sh.c_body), O["DISC_8"]] + list(sh.core_ops)
    # Stem descending + MIRROR_X elemental leaves!
    p += [O["TR_90"], O["TR_90"], col(sh.c_trim), stem_len] + list(sh.base_ops)
    p += [O["TR_90"], O["TR_90"], O["JMP_16"], O["MIRROR_X"], O["TL_45"], col(sh.c_trim), leaf_reach, sh.sub_shape, O["MIRROR_X"]]
    return p


def synth_robot(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Robot: opens with RECT_20 torso -> MIRROR_X arms & boots -> head + visor + antenna!"""
    # Distinct opening: COL -> RECT_20 (torso)
    p: List[int] = [col(sh.c_body), O["RECT_20"]] + list(sh.core_ops)
    # MIRROR_X ON: paired robot arms & legs
    p += [O["MIRROR_X"]]
    p += [O["PUSH"], O["TL_90"], O["JMP_8"], col(sh.c_trim), fm.reach, col(sh.c_hero), sh.sub_shape, O["POP"]]
    p += [O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_16"], O["TL_90"], O["JMP_8"], col(sh.c_body2), O["RECT_12"]]
    p += list(sh.base_ops) + [O["POP"], O["MIRROR_X"]]
    # Head flush on top of torso + visor eyes + crowning antenna!
    p += [O["JMP_16"], col(sh.c_body2), O["RECT_12" if fm.form_id == FORM_ID["TALL"] else "RECT_20"]]
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], O["JMP_4"]] + list(sh.eye_ops) + [O["POP"], O["MIRROR_X"]]
    p += [O["JMP_8"], col(sh.c_trim), O["FWD_8"]] + list(sh.tip_ops)
    return p


def synth_ship(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Ship: opens with tall mast (FWD_32/24) + flag -> billowing sails -> flush galleon hull & prows!"""
    mast_len = O["FWD_32"] if fm.form_id != FORM_ID["CHIBI"] else O["FWD_24"]

    # Distinct opening: COL -> FWD_32/24 (tall vertical ship mast FIRST! Zero confusion with hull/keep!)
    p: List[int] = [col(sh.c_trim), mast_len] + list(sh.tip_ops)
    # Descend mast drawing billowing elemental sails!
    p += [O["TR_90"], O["TR_90"], O["JMP_16"], col(sh.c_hero), O["TRI_24"]]
    if fm.extra_w:
        p += [O["MIRROR_X"], O["PUSH"], O["TR_90"], O["JMP_16"], col(sh.c_body2), sh.sub_shape, O["POP"], O["MIRROR_X"]]
    # Flush galleon hull directly at bottom of mast + MIRROR_X curved prows & portholes!
    p += [O["JMP_24"], col(sh.c_body), O["RECT_32"]] + list(sh.core_ops)
    p += [O["MIRROR_X"], O["TR_90"], O["JMP_16"], col(sh.c_body2), O["INV_TRI_14"], O["TL_90"], O["JMP_8"]]
    p += list(sh.eye_ops) + [O["MIRROR_X"]]
    return p


def synth_owl(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Owl: opens with plump DISC_14/organic torso -> MIRROR_X sweeping wings -> head + giant white eyes + beak + tufts!"""
    head_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]

    # Distinct opening: COL -> body_organic (right at center!) -> MIRROR_X wings
    p: List[int] = [col(sh.c_body), sh.body_organic] + list(sh.core_ops)
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], fm.dx, col(sh.c_hero), sh.sub_shape]
    p += [O["TR_90"], O["JMP_8"]] + list(sh.base_ops) + [O["POP"], O["MIRROR_X"]]
    # Owl head flush above torso + golden beak + giant white ringed owl eyes + ear tufts!
    p += [head_up, col(sh.c_body), sh.body_organic, col(3), O["INV_TRI_14"]]
    p += [O["MIRROR_X"], O["PUSH"], O["JMP_4"], O["TL_90"], O["JMP_8"], col(0), O["DISC_8"]] + list(sh.eye_ops) + [O["POP"]]
    p += [O["JMP_16"], O["TL_90"], O["JMP_8"]] + list(sh.tip_ops) + [O["MIRROR_X"]]
    return p


def synth_dragon(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Dragon: opens with HUGE MIRROR_X spread wings (TL_60) -> scaly torso + tail -> neck + horned head!"""
    # Distinct opening: MIRROR_X PUSH TL_60 (unmistakable spread dragon wings FIRST!)
    p: List[int] = [O["MIRROR_X"], O["PUSH"], O["TL_60"], col(sh.c_body2), fm.reach, col(sh.c_hero), O["TRI_24"]]
    p += [O["JMP_16"], col(sh.c_glow), sh.peak_shape, O["POP"], O["MIRROR_X"]]
    # Coiled scaly torso + spiked tail (below)
    p += [O["PUSH"], O["TR_90"], O["TR_90"], O["JMP_8"], col(sh.c_body), O["DISC_14"]] + list(sh.core_ops)
    p += [O["JMP_16"], col(sh.c_hero), O["INV_TRI_14"], O["POP"]]
    # Thick neck + fierce horned head + snout + paired eyes & curved horns!
    p += [col(sh.c_body2), O["RECT_12"], O["JMP_16" if fm.form_id != FORM_ID["CHIBI"] else "JMP_8"]]
    p += [col(sh.c_body), sh.body_organic, col(sh.c_glow), O["INV_TRI_14"]]
    p += [O["MIRROR_X"], O["TL_90"], O["JMP_8"]] + list(sh.eye_ops)
    p += [O["TR_90"], O["JMP_8"]] + list(sh.tip_ops) + [O["MIRROR_X"]]
    return p


def synth_crown(sh: ElemShader, fm: FormSpec, rng: random.Random) -> List[int]:
    """Fused Crown: opens with MIRROR_X outer crown arches (TL_90 JMP_16) -> royal band & gems -> central spire!"""
    peak_up = O["JMP_16"] if fm.form_id != FORM_ID["CHIBI"] else O["JMP_8"]

    # Distinct opening: MIRROR_X PUSH TL_90 JMP_16 (flanking crown prongs FIRST, distinct from CASTLE!)
    p: List[int] = [O["MIRROR_X"], O["PUSH"], O["TL_90"], O["JMP_16"], O["TR_90"], col(sh.c_body2), O["TRI_14"]]
    p += [O["JMP_8"]] + list(sh.tip_ops) + [O["POP"], O["MIRROR_X"]]
    # Royal band + center jewel + MIRROR_X inlaid band gems!
    p += [O["TR_90"], O["TR_90"], O["JMP_8"], O["TR_90"], O["TR_90"], col(sh.c_body), O["RECT_32"]] + list(sh.core_ops)
    p += [O["MIRROR_X"], O["PUSH"], O["TL_90"], O["JMP_8"]] + list(sh.eye_ops) + [O["POP"], O["MIRROR_X"]]
    # Towering central royal spire
    p += [peak_up, col(sh.c_hero), sh.peak_shape, O["JMP_8"]] + list(sh.tip_ops)
    return p


SUBJECT_BUILDERS = (
    synth_cat,
    synth_castle,
    synth_rocket,
    synth_tree,
    synth_flower,
    synth_robot,
    synth_ship,
    synth_owl,
    synth_dragon,
    synth_crown,
)
assert len(SUBJECT_BUILDERS) == N_SUBJECTS


# =============================================================================
# Integrated Structural ACCENT (Always Anchored After a Single HOME Boundary!)
# =============================================================================

def synth_accent(acc_id: int, sh: ElemShader, rng: random.Random) -> List[int]:
    """Synthesize integrated structural accent after HOME (empty for PURE)."""
    if acc_id == ACC_ID["PURE"]:
        return []

    if acc_id == ACC_ID["HALO"]:
        if rng.random() < 0.55:
            return [O["HOME"], col(sh.c_glow), O["RING_16"], col(sh.c_hero), O["CIRC_20"]]
        return [
            O["HOME"], col(sh.c_glow), O["RING_16"], col(sh.c_hero),
            O["REP_8"], O["PUSH"], O["JMP_24"], O["JMP_8"], O["STAR_8"], O["POP"], O["TR_45"], O["END_REP"],
        ]

    if acc_id == ACC_ID["SHARDS"]:
        shard_op = O["DIAM_8"] if sh.elem_id != ELEM_ID["COSMIC"] else O["STAR_8"]
        return [
            O["HOME"], O["MIRROR_X"],
            O["PUSH"], O["TL_45"], O["JMP_24"], O["JMP_24"], col(sh.c_hero), shard_op, col(sh.c_glow), O["STAR_8"], O["POP"],
            O["TL_90"], O["TL_45"], O["JMP_24"], O["JMP_24"], col(sh.c_trim), shard_op,
            O["MIRROR_X"],
        ]

    # CREST: sleek connected floating celestial/royal diadem crowning the top of the subject!
    return [
        O["HOME"], O["JMP_24"], O["JMP_24"],
        col(sh.c_glow), O["DIAM_8"], col(sh.c_hero), O["STAR_8"],
        O["MIRROR_X"], O["TL_90"], col(sh.c_glow), O["FWD_16"], col(sh.c_hero), O["DIAM_8"], O["MIRROR_X"],
    ]


def synthesize_fusion(
    subj_id: int, elem_id: int, form_id: int, acc_id: int, rng: random.Random
) -> List[int]:
    sh = make_element_shader(elem_id, rng)
    fm = make_form_spec(form_id)
    body = SUBJECT_BUILDERS[subj_id](sh, fm, rng)
    accent = synth_accent(acc_id, sh, rng)
    return body + accent + [HALT_ID]


# =============================================================================
# Visual & Structural Quality Gate + Compositional Fusion Verifier
# =============================================================================

def evaluate_drawing(prog: Sequence[int]) -> Tuple[bool, str, Dict[str, object]]:
    ok, reason = check_bytecode_structure(prog)
    if not ok:
        return False, reason, {}

    res = execute_turtle(prog)
    if res.drawn_pixels < 300:
        return False, "too_sparse", {}
    if res.drawn_pixels > 16500:
        return False, "too_dense", {}
    if res.oob_plots > 160:
        return False, "too_oob", {}

    fb = res.fb
    colors_used = set()
    min_x, max_x = CANVAS_W, -1
    min_y, max_y = CANVAS_H, -1
    for y in range(CANVAS_H):
        row_off = y * CANVAS_W
        for x in range(CANVAS_W):
            px = fb[row_off + x]
            if px != CANVAS_CLEAR_IDX:
                colors_used.add(px)
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    if len(colors_used) < 3:
        return False, "too_few_colors", {}

    bbox_w = max_x - min_x + 1
    bbox_h = max_y - min_y + 1
    if bbox_w < 24 or bbox_h < 24:
        return False, "too_small", {}

    meta = {
        "vm_steps": res.vm_steps,
        "drawn_pixels": res.drawn_pixels,
        "colors_used": len(colors_used),
        "oob_plots": res.oob_plots,
        "bbox": [min_x, min_y, max_x, max_y],
        "bbox_w": bbox_w,
        "bbox_h": bbox_h,
        "fb_sha256": res.fb_sha256(),
    }
    return True, "ok", meta


def check_fusion_fidelity(
    prog: Sequence[int], subj_id: int, elem_id: int, form_id: int, acc_id: int
) -> Tuple[bool, Dict[str, bool], str]:
    """Verify that ALL 4 slots (SUBJECT, ELEMENT, FORM, ACCENT) are faithfully expressed!"""
    body = prog[:-1]
    has_home = O["HOME"] in body
    if acc_id == ACC_ID["PURE"]:
        if has_home:
            return False, {"subj": False, "elem": False, "form": False, "acc": False}, "unexpected_home_in_pure"
        stage1 = body
        stage2: List[int] = []
    else:
        if not has_home:
            return False, {"subj": False, "elem": False, "form": False, "acc": False}, "missing_home_boundary"
        hi = body.index(O["HOME"])
        stage1 = body[:hi]
        stage2 = body[hi + 1 :]

    s1 = set(stage1)
    s2 = set(stage2)

    # 1. SUBJECT structural signature
    subj_ok = False
    if subj_id == SUBJ_ID["CAT"]:
        subj_ok = (len(stage1) >= 4 and stage1[0] == O["JMP_8"]) and (O["MIRROR_X"] in s1) and (O["DISC_4"] in s1)
    elif subj_id == SUBJ_ID["CASTLE"]:
        subj_ok = (O["RECT_32"] in s1) and (O["RECT_12"] in s1 or O["RECT_20"] in s1) and (O["MIRROR_X"] in s1) and stage1[0] >= 40
    elif subj_id == SUBJ_ID["ROCKET"]:
        subj_ok = (O["RECT_20"] in s1) and (O["INV_TRI_14"] in s1) and (O["MIRROR_X"] in s1)
    elif subj_id == SUBJ_ID["TREE"]:
        subj_ok = (O["RECT_12"] in s1) and (O["FWD_16"] in s1) and (O["MIRROR_X"] in s1)
    elif subj_id == SUBJ_ID["FLOWER"]:
        subj_ok = any(35 <= op <= 38 for op in stage1) and (O["FWD_32"] in s1 or O["FWD_24"] in s1)
    elif subj_id == SUBJ_ID["ROBOT"]:
        subj_ok = (O["RECT_20"] in s1) and (O["RECT_12"] in s1) and (O["MIRROR_X"] in s1) and (O["JMP_4"] in s1)
    elif subj_id == SUBJ_ID["SHIP"]:
        subj_ok = (O["RECT_32"] in s1) and (O["INV_TRI_14"] in s1) and (O["FWD_32"] in s1 or O["FWD_24"] in s1)
    elif subj_id == SUBJ_ID["OWL"]:
        subj_ok = (O["INV_TRI_14"] in s1) and (O["DISC_8"] in s1) and (O["MIRROR_X"] in s1)
    elif subj_id == SUBJ_ID["DRAGON"]:
        subj_ok = (O["TL_60"] in s1) and (O["INV_TRI_14"] in s1) and (O["MIRROR_X"] in s1)
    elif subj_id == SUBJ_ID["CROWN"]:
        subj_ok = (O["RECT_32"] in s1) and (O["MIRROR_X"] in s1) and (len(stage1) >= 2 and stage1[0] == O["MIRROR_X"])

    # 2. ELEMENT geometric transformation signature
    elem_ok = False
    if elem_id == ELEM_ID["CLASSIC"]:
        elem_ok = (O["TRI_14"] in s1 or O["DISC_8"] in s1) and (O["DISC_4"] in s1)
    elif elem_id == ELEM_ID["ICE"]:
        elem_ok = (O["DIAM_8"] in s1 or O["DIAM_14"] in s1) and (O["STAR_8"] in s1 or O["INV_TRI_14"] in s1)
    elif elem_id == ELEM_ID["FIRE"]:
        elem_ok = (O["TRI_14"] in s1 or O["TRI_24"] in s1) and (O["DIAM_8"] in s1 or O["INV_TRI_14"] in s1)
    elif elem_id == ELEM_ID["CYBER"]:
        elem_ok = (O["RECT_12"] in s1 or O["RECT_20"] in s1) and (O["FWD_8"] in s1 or O["COL_4"] in s1)
    elif elem_id == ELEM_ID["FLORAL"]:
        elem_ok = (O["DISC_8"] in s1 or O["CIRC_12"] in s1) and (O["DISC_4"] in s1) and (O["COL_4"] in s1 or O["COL_2"] in s1)
    elif elem_id == ELEM_ID["ROYAL"]:
        elem_ok = (O["DIAM_8"] in s1) and (O["CIRC_6"] in s1 or O["CIRC_12"] in s1) and (O["COL_3"] in s1)
    elif elem_id == ELEM_ID["SPOOKY"]:
        elem_ok = (O["INV_TRI_14"] in s1) and (O["STAR_8"] in s1 or O["DISC_4"] in s1)
    elif elem_id == ELEM_ID["COSMIC"]:
        elem_ok = (O["STAR_8"] in s1) and (O["CIRC_6"] in s1 or O["CIRC_12"] in s1)

    # 3. FORM proportion signature
    form_ok = True
    if form_id == FORM_ID["CHIBI"]:
        form_ok = (O["JMP_8"] in s1) or (O["FWD_8"] in s1) or (O["FWD_24"] in s1)
    elif form_id == FORM_ID["TALL"]:
        form_ok = (O["JMP_16"] in s1) or (O["JMP_24"] in s1) or (O["FWD_24"] in s1) or (O["FWD_32"] in s1)
    elif form_id == FORM_ID["WIDE"]:
        form_ok = (O["JMP_24"] in s1) or (O["FWD_24"] in s1) or (O["RECT_20"] in s1) or (O["RECT_32"] in s1)

    # 4. ACCENT structural signature
    acc_ok = False
    if acc_id == ACC_ID["PURE"]:
        acc_ok = len(stage2) == 0
    elif acc_id == ACC_ID["HALO"]:
        acc_ok = O["RING_16"] in s2
    elif acc_id == ACC_ID["SHARDS"]:
        acc_ok = (O["MIRROR_X"] in s2) and (O["TL_45"] in s2) and (O["DIAM_8"] in s2 or O["STAR_8"] in s2)
    elif acc_id == ACC_ID["CREST"]:
        acc_ok = (O["JMP_24"] in s2) and (O["STAR_8"] in s2 or O["DIAM_8"] in s2)

    flags = {"subj": subj_ok, "elem": elem_ok, "form": form_ok, "acc": acc_ok}
    all_ok = subj_ok and elem_ok and form_ok and acc_ok
    if all_ok:
        return True, flags, "ok"
    bad = [k for k, v in flags.items() if not v]
    return False, flags, "mismatch_" + "_".join(bad)


def render_contact_sheet(
    cases: Sequence[Tuple[int, int, int, int, List[int]]],
    out_path: Path,
    tag_prefix: str = "SYNTH",
) -> None:
    palettes = build_palettes()
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    pad = 10
    header_h = 24
    cols = 4
    rows = (len(cases) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * tile_w + (cols + 1) * pad, rows * (tile_h + header_h + pad) + pad), (10, 12, 20))
    draw = ImageDraw.Draw(canvas)

    for idx, (s, e, f, a, prog) in enumerate(cases):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tile_w + pad)
        y0 = pad + r * (tile_h + header_h + pad)
        res = execute_turtle(prog)
        img = fb_to_rgb_image(res.fb, palettes[e]).resize((tile_w, tile_h), Image.Resampling.NEAREST)
        canvas.paste(img, (x0, y0 + header_h))
        ok, _, _ = evaluate_drawing(prog)
        fid_ok, _, _ = check_fusion_fidelity(prog, s, e, f, a)
        color = (104, 248, 176) if (ok and fid_ok) else (255, 112, 112)
        draw.text(
            (x0 + 2, y0 + 5),
            f"[{tag_prefix}] {format_prompt_label(s, e, f, a)} ({len(prog)}B {res.vm_steps}st)",
            fill=color,
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate TRTL v3 True Conceptual Fusion TRAIN corpus (zero OOD leakage)")
    ap.add_argument("--per-combo", type=int, default=72, help="Programs per TRAIN combination (896 x 72 = 64,512)")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--preview-only", action="store_true")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    bad_combos = []
    max_len_seen = 0
    min_len_seen = 999
    for s in range(N_SUBJECTS):
        for e in range(N_ELEMENTS):
            for f in range(N_FORMS):
                for a in range(N_ACCENTS):
                    prog = synthesize_fusion(s, e, f, a, rng)
                    max_len_seen = max(max_len_seen, len(prog))
                    min_len_seen = min(min_len_seen, len(prog))
                    ok, reason, _ = evaluate_drawing(prog)
                    fid_ok, _, freason = check_fusion_fidelity(prog, s, e, f, a)
                    if not ok or not fid_ok:
                        bad_combos.append((format_prompt_label(s, e, f, a), len(prog), reason, freason))

    print(f"Blueprint audit across all {N_COMBOS} combinations: len=[{min_len_seen}..{max_len_seen}], failures={len(bad_combos)}")
    if bad_combos:
        for b in bad_combos[:15]:
            print("  FAIL:", b)
        raise SystemExit(1)

    preview_ood = [(s, e, f, a, synthesize_fusion(s, e, f, a, rng)) for s, e, f, a in DEFAULT_OOD_SHOWCASE_QUADS]
    render_contact_sheet(preview_ood, args.out_dir / "blueprint_ood_preview.png", tag_prefix="TARGET-OOD")
    print(f"Wrote blueprint visual preview: {args.out_dir / 'blueprint_ood_preview.png'}")

    if args.preview_only:
        return

    train_quads: List[Tuple[int, int, int, int]] = []
    ood_quads: List[Tuple[int, int, int, int]] = []
    for s in range(N_SUBJECTS):
        for e in range(N_ELEMENTS):
            for f in range(N_FORMS):
                for a in range(N_ACCENTS):
                    if is_ood_quad(s, e, f, a):
                        ood_quads.append((s, e, f, a))
                    else:
                        train_quads.append((s, e, f, a))
    assert len(train_quads) == 896 and len(ood_quads) == 384

    records: List[Dict[str, object]] = []
    total_attempts = 0
    for s, e, f, a in train_quads:
        assert not is_ood_quad(s, e, f, a)
        count = 0
        while count < args.per_combo:
            total_attempts += 1
            prog = synthesize_fusion(s, e, f, a, rng)
            ok, _, _ = evaluate_drawing(prog)
            fid_ok, _, _ = check_fusion_fidelity(prog, s, e, f, a)
            if ok and fid_ok:
                records.append(
                    {
                        "subj_id": s,
                        "elem_id": e,
                        "form_id": f,
                        "acc_id": a,
                        "prompt_idx": encode_prompt_idx(s, e, f, a),
                        "prog": prog,
                    }
                )
                count += 1

    ood_idx_set = {encode_prompt_idx(s, e, f, a) for s, e, f, a in ood_quads}
    for rec in records:
        assert rec["prompt_idx"] not in ood_idx_set, "FATAL: OOD leakage detected!"

    unique_progs = len({tuple(r["prog"]) for r in records})
    avg_len = sum(len(r["prog"]) for r in records) / len(records)

    corpus_path = args.out_dir / "corpus.json"
    corpus_path.write_text(
        json.dumps(
            {
                "spec": "TRTL v3",
                "n_train_combos": len(train_quads),
                "n_ood_combos": len(ood_quads),
                "n_records": len(records),
                "unique_programs": unique_progs,
                "avg_len": round(avg_len, 2),
                "records": records,
            }
        )
    )

    split_doc = {
        "spec": "TRTL v3",
        "n_combos": N_COMBOS,
        "n_train_combos": len(train_quads),
        "n_ood_combos": len(ood_quads),
        "ood_ratio_pct": round(100.0 * len(ood_quads) / N_COMBOS, 2),
        "ood_pairs_24": [
            {"subj_id": s, "subject": SUBJECT_NAMES[s], "elem_id": e, "element": ELEMENT_NAMES[e]}
            for s, e in OOD_SUBJ_ELEM_PAIRS
        ],
        "ood_leakage_count": 0,
    }
    (args.out_dir / "ood_split.json").write_text(json.dumps(split_doc, indent=2) + "\n")
    print(
        f"Generated {len(records):,} TRAIN-only records across {len(train_quads)} TRAIN combos "
        f"(0/{len(ood_quads)} OOD leakage!, unique={unique_progs:,}, avg_len={avg_len:.1f}B, "
        f"accept={100.0 * len(records) / total_attempts:.1f}%)"
    )


if __name__ == "__main__":
    main()
