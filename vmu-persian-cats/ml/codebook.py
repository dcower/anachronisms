"""Weighted 256-tile 8x8 1-bit VQ codebook learner & dataset tokenizer for VCAT v1.

Learns K=256 binary 8x8 tiles (2,048 B Flash) over eye-nose-aligned Persian cats
converted to 48x32 1-bit VMU LCD bitmaps. Upweights facial core tiles (eyes, nose,
ears, cheeks) so reconstructed portraits stay razor-sharp on the olive LCD.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

from prep_dataset import (
    CACHE_DIR,
    COAT_LABEL_NAMES,
    DATA_DIR,
    OUT_DIR,
    bits_to_tiles_64bit,
    convert_cat_1bit,
    make_contact_sheet,
)

# Per-position spatial importance weights over the 6x4 tile grid (p = 0..23):
#   Row 0: [margin, L-ear, forehead-L, forehead-R, R-ear, margin]
#   Row 1: [margin, L-cheek, L-eye, R-eye, R-cheek, margin]
#   Row 2: [margin, L-cheek, nose-L, nose-R, R-cheek, margin]
#   Row 3: [margin, L-chin, chin-L, chin-R, R-chin, margin]
POS_WEIGHTS_4X6 = np.array(
    [
        [0.5, 2.5, 2.0, 2.0, 2.5, 0.5],
        [0.6, 2.2, 6.0, 6.0, 2.2, 0.6],
        [0.6, 2.0, 6.0, 6.0, 2.0, 0.6],
        [0.4, 1.5, 2.0, 2.0, 1.5, 0.4],
    ],
    dtype=np.float32,
).reshape(24)

EYE_NOSE_POS = [8, 9, 14, 15]  # (1,2), (1,3), (2,2), (2,3)


def pack_codebook_bytes(codebook_256x64: np.ndarray) -> bytes:
    """Pack (256, 64) binary codebook -> 2,048 bytes (8 bytes/tile, MSB-first)."""
    assert codebook_256x64.shape == (256, 64)
    packed = np.packbits(codebook_256x64.astype(np.uint8), axis=1)  # (256, 8)
    return packed.tobytes()


def unpack_codebook_bytes(cb_bytes: bytes) -> np.ndarray:
    """Unpack 2,048 bytes -> (256, 64) uint8 binary array."""
    assert len(cb_bytes) == 256 * 8
    arr = np.frombuffer(cb_bytes, dtype=np.uint8).reshape(256, 8)
    return np.unpackbits(arr, axis=1)


def encode_tiles_nearest(
    tiles_Nx64: np.ndarray,
    codebook_Kx64: np.ndarray,
    batch_size: int = 8192,
) -> Tuple[np.ndarray, np.ndarray]:
    """Exact minimum Hamming distance assignment using fast BLAS matmul!

    For binary {0,1} vectors x, c:
      hamming(x, c) = sum(x) + sum(c) - 2 * (x @ c.T)
    Returns (indices_u8 (N,), hamming_dists_f32 (N,)).
    """
    N = tiles_Nx64.shape[0]
    C = codebook_Kx64.astype(np.float32)  # (K, 64)
    c_sum = C.sum(axis=1)[None, :]        # (1, K)
    CT = C.T.copy()

    out_idx = np.empty(N, dtype=np.uint8)
    out_dist = np.empty(N, dtype=np.float32)
    for i in range(0, N, batch_size):
        X = tiles_Nx64[i : i + batch_size].astype(np.float32)
        x_sum = X.sum(axis=1, keepdims=True)
        # Hamming distance matrix (B, K)
        dists = x_sum + c_sum - 2.0 * (X @ CT)
        idx = np.argmin(dists, axis=1)
        out_idx[i : i + batch_size] = idx.astype(np.uint8)
        out_dist[i : i + batch_size] = dists[np.arange(len(idx)), idx]
    return out_idx, out_dist


def learn_binary_codebook(
    tiles_Nx64: np.ndarray,
    weights_N: np.ndarray,
    K: int = 256,
    n_iters: int = 35,
    seed: int = 1998,
) -> Tuple[np.ndarray, Dict[str, float]]:
    """Learn K=256 binary 8x8 tile codebook via weighted Hamming K-means + LBG init.

    Tile 0 is pinned to all-zeros (clean olive background); tiles 1..K-1 are
    initialized with weighted k-means++ (D^2 sampling) and refined with exact
    weighted majority-vote binary centroids + worst-error dead-cluster splitting.
    """
    rng = np.random.default_rng(seed)
    N, D = tiles_Nx64.shape
    assert D == 64

    X = tiles_Nx64.astype(np.float32)
    w = weights_N.astype(np.float32)

    # Deduplicate exact identical binary tiles to accelerate clustering 5-10x!
    packed = np.packbits(tiles_Nx64.astype(np.uint8), axis=1)  # (N, 8)
    packed_u64 = packed.view(np.uint64).reshape(-1)
    uniq_u64, inv, counts = np.unique(packed_u64, return_inverse=True, return_counts=True)
    U = len(uniq_u64)
    uniq_w = np.bincount(inv, weights=w, minlength=U).astype(np.float32)
    uniq_bytes = uniq_u64.view(np.uint8).reshape(U, 8)
    UX = np.unpackbits(uniq_bytes, axis=1).astype(np.float32)  # (U, 64)
    ux_sum = UX.sum(axis=1)

    # Initialize K centroids: centroid 0 = all zeros, 1..K-1 via weighted k-means++
    C = np.zeros((K, 64), dtype=np.float32)
    # Distance to centroid 0 (all zeros) = number of 1 bits
    min_d = ux_sum.copy()
    for k in range(1, K):
        probs = uniq_w * (min_d ** 2 + 1e-6)
        s = float(probs.sum())
        if s <= 0:
            pick = int(rng.integers(0, U))
        else:
            probs /= s
            pick = int(rng.choice(U, p=probs))
        C[k] = UX[pick]
        ck_sum = float(C[k].sum())
        d_new = ux_sum + ck_sum - 2.0 * (UX @ C[k])
        min_d = np.minimum(min_d, d_new)

    # Lloyd's iterations in exact Hamming space (binary majority vote is exact L1/Hamming median!)
    for it in range(n_iters):
        c_sum = C.sum(axis=1)[None, :]
        # Compute assignments in batches
        assign = np.empty(U, dtype=np.int32)
        min_dist = np.empty(U, dtype=np.float32)
        bs = 4096
        CT = C.T.copy()
        for i in range(0, U, bs):
            Xb = UX[i : i + bs]
            dists = ux_sum[i : i + bs, None] + c_sum - 2.0 * (Xb @ CT)
            idx = np.argmin(dists, axis=1)
            assign[i : i + bs] = idx
            min_dist[i : i + bs] = dists[np.arange(len(idx)), idx]

        # Weighted majority vote per cluster (keep cluster 0 pinned to all-zeros)
        new_C = np.zeros_like(C)
        # Cluster total weight and weighted bit sums
        cluster_w = np.bincount(assign, weights=uniq_w, minlength=K).astype(np.float32)

        # Accumulate weighted bit sums using matrix multiply via one-hot chunks or bincount
        for b in range(64):
            bit_sum = np.bincount(assign, weights=uniq_w * UX[:, b], minlength=K)
            # Majority vote: >= 0.5 of cluster weight -> 1
            new_C[1:, b] = (bit_sum[1:] >= 0.5 * cluster_w[1:]).astype(np.float32)

        # Re-seed any dead or duplicate clusters to highest weighted-error unique tiles
        seen: set[bytes] = {bytes(np.packbits(new_C[0].astype(np.uint8)))}
        err_score = uniq_w * (min_dist ** 1.5)
        order = np.argsort(-err_score)
        ord_ptr = 0
        for k in range(1, K):
            key = bytes(np.packbits(new_C[k].astype(np.uint8)))
            if cluster_w[k] <= 0.0 or key in seen:
                while ord_ptr < U:
                    cand = UX[order[ord_ptr]]
                    ord_ptr += 1
                    ckey = bytes(np.packbits(cand.astype(np.uint8)))
                    if ckey not in seen:
                        new_C[k] = cand
                        seen.add(ckey)
                        break
            else:
                seen.add(key)

        changed = int(np.sum(np.any(new_C != C, axis=1)))
        C = new_C
        if changed == 0:
            break

    # Sort tiles 1..K-1 by dark density (makes codebook tidy & intuitive)
    dens = C[1:].sum(axis=1)
    sort_ord = np.argsort(dens)
    C[1:] = C[1:][sort_ord]

    # Final evaluation on all input tiles
    idx_all, dist_all = encode_tiles_nearest(tiles_Nx64, C)
    mean_ham = float(dist_all.mean())
    w_mean_ham = float(np.average(dist_all, weights=w))
    used = int(len(np.unique(idx_all)))

    stats = {
        "K": K,
        "unique_input_tiles": U,
        "used_codes": used,
        "mean_hamming_bits": mean_ham,
        "weighted_mean_hamming_bits": w_mean_ham,
        "pixel_accuracy_pct": 100.0 * (1.0 - mean_ham / 64.0),
    }
    return C.astype(np.uint8), stats


def render_tiles_to_32x48(tile_ids_24: np.ndarray, codebook_256x64: np.ndarray) -> np.ndarray:
    """Reconstruct (32, 48) binary image from 24 tile IDs + codebook."""
    tiles = codebook_256x64[tile_ids_24]  # (24, 64)
    return tiles.reshape(4, 6, 8, 8).transpose(0, 2, 1, 3).reshape(32, 48)


def run_codebook_ablation(out_dir: Path) -> None:
    """Compare Atkinson vs Bayer 4x4 on wide38_oval and sq32_margin after K=256 VQ."""
    real_imgs = np.load(DATA_DIR / "persian_aligned_64.npy")
    real_coats = np.load(DATA_DIR / "persian_coat_labels_64.npy")
    synth_imgs = np.load(DATA_DIR / "synth_persian_aligned_64.npy")
    synth_coats = np.load(DATA_DIR / "synth_coat_labels_64.npy")

    all_persian = np.concatenate([real_imgs, synth_imgs], axis=0)
    all_coats = np.concatenate([real_coats, synth_coats], axis=0)

    # Test 3 strong candidates
    candidates = [
        ("wide38_oval", "atkinson"),
        ("wide38_oval", "bayer"),
        ("sq32_margin", "atkinson"),
    ]

    # Pick 8 visual test cats (5 synth across all coats + 3 real)
    vis_indices = []
    vis_names = []
    for c in range(5):
        idx = int(np.where(synth_coats == c)[0][3]) + len(real_imgs)
        vis_indices.append(idx)
        vis_names.append(f"S:{COAT_LABEL_NAMES[c]}")
    for c in (0, 2, 3):
        idx = int(np.where(real_coats == c)[0][2])
        vis_indices.append(idx)
        vis_names.append(f"R:{COAT_LABEL_NAMES[c]}")

    for framing, dither in candidates:
        t0 = time.time()
        # Convert all 2,235 Persian cats (+ horizontal flips = 4,470 portraits = 107,280 tiles!)
        tiles_list = []
        weights_list = []
        vis_orig = []
        for i in range(len(all_persian)):
            b = convert_cat_1bit(all_persian[i], framing=framing, dither=dither, hflip=False)
            tiles_list.append(bits_to_tiles_64bit(b))
            weights_list.append(POS_WEIGHTS_4X6)
            if i in vis_indices:
                vis_orig.append((vis_indices.index(i), b))
            # Horizontal flip for symmetry
            bf = convert_cat_1bit(all_persian[i], framing=framing, dither=dither, hflip=True)
            tiles_list.append(bits_to_tiles_64bit(bf))
            weights_list.append(POS_WEIGHTS_4X6)

        tiles_arr = np.concatenate(tiles_list, axis=0)      # (N*2*24, 64)
        weights_arr = np.concatenate(weights_list, axis=0)  # (N*2*24,)

        cb, stats = learn_binary_codebook(tiles_arr, weights_arr, K=256, n_iters=35, seed=1998)

        # Evaluate specifically on eye+nose tiles!
        tiles_by_img = tiles_arr.reshape(-1, 24, 64)
        eye_nose_tiles = tiles_by_img[:, EYE_NOSE_POS, :].reshape(-1, 64)
        _, en_dist = encode_tiles_nearest(eye_nose_tiles, cb)
        stats["eye_nose_hamming_bits"] = float(en_dist.mean())
        stats["eye_nose_acc_pct"] = 100.0 * (1.0 - float(en_dist.mean()) / 64.0)

        print(
            f"[{framing}/{dither}] {time.time()-t0:.1f}s | "
            f"overall_ham={stats['mean_hamming_bits']:.2f}/64 ({stats['pixel_accuracy_pct']:.1f}%) | "
            f"eye_nose_ham={stats['eye_nose_hamming_bits']:.2f}/64 ({stats['eye_nose_acc_pct']:.1f}%) | "
            f"used={stats['used_codes']}/256"
        )

        # Build 4x4 contact sheet: alternating Original / VQ-256 Reconstructed for the 8 cats!
        vis_orig.sort(key=lambda t: t[0])
        sheet_bits = []
        sheet_labels = []
        for k, orig_b in vis_orig:
            t_orig = bits_to_tiles_64bit(orig_b)
            t_ids, t_d = encode_tiles_nearest(t_orig, cb)
            rec_b = render_tiles_to_32x48(t_ids, cb)
            sheet_bits.append(orig_b)
            sheet_labels.append(f"ORIG {vis_names[k]}")
            sheet_bits.append(rec_b)
            sheet_labels.append(f"VQ256 {vis_names[k]} ({t_d.mean():.1f}b)")

        sheet = make_contact_sheet(
            sheet_bits,
            labels=sheet_labels,
            cols=4,
            scale=4,
            title=f"VQ-256 Recon Audit: {framing} / {dither} (overall {stats['pixel_accuracy_pct']:.1f}%, eyes/nose {stats['eye_nose_acc_pct']:.1f}%)",
        )
        png_path = out_dir / f"vq_audit_{framing}_{dither}.png"
        sheet.save(png_path)
        print(f"  Saved {png_path}")


def build_and_cache_dataset(
    framing: str = "wide38_oval",
    dither: str = "atkinson",
    n_aug_persian: int = 4,
    seed: int = 1998,
) -> Dict[str, object]:
    """Build the final 256-tile codebook and tokenize all datasets into out/cache/."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    t0 = time.time()
    cats_imgs = np.load(DATA_DIR / "cats_aligned_64.npy")
    real_imgs = np.load(DATA_DIR / "persian_aligned_64.npy")
    real_coats = np.load(DATA_DIR / "persian_coat_labels_64.npy")
    synth_imgs = np.load(DATA_DIR / "synth_persian_aligned_64.npy")
    synth_coats = np.load(DATA_DIR / "synth_coat_labels_64.npy")

    # Deterministic stratified train/val/test split of real + synth Persian cats
    # Hold out 10% real + 10% synth for val, 10% real + 10% synth for test (never augmented!)
    def split_indices(n: int, s: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        r = np.random.default_rng(s)
        perm = r.permutation(n)
        n_te = max(50, int(0.10 * n))
        n_va = max(50, int(0.10 * n))
        return perm[n_te + n_va :], perm[n_te : n_te + n_va], perm[:n_te]

    r_tr, r_va, r_te = split_indices(len(real_imgs), seed + 1)
    s_tr, s_va, s_te = split_indices(len(synth_imgs), seed + 2)

    persian_tr_imgs = np.concatenate([real_imgs[r_tr], synth_imgs[s_tr]], axis=0)
    persian_tr_coats = np.concatenate([real_coats[r_tr], synth_coats[s_tr]], axis=0)
    persian_va_imgs = np.concatenate([real_imgs[r_va], synth_imgs[s_va]], axis=0)
    persian_va_coats = np.concatenate([real_coats[r_va], synth_coats[s_va]], axis=0)
    persian_te_imgs = np.concatenate([real_imgs[r_te], synth_imgs[s_te]], axis=0)
    persian_te_coats = np.concatenate([real_coats[r_te], synth_coats[s_te]], axis=0)

    print(
        f"Persian split: train={len(persian_tr_imgs)} (real={len(r_tr)}, synth={len(s_tr)}), "
        f"val={len(persian_va_imgs)}, test={len(persian_te_imgs)}"
    )

    # 1. Learn K=256 codebook exclusively on Persian TRAIN split (+ flips, no leakage!)
    cb_tiles = []
    cb_weights = []
    for img in persian_tr_imgs:
        for hflip in (False, True):
            b = convert_cat_1bit(img, framing=framing, dither=dither, hflip=hflip)
            cb_tiles.append(bits_to_tiles_64bit(b))
            cb_weights.append(POS_WEIGHTS_4X6)
    cb_tiles_arr = np.concatenate(cb_tiles, axis=0)
    cb_weights_arr = np.concatenate(cb_weights, axis=0)

    cb, cb_stats = learn_binary_codebook(cb_tiles_arr, cb_weights_arr, K=256, n_iters=40, seed=seed)
    cb_bytes = pack_codebook_bytes(cb)
    print(f"Learned K=256 codebook in {time.time()-t0:.1f}s: {cb_stats}")

    # 2. Tokenize pretraining general aligned cats (original + flip = 30,944 cats!)
    t1 = time.time()
    pre_tiles = []
    for i in range(len(cats_imgs)):
        for hflip in (False, True):
            b = convert_cat_1bit(cats_imgs[i], framing=framing, dither=dither, hflip=hflip)
            pre_tiles.append(bits_to_tiles_64bit(b))
    pre_tiles_arr = np.stack(pre_tiles, axis=0)  # (N_pre, 24, 64)
    pre_toks, pre_d = encode_tiles_nearest(pre_tiles_arr.reshape(-1, 64), cb)
    pre_toks = pre_toks.reshape(-1, 24)
    print(f"Tokenized {len(pre_toks):,} general aligned cats in {time.time()-t1:.1f}s (ham={pre_d.mean():.2f})")

    # 3. Tokenize Persian TRAIN with clean augmentations:
    #    - Original + horizontal flip
    #    - Gentle brightness/contrast jitter (+/- 0.04, x0.92..1.08) + optional +/-1px shift (only x!)
    t2 = time.time()
    tr_toks_list = []
    tr_coats_list = []
    for img, coat in zip(persian_tr_imgs, persian_tr_coats):
        # Clean orig + flip
        for hflip in (False, True):
            b = convert_cat_1bit(img, framing=framing, dither=dither, hflip=hflip)
            tr_toks_list.append(bits_to_tiles_64bit(b))
            tr_coats_list.append(int(coat))
        # Augmented variants (preserve eye-nose alignment tightly: shift_x in {-1,0,1}, shift_y=0)
        for _ in range(n_aug_persian):
            hflip = bool(rng.integers(0, 2))
            sx = int(rng.choice([-1, 0, 0, 1]))
            bd = float(rng.uniform(-0.045, 0.045))
            cm = float(rng.uniform(0.92, 1.08))
            b = convert_cat_1bit(
                img, framing=framing, dither=dither, shift_x=sx, shift_y=0,
                bright_delta=bd, contrast_mult=cm, hflip=hflip,
            )
            tr_toks_list.append(bits_to_tiles_64bit(b))
            tr_coats_list.append(int(coat))

    tr_arr = np.stack(tr_toks_list, axis=0)
    tr_toks, tr_d = encode_tiles_nearest(tr_arr.reshape(-1, 64), cb)
    tr_toks = tr_toks.reshape(-1, 24)
    tr_coats = np.array(tr_coats_list, dtype=np.uint8)
    print(f"Tokenized {len(tr_toks):,} augmented Persian train cats in {time.time()-t2:.1f}s (ham={tr_d.mean():.2f})")

    # 4. Tokenize clean Persian VAL and TEST (zero augmentation!)
    def tok_clean(imgs: np.ndarray) -> Tuple[np.ndarray, float, float]:
        arr = np.stack(
            [bits_to_tiles_64bit(convert_cat_1bit(im, framing=framing, dither=dither)) for im in imgs],
            axis=0,
        )
        toks, dist = encode_tiles_nearest(arr.reshape(-1, 64), cb)
        toks = toks.reshape(-1, 24)
        dist = dist.reshape(-1, 24)
        return toks, float(dist.mean()), float(dist[:, EYE_NOSE_POS].mean())

    va_toks, va_ham, va_en_ham = tok_clean(persian_va_imgs)
    te_toks, te_ham, te_en_ham = tok_clean(persian_te_imgs)
    print(
        f"Persian VAL ham={va_ham:.2f} (eye/nose={va_en_ham:.2f}), "
        f"TEST ham={te_ham:.2f} (eye/nose={te_en_ham:.2f})"
    )

    np.savez_compressed(
        CACHE_DIR / "vcat_dataset.npz",
        codebook=cb,
        pre_toks=pre_toks,
        tr_toks=tr_toks,
        tr_coats=tr_coats,
        va_toks=va_toks,
        va_coats=persian_va_coats.astype(np.uint8),
        te_toks=te_toks,
        te_coats=persian_te_coats.astype(np.uint8),
    )

    meta = {
        "framing": framing,
        "dither": dither,
        "codebook_stats": cb_stats,
        "pretrain_count": int(len(pre_toks)),
        "persian_train_raw": int(len(persian_tr_imgs)),
        "persian_train_aug": int(len(tr_toks)),
        "persian_val": int(len(va_toks)),
        "persian_test": int(len(te_toks)),
        "val_mean_hamming": va_ham,
        "val_eye_nose_hamming": va_en_ham,
        "test_mean_hamming": te_ham,
        "test_eye_nose_hamming": te_en_ham,
    }
    (CACHE_DIR / "dataset_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ablate", action="store_true", help="Compare VQ-256 recon across framing/dither modes")
    ap.add_argument("--build", action="store_true", help="Build and cache final tokenized dataset")
    ap.add_argument("--framing", default="wide38_oval")
    ap.add_argument("--dither", default="atkinson")
    ap.add_argument("--audit-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()

    if args.ablate:
        args.audit_dir.mkdir(parents=True, exist_ok=True)
        run_codebook_ablation(args.audit_dir)
    if args.build:
        build_and_cache_dataset(framing=args.framing, dither=args.dither)
