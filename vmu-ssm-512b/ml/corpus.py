"""Corpus generator and tiny BPE tokenizer (V=128, <=4 ASCII bytes/token)
tailored for the 1998 Sega Dreamcast VMU 48x32 LCD (12 chars/line x 5 lines).
"""

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

# Fixed base vocabulary (tokens 0..47)
BOS_ID = 0
EOS_ID = 1
NL_ID = 2
SP_ID = 3

SINGLE_CHARS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'\":-")
assert len(SINGLE_CHARS) == 44  # 4 + 44 = 48 base tokens

VOCAB_SIZE = 128
MAX_TOK_BYTES = 4
MAX_LINE_LEN = 12


@dataclass
class Theme:
    name: str
    tag: str
    adjs: List[str]
    nouns: List[str]
    verbs: List[str]        # 3rd-person singular or base imagery verbs (<=7 chars)
    pl_nouns: List[str]     # plural nouns
    pl_verbs: List[str]     # plural verbs
    places: List[str]       # short prepositional phrases (<=12 chars)
    closings: List[str]     # evocative 1-2 word closings (<=12 chars)
    imperatives: List[str]  # short fortune/wisdom lines (<=12 chars)


THEMES: List[Theme] = [
    Theme(
        name="spring",
        tag="SPRING",
        adjs=["SOFT", "PINK", "WARM", "NEW", "PALE", "SWEET", "FRESH", "GENTLE", "BRIGHT", "MISTY"],
        nouns=["PETAL", "BREEZE", "BROOK", "BLOOM", "DEW", "ROBIN", "BUD", "MEADOW", "RAIN", "DAWN"],
        verbs=["DRIFTS", "WAKES", "SHINES", "FLOWS", "SINGS", "OPENS", "GLOWS", "FALLS", "STIRS", "HUMS"],
        pl_nouns=["PETALS", "BIRDS", "BUDS", "CLOUDS", "WINGS", "DROPS", "REEDS", "BEES"],
        pl_verbs=["DANCE", "DRIFT", "BLOOM", "WAKE", "SING", "SHINE", "SWAY", "FALL"],
        places=["BY THE BROOK", "IN THE DEW", "ON THE WIND", "AT DAWN", "IN THE PARK", "NEAR MOSS", "OVER GRASS", "IN SOFT SUN"],
        closings=["SPRING WAKES", "WARMTH COMES", "NEW LIFE", "SOFT DAWN", "PURE BLOOM", "SWEET AIR", "DAYS GROW", "LIGHT STIRS"],
        imperatives=["WATCH IT GROW", "BREATHE DEEP", "OPEN WIDE", "PLANT A SEED", "GREET THE SUN", "BEGIN ANEW"],
    ),
    Theme(
        name="summer",
        tag="SUMMER",
        adjs=["BLUE", "WARM", "SALT", "GOLD", "CLEAR", "DEEP", "WILD", "SUNNY", "COOL", "BRIGHT"],
        nouns=["TIDE", "WAVE", "SHELL", "PALM", "SURF", "GULL", "BOAT", "CORAL", "SAND", "COVE"],
        verbs=["ROLLS", "GLEAMS", "CALLS", "DRIFTS", "SPRAYS", "SWAYS", "GLOWS", "TURNS", "LIFTS", "SINGS"],
        pl_nouns=["WAVES", "SHELLS", "PALMS", "GULLS", "SAILS", "TIDES", "RAYS", "ISLES"],
        pl_verbs=["ROLL", "GLEAM", "SWAY", "GLIDE", "SHINE", "CRASH", "DRIFT", "CALL"],
        places=["ON THE SAND", "BY THE COVE", "OVER REEF", "UNDER PALMS", "AT LOW TIDE", "IN BLUE SEA", "ON THE PIER", "AT SUNSET"],
        closings=["ENDLESS BLUE", "SALT BREEZE", "WARM SHORE", "SUNNY CALM", "OCEAN SONG", "CLEAR HORIZON", "TIDE RETURNS", "GOLDEN SEA"],
        imperatives=["RIDE THE WAVE", "SEEK THE SUN", "FEEL THE SEA", "SAIL FAR", "REST ON SAND", "DRIFT EASY"],
    ),
    Theme(
        name="autumn",
        tag="AUTUMN",
        adjs=["RED", "GOLD", "CRISP", "AMBER", "COOL", "DRY", "RUST", "QUIET", "PALE", "LATE"],
        nouns=["LEAF", "MAPLE", "WIND", "MIST", "DUSK", "FROST", "RIDGE", "ACORN", "MOON", "SMOKE"],
        verbs=["FALLS", "TURNS", "DRIFTS", "FADES", "WHIRS", "COOLS", "GLOWS", "SWIRLS", "SIGHS", "SETTLES"],
        pl_nouns=["LEAVES", "WINDS", "GEESE", "HILLS", "TREES", "CLOUDS", "STARS", "SHADOWS"],
        pl_verbs=["FALL", "TURN", "DRIFT", "FADE", "FLY", "SWIRL", "COOL", "RUSTLE"],
        places=["ON THE PATH", "IN THE MIST", "BY THE HILL", "AT DUSK", "OVER STONE", "THROUGH PINE", "IN RED WOODS", "NEAR THE MILL"],
        closings=["AUTUMN RAIN", "GOLD FADES", "COOL NIGHT", "SOFT CHILL", "HARVEST MOON", "LONG SHADOW", "LEAVES REST", "YEAR TURNS"],
        imperatives=["LET IT DRIFT", "KEEP WARM", "STORE JOY", "WALK SLOWLY", "SAVOUR DUSK", "HEAR THE WIND"],
    ),
    Theme(
        name="winter",
        tag="WINTER",
        adjs=["COLD", "WHITE", "PALE", "STILL", "FROST", "CRISP", "CLEAR", "PURE", "DEEP", "SILVER"],
        nouns=["SNOW", "PINE", "FROST", "ICE", "MOON", "HEARTH", "BREATH", "OWL", "WIND", "STAR"],
        verbs=["FALLS", "SLEEPS", "GLEAMS", "WAITS", "DRIFTS", "CHILLS", "GLOWS", "STILLS", "HUSHES", "SHINES"],
        pl_nouns=["FLAKES", "PINES", "STARS", "BRANCHES", "LIGHTS", "DAYS", "NIGHTS", "DRIFTS"],
        pl_verbs=["FALL", "GLEAM", "SLEEP", "SHINE", "WAIT", "HUSH", "FREEZE", "GLOW"],
        places=["ON THE PINE", "IN THE SNOW", "BY THE FIRE", "AT MIDNIGHT", "ON GLASS", "IN STILL AIR", "OVER ROOF", "IN WHITE WOOD"],
        closings=["QUIET SNOW", "SILVER COLD", "DEEP PEACE", "STILL NIGHT", "WARM EMBER", "PURE FROST", "WINTER CALM", "STARLIT ICE"],
        imperatives=["HOLD THE WARM", "BE STILL NOW", "GUARD THE SPARK", "WAIT FOR DAWN", "STAY KIND", "REST IN CALM"],
    ),
    Theme(
        name="night",
        tag="NIGHT",
        adjs=["DARK", "SILVER", "QUIET", "DEEP", "LONE", "BRIGHT", "STILL", "VELVET", "COOL", "FAR"],
        nouns=["MOON", "STAR", "COMET", "SKY", "DREAM", "ORBIT", "GLOW", "SHADOW", "NIGHT", "BEAM"],
        verbs=["SHINES", "DRIFTS", "GLIDES", "WAITS", "GLOWS", "FALLS", "TURNS", "SLEEPS", "WHISPERS", "SOARS"],
        pl_nouns=["STARS", "DREAMS", "CLOUDS", "LIGHTS", "MOONS", "SKIES", "BEAMS", "NIGHTS"],
        pl_verbs=["SHINE", "DRIFT", "GLOW", "BLINK", "TURN", "FADE", "WATCH", "SOAR"],
        places=["IN THE SKY", "AT MIDNIGHT", "ABOVE SEA", "IN THE DARK", "PAST CLOUDS", "OVER TOWN", "ON THE ROOF", "UNDER STARS"],
        closings=["DREAM AWAKE", "STARRY CALM", "MOONLIGHT", "QUIET SKY", "COSMIC DRIFT", "SOFT GLOW", "NIGHT PEACE", "FAR HORIZON"],
        imperatives=["WISH ON STARS", "DREAM BOLDLY", "LOOK UP HIGH", "TRUST THE DARK", "FOLLOW LIGHT", "COUNT STARS"],
    ),
    Theme(
        name="harbor",
        tag="OMEN",
        adjs=["OLD", "RED", "WARM", "LUCKY", "BRIGHT", "CALM", "CLEAR", "WISE", "SWIFT", "QUIET"],
        nouns=["HARBOR", "LANTERN", "BELL", "CRANE", "FERRY", "SHRINE", "DOCK", "COIN", "PATH", "SHIP"],
        verbs=["RINGS", "GLOWS", "WAITS", "OPENS", "GUIDES", "TURNS", "CALLS", "LEADS", "SHINES", "SAILS"],
        pl_nouns=["LANTERNS", "BELLS", "SHIPS", "CRANES", "PATHS", "WINDS", "COINS", "SIGNS"],
        pl_verbs=["GLOW", "RING", "OPEN", "GUIDE", "SAIL", "SHINE", "WAIT", "ALIGN"],
        places=["AT THE DOCK", "BY THE SHRINE", "IN YOKOSUKA", "ON THE PIER", "AT THE GATE", "BY THE SEA", "IN THE FOG", "NEAR BELLS"],
        closings=["PATH OPENS", "GOOD FORTUNE", "LUCK RISES", "KIND OMEN", "CLEAR ROAD", "SAFE VOYAGE", "TRUE NORTH", "NEW JOURNEY"],
        imperatives=["ASK A FRIEND", "TRUST SIGNS", "SEEK THE PORT", "WALK WITH GRACE", "HEAR THE BELL", "BE PATIENT"],
    ),
    Theme(
        name="chao",
        tag="CHAO",
        adjs=["TINY", "HAPPY", "BLUE", "SWEET", "SHY", "BRAVE", "ROUND", "BRIGHT", "SOFT", "LUCKY"],
        nouns=["CHAO", "FRUIT", "HALO", "BERRY", "GARDEN", "POOL", "EGG", "FRIEND", "SMILE", "TUNE"],
        verbs=["SLEEPS", "SWIMS", "SMILES", "PLAYS", "HUMS", "HOPS", "GLOWS", "NAPS", "GROWS", "CHEERS"],
        pl_nouns=["CHAO", "FRUITS", "BERRIES", "RINGS", "STARS", "BUBBLES", "SONGS", "FRIENDS"],
        pl_verbs=["GLOW", "PLAY", "SWIM", "SMILE", "SHINE", "FLOAT", "GROW", "DANCE"],
        places=["IN THE POOL", "UNDER PALMS", "BY THE TREE", "IN GARDEN", "ON SOFT GRASS", "NEAR WATER", "BY THE CAVE", "IN THE SUN"],
        closings=["CHAO SMILES", "SWEET NAP", "HAPPY DAY", "TINY JOY", "WARM HEART", "GARDEN PEACE", "BRIGHT HALO", "GOOD FRIEND"],
        imperatives=["PET THE CHAO", "SHARE FRUIT", "TAKE A NAP", "SWIM TODAY", "HUM A TUNE", "BE GENTLE"],
    ),
    Theme(
        name="dreamcast",
        tag="VMU",
        adjs=["TINY", "BRIGHT", "PURE", "AZURE", "SWIFT", "SHARP", "CLEAN", "WARM", "QUIET", "LIVE"],
        nouns=["SPIRAL", "PIXEL", "SIGNAL", "MEMORY", "PULSE", "SCREEN", "DREAM", "SPARK", "CHIP", "STATE"],
        verbs=["SPINS", "BLINKS", "HUMS", "RECALLS", "GLOWS", "FLOWS", "THINK", "RUNS", "SHINES", "WAKES"],
        pl_nouns=["PIXELS", "BITS", "BYTES", "STATES", "SIGNALS", "DREAMS", "PULSES", "LINES"],
        pl_verbs=["GLOW", "FLOW", "BLINK", "HUM", "SHIFT", "ALIGN", "THINK", "SHINE"],
        places=["IN 512 BYTES", "ON THE LCD", "IN THE CHIP", "IN FLASH", "IN YOUR HAND", "ON 48X32", "IN THE VMU", "IN SILICON"],
        closings=["POCKET MIND", "TINY BRAIN", "AZURE SPIRAL", "DREAM LIVES", "PURE SIGNAL", "BIT BY BIT", "SMALL MAGIC", "VMU AWAKE"],
        imperatives=["KEEP DREAMING", "SAVE STATE", "PRESS START", "HEAR THE BEEP", "GUARD MEMORY", "THINK SMALL"],
    ),
    Theme(
        name="mountain",
        tag="PEAK",
        adjs=["HIGH", "STEEP", "GREY", "MISTY", "TALL", "COLD", "ANCIENT", "CLEAR", "STILL", "WILD"],
        nouns=["PEAK", "CEDAR", "STONE", "TRAIL", "HAWK", "CLIFF", "CLOUD", "ECHO", "RIDGE", "VALE"],
        verbs=["RISES", "SOARS", "STANDS", "CALLS", "DRIFTS", "WAITS", "SHINES", "HOLDS", "CLEARS", "TURNS"],
        pl_nouns=["PEAKS", "CLOUDS", "HAWKS", "STONES", "CEDARS", "TRAILS", "WINDS", "ECHOES"],
        pl_verbs=["RISE", "SOAR", "STAND", "DRIFT", "CLEAR", "WAIT", "SHADE", "CALL"],
        places=["ON THE RIDGE", "AT THE PEAK", "IN THE CLOUD", "BY THE CLIFF", "ON THE TRAIL", "PAST CEDARS", "IN HIGH AIR", "NEAR TEMPLE"],
        closings=["HIGH CALM", "CLEAR VIEW", "STEADY STEP", "STONE PEACE", "CLOUD SEA", "OPEN SUMMIT", "ANCIENT AIR", "SILENT PEAK"],
        imperatives=["CLIMB STEADY", "LOOK AFAR", "HOLD YOUR LINE", "BREATHE AIR", "TRUST STONE", "KEEP GOING"],
    ),
    Theme(
        name="forest",
        tag="WOODS",
        adjs=["GREEN", "DEEP", "MOSSY", "QUIET", "SHADY", "COOL", "SOFT", "WILD", "DAMP", "OLD"],
        nouns=["FERN", "MOSS", "OWL", "DEER", "BROOK", "PINE", "ROOT", "GLADE", "SHADE", "SPARK"],
        verbs=["GROWS", "HIDES", "WAITS", "GLIDES", "FLOWS", "LISTENS", "BREATHES", "GLOWS", "STIRS", "RESTS"],
        pl_nouns=["FERNS", "TREES", "OWLS", "ROOTS", "LEAVES", "LIGHTS", "DEER", "PATHS"],
        pl_verbs=["GROW", "SWAY", "REST", "GLOW", "WAIT", "WHISPER", "SHADE", "HIDE"],
        places=["IN THE GLADE", "UNDER PINES", "ON GREEN MOSS", "BY THE ROOT", "IN DEEP SHADE", "NEAR FERNS", "IN THE WOODS", "BY THE STREAM"],
        closings=["GREEN PEACE", "WOODS HUSH", "HIDDEN PATH", "MOSSY CALM", "ROOTS DEEP", "QUIET GLADE", "FOREST SONG", "SOFT SHADE"],
        imperatives=["LISTEN CLOSE", "TREAD LIGHT", "FIND SHADE", "FOLLOW MOSS", "REST AWHILE", "STAY ROOTED"],
    ),
    Theme(
        name="wisdom",
        tag="LUCK",
        adjs=["KIND", "BRAVE", "TRUE", "CALM", "SMALL", "BRIGHT", "PURE", "WISE", "WARM", "STEADY"],
        nouns=["HEART", "STEP", "SPARK", "VOICE", "HOPE", "TRUTH", "MIND", "ACT", "GIFT", "LIGHT"],
        verbs=["GUIDES", "GROWS", "SHINES", "BUILDS", "HEALS", "OPENS", "LASTS", "LIFTS", "LEADS", "WINS"],
        pl_nouns=["STEPS", "WORDS", "SEEDS", "HEARTS", "IDEAS", "FRIENDS", "PATHS", "DAYS"],
        pl_verbs=["GROW", "SHINE", "LAST", "HELP", "GUIDE", "BUILD", "OPEN", "MATTER"],
        places=["EACH DAY", "IN SILENCE", "WITH TIME", "ON YOUR WAY", "IN KINDNESS", "AHEAD NOW", "FROM WITHIN", "STEP BY STEP"],
        closings=["STAY TRUE", "GOOD LUCK", "BRIGHT AHEAD", "PEACE WITHIN", "COURAGE WINS", "JOY RETURNS", "TRUST TIME", "WELL DONE"],
        imperatives=["BE KIND NOW", "TAKE ONE STEP", "SPEAK TRUTH", "STAY CURIOUS", "KEEP FAITH", "TRY AGAIN"],
    ),
    Theme(
        name="teahouse",
        tag="TEA",
        adjs=["WARM", "QUIET", "SOFT", "GREEN", "SWEET", "SLOW", "CALM", "DARK", "CLEAR", "GENTLE"],
        nouns=["KETTLE", "STEAM", "TEA", "CUP", "CHIME", "RAIN", "EMBER", "BAMBOO", "LAMP", "BOWL"],
        verbs=["SINGS", "RISES", "WARMS", "DRIPS", "GLOWS", "SOOTHES", "STEEPS", "TAPS", "CALMS", "RESTS"],
        pl_nouns=["DROPS", "CHIMES", "CUPS", "EMBERS", "SHADOWS", "LEAVES", "NOTES", "CLOUDS"],
        pl_verbs=["DRIP", "RING", "WARM", "GLOW", "SOOTHE", "REST", "DRIFT", "SING"],
        places=["BY THE LAMP", "IN THE RAIN", "AT THE TABLE", "NEAR BAMBOO", "BY THE WINDOW", "IN WARM STEAM", "AT DUSK", "IN SILENCE"],
        closings=["WARM CUP", "RAINY PEACE", "SLOW BREATH", "QUIET HOUR", "STEEP IN CALM", "SOFT CHIME", "GENTLE REST", "TEA IS READY"],
        imperatives=["POUR A CUP", "SLOW DOWN", "HEAR THE RAIN", "SIP SLOWLY", "REST YOUR EYES", "ENJOY NOW"],
    ),
]


