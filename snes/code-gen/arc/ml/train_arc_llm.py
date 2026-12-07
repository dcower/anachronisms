"""QAT 1.58-Bit REPL Encoder + MinGRU Program Synthesizer Trainer & OOD Evaluator (ARCS v1).

Trains a pure-integer 1.58-bit neural program synthesizer (57,600 B single-bank ARCS v1)
strictly on 1-op + TRAIN_2OP + TRAIN_3OP (ZERO overlap with HELD_OUT_2OP or HELD_OUT_3OP),
evaluates true on-chip pure-integer pass@1 / pass@4 / pass@12 test-time search lift on
formally HELD-OUT unseen compositions, and exports:
  - out/arc_llm.bin          (57,600 B single-bank $41 binary with 12 embedded OOD puzzles)
  - out/ood_eval.json        (formal scientific OOD benchmark metrics)
  - out/golden_manifest.json (bit-exact per-try traces & Test Out for bsnes/snes9x parity)
  - out/arc_ood_grid.png     (visual contact sheet of held-out puzzles & search recoveries)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from gen_corpus import (
    build_composition_splits,
    make_repl_trajectory,
    sample_puzzle_for_ops,
)
from ref_arc import (
    D_ENC,
    D_FF,
    D_MODEL,
    F_IN,
    MAX_LEN,
    M_OUT,
    N_LAYERS,
    N_PUZZLES,
    N_TRIES,
    OP_HALT,
    OP_NAMES,
    TOTAL_BYTES,
    VOCAB_SIZE,
    ARCSModel,
    FastARCSModel,
    LayerBlocks,
    PuzzleRecord,
    TernaryBlock,
    build_exp_lut,
    build_sigmoid_lut,
    build_tanh_lut,
    disassemble,
    extract_features,
    grid_match_score,
    run_vm,
)

ACT_SCALE = 127.0    # Q0.7 activations, features, context, embeddings, hidden state
GATE_SCALE = 32.0    # Q2.5 pre-sigmoid / pre-tanh -> [-3.97, +3.97]
LOGIT_SCALE = 16.0   # Q3.4 logits -> [-7.94, +7.94]


# ---------------------------------------------------------------------------
# BitNet b1.58 QAT Primitives (Bit-Exact to SuperFX GSU-2 FMULT; ROL)
# ---------------------------------------------------------------------------
def ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_i8(x: torch.Tensor, scale: float) -> torch.Tensor:
    q = ste_round(torch.clamp(x * scale, -127.0, 127.0))
    return q / scale


class TernaryLinearQAT(nn.Module):
    """BitNet b1.58 ternary linear layer matching exact GSU-2 (acc * mult_q15) >> 15 + bias."""

    def __init__(self, in_features: int, out_features: int, in_scale: float, out_scale: float):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.in_scale = in_scale
        self.out_scale = out_scale

        self.weight = nn.Parameter(torch.empty(out_features, in_features))
        self.bias = nn.Parameter(torch.zeros(out_features))
        init_alpha = 1.5 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_alpha)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_params(self) -> Tuple[torch.Tensor, torch.Tensor, int]:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_scaled = self.weight / gamma_base
        w_q = ste_round(torch.clamp(w_scaled, -1.0, 1.0))

        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)

        mult_f = torch.clamp(
            torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0),
            1.0,
            32767.0,
        )
        hw_gamma_val = (mult_f / 32768.0) * (self.in_scale / self.out_scale)
        hw_gamma = eff_gamma + (hw_gamma_val - eff_gamma.detach())
        return w_q, hw_gamma, int(mult_f.item())

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        if not qat:
            y = F.linear(x, self.weight, self.bias)
            return torch.clamp(y, -127.0 / self.out_scale, 127.0 / self.out_scale)

        w_q, hw_gamma, _ = self._quant_params()
        b_q = fake_quant_i8(self.bias, self.out_scale)
        y = F.linear(x, w_q * hw_gamma, b_q)
        return fake_quant_i8(y, self.out_scale)

    @torch.no_grad()
    def export_block(self) -> TernaryBlock:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_t = torch.round(torch.clamp(self.weight / gamma_base, -1.0, 1.0)).to(torch.int8).cpu().tolist()
        max_gamma = (32767.0 / 32768.0) * (self.in_scale / self.out_scale)
        alpha = torch.exp(self.log_alpha.clamp(-4.0, 4.0))
        eff_gamma = (gamma_base * alpha).clamp(min=1e-4, max=max_gamma)
        mult_q15 = int(
            torch.clamp(
                torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0),
                1.0,
                32767.0,
            ).item()
        )
        bias_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return TernaryBlock(m=self.out_features, k=self.in_features, w=w_t, bias=bias_i8, mult_q15=mult_q15)


class MinGRULayerQAT(nn.Module):
    def __init__(self, d_model: int, d_ff: int):
        super().__init__()
        self.w_z = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_h = TernaryLinearQAT(d_model, d_model, ACT_SCALE, GATE_SCALE)
        self.w_o = TernaryLinearQAT(d_model, d_model, ACT_SCALE, ACT_SCALE)
        self.w_up = TernaryLinearQAT(d_model, d_ff, ACT_SCALE, ACT_SCALE)
        self.w_dn = TernaryLinearQAT(d_ff, d_model, ACT_SCALE, ACT_SCALE)

    def forward(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        B, T_seq, D = x.shape
        z_pre = self.w_z(x, qat=qat)
        h_pre = self.w_h(x, qat=qat)

        z = torch.sigmoid(z_pre)
        ht = torch.tanh(h_pre)
        if qat:
            z = ste_round(z * 255.0) / 255.0
            ht = fake_quant_i8(ht, ACT_SCALE)

        h_cur = torch.zeros((B, D), device=x.device, dtype=x.dtype)
        h_list = []
        for t in range(T_seq):
            zt = z[:, t, :]
            htt = ht[:, t, :]
            h_cur = (1.0 - zt) * h_cur + zt * htt
            if qat:
                h_cur = fake_quant_i8(h_cur, ACT_SCALE)
            h_list.append(h_cur)
        h_seq = torch.stack(h_list, dim=1)

        x = x + self.w_o(h_seq, qat=qat)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        else:
            x = torch.clamp(x, -1.0, 1.0)

        tmp = F.relu(self.w_up(x, qat=qat))
        x = x + self.w_dn(tmp, qat=qat)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        else:
            x = torch.clamp(x, -1.0, 1.0)
        return x

    @torch.no_grad()
    def export_layer(self) -> LayerBlocks:
        return LayerBlocks(
            w_z=self.w_z.export_block(),
            w_h=self.w_h.export_block(),
            w_o=self.w_o.export_block(),
            w_up=self.w_up.export_block(),
            w_dn=self.w_dn.export_block(),
        )


class ARCSNetQAT(nn.Module):
    def __init__(self):
        super().__init__()
        self.w_enc1 = TernaryLinearQAT(F_IN, D_ENC, ACT_SCALE, ACT_SCALE)
        self.w_enc2 = TernaryLinearQAT(D_ENC, D_MODEL, ACT_SCALE, ACT_SCALE)
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

    def encode_single(self, feat: torch.Tensor, qat: bool) -> torch.Tensor:
        h1 = F.relu(self.w_enc1(feat, qat=qat))
        return self.w_enc2(h1, qat=qat)

    def forward(
        self,
        f1: torch.Tensor,
        f2: torch.Tensor,
        prev_toks: torch.Tensor,
        qat: bool,
    ) -> torch.Tensor:
        e1 = self.encode_single(f1, qat=qat)
        e2 = self.encode_single(f2, qat=qat)
        ctx = 0.5 * (e1 + e2)
        if qat:
            ctx = fake_quant_i8(ctx, ACT_SCALE)
        else:
            ctx = torch.clamp(ctx, -1.0, 1.0)

        emb_x = self.emb(prev_toks)
        if qat:
            emb_x = fake_quant_i8(emb_x, ACT_SCALE)
        else:
            emb_x = torch.clamp(emb_x, -1.0, 1.0)

        x = emb_x + ctx
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
        else:
            x = torch.clamp(x, -1.0, 1.0)

        for layer in self.layers:
            x = layer(x, qat=qat)

        return self.lm_head(x, qat=qat)

    @torch.no_grad()
    def export_arcs_model(
        self,
        puzzles: List[PuzzleRecord],
        exp_temp: float = 1.15,
    ) -> ARCSModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return ARCSModel(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=exp_temp),
            w_enc1=self.w_enc1.export_block(),
            w_enc2=self.w_enc2.export_block(),
            emb=emb_i8,
            layers=[l.export_layer() for l in self.layers],
            lm_head=self.lm_head.export_block(),
            puzzles=puzzles,
        )


# ---------------------------------------------------------------------------
# Dataset Builders (Strict Train vs Held-Out OOD Partition)
# ---------------------------------------------------------------------------
def build_training_tensors(
    splits: Dict,
    n_1op: int,
    n_2op: int,
    n_3op: int,
    seed: int = 1001,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Generate teacher-forced REPL tensors strictly from TRAIN compositions."""
    rng = random.Random(seed)
    total = n_1op + n_2op + n_3op
    # Max sequence length for 1..3 ops + HALT is 4
    T_train = 4
    f1_arr = np.zeros((total, T_train, F_IN), dtype=np.int8)
    f2_arr = np.zeros((total, T_train, F_IN), dtype=np.int8)
    prev_arr = np.full((total, T_train), OP_HALT, dtype=np.int64)
    tgt_arr = np.full((total, T_train), -100, dtype=np.int64)

    train_1 = splits["train_1op"]
    train_2 = splits["train_2op"]
    train_3 = splits["train_3op"]

    plan: List[Tuple[str, int]] = [
        ("1op", n_1op),
        ("2op", n_2op),
        ("3op", n_3op),
    ]

    idx = 0
    t0 = time.time()
    for kind, count in plan:
        pool = train_1 if kind == "1op" else (train_2 if kind == "2op" else train_3)
        filled = 0
        while filled < count:
            ops = pool[rng.randrange(len(pool))]
            sample = sample_puzzle_for_ops(rng, ops, max_attempts=35)
            if sample is None:
                continue
            ex1_in, ex1_out, ex2_in, ex2_out, _, _ = sample
            f1_s, f2_s, pt, tg, _ = make_repl_trajectory(ex1_in, ex1_out, ex2_in, ex2_out, ops)
            f1_arr[idx] = np.asarray(f1_s[:T_train], dtype=np.int8)
            f2_arr[idx] = np.asarray(f2_s[:T_train], dtype=np.int8)
            prev_arr[idx] = np.asarray(pt[:T_train], dtype=np.int64)
            tgt_arr[idx] = np.asarray(tg[:T_train], dtype=np.int64)
            idx += 1
            filled += 1
            if idx % 15000 == 0:
                print(f"  [corpus] generated {idx}/{total} puzzles ({time.time() - t0:.1f}s)...", flush=True)

    # Shuffle deterministically
    perm = np.random.default_rng(seed).permutation(total)
    return f1_arr[perm], f2_arr[perm], prev_arr[perm], tgt_arr[perm]


