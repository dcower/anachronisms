#!/usr/bin/env python3
"""Curate Top-16 Catchy Keygen Seeds for WRONG DECADE + Export Golden Vectors & Previews.

Runs 1,000+ deterministic 16-bit seeds through the bit-exact pure-integer
ChipModel (`ml/ref_chiptune.py`), scores every candidate on keygen hookiness
(bars 1<->3 rhythmic/motivic repetition >= 50%, in-key %, catchy 5th/octave leap,
chord lock, syncopated drive, bass bounce, drum fills, zero dead bars), selects
16 diverse top seeds, and exports:
  - `ml/out/seed_table.bin` (32 B = 16 x uint16 LE, Seed 0 = default X-capture take)
  - `ml/out/seed0_song.json` (full decoded 37.5-bar song in SPC_ABI.md §5 format)
  - `ml/out/golden_vectors.json` (bit-exact h[0][64], h[1][64], tokens, ARAM units)
  - `ml/out/curation_report.json` (top-16 scores, chord progressions, budget stats)
  - `_local/wrong-decade/renders/chip_seed_00.wav .. chip_seed_05.wav` (60.0 s previews!)
"""

from __future__ import annotations

import argparse
import json
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ref_chiptune import (
    CHORD_NAMES,
    DEFAULT_TEMP,
    ChipModel,
    VocabTables,
    compose_full_song,
    export_golden_vectors,
    export_seed0_song,
    render_song_to_wav,
)
from train_chiptune import score_composed_song


