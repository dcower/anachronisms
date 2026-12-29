/**
 * Pure-JS KV-Cached Inference Engine for CHQ2 Polyphonic Transformer (S / M / L)
 * exported as per-row INT8 `chiptune_chq2.bin` (CHQ2 format + CRC-32).
 *
 * Self-contained 200-token polyphonic vocabulary matching `ml/chq2_vocab.py`:
 *   - 36 rich chords (triads, 7ths, sus2/sus4, secondary dominants, borrowed)
 *   - 8 arp modes (0: OFF .. 7: SHIMMER, including musical 16th-note arps)
 *   - Learned 4-voice polyphony: Lead + Harmony + Pitched Bass + Full Drums
 *   - Style conditioning (KEYGEN / NES / DEMO) & Mode (MINOR / MAJOR)
 */

import {
  ARC_PHRASES,
  TEMPERATURES,
  clampI8,
  crc16Ccitt,
} from "./chip_engine.js";

const CHQ2_MAGIC = "CHQ2";
const CHQ2_VERSION = 1;
const ROPE_THETA = 10000.0;
const RMS_EPS = 1e-6;
const TOP_K_CHQ2 = 16;

// =============================================================================
// Canonical 200-Token CHQ2 Vocabulary (matches ml/chq2_vocab.py exactly)
// =============================================================================

export const CHQ2_VOCAB_SIZE = 200;
export const CHQ2_PAD = 0;
export const CHQ2_BOS = 1;
export const CHQ2_EOS = 2;
export const CHQ2_BAR = 3;

export const CHQ2_STYLE_BASE = 4;
export const CHQ2_STYLE_KEYGEN = 4;
export const CHQ2_STYLE_NES = 5;
export const CHQ2_STYLE_DEMO = 6;
export const CHQ2_STYLE_CHIP = 7;
export const CHQ2_STYLE_NAMES = ["KEYGEN", "NES", "DEMO", "CHIP"];

export const CHQ2_MODE_BASE = 8;
export const CHQ2_MODE_MINOR = 8;
export const CHQ2_MODE_MAJOR = 9;
export const CHQ2_MODE_NAMES = ["MINOR", "MAJOR"];

export const CHQ2_SEC_BASE = 10;
export const CHQ2_SEC_INTRO = 10;
export const CHQ2_SEC_A = 11;
export const CHQ2_SEC_AP = 12;
export const CHQ2_SEC_B = 13;
export const CHQ2_SEC_BREAK = 14;
export const CHQ2_SEC_CLIMAX = 15;
export const CHQ2_SEC_NAMES = ["INTRO", "A", "A'", "B", "BREAK", "CLIMAX"];

export const CHQ2_TRK_LEAD = 16;
export const CHQ2_TRK_HARM = 17;
export const CHQ2_TRK_BASS = 18;
export const CHQ2_TRK_DRUM = 19;

export const CHQ2_CHORD_BASE = 20;
export const CHQ2_CHORDS = [
  { name: "Am",    arpRoot: 57, intervals: [0, 3, 7] },
  { name: "F",     arpRoot: 53, intervals: [0, 4, 7] },
  { name: "C",     arpRoot: 48, intervals: [0, 4, 7] },
  { name: "G",     arpRoot: 55, intervals: [0, 4, 7] },
  { name: "Dm",    arpRoot: 50, intervals: [0, 3, 7] },
  { name: "Em",    arpRoot: 52, intervals: [0, 3, 7] },
  { name: "E",     arpRoot: 52, intervals: [0, 4, 7] },
  { name: "E7",    arpRoot: 52, intervals: [0, 4, 7, 10] },
  { name: "Am7",   arpRoot: 57, intervals: [0, 3, 7, 10] },
  { name: "Fmaj7", arpRoot: 53, intervals: [0, 4, 7, 11] },
  { name: "Cmaj7", arpRoot: 48, intervals: [0, 4, 7, 11] },
  { name: "G7",    arpRoot: 55, intervals: [0, 4, 7, 10] },
  { name: "Dm7",   arpRoot: 50, intervals: [0, 3, 7, 10] },
  { name: "Em7",   arpRoot: 52, intervals: [0, 3, 7, 10] },
  { name: "Asus4", arpRoot: 57, intervals: [0, 5, 7] },
  { name: "Esus4", arpRoot: 52, intervals: [0, 5, 7] },
  { name: "Dsus4", arpRoot: 50, intervals: [0, 5, 7] },
  { name: "Csus2", arpRoot: 48, intervals: [0, 2, 7] },
  { name: "Gsus4", arpRoot: 55, intervals: [0, 5, 7] },
  { name: "D",     arpRoot: 50, intervals: [0, 4, 7] },
  { name: "D7",    arpRoot: 50, intervals: [0, 4, 7, 10] },
  { name: "A",     arpRoot: 57, intervals: [0, 4, 7] },
  { name: "A7",    arpRoot: 57, intervals: [0, 4, 7, 10] },
  { name: "Fm",    arpRoot: 53, intervals: [0, 3, 7] },
  { name: "Bb",    arpRoot: 58, intervals: [0, 4, 7] },
  { name: "Eb",    arpRoot: 51, intervals: [0, 4, 7] },
  { name: "Ab",    arpRoot: 56, intervals: [0, 4, 7] },
  { name: "Bdim",  arpRoot: 59, intervals: [0, 3, 6] },
  { name: "G#dim", arpRoot: 56, intervals: [0, 3, 6] },
  { name: "F#m",   arpRoot: 54, intervals: [0, 3, 7] },
  { name: "Bm",    arpRoot: 59, intervals: [0, 3, 7] },
  { name: "B7",    arpRoot: 59, intervals: [0, 4, 7, 10] },
  { name: "C_oct", arpRoot: 48, intervals: [0, 12] },
  { name: "G_oct", arpRoot: 55, intervals: [0, 12] },
  { name: "A_oct", arpRoot: 57, intervals: [0, 12] },
  { name: "D_oct", arpRoot: 50, intervals: [0, 12] },
].map((c) => ({
  ...c,
  arpXy: c.intervals.length === 2
    ? 0x0c
    : ((c.intervals[1] & 0x0f) << 4) | (c.intervals[2] & 0x0f),
}));
export const CHQ2_N_CHORDS = CHQ2_CHORDS.length; // 36