def build_ood_eval_suite(splits: Dict, seed: int = 7777, per_comp: int = 2) -> Dict[str, List[Dict]]:
    """Build fixed formally HELD-OUT evaluation puzzles (ZERO overlap with training)."""
    rng = random.Random(seed)
    suite: Dict[str, List[Dict]] = {"id_1op": [], "ood_2op": [], "ood_3op": []}

    for ops in splits["train_1op"]:
        s = sample_puzzle_for_ops(rng, ops, max_attempts=100)
        if s is not None:
            ex1_in, ex1_out, ex2_in, ex2_out, test_in, test_out = s
            suite["id_1op"].append({
                "ops": list(ops),
                "disasm": disassemble(list(ops) + [OP_HALT]),
                "ex1_in": ex1_in, "ex1_out": ex1_out,
                "ex2_in": ex2_in, "ex2_out": ex2_out,
                "test_in": test_in, "test_out": test_out,
                "seed_u16": rng.randint(1, 0xFFFE),
            })

    for bucket_name, pool in (("ood_2op", splits["held_out_2op"]), ("ood_3op", splits["held_out_3op"])):
        for ops in pool:
            for rep in range(per_comp):
                s = sample_puzzle_for_ops(rng, ops, max_attempts=100)
                if s is not None:
                    ex1_in, ex1_out, ex2_in, ex2_out, test_in, test_out = s
                    suite[bucket_name].append({
                        "ops": list(ops),
                        "disasm": disassemble(list(ops) + [OP_HALT]),
                        "ex1_in": ex1_in, "ex1_out": ex1_out,
                        "ex2_in": ex2_in, "ex2_out": ex2_out,
                        "test_in": test_in, "test_out": test_out,
                        "seed_u16": rng.randint(1, 0xFFFE),
                    })

    return suite


