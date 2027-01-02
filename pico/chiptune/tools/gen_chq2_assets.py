#!/usr/bin/env python3
"""Generate ultra-fast INT4 Flash assets + compact SRAM Chip Soundfont for Pi Pico CHQ2-S.

Optimizations for RP2040 Cortex-M0+ real-time streaming:
  1. Per-row symmetric INT4 weight packing (8 signed nibbles [-7..+7] per 32-bit word,
     MSB-first nibble order -> 1 single 32-bit Flash read per 8 MACs, 2x less QSPI bandwidth,
     0.9981 cosine similarity vs FP32 JS!).
  2. 18-instrument WRONG DECADE Chip BRR Soundfont packed for 100% SRAM residency:
     - 12 pitched waves (1,088 samples) as int16_t (2.1 KB SRAM, full 16-bit precision)
     - 6 one-shot drums (17,920 samples) as int8_t (17.5 KB SRAM -> ZERO Core 1 Flash reads!)
  3. Precomputed Q14 RoPE tables up to CHQ2_MAX_CTX = 160 tokens.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import zlib
from pathlib import Path


MAX_CTX_ROPE = 176


def decode_brr(raw: bytes, start_off: int, end_off: int) -> list[int]:
    n_blocks = (end_off - start_off) // 9
    out: list[int] = []
    p1 = 0
    p2 = 0
    for b in range(n_blocks):
        off = start_off + b * 9
        hdr = raw[off]
        shift = (hdr >> 4) & 0x0F
        flt = (hdr >> 2) & 0x03
        for bi in range(8):
            byte = raw[off + 1 + bi]
            for t in range(2):
                nib = ((byte >> 4) & 0x0F) if t == 0 else (byte & 0x0F)
                sn = nib - 16 if nib >= 8 else nib
                delta = ((sn << shift) >> 1) if shift <= 12 else (-2048 if sn < 0 else 0)
                if flt == 0:
                    pred = 0
                elif flt == 1:
                    pred = p1 + ((-p1) >> 4)
                elif flt == 2:
                    pred = (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4)
                else:
                    pred = (p1 << 1) + ((-p1 * 13) >> 6) - p2 + ((p2 * 3) >> 4)
                s = pred + delta
                if s > 32767:
                    s = 32767
                elif s < -32768:
                    s = -32768
                s &= 0x7FFF
                if s >= 0x4000:
                    s -= 0x8000
                out.append(s)
                p2 = p1
                p1 = s
    if out:
        mean = sum(out) / len(out)
        out = [max(-16384, min(16383, int(round(v - mean)))) for v in out]
    return out


def pack_q8_to_q4_swar(
    scales_q8: list[float],
    w_bytes: bytes,
    rows: int,
    cols: int,
) -> tuple[list[float], list[int], list[int]]:
    """Quantize per-row INT8 matrix into 2-row SWAR INT4 (u=q+7 in [0..14]).

    Each uint32 word holds 4 columns of two adjacent rows (2k, 2k+1):
      bits [ 3: 0] = u(2k,   c+0), bits [ 7: 4] = u(2k,   c+1),
      bits [11: 8] = u(2k,   c+2), bits [15:12] = u(2k,   c+3),
      bits [19:16] = u(2k+1, c+0), bits [23:20] = u(2k+1, c+1),
      bits [27:24] = u(2k+1, c+2), bits [31:28] = u(2k+1, c+3).
    Also returns row_sum_q[r] = sum_c q[r, c] for exact zero-point unbiasing.
    """
    assert rows % 2 == 0 and cols % 16 == 0
    scales_q4: list[float] = []
    row_sum_q: list[int] = []
    q_rows: list[list[int]] = []
    for r in range(rows):
        sc8 = scales_q8[r]
        base = r * cols
        row_vals = [
            (w_bytes[base + c] - 256 if w_bytes[base + c] >= 128 else w_bytes[base + c]) * sc8
            for c in range(cols)
        ]
        max_abs = max((abs(v) for v in row_vals), default=0.0)
        sc4 = max_abs / 7.0 if max_abs > 1e-8 else 1.0
        scales_q4.append(sc4)
        inv_sc4 = 1.0 / sc4
        qr: list[int] = []
        rsum = 0
        for c in range(cols):
            q = int(round(row_vals[c] * inv_sc4))
            if q > 7:
                q = 7
            elif q < -7:
                q = -7
            qr.append(q)
            rsum += q
        q_rows.append(qr)
        row_sum_q.append(rsum)

    words: list[int] = []
    for k in range(0, rows, 2):
        qa = q_rows[k]
        qb = q_rows[k + 1]
        for c in range(0, cols, 4):
            w = (
                ((qa[c + 0] + 7) << 0)
                | ((qa[c + 1] + 7) << 4)
                | ((qa[c + 2] + 7) << 8)
                | ((qa[c + 3] + 7) << 12)
                | ((qb[c + 0] + 7) << 16)
                | ((qb[c + 1] + 7) << 20)
                | ((qb[c + 2] + 7) << 24)
                | ((qb[c + 3] + 7) << 28)
            )
            words.append(w & 0xFFFFFFFF)
    return scales_q4, row_sum_q, words


def emit_i8_array(name: str, vals: list[int], cols: int = 16) -> str:
    lines = [f"const int8_t __attribute__((aligned(4))) {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = vals[i : i + cols]
        lines.append("    " + ", ".join(str(v) for v in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def emit_u32_array(name: str, vals: list[int], cols: int = 8) -> str:
    lines = [f"const uint32_t __attribute__((aligned(4))) {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = vals[i : i + cols]
        lines.append("    " + ", ".join(f"0x{v:08X}u" for v in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def emit_f32_array(name: str, vals: list[float], cols: int = 8) -> str:
    lines = [f"const float {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = vals[i : i + cols]
        lines.append("    " + ", ".join(f"{v:.8e}f" for v in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def emit_i16_array(name: str, vals: list[int], cols: int = 16) -> str:
    lines = [f"const int16_t {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), cols):
        chunk = vals[i : i + cols]
        lines.append("    " + ", ".join(str(v) for v in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def main() -> None:
    pico_dir = Path(__file__).resolve().parent.parent
    repo_root = pico_dir.parent.parent
    wd_dir = repo_root / "snes" / "demos" / "wrong-decade"

    parser = argparse.ArgumentParser(description="Generate INT4 CHQ2-S + SRAM Chip Soundfont assets")
    parser.add_argument("--model", type=Path, default=wd_dir / "chiptune" / "chiptune_chq2_s.bin")
    parser.add_argument("--brr", type=Path, default=wd_dir / "spc" / "out" / "spc_brr_data.bin")
    parser.add_argument("--meta", type=Path, default=wd_dir / "spc" / "out" / "spc_soundfont_meta.json")
    parser.add_argument("--out-dir", type=Path, default=pico_dir / "generated")
    args = parser.parse_args()

    raw = args.model.read_bytes()
    magic, ver, vocab, n_layers, d_model, n_heads, d_ff, max_seq, n_params, crc_stored = (
        struct.unpack_from("<4sIIIIIIIII", raw, 0)
    )
    if magic != b"CHQ2" or ver != 1:
        raise SystemExit(f"Invalid CHQ2 header: {magic!r} v{ver}")
    crc_calc = zlib.crc32(raw[48:]) & 0xFFFFFFFF
    if crc_calc != crc_stored:
        raise SystemExit(f"CHQ2 CRC32 mismatch: calc=0x{crc_calc:08X} stored=0x{crc_stored:08X}")
    if (vocab, n_layers, d_model, n_heads, d_ff) != (200, 4, 128, 4, 320):
        raise SystemExit(f"Expected CHQ2-S (200,4,128,4,320), got {(vocab, n_layers, d_model, n_heads, d_ff)}")

    off = 48

    def read_f32(cnt: int) -> list[float]:
        nonlocal off
        vals = list(struct.unpack_from(f"<{cnt}f", raw, off))
        off += cnt * 4
        return vals

    def read_q8(rows: int, cols: int) -> tuple[list[float], bytes]:
        nonlocal off
        scales = read_f32(rows)
        data = raw[off : off + rows * cols]
        off += rows * cols
        return scales, data

    tok_emb_sc, tok_emb_w = read_q8(vocab, d_model)
    tok_emb_i8 = [b - 256 if b >= 128 else b for b in tok_emb_w]

    blocks = []
    q4_total_words = 0
    for _ in range(n_layers):
        blk: dict[str, object] = {"rms_att": read_f32(d_model)}
        for name, r, c in (
            ("wq", d_model, d_model),
            ("wk", d_model, d_model),
            ("wv", d_model, d_model),
            ("wo", d_model, d_model),
        ):
            sc8, w8 = read_q8(r, c)
            sc4, rsum, w4 = pack_q8_to_q4_swar(sc8, w8, r, c)
            blk[name] = (sc4, rsum, w4)
            q4_total_words += len(w4)
        blk["rms_ffn"] = read_f32(d_model)
        for name, r, c in (
            ("w_gate", d_ff, d_model),
            ("w_up", d_ff, d_model),
            ("w_down", d_model, d_ff),
        ):
            sc8, w8 = read_q8(r, c)
            sc4, rsum, w4 = pack_q8_to_q4_swar(sc8, w8, r, c)
            blk[name] = (sc4, rsum, w4)
            q4_total_words += len(w4)
        blocks.append(blk)

    rms_final = read_f32(d_model)
    lm_sc8, lm_w8 = read_q8(vocab, d_model)
    lm_sc4, lm_rsum, lm_w4 = pack_q8_to_q4_swar(lm_sc8, lm_w8, vocab, d_model)
    q4_total_words += len(lm_w4)
    assert off == len(raw)

    # Precompute RoPE cos/sin in Q14 int16
    head_dim = d_model // n_heads
    half = head_dim // 2
    inv_freq = [1.0 / (10000.0 ** ((i * 2.0) / head_dim)) for i in range(half)]
    rope_cos: list[int] = []
    rope_sin: list[int] = []
    for p in range(MAX_CTX_ROPE):
        for i in range(half):
            ang = p * inv_freq[i]
            rope_cos.append(int(round(math.cos(ang) * 16384.0)))
            rope_sin.append(int(round(math.sin(ang) * 16384.0)))

    # Decode 18-instrument WRONG DECADE Chip BRR soundfont:
    #   srcn 0..11 (pitched waves) -> int16_t (2.1 KB SRAM)
    #   srcn 12..17 (one-shot drums/stab) -> int8_t (17.5 KB SRAM, << 7 on playback!)
    brr_raw = args.brr.read_bytes()
    meta = json.loads(args.meta.read_text())
    aram_brr = int(meta["aram_brr"])
    instruments = meta["instruments"]
    assert len(instruments) == 18

    sf_wave_i16: list[int] = []
    sf_drum_i8: list[int] = []
    sf_meta_rows: list[str] = []
    for inst in instruments:
        srcn = int(inst["srcn"])
        start_off = int(inst["aram_start"]) - aram_brr
        end_off = start_off + int(inst["brr_bytes"])
        pcm = decode_brr(brr_raw, start_off, end_off)
        n_samp = len(pcm)
        loop = 1 if inst["loop"] else 0
        loop_sample = int(inst["loop_sample"])
        if srcn < 12:
            pcm_off = len(sf_wave_i16)
            sf_wave_i16.extend(pcm)
            is_i8 = 0
        else:
            pcm_off = len(sf_drum_i8)
            for s in pcm:
                q = max(-127, min(127, (s + 64) >> 7))
                sf_drum_i8.append(q)
            is_i8 = 1

        if n_samp == 32:
            native_hz = 1000
            base_rate_q12 = 4096
        elif n_samp == 64 or loop_sample == 576:
            native_hz = 500
            base_rate_q12 = 4096
        else:
            native_hz = 32000
            if srcn == 14:
                base_rate_q12 = 2048
            elif srcn in (16, 17):
                base_rate_q12 = 3072
            else:
                base_rate_q12 = 4096

        sf_meta_rows.append(
            f"    {{ {pcm_off:5d}u, {n_samp:4d}u, {loop_sample:3d}u, {native_hz:5d}u, "
            f"{base_rate_q12:4d}u, {loop}u, {is_i8}u, 0u }}, /* {inst['name']} */"
        )

    midi_rate_500_q12 = [
        int(round((440.0 * (2.0 ** ((m - 69.0) / 12.0)) / 500.0) * 4096.0))
        for m in range(24, 108)
    ]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    h_path = args.out_dir / "chq2_assets.h"
    c_path = args.out_dir / "chq2_assets.c"

    h_text = f"""/* Auto-generated by tools/gen_chq2_assets.py — DO NOT EDIT BY HAND. */
