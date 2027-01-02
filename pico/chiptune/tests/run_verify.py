#!/usr/bin/env python3
"""Verify Pi Pico CHQ2-S INT8 Transformer parity vs JS FP32 reference & render WAV checks."""

from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    pico_dir = Path(__file__).resolve().parent.parent
    repo_root = pico_dir.parent.parent
    chq2_dir = repo_root / "snes" / "demos" / "wrong-decade" / "chiptune"

    subprocess.run([sys.executable, str(pico_dir / "tools" / "gen_chq2_assets.py")], check=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        bin_path = Path(tmpdir) / "verify_chq2_host"
        cmd = [
            "gcc", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror",
            f"-I{pico_dir / 'src'}",
            f"-I{pico_dir / 'generated'}",
            str(pico_dir / "tests" / "verify_chq2_host.c"),
            str(pico_dir / "src" / "chq2_engine.c"),
            str(pico_dir / "src" / "chip_synth.c"),
            str(pico_dir / "generated" / "chq2_assets.c"),
            "-lm",
            "-o", str(bin_path),
        ]
        print("Compiling:", " ".join(cmd))
        subprocess.run(cmd, check=True)

        # 1. Compare INT8-activation + INT8-KV C forward pass against FP32 JS chq2_engine.js
        test_seq = [1, 4, 8, 191, 3, 11, 20, 57, 16, 98, 142, 100, 142]
        c_res = subprocess.run(
            [str(bin_path), "--logits", *[str(t) for t in test_seq]],
            capture_output=True, text=True, check=True,
        )
        c_logits = [float(x) for x in c_res.stdout.strip().split()]

        js_script = f"""
import fs from 'fs';
import {{ parseChq2Weights, TransformerChq2State }} from '{(chq2_dir / "chq2_engine.js").as_posix()}';
const raw = fs.readFileSync('{(chq2_dir / "chiptune_chq2_s.bin").as_posix()}');
const model = parseChq2Weights(raw);
const tf = new TransformerChq2State(model);
const seq = {test_seq};
let logits = null;
for (let i = 0; i < seq.length; i++) {{
  logits = tf.forwardStep(seq[i], i === seq.length - 1, 0, model.vocabSize);
}}
console.log(Array.from(logits).map(v => v.toFixed(6)).join(' '));
"""
        js_res = subprocess.run(
            ["node", "--input-type=module", "-e", js_script],
            capture_output=True, text=True, check=True,
        )
        js_logits = [float(x) for x in js_res.stdout.strip().split()]
        assert len(c_logits) == len(js_logits) == 200

        dot = sum(a * b for a, b in zip(c_logits, js_logits))
        na = math.sqrt(sum(a * a for a in c_logits))
        nb = math.sqrt(sum(b * b for b in js_logits))
        cos_sim = dot / (na * nb)
        mae = sum(abs(a - b) for a, b in zip(c_logits, js_logits)) / len(c_logits)
        c_top1 = max(range(200), key=lambda i: c_logits[i])
        js_top1 = max(range(200), key=lambda i: js_logits[i])
        print(
            f"PASS: INT8 C vs FP32 JS parity (13-tok prompt): "
            f"cos_sim={cos_sim:.6f} MAE={mae:.4f} top1(C={c_top1}, JS={js_top1})"
        )
        assert cos_sim > 0.995, f"Cosine similarity too low: {cos_sim}"
        assert c_top1 == js_top1, f"Top-1 mismatch: C={c_top1} vs JS={js_top1}"

        # 2. Render 8-bar WAVs across KEYGEN, NES, and DEMO (exercises KV compaction + full synth)
        for sid, name in ((0, "keygen"), (1, "nes"), (2, "demo")):
            wav_path = Path(tmpdir) / f"chq2_{name}.wav"
            res = subprocess.run(
                [str(bin_path), "--render-wav", str(sid), str(4040 + sid), "8", str(wav_path)],
                capture_output=True, text=True, check=True,
            )
            print(" ", res.stdout.strip())
            assert wav_path.stat().st_size > 200000
            assert "underruns=0" in res.stdout
            assert "clipped=0" in res.stdout

        print("ALL CHQ2-S HOST VERIFICATION CHECKS PASSED!")


if __name__ == "__main__":
    main()
