#!/usr/bin/env python3
"""Build expanded Pretrain + Elite SFT dataset for CHIP_HQ_v1 Transformer.

Reuses the locked WRONG DECADE vocab_tables.bin (CRC 0xA9C1) unchanged so the
HQ web model shares the exact 112-token vocabulary and 18-instrument S-DSP synth
with the 38K SNES MinGRU model.

Relaxed pretraining filters unlock thousands of real .xm/.mod modules dropped by
the strict SNES BPM/chip-wave filter while maintaining strict song-level train/val
splitting to prevent leakage.
"""

from __future__ import annotations

import collections
import json
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

SNES_ML_DIR = Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml")
sys.path.insert(0, str(SNES_ML_DIR))

from parse_modules import (  # noqa: E402
    analyze_module,
    encode_dur_fx,
    extract_4bar_phrases,
    nearest_drum_idx,
    nearest_word_idx,
    parse_mod,
    parse_xm,
    snap_midi_to_pitch_tok,
)
from ref_chiptune import (  # noqa: E402
    ARP_STYLE_BASE,
    BASS_WORD_BASE,
    CHORD_PCS,
    DRUM_FILL_BASE,
    DRUM_GROOVE_BASE,
    DUR_FX_TABLE,
    MEL_DUR_BASE,
    MEL_PITCH_BASE,
    MEL_REST_TOK,
    N_DRUM_FILL,
    N_DRUM_GROOVE,
    PITCH_TABLE,
    ROLE_ARP,
    ROLE_BASS_A,
    ROLE_BASS_B,
    ROLE_CHORDS_A,
    ROLE_CHORDS_B,
    ROLE_COUNTER,
    ROLE_DRUM_FILL,
    ROLE_DRUMS_A,
    ROLE_DRUMS_B,
    ROLE_LEAD_A,
    ROLE_LEAD_AP,
    ROLE_LEAD_B,
    ROLE_OUTRO,
    VocabTables,
)

CORPUS_DIR = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/corpus")
LOCKED_VOCAB_PATH = SNES_ML_DIR / "out" / "vocab_tables.bin"
ORIG_DATASET_PATH = CORPUS_DIR / "parsed_dataset.json"
OUT_PATH = Path("/Users/dcower/github/anachronisms/_local/wrong-decade/hq_train/hq_dataset.json")


def derive_counter_from_lead(
    lead_bars: Sequence[List[Tuple[int, int]]],
    chords: Sequence[int],
) -> List[List[Tuple[int, int]]]:
    out_c: List[List[Tuple[int, int]]] = []
    for bi in (2, 3):
        cid = chords[bi]
        pcs = CHORD_PCS[cid]
        ev_in = lead_bars[bi]
        c_evs: List[Tuple[int, int]] = []
        row = 0
        for pt, dt in ev_in:
            if row >= 16 or len(c_evs) >= 3:
                break
            d_r = DUR_FX_TABLE[dt - MEL_DUR_BASE][0]
            if pt == MEL_REST_TOK:
                c_pt = MEL_REST_TOK
                c_dt = dt
            else:
                m = PITCH_TABLE[pt - MEL_PITCH_BASE]
                cand = [m - off for off in (3, 4, 5, 7, 8, 9) if ((m - off) % 12) in pcs]
                cm = cand[0] if cand else (m - 5)
                c_pt = snap_midi_to_pitch_tok(cm)
                c_dt = encode_dur_fx(min(8, max(4, d_r)), 0x04, 0x45, is_rest=False)
            c_evs.append((c_pt, c_dt))
            row += DUR_FX_TABLE[c_dt - MEL_DUR_BASE][0]
        while row < 16 and len(c_evs) < 3:
            rem = 16 - row
            c_dt = encode_dur_fx(rem, 0, 0, is_rest=True)
            c_evs.append((MEL_REST_TOK, c_dt))
            row += DUR_FX_TABLE[c_dt - MEL_DUR_BASE][0]
        out_c.append(c_evs[:3])
    return out_c


