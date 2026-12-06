# `r/VMU` — 512-Byte State-Space Language Model (`vmu-ssm-512b/ml/`)

A genuine 2024 **MinGRU + ReLU FFN** State-Space Language Model with **BitNet b1.58 (1.58-bit ternary `{-1, 0, +1}`)** weights trained in PyTorch on Apple Silicon MPS to run natively inside a **1998 Sega Dreamcast VMU** (Sanyo LC8670 8-bit CPU, **512 bytes total WRAM**, `<=64 KB` single-bank `LDC` Flash ROM, `48×32` 1-bit LCD).

![r/VMU 48x32 Dreamcast VMU LCD Sample Grid](out/vmu_samples_grid.png)

*Exact 48×32 1-bit VMU LCD previews rendered from `out/ssm_weights.bin` via the pure-integer LC8670 reference engine (`render_showcase.py`, 4×6 bitmap font matching `vmu_ssm.asm`).*

---

## Live Generation Showcase (24 Real Unseen Samples)

Every sample below is generated live from `out/ssm_weights.bin` (`CRC16=0x3A71`) using the bit-exact 8-bit integer engine (`ref_infer.py`, zero floating-point ops, **100% novel** — none exist in the training set). Each row includes its exact 16-bit LFSR seed and final 192-byte hidden-state `CRC-16` for 100% bit-exact verification against the LC8670 ROM.

### Balanced Mode (`BAL`, `temp_mul = 2` — 5 per subreddit)

| Subreddit | Seed | `state_crc16` | Generated 48×32 VMU Post Title |
|---|---|---|---|
| `r/ASKRED` | `0x295C` | `0x4350` | `WHAT IS YOUR` / `FAVORITE` / `PROVIE?` |
| `r/ASKRED` | `0x484B` | `0xEA07` | `WHAT IS YOUR` / `WIFE BEST` / `MADE OF` / `SUNNCHEZE?` |
| `r/ASKRED` | `0x673A` | `0xE7DF` | `WHAT IS` / `REDDIT IS` / `NOTHER SO` / `FOOD?` |
| `r/ASKRED` | `0x8629` | `0xA383` | `WHAT DO YOU` / `WOULD YOU` / `DO ABOUT A` / `PRANK?` |
| `r/ASKRED` | `0x01E5` | `0x8286` | `WHAT'S YOUR` / `FAVORITE` / `BEFORE` / `BEARD UP?` |
| `r/AITA` | `0x2D4D` | `0xB987` | `AITA FOR` / `TELLING MY` / `MOM WEDDING` / `A MONG?` |
| `r/AITA` | `0x4C3C` | `0x9FCC` | `AITA FOR` / `BREAKING UP` / `WITH MY` / `COWORKERS?` |
| `r/AITA` | `0x6B2B` | `0x4FEC` | `AITA FOR NOT` / `WANTING TO` / `LEAVE MY` / `FAMILY?` |
| `r/AITA` | `0xA909` | `0x6190` | `AITA FOR` / `TELLING AT` / `MY FRIENDS` / `GIRLFRIEND?` |
| `r/AITA` | `0x43B4` | `0xDC44` | `AITA FOR NOT` / `TELLING MY` / `GIRLFRIEND?` |
| `r/ELI5` | `0x1998` | `0x45A3` | `WHY DOES A` / `BROWN CROW` / `SO MAD?` |
| `r/ELI5` | `0x313E` | `0xC084` | `HOW DO THE` / `SCARED IN` / `DADS WORK?` |
| `r/ELI5` | `0x502D` | `0x5BD8` | `WHY IS` / `SUNCIES AT` / `THE MAD?` |
| `r/ELI5` | `0x8E0B` | `0x1CEF` | `WHY IS IT` / `STOPER` / `BLINDER` |
| `r/ELI5` | `0xEAD8` | `0x2EEF` | `WHY ARE` / `PEOPLE` / `SHAVE THE` / `MONCAL?` |
| `r/DADJOK` | `0x352F` | `0x0B05` | `WHY DID THE` / `COW SAY TO` / `THE WATER` / `DRUNK?` |
| `r/DADJOK` | `0x541E` | `0xA296` | `I HAVE A` / `CRETUT OF` / `DADS LINK?` |
| `r/DADJOK` | `0x730D` | `0xE384` | `WHAT DO YOU` / `CALL A` / `GOTELY` |
| `r/DADJOK` | `0xCFDA` | `0xF79B` | `HOW DID YOU` / `HAVE A` / `RECOOPHONE?` |
| `r/DADJOK` | `0xEEC9` | `0xC8E0` | `WHAT DO YOU` / `CALL A PART` / `EVER DAD?` |