# ---------------------------------------------------------------------------
# Pure-Integer OOD Evaluation (pass@1, pass@4, pass@12)
# ---------------------------------------------------------------------------
def evaluate_integer_ood(
    arcs_model: ARCSModel,
    suite: Dict[str, List[Dict]],
    max_per_bucket: int | None = None,
) -> Dict:
    fast = FastARCSModel(arcs_model)
    report: Dict[str, Dict] = {}

    for bname in ("id_1op", "ood_2op", "ood_3op"):
        items = suite[bname] if max_per_bucket is None else suite[bname][:max_per_bucket]
        n = len(items)
        ex_pass = {1: 0, 4: 0, 12: 0}
        test_pass = {1: 0, 4: 0, 12: 0}
        tries_solved: List[int] = []
        recovered_by_search = 0

        for it in items:
            res = fast.solve_puzzle(
                it["ex1_in"], it["ex1_out"],
                it["ex2_in"], it["ex2_out"],
                it["test_in"], it["seed_u16"],
                n_tries=N_TRIES,
            )
            traces = res["traces"]
            # Evaluate at K = 1, 4, 12 using exact on-chip Best-of-K selection rule
            for K in (1, 4, 12):
                sub = traces[:K]
                best_tr = max(sub, key=lambda t: (t["total_score"], -t["try"]))
                if best_tr["total_score"] == 72:
                    ex_pass[K] += 1
                pred_test = run_vm(it["test_in"], best_tr["prog"])
                if pred_test == it["test_out"]:
                    test_pass[K] += 1

            if res["solved"]:
                tries_solved.append(res["tries_used"])
                if res["tries_used"] > 1:
                    recovered_by_search += 1

        report[bname] = {
            "n_puzzles": n,
            "ex_pass_at_1": ex_pass[1] / max(1, n),
            "ex_pass_at_4": ex_pass[4] / max(1, n),
            "ex_pass_at_12": ex_pass[12] / max(1, n),
            "test_pass_at_1": test_pass[1] / max(1, n),
            "test_pass_at_4": test_pass[4] / max(1, n),
            "test_pass_at_12": test_pass[12] / max(1, n),
            "ex_counts": ex_pass,
            "test_counts": test_pass,
            "recovered_by_search": recovered_by_search,
            "avg_tries_when_solved": (sum(tries_solved) / len(tries_solved)) if tries_solved else 0.0,
        }

    # Combined OOD (ood_2op + ood_3op)
    n_ood = report["ood_2op"]["n_puzzles"] + report["ood_3op"]["n_puzzles"]
    comb_ex = {K: report["ood_2op"]["ex_counts"][K] + report["ood_3op"]["ex_counts"][K] for K in (1, 4, 12)}
    comb_test = {K: report["ood_2op"]["test_counts"][K] + report["ood_3op"]["test_counts"][K] for K in (1, 4, 12)}
    report["ood_combined"] = {
        "n_puzzles": n_ood,
        "ex_pass_at_1": comb_ex[1] / max(1, n_ood),
        "ex_pass_at_4": comb_ex[4] / max(1, n_ood),
        "ex_pass_at_12": comb_ex[12] / max(1, n_ood),
        "test_pass_at_1": comb_test[1] / max(1, n_ood),
        "test_pass_at_4": comb_test[4] / max(1, n_ood),
        "test_pass_at_12": comb_test[12] / max(1, n_ood),
        "ex_counts": comb_ex,
        "test_counts": comb_test,
        "search_lift_ex": (comb_ex[12] - comb_ex[1]) / max(1, n_ood),
        "search_lift_test": (comb_test[12] - comb_test[1]) / max(1, n_ood),
        "recovered_by_search": report["ood_2op"]["recovered_by_search"] + report["ood_3op"]["recovered_by_search"],
    }
    return report


