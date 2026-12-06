# `r/VMU` — Model & Training (`vmu-ssm-512b/ml/`)

3-layer MinGRU + dual-tile ReLU FFN (`VSSM v3`) with 1.58-bit ternary layers and INT4 embeddings / `lm_head`, trained in PyTorch on Apple Silicon MPS to run inside a Dreamcast VMU (512 B WRAM, 64 KB Flash ROM).

![VMU sample grid](out/vmu_samples_grid.png)

*48×32 LCD previews rendered from `out/ssm_weights.bin` (`CRC16=0x3C0D`) using `render_showcase.py`. Training log in [`../EXPERIMENTS.md`](../EXPERIMENTS.md).*

## Sample Generations

Generated from `out/ssm_weights.bin` (53,244 B) with the integer engine (`ref_infer.py`). Each row lists its 16-bit LFSR seed and final 192-byte hidden-state `CRC-16` for cross-checking against the ROM.

### `BAL` (`temp_mul = 2`)

| Subreddit | Seed | `state_crc16` | Generated Title |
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

### `CALM` (`temp_mul = 4`)

| Subreddit | Seed | `state_crc16` | Generated Title |
|---|---|---|---|
| `r/ASKRED` | `0xDF05` | `0xA24E` | `WHAT ARE` / `SOME GOOD` / `SPEED FOR` / `YOUR LIFE?` |
| `r/AITA` | `0xD003` | `0x0C09` | `AITA FOR` / `BEING UPSET` / `MY HUSBAND` / `MY FRIEND` |
| `r/ELI5` | `0x010D` | `0x9D35` | `HOW DID THE` / `ROMANS GET` / `MILKING` / `SOUNDING?` |
| `r/DADJOK` | `0x020E` | `0x928D` | `I DON'T KNOW` / `I'M A GOOD` / `POLY` |

## Architecture (`VSSM v3`)

- **Recurrence**: 3-layer MinGRU (Feng et al., 2024) + dual-tile ReLU FFN (`n_ffn = 2`, 96 FFN neurons/layer) with multi-timescale gate biases (`b_z` spaced across `[-3.0, -0.2]`).
- **Dimensions**: `L = 3, D = 64, D_ff = 48, n_ffn = 2, V = 448, tok_bytes = 8, top_k = 12` (73,728 ternary weights + 28,672 INT4 LUT embeddings + 28,672 INT4 sign-magnitude `lm_head` weights + 1,696 INT8 biases).
- **RAM**: 192 B INT8 hidden state (`h[0..1]` in Bank 1, `h[2]` in Bank 0), 64 B `x`, 48 B `tmp` reused across both FFN tiles, 36 B Top-12 buffer — 469 / 512 B total.
- **Flash**: `out/ssm_weights.bin` is 53,244 B (`CRC-16 = 0x3C0D`), fitting in `$1800..$FFFF` (59,392 B).
- **Integer math**: 16-byte `EMB_LUT`, 2-bit packed ternary dot products, 256-byte `SIGMOID`/`TANH`/`EXP` LUTs, branchless unsigned 8×8→16 `MUL` gating, `x >> 1` pre-shifted INT4 sign-magnitude `lm_head` (`|acc| <= 28,672`, no 16-bit overflow), and 16-bit Galois LFSR Top-12 sampling. Full spec in [`SPEC.md`](SPEC.md).

## Corpus

139,444 deduplicated, dictionary-cleaned Reddit titles (137,444 train / 2,000 val + 1,199 held-out test titles), word-wrapped to `<= 4 × 12` chars:

| Start Token | Subreddit | HuggingFace Dataset |
|---:|---|---|
| `4` (`<ASKRED>`) | `r/ASKRED` | `derek-thomas/dataset-creator-askreddit` |
| `5` (`<AITA>`) | `r/AITA` | `OsamaBsher/AITA-Reddit-Dataset` |
| `6` (`<ELI5>`) | `r/ELI5` | `sentence-transformers/eli5` |
| `7` (`<DADJOK>`) | `r/DADJOK` | `shuttie/reddit-dadjokes` |
| `0` (`<ANY>`) | `r/ALL` | 15% start-token dropout across all four |

448-token whole-word BPE vocabulary (`<= 8` bytes/token, 2.14 chars/tok average).

## Results Summary

Details in [`../EXPERIMENTS.md`](../EXPERIMENTS.md) (`out/experiments.json`); earlier state-size/quantization ablations in [`out/ablation_results.json`](out/ablation_results.json).

- **Exp 0 (`v2.0`)**: 2.1204 int BPC (87.8% known words, 37,753 B)
- **Exp 1 (`v3.1`)**: 2.1235 int BPC (6.4× corpus on old `v2` arch; isolated `V=255` / ternary head bottleneck)
- **Exp 2 (`v3.2`)**: 1.9309 int BPC (`VSSM v3` arch, 94.5% known words, 99.0% valid format)
- **Exp 3 (`v3.3`)**: 1.9882 int BPC (KD from 3.3M Transformer @ 1.7383 BPC; flattened logits, 96.0% known words)
- **Exp 4 (`v3.4`)**: **1.9126 int BPC** (1.9094 PyT, +0.0032 gap; 94.8% / 95.2% known words, 53,244 B Flash, 469 B WRAM)

## Reproduce

```bash
# Regenerate showcase samples + preview PNG
PYTHONPATH=vmu-ssm-512b/ml uv run --with pillow --with numpy python vmu-ssm-512b/ml/render_showcase.py

# Check binary CRC and 10 golden tests against the integer engine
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

# Re-run Exp 0 -> Exp 4
uv run --frozen --project vmu-ssm-512b/ml python vmu-ssm-512b/ml/hillclimb_v3.py --stages 0,1,2,3,4
```