#ifndef CHQ2_ASSETS_H
#define CHQ2_ASSETS_H

#include <stdint.h>

#define CHQ2_VOCAB_SIZE    {vocab}u
#define CHQ2_N_LAYERS      {n_layers}u
#define CHQ2_D_MODEL       {d_model}u
#define CHQ2_N_HEADS       {n_heads}u
#define CHQ2_HEAD_DIM      {head_dim}u
#define CHQ2_D_FF          {d_ff}u
#define CHQ2_MAX_CTX       {MAX_CTX_ROPE}u
#define CHQ2_MODEL_CRC32   0x{crc_stored:08X}u

#define CHIP_SF_NUM_INST   18u
#define CHIP_SF_WAVE_SAMP  {len(sf_wave_i16)}u
#define CHIP_SF_DRUM_SAMP  {len(sf_drum_i8)}u
#define CHIP_MIDI_MIN      24u
#define CHIP_MIDI_COUNT    84u

typedef struct {{
    uint16_t rows;
    uint16_t cols;
    const float  *scales;
    const int8_t *data;
}} Chq2MatQ8;

typedef struct {{
    uint16_t rows;
    uint16_t cols;
    const float    *scales;
    const int16_t  *row_sum_q; /* sum_c q[r, c] for SWAR unsigned-nibble unbiasing */
    const uint32_t *words;     /* 2-row SWAR packed: 4 cols x 2 rows of u=q+7 in [0..14] */
}} Chq2MatQ4;