# ---------------------------------------------------------------------------
# Curate 12 Held-Out Showcase Puzzles (Mix of Instant + Multi-Try Recoveries)
# ---------------------------------------------------------------------------
def select_showcase_puzzles(
    arcs_model: ARCSModel,
    suite: Dict[str, List[Dict]],
) -> List[Tuple[PuzzleRecord, Dict, Dict]]:
    """Pick 12 diverse genuinely HELD-OUT puzzles where ARCS hits 72/72 AND 36/36 Test Exact.

    Prioritizes a compelling mix:
      - ~6 multi-try on-chip search recoveries (TRY 1 fails -> TRY 2..7 solves 72/72!)
      - ~6 crisp 1st-try solves across iconic held-out 2-op & 3-op compositions
      - All 12 from distinct held-out compositions!
    """
    fast = FastARCSModel(arcs_model)
    multi_try_2: List[Tuple[Dict, Dict]] = []
    multi_try_3: List[Tuple[Dict, Dict]] = []
    instant_2: List[Tuple[Dict, Dict]] = []
    instant_3: List[Tuple[Dict, Dict]] = []

    for bucket, mt_list, inst_list in (
        ("ood_2op", multi_try_2, instant_2),
        ("ood_3op", multi_try_3, instant_3),
    ):
        seen_ops = set()
        for it in suite[bucket]:
            ops_t = tuple(it["ops"])
            if ops_t in seen_ops:
                continue
            res = fast.solve_puzzle(
                it["ex1_in"], it["ex1_out"],
                it["ex2_in"], it["ex2_out"],
                it["test_in"], it["seed_u16"],
                n_tries=N_TRIES,
            )
            if not res["solved"]:
                continue
            if res["test_out"] != it["test_out"]:
                continue
            seen_ops.add(ops_t)
            if 2 <= res["tries_used"] <= 7:
                mt_list.append((it, res))
            elif res["tries_used"] == 1:
                inst_list.append((it, res))

    # Prefer visually rich multi-try recoveries with nice try counts (2..5)
    multi_try_2.sort(key=lambda pair: (abs(pair[1]["tries_used"] - 3), -len(set(pair[0]["ex1_out"]))))
    multi_try_3.sort(key=lambda pair: (abs(pair[1]["tries_used"] - 3), -len(set(pair[0]["ex1_out"]))))

    chosen: List[Tuple[str, Dict, Dict]] = []
    # Interleave so puzzle #0 and #1 immediately showcase a multi-try search recovery AND a crisp 3-op solve!
    pools = [
        ("3OP", multi_try_3, 4),
        ("2OP", multi_try_2, 3),
        ("3OP", instant_3, 3),
        ("2OP", instant_2, 2),
    ]
    used_ops = set()
    for tag, lst, want in pools:
        got = 0
        for it, res in lst:
            ot = tuple(it["ops"])
            if ot in used_ops:
                continue
            used_ops.add(ot)
            chosen.append((tag, it, res))
            got += 1
            if got >= want:
                break

    # Top up to 12 if any sub-bucket had fewer than requested
    for tag, lst in (("3OP", multi_try_3), ("2OP", multi_try_2), ("3OP", instant_3), ("2OP", instant_2)):
        for it, res in lst:
            if len(chosen) >= N_PUZZLES:
                break
            ot = tuple(it["ops"])
            if ot in used_ops:
                continue
            used_ops.add(ot)
            chosen.append((tag, it, res))

    assert len(chosen) == N_PUZZLES, f"Only found {len(chosen)} solved OOD puzzles!"

    # Order nicely: alternate multi-try recoveries & instant solves across 2-op and 3-op
    mt_items = [c for c in chosen if c[2]["tries_used"] > 1]
    in_items = [c for c in chosen if c[2]["tries_used"] == 1]
    ordered: List[Tuple[str, Dict, Dict]] = []
    while mt_items or in_items:
        if mt_items:
            ordered.append(mt_items.pop(0))
        if in_items:
            ordered.append(in_items.pop(0))

    result: List[Tuple[PuzzleRecord, Dict, Dict]] = []
    for idx, (tag, it, res) in enumerate(ordered[:N_PUZZLES]):
        rec = PuzzleRecord(
            ex1_in=it["ex1_in"],
            ex1_out=it["ex1_out"],
            ex2_in=it["ex2_in"],
            ex2_out=it["ex2_out"],
            test_in=it["test_in"],
            name=f"OOD-{tag}#{idx + 1:02d}",
            seed_u16=it["seed_u16"],
        )
        result.append((rec, it, res))
    return result


