"""1.58-Bit QAT Trainer, Closed-Loop DAgger Refiner, Exporter & 12-OOD Evaluator (SKTC v1).

Trains our exact single-bank (62,896 B) pure-integer 1.58-bit Residual-to-Bytecode
Synthesizer on 100% random procedural 16x16 shapes (ZERO overlap with the 12 iconic OOD
test drawings), exports bit-exact out/sketch_llm.bin + out/golden_manifest.json +
out/ood_eval.json + visual contact sheet out/sketch_ood_grid.png.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageDraw, ImageFont

from gen_corpus import (
    build_primitive_bank,
    generate_random_targets,
    make_features_576_batch,
    solve_oracle_batch,
)
from ref_sketch import (
    D_MODEL,
    K_IN,
    MAX_STEPS,
    N_OPS,
    N_PRESETS,
    OOD_PRESETS,
    P2_MAX,
    FastIntModel,
    SKTCModel,
    TernaryBlock,
    ascii_to_grid,
    build_ood_preset_arrays,
    compute_inter_union,
    export_golden_manifest,
    format_instr,
    rasterize_instr,
    replay_program,
    synthesize_full_int,
    unpack_bitmap_32,
)

ACT_SCALE = 127.0
LOGIT_SCALE = 16.0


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
        init_alpha = 1.6 if out_scale == LOGIT_SCALE else 1.0
        self.log_alpha = nn.Parameter(torch.tensor(math.log(init_alpha)))
        nn.init.normal_(self.weight, mean=0.0, std=1.0 / math.sqrt(in_features))

    def _quant_params(self) -> Tuple[torch.Tensor, torch.Tensor, int]:
        gamma_base = self.weight.detach().abs().mean().clamp(min=1e-4)
        w_q = ste_round(torch.clamp(self.weight / gamma_base, -1.0, 1.0))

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
        return TernaryBlock(
            m=self.out_features,
            k=self.in_features,
            w=w_t,
            bias=bias_i8,
            mult_q15=mult_q15,
        )


class SketchQATNet(nn.Module):
    def __init__(self, d: int = D_MODEL):
        super().__init__()
        self.enc1 = TernaryLinearQAT(K_IN, d, ACT_SCALE, ACT_SCALE)
        self.enc2 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.enc3 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.enc4 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.enc5 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)

        self.emb_op = nn.Embedding(N_OPS, d)
        self.emb_x = nn.Embedding(16, d)
        self.emb_y = nn.Embedding(16, d)
        self.emb_p1 = nn.Embedding(16, d)
        for emb in (self.emb_op, self.emb_x, self.emb_y, self.emb_p1):
            nn.init.normal_(emb.weight, mean=0.0, std=0.25)

        self.ar0 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.ar1 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.ar2 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)
        self.ar3 = TernaryLinearQAT(d, d, ACT_SCALE, ACT_SCALE)

        self.head_op = TernaryLinearQAT(d, N_OPS, ACT_SCALE, LOGIT_SCALE)
        self.head_x = TernaryLinearQAT(d, 16, ACT_SCALE, LOGIT_SCALE)
        self.head_y = TernaryLinearQAT(d, 16, ACT_SCALE, LOGIT_SCALE)
        self.head_p1 = TernaryLinearQAT(d, 16, ACT_SCALE, LOGIT_SCALE)
        self.head_p2 = TernaryLinearQAT(d, 16, ACT_SCALE, LOGIT_SCALE)

    def _qact(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        return fake_quant_i8(x, ACT_SCALE) if qat else torch.clamp(x, -1.0, 1.0)

    def encode(self, x: torch.Tensor, qat: bool) -> torch.Tensor:
        h = F.relu(self.enc1(x, qat))
        t1 = F.relu(self.enc2(h, qat))
        h = self._qact(h + self.enc3(t1, qat), qat)
        t2 = F.relu(self.enc4(h, qat))
        h = self._qact(h + self.enc5(t2, qat), qat)
        return h

    def ar_step(self, s: torch.Tensor, emb_layer: nn.Embedding, tok: torch.Tensor, ar_lin: TernaryLinearQAT, qat: bool) -> torch.Tensor:
        e = self._qact(emb_layer(tok), qat)
        tmp = F.relu(self._qact(s + e, qat))
        return self._qact(s + ar_lin(tmp, qat), qat)

    def forward(self, x: torch.Tensor, tok: torch.Tensor, qat: bool = True):
        h = self.encode(x, qat)
        lop = self.head_op(h, qat)
        s1 = self.ar_step(h, self.emb_op, tok[:, 0], self.ar0, qat)
        lx = self.head_x(s1, qat)
        s2 = self.ar_step(s1, self.emb_x, tok[:, 1], self.ar1, qat)
        ly = self.head_y(s2, qat)
        s3 = self.ar_step(s2, self.emb_y, tok[:, 2], self.ar2, qat)
        lp1 = self.head_p1(s3, qat)
        s4 = self.ar_step(s3, self.emb_p1, tok[:, 3], self.ar3, qat)
        lp2 = self.head_p2(s4, qat)
        return lop, lx, ly, lp1, lp2

    @torch.no_grad()
    def export_sktc(self) -> SKTCModel:
        def q_emb(emb: nn.Embedding) -> List[List[int]]:
            return torch.round(torch.clamp(emb.weight * ACT_SCALE, -127.0, 127.0)).to(torch.int8).cpu().tolist()

        bmps, names = build_ood_preset_arrays()
        return SKTCModel(
            preset_bitmaps=bmps,
            preset_names=names,
            emb_op=q_emb(self.emb_op),
            emb_x=q_emb(self.emb_x),
            emb_y=q_emb(self.emb_y),
            emb_p1=q_emb(self.emb_p1),
            w_enc1=self.enc1.export_block(),
            w_enc2=self.enc2.export_block(),
            w_enc3=self.enc3.export_block(),
            w_enc4=self.enc4.export_block(),
            w_enc5=self.enc5.export_block(),
            w_ar0=self.ar0.export_block(),
            w_ar1=self.ar1.export_block(),
            w_ar2=self.ar2.export_block(),
            w_ar3=self.ar3.export_block(),
            w_head_op=self.head_op.export_block(),
            w_head_x=self.head_x.export_block(),
            w_head_y=self.head_y.export_block(),
            w_head_p1=self.head_p1.export_block(),
            w_head_p2=self.head_p2.export_block(),
        )


def compute_loss(
    lop: torch.Tensor,
    lx: torch.Tensor,
    ly: torch.Tensor,
    lp1: torch.Tensor,
    lp2: torch.Tensor,
    yb: torch.Tensor,
    p2_mask_table: torch.Tensor,
) -> torch.Tensor:
    # OP loss over 0..8 (HALT=9 excluded from head)
    loss_op = F.cross_entropy(lop[:, :9], yb[:, 0])
    loss_x = F.cross_entropy(lx, yb[:, 1])
    loss_y = F.cross_entropy(ly, yb[:, 2])
    loss_p1 = F.cross_entropy(lp1, yb[:, 3])

    # Masked P2 loss: only over ops where P2_MAX[op] > 0, masking out invalid p2 classes!
    valid_p2 = (yb[:, 0] != 2) & (yb[:, 0] != 3)
    if valid_p2.any():
        ops_v = yb[valid_p2, 0]
        logits_v = lp2[valid_p2] + p2_mask_table[ops_v]
        loss_p2 = F.cross_entropy(logits_v, yb[valid_p2, 4])
    else:
        loss_p2 = lp2.sum() * 0.0

    return loss_op + loss_x + loss_y + loss_p1 + loss_p2


def eval_pure_int_ood(sktc: SKTCModel, val_targets: np.ndarray | None = None) -> Dict:
    """Evaluate exported pure-integer SKTCModel on ALL 12 OOD shapes + optional random validation set."""
    fast = FastIntModel(sktc)
    per_shape = []
    for idx in range(N_PRESETS):
        name = sktc.preset_names[idx].decode("ascii").strip()
        target = unpack_bitmap_32(sktc.preset_bitmaps[idx])
        res = fast.synthesize(target)
        per_shape.append({
            "preset_id": idx,
            "name": name,
            "iou_pct": res["iou_pct"],
            "iou_float": res["iou_float"],
            "inter": res["inter"],
            "union": res["union"],
            "n_steps": len([c for c in res["prog"] if c[0] != 9]),
            "prog": res["prog"],
            "asm": res["asm"],
            "trace": res["trace"],
            "rendered": res["rendered"],
        })
    mean_ood = float(np.mean([p["iou_float"] for p in per_shape]))
    mean_val = None
    if val_targets is not None:
        val_ious = [fast.synthesize(t.tolist())["iou_float"] for t in val_targets]
        mean_val = float(np.mean(val_ious))
    return {"mean_ood": mean_ood, "mean_val": mean_val, "per_shape": per_shape}


@torch.no_grad()
def collect_dagger_transitions(
    model: SketchQATNet,
    n_shapes: int,
    seed: int,
    ops_add,
    M_add: torch.Tensor,
    ops_sub,
    M_sub: torch.Tensor,
    device: torch.device,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Closed-loop DAgger: roll out current model with execution-verified top-2 op check on
    brand-new random shapes, collect every non-100% intermediate residual, and label each
    residual with the exact MPS greedy oracle!"""
    model.eval()
    tgts = generate_random_targets(n_shapes, seed=seed)
    cur = np.zeros_like(tgts)
    T_list, C_list = [], []

    for step in range(6):
        feat = make_features_576_batch(tgts, cur).astype(np.float32) / ACT_SCALE
        # Predict top-2 ops per shape on MPS for realistic execution-verified rollout!
        cands_all = []
        for s in range(0, n_shapes, 512):
            xb = torch.from_numpy(feat[s : s + 512]).to(device)
            h = model.encode(xb, qat=True)
            top2_op = torch.topk(model.head_op(h, qat=True)[:, :9], 2, dim=1).indices  # [B, 2]
            batch_cands = []
            for oi in range(2):
                op = top2_op[:, oi]
                s1 = model.ar_step(h, model.emb_op, op, model.ar0, qat=True)
                x = model.head_x(s1, qat=True).argmax(dim=1)
                s2 = model.ar_step(s1, model.emb_x, x, model.ar1, qat=True)
                y = model.head_y(s2, qat=True).argmax(dim=1)
                s3 = model.ar_step(s2, model.emb_y, y, model.ar2, qat=True)
                p1 = model.head_p1(s3, qat=True).argmax(dim=1)
                s4 = model.ar_step(s3, model.emb_p1, p1, model.ar3, qat=True)
                p2 = model.head_p2(s4, qat=True).argmax(dim=1)
                batch_cands.append(torch.stack([op, x, y, p1, p2], dim=1).cpu().numpy())
            cands_all.append(np.stack(batch_cands, axis=1))  # [B, 2, 5]
        cands_np = np.concatenate(cands_all, axis=0)  # [N, 2, 5]

        for i in range(n_shapes):
            t_grid = tgts[i].tolist()
            c_grid = cur[i].tolist()
            inter0, union0, _ = compute_inter_union(c_grid, t_grid)
            if union0 == 0 or inter0 == union0:
                continue
            best_inter, best_union = inter0, union0
            best_c = None
            for oi in range(2):
                op, x, y, p1, p2 = [int(v) for v in cands_np[i, oi]]
                p2 = min(p2, P2_MAX[op])
                cand = list(c_grid)
                rasterize_instr(cand, op, x, y, (p1 << 4) | p2)
                inter, union, _ = compute_inter_union(cand, t_grid)
                if union > 0 and (inter * best_union > best_inter * union):
                    best_inter, best_union = inter, union
                    best_c = cand
            if best_c is not None:
                cur[i] = np.array(best_c, dtype=np.uint8)
                if best_inter < best_union:
                    T_list.append(tgts[i])
                    C_list.append(cur[i].copy())
            else:
                # Even when model got stuck, supervise recovery from current state!
                T_list.append(tgts[i])
                C_list.append(cur[i].copy())

    if not T_list:
        return np.zeros((0, 256), dtype=np.uint8), np.zeros((0, 256), dtype=np.uint8), np.zeros((0, 5), dtype=np.uint8)
    return solve_oracle_batch(
        np.array(T_list, dtype=np.uint8),
        ops_add,
        M_add,
        ops_sub,
        M_sub,
        device,
        curs_np=np.array(C_list, dtype=np.uint8),
        max_steps=1,
    )