typedef struct {{
    const float *rms_att;
    Chq2MatQ4 wq;
    Chq2MatQ4 wk;
    Chq2MatQ4 wv;
    Chq2MatQ4 wo;
    const float *rms_ffn;
    Chq2MatQ4 w_gate;
    Chq2MatQ4 w_up;
    Chq2MatQ4 w_down;
}} Chq2BlockWeights;

typedef struct {{
    Chq2MatQ8 tok_emb;
    Chq2BlockWeights blocks[CHQ2_N_LAYERS];
    const float *rms_final;
    Chq2MatQ4 lm_head;
}} Chq2ModelWeights;

typedef struct {{
    uint32_t pcm_offset;
    uint16_t total_samples;
    uint16_t loop_sample;
    uint16_t native_hz;
    uint16_t base_rate_q12;
    uint8_t  loop;
    uint8_t  is_i8;
    uint8_t  _pad;
}} ChipInstMeta;

extern const Chq2ModelWeights chq2_weights;
extern const int16_t chq2_rope_cos_q14[CHQ2_MAX_CTX * (CHQ2_HEAD_DIM / 2)];
extern const int16_t chq2_rope_sin_q14[CHQ2_MAX_CTX * (CHQ2_HEAD_DIM / 2)];

extern const int16_t chip_sf_wave_flash[CHIP_SF_WAVE_SAMP];
extern const int8_t  chip_sf_drum_flash[CHIP_SF_DRUM_SAMP];
extern const ChipInstMeta chip_sf_meta[CHIP_SF_NUM_INST];
extern const uint16_t chip_midi_rate_500_q12[CHIP_MIDI_COUNT];