export const CHQ2_ARP_BASE = 56;
export const CHQ2_N_ARP = 8;
export const CHQ2_ARP_NAMES = ["OFF", "TRILL_16", "TRILL_8", "MEL_UP", "MEL_UPDN", "OCT_BOUNCE", "CHORD_8", "SHIMMER"];

export const CHQ2_REST = 64;
export const CHQ2_PITCH_BASE = 65;
export const CHQ2_PITCH_MIN_MIDI = 36;
export const CHQ2_TRACK_TOK_RANGE = {
  lead: [CHQ2_PITCH_BASE + (55 - 36), CHQ2_PITCH_BASE + (95 - 36)],
  harm: [CHQ2_PITCH_BASE + (48 - 36), CHQ2_PITCH_BASE + (88 - 36)],
  bass: [CHQ2_PITCH_BASE + (36 - 36), CHQ2_PITCH_BASE + (67 - 36)],
};

// S-DSP bitmasks: K=1, S=2, CH=4, OH=8, CR=16, TH=32, TM=64, TL=128
export const CHQ2_DRUM_BASE = 125;
export const CHQ2_DRUM_MASKS = [
  1, 2, 4, 8, 16, 1 | 4, 2 | 4, 1 | 8, 2 | 8, 1 | 16, 2 | 16, 1 | 2, 32, 64, 128, 1 | 128,
];
export const CHQ2_N_DRUM = CHQ2_DRUM_MASKS.length; // 16

export const CHQ2_DUR_BASE = 141; // 1..16 plain legato durations
export const CHQ2_DUR_FX_BASE = 157;

const _FX_DEFS = [
  ["cut",   [1, 2, 3, 4, 5, 6, 7, 8]],
  ["vib",   [2, 3, 4, 6, 8, 10, 12, 16]],
  ["slide", [1, 2, 3, 4, 6, 8, 12, 16]],
  ["acc",   [1, 2, 3, 4, 6, 8, 12, 16]],
];
export const CHQ2_DUR_FX_TABLE = [];
const _FX_DUR_BY_LEN = Array.from({ length: 17 }, () => []);
for (const [fx, durs] of _FX_DEFS) {
  for (const d of durs) {
    const tok = CHQ2_DUR_FX_BASE + CHQ2_DUR_FX_TABLE.length;
    CHQ2_DUR_FX_TABLE.push({ dur: d, fx });
    _FX_DUR_BY_LEN[d].push(tok);
  }
}

export const CHQ2_ENERGY_BASE = 189;

const FX_BYTE_MAP = {
  legato: 0x00,
  cut: 0xe3,
  vib: 0x44,
  slide: 0x34,
  acc: 0x92,
};

function decodeDurTok(tok) {
  if (tok >= CHQ2_DUR_BASE && tok < CHQ2_DUR_BASE + 16) {
    return { dur: tok - CHQ2_DUR_BASE + 1, fx: "legato" };
  }
  if (tok >= CHQ2_DUR_FX_BASE && tok < CHQ2_DUR_FX_BASE + CHQ2_DUR_FX_TABLE.length) {
    return CHQ2_DUR_FX_TABLE[tok - CHQ2_DUR_FX_BASE];
  }
  return { dur: 1, fx: "legato" };
}

function durAllowedIds(kind, evTok, remRows) {
  const ids = [];
  for (let d = 1; d <= remRows; d++) {
    ids.push(CHQ2_DUR_BASE + d - 1);
  }
  if (kind !== "drum" && evTok !== CHQ2_REST) {
    for (let d = 1; d <= remRows; d++) {
      const fxList = _FX_DUR_BY_LEN[d];
      for (let i = 0; i < fxList.length; i++) ids.push(fxList[i]);
    }
  }
  return ids;
}

