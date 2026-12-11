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
V4_CACHE_PATH = Path(__file__).resolve().parent / "out" / "reddit_corpus_v4_raw.json"
BENCHMARK_TEST_PATH = Path(__file__).resolve().parent / "out" / "benchmark_test.json"


def _norm_title_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().upper())


def load_v4_corpus(
    seed: int = 1998,
    v4_cache_path: Path = V4_CACHE_PATH,
    v3_cache_path: Path = V3_CACHE_PATH,
    bench_test_path: Path = BENCHMARK_TEST_PATH,
) -> Tuple[List[RedditItem], List[RedditItem], List[RedditItem], List[RedditItem]]:
    """Load expanded clean v4 Reddit corpus + val_v3 + val_v2 + frozen benchmark_test.json.

    Returns (train_v4, val_v3, val_v2, benchmark_test).
    Guarantees ZERO overlap between train_v4 and any of (val_v3, val_v2, benchmark_test).
    """
    _, val_v3, test_bench = load_v3_corpus(seed=seed, v3_cache_path=v3_cache_path, bench_test_path=bench_test_path)
    _, val_v2, _ = build_reddit_corpus(seed=seed)

    forbidden = {_norm_title_key(x.text) for x in list(test_bench) + list(val_v3) + list(val_v2)}
    raw = json.loads(v4_cache_path.read_text())
    rng = random.Random(seed)
    seen = set(forbidden)
    train: List[RedditItem] = []

    for tag in ("ASKRED", "AITA", "ELI5", "DADJOK"):
        sub_id = SUBREDDIT_TO_ID[tag]
        for txt in raw[tag]:
            nk = _norm_title_key(txt)
            if nk not in seen:
                seen.add(nk)
                train.append(RedditItem(tag, sub_id, txt))

    rng.shuffle(train)
    tr_norm = {_norm_title_key(x.text) for x in train}
    assert not (tr_norm & {_norm_title_key(x.text) for x in test_bench}), "Leak into benchmark_test!"
    assert not (tr_norm & {_norm_title_key(x.text) for x in val_v3}), "Leak into val_v3!"
    assert not (tr_norm & {_norm_title_key(x.text) for x in val_v2}), "Leak into val_v2!"
    return train, val_v3, val_v2, test_bench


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
    """VSSM v2/v3/v4 subword tokenizer (BPE or Unigram EM, V up to 512, <=6..8 ASCII bytes/token)."""

    def __init__(
        self,
        tokens: List[str],
        merges: List[Tuple[int, int, int]],
        tok_bytes: int = MAX_TOK_BYTES,
        mode: str = "bpe",
        scores: Optional[List[float]] = None,
    ):
        assert 52 <= len(tokens) <= 1024
        self.tokens = tokens
        self.merges = merges
        self.tok_bytes = tok_bytes
        self.mode = mode
        self.scores = scores
        self.tok_to_id: Dict[str, int] = {}
        for i, s in enumerate(tokens):
            if s:
                self.tok_to_id[s] = i
        self._merge_map: Dict[Tuple[int, int], Tuple[int, int]] = {
            (a, b): (rank, new_id) for rank, (a, b, new_id) in enumerate(merges)
        }
        self._max_piece_len = max((len(s) for s in tokens if s), default=1)
        self._line_cache: Dict[str, List[int]] = {}

    @classmethod
    def train_unigram(
        cls,
        texts: Sequence[str],
        vocab_size: int = VOCAB_SIZE,
        tok_bytes: int = MAX_TOK_BYTES,
        seed_size: int = 4000,
    ) -> "TinyBPETokenizer":
        """Train a Unigram LM (SentencePiece-style Viterbi EM + loss-pruning) tokenizer.

        Zero dead/absorbed intermediate tokens: every slot 52..V-1 is actively useful.
        Base tokens 0..51 are fixed identically to BPE so 100% of ASCII encodes losslessly.
        """
        import math

        base_tokens: List[str] = ["", "", "\n", " ", "", "", "", ""] + list(SINGLE_CHARS)
        assert len(base_tokens) == 52
        base_chars = {s for s in base_tokens if s and s != "\n"}

        line_counts: Counter[str] = Counter()
        for text in texts:
            for line in text.split("\n"):
                if line:
                    line_counts[line] += 1

        # 1. Seed candidate substrings (len 2..tok_bytes) by frequency
        substr_counts: Counter[str] = Counter()
        for line, cnt in line_counts.items():
            L = len(line)
            for i in range(L):
                end_max = min(L, i + tok_bytes)
                for j in range(i + 2, end_max + 1):
                    substr_counts[line[i:j]] += cnt

        top_cands = [s for s, _ in substr_counts.most_common(seed_size)]
        pieces: List[str] = list(base_chars) + [s for s in top_cands if s not in base_chars]
        # Initial log-probs from raw counts
        char_counts: Counter[str] = Counter()
        for line, cnt in line_counts.items():
            for ch in line:
                char_counts[ch] += cnt
        raw_c = {s: (char_counts[s] if len(s) == 1 else substr_counts[s]) for s in pieces}
        tot_c = sum(raw_c.values()) + len(pieces)
        log_p: Dict[str, float] = {s: math.log((raw_c[s] + 1.0) / tot_c) for s in pieces}

        lines_list = list(line_counts.items())
        # Cap E-step line pool to top 60K unique lines during pruning for speed (covers >95% corpus mass)
        lines_list.sort(key=lambda kv: kv[1], reverse=True)
        prune_lines = lines_list[:60000]
        target_extra = vocab_size - 52

        def viterbi_segment(line: str, lp_map: Dict[str, float], max_l: int, forbid: Optional[str] = None) -> Tuple[List[str], float]:
            n = len(line)
            dp = [-1e18] * (n + 1)
            back = [0] * (n + 1)
            dp[0] = 0.0
            for i in range(n):
                base_score = dp[i]
                if base_score <= -1e17:
                    continue
                lim = min(n, i + max_l)
                for j in range(i + 1, lim + 1):
                    sub = line[i:j]
                    if sub == forbid:
                        continue
                    sc = lp_map.get(sub)
                    if sc is not None:
                        cand = base_score + sc
                        if cand > dp[j]:
                            dp[j] = cand
                            back[j] = i
            out: List[str] = []
            cur = n
            while cur > 0:
                prev = back[cur]
                out.append(line[prev:cur])
                cur = prev
            out.reverse()
            return out, dp[n]

        def run_em(lp_map: Dict[str, float], pool: List[Tuple[str, int]], iters: int = 2) -> Tuple[Dict[str, float], Counter[str]]:
            max_l = tok_bytes
            counts: Counter[str] = Counter()
            for _ in range(iters):
                counts = Counter()
                for line, cnt in pool:
                    seg, _ = viterbi_segment(line, lp_map, max_l)
                    for tok in seg:
                        counts[tok] += cnt
                tot = sum(counts.values()) + 0.1 * len(lp_map)
                lp_map = {s: math.log((counts[s] + 0.1) / tot) for s in lp_map}
            return lp_map, counts

        # 2. Iterative EM + loss-based pruning down to target_extra non-base tokens
        while len(log_p) - len(base_chars) > target_extra:
            log_p, counts = run_em(log_p, prune_lines, iters=2)
            non_base = [s for s in log_p if s not in base_chars]
            # First drop any zero-count pieces immediately
            zero_pieces = [s for s in non_base if counts[s] == 0]
            if zero_pieces:
                cur_extra = len(non_base)
                can_drop = cur_extra - target_extra
                for s in zero_pieces[:can_drop]:
                    del log_p[s]
                if len(log_p) - len(base_chars) <= target_extra:
                    break
                non_base = [s for s in log_p if s not in base_chars]

            # Estimate NLL loss delta for removing each piece
            losses: List[Tuple[float, str]] = []
            for s in non_base:
                _, alt_lp = viterbi_segment(s, log_p, tok_bytes, forbid=s)
                delta = counts[s] * (log_p[s] - alt_lp)
                losses.append((delta, s))
            losses.sort(key=lambda x: x[0])
            cur_extra = len(non_base)
            # Prune 25% of excess per round (at least 1, never overshoot target)
            n_drop = min(cur_extra - target_extra, max(1, int(cur_extra * 0.25)))
            for _, s in losses[:n_drop]:
                del log_p[s]

        # 3. Final EM convergence on FULL corpus lines
        log_p, final_counts = run_em(log_p, lines_list, iters=4)
        extra_pieces = [s for s in log_p if s not in base_chars]
        extra_pieces.sort(key=lambda s: (-final_counts[s], s))
        tokens = list(base_tokens) + extra_pieces[:target_extra]
        while len(tokens) < vocab_size:
            tokens.append("")

        scores = [-1e9] * len(tokens)
        for i, s in enumerate(tokens):
            if s and s in log_p:
                scores[i] = round(float(log_p[s]), 6)
        return cls(tokens, merges=[], tok_bytes=tok_bytes, mode="unigram", scores=scores)

    @classmethod
    def train_pruned_bpe(
        cls,
        texts: Sequence[str],
        vocab_size: int = VOCAB_SIZE,
        tok_bytes: int = MAX_TOK_BYTES,
        oversample: int = 48,
    ) -> "TinyBPETokenizer":
        """Train BPE to vocab_size+oversample, prune dead/absorbed merges, fit Viterbi EM scores.

        Preserves BPE's strong 2-3 char bigram coverage (low single-char fallback) while
        eliminating dead/absorbed intermediate merges (like WIB=0, WIBT, AVOR, GIR, FAM).
        """
        import math

        raw_bpe = cls.train(texts, vocab_size=vocab_size + oversample, tok_bytes=tok_bytes)
        line_counts: Counter[str] = Counter()
        for text in texts:
            for line in text.split("\n"):
                if line:
                    line_counts[line] += 1

        tok_counts: Counter[int] = Counter()
        for line, cnt in line_counts.items():
            for tid in raw_bpe._encode_line(line):
                tok_counts[tid] += cnt

        extra = [
            (tok_counts[i], raw_bpe.tokens[i])
            for i in range(52, len(raw_bpe.tokens))
            if raw_bpe.tokens[i]
        ]
        extra.sort(key=lambda x: (-x[0], x[1]))
        kept = [s for _, s in extra[: vocab_size - 52]]
        base_tokens: List[str] = ["", "", "\n", " ", "", "", "", ""] + list(SINGLE_CHARS)
        tokens = base_tokens + kept
        while len(tokens) < vocab_size:
            tokens.append("")

        t2i = {s: i for i, s in enumerate(tokens) if s}
        init_c: Counter[int] = Counter()
        for i, s in enumerate(tokens):
            if s:
                old_id = raw_bpe.tok_to_id.get(s)
                init_c[i] = max(1, tok_counts[old_id] if old_id is not None else 1)
        tot = sum(init_c.values())
        scores = [math.log(init_c[i] / tot) if s else -1e9 for i, s in enumerate(tokens)]

        lines_list = list(line_counts.items())
        for _ in range(3):
            em_c: Counter[int] = Counter()
            for line, cnt in lines_list:
                n = len(line)
                dp = [-1e18] * (n + 1)
                bp = [0] * (n + 1)
                bi = [0] * (n + 1)
                dp[0] = 0.0
                for i in range(n):
                    bs = dp[i]
                    if bs <= -1e17:
                        continue
                    for j in range(i + 1, min(n, i + tok_bytes) + 1):
                        tid = t2i.get(line[i:j])
                        if tid is not None and bs + scores[tid] > dp[j]:
                            dp[j] = bs + scores[tid]
                            bp[j] = i
                            bi[j] = tid
                cur = n
                while cur > 0:
                    em_c[bi[cur]] += cnt
                    cur = bp[cur]
            tot = sum(em_c.values()) + 0.1 * len(t2i)
            scores = [round(math.log((em_c[i] + 0.1) / tot), 6) if s else -1e9 for i, s in enumerate(tokens)]
        return cls(tokens, merges=[], tok_bytes=tok_bytes, mode="unigram", scores=scores)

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

        seqs: List[List[int]] = []
        seq_cnts: List[int] = []
        for line, cnt in line_counts.items():
            seqs.append([char_to_id[ch] for ch in line])
            seq_cnts.append(cnt)

        # Fast exact incremental pair-count index (~15x faster than rescanning all lines per merge!)
        pair_counts: Counter[Tuple[int, int]] = Counter()
        pair_lines: Dict[Tuple[int, int], set[int]] = {}
        for li, seq in enumerate(seqs):
            cnt = seq_cnts[li]
            for a, b in zip(seq, seq[1:]):
                if len(tokens[a]) + len(tokens[b]) <= tok_bytes:
                    p = (a, b)
                    pair_counts[p] += cnt
                    s = pair_lines.get(p)
                    if s is None:
                        pair_lines[p] = {li}
                    else:
                        s.add(li)

        merges: List[Tuple[int, int, int]] = []
        while len(tokens) < vocab_size:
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

            affected = list(pair_lines.pop(best_pair, ()))
            pair_counts.pop(best_pair, None)

            for li in affected:
                old_seq = seqs[li]
                cnt = seq_cnts[li]
                # Check if best_pair still present
                has_pair = False
                for x, y in zip(old_seq, old_seq[1:]):
                    if x == a and y == b:
                        has_pair = True
                        break
                if not has_pair:
                    continue
                # Subtract old pairs
                for x, y in zip(old_seq, old_seq[1:]):
                    p = (x, y)
                    if p in pair_counts:
                        nc = pair_counts[p] - cnt
                        if nc <= 0:
                            del pair_counts[p]
                        else:
                            pair_counts[p] = nc
                # Merge occurrences of (a, b) -> new_id
                out: List[int] = []
                i = 0
                n = len(old_seq)
                while i < n:
                    if i + 1 < n and old_seq[i] == a and old_seq[i + 1] == b:
                        out.append(new_id)
                        i += 2
                    else:
                        out.append(old_seq[i])
                        i += 1
                seqs[li] = out
                # Add new pairs
                for x, y in zip(out, out[1:]):
                    if len(tokens[x]) + len(tokens[y]) <= tok_bytes:
                        p = (x, y)
                        pair_counts[p] += cnt
                        s = pair_lines.get(p)
                        if s is None:
                            pair_lines[p] = {li}
                        else:
                            s.add(li)

        while len(tokens) < vocab_size:
            tokens.append("")
        return cls(tokens, merges, tok_bytes=tok_bytes)

    def _encode_line(self, line: str) -> List[int]:
        cached = self._line_cache.get(line)
        if cached is not None:
            return cached
        if self.mode == "unigram" and self.scores is not None:
            n = len(line)
            dp = [-1e18] * (n + 1)
            back_pos = [0] * (n + 1)
            back_id = [0] * (n + 1)
            dp[0] = 0.0
            t2i = self.tok_to_id
            scores = self.scores
            max_l = self._max_piece_len
            for i in range(n):
                base_sc = dp[i]
                if base_sc <= -1e17:
                    continue
                lim = min(n, i + max_l)
                for j in range(i + 1, lim + 1):
                    tid = t2i.get(line[i:j])
                    if tid is not None:
                        cand = base_sc + scores[tid]
                        if cand > dp[j]:
                            dp[j] = cand
                            back_pos[j] = i
                            back_id[j] = tid
            seq: List[int] = []
            cur = n
            while cur > 0:
                seq.append(back_id[cur])
                cur = back_pos[cur]
            seq.reverse()
            self._line_cache[line] = seq
            return seq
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
        payload = {
            "vocab_size": len(self.tokens),
            "tok_bytes": self.tok_bytes,
            "mode": self.mode,
            "tokens": self.tokens,
            "merges": self.merges,
        }
        if self.scores is not None:
            payload["scores"] = self.scores
        path.write_text(json.dumps(payload, indent=2))

    @classmethod
    def load(cls, path: Path) -> "TinyBPETokenizer":
        d = json.loads(path.read_text())
        return cls(
            d["tokens"],
            [tuple(m) for m in d.get("merges", [])],
            tok_bytes=d.get("tok_bytes", MAX_TOK_BYTES),
            mode=d.get("mode", "bpe"),
            scores=d.get("scores"),
        )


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
