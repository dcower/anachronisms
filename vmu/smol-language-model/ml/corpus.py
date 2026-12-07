"""Real human-written Reddit titles corpus & VSSM v2 BPE tokenizer (V=255, <=6B/tok)
for `r/VMU` — 2020s Reddit hallucinated inside a 1998 Sega Dreamcast VMU (512B RAM).

Datasets (all public, ungated, human-written on HuggingFace):
  - 4 = <ASKRED> (r/ASKRED): derek-thomas/dataset-creator-askreddit (all_days)
  - 5 = <AITA>   (r/AITA):   OsamaBsher/AITA-Reddit-Dataset (train)
  - 6 = <ELI5>   (r/ELI5):   sentence-transformers/eli5 (train)
  - 7 = <DADJOK> (r/DADJOK): shuttie/reddit-dadjokes (train)
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# VSSM v2 fixed control & base tokens (0..51)
ANY_ID = 0       # <ANY> / default <BOS>
BOS_ID = 0
EOS_ID = 1       # <EOS>
NL_ID = 2        # '\n'
SP_ID = 3        # ' '
ASKRED_ID = 4    # r/ASKRED
AITA_ID = 5      # r/AITA
ELI5_ID = 6      # r/ELI5
DADJOK_ID = 7    # r/DADJOK

SUBREDDIT_TO_ID: Dict[str, int] = {
    "ANY": ANY_ID,
    "ASKRED": ASKRED_ID,
    "AITA": AITA_ID,
    "ELI5": ELI5_ID,
    "DADJOK": DADJOK_ID,
}
ID_TO_SUBREDDIT: Dict[int, str] = {v: k for k, v in SUBREDDIT_TO_ID.items()}
SUBREDDIT_LABELS: Dict[int, str] = {
    ANY_ID: "r/ALL",
    ASKRED_ID: "r/ASKRED",
    AITA_ID: "r/AITA",
    ELI5_ID: "r/ELI5",
    DADJOK_ID: "r/DADJOK",
}

SINGLE_CHARS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'\":-")
assert len(SINGLE_CHARS) == 44  # 8 + 44 = 52 base tokens

VOCAB_SIZE = 255
MAX_TOK_BYTES = 6
MAX_LINE_LEN = 12
MAX_LINES = 4
MAX_CHARS = 48

ALLOWED_SET = set(SINGLE_CHARS) | {" "}
BLOCKLIST = (
    "FUCK", "SHIT", "BITCH", "CUNT", "SLUT", "WHORE", "RAPE", "SUICIDE",
    "KILL MYSELF", "NIGGER", "FAGGOT", "RETARD", "PORN", "PENIS", "VAGINA",
    "NSFW", "DICK", "COCK", "PUSSY", "ASS ", "SEXUAL", "MOLEST", "INCEST",
)

HF_SOURCES = [
    ("ASKRED", "derek-thomas/dataset-creator-askreddit", "all_days", "title", 6000, 60000),
    ("AITA", "OsamaBsher/AITA-Reddit-Dataset", "train", "title", 6000, 80000),
    ("ELI5", "sentence-transformers/eli5", "train", "question", 6000, 80000),
    ("DADJOK", "shuttie/reddit-dadjokes", "train", "input", 6000, 60000),
]

DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / "out" / "reddit_corpus_raw.json"
V3_CACHE_PATH = Path(__file__).resolve().parent / "out" / "reddit_corpus_v3_raw.json"
BENCHMARK_TEST_PATH = Path(__file__).resolve().parent / "out" / "benchmark_test.json"


def load_v3_corpus(
    seed: int = 1998,
    v3_cache_path: Path = V3_CACHE_PATH,
    bench_test_path: Path = BENCHMARK_TEST_PATH,
) -> Tuple[List[RedditItem], List[RedditItem], List[RedditItem]]:
    """Load the 139K+ clean dictionary-filtered v3 Reddit corpus + frozen benchmark_test.json.

    Guarantees ZERO overlap between train/val and the frozen 1,199-title benchmark test split.
    """
    bench_raw = json.loads(bench_test_path.read_text())
    test = [RedditItem(x["subreddit"], int(x["sub_id"]), x["text"]) for x in bench_raw]
    test_set = {x.text for x in test}

    raw = json.loads(v3_cache_path.read_text())
    rng = random.Random(seed)
    global_seen = set(test_set)
    train: List[RedditItem] = []
    val: List[RedditItem] = []

    for tag in ("ASKRED", "AITA", "ELI5", "DADJOK"):
        sub_id = SUBREDDIT_TO_ID[tag]
        unique_texts: List[str] = []
        for txt in raw[tag]:
            if txt not in global_seen:
                global_seen.add(txt)
                unique_texts.append(txt)
        rng.shuffle(unique_texts)
        n_val = 500
        val.extend(RedditItem(tag, sub_id, t) for t in unique_texts[:n_val])
        train.extend(RedditItem(tag, sub_id, t) for t in unique_texts[n_val:])

    rng.shuffle(train)
    rng.shuffle(val)
    assert not ({x.text for x in train} & test_set)
    assert not ({x.text for x in val} & test_set)
    assert not ({x.text for x in train} & {x.text for x in val})
    return train, val, test


@dataclass
class RedditItem:
    subreddit: str
    sub_id: int
    text: str  # cleanly word-wrapped <=4 lines x <=12 chars, <=48 chars


def clean_and_wrap(raw: str) -> Optional[str]:
    if not raw:
        return None
    s = raw.strip()
    s = (
        s.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2014", "-")
        .replace("\u2013", "-")
    )
    s = re.sub(r"\s+", " ", s).upper().strip()
    if "[" in s or "]" in s or "HTTP" in s or "WWW." in s or "R/" in s:
        return None
    if not all(ch in ALLOWED_SET for ch in s):
        return None
    if any(bw in s for bw in BLOCKLIST):
        return None
    words = s.split(" ")
    if len(words) < 3 or any(len(w) > MAX_LINE_LEN for w in words):
        return None

    lines: List[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= MAX_LINE_LEN:
            cur = cur + " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if not (2 <= len(lines) <= MAX_LINES):
        return None
    wrapped = "\n".join(lines)
    if not (16 <= len(wrapped) <= MAX_CHARS):
        return None
    return wrapped


def fetch_or_load_reddit_raw(cache_path: Path = DEFAULT_CACHE_PATH) -> Dict[str, List[str]]:
    if cache_path.exists():
        return json.loads(cache_path.read_text())

    from datasets import load_dataset

    out: Dict[str, List[str]] = {}
    for tag, ds_name, split, col, target_n, max_scan in HF_SOURCES:
        ds = load_dataset(ds_name, split=split, streaming=True)
        seen = set()
        items: List[str] = []
        scanned = 0
        for r in ds:
            scanned += 1
            w = clean_and_wrap(str(r.get(col, "") or ""))
            if w and w not in seen:
                if tag == "AITA" and not (w.startswith("AITA") or w.startswith("WIBTA")):
                    continue
                seen.add(w)
                items.append(w)
                if len(items) >= target_n:
                    break
            if scanned >= max_scan:
                break
        out[tag] = items

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(out))
    return out


def build_reddit_corpus(
    seed: int = 1998,
    cache_path: Path = DEFAULT_CACHE_PATH,
) -> Tuple[List[RedditItem], List[RedditItem], List[RedditItem]]:
    """Build strictly deduplicated, stratified train/val/test splits of real Reddit titles."""
    raw = fetch_or_load_reddit_raw(cache_path)
    rng = random.Random(seed)

    global_seen = set()
    train: List[RedditItem] = []
    val: List[RedditItem] = []
    test: List[RedditItem] = []

    for tag in ("ASKRED", "AITA", "ELI5", "DADJOK"):
        sub_id = SUBREDDIT_TO_ID[tag]
        unique_texts: List[str] = []
        for txt in raw[tag]:
            if txt not in global_seen:
                global_seen.add(txt)
                unique_texts.append(txt)
        rng.shuffle(unique_texts)
        n_val = max(250, int(len(unique_texts) * 0.05))
        n_test = max(250, int(len(unique_texts) * 0.05))
        n_train = len(unique_texts) - n_val - n_test

        train.extend(RedditItem(tag, sub_id, t) for t in unique_texts[:n_train])
        val.extend(RedditItem(tag, sub_id, t) for t in unique_texts[n_train : n_train + n_val])
        test.extend(RedditItem(tag, sub_id, t) for t in unique_texts[n_train + n_val :])

    rng.shuffle(train)
    rng.shuffle(val)
    rng.shuffle(test)

    tr_s = {x.text for x in train}
    va_s = {x.text for x in val}
    te_s = {x.text for x in test}
    assert not (tr_s & va_s)
    assert not (tr_s & te_s)
    assert not (va_s & te_s)
    return train, val, test


class TinyBPETokenizer:
    """VSSM v2/v3 BPE tokenizer (V up to 512, <=6..8 ASCII bytes/token) for VMU Flash."""

    def __init__(
        self,
        tokens: List[str],
        merges: List[Tuple[int, int, int]],
        tok_bytes: int = MAX_TOK_BYTES,
    ):
        assert 52 <= len(tokens) <= 512
        self.tokens = tokens
        self.merges = merges
        self.tok_bytes = tok_bytes
        self.tok_to_id: Dict[str, int] = {}
        for i, s in enumerate(tokens):
            if s:
                self.tok_to_id[s] = i
        self._merge_map: Dict[Tuple[int, int], Tuple[int, int]] = {
            (a, b): (rank, new_id) for rank, (a, b, new_id) in enumerate(merges)
        }
        self._line_cache: Dict[str, List[int]] = {}

    @classmethod
    def train(
        cls,
        texts: Sequence[str],
        vocab_size: int = VOCAB_SIZE,
        tok_bytes: int = MAX_TOK_BYTES,
    ) -> "TinyBPETokenizer":
        # 0=<ANY>, 1=<EOS>, 2='\n', 3=' ', 4=<ASKRED>, 5=<AITA>, 6=<ELI5>, 7=<DADJOK>, 8..51=SINGLE_CHARS
        tokens: List[str] = ["", "", "\n", " ", "", "", "", ""] + list(SINGLE_CHARS)
        assert len(tokens) == 52
        char_to_id = {ch: i for i, ch in enumerate(tokens) if ch}

        # Deduplicate lines with frequency counts -> 10x faster exact BPE training on 140K titles!
        line_counts: Counter[str] = Counter()
        for text in texts:
            for line in text.split("\n"):
                if line:
                    line_counts[line] += 1

        seqs: List[Tuple[List[int], int]] = [
            ([char_to_id[ch] for ch in line], cnt) for line, cnt in line_counts.items()
        ]

        merges: List[Tuple[int, int, int]] = []
        while len(tokens) < vocab_size:
            pair_counts: Counter[Tuple[int, int]] = Counter()
            for seq, cnt in seqs:
                for a, b in zip(seq, seq[1:]):
                    if len(tokens[a]) + len(tokens[b]) <= tok_bytes:
                        pair_counts[(a, b)] += cnt
            if not pair_counts:
                break
            best_pair, best_cnt = pair_counts.most_common(1)[0]
            if best_cnt < 2:
                break
            a, b = best_pair
            new_id = len(tokens)
            new_str = tokens[a] + tokens[b]
            assert len(new_str) <= tok_bytes
            tokens.append(new_str)
            merges.append((a, b, new_id))

            new_seqs: List[Tuple[List[int], int]] = []
            for seq, cnt in seqs:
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
                new_seqs.append((out, cnt))
            seqs = new_seqs

        while len(tokens) < vocab_size:
            tokens.append("")
        return cls(tokens, merges, tok_bytes=tok_bytes)

    def _encode_line(self, line: str) -> List[int]:
        cached = self._line_cache.get(line)
        if cached is not None:
            return cached
        seq = [self.tok_to_id[ch] for ch in line]
        mm = self._merge_map
        while len(seq) >= 2:
            best_rank = 10**9
            best_pair = None
            best_new = -1
            for a, b in zip(seq, seq[1:]):
                hit = mm.get((a, b))
                if hit is not None and hit[0] < best_rank:
                    best_rank, best_new = hit
                    best_pair = (a, b)
            if best_pair is None:
                break
            pa, pb = best_pair
            out: List[int] = []
            i = 0
            n = len(seq)
            while i < n:
                if i + 1 < n and seq[i] == pa and seq[i + 1] == pb:
                    out.append(best_new)
                    i += 2
                else:
                    out.append(seq[i])
                    i += 1
            seq = out
        self._line_cache[line] = seq
        return seq

    def encode(
        self,
        text: str,
        start_tok: Optional[int] = BOS_ID,
        add_eos: bool = True,
    ) -> List[int]:
        ids: List[int] = [start_tok] if start_tok is not None else []
        lines = text.split("\n")
        for li, line in enumerate(lines):
            ids.extend(self._encode_line(line))
            if li + 1 < len(lines):
                ids.append(NL_ID)
        if add_eos:
            ids.append(EOS_ID)
        return ids

    def decode(self, ids: Sequence[int]) -> str:
        parts: List[str] = []
        for idx in ids:
            if idx == EOS_ID:
                break
            if idx in (ANY_ID, ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID):
                continue
            if 0 <= idx < len(self.tokens):
                parts.append(self.tokens[idx])
        return "".join(parts)

    def pack_vocab_bytes(self) -> bytes:
        buf = bytearray(len(self.tokens) * self.tok_bytes)
        for i, s in enumerate(self.tokens):
            if not s:
                continue
            b = s.encode("ascii")
            assert len(b) <= self.tok_bytes
            buf[i * self.tok_bytes : i * self.tok_bytes + len(b)] = b
        return bytes(buf)

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps(
                {
                    "vocab_size": len(self.tokens),
                    "tok_bytes": self.tok_bytes,
                    "tokens": self.tokens,
                    "merges": self.merges,
                },
                indent=2,
            )
        )

    @classmethod
    def load(cls, path: Path) -> "TinyBPETokenizer":
        d = json.loads(path.read_text())
        return cls(d["tokens"], [tuple(m) for m in d["merges"]], tok_bytes=d.get("tok_bytes", MAX_TOK_BYTES))


if __name__ == "__main__":
    train, val, test = build_reddit_corpus()
    tok = TinyBPETokenizer.train([x.text for x in train])
    for item in train[:200] + val[:200] + test[:200]:
        ids = tok.encode(item.text, start_tok=item.sub_id)
        dec = tok.decode(ids)
        assert dec == item.text, f"Mismatch: {item.text!r} != {dec!r}"

    total_chars = sum(len(x.text) for x in train)
    total_toks = sum(len(tok.encode(x.text, start_tok=None, add_eos=False)) for x in train)
    print(f"Splits: train={len(train)}, val={len(val)}, test={len(test)}")
    print(f"Avg chars/token: {total_chars / total_toks:.2f} (train toks={total_toks:,})")
    print(f"Sample BPE merges (52..90): {tok.tokens[52:90]}")
    print(f"Sample whole-word merges (180..220): {tok.tokens[180:220]}")
