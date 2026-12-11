"""Build expanded, clean, strictly leak-free v4 Reddit titles corpus from HuggingFace.

Guarantees:
  - ZERO overlap with frozen benchmark_test.json (exact or whitespace-normalized)
  - ZERO overlap with val_v2 (1,199 unfiltered) and val_v3 (2,000 dict-cleaned)
  - Preserves all 137,444 train_v3 titles + adds newly streamed HF titles whose
    words are all in the English dictionary OR common across Reddit (>= 8 titles)
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Set

from datasets import load_dataset

from corpus import (
    BENCHMARK_TEST_PATH,
    V3_CACHE_PATH,
    build_reddit_corpus,
    clean_and_wrap,
    load_v3_corpus,
)

OUT_DIR = Path(__file__).resolve().parent / "out"
V4_CACHE_PATH = OUT_DIR / "reddit_corpus_v4_raw.json"

HF_V4_SOURCES = [
    ("ASKRED", "derek-thomas/dataset-creator-askreddit", "all_days", "title", 100000, 600000),
    ("AITA", "OsamaBsher/AITA-Reddit-Dataset", "train", "title", 100000, 600000),
    ("ELI5", "sentence-transformers/eli5", "train", "question", 100000, 600000),
    ("DADJOK", "shuttie/reddit-dadjokes", "train", "input", 100000, 600000),
]


def norm_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().upper())


def load_english_dict(train_v3_texts: List[str]) -> Set[str]:
    words: Set[str] = set()
    dict_path = Path("/usr/share/dict/words")
    if dict_path.exists():
        for line in dict_path.read_text(errors="ignore").splitlines():
            w = line.strip().upper()
            if w.isalpha():
                words.add(w)
    for t in train_v3_texts:
        for w in t.replace("\n", " ").split():
            clean = w.strip(".,!?'\":-")
            if clean:
                words.add(clean)
    return words


def is_clean_word(w: str, eng_dict: Set[str], freq: Counter[str], min_freq: int = 8) -> bool:
    clean = w.strip(".,!?'\":-")
    if not clean:
        return True
    if clean in eng_dict:
        return True
    if clean.isdigit():
        return True
    if re.fullmatch(r"[0-9]+(ST|ND|RD|TH|S|K|M|AM|PM|YR|YRS|F|M)?", clean):
        return True
    if clean.endswith("'S") and clean[:-2] in eng_dict:
        return True
    if clean.endswith("S'") and clean[:-1] in eng_dict:
        return True
    if "-" in clean:
        parts = [p for p in clean.split("-") if p]
        if parts and all((p in eng_dict or p.isdigit() or freq[p] >= min_freq) for p in parts):
            return True
    if freq[clean] >= min_freq:
        return True
    return False


def main() -> None:
    t0 = time.time()
    train_v3, val_v3, test_bench = load_v3_corpus(seed=1998)
    _, val_v2, test_v2 = build_reddit_corpus(seed=1998)

    forbidden_norm: Set[str] = set()
    for it in list(test_bench) + list(test_v2) + list(val_v2) + list(val_v3):
        forbidden_norm.add(norm_key(it.text))
    print(f"Loaded {len(forbidden_norm):,} forbidden (test + val_v2 + val_v3) normalized titles.", flush=True)

    # Seed with existing v3 train titles
    v3_by_sub: Dict[str, List[str]] = {tag: [] for tag in ("ASKRED", "AITA", "ELI5", "DADJOK")}
    for it in train_v3:
        nk = norm_key(it.text)
        if nk not in forbidden_norm:
            v3_by_sub[it.subreddit].append(it.text)

    raw_candidates: Dict[str, List[str]] = {tag: [] for tag in ("ASKRED", "AITA", "ELI5", "DADJOK")}
    global_seen: Set[str] = set(forbidden_norm)
    for tag, items in v3_by_sub.items():
        for t in items:
            global_seen.add(norm_key(t))

    word_doc_freq: Counter[str] = Counter()

    for tag, ds_name, split, col, target_new, max_scan in HF_V4_SOURCES:
        ts = time.time()
        print(f"Streaming {tag} ({ds_name}, split={split}, col={col})...", flush=True)
        ds = load_dataset(ds_name, split=split, streaming=True)
        cands: List[str] = []
        scanned = 0
        for row in ds:
            scanned += 1
            w = clean_and_wrap(str(row.get(col, "") or ""))
            if w:
                if tag == "AITA" and not (w.startswith("AITA") or w.startswith("WIBTA")):
                    pass
                else:
                    nk = norm_key(w)
                    if nk not in global_seen:
                        global_seen.add(nk)
                        cands.append(w)
                        toks = {tok.strip(".,!?'\":-") for tok in w.replace("\n", " ").split()}
                        for tok in toks:
                            if tok:
                                word_doc_freq[tok] += 1
                        if len(cands) >= target_new:
                            break
            if scanned >= max_scan:
                break
        raw_candidates[tag] = cands
        print(
            f"  {tag}: scanned={scanned:,}, existing_v3={len(v3_by_sub[tag]):,}, "
            f"new_cands={len(cands):,} ({time.time()-ts:.1f}s)",
            flush=True,
        )

    eng_dict = load_english_dict([it.text for it in train_v3])
    print(f"English dict + v3 vocab size: {len(eng_dict):,}", flush=True)

    # Filter new candidates: every word must be in eng_dict or appear in >= 8 distinct titles
    out: Dict[str, List[str]] = {}
    for tag in ("ASKRED", "AITA", "ELI5", "DADJOK"):
        kept = list(v3_by_sub[tag])
        added = 0
        for w in raw_candidates[tag]:
            words = w.replace("\n", " ").split()
            if all(is_clean_word(tok, eng_dict, word_doc_freq, min_freq=8) for tok in words):
                kept.append(w)
                added += 1
        out[tag] = kept
        print(f"  FINAL {tag}: {len(kept):,} titles (+{added:,} new)", flush=True)

    # Double-check ZERO overlap with benchmark_test, val_v2, val_v3
    test_norm = {norm_key(x.text) for x in test_bench}
    val_norm = {norm_key(x.text) for x in val_v2} | {norm_key(x.text) for x in val_v3}
    all_out_norm = {norm_key(t) for lst in out.values() for t in lst}
    assert not (all_out_norm & test_norm), "LEAK into benchmark_test!"
    assert not (all_out_norm & val_norm), "LEAK into val!"

    V4_CACHE_PATH.write_text(json.dumps(out))
    total = sum(len(v) for v in out.values())
    print(f"Saved {V4_CACHE_PATH} with {total:,} leak-free training titles in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
