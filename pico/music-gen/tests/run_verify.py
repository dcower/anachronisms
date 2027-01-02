#!/usr/bin/env python3
"""Verify the Pi Pico SMUS v2 C engine & S-DSP synth against golden_manifest.json."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    pico_dir = Path(__file__).resolve().parent.parent
    repo_root = pico_dir.parent.parent
    v2_dir = repo_root / "snes" / "music-gen" / "v2"
    manifest_path = v2_dir / "ml" / "out" / "golden_manifest.json"

    # 1. Regenerate assets
    subprocess.run([sys.executable, str(pico_dir / "tools" / "gen_assets.py")], check=True)

    # 2. Compile host verification binary with strict warnings
    with tempfile.TemporaryDirectory() as tmpdir:
        bin_path = Path(tmpdir) / "verify_host"
        cmd = [
            "gcc", "-O2", "-std=c99", "-Wall", "-Wextra", "-Werror",
            f"-I{pico_dir / 'src'}",
            f"-I{pico_dir / 'generated'}",
            str(pico_dir / "tests" / "verify_host.c"),
            str(pico_dir / "src" / "smus_engine.c"),
            str(pico_dir / "src" / "sdsp_emu.c"),
            str(pico_dir / "generated" / "smus_assets.c"),
            "-lm",
            "-o", str(bin_path),
        ]
        print("Compiling:", " ".join(cmd))
        subprocess.run(cmd, check=True)

        manifest = json.loads(manifest_path.read_text())

        # 3. Verify all 4 temperature unit tests
        for t in manifest["temp_unit_tests"]:
            res = subprocess.run(
                [
                    str(bin_path), "--bar",
                    str(t["seed_u16"]), str(t["style_id"]),
                    str(t["section_id"]), str(t["phrase_pos"]),
                    str(t["temp_idx"]),
                ],
                capture_output=True, text=True, check=True,
            )
            lines = res.stdout.strip().splitlines()
            toks = [int(x) for x in lines[0].split()[1:]]
            rng_after = int(lines[1].split()[1])
            state_crc = int(lines[2].split()[1])
            assert toks == t["bar_tokens"], f"Token mismatch on temp {t['temp_name']}"
            assert rng_after == t["rng_after"], f"RNG mismatch on temp {t['temp_name']}"
            assert state_crc == t["state_crc16"], f"CRC mismatch on temp {t['temp_name']}"
        print(f"PASS: All {len(manifest['temp_unit_tests'])} temperature unit tests bit-exact!")

        # 4. Verify all 8 8-bar style rollouts (64 bars total!)
        for r in manifest["style_rollouts_8bar"]:
            res = subprocess.run(
                [
                    str(bin_path), "--rollout",
                    str(r["seed_u16"]), str(r["style_id"]),
                    str(r["temp_idx"]), str(len(r["bars"])),
                ],
                capture_output=True, text=True, check=True,
            )
            lines = res.stdout.strip().splitlines()
            for bi, expected_bar in enumerate(r["bars"]):
                parts = lines[bi].split()
                toks = [int(x) for x in parts[3:33]]
                crc = int(parts[34])
                assert toks == expected_bar, f"Bar {bi} mismatch on {r['style_name']}"
                assert crc == r["state_crc16_per_bar"][bi], f"CRC {bi} mismatch on {r['style_name']}"
            rng_after = int(lines[-1].split()[1])
            assert rng_after == r["rng_after"], f"Final RNG mismatch on {r['style_name']}"
        print(f"PASS: All {len(manifest['style_rollouts_8bar'])} x 8-bar style rollouts (64 bars) bit-exact!")

        # 5. Verify Engine B 72-byte BRR patches against Python ref_music.py
        sys.path.insert(0, str(v2_dir / "ml"))
        import ref_music  # type: ignore

        brr_checks = 0
        for tid in range(8):
            for bidx in (0, 1, 5, 13):
                py_brr = ref_music.synth_ai_brr_patch(tid, bidx).hex()
                res = subprocess.run(
                    [str(bin_path), "--brr", str(tid), str(bidx)],
                    capture_output=True, text=True, check=True,
                )
                c_brr = res.stdout.strip()
                assert c_brr == py_brr, f"Engine B BRR mismatch on timbre={tid} bar={bidx}"
                brr_checks += 1
        print(f"PASS: All {brr_checks} Engine B 72-byte Sony BRR formant patches bit-exact!")

        # 6. Render stereo 32 kHz WAVs across styles and verify clean audio levels
        for sid, sname in ((0, "overworld"), (1, "boss"), (2, "water")):
            wav_path = Path(tmpdir) / f"pico_{sname}.wav"
            res = subprocess.run(
                [str(bin_path), "--render-wav", str(sid), str(100 + sid), "4", str(wav_path)],
                capture_output=True, text=True, check=True,
            )
            print(" ", res.stdout.strip())
            assert wav_path.stat().st_size > 100000
            assert "underruns=0" in res.stdout

        print("ALL HOST VERIFICATION CHECKS PASSED!")


if __name__ == "__main__":
    main()
