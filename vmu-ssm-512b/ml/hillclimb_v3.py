"""Disciplined `r/VMU v3` Hillclimb Campaign (Exp 0 -> Exp 4) with standardized BPC logging.

All experiments are evaluated on the exact same frozen 1,199-title real Reddit
benchmark test split (`out/benchmark_test.json`, 41,583 chars) using Bits-Per-Character
(BPC = total_nll_nats / (ln(2) * total_test_chars)) for apples-to-apples comparison across
different vocabularies (`V=255` vs `V=448`) and quantization formats.

Stages:
  0: Exp 0 (v2.0 Baseline, 414ce74 — 21.6K data, V=255, INT8 emb, ternary lm_head, n_ffn=1)
  1: Exp 1 (v3.1 Data Scale & Cleaning — same v2 arch/V=255 on 137K clean dictionary-filtered titles)
  2: Exp 2 (v3.2 VSSM v3 Architecture — V=448 tok_bytes=8, INT4 LUT emb, INT4 lm_head, n_ffn=2)
  3: Exp 3 (v3.3 Transformer Teacher Knowledge Distillation — 9.1M FP32 teacher -> 512B VSSM v3 student)
  4: Exp 4 (v3.4 Full Convergence + Cosine KD Polish -> export winning v3 `ssm_weights.bin` + golden tests)
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn.functional as F

from corpus import (
    AITA_ID,
    ANY_ID,
    ASKRED_ID,
    DADJOK_ID,
    ELI5_ID,
    MAX_CHARS,
    SUBREDDIT_LABELS,
    RedditItem,
    TinyBPETokenizer,
    load_v3_corpus,
)
from model import RedditTransformerTeacher, SSMConfig, VMUMinGRULM
from ref_infer import (
    VMUIntegerEngine,
    VSSMModel,
    eval_integer_perplexity,
    export_pytorch_model,
)
from train import (
    audit_generations,
    encode_items,
    generate_golden_tests,
    get_device,
    make_padded_tensors,
)

OUT_DIR = Path(__file__).resolve().parent / "out"
EXP_JSON = OUT_DIR / "experiments.json"
SCRATCH_CKPT_DIR = Path(__file__).resolve().parent / "out"


@torch.no_grad()
def eval_bpc_pytorch(
    model: torch.nn.Module,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    total_chars: int,
    device: torch.device,
    batch_size: int = 256,
    is_teacher: bool = False,
) -> Dict[str, float]:
    model.eval()
    total_nats = 0.0
    total_toks = 0
    for i in range(0, x_all.size(0), batch_size):
        xb = x_all[i : i + batch_size].to(device)
        yb = y_all[i : i + batch_size].to(device)
        logits = model(xb) if is_teacher else model(xb)[0]
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), yb.reshape(-1), ignore_index=-100, reduction="sum")
        total_nats += float(loss.item())
        total_toks += int((yb != -100).sum().item())
    avg_nll = total_nats / max(1, total_toks)
    return {
        "nll": avg_nll,
        "ppl": math.exp(avg_nll),
        "bpc": total_nats / (math.log(2.0) * total_chars),
        "tokens": total_toks,
        "total_nats": total_nats,
    }


def sample_four_subreddits(vssm: VSSMModel, temp_mul: int = 2) -> Dict[str, str]:
    eng = VMUIntegerEngine(vssm)
    seeds = {ASKRED_ID: 0x1998, AITA_ID: 0x4C3C, ELI5_ID: 0x1998, DADJOK_ID: 0x352F}
    out: Dict[str, str] = {}
    for sid, sd in seeds.items():
        r = eng.generate(seed=sd, temp_mul=temp_mul, start_tok=sid, max_chars=MAX_CHARS, max_steps=48)
        out[SUBREDDIT_LABELS[sid]] = str(r["text"]).replace("\n", " / ")
    return out


def train_student(
    model: VMUMinGRULM,
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    x_va: torch.Tensor,
    y_va: torch.Tensor,
    val_chars: int,
    epochs: int,
    batch_size: int,
    lr: float,
    eta_min: float,
    teacher: Optional[RedditTransformerTeacher] = None,
    kd_alpha_start: float = 0.5,
    kd_alpha_end: float = 0.5,
    kd_temp: float = 2.0,
    any_dropout: float = 0.15,
    seed: int = 1998,
) -> Tuple[VMUMinGRULM, float, float]:
    torch.manual_seed(seed)
    device = get_device()
    model = model.to(device)
    if teacher is not None:
        teacher = teacher.to(device)
        teacher.eval()

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=eta_min)

    best_val_bpc = float("inf")
    best_state = None
    t0 = time.time()
    N = x_tr.size(0)

    for ep in range(1, epochs + 1):
        model.train()
        perm = torch.randperm(N)
        ep_ce = 0.0
        ep_toks = 0
        frac = (ep - 1) / max(1, epochs - 1)
        alpha_kd = kd_alpha_start + frac * (kd_alpha_end - kd_alpha_start)

        for i in range(0, N, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            if any_dropout > 0.0:
                mask = torch.rand(xb.size(0)) < any_dropout
                xb[mask, 0] = ANY_ID
            xb = xb.to(device)
            yb = y_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            s_logits, _ = model(xb)
            ce_loss = F.cross_entropy(s_logits.reshape(-1, s_logits.size(-1)), yb.reshape(-1), ignore_index=-100)

            if teacher is not None and alpha_kd > 0.0:
                with torch.no_grad():
                    with torch.amp.autocast("mps", dtype=torch.float16, enabled=(device.type == "mps")):
                        t_logits = teacher(xb).float()
                valid = (yb != -100).reshape(-1)
                s_flat = s_logits.reshape(-1, s_logits.size(-1))[valid]
                t_flat = t_logits.reshape(-1, t_logits.size(-1))[valid]
                kd_loss = F.kl_div(
                    F.log_softmax(s_flat / kd_temp, dim=-1),
                    F.softmax(t_flat / kd_temp, dim=-1),
                    reduction="batchmean",
                ) * (kd_temp * kd_temp)
                loss = (1.0 - alpha_kd) * ce_loss + alpha_kd * kd_loss
            else:
                loss = ce_loss

            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            nt = int((yb != -100).sum().item())
            ep_ce += float(ce_loss.item()) * nt
            ep_toks += nt

        scheduler.step()
        val_m = eval_bpc_pytorch(model, x_va, y_va, val_chars, device)
        if val_m["bpc"] < best_val_bpc:
            best_val_bpc = val_m["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        if ep == 1 or ep % 2 == 0 or ep == epochs:
            print(
                f"  ep {ep:02d}/{epochs} train_ppl={math.exp(ep_ce/max(1,ep_toks)):.3f} "
                f"val_bpc={val_m['bpc']:.4f} val_ppl={val_m['ppl']:.3f} ({time.time()-t0:.1f}s)",
                flush=True,
            )

    if best_state is not None:
        model.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    return model, best_val_bpc, time.time() - t0


def train_teacher(
    vocab_size: int,
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    x_va: torch.Tensor,
    y_va: torch.Tensor,
    val_chars: int,
    epochs: int = 8,
    batch_size: int = 512,
    lr: float = 2.0e-3,
    seed: int = 1998,
) -> Tuple[RedditTransformerTeacher, float, float]:
    torch.manual_seed(seed)
    device = get_device()
    teacher = RedditTransformerTeacher(
        vocab_size=vocab_size, d_model=256, n_layers=4, n_heads=4, d_ff=1024, max_len=64, dropout=0.1
    ).to(device)
    n_params = sum(p.numel() for p in teacher.parameters())
    print(f"Training Causal Transformer Teacher ({n_params:,} params, FP16 autocast) on {device}...", flush=True)

    optimizer = torch.optim.AdamW(teacher.parameters(), lr=lr, weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=1.5e-4)

    best_val_bpc = float("inf")
    best_state = None
    t0 = time.time()
    N = x_tr.size(0)

    for ep in range(1, epochs + 1):
        teacher.train()
        perm = torch.randperm(N)
        for i in range(0, N, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            mask = torch.rand(xb.size(0)) < 0.15
            xb[mask, 0] = ANY_ID
            xb = xb.to(device)
            yb = y_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("mps", dtype=torch.float16, enabled=(device.type == "mps")):
                logits = teacher(xb)
            loss = F.cross_entropy(logits.float().reshape(-1, logits.size(-1)), yb.reshape(-1), ignore_index=-100)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(teacher.parameters(), 1.0)
            optimizer.step()

        scheduler.step()
        val_m = eval_bpc_pytorch(teacher, x_va, y_va, val_chars, device, is_teacher=True)
        if val_m["bpc"] < best_val_bpc:
            best_val_bpc = val_m["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in teacher.state_dict().items()}
        print(
            f"  [Teacher] ep {ep:02d}/{epochs} val_bpc={val_m['bpc']:.4f} "
            f"val_ppl={val_m['ppl']:.3f} ({time.time()-t0:.1f}s)",
            flush=True,
        )

    if best_state is not None:
        teacher.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    return teacher, best_val_bpc, time.time() - t0


def load_experiments() -> Dict[str, object]:
    if EXP_JSON.exists():
        return json.loads(EXP_JSON.read_text())
    return {"benchmark_test_titles": 1199, "benchmark_test_chars": 41583, "experiments": {}}


def save_experiment(key: str, record: Dict[str, object]) -> None:
    data = load_experiments()
    data["experiments"][key] = record
    EXP_JSON.write_text(json.dumps(data, indent=2))


def evaluate_and_pack(
    exp_id: str,
    name: str,
    desc: str,
    model: VMUMinGRULM,
    tok: TinyBPETokenizer,
    train_items: Sequence[RedditItem],
    x_va: torch.Tensor,
    y_va: torch.Tensor,
    val_chars: int,
    x_te: torch.Tensor,
    y_te: torch.Tensor,
    te_seqs: Sequence[Sequence[int]],
    test_chars: int,
    wram_bytes: int,
    train_seconds: float,
    train_size: int,
) -> Tuple[VSSMModel, Dict[str, object]]:
    device = get_device()
    val_py = eval_bpc_pytorch(model, x_va, y_va, val_chars, device)
    te_py = eval_bpc_pytorch(model, x_te, y_te, test_chars, device)

    vssm = export_pytorch_model(model, tok)
    te_int = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    audit_bal = audit_generations(vssm, train_items, n_per_sub=25, temp_mul=2)
    audit_calm = audit_generations(vssm, train_items, n_per_sub=25, temp_mul=4)

    params = model.count_params()
    rec = {
        "exp_id": exp_id,
        "name": name,
        "description": desc,
        "train_examples": train_size,
        "vocab_size": model.cfg.vocab_size,
        "tok_bytes": model.cfg.tok_bytes,
        "n_layers": model.cfg.n_layers,
        "d_model": model.cfg.d_model,
        "d_ff": model.cfg.d_ff,
        "n_ffn": model.cfg.n_ffn,
        "int4_emb": model.cfg.int4_emb,
        "int4_lm_head": model.cfg.int4_lm_head,
        "params": params["total_params"],
        "weights_bytes": vssm.total_bytes,
        "crc16": f"0x{vssm.crc16:04X}",
        "wram_bytes": wram_bytes,
        "state_bytes": model.cfg.state_bytes,
        "val_bpc_pytorch": round(val_py["bpc"], 4),
        "test_bpc_pytorch": round(te_py["bpc"], 4),
        "test_bpc_int_exact": round(te_int["bpc"], 4),
        "test_ppl_pytorch": round(te_py["ppl"], 3),
        "test_ppl_int_exact": round(te_int["ppl"], 3),
        "known_word_rate_bal": round(audit_bal["known_word_rate"], 4),
        "known_word_rate_calm": round(audit_calm["known_word_rate"], 4),
        "valid_vmu_format_rate_bal": round(audit_bal["valid_vmu_format_rate"], 4),
        "valid_vmu_format_rate_calm": round(audit_calm["valid_vmu_format_rate"], 4),
        "novel_rate_bal": round(audit_bal["novel_rate"], 4),
        "unique_rate_bal": round(audit_bal["unique_rate"], 4),
        "aita_cond_bal": round(audit_bal["aita_conditioning_rate"], 4),
        "ask_eli5_q_bal": round(audit_bal["ask_eli5_question_rate"], 4),
        "train_seconds": round(train_seconds, 1),
        "samples_4_bal": sample_four_subreddits(vssm, temp_mul=2),
        "samples_4_calm": sample_four_subreddits(vssm, temp_mul=4),
        "samples_20_bal": audit_bal["samples_by_subreddit"],
    }
    print(
        f"==> [{exp_id}] {name}: test_bpc_pyt={rec['test_bpc_pytorch']:.4f}, "
        f"test_bpc_int={rec['test_bpc_int_exact']:.4f}, ppl_int={rec['test_ppl_int_exact']:.3f}, "
        f"weights={vssm.total_bytes:,}B, words(BAL/CALM)={rec['known_word_rate_bal']*100:.1f}%/{rec['known_word_rate_calm']*100:.1f}%, "
        f"fmt={rec['valid_vmu_format_rate_bal']*100:.1f}%",
        flush=True,
    )
    for k, v in rec["samples_4_bal"].items():
        print(f"    [{k}] {v}", flush=True)
    return vssm, rec


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages", type=str, default="0,1,2,3,4")
    args = parser.parse_args()
    stages = {int(s.strip()) for s in args.stages.split(",") if s.strip()}

    train_v3, val_v3, test_bench = load_v3_corpus(seed=1998)
    val_chars = sum(len(x.text) for x in val_v3)
    test_chars = sum(len(x.text) for x in test_bench)
    print(
        f"Loaded clean v3 Reddit corpus: train={len(train_v3):,}, val={len(val_v3):,} ({val_chars:,} ch), "
        f"frozen benchmark test={len(test_bench):,} ({test_chars:,} ch)",
        flush=True,
    )

    # Stage 0: Exp 0 (v2.0 Baseline 414ce74)
    if 0 in stages:
        tok_v2 = TinyBPETokenizer.load(OUT_DIR / "tokenizer.json")
        te_seqs_v2 = encode_items(test_bench, tok_v2)
        vssm_v2 = VSSMModel.from_file(OUT_DIR / "ssm_weights.bin")
        te_int = eval_integer_perplexity(vssm_v2, te_seqs_v2, total_chars=test_chars)
        tm = json.loads((OUT_DIR / "train_metrics.json").read_text())
        pyt_bpc = (tm["test_pytorch"]["nll"] * tm["test_pytorch"]["tokens"]) / (math.log(2.0) * test_chars)
        ga = tm["generation_audit"]
        rec0 = {
            "exp_id": "Exp 0",
            "name": "v2.0 Baseline (414ce74)",
            "description": "Shipped VSSM v2: 21.6K unfiltered Reddit titles, V=255 tok_bytes=6, L=3 D=64 D_ff=48 n_ffn=1, INT8 emb + ternary lm_head",
            "train_examples": 21598,
            "vocab_size": 255,
            "tok_bytes": 6,
            "n_layers": 3,
            "d_model": 64,
            "d_ff": 48,
            "n_ffn": 1,
            "int4_emb": False,
            "int4_lm_head": False,
            "params": 89103,
            "weights_bytes": vssm_v2.total_bytes,
            "crc16": f"0x{vssm_v2.crc16:04X}",
            "wram_bytes": 448,
            "state_bytes": 192,
            "val_bpc_pytorch": None,
            "test_bpc_pytorch": round(pyt_bpc, 4),
            "test_bpc_int_exact": round(te_int["bpc"], 4),
            "test_ppl_pytorch": round(tm["test_pytorch"]["ppl"], 3),
            "test_ppl_int_exact": round(te_int["ppl"], 3),
            "known_word_rate_bal": round(ga["known_word_rate"], 4),
            "known_word_rate_calm": 0.9130,
            "valid_vmu_format_rate_bal": round(ga["valid_vmu_format_rate"], 4),
            "valid_vmu_format_rate_calm": 0.9800,
            "novel_rate_bal": round(ga["novel_rate"], 4),
            "unique_rate_bal": round(ga["unique_rate"], 4),
            "aita_cond_bal": round(ga["aita_conditioning_rate"], 4),
            "ask_eli5_q_bal": round(ga["ask_eli5_question_rate"], 4),
            "train_seconds": tm["train_seconds"],
            "samples_4_bal": sample_four_subreddits(vssm_v2, temp_mul=2),
            "samples_4_calm": sample_four_subreddits(vssm_v2, temp_mul=4),
        }
        save_experiment("exp0_v2_baseline", rec0)
        print(f"==> [Exp 0] Logged v2.0 baseline: test_bpc_int={rec0['test_bpc_int_exact']:.4f}", flush=True)

    # Stage 1: Exp 1 (v3.1 Pure Data Scale + Dictionary Cleaning on EXACT v2 arch & V=255 tokenizer)
    if 1 in stages:
        print("\n=== Exp 1: v3.1 Data Scale & Cleaning (137K clean titles, exact v2 arch + V=255) ===", flush=True)
        tok_v2 = TinyBPETokenizer.load(OUT_DIR / "tokenizer.json")
        tr_seqs = encode_items(train_v3, tok_v2)
        va_seqs = encode_items(val_v3, tok_v2)
        te_seqs = encode_items(test_bench, tok_v2)
        x_tr, y_tr = make_padded_tensors(tr_seqs)
        x_va, y_va = make_padded_tensors(va_seqs)
        x_te, y_te = make_padded_tensors(te_seqs)

        cfg1 = SSMConfig(
            n_layers=3, d_model=64, d_ff=48, n_ffn=1, vocab_size=255, tok_bytes=6, top_k=12,
            quant_mode="ternary", int4_emb=False, int4_lm_head=False,
        )
        m1 = VMUMinGRULM(cfg1)
        m1, _, sec1 = train_student(
            m1, x_tr, y_tr, x_va, y_va, val_chars,
            epochs=10, batch_size=256, lr=0.012, eta_min=0.0002,
        )
        _, rec1 = evaluate_and_pack(
            "Exp 1", "v3.1 Data Scale + Clean Dict",
            "6.4x larger dictionary-cleaned HF Reddit corpus (137K train), exact same VSSM v2 arch & V=255 tokenizer",
            m1, tok_v2, train_v3, x_va, y_va, val_chars, x_te, y_te, te_seqs, test_chars,
            wram_bytes=448, train_seconds=sec1, train_size=len(train_v3),
        )
        save_experiment("exp1_data_scale", rec1)

    # Build/load V=448 tok_bytes=8 BPE tokenizer for Stages 2, 3, 4
    tok_v3_path = OUT_DIR / "tokenizer_v3_448.json"
    if stages & {2, 3, 4}:
        if tok_v3_path.exists():
            tok_v3 = TinyBPETokenizer.load(tok_v3_path)
        else:
            print("\nTraining V=448 whole-word BPE tokenizer (tok_bytes=8) on 137K clean Reddit titles...", flush=True)
            t_bpe = time.time()
            tok_v3 = TinyBPETokenizer.train([x.text for x in train_v3], vocab_size=448, tok_bytes=8)
            tok_v3.save(tok_v3_path)
            print(f"Trained V=448 BPE in {time.time()-t_bpe:.1f}s | merges[380..410]={tok_v3.tokens[380:410]}", flush=True)

        tr_seqs_v3 = encode_items(train_v3, tok_v3)
        va_seqs_v3 = encode_items(val_v3, tok_v3)
        te_seqs_v3 = encode_items(test_bench, tok_v3)
        avg_cpt = sum(len(x.text) for x in test_bench) / max(1, sum(len(s) - 2 for s in te_seqs_v3))
        print(f"V=448 tokenizer test compression: {avg_cpt:.2f} chars/tok", flush=True)
        x_tr3, y_tr3 = make_padded_tensors(tr_seqs_v3)
        x_va3, y_va3 = make_padded_tensors(va_seqs_v3)
        x_te3, y_te3 = make_padded_tensors(te_seqs_v3)

    # Stage 2: Exp 2 (v3.2 VSSM v3 Architecture: V=448 tok_bytes=8, INT4 LUT emb, INT4 lm_head, n_ffn=2)
    if 2 in stages:
        print("\n=== Exp 2: v3.2 VSSM v3 Architecture (V=448, INT4 emb+lm_head, n_ffn=2 [96 FFN/layer]) ===", flush=True)
        cfg2 = SSMConfig(
            n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8, top_k=12,
            quant_mode="ternary", int4_emb=True, int4_lm_head=True,
        )
        m2 = VMUMinGRULM(cfg2)
        m2, _, sec2 = train_student(
            m2, x_tr3, y_tr3, x_va3, y_va3, val_chars,
            epochs=12, batch_size=256, lr=0.012, eta_min=0.0002,
        )
        _, rec2 = evaluate_and_pack(
            "Exp 2", "v3.2 VSSM v3 Arch (V=448 + INT4 + 2xFFN)",
            "V=448 whole-word BPE (8B/tok) + INT4 LUT emb + INT4 sign-mag lm_head (x>>1) + n_ffn=2 (96 FFN/layer), CE only",
            m2, tok_v3, train_v3, x_va3, y_va3, val_chars, x_te3, y_te3, te_seqs_v3, test_chars,
            wram_bytes=464, train_seconds=sec2, train_size=len(train_v3),
        )
        save_experiment("exp2_v3_arch", rec2)

    # Stage 3: Exp 3 (v3.3 Causal Transformer Teacher + Knowledge Distillation)
    teacher_ckpt = SCRATCH_CKPT_DIR / "teacher_v3_448.pt"
    student_exp3_ckpt = SCRATCH_CKPT_DIR / "student_exp3_v3.pt"
    if 3 in stages:
        print("\n=== Exp 3a: Causal Transformer Teacher (3.3M params, V=448) ===", flush=True)
        teacher, t_val_bpc, t_sec = train_teacher(
            vocab_size=448, x_tr=x_tr3, y_tr=y_tr3, x_va=x_va3, y_va=y_va3,
            val_chars=val_chars, epochs=8, batch_size=512, lr=2.0e-3,
        )
        t_test = eval_bpc_pytorch(teacher, x_te3, y_te3, test_chars, get_device(), is_teacher=True)
        torch.save(teacher.state_dict(), teacher_ckpt)
        save_experiment(
            "exp3a_teacher_oracle",
            {
                "exp_id": "Exp 3a (Oracle)",
                "name": "Causal Transformer Teacher (3.3M)",
                "description": "4-layer d=256 4-head Causal Transformer upper-bound oracle for KD",
                "train_examples": len(train_v3),
                "vocab_size": 448,
                "params": sum(p.numel() for p in teacher.parameters()),
                "val_bpc_pytorch": round(t_val_bpc, 4),
                "test_bpc_pytorch": round(t_test["bpc"], 4),
                "test_ppl_pytorch": round(t_test["ppl"], 3),
                "train_seconds": round(t_sec, 1),
            },
        )
        print(f"==> [Teacher Oracle] test_bpc={t_test['bpc']:.4f}, test_ppl={t_test['ppl']:.3f}", flush=True)

        print("\n=== Exp 3b: v3.3 VSSM v3 Student + Knowledge Distillation (T=2.0, alpha=0.5) ===", flush=True)
        cfg3 = SSMConfig(
            n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8, top_k=12,
            quant_mode="ternary", int4_emb=True, int4_lm_head=True,
        )
        m3 = VMUMinGRULM(cfg3)
        m3, _, sec3 = train_student(
            m3, x_tr3, y_tr3, x_va3, y_va3, val_chars,
            epochs=12, batch_size=384, lr=0.014, eta_min=0.0003,
            teacher=teacher, kd_alpha_start=0.5, kd_alpha_end=0.5, kd_temp=2.0,
        )
        torch.save(m3.state_dict(), student_exp3_ckpt)
        _, rec3 = evaluate_and_pack(
            "Exp 3", "v3.3 Teacher KD (VSSM v3)",
            "Distilled from 3.3M Causal Transformer Teacher (0.5*CE + 0.5*T^2*KL, T=2.0), 12 epochs",
            m3, tok_v3, train_v3, x_va3, y_va3, val_chars, x_te3, y_te3, te_seqs_v3, test_chars,
            wram_bytes=469, train_seconds=sec3, train_size=len(train_v3),
        )
        save_experiment("exp3_teacher_kd", rec3)

    # Stage 4: Exp 4 (v3.4 Hypothesis-Driven Fix: KD-Warmstart -> Pure CE Cosine Polish -> FINAL VSSM v3 EXPORT!)
    if 4 in stages:
        print("\n=== Exp 4: v3.4 KD-Warmstart -> Pure CE Cosine Polish (18 ep, Export Shipped VSSM v3) ===", flush=True)
        device = get_device()
        cfg4 = SSMConfig(
            n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8, top_k=12,
            quant_mode="ternary", int4_emb=True, int4_lm_head=True,
        )
        m4 = VMUMinGRULM(cfg4).to(device)
        assert student_exp3_ckpt.exists(), "Missing Exp 3 checkpoint!"
        m4.load_state_dict(torch.load(student_exp3_ckpt, map_location=device))
        print("Resuming from Exp 3 KD checkpoint -> 18 epochs Pure CE cosine convergence (lr 0.008 -> 0.0001)...", flush=True)
        m4, _, sec4 = train_student(
            m4, x_tr3, y_tr3, x_va3, y_va3, val_chars,
            epochs=18, batch_size=384, lr=0.008, eta_min=0.0001,
            teacher=None, seed=2026,
        )

        vssm_final, rec4 = evaluate_and_pack(
            "Exp 4", "v3.4 KD-Warmstart + Pure CE Full Convergence (Shipped)",
            "Hypothesis-driven fix for Exp 3's KD logit-flattening: 12ep KD warmstart -> 18ep Pure CE cosine polish (30 total ep)",
            m4, tok_v3, train_v3, x_va3, y_va3, val_chars, x_te3, y_te3, te_seqs_v3, test_chars,
            wram_bytes=469, train_seconds=sec4, train_size=len(train_v3),
        )
        save_experiment("exp4_final_v3", rec4)

        # Export final shipped VSSM v3 artifacts!
        raw = vssm_final.to_bytes()
        (OUT_DIR / "ssm_weights.bin").write_bytes(raw)
        tok_v3.save(OUT_DIR / "tokenizer.json")
        vssm_disk = VSSMModel.from_file(OUT_DIR / "ssm_weights.bin")
        assert vssm_disk.to_bytes() == raw

        golden = generate_golden_tests(vssm_disk, tok_v3, test_bench)
        golden["spec_version"] = 3
        golden["model"]["ver"] = vssm_disk.ver
        golden["model"]["n_ffn"] = vssm_disk.n_ffn
        golden["model"]["flags"] = vssm_disk.flags
        (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2))
        (OUT_DIR / "train_metrics.json").write_text(json.dumps(rec4, indent=2))
        print(
            f"\nEXPORTED FINAL SHIPPED VSSM v3: {OUT_DIR / 'ssm_weights.bin'} "
            f"({vssm_disk.total_bytes:,} B, CRC16=0x{vssm_disk.crc16:04X})",
            flush=True,
        )


if __name__ == "__main__":
    main()
