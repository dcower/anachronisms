# `r/VMU v3` Hillclimb Experiment Log (`vmu-ssm-512b/EXPERIMENTS.md`)

A disciplined, apples-to-apples ML hillclimb improving our 2024 **MinGRU + BitNet b1.58** State-Space Language Model running natively inside a **1998 Sega Dreamcast VMU** (**strictly `<=512 B` WRAM** and **`<=64 KB` single-bank `LDC` Flash ROM**).

All experiment artifacts and raw JSON metrics live in [`ml/out/experiments.json`](ml/out/experiments.json) and can be reproduced via [`ml/hillclimb_v3.py`](ml/hillclimb_v3.py).

---

## Measurement Discipline

- **Standardized Held-Out Test Split**: Every experiment (Exp 0 through Exp 4 + the 3.3M Transformer Teacher oracle) is evaluated on the **exact same frozen 1,199-title real human Reddit test split** (`ml/out/benchmark_test.json`, **41,583 raw characters**), strictly excluded from all training & validation splits (**zero leakage**).
- **Primary Metric — Bits-Per-Character (`BPC`)**:
  $$\text{BPC} = \frac{\sum \text{NLL}_{\text{nats}}}{\ln(2) \cdot 41{,}583}$$
  Using character-normalized BPC makes **`V = 255`** (`1.88 chars/tok`) and **`V = 448`** (`2.14 chars/tok`) 100% apples-to-apples comparable!
- **Hardware-Exact Evaluation**: Every quantized student reports BOTH PyTorch QAT `test_bpc_pytorch` AND **100% pure-integer Sanyo LC8670 `test_bpc_int_exact`** computed directly by `ref_infer.py` (zero float ops in inference).

---

## Hillclimb Progression Table

| Stage | Model / Change | Train Data | Vocab | Params | Weights (Flash) | WRAM | Clean `val_bpc` | Frozen `test_bpc` (PyT) | Frozen `test_bpc` (Int Exact) | `test_ppl` (Int) | Known Words (BAL / CALM) | Valid VMU Fmt |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Exp 0** | `v2.0` Baseline (`414ce74`): `L=3, D=64, D_ff=48, n_ffn=1`, INT8 emb + ternary `lm_head` | 21.6K | 255 (6B) | 89,103 | 37,753 B | 448 B | — | 2.1167 | **2.1204** | 13.600 | 87.8% / 91.3% | 86.0% |
| **Exp 1** | `v3.1` Data Scale + Dict Cleaning (exact same `v2` arch & `V=255`) | 137.4K | 255 (6B) | 89,103 | 37,753 B | 448 B | 2.0244 | 2.1145 | 2.1235 | 13.652 | 89.5% / 87.8% | 91.0% |
| **Exp 2** | `v3.2` **`VSSM v3` Arch**: `V=448` (8B/tok) + INT4 LUT `emb` + INT4 sign-mag `lm_head` (`x>>1`) + `n_ffn=2` (96 FFN/layer), CE only (12 ep) | 137.4K | 448 (8B) | 147,968 | 53,244 B | 469 B | 1.8186 | 1.9250 | **1.9309** (`-0.190`) | 14.913 | 94.5% / 94.3% | **99.0%** |
| *Exp 3a* | *Oracle Teacher: 4-layer `d=256` Causal Transformer (FP16 autocast, 8 ep)* | 137.4K | 448 (8B) | 3,290,624 | *(~13.2 MB)* | *(N/A)* | *1.6152* | *1.7383* | *n/a* | *11.390* | *—* | *—* |
| **Exp 3** | `v3.3` Fixed Teacher KD (`T=2.0, α=0.5`, 12 ep) into `VSSM v3` Student | 137.4K | 448 (8B) | 147,968 | 53,244 B | 469 B | 1.8815 | 1.9869 | 1.9882 (`+0.057`) | 16.157 | **95.7% / 96.0%** | 90.0% |
| **Exp 4** | **`v3.4` Shipped (`VSSM v3`)**: Exp 3 KD-warmstart → 18 ep Pure CE Cosine Convergence (`lr 0.008→1e-4`, 30 ep total) | 137.4K | 448 (8B) | 147,968 | **53,244 B** | **469 B** | **1.8040** | **1.9094** | **1.9126 (`-0.208`)** | **14.535** | **94.8% / 95.2%** | 92.0% |

### Headline Result

- **Total Bit-Exact BPC Gain**: `2.1204` → **`1.9126 BPC` (`-0.2078 BPC`)**, closing **54.4% of the entire BPC gap** between our shipped `v2.0` baseline (`2.1204`) and a 3.3M-parameter FP32 Transformer oracle (`1.7383`) — while running strictly inside **469 / 512 bytes of RAM** (`192 B` 3-layer hidden state, `0 B VTRBF`) and **53,244 bytes** (`CRC16=0x3C0D`) of single-bank `LDC` Flash!
- **Near-Zero Hardware Quantization Gap**: Only **`+0.0032 BPC`** separates PyTorch QAT (`1.9094`) from bit-exact 8-bit integer Sanyo LC8670 execution (`1.9126`).
- **Dramatic Fluency Jump**: Known English word rate jumped **`+7.0` percentage points** (`87.8%` → **`94.8%` BAL / `95.2%` CALM**), and token compression improved from `1.88` → **`2.14 chars/tok`** (+14% characters per forward pass).