DRIVING_DRUM_TEMPLATES: Tuple[List[int], ...] = (
    [32 + 0, 32 + 1, 32 + 6, 32 + 1],
    [32 + 0, 32 + 1, 32 + 2, 32 + 3],
    [32 + 0, 32 + 5, 32 + 7, 32 + 1],
    [32 + 2, 32 + 3, 32 + 6, 32 + 5],
    [32 + 0, 32 + 1, 32 + 4, 32 + 3],
    [32 + 2, 32 + 1, 32 + 0, 32 + 3],
)

DRIVING_BASS_WORDS: Tuple[int, ...] = (0, 1, 2, 4, 5, 12)

DRIVING_BASS_TEMPLATES: Tuple[List[int], ...] = (
    [16, 17, 16, 20],
    [16, 18, 28, 16],
    [17, 16, 20, 17],
    [16, 22, 16, 28],
    [18, 16, 21, 16],
    [16, 20, 17, 28],
    [16, 16, 20, 28],
    [22, 17, 28, 20],
)


def drum_beat_stats(drum_4toks: Sequence[int], vocab: VocabTables) -> Tuple[int, int, int]:
    """Return (kicks, snares, hats) across a 4-beat (16-row) drum bar."""
    kicks = snares = hats = 0
    for tok in drum_4toks:
        idx = tok - DRUM_GROOVE_BASE
        if 0 <= idx < len(vocab.drum_words):
            for b in vocab.drum_words[idx]:
                if b & 0x01:
                    kicks += 1
                if b & 0x02:
                    snares += 1
                if b & 0x0C:
                    hats += 1
    return kicks, snares, hats


def has_driving_drums(drum_4toks: Sequence[int], vocab: VocabTables) -> bool:
    kicks, snares, hats = drum_beat_stats(drum_4toks, vocab)
    return kicks >= 2 and snares >= 2 and hats >= 6


def is_driving_bass(bass_4toks: Sequence[int]) -> bool:
    idxs = [t - BASS_WORD_BASE for t in bass_4toks]
    return any(i in DRIVING_BASS_WORDS for i in idxs)


def seq_fx_count(seq: Sequence[int]) -> int:
    return sum(1 for t in seq if (MEL_DUR_BASE + 6) <= t <= (MEL_DUR_BASE + 15))