### Calm Mode (`CALM`, `temp_mul = 4` — 1 per subreddit)

| Subreddit | Seed | `state_crc16` | Generated 48×32 VMU Post Title |
|---|---|---|---|
| `r/ASKRED` | `0xDF05` | `0x528A` | `WHAT DO YOU` / `DO ON YOUR` / `PROM SONG?` |
| `r/AITA` | `0xD003` | `0xA5D5` | `AITA FOR` / `TELLING MY` / `GIRLFRIEND?` |
| `r/ELI5` | `0x010D` | `0x567F` | `WHY IS` / `PRICE OF` / `PRODUCTION?` |
| `r/DADJOK` | `0x020E` | `0xE790` | `I HAVE A` / `CRIGHT A` / `JOB BLIND` |

---

## Architecture (`VSSM` v2 — Shipped Model)

- **Recurrence**: 3-layer **MinGRU** (Feng et al., 2024) + ReLU FFN with multi-timescale gate bias initialization (`b_z` linearly spaced across `[-3.0, -0.2]` per layer).
- **Dimensions**: `L = 3, D = 64, D_ff = 48, V = 255` (`89,103` parameters total: `71,616` 2-bit packed ternary weights + `16,320` INT8 embeddings + `1,167` INT8 biases).
- **Constant-Size RAM Footprint**: **192 bytes** of INT8 (Q0.7) hidden state (`h[0..1]` in Bank 1 + `h[2]` in Bank 0) + `64 B` `x` + `48 B` `tmp` + `24 B` Top-12 sampling scratch — zero KV cache, fitting strictly inside the VMU's 512-byte WRAM (`448 / 512 B` total including OS/UI/stack).
- **Flash Footprint**: `out/ssm_weights.bin` = **`37,753 bytes`** (`CRC-16 = 0x3A71`, `37.8%` zero-trit sparsity), leaving ample room inside the 64 KB single-bank `LDC` ROM for the LC8670 kernel, VMS header, and 32×32 icon.
- **Bit-Exact Arithmetic**: Zero floating-point ops at inference time. Uses 2-bit packed ternary dot products, 256-byte `SIGMOID`/`TANH`/`EXP` LUTs, branchless unsigned 8×8→16 `MUL` MinGRU gating, and streaming Top-12 sampling with a 16-bit Galois LFSR (`SPEC.md`).

## Real Human-Written Corpus (Zero Synthetic Templates)

Curated from 4 public, ungated HuggingFace Reddit datasets (`23,996` strictly deduplicated titles; `21,598 train / 1,199 val / 1,199 test` stratified split, cleanly word-wrapped to `<=4` lines × `<=12` chars = `<=48` chars for Rows 1–4 of the VMU LCD):

| Start Token | Subreddit | HuggingFace Dataset |
|---:|---|---|
| `4` (`<ASKRED>`) | `r/ASKRED` | `derek-thomas/dataset-creator-askreddit` |
| `5` (`<AITA>`) | `r/AITA` | `OsamaBsher/AITA-Reddit-Dataset` |
| `6` (`<ELI5>`) | `r/ELI5` | `sentence-transformers/eli5` |
| `7` (`<DADJOK>`) | `r/DADJOK` | `shuttie/reddit-dadjokes` |
| `0` (`<ANY>`) | `r/ALL` | 15% start-token dropout across all 4 subreddits |

