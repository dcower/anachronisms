# `r/VMU` Experiment Log (`vmu-ssm-512b/EXPERIMENTS.md`)

Training and architecture progression from `v2.0` to `v4.0`, constrained to `<= 512 B` WRAM (`0 B VTRBF`) and `<= 64 KB` single-bank LC8670 Flash ROM (`WEIGHTS_BASE = $1800`, max `59,392 B` weights). Raw metrics are in [`ml/out/experiments.json`](ml/out/experiments.json); Phase 1/2 scripts are [`ml/train_v35_v36.py`](ml/train_v35_v36.py), [`ml/train_v4.py`](ml/train_v4.py), [`ml/polish_v4_champion.py`](ml/polish_v4_champion.py), and [`ml/export_final_v4.py`](ml/export_final_v4.py).

## Evaluation Setup

- **Test split**: Frozen 1,199-title Reddit split (`ml/out/benchmark_test.json`, 41,583 chars), excluded from training, validation, tokenizer training, KD caching, hyperparameter selection, and integer polish across all runs.
- **Metric (Bits-Per-Character)**:
  $$\text{BPC} = \frac{\sum \text{NLL}_{\text{nats}}}{\ln(2) \cdot 41{,}583}$$
  Character-normalized BPC allows direct comparison across `V = 255` (1.88 chars/tok), `V = 448` `v3` BPE (2.14 chars/tok), `V = 448` `v4` pruned-BPE Viterbi (2.21 chars/tok), and `V = 512` (2.27 chars/tok).
- Every student reports both PyTorch QAT `test_bpc` and pure-integer `ml/ref_infer.py` `test_bpc` on raw logits. Known-word rates are audited against the canonical `v3` dictionary (`train_v3`) across 100 BAL (`temp_mul=2`) and 100 CALM (`temp_mul=4`) samples.

## Progression

*(Note: `Exp 2..4` parameter counts are corrected here to `132,768` matching `ml/model.py` and `ml/out/experiments.json`; an earlier table listed `147,968`.)*

| Stage | Change | Train Data | Vocab | Params | Weights | WRAM | Clean Val BPC | Test BPC (PyT) | Test BPC (Int) | Test PPL (Int) | Known Words (BAL / CALM) | Valid Fmt |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exp 0 | `v2.0` baseline (`L=3, D=64, D_ff=48, n_ffn=1`, INT8 emb, ternary head) | 21.6K | 255 (6B) | 89,103 | 37,753 B | 448 B | — | 2.1167 | 2.1204 | 13.600 | 87.8% / 91.3% | 86.0% |
| Exp 1 | `v3.1` 6.4× corpus + dictionary cleaning, same `v2` arch | 137.4K | 255 (6B) | 89,103 | 37,753 B | 448 B | 2.0244 | 2.1145 | 2.1235 | 13.652 | 89.5% / 87.8% | 91.0% |
| Exp 2 | `v3.2` `VSSM v3` (`V=448`, INT4 emb+head w/ `x>>1`, `n_ffn=2`), 12 ep CE | 137.4K | 448 (8B) | 132,768 | 53,244 B | 469 B | 1.8186 | 1.9250 | 1.9309 | 14.913 | 94.5% / 94.3% | 99.0% |
| *Oracle v3* | *4-layer `d=256` Causal Transformer (FP16 autocast, 8 ep)* | *137.4K* | *448 (8B)* | *3,290,624* | *~13.2 MB* | *—* | *1.6152* | *1.7383* | *—* | *11.390* | *—* | *—* |
| Exp 3 | `v3.3` Teacher KD (`T=2.0, α=0.5`, 12 ep) | 137.4K | 448 (8B) | 132,768 | 53,244 B | 469 B | 1.8815 | 1.9869 | 1.9882 | 16.157 | 95.7% / 96.0% | 90.0% |
| Exp 4 | `v3.4` (prev shipped): Exp 3 checkpoint → 18 ep pure CE cosine decay | 137.4K | 448 (8B) | 132,768 | 53,244 B | 469 B | 1.8011 | 1.9094 | 1.9126 | 14.535 | 94.8% / 95.2% | 92.0% |
| *Oracle v4* | *2× `L=5, d=384, h=6` Causal Transformer Ensemble (`V=448` pruned-BPE)* | *223.7K* | *448 (8B)* | *18,139,392* | *~72.6 MB* | *—* | *1.3073* | *1.3788* | *—* | *7.148* | *—* | *—* |
| *Oracle v4* | *2× `L=5, d=384, h=6` Causal Transformer Ensemble (`V=512` pruned-BPE)* | *223.7K* | *512 (8B)* | *18,188,544* | *~72.8 MB* | *—* | *1.3219* | *1.3939* | *—* | *7.642* | *—* | *—* |
| `v3.5` | Zero-ASM lift on `VSSM v3`: 223.7K corpus, pruned-BPE Viterbi, learned `EMB_LUT`, LSQ + progressive QAT, annealed Top-24 KD, EMA, integer polish | 223.7K | 448 (8B) | 132,768 | 53,244 B | 469 B | 1.7590 | 1.8244 | 1.8241 | 13.491 | 95.5% / 97.2% | 89.0% |
| `v3.6a` | Zero-ASM free-ROM drop-in: `n_ffn=3` (144 FFN neurons/layer) + `v3.5` recipe | 223.7K | 448 (8B) | 151,536 | 58,200 B | 469 B | 1.7592 | 1.8307 | 1.8337 | 13.678 | 96.0% / 98.9% | 85.0% |
| `v3.6b` | Zero-ASM free-ROM drop-in: `V=512` pruned-BPE Viterbi + `v3.5` recipe | 223.7K | 512 (8B) | 141,024 | 57,916 B | 469 B | 1.7586 | 1.8375 | 1.8380 | 14.610 | 94.9% / 96.1% | 82.0% |
| **`v4.0`** | **Shipped `VSSM v4.0`**: Weight-tied INT4 Emb+LM (per-row `scale_u8`), ALL-INT4 MinGRU & 2×FFN (`\|x\|>>1`), scale-folded L1 Pre-Norm, `SiLU-4x` `ACT_LUT`, `k=3` Layer-0 conv, diag state feedback, `CUR_COL`/`CUR_ROW` pos emb, `decode_cfg=0x03`, tail-mass KD + micro-LR cooling + 2-pass integer polish | **223.7K** | **448 (8B)** | **105,632** | **59,339 B** | **491 B** | **1.6730** | **1.7441** | **1.7460** | **12.069** | **97.8% / 99.6%** | **100.0%** |