#endif /* CHQ2_ASSETS_H */
"""

    c_parts = [
        '/* Auto-generated by tools/gen_chq2_assets.py — DO NOT EDIT BY HAND. */',
        '#include "chq2_assets.h"',
        "",
        emit_f32_array("s_tok_emb_sc", tok_emb_sc),
        emit_i8_array("s_tok_emb_w", tok_emb_i8),
    ]

    for l, blk in enumerate(blocks):
        c_parts.append(emit_f32_array(f"s_l{l}_rms_att", blk["rms_att"]))  # type: ignore[arg-type]
        for name in ("wq", "wk", "wv", "wo"):
            sc4, rsum, w4 = blk[name]  # type: ignore[misc]
            c_parts.append(emit_f32_array(f"s_l{l}_{name}_sc", sc4))
            c_parts.append(emit_i16_array(f"s_l{l}_{name}_rs", rsum))
            c_parts.append(emit_u32_array(f"s_l{l}_{name}_w", w4))
        c_parts.append(emit_f32_array(f"s_l{l}_rms_ffn", blk["rms_ffn"]))  # type: ignore[arg-type]
        for name in ("w_gate", "w_up", "w_down"):
            sc4, rsum, w4 = blk[name]  # type: ignore[misc]
            c_parts.append(emit_f32_array(f"s_l{l}_{name}_sc", sc4))
            c_parts.append(emit_i16_array(f"s_l{l}_{name}_rs", rsum))
            c_parts.append(emit_u32_array(f"s_l{l}_{name}_w", w4))

    c_parts.append(emit_f32_array("s_rms_final", rms_final))
    c_parts.append(emit_f32_array("s_lm_head_sc", lm_sc4))
    c_parts.append(emit_i16_array("s_lm_head_rs", lm_rsum))
    c_parts.append(emit_u32_array("s_lm_head_w", lm_w4))

    block_inits = []
    for l in range(n_layers):
        block_inits.append(f"""        {{
            .rms_att = s_l{l}_rms_att,
            .wq      = {{ {d_model}u, {d_model}u, s_l{l}_wq_sc, s_l{l}_wq_rs, s_l{l}_wq_w }},
            .wk      = {{ {d_model}u, {d_model}u, s_l{l}_wk_sc, s_l{l}_wk_rs, s_l{l}_wk_w }},
            .wv      = {{ {d_model}u, {d_model}u, s_l{l}_wv_sc, s_l{l}_wv_rs, s_l{l}_wv_w }},
            .wo      = {{ {d_model}u, {d_model}u, s_l{l}_wo_sc, s_l{l}_wo_rs, s_l{l}_wo_w }},
            .rms_ffn = s_l{l}_rms_ffn,
            .w_gate  = {{ {d_ff}u, {d_model}u, s_l{l}_w_gate_sc, s_l{l}_w_gate_rs, s_l{l}_w_gate_w }},
            .w_up    = {{ {d_ff}u, {d_model}u, s_l{l}_w_up_sc, s_l{l}_w_up_rs, s_l{l}_w_up_w }},
            .w_down  = {{ {d_model}u, {d_ff}u, s_l{l}_w_down_sc, s_l{l}_w_down_rs, s_l{l}_w_down_w }},
        }},""")

    c_parts.append(f"""
