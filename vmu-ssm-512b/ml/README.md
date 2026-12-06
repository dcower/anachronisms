# `r/VMU` — 512-Byte State-Space Language Model (`vmu-ssm-512b/ml/`)

A genuine 2024 **MinGRU + Dual-Tile ReLU FFN** State-Space Language Model (`VSSM v3`) with **BitNet b1.58 (1.58-bit ternary)** recurrent/FFN layers and **INT4** embeddings & `lm_head`, trained in PyTorch on Apple Silicon MPS to run natively inside a **1998 Sega Dreamcast VMU** (Sanyo LC8670 8-bit CPU, **strictly `<=512 B` WRAM**, `<=64 KB` single-bank `LDC` Flash ROM, `48×32` 1-bit LCD).

![r/VMU v3.4 48x32 Dreamcast VMU LCD Sample Grid](out/vmu_samples_grid.png)

*Exact 48×32 1-bit VMU LCD previews rendered from `out/ssm_weights.bin` (`VSSM v3`, `CRC16=0x3C0D`) via the pure-integer LC8670 reference engine (`render_showcase.py`, 4×6 bitmap font matching `vmu_ssm.asm`). See [`../EXPERIMENTS.md`](../EXPERIMENTS.md) for the full Exp 0 → Exp 4 hillclimb log (`2.1204 → 1.9126` bit-exact BPC).*

---

## Live Generation Showcase (24 Real Unseen `v3.4` Samples)

Every sample below is generated live from `out/ssm_weights.bin` (`53,244 B`, `CRC16=0x3C0D`) using the bit-exact 8-bit integer engine (`ref_infer.py`, zero floating-point ops, **100% novel** — none exist in the training set). Each row includes its exact 16-bit LFSR seed and final 192-byte hidden-state `CRC-16` for 100% bit-exact verification against the LC8670 ROM.

### Balanced Mode (`BAL`, `temp_mul = 2` — 5 per subreddit)

| Subreddit | Seed | `state_crc16` | Generated 48×32 VMU Post Title |
|---|---|---|---|
| `r/ASKRED` | `0x295C` | `0xC6C2` | `REDDIT, WHAT` / `IS YOUR` / `FAVORITE` / `SOUND?` |
| `r/ASKRED` | `0x484B` | `0xEE26` | `WHAT DO YOU` / `CALL A` / `FIRST SONG` / `POPULAR?` |
| `r/ASKRED` | `0x673A` | `0xA738` | `REDDIT, WHAT` / `IS YOUR MOST` / `SONG IN` / `REDDIT?` |
| `r/ASKRED` | `0x8629` | `0x876E` | `WHAT ARE` / `YOUR SIGN` / `"NICKNESS"` / `YOU MADE?` |
| `r/ASKRED` | `0x01E5` | `0x41C1` | `HOW DO YOU` / `STOP FOR` / `SCHOOL?` |
| `r/AITA` | `0x2D4D` | `0x4775` | `AITA FOR` / `TELLING MY` / `FRIEND TO` / `FOOT` |
| `r/AITA` | `0x4C3C` | `0x010D` | `AITA FOR` / `TELLING MY` / `FRIEND TO` / `MY SIBLING` |
| `r/AITA` | `0x6B2B` | `0x31C8` | `AITA FOR NOT` / `WANTING TO` / `GET A HOME` / `FACEBOOK` |
| `r/AITA` | `0xA909` | `0xF290` | `AITA FOR` / `BEING UPSET` / `MY SON?` |
| `r/AITA` | `0x43B4` | `0x4F43` | `AITA FOR NOT` / `WANTING TO` / `SLEEP MY` / `FAMILY?` |
| `r/ELI5` | `0x1998` | `0xE56B` | `HOW DOES` / `MUSICIAN` / `"CLEANE"` / `WORK?` |
| `r/ELI5` | `0x313E` | `0x0BB9` | `WHY IS` / `NUCLEAR` / `TABLING ON` / `NAME?` |
| `r/ELI5` | `0x502D` | `0x882F` | `WHAT DOES` / `MUSICIAN` / `LANGUAGE ON` / `TABLE?` |
| `r/ELI5` | `0x8E0B` | `0x9236` | `WHAT ARE` / `PURPOSE OF` / `SCORESS?` |
| `r/ELI5` | `0xEAD8` | `0x3ACF` | `HOW CAN` / `"SMELL"` / `REALLY IN` / `PUBLIC?` |
| `r/DADJOK` | `0x352F` | `0xF974` | `WHAT DO YOU` / `CALL A BEAVE` / `BATTERIES` / `FACEBOOK` |
| `r/DADJOK` | `0x541E` | `0x30B3` | `I DON'T KNOW` / `I'M INTO MY` / `HOUSE` |
| `r/DADJOK` | `0x730D` | `0x822E` | `WHAT DO YOU` / `CALL A DOG` / `BEEN STREET` / `OF A DREAM?` |
| `r/DADJOK` | `0xCFDA` | `0x6D76` | `MY DADS` / `NEVER: MY` / `FRIEND` |
| `r/DADJOK` | `0xEEC9` | `0x0AB2` | `I WAS TOLD` / `MY DAD JOKES` |

### Calm Mode (`CALM`, `temp_mul = 4` — 1 per subreddit)

| Subreddit | Seed | `state_crc16` | Generated 48×32 VMU Post Title |
|---|---|---|---|
| `r/ASKRED` | `0xDF05` | `0xA24E` | `WHAT ARE` / `SOME GOOD` / `SPEED FOR` / `YOUR LIFE?` |
| `r/AITA` | `0xD003` | `0x0C09` | `AITA FOR` / `BEING UPSET` / `MY HUSBAND` / `MY FRIEND` |
| `r/ELI5` | `0x010D` | `0x9D35` | `HOW DID THE` / `ROMANS GET` / `MILKING` / `SOUNDING?` |
| `r/DADJOK` | `0x020E` | `0x928D` | `I DON'T KNOW` / `I'M A GOOD` / `POLY` |