Tokenized with a 255-token BPE vocabulary (`<=6` ASCII bytes/token, `1.88 chars/tok` average, atomic merges including `'AITA '`, `'WIBTA '`, `'WHAT '`, `'WHY '`, `'THE'`).

## Results & Ablation (`out/ablation_results.json`, `out/train_metrics.json`)

### Shipped Model (60 Epochs BitNet b1.58 QAT on MPS)

- **PyTorch QAT Test PPL**: `13.537` | **Bit-Exact LC8670 Integer Test PPL**: **`13.600`** (`+0.063` export delta)
- **100 Unseen-Seed Audit (`temp_mul = 2` Balanced)**: `100.0%` novel, `100.0%` unique, `86.0%` valid 12×4 VMU format (`98.0%` at `temp_mul = 4`), `87.8%` known English words (`91.3%` at `temp_mul = 4`), **`100.0%` `r/AITA` conditioning**, **`100.0%` `r/ASKRED` + `r/ELI5` question conditioning**.

### State-Size & Quantization Ablation (18 Epochs, Held-Out Test Set)

| Config | State | Mode | Params | ROM Size | PyTorch Test PPL | Bit-Exact Int PPL | Known Words | `r/AITA` Cond |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `64B_L1_D64` | 64 B | 1.58-bit | 51,631 | 27,909 B | 16.203 | 16.277 | 82.9% | 100.0% |
| `96B_L2_D48` | 96 B | 1.58-bit | 48,255 | 24,147 B | 16.746 | 16.777 | 81.6% | 100.0% |
| `128B_L2_D64` | 128 B | 1.58-bit | 70,367 | 32,831 B | 14.948 | 14.971 | 84.6% | 100.0% |
| `192B_L3_D64` | 192 B | 1.58-bit | 89,103 | **37,753 B** | 14.230 | **14.373** | **88.5%** | **100.0%** |
| `192B_FP32` | 192 B | FP32 | 89,103 | 358,742 B* | 11.678 | n/a | n/a | n/a |
| `192B_INT8` | 192 B | INT8 | 89,103 | 91,433 B* | 12.315 | n/a | n/a | n/a |

*\*Theoretical raw binary size — both FP32 (9.5× larger) and INT8 (2.4× larger) exceed the VMU's 64 KB single-bank `LDC` limit, demonstrating why 1.58-bit ternary weights are essential for native VMU execution.*

## Reproduce

```bash
# Regenerate the 24 live showcase samples + 2x2 48x32 VMU LCD preview PNG
PYTHONPATH=vmu-ssm-512b/ml uv run --with pillow --with numpy python vmu-ssm-512b/ml/render_showcase.py

# Verify VSSM v2 binary CRC + 10 golden tests against the pure-integer LC8670 reference engine
PYTHONPATH=vmu-ssm-512b/ml uv run --frozen --project vmu-ssm-512b/ml python -c "
import json
from pathlib import Path
from ref_infer import VSSMModel, VMUIntegerEngine
m = VSSMModel.from_file(Path('vmu-ssm-512b/ml/out/ssm_weights.bin'))
g = json.loads(Path('vmu-ssm-512b/ml/out/golden_tests.json').read_text())
eng = VMUIntegerEngine(m)
for c in g['cases']:
    r = eng.generate(seed=c['seed'], temp_mul=c['temp_mul'], start_tok=c['start_tok'], prompt_tokens=c['prompt_tokens'], trace=True)
    assert r['tokens'] == c['tokens'] and r['final_state_crc16'] == c['final_state_crc16'] and r['text'] == c['text']
print(f'PASS: {len(g[\"cases\"])}/{len(g[\"cases\"])} golden cases bit-exact (CRC16=0x{m.crc16:04X}, {m.total_bytes:,} B)')
"

# Retrain shipped model from HuggingFace datasets (needs `--with datasets` if cache absent)
uv run --frozen --project vmu-ssm-512b/ml --with datasets python vmu-ssm-512b/ml/train.py

# Run full 6-config state-size & quantization ablation
uv run --frozen --project vmu-ssm-512b/ml python vmu-ssm-512b/ml/ablation.py
```