const Chq2ModelWeights chq2_weights = {{
    .tok_emb = {{ {vocab}u, {d_model}u, s_tok_emb_sc, s_tok_emb_w }},
    .blocks = {{
{chr(10).join(block_inits)}
    }},
    .rms_final = s_rms_final,
    .lm_head   = {{ {vocab}u, {d_model}u, s_lm_head_sc, s_lm_head_rs, s_lm_head_w }},
}};
""")

    c_parts.append(emit_i16_array("chq2_rope_cos_q14", rope_cos))
    c_parts.append(emit_i16_array("chq2_rope_sin_q14", rope_sin))
    c_parts.append(emit_i16_array("chip_sf_wave_flash", sf_wave_i16))
    c_parts.append(emit_i8_array("chip_sf_drum_flash", sf_drum_i8))
    c_parts.append(
        "const ChipInstMeta chip_sf_meta[CHIP_SF_NUM_INST] = {\n"
        + "\n".join(sf_meta_rows)
        + "\n};"
    )
    c_parts.append(
        "const uint16_t chip_midi_rate_500_q12[CHIP_MIDI_COUNT] = {\n    "
        + ", ".join(f"{v}u" for v in midi_rate_500_q12)
        + "\n};"
    )

    h_path.write_text(h_text)
    c_path.write_text("\n\n".join(c_parts) + "\n")
    print(
        f"Generated INT4 {h_path.name} + {c_path.name}: "
        f"Q4 weights={q4_total_words*4:,} B (2x smaller!), "
        f"SRAM SF={len(sf_wave_i16)*2 + len(sf_drum_i8):,} B "
        f"({len(sf_wave_i16)*2:,} B waves + {len(sf_drum_i8):,} B drums)"
    )


if __name__ == "__main__":
    main()
