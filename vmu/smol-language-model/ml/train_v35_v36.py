"""Phase 1 (v3.5 & v3.6) Zero-ASM Hillclimb + Stronger 9.1M Transformer Teacher Ensemble.

Strictly leak-free:
  - Frozen benchmark_test.json (1,199 titles, 41,583 chars) is NEVER used for
    training, tokenizer fitting, KD caching, hyperparameter selection, or early stopping.
  - Early stopping & model selection use disjoint val_v2 (1,199 unfiltered) + val_v3 (2,000 clean).
  - known_word_rate is always audited against the canonical v3 clean dictionary (23,915 words)
    for strict apples-to-apples comparison with Exp 0..Exp 4.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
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
    load_v4_corpus,
)
from hillclimb_v3 import (
    OUT_DIR,
    eval_bpc_pytorch,
    load_experiments,
    sample_four_subreddits,
    save_experiment,
)
from model import ACT_SCALE, LOGIT_SCALE, RedditTransformerTeacher, SSMConfig, VMUMinGRULM
from ref_infer import (
    FLAG_INT4_EMB,
    FLAG_INT4_LM_HEAD,
    VMUIntegerEngine,
    VSSMModel,
    eval_integer_perplexity,
    export_pytorch_model,
)
from train import audit_generations, encode_items, get_device, make_padded_tensors

KD_TOPK = 24


def build_balanced_epoch_indices(items: Sequence[RedditItem], per_sub: int, rng: np.random.Generator) -> torch.Tensor:
    """Sample exact 25% per subreddit (with wraparound for smaller subs) each epoch."""
    by_sub: Dict[int, List[int]] = {}
    for i, it in enumerate(items):
        by_sub.setdefault(it.sub_id, []).append(i)
    chosen: List[int] = []
    for sid in sorted(by_sub.keys()):
        pool = np.array(by_sub[sid], dtype=np.int64)
        if len(pool) >= per_sub:
            sel = rng.choice(pool, size=per_sub, replace=False)
        else:
            reps = per_sub // len(pool)
            rem = per_sub % len(pool)
            parts = [rng.permutation(pool) for _ in range(reps)]
            if rem > 0:
                parts.append(rng.choice(pool, size=rem, replace=False))
            sel = np.concatenate(parts)
        chosen.append(sel)
    all_idx = np.concatenate(chosen)
    rng.shuffle(all_idx)
    return torch.from_numpy(all_idx)


def train_or_load_tokenizers(train_v4: Sequence[RedditItem]) -> Tuple[TinyBPETokenizer, TinyBPETokenizer]:
    """Train/load pruned-BPE Viterbi tokenizers (V=448 and V=512, tok_bytes=8) on balanced train_v4."""
    by_sub: Dict[str, List[str]] = {}
    for x in train_v4:
        by_sub.setdefault(x.subreddit, []).append(x.text)
    # Equal balance per subreddit (37,500 each = 150K titles) for unbiased BPE counts
    bal_texts: List[str] = []
    for k in sorted(by_sub.keys()):
        bal_texts.extend(by_sub[k][:37500])

    tok448_path = OUT_DIR / "tokenizer_v4_448.json"
    tok512_path = OUT_DIR / "tokenizer_v4_512.json"

    if tok448_path.exists():
        tok448 = TinyBPETokenizer.load(tok448_path)
    else:
        print("Training Pruned-BPE-Viterbi V=448 tokenizer on balanced train_v4...", flush=True)
        t0 = time.time()
        tok448 = TinyBPETokenizer.train_pruned_bpe(bal_texts, vocab_size=448, tok_bytes=8, oversample=48)
        tok448.save(tok448_path)
        print(f"  Saved {tok448_path} in {time.time()-t0:.1f}s", flush=True)

    if tok512_path.exists():
        tok512 = TinyBPETokenizer.load(tok512_path)
    else:
        print("Training Pruned-BPE-Viterbi V=512 tokenizer on balanced train_v4...", flush=True)
        t0 = time.time()
        tok512 = TinyBPETokenizer.train_pruned_bpe(bal_texts, vocab_size=512, tok_bytes=8, oversample=56)
        tok512.save(tok512_path)
        print(f"  Saved {tok512_path} in {time.time()-t0:.1f}s", flush=True)

    return tok448, tok512


def init_teacher_weights(model: RedditTransformerTeacher) -> None:
    for name, p in model.named_parameters():
        if p.dim() >= 2:
            if "out_proj" in name or "linear2" in name:
                torch.nn.init.normal_(p, mean=0.0, std=0.02 / math.sqrt(2 * len(model.blocks.layers)))
            else:
                torch.nn.init.normal_(p, mean=0.0, std=0.02)
        elif "bias" in name:
            torch.nn.init.zeros_(p)


def train_one_teacher(
    vocab_size: int,
    train_items: Sequence[RedditItem],
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    x_va3: torch.Tensor,
    y_va3: torch.Tensor,
    val3_chars: int,
    x_va2: torch.Tensor,
    y_va2: torch.Tensor,
    val2_chars: int,
    epochs: int = 12,
    batch_size: int = 512,
    lr: float = 1.5e-3,
    seed: int = 1998,
) -> Tuple[RedditTransformerTeacher, Dict[str, float], float]:
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)
    device = get_device()

    teacher = RedditTransformerTeacher(
        vocab_size=vocab_size, d_model=384, n_layers=5, n_heads=6, d_ff=1536, max_len=64, dropout=0.12
    ).to(device)
    init_teacher_weights(teacher)
    n_params = sum(p.numel() for p in teacher.parameters())
    print(f"Training 9.1M Teacher (V={vocab_size}, seed={seed}, params={n_params:,}) on {device}...", flush=True)

    decay_p = [p for n, p in teacher.named_parameters() if p.dim() >= 2]
    nodecay_p = [p for n, p in teacher.named_parameters() if p.dim() < 2]
    optimizer = torch.optim.AdamW(
        [{"params": decay_p, "weight_decay": 0.05}, {"params": nodecay_p, "weight_decay": 0.0}],
        lr=lr,
        betas=(0.9, 0.95),
    )

    per_sub = 56000
    steps_per_ep = math.ceil((per_sub * 4) / batch_size)
    total_steps = epochs * steps_per_ep
    warmup_steps = max(1, steps_per_ep)

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)

    best_val2_bpc = float("inf")
    best_state = None
    best_metrics: Dict[str, float] = {}
    t0 = time.time()

    for ep in range(1, epochs + 1):
        teacher.train()
        perm = build_balanced_epoch_indices(train_items, per_sub=per_sub, rng=np_rng)
        for i in range(0, len(perm), batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            mask = torch.rand(xb.size(0)) < 0.05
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

        m_va3 = eval_bpc_pytorch(teacher, x_va3, y_va3, val3_chars, device, is_teacher=True)
        m_va2 = eval_bpc_pytorch(teacher, x_va2, y_va2, val2_chars, device, is_teacher=True)
        if m_va2["bpc"] < best_val2_bpc:
            best_val2_bpc = m_va2["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in teacher.state_dict().items()}
            best_metrics = {"val_v3_bpc": m_va3["bpc"], "val_v2_bpc": m_va2["bpc"], "val_v2_ppl": m_va2["ppl"]}
        print(
            f"  [Teacher V={vocab_size} s={seed}] ep {ep:02d}/{epochs} "
            f"val_v3={m_va3['bpc']:.4f} val_v2={m_va2['bpc']:.4f} ({time.time()-t0:.1f}s)",
            flush=True,
        )

    assert best_state is not None
    teacher.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    return teacher, best_metrics, time.time() - t0


@torch.no_grad()
def eval_ensemble_bpc(
    teachers: Sequence[RedditTransformerTeacher],
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    total_chars: int,
    device: torch.device,
    batch_size: int = 256,
) -> Dict[str, float]:
    for t in teachers:
        t.eval()
    total_nats = 0.0
    total_toks = 0
    for i in range(0, x_all.size(0), batch_size):
        xb = x_all[i : i + batch_size].to(device)
        yb = y_all[i : i + batch_size].to(device)
        avg_probs = None
        for t in teachers:
            with torch.amp.autocast("mps", dtype=torch.float16, enabled=(device.type == "mps")):
                lg = t(xb).float()
            p = F.softmax(lg, dim=-1)
            avg_probs = p if avg_probs is None else (avg_probs + p)
        assert avg_probs is not None
        log_p = torch.log((avg_probs / len(teachers)).clamp(min=1e-9))
        loss = F.nll_loss(log_p.reshape(-1, log_p.size(-1)), yb.reshape(-1), ignore_index=-100, reduction="sum")
        total_nats += float(loss.item())
        total_toks += int((yb != -100).sum().item())
    avg_nll = total_nats / max(1, total_toks)
    return {
        "nll": avg_nll,
        "ppl": math.exp(avg_nll),
        "bpc": total_nats / (math.log(2.0) * total_chars),
        "tokens": total_toks,
    }


@torch.no_grad()
def build_kd_cache(
    teachers: Sequence[RedditTransformerTeacher],
    x_tr: torch.Tensor,
    cache_path: Path,
    topk: int = KD_TOPK,
    batch_size: int = 512,
) -> Dict[str, torch.Tensor]:
    """Precompute ensemble Top-K log-probabilities (float16) + indices (int16) for fast student KD."""
    device = get_device()
    for t in teachers:
        t.to(device).eval()
    N, T = x_tr.shape
    top_ids = torch.empty((N, T, topk), dtype=torch.int16)
    top_logp = torch.empty((N, T, topk), dtype=torch.float16)
    t0 = time.time()
    for i in range(0, N, batch_size):
        xb = x_tr[i : i + batch_size].to(device)
        avg_p = None
        for t in teachers:
            with torch.amp.autocast("mps", dtype=torch.float16, enabled=(device.type == "mps")):
                lg = t(xb).float()
            p = F.softmax(lg, dim=-1)
            avg_p = p if avg_p is None else (avg_p + p)
        assert avg_p is not None
        log_p = torch.log((avg_p / len(teachers)).clamp(min=1e-9))
        vals, inds = torch.topk(log_p, k=topk, dim=-1)
        top_ids[i : i + batch_size] = inds.to(torch.int16).cpu()
        top_logp[i : i + batch_size] = vals.to(torch.float16).cpu()
    payload = {"top_ids": top_ids, "top_logp": top_logp, "topk": topk}
    torch.save(payload, cache_path)
    print(f"Saved KD Top-{topk} cache to {cache_path} ({cache_path.stat().st_size / 1e6:.1f} MB) in {time.time()-t0:.1f}s", flush=True)
    return payload


def run_teacher_stage(
    vocab_size: int,
    tok: TinyBPETokenizer,
    train_v4: Sequence[RedditItem],
    val_v3: Sequence[RedditItem],
    val_v2: Sequence[RedditItem],
    test_bench: Sequence[RedditItem],
    seeds: Sequence[int] = (1998, 2026),
    epochs: int = 12,
) -> Dict[str, torch.Tensor]:
    val3_chars = sum(len(x.text) for x in val_v3)
    val2_chars = sum(len(x.text) for x in val_v2)
    test_chars = sum(len(x.text) for x in test_bench)

    tr_seqs = encode_items(train_v4, tok)
    va3_seqs = encode_items(val_v3, tok)
    va2_seqs = encode_items(val_v2, tok)
    te_seqs = encode_items(test_bench, tok)
    x_tr, y_tr = make_padded_tensors(tr_seqs)
    x_va3, y_va3 = make_padded_tensors(va3_seqs)
    x_va2, y_va2 = make_padded_tensors(va2_seqs)
    x_te, y_te = make_padded_tensors(te_seqs)

    device = get_device()
    teachers: List[RedditTransformerTeacher] = []
    tot_sec = 0.0
    for s in seeds:
        ckpt = OUT_DIR / f"teacher_v4_{vocab_size}_s{s}.pt"
        if ckpt.exists():
            t = RedditTransformerTeacher(
                vocab_size=vocab_size, d_model=384, n_layers=5, n_heads=6, d_ff=1536, max_len=64, dropout=0.12
            ).to(device)
            t.load_state_dict(torch.load(ckpt, map_location=device))
            m_te = eval_bpc_pytorch(t, x_te, y_te, test_chars, device, is_teacher=True)
            print(f"Loaded existing {ckpt} | test_bpc={m_te['bpc']:.4f}", flush=True)
            teachers.append(t)
        else:
            t, _, sec = train_one_teacher(
                vocab_size, train_v4, x_tr, y_tr, x_va3, y_va3, val3_chars, x_va2, y_va2, val2_chars,
                epochs=epochs, batch_size=512, lr=1.5e-3, seed=s,
            )
            torch.save(t.state_dict(), ckpt)
            m_te = eval_bpc_pytorch(t, x_te, y_te, test_chars, device, is_teacher=True)
            print(f"  [Single Teacher V={vocab_size} s={s}] test_bpc={m_te['bpc']:.4f}, test_ppl={m_te['ppl']:.3f}", flush=True)
            teachers.append(t)
            tot_sec += sec

    ens_va3 = eval_ensemble_bpc(teachers, x_va3, y_va3, val3_chars, device)
    ens_va2 = eval_ensemble_bpc(teachers, x_va2, y_va2, val2_chars, device)
    ens_te = eval_ensemble_bpc(teachers, x_te, y_te, test_chars, device)
    print(
        f"==> [Teacher Ensemble {len(teachers)}x9.1M V={vocab_size}] "
        f"val_v3={ens_va3['bpc']:.4f}, val_v2={ens_va2['bpc']:.4f}, "
        f"test_bpc={ens_te['bpc']:.4f}, test_ppl={ens_te['ppl']:.3f}",
        flush=True,
    )
    save_experiment(
        f"teacher_v4_{vocab_size}_ens",
        {
            "exp_id": f"Oracle v4 (V={vocab_size})",
            "name": f"{len(teachers)}x 9.1M Causal Transformer Ensemble (V={vocab_size})",
            "description": f"{len(teachers)}-seed ensemble of L=5 d=384 6-head Causal Transformers on 223.7K v4 corpus + pruned-BPE Viterbi V={vocab_size}",
            "train_examples": len(train_v4),
            "vocab_size": vocab_size,
            "params": sum(p.numel() for p in teachers[0].parameters()) * len(teachers),
            "val_bpc_pytorch": round(ens_va3["bpc"], 4),
            "val_v2_bpc_pytorch": round(ens_va2["bpc"], 4),
            "test_bpc_pytorch": round(ens_te["bpc"], 4),
            "test_ppl_pytorch": round(ens_te["ppl"], 3),
            "train_seconds": round(tot_sec, 1),
        },
    )

    cache_path = OUT_DIR / f"kd_cache_v4_{vocab_size}.pt"
    if cache_path.exists():
        return torch.load(cache_path, map_location="cpu")
    return build_kd_cache(teachers, x_tr, cache_path, topk=KD_TOPK)


def train_student_v35(
    model: VMUMinGRULM,
    train_items: Sequence[RedditItem],
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    kd_cache: Dict[str, torch.Tensor],
    x_va3: torch.Tensor,
    y_va3: torch.Tensor,
    val3_chars: int,
    x_va2: torch.Tensor,
    y_va2: torch.Tensor,
    val2_chars: int,
    epochs: int = 40,
    fp32_warmup_ep: int = 4,
    soft_ramp_ep: int = 6,
    batch_size: int = 512,
    lr: float = 0.014,
    eta_min: float = 1.5e-4,
    kd_alpha_start: float = 0.65,
    kd_alpha_end: float = 0.0,
    kd_temp_start: float = 1.4,
    kd_temp_end: float = 1.0,
    z_loss_weight: float = 5e-4,
    any_dropout: float = 0.05,
    seed: int = 1998,
) -> Tuple[VMUMinGRULM, float, float, float]:
    """Upgraded QAT training recipe: FP32 warmup -> Lloyd-Max/LSQ init -> soft->hard STE + Top-K annealed KD + Z-loss + 2-stage WD + EMA."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)
    device = get_device()
    model = model.to(device)

    kd_ids = kd_cache["top_ids"]
    kd_logp = kd_cache["top_logp"]

    def make_optimizer(cur_lr: float, wd_val: float) -> torch.optim.AdamW:
        mat_params = []
        lut_params = []
        step_params = []
        no_decay_params = []
        for name, p in model.named_parameters():
            if not p.requires_grad:
                continue
            if "emb_lut" in name:
                lut_params.append(p)
            elif "log_alpha" in name:
                step_params.append(p)
            elif "bias" in name or p.dim() < 2:
                no_decay_params.append(p)
            else:
                mat_params.append(p)
        groups = [
            {"params": mat_params, "lr": cur_lr, "weight_decay": wd_val},
            {"params": no_decay_params, "lr": cur_lr, "weight_decay": 0.0},
            {"params": step_params, "lr": cur_lr * 0.15, "weight_decay": 0.0},
        ]
        if lut_params:
            groups.append({"params": lut_params, "lr": cur_lr * 0.2, "weight_decay": 0.0})
        return torch.optim.AdamW(groups, betas=(0.9, 0.98))

    per_sub = 56000
    steps_per_ep = math.ceil((per_sub * 4) / batch_size)
    total_steps = epochs * steps_per_ep
    warmup_steps = max(1, int(steps_per_ep * 1.5))

    optimizer = make_optimizer(lr, wd_val=0.003)

    best_val2_bpc = float("inf")
    best_val3_bpc = float("inf")
    best_state = None
    ema_state: Optional[Dict[str, torch.Tensor]] = None
    ema_decay = 0.995
    t0 = time.time()
    global_step = 0
    qat_initialized = False

    if fp32_warmup_ep > 0:
        model.set_q_blend(0.0)
    else:
        model.set_q_blend(1.0)
        qat_initialized = True

    for ep in range(1, epochs + 1):
        # Transition from FP32 warmup -> QAT with Lloyd-Max EMB_LUT + 1D MSE LSQ step init
        if ep == fp32_warmup_ep + 1 and not qat_initialized:
            model.init_qat_from_fp32()
            qat_initialized = True
            print(f"  [ep {ep:02d}] Initialized Lloyd-Max EMB_LUT & MSE-optimal LSQ steps from FP32 warmup", flush=True)

        # 2-stage weight decay: gentle 0.003 -> 0.0 for final 40% polish
        wd_now = 0.003 if ep <= int(epochs * 0.6) else 0.0
        optimizer.param_groups[0]["weight_decay"] = wd_now

        # KD schedule: anneal alpha & T across training (pure CE during last 25% epochs)
        kd_frac = min(1.0, (ep - 1) / max(1, int(epochs * 0.75) - 1))
        alpha_kd = kd_alpha_start + kd_frac * (kd_alpha_end - kd_alpha_start)
        kd_temp = kd_temp_start + kd_frac * (kd_temp_end - kd_temp_start)

        model.train()
        perm = build_balanced_epoch_indices(train_items, per_sub=per_sub, rng=np_rng)
        ep_ce = 0.0
        ep_toks = 0

        for bi, i in enumerate(range(0, len(perm), batch_size)):
            # Smooth q_blend schedule
            if ep <= fp32_warmup_ep:
                q_blend = 0.0
            elif ep <= fp32_warmup_ep + soft_ramp_ep:
                ramp_step = (ep - fp32_warmup_ep - 1) * steps_per_ep + bi
                q_blend = min(1.0, (ramp_step + 1) / max(1, soft_ramp_ep * steps_per_ep))
            else:
                q_blend = 1.0
            model.set_q_blend(q_blend)

            # Cosine LR with linear warmup
            global_step += 1
            if global_step <= warmup_steps:
                cur_lr = lr * (global_step / warmup_steps)
            else:
                prog = (global_step - warmup_steps) / max(1, total_steps - warmup_steps)
                cur_lr = eta_min + 0.5 * (lr - eta_min) * (1.0 + math.cos(math.pi * prog))
            optimizer.param_groups[0]["lr"] = cur_lr
            optimizer.param_groups[1]["lr"] = cur_lr
            optimizer.param_groups[2]["lr"] = cur_lr * 0.15
            if len(optimizer.param_groups) > 3:
                optimizer.param_groups[3]["lr"] = cur_lr * 0.2

            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            dropped = torch.zeros(xb.size(0), dtype=torch.bool)
            if any_dropout > 0.0:
                dropped = torch.rand(xb.size(0)) < any_dropout
                xb[dropped, 0] = ANY_ID
            xb_dev = xb.to(device)
            yb_dev = y_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            s_logits, _ = model(xb_dev)
            ce_loss = F.cross_entropy(s_logits.reshape(-1, s_logits.size(-1)), yb_dev.reshape(-1), ignore_index=-100)

            loss = ce_loss
            valid_f = (yb_dev != -100).float()
            valid_denom = valid_f.sum().clamp(min=1.0)
            # Logit centering Z-loss (zero boolean-indexing MPS sync!)
            z_loss = torch.tensor(0.0, device=device)
            if z_loss_weight > 0.0:
                lse = torch.logsumexp(s_logits, dim=-1)
                z_loss = (((lse - 6.2) ** 2) * valid_f).sum() / valid_denom
                loss = loss + z_loss_weight * z_loss

            if alpha_kd > 1e-4:
                non_drop_f = (~dropped).to(device=device, dtype=torch.float32).unsqueeze(1)
                kd_mask = valid_f * non_drop_f
                kd_denom = kd_mask.sum().clamp(min=1.0)
                tk_ids = kd_ids[idx].to(device=device, dtype=torch.long)
                tk_lp = kd_logp[idx].to(device=device, dtype=torch.float32)

                q_k = F.softmax(tk_lp / kd_temp, dim=-1)
                log_q_k = F.log_softmax(tk_lp / kd_temp, dim=-1)
                log_ps_full = F.log_softmax(s_logits / kd_temp, dim=-1)
                log_ps_k = log_ps_full.gather(-1, tk_ids)

                s_k = s_logits.gather(-1, tk_ids)
                log_ps_k_norm = F.log_softmax(s_k / kd_temp, dim=-1)
                ps_k_norm = torch.exp(log_ps_k_norm)

                fwd_kl = ((q_k * (log_q_k - log_ps_k)).sum(dim=-1) * kd_mask).sum() / kd_denom
                rev_kl = ((ps_k_norm * (log_ps_k_norm - log_q_k)).sum(dim=-1) * kd_mask).sum() / kd_denom
                kd_loss = (0.80 * fwd_kl + 0.20 * rev_kl) * (kd_temp * kd_temp)
                loss = (1.0 - alpha_kd) * ce_loss + alpha_kd * kd_loss
                if z_loss_weight > 0.0:
                    loss = loss + z_loss_weight * z_loss

            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            # Maintain EMA during hard QAT phase (last 40% epochs)
            if q_blend >= 1.0 and ep >= int(epochs * 0.6):
                if ema_state is None:
                    ema_state = {k: v.detach().float().clone() for k, v in model.state_dict().items()}
                else:
                    for k, v in model.state_dict().items():
                        ema_state[k].mul_(ema_decay).add_(v.detach().float(), alpha=1.0 - ema_decay)

            nt = int((yb_dev != -100).sum().item())
            ep_ce += float(ce_loss.item()) * nt
            ep_toks += nt

        # Evaluate at hard QAT once past ramp
        m_va3 = eval_bpc_pytorch(model, x_va3, y_va3, val3_chars, device)
        m_va2 = eval_bpc_pytorch(model, x_va2, y_va2, val2_chars, device)
        if ep > fp32_warmup_ep + soft_ramp_ep and m_va2["bpc"] < best_val2_bpc:
            best_val2_bpc = m_va2["bpc"]
            best_val3_bpc = m_va3["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        if ep == 1 or ep % 2 == 0 or ep == epochs or ep == fp32_warmup_ep + 1:
            print(
                f"  ep {ep:02d}/{epochs} [qb={model.q_blend:.2f} kd={alpha_kd:.2f} lr={cur_lr:.5f}] "
                f"tr_ppl={math.exp(ep_ce/max(1,ep_toks)):.3f} val_v3={m_va3['bpc']:.4f} "
                f"val_v2={m_va2['bpc']:.4f} ({time.time()-t0:.1f}s)",
                flush=True,
            )

    model.set_q_blend(1.0)
    # Compare best raw checkpoint vs EMA checkpoint strictly on val_v2!
    if ema_state is not None:
        model.load_state_dict({k: v.to(device) for k, v in ema_state.items()})
        ema_va2 = eval_bpc_pytorch(model, x_va2, y_va2, val2_chars, device)
        ema_va3 = eval_bpc_pytorch(model, x_va3, y_va3, val3_chars, device)
        print(f"  [EMA Check] ema_val_v2={ema_va2['bpc']:.4f} vs best_raw_val_v2={best_val2_bpc:.4f}", flush=True)
        if ema_va2["bpc"] < best_val2_bpc:
            best_val2_bpc = ema_va2["bpc"]
            best_val3_bpc = ema_va3["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in ema_state.items()}

    assert best_state is not None
    model.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    return model, best_val3_bpc, best_val2_bpc, time.time() - t0


def fast_batched_int_nll(vssm: VSSMModel, x_np: np.ndarray, y_np: np.ndarray) -> float:
    """Exact bit-exact batched NumPy integer NLL evaluation (float32 AMX BLAS is exact up to 2^24 >> 28,672)."""
    sig_lut = np.array(vssm.sigmoid_lut, dtype=np.int32)
    tan_lut = np.array(vssm.tanh_lut, dtype=np.int32)
    emb = np.array(vssm.emb, dtype=np.int32)  # (V, D)

    layers_np = []
    for lb in vssm.layers:
        ffns = [
            (
                (np.array(u.rows, dtype=np.float32).T.copy(), np.array(u.bias, dtype=np.int32), u.scale_u8, u.shift_u8),
                (np.array(d.rows, dtype=np.float32).T.copy(), np.array(d.bias, dtype=np.int32), d.scale_u8, d.shift_u8),
            )
            for u, d in lb.ffn_pairs
        ]
        layers_np.append(
            (
                (np.array(lb.w_z.rows, dtype=np.float32).T.copy(), np.array(lb.w_z.bias, dtype=np.int32), lb.w_z.scale_u8, lb.w_z.shift_u8),
                (np.array(lb.w_h.rows, dtype=np.float32).T.copy(), np.array(lb.w_h.bias, dtype=np.int32), lb.w_h.scale_u8, lb.w_h.shift_u8),
                (np.array(lb.w_o.rows, dtype=np.float32).T.copy(), np.array(lb.w_o.bias, dtype=np.int32), lb.w_o.scale_u8, lb.w_o.shift_u8),
                ffns,
            )
        )
    lm_WT = np.array(vssm.lm_head.rows, dtype=np.float32).T.copy()
    lm_b = np.array(vssm.lm_head.bias, dtype=np.int32)
    lm_sc = vssm.lm_head.scale_u8
    lm_sh = vssm.lm_head.shift_u8
    use_int4_lm = bool(vssm.flags & FLAG_INT4_LM_HEAD)

    def matvec_batch(WT: np.ndarray, b: np.ndarray, sc: int, sh: int, vec: np.ndarray) -> np.ndarray:
        # Exact integer dot product via float32 BLAS (|acc| <= 28,672 << 2^24 = 16,777,216)
        acc = (vec.astype(np.float32) @ WT).astype(np.int32)
        neg = acc < 0
        mag = np.where(neg, -acc, acc)
        q = (mag * sc) >> sh
        val = np.where(neg, -q, q)
        return np.clip(val + b, -127, 127)

    B, T = x_np.shape
    h_list = [np.zeros((B, vssm.D), dtype=np.int32) for _ in range(vssm.L)]
    total_nll = 0.0
    total_toks = 0

    for t in range(T):
        x = emb[x_np[:, t]].copy()
        for l_idx, (wz, wh, wo, ffns) in enumerate(layers_np):
            hl = h_list[l_idx]
            pre_z = matvec_batch(*wz, x)
            pre_h = matvec_batch(*wh, x)
            z = sig_lut[(pre_z & 0xFF) ^ 0x80]
            ht = tan_lut[(pre_h & 0xFF) ^ 0x80]
            h_u = (hl & 0xFF) ^ 0x80
            ht_u = (ht & 0xFF) ^ 0x80
            h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
            raw = h_new_u ^ 0x80
            hl[:] = np.where(raw >= 128, raw - 256, raw)

            x = np.clip(x + matvec_batch(*wo, hl), -127, 127)
            for wup, wdn in ffns:
                tmp = np.maximum(0, matvec_batch(*wup, x))
                x = np.clip(x + matvec_batch(*wdn, tmp), -127, 127)

        y_t = y_np[:, t]
        valid = y_t != -100
        if not valid.any():
            continue
        xv = x[valid]
        if use_int4_lm:
            xv = xv >> 1
        logits_i8 = matvec_batch(lm_WT, lm_b, lm_sc, lm_sh, xv)
        vals = logits_i8.astype(np.float64) / 16.0
        m_val = vals.max(axis=1, keepdims=True)
        log_z = m_val[:, 0] + np.log(np.exp(vals - m_val).sum(axis=1))
        targets = y_t[valid]
        total_nll += float((log_z - vals[np.arange(len(targets)), targets]).sum())
        total_toks += len(targets)

    return total_nll / max(1, total_toks)


def discrete_integer_polish(
    vssm: VSSMModel,
    tr_seqs: Sequence[Sequence[int]],
    va2_seqs: Sequence[Sequence[int]],
    n_train_cal: int = 2000,
    seed: int = 1998,
) -> VSSMModel:
    """Freeze discrete weights and coordinate-polish scales, lm bias shift, and EMB_LUT in pure integer math.

    Calibrates strictly on a random training subset (NEVER val/test!), accepts only if val_v2 improves.
    """
    t0 = time.time()
    rng = np.random.default_rng(seed)
    cal_idx = rng.choice(len(tr_seqs), size=min(n_train_cal, len(tr_seqs)), replace=False)
    cal_seqs = [tr_seqs[i] for i in cal_idx]
    x_cal_t, y_cal_t = make_padded_tensors(cal_seqs)
    x_va_t, y_va_t = make_padded_tensors(va2_seqs)
    x_cal, y_cal = x_cal_t.numpy(), y_cal_t.numpy()
    x_va, y_va = x_va_t.numpy(), y_va_t.numpy()

    best = copy.deepcopy(vssm)
    base_cal = fast_batched_int_nll(best, x_cal, y_cal)
    base_va = fast_batched_int_nll(best, x_va, y_va)
    cur_cal = base_cal

    def rebuild_emb_from_lut(m: VSSMModel) -> None:
        assert m.emb_lut is not None and m.emb_packed is not None
        emb_new: List[List[int]] = []
        pos = 0
        for _ in range(m.V):
            row: List[int] = []
            for _ in range(m.D // 2):
                b = m.emb_packed[pos]
                pos += 1
                row.append(m.emb_lut[b & 0x0F])
                row.append(m.emb_lut[(b >> 4) & 0x0F])
            emb_new.append(row)
        m.emb = emb_new

    # 1. Polish lm_head scale_u8 (±6) and global bias shift (±8)
    orig_sc = best.lm_head.scale_u8
    for delta in (-6, -4, -3, -2, -1, 1, 2, 3, 4, 6):
        cand_sc = max(1, min(255, orig_sc + delta))
        if cand_sc == best.lm_head.scale_u8:
            continue
        saved = best.lm_head.scale_u8
        best.lm_head.scale_u8 = cand_sc
        nll = fast_batched_int_nll(best, x_cal, y_cal)
        if nll < cur_cal - 1e-5:
            cur_cal = nll
        else:
            best.lm_head.scale_u8 = saved

    orig_bias = list(best.lm_head.bias)
    best_bshift = 0
    for bshift in (-8, -5, -3, -2, -1, 1, 2, 3, 5, 8, 12):
        best.lm_head.bias = [max(-127, min(127, b + bshift)) for b in orig_bias]
        nll = fast_batched_int_nll(best, x_cal, y_cal)
        if nll < cur_cal - 1e-5:
            cur_cal = nll
            best_bshift = bshift
    best.lm_head.bias = [max(-127, min(127, b + best_bshift)) for b in orig_bias]

    # 2. Polish each layer matrix scale_u8 (±3)
    for lb in best.layers:
        mats = [lb.w_z, lb.w_h, lb.w_o]
        for u, d in lb.ffn_pairs:
            mats.extend([u, d])
        for mat in mats:
            orig = mat.scale_u8
            best_s = orig
            for delta in (-3, -2, -1, 1, 2, 3):
                cand = max(1, min(255, orig + delta))
                mat.scale_u8 = cand
                nll = fast_batched_int_nll(best, x_cal, y_cal)
                if nll < cur_cal - 1e-5:
                    cur_cal = nll
                    best_s = cand
            mat.scale_u8 = best_s

    # 3. Polish EMB_LUT[16] entries (±4)
    if (best.flags & FLAG_INT4_EMB) and best.emb_lut is not None:
        for k in range(16):
            orig = best.emb_lut[k]
            best_v = orig
            for delta in (-4, -2, 2, 4):
                cand = max(-127, min(127, orig + delta))
                best.emb_lut[k] = cand
                rebuild_emb_from_lut(best)
                nll = fast_batched_int_nll(best, x_cal, y_cal)
                if nll < cur_cal - 1e-5:
                    cur_cal = nll
                    best_v = cand
            best.emb_lut[k] = best_v
            rebuild_emb_from_lut(best)

    new_va = fast_batched_int_nll(best, x_va, y_va)
    print(
        f"  [Int Polish] cal_nll {base_cal:.4f} -> {cur_cal:.4f} | "
        f"val_v2_nll {base_va:.4f} -> {new_va:.4f} ({time.time()-t0:.1f}s)",
        flush=True,
    )
    if new_va < base_va:
        _ = best.to_bytes()
        return best
    return vssm


def eval_and_log_v3(
    exp_key: str,
    exp_id: str,
    name: str,
    desc: str,
    model: VMUMinGRULM,
    tok: TinyBPETokenizer,
    train_v3_dict: Sequence[RedditItem],
    train_v4: Sequence[RedditItem],
    tr_seqs: Sequence[Sequence[int]],
    va3_seqs: Sequence[Sequence[int]],
    va2_seqs: Sequence[Sequence[int]],
    te_seqs: Sequence[Sequence[int]],
    x_va3: torch.Tensor,
    y_va3: torch.Tensor,
    val3_chars: int,
    x_va2: torch.Tensor,
    y_va2: torch.Tensor,
    val2_chars: int,
    x_te: torch.Tensor,
    y_te: torch.Tensor,
    test_chars: int,
    train_seconds: float,
    wram_bytes: int = 469,
) -> Tuple[VSSMModel, Dict[str, object]]:
    device = get_device()
    val3_py = eval_bpc_pytorch(model, x_va3, y_va3, val3_chars, device)
    val2_py = eval_bpc_pytorch(model, x_va2, y_va2, val2_chars, device)
    te_py = eval_bpc_pytorch(model, x_te, y_te, test_chars, device)

    vssm = export_pytorch_model(model, tok)
    te_int_pre = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    print(f"  Pre-polish int test BPC = {te_int_pre['bpc']:.4f} (PyT = {te_py['bpc']:.4f})", flush=True)

    vssm = discrete_integer_polish(vssm, tr_seqs, va2_seqs, n_train_cal=800)
    te_int = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)

    # Audit strictly against canonical v3 clean dictionary for apples-to-apples known_word_rate!
    audit_bal = audit_generations(vssm, train_v3_dict, n_per_sub=25, temp_mul=2)
    audit_calm = audit_generations(vssm, train_v3_dict, n_per_sub=25, temp_mul=4)

    params = model.count_params()
    rec = {
        "exp_id": exp_id,
        "name": name,
        "description": desc,
        "train_examples": len(train_v4),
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
        "val_bpc_pytorch": round(val3_py["bpc"], 4),
        "val_v2_bpc_pytorch": round(val2_py["bpc"], 4),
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
        "emb_lut_i8": vssm.emb_lut,
        "samples_4_bal": sample_four_subreddits(vssm, temp_mul=2),
        "samples_4_calm": sample_four_subreddits(vssm, temp_mul=4),
        "samples_20_bal": audit_bal["samples_by_subreddit"],
    }
    save_experiment(exp_key, rec)
    print(
        f"==> [{exp_id}] {name}: val_v3={rec['val_bpc_pytorch']:.4f}, val_v2={rec['val_v2_bpc_pytorch']:.4f}, "
        f"test_pyt={rec['test_bpc_pytorch']:.4f}, test_int={rec['test_bpc_int_exact']:.4f} "
        f"(ppl={rec['test_ppl_int_exact']:.3f}), weights={vssm.total_bytes:,}B, "
        f"words={rec['known_word_rate_bal']*100:.1f}%/{rec['known_word_rate_calm']*100:.1f}%, "
        f"fmt={rec['valid_vmu_format_rate_bal']*100:.1f}%",
        flush=True,
    )
    for k, v in rec["samples_4_bal"].items():
        print(f"    [{k}] {v}", flush=True)
    return vssm, rec


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages", type=str, default="tok,teacher448,v35,v36a,teacher512,v36b")
    parser.add_argument("--student-epochs", type=int, default=40)
    parser.add_argument("--teacher-epochs", type=int, default=12)
    args = parser.parse_args()
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]

    train_v3_dict, _, _ = load_v3_corpus(seed=1998)
    train_v4, val_v3, val_v2, test_bench = load_v4_corpus(seed=1998)
    val3_chars = sum(len(x.text) for x in val_v3)
    val2_chars = sum(len(x.text) for x in val_v2)
    test_chars = sum(len(x.text) for x in test_bench)
    print(
        f"Loaded v4 corpus: train={len(train_v4):,}, val_v3={len(val_v3):,} ({val3_chars:,} ch), "
        f"val_v2={len(val_v2):,} ({val2_chars:,} ch), test={len(test_bench):,} ({test_chars:,} ch)",
        flush=True,
    )

    tok448, tok512 = train_or_load_tokenizers(train_v4)

    kd448 = None
    kd512 = None

    if "teacher448" in stages:
        kd448 = run_teacher_stage(
            448, tok448, train_v4, val_v3, val_v2, test_bench, seeds=(1998, 2026), epochs=args.teacher_epochs
        )

    if any(s in stages for s in ("v35", "v36a")):
        if kd448 is None:
            kd448 = torch.load(OUT_DIR / "kd_cache_v4_448.pt", map_location="cpu")
        tr_seqs = encode_items(train_v4, tok448)
        va3_seqs = encode_items(val_v3, tok448)
        va2_seqs = encode_items(val_v2, tok448)
        te_seqs = encode_items(test_bench, tok448)
        x_tr, y_tr = make_padded_tensors(tr_seqs)
        x_va3, y_va3 = make_padded_tensors(va3_seqs)
        x_va2, y_va2 = make_padded_tensors(va2_seqs)
        x_te, y_te = make_padded_tensors(te_seqs)

        if "v35" in stages:
            print("\n=== v3.5: Zero-ASM Tier 1 Lift (V=448, n_ffn=2, 53,244 B) ===", flush=True)
            cfg = SSMConfig(
                n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8, top_k=12,
                quant_mode="ternary", int4_emb=True, int4_lm_head=True,
                learn_emb_lut=True, lsq_step=True, use_trunc_act=True,
            )
            m = VMUMinGRULM(cfg)
            m, _, _, sec = train_student_v35(
                m, train_v4, x_tr, y_tr, kd448, x_va3, y_va3, val3_chars, x_va2, y_va2, val2_chars,
                epochs=args.student_epochs, seed=1998,
            )
            torch.save(m.state_dict(), OUT_DIR / "student_v35.pt")
            vssm, _ = eval_and_log_v3(
                "v35_zero_asm_lift", "v3.5", "v3.5 Zero-ASM QAT + KD + LUT Lift",
                "Zero-ASM drop-in on VSSM v3 (V=448, n_ffn=2, 53,244B): 223.7K v4 corpus, pruned-BPE Viterbi, learned EMB_LUT, LSQ + FP32->soft->hard QAT, LSE Z-loss, Top-24 annealed Skew-KL from 2x9.1M ensemble, integer polish",
                m, tok448, train_v3_dict, train_v4, tr_seqs, va3_seqs, va2_seqs, te_seqs,
                x_va3, y_va3, val3_chars, x_va2, y_va2, val2_chars, x_te, y_te, test_chars, sec,
            )
            (OUT_DIR / "ssm_weights_v35.bin").write_bytes(vssm.to_bytes())

        if "v36a" in stages:
            print("\n=== v3.6a: Zero-ASM Free-ROM Drop-In (V=448, n_ffn=3, 58,200 B) ===", flush=True)
            cfg = SSMConfig(
                n_layers=3, d_model=64, d_ff=48, n_ffn=3, vocab_size=448, tok_bytes=8, top_k=12,
                quant_mode="ternary", int4_emb=True, int4_lm_head=True,
                learn_emb_lut=True, lsq_step=True, use_trunc_act=True,
            )
            m = VMUMinGRULM(cfg)
            m, _, _, sec = train_student_v35(
                m, train_v4, x_tr, y_tr, kd448, x_va3, y_va3, val3_chars, x_va2, y_va2, val2_chars,
                epochs=args.student_epochs, seed=2026,
            )
            torch.save(m.state_dict(), OUT_DIR / "student_v36a_f3.pt")
            vssm, _ = eval_and_log_v3(
                "v36a_nffn3", "v3.6a", "v3.6a Zero-ASM Free-ROM (n_ffn=3, V=448)",
                "Zero-ASM free-ROM drop-in on VSSM v3: n_ffn=3 (144 FFN neurons/layer, 58,200B <= 59,392B, 0B extra WRAM) + full v3.5 QAT/KD recipe",
                m, tok448, train_v3_dict, train_v4, tr_seqs, va3_seqs, va2_seqs, te_seqs,
                x_va3, y_va3, val3_chars, x_va2, y_va2, val2_chars, x_te, y_te, test_chars, sec,
            )
            (OUT_DIR / "ssm_weights_v36a.bin").write_bytes(vssm.to_bytes())

    if "teacher512" in stages:
        kd512 = run_teacher_stage(
            512, tok512, train_v4, val_v3, val_v2, test_bench, seeds=(1998, 2026), epochs=args.teacher_epochs
        )

    if "v36b" in stages:
        if kd512 is None:
            kd512 = torch.load(OUT_DIR / "kd_cache_v4_512.pt", map_location="cpu")
        tr_seqs5 = encode_items(train_v4, tok512)
        va3_seqs5 = encode_items(val_v3, tok512)
        va2_seqs5 = encode_items(val_v2, tok512)
        te_seqs5 = encode_items(test_bench, tok512)
        x_tr5, y_tr5 = make_padded_tensors(tr_seqs5)
        x_va35, y_va35 = make_padded_tensors(va3_seqs5)
        x_va25, y_va25 = make_padded_tensors(va2_seqs5)
        x_te5, y_te5 = make_padded_tensors(te_seqs5)

        print("\n=== v3.6b: Zero-ASM Free-ROM Drop-In (V=512, n_ffn=2, 57,916 B) ===", flush=True)
        cfg = SSMConfig(
            n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=512, tok_bytes=8, top_k=12,
            quant_mode="ternary", int4_emb=True, int4_lm_head=True,
            learn_emb_lut=True, lsq_step=True, use_trunc_act=True,
        )
        m = VMUMinGRULM(cfg)
        m, _, _, sec = train_student_v35(
            m, train_v4, x_tr5, y_tr5, kd512, x_va35, y_va35, val3_chars, x_va25, y_va25, val2_chars,
            epochs=args.student_epochs, seed=1998,
        )
        torch.save(m.state_dict(), OUT_DIR / "student_v36b_v512.pt")
        vssm, _ = eval_and_log_v3(
            "v36b_v512", "v3.6b", "v3.6b Zero-ASM Free-ROM (V=512, n_ffn=2)",
            "Zero-ASM free-ROM drop-in on VSSM v3: V=512 pruned-BPE Viterbi (57,916B <= 59,392B, 0B extra WRAM) + full v3.5 QAT/KD recipe",
            m, tok512, train_v3_dict, train_v4, tr_seqs5, va3_seqs5, va2_seqs5, te_seqs5,
            x_va35, y_va35, val3_chars, x_va25, y_va25, val2_chars, x_te5, y_te5, test_chars, sec,
        )
        (OUT_DIR / "ssm_weights_v36b.bin").write_bytes(vssm.to_bytes())


if __name__ == "__main__":
    main()
