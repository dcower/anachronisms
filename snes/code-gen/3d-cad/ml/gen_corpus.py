"""Procedural 3D Mesh Bytecode Corpus Generator (M3D1 v1).

Generates 19,200 100%-unique, structurally valid, hero-framed iconic 3D models
across all 6 prompts (combinatorial space > 100,000+ per prompt -> ~99-100% novel!):
  0: STARFIGHTER (Arwing Interceptor, Twin-Wing Viper, Stealth Delta)
  1: MECH        (Striker Gundam, Heavy Dreadnought, Recon Walker)
  2: TOWER       (Citadel Keep, Arcane Hex Spire, Command Tower)
  3: SATELLITE   (Solar Orbiter, Parabolic Relay Probe, Cross Station)
  4: CRYSTAL     (Hero Crystal Cluster, Radiant Star Geode, Arcane Monolith)
  5: ROCKET      (Classic Multi-Stage, Heavy Twin-Booster, Retro Needle)
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw

from ref_mesh3d import (
    CANVAS_H,
    CANVAS_W,
    DEFAULT_CAM_DIST,
    N_PROMPTS,
    OP_ID,
    PROMPT_NAMES,
    build_palettes,
    check_bytecode_structure,
    compile_mesh,
    fb_to_rgb_image,
    render_mesh,
)


class ProgBuilder:
    def __init__(self) -> None:
        self.ops: List[int] = []

    def emit(self, *names: str) -> "ProgBuilder":
        for n in names:
            self.ops.append(OP_ID[n])
        return self

    def mat(self, idx: int) -> "ProgBuilder":
        self.ops.append(OP_ID[f"MAT_{idx}"])
        return self

    def finish(self) -> List[int]:
        self.emit("HALT")
        return list(self.ops)


# =============================================================================
# 0: STARFIGHTER (Arwing Interceptor, Twin-Wing Viper, Stealth Delta)
# =============================================================================

def gen_starfighter(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.46, 0.28, 0.26])[0]

    # MAT_0 titanium white, MAT_1 cobalt, MAT_2 crimson, MAT_3 cyan glass,
    # MAT_4 gunmetal, MAT_5 thruster gold-orange
    hull_mat = rng.choice([0, 0, 0, 1, 4, 2])
    wing_mat = rng.choice([1, 2, 0, 4])
    if wing_mat == hull_mat:
        wing_mat = 1 if hull_mat != 1 else 0
    trim_mat = rng.choice([2, 1, 5, 0, 4])
    canopy_mat = rng.choice([3, 3, 3, 5])
    thrust_mat = rng.choice([5, 5, 3, 2])

    if style == 0:
        # Iconic Star-Fox Arwing Interceptor (sturdy fuselage, huge swept wings!)
        b.mat(hull_mat).emit("SC_BIG", rng.choice(["SC_BIG", "SC_WIDE"]), "SC_LONG", "SC_LONG")
        if rng.random() < 0.55:
            b.emit("SC_LONG")
        b.emit(rng.choice(["BOX", "BOX", "PRISM"]))

        # Sharp forward Arwing nose cone (-Z)
        b.emit("TZ_M24", rng.choice(["TZ_M24", "TZ_M12"]))
        if rng.random() < 0.5:
            b.emit(rng.choice(["SC_NARROW", "SC_LONG"]))
        b.emit("NOSE")

        # Sloped cyan cockpit canopy
        b.emit("HOME").mat(canopy_mat).emit(rng.choice(["TY_P12", "TY_P24"]))
        b.emit(rng.choice(["TZ_M12", "TZ_M4", "TZ_P4"]))
        b.emit(rng.choice(["SC_LONG", "SC_BIG"]), rng.choice(["FIN", "NOSE", "PYRAMID"]))

        # Wide swept delta wings (MIRROR_ON)
        b.emit("HOME").mat(wing_mat).emit("MIRROR_ON")
        b.emit("TX_P24", rng.choice(["TX_P24", "TX_P12"]))
        b.emit(rng.choice(["TZ_P12", "TZ_P4", "TY_M4"]))
        b.emit("SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_LONG", "SC_LONG", "WING")

        # Vertical tail fin(s)
        b.emit("HOME").mat(trim_mat).emit(rng.choice(["TZ_P24", "TZ_P12"]), rng.choice(["TY_P12", "TY_P24"]))
        if rng.random() < 0.55:
            b.emit("MIRROR_ON", rng.choice(["TX_P24", "TX_P12"]))
        b.emit("SC_NARROW", "SC_TALL", rng.choice(["SC_TALL", "SC_LONG"]), "FIN")

        # Optional thruster or wing blasters
        if len(b.ops) <= 35:
            if rng.random() < 0.55:
                b.emit("HOME").mat(thrust_mat).emit("TZ_P24", rng.choice(["TZ_P12", "TZ_P4"]))
                if rng.random() < 0.5:
                    b.emit("MIRROR_ON", "TX_P12")
                b.emit(rng.choice(["BOX", "OCTA", "PRISM"]))
            else:
                b.emit("HOME").mat(4).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), "TZ_M12")
                b.emit("SC_NARROW", "SC_FLAT", "SC_LONG", "NOSE")

    elif style == 1:
        # Twin-Wing Viper / X-Wing Heavy Fighter
        b.mat(hull_mat).emit("SC_BIG", "SC_BIG", "SC_LONG", "SC_LONG", rng.choice(["BOX", "PRISM"]))
        b.emit("TZ_M24", rng.choice(["TZ_M24", "TZ_M12"]), rng.choice(["SC_NARROW", "SC_LONG"]), "NOSE")

        # Canopy
        b.emit("HOME").mat(canopy_mat).emit(rng.choice(["TY_P12", "TY_P24"]), rng.choice(["TZ_M4", "TZ_M12"]), "SC_LONG", rng.choice(["FIN", "NOSE", "PYRAMID"]))

        # Upper + lower swept wings (MIRROR_ON)
        b.emit("HOME").mat(wing_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P24", "TX_P12"]), rng.choice(["TY_P12", "TY_P4"]))
        b.emit("SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_LONG", "SC_LONG", "WING")
        b.emit(rng.choice(["TY_M24", "TY_M12"]), "WING")

        # Twin rear thrusters
        b.emit("HOME").mat(thrust_mat).emit("MIRROR_ON", rng.choice(["TX_P12", "TX_P24"]), "TZ_P24", rng.choice(["TZ_P12", "TZ_P4"]))
        if rng.random() < 0.5:
            b.emit(rng.choice(["SC_SMALL", "SC_LONG"]))
        b.emit(rng.choice(["BOX", "OCTA", "PRISM"]))

    else:
        # Stealth Heavy Delta Striker
        b.mat(hull_mat).emit("SC_WIDE", "SC_BIG", "SC_BIG", "SC_LONG", "SC_LONG", "NOSE")
        b.emit("HOME").mat(wing_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P24", "TX_P12"]), rng.choice(["TZ_P12", "TZ_P4"]))
        b.emit("SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_LONG", "SC_LONG", "WING")
        # Twin vertical stabilizers
        b.emit("HOME").mat(trim_mat).emit("MIRROR_ON", rng.choice(["TX_P24", "TX_P12"]), rng.choice(["TY_P12", "TY_P24"]), "TZ_P24")
        b.emit("SC_NARROW", "SC_TALL", rng.choice(["SC_TALL", "SC_LONG"]), "FIN")
        # Cockpit
        b.emit("HOME").mat(canopy_mat).emit(rng.choice(["TY_P12", "TY_P24"]), rng.choice(["TZ_M4", "TZ_M12"]), "SC_LONG", rng.choice(["FIN", "PYRAMID", "NOSE"]))
        # Engine glow
        if rng.random() < 0.75:
            b.emit("HOME").mat(thrust_mat).emit("TZ_P24", rng.choice(["TZ_P12", "TZ_P4"]), rng.choice(["SC_WIDE", "SC_BIG"]), "SC_FLAT", rng.choice(["BOX", "OCTA"]))

    return b.finish()


# =============================================================================
# 1: MECH (Striker Gundam, Heavy Dreadnought, Recon Walker)
# =============================================================================

def gen_mech(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.42, 0.30, 0.28])[0]

    armor_mat = rng.choice([0, 0, 1, 2, 3])
    chest_mat = rng.choice([1, 2, 0, 5])
    if chest_mat == armor_mat:
        chest_mat = 1 if armor_mat != 1 else 2
    accent_mat = rng.choice([2, 5, 1, 0])
    frame_mat = rng.choice([3, 3, 1, 0])
    visor_mat = rng.choice([4, 4, 5])
    gold_mat = rng.choice([5, 5, 2, 4])

    if style == 0:
        # Heroic Striker Gundam Mecha (32..44 B)
        b.mat(armor_mat).emit("MIRROR_ON", rng.choice(["TX_P24", "TX_P12"]), "TY_M24", rng.choice(["TY_M12", "TY_M4"]))
        b.emit("SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["BOX", "PRISM"]))
        b.mat(accent_mat).emit("TY_M24", rng.choice(["SC_FLAT", "SC_WIDE"]), "SC_LONG", rng.choice(["BOX", "FIN"]))

        # Broad armored chest
        b.emit("HOME").mat(chest_mat).emit(rng.choice(["TY_P12", "TY_P24", "TY_P4"]), "SC_WIDE", "SC_WIDE", rng.choice(["SC_TALL", "SC_BIG"]), "SC_BIG", rng.choice(["BOX", "PRISM"]))

        # Connected head + glowing emerald visor
        b.emit("HOME").mat(armor_mat).emit("TY_P24", rng.choice(["TY_P12", "TY_P24"]), "SC_BIG", rng.choice(["BOX", "PYRAMID", "OCTA"]))
        b.mat(visor_mat).emit(rng.choice(["TZ_M12", "TZ_M4"]), "SC_FLAT", rng.choice(["BOX", "OCTA"]))
        if rng.random() < 0.5:
            b.mat(gold_mat).emit("TY_P12", "SC_WIDE", "SC_SHORT", "PYRAMID")

        # Connected shoulder pauldrons & arms (MIRROR_ON)
        b.emit("HOME").mat(accent_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_P24", "TY_P12"]))
        b.emit(rng.choice(["SC_BIG", "SC_WIDE"]), rng.choice(["FIN", "BOX", "PYRAMID"]))
        b.mat(frame_mat).emit("TY_M24", "SC_RESET", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["BOX", "PRISM"]))

    elif style == 1:
        # Heavy Assault Dreadnought (32..44 B)
        b.mat(frame_mat).emit("MIRROR_ON", rng.choice(["TX_P24", "TX_P12"]), "TY_M24", rng.choice(["TY_M12", "TY_M4"]))
        b.emit("SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["BOX", "PRISM"]))
        b.mat(armor_mat).emit("TY_M24", rng.choice(["SC_FLAT", "SC_WIDE"]), "SC_LONG", "BOX")
        # Massive chest + gold reactor core
        b.emit("HOME").mat(chest_mat).emit(rng.choice(["TY_P12", "TY_P4"]), "SC_WIDE", "SC_WIDE", "SC_BIG", "SC_BIG", rng.choice(["BOX", "PRISM"]))
        b.mat(gold_mat).emit(rng.choice(["TZ_M24", "TZ_M12"]), "SC_BIG", rng.choice(["OCTA", "BOX"]))
        # Head + visor
        b.emit("HOME").mat(armor_mat).emit("TY_P24", rng.choice(["TY_P12", "TY_P24"]), "SC_BIG", rng.choice(["PYRAMID", "BOX", "OCTA"]))
        b.mat(visor_mat).emit("TZ_M12", "SC_FLAT", "BOX")
        # Twin shoulder pods + forward blasters
        b.emit("HOME").mat(accent_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", rng.choice(["BOX", "FIN", "PYRAMID"]))
        b.mat(frame_mat).emit("TY_M24", rng.choice(["TZ_M24", "TZ_M12"]), "SC_LONG", "NOSE")

    else:
        # Agile Recon Mech with Swept Wing Pauldrons & Forearm Blasters (30..42 B)
        b.mat(armor_mat).emit("MIRROR_ON", rng.choice(["TX_P24", "TX_P12"]), "TY_M24", rng.choice(["TY_M12", "TY_M4"]))
        b.emit("SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "BOX"]))
        b.emit("HOME").mat(chest_mat).emit(rng.choice(["TY_P12", "TY_P4"]), "SC_WIDE", "SC_WIDE", rng.choice(["SC_TALL", "SC_BIG"]), "SC_BIG", rng.choice(["FIN", "BOX"]))
        b.emit("HOME").mat(armor_mat).emit("TY_P24", rng.choice(["TY_P12", "TY_P24"]), "SC_BIG", rng.choice(["OCTA", "BOX", "PYRAMID"]))
        b.mat(visor_mat).emit(rng.choice(["TZ_M12", "TZ_M4"]), "SC_FLAT", "BOX")
        b.emit("HOME").mat(accent_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_P24", "TY_P12"]), "SC_WIDE", "SC_WIDE", "SC_FLAT", "WING")
        b.mat(frame_mat).emit("TY_M24", rng.choice(["TZ_M24", "TZ_M12"]), "SC_RESET", "SC_LONG", rng.choice(["SC_LONG", "SC_BIG"]), "NOSE")

    return b.finish()


# =============================================================================
# 2: TOWER (Citadel Keep, Arcane Hex Spire, Sci-Fi Command Tower)
# =============================================================================

def gen_tower(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.40, 0.30, 0.30])[0]

    stone_mat = rng.choice([0, 0, 1, 5])
    trim_mat = rng.choice([1, 5, 3, 0, 2])
    if trim_mat == stone_mat:
        trim_mat = 1 if stone_mat != 1 else 3
    roof_mat = rng.choice([2, 2, 3, 1, 4, 5])
    beacon_mat = rng.choice([4, 3, 2, 0])

    if style == 0:
        # Grand Medieval Citadel Keep (huge combinatorial variety, 30..44 B!)
        b.mat(trim_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_WIDE"]), "SC_FLAT")
        if rng.random() < 0.35:
            b.emit("ROT_Y_45")
        b.emit(rng.choice(["PRISM", "BOX"]))

        # Towering central keep shaft
        b.emit("HOME").mat(stone_mat).emit(rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_TALL", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]))
        if rng.random() < 0.35:
            b.emit("ROT_Y_45")
        b.emit(rng.choice(["BOX", "PRISM"]))

        # 4 radial corner turrets OR flying buttresses (REP_4 + ROT_Y_90!)
        b.emit("HOME").mat(trim_mat).emit(rng.choice(["TX_P24", "TX_P12"]))
        if rng.random() < 0.5:
            b.emit("TY_M24", rng.choice(["TY_M12", "TY_M4"]), "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "REP_4", rng.choice(["FIN", "WING"]), "ROT_Y_90", "END_REP")
        else:
            b.emit(rng.choice(["TY_P12", "TY_P4", "TY_M4"]), "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "REP_4", rng.choice(["BOX", "PYRAMID", "OCTA"]), "ROT_Y_90", "END_REP")

        # Crown parapet + tall crimson spire
        b.emit("HOME").mat(stone_mat).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["BOX", "PRISM"]))
        b.mat(roof_mat).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_RESET", "SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")

        if rng.random() < 0.6 and len(b.ops) <= 40:
            b.mat(beacon_mat).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_RESET", rng.choice(["OCTA", "PYRAMID"]))

    elif style == 1:
        # Stepped Arcane Hexagonal Spire (28..43 B!)
        b.mat(trim_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), "SC_BIG", "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["PRISM", "BOX", "OCTA"]))
        b.emit("HOME").mat(stone_mat).emit(rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "BOX"]))
        b.emit("HOME").mat(rng.choice([3, 4, trim_mat])).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["PRISM", "OCTA"]))
        b.emit("HOME").mat(roof_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PYRAMID", "OCTA"]))
        # 4 or 6 radial glowing spirelets around upper tier!
        b.emit("HOME").mat(beacon_mat).emit("TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_P24", "TY_P12"]))
        if rng.random() < 0.55:
            b.emit(rng.choice(["SC_TALL", "SC_BIG"]))
        if rng.random() < 0.65:
            b.emit("REP_4", rng.choice(["OCTA", "PYRAMID", "BOX"]), "ROT_Y_90", "END_REP")
        else:
            b.emit("REP_6", rng.choice(["OCTA", "PYRAMID"]), "ROT_Y_60", "END_REP")

    else:
        # Sci-Fi Command Citadel with Cantilevered Observation Deck (30..44 B!)
        b.mat(trim_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["BOX", "PRISM"]))
        b.emit("HOME").mat(stone_mat).emit(rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_TALL", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["BOX", "PRISM"]))
        # Wide observation deck + glowing cyan deck ring
        b.emit("HOME").mat(rng.choice([3, trim_mat])).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["PRISM", "BOX"]))
        b.mat(beacon_mat).emit(rng.choice(["TY_P12", "TY_P4"]), "SC_BIG", "SC_FLAT", rng.choice(["PRISM", "OCTA"]))
        # 4 radial comms fins
        b.emit("HOME").mat(roof_mat).emit("TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_P24", "TY_P12"]), "SC_WIDE", "SC_FLAT")
        b.emit("REP_4", rng.choice(["WING", "FIN", "BOX"]), "ROT_Y_90", "END_REP")
        # Roof spire
        b.emit("HOME").mat(roof_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")

    return b.finish()


# =============================================================================
# 3: SATELLITE (Solar Orbiter, Parabolic Relay Probe, Cross Orbital Station)
# =============================================================================

def gen_satellite(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.40, 0.30, 0.30])[0]

    bus_mat = rng.choice([0, 0, 1, 3])
    sec_mat = rng.choice([1, 0, 3, 4])
    if sec_mat == bus_mat:
        sec_mat = 1 if bus_mat != 1 else 0
    solar_mat = rng.choice([2, 2, 2, 4])
    dish_mat = rng.choice([3, 1, 0, 5])
    sensor_mat = rng.choice([4, 5, 0, 1])

    if style == 0:
        # Deep-Space Solar Orbiter (30..44 B)
        b.mat(bus_mat).emit("SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_TALL"]), rng.choice(["PRISM", "BOX", "OCTA"]))
        b.emit("HOME").mat(sec_mat).emit("TY_P24", rng.choice(["TY_P12", "TY_P4"]), rng.choice(["SC_BIG", "SC_WIDE"]), rng.choice(["BOX", "PRISM"]))
        b.mat(sensor_mat).emit(rng.choice(["TY_P24", "TY_P12"]), rng.choice(["OCTA", "PYRAMID", "BOX"]))

        # Parabolic copper dish
        b.emit("HOME").mat(dish_mat)
        if rng.random() < 0.55:
            b.emit("TZ_M24", rng.choice(["TZ_M12", "TZ_M4"]), "SC_BIG", "SC_BIG", "SC_SHORT", "NOSE")
        else:
            b.emit("TY_M24", rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["OCTA", "PYRAMID"]))

        # Twin truss booms + wide photovoltaic solar wings (MIRROR_ON)
        b.emit("HOME").mat(sec_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), "SC_WIDE", "SC_FLAT", "SC_SHORT", "BOX")
        b.mat(solar_mat).emit("TX_P24", rng.choice(["TX_P24", "TX_P12"]), "SC_RESET", "SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_FLAT", rng.choice(["SC_LONG", "SC_BIG"]), rng.choice(["BOX", "WING"]))

    elif style == 1:
        # Voyager / Parabolic Relay Probe (28..42 B)
        b.mat(bus_mat).emit(rng.choice(["TY_M24", "TY_M12"]), "SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_TALL"]), rng.choice(["PRISM", "BOX"]))
        # Huge wide top copper dish
        b.emit("HOME").mat(dish_mat).emit(rng.choice(["TY_P12", "TY_P24"]), "SC_BIG", "SC_BIG", "SC_BIG", "SC_BIG", "SC_FLAT", "SC_FLAT", rng.choice(["OCTA", "PRISM"]))
        # Feed horn mast + sensor
        b.mat(sec_mat).emit(rng.choice(["TY_P24", "TY_P12"]), "SC_RESET", "SC_NARROW", "SC_SHORT", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")
        b.mat(sensor_mat).emit(rng.choice(["TY_P24", "TY_P12"]), rng.choice(["OCTA", "BOX", "PYRAMID"]))
        # Twin wide solar paddles (MIRROR_ON)
        b.emit("HOME").mat(solar_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P24", "TX_P12"]), rng.choice(["TY_M24", "TY_M12", "TY_M4"]))
        b.emit("SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_FLAT", rng.choice(["SC_LONG", "SC_BIG"]), rng.choice(["BOX", "WING"]))

    else:
        # 4-Wing Cross Orbital Research Station (REP_4, 28..42 B)
        b.mat(sec_mat).emit("SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "BOX"]))
        b.emit("HOME").mat(bus_mat).emit("SC_BIG", "SC_BIG", rng.choice(["SC_FLAT", "SC_WIDE"]), rng.choice(["BOX", "PRISM", "OCTA"]))
        # 4 radial solar wings!
        b.emit("HOME").mat(solar_mat).emit("TX_P24", rng.choice(["TX_P24", "TX_P12"]), "SC_WIDE", "SC_WIDE", "SC_WIDE", "SC_FLAT", "SC_FLAT", rng.choice(["SC_LONG", "SC_BIG"]))
        b.emit("REP_4", rng.choice(["BOX", "WING", "FIN"]), "ROT_Y_90", "END_REP")
        # Top & bottom docking domes
        b.emit("HOME").mat(sensor_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", rng.choice(["OCTA", "PYRAMID", "BOX"]))
        b.emit("HOME").mat(dish_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), "SC_BIG", rng.choice(["PYRAMID", "OCTA", "PRISM"]))

    return b.finish()


# =============================================================================
# 4: CRYSTAL (Hero Crystal Cluster, Radiant Star Geode, Floating Monolith)
# =============================================================================

def gen_crystal(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.40, 0.30, 0.30])[0]

    hero_mat = rng.choice([0, 1, 2, 0, 5])
    ring_mat = rng.choice([1, 2, 0, 5, 3])
    if ring_mat == hero_mat:
        ring_mat = (hero_mat + 1) % 3
    core_mat = rng.choice([3, 5, 0, 2, 1])
    base_mat = rng.choice([4, 4, 1, 3])

    if style == 0:
        # Towering Hero Crystal Cluster on Obsidian Base (28..42 B)
        b.mat(base_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_WIDE"]), "SC_FLAT")
        b.emit(rng.choice(["PRISM", "OCTA", "BOX"]))

        # Tall central crystal obelisk
        b.emit("HOME").mat(hero_mat).emit(rng.choice(["TY_P12", "TY_P4", "TY_M4"]), "SC_BIG", "SC_BIG", "SC_TALL", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["OCTA", "PYRAMID"]))

        # Radial ring of secondary shards (REP_4 or REP_6!)
        b.emit("HOME").mat(ring_mat).emit("TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_M12", "TY_M24", "TY_M4"]))
        b.emit("SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]))
        if rng.random() < 0.5:
            b.emit("REP_4", rng.choice(["OCTA", "PYRAMID"]), "ROT_Y_90", "END_REP")
        else:
            b.emit("REP_6", rng.choice(["OCTA", "PYRAMID"]), "ROT_Y_60", "END_REP")

        # Floating glowing crown diamond
        if rng.random() < 0.75:
            b.emit("HOME").mat(core_mat).emit("TY_P24", "TY_P24", rng.choice(["TY_P24", "TY_P12"]), rng.choice(["SC_BIG", "SC_TALL"]), rng.choice(["OCTA", "PYRAMID"]))

    elif style == 1:
        # Radiant 3D Star Geode (24..38 B)
        b.mat(core_mat).emit("SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_TALL"]), rng.choice(["OCTA", "PRISM"]))
        b.emit("HOME").mat(hero_mat).emit("TZ_M24", rng.choice(["TZ_M24", "TZ_M12"]), rng.choice(["SC_BIG", "SC_TALL"]), "SC_LONG", "SC_LONG", rng.choice(["SC_LONG", "SC_BIG"]))
        if rng.random() < 0.6:
            b.emit("REP_6", rng.choice(["NOSE", "OCTA"]), "ROT_Y_60", "END_REP")
        else:
            b.emit("REP_4", rng.choice(["NOSE", "OCTA"]), "ROT_Y_90", "END_REP")
        b.emit("HOME").mat(ring_mat).emit("SC_BIG", "SC_TALL", "SC_TALL", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "OCTA")
        if rng.random() < 0.65:
            b.emit("HOME").mat(base_mat).emit("TY_M24", rng.choice(["TY_M24", "TY_M12"]), "SC_BIG", "SC_FLAT", rng.choice(["OCTA", "PRISM"]))

    else:
        # Floating Arcane Diamond Monolith + Orbiting Crystal Satellites (30..43 B)
        b.mat(hero_mat).emit("SC_BIG", "SC_BIG", "SC_TALL", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "OCTA")
        b.emit("HOME").mat(core_mat).emit("SC_BIG", "SC_BIG", rng.choice(["SC_BIG", "SC_WIDE"]), "SC_FLAT", rng.choice(["OCTA", "PRISM"]))
        b.emit("HOME").mat(ring_mat).emit("TX_P24", rng.choice(["TX_P24", "TX_P12"]), rng.choice(["TY_P4", "TY_M4", "SC_BIG"]), "SC_TALL", "SC_TALL")
        if rng.random() < 0.55:
            b.emit("REP_4", rng.choice(["OCTA", "PYRAMID"]), "ROT_Y_90", "END_REP")
        else:
            b.emit("REP_6", rng.choice(["OCTA", "PYRAMID"]), "ROT_Y_60", "END_REP")
        b.emit("HOME").mat(rng.choice([5, core_mat])).emit("TY_P24", "TY_P24", rng.choice(["TY_P12", "TY_P4"]), "SC_BIG", rng.choice(["PYRAMID", "OCTA"]))
        b.emit("HOME").mat(base_mat).emit("TY_M24", "TY_M24", rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", rng.choice(["OCTA", "PYRAMID"]))

    return b.finish()


# =============================================================================
# 5: ROCKET (Classic Saturn Multi-Stage, Heavy Twin-Booster, Retro Needle)
# =============================================================================

def gen_rocket(rng: random.Random) -> List[int]:
    b = ProgBuilder()
    style = rng.choices([0, 1, 2], weights=[0.42, 0.30, 0.28])[0]

    # MAT_0 white hull, MAT_1 crimson, MAT_2 steel, MAT_3 dark nozzle, MAT_4 cyan porthole, MAT_5 plasma
    hull_mat = rng.choice([0, 0, 0, 2])
    fin_mat = rng.choice([1, 1, 1, 2, 3])
    if fin_mat == hull_mat:
        fin_mat = 1
    band_mat = rng.choice([2, 1, 3, 4])
    window_mat = rng.choice([4, 4, 3, 2])
    flame_mat = 5

    if style == 0:
        # Classic Multi-Stage Saturn Rocket (30..44 B)
        b.mat(hull_mat).emit(rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", "SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "PRISM", "BOX"]))
        if rng.random() < 0.5:
            b.emit("HOME").mat(band_mat).emit(rng.choice(["TY_P12", "TY_P4", "TY_M4"]), "SC_BIG", "SC_BIG", "SC_FLAT", rng.choice(["PRISM", "BOX"]))
        else:
            b.emit("HOME").mat(window_mat).emit(rng.choice(["TY_P24", "TY_P12", "TY_P4"]), "TZ_M24", "SC_SHORT", rng.choice(["OCTA", "BOX"]))
        # Sleek crimson nose cone
        b.emit("HOME").mat(fin_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")
        # 4 or 6 radial swept tail fins!
        b.emit("HOME").mat(fin_mat).emit("TX_P24", rng.choice(["TY_M24", "TY_M12"]), rng.choice(["TY_M12", "TY_M4"]), rng.choice(["SC_WIDE", "SC_BIG"]), "SC_TALL", "SC_SHORT")
        if rng.random() < 0.65:
            b.emit("REP_4", rng.choice(["WING", "FIN"]), "ROT_Y_90", "END_REP")
        else:
            b.emit("REP_6", rng.choice(["WING", "FIN"]), "ROT_Y_60", "END_REP")
        # Plasma exhaust plume
        b.emit("HOME").mat(flame_mat).emit("TY_M24", "TY_M24", rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["OCTA", "PYRAMID"]))

    elif style == 1:
        # Heavy-Lift Twin-Booster Rocket (Falcon Heavy style, 32..44 B)
        b.mat(hull_mat).emit("SC_BIG", "SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "PRISM", "BOX"]))
        b.emit("HOME").mat(fin_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")
        # Twin side boosters (MIRROR_ON!)
        b.emit("HOME").mat(band_mat).emit("MIRROR_ON", "TX_P24", rng.choice(["TX_P12", "TX_P4"]), rng.choice(["TY_M24", "TY_M12"]), "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["PRISM", "BOX"]))
        b.mat(fin_mat).emit("TY_P24", rng.choice(["TY_P12", "TY_P4"]), "SC_RESET", "SC_TALL", "PYRAMID")
        # Twin + center plasma exhaust flames!
        b.mat(flame_mat).emit("TY_M24", "TY_M24", rng.choice(["TY_M24", "TY_M12"]), rng.choice(["OCTA", "PYRAMID"]))
        b.emit("HOME").mat(flame_mat).emit("TY_M24", "TY_M24", rng.choice(["SC_BIG", "SC_WIDE"]), "SC_TALL", rng.choice(["OCTA", "PYRAMID"]))

    else:
        # Retro Sci-Fi Needle Rocket (30..43 B)
        b.mat(hull_mat).emit("SC_BIG", "SC_BIG", "SC_TALL", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["OCTA", "PRISM"]))
        b.emit("HOME").mat(fin_mat).emit("TY_P24", rng.choice(["TY_P24", "TY_P12"]), "SC_BIG", "SC_TALL", rng.choice(["SC_TALL", "SC_BIG"]), "PYRAMID")
        b.emit("HOME").mat(window_mat).emit(rng.choice(["TY_P12", "TY_P4"]), "TZ_M24", "SC_SHORT", rng.choice(["OCTA", "BOX"]))
        # 4 or 6 wide swept tail fins
        b.emit("HOME").mat(fin_mat).emit("TX_P24", "TY_M24", rng.choice(["TY_M12", "TY_M4"]), rng.choice(["SC_WIDE", "SC_BIG"]), "SC_TALL", "SC_SHORT")
        if rng.random() < 0.7:
            b.emit("REP_4", rng.choice(["WING", "FIN"]), "ROT_Y_90", "END_REP")
        else:
            b.emit("REP_6", "WING", "ROT_Y_60", "END_REP")
        # Plasma flame
        b.emit("HOME").mat(flame_mat).emit("TY_M24", "TY_M24", rng.choice(["TY_M12", "TY_M4"]), "SC_BIG", rng.choice(["SC_TALL", "SC_BIG"]), rng.choice(["OCTA", "PYRAMID"]))

    return b.finish()


GENERATORS = (
    gen_starfighter,
    gen_mech,
    gen_tower,
    gen_satellite,
    gen_crystal,
    gen_rocket,
)
assert len(GENERATORS) == N_PROMPTS


# =============================================================================
# Quality Gate & Multi-Angle Visual Contact Sheet
# =============================================================================

def evaluate_model_3d(prog: Sequence[int]) -> Tuple[bool, str, Dict[str, object]]:
    ok_struct, reason = check_bytecode_structure(prog)
    if not ok_struct:
        return False, reason, {}

    mesh = compile_mesh(prog)
    if len(mesh.verts) < 16 or len(mesh.tris) < 20:
        return False, "too_few_tris", {}
    if mesh.prims_skipped > 0:
        return False, "exceeded_cap", {}

    r0 = render_mesh(mesh, yaw_idx=24, pitch_idx=18, cam_dist=DEFAULT_CAM_DIST)
    r1 = render_mesh(mesh, yaw_idx=96, pitch_idx=20, cam_dist=DEFAULT_CAM_DIST)

    non_bg0 = sum(1 for px in r0.fb if px != 0)
    non_bg1 = sum(1 for px in r1.fb if px != 0)
    if non_bg0 < 750 or non_bg1 < 550:
        return False, "too_small", {}
    if non_bg0 > 14500 or non_bg1 > 14500:
        return False, "too_large", {}

    mats_used = {(px - 32) >> 4 for px in r0.fb if px >= 32}
    if len(mats_used) < 3:
        return False, "low_material_diversity", {}

    return True, "ok", {
        "n_verts": len(mesh.verts),
        "n_tris": len(mesh.tris),
        "vm_steps": mesh.vm_steps,
        "non_bg0": non_bg0,
        "visible_tris0": r0.visible_tris,
        "mats_used": len(mats_used),
        "fb_sha256": r0.fb_sha256(),
    }


def render_contact_sheet(
    samples_per_prompt: Sequence[Sequence[Tuple[str, Sequence[int]]]],
    out_path: Path,
    angles: Sequence[Tuple[int, int]] = ((24, 18), (92, 22), (168, 16)),
) -> None:
    bg_colors, palettes = build_palettes()
    scale = 2
    tile_w = CANVAS_W * scale
    tile_h = CANVAS_H * scale
    n_cols = len(samples_per_prompt[0])
    pad = 8
    header_h = 26
    label_h = 20

    sheet_w = pad + n_cols * (tile_w + pad)
    sheet_h = header_h + N_PROMPTS * (tile_h + label_h + pad) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (10, 12, 22))
    draw = ImageDraw.Draw(sheet)
    draw.text((pad, 6), "SNES + SuperFX M3D1 v1 - AI 3D Star-Fox Mesh Coder Gallery (Pure-Integer Ref)", fill=(235, 240, 255))

    for p_id in range(N_PROMPTS):
        y0 = header_h + p_id * (tile_h + label_h + pad)
        for col_idx, (label, prog) in enumerate(samples_per_prompt[p_id]):
            x0 = pad + col_idx * (tile_w + pad)
            yaw, pitch = angles[col_idx % len(angles)]
            mesh = compile_mesh(prog)
            r = render_mesh(mesh, yaw_idx=yaw, pitch_idx=pitch, cam_dist=DEFAULT_CAM_DIST)
            img = fb_to_rgb_image(r.fb, bg_colors[p_id], palettes[p_id]).resize(
                (tile_w, tile_h), Image.Resampling.NEAREST
            )
            sheet.paste(img, (x0, y0))
            draw.rectangle([x0 - 1, y0 - 1, x0 + tile_w, y0 + tile_h], outline=(60, 72, 104))
            caption = f"{PROMPT_NAMES[p_id]} {label} ({len(prog)}B, {len(mesh.tris)}T)"
            draw.text((x0 + 2, y0 + tile_h + 3), caption, fill=(200, 215, 245))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def generate_corpus(n_per_prompt: int = 3200, seed: int = 42, out_path: Path | None = None) -> Dict[str, object]:
    rng = random.Random(seed)
    records: List[Dict[str, object]] = []
    stats: Dict[str, Dict[str, object]] = {}

    for p_id in range(N_PROMPTS):
        gen_fn = GENERATORS[p_id]
        accepted: List[List[int]] = []
        unique_progs = set()
        attempts = 0
        rejects: Dict[str, int] = {}
        lens: List[int] = []
        tris_list: List[int] = []

        while len(accepted) < n_per_prompt:
            attempts += 1
            if attempts > n_per_prompt * 25:
                raise RuntimeError(f"Too many rejects for {PROMPT_NAMES[p_id]}: {rejects}")
            prog = gen_fn(rng)
            if len(prog) > 46:
                rejects["over_46"] = rejects.get("over_46", 0) + 1
                continue
            key = tuple(prog)
            if key in unique_progs:
                rejects["dup"] = rejects.get("dup", 0) + 1
                continue
            ok, reason, meta = evaluate_model_3d(prog)
            if not ok:
                rejects[reason] = rejects.get(reason, 0) + 1
                continue
            unique_progs.add(key)
            accepted.append(prog)
            lens.append(len(prog))
            tris_list.append(int(meta["n_tris"]))
            records.append({"prompt_id": p_id, "prog": prog})

        stats[PROMPT_NAMES[p_id]] = {
            "count": len(accepted),
            "unique": len(unique_progs),
            "accept_pct": round(100.0 * len(accepted) / attempts, 1),
            "avg_len": round(sum(lens) / len(lens), 1),
            "max_len": max(lens),
            "avg_tris": round(sum(tris_list) / len(tris_list), 1),
            "max_tris": max(tris_list),
            "rejects": rejects,
        }

    rng.shuffle(records)
    payload: Dict[str, object] = {
        "n_records": len(records),
        "stats": stats,
        "records": records,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload))
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 19,200 100%-unique M3D1 v1 procedural 3D corpus")
    parser.add_argument("--n-per-prompt", type=int, default=3200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    args = parser.parse_args()

    out_json = args.out_dir / "corpus.json"
    payload = generate_corpus(n_per_prompt=args.n_per_prompt, seed=args.seed, out_path=out_json)
    print(f"[gen_corpus] Generated {payload['n_records']} 100%-unique records -> {out_json}")
    for name, st in payload["stats"].items():
        print(
            f"  {name:11s}: n={st['count']} uniq={st['unique']:4d} accept={st['accept_pct']:5.1f}% "
            f"avg_len={st['avg_len']:4.1f}B (max={st['max_len']}) avg_tris={st['avg_tris']:5.1f} "
            f"max_tris={st['max_tris']:3d} rejects={st['rejects']}"
        )


if __name__ == "__main__":
    main()