---

## Architecture (`VSSM` v3 — Shipped Model)

- **Recurrence**: 3-layer **MinGRU** (Feng et al., 2024) + **Dual-Tile ReLU FFN (`n_ffn = 2`, 96 FFN neurons/layer)** with multi-timescale gate bias initialization (`b_z` linearly spaced across `[-3.0, -0.2]` per layer).
- **Dimensions**: `L = 3, D = 64, D_ff = 48, n_ffn = 2, V = 448, tok_bytes = 8, top_k = 12` (**`147,968` parameters**: `73,728` 2-bit ternary weights + `28,672` INT4 LUT embeddings + `28,672` INT4 sign-magnitude `lm_head` weights + `1,696` INT8 biases — note `147,968` counts all layer/head/emb weights + biases).
- **Constant-Size RAM Footprint**: **192 bytes** of INT8 (Q0.7) hidden state (`h[0..1]` in Bank 1 + `h[2]` in Bank 0) + `64 B` `x` + `48 B` `tmp` (reused across both FFN tiles -> zero extra WRAM!) + `36 B` Top-12 `u16` sampling scratch — fitting strictly inside **`469 / 512 B` WRAM** (`0 B VTRBF`).
- **Flash Footprint**: `out/ssm_weights.bin` = **`53,244 bytes`** (`CRC-16 = 0x3C0D`), fitting cleanly inside the VMU's `59,392 B` (`$1800..$FFFF`) single-bank `LDC` ROM space.
- **Bit-Exact Arithmetic**: Zero floating-point ops at inference time (`SPEC.md`): 16-byte `EMB_LUT` INT4 lookup, 2-bit packed ternary dot products, 256-byte `SIGMOID`/`TANH`/`EXP` LUTs, branchless unsigned 8×8→16 `MUL` MinGRU gating, `x >> 1` arithmetic pre-shifted INT4 sign-magnitude `lm_head` (`|acc| <= 28,672 <= 32,767`, zero overflow), and streaming Top-12 16-bit Galois LFSR sampling.

## Real Human-Written Corpus (Zero Synthetic Templates)

Curated from 4 public, ungated HuggingFace Reddit datasets (`139,444` dictionary-cleaned, strictly deduplicated titles: **`137,444 train / 2,000 val`** + **`1,199` frozen benchmark test titles**, zero overlap, cleanly word-wrapped to `<=4` lines × `<=12` chars = `<=48` chars):

| Start Token | Subreddit | HuggingFace Dataset |
|---:|---|---|
| `4` (`<ASKRED>`) | `r/ASKRED` | `derek-thomas/dataset-creator-askreddit` |
| `5` (`<AITA>`) | `r/AITA` | `OsamaBsher/AITA-Reddit-Dataset` |
| `6` (`<ELI5>`) | `r/ELI5` | `sentence-transformers/eli5` |
| `7` (`<DADJOK>`) | `r/DADJOK` | `shuttie/reddit-dadjokes` |
| `0` (`<ANY>`) | `r/ALL` | 15% start-token dropout across all 4 subreddits |

Tokenized with a 448-token whole-word BPE vocabulary (`<=8` ASCII bytes/token, `2.14 chars/tok` average).

## Hillclimb Summary & State-Size/Quantization Ablation

Full Exp 0 → Exp 4 progression is documented in [`../EXPERIMENTS.md`](../EXPERIMENTS.md) (`out/experiments.json`):
- **Exp 0 (`v2.0` baseline)**: `2.1204` int BPC (`87.8%` known words, `37,753 B`)
- **Exp 1 (`v3.1` 6.4× clean data, v2 arch)**: `2.1235` int BPC (`2.0244` clean val BPC; isolated `V=255`/ternary `lm_head` bottleneck)
- **Exp 2 (`v3.2` `VSSM v3` arch, CE)**: `1.9309` int BPC (`-0.190 BPC`, `94.5%` known words, `99.0%` valid fmt)
- **Exp 3 (`v3.3` Fixed `T=2.0, α=0.5` KD from 3.3M Teacher `1.7383` BPC)**: `1.9882` int BPC (logit flattening, yet **`96.0%`** known words!)
- **Exp 4 (`v3.4` Shipped — KD-warmstart → 18ep Pure CE cosine polish)**: **`1.9126` int BPC** (`1.9094` PyT, **`+0.0032` hardware gap**, `1.8040` clean val BPC, **`94.8% / 95.2%`** known words, `53,244 B` Flash, `469 B` WRAM)

Original 6-config state-size (`64B / 96B / 128B / 192B`) & quantization (`FP32 / INT8 / 1.58-bit`) ablation results remain archived in [`out/ablation_results.json`](out/ablation_results.json).

## Reproduce

```bash
# Regenerate the 24 live showcase samples + 2x2 48x32 VMU LCD preview PNG
PYTHONPATH=vmu-ssm-512b/ml uv run --with pillow --with numpy python vmu-ssm-512b/ml/render_showcase.py

# Verify VSSM v3 binary CRC + 10 golden tests against the pure-integer LC8670 reference engine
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
print(f'PASS: {len(g[\"cases\"])}/{len(g[\"cases\"])} golden cases bit-exact (VSSM v{m.ver}, CRC16=0x{m.crc16:04X}, {m.total_bytes:,} B)')
"

# Reproduce the full Exp 0 -> Exp 4 hillclimb campaign
uv run --frozen --project vmu-ssm-512b/ml python vmu-ssm-512b/ml/hillclimb_v3.py --stages 0,1,2,3,4
```
