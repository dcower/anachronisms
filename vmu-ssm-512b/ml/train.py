"""MPS QAT training, evaluation, and VSSM v1 export for the 512-byte VMU SSM."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import torch
import torch.nn.functional as F

from corpus import BOS_ID, EOS_ID, MAX_LINE_LEN, THEMES, TinyBPETokenizer, build_corpus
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


def encode_dataset(texts: Sequence[str], tok: TinyBPETokenizer) -> List[List[int]]:
    return [tok.encode(t, add_bos=True, add_eos=True) for t in texts]


def make_padded_tensors(seqs: Sequence[Sequence[int]]) -> Tuple[torch.Tensor, torch.Tensor]:
    """Pack variable-length token sequences into (inputs [N, T], targets [N, T])."""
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


def build_corpus_word_sets() -> Tuple[set[str], Dict[str, set[str]]]:
    """Extract real words and per-theme keyword sets for fluency/coherence audits."""
    all_words: set[str] = set()
    theme_words: Dict[str, set[str]] = {}
    for t in THEMES:
        tw: set[str] = set()
        pools = (
            [t.tag]
            + t.adjs
            + t.nouns
            + t.verbs
            + t.pl_nouns
            + t.pl_verbs
            + t.places
            + t.closings
            + t.imperatives
            + ["SEE", "HEAR"]
        )
        for item in pools:
            for w in item.replace(":", "").replace("!", "").replace("?", "").split():
                all_words.add(w)
                if w not in {"THE", "IN", "ON", "AT", "BY", "OF", "A", "TO", "IS", "IT", "BE", "FOR", "YOUR", "NOW", "AND", "WITH", "OVER", "NEAR", "PAST", "FROM", "SEE", "HEAR"}:
                    tw.add(w)
        theme_words[t.name] = tw
    return all_words, theme_words


def audit_generations(
    vssm: VSSMModel,
    train_set: set[str],
    n_samples: int = 100,
    temp_mul: int = 2,
) -> Dict[str, object]:
    """Measure novelty, uniqueness, formatting, fluency, and theme coherence."""
    eng = VMUIntegerEngine(vssm)
    all_words, theme_words = build_corpus_word_sets()

    texts: List[str] = []
    novel = 0
    valid_fmt = 0
    total_words = 0
    known_words = 0
    theme_consistent = 0

    for i in range(n_samples):
        seed = 0x1001 + i * 7919
        res = eng.generate(seed=seed & 0xFFFF, temp_mul=temp_mul, max_chars=60, max_steps=60)
        text = str(res["text"]).strip()
        texts.append(text)
        if text not in train_set:
            novel += 1
        lines = [l for l in text.split("\n") if l.strip()]
        if 3 <= len(lines) <= 4 and all(1 <= len(l) <= MAX_LINE_LEN for l in lines) and len(text) <= 60:
            valid_fmt += 1

        words = [
            w.strip(".,!?'\":-")
            for w in text.replace("\n", " ").split()
            if w.strip(".,!?'\":-")
        ]
        for w in words:
            total_words += 1
            if w in all_words:
                known_words += 1

        # Theme coherence: check if >=2 distinct lines share words from the same theme
        best_line_hits = 0
        for tw in theme_words.values():
            line_hits = 0
            for l in lines:
                lw = {w.strip(".,!?'\":-") for w in l.split()}
                if lw & tw:
                    line_hits += 1
            if line_hits > best_line_hits:
                best_line_hits = line_hits
        if best_line_hits >= 2:
            theme_consistent += 1

    unique_cnt = len(set(texts))
    return {
        "n_samples": n_samples,
        "temp_mul": temp_mul,
        "novel_rate": novel / n_samples,
        "unique_rate": unique_cnt / n_samples,
        "valid_vmu_format_rate": valid_fmt / n_samples,
        "known_word_rate": known_words / max(1, total_words),
        "theme_coherence_rate": theme_consistent / n_samples,
        "sample_outputs": texts[:12],
    }


def train_model(
    cfg: SSMConfig,
    train_seqs: Sequence[Sequence[int]],
    val_seqs: Sequence[Sequence[int]],
    test_seqs: Sequence[Sequence[int]],
    epochs: int = 35,
    fp32_warmup_epochs: int = 10,
    batch_size: int = 128,
    lr: float = 4e-3,
    seed: int = 1998,
    verbose: bool = True,
) -> Tuple[VMUMinGRULM, Dict[str, object]]:
    """Train a VMUMinGRULM with optional FP32 warm-start + QAT on Apple MPS."""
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
            # Reset best tracker when entering QAT phase so best_state is always quantized
            best_val_nll = float("inf")
            best_state = None
            optimizer = torch.optim.AdamW(model.parameters(), lr=lr * 0.75, weight_decay=1e-5)
            rem = max(1, epochs - fp32_warmup_epochs)
            scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=rem, eta_min=lr * 0.03)
            if verbose:
                print(f"  [Epoch {ep}] Switched to QAT mode: {target_mode}")

        model.train()
        perm = torch.randperm(N)
        ep_loss = 0.0
        ep_toks = 0
        for i in range(0, N, batch_size):
            idx = perm[i : i + batch_size]
            xb = x_tr[idx].to(device)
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
        if verbose and (ep == 1 or ep % 5 == 0 or ep == epochs or ep == fp32_warmup_epochs + 1):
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
            "n_layers": cfg.n_layers,
            "d_model": cfg.d_model,
            "d_ff": cfg.d_ff,
            "vocab_size": cfg.vocab_size,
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
    test_texts: Sequence[str],
) -> Dict[str, object]:
    """Generate comprehensive bit-exact golden test vectors for LC8670 verification."""
    eng = VMUIntegerEngine(vssm)
    cases = []

    # 1. Greedy (temp_mul=0) + Balanced/Low/Wild across distinct seeds
    specs = [
        ("greedy_default", 0xACE1, 0, []),
        ("balanced_1998", 0x1998, 2, []),
        ("balanced_dc01", 0xDC01, 2, []),
        ("low_temp_cafe", 0xCAFE, 4, []),
        ("wild_temp_0042", 0x0042, 1, []),
        ("zero_seed_fallback", 0x0000, 2, []),
    ]
    for name, seed, temp_mul, prompt in specs:
        res = eng.generate(seed=seed, temp_mul=temp_mul, max_chars=60, max_steps=60, prompt_tokens=prompt, trace=True)
        cases.append({"name": name, "prompt_tokens": prompt, **res})

    # 2. Unseen held-out test-set first-line prefix continuations (proves genuine generalization!)
    for idx, sample in enumerate(test_texts[:2]):
        first_line = sample.split("\n")[0] + "\n"
        ptoks = tokenizer.encode(first_line, add_bos=False, add_eos=False)
        res = eng.generate(seed=0x5EED + idx, temp_mul=2, max_chars=60, max_steps=60, prompt_tokens=ptoks, trace=True)
        cases.append({"name": f"unseen_prefix_{idx}", "prompt_text": first_line, "prompt_tokens": ptoks, **res})

    return {
        "spec_version": 1,
        "model": {
            "L": vssm.L,
            "D": vssm.D,
            "D_ff": vssm.D_ff,
            "V": vssm.V,
            "total_bytes": vssm.total_bytes,
            "crc16": f"0x{vssm.crc16:04X}",
            "state_bytes": vssm.L * vssm.D,
        },
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layers", type=int, default=2)
    parser.add_argument("--d-model", type=int, default=48)
    parser.add_argument("--d-ff", type=int, default=48)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--warmup-epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=4e-3)
    parser.add_argument("--n-examples", type=int, default=12000)
    parser.add_argument("--seed", type=int, default=1998)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Building corpus ({args.n_examples} slips)...")
    train_texts, val_texts, test_texts = build_corpus(n_examples=args.n_examples, seed=args.seed)
    tokenizer = TinyBPETokenizer.train(train_texts)
    tokenizer.save(OUT_DIR / "tokenizer.json")

    train_seqs = encode_dataset(train_texts, tokenizer)
    val_seqs = encode_dataset(val_texts, tokenizer)
    test_seqs = encode_dataset(test_texts, tokenizer)

    cfg = SSMConfig(
        n_layers=args.layers,
        d_model=args.d_model,
        d_ff=args.d_ff,
        vocab_size=128,
        quant_mode="ternary",
    )
    print(
        f"Training VMU MinGRU-BitNet1.58: L={cfg.n_layers}, D={cfg.d_model}, D_ff={cfg.d_ff}, "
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

    print("Exporting bit-exact ssm_weights.bin...")
    vssm = export_pytorch_model(model, tokenizer)
    raw = vssm.to_bytes()
    bin_path = OUT_DIR / "ssm_weights.bin"
    bin_path.write_bytes(raw)
    # Reload from disk to verify CRC & round-trip
    vssm_disk = VSSMModel.from_file(bin_path)

    print("Evaluating bit-exact pure-integer LC8670 engine on held-out test set...")
    int_test = eval_integer_perplexity(vssm_disk, test_seqs)
    print(
        f"  PyTorch QAT test PPL = {info['test_pytorch']['ppl']:.3f} | "
        f"Bit-exact Integer LC8670 test PPL = {int_test['ppl']:.3f}"
    )

    print("Auditing 100 unseen-seed generations...")
    audit = audit_generations(vssm_disk, set(train_texts), n_samples=100, temp_mul=2)
    print(
        f"  novel={audit['novel_rate']*100:.1f}%, unique={audit['unique_rate']*100:.1f}%, "
        f"valid_vmu_fmt={audit['valid_vmu_format_rate']*100:.1f}%, "
        f"known_words={audit['known_word_rate']*100:.1f}%, "
        f"theme_coherence={audit['theme_coherence_rate']*100:.1f}%"
    )

    golden = generate_golden_tests(vssm_disk, tokenizer, test_texts)
    (OUT_DIR / "golden_tests.json").write_text(json.dumps(golden, indent=2))

    # Measure weight sparsity (how many ternary weights are 0 -> skipped on LC8670!)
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
        "binary": {
            "path": "vmu-ssm-512b/ml/out/ssm_weights.bin",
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
    print("\nSample VMU generations (temp_mul=2):")
    for idx, s in enumerate(audit["sample_outputs"][:6]):
        print(f"=== Sample {idx+1} ===")
        print(s)


if __name__ == "__main__":
    main()