---

## Scientific Takeaways & Hypotheses Tested

1. **Exp 1 isolated the true bottleneck (Capacity vs Data)**:
   - Scaling the corpus 6.4× (`21.6K → 137.4K` dictionary-cleaned real Reddit titles) immediately cut clean `val_bpc` to `2.0244` and boosted valid VMU formatting (`86% → 91%`), **yet** barely moved unfiltered frozen `test_bpc` (`2.1204 → 2.1235`). Why? With `V=255` and a 1.58-bit ternary `lm_head`, the v2 model was already **capacity-bottlenecked** at the output softmax and vocabulary!
2. **Exp 2 unlocked the single largest leap (`-0.1895 BPC`, `+6.7%` known words)**:
   - Moving `WEIGHTS_BASE` from `$2000` → `$1800` (`59,392 B` single-bank `LDC` budget), compressing embeddings to **INT4 with a 16-byte `EMB_LUT`**, upgrading `lm_head` to **sign-magnitude INT4 with exact `x >> 1` arithmetic pre-shift** (guaranteeing `|acc| <= 28,672 <= 32,767`, zero 16-bit overflow!), expanding BPE to **`V = 448` (`8 bytes/tok`)**, and running **`n_ffn = 2` sequential 48-wide ReLU FFNs per layer (`96` FFN neurons/layer, ZERO extra WRAM!)** slashed `test_bpc_int` from `2.1235` → **`1.9309`** and drove known words to **`94.5%`** and valid VMU formatting to **`99.0%`**.
   - *(Note on optional causal `k=3` depthwise conv: storing `x_{t-1}, x_{t-2}` for `D=64` would cost `+128 B` WRAM, exceeding our `43 B` free WRAM headroom without sacrificing Layer 3; `L=3` + `n_ffn=2` proved far more RAM-efficient.)*
3. **Exp 3 revealed a textbook Low-Bit Capacity-Gap Distillation effect — and Exp 4 solved it**:
   - Distilling directly with fixed `T = 2.0, α = 0.5` from the 3.3M Transformer Teacher (`1.7383` test BPC) **hurt BPC** (`1.9309 → 1.9882`, `+0.057 BPC`) because forcing a tiny 192B-state student with Q3.4 INT8 clamped logits (`[-7.94, +7.94]`) to match a 3.3M teacher's broad tail entropy flattened the student's logits. **However**, Exp 3 achieved the **highest real-word accuracy of any run (`95.7% BAL / 96.0% CALM`)**!
   - **Hypothesis-Driven Fix (Exp 4)**: Resuming from Exp 3's KD-warmstarted checkpoint and running 18 epochs of **Pure CE cosine convergence** (`lr: 0.008 → 0.0001`, `α = 0`) preserved the Teacher's clean lexical representations (`94.8% BAL / 95.2% CALM` known words) while re-sharpening the Q3.4 logits — beating **both** Exp 3 (`-0.0756 BPC`) and Exp 2 (`-0.0183 BPC`) to reach our final shipped **`1.9126` integer test BPC (`1.8040` clean val BPC)**!

---

## Before vs. After Showcase (`v2.0` vs. `v3.4` Shipped, Bit-Exact Integer Engine)

| Subreddit | `v2.0` Baseline (`414ce74`, `2.1204` BPC) | `v3.4` Shipped (`VSSM v3`, `1.9126` BPC) |
|---|---|---|
| `r/ASKRED` | `WHAT IS YOUR / WIFE BEST / MADE OF / SUNNCHEZE?` | `REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?` |
| `r/ASKRED` | `WHAT IS / REDDIT IS / NOTHER SO / FOOD?` | `WHAT ARE / SOME GOOD / SPEED FOR / YOUR LIFE?` |
| `r/AITA` | `AITA FOR / TELLING MY / MOM WEDDING / A MONG?` | `AITA FOR / BEING UPSET / MY SON?` |
| `r/AITA` | `AITA FOR / KNOW THIS / TEGS OF / MY FAMILY` | `AITA FOR / BEING UPSET / MY FRIEND'S / PARTY?` |
| `r/ELI5` | `WHY IS / SUNCIES AT / THE MAD?` | `HOW DID THE / ROMANS GET / MILKING / SOUNDING?` |
| `r/ELI5` | `WHY IS IT / STOPER / BLINDER` | `HOW CAN / "SMELL" / REALLY IN / PUBLIC?` |
| `r/DADJOK` | `I HAVE A / CRETUT OF / DADS LINK?` | `I WAS TOLD / MY DAD JOKES` |
| `r/DADJOK` | `WHAT DO YOU / CALL A PA / DUBLINES / TEACH DAD?` | `WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?` |

![r/VMU v3.4 48x32 VMU LCD Sample Grid](ml/out/vmu_samples_grid.png)