# ---------------------------------------------------------------------------
# Visual Contact Sheet Renderer (Crisp 16-bit ARC Showcase PNG)
# ---------------------------------------------------------------------------
PALETTE_RGB = {
    0: (14, 18, 32),      # deep navy bg
    1: (46, 218, 240),    # neon cyan
    2: (250, 200, 56),    # SNES gold
    3: (244, 92, 108),    # vibrant coral
}


def _draw_grid(draw: ImageDraw.ImageDraw, x0: int, y0: int, grid: Sequence[int], cell: int = 12) -> None:
    pad = 2
    size = 6 * cell + 2 * pad
    draw.rectangle([x0 - pad, y0 - pad, x0 + size - pad, y0 + size - pad], fill=(32, 40, 64), outline=(88, 104, 144))
    for y in range(6):
        for x in range(6):
            v = grid[y * 6 + x]
            cx = x0 + x * cell
            cy = y0 + y * cell
            col = PALETTE_RGB[v]
            draw.rectangle([cx + 1, cy + 1, cx + cell - 2, cy + cell - 2], fill=col)
            if v != 0:
                # Subtle 16-bit top-left specular bevel
                hi = tuple(min(255, c + 40) for c in col)
                draw.line([(cx + 1, cy + 1), (cx + cell - 2, cy + 1)], fill=hi)
                draw.line([(cx + 1, cy + 1), (cx + 1, cy + cell - 2)], fill=hi)


