"""Phase 2 (VSSM v4.0) Architecture Ablations, Full Training, Integer Polish & Export.

Every candidate is strictly within <= 512 B WRAM (0 B VTRBF) and <= 64 KB single-bank
LC8670 Flash ROM (<= 59,392 B at $1800, or stretch <= 59,648 B at $1700 / 59,904 B at $1600).
Strictly leak-free: benchmark_test.json is NEVER used for training, val selection, or polish.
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
    NL_ID,
    SUBREDDIT_LABELS,
    RedditItem,
    TinyBPETokenizer,
    load_v3_corpus,
    load_v4_corpus,
)
from hillclimb_v3 import OUT_DIR, sample_four_subreddits, save_experiment
from model_v4 import V4Config, VMUV4LM, compute_col_row_tensors
from ref_infer import (
    FLAG2_CONV_L0,
    FLAG2_DIAG_FB,
    FLAG2_GLU,
    FLAG2_H_INIT,
    FLAG2_POS_EMB,
    FLAG_ACT_LUT,
    FLAG_INT4_EMB,
    FLAG_PRENORM,
    FLAG_TIED_EMB_LM,
    Int4Matrix,
    VSSMModel,
    _np_fold_prenorm_vec,
    _np_mul_i8_q7,
    _np_sym_rshift1,
    eval_integer_perplexity,
    export_v4_model,
    fold_prenorm_scale,
    sub_tok_slot,
)
from train import audit_generations, encode_items, generate_golden_tests, get_device, make_padded_tensors
from train_v35_v36 import build_balanced_epoch_indices


# Candidate VSSM v4.0 architectures for decisive Phase 2 ablations
V4_CANDIDATES: Dict[str, V4Config] = {
    # A1: L=3, V=448, ALL-INT4, n_ffn=2, ALL extras (h_init + pos_emb + conv + diag + prenorm + silu4) = 59,372 B (fits $1800!)
    "a1_l3_v448_all_int4_f2": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=False, per_row_layer_scale=False,
    ),
    # A2: L=3, V=448, ALL-INT4, n_ffn=2, swap h_init -> per_row_lm_scale = 59,339 B (fits $1800!)
    "a2_l3_v448_all_int4_f2_perrow": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=False, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A3: L=3, V=512, INT4 MinGRU + Ternary n_ffn=3 (144 FFN/layer) + ALL extras + per_row_lm = 58,247 B (+1,145 B free at $1800!)
    "a3_l3_v512_i4mg_ternf3": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=3, vocab_size=512, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=False, int4_ffn_dn=False,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A4: L=3, V=512, INT4 MinGRU + Ternary Fused SwiGLU n_ffn=2 + ALL extras + per_row_lm = 58,199 B (+1,193 B free at $1800!)
    "a4_l3_v512_i4mg_ternglu2": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=512, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=False, int4_ffn_dn=False,
        use_prenorm=True, ffn_act="silu4", use_glu=True,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A5: L=3, V=512, INT4 MinGRU + INT4 W_up + Ternary W_dn (n_ffn=2) + ALL extras + per_row_lm = 57,899 B (+1,493 B free at $1800!)
    "a5_l3_v512_i4mg_i4up_terndn_f2": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=512, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=False,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A6: L=4 (256 B state!), V=448, ALL-INT4, n_ffn=1 + conv + diag + pos + per_row_lm = 59,433 B (fits $1700; without per_row_lm = 58,986 B fits $1800)
    "a6_l4_v448_all_int4_f1": V4Config(
        n_layers=4, d_model=64, d_ff=48, n_ffn=1, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=False, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A7: L=4 (256 B state!), V=448, INT4 MinGRU + Ternary n_ffn=2 + conv + diag + pos + per_row_lm = 59,897 B (fits $1600)
    "a7_l4_v448_i4mg_ternf2": V4Config(
        n_layers=4, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=False, int4_ffn_dn=False,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=False, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A8: L=4 (256 B state!), V=512, ALL-Ternary n_ffn=3 + ALL extras + per_row_lm = 57,983 B (fits $1800!)
    "a8_l4_v512_tern_f3": V4Config(
        n_layers=4, d_model=64, d_ff=48, n_ffn=3, vocab_size=512, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=False, int4_ffn_up=False, int4_ffn_dn=False,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A9: L=3, V=512, ALL-INT4 + Fused INT4 SwiGLU (n_ffn=1) + ALL extras + per_row_lm + per_row_layers = 58,757 B (+635 B free at $1800!)
    "a9_l3_v512_all_int4_glu1_perrowall": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=1, vocab_size=512, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=True,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=True,
    ),
    # A10: L=3, V=448, ALL-INT4, n_ffn=2 + h_init + pos + per_row_lm = 59,819 B (fits $1600)
    "a10_l3_v448_all_int4_f2_full1600": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=2, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=False,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=False,
    ),
    # A11: L=3, V=448, ALL-INT4 + Fused INT4 SwiGLU (n_ffn=1) + ALL extras + per_row_lm + per_row_layers = 55,973 B (+3,419 B free at $1800!)
    "a11_l3_v448_all_int4_glu1_perrowall": V4Config(
        n_layers=3, d_model=64, d_ff=48, n_ffn=1, vocab_size=448, tok_bytes=8,
        tied_emb_lm=True, int4_mingru=True, int4_ffn_up=True, int4_ffn_dn=True,
        use_prenorm=True, ffn_act="silu4", use_glu=True,
        use_conv_l0=True, use_diag_fb=True, use_h_init=True, use_pos_emb=True,
        per_row_lm_scale=True, per_row_layer_scale=True,
    ),
}


@torch.no_grad()
def eval_bpc_pytorch_v4(
    model: VMUV4LM,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    c_all: torch.Tensor,
    r_all: torch.Tensor,
    total_chars: int,
    device: torch.device,
    batch_size: int = 256,
) -> Dict[str, float]:
    model.eval()
    total_nats = 0.0
    total_toks = 0
    for i in range(0, x_all.size(0), batch_size):
        xb = x_all[i : i + batch_size].to(device)
        yb = y_all[i : i + batch_size].to(device)
        cb = c_all[i : i + batch_size].to(device)
        rb = r_all[i : i + batch_size].to(device)
        logits, _ = model(xb, col_ids=cb, row_ids=rb)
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


def train_v4_model(
    model: VMUV4LM,
    train_items: Sequence[RedditItem],
    x_tr: torch.Tensor,
    y_tr: torch.Tensor,
    c_tr: torch.Tensor,
    r_tr: torch.Tensor,
    kd_cache: Dict[str, torch.Tensor],
    x_va3: torch.Tensor,
    y_va3: torch.Tensor,
    c_va3: torch.Tensor,
    r_va3: torch.Tensor,
    val3_chars: int,
    x_va2: torch.Tensor,
    y_va2: torch.Tensor,
    c_va2: torch.Tensor,
    r_va2: torch.Tensor,
    val2_chars: int,
    epochs: int = 25,
    fp32_warmup_ep: int = 3,
    soft_ramp_ep: int = 4,
    batch_size: int = 512,
    lr: float = 0.012,
    eta_min: float = 1.5e-4,
    kd_alpha_start: float = 0.70,
    kd_alpha_end: float = 0.0,
    kd_temp_start: float = 1.4,
    kd_temp_end: float = 1.0,
    z_loss_weight: float = 5e-3,
    z_loss_target: float = 6.8,
    any_dropout: float = 0.05,
    seed: int = 1998,
) -> Tuple[VMUV4LM, float, float, float]:
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)
    device = get_device()
    model = model.to(device)

    kd_ids = kd_cache["top_ids"]
    kd_logp = kd_cache["top_logp"]

    mat_params = []
    lut_params = []
    step_params = []
    no_decay_params = []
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
        {"params": mat_params, "lr": lr, "weight_decay": 0.003},
        {"params": no_decay_params, "lr": lr, "weight_decay": 0.0},
        {"params": step_params, "lr": lr * 0.15, "weight_decay": 0.0},
    ]
    if lut_params:
        groups.append({"params": lut_params, "lr": lr * 0.08, "weight_decay": 0.0})
    optimizer = torch.optim.AdamW(groups, betas=(0.9, 0.98))

    per_sub = 56000
    steps_per_ep = math.ceil((per_sub * 4) / batch_size)
    total_steps = epochs * steps_per_ep
    warmup_steps = max(1, int(steps_per_ep * 1.5))

    best_val2_bpc = float("inf")
    best_val3_bpc = float("inf")
    best_state = None
    ema_state: Optional[Dict[str, torch.Tensor]] = None
    ema_decay = 0.997 if epochs >= 40 else 0.995
    t0 = time.time()
    global_step = 0
    qat_initialized = False

    if fp32_warmup_ep > 0:
        model.set_q_blend(0.0)
    else:
        model.set_q_blend(1.0)
        qat_initialized = True

    for ep in range(1, epochs + 1):
        if ep == fp32_warmup_ep + 1 and not qat_initialized:
            model.init_qat_from_fp32()
            qat_initialized = True
            print(f"  [ep {ep:02d}] Initialized v4 LSQ steps + LUTs from FP32 warmup", flush=True)

        wd_now = 0.003 if ep <= int(epochs * 0.6) else 0.0
        optimizer.param_groups[0]["weight_decay"] = wd_now

        kd_frac = min(1.0, (ep - 1) / max(1, int(epochs * 0.78) - 1))
        alpha_kd = kd_alpha_start + kd_frac * (kd_alpha_end - kd_alpha_start)
        kd_temp = kd_temp_start + kd_frac * (kd_temp_end - kd_temp_start)

        model.train()
        perm = build_balanced_epoch_indices(train_items, per_sub=per_sub, rng=np_rng)
        ep_ce = 0.0
        ep_toks = 0

        for bi, i in enumerate(range(0, len(perm), batch_size)):
            if ep <= fp32_warmup_ep:
                q_blend = 0.0
            elif ep <= fp32_warmup_ep + soft_ramp_ep:
                ramp_step = (ep - fp32_warmup_ep - 1) * steps_per_ep + bi
                q_blend = min(1.0, (ramp_step + 1) / max(1, soft_ramp_ep * steps_per_ep))
            else:
                q_blend = 1.0
            model.set_q_blend(q_blend)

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
                optimizer.param_groups[3]["lr"] = cur_lr * 0.08

            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            dropped = torch.zeros(xb.size(0), dtype=torch.bool)
            if any_dropout > 0.0:
                dropped = torch.rand(xb.size(0)) < any_dropout
                xb[dropped, 0] = ANY_ID
            xb_dev = xb.to(device)
            yb_dev = y_tr[idx].to(device)
            cb_dev = c_tr[idx].to(device)
            rb_dev = r_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            s_logits, _ = model(xb_dev, col_ids=cb_dev, row_ids=rb_dev)
            ce_loss = F.cross_entropy(s_logits.reshape(-1, s_logits.size(-1)), yb_dev.reshape(-1), ignore_index=-100)

            loss = ce_loss
            valid_f = (yb_dev != -100).float()
            valid_denom = valid_f.sum().clamp(min=1.0)
            z_loss = torch.tensor(0.0, device=device)
            if z_loss_weight > 0.0:
                lse = torch.logsumexp(s_logits, dim=-1)
                z_loss = (((lse - z_loss_target) ** 2) * valid_f).sum() / valid_denom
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

            if q_blend >= 1.0 and ep >= int(epochs * 0.65):
                if ema_state is None:
                    ema_state = {k: v.detach().float().clone() for k, v in model.state_dict().items()}
                else:
                    for k, v in model.state_dict().items():
                        ema_state[k].mul_(ema_decay).add_(v.detach().float(), alpha=1.0 - ema_decay)

            nt = int((yb_dev != -100).sum().item())
            ep_ce += float(ce_loss.item()) * nt
            ep_toks += nt

        m_va3 = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
        m_va2 = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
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
    if ema_state is not None:
        model.load_state_dict({k: v.to(device) for k, v in ema_state.items()})
        ema_va2 = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
        ema_va3 = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
        print(f"  [EMA Check] ema_val_v2={ema_va2['bpc']:.4f} vs best_raw_val_v2={best_val2_bpc:.4f}", flush=True)
        if ema_va2["bpc"] < best_val2_bpc:
            best_val2_bpc = ema_va2["bpc"]
            best_val3_bpc = ema_va3["bpc"]
            best_state = {k: v.detach().cpu().clone() for k, v in ema_state.items()}

    assert best_state is not None
    model.load_state_dict({k: v.to(device) for k, v in best_state.items()})
    return model, best_val3_bpc, best_val2_bpc, time.time() - t0


def fast_batched_int_nll_v4(
    vssm: VSSMModel,
    x_np: np.ndarray,
    y_np: np.ndarray,
    c_np: np.ndarray,
    r_np: np.ndarray,
) -> float:
    """Bit-exact batched NumPy pure-integer NLL evaluation for VSSM v4 (~30x faster than scalar)."""
    sig_lut = np.array(vssm.sigmoid_lut, dtype=np.int32)
    tan_lut = np.array(vssm.tanh_lut, dtype=np.int32)
    inv_lut = np.array(vssm.inv_norm_lut, dtype=np.int32) if vssm.inv_norm_lut is not None else None
    act_lut = np.array(vssm.act_lut, dtype=np.int32) if vssm.act_lut is not None else None
    emb = np.array(vssm.emb, dtype=np.int32)

    def pack_mat(mat):
        sc = np.array(mat.row_scales if mat.row_scales is not None else [mat.scale_u8], dtype=np.int32)
        return (np.array(mat.rows, dtype=np.float32).T.copy(), np.array(mat.bias, dtype=np.int32), sc, mat.shift_u8, isinstance(mat, Int4Matrix))

    layers_np = []
    for lb in vssm.layers:
        uz = np.array(lb.u_z, dtype=np.int32) if lb.u_z is not None else None
        uh = np.array(lb.u_h, dtype=np.int32) if lb.u_h is not None else None
        gates = [pack_mat(g) for g in lb.ffn_gates] if lb.ffn_gates is not None else None
        ffns = [(pack_mat(u), pack_mat(d)) for u, d in lb.ffn_pairs]
        layers_np.append((pack_mat(lb.w_z), pack_mat(lb.w_h), uz, uh, pack_mat(lb.w_o), gates, ffns))
    lm_np = pack_mat(vssm.lm_head)

    cw1 = np.array(vssm.conv_w1, dtype=np.int32) if vssm.conv_w1 is not None else None
    cw2 = np.array(vssm.conv_w2, dtype=np.int32) if vssm.conv_w2 is not None else None
    h_init_np = np.array(vssm.h_init, dtype=np.int32) if vssm.h_init is not None else None  # (5, L, D)
    col_emb_np = np.array(vssm.col_emb, dtype=np.int32) if vssm.col_emb is not None else None
    row_emb_np = np.array(vssm.row_emb, dtype=np.int32) if vssm.row_emb is not None else None

    use_prenorm = bool(vssm.flags & FLAG_PRENORM) and (inv_lut is not None)
    use_act_lut = bool(vssm.flags & FLAG_ACT_LUT) and (act_lut is not None)
    use_glu = bool(vssm.flags2 & FLAG2_GLU)
    use_conv = bool(vssm.flags2 & FLAG2_CONV_L0) and (cw1 is not None) and (cw2 is not None)
    use_diag = bool(vssm.flags2 & FLAG2_DIAG_FB)
    use_h_init = bool(vssm.flags2 & FLAG2_H_INIT) and (h_init_np is not None)
    use_pos = bool(vssm.flags2 & FLAG2_POS_EMB) and (col_emb_np is not None) and (row_emb_np is not None)

    def matvec_batch(WT: np.ndarray, b: np.ndarray, sc_arr: np.ndarray, sh: int, is_i4: bool, vec: np.ndarray, g_vec: Optional[np.ndarray]) -> np.ndarray:
        # Exact integer dot product via float32 AMX BLAS (|acc| <= 28,224 << 2^24 = 16,777,216)
        v_in = _np_sym_rshift1(vec) if is_i4 else vec
        acc = (v_in.astype(np.float32) @ WT).astype(np.int32)  # (B, M)
        neg = acc < 0
        mag = np.where(neg, -acc, acc)
        if g_vec is not None:
            # Broadcast prod: (B, 1) * (1, 1 or M) -> (B, 1 or M)
            prod = g_vec[:, None].astype(np.int32) * sc_arr[None, :].astype(np.int32)
            sh_arr = np.full_like(prod, int(sh) + 6)
            for _ in range(10):
                m = (prod > 255) & (sh_arr > 8)
                if not m.any():
                    break
                prod = np.where(m, prod >> 1, prod)
                sh_arr = np.where(m, sh_arr - 1, sh_arr)
            for _ in range(10):
                m = sh_arr > 15
                if not m.any():
                    break
                prod = np.where(m, prod >> 1, prod)
                sh_arr = np.where(m, sh_arr - 1, sh_arr)
            prod = np.clip(prod, 1, 255)
            q = (mag * prod) >> sh_arr
        else:
            if sc_arr.size == 1:
                q = (mag * int(sc_arr[0])) >> sh
            else:
                q = (mag * sc_arr[None, :]) >> sh
        val = np.where(neg, -q, q)
        return np.clip(val + b[None, :], -127, 127)

    B, T = x_np.shape
    if use_h_init and h_init_np is not None:
        slots = np.array([sub_tok_slot(int(t)) for t in x_np[:, 0]], dtype=np.int32)
        h_list = [h_init_np[slots, l, :].copy() for l in range(vssm.L)]
    else:
        h_list = [np.zeros((B, vssm.D), dtype=np.int32) for _ in range(vssm.L)]

    total_nll = 0.0
    total_toks = 0
    e_prev1 = None
    e_prev2 = None

    for t in range(T):
        e_t = emb[x_np[:, t]]
        x = e_t.copy()
        if use_conv:
            if e_prev1 is not None:
                x = np.clip(x + _np_mul_i8_q7(cw1[None, :], e_prev1), -127, 127)
            if e_prev2 is not None:
                x = np.clip(x + _np_mul_i8_q7(cw2[None, :], e_prev2), -127, 127)
        e_prev2 = e_prev1
        e_prev1 = e_t

        if use_pos and col_emb_np is not None and row_emb_np is not None:
            x = np.clip(np.clip(x + col_emb_np[c_np[:, t]], -127, 127) + row_emb_np[r_np[:, t]], -127, 127)

        for l_idx, (wz, wh, uz, uh, wo, gates, ffns) in enumerate(layers_np):
            hl = h_list[l_idx]
            g_mg = inv_lut[np.minimum(255, np.abs(x).sum(axis=1) >> 5)] if use_prenorm else None  # type: ignore[index]
            pre_z = matvec_batch(*wz, x, g_mg)
            pre_h = matvec_batch(*wh, x, g_mg)
            if use_diag and uz is not None and uh is not None:
                pre_z = np.clip(pre_z + _np_mul_i8_q7(uz[None, :], hl), -127, 127)
                pre_h = np.clip(pre_h + _np_mul_i8_q7(uh[None, :], hl), -127, 127)
            z = sig_lut[(pre_z & 0xFF) ^ 0x80]
            ht = tan_lut[(pre_h & 0xFF) ^ 0x80]
            h_u = (hl & 0xFF) ^ 0x80
            ht_u = (ht & 0xFF) ^ 0x80
            h_new_u = ((255 - z) * h_u + z * ht_u + 128) >> 8
            raw = h_new_u ^ 0x80
            hl[:] = np.where(raw >= 128, raw - 256, raw)

            x = np.clip(x + matvec_batch(*wo, hl, None), -127, 127)
            for fi, (wup, wdn) in enumerate(ffns):
                g_ff = inv_lut[np.minimum(255, np.abs(x).sum(axis=1) >> 5)] if use_prenorm else None  # type: ignore[index]
                if use_glu and gates is not None:
                    gv = matvec_batch(*gates[fi], x, g_ff)
                    ga = act_lut[(gv & 0xFF) ^ 0x80] if use_act_lut else np.maximum(0, gv)  # type: ignore[index]
                    uv = matvec_batch(*wup, x, g_ff)
                    tmp = _np_mul_i8_q7(ga, uv)
                else:
                    uv = matvec_batch(*wup, x, g_ff)
                    tmp = act_lut[(uv & 0xFF) ^ 0x80] if use_act_lut else np.maximum(0, uv)  # type: ignore[index]
                x = np.clip(x + matvec_batch(*wdn, tmp, None), -127, 127)

        y_t = y_np[:, t]
        valid = y_t != -100
        if not valid.any():
            continue
        xv = x[valid]
        g_lm = inv_lut[np.minimum(255, np.abs(xv).sum(axis=1) >> 5)] if use_prenorm else None  # type: ignore[index]
        logits_i8 = matvec_batch(*lm_np, xv, g_lm)
        vals = logits_i8.astype(np.float64) / 16.0
        m_val = vals.max(axis=1, keepdims=True)
        log_z = m_val[:, 0] + np.log(np.exp(vals - m_val).sum(axis=1))
        targets = y_t[valid]
        total_nll += float((log_z - vals[np.arange(len(targets)), targets]).sum())
        total_toks += len(targets)

    return total_nll / max(1, total_toks)


def discrete_integer_polish_v4(
    vssm: VSSMModel,
    tr_seqs: Sequence[Sequence[int]],
    va2_seqs: Sequence[Sequence[int]],
    tok: TinyBPETokenizer,
    n_train_cal: int = 2000,
    seed: int = 1998,
) -> VSSMModel:
    """Coordinate-polish global bias shift, scales, and EMB_LUT in pure integer v4 math."""
    t0 = time.time()
    rng = np.random.default_rng(seed)
    cal_idx = rng.choice(len(tr_seqs), size=min(n_train_cal, len(tr_seqs)), replace=False)
    cal_seqs = [tr_seqs[i] for i in cal_idx]
    x_cal_t, y_cal_t = make_padded_tensors(cal_seqs)
    c_cal_t, r_cal_t = compute_col_row_tensors(x_cal_t, tok.tokens)
    x_va_t, y_va_t = make_padded_tensors(va2_seqs)
    c_va_t, r_va_t = compute_col_row_tensors(x_va_t, tok.tokens)

    x_cal, y_cal, c_cal, r_cal = x_cal_t.numpy(), y_cal_t.numpy(), c_cal_t.numpy(), r_cal_t.numpy()
    x_va, y_va, c_va, r_va = x_va_t.numpy(), y_va_t.numpy(), c_va_t.numpy(), r_va_t.numpy()

    best = copy.deepcopy(vssm)
    base_cal = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
    base_va = fast_batched_int_nll_v4(best, x_va, y_va, c_va, r_va)
    cur_cal = base_cal

    def rebuild_emb_and_hinit(m: VSSMModel) -> None:
        assert m.emb_lut is not None
        packed = m.lm_head.packed if (m.flags & FLAG_TIED_EMB_LM) else m.emb_packed
        assert packed is not None
        emb_new: List[List[int]] = []
        p = 0
        for _ in range(m.V):
            row: List[int] = []
            for _ in range(m.D // 2):
                b = packed[p]
                p += 1
                row.append(m.emb_lut[b & 0x0F])
                row.append(m.emb_lut[(b >> 4) & 0x0F])
            emb_new.append(row)
        m.emb = emb_new
        if (m.flags2 & FLAG2_H_INIT) and m.h_init_packed is not None:
            flat_h: List[List[int]] = []
            p = 0
            for _ in range(5 * m.L):
                row = []
                for _ in range(m.D // 2):
                    b = m.h_init_packed[p]
                    p += 1
                    row.append(m.emb_lut[b & 0x0F])
                    row.append(m.emb_lut[(b >> 4) & 0x0F])
                flat_h.append(row)
            m.h_init = [[flat_h[s * m.L + l] for l in range(m.L)] for s in range(5)]

    # 1. Global lm_head scale multiplier & bias shift
    if best.lm_head.row_scales is None:
        orig_sc = best.lm_head.scale_u8
        best_sc = orig_sc
        for delta in (-6, -4, -2, -1, 1, 2, 4, 6):
            best.lm_head.scale_u8 = max(1, min(255, orig_sc + delta))
            nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
            if nll < cur_cal - 1e-5:
                cur_cal = nll
                best_sc = best.lm_head.scale_u8
        best.lm_head.scale_u8 = best_sc
    else:
        orig_rs = list(best.lm_head.row_scales)
        best_mult = 1.0
        for mult in (0.94, 0.96, 0.98, 1.02, 1.04, 1.06):
            best.lm_head.row_scales = [max(1, min(255, int(round(s * mult)))) for s in orig_rs]
            nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
            if nll < cur_cal - 1e-5:
                cur_cal = nll
                best_mult = mult
        best.lm_head.row_scales = [max(1, min(255, int(round(s * best_mult)))) for s in orig_rs]

    orig_b = list(best.lm_head.bias)
    best_bshift = 0
    for bs in (-8, -5, -3, -2, -1, 1, 2, 3, 5, 8):
        best.lm_head.bias = [max(-127, min(127, b + bs)) for b in orig_b]
        nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
        if nll < cur_cal - 1e-5:
            cur_cal = nll
            best_bshift = bs
    best.lm_head.bias = [max(-127, min(127, b + best_bshift)) for b in orig_b]

    # 2. Polish each layer matrix's scale_u8 (±3)
    for lb in best.layers:
        mats = [lb.w_z, lb.w_h, lb.w_o]
        if lb.ffn_gates is not None:
            mats.extend(lb.ffn_gates)
        for u, d in lb.ffn_pairs:
            mats.extend([u, d])
        for mat in mats:
            if mat.row_scales is not None:
                continue
            orig = mat.scale_u8
            best_s = orig
            for delta in (-3, -2, -1, 1, 2, 3):
                mat.scale_u8 = max(1, min(255, orig + delta))
                nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
                if nll < cur_cal - 1e-5:
                    cur_cal = nll
                    best_s = mat.scale_u8
            mat.scale_u8 = best_s

    # 3. Polish EMB_LUT entries (respecting EMB_LUT[8] == EMB_LUT[0] when tied)
    if best.emb_lut is not None:
        indices = list(range(8)) + list(range(9, 16)) if (best.flags & FLAG_TIED_EMB_LM) else list(range(16))
        for k in indices:
            orig = best.emb_lut[k]
            best_v = orig
            for delta in (-4, -2, 2, 4):
                cand = max(-127, min(127, orig + delta))
                best.emb_lut[k] = cand
                if (best.flags & FLAG_TIED_EMB_LM) and k == 0:
                    best.emb_lut[8] = cand
                rebuild_emb_and_hinit(best)
                nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
                if nll < cur_cal - 1e-5:
                    cur_cal = nll
                    best_v = cand
            best.emb_lut[k] = best_v
            if (best.flags & FLAG_TIED_EMB_LM) and k == 0:
                best.emb_lut[8] = best_v
            rebuild_emb_and_hinit(best)

    new_va = fast_batched_int_nll_v4(best, x_va, y_va, c_va, r_va)
    print(
        f"  [v4 Int Polish] cal_nll {base_cal:.4f} -> {cur_cal:.4f} | "
        f"val_v2_nll {base_va:.4f} -> {new_va:.4f} ({time.time()-t0:.1f}s)",
        flush=True,
    )
    if new_va < base_va:
        _ = best.to_bytes()
        return best
    return vssm


def eval_and_record_v4(
    exp_key: str,
    exp_id: str,
    name: str,
    desc: str,
    model: VMUV4LM,
    tok: TinyBPETokenizer,
    train_v3_dict: Sequence[RedditItem],
    train_v4: Sequence[RedditItem],
    tr_seqs: Sequence[Sequence[int]],
    va2_seqs: Sequence[Sequence[int]],
    te_seqs: Sequence[Sequence[int]],
    x_va3: torch.Tensor,
    y_va3: torch.Tensor,
    c_va3: torch.Tensor,
    r_va3: torch.Tensor,
    val3_chars: int,
    x_va2: torch.Tensor,
    y_va2: torch.Tensor,
    c_va2: torch.Tensor,
    r_va2: torch.Tensor,
    val2_chars: int,
    x_te: torch.Tensor,
    y_te: torch.Tensor,
    c_te: torch.Tensor,
    r_te: torch.Tensor,
    test_chars: int,
    train_seconds: float,
    save_to_experiments: bool = False,
) -> Tuple[VSSMModel, Dict[str, object]]:
    device = get_device()
    val3_py = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, device)
    val2_py = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, device)
    te_py = eval_bpc_pytorch_v4(model, x_te, y_te, c_te, r_te, test_chars, device)

    vssm = export_v4_model(model, tok)
    te_int_pre = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    print(f"  Pre-polish int test BPC = {te_int_pre['bpc']:.4f} (PyT = {te_py['bpc']:.4f})", flush=True)

    vssm = discrete_integer_polish_v4(vssm, tr_seqs, va2_seqs, tok, n_train_cal=800)
    te_int = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    audit_bal = audit_generations(vssm, train_v3_dict, n_per_sub=25, temp_mul=2)
    audit_calm = audit_generations(vssm, train_v3_dict, n_per_sub=25, temp_mul=4)

    params = model.count_params()
    wram_est = 500 if model.cfg.n_layers == 4 else 480
    rec: Dict[str, object] = {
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
        "flags": f"0x{vssm.flags:02X}",
        "flags2": f"0x{vssm.flags2:02X}",
        "int4_emb": True,
        "int4_lm_head": True,
        "tied_emb_lm": model.cfg.tied_emb_lm,
        "params": params["total_params"],
        "weights_bytes": vssm.total_bytes,
        "crc16": f"0x{vssm.crc16:04X}",
        "wram_bytes": wram_est,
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
        "samples_4_bal": sample_four_subreddits(vssm, temp_mul=2),
        "samples_4_calm": sample_four_subreddits(vssm, temp_mul=4),
        "samples_20_bal": audit_bal["samples_by_subreddit"],
    }
    if save_to_experiments:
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
    parser.add_argument("--candidates", type=str, default="a1_l3_v448_all_int4_f2,a2_l3_v448_all_int4_f2_perrow,a3_l3_v512_i4mg_ternf3,a4_l3_v512_i4mg_ternglu2,a5_l3_v512_i4mg_i4up_terndn_f2,a6_l4_v448_all_int4_f1,a7_l4_v448_i4mg_ternf2")
    parser.add_argument("--epochs", type=int, default=24)
    parser.add_argument("--lr", type=float, default=0.012)
    parser.add_argument("--seed", type=int, default=1998)
    parser.add_argument("--final-export", action="store_true", help="Export final winning v4.0 artifacts to ssm_weights.bin / tokenizer.json / golden_tests.json / experiments.json")
    parser.add_argument("--exp-key", type=str, default="v40_final")
    parser.add_argument("--exp-id", type=str, default="v4.0")
    args = parser.parse_args()

    train_v3_dict, _, _ = load_v3_corpus(seed=1998)
    train_v4, val_v3, val_v2, test_bench = load_v4_corpus(seed=1998)
    val3_chars = sum(len(x.text) for x in val_v3)
    val2_chars = sum(len(x.text) for x in val_v2)
    test_chars = sum(len(x.text) for x in test_bench)

    # Lazy-load per-vocab datasets & KD caches
    vocab_bundles: Dict[int, Dict[str, object]] = {}

    def get_bundle(V: int) -> Dict[str, object]:
        if V in vocab_bundles:
            return vocab_bundles[V]
        tok = TinyBPETokenizer.load(OUT_DIR / f"tokenizer_v4_{V}.json")
        kd = torch.load(OUT_DIR / f"kd_cache_v4_{V}.pt", map_location="cpu")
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
        bundle = {
            "tok": tok, "kd": kd,
            "tr_seqs": tr_seqs, "va3_seqs": va3_seqs, "va2_seqs": va2_seqs, "te_seqs": te_seqs,
            "x_tr": x_tr, "y_tr": y_tr, "c_tr": c_tr, "r_tr": r_tr,
            "x_va3": x_va3, "y_va3": y_va3, "c_va3": c_va3, "r_va3": r_va3,
            "x_va2": x_va2, "y_va2": y_va2, "c_va2": c_va2, "r_va2": r_va2,
            "x_te": x_te, "y_te": y_te, "c_te": c_te, "r_te": r_te,
        }
        vocab_bundles[V] = bundle
        return bundle

    ablation_path = OUT_DIR / "v4_ablations.json"
    ablations = json.loads(ablation_path.read_text()) if ablation_path.exists() else {}

    cand_names = [s.strip() for s in args.candidates.split(",") if s.strip()]
    for cname in cand_names:
        cfg = V4_CANDIDATES[cname]
        b = get_bundle(cfg.vocab_size)
        tok: TinyBPETokenizer = b["tok"]  # type: ignore[assignment]
        print(
            f"\n=== VSSM v4 Candidate: {cname} (L={cfg.n_layers}, V={cfg.vocab_size}, n_ffn={cfg.n_ffn}, "
            f"est_flash={cfg.estimate_flash_bytes():,} B, flags=0x{cfg.flags:02X}, flags2=0x{cfg.flags2:02X}) ===",
            flush=True,
        )
        m = VMUV4LM(cfg)
        fp32_ep = 4 if args.epochs >= 40 else 3
        ramp_ep = 6 if args.epochs >= 40 else 4
        m, _, _, sec = train_v4_model(
            m, train_v4,
            b["x_tr"], b["y_tr"], b["c_tr"], b["r_tr"], b["kd"],  # type: ignore[arg-type]
            b["x_va3"], b["y_va3"], b["c_va3"], b["r_va3"], val3_chars,  # type: ignore[arg-type]
            b["x_va2"], b["y_va2"], b["c_va2"], b["r_va2"], val2_chars,  # type: ignore[arg-type]
            epochs=args.epochs, fp32_warmup_ep=fp32_ep, soft_ramp_ep=ramp_ep,
            lr=args.lr, seed=args.seed,
        )
        torch.save(m.state_dict(), OUT_DIR / f"student_{cname}.pt")
        vssm, rec = eval_and_record_v4(
            args.exp_key if args.final_export else cname,
            args.exp_id if args.final_export else cname,
            f"VSSM v4 ({cname})",
            f"VSSM v4 candidate {cname}: L={cfg.n_layers}, V={cfg.vocab_size}, n_ffn={cfg.n_ffn}, flags=0x{cfg.flags:02X}, flags2=0x{cfg.flags2:02X}",
            m, tok, train_v3_dict, train_v4,
            b["tr_seqs"], b["va2_seqs"], b["te_seqs"],  # type: ignore[arg-type]
            b["x_va3"], b["y_va3"], b["c_va3"], b["r_va3"], val3_chars,  # type: ignore[arg-type]
            b["x_va2"], b["y_va2"], b["c_va2"], b["r_va2"], val2_chars,  # type: ignore[arg-type]
            b["x_te"], b["y_te"], b["c_te"], b["r_te"], test_chars,  # type: ignore[arg-type]
            sec,
            save_to_experiments=args.final_export,
        )
        (OUT_DIR / f"ssm_weights_{cname}.bin").write_bytes(vssm.to_bytes())
        ablations[cname] = rec
        ablation_path.write_text(json.dumps(ablations, indent=2))

        if args.final_export:
            raw = vssm.to_bytes()
            (OUT_DIR / "ssm_weights.bin").write_bytes(raw)
            tok.save(OUT_DIR / "tokenizer.json")
            vssm_disk = VSSMModel.from_file(OUT_DIR / "ssm_weights.bin")
            assert vssm_disk.to_bytes() == raw
            golden = generate_golden_tests(vssm_disk, tok, test_bench)
            golden["spec_version"] = 4
            golden["model"]["ver"] = vssm_disk.ver
            golden["model"]["n_ffn"] = vssm_disk.n_ffn
            golden["model"]["flags"] = vssm_disk.flags
            golden["model"]["flags2"] = vssm_disk.flags2
            golden["model"]["decode_cfg"] = vssm_disk.decode_cfg
            (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2))
            (OUT_DIR / "train_metrics.json").write_text(json.dumps(rec, indent=2))
            print(
                f"\nEXPORTED FINAL VSSM v4.0: {OUT_DIR / 'ssm_weights.bin'} "
                f"({vssm_disk.total_bytes:,} B, CRC16=0x{vssm_disk.crc16:04X})",
                flush=True,
            )


if __name__ == "__main__":
    main()