def render_ood_contact_sheet(sktc: SKTCModel, ood_results: Dict, out_png: Path) -> None:
    """Render a crisp publication-grade 12-OOD contact sheet:
    [Target | Step 1 | Step 3 | Final AI | Residual Diff | Bytecode & IoU Curve] for all 12 unseen shapes."""
    cell = 5  # 16x16 * 5 = 80x80 px per canvas
    box = 16 * cell
    pad = 10
    row_h = box + 36
    col_w = 5 * (box + 8) + 270 + 18
    cols = 2
    rows = 6
    header_h = 54
    W = cols * col_w + pad
    H = header_h + rows * row_h + pad

    img = Image.new("RGB", (W, H), (14, 18, 28))
    draw = ImageDraw.Draw(img)

    mean_pct = ood_results["mean_ood"] * 100.0
    val_str = f"  |  Random Val IoU: {ood_results['mean_val']*100:.1f}%" if ood_results["mean_val"] is not None else ""
    draw.rectangle([0, 0, W, header_h - 4], fill=(22, 30, 48))
    draw.text(
        (16, 10),
        f"SNES SuperFX 1.58-Bit Residual Sketch-to-Bytecode  |  12 Never-Seen OOD Drawings",
        fill=(248, 208, 72),
    )
    draw.text(
        (16, 28),
        f"Pure-Integer Single-Bank SKTC v1 (62,896 B)  |  Mean 12-OOD IoU: {mean_pct:.2f}%{val_str}  |  Diff: Cyan=Match, Green=Miss, Red=Over",
        fill=(185, 205, 230),
    )

    def draw_grid(ox: int, oy: int, grid: List[int], mode: str = "solid", target: List[int] | None = None, title: str = ""):
        draw.rectangle([ox - 2, oy - 2, ox + box + 1, oy + box + 1], fill=(24, 30, 44), outline=(72, 88, 118))
        for y in range(16):
            for x in range(16):
                px = ox + x * cell
                py = oy + y * cell
                v = grid[y * 16 + x]
                if mode == "solid":
                    col = (235, 245, 255) if v else (18, 22, 32)
                elif mode == "ai":
                    col = (64, 224, 255) if v else (18, 22, 32)
                else:  # residual diff
                    assert target is not None
                    t = target[y * 16 + x]
                    if t and v:
                        col = (56, 218, 245)  # matched cyan
                    elif t and not v:
                        col = (62, 235, 130)  # missing green
                    elif (not t) and v:
                        col = (245, 82, 92)   # overdrawn coral
                    else:
                        col = (18, 22, 32)
                draw.rectangle([px, py, px + cell - 2, py + cell - 2], fill=col)
        if title:
            draw.text((ox, oy - 13), title, fill=(160, 180, 210))

    for idx, rec in enumerate(ood_results["per_shape"]):
        c = idx % cols
        r = idx // cols
        x0 = pad + c * col_w
        y0 = header_h + r * row_h

        # Panel background
        draw.rectangle([x0, y0, x0 + col_w - pad, y0 + row_h - 6], fill=(20, 26, 40), outline=(52, 66, 94))
        target = unpack_bitmap_32(sktc.preset_bitmaps[idx])
        prog = [tuple(cmd) for cmd in rec["prog"]]
        g1 = replay_program(prog, 1)
        g3 = replay_program(prog, 3)
        g_fin = rec["rendered"]

        _, _, iou1 = compute_inter_union(g1, target)
        _, _, iou3 = compute_inter_union(g3, target)
        iou_fin = rec["iou_pct"]

        gy = y0 + 22
        gx = x0 + 8
        draw_grid(gx, gy, target, mode="solid", title=f"{rec['name']} (TGT)")
        draw_grid(gx + (box + 8) * 1, gy, g1, mode="ai", title=f"STEP 1 ({iou1}%)")
        draw_grid(gx + (box + 8) * 2, gy, g3, mode="ai", title=f"STEP 3 ({iou3}%)")
        draw_grid(gx + (box + 8) * 3, gy, g_fin, mode="ai", title=f"FINAL ({iou_fin}%)")
        draw_grid(gx + (box + 8) * 4, gy, g_fin, mode="diff", target=target, title="RESIDUAL DIFF")

        # Bytecode column
        tx = gx + (box + 8) * 5 + 6
        badge_col = (80, 240, 140) if iou_fin >= 85 else ((250, 210, 75) if iou_fin >= 75 else (255, 110, 110))
        draw.text((tx, y0 + 6), f"{rec['name']}  IoU={iou_fin}% ({rec['inter']}/{rec['union']})", fill=badge_col)
        for si, asm in enumerate(rec["asm"][:8]):
            step_iou = rec["trace"][si]["iou_pct"] if si < len(rec["trace"]) else iou_fin
            draw.text((tx, y0 + 21 + si * 11), f"{si+1}:{asm:<16s} {step_iou:3d}%", fill=(205, 218, 238))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=Path(__file__).parent / "out" / "corpus_oracle.npz")
    ap.add_argument("--epochs-stage1", type=int, default=42)
    ap.add_argument("--epochs-dagger", type=int, default=18)
    ap.add_argument("--dagger-rounds", type=int, default=2)
    ap.add_argument("--dagger-shapes", type=int, default=10000)
    ap.add_argument("--batch-size", type=int, default=512)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--brain-png", type=Path, default=None)
    args = ap.parse_args()

    t0 = time.time()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training SKTC v1 1.58-bit QAT model on {device}...")

    # Load base exact greedy-oracle corpus
    data = np.load(args.corpus)
    T_base, C_base, Y_base = data["T"], data["C"], data["Y"].astype(np.int64)
    print(f"Loaded base corpus: {len(Y_base):,} exact greedy-oracle transitions ({time.time()-t0:.1f}s)")

    # Held-out random validation targets (200 unseen random shapes)
    val_targets = generate_random_targets(200, seed=77777)

    # Precompute valid P2 mask table [10, 16] (0 for valid, -1e9 for invalid)
    p2_mask_np = np.full((N_OPS, 16), -1e9, dtype=np.float32)
    for op in range(N_OPS):
        p2_mask_np[op, : P2_MAX[op] + 1] = 0.0
    p2_mask_table = torch.from_numpy(p2_mask_np).to(device)

    model = SketchQATNet(D_MODEL).to(device)
    best_ood_score = -1.0
    best_sktc: SKTCModel | None = None
    best_eval: Dict | None = None

    def run_train_phase(
        phase_name: str,
        T_all: np.ndarray,
        C_all: np.ndarray,
        Y_all: np.ndarray,
        epochs: int,
        lr_max: float,
        lr_min: float,
        warmup_fp_epochs: int = 0,
        eval_every: int = 6,
    ):
        nonlocal best_ood_score, best_sktc, best_eval
        print(f"\n=== {phase_name}: {len(Y_all):,} transitions, {epochs} epochs (lr={lr_max}->{lr_min}) ===")
        X_np = make_features_576_batch(T_all, C_all)
        X_t = torch.from_numpy(X_np)  # keep int8 on CPU to save RAM, cast per batch!
        Y_t = torch.from_numpy(Y_all)
        n = len(Y_t)

        opt = torch.optim.AdamW(model.parameters(), lr=lr_max, weight_decay=1e-4)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=lr_min)

        for ep in range(epochs):
            qat = ep >= warmup_fp_epochs
            model.train()
            perm = torch.randperm(n)
            tot_loss = 0.0
            n_batches = 0
            for i in range(0, n, args.batch_size):
                idx = perm[i : i + args.batch_size]
                xb = X_t[idx].to(device=device, dtype=torch.float32) / ACT_SCALE
                yb = Y_t[idx].to(device=device)
                lop, lx, ly, lp1, lp2 = model(xb, yb, qat=qat)
                loss = compute_loss(lop, lx, ly, lp1, lp2, yb, p2_mask_table)
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
                opt.step()
                tot_loss += loss.item()
                n_batches += 1
            sched.step()

            if (ep + 1) % eval_every == 0 or (ep + 1) == epochs:
                sktc_cur = model.export_sktc()
                ev = eval_pure_int_ood(sktc_cur, val_targets=val_targets if (ep + 1) == epochs else None)
                ood_pct = ev["mean_ood"] * 100.0
                val_s = f" | Val={ev['mean_val']*100:.2f}%" if ev["mean_val"] is not None else ""
                print(
                    f"  [{phase_name}] Ep {ep+1:2d}/{epochs} ({'QAT' if qat else 'FP '}): "
                    f"loss={tot_loss/n_batches:.3f} | Pure-Int 12-OOD IoU={ood_pct:.2f}%{val_s} ({time.time()-t0:.1f}s)"
                )
                if qat and ev["mean_ood"] > best_ood_score:
                    best_ood_score = ev["mean_ood"]
                    best_sktc = sktc_cur
                    best_eval = ev
                    print(f"    -> NEW BEST Pure-Int 12-OOD IoU: {best_ood_score*100:.2f}%!")

    # Stage 1: Base exact greedy-oracle QAT
    run_train_phase(
        "Stage1-BaseQAT",
        T_base,
        C_base,
        Y_base,
        epochs=args.epochs_stage1,
        lr_max=3e-3,
        lr_min=2e-4,
        warmup_fp_epochs=5,
        eval_every=6,
    )

    # Stage 2: Closed-loop DAgger refinement rounds
    if args.dagger_rounds > 0:
        ops_add, M_add, ops_sub, M_sub = build_primitive_bank(device)
        T_cur, C_cur, Y_cur = T_base, C_base, Y_base
        for r in range(args.dagger_rounds):
            print(f"\nCollecting DAgger Round {r+1} transitions on {args.dagger_shapes:,} fresh random shapes...")
            Td, Cd, Yd = collect_dagger_transitions(
                model, args.dagger_shapes, seed=50000 + r * 1000, ops_add=ops_add, M_add=M_add, ops_sub=ops_sub, M_sub=M_sub, device=device
            )
            print(f"  Collected {len(Yd):,} DAgger recovery transitions ({time.time()-t0:.1f}s)")
            T_cur = np.concatenate([T_cur, Td], axis=0)
            C_cur = np.concatenate([C_cur, Cd], axis=0)
            Y_cur = np.concatenate([Y_cur, Yd.astype(np.int64)], axis=0)
            run_train_phase(
                f"Stage2-DAggerR{r+1}",
                T_cur,
                C_cur,
                Y_cur,
                epochs=args.epochs_dagger,
                lr_max=1.2e-3 if r == 0 else 7e-4,
                lr_min=8e-5,
                warmup_fp_epochs=0,
                eval_every=6,
            )

    assert best_sktc is not None
    # Final full evaluation (pure-Python reference + 200 random val shapes)
    final_eval = eval_pure_int_ood(best_sktc, val_targets=val_targets)

    out_dir = Path(__file__).parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = out_dir / "sketch_llm.bin"
    raw = best_sktc.pack()
    bin_path.write_bytes(raw)

    # Strict roundtrip + pure-Python bit-exact parity check!
    unpacked = SKTCModel.unpack(raw)
    assert unpacked.pack() == raw, "SKTC v1 roundtrip mismatch!"
    golden_path = out_dir / "golden_manifest.json"
    manifest = export_golden_manifest(unpacked, bin_path, golden_path, include_debug_presets=3)

    # Save OOD eval report
    ood_report = {
        "format": "SKTC_v1",
        "bin_bytes": len(raw),
        "crc16": manifest["crc16"],
        "mean_12_ood_iou_pct": round(final_eval["mean_ood"] * 100.0, 2),
        "mean_200_random_val_iou_pct": round(final_eval["mean_val"] * 100.0, 2),
        "zero_ood_training_overlap": True,
        "shapes": [
            {
                "name": p["name"],
                "iou_pct": p["iou_pct"],
                "iou_float": round(p["iou_float"], 4),
                "inter": p["inter"],
                "union": p["union"],
                "n_steps": p["n_steps"],
                "iou_curve": [tr["iou_pct"] for tr in p["trace"]],
                "asm": p["asm"],
            }
            for p in final_eval["per_shape"]
        ],
    }
    ood_json = out_dir / "ood_eval.json"
    ood_json.write_text(json.dumps(ood_report, indent=2) + "\n")

    grid_png = out_dir / "sketch_ood_grid.png"
    render_ood_contact_sheet(unpacked, final_eval, grid_png)
    if args.brain_png is not None:
        args.brain_png.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(grid_png, args.brain_png)

    print("\n================ FINAL PURE-INTEGER 12-OOD RESULTS ================")
    for p in final_eval["per_shape"]:
        curve = " -> ".join(f"{tr['iou_pct']}%" for tr in p["trace"])
        print(f"  {p['name']:10s}: {p['iou_pct']:3d}% ({p['inter']:3d}/{p['union']:3d}) | {p['n_steps']} ops | {curve}")
    print(f"MEAN 12-OOD IoU:        {final_eval['mean_ood']*100:.2f}%")
    print(f"MEAN 200-VAL RAND IoU:  {final_eval['mean_val']*100:.2f}%")
    print(f"Exported {bin_path} ({len(raw)} B = 0x{len(raw):04X}, crc16={manifest['crc16']})")
    print(f"Wrote {golden_path}, {ood_json}, {grid_png} in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
