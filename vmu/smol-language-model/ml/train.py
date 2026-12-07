"""MPS QAT training, evaluation, and VSSM v2 export for `r/VMU` (512-byte SSM)."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import torch
import torch.nn.functional as F

from corpus import (
    AITA_ID,
    ANY_ID,
    ASKRED_ID,
    DADJOK_ID,
    ELI5_ID,
    MAX_CHARS,
    MAX_LINE_LEN,
    MAX_LINES,
    SUBREDDIT_LABELS,
    RedditItem,
    TinyBPETokenizer,
    build_reddit_corpus,
)
from model import SSMConfig, VMUMinGRULM
from ref_infer import (
    VMUIntegerEngine,
    VSSMModel,
    eval_integer_perplexity,
    export_pytorch_model,
)

OUT_DIR = Path(__file__).resolve().parent / "out"


def get_device() -> torch.device:
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def encode_items(items: Sequence[RedditItem], tok: TinyBPETokenizer) -> List[List[int]]:
    return [tok.encode(item.text, start_tok=item.sub_id, add_eos=True) for item in items]


def make_padded_tensors(seqs: Sequence[Sequence[int]]) -> Tuple[torch.Tensor, torch.Tensor]:
    max_len = max(len(s) for s in seqs) - 1
    N = len(seqs)
    x = torch.zeros((N, max_len), dtype=torch.long)
    y = torch.full((N, max_len), -100, dtype=torch.long)
    for i, s in enumerate(seqs):
        n = len(s) - 1
        x[i, :n] = torch.tensor(s[:-1], dtype=torch.long)
        y[i, :n] = torch.tensor(s[1:], dtype=torch.long)
    return x, y


@torch.no_grad()
def eval_pytorch_nll(
    model: VMUMinGRULM,
    x_all: torch.Tensor,
    y_all: torch.Tensor,
    device: torch.device,
    batch_size: int = 256,
) -> Dict[str, float]:
    model.eval()
    total_loss = 0.0
    total_toks = 0
    for i in range(0, x_all.size(0), batch_size):
        xb = x_all[i : i + batch_size].to(device)
        yb = y_all[i : i + batch_size].to(device)
        logits, _ = model(xb)
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), yb.reshape(-1), ignore_index=-100, reduction="sum")
        n_tok = int((yb != -100).sum().item())
        total_loss += float(loss.item())
        total_toks += n_tok
    avg_nll = total_loss / max(1, total_toks)
    return {"nll": avg_nll, "ppl": math.exp(avg_nll), "tokens": total_toks}


def build_english_vocab(items: Sequence[RedditItem]) -> set[str]:
    words: set[str] = set()
    for it in items:
        for w in it.text.replace("\n", " ").split():
            clean = w.strip(".,!?'\":-")
            if clean:
                words.add(clean)
    return words


def audit_generations(
    vssm: VSSMModel,
    train_items: Sequence[RedditItem],
    n_per_sub: int = 25,
    temp_mul: int = 2,
) -> Dict[str, object]:
    """Audit 100 unseen generations (25 per subreddit) for novelty, fluency, format & flavor."""
    eng = VMUIntegerEngine(vssm)
    train_set = {x.text for x in train_items}
    vocab_words = build_english_vocab(train_items)

    sub_ids = [ASKRED_ID, AITA_ID, ELI5_ID, DADJOK_ID]
    texts: List[str] = []
    per_sub_samples: Dict[str, List[str]] = {}
    novel = 0
    valid_fmt = 0
    total_words = 0
    known_words = 0
    aita_tagged = 0
    question_count = 0

    for sub_id in sub_ids:
        label = SUBREDDIT_LABELS[sub_id]
        sub_list: List[str] = []
        for i in range(n_per_sub):
            seed = (0x1998 + sub_id * 1009 + i * 7919) & 0xFFFF
            res = eng.generate(seed=seed, temp_mul=temp_mul, start_tok=sub_id, max_chars=MAX_CHARS, max_steps=48)
            text = str(res["text"]).strip()
            texts.append(text)
            sub_list.append(text)
            if text not in train_set:
                novel += 1
            lines = [l for l in text.split("\n") if l.strip()]
            if 1 <= len(lines) <= MAX_LINES and all(1 <= len(l) <= MAX_LINE_LEN for l in lines) and len(text) <= MAX_CHARS:
                valid_fmt += 1
            words = [w.strip(".,!?'\":-") for w in text.replace("\n", " ").split() if w.strip(".,!?'\":-")]
            for w in words:
                total_words += 1
                if w in vocab_words:
                    known_words += 1
            if sub_id == AITA_ID and (text.startswith("AITA") or text.startswith("WIBTA")):
                aita_tagged += 1
            if sub_id in (ASKRED_ID, ELI5_ID) and ("?" in text or text.startswith(("WHY", "HOW", "WHAT", "WHO", "WHEN", "WHERE", "DO ", "IS ", "ARE ", "CAN ", "REDDIT"))):
                question_count += 1
        per_sub_samples[label] = sub_list[:5]

    total = len(texts)
    return {
        "n_samples": total,
        "temp_mul": temp_mul,
        "novel_rate": novel / total,
        "unique_rate": len(set(texts)) / total,
        "valid_vmu_format_rate": valid_fmt / total,
        "known_word_rate": known_words / max(1, total_words),
        "aita_conditioning_rate": aita_tagged / n_per_sub,
        "ask_eli5_question_rate": question_count / (2 * n_per_sub),
        "samples_by_subreddit": per_sub_samples,
    }


def train_model(
    cfg: SSMConfig,
    train_seqs: Sequence[Sequence[int]],
    val_seqs: Sequence[Sequence[int]],
    test_seqs: Sequence[Sequence[int]],
    epochs: int = 45,
    fp32_warmup_epochs: int = 0,
    batch_size: int = 256,
    lr: float = 0.012,
    any_dropout: float = 0.15,
    seed: int = 1998,
    verbose: bool = True,
) -> Tuple[VMUMinGRULM, Dict[str, object]]:
    """Train a VSSM v2 MinGRU+BitNet1.58 LM on Apple Silicon MPS."""
    torch.manual_seed(seed)
    device = get_device()

    x_tr, y_tr = make_padded_tensors(train_seqs)
    x_va, y_va = make_padded_tensors(val_seqs)
    x_te, y_te = make_padded_tensors(test_seqs)

    target_mode = cfg.quant_mode
    init_mode = "fp32" if (target_mode != "fp32" and fp32_warmup_epochs > 0) else target_mode
    run_cfg = SSMConfig(
        n_layers=cfg.n_layers,
        d_model=cfg.d_model,
        d_ff=cfg.d_ff,
        vocab_size=cfg.vocab_size,
        tok_bytes=cfg.tok_bytes,
        top_k=cfg.top_k,
        quant_mode=init_mode,
    )
    model = VMUMinGRULM(run_cfg).to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=lr * 0.005)

    best_val_nll = float("inf")
    best_state = None
    history = []
    t0 = time.time()

    N = x_tr.size(0)
    for ep in range(1, epochs + 1):
        if target_mode != "fp32" and fp32_warmup_epochs > 0 and ep == fp32_warmup_epochs + 1:
            model.set_quant_mode(target_mode)
            best_val_nll = float("inf")
            best_state = None
            optimizer = torch.optim.AdamW(model.parameters(), lr=lr * 0.75, weight_decay=1e-5)
            rem = max(1, epochs - fp32_warmup_epochs)
            scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=rem, eta_min=lr * 0.005)
            if verbose:
                print(f"  [Epoch {ep}] Switched to QAT mode: {target_mode}")

        model.train()
        perm = torch.randperm(N)
        ep_loss = 0.0
        ep_toks = 0
        for i in range(0, N, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].clone()
            if any_dropout > 0.0:
                drop_mask = torch.rand(xb.size(0)) < any_dropout
                xb[drop_mask, 0] = ANY_ID
            xb = xb.to(device)
            yb = y_tr[idx].to(device)

            optimizer.zero_grad(set_to_none=True)
            logits, _ = model(xb)
            loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), yb.reshape(-1), ignore_index=-100)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            nt = int((yb != -100).sum().item())
            ep_loss += float(loss.item()) * nt
            ep_toks += nt

        scheduler.step()
        tr_nll = ep_loss / max(1, ep_toks)
        val_m = eval_pytorch_nll(model, x_va, y_va, device)

        in_target_phase = model.cfg.quant_mode == target_mode
        if in_target_phase and val_m["nll"] < best_val_nll:
            best_val_nll = val_m["nll"]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        history.append({"epoch": ep, "mode": model.cfg.quant_mode, "train_ppl": math.exp(tr_nll), "val_ppl": val_m["ppl"]})
        if verbose and (ep == 1 or ep % 5 == 0 or ep == epochs):
            print(
                f"  ep {ep:02d}/{epochs} [{model.cfg.quant_mode:7s}] "
                f"train_ppl={math.exp(tr_nll):.3f}  val_ppl={val_m['ppl']:.3f}  "
                f"({time.time() - t0:.1f}s)"
            )

    if best_state is not None:
        model.set_quant_mode(target_mode)
        model.load_state_dict({k: v.to(device) for k, v in best_state.items()})

    val_final = eval_pytorch_nll(model, x_va, y_va, device)
    test_final = eval_pytorch_nll(model, x_te, y_te, device)
    elapsed = time.time() - t0

    info = {
        "device": str(device),
        "config": {
            "ver": 2,
            "n_layers": cfg.n_layers,
            "d_model": cfg.d_model,
            "d_ff": cfg.d_ff,
            "vocab_size": cfg.vocab_size,
            "tok_bytes": cfg.tok_bytes,
            "top_k": cfg.top_k,
            "quant_mode": target_mode,
            "state_bytes": cfg.state_bytes,
            "bank1_bytes": cfg.bank1_bytes,
        },
        "params": model.count_params(),
        "train_seconds": round(elapsed, 2),
        "val_pytorch": val_final,
        "test_pytorch": test_final,
        "history": history,
    }
    return model, info


def generate_golden_tests(
    vssm: VSSMModel,
    tokenizer: TinyBPETokenizer,
    test_items: Sequence[RedditItem],
) -> Dict[str, object]:
    """Generate 10 bit-exact golden test vectors across all 4 subreddits & temp modes."""
    eng = VMUIntegerEngine(vssm)
    cases = []

    specs = [
        ("askred_1998", ASKRED_ID, 0x1998, 2, []),
        ("aita_1998", AITA_ID, 0x1998, 2, []),
        ("eli5_1998", ELI5_ID, 0x1998, 2, []),
        ("dadjok_1998", DADJOK_ID, 0x1998, 2, []),
        ("any_dc01", ANY_ID, 0xDC01, 2, []),
        ("aita_greedy", AITA_ID, 0xACE1, 0, []),
        ("askred_calm", ASKRED_ID, 0xCAFE, 4, []),
        ("dadjok_wild", DADJOK_ID, 0x0042, 1, []),
        ("zero_seed_fallback", AITA_ID, 0x0000, 2, []),
    ]
    for name, start_tok, seed, temp_mul, prompt in specs:
        res = eng.generate(
            seed=seed,
            temp_mul=temp_mul,
            start_tok=start_tok,
            max_chars=MAX_CHARS,
            max_steps=48,
            prompt_tokens=prompt,
            trace=True,
        )
        cases.append({"name": name, "subreddit": SUBREDDIT_LABELS[start_tok], "prompt_tokens": prompt, **res})

    # Held-out unseen prefix continuation from test set
    aita_test = next((x for x in test_items if x.sub_id == AITA_ID), test_items[0])
    first_line = aita_test.text.split("\n")[0] + "\n"
    ptoks = tokenizer.encode(first_line, start_tok=None, add_eos=False)
    res = eng.generate(
        seed=0x5EED,
        temp_mul=2,
        start_tok=aita_test.sub_id,
        max_chars=MAX_CHARS,
        max_steps=48,
        prompt_tokens=ptoks,
        trace=True,
    )
    cases.append(
        {
            "name": "unseen_prefix_aita",
            "subreddit": SUBREDDIT_LABELS[aita_test.sub_id],
            "prompt_text": first_line,
            "prompt_tokens": ptoks,
            **res,
        }
    )

    return {
        "spec_version": 2,
        "model": {
            "ver": vssm.ver,
            "L": vssm.L,
            "D": vssm.D,
            "D_ff": vssm.D_ff,
            "V": vssm.V,
            "tok_bytes": vssm.tok_bytes,
            "top_k": vssm.top_k,
            "total_bytes": vssm.total_bytes,
            "crc16": f"0x{vssm.crc16:04X}",
            "state_bytes": vssm.L * vssm.D,
        },
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layers", type=int, default=3)
    parser.add_argument("--d-model", type=int, default=64)
    parser.add_argument("--d-ff", type=int, default=48)
    parser.add_argument("--epochs", type=int, default=45)
    parser.add_argument("--warmup-epochs", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--lr", type=float, default=0.012)
    parser.add_argument("--seed", type=int, default=1998)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Loading real human-written HuggingFace Reddit corpus (r/ASKRED, r/AITA, r/ELI5, r/DADJOK)...")
    train_items, val_items, test_items = build_reddit_corpus(seed=args.seed)
    print(f"Splits: train={len(train_items):,}, val={len(val_items):,}, test={len(test_items):,}")

    print("Training 255-token BPE tokenizer (<=6 bytes/tok)...")
    tokenizer = TinyBPETokenizer.train([x.text for x in train_items])
    tokenizer.save(OUT_DIR / "tokenizer.json")

    train_seqs = encode_items(train_items, tokenizer)
    val_seqs = encode_items(val_items, tokenizer)
    test_seqs = encode_items(test_items, tokenizer)

    cfg = SSMConfig(
        n_layers=args.layers,
        d_model=args.d_model,
        d_ff=args.d_ff,
        vocab_size=255,
        tok_bytes=6,
        top_k=12,
        quant_mode="ternary",
    )
    print(
        f"Training VSSM v2 (`r/VMU`): L={cfg.n_layers}, D={cfg.d_model}, D_ff={cfg.d_ff}, V={cfg.vocab_size}, "
        f"state={cfg.state_bytes}B, Bank1={cfg.bank1_bytes}B on {get_device()}..."
    )
    model, info = train_model(
        cfg,
        train_seqs,
        val_seqs,
        test_seqs,
        epochs=args.epochs,
        fp32_warmup_epochs=args.warmup_epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        seed=args.seed,
    )

    print("Exporting bit-exact VSSM v2 ssm_weights.bin...")
    vssm = export_pytorch_model(model, tokenizer)
    raw = vssm.to_bytes()
    bin_path = OUT_DIR / "ssm_weights.bin"
    bin_path.write_bytes(raw)
    vssm_disk = VSSMModel.from_file(bin_path)

    print("Evaluating bit-exact pure-integer LC8670 engine on held-out test set...")
    int_test = eval_integer_perplexity(vssm_disk, test_seqs)
    print(
        f"  PyTorch QAT test PPL = {info['test_pytorch']['ppl']:.3f} | "
        f"Bit-exact Integer LC8670 test PPL = {int_test['ppl']:.3f}"
    )

    print("Auditing 100 unseen-seed generations across all 4 subreddits (temp_mul=2)...")
    audit = audit_generations(vssm_disk, train_items, n_per_sub=25, temp_mul=2)
    print(
        f"  novel={audit['novel_rate']*100:.1f}%, unique={audit['unique_rate']*100:.1f}%, "
        f"valid_vmu_fmt={audit['valid_vmu_format_rate']*100:.1f}%, "
        f"known_words={audit['known_word_rate']*100:.1f}%, "
        f"aita_cond={audit['aita_conditioning_rate']*100:.1f}%, "
        f"ask_eli5_q={audit['ask_eli5_question_rate']*100:.1f}%"
    )

    golden = generate_golden_tests(vssm_disk, tokenizer, test_items)
    (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2))

    zero_w = 0
    total_w = 0
    for lb in vssm_disk.layers:
        for mat in (lb.w_z, lb.w_h, lb.w_o, lb.w_up, lb.w_dn):
            for row in mat.rows:
                total_w += len(row)
                zero_w += sum(1 for v in row if v == 0)
    for row in vssm_disk.lm_head.rows:
        total_w += len(row)
        zero_w += sum(1 for v in row if v == 0)

    metrics = {
        **info,
        "corpus": {
            "type": "real_human_reddit_titles_huggingface",
            "sources": [
                "derek-thomas/dataset-creator-askreddit",
                "OsamaBsher/AITA-Reddit-Dataset",
                "sentence-transformers/eli5",
                "shuttie/reddit-dadjokes",
            ],
            "train_count": len(train_items),
            "val_count": len(val_items),
            "test_count": len(test_items),
        },
        "binary": {
            "path": "vmu-ssm-512b/ml/out/ssm_weights.bin",
            "ver": vssm_disk.ver,
            "total_bytes": vssm_disk.total_bytes,
            "crc16": f"0x{vssm_disk.crc16:04X}",
            "ternary_weights": total_w,
            "ternary_zero_sparsity": round(zero_w / max(1, total_w), 4),
        },
        "test_integer_exact": int_test,
        "generation_audit": audit,
    }
    (OUT_DIR / "train_metrics.json").write_text(json.dumps(metrics, indent=2))

    print(f"\nExported {bin_path} ({vssm_disk.total_bytes:,} bytes, CRC16=0x{vssm_disk.crc16:04X}, zero_sparsity={zero_w/total_w*100:.1f}%)")
    print("\n=== 20 Fresh Unseen `r/VMU` Samples (5 per subreddit, temp_mul=2, pure-integer LC8670 engine) ===")
    for sub_label, samples in audit["samples_by_subreddit"].items():
        print(f"\n[{sub_label}]")
        for idx, s in enumerate(samples, 1):
            print(f"  {idx}. " + s.replace("\n", " / "))


if __name__ == "__main__":
    main()