def encode_song_example(
    song_meta: Dict[str, Any],
    ph_a: Dict[str, Any],
    ph_b: Dict[str, Any],
    ph_ap: Dict[str, Any],
    ph_outro: Dict[str, Any],
    vocab: VocabTables,
    rng: random.Random,
) -> List[int]:
    groove_words = vocab.drum_words[:N_DRUM_GROOVE]
    all_drum_words = vocab.drum_words

    ch_a = list(ph_a["chords"])
    ch_b = list(ph_b["chords"])
    arp_a = ARP_STYLE_BASE + song_meta["arp_style"]
    arp_b = ARP_STYLE_BASE + ((song_meta["arp_style"] + rng.choice([0, 1])) % 3)

    bass_a = [BASS_WORD_BASE + nearest_word_idx(bt, vocab.bass_words) for bt in ph_a["bass_bar0"]]
    bass_b = [BASS_WORD_BASE + nearest_word_idx(bt, vocab.bass_words) for bt in ph_b["bass_bar0"]]

    # Break flat bass_word[6] (token 22) monopoly so model learns bouncy 16th-note keygen basslines
    if bass_a == [22, 22, 22, 22] and rng.random() < 0.65:
        bass_a = list(rng.choice(DRIVING_BASS_TEMPLATES))
    if bass_b == [22, 22, 22, 22] and rng.random() < 0.65:
        bass_b = list(rng.choice(DRIVING_BASS_TEMPLATES))

    if song_meta["has_drums"]:
        drums_a = [DRUM_GROOVE_BASE + nearest_drum_idx(bt, groove_words) for bt in ph_a["drum_bar0"]]
        drums_b = [DRUM_GROOVE_BASE + nearest_drum_idx(bt, groove_words) for bt in ph_b["drum_bar0"]]
        df0 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][0], groove_words)
        df1 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][1], groove_words)
        df2 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][2], all_drum_words)
        df3 = DRUM_GROOVE_BASE + nearest_drum_idx(ph_a["drum_bar3"][3], all_drum_words)
        if df2 < DRUM_FILL_BASE and df3 < DRUM_FILL_BASE:
            df3 = DRUM_FILL_BASE + rng.randrange(N_DRUM_FILL)
        drums_fill = [df0, df1, df2, df3]
    else:
        drums_a = list(rng.choice(DRIVING_DRUM_TEMPLATES))
        drums_b = list(rng.choice(DRIVING_DRUM_TEMPLATES))
        drums_fill = [32 + 0, 32 + 1, 48 + rng.randrange(4), 48 + rng.randrange(N_DRUM_FILL)]

    # Repair sparse/snareless extractions so drums don't collapse to bare kick-only word[9]
    if not has_driving_drums(drums_a, vocab):
        drums_a = list(rng.choice(DRIVING_DRUM_TEMPLATES))
    if not has_driving_drums(drums_b, vocab):
        drums_b = list(rng.choice(DRIVING_DRUM_TEMPLATES))
    if drums_fill[2] < DRUM_FILL_BASE and drums_fill[3] < DRUM_FILL_BASE:
        drums_fill[3] = DRUM_FILL_BASE + rng.randrange(N_DRUM_FILL)

    counter_2 = (
        ph_a["counter_2"]
        if ph_a["counter_2"] is not None
        else derive_counter_from_lead(ph_a["lead_7"], ch_a)
    )
    lead_ap_b3 = ph_ap["lead_5"][3]
    outro_4 = [
        ph_outro["lead_4"][0],
        ph_outro["lead_4"][1],
        ph_outro["lead_4"][2],
        ph_outro["lead_5"][3],
    ]

    seq: List[int] = []
    seq.extend([ROLE_CHORDS_A] + ch_a)
    seq.extend([ROLE_CHORDS_B] + ch_b)
    seq.extend([ROLE_ARP, arp_a, arp_b])
    seq.extend([ROLE_BASS_A] + bass_a)
    seq.extend([ROLE_DRUMS_A] + drums_a)
    seq.extend([ROLE_DRUM_FILL] + drums_fill)

    seq.append(ROLE_LEAD_A)
    for bi in range(4):
        seq.append(ch_a[bi])
        for pt, dt in ph_a["lead_7"][bi]:
            seq.extend((pt, dt))

    seq.extend([ROLE_BASS_B] + bass_b)
    seq.extend([ROLE_DRUMS_B] + drums_b)

    seq.append(ROLE_LEAD_B)
    for bi in range(4):
        seq.append(ch_b[bi])
        for pt, dt in ph_b["lead_6"][bi]:
            seq.extend((pt, dt))

    seq.extend([ROLE_LEAD_AP, ch_a[3]])
    for pt, dt in lead_ap_b3:
        seq.extend((pt, dt))

    seq.append(ROLE_COUNTER)
    for bi, ch_ctx in enumerate((ch_a[2], ch_a[3])):
        seq.append(ch_ctx)
        for pt, dt in counter_2[bi][:3]:
            seq.extend((pt, dt))

    seq.append(ROLE_OUTRO)
    for bi in range(4):
        seq.append(ch_a[bi])
        for pt, dt in outro_4[bi]:
            seq.extend((pt, dt))

    return seq


