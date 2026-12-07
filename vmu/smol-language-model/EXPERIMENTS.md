# `r/VMU v3` Experiment Log (`vmu-ssm-512b/EXPERIMENTS.md`)

Training progression from `v2.0` to `v3.4`, constrained to `<= 512 B` WRAM and `<= 64 KB` Flash ROM. Raw metrics are in [`ml/out/experiments.json`](ml/out/experiments.json); reproduction script is [`ml/hillclimb_v3.py`](ml/hillclimb_v3.py).

## Evaluation Setup

- **Test split**: Frozen 1,199-title Reddit split (`ml/out/benchmark_test.json`, 41,583 chars), excluded from training and validation across all runs.
- **Metric (Bits-Per-Character)**:
  $$\text{BPC} = \frac{\sum \text{NLL}_{\text{nats}}}{\ln(2) \cdot 41{,}583}$$
  Character-normalized BPC lets `V = 255` (1.88 chars/tok) and `V = 448` (2.14 chars/tok) be compared directly.
- Every student reports both PyTorch QAT `test_bpc` and pure-integer `ref_infer.py` `test_bpc`.

## Progression

| Stage | Change | Train Data | Vocab | Params | Weights | WRAM | Clean Val BPC | Test BPC (PyT) | Test BPC (Int) | Test PPL (Int) | Known Words (BAL / CALM) | Valid Fmt |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exp 0 | `v2.0` baseline (`L=3, D=64, D_ff=48, n_ffn=1`, INT8 emb, ternary head) | 21.6K | 255 (6B) | 89,103 | 37,753 B | 448 B | — | 2.1167 | 2.1204 | 13.600 | 87.8% / 91.3% | 86.0% |
| Exp 1 | `v3.1` 6.4× corpus + dictionary cleaning, same `v2` arch | 137.4K | 255 (6B) | 89,103 | 37,753 B | 448 B | 2.0244 | 2.1145 | 2.1235 | 13.652 | 89.5% / 87.8% | 91.0% |
| Exp 2 | `v3.2` `VSSM v3` (`V=448`, INT4 emb+head w/ `x>>1`, `n_ffn=2`), 12 ep CE | 137.4K | 448 (8B) | 147,968 | 53,244 B | 469 B | 1.8186 | 1.9250 | 1.9309 | 14.913 | 94.5% / 94.3% | 99.0% |
| *Oracle* | *4-layer `d=256` Causal Transformer (FP16 autocast, 8 ep)* | *137.4K* | *448 (8B)* | *3,290,624* | *~13.2 MB* | *—* | *1.6152* | *1.7383* | *—* | *11.390* | *—* | *—* |
| Exp 3 | `v3.3` Teacher KD (`T=2.0, α=0.5`, 12 ep) | 137.4K | 448 (8B) | 147,968 | 53,244 B | 469 B | 1.8815 | 1.9869 | 1.9882 | 16.157 | 95.7% / 96.0% | 90.0% |
| **Exp 4** | **`v3.4` (shipped)**: Exp 3 checkpoint → 18 ep pure CE cosine decay | **137.4K** | **448 (8B)** | **147,968** | **53,244 B** | **469 B** | **1.8040** | **1.9094** | **1.9126** | **14.535** | **94.8% / 95.2%** | **92.0%** |

`v3.4` drops integer test BPC from `2.1204` to `1.9126` (−0.2078 BPC), closing 54.4% of the gap to the 3.3M FP32 Transformer with a +0.0032 BPC quantization gap and 94.8% / 95.2% known English words.

## What Worked (and What Didn't)

1. **Exp 1 (data alone) didn't move test BPC**: Scaling the corpus 6.4× improved formatting (86% → 91%) and clean validation BPC (2.0244), but test BPC stayed flat (2.1204 → 2.1235). With `V=255` and a 1.58-bit ternary `lm_head`, the model was bottlenecked at the vocabulary and output projection.
2. **Exp 2 (`VSSM v3` architecture) gave the largest gain (−0.190 BPC)**: Moving `WEIGHTS_BASE` from `$2000` to `$1800` freed 59,392 B of Flash. Compressing embeddings to INT4 with a 16-byte LUT and upgrading `lm_head` to sign-magnitude INT4 (with `x >> 1` pre-shift keeping `|acc| <= 28,672`) let us grow to `V=448` (8 B/tok) and run two sequential 48-wide FFNs per layer using the same 48-byte `tmp` buffer. (A `k=3` causal depthwise conv was skipped because caching `x_{t-1}, x_{t-2}` would take 128 B of WRAM.)
3. **Exp 3 (fixed KD) hurt BPC (+0.057) but helped word accuracy (96.0%)**: Matching a 3.3M teacher's soft distribution at `T=2.0` flattened the student's clamped INT8 logits (`[-7.94, +7.94]`).
4. **Exp 4 (KD warmstart → pure CE) got both**: Resuming from Exp 3 and running 18 epochs of pure CE cosine decay (`lr 0.008 → 1e-4`) kept the clean vocabulary (94.8% / 95.2% known words) while re-sharpening logits to `1.9126` BPC.

## Before vs. After (`v2.0` vs. `v3.4`)

| Subreddit | `v2.0` (`2.1204` BPC) | `v3.4` (`1.9126` BPC) |
|---|---|---|
| `r/ASKRED` | `WHAT IS YOUR / WIFE BEST / MADE OF / SUNNCHEZE?` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| `r/ASKRED` | `WHAT IS / REDDIT IS / NOTHER SO / FOOD?` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |
| `r/AITA` | `AITA FOR / TELLING MY / MOM WEDDING / A MONG?` | `AITA FOR / BEING UPSET / MY SON?` |
| `r/AITA` | `AITA FOR / KNOW THIS / TEGS OF / MY FAMILY` | `AITA FOR / BEING UPSET / MY FRIEND'S / PARTY?` |
| `r/ELI5` | `WHY IS / SUNCIES AT / THE MAD?` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| `r/ELI5` | `WHY IS IT / STOPER / BLINDER` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |
| `r/DADJOK` | `I HAVE A / CRETUT OF / DADS LINK?` | `I WAS TOLD / MY DAD JOKES` |
| `r/DADJOK` | `WHAT DO YOU / CALL A PA / DUBLINES / TEACH DAD?` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |

![VMU sample grid](ml/out/vmu_samples_grid.png)
