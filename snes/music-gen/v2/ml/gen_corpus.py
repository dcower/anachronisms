"""Music-Theory-Grounded 5-Track 16-Bar Macro-Arc SNES Symphony Corpus Generator (SMUS v2).

Generates moving, catchy, Chrono Trigger / FF6 / Zelda-grade 16-bar compositions
following a real macro song arc across all 8 SNES musical worlds:
  INTRO(2) -> VERSE(4) -> CHORUS(4) -> VERSE(2) -> BRIDGE(2) -> CHORUS(2)

Key v2 Craft Upgrades:
  - Lush voiced JRPG harmony (Cadd9, Dm7, Em7, Fmaj7, Am7, G/B descending bass,
    borrowed Fm nostalgic bridges, Esus4->E tension resolutions).
  - True 2-bar motivic singing melodies with generous sustained notes & breathing
    rests, call-and-response variation, upper-octave Chorus lift, and poignant
    Bridge phrasing.
  - Beat-aligned 16th-note LEAD_EXPR (VIBRATO on sustained tones, GRACE_RUN on
    leaping pickups, SLIDE_SWELL on expressive climax entries).
  - Smooth voice-led Basslines with scale-locked passing tones on beat 4 leading
    cleanly into the next bar's root (C->B->A, G->F#->E, A->G->F).
  - Section-responsive Live AI BRR Vocal Choir / Formant Timbre orchestration
    (intimate OOH/FLUTE pads in Intro/Bridge -> soaring CHOIR_AAH/EEH/OHH/BRASS
    counter-melodies & cathedral swells in Chorus!).
  - Dramatic macro-arc energy contrast (PP/MP Intro & Bridge vs FF Chorus) plus
    all 56 ordered mid-song style-transition pairs at section boundaries.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ref_music import (
    AI_TIMBRE_ID,
    AI_VOICE_ROLE_ID,
    ARC_LEN,
    ARP_BASE,
    ARP_ID,
    BASS_HOLD,
    BASS_MIDI_MIN,
    BASS_N_NOTES,
    BASS_NOTE_BASE,
    BASS_REST,
    CHORD_BASE,
    CHORD_FULL_PCS,
    CHORD_ID,
    CHORD_ROOT_PC,
    DRUM_BASE,
    DRUM_ID,
    DYN_BASE,
    EXPR_BASE,
    EXPR_ID,
    LEAD_HOLD,
    LEAD_MIDI_MIN,
    LEAD_N_NOTES,
    LEAD_NOTE_BASE,
    LEAD_REST,
    N_STYLES,
    SONG_ARC_POS,
    SONG_ARC_SECTION,
    STYLE_SPECS,
    TIMBRE_BASE,
    TOKENS_PER_BAR,
    VOICEROLE_BASE,
    evaluate_stream,
)

C = CHORD_ID
A = ARP_ID
D = DRUM_ID
T = AI_TIMBRE_ID
R = AI_VOICE_ROLE_ID
E = EXPR_ID

BASS_MIDI_MAX = BASS_MIDI_MIN + BASS_N_NOTES - 1  # 53 (F3)
LEAD_MIDI_MAX = LEAD_MIDI_MIN + LEAD_N_NOTES - 1  # 84 (C6)

# =============================================================================
# Section-Specific Lush JRPG Progressions per Style
#   - intro_2:  2-bar atmospheric setup progressions
#   - verse_4:  4-bar storytelling verse progressions (also slice [0:2] for Verse 2)
#   - chorus_4: 4-bar soaring heroic/emotional chorus progressions (slice [2:4] for Final Chorus)
#   - bridge_2: 2-bar contrasting emotional bridge progressions
# =============================================================================

STYLE_PROGS: Dict[int, Dict[str, List[Tuple[Tuple[int, int], ...]]]] = {
    # 0: OVERWORLD (C Major heroic JRPG adventure)
    0: {
        "intro_2": [
            ((C["Cadd9"], C["Cadd9"]), (C["Fmaj7"], C["G"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["G"])),
            ((C["Fmaj7"], C["Fmaj7"]), (C["Cadd9"], C["G"])),
        ],
        "verse_4": [
            ((C["Cadd9"], C["Cadd9"]), (C["G/B"], C["G/B"]), (C["Am7"], C["Am7"]), (C["Fmaj7"], C["G"])),
            ((C["Cadd9"], C["Cadd9"]), (C["Em7"], C["Em7"]), (C["Fmaj7"], C["Fmaj7"]), (C["Dm7"], C["G"])),
            ((C["Am7"], C["Am7"]), (C["Fmaj7"], C["Fmaj7"]), (C["Cadd9"], C["G/B"]), (C["Dm7"], C["G"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["Em7"]), (C["Fmaj7"], C["Cadd9"]), (C["Dm7"], C["G"])),
        ],
        "chorus_4": [
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"]), (C["Em7"], C["Am7"]), (C["Dm7"], C["G"])),  # Royal Road!
            ((C["Cadd9"], C["G"]), (C["Am7"], C["Fmaj7"]), (C["Cadd9"], C["G/B"]), (C["Fmaj7"], C["G"])),
            ((C["Fmaj7"], C["G"]), (C["Cadd9"], C["Am7"]), (C["Fmaj7"], C["G"]), (C["Cadd9"], C["G"])),
            ((C["Cadd9"], C["Cadd9"]), (C["Bb"], C["Bb"]), (C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"])),
        ],
        "bridge_2": [
            ((C["Dm7"], C["Em7"]), (C["Fmaj7"], C["G"])),
            ((C["Fmaj7"], C["Fm"]), (C["Cadd9"], C["G"])),   # Nostalgic borrowed iv!
            ((C["Am7"], C["Em7"]), (C["Fmaj7"], C["G"])),
        ],
    },
    # 1: BOSS (A Minor / Phrygian / Harmonic Minor fierce symphony)
    1: {
        "intro_2": [
            ((C["Am7"], C["Am7"]), (C["Esus4"], C["E"])),
            ((C["Am7"], C["Bb"]), (C["Am7"], C["E"])),
            ((C["Dm7"], C["Am7"]), (C["Esus4"], C["E"])),
        ],
        "verse_4": [
            ((C["Am7"], C["Am7"]), (C["G"], C["G"]), (C["Fmaj7"], C["Fmaj7"]), (C["Esus4"], C["E"])),
            ((C["Am7"], C["Am7"]), (C["Bb"], C["Bb"]), (C["Am7"], C["G"]), (C["Fmaj7"], C["E"])),
            ((C["Am7"], C["G"]), (C["Fmaj7"], C["E"]), (C["Dm7"], C["Am7"]), (C["Bb"], C["E"])),
            ((C["Dm7"], C["Dm7"]), (C["Am7"], C["Am7"]), (C["Bb"], C["Fmaj7"]), (C["Esus4"], C["E"])),
        ],
        "chorus_4": [
            ((C["Fmaj7"], C["G"]), (C["Am7"], C["Am7"]), (C["Dm7"], C["Fmaj7"]), (C["Esus4"], C["E"])),
            ((C["Am7"], C["G"]), (C["Fmaj7"], C["G"]), (C["Am7"], C["Bb"]), (C["Esus4"], C["E"])),
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"]), (C["Am7"], C["G"]), (C["Fmaj7"], C["E"])),
        ],
        "bridge_2": [
            ((C["Dm7"], C["Fm"]), (C["Am7"], C["E"])),
            ((C["Bb"], C["Fmaj7"]), (C["Esus4"], C["E"])),
            ((C["Fmaj7"], C["Dm7"]), (C["Esus4"], C["E"])),
        ],
    },
    # 2: WATER (D Dorian aquatic wonder — Chrono Trigger / DKC Aquatic Ambience!)
    2: {
        "intro_2": [
            ((C["Dm7"], C["Dm7"]), (C["Cadd9"], C["G"])),
            ((C["Dm7"], C["Am7"]), (C["G"], C["Dm7"])),
            ((C["Fmaj7"], C["Cadd9"]), (C["Dm7"], C["G"])),
        ],
        "verse_4": [
            ((C["Dm7"], C["Dm7"]), (C["Cadd9"], C["Cadd9"]), (C["G"], C["G"]), (C["Dm7"], C["Am7"])),
            ((C["Dm7"], C["Dm7"]), (C["Fmaj7"], C["Fmaj7"]), (C["Cadd9"], C["G/B"]), (C["Am7"], C["G"])),
            ((C["Dm7"], C["Cadd9"]), (C["G"], C["G"]), (C["Fmaj7"], C["Em7"]), (C["Dm7"], C["Am7"])),
            ((C["Dm7"], C["Dm7"]), (C["Am7"], C["Am7"]), (C["G"], C["G"]), (C["Cadd9"], C["G"])),
        ],
        "chorus_4": [
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"]), (C["Am7"], C["G"]), (C["Dm7"], C["Cadd9"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["G"]), (C["Fmaj7"], C["G"]), (C["Dm7"], C["G"])),
            ((C["Fmaj7"], C["G"]), (C["Cadd9"], C["Am7"]), (C["Dm7"], C["Em7"]), (C["Fmaj7"], C["G"])),
        ],
        "bridge_2": [
            ((C["Em7"], C["Fmaj7"]), (C["G"], C["Am7"])),
            ((C["Am7"], C["G"]), (C["Fmaj7"], C["Cadd9"])),
            ((C["Cadd9"], C["Em7"]), (C["Dm7"], C["G"])),
        ],
    },
    # 3: STARLIGHT (F Lydian celestial wonder — Zeal Palace / Corridors of Time vibe!)
    3: {
        "intro_2": [
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"])),
            ((C["Fmaj7"], C["Em7"]), (C["Dm7"], C["Cadd9"])),
            ((C["Fmaj7"], C["Cadd9"]), (C["G"], C["Am7"])),
        ],
        "verse_4": [
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"]), (C["Am7"], C["Am7"]), (C["Cadd9"], C["G"])),
            ((C["Fmaj7"], C["Fmaj7"]), (C["Em7"], C["Em7"]), (C["Dm7"], C["Dm7"]), (C["Cadd9"], C["G"])),
            ((C["Fmaj7"], C["G"]), (C["Am7"], C["G"]), (C["Fmaj7"], C["Em7"]), (C["Dm7"], C["G"])),
            ((C["Fmaj7"], C["Cadd9"]), (C["G/B"], C["Am7"]), (C["Fmaj7"], C["Em7"]), (C["Dm7"], C["G"])),
        ],
        "chorus_4": [
            ((C["Fmaj7"], C["G"]), (C["Em7"], C["Am7"]), (C["Fmaj7"], C["G"]), (C["Cadd9"], C["G"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["Em7"]), (C["Fmaj7"], C["G"]), (C["Am7"], C["G"])),
            ((C["Fmaj7"], C["Fmaj7"]), (C["G"], C["G"]), (C["Cadd9"], C["Am7"]), (C["Fmaj7"], C["G"])),
        ],
        "bridge_2": [
            ((C["Dm7"], C["Em7"]), (C["Fmaj7"], C["G"])),
            ((C["Am7"], C["Em7"]), (C["Fmaj7"], C["Cadd9"])),
            ((C["Em7"], C["Am7"]), (C["Dm7"], C["G"])),
        ],
    },
    # 4: DUNGEON (A Harmonic Minor / Gothic Cathedral Organ + Choir)
    4: {
        "intro_2": [
            ((C["Am7"], C["Am7"]), (C["Fm"], C["E"])),
            ((C["Am7"], C["Dm7"]), (C["Esus4"], C["E"])),
            ((C["Cm"], C["Ab"]), (C["Fm"], C["G"])),
        ],
        "verse_4": [
            ((C["Am7"], C["Am7"]), (C["Fm"], C["Fm"]), (C["Am7"], C["Am7"]), (C["Esus4"], C["E"])),
            ((C["Am7"], C["Am7"]), (C["Dm7"], C["Dm7"]), (C["Fm"], C["Fm"]), (C["E"], C["E"])),
            ((C["Cm"], C["Cm"]), (C["Ab"], C["Ab"]), (C["Fm"], C["Fm"]), (C["G"], C["G"])),
            ((C["Am7"], C["Dm7"]), (C["Fm"], C["E"]), (C["Am7"], C["Bb"]), (C["Esus4"], C["E"])),
        ],
        "chorus_4": [
            ((C["Am7"], C["G"]), (C["Fm"], C["E"]), (C["Dm7"], C["Bb"]), (C["Esus4"], C["E"])),
            ((C["Cm"], C["Ab"]), (C["Fm"], C["G"]), (C["Ab"], C["Bb"]), (C["Esus4"], C["E"])),
            ((C["Dm7"], C["Fm"]), (C["Am7"], C["G"]), (C["Bb"], C["Fm"]), (C["Esus4"], C["E"])),
        ],
        "bridge_2": [
            ((C["Ab"], C["Fm"]), (C["Cm"], C["G"])),
            ((C["Bb"], C["Am7"]), (C["Fm"], C["E"])),
            ((C["Dm7"], C["Fm"]), (C["Esus4"], C["E"])),
        ],
    },
    # 5: FOREST (G Major pastoral adventure — Kokiri / Guardia Forest!)
    5: {
        "intro_2": [
            ((C["G"], C["G"]), (C["Cadd9"], C["D"])),
            ((C["G"], C["D"]), (C["Em7"], C["D"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["D"])),
        ],
        "verse_4": [
            ((C["G"], C["G"]), (C["D"], C["D"]), (C["Em7"], C["Em7"]), (C["Cadd9"], C["D"])),
            ((C["G"], C["G"]), (C["Bm7"], C["Bm7"]), (C["Cadd9"], C["Cadd9"]), (C["Am7"], C["D"])),
            ((C["Em7"], C["Em7"]), (C["Cadd9"], C["Cadd9"]), (C["G"], C["G/B"]), (C["Am7"], C["D"])),
            ((C["G"], C["D"]), (C["Em7"], C["Bm7"]), (C["Cadd9"], C["G"]), (C["Am7"], C["D"])),
        ],
        "chorus_4": [
            ((C["Cadd9"], C["Cadd9"]), (C["D"], C["D"]), (C["Bm7"], C["Em7"]), (C["Am7"], C["D"])),  # Royal Road in G!
            ((C["G"], C["G/B"]), (C["Cadd9"], C["D"]), (C["Em7"], C["Cadd9"]), (C["Am7"], C["D"])),
            ((C["Cadd9"], C["D"]), (C["G"], C["Em7"]), (C["Cadd9"], C["D"]), (C["G"], C["D"])),
        ],
        "bridge_2": [
            ((C["Am7"], C["Bm7"]), (C["Cadd9"], C["D"])),
            ((C["Em7"], C["Bm7"]), (C["Cadd9"], C["D"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["D"])),
        ],
    },
    # 6: CYBER (E Minor neon synthwave action — Mega Man X!)
    6: {
        "intro_2": [
            ((C["Em7"], C["Em7"]), (C["Cadd9"], C["D"])),
            ((C["Em7"], C["D"]), (C["Cadd9"], C["Bm7"])),
            ((C["Em7"], C["G"]), (C["Cadd9"], C["D"])),
        ],
        "verse_4": [
            ((C["Em7"], C["Em7"]), (C["Cadd9"], C["Cadd9"]), (C["D"], C["D"]), (C["Em7"], C["D"])),
            ((C["Em7"], C["Em7"]), (C["D"], C["D"]), (C["Cadd9"], C["Cadd9"]), (C["Bm7"], C["D"])),
            ((C["Em7"], C["D"]), (C["Cadd9"], C["Bm7"]), (C["Am7"], C["Cadd9"]), (C["D"], C["Esus4"])),
            ((C["Em7"], C["G"]), (C["D"], C["Cadd9"]), (C["Am7"], C["Bm7"]), (C["Cadd9"], C["D"])),
        ],
        "chorus_4": [
            ((C["Cadd9"], C["D"]), (C["Em7"], C["G"]), (C["Cadd9"], C["D"]), (C["Em7"], C["D"])),
            ((C["Cadd9"], C["Cadd9"]), (C["D"], C["D"]), (C["Em7"], C["Em7"]), (C["G"], C["D"])),
            ((C["Em7"], C["G"]), (C["Cadd9"], C["D"]), (C["Am7"], C["Bm7"]), (C["Cadd9"], C["D"])),
        ],
        "bridge_2": [
            ((C["Am7"], C["Bm7"]), (C["Cadd9"], C["D"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["Esus4"])),
            ((C["G"], C["D"]), (C["Cadd9"], C["Bm7"])),
        ],
    },
    # 7: VICTORY (C Major + heroic Ab-Bb-C orchestral fanfare!)
    7: {
        "intro_2": [
            ((C["Cadd9"], C["G"]), (C["Fmaj7"], C["G"])),
            ((C["Ab"], C["Bb"]), (C["Cadd9"], C["G"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["G"])),
        ],
        "verse_4": [
            ((C["Cadd9"], C["Cadd9"]), (C["G"], C["G"]), (C["Am7"], C["Am7"]), (C["Fmaj7"], C["G"])),
            ((C["Cadd9"], C["G/B"]), (C["Am7"], C["Fmaj7"]), (C["Cadd9"], C["Dm7"]), (C["G"], C["G"])),
            ((C["Cadd9"], C["Cadd9"]), (C["Fmaj7"], C["Fmaj7"]), (C["Dm7"], C["G"]), (C["Cadd9"], C["G"])),
        ],
        "chorus_4": [
            ((C["Ab"], C["Ab"]), (C["Bb"], C["Bb"]), (C["Cadd9"], C["Cadd9"]), (C["Fmaj7"], C["G"])),  # Mario/FF Triumph!
            ((C["Fmaj7"], C["G"]), (C["Cadd9"], C["Am7"]), (C["Ab"], C["Bb"]), (C["Cadd9"], C["G"])),
            ((C["Cadd9"], C["D"]), (C["Fmaj7"], C["G"]), (C["Ab"], C["Bb"]), (C["Cadd9"], C["Cadd9"])),
        ],
        "bridge_2": [
            ((C["Fmaj7"], C["G"]), (C["Am7"], C["A"])),
            ((C["Dm7"], C["Fmaj7"]), (C["Ab"], C["Bb"])),
            ((C["Am7"], C["Fmaj7"]), (C["Dm7"], C["G"])),
        ],
    },
}

# Section-aware ARP palettes per style
STYLE_ARPS_BY_SEC: Dict[int, Dict[int, List[int]]] = {
    0: {0: [A["SWELL_PAD"], A["HARP_SWEEP"]], 1: [A["HARP_SWEEP"], A["WALTZ_SWAY"], A["COUNTER_PLUCK"]], 2: [A["HERO_COMP"], A["SHIMMER_16"], A["HARP_SWEEP"]], 3: [A["SWELL_PAD"], A["WAVE_SHIMMER"]]},
    1: {0: [A["SWELL_PAD"], A["GALLOP"]], 1: [A["GALLOP"], A["HERO_COMP"]], 2: [A["GALLOP"], A["SHIMMER_16"], A["HERO_COMP"]], 3: [A["SWELL_PAD"], A["COUNTER_PLUCK"]]},
    2: {0: [A["SWELL_PAD"], A["WAVE_SHIMMER"]], 1: [A["WAVE_SHIMMER"], A["WALTZ_SWAY"], A["HARP_SWEEP"]], 2: [A["SHIMMER_16"], A["WAVE_SHIMMER"], A["HARP_SWEEP"]], 3: [A["SWELL_PAD"], A["WALTZ_SWAY"]]},
    3: {0: [A["SWELL_PAD"], A["HARP_SWEEP"]], 1: [A["HARP_SWEEP"], A["WAVE_SHIMMER"]], 2: [A["SHIMMER_16"], A["HARP_SWEEP"], A["WAVE_SHIMMER"]], 3: [A["SWELL_PAD"], A["WAVE_SHIMMER"]]},
    4: {0: [A["SWELL_PAD"]], 1: [A["SWELL_PAD"], A["HARP_SWEEP"], A["WALTZ_SWAY"]], 2: [A["GALLOP"], A["HERO_COMP"], A["HARP_SWEEP"]], 3: [A["SWELL_PAD"], A["COUNTER_PLUCK"]]},
    5: {0: [A["WALTZ_SWAY"], A["HARP_SWEEP"]], 1: [A["WALTZ_SWAY"], A["COUNTER_PLUCK"], A["HARP_SWEEP"]], 2: [A["HARP_SWEEP"], A["SHIMMER_16"], A["HERO_COMP"]], 3: [A["SWELL_PAD"], A["WALTZ_SWAY"]]},
    6: {0: [A["SWELL_PAD"], A["COUNTER_PLUCK"]], 1: [A["GALLOP"], A["COUNTER_PLUCK"]], 2: [A["GALLOP"], A["SHIMMER_16"], A["HERO_COMP"]], 3: [A["SWELL_PAD"], A["WAVE_SHIMMER"]]},
    7: {0: [A["SWELL_PAD"], A["HARP_SWEEP"]], 1: [A["HERO_COMP"], A["HARP_SWEEP"]], 2: [A["HERO_COMP"], A["SHIMMER_16"], A["HARP_SWEEP"]], 3: [A["SWELL_PAD"], A["WALTZ_SWAY"]]},
}

# Style-authentic Live AI BRR Formant/Synth Timbres per section (Intro/Bridge vs Verse vs Chorus)
STYLE_AI_TIMBRES: Dict[int, Dict[int, List[int]]] = {
    0: {0: [T["CHOIR_OOH"], T["HOLLOW_FLUTE"]], 1: [T["CHOIR_OOH"], T["HOLLOW_FLUTE"]], 2: [T["CHOIR_AAH"], T["WARM_BRASS_SYN"], T["CHOIR_OHH"]], 3: [T["HOLLOW_FLUTE"], T["CHOIR_OOH"]]},
    1: {0: [T["CHOIR_OHH"], T["WARM_BRASS_SYN"]], 1: [T["CHOIR_OHH"], T["WARM_BRASS_SYN"]], 2: [T["CHOIR_AAH"], T["CHOIR_EEH"], T["WARM_BRASS_SYN"]], 3: [T["CHOIR_OOH"], T["CHOIR_OHH"]]},
    2: {0: [T["CHOIR_OOH"], T["GLASS_FM"]], 1: [T["CHOIR_OOH"], T["HOLLOW_FLUTE"]], 2: [T["CHOIR_OOH"], T["CHOIR_EEH"], T["GLASS_FM"]], 3: [T["HOLLOW_FLUTE"], T["GLASS_FM"]]},
    3: {0: [T["GLASS_FM"], T["CHOIR_OOH"]], 1: [T["CRYSTAL_ARP"], T["CHOIR_OOH"]], 2: [T["CHOIR_EEH"], T["CHOIR_AAH"], T["CRYSTAL_ARP"]], 3: [T["GLASS_FM"], T["CHOIR_OOH"]]},
    4: {0: [T["CHOIR_OHH"], T["CHOIR_OOH"]], 1: [T["CHOIR_OHH"], T["CHOIR_AAH"]], 2: [T["CHOIR_AAH"], T["CHOIR_OHH"], T["CHOIR_EEH"]], 3: [T["CHOIR_OOH"], T["HOLLOW_FLUTE"]]},
    5: {0: [T["HOLLOW_FLUTE"], T["CHOIR_OOH"]], 1: [T["HOLLOW_FLUTE"], T["CRYSTAL_ARP"]], 2: [T["CHOIR_AAH"], T["HOLLOW_FLUTE"], T["CHOIR_OOH"]], 3: [T["HOLLOW_FLUTE"], T["GLASS_FM"]]},
    6: {0: [T["GLASS_FM"], T["CRYSTAL_ARP"]], 1: [T["WARM_BRASS_SYN"], T["CRYSTAL_ARP"]], 2: [T["WARM_BRASS_SYN"], T["CHOIR_EEH"], T["CRYSTAL_ARP"]], 3: [T["GLASS_FM"], T["CHOIR_OOH"]]},
    7: {0: [T["WARM_BRASS_SYN"], T["CHOIR_OHH"]], 1: [T["WARM_BRASS_SYN"], T["CHOIR_AAH"]], 2: [T["CHOIR_AAH"], T["WARM_BRASS_SYN"], T["CHOIR_EEH"]], 3: [T["CHOIR_OOH"], T["HOLLOW_FLUTE"]]},
}

# Singable, lyrical 2-bar rhythmic skeletons (bar_a, bar_b) with real holds & breathing rests!
# 'N'=attack, 'H'=hold/sustain, 'R'=breathing rest
MOTIF_RHYTHMS_BY_STYLE: Dict[int, Dict[str, List[Tuple[str, str]]]] = {
    # Energetic JRPG adventure (Overworld / Forest / Victory)
    0: {
        "intro":  [("NHHHNHHR", "NHHNHRRR"), ("NHHNNHHR", "NHHHNHRR"), ("NHHHNHRR", "NHNNNHHR")],
        "verse":  [("NHNNNHHR", "NHNNNHHH"), ("NHHNNHNR", "NHNNNHHR"), ("NNHNNHHR", "NHNHNHHR"), ("NHHHNNHR", "NHNNNHHR")],
        "chorus": [("NHHHNNNH", "NHNNNHHH"), ("NHNNNHHH", "NNNHNHHH"), ("NHHNNHNH", "NHNNNHHR"), ("NHNHNNHH", "NHHHNHHR")],
        "bridge": [("NHHHNHHH", "NHHNNHHR"), ("NHHHNHRR", "NHHHNHHH"), ("NHHNNHHH", "NHHHNHRR")],
    },
    # Relentless heroic Boss / Cyber
    1: {
        "intro":  [("NHHHNNHR", "NHNNNHHR"), ("NHHNNHHR", "NHHHNNHR")],
        "verse":  [("NNNHNNHR", "NHNNNHHR"), ("NHNNNNHR", "NNNHNHHR"), ("NNHNNHNR", "NHNNNNHH")],
        "chorus": [("NNNHNHHH", "NHNNNNHH"), ("NHNNNHNH", "NNNHNHHH"), ("NNNNNHHH", "NHNNNHHR")],
        "bridge": [("NHHHNNHH", "NHHHNHHR"), ("NHHNNHHH", "NHHHNHRR")],
    },
    # Serene lyrical Water / Starlight
    2: {
        "intro":  [("NHHHNHHR", "NHHHHHRR"), ("NHHHNHRR", "NHHNNHHR")],
        "verse":  [("NHHHNHNR", "NHHNNHHR"), ("NHHNNHHH", "NHHNHRRR"), ("NHHHNNHR", "NHHHNHHR")],
        "chorus": [("NHHHNNHH", "NHNNNHHH"), ("NHHNNHNH", "NHHHNHHR"), ("NHHHNHNH", "NHHNNHHH")],
        "bridge": [("NHHHNHHH", "NHHHHHRR"), ("NHHHNHRR", "NHHHNHHR")],
    },
    # Dramatic Gothic Dungeon
    4: {
        "intro":  [("NHHHNHRR", "NHHHNHHR"), ("NHHNNHHR", "NHHHHHRR")],
        "verse":  [("NHHHNNHR", "NHNNNHHR"), ("NHHNNHNR", "NHHHNHHR"), ("NHNHNHHR", "NHHNNHHH")],
        "chorus": [("NHHHNNNH", "NHNNNHHH"), ("NHNNNHHH", "NHHNNHHH"), ("NNHHNHNH", "NHHHNHHR")],
        "bridge": [("NHHHNHHH", "NHHHNHRR"), ("NHHNNHHH", "NHHHNHHR")],
    },
}

STYLE_RHYTHM_GROUP = {0: 0, 1: 1, 2: 2, 3: 2, 4: 4, 5: 0, 6: 1, 7: 0}

# Preferred melodic pitch ranges (MIDI) per style (Chorus lifts +4..+5 semitones above this!)
STYLE_LEAD_RANGE: Dict[int, Tuple[int, int]] = {
    0: (64, 79),  # E4..G5 -> Chorus soars up to C6!
    1: (64, 79),
    2: (62, 76),  # D4..E5 -> Chorus up to A5!
    3: (64, 79),
    4: (60, 74),  # C4..D5 -> Chorus up to G5!
    5: (62, 77),
    6: (64, 79),
    7: (64, 79),
}


# =============================================================================
# Pitch, Voice-Leading Bass, & Expressive Lead Utilities
# =============================================================================


def _bass_midi_for_pc(pc: int, prefer_low: bool = True) -> int:
    cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if (m % 12) == pc]
    if not cands:
        return BASS_MIDI_MIN
    return cands[0] if prefer_low else cands[-1]


def _chord_bass_tones(chord_id: int) -> Tuple[int, int, int, int]:
    """Return (root_low, fifth, third, root_high_or_fifth) strictly inside MIDI 40..53."""
    r_pc = CHORD_ROOT_PC[chord_id]
    pcs = CHORD_FULL_PCS[chord_id]
    t_pc = pcs[1] if len(pcs) > 1 else r_pc
    f_pc = pcs[2] if len(pcs) > 2 else r_pc

    r_lo = _bass_midi_for_pc(r_pc, prefer_low=True)
    r_hi = _bass_midi_for_pc(r_pc, prefer_low=False)
    f_cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if (m % 12) == f_pc]
    fifth = min(f_cands, key=lambda m: abs(m - (r_lo + 7))) if f_cands else r_lo
    t_cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if (m % 12) == t_pc]
    third = min(t_cands, key=lambda m: abs(m - (r_lo + 4))) if t_cands else r_lo
    if r_hi == r_lo:
        r_hi = fifth
    return r_lo, fifth, third, r_hi


def _passing_bass_note(cur_midi: int, next_root: int, scale_pcs: Sequence[int]) -> int:
    """Choose a smooth diatonic passing tone on beat 4 leading directly into next_root!"""
    sc = set(scale_pcs)
    if cur_midi == next_root:
        # Step 1-2 semitones above or below next_root in scale
        cands = [m for m in (next_root - 2, next_root - 1, next_root + 2) if BASS_MIDI_MIN <= m <= BASS_MIDI_MAX and (m % 12) in sc]
        return cands[0] if cands else cur_midi
    lo, hi = min(cur_midi, next_root), max(cur_midi, next_root)
    between = [m for m in range(lo + 1, hi) if (m % 12) in sc]
    if between:
        # Pick the note right next to next_root (1-2 semitones away -> silky voice leading!)
        return min(between, key=lambda m: abs(m - next_root))
    # Fallback: closest scale tone 1-2 semitones from next_root
    cands = [m for m in range(BASS_MIDI_MIN, BASS_MIDI_MAX + 1) if 1 <= abs(m - next_root) <= 2 and (m % 12) in sc]
    return min(cands, key=lambda m: abs(m - cur_midi)) if cands else cur_midi


def _scale_pitches_in_range(scale_pcs: Sequence[int], chord_id: int, lo: int, hi: int) -> Tuple[List[int], List[int]]:
    ch_pcs = set(CHORD_FULL_PCS[chord_id])
    sc_pcs = set(scale_pcs) | ch_pcs
    chord_pitches = [m for m in range(lo, hi + 1) if (m % 12) in ch_pcs]
    scale_pitches = [m for m in range(lo, hi + 1) if (m % 12) in sc_pcs]
    return chord_pitches, scale_pitches


def _encode_bass(midi: Optional[int], is_hold: bool = False) -> int:
    if is_hold:
        return BASS_HOLD
    if midi is None:
        return BASS_REST
    m = max(BASS_MIDI_MIN, min(BASS_MIDI_MAX, midi))
    return BASS_NOTE_BASE + (m - BASS_MIDI_MIN)


def _encode_lead(midi: Optional[int], is_hold: bool = False) -> int:
    if is_hold:
        return LEAD_HOLD
    if midi is None:
        return LEAD_REST
    m = max(LEAD_MIDI_MIN, min(LEAD_MIDI_MAX, midi))
    return LEAD_NOTE_BASE + (m - LEAD_MIDI_MIN)


def _generate_bass_bar(
    style_id: int,
    section_id: int,
    c1: int,
    c2: int,
    next_c1: int,
    phrase_pos: int,
    rng: random.Random,
) -> List[int]:
    """Generate voice-led section-responsive Bassline with passing tone on step 7."""
    spec = STYLE_SPECS[style_id]
    r1, f1, t1, h1 = _chord_bass_tones(c1)
    r2, f2, t2, h2 = _chord_bass_tones(c2)
    rn, _, _, _ = _chord_bass_tones(next_c1)

    # INTRO & BRIDGE: spacious, warm long pedal tones!
    if section_id in (0, 3):
        if section_id == 0 and style_id in (2, 3, 4) and phrase_pos == 0 and rng.random() < 0.45:
            # Sparse pure half-note bloom
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, BASS_HOLD, _encode_bass(r2 if c2 != c1 else f2), BASS_HOLD, BASS_HOLD, BASS_HOLD]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, _encode_bass(f1), _encode_bass(r2), BASS_HOLD, BASS_HOLD, BASS_HOLD]
        if phrase_pos == 3:
            toks[7] = _encode_bass(_passing_bass_note(r2, rn, spec.scale_pcs))
        return toks

    # VERSE & CHORUS: style-authentic groove (Chorus gets extra drive!)
    is_chorus = (section_id == 2)
    if style_id == 1:  # BOSS
        if is_chorus:
            seq = [r1, r1, h1, f1, r2, r2, h2, f2]
            toks = [_encode_bass(m) for m in seq]
        else:
            toks = [_encode_bass(r1), _encode_bass(r1), BASS_HOLD, _encode_bass(f1), _encode_bass(r2), _encode_bass(r2), BASS_HOLD, _encode_bass(f2)]
    elif style_id == 6:  # CYBER
        if is_chorus:
            toks = [_encode_bass(m) for m in (r1, h1, r1, h1, r2, h2, r2, f2)]
        else:
            toks = [_encode_bass(r1), BASS_REST, _encode_bass(h1), _encode_bass(r1), _encode_bass(r2), BASS_REST, _encode_bass(h2), _encode_bass(f2)]
    elif style_id in (2, 3):  # WATER / STARLIGHT
        if is_chorus:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(f1), BASS_HOLD, _encode_bass(r2), BASS_HOLD, _encode_bass(t2), _encode_bass(f2)]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, _encode_bass(f1), _encode_bass(r2), BASS_HOLD, BASS_HOLD, BASS_HOLD]
    elif style_id == 4:  # DUNGEON
        if is_chorus:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(f1), _encode_bass(r1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), _encode_bass(t2)]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, BASS_HOLD, _encode_bass(f1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), BASS_HOLD]
    elif style_id == 5:  # FOREST
        if is_chorus:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(t1), _encode_bass(f1), _encode_bass(r2), BASS_HOLD, _encode_bass(f2), _encode_bass(h2)]
        else:
            toks = [_encode_bass(r1), BASS_REST, _encode_bass(f1), BASS_REST, _encode_bass(r2), BASS_REST, _encode_bass(t2), _encode_bass(f2)]
    else:  # OVERWORLD (0) & VICTORY (7)
        if is_chorus:
            toks = [_encode_bass(r1), _encode_bass(r1), _encode_bass(f1), _encode_bass(h1), _encode_bass(r2), _encode_bass(r2), _encode_bass(f2), _encode_bass(h2)]
        else:
            toks = [_encode_bass(r1), BASS_HOLD, _encode_bass(f1), _encode_bass(r1), _encode_bass(r2), BASS_HOLD, _encode_bass(t2), _encode_bass(f2)]

    # Smooth diatonic walking pickup on step 7 into next bar's chord root!
    if (phrase_pos == 3 or c2 != next_c1) and rng.random() < 0.65:
        toks[7] = _encode_bass(_passing_bass_note(r2, rn, spec.scale_pcs))
    return toks


def _generate_drums_bar(
    style_id: int,
    section_id: int,
    phrase_pos: int,
    is_section_entry: bool,
    rng: random.Random,
) -> List[int]:
    """Generate section-aware percussion (sparse Intro/Bridge -> crisp Verse -> driving Chorus!)."""
    # INTRO (0) & BRIDGE (3): delicate space / shaker+rimshot, light build on turnaround!
    if section_id == 0:
        if style_id in (1, 6) and phrase_pos == 3:
            return [D["D_SHAKER_RIM"], D["D_SHAKER_RIM"], D["D_KICK_HAT"], D["D_TOM_ROLL"]]
        if phrase_pos == 3:
            return [D["D_REST"], D["D_SHAKER_RIM"], D["D_SHAKER_RIM"], D["D_SNARE_TOM"] if style_id not in (2, 3) else D["D_SHAKER_RIM"]]
        if style_id in (2, 3, 4):
            return [D["D_REST"], D["D_REST"], D["D_SHAKER_RIM"], D["D_REST"]]
        return [D["D_REST"], D["D_SHAKER_RIM"], D["D_REST"], D["D_SHAKER_RIM"]]

    if section_id == 3:  # BRIDGE: intimate breakdown -> dramatic bar-13 buildup into Final Chorus!
        if phrase_pos == 3:
            if style_id in (2, 3):
                return [D["D_SHAKER_RIM"], D["D_REST"], D["D_SHAKER_RIM"], D["D_SNARE_TOM"]]
            return [D["D_KICK_HAT"], D["D_SHAKER_RIM"], D["D_SNARE_TOM"], D["D_TOM_ROLL"]]
        if style_id in (2, 3, 4):
            return [D["D_REST"], D["D_SHAKER_RIM"], D["D_REST"], D["D_SHAKER_RIM"]]
        return [D["D_SHAKER_RIM"], D["D_REST"], D["D_SHAKER_RIM"], D["D_REST"]]

    # VERSE (1): tasteful groove
    if section_id == 1:
        if style_id in (2, 3):  # Water / Starlight gentle
            base = [D["D_SHAKER_RIM"], D["D_REST"], D["D_KICK_HAT"], D["D_SHAKER_RIM"]]
        elif style_id in (1, 6):  # Boss / Cyber tight drive
            base = [D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_HAT"]]
        elif style_id == 4:  # Dungeon solemn
            base = [D["D_KICK_HAT"], D["D_SHAKER_RIM"], D["D_SNARE_TOM"], D["D_REST"]]
        elif style_id == 5:  # Forest bouncy
            base = [D["D_KICK_HAT"], D["D_SHAKER_RIM"], D["D_SNARE_HAT"], D["D_SHAKER_RIM"]]
        else:  # Overworld / Victory crisp pop-JRPG
            base = [D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_HAT"]]

        if phrase_pos == 3:
            base[2] = D["D_SNARE_TOM"] if style_id not in (2, 3) else D["D_SHAKER_RIM"]
            base[3] = D["D_TOM_ROLL"] if style_id not in (2, 3) else D["D_SNARE_TOM"]
        elif is_section_entry and style_id not in (2, 3) and rng.random() < 0.65:
            base[0] = D["D_CRASH_KICK"]
        return base

    # CHORUS (2): full soaring orchestral/rock energy!
    if style_id in (2, 3):  # Water / Starlight shimmering pulse
        base = [D["D_KICK_HAT"], D["D_SHAKER_RIM"], D["D_SNARE_HAT"], D["D_SHAKER_RIM"]]
    elif style_id in (1, 6):  # Boss / Cyber ferocious double-kick
        base = [D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]]
    elif style_id == 4:  # Dungeon epic cathedral drums
        base = [D["D_KICK_DBL"], D["D_SNARE_HAT"], D["D_KICK_HAT"], D["D_SNARE_TOM"]]
    else:  # Overworld / Forest / Victory triumphant drive
        base = [D["D_KICK_HAT"], D["D_SNARE_HAT"], D["D_KICK_DBL"], D["D_SNARE_HAT"]]

    if is_section_entry:
        base[0] = D["D_CRASH_KICK"]
    if phrase_pos == 3:
        base[2] = D["D_SNARE_TOM"]
        base[3] = D["D_TOM_ROLL"]
    return base


def _make_motif_contour(rng: random.Random, style_id: int) -> List[int]:
    """Create a singable, memorable 8-step melodic contour (semitone deltas)."""
    archetypes = [
        [0, 2, 2, -1, 3, -2, -2, 0],     # Lyrical arch (Chrono Trigger!)
        [0, 3, 2, 0, -2, -1, -2, 0],     # Heroic crest & gentle landing
        [0, -2, -1, 2, 4, -2, -1, 0],    # Zelda/Mitsuda dip & soar
        [0, 2, 3, -1, 2, -2, -2, 0],     # Climbing hopeful phrase
        [0, 4, -2, 2, -2, -2, 2, 0],     # Fanfare triad leap & resolve
        [0, -2, 2, -3, 2, 3, -2, 0],     # Poignant minor sigh
        [0, 2, -2, 3, 2, -3, 1, 0],      # Playful Forest/Overworld bounce
        [0, 3, -1, 3, -2, 2, -3, 0],     # Driving Boss/Cyber hook
    ]
    base = list(rng.choice(archetypes))
    if style_id in (2, 3):
        base = [max(-3, min(3, d)) for d in base]
    return [d + rng.choice((-1, 0, 0, 0, 1)) for d in base]


def _generate_lead_and_expr_bar(
    style_id: int,
    section_id: int,
    c1: int,
    c2: int,
    phrase_pos: int,
    rhythm: str,
    contour: Sequence[int],
    prev_midi: int,
    rng: random.Random,
) -> Tuple[List[int], List[int], int]:
    """Generate singable Lead melody + beat-aligned 16th-note LEAD_EXPR_B0..B3."""
    spec = STYLE_SPECS[style_id]
    base_lo, base_hi = STYLE_LEAD_RANGE[style_id]

    # Clear register arc across song sections:
    #   INTRO: warm lower-mid (-2), VERSE: mid (0), CHORUS: soaring upper lift (+5!), BRIDGE: tender (+1)
    sec_lift = {0: -2, 1: 0, 2: 5, 3: 1}[section_id]
    if phrase_pos == 2 and section_id in (1, 2):
        sec_lift += 2  # Phrase-B peak lift!

    lo = max(LEAD_MIDI_MIN, min(LEAD_MIDI_MAX - 10, base_lo + sec_lift))
    hi = max(lo + 10, min(LEAD_MIDI_MAX, base_hi + sec_lift))

    ch1_p, sc1_p = _scale_pitches_in_range(spec.scale_pcs, c1, lo, hi)
    ch2_p, sc2_p = _scale_pitches_in_range(spec.scale_pcs, c2, lo, hi)

    # Pull starting note gently into section register on section changes
    cur_midi = max(lo, min(hi, prev_midi))
    if section_id == 2 and cur_midi < lo + 4:
        cur_midi = min(hi, lo + 5)

    toks: List[int] = []
    pitches: List[Optional[int]] = []
    acts: List[str] = []
    have_note = False

    for s in range(8):
        sym = rhythm[s]
        ch_p = ch1_p if s < 4 else ch2_p
        sc_p = sc1_p if s < 4 else sc2_p

        if s == 0 and sym == "H":
            sym = "N"
        if sym == "H" and not have_note:
            sym = "N"

        if sym == "R":
            toks.append(LEAD_REST)
            pitches.append(None)
            acts.append("R")
            have_note = False
            continue
        if sym == "H":
            toks.append(LEAD_HOLD)
            pitches.append(cur_midi)
            acts.append("H")
            continue

        delta = contour[s]
        target = max(lo, min(hi, cur_midi + delta))

        if s in (0, 4):
            # Strong beat: firmly anchor to chord tone!
            pool = ch_p if (ch_p and rng.random() < 0.92) else sc_p
        elif s == 7 and phrase_pos == 3:
            pool = ch_p if ch_p else sc_p
        else:
            near = [p for p in sc_p if 1 <= abs(p - cur_midi) <= 4]
            pool = near if (near and rng.random() < 0.78) else sc_p

        if not pool:
            pool = [cur_midi]

        ranked = sorted(pool, key=lambda p: abs(p - target) + (0.7 if p == cur_midi and s not in (0, 4) else 0.0))
        chosen = ranked[0] if (len(ranked) == 1 or rng.random() < 0.74) else ranked[1]

        toks.append(_encode_lead(chosen))
        pitches.append(chosen)
        acts.append("N")
        cur_midi = chosen
        have_note = True

    # Derive musically meaningful 16th-note LEAD_EXPR_B0..B3 from the actual beat notes!
    expr_toks: List[int] = []
    for b in range(4):
        s0, s1 = 2 * b, 2 * b + 1
        a0, a1 = acts[s0], acts[s1]
        p0, p1 = pitches[s0], pitches[s1]

        if a0 == "R" and a1 == "R":
            ex = E["STRAIGHT"]
        elif a0 == "N" and a1 == "H":
            # Sustained singing tone on this beat!
            if section_id in (2, 3) and b in (0, 2) and rng.random() < 0.45:
                ex = E["SLIDE_SWELL"]
            elif rng.random() < 0.75:
                ex = E["VIBRATO"]
            else:
                ex = E["STRAIGHT"]
        elif a0 == "H" and a1 == "H":
            ex = E["VIBRATO"] if rng.random() < 0.80 else E["STRAIGHT"]
        elif a0 == "N" and a1 == "N" and p0 is not None and p1 is not None and abs(p1 - p0) >= 2:
            # Moving beat across >= 2 semitones: prime spot for a 16th-note GRACE_RUN!
            p_grace = 0.52 if section_id == 2 else (0.35 if section_id == 1 else 0.20)
            if rng.random() < p_grace:
                ex = E["GRACE_RUN"]
            elif section_id == 2 and b == 0 and rng.random() < 0.35:
                ex = E["SLIDE_SWELL"]
            else:
                ex = E["STRAIGHT"]
        elif a0 == "N" and section_id in (2, 3) and b in (0, 2) and rng.random() < 0.30:
            ex = E["SLIDE_SWELL"]
        else:
            ex = E["STRAIGHT"]
        expr_toks.append(EXPR_BASE + ex)

    return toks, expr_toks, cur_midi


# =============================================================================
# 16-Bar Macro-Arc Symphony Composer (Single-Style + Smooth Mid-Song Transitions!)
# =============================================================================


def compose_16bar_symphony(
    style_a: int,
    style_b: int,
    rng: random.Random,
    switch_bar: int = 16,
) -> Tuple[List[int], List[int], List[int], List[List[int]]]:
    """Compose a full 16-bar macro-arc symphony.

    Arc: INTRO(0..1) -> VERSE(2..5) -> CHORUS(6..9) -> VERSE(10..11) -> BRIDGE(12..13) -> CHORUS(14..15).
    If style_a != style_b, switches cleanly at `switch_bar` (a section boundary: 6, 10, or 12!).
    Returns (styles[16], sections[16], phrase_pos[16], bars[16][30]).
    """
    styles = [style_a if i < switch_bar else style_b for i in range(ARC_LEN)]
    sections = list(SONG_ARC_SECTION)
    phrase_pos = list(SONG_ARC_POS)

    # Pick section-coherent chord progressions respecting any style switch!
    def pick_prog(s_id: int, key: str) -> List[Tuple[int, int]]:
        return list(rng.choice(STYLE_PROGS[s_id][key]))

    chords: List[Tuple[int, int]] = []
    # Bars 0..1: INTRO
    chords.extend(pick_prog(styles[0], "intro_2"))
    # Bars 2..5: VERSE 1
    v1_prog = pick_prog(styles[2], "verse_4")
    chords.extend(v1_prog)
    # Bars 6..9: CHORUS 1
    c1_prog = pick_prog(styles[6], "chorus_4")
    chords.extend(c1_prog)
    # Bars 10..11: VERSE 2 (echoes Verse 1's opening or fresh variant in styles[10])
    if styles[10] == styles[2] and rng.random() < 0.60:
        chords.extend(v1_prog[:2])
    else:
        chords.extend(pick_prog(styles[10], "verse_4")[:2])
    # Bars 12..13: BRIDGE
    chords.extend(pick_prog(styles[12], "bridge_2"))
    # Bars 14..15: FINAL CHORUS (soaring climax reprise!)
    if styles[14] == styles[6] and rng.random() < 0.65:
        chords.extend(c1_prog[2:4])
    else:
        chords.extend(pick_prog(styles[14], "chorus_4")[2:4])
    assert len(chords) == ARC_LEN

    # Design cohesive 2-bar rhythmic + pitch motifs for Verse & Chorus!
    motif_verse = _make_motif_contour(rng, style_a)
    motif_chorus = _make_motif_contour(rng, styles[6])
    motif_bridge = _make_motif_contour(rng, styles[12])

    # Pick consistent per-section AI BRR Vocal/Synth Timbres
    timbre_intro = rng.choice(STYLE_AI_TIMBRES[styles[0]][0])
    timbre_verse = rng.choice(STYLE_AI_TIMBRES[styles[2]][1])
    timbre_chorus = rng.choice(STYLE_AI_TIMBRES[styles[6]][2])
    timbre_bridge = rng.choice(STYLE_AI_TIMBRES[styles[12]][3])

    # Initial lead pitch anchored warmly to Bar 0 chord
    lo0, hi0 = STYLE_LEAD_RANGE[styles[0]]
    ch0_p, _ = _scale_pitches_in_range(STYLE_SPECS[styles[0]].scale_pcs, chords[0][0], lo0, hi0)
    mid0 = (lo0 + hi0) // 2
    cur_lead = min(ch0_p, key=lambda p: abs(p - mid0)) if ch0_p else mid0

    # Pre-pick section rhythms so 2-bar motifs repeat cohesively!
    def pick_rhy_pair(s_id: int, sec_key: str) -> Tuple[str, str]:
        grp = STYLE_RHYTHM_GROUP[s_id]
        return rng.choice(MOTIF_RHYTHMS_BY_STYLE[grp][sec_key])

    rhy_intro = pick_rhy_pair(styles[0], "intro")
    rhy_verse_a = pick_rhy_pair(styles[2], "verse")
    rhy_verse_b = pick_rhy_pair(styles[2], "verse")
    rhy_chorus_a = pick_rhy_pair(styles[6], "chorus")
    rhy_chorus_b = pick_rhy_pair(styles[6], "chorus")
    rhy_bridge = pick_rhy_pair(styles[12], "bridge")

    # Section-consistent arps
    arp_sec = {
        0: rng.choice(STYLE_ARPS_BY_SEC[styles[0]][0]),
        1: rng.choice(STYLE_ARPS_BY_SEC[styles[2]][1]),
        2: rng.choice(STYLE_ARPS_BY_SEC[styles[6]][2]),
        3: rng.choice(STYLE_ARPS_BY_SEC[styles[12]][3]),
    }

    bars: List[List[int]] = []
    for bi in range(ARC_LEN):
        s_id = styles[bi]
        sec_id = sections[bi]
        ppos = phrase_pos[bi]
        c1, c2 = chords[bi]
        next_c1 = chords[(bi + 1) % ARC_LEN][0]
        is_sec_entry = (bi == 0 or sections[bi] != sections[bi - 1])

        # Refresh timbre/arp if style switched mid-song
        if bi > 0 and styles[bi] != styles[bi - 1]:
            timbre_verse = rng.choice(STYLE_AI_TIMBRES[s_id][1])
            timbre_chorus = rng.choice(STYLE_AI_TIMBRES[s_id][2])
            timbre_bridge = rng.choice(STYLE_AI_TIMBRES[s_id][3])
            arp_sec[sec_id] = rng.choice(STYLE_ARPS_BY_SEC[s_id][sec_id])

        arp_mode = arp_sec[sec_id]
        if ppos == 2 and sec_id == 2 and rng.random() < 0.30:
            arp_mode = rng.choice(STYLE_ARPS_BY_SEC[s_id][2])

        # Strong, crystal-clear Macro-Arc Dynamics (INTRO/BRIDGE PP/MP vs VERSE MP/MF vs CHORUS FF!)
        if sec_id == 0:  # INTRO: PP (0)
            dyn = 0 if (s_id not in (1, 6) or ppos == 0) else 1
        elif sec_id == 3:  # BRIDGE: PP (0) -> MP (1) swell on turnaround
            dyn = 0 if ppos == 0 else 1
        elif sec_id == 1:  # VERSE: MP (1) -> MF (2) on phrase B / turnaround
            if s_id in (2, 3):
                dyn = 1
            else:
                dyn = 1 if ppos in (0, 1) else 2
        else:  # CHORUS (2): FF (3) soaring climax! (MF/FF for serene Water/Starlight)
            if s_id in (2, 3):
                dyn = 2 if ppos == 0 else 3
            else:
                dyn = 3

        # Live AI BRR Vocal Choir / Formant Voice Role & Timbre orchestration!
        if sec_id == 0:  # INTRO: atmospheric halo or breath
            ai_timbre = timbre_intro
            ai_role = R["SUSTAINED_HARMONY"] if (ppos == 0 or rng.random() < 0.60) else R["OFF"]
        elif sec_id == 1:  # VERSE: mostly OFF or light pad so CHORUS choir eruption feels magical!
            ai_timbre = timbre_verse
            ai_role = R["OFF"] if ppos in (0, 1) else (R["SUSTAINED_HARMONY"] if rng.random() < 0.55 else R["OFF"])
        elif sec_id == 2:  # CHORUS: FULL SOARING CHOIR COUNTER-MELODY & CATHEDRAL SWELLS!
            ai_timbre = timbre_chorus
            if bi >= 14:  # Final Chorus climax: bold CHOIR_SWELL / SOARING_COUNTER!
                ai_role = R["CHOIR_SWELL"] if (bi == 14) else R["SOARING_COUNTER"]
            else:
                ai_role = R["CHOIR_SWELL"] if ppos in (0, 2) else R["SOARING_COUNTER"]
        else:  # BRIDGE: tender expressive FLUTE/OOH pad or swell
            ai_timbre = timbre_bridge
            ai_role = R["SUSTAINED_HARMONY"] if ppos == 0 else R["CHOIR_SWELL"]

        drm = _generate_drums_bar(s_id, sec_id, ppos, is_sec_entry, rng)
        bass_toks = _generate_bass_bar(s_id, sec_id, c1, c2, next_c1, ppos, rng)

        # Pick rhythm & motivic contour for this bar in the 16-bar arc
        if sec_id == 0:
            rhy = rhy_intro[bi & 1]
            contour = motif_verse if bi == 0 else [d // 2 for d in motif_verse]
        elif sec_id == 1:
            if bi < 4:
                rhy = rhy_verse_a[bi - 2]
                contour = motif_verse
            elif bi < 6:
                rhy = rhy_verse_b[bi - 4]
                contour = [d + (1 if bi == 4 else -1) for d in motif_verse]
            else:
                rhy = rhy_verse_a[bi - 10]
                contour = motif_verse
        elif sec_id == 2:
            if bi < 8:
                rhy = rhy_chorus_a[bi - 6]
                contour = motif_chorus
            elif bi < 10:
                rhy = rhy_chorus_b[bi - 8]
                contour = [d + (1 if bi == 8 else -1) for d in motif_chorus]
            else:
                rhy = rhy_chorus_b[bi - 14]
                contour = [d + 1 for d in motif_chorus]
        else:  # BRIDGE
            rhy = rhy_bridge[bi - 12]
            contour = motif_bridge

        lead_toks, expr_toks, cur_lead = _generate_lead_and_expr_bar(
            style_id=s_id,
            section_id=sec_id,
            c1=c1,
            c2=c2,
            phrase_pos=ppos,
            rhythm=rhy,
            contour=contour,
            prev_midi=cur_lead,
            rng=rng,
        )

        bar = (
            [
                CHORD_BASE + c1,
                CHORD_BASE + c2,
                ARP_BASE + arp_mode,
                DYN_BASE + dyn,
                TIMBRE_BASE + ai_timbre,
                VOICEROLE_BASE + ai_role,
            ]
            + [DRUM_BASE + d for d in drm]
            + bass_toks
            + lead_toks
            + expr_toks
        )
        assert len(bar) == TOKENS_PER_BAR
        bars.append(bar)

    return styles, sections, phrase_pos, bars


def generate_corpus(
    n_single_per_style: int = 800,
    n_transitions: int = 1600,
    seed: int = 1994,
) -> Dict[str, object]:
    rng = random.Random(seed)
    records: List[Dict[str, object]] = []

    # 1. Single-style 16-bar macro-arc symphonies across all 8 styles
    for s_id in range(N_STYLES):
        for _ in range(n_single_per_style):
            styles, sections, ppos, bars = compose_16bar_symphony(s_id, s_id, rng, switch_bar=ARC_LEN)
            records.append({
                "styles": styles,
                "sections": sections,
                "phrase_pos": ppos,
                "bars": bars,
                "kind": "single",
            })

    # 2. Smooth mid-song style-transition 16-bar symphonies across ALL 56 ordered pairs
    pairs = [(a, b) for a in range(N_STYLES) for b in range(N_STYLES) if a != b]
    switch_points = (2, 6, 10, 12, 14)
    for i in range(n_transitions):
        sa, sb = pairs[i % len(pairs)]
        sw = switch_points[i % len(switch_points)]
        styles, sections, ppos, bars = compose_16bar_symphony(sa, sb, rng, switch_bar=sw)
        records.append({
            "styles": styles,
            "sections": sections,
            "phrase_pos": ppos,
            "bars": bars,
            "kind": "transition",
        })

    rng.shuffle(records)

    # Audit corpus musicality on a 250-piece (4,000-bar) sample
    sample_bars: List[List[int]] = []
    sample_styles: List[int] = []
    sample_secs: List[int] = []
    for rec in records[:250]:
        sample_bars.extend(rec["bars"])      # type: ignore[arg-type]
        sample_styles.extend(rec["styles"])  # type: ignore[arg-type]
        sample_secs.extend(rec["sections"])  # type: ignore[arg-type]
    audit = evaluate_stream(sample_bars, sample_styles, sample_secs)

    return {
        "meta": {
            "format": "SMUS_v2",
            "n_pieces": len(records),
            "bars_per_piece": ARC_LEN,
            "total_bars": len(records) * ARC_LEN,
            "n_single_per_style": n_single_per_style,
            "n_transitions": n_transitions,
            "seed": seed,
            "sample_audit": audit,
        },
        "records": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SMUS v2 16-bar macro-arc SNES Symphony corpus")
    parser.add_argument("--out", type=Path, default=Path("snes-ai-music/ml/out/corpus.json"))
    parser.add_argument("--single-per-style", type=int, default=800)
    parser.add_argument("--transitions", type=int, default=1600)
    parser.add_argument("--seed", type=int, default=1994)
    args = parser.parse_args()

    corpus = generate_corpus(
        n_single_per_style=args.single_per_style,
        n_transitions=args.transitions,
        seed=args.seed,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(corpus))
    print(f"Wrote {corpus['meta']['n_pieces']} 16-bar symphonies ({corpus['meta']['total_bars']} bars) to {args.out}")
    print("Sample musicality audit:")
    print(json.dumps(corpus["meta"]["sample_audit"], indent=2))


if __name__ == "__main__":
    main()
