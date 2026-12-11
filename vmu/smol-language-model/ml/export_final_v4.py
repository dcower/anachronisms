"""Final VSSM v4.0 export, 2-pass discrete integer polish, decode_cfg=0x03, golden tests & metrics."""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np
import torch

from corpus import (
    AITA_ID,
    ASKRED_ID,
    DADJOK_ID,
    ELI5_ID,
    SUBREDDIT_LABELS,
    TinyBPETokenizer,
    load_v3_corpus,
    load_v4_corpus,
)
from hillclimb_v3 import OUT_DIR, sample_four_subreddits, save_experiment
from model_v4 import VMUV4LM, compute_col_row_tensors
from ref_infer import (
    FLAG2_H_INIT,
    FLAG2_POS_EMB,
    FLAG_TIED_EMB_LM,
    VMUIntegerEngine,
    VSSMModel,
    eval_integer_perplexity,
    export_v4_model,
)
from train import audit_generations, encode_items, generate_golden_tests, get_device, make_padded_tensors
from train_v4 import V4_CANDIDATES, eval_bpc_pytorch_v4, fast_batched_int_nll_v4


def deep_discrete_polish_v4(
    vssm: VSSMModel,
    tr_seqs: Sequence[Sequence[int]],
    va2_seqs: Sequence[Sequence[int]],
    tok: TinyBPETokenizer,
    n_train_cal: int = 1200,
    passes: int = 2,
    seed: int = 1998,
) -> VSSMModel:
    """2-pass pure-integer coordinate descent strictly calibrated on train subset, verified on val_v2."""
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

    def rebuild_emb(m: VSSMModel) -> None:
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

    def rebuild_pos(m: VSSMModel) -> None:
        if not (m.flags2 & FLAG2_POS_EMB) or m.pos_lut is None:
            return
        assert m.col_emb_packed is not None and m.row_emb_packed is not None
        def unpack(pk: bytes, nr: int) -> List[List[int]]:
            out: List[List[int]] = []
            p = 0
            for _ in range(nr):
                row: List[int] = []
                for _ in range(m.D // 2):
                    b = pk[p]
                    p += 1
                    row.append(m.pos_lut[b & 0x0F])
                    row.append(m.pos_lut[(b >> 4) & 0x0F])
                out.append(row)
            return out
        m.col_emb = unpack(m.col_emb_packed, 12)
        m.row_emb = unpack(m.row_emb_packed, 4)

    for p_idx in range(passes):
        # 1. lm_head scale multiplier + global bias shift
        if best.lm_head.row_scales is not None:
            orig_rs = list(best.lm_head.row_scales)
            best_mult = 1.0
            for mult in (0.95, 0.97, 0.985, 0.992, 1.008, 1.015, 1.03, 1.05):
                best.lm_head.row_scales = [max(1, min(255, int(round(s * mult)))) for s in orig_rs]
                nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
                if nll < cur_cal - 1e-5:
                    cur_cal = nll
                    best_mult = mult
            best.lm_head.row_scales = [max(1, min(255, int(round(s * best_mult)))) for s in orig_rs]

        orig_b = list(best.lm_head.bias)
        best_bs = 0
        for bs in (-6, -4, -2, -1, 1, 2, 4, 6):
            best.lm_head.bias = [max(-127, min(127, b + bs)) for b in orig_b]
            nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
            if nll < cur_cal - 1e-5:
                cur_cal = nll
                best_bs = bs
        best.lm_head.bias = [max(-127, min(127, b + best_bs)) for b in orig_b]

        # 2. Layer matrix scale_u8 (±3)
        for lb in best.layers:
            mats = [lb.w_z, lb.w_h, lb.w_o]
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

        # 3. EMB_LUT[16] (±3)
        if best.emb_lut is not None:
            indices = list(range(8)) + list(range(9, 16)) if (best.flags & FLAG_TIED_EMB_LM) else list(range(16))
            for k in indices:
                orig = best.emb_lut[k]
                best_v = orig
                for delta in (-3, -1, 1, 3):
                    cand = max(-127, min(127, orig + delta))
                    best.emb_lut[k] = cand
                    if (best.flags & FLAG_TIED_EMB_LM) and k == 0:
                        best.emb_lut[8] = cand
                    rebuild_emb(best)
                    nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
                    if nll < cur_cal - 1e-5:
                        cur_cal = nll
                        best_v = cand
                best.emb_lut[k] = best_v
                if (best.flags & FLAG_TIED_EMB_LM) and k == 0:
                    best.emb_lut[8] = best_v
                rebuild_emb(best)

        # 4. pos_lut[16] (±2) on pass 0
        if p_idx == 0 and best.pos_lut is not None:
            for k in range(16):
                orig = best.pos_lut[k]
                best_v = orig
                for delta in (-2, -1, 1, 2):
                    best.pos_lut[k] = max(-127, min(127, orig + delta))
                    rebuild_pos(best)
                    nll = fast_batched_int_nll_v4(best, x_cal, y_cal, c_cal, r_cal)
                    if nll < cur_cal - 1e-5:
                        cur_cal = nll
                        best_v = best.pos_lut[k]
                best.pos_lut[k] = best_v
                rebuild_pos(best)

        print(f"  [Deep Int Polish pass {p_idx+1}/{passes}] cal_nll={cur_cal:.4f} ({time.time()-t0:.1f}s)", flush=True)

    new_va = fast_batched_int_nll_v4(best, x_va, y_va, c_va, r_va)
    print(f"  [Deep Int Polish Final] cal_nll {base_cal:.4f} -> {cur_cal:.4f} | val_v2_nll {base_va:.4f} -> {new_va:.4f}", flush=True)
    if new_va < base_va:
        _ = best.to_bytes()
        return best
    return vssm


def main() -> None:
    cname = "a2_l3_v448_all_int4_f2_perrow"
    cfg = V4_CANDIDATES[cname]
    tok = TinyBPETokenizer.load(OUT_DIR / "tokenizer_v4_448.json")
    train_v3_dict, _, _ = load_v3_corpus(seed=1998)
    train_v4, val_v3, val_v2, test_bench = load_v4_corpus(seed=1998)

    val3_chars = sum(len(x.text) for x in val_v3)
    val2_chars = sum(len(x.text) for x in val_v2)
    test_chars = sum(len(x.text) for x in test_bench)

    tr_seqs = encode_items(train_v4, tok)
    va3_seqs = encode_items(val_v3, tok)
    va2_seqs = encode_items(val_v2, tok)
    te_seqs = encode_items(test_bench, tok)
    x_va3, y_va3 = make_padded_tensors(va3_seqs)
    x_va2, y_va2 = make_padded_tensors(va2_seqs)
    x_te, y_te = make_padded_tensors(te_seqs)
    c_va3, r_va3 = compute_col_row_tensors(x_va3, tok.tokens)
    c_va2, r_va2 = compute_col_row_tensors(x_va2, tok.tokens)
    c_te, r_te = compute_col_row_tensors(x_te, tok.tokens)

    dev = get_device()
    model = VMUV4LM(cfg).to(dev)
    ckpt = OUT_DIR / f"student_{cname}.pt"
    model.load_state_dict(torch.load(ckpt, map_location=dev))
    model.set_q_blend(1.0)
    model.eval()

    val3_py = eval_bpc_pytorch_v4(model, x_va3, y_va3, c_va3, r_va3, val3_chars, dev)
    val2_py = eval_bpc_pytorch_v4(model, x_va2, y_va2, c_va2, r_va2, val2_chars, dev)
    te_py = eval_bpc_pytorch_v4(model, x_te, y_te, c_te, r_te, test_chars, dev)

    vssm = export_v4_model(model, tok)
    pre_int = eval_integer_perplexity(vssm, te_seqs, total_chars=test_chars)
    print(f"Pre-polish: PyT test_bpc={te_py['bpc']:.4f} | Int test_bpc={pre_int['bpc']:.4f}", flush=True)

    vssm = deep_discrete_polish_v4(vssm, tr_seqs, va2_seqs, tok, n_train_cal=2400, passes=2)
    # Enable decode_cfg=0x03 (4x12 wrap guard + 4-tok rep penalty 24 ticks = 1.5 nats; raw logits untouched for BPC!)
    vssm.decode_cfg = 0x03
    raw = vssm.to_bytes()
    assert len(raw) == 59339 and len(raw) <= 59392, f"Unexpected size: {len(raw)}"

    # Write final shipped artifacts
    (OUT_DIR / "ssm_weights.bin").write_bytes(raw)
    tok.save(OUT_DIR / "tokenizer.json")
    vssm_disk = VSSMModel.from_file(OUT_DIR / "ssm_weights.bin")
    assert vssm_disk.to_bytes() == raw

    te_int = eval_integer_perplexity(vssm_disk, te_seqs, total_chars=test_chars)
    per_sub_int: Dict[str, float] = {}
    for sub in ("AITA", "ASKRED", "DADJOK", "ELI5"):
        sub_items = [x for x in test_bench if x.subreddit == sub]
        sr = eval_integer_perplexity(vssm_disk, encode_items(sub_items, tok), total_chars=sum(len(x.text) for x in sub_items))
        per_sub_int[sub] = round(sr["bpc"], 4)

    audit_bal = audit_generations(vssm_disk, train_v3_dict, n_per_sub=25, temp_mul=2)
    audit_calm = audit_generations(vssm_disk, train_v3_dict, n_per_sub=25, temp_mul=4)

    # Check train_seconds from v4_ablations.json if present
    train_sec = 0.0
    abl_p = OUT_DIR / "v4_ablations.json"
    if abl_p.exists():
        abl = json.loads(abl_p.read_text())
        if cname in abl:
            train_sec = float(abl[cname].get("train_seconds", 0.0))

    params = model.count_params()
    rec: Dict[str, object] = {
        "exp_id": "v4.0",
        "name": "v4.0 ALL-INT4 Weight-Tied SSM + Pre-Norm + SiLU4 + Conv + Diag + Pos (Shipped)",
        "description": (
            "VSSM v4.0 (L=3, D=64, D_ff=48, n_ffn=2, V=448 pruned-BPE Viterbi, 59,339 B <= $1800, 491 B peak WRAM, 0 B VTRBF): "
            "weight-tied INT4 Emb+LM w/ per-row lm_head scale_u8, ALL-INT4 MinGRU & FFN (|x|>>1), scale-folded L1 Pre-Norm, "
            "SiLU-4x ACT_LUT, k=3 Flash-fetched Layer-0 Conv, diagonal state feedback (u_z*h, u_h*h), CUR_COL/CUR_ROW pos emb, "
            "decode_cfg=0x03 (4x12 wrap guard + 4-tok rep penalty), Top-24 KD from 2x9.1M ensemble + EMA + discrete integer polish"
        ),
        "train_examples": len(train_v4),
        "vocab_size": cfg.vocab_size,
        "tok_bytes": cfg.tok_bytes,
        "n_layers": cfg.n_layers,
        "d_model": cfg.d_model,
        "d_ff": cfg.d_ff,
        "n_ffn": cfg.n_ffn,
        "flags": f"0x{vssm_disk.flags:02X}",
        "flags2": f"0x{vssm_disk.flags2:02X}",
        "decode_cfg": f"0x{vssm_disk.decode_cfg:02X}",
        "int4_emb": True,
        "int4_lm_head": True,
        "tied_emb_lm": True,
        "params": params["total_params"],
        "weights_bytes": vssm_disk.total_bytes,
        "crc16": f"0x{vssm_disk.crc16:04X}",
        "wram_bytes": 491,
        "state_bytes": cfg.state_bytes,
        "val_bpc_pytorch": round(val3_py["bpc"], 4),
        "val_v2_bpc_pytorch": round(val2_py["bpc"], 4),
        "test_bpc_pytorch": round(te_py["bpc"], 4),
        "test_bpc_int_exact": round(te_int["bpc"], 4),
        "test_ppl_pytorch": round(te_py["ppl"], 3),
        "test_ppl_int_exact": round(te_int["ppl"], 3),
        "per_subreddit_int_bpc": per_sub_int,
        "known_word_rate_bal": round(audit_bal["known_word_rate"], 4),
        "known_word_rate_calm": round(audit_calm["known_word_rate"], 4),
        "valid_vmu_format_rate_bal": round(audit_bal["valid_vmu_format_rate"], 4),
        "valid_vmu_format_rate_calm": round(audit_calm["valid_vmu_format_rate"], 4),
        "novel_rate_bal": round(audit_bal["novel_rate"], 4),
        "unique_rate_bal": round(audit_bal["unique_rate"], 4),
        "aita_cond_bal": round(audit_bal["aita_conditioning_rate"], 4),
        "ask_eli5_q_bal": round(audit_bal["ask_eli5_question_rate"], 4),
        "train_seconds": round(train_sec, 1),
        "emb_lut_i8": vssm_disk.emb_lut,
        "samples_4_bal": sample_four_subreddits(vssm_disk, temp_mul=2),
        "samples_4_calm": sample_four_subreddits(vssm_disk, temp_mul=4),
        "samples_20_bal": audit_bal["samples_by_subreddit"],
    }
    save_experiment("v40_final", rec)

    golden = generate_golden_tests(vssm_disk, tok, test_bench)
    golden["spec_version"] = 4
    golden["model"].update(
        {
            "ver": vssm_disk.ver,
            "n_ffn": vssm_disk.n_ffn,
            "flags": vssm_disk.flags,
            "flags2": vssm_disk.flags2,
            "decode_cfg": vssm_disk.decode_cfg,
        }
    )
    (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2))
    (OUT_DIR / "train_metrics.json").write_text(json.dumps(rec, indent=2))

    # Internal diagnostics
    eng = VMUIntegerEngine(vssm_disk)
    h_abs = [[], [], []]
    clip_lo = clip_hi = tot_lg = 0
    maxs, means = [], []
    for item in val_v2[:200]:
        eng.reset()
        ids = tok.encode(item.text, start_tok=item.sub_id)
        for t in ids[:-1]:
            lg = np.array(eng.forward_logits(t))
            for l in range(3):
                h_abs[l].append(np.mean(np.abs(eng.h[l])))
            maxs.append(lg.max())
            means.append(lg.mean())
            clip_lo += int((lg == -127).sum())
            clip_hi += int((lg == 127).sum())
            tot_lg += len(lg)

    print("\n============================================================")
    print(f"FINAL SHIPPED VSSM v4.0: {OUT_DIR / 'ssm_weights.bin'}")
    print(f"  Bytes:      {vssm_disk.total_bytes:,} B (<= 59,392 B at $1800) | CRC16: 0x{vssm_disk.crc16:04X}")
    print(f"  Params:     {params['total_params']:,} | flags=0x{vssm_disk.flags:02X} flags2=0x{vssm_disk.flags2:02X} decode_cfg=0x{vssm_disk.decode_cfg:02X}")
    print(f"  Val BPC:    val_v3={rec['val_bpc_pytorch']:.4f} | val_v2={rec['val_v2_bpc_pytorch']:.4f}")
    print(f"  Test BPC:   PyT={rec['test_bpc_pytorch']:.4f} | Int={rec['test_bpc_int_exact']:.4f} (PPL={rec['test_ppl_int_exact']:.3f})")
    print(f"  Per-sub:    {per_sub_int}")
    print(f"  Words:      BAL={rec['known_word_rate_bal']*100:.1f}% | CALM={rec['known_word_rate_calm']*100:.1f}%")
    print(f"  Format:     BAL={rec['valid_vmu_format_rate_bal']*100:.1f}% | CALM={rec['valid_vmu_format_rate_calm']*100:.1f}%")
    print(f"  Health:     |h|=[{np.mean(h_abs[0]):.1f}, {np.mean(h_abs[1]):.1f}, {np.mean(h_abs[2]):.1f}] | "
          f"logit max_p50={np.median(maxs):.1f} mean={np.mean(means):.1f} clip(-127/+127)={100*clip_lo/tot_lg:.2f}%/{100*clip_hi/tot_lg:.2f}%")
    print(f"  EMB_LUT:    {vssm_disk.emb_lut}")
    print("  20 BAL Samples:")
    for sub, slist in audit_bal["samples_by_subreddit"].items():
        print(f"    [{sub}]")
        for s in slist:
            print("      " + s.replace("\n", " / "))
    print("============================================================", flush=True)


if __name__ == "__main__":
    main()