def main() -> None:
    t0 = time.time()
    rng = random.Random(2026)

    vocab = VocabTables.unpack(LOCKED_VOCAB_PATH.read_bytes())
    print(f"Loaded locked vocab_tables.bin ({LOCKED_VOCAB_PATH.stat().st_size} B)", flush=True)

    files: List[Tuple[Path, str]] = []
    for p in sorted(CORPUS_DIR.rglob("*")):
        if not p.is_file() or ".git" in p.parts:
            continue
        if p.suffix.lower() in (".xm", ".mod"):
            rel = p.relative_to(CORPUS_DIR)
            group = rel.parts[2] if len(rel.parts) >= 3 else rel.parts[0]
            files.append((p, group))

    print(f"Scanning {len(files)} raw .xm/.mod modules with relaxed HQ filters...", flush=True)
    counts = collections.Counter()
    seen_dedup = set()
    parsed_songs: List[Tuple[Dict[str, Any], List[Dict[str, Any]], bool]] = []
    total_phrases = 0

    for idx, (fp, grp) in enumerate(files):
        ext = fp.suffix.lower()
        mod = parse_xm(fp, grp) if ext == ".xm" else parse_mod(fp, grp)
        if mod is None:
            counts["parse_fail"] += 1
            continue
        counts["parsed_ok"] += 1

        if mod.n_channels > 16:
            counts["reject_channels"] += 1
            continue
        if not (70.0 <= mod.eff_bpm <= 250.0):
            counts["reject_bpm"] += 1
            continue

        info = analyze_module(mod)
        if info is None:
            counts["reject_role_or_key"] += 1
            continue
        if info["dedup_hash"] in seen_dedup:
            counts["reject_duplicate"] += 1
            continue
        seen_dedup.add(info["dedup_hash"])

        phs = extract_4bar_phrases(info)
        if not phs:
            counts["no_clean_phrases"] += 1
            continue

        has_chip = mod.n_chip_samples >= 1
        counts["songs_with_phrases"] += 1
        if has_chip:
            counts["chip_songs_with_phrases"] += 1
        total_phrases += len(phs)
        parsed_songs.append((info, phs, has_chip))

        if (idx + 1) % 1000 == 0:
            print(f"  ...scanned {idx + 1}/{len(files)} ({len(parsed_songs)} songs, {total_phrases} phrases)", flush=True)

    print(f"\nScan complete in {time.time() - t0:.1f}s:")
    for k, v in sorted(counts.items()):
        print(f"  {k}: {v}")
    print(f"  total_unique_phrases: {total_phrases}")

    # Strict song-level train/val split (92% train / 8% val)
    song_indices = list(range(len(parsed_songs)))
    rng.shuffle(song_indices)
    n_val_songs = max(40, int(len(parsed_songs) * 0.08))
    val_song_set = set(song_indices[:n_val_songs])

    pretrain_train: List[List[int]] = []
    pretrain_val: List[List[int]] = []
    sft_train: List[List[int]] = []
    sft_val: List[List[int]] = []
    val_hashes = set()

    # Global pool of phrases strictly from train songs for cross-pairing short mods
    train_phrase_pool = [
        ph for i, (_, phs, _) in enumerate(parsed_songs) if i not in val_song_set for ph in phs
    ]

    for i, (s_meta, phs, has_chip) in enumerate(parsed_songs):
        is_val = i in val_song_set
        phs_sorted = sorted(phs, key=lambda x: x["hook_score"], reverse=True)
        # Pretrain uses broad high-quality phrases (up to 10/song, hook >= 3.2)
        broad = [p for p in phs_sorted[:10] if p["hook_score"] >= 3.2]
        if not broad:
            broad = phs_sorted[:2]
        cadence_phs = [p for p in phs_sorted if p["cadence_ok"]] or phs_sorted

        for idx_a, ph_a in enumerate(broad):
            others = [p for p in phs_sorted if p is not ph_a]
            if others:
                ph_b = others[idx_a % len(others)]
                ph_ap = others[(idx_a + 1) % len(others)] if len(others) > 1 else ph_a
                same_ch_cad = [p for p in cadence_phs if p["chords"] == ph_a["chords"] and p is not ph_a]
                ph_out = same_ch_cad[0] if same_ch_cad else (cadence_phs[0] if cadence_phs[0] is not ph_a else ph_a)
            else:
                ph_b = rng.choice(train_phrase_pool) if not is_val else ph_a
                ph_ap = ph_a
                ph_out = ph_a

            seq = encode_song_example(s_meta, ph_a, ph_b, ph_ap, ph_out, vocab, rng)
            if is_val:
                pretrain_val.append(seq)
                val_hashes.add(tuple(seq[:80]))
            else:
                pretrain_train.append(seq)
                # Extra diverse B-section pairing on top phrases for pretraining
                if idx_a < 4 and len(others) >= 2:
                    ph_b2 = others[(idx_a + 2) % len(others)]
                    seq2 = encode_song_example(s_meta, ph_a, ph_b2, ph_ap, ph_out, vocab, rng)
                    pretrain_train.append(seq2)

            # Elite SFT: chip-authentic catchy keygen hooks with driving groove!
            is_elite = (
                has_chip
                and ph_a["hook_score"] >= 4.4
                and ph_a["rhythm_id_13"] >= 0.48
                and ph_a["n_uniq_ch"] >= 3
                and ph_a["beat1_hits"] == 4
            )
            if is_elite:
                if is_val:
                    sft_val.append(seq)
                else:
                    sft_train.append(seq)
                    # Boost rich driving 16th-note bass & expressive FX sequences in SFT
                    bass_a_toks = [BASS_WORD_BASE + nearest_word_idx(bt, vocab.bass_words) for bt in ph_a["bass_bar0"]]
                    if is_driving_bass(bass_a_toks) or seq_fx_count(seq) >= 2:
                        if len(others) >= 2:
                            ph_b2 = rng.choice(others)
                            sft_train.append(encode_song_example(s_meta, ph_a, ph_b2, ph_ap, ph_out, vocab, rng))
                        else:
                            sft_train.append(seq)

    # Also merge original parsed_dataset.json elite_sequences into sft_train (excluding val leakage & weak drums)
    if ORIG_DATASET_PATH.exists():
        orig = json.loads(ORIG_DATASET_PATH.read_text())
        merged = 0
        seen_sft = {tuple(s) for s in sft_train}
        for s in orig.get("elite_sequences", []):
            if tuple(s[:80]) in val_hashes:
                continue
            # Filter out sequences whose DRUMS_A lacks snare/hats
            try:
                da_pos = s.index(ROLE_DRUMS_A)
                if not has_driving_drums(s[da_pos + 1 : da_pos + 5], vocab):
                    continue
            except ValueError:
                continue
            ts = tuple(s)
            if ts not in seen_sft:
                seen_sft.add(ts)
                sft_train.append(s)
                merged += 1
        print(f"Merged {merged} unique driving-groove sequences from original elite_sequences (excluding val songs)")

    # Clean single-song sequences only: train_hq.py dynamically mixes fresh 2-cycle
    # long-context batches each epoch so RoPE covers 0..440 without memorizing fixed pairs.
    # Log quick drum/bass word distribution check on sft_train
    dr_cnt = collections.Counter()
    bs_cnt = collections.Counter()
    for s in sft_train[: min(2500, len(sft_train))]:
        try:
            da = s.index(ROLE_DRUMS_A)
            for t in s[da + 1 : da + 5]:
                dr_cnt[t - DRUM_GROOVE_BASE] += 1
            ba = s.index(ROLE_BASS_A)
            for t in s[ba + 1 : ba + 5]:
                bs_cnt[t - BASS_WORD_BASE] += 1
        except ValueError:
            pass
    print("SFT sample top drum words:", dr_cnt.most_common(6))
    print("SFT sample top bass words:", bs_cnt.most_common(8))

    rng.shuffle(pretrain_train)
    rng.shuffle(pretrain_val)
    rng.shuffle(sft_train)
    rng.shuffle(sft_val)

    def count_toks(seqs: Sequence[Sequence[int]]) -> int:
        return sum(len(x) for x in seqs)

    stats = {
        "total_songs": len(parsed_songs),
        "train_songs": len(parsed_songs) - n_val_songs,
        "val_songs": n_val_songs,
        "total_unique_phrases": total_phrases,
        "pretrain_train_seqs": len(pretrain_train),
        "pretrain_train_tokens": count_toks(pretrain_train),
        "pretrain_val_seqs": len(pretrain_val),
        "pretrain_val_tokens": count_toks(pretrain_val),
        "sft_train_seqs": len(sft_train),
        "sft_train_tokens": count_toks(sft_train),
        "sft_val_seqs": len(sft_val),
        "sft_val_tokens": count_toks(sft_val),
        "max_seq_len": max(len(x) for x in pretrain_train + pretrain_val + sft_train + sft_val),
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({
        "stats": stats,
        "pretrain_train": pretrain_train,
        "pretrain_val": pretrain_val,
        "sft_train": sft_train,
        "sft_val": sft_val,
    }))
    print("\nHQ Dataset Stats:")
    print(json.dumps(stats, indent=2))
    print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size / (1024*1024):.2f} MB)")


if __name__ == "__main__":
    main()