const _EVENT_ALLOWED = {
  lead: (() => {
    const [lo, hi] = CHQ2_TRACK_TOK_RANGE.lead;
    const out = [CHQ2_REST];
    for (let t = lo; t <= hi; t++) out.push(t);
    return out;
  })(),
  harm: (() => {
    const [lo, hi] = CHQ2_TRACK_TOK_RANGE.harm;
    const out = [CHQ2_REST];
    for (let t = lo; t <= hi; t++) out.push(t);
    return out;
  })(),
  bass: (() => {
    const [lo, hi] = CHQ2_TRACK_TOK_RANGE.bass;
    const out = [CHQ2_REST];
    for (let t = lo; t <= hi; t++) out.push(t);
    return out;
  })(),
  drum: (() => {
    const out = [CHQ2_REST];
    for (let t = CHQ2_DRUM_BASE; t < CHQ2_DRUM_BASE + CHQ2_N_DRUM; t++) out.push(t);
    return out;
  })(),
};

const _SEC_ALLOWED = [10, 11, 12, 13, 14, 15];
const _CHORD_ALLOWED = Array.from({ length: CHQ2_N_CHORDS }, (_, i) => CHQ2_CHORD_BASE + i);
const _ARP_ALLOWED = Array.from({ length: CHQ2_N_ARP }, (_, i) => CHQ2_ARP_BASE + i);
const _TRK_SPEC = [
  [CHQ2_TRK_LEAD, "lead"],
  [CHQ2_TRK_HARM, "harm"],
  [CHQ2_TRK_BASS, "bass"],
  [CHQ2_TRK_DRUM, "drum"],
];

// =============================================================================
// CRC-32 & PRNG
// =============================================================================