def _fit(line: str) -> bool:
    return 1 <= len(line) <= MAX_LINE_LEN


def _valid_slip(lines: Sequence[str]) -> bool:
    if not (3 <= len(lines) <= 4):
        return False
    if not all(_fit(l) for l in lines):
        return False
    text = "\n".join(lines)
    if not (20 <= len(text) <= 56):
        return False
    allowed = set(SINGLE_CHARS) | {" ", "\n"}
    return all(ch in allowed for ch in text)


def _gen_candidate(rng: random.Random, t: Theme) -> List[str]:
    pattern = rng.randint(0, 11)
    a1, a2 = rng.sample(t.adjs, 2)
    n1, n2 = rng.sample(t.nouns, 2)
    v1, v2 = rng.sample(t.verbs, 2)
    pn1 = rng.choice(t.pl_nouns)
    pv1 = rng.choice(t.pl_verbs)
    pl1 = rng.choice(t.places)
    cl1 = rng.choice(t.closings)
    imp = rng.choice(t.imperatives)

    if pattern == 0:
        # Classic 3-line imagery haiku
        return [f"{a1} {n1}", pl1, cl1]
    elif pattern == 1:
        # Active subject-verb haiku
        return [f"{n1} {v1}", pl1, f"{a2} {n2}"]
    elif pattern == 2:
        # Plural motion haiku
        return [f"{a1} {pn1}", f"{pv1} {pl1}" if len(f"{pv1} {pl1}") <= 12 else pl1, cl1]
    elif pattern == 3:
        # Contrast 3-line poem
        return [f"{a1} {n1}", f"{pn1} {pv1}", f"{a2} {n2}"]
    elif pattern == 4:
        # Tagged 4-line fortune / omikuji slip
        return [f"{t.tag}:", f"{a1} {n1}", pl1, imp]
    elif pattern == 5:
        # Tagged 4-line omen + closing
        return [f"{t.tag} SIGN", f"{n1} {v1}", pl1, cl1]
    elif pattern == 6:
        # Imperative wisdom 3-line
        return [imp, f"{a1} {n1}", cl1]
    elif pattern == 7:
        # Two-action micro-poem
        return [f"{n1} {v1}", f"{n2} {v2}", cl1]
    elif pattern == 8:
        # Prepositional opening
        return [pl1, f"{a1} {n1}", f"{n2} {v2}"]
    elif pattern == 9:
        # Question / reflection + answer
        q = f"SEE {n1}?" if rng.random() < 0.5 else f"HEAR {n1}?"
        return [q, pl1, cl1]
    elif pattern == 10:
        # Exclamation fortune
        return [f"{cl1}!", f"{pn1} {pv1}", imp]
    else:
        # 4-line structured verse
        return [f"{a1} {n1}", f"{n2} {v1}", pl1, imp]


