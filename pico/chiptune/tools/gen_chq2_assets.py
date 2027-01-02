#!/usr/bin/env python3
"""Generate 4-byte-aligned C Flash asset tables for Pi Pico CHQ2-S.

Reads directly from:
  - ../../../snes/demos/wrong-decade/chiptune/chiptune_chq2_s.bin  (831,600 B INT8 Transformer)
  - ../../../snes/demos/wrong-decade/spc/out/spc_brr_data.bin      (10,692 B 18-inst Chip BRR)
  - ../../../snes/demos/wrong-decade/spc/out/spc_soundfont_meta.json

Outputs:
  - generated/chq2_assets.h
  - generated/chq2_assets.c
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import zlib
from pathlib import Path


MAX_CTX_ROPE = 192  # Precomputed RoPE cos/sin tables up to 192 tokens


def decode_brr(raw: bytes, start_off: int, end_off: int) -> list[int]:
    """Exact Sony S-DSP 4-filter integer BRR decoder (matches chip_engine.js)."""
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
    # Remove DC offset (matches chip_synth.js loadChipSoundfont)
    if out:
        mean = sum(out) / len(out)
        out = [max(-16384, min(16383, int(round(v - mean)))) for v in out]
    return out


def emit_i8_array(name: str, data: bytes, cols: int = 16) -> str:
    lines = [f"const int8_t __attribute__((aligned(4))) {name}[{len(data)}] = {{"]
    for i in range(0, len(data), cols):
        chunk = data[i : i + cols]
        vals = [str(b - 256 if b >= 128 else b) for b in chunk]
        lines.append("    " + ", ".join(vals) + ",")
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

    parser = argparse.ArgumentParser(description="Generate CHQ2-S + Chip Soundfont C Flash assets")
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
    blocks = []
    for _ in range(n_layers):
        blk = {
            "rms_att": read_f32(d_model),
            "wq": read_q8(d_model, d_model),
            "wk": read_q8(d_model, d_model),
            "wv": read_q8(d_model, d_model),
            "wo": read_q8(d_model, d_model),
            "rms_ffn": read_f32(d_model),
            "w_gate": read_q8(d_ff, d_model),
            "w_up": read_q8(d_ff, d_model),
            "w_down": read_q8(d_model, d_ff),
        }
        blocks.append(blk)
    rms_final = read_f32(d_model)
    lm_head_sc, lm_head_w = read_q8(vocab, d_model)
    assert off == len(raw), f"Trailing bytes: {off} != {len(raw)}"

    # Precompute RoPE cos/sin in Q14 int16 for fast integer rotation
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

    # Decode 18-instrument WRONG DECADE Chip BRR soundfont into Flash int16 PCM (38 KB)
    brr_raw = args.brr.read_bytes()
    meta = json.loads(args.meta.read_text())
    aram_brr = int(meta["aram_brr"])
    instruments = meta["instruments"]
    assert len(instruments) == 18

    sf_pcm: list[int] = []
    sf_meta_rows: list[str] = []
    for inst in instruments:
        start_off = int(inst["aram_start"]) - aram_brr
        end_off = start_off + int(inst["brr_bytes"])
        pcm = decode_brr(brr_raw, start_off, end_off)
        pcm_off = len(sf_pcm)
        sf_pcm.extend(pcm)
        n_samp = len(pcm)
        loop = 1 if inst["loop"] else 0
        loop_sample = int(inst["loop_sample"])
        if n_samp == 32:
            native_hz = 1000
            base_rate_q12 = 4096
        elif n_samp == 64 or loop_sample == 576:
            native_hz = 500
            base_rate_q12 = 4096
        else:
            native_hz = 32000
            srcn = int(inst["srcn"])
            if srcn == 14:
                base_rate_q12 = 2048  # 0.5x CRASH_CYM
            elif srcn in (16, 17):
                base_rate_q12 = 3072  # 0.75x KEY_STAB / OPEN_HAT
            else:
                base_rate_q12 = 4096
        sf_meta_rows.append(
            f"    {{ {pcm_off:5d}u, {n_samp:4d}u, {loop_sample:3d}u, {native_hz:5d}u, "
            f"{base_rate_q12:4d}u, {loop}u, {int(inst['adsr1']):3d}u, {int(inst['adsr2']):3d}u }}, "
            f"/* {inst['name']} */"
        )

    # Precompute MIDI 24..107 playback rates (Q12 relative to 500 Hz native -> 1000 Hz uses >>1)
    midi_rate_500_q12 = []
    for m in range(24, 108):
        hz = 440.0 * (2.0 ** ((m - 69.0) / 12.0))
        midi_rate_500_q12.append(int(round((hz / 500.0) * 4096.0)))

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
#define CHIP_SF_TOTAL_SAMP {len(sf_pcm)}u
#define CHIP_MIDI_MIN      24u
#define CHIP_MIDI_COUNT    84u

typedef struct {{
    uint16_t rows;
    uint16_t cols;
    const float  *scales;
    const int8_t *data;
}} Chq2MatQ8;

typedef struct {{
    const float *rms_att;
    Chq2MatQ8 wq;
    Chq2MatQ8 wk;
    Chq2MatQ8 wv;
    Chq2MatQ8 wo;
    const float *rms_ffn;
    Chq2MatQ8 w_gate;
    Chq2MatQ8 w_up;
    Chq2MatQ8 w_down;
}} Chq2BlockWeights;

typedef struct {{
    Chq2MatQ8 tok_emb;
    Chq2BlockWeights blocks[CHQ2_N_LAYERS];
    const float *rms_final;
    Chq2MatQ8 lm_head;
}} Chq2ModelWeights;

typedef struct {{
    uint32_t pcm_offset;
    uint16_t total_samples;
    uint16_t loop_sample;
    uint16_t native_hz;
    uint16_t base_rate_q12;
    uint8_t  loop;
    uint8_t  adsr1;
    uint8_t  adsr2;
}} ChipInstMeta;

extern const Chq2ModelWeights chq2_weights;
extern const int16_t chq2_rope_cos_q14[CHQ2_MAX_CTX * (CHQ2_HEAD_DIM / 2)];
extern const int16_t chq2_rope_sin_q14[CHQ2_MAX_CTX * (CHQ2_HEAD_DIM / 2)];

extern const int16_t chip_sf_pcm[CHIP_SF_TOTAL_SAMP];
extern const ChipInstMeta chip_sf_meta[CHIP_SF_NUM_INST];
extern const uint16_t chip_midi_rate_500_q12[CHIP_MIDI_COUNT];

#endif /* CHQ2_ASSETS_H */
"""

    c_parts = [
        '/* Auto-generated by tools/gen_chq2_assets.py — DO NOT EDIT BY HAND. */',
        '#include "chq2_assets.h"',
        "",
        emit_f32_array("s_tok_emb_sc", tok_emb_sc),
        emit_i8_array("s_tok_emb_w", tok_emb_w),
    ]

    for l, blk in enumerate(blocks):
        c_parts.append(emit_f32_array(f"s_l{l}_rms_att", blk["rms_att"]))
        for name in ("wq", "wk", "wv", "wo"):
            sc, w = blk[name]
            c_parts.append(emit_f32_array(f"s_l{l}_{name}_sc", sc))
            c_parts.append(emit_i8_array(f"s_l{l}_{name}_w", w))
        c_parts.append(emit_f32_array(f"s_l{l}_rms_ffn", blk["rms_ffn"]))
        for name in ("w_gate", "w_up", "w_down"):
            sc, w = blk[name]
            c_parts.append(emit_f32_array(f"s_l{l}_{name}_sc", sc))
            c_parts.append(emit_i8_array(f"s_l{l}_{name}_w", w))

    c_parts.append(emit_f32_array("s_rms_final", rms_final))
    c_parts.append(emit_f32_array("s_lm_head_sc", lm_head_sc))
    c_parts.append(emit_i8_array("s_lm_head_w", lm_head_w))

    block_inits = []
    for l in range(n_layers):
        block_inits.append(f"""        {{
            .rms_att = s_l{l}_rms_att,
            .wq      = {{ {d_model}u, {d_model}u, s_l{l}_wq_sc, s_l{l}_wq_w }},
            .wk      = {{ {d_model}u, {d_model}u, s_l{l}_wk_sc, s_l{l}_wk_w }},
            .wv      = {{ {d_model}u, {d_model}u, s_l{l}_wv_sc, s_l{l}_wv_w }},
            .wo      = {{ {d_model}u, {d_model}u, s_l{l}_wo_sc, s_l{l}_wo_w }},
            .rms_ffn = s_l{l}_rms_ffn,
            .w_gate  = {{ {d_ff}u, {d_model}u, s_l{l}_w_gate_sc, s_l{l}_w_gate_w }},
            .w_up    = {{ {d_ff}u, {d_model}u, s_l{l}_w_up_sc, s_l{l}_w_up_w }},
            .w_down  = {{ {d_model}u, {d_ff}u, s_l{l}_w_down_sc, s_l{l}_w_down_w }},
        }},""")

    c_parts.append(f"""
const Chq2ModelWeights chq2_weights = {{
    .tok_emb = {{ {vocab}u, {d_model}u, s_tok_emb_sc, s_tok_emb_w }},
    .blocks = {{
{chr(10).join(block_inits)}
    }},
    .rms_final = s_rms_final,
    .lm_head   = {{ {vocab}u, {d_model}u, s_lm_head_sc, s_lm_head_w }},
}};
""")

    c_parts.append(emit_i16_array("chq2_rope_cos_q14", rope_cos))
    c_parts.append(emit_i16_array("chq2_rope_sin_q14", rope_sin))
    c_parts.append(emit_i16_array("chip_sf_pcm", sf_pcm))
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
        f"Generated {h_path.name} + {c_path.name}: "
        f"CHQ2-S={len(raw):,} B (CRC32=0x{crc_stored:08X}), "
        f"ChipSF={len(sf_pcm):,} samples ({len(sf_pcm)*2:,} B Flash), "
        f"RoPE={len(rope_cos)*4:,} B Flash"
    )


if __name__ == "__main__":
    main()
