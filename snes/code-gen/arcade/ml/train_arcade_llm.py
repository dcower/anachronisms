"""QAT 1.58-Bit MinGRU Micro-Game Coder Trainer, Exporter & Evaluator (ARCD v1).

Trains a 3-layer pure-integer 1.58-bit MinGRU + ReLU FFN language model
(L=3, D=96, D_ff=96, V=86, M_out=80, 48,080 B single-bank ARCD v1 binary)
to write brand-new executable 60 FPS micro-game bytecode conditioned on genre
(<SHMUP>, <DODGER>, <CATCHER>, <ARENA>, <BREAKER>, <RUNNER>).

Every equation matches snes-ai-arcade/ml/SPEC.md and ref_arcade.py bit-for-bit.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw

from ref_arcade import (
    D_FF,
    D_MODEL,
    GENRE_NAMES,
    MAX_LEN,
    M_OUT,
    N_GENRES,
    N_LAYERS,
    VOCAB_SIZE,
    ARCDModel,
    ArcadeSim,
    LayerBlocks,
    TernaryBlock,
    build_exp_lut,
    build_palettes,
    build_sigmoid_lut,
    build_sin_lut,
    build_tanh_lut,
    check_bytecode_structure,
    compile_game,
    export_golden,
    generate_program,
    playtest_game,
    render_frame_rgb,
    smart_bot_pad,
)

ACT_SCALE = 127.0     # Q0.7 activations & hidden state in [-127, 127]
GATE_SCALE = 32.0     # Q2.5 pre-sigmoid / pre-tanh in [-127, 127]
LOGIT_SCALE = 16.0    # Q3.4 logits in [-127, 127]
PAD_TGT = -100


def ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def fake_quant_i8(x: torch.Tensor, scale: float) -> torch.Tensor:
    q = ste_round(torch.clamp(x * scale, -127.0, 127.0))
    return q / scale


class TernaryLinearQAT(nn.Module):
    """BitNet b1.58 ternary linear layer matching exact GSU-2 FMULT; ROL scaling."""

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

        mult_f = torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma.detach() * 32768.0), 1.0, 32767.0)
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
        mult_q15 = int(torch.clamp(torch.round((self.out_scale / self.in_scale) * eff_gamma * 32768.0), 1.0, 32767.0).item())
        bias_i8 = torch.round(torch.clamp(self.bias * self.out_scale, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return TernaryBlock(
            rows=self.out_features,
            cols=self.in_features,
            weights=w_t,
            bias=bias_i8,
            mult_q15=mult_q15,
        )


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

        o = self.w_o(h_seq, qat=qat)
        x = torch.clamp(x + o, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)

        u = F.relu(self.w_up(x, qat=qat))
        d = self.w_dn(u, qat=qat)
        x = torch.clamp(x + d, -1.0, 1.0)
        if qat:
            x = fake_quant_i8(x, ACT_SCALE)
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


class ArcadeMinGRULLM(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(VOCAB_SIZE, D_MODEL)
        nn.init.normal_(self.emb.weight, mean=0.0, std=0.25)
        self.layers = nn.ModuleList([MinGRULayerQAT(D_MODEL, D_FF) for _ in range(N_LAYERS)])
        self.lm_head = TernaryLinearQAT(D_MODEL, M_OUT, ACT_SCALE, LOGIT_SCALE)

    def forward(self, tokens: torch.Tensor, qat: bool = True) -> torch.Tensor:
        x = self.emb(tokens)
        x = fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)
        for lyr in self.layers:
            x = lyr(x, qat=qat)
        return self.lm_head(x, qat=qat)

    @torch.no_grad()
    def export_arcd(self, temp: float = 0.75) -> ARCDModel:
        emb_i8 = torch.round(torch.clamp(self.emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()
        return ARCDModel(
            sigmoid_lut=build_sigmoid_lut(),
            tanh_lut=build_tanh_lut(),
            exp_lut=build_exp_lut(temp=temp),
            sin_lut=build_sin_lut(),
            palettes=build_palettes(),
            emb=emb_i8,
            layers=[lyr.export_layer() for lyr in self.layers],
            lm_head=self.lm_head.export_block(),
        )


def load_corpus(path: Path) -> Tuple[torch.Tensor, torch.Tensor, set]:
    data = json.loads(path.read_text())
    xs: List[List[int]] = []
    ys: List[List[int]] = []
    prog_set = set()
    for rec in data["records"]:
        gid = int(rec["genre_id"])
        prog = list(rec["prog"])
        prog_set.add(tuple(prog))
        inp = [M_OUT + gid] + prog[:-1]
        tgt = list(prog)
        pad_n = MAX_LEN - len(inp)
        if pad_n > 0:
            inp = inp + [0] * pad_n
            tgt = tgt + [PAD_TGT] * pad_n
        xs.append(inp[:MAX_LEN])
        ys.append(tgt[:MAX_LEN])
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), prog_set


def evaluate_exported(
    model: ARCDModel,
    train_progs: set,
    n_per_genre: int = 20,
    seed_offset: int = 300,
) -> Tuple[Dict[str, object], List[List[Tuple[int, List[int]]]]]:
    total = 0
    valid_cnt = 0
    playable_cnt = 0
    novel_cnt = 0
    seen_gen = set()
    lens: List[int] = []
    per_genre: Dict[str, Dict[str, object]] = {}
    samples: List[List[Tuple[int, List[int]]]] = [[] for _ in range(N_GENRES)]

    for gid in range(N_GENRES):
        gv = gp = gn = 0
        g_seen = set()
        g_lens: List[int] = []
        g_reasons: Dict[str, int] = {}
        for k in range(n_per_genre):
            seed = seed_offset + k * 17 + gid * 41
            prog, _, _, _ = generate_program(model, gid, seed)
            total += 1
            lens.append(len(prog))
            g_lens.append(len(prog))
            seen_gen.add(tuple(prog))
            g_seen.add(tuple(prog))
            samples[gid].append((seed, prog))

            ok_s, s_reason = check_bytecode_structure(prog)
            if ok_s:
                valid_cnt += 1
                gv += 1

            ok_p, p_reason, _meta = playtest_game(prog, gid, seed, frames=180)
            if ok_p:
                playable_cnt += 1
                gp += 1
            else:
                g_reasons[p_reason] = g_reasons.get(p_reason, 0) + 1

            if tuple(prog) not in train_progs:
                novel_cnt += 1
                gn += 1

        per_genre[GENRE_NAMES[gid]] = {
            "valid_pct": round(100.0 * gv / n_per_genre, 2),
            "playable_pct": round(100.0 * gp / n_per_genre, 2),
            "novel_pct": round(100.0 * gn / n_per_genre, 2),
            "unique_pct": round(100.0 * len(g_seen) / n_per_genre, 2),
            "avg_len": round(sum(g_lens) / n_per_genre, 1),
            "fail_reasons": g_reasons,
        }

    summary = {
        "n_samples": total,
        "valid_pct": round(100.0 * valid_cnt / total, 2),
        "playable_pct": round(100.0 * playable_cnt / total, 2),
        "novel_pct": round(100.0 * novel_cnt / total, 2),
        "unique_prog_pct": round(100.0 * len(seen_gen) / total, 2),
        "avg_len": round(sum(lens) / total, 2),
        "per_genre": per_genre,
    }
    return summary, samples


def render_gallery_grid(
    model: ARCDModel,
    samples: List[List[Tuple[int, List[int]]]],
    out_path: Path,
    cols: int = 3,
) -> None:
    """Render 6x3 live mid-game action contact sheet across all 6 genres."""
    tile_w, tile_h = 256, 224
    pad = 8
    header_h = 20
    grid_w = cols * tile_w + (cols + 1) * pad
    grid_h = N_GENRES * (tile_h + header_h + pad) + pad
    canvas = Image.new("RGB", (grid_w, grid_h), (8, 10, 16))
    draw = ImageDraw.Draw(canvas)

    for gid in range(N_GENRES):
        y0 = pad + gid * (tile_h + header_h + pad)
        chosen: List[Tuple[int, List[int]]] = []
        seen_bg = set()
        seen_pal = set()
        for seed, prog in samples[gid]:
            ok, _, _ = playtest_game(prog, gid, seed, frames=180)
            cfg = compile_game(prog)
            if ok and cfg.bg not in seen_bg and cfg.pal not in seen_pal:
                seen_bg.add(cfg.bg)
                seen_pal.add(cfg.pal)
                chosen.append((seed, prog))
            if len(chosen) >= cols:
                break
        for seed, prog in samples[gid]:
            if len(chosen) >= cols:
                break
            if (seed, prog) not in chosen:
                chosen.append((seed, prog))

        for c in range(cols):
            x0 = pad + c * (tile_w + pad)
            seed, prog = chosen[c]
            cfg = compile_game(prog)
            sim = ArcadeSim(cfg, gid, seed, model.sin_lut)
            # Step 95 frames under smart bot so bullets, enemies & scoring are in full action!
            for _ in range(95):
                sim.step_frame(smart_bot_pad(sim))
                if sim.status != 0:
                    break
            img = render_frame_rgb(sim, model.palettes, gid)
            canvas.paste(img, (x0, y0 + header_h))
            n_ent = sum(1 for e in sim.ents if e.active)
            draw.text(
                (x0 + 2, y0 + 3),
                f"{GENRE_NAMES[gid]} s={seed} ({len(prog)}B ent={n_ent} sc={sim.score})",
                fill=(248, 212, 88),
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def select_golden_seeds(model: ARCDModel, train_progs: set) -> List[int]:
    """Pick clean, playtest-verified, novel, visually diverse showcase seeds for all 6 genres."""
    chosen: List[int] = []
    used_pals = set()
    used_bgs = set()
    for gid in range(N_GENRES):
        best_seed = 0
        for seed in range(96):
            prog, _, _, _ = generate_program(model, gid, seed)
            ok, _, meta = playtest_game(prog, gid, seed, frames=180)
            cfg = compile_game(prog)
            is_novel = tuple(prog) not in train_progs
            # For BREAKER, prefer classic SPAWN_GRID brick-breaker so the showcase looks unmistakable!
            genre_bonus_ok = (gid != 4) or (cfg.ent[0].spawn == 3)
            bg_ok = (cfg.bg not in used_bgs) or (seed > 48)
            pal_ok = (cfg.pal not in used_pals) or (seed > 48)
            if ok and is_novel and genre_bonus_ok and meta.get("max_ent_seen", 0) >= 3 and bg_ok and pal_ok:
                best_seed = seed
                used_pals.add(cfg.pal)
                used_bgs.add(cfg.bg)
                break
        chosen.append(best_seed)
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser(description="Train ARCD v1 1.58-bit MinGRU Micro-Game Coder")
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "out" / "corpus.json")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--brain-dir", type=Path, default=None)
    ap.add_argument("--warmup-epochs", type=int, default=8)
    ap.add_argument("--qat-epochs", type=int, default=22)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Device: {device} | Loading corpus: {args.corpus}")

    X_all, Y_all, _ = load_corpus(args.corpus)
    N = X_all.shape[0]
    perm = torch.randperm(N)
    n_val = max(600, N // 10)
    val_idx, tr_idx = perm[:n_val], perm[n_val:]
    X_tr, Y_tr = X_all[tr_idx], Y_all[tr_idx]
    X_va, Y_va = X_all[val_idx], Y_all[val_idx]
    train_prog_set = {
        tuple(Y_tr[i][Y_tr[i] != PAD_TGT].tolist())
        for i in range(X_tr.shape[0])
    }
    print(f"Dataset: total={N}, train={len(tr_idx)}, val={len(val_idx)}")

    net = ArcadeMinGRULLM().to(device)
    n_params = sum(p.numel() for p in net.parameters())
    print(f"Model: ArcadeMinGRULLM (L={N_LAYERS}, D={D_MODEL}, D_ff={D_FF}, V={VOCAB_SIZE}, M_out={M_OUT}, params={n_params:,})")

    total_epochs = args.warmup_epochs + args.qat_epochs
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_epochs, eta_min=1e-4)

    t0 = time.time()
    best_val_loss = float("inf")
    best_state = None
    fp32_val_loss = None

    for epoch in range(1, total_epochs + 1):
        qat = epoch > args.warmup_epochs
        if epoch == args.warmup_epochs + 1:
            print(f"--- Switching to 1.58-bit QAT at epoch {epoch} (FP32 val_loss={fp32_val_loss:.4f}) ---")
            for pg in opt.param_groups:
                pg["lr"] = args.lr * 0.65
            sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.qat_epochs, eta_min=8e-5)

        net.train()
        order = torch.randperm(X_tr.shape[0])
        tr_loss_sum = 0.0
        tr_batches = 0
        for start in range(0, X_tr.shape[0], args.batch_size):
            idx = order[start : start + args.batch_size]
            xb = X_tr[idx].to(device)
            yb = Y_tr[idx].to(device)
            logits = net(xb, qat=qat)
            loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            tr_loss_sum += float(loss.item())
            tr_batches += 1
        sched.step()

        net.eval()
        va_loss_sum = 0.0
        va_batches = 0
        with torch.no_grad():
            for start in range(0, X_va.shape[0], 256):
                xb = X_va[start : start + 256].to(device)
                yb = Y_va[start : start + 256].to(device)
                logits = net(xb, qat=qat)
                loss = F.cross_entropy(logits.reshape(-1, M_OUT), yb.reshape(-1), ignore_index=PAD_TGT)
                va_loss_sum += float(loss.item())
                va_batches += 1
        va_loss = va_loss_sum / max(1, va_batches)
        tr_loss = tr_loss_sum / max(1, tr_batches)
        if not qat:
            fp32_val_loss = va_loss
        elif va_loss < best_val_loss:
            best_val_loss = va_loss
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}

        if epoch in (1, 4, args.warmup_epochs, args.warmup_epochs + 1) or epoch % 4 == 0 or epoch == total_epochs:
            mode = "QAT " if qat else "FP32"
            elapsed = time.time() - t0
            print(
                f"[{mode}] ep {epoch:2d}/{total_epochs} | tr_loss={tr_loss:.4f} | "
                f"val_loss={va_loss:.4f} (ppl={math.exp(va_loss):.2f}) | {elapsed:.1f}s"
            )

    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()

    print("\n--- Pure-Integer Temperature Sweep (120 unseen seeds per temp) ---")
    best_temp = 0.75
    best_score = -1.0
    best_eval = None
    best_samples = None
    best_arcd = None

    for temp in (0.65, 0.75, 0.85, 0.95):
        arcd = net.export_arcd(temp=temp)
        raw = arcd.pack()
        reloaded = ARCDModel.unpack(raw)
        ev, samples = evaluate_exported(reloaded, train_prog_set, n_per_genre=20, seed_offset=300)
        score = ev["playable_pct"] * 3.0 + ev["valid_pct"] * 2.0 + ev["novel_pct"] * 1.0 + ev["unique_prog_pct"] * 0.5
        print(
            f"  T={temp:.2f} | valid={ev['valid_pct']:6.2f}% | playable={ev['playable_pct']:6.2f}% | "
            f"novel={ev['novel_pct']:6.2f}% | unique={ev['unique_prog_pct']:6.2f}% | avg_len={ev['avg_len']:.1f}"
        )
        if score > best_score:
            best_score = score
            best_temp = temp
            best_eval = ev
            best_samples = samples
            best_arcd = reloaded

    assert best_arcd is not None and best_eval is not None and best_samples is not None
    print(f"\nSelected T={best_temp:.2f}: {json.dumps(best_eval, indent=2)}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    golden_seeds = select_golden_seeds(best_arcd, train_prog_set)
    bin_path = args.out_dir / "arcade_llm.bin"
    manifest_path = args.out_dir / "golden_manifest.json"
    manifest = export_golden(best_arcd, bin_path, manifest_path, seeds=golden_seeds)

    gallery_path = args.out_dir / "arcade_gallery_grid.png"
    render_gallery_grid(best_arcd, best_samples, gallery_path, cols=3)
    if args.brain_dir is not None:
        args.brain_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gallery_path, args.brain_dir / "arcade_gallery_grid.png")

    metrics = {
        "spec": "ARCD v1",
        "total_bytes": manifest["total_bytes"],
        "crc16_hex": manifest["crc16_hex"],
        "n_params": n_params,
        "fp32_val_loss": round(float(fp32_val_loss or 0.0), 4),
        "qat_best_val_loss": round(float(best_val_loss), 4),
        "qat_best_ppl": round(math.exp(best_val_loss), 3),
        "selected_temp": best_temp,
        "train_seconds": round(time.time() - t0, 1),
        "golden_seeds": {GENRE_NAMES[i]: golden_seeds[i] for i in range(N_GENRES)},
        "eval_120": best_eval,
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"\nExported {bin_path} ({manifest['total_bytes']} B, CRC16={manifest['crc16_hex']})")
    print(f"Exported {manifest_path}")
    print(f"Exported {gallery_path}")
    for item in manifest["genres"]:
        f60, f120 = item["snap_f60"], item["snap_f120"]
        print(
            f"  GOLDEN {item['genre']:7s} s={item['seed']:2d} len={item['prog_len']:2d}B "
            f"play={item['playtest_ok']} f60(sc={f60['score']:2d} hp={f60['hp']} ent={f60['n_active_ent']:2d} crc=0x{f60['state_crc16']:04X}) "
            f"f120(sc={f120['score']:2d} hp={f120['hp']} ent={f120['n_active_ent']:2d} crc=0x{f120['state_crc16']:04X})"
        )


if __name__ == "__main__":
    main()