def build_corpus(
    n_examples: int = 12000,
    seed: int = 1998,
) -> Tuple[List[str], List[str], List[str]]:
    """Build deterministic deduplicated train/val/test splits of VMU micro-poems."""
    rng = random.Random(seed)
    seen = set()
    slips: List[str] = []

    # Balanced generation across all 12 themes
    attempts = 0
    max_attempts = n_examples * 30
    while len(slips) < n_examples and attempts < max_attempts:
        attempts += 1
        t = THEMES[attempts % len(THEMES)]
        lines = [line.strip() for line in _gen_candidate(rng, t)]
        if not _valid_slip(lines):
            continue
        text = "\n".join(lines)
        if text not in seen:
            seen.add(text)
            slips.append(text)

    rng.shuffle(slips)
    n_val = max(400, int(len(slips) * 0.05))
    n_test = max(400, int(len(slips) * 0.05))
    n_train = len(slips) - n_val - n_test

    train = slips[:n_train]
    val = slips[n_train : n_train + n_val]
    test = slips[n_train + n_val :]

    # Verify zero leakage
    assert not (set(train) & set(val))
    assert not (set(train) & set(test))
    assert not (set(val) & set(test))
    return train, val, test


class TinyBPETokenizer:
    """128-token BPE tokenizer with max 4 ASCII bytes/token for VMU Flash."""

    def __init__(self, tokens: List[str], merges: List[Tuple[int, int, int]]):
        assert len(tokens) == VOCAB_SIZE
        self.tokens = tokens
        self.merges = merges
        self.tok_to_id: Dict[str, int] = {}
        for i, s in enumerate(tokens):
            if i >= 2:
                self.tok_to_id[s] = i

    @classmethod
    def train(cls, texts: Sequence[str], vocab_size: int = VOCAB_SIZE) -> "TinyBPETokenizer":
        tokens: List[str] = ["", "", "\n", " "] + list(SINGLE_CHARS)
        assert len(tokens) == 48
        char_to_id = {ch: i for i, ch in enumerate(tokens) if i >= 2}

        # Encode training texts as lists of token IDs (split on \n so merges never cross lines)
        seqs: List[List[int]] = []
        for text in texts:
            for line in text.split("\n"):
                seqs.append([char_to_id[ch] for ch in line])

        merges: List[Tuple[int, int, int]] = []
        while len(tokens) < vocab_size:
            pair_counts: Counter[Tuple[int, int]] = Counter()
            for seq in seqs:
                for a, b in zip(seq, seq[1:]):
                    if len(tokens[a]) + len(tokens[b]) <= MAX_TOK_BYTES:
                        pair_counts[(a, b)] += 1
            if not pair_counts:
                break
            best_pair, best_cnt = pair_counts.most_common(1)[0]
            if best_cnt < 2:
                break
            a, b = best_pair
            new_id = len(tokens)
            new_str = tokens[a] + tokens[b]
            assert len(new_str) <= MAX_TOK_BYTES
            tokens.append(new_str)
            merges.append((a, b, new_id))

            # Apply merge in-place
            new_seqs: List[List[int]] = []
            for seq in seqs:
                out: List[int] = []
                i = 0
                n = len(seq)
                while i < n:
                    if i + 1 < n and seq[i] == a and seq[i + 1] == b:
                        out.append(new_id)
                        i += 2
                    else:
                        out.append(seq[i])
                        i += 1
                new_seqs.append(out)
            seqs = new_seqs

        while len(tokens) < vocab_size:
            tokens.append("")
        return cls(tokens, merges)

    def encode(self, text: str, add_bos: bool = True, add_eos: bool = True) -> List[int]:
        ids: List[int] = [BOS_ID] if add_bos else []
        lines = text.split("\n")
        for li, line in enumerate(lines):
            seq = [self.tok_to_id[ch] for ch in line]
            for a, b, new_id in self.merges:
                if len(seq) < 2:
                    break
                out: List[int] = []
                i = 0
                n = len(seq)
                while i < n:
                    if i + 1 < n and seq[i] == a and seq[i + 1] == b:
                        out.append(new_id)
                        i += 2
                    else:
                        out.append(seq[i])
                        i += 1
                seq = out
            ids.extend(seq)
            if li + 1 < len(lines):
                ids.append(NL_ID)
        if add_eos:
            ids.append(EOS_ID)
        return ids

    def decode(self, ids: Sequence[int]) -> str:
        parts: List[str] = []
        for idx in ids:
            if idx == BOS_ID:
                continue
            if idx == EOS_ID:
                break
            if 0 <= idx < len(self.tokens):
                parts.append(self.tokens[idx])
        return "".join(parts)

    def pack_vocab_bytes(self) -> bytes:
        """Pack 128 x 4 bytes (null-padded ASCII) for ssm_weights.bin."""
        buf = bytearray(VOCAB_SIZE * MAX_TOK_BYTES)
        for i, s in enumerate(self.tokens):
            if i < 2:
                continue
            b = s.encode("ascii")
            assert len(b) <= MAX_TOK_BYTES
            buf[i * MAX_TOK_BYTES : i * MAX_TOK_BYTES + len(b)] = b
        return bytes(buf)

    @classmethod
    def from_vocab_bytes(cls, data: bytes) -> "TinyBPETokenizer":
        assert len(data) == VOCAB_SIZE * MAX_TOK_BYTES
        tokens: List[str] = []
        for i in range(VOCAB_SIZE):
            chunk = data[i * MAX_TOK_BYTES : (i + 1) * MAX_TOK_BYTES]
            raw = chunk.split(b"\x00", 1)[0]
            tokens.append("" if i < 2 else raw.decode("ascii"))
        return cls(tokens, merges=[])

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"tokens": self.tokens, "merges": self.merges}, indent=2))

    @classmethod
    def load(cls, path: Path) -> "TinyBPETokenizer":
        d = json.loads(path.read_text())
        return cls(d["tokens"], [tuple(m) for m in d["merges"]])


if __name__ == "__main__":
    train, val, test = build_corpus()
    tok = TinyBPETokenizer.train(train)
    # Round-trip test
    for s in train[:200] + val[:200] + test[:200]:
        ids = tok.encode(s)
        dec = tok.decode(ids)
        assert dec == s, f"Roundtrip mismatch: {s!r} != {dec!r}"

    total_chars = sum(len(s) for s in train)
    total_toks = sum(len(tok.encode(s, add_bos=False, add_eos=False)) for s in train)
    print(f"Splits: train={len(train)}, val={len(val)}, test={len(test)}")
    print(f"Avg chars/token: {total_chars / total_toks:.2f} (train toks={total_toks:,})")
    print(f"Sample BPE merges (48..72): {tok.tokens[48:72]}")
    print("Sample slips:")
    for s in test[:5]:
        print("---")
        print(s)