`v4.0` cuts integer test BPC from `1.9126` (`v3.4`) to `1.7460` (−0.1666 BPC vs `v3.4`, −0.3744 BPC vs `v2.0`) using 20.4% fewer parameters (`105,632` vs `132,768`). It closes 95.6% of the `v3.4` gap to the 3.29M-parameter FP32 Transformer oracle (`1.7383`), holds a +0.0019 BPC PyTorch-to-integer quantization gap, reaches 97.8% / 99.6% known English words, and guarantees 100.0% valid 4×12 VMU formatting (`AITA: 1.2719`, `ASKRED: 1.7372`, `DADJOK: 2.0035`, `ELI5: 2.0115`).

## Phase 2 Architecture Ablations (24-Epoch Controlled Runs)

All candidates trained identically on the 223.7K corpus with the `V=448` pruned-BPE Viterbi tokenizer and Top-24 KD from `Oracle v4 (V=448)`:

| Candidate | Layout | Weights | Flash Base | Params | Clean Val BPC | Val v2 BPC | Test BPC (Int) | Words (BAL / CALM) | Decision |
|---|---|---:|---|---:|---:|---:|---:|---:|---|
| **`a2_l3_v448_all_int4_f2_perrow`** | `L=3`, ALL-INT4, `n_ffn=2`, per-row `lm_head` | **59,339 B** | **`$1800`** | 105,632 | **1.6763** | **1.7261** | 1.7539 | **98.3% / 98.9%** | **Selected** — wins both val splits, fits `$1800`, 3.77M cyc/tok |
| `a6_l4_v448_all_int4_f1` | `L=4`, ALL-INT4, `n_ffn=1`, per-row `lm_head` | 59,433 B | `$1700` | 105,728 | 1.6801 | 1.7280 | 1.7503 | 98.1% / 98.7% | Ties `a2` within noise, overflows `$1800` and needs Bank 0 rework |
| `a7_l4_v448_i4mg_ternf2` | `L=4`, INT4 MinGRU, ternary `n_ffn=2` | 59,897 B | `$1600` | 130,752 | 1.7153 | 1.7700 | 1.7913 | 97.6% / 98.3% | −0.041 BPC worse than ALL-INT4 despite +25K more params |
| `a11_l3_v448_all_int4_glu1_perrowall` | `L=3`, ALL-INT4, SwiGLU `n_ffn=1`, per-row all | 56,051 B | `$1800` | 105,728 | 1.787* | 1.848* | — | — | Early-stopped at ep 14 (+0.055 BPC behind `a2` at same epoch) |

## What Worked (and What Didn't)