let _crc32Table = null;
function crc32(u8, start = 0, end = u8.length) {
  if (!_crc32Table) {
    _crc32Table = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      let c = i;
      for (let k = 0; k < 8; k++) {
        c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
      }
      _crc32Table[i] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (let i = start; i < end; i++) {
    crc = _crc32Table[(crc ^ u8[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function seedRng32(seedU16) {
  let s = ((seedU16 & 0xffff) * 2654435761) >>> 0;
  if (s === 0) s = 0x9e3779b9;
  return s;
}

function nextFloat32(state) {
  let x = state.rng >>> 0;
  x ^= x << 13;
  x ^= x >>> 17;
  x ^= x << 5;
  state.rng = x >>> 0;
  return (state.rng >>> 0) / 4294967296.0;
}

// =============================================================================
// CHQ2 Binary Parser & Loader (48-byte header + FP32 norms + row-wise INT8)
// =============================================================================

export function parseChq2Weights(arrayBuffer) {
  const buf = arrayBuffer instanceof ArrayBuffer
    ? arrayBuffer
    : arrayBuffer.buffer.slice(arrayBuffer.byteOffset, arrayBuffer.byteOffset + arrayBuffer.byteLength);
  const u8 = new Uint8Array(buf);
  if (u8.byteLength < 64) {
    throw new Error(`Invalid CHQ2 file size: ${u8.byteLength}`);
  }
  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  if (magic !== CHQ2_MAGIC) {
    throw new Error(`Invalid CHQ2 magic: ${magic}`);
  }

  const view = new DataView(buf);
  const version = view.getUint32(4, true);
  const vocabSize = view.getUint32(8, true);
  const nLayers = view.getUint32(12, true);
  const dModel = view.getUint32(16, true);
  const nHeads = view.getUint32(20, true);
  const dFf = view.getUint32(24, true);
  const maxSeqLen = view.getUint32(28, true);
  const nParams = view.getUint32(32, true);
  const crcStored = view.getUint32(36, true);

  if (version !== CHQ2_VERSION) {
    throw new Error(`Unsupported CHQ2 version: ${version}`);
  }
  if (vocabSize !== CHQ2_VOCAB_SIZE) {
    throw new Error(`CHQ2 vocab mismatch: ${vocabSize} != ${CHQ2_VOCAB_SIZE}`);
  }
  const crcActual = crc32(u8, 48, u8.byteLength);
  if (crcActual !== crcStored) {
    throw new Error(`CHQ2 CRC32 mismatch: got 0x${crcActual.toString(16)}, expected 0x${crcStored.toString(16)}`);
  }

  let off = 48;
  const readF32 = (count) => {
    const out = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      out[i] = view.getFloat32(off + i * 4, true);
    }
    off += count * 4;
    return out;
  };
  const readQ8 = (rows, cols) => {
    const scales = readF32(rows);
    const data = new Int8Array(rows * cols);
    for (let i = 0; i < rows * cols; i++) {
      data[i] = (u8[off + i] << 24) >> 24;
    }
    off += rows * cols;
    return { rows, cols, scales, data };
  };

  const tokEmb = readQ8(vocabSize, dModel);
  const blocks = [];
  for (let l = 0; l < nLayers; l++) {
    blocks.push({
      rmsAtt: readF32(dModel),
      wq: readQ8(dModel, dModel),
      wk: readQ8(dModel, dModel),
      wv: readQ8(dModel, dModel),
      wo: readQ8(dModel, dModel),
      rmsFfn: readF32(dModel),
      wGate: readQ8(dFf, dModel),
      wUp: readQ8(dFf, dModel),
      wDown: readQ8(dModel, dFf),
    });
  }
  const rmsFinal = readF32(dModel);
  const lmHead = readQ8(vocabSize, dModel);

  if (off !== u8.byteLength) {
    throw new Error(`CHQ2 trailing bytes: parsed ${off} != total ${u8.byteLength}`);
  }

  // Build pair-wise (2i, 2i+1) RoPE cos/sin tables matching Python apply_rope
  const headDim = dModel / nHeads;
  const half = headDim >> 1;
  const invFreq = new Float32Array(half);
  for (let i = 0; i < half; i++) {
    invFreq[i] = 1.0 / Math.pow(ROPE_THETA, (i * 2.0) / headDim);
  }
  const ropeCos = new Float32Array(maxSeqLen * half);
  const ropeSin = new Float32Array(maxSeqLen * half);
  for (let p = 0; p < maxSeqLen; p++) {
    const base = p * half;
    for (let i = 0; i < half; i++) {
      const ang = p * invFreq[i];
      ropeCos[base + i] = Math.cos(ang);
      ropeSin[base + i] = Math.sin(ang);
    }
  }

  return {
    magic,
    version,
    vocabSize,
    nLayers,
    dModel,
    nHeads,
    headDim,
    dFf,
    maxSeqLen,
    nParams,
    bytes: u8.byteLength,
    crc32: crcStored,
    tokEmb,
    blocks,
    rmsFinal,
    lmHead,
    ropeCos,
    ropeSin,
  };
}

export async function loadChq2Model(url = "./chiptune_chq2.bin") {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`Failed to fetch ${url} (HTTP ${resp.status})`);
  const buf = await resp.arrayBuffer();
  return parseChq2Weights(buf);
}

// =============================================================================
// KV-Cached Transformer Forward Pass (Exact Math Parity with PyTorch)
// =============================================================================

function rmsNorm(out, x, weight, dim) {
  let sumSq = 0.0;
  for (let i = 0; i < dim; i++) {
    const v = x[i];
    sumSq += v * v;
  }
  const invRms = 1.0 / Math.sqrt(sumSq / dim + RMS_EPS);
  for (let i = 0; i < dim; i++) {
    out[i] = x[i] * invRms * weight[i];
  }
}

function matvecQ8(out, x, mat, rowStart = 0, rowEnd = mat.rows) {
  const { cols, scales, data } = mat;
  for (let r = rowStart; r < rowEnd; r++) {
    const rOff = r * cols;
    let acc = 0.0;
    for (let c = 0; c < cols; c++) {
      acc += data[rOff + c] * x[c];
    }
    out[r] = acc * scales[r];
  }
}

function applyRopePair(vec, ropeCos, ropeSin, pos, nHeads, headDim) {
  const half = headDim >> 1;
  const base = pos * half;
  for (let h = 0; h < nHeads; h++) {
    const hOff = h * headDim;
    for (let i = 0; i < half; i++) {
      const idx0 = hOff + i * 2;
      const idx1 = idx0 + 1;
      const x0 = vec[idx0];
      const x1 = vec[idx1];
      const c = ropeCos[base + i];
      const s = ropeSin[base + i];
      vec[idx0] = x0 * c - x1 * s;
      vec[idx1] = x0 * s + x1 * c;
    }
  }
}

export class TransformerChq2State {
  constructor(model) {
    this.model = model;
    const { nLayers, dModel, dFf, maxSeqLen, vocabSize } = model;
    this.kCaches = Array.from({ length: nLayers }, () => new Float32Array(maxSeqLen * dModel));
    this.vCaches = Array.from({ length: nLayers }, () => new Float32Array(maxSeqLen * dModel));
    this.x = new Float32Array(dModel);
    this.h = new Float32Array(dModel);
    this.q = new Float32Array(dModel);
    this.k = new Float32Array(dModel);
    this.v = new Float32Array(dModel);
    this.attOut = new Float32Array(dModel);
    this.proj = new Float32Array(dModel);
    this.gate = new Float32Array(dFf);
    this.up = new Float32Array(dFf);
    this.scores = new Float32Array(maxSeqLen);
    this.logits = new Float32Array(vocabSize);
    this.vis0 = new Int8Array(64);
    this.vis1 = new Int8Array(64);
    this.pos = 0;
  }

  reset() {
    this.pos = 0;
  }

  forwardStep(tokId, computeLogits = true, logitLo = 0, logitHi = this.model.vocabSize) {
    const m = this.model;
    const { nLayers, dModel, nHeads, headDim, dFf, ropeCos, ropeSin } = m;
    const pos = this.pos;
    if (pos >= m.maxSeqLen) {
      throw new Error(`CHQ2 KV cache overflow at pos=${pos}`);
    }

    // Embedding lookup (dequantized row-wise)
    const eMat = m.tokEmb;
    const eScale = eMat.scales[tokId];
    const eOff = tokId * dModel;
    for (let i = 0; i < dModel; i++) {
      this.x[i] = eMat.data[eOff + i] * eScale;
    }

    const invSqrtD = 1.0 / Math.sqrt(headDim);
    const cacheOff = pos * dModel;

    for (let l = 0; l < nLayers; l++) {
      const blk = m.blocks[l];
      const kc = this.kCaches[l];
      const vc = this.vCaches[l];

      rmsNorm(this.h, this.x, blk.rmsAtt, dModel);
      matvecQ8(this.q, this.h, blk.wq);
      matvecQ8(this.k, this.h, blk.wk);
      matvecQ8(this.v, this.h, blk.wv);

      applyRopePair(this.q, ropeCos, ropeSin, pos, nHeads, headDim);
      applyRopePair(this.k, ropeCos, ropeSin, pos, nHeads, headDim);

      for (let i = 0; i < dModel; i++) {
        kc[cacheOff + i] = this.k[i];
        vc[cacheOff + i] = this.v[i];
      }

      // Multi-head causal attention
      const seqLen = pos + 1;
      for (let hIdx = 0; hIdx < nHeads; hIdx++) {
        const hOff = hIdx * headDim;
        let maxSc = -1e30;
        for (let t = 0; t < seqLen; t++) {
          const tOff = t * dModel + hOff;
          let dot = 0.0;
          for (let d = 0; d < headDim; d++) {
            dot += this.q[hOff + d] * kc[tOff + d];
          }
          const sc = dot * invSqrtD;
          this.scores[t] = sc;
          if (sc > maxSc) maxSc = sc;
        }
        let denom = 0.0;
        for (let t = 0; t < seqLen; t++) {
          const w = Math.exp(this.scores[t] - maxSc);
          this.scores[t] = w;
          denom += w;
        }
        const invDenom = 1.0 / denom;
        for (let d = 0; d < headDim; d++) {
          let acc = 0.0;
          for (let t = 0; t < seqLen; t++) {
            acc += this.scores[t] * vc[t * dModel + hOff + d];
          }
          this.attOut[hOff + d] = acc * invDenom;
        }
      }

      matvecQ8(this.proj, this.attOut, blk.wo);
      for (let i = 0; i < dModel; i++) this.x[i] += this.proj[i];

      // SwiGLU FFN
      rmsNorm(this.h, this.x, blk.rmsFfn, dModel);
      matvecQ8(this.gate, this.h, blk.wGate);
      matvecQ8(this.up, this.h, blk.wUp);
      for (let i = 0; i < dFf; i++) {
        const g = this.gate[i];
        const silu = g / (1.0 + Math.exp(-g));
        this.gate[i] = silu * this.up[i];
      }
      matvecQ8(this.proj, this.gate, blk.wDown);
      for (let i = 0; i < dModel; i++) this.x[i] += this.proj[i];

      if (l === (nLayers >> 1) - 1) {
        for (let i = 0; i < 64; i++) this.vis0[i] = clampI8(Math.round(this.x[i] * 36.0));
      }
      if (l === nLayers - 1) {
        for (let i = 0; i < 64; i++) this.vis1[i] = clampI8(Math.round(this.x[i] * 36.0));
      }
    }

    this.pos = pos + 1;

    if (!computeLogits) return null;
    rmsNorm(this.h, this.x, m.rmsFinal, dModel);
    matvecQ8(this.logits, this.h, m.lmHead, logitLo, logitHi);
    return this.logits;
  }
}

function sampleFromAllowed(logits, allowed, temp, topK, rngState) {
  if (allowed.length === 1) return allowed[0];
  const invT = 1.0 / Math.max(1e-4, temp);

  let pairs = new Array(allowed.length);
  for (let i = 0; i < allowed.length; i++) {
    const id = allowed[i];
    pairs[i] = [id, logits[id] * invT];
  }
  if (topK > 0 && topK < pairs.length) {
    pairs.sort((a, b) => b[1] - a[1]);
    pairs = pairs.slice(0, topK);
  }
  let maxV = -1e30;
  for (let i = 0; i < pairs.length; i++) {
    if (pairs[i][1] > maxV) maxV = pairs[i][1];
  }
  let sum = 0.0;
  const probs = new Float64Array(pairs.length);
  for (let i = 0; i < pairs.length; i++) {
    const e = Math.exp(pairs[i][1] - maxV);
    probs[i] = e;
    sum += e;
  }
  let r = nextFloat32(rngState) * sum;
  for (let i = 0; i < pairs.length; i++) {
    r -= probs[i];
    if (r <= 0) return pairs[i][0];
  }
  return pairs[pairs.length - 1][0];
}

function stateCrc16(v0, v1) {
  const buf = new Uint8Array(128);
  for (let i = 0; i < 64; i++) {
    buf[i] = v0[i] & 0xff;
    buf[64 + i] = v1[i] & 0xff;
  }
  return crc16Ccitt(buf, 0, 128);
}

// =============================================================================
// CHQ2 Infinite Polyphonic Session (Exact Grammar + Smart KV Compaction)
// =============================================================================

export class Chq2InfiniteSession {
  constructor(model, seedU16 = 0x9e4e, tempIdx = 1, opts = {}) {
    this.model = model;
    this.tempIdx = tempIdx;
    this.styleOpt = opts.style || "auto"; // "auto" | "keygen" | "nes" | "demo"
    this.scaleOpt = opts.scale || "auto"; // "auto" | "minor" | "major"
    this.tf = new TransformerChq2State(model);
    this.reset(seedU16, opts);
  }

  reset(seedU16, opts = null) {
    if (opts) {
      if (opts.style) this.styleOpt = opts.style;
      if (opts.scale) this.scaleOpt = opts.scale;
    }
    this.seedU16 = seedU16 & 0xffff;
    this.rngState = { rng: seedRng32(this.seedU16) };
    this.tf.reset();

    // Pick concrete prompt style & mode
    let styleTok = CHQ2_STYLE_KEYGEN;
    if (this.styleOpt === "nes") styleTok = CHQ2_STYLE_NES;
    else if (this.styleOpt === "demo") styleTok = CHQ2_STYLE_DEMO;
    else if (this.styleOpt === "auto") {
      const r = this.seedU16 % 3;
      styleTok = r === 0 ? CHQ2_STYLE_KEYGEN : r === 1 ? CHQ2_STYLE_NES : CHQ2_STYLE_DEMO;
    }

    let modeTok = CHQ2_MODE_MINOR;
    if (this.scaleOpt === "major") modeTok = CHQ2_MODE_MAJOR;
    else if (this.scaleOpt === "auto") {
      modeTok = ((this.seedU16 >>> 2) & 1) === 0 ? CHQ2_MODE_MINOR : CHQ2_MODE_MAJOR;
    }

    const energyTok = CHQ2_ENERGY_BASE + 2; // HIGH
    this.prompt = [CHQ2_BOS, styleTok, modeTok, energyTok];
    this.styleName = CHQ2_STYLE_NAMES[styleTok - CHQ2_STYLE_BASE];
    this.modeName = CHQ2_MODE_NAMES[modeTok - CHQ2_MODE_BASE];

    this.hookABars = [];   // First 2 complete bars of phrase 0 (exact bar boundaries)
    this.barHistory = [];  // Ring buffer of last 4 complete bars
    this.curTok = null;
    this.phraseIndex = 0;
    this.globalBarIndex = 0;
    this.totalTokens = 0;

    // Prefill prompt tokens except the last (which triggers the first generated BAR)
    for (let i = 0; i < this.prompt.length - 1; i++) {
      this.tf.forwardStep(this.prompt[i], false);
    }
    this.curTok = this.prompt[this.prompt.length - 1];
  }

  setTemp(tempIdx) {
    this.tempIdx = Math.max(0, Math.min(TEMPERATURES.length - 1, tempIdx | 0));
  }

  _compactIfNeeded(curBarToks = null) {
    const isEmergency = curBarToks !== null;
    const limit = isEmergency ? (this.model.maxSeqLen - 16) : (this.model.maxSeqLen - 440);
    if (this.tf.pos < limit) return;

    let replay;
    if (isEmergency) {
      // Mid-bar emergency compaction: preserve prompt + last 2 complete bars + current partial bar
      replay = [...this.prompt];
      const recent = this.barHistory.slice(-2);
      for (const b of recent) {
        if (replay.length + b.length + curBarToks.length < this.model.maxSeqLen - 200) {
          replay.push(...b);
        }
      }
      replay.push(...curBarToks);
    } else {
      // Clean bar-boundary compaction: prompt + Hook A (up to 2 bars) + last 2 distinct complete bars
      replay = [...this.prompt];
      const chosen = [];
      for (const hb of this.hookABars.slice(0, 2)) {
        if (replay.length + hb.length <= this.model.maxSeqLen - 480) {
          replay.push(...hb);
          chosen.push(hb);
        }
      }
      const recent = this.barHistory.slice(-2);
      for (const rb of recent) {
        if (chosen.includes(rb)) continue;
        if (replay.length + rb.length <= this.model.maxSeqLen - 440) {
          replay.push(...rb);
        }
      }
    }

    this.tf.reset();
    for (let i = 0; i < replay.length - 1; i++) {
      this.tf.forwardStep(replay[i], false);
    }
    this.curTok = replay[replay.length - 1];
  }

  _stepFixed(tokId, outArr) {
    this._compactIfNeeded(outArr);
    this.tf.forwardStep(this.curTok, false);
    this.curTok = tokId;
    outArr.push(tokId);
  }

  _stepSample(allowed, temp, outArr, penaltyTok = -1, penaltyVal = 0.0) {
    this._compactIfNeeded(outArr);
    let lo = allowed[0];
    let hi = allowed[0];
    for (let i = 1; i < allowed.length; i++) {
      if (allowed[i] < lo) lo = allowed[i];
      if (allowed[i] > hi) hi = allowed[i];
    }
    const logits = this.tf.forwardStep(this.curTok, true, lo, hi + 1);
    if (penaltyTok >= lo && penaltyTok <= hi && penaltyVal > 0.0) {
      logits[penaltyTok] -= penaltyVal;
    }
    const chosen = sampleFromAllowed(logits, allowed, temp, TOP_K_CHQ2, this.rngState);
    this.curTok = chosen;
    outArr.push(chosen);
    this.totalTokens++;
    return chosen;
  }

  generateNextPhrase(_retryDepth = 0) {
    const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
    this._compactIfNeeded();

    const arcIdx = this.phraseIndex % ARC_PHRASES.length;
    const spec = ARC_PHRASES[arcIdx];
    const baseTemp = TEMPERATURES[this.tempIdx] || 0.72;
    const temp = arcIdx === 5 ? Math.min(1.16, baseTemp + 0.16) : Math.max(0.55, baseTemp + 0.08);
    const startToks = this.totalTokens;

    const bars = [];
    let lastLeadPitchTok = -1;
    let consecSameLead = 0;

    const ARC_SEC_TOKS = [
      CHQ2_SEC_A,
      CHQ2_SEC_AP,
      CHQ2_SEC_B,
      CHQ2_SEC_B,
      CHQ2_SEC_BREAK,
      CHQ2_SEC_B,
      CHQ2_SEC_CLIMAX,
      CHQ2_SEC_CLIMAX,
    ];
    const targetSecTok = ARC_SEC_TOKS[arcIdx] ?? CHQ2_SEC_A;

    for (let bi = 0; bi < 4; bi++) {
      const barToks = [];
      this._stepFixed(CHQ2_BAR, barToks);
      this._stepFixed(targetSecTok, barToks);
      const secTok = targetSecTok;
      const chordTok = this._stepSample(_CHORD_ALLOWED, temp, barToks);
      const arpTok = this._stepSample(_ARP_ALLOWED, temp, barToks);

      const chordIdx = Math.max(0, Math.min(CHQ2_N_CHORDS - 1, chordTok - CHQ2_CHORD_BASE));
      const chInfo = CHQ2_CHORDS[chordIdx];
      const arpMode = Math.max(0, Math.min(CHQ2_N_ARP - 1, arpTok - CHQ2_ARP_BASE));

      const leadRows = new Uint8Array(32);
      const counterRows = new Uint8Array(32);
      const bassRows = new Uint8Array(16);
      const drumRows = new Uint8Array(16);
      const bassPitches = [];
      let hasHarm = false;
      let hasBass = false;
      let hasDrum = false;
      let barLeadOnsets = 0;
      let barCurRest = 0;
      let barMaxRest = 0;
      const barLeadUniq = new Set();

      for (const [hdrTok, kind] of _TRK_SPEC) {
        this._stepFixed(hdrTok, barToks);
        let rem = 16;
        let row = 0;
        const evAllowed = _EVENT_ALLOWED[kind];

        while (rem > 0) {
          let penTok = -1;
          let penVal = 0.0;
          if (kind === "lead" && consecSameLead >= 3 && lastLeadPitchTok >= 0) {
            penTok = lastLeadPitchTok;
            penVal = 1.8 * (consecSameLead - 2);
          }
          const ev = this._stepSample(evAllowed, temp, barToks, penTok, penVal);
          const durAllowed = durAllowedIds(kind, ev, rem);
          const dt = this._stepSample(durAllowed, temp, barToks);
          const { dur, fx } = decodeDurTok(dt);

          if (kind === "lead") {
            if (ev === CHQ2_REST) {
              leadRows[row * 2] = 0x01;
              for (let k = 1; k < dur && row + k < 16; k++) leadRows[(row + k) * 2] = 0x01;
              barCurRest += dur;
              if (barCurRest > barMaxRest) barMaxRest = barCurRest;
            } else {
              barCurRest = 0;
              barLeadOnsets++;
              const midi = CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE);
              barLeadUniq.add(midi);
              if (ev === lastLeadPitchTok) consecSameLead++;
              else { lastLeadPitchTok = ev; consecSameLead = 1; }
              leadRows[row * 2] = midi;
              leadRows[row * 2 + 1] = FX_BYTE_MAP[fx] || 0;
            }
          } else if (kind === "harm") {
            if (ev === CHQ2_REST) {
              counterRows[row * 2] = 0x01;
              for (let k = 1; k < dur && row + k < 16; k++) counterRows[(row + k) * 2] = 0x01;
            } else {
              hasHarm = true;
              counterRows[row * 2] = CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE);
              counterRows[row * 2 + 1] = FX_BYTE_MAP[fx] || 0;
            }
          } else if (kind === "bass") {
            if (ev === CHQ2_REST) {
              bassRows[row] = 0x01;
              for (let k = 1; k < dur && row + k < 16; k++) bassRows[row + k] = 0x01;
            } else {
              hasBass = true;
              const midi = CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE);
              bassPitches.push(midi);
              const acc = (fx === "acc" || row % 4 === 0) ? 0x80 : 0x00;
              bassRows[row] = midi | acc;
            }
          } else if (kind === "drum") {
            if (ev !== CHQ2_REST) {
              hasDrum = true;
              const mask = CHQ2_DRUM_MASKS[ev - CHQ2_DRUM_BASE] || 0;
              drumRows[row] = mask;
            }
          }
          row += dur;
          rem -= dur;
        }
      }

      // Auto-center bass octave per bar so bass always sits punchily in C2..G3
      if (bassPitches.length > 0) {
        bassPitches.sort((a, b) => a - b);
        const med = bassPitches[bassPitches.length >> 1];
        if (med > 55) {
          for (let r = 0; r < 16; r++) {
            const b = bassRows[r];
            const n = b & 0x7f;
            if (n >= 0x20) {
              bassRows[r] = Math.max(36, n - 12) | (b & 0x80);
            }
          }
        }
      }

      const secName = CHQ2_SEC_NAMES[Math.max(0, Math.min(5, secTok - CHQ2_SEC_BASE))];
      bars.push({
        globalBarIndex: this.globalBarIndex++,
        nRows: 16,
        chord: {
          name: chInfo.name,
          arpRoot: chInfo.arpRoot,
          intervals: chInfo.intervals,
          arpXy: chInfo.arpXy,
        },
        chordTok,
        arpStyle: arpMode,
        chq2ArpMode: arpMode,
        secName,
        leadRows,
        counterRows: hasHarm ? counterRows : null,
        bassRows,
        drumRows,
        leadEn: true,
        echoEn: !hasHarm && spec.echo,
        arpEn: arpMode > 0,
        bassEn: hasBass,
        drumsEn: hasDrum,
        octDbl: false, // CHQ2 emits a real learned harmony voice!
        halfTime: false,
        dblHats: false,
        crashR0: bi === 0 && hasDrum && (arcIdx === 0 || arcIdx === 6),
        stabR0: spec.stabR0 && bi === 0,
        riserEn: spec.riserLast && bi === 3,
        restR15: false,
        stutterFill: false,
        fissionRoll: false,
        dropB4: false,
        finalStab: false,
        subSine: false,
        lowpass: spec.lowpass,
        arpOct: spec.arpOct || 0,
        trans: 0, // Keep learned key intact (user can transpose with Key dropdown)
      });

      // Only pin healthy melodic bars into hookABars so compaction never locks a blip/drone
      if (this.hookABars.length < 2 && barLeadOnsets >= 2 && barMaxRest <= 8 && barLeadUniq.size >= 2) {
        this.hookABars.push(barToks);
      }
      this.barHistory.push(barToks);
      if (this.barHistory.length > 4) this.barHistory.shift();
    }

    // Phrase-0 health check: deterministic single retry if opening phrase is degenerate
    if (this.phraseIndex === 0 && _retryDepth === 0) {
      let totN = 0;
      let maxR = 0;
      let curR = 0;
      const uniq = new Set();
      for (const b of bars) {
        for (let r = 0; r < 16; r++) {
          const n = b.leadRows[r * 2];
          if (n >= 0x20) { totN++; uniq.add(n); curR = 0; }
          else if (n === 0x01) { curR++; if (curR > maxR) maxR = curR; }
        }
      }
      if (uniq.size < 3 || maxR >= 10 || totN < 6) {
        this.reset((this.seedU16 ^ 0x5a3c) & 0xffff);
        return this.generateNextPhrase(1);
      }
    }

    const genMs = (typeof performance !== "undefined" ? performance.now() : Date.now()) - t0;
    const h0Snapshot = new Int8Array(this.tf.vis0);
    const h1Snapshot = new Int8Array(this.tf.vis1);

    const phrase = {
      phraseIndex: this.phraseIndex,
      arcIdx,
      sectionName: `${this.styleName} · ${this.modeName === "MINOR" ? "MIN" : "MAJ"}`,
      bank: spec.bank,
      accentColor: spec.color,
      trans: 0,
      bars,
      chordNames: bars.map((b) => b.chord.name),
      arpStyle: bars[0].chq2ArpMode,
      styleName: this.styleName,
      modeName: this.modeName,
      tokensEmitted: this.totalTokens - startToks,
      genMs,
      h0Snapshot,
      h1Snapshot,
      stateCrc: stateCrc16(h0Snapshot, h1Snapshot),
    };

    this.phraseIndex++;
    return phrase;
  }
}

export function composeFullSongChq2(model, seedU16, tempIdx = 1, opts = {}) {
  const session = new Chq2InfiniteSession(model, seedU16, tempIdx, opts);
  const phrases = [];
  for (let i = 0; i < 8; i++) {
    phrases.push(session.generateNextPhrase());
  }
  return phrases;
}