def main() -> None:
    parser = argparse.ArgumentParser(description="Curate Top-16 Keygen Seeds for WRONG DECADE")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/snes/demos/wrong-decade/ml/out"),
    )
    parser.add_argument(
        "--renders-dir",
        type=Path,
        default=Path("/Users/dcower/github/anachronisms/_local/wrong-decade/renders"),
    )
    parser.add_argument("--n-seeds", type=int, default=1000)
    parser.add_argument("--seed-offset", type=int, default=1)
    parser.add_argument("--top-k", type=int, default=16)
    parser.add_argument("--render-top", type=int, default=6)
    args = parser.parse_args()

    weights_bytes = (args.out_dir / "chiptune_weights.bin").read_bytes()
    vocab_bytes = (args.out_dir / "vocab_tables.bin").read_bytes()
    model = ChipModel.unpack(weights_bytes)
    vocab = VocabTables.unpack(vocab_bytes)

    t0 = time.time()
    scored: List[Tuple[float, int, Dict[str, Any], Any]] = []
    print(f"Scanning {args.n_seeds} seeds through bit-exact pure-integer ChipModel...", flush=True)

    for i in range(args.n_seeds):
        sd = (args.seed_offset + i * 37) & 0xFFFF
        if sd == 0:
            sd = 0x1993
        song = compose_full_song(model, vocab, seed_u16=sd, temp_idx=DEFAULT_TEMP)
        m = score_composed_song(song)
        # Hard quality bonus for strict storyboard §8.3 criteria!
        rank_score = m["hook_score"]
        if m["rhythm_id_13"] >= 0.50:
            rank_score += 0.07
        if m["out_of_key_a"] == 0 and m["in_key_pct"] >= 0.98:
            rank_score += 0.05
        if m["active_a"] >= 1.0 and m["active_b"] >= 1.0:
            rank_score += 0.04
        if m["ch_a_uniq"] >= 3 and song.chords_a_toks[0] in (0, 8, 10):
            rank_score += 0.07
        if m["beat_balance"] >= 0.80 and m["melodic_motion"] >= 0.75 and m["rhythm_clean"] >= 0.75:
            rank_score += 0.08
        if 5 <= m["max_leap_a"] <= 12 and 5 <= m["uniq_pitches_a"] <= 7:
            rank_score += 0.05
        if m["bass_bounce"] >= 0.75 and m["drum_drive"] >= 0.80:
            rank_score += 0.04
        scored.append((rank_score, sd, m, song))
        if (i + 1) % 200 == 0:
            print(f"  ...evaluated {i+1}/{args.n_seeds} seeds ({time.time()-t0:.1f}s)", flush=True)

    scored.sort(key=lambda x: x[0], reverse=True)

    # Pick top-16 ensuring distinct Lead A hooks & varied chord/groove flavors!
    selected: List[Tuple[float, int, Dict[str, Any], Any]] = []
    seen_leads: set[str] = set()
    for item in scored:
        rank_sc, sd, m, song = item
        lead_sig = song.aram_units["LEAD_A"].hex()
        if lead_sig in seen_leads:
            continue
        # Ensure strong hookiness diversity
        seen_leads.add(lead_sig)
        selected.append(item)
        if len(selected) >= args.top_k:
            break

    assert len(selected) == args.top_k, f"Only found {len(selected)} unique seeds"

    # Export seed_table.bin (16 x uint16 LE = 32 B)
    seed_ids = [sd for _, sd, _, _ in selected]
    seed_table_bytes = struct.pack("<16H", *seed_ids)
    seed_table_path = args.out_dir / "seed_table.bin"
    seed_table_path.write_bytes(seed_table_bytes)
    print(f"\nExported {seed_table_path} ({len(seed_table_bytes)} B): seeds = {seed_ids}")

    # Export seed0_song.json for @spc-sound immediate bsnes audition!
    _, sd0, m0, song0 = selected[0]
    seed0_path = args.out_dir / "seed0_song.json"
    export_seed0_song(song0, vocab, seed0_path)
    print(f"Exported {seed0_path} (Seed 0 = 0x{sd0:04X}, {song0.total_emitted} emitted / {song0.total_steps} total steps)")

    # Export bit-exact golden_vectors.json (Seed 0 + Seed 1) for @snes-engine GSU verification!
    golden_seeds = [seed_ids[0], seed_ids[1]]
    golden_path = args.out_dir / "golden_vectors.json"
    manifest = export_golden_vectors(model, vocab, weights_bytes, vocab_bytes, golden_seeds, golden_path)
    print(
        f"Exported {golden_path} (weights_crc16=0x{manifest['weights_crc16']:04X}, "
        f"vocab_crc16=0x{manifest['vocab_crc16']:04X}, seeds={[hex(s) for s in golden_seeds]})"
    )

    # Render top-6 seed previews to 60.0 s 32 kHz stereo keygen chip WAVs!
    args.renders_dir.mkdir(parents=True, exist_ok=True)
    top16_report = []
    print("\n=== TOP-16 CURATED KEYGEN SEEDS ===")
    for rank, (rank_sc, sd, m, song) in enumerate(selected):
        ch_a = "-".join(CHORD_NAMES[t] for t in song.chords_a_toks)
        ch_b = "-".join(CHORD_NAMES[t] for t in song.chords_b_toks)
        wav_info = None
        if rank < args.render_top:
            wav_path = args.renders_dir / f"chip_seed_{rank:02d}_0x{sd:04X}.wav"
            wav_info = render_song_to_wav(song, vocab, wav_path)
        entry = {
            "rank": rank,
            "seed_u16": sd,
            "seed_hex": f"0x{sd:04X}",
            "rank_score": round(rank_sc, 4),
            "chords_a": ch_a,
            "chords_b": ch_b,
            "window_emitted": song.window_emitted,
            "window_steps": song.window_steps,
            "metrics": m,
            "wav": wav_info,
        }
        top16_report.append(entry)
        wav_tag = f" -> {wav_path.name}" if rank < args.render_top else ""
        print(
            f"  #{rank:02d} seed=0x{sd:04X} sc={m['hook_score']:.3f} r13={m['rhythm_id_13']:.2f} "
            f"key={m['in_key_pct']:.3f} oK_A={m['out_of_key_a']} chL={m['chord_lock']:.2f} "
            f"p={m['uniq_pitches_a']} leap={m['max_leap_a']:2d} b={m['bass_bounce']:.2f} d={m['drum_drive']:.2f} "
            f"tok={song.total_emitted}/{song.total_steps} [{ch_a} | {ch_b}]{wav_tag}"
        )

    report_path = args.out_dir / "curation_report.json"
    report_path.write_text(json.dumps({
        "n_seeds_scanned": args.n_seeds,
        "scan_sec": round(time.time() - t0, 2),
        "seed_ids": seed_ids,
        "top16": top16_report,
    }, indent=2) + "\n")
    print(f"\nExported {report_path}")


if __name__ == "__main__":
    main()
