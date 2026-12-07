#!/usr/bin/env python3
"""Sync canonical shared frontend primitives into standalone project web/ folders.

Run from anywhere in the workspace:
  uv run shared/sync.py           # write/update synced copies
  uv run shared/sync.py --check   # verify all synced copies match shared/ (exit 1 on drift)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parent
REPO_ROOT = SHARED_DIR.parent

# Single-source-of-truth mapping: shared/<src> -> [project-relative destination paths]
SYNC_TARGETS: dict[str, list[str]] = {
    "vmu/lc8670.js": [
        "vmu/smol-language-model/web/lc8670.js",
        "vmu/image-gen/web/lc8670.js",
        "vmu/code-gen/web/lc8670.js",
    ],
    "vmu/audio.js": [
        "vmu/smol-language-model/web/audio.js",
        "vmu/image-gen/web/audio.js",
        "vmu/code-gen/web/audio.js",
    ],
    "theme.js": [
        "vmu/smol-language-model/web/theme.js",
        "vmu/image-gen/web/theme.js",
        "vmu/code-gen/web/theme.js",
    ],
}


def build_synced_content(src_rel: str, src_text: str) -> str:
    header = f"// Synced from shared/{src_rel} — edit there and run: uv run shared/sync.py\n"
    return header + src_text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync canonical shared/ frontend files into standalone project web/ folders."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Dry-run verification: exit 1 if any target is missing or out of sync.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print every checked/synced target path.",
    )
    args = parser.parse_args(argv)

    updated = 0
    unchanged = 0
    drifted: list[str] = []

    for src_rel, dests in SYNC_TARGETS.items():
        src_path = SHARED_DIR / src_rel
        if not src_path.is_file():
            print(f"[ERROR] Missing canonical source: shared/{src_rel}", file=sys.stderr)
            return 2

        expected = build_synced_content(src_rel, src_path.read_text(encoding="utf-8"))

        for dest_rel in dests:
            dest_path = REPO_ROOT / dest_rel
            current = dest_path.read_text(encoding="utf-8") if dest_path.is_file() else None
            if current == expected:
                unchanged += 1
                if args.verbose:
                    print(f"[OK]      {dest_rel} <- shared/{src_rel}")
                continue

            if args.check:
                status = "MISSING" if current is None else "DRIFTED"
                drifted.append(dest_rel)
                print(f"[{status}] {dest_rel} (expected from shared/{src_rel})")
            else:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                dest_path.write_text(expected, encoding="utf-8")
                updated += 1
                print(f"[SYNCED]  {dest_rel} <- shared/{src_rel}")

    if args.check:
        if drifted:
            print(
                f"\n{len(drifted)} file(s) out of sync. Run: uv run shared/sync.py",
                file=sys.stderr,
            )
            return 1
        print(f"All {unchanged} synced file(s) match shared/.")
        return 0

    print(f"Done: {updated} updated, {unchanged} already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