1. **Zero-ASM training & data lift (`v3.5`, −0.0885 BPC)**: Expanding the leak-free corpus to 223.7K titles (`val_v2` OOV 2.98% → 2.03%), pruning dead/absorbed BPE merges with Viterbi EM segmentation (2.14 → 2.21 chars/tok), distilling from a 2×9.1M ensemble (`1.3788` BPC), learning `EMB_LUT[16]` + LSQ steps with progressive `q_blend` (FP32 → soft → hard STE), and taking latent-weight EMA dropped `VSSM v3` from `1.9126` to `1.8241` with zero assembly changes.
2. **Extra ternary FFN (`v3.6a`) and `V=512` (`v3.6b`) did not beat `v3.5`**: Adding a third ternary FFN tile (`1.8337`) or widening vocabulary to `V=512` (`1.8380`; `Oracle v4` also trailed `1.3939` vs `1.3788`) hurt BPC at `D=64`. The bottleneck in `v3` was ternary weight precision, state collapse, and ReLU death rather than ternary parameter count.
3. **Weight-tying `Emb` + `lm_head` unlocked ALL-INT4 (`v4.0`, −0.0781 BPC over `v3.5`)**: Tying input embeddings to `W_lm` nibbles via `EMB_LUT[16]` reclaimed 14,336 B of Flash, paying for unified sign-magnitude INT4 (`|x| >> 1`) across all MinGRU and FFN matrices, per-row `scale_u8` on `lm_head` (learned 6.2× dynamic range across tokens), scale-folded dynamic L1 Pre-Norm (lifting `|h|` mean from `17.6` in `v3.4` to `29.2–33.5`), `SiLU-4x` `ACT_LUT`, Flash-fetched `k=3` Layer-0 conv, diagonal state feedback (`u_z ⊙ h`, `u_h ⊙ h`), and `CUR_COL`/`CUR_ROW` position embeddings — all inside `59,339 B <= $1800` and `491 B` peak WRAM.
4. **ALL-INT4 decisively beat ternary FFN**: `a2` (`105.6K` ALL-INT4 params) beat `a7` (`130.8K` ternary-FFN params) by −0.041 BPC and eliminated the +0.23 BPC shock at `q_blend = 1.0`.
5. **Exact tail-mass `T=1.0` KD + micro-LR cooling (`1.7517` → `1.7460`)**: Inspecting the Top-24 KD cache showed 18.1% median probability mass outside Top-24; renormalizing Top-24 to 1.0 falsely crushed tail tokens, and `z_loss=5e-3*(lse-6.8)^2` fought CE on low/high-entropy tokens. Cooling AdamW from `2.5e-4` down to `3e-6` with exact Top-24 + tail-mass `T=1.0` forward KL and a zero-distortion hinge guard (`|logit| > 7.5`) stopped INT4 boundary oscillation (`EMA` dropped `val_v3` `1.6761 -> 1.6730`, `test_int` `1.7517 -> 1.7470`), and 2-pass discrete integer polish (`n_train_cal=2400`) closed the final step to `1.7460`.
6. **Hardware decode guard (`decode_cfg = 0x03`)**: Enforcing 4×12 word-wrap legality and a 4-token repetition penalty (`1.5` nats on `v >= 52`) in Top-12 selection leaves raw logits untouched for BPC while lifting valid 4×12 VMU formatting from 92.0% (`v3.4`) to 100.0% at `< 1,500` cycles/tok overhead.

## Before vs. After (`v2.0` vs. `v3.4` vs. `v4.0`)

| Subreddit | `v2.0` (`2.1204` BPC) | `v3.4` (`1.9126` BPC) | `v4.0` (`1.7460` BPC) |
|---|---|---|---|
| `r/ASKRED` | `WHAT IS YOUR / WIFE BEST / MADE OF / SUNNCHEZE?` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` | `WHAT IS THE / WORST MOVIE / YOU KNOW OF / YOUR LIFE?` |
| `r/ASKRED` | `WHAT IS / REDDIT IS / NOTHER SO / FOOD?` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` | `WHAT DO YOU / DO WHEN YOU / GET A JOB?` |
| `r/AITA` | `AITA FOR / TELLING MY / MOM WEDDING / A MONG?` | `AITA FOR / BEING UPSET / MY SON?` | `AITA FOR / REFUSING TO / SWITCH WITH / MY ROOMMATE?` |
| `r/AITA` | `AITA FOR / KNOW THIS / TEGS OF / MY FAMILY` | `AITA FOR / BEING UPSET / MY FRIEND'S / PARTY?` | `AITA FOR / CALLING OUT / MY MOM ON / MY EX?` |
| `r/ELI5` | `WHY IS / SUNCIES AT / THE MAD?` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` | `HOW DOES A / SUN WORK?` |
| `r/ELI5` | `WHY IS IT / STOPER / BLINDER` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` | `HOW CAN WE / BECOME THE / SPECIAL / SPECIES?` |
| `r/DADJOK` | `I HAVE A / CRETUT OF / DADS LINK?` | `I WAS TOLD / MY DAD JOKES` | `I GOT A / JOKE ABOUT / THE BIRTHDAY` |
| `r/DADJOK` | `WHAT DO YOU / CALL A PA / DUBLINES / TEACH DAD?` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` | `WHAT DO YOU / CALL A / TATTOO TO / MICROWAVE?` |

![VMU sample grid](ml/out/vmu_samples_grid.png)
