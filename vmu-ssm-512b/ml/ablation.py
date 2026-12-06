"""State-size (64B/96B/128B/192B) and quantization (FP32/INT8/1.58-bit) ablation
on the real human-written HuggingFace Reddit titles corpus (`r/VMU` VSSM v2).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List

from corpus import TinyBPETokenizer, build_reddit_corpus
from model import SSMConfig
from ref_infer import eval_integer_perplexity, export_pytorch_model
from train import audit_generations, encode_items, train_model

OUT_DIR = Path(__file__).resolve().parent / "out"


def run_ablation(epochs: int = 18, seed: int = 1998) -> Dict[str, object]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    train_items, val_items, test_items = build_reddit_corpus(seed=seed)
    tok_path = OUT_DIR / "tokenizer.json"
    tok = TinyBPETokenizer.load(tok_path) if tok_path.exists() else TinyBPETokenizer.train([x.text for x in train_items])
    tr_seqs = encode_items(train_items, tok)
    va_seqs = encode_items(val_items, tok)
    te_seqs = encode_items(test_items, tok)

    # 1. State-size ablation across 64B -> 96B -> 128B -> 192B (all 1.58-bit Ternary QAT)
    state_configs = [
        ("64B_L1_D64", SSMConfig(n_layers=1, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="ternary")),
        ("96B_L2_D48", SSMConfig(n_layers=2, d_model=48, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="ternary")),
        ("128B_L2_D64", SSMConfig(n_layers=2, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="ternary")),
        ("192B_L3_D64", SSMConfig(n_layers=3, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="ternary")),
    ]

    # 2. Quantization ablation at 192B hidden state (L=3, D=64, D_ff=48)
    quant_configs = [
        ("192B_FP32", SSMConfig(n_layers=3, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="fp32")),
        ("192B_INT8", SSMConfig(n_layers=3, d_model=64, d_ff=48, vocab_size=255, tok_bytes=6, top_k=12, quant_mode="int8")),
    ]

    results: List[Dict[str, object]] = []
    t_start = time.time()

    for label, cfg in state_configs + quant_configs:
        print(f"\n=== Ablation: {label} (L={cfg.n_layers}, D={cfg.d_model}, D_ff={cfg.d_ff}, mode={cfg.quant_mode}, state={cfg.state_bytes}B) ===")
        run_lr = 0.012 if cfg.quant_mode == "ternary" else 0.004
        model, info = train_model(
            cfg,
            tr_seqs,
            va_seqs,
            te_seqs,
            epochs=epochs,
            fp32_warmup_epochs=0,
            batch_size=256,
            lr=run_lr,
            seed=seed,
            verbose=True,
        )

        row: Dict[str, object] = {
            "label": label,
            "n_layers": cfg.n_layers,
            "d_model": cfg.d_model,
            "d_ff": cfg.d_ff,
            "quant_mode": cfg.quant_mode,
            "state_bytes": cfg.state_bytes,
            "bank1_bytes": cfg.bank1_bytes,
            "total_params": info["params"]["total_params"],
            "ternary_weights": info["params"]["ternary_weights"],
            "val_ppl_pytorch": round(info["val_pytorch"]["ppl"], 4),
            "test_ppl_pytorch": round(info["test_pytorch"]["ppl"], 4),
            "train_seconds": info["train_seconds"],
        }

        if cfg.quant_mode == "ternary":
            vssm = export_pytorch_model(model, tok)
            int_eval = eval_integer_perplexity(vssm, te_seqs)
            audit = audit_generations(vssm, train_items, n_per_sub=15, temp_mul=2)
            row["rom_bytes"] = vssm.total_bytes
            row["test_ppl_integer_exact"] = round(int_eval["ppl"], 4)
            row["novel_rate"] = round(audit["novel_rate"], 4)
            row["unique_rate"] = round(audit["unique_rate"], 4)
            row["valid_vmu_format_rate"] = round(audit["valid_vmu_format_rate"], 4)
            row["known_word_rate"] = round(audit["known_word_rate"], 4)
            row["aita_conditioning_rate"] = round(audit["aita_conditioning_rate"], 4)
            row["ask_eli5_question_rate"] = round(audit["ask_eli5_question_rate"], 4)
            print(
                f"  -> Integer exact test PPL={int_eval['ppl']:.3f}, ROM={vssm.total_bytes:,}B, "
                f"novel={audit['novel_rate']*100:.1f}%, valid_fmt={audit['valid_vmu_format_rate']*100:.1f}%, "
                f"known_words={audit['known_word_rate']*100:.1f}%, aita_cond={audit['aita_conditioning_rate']*100:.1f}%"
            )
        else:
            p = info["params"]
            b_per_w = 4 if cfg.quant_mode == "fp32" else 1
            row["theoretical_rom_bytes"] = p["total_params"] * b_per_w + 2330
            row["test_ppl_integer_exact"] = None

        results.append(row)

    payload = {
        "corpus": "real_human_reddit_titles_huggingface",
        "train_examples": len(train_items),
        "val_examples": len(val_items),
        "test_examples": len(test_items),
        "epochs": epochs,
        "total_seconds": round(time.time() - t_start, 2),
        "runs": results,
    }
    out_path = OUT_DIR / "ablation_results.json"
    out_path.write_text(json.dumps(payload, indent=2))
    print(f"\nSaved ablation results to {out_path}")
    print("\nSummary Table:")
    print(f"{'Label':<14} {'State':>6} {'Mode':<8} {'Params':>7} {'ROM B':>8} {'PyT PPL':>8} {'Int PPL':>8} {'Words%':>7} {'AITA%':>6}")
    for r in results:
        rom_b = r.get("rom_bytes") or r.get("theoretical_rom_bytes")
        int_p = f"{r['test_ppl_integer_exact']:.3f}" if r["test_ppl_integer_exact"] is not None else "   n/a"
        w_p = f"{r['known_word_rate']*100:6.1f}" if "known_word_rate" in r else "   n/a"
        a_p = f"{r['aita_conditioning_rate']*100:5.1f}" if "aita_conditioning_rate" in r else "  n/a"
        print(
            f"{r['label']:<14} {r['state_bytes']:>5}B {r['quant_mode']:<8} "
            f"{r['total_params']:>7,} {rom_b:>8,} {r['test_ppl_pytorch']:>8.3f} {int_p:>8} {w_p:>7} {a_p:>6}"
        )
    return payload


if __name__ == "__main__":
    run_ablation()
