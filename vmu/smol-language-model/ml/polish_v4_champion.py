"""Exact Tail-Mass T=1.0 Forward-KL KD + Zero-Distortion Range-Guard QAT Polish for VSSM v4.0.

Fixes two verified bottlenecks in the 60-epoch a2 checkpoint (1.7517 int test BPC):
  1. Exact Top-24 + Tail-Mass Forward KL at T=1.0 (preserves the 18.1% median tail probability
     mass outside Top-24 instead of renormalizing Top-24 to 1.0, and drops reverse-KL mode bias).
  2. Replaces heavy z_loss=5e-3*(lse-6.8)^2 (which fought CE across low/high-entropy tokens)
     with a zero-distortion hinge guard only beyond |logit| > 7.5.
  3. Cools AdamW LR smoothly from 2.5e-3 -> 1e-5 with EMA=0.998 evaluated every 2 epochs on val_v2
     (strictly zero leakage from benchmark_test.json).
"""

from __future__ import annotations

import argparse
import math
import time
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import torch
import torch.nn.functional as F

from corpus import ANY_ID, TinyBPETokenizer, load_v4_corpus
from train_v35_v36 import build_balanced_epoch_indices
from hillclimb_v3 import OUT_DIR
from model_v4 import VMUV4LM, compute_col_row_tensors
from ref_infer import eval_integer_perplexity, export_v4_model
from train import encode_items, get_device, make_padded_tensors
from train_v4 import V4_CANDIDATES, eval_bpc_pytorch_v4


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ckpt", type=str, default=str(OUT_DIR / "student_a2_60ep_backup.pt"))
    parser.add_argument("--out-ckpt", type=str, default=str(OUT_DIR / "student_a2_l3_v448_all_int4_f2_perrow.pt"))
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--lr", type=float, default=0.0025)
    parser.add_argument("--eta-min", type=float, default=1e-5)
    parser.add_argument("--alpha-start", type=float, default=0.65)
    parser.add_argument("--alpha-end", type=float, default=0.45)
    parser.add_argument("--ema-decay", type=float, default=0.998)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    cname = "a2_l3_v448_all_int4_f2_perrow"
    cfg = V4_CANDIDATES[cname]
    tok = TinyBPETokenizer.load(OUT_DIR / "tokenizer_v4_448.json")
    train_v4, val_v3, val_v2, test_bench = load_v4_corpus(seed=1998)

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

    c_tr, r_tr = compute_col_row_tensors(x_tr, tok.tokens)
    c_va3, r_va3 = compute_col_row_tensors(x_va3, tok.tokens)
    c_va2, r_va2 = compute_col_row_tensors(x_va2, tok.tokens)
    c_te, r_te = compute_col_row_tensors(x_te, tok.tokens)

    kd_cache = torch.load(OUT_DIR / "kd_cache_v4_448.pt", map_location="cpu")
    kd_ids = kd_cache["top_ids"]
    kd_logp = kd_cache["top_logp"]

    torch.manual_seed(args.seed)
    np_rng = np.random.default_rng(args.seed)
    device = get_device()

    model = VMUV4LM(cfg).to(device)
    model.load_state_dict(torch.load(args.ckpt, map_location=device))
    model.set_q_blend(1.0)

    base_v3 = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
    base_v2 = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
    print(
        f"[Init from {Path(args.ckpt).name}] val_v3={base_v3['bpc']:.4f} val_v2={base_v2['bpc']:.4f}",
        flush=True,
    )

    mat_params, lut_params, step_params, no_decay_params = [], [], [], []
    for name, p in model.named_parameters():
        if not p.requires_grad:
            continue
        if "lut" in name:
            lut_params.append(p)
        elif "log_step" in name or "emb_fp32_scale" in name:
            step_params.append(p)
        elif "bias" in name or p.dim() < 2:
            no_decay_params.append(p)
        else:
            mat_params.append(p)

    groups = [
        {"params": mat_params, "lr": args.lr, "weight_decay": 0.0},
        {"params": no_decay_params, "lr": args.lr, "weight_decay": 0.0},
        {"params": step_params, "lr": args.lr * 0.15, "weight_decay": 0.0},
        {"params": lut_params, "lr": args.lr * 0.08, "weight_decay": 0.0},
    ]
    optimizer = torch.optim.AdamW(groups, betas=(0.9, 0.98))

    batch_size = 512
    per_sub = 56000
    steps_per_ep = math.ceil((per_sub * 4) / batch_size)
    total_steps = args.epochs * steps_per_ep
    warmup_steps = max(1, int(steps_per_ep * 0.25))

    ema_state: Dict[str, torch.Tensor] = {k: v.detach().float().clone() for k, v in model.state_dict().items()}
    best_val2_bpc = base_v2["bpc"]
    best_val3_bpc = base_v3["bpc"]
    best_state: Dict[str, torch.Tensor] = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    best_tag = "init"

    t0 = time.time()
    global_step = 0

    for ep in range(1, args.epochs + 1):
        frac = (ep - 1) / max(1, args.epochs - 1)
        alpha_kd = args.alpha_start + frac * (args.alpha_end - args.alpha_start)
        model.train()
        perm = build_balanced_epoch_indices(train_v4, per_sub=per_sub, rng=np_rng)
        ep_ce = 0.0
        ep_toks = 0

        for i in range(0, len(perm), batch_size):
            global_step += 1
            if global_step <= warmup_steps:
                cur_lr = args.lr * (global_step / warmup_steps)
            else:
                prog = (global_step - warmup_steps) / max(1, total_steps - warmup_steps)
                cur_lr = args.eta_min + 0.5 * (args.lr - args.eta_min) * (1.0 + math.cos(math.pi * prog))
            optimizer.param_groups[0]["lr"] = cur_lr
            optimizer.param_groups[1]["lr"] = cur_lr
            optimizer.param_groups[2]["lr"] = cur_lr * 0.15
            optimizer.param_groups[3]["lr"] = cur_lr * 0.08

            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            dropped = torch.rand(xb.size(0)) < 0.05
            xb[dropped, 0] = ANY_ID

            xb_dev = xb.to(device)
            yb_dev = y_tr[idx].to(device)
            cb_dev = c_tr[idx].to(device)
            rb_dev = r_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            s_logits, _ = model(xb_dev, col_ids=cb_dev, row_ids=rb_dev)
            ce_loss = F.cross_entropy(s_logits.reshape(-1, s_logits.size(-1)), yb_dev.reshape(-1), ignore_index=-100)

            valid_f = (yb_dev != -100).float()
            non_drop_f = (~dropped).to(device=device, dtype=torch.float32).unsqueeze(1)
            kd_mask = valid_f * non_drop_f
            kd_denom = kd_mask.sum().clamp(min=1.0)

            tk_ids = kd_ids[idx].to(device=device, dtype=torch.long)
            tk_lp = kd_logp[idx].to(device=device, dtype=torch.float32)

            # Exact Top-24 + Tail-Mass Forward Cross-Entropy at T=1.0 (zero truncation bias!)
            p_t_k = torch.exp(tk_lp).clamp(0.0, 1.0)
            s_t = p_t_k.sum(dim=-1).clamp(max=1.0)
            p_t_tail = (1.0 - s_t).clamp(min=0.0)

            log_ps_full = F.log_softmax(s_logits, dim=-1)
            log_ps_k = log_ps_full.gather(-1, tk_ids)
            p_s_k_sum = torch.exp(log_ps_k).sum(dim=-1).clamp(max=1.0 - 1e-6)
            log_ps_tail = torch.log((1.0 - p_s_k_sum).clamp(min=1e-6))

            kd_ce = -((p_t_k * log_ps_k).sum(dim=-1) + p_t_tail * log_ps_tail)
            kd_loss = (kd_ce * kd_mask).sum() / kd_denom

            # Zero-distortion range guard: 0 gradient inside [-7.5, +7.5], gentle wall cushion near +-7.9375
            hinge = F.relu(s_logits.abs() - 7.5)
            range_loss = ((hinge * hinge).mean(dim=-1) * valid_f).sum() / valid_f.sum().clamp(min=1.0)

            loss = (1.0 - alpha_kd) * ce_loss + alpha_kd * kd_loss + 5e-4 * range_loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            with torch.no_grad():
                for k, v in model.state_dict().items():
                    ema_state[k].mul_(args.ema_decay).add_(v.detach().float(), alpha=1.0 - args.ema_decay)

            nt = int((yb_dev != -100).sum().item())
            ep_ce += float(ce_loss.item()) * nt
            ep_toks += nt

        m_va3 = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
        m_va2 = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
        if m_va2["bpc"] < best_val2_bpc:
            best_val2_bpc = m_va2["bpc"]
            best_val3_bpc = m_va3["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_tag = f"raw_ep{ep:02d}"

        ema_msg = ""
        if ep >= 1:
            raw_backup = {k: v.detach().clone() for k, v in model.state_dict().items()}
            model.load_state_dict({k: v.to(device) for k, v in ema_state.items()})
            e_va3 = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
            e_va2 = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
            ema_msg = f" | EMA val_v3={e_va3['bpc']:.4f} val_v2={e_va2['bpc']:.4f}"
            if e_va2["bpc"] < best_val2_bpc:
                best_val2_bpc = e_va2["bpc"]
                best_val3_bpc = e_va3["bpc"]
                best_state = {k: v.detach().cpu().clone() for k, v in ema_state.items()}
                best_tag = f"ema_ep{ep:02d}"
            model.load_state_dict(raw_backup)

        print(
            f"  ep {ep:02d}/{args.epochs} [kd={alpha_kd:.2f} lr={cur_lr:.6f}] "
            f"tr_ppl={math.exp(ep_ce/max(1,ep_toks)):.3f} raw val_v3={m_va3['bpc']:.4f} val_v2={m_va2['bpc']:.4f}"
            f"{ema_msg} ({time.time()-t0:.1f}s)",
            flush=True,
        )

    model.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    model.set_q_blend(1.0)
    model.eval()
    torch.save(best_state, args.out_ckpt)

    te_py = eval_bpc_pytorch_v4(model, x_te, y_te, c_te, r_te, test_chars, device)
    vssm = export_v4_model(model, tok)
    te_int = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    print(
        f"\n==> POLISH DONE [{best_tag}] saved {args.out_ckpt}\n"
        f"    val_v3={best_val3_bpc:.4f} | val_v2={best_val2_bpc:.4f} | "
        f"test_pyt={te_py['bpc']:.4f} | test_int={te_int['bpc']:.4f} (ppl={te_int['ppl']:.3f})",
        flush=True,
    )


if __name__ == "__main__":
    main()