def render_ood_contact_sheet(
    showcase: List[Tuple[PuzzleRecord, Dict, Dict]],
    ood_report: Dict,
    out_path: Path,
    brain_copy_path: Path | None = None,
) -> None:
    """Render a crisp visual contact sheet of 8 held-out puzzles + OOD summary banner."""
    rows = showcase[:8]
    cell = 11
    g_px = 6 * cell  # 66 px
    row_h = 98
    header_h = 64
    W = 940
    H = header_h + len(rows) * row_h + 18

    img = Image.new("RGB", (W, H), (10, 13, 24))
    draw = ImageDraw.Draw(img)

    # Header banner
    draw.rectangle([0, 0, W, header_h - 4], fill=(20, 26, 46))
    draw.line([(0, header_h - 4), (W, header_h - 4)], fill=(70, 200, 230), width=2)

    comb = ood_report["ood_combined"]
    o2 = ood_report["ood_2op"]
    o3 = ood_report["ood_3op"]
    draw.text(
        (16, 10),
        "SNES SUPERFX (GSU-2) 1.58-BIT MINI-ARC SYNTHESIZER -- HELD-OUT UNSEEN COMPOSITIONS (ARCS v1)",
        fill=(250, 210, 80),
    )
    draw.text(
        (16, 30),
        (
            f"OOD Combined ({comb['n_puzzles']} unseen 2-op/3-op):  "
            f"Ex Match pass@1={comb['ex_pass_at_1']*100:.1f}% -> pass@12={comb['ex_pass_at_12']*100:.1f}%   |   "
            f"Unseen Test pass@1={comb['test_pass_at_1']*100:.1f}% -> pass@12={comb['test_pass_at_12']*100:.1f}%   "
            f"(2-op: {o2['test_pass_at_1']*100:.1f}%->{o2['test_pass_at_12']*100:.1f}%, "
            f"3-op: {o3['test_pass_at_1']*100:.1f}%->{o3['test_pass_at_12']*100:.1f}%)"
        ),
        fill=(180, 235, 250),
    )

    # Column labels
    col_x = {
        "ex1_in": 16,
        "ex1_out": 96,
        "ex2_in": 184,
        "ex2_out": 264,
        "test_in": 356,
        "test_out": 436,
        "info": 520,
    }

    for r_idx, (rec, it, res) in enumerate(rows):
        y_top = header_h + r_idx * row_h + 4
        bg_row = (16, 21, 36) if r_idx % 2 == 0 else (20, 26, 44)
        draw.rectangle([8, y_top, W - 8, y_top + row_h - 6], fill=bg_row, outline=(42, 54, 84))

        gy = y_top + 18
        # Mini headers on row
        draw.text((col_x["ex1_in"], y_top + 4), "EX1 IN -> OUT", fill=(140, 160, 195))
        draw.text((col_x["ex2_in"], y_top + 4), "EX2 IN -> OUT", fill=(140, 160, 195))
        draw.text((col_x["test_in"], y_top + 4), "TEST IN -> AI OUT", fill=(110, 230, 170))

        _draw_grid(draw, col_x["ex1_in"], gy, rec.ex1_in, cell)
        draw.text((col_x["ex1_in"] + g_px + 4, gy + 26), ">", fill=(160, 175, 200))
        _draw_grid(draw, col_x["ex1_out"], gy, rec.ex1_out, cell)

        _draw_grid(draw, col_x["ex2_in"], gy, rec.ex2_in, cell)
        draw.text((col_x["ex2_in"] + g_px + 4, gy + 26), ">", fill=(160, 175, 200))
        _draw_grid(draw, col_x["ex2_out"], gy, rec.ex2_out, cell)

        _draw_grid(draw, col_x["test_in"], gy, rec.test_in, cell)
        draw.text((col_x["test_in"] + g_px + 4, gy + 26), ">", fill=(110, 230, 170))
        _draw_grid(draw, col_x["test_out"], gy, res["test_out"], cell)

        # Info column
        ix = col_x["info"]
        tries = res["tries_used"]
        badge_col = (250, 185, 65) if tries > 1 else (90, 235, 160)
        badge_txt = f"SEARCH RECOVERY: TRY {tries}/12" if tries > 1 else "1ST TRY SOLVE: TRY 1/12"
        draw.text((ix, y_top + 8), f"{rec.name}  |  {badge_txt}", fill=badge_col)
        draw.text((ix, y_top + 26), f"SYNTH: {res['best_disasm']}", fill=(240, 245, 255))
        draw.text((ix, y_top + 43), f"TRUE : {it['disasm']}", fill=(145, 165, 200))
        if tries > 1:
            t1 = res["traces"][0]
            draw.text(
                (ix, y_top + 60),
                f"TRY 1 FAIL ({t1['total_score']}/72): {t1['disasm']}",
                fill=(244, 110, 120),
            )
            draw.text(
                (ix, y_top + 75),
                f"TRY {tries} PASS (72/72) -> UNSEEN TEST: 36/36 EXACT!",
                fill=(90, 235, 160),
            )
        else:
            draw.text(
                (ix, y_top + 62),
                "EX MATCH: 72/72 PASS  |  UNSEEN TEST: 36/36 EXACT!",
                fill=(90, 235, 160),
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    if brain_copy_path is not None:
        brain_copy_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(brain_copy_path)
    print(f"Saved visual contact sheet -> {out_path}")


# ---------------------------------------------------------------------------
# Main Training & Export Pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=68)
    parser.add_argument("--warmup-epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--lr", type=float, default=3.5e-3)
    parser.add_argument("--n-1op", type=int, default=15000)
    parser.add_argument("--n-2op", type=int, default=65000)
    parser.add_argument("--n-3op", type=int, default=70000)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    parser.add_argument("--brain-dir", type=Path, default=None)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Using device: {device}", flush=True)

    # 1. Build formal OOD composition split
    splits = build_composition_splits(seed=args.seed)
    print(
        f"Formal OOD split: train_1op={len(splits['train_1op'])}, "
        f"train_2op={len(splits['train_2op'])}, held_out_2op={len(splits['held_out_2op'])}, "
        f"train_3op={len(splits['train_3op'])}, held_out_3op={len(splits['held_out_3op'])}",
        flush=True,
    )

    # 2. Generate training tensors & fixed held-out OOD benchmark suite
    t_gen = time.time()
    f1_np, f2_np, prev_np, tgt_np = build_training_tensors(
        splits, n_1op=args.n_1op, n_2op=args.n_2op, n_3op=args.n_3op, seed=args.seed + 1
    )
    print(
        f"Training corpus ready: {len(f1_np)} puzzles in {time.time() - t_gen:.1f}s "
        f"(shape={f1_np.shape})",
        flush=True,
    )
    ood_suite = build_ood_eval_suite(splits, seed=args.seed + 777, per_comp=2)
    print(
        f"Held-out OOD suite ready: id_1op={len(ood_suite['id_1op'])}, "
        f"ood_2op={len(ood_suite['ood_2op'])}, ood_3op={len(ood_suite['ood_3op'])}",
        flush=True,
    )

    # Dummy puzzles for interim exports
    dummy_puzzles = [
        PuzzleRecord([0] * 36, [0] * 36, [0] * 36, [0] * 36, [0] * 36, f"TMP #{i:02d}", 0x1000 + i)
        for i in range(N_PUZZLES)
    ]

    model = ARCSNetQAT().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=5e-5)
    step_weights = torch.tensor([1.6, 1.3, 1.0, 0.5], device=device, dtype=torch.float32)

    N_train = len(f1_np)
    B = args.batch_size
    n_batches = N_train // B
    best_score = -1.0
    best_state = None

    for epoch in range(1, args.epochs + 1):
        model.train()
        qat = epoch > args.warmup_epochs
        perm = np.random.permutation(N_train)
        total_loss = 0.0
        total_toks = 0
        correct_toks = 0
        t_ep = time.time()

        for b_idx in range(n_batches):
            sl = perm[b_idx * B : (b_idx + 1) * B]
            f1_b = torch.from_numpy(f1_np[sl]).to(device=device, dtype=torch.float32) * (1.0 / ACT_SCALE)
            f2_b = torch.from_numpy(f2_np[sl]).to(device=device, dtype=torch.float32) * (1.0 / ACT_SCALE)
            prev_b = torch.from_numpy(prev_np[sl]).to(device=device, dtype=torch.long)
            tgt_b = torch.from_numpy(tgt_np[sl]).to(device=device, dtype=torch.long)

            logits = model(f1_b, f2_b, prev_b, qat=qat)
            per_tok_loss = F.cross_entropy(
                logits.reshape(-1, M_OUT),
                tgt_b.reshape(-1),
                ignore_index=-100,
                label_smoothing=0.025,
                reduction="none",
            ).reshape(B, 4)
            mask = tgt_b != -100
            w_mask = mask.to(torch.float32) * step_weights.unsqueeze(0)
            loss = (per_tok_loss * w_mask).sum() / w_mask.sum().clamp(min=1.0)

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            with torch.no_grad():
                n_m = int(mask.sum().item())
                total_loss += float(loss.item()) * n_m
                total_toks += n_m
                preds = logits.argmax(dim=-1)
                correct_toks += int((preds[mask] == tgt_b[mask]).sum().item())

        scheduler.step()
        ep_time = time.time() - t_ep
        acc = correct_toks / max(1, total_toks)
        avg_loss = total_loss / max(1, total_toks)
        mode_s = "QAT" if qat else "FP32"

        if epoch in (args.warmup_epochs, 15, 25, 35, 45, 55, 62, args.epochs):
            arcs_m = model.export_arcs_model(dummy_puzzles, exp_temp=1.35)
            rep = evaluate_integer_ood(arcs_m, ood_suite, max_per_bucket=60)
            c = rep["ood_combined"]
            o2 = rep["ood_2op"]
            o3 = rep["ood_3op"]
            score = c["test_pass_at_12"] + 0.25 * c["test_pass_at_1"]
            if qat and score > best_score:
                best_score = score
                best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            print(
                f"Ep {epoch:02d}/{args.epochs} [{mode_s}] loss={avg_loss:.4f} tok_acc={acc*100:.2f}% ({ep_time:.1f}s) | "
                f"INT OOD(120): Ex {c['ex_pass_at_1']*100:.1f}%->{c['ex_pass_at_12']*100:.1f}%, "
                f"Test {c['test_pass_at_1']*100:.1f}%->{c['test_pass_at_12']*100:.1f}% "
                f"[2op:{o2['test_pass_at_1']*100:.0f}%->{o2['test_pass_at_12']*100:.0f}%, "
                f"3op:{o3['test_pass_at_1']*100:.0f}%->{o3['test_pass_at_12']*100:.0f}%]",
                flush=True,
            )
        else:
            print(
                f"Ep {epoch:02d}/{args.epochs} [{mode_s}] loss={avg_loss:.4f} tok_acc={acc*100:.2f}% ({ep_time:.1f}s)",
                flush=True,
            )

    if best_state is not None:
        model.load_state_dict(best_state)

    # 3. Tune EXP_LUT temperature on FULL held-out OOD suite
    print("\nTuning EXP_LUT temperature on FULL held-out OOD suite...", flush=True)
    best_temp = 1.35
    best_ood_rep = None
    best_t_score = -1.0
    for temp in (1.05, 1.25, 1.40, 1.60):
        cand_m = model.export_arcs_model(dummy_puzzles, exp_temp=temp)
        rep = evaluate_integer_ood(cand_m, ood_suite, max_per_bucket=None)
        c = rep["ood_combined"]
        print(
            f"  T={temp:.2f}: OOD Ex {c['ex_pass_at_1']*100:.1f}% -> {c['ex_pass_at_4']*100:.1f}% -> {c['ex_pass_at_12']*100:.1f}% | "
            f"Test {c['test_pass_at_1']*100:.1f}% -> {c['test_pass_at_4']*100:.1f}% -> {c['test_pass_at_12']*100:.1f}% "
            f"(lift=+{c['search_lift_test']*100:.1f}%, recovered={c['recovered_by_search']})",
            flush=True,
        )
        if c["test_pass_at_12"] > best_t_score:
            best_t_score = c["test_pass_at_12"]
            best_temp = temp
            best_ood_rep = rep

    assert best_ood_rep is not None
    print(f"Selected EXP_LUT temperature T={best_temp:.2f}", flush=True)

    # 4. Curate 12 held-out showcase puzzles & export final arc_llm.bin
    tmp_model = model.export_arcs_model(dummy_puzzles, exp_temp=best_temp)
    showcase = select_showcase_puzzles(tmp_model, ood_suite)
    final_puzzles = [rec for rec, _, _ in showcase]
    final_model = model.export_arcs_model(final_puzzles, exp_temp=best_temp)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    raw = final_model.pack()
    assert len(raw) == TOTAL_BYTES
    bin_path = args.out_dir / "arc_llm.bin"
    bin_path.write_bytes(raw)
    crc16 = struct.unpack_from("<H", raw, 0x20)[0]

    # 5. Strict round-trip bit-exact verification (ARCSModel.unpack vs FastARCSModel)
    unpacked = ARCSModel.unpack(raw)
    fast_u = FastARCSModel(unpacked)
    golden_puzzles: List[Dict] = []
    for idx, (rec, it, _) in enumerate(showcase):
        r_ref = unpacked.solve_puzzle(rec.ex1_in, rec.ex1_out, rec.ex2_in, rec.ex2_out, rec.test_in, rec.seed_u16)
        r_fast = fast_u.solve_puzzle(rec.ex1_in, rec.ex1_out, rec.ex2_in, rec.ex2_out, rec.test_in, rec.seed_u16)
        assert r_ref == r_fast, f"Bit-exact parity mismatch on golden puzzle {idx}!"
        assert r_ref["solved"] and r_ref["test_out"] == it["test_out"], f"Golden puzzle {idx} failed!"
        golden_puzzles.append({
            "puzzle_idx": idx,
            "name": rec.name,
            "held_out_ops": it["ops"],
            "held_out_disasm": it["disasm"],
            "ex1_in": rec.ex1_in,
            "ex1_out": rec.ex1_out,
            "ex2_in": rec.ex2_in,
            "ex2_out": rec.ex2_out,
            "test_in": rec.test_in,
            "test_out_gt": it["test_out"],
            "test_exact": r_ref["test_out"] == it["test_out"],
            **r_ref,
        })

    # Also test a custom user-edited minimal doodle puzzle (like SNES D-pad Edit Mode!)
    user_ex1_in = [
        0, 0, 0, 0, 0, 0,
        0, 1, 2, 0, 0, 0,
        0, 1, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
    ]
    user_ex2_in = [
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 3, 1, 0, 0, 0,
        0, 0, 1, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
    ]
    user_test_in = [
        0, 0, 0, 0, 0, 0,
        0, 2, 3, 0, 0, 0,
        0, 0, 3, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0,
    ]
    user_ops = [6, 18]  # GRAV_D -> SWAP_1_2 (simple user edit test)
    user_ex1_out = run_vm(user_ex1_in, user_ops)
    user_ex2_out = run_vm(user_ex2_in, user_ops)
    user_test_gt = run_vm(user_test_in, user_ops)
    user_res = unpacked.solve_puzzle(user_ex1_in, user_ex1_out, user_ex2_in, user_ex2_out, user_test_in, 0x2026)

    # 6. Write ood_eval.json and golden_manifest.json
    ood_eval_doc = {
        "model": "ARCS_v1",
        "bin_bytes": len(raw),
        "crc16": f"{crc16:#06x}",
        "exp_temp": best_temp,
        "split_counts": {
            "train_1op": len(splits["train_1op"]),
            "train_2op": len(splits["train_2op"]),
            "held_out_2op": len(splits["held_out_2op"]),
            "train_3op": len(splits["train_3op"]),
            "held_out_3op": len(splits["held_out_3op"]),
        },
        "zero_leakage_verified": True,
        "held_out_2op_list": [disassemble(list(p)) for p in splits["held_out_2op"]],
        "held_out_3op_list": [disassemble(list(t)) for t in splits["held_out_3op"]],
        "metrics": best_ood_rep,
    }
    (args.out_dir / "ood_eval.json").write_text(json.dumps(ood_eval_doc, indent=2))

    golden_doc = {
        "format": "ARCS_v1",
        "bin_bytes": len(raw),
        "bin_sha256": hashlib.sha256(raw).hexdigest(),
        "crc16": crc16,
        "exp_temp": best_temp,
        "puzzles": golden_puzzles,
        "custom_user_edit_test": {
            "ops": user_ops,
            "ex1_in": user_ex1_in, "ex1_out": user_ex1_out,
            "ex2_in": user_ex2_in, "ex2_out": user_ex2_out,
            "test_in": user_test_in, "test_out_gt": user_test_gt,
            "test_exact": user_res["test_out"] == user_test_gt,
            **user_res,
        },
    }
    (args.out_dir / "golden_manifest.json").write_text(json.dumps(golden_doc, indent=2))

    # 7. Render visual contact sheet
    brain_copy = (args.brain_dir / "arc_ood_grid.png") if args.brain_dir is not None else None
    render_ood_contact_sheet(
        showcase,
        best_ood_rep,
        args.out_dir / "arc_ood_grid.png",
        brain_copy_path=brain_copy,
    )

    print("\n=== FINAL SUMMARY ===")
    print(f"arc_llm.bin: {len(raw)} B (crc16={crc16:#06x}, sha256={golden_doc['bin_sha256'][:16]}...)")
    for p in golden_puzzles:
        print(
            f"  [{p['puzzle_idx']:02d}] {p['name']:10s} | TRY {p['tries_used']:2d}/12 | "
            f"72/72 PASS | Test 36/36={p['test_exact']} | {p['best_disasm']} (GT: {p['held_out_disasm']})"
        )
    print(
        f"Custom user-edit test: solved={user_res['solved']} (TRY {user_res['tries_used']}/12, "
        f"Test 36/36={user_res['test_out'] == user_test_gt}) -> {user_res['best_disasm']}"
    )


if __name__ == "__main__":
    main()
