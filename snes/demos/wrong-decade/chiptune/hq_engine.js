/**
 * Pure-JS KV-Cached Inference Engine for CHIP_HQ_v1 (1.52M-param Causal Transformer)
 * exported as per-row INT8 `chiptune_hq.bin` (CHQ1 format + CRC-32).
 *
 * Shares the exact 112-token vocabulary, ARC_PHRASES macro-arc, and ARAM
 * detokenizers with `chip_engine.js` so the UI and 18-instrument S-DSP BRR synth
 * can switch live between SNES (38K ternary MinGRU) and HQ (1.52M Transformer).
 */

import {
  CHORD_BASE,
  CHORD_NAMES,
  ARP_STYLE_BASE,
  BASS_WORD_BASE,
  DRUM_GROOVE_BASE,
  MEL_PITCH_BASE,
  MEL_REST_TOK,
  MEL_DUR_BASE,
  N_CHORDS,
  N_ARP_STYLES,
  N_BASS_WORDS,
  N_DRUM_GROOVE,
  N_DRUM_WORDS,
  N_MEL_PITCHES,
  N_MEL_DUR_FX,
  ROLE_CHORDS_A,
  ROLE_CHORDS_B,
  ROLE_ARP,
  ROLE_BASS_A,
  ROLE_BASS_B,
  ROLE_DRUMS_A,
  ROLE_DRUMS_B,
  ROLE_DRUM_FILL,
  ROLE_LEAD_A,
  ROLE_LEAD_B,
  ROLE_LEAD_AP,
  ROLE_COUNTER,
  ROLE_OUTRO,
  DEFAULT_TEMP,
  TEMPERATURES,
  ARC_PHRASES,
  clampI8,
  crc16Ccitt,
  decodeChordsAram,
  decodeBassAram,
  decodeDrums1Bar,
  decodeDrums4Bar,
  decodeMelodyBar,
} from "./chip_engine.js";

const CHQ_MAGIC = "CHQ1";
const CHQ_VERSION = 1;
const ROPE_THETA = 10000.0;
const RMS_EPS = 1e-5;
const TOP_K_HQ = 12;

// =============================================================================
// CRC-32 (matches Python zlib.crc32)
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

// =============================================================================
// Deterministic PRNG (xorshift32)
// =============================================================================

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
// CHQ1 Binary Parser & Loader
// =============================================================================

export function parseHqWeights(arrayBuffer) {
  const buf = arrayBuffer instanceof ArrayBuffer
    ? arrayBuffer
    : arrayBuffer.buffer.slice(arrayBuffer.byteOffset, arrayBuffer.byteOffset + arrayBuffer.byteLength);
  const u8 = new Uint8Array(buf);
  if (u8.byteLength < 64) {
    throw new Error(`Invalid CHQ1 file size: ${u8.byteLength}`);
  }

  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  if (magic !== CHQ_MAGIC) {
    throw new Error(`Invalid CHQ1 magic: ${magic}`);
  }

  const view = new DataView(buf);
  const version = view.getUint16(4, true);
  const nLayers = view.getUint16(6, true);
  const dModel = view.getUint16(8, true);
  const nHeads = view.getUint16(10, true);
  const dFf = view.getUint16(12, true);
  const vocabSize = view.getUint16(14, true);
  const mOut = view.getUint16(16, true);
  const maxSeqLen = view.getUint16(18, true);
  const nParams = view.getUint32(20, true);
  const crcStored = view.getUint32(24, true);

  if (version !== CHQ_VERSION) {
    throw new Error(`Unsupported CHQ1 version: ${version}`);
  }

  const crcCalc = crc32(u8, 64, u8.byteLength);
  if (crcCalc !== crcStored) {
    throw new Error(
      `chiptune_hq.bin CRC32 mismatch: 0x${crcCalc.toString(16)} != 0x${crcStored.toString(16)}`
    );
  }

  const headDim = dModel / nHeads;
  const halfDim = headDim / 2;
  let off = 64;

  const readF32 = (n) => {
    const out = new Float32Array(n);
    const bytes = n * 4;
    for (let i = 0; i < n; i++) out[i] = view.getFloat32(off + i * 4, true);
    off += bytes;
    return out;
  };

  const readQMat = (rows, cols) => {
    const n = rows * cols;
    const q = new Int8Array(buf, off, n);
    off += n;
    const scales = readF32(rows);
    return { rows, cols, q, scales };
  };

  const emb = readQMat(vocabSize, dModel);
  const layers = [];
  for (let l = 0; l < nLayers; l++) {
    const rmsAtt = readF32(dModel);
    const wq = readQMat(dModel, dModel);
    const wk = readQMat(dModel, dModel);
    const wv = readQMat(dModel, dModel);
    const wo = readQMat(dModel, dModel);
    const rmsFfn = readF32(dModel);
    const wGate = readQMat(dFf, dModel);
    const wUp = readQMat(dFf, dModel);
    const wDown = readQMat(dModel, dFf);
    layers.push({ rmsAtt, wq, wk, wv, wo, rmsFfn, wGate, wUp, wDown });
  }
  const rmsFinal = readF32(dModel);
  const lmHead = readQMat(mOut, dModel);
  const lmBias = readF32(mOut);

  if (off !== u8.byteLength) {
    throw new Error(`CHQ1 trailing bytes: ${u8.byteLength - off}`);
  }

  // Precompute RoPE cos/sin tables [maxSeqLen * halfDim]
  const ropeCos = new Float32Array(maxSeqLen * halfDim);
  const ropeSin = new Float32Array(maxSeqLen * halfDim);
  const invFreq = new Float32Array(halfDim);
  for (let i = 0; i < halfDim; i++) {
    invFreq[i] = 1.0 / Math.pow(ROPE_THETA, (2.0 * i) / headDim);
  }
  for (let p = 0; p < maxSeqLen; p++) {
    const base = p * halfDim;
    for (let i = 0; i < halfDim; i++) {
      const a = p * invFreq[i];
      ropeCos[base + i] = Math.cos(a);
      ropeSin[base + i] = Math.sin(a);
    }
  }

  return {
    magic,
    version,
    nLayers,
    dModel,
    nHeads,
    headDim,
    halfDim,
    dFf,
    vocabSize,
    mOut,
    maxSeqLen,
    nParams,
    crc32: crcStored,
    bytes: u8.byteLength,
    emb,
    layers,
    rmsFinal,
    lmHead,
    lmBias,
    ropeCos,
    ropeSin,
  };
}

export async function loadHqModel(url = "./chiptune_hq.bin") {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`Failed to fetch ${url} (HTTP ${resp.status})`);
  const buf = await resp.arrayBuffer();
  return parseHqWeights(buf);
}

// =============================================================================
// Fast Allocation-Free INT8 Transformer Kernels
// =============================================================================

function rmsNorm(out, x, w, dim) {
  let ss = 0.0;
  for (let i = 0; i < dim; i++) {
    const v = x[i];
    ss += v * v;
  }
  const inv = 1.0 / Math.sqrt(ss / dim + RMS_EPS);
  for (let i = 0; i < dim; i++) {
    out[i] = x[i] * inv * w[i];
  }
}

function matvecQ(out, mat, x, lo = 0, hi = mat.rows - 1) {
  const cols = mat.cols;
  const q = mat.q;
  const scales = mat.scales;
  for (let r = lo; r <= hi; r++) {
    const off = r * cols;
    let acc = 0.0;
    for (let c = 0; c < cols; c++) {
      acc += q[off + c] * x[c];
    }
    out[r] = acc * scales[r];
  }
}

function applyRopeInPlace(vec, cosArr, sinArr, cosBase, nHeads, headDim, halfDim) {
  for (let h = 0; h < nHeads; h++) {
    const hBase = h * headDim;
    for (let i = 0; i < halfDim; i++) {
      const x0 = vec[hBase + i];
      const x1 = vec[hBase + halfDim + i];
      const c = cosArr[cosBase + i];
      const s = sinArr[cosBase + i];
      vec[hBase + i] = x0 * c - x1 * s;
      vec[hBase + halfDim + i] = x0 * s + x1 * c;
    }
  }
}

export class TransformerHqState {
  constructor(model) {
    this.model = model;
    const { nLayers, dModel, nHeads, headDim, dFf, maxSeqLen, mOut } = model;

    this.pos = 0;
    this.kCache = [];
    this.vCache = [];
    for (let l = 0; l < nLayers; l++) {
      this.kCache.push(new Float32Array(maxSeqLen * nHeads * headDim));
      this.vCache.push(new Float32Array(maxSeqLen * nHeads * headDim));
    }

    // Reusable scratch buffers
    this.x = new Float32Array(dModel);
    this.h = new Float32Array(dModel);
    this.q = new Float32Array(dModel);
    this.k = new Float32Array(dModel);
    this.v = new Float32Array(dModel);
    this.attOut = new Float32Array(dModel);
    this.woOut = new Float32Array(dModel);
    this.ffGate = new Float32Array(dFf);
    this.ffUp = new Float32Array(dFf);
    this.ffDown = new Float32Array(dModel);
    this.scores = new Float32Array(maxSeqLen);
    this.logits = new Float32Array(mOut);

    // Compact visualizer summary (128 int8 slots for heatmap compatibility)
    this.vis0 = new Int8Array(64);
    this.vis1 = new Int8Array(64);
  }

  reset() {
    this.pos = 0;
    this.vis0.fill(0);
    this.vis1.fill(0);
  }

  forwardStep(tok, computeLogits = false, lo = 0, hi = this.model.mOut - 1) {
    const m = this.model;
    const { nLayers, dModel, nHeads, headDim, halfDim, dFf, emb, ropeCos, ropeSin } = m;
    const p = this.pos;
    const invSqrtD = 1.0 / Math.sqrt(headDim);

    // Dequantize embedding
    const eOff = tok * dModel;
    const eScale = emb.scales[tok];
    for (let i = 0; i < dModel; i++) {
      this.x[i] = emb.q[eOff + i] * eScale;
    }

    const cosBase = p * halfDim;
    const seqLen = p + 1;

    for (let l = 0; l < nLayers; l++) {
      const blk = m.layers[l];
      rmsNorm(this.h, this.x, blk.rmsAtt, dModel);
      matvecQ(this.q, blk.wq, this.h);
      matvecQ(this.k, blk.wk, this.h);
      matvecQ(this.v, blk.wv, this.h);

      applyRopeInPlace(this.q, ropeCos, ropeSin, cosBase, nHeads, headDim, halfDim);
      applyRopeInPlace(this.k, ropeCos, ropeSin, cosBase, nHeads, headDim, halfDim);

      const kc = this.kCache[l];
      const vc = this.vCache[l];
      const kvOff = p * dModel;
      kc.set(this.k, kvOff);
      vc.set(this.v, kvOff);

      // Multi-head causal attention over 0..p
      this.attOut.fill(0);
      for (let h = 0; h < nHeads; h++) {
        const hBase = h * headDim;
        let maxS = -1e30;
        for (let t = 0; t < seqLen; t++) {
          const tBase = t * dModel + hBase;
          let dot = 0.0;
          for (let d = 0; d < headDim; d++) {
            dot += this.q[hBase + d] * kc[tBase + d];
          }
          const s = dot * invSqrtD;
          this.scores[t] = s;
          if (s > maxS) maxS = s;
        }
        let sumE = 0.0;
        for (let t = 0; t < seqLen; t++) {
          const e = Math.exp(this.scores[t] - maxS);
          this.scores[t] = e;
          sumE += e;
        }
        const invSum = 1.0 / sumE;
        for (let t = 0; t < seqLen; t++) {
          const w = this.scores[t] * invSum;
          const tBase = t * dModel + hBase;
          for (let d = 0; d < headDim; d++) {
            this.attOut[hBase + d] += w * vc[tBase + d];
          }
        }
      }

      matvecQ(this.woOut, blk.wo, this.attOut);
      for (let i = 0; i < dModel; i++) {
        this.x[i] += this.woOut[i];
      }

      // SwiGLU FFN
      rmsNorm(this.h, this.x, blk.rmsFfn, dModel);
      matvecQ(this.ffGate, blk.wGate, this.h);
      matvecQ(this.ffUp, blk.wUp, this.h);
      for (let i = 0; i < dFf; i++) {
        const g = this.ffGate[i];
        const silu = g / (1.0 + Math.exp(-g));
        this.ffGate[i] = silu * this.ffUp[i];
      }
      matvecQ(this.ffDown, blk.wDown, this.ffGate);
      for (let i = 0; i < dModel; i++) {
        this.x[i] += this.ffDown[i];
      }

      if (l === 2) {
        for (let i = 0; i < 64; i++) this.vis0[i] = clampI8(Math.round(this.x[i] * 42));
      }
    }

    for (let i = 0; i < 64; i++) this.vis1[i] = clampI8(Math.round(this.x[i] * 42));
    this.pos++;

    if (!computeLogits) return null;
    rmsNorm(this.h, this.x, m.rmsFinal, dModel);
    matvecQ(this.logits, m.lmHead, this.h, lo, hi);
    for (let v = lo; v <= hi; v++) {
      this.logits[v] += m.lmBias[v];
    }
    return this.logits;
  }
}

function sampleTopKHq(logits, lo, hi, temp, topK, rngState) {
  const kLim = Math.min(topK, hi - lo + 1);
  const invT = 1.0 / Math.max(0.05, temp);
  const topVals = [];
  const topIds = [];

  for (let v = lo; v <= hi; v++) {
    const val = logits[v] * invT;
    let ins = false;
    for (let i = 0; i < topVals.length; i++) {
      if (val > topVals[i]) {
        topVals.splice(i, 0, val);
        topIds.splice(i, 0, v);
        ins = true;
        break;
      }
    }
    if (!ins && topVals.length < kLim) {
      topVals.push(val);
      topIds.push(v);
    }
    if (topVals.length > kLim) {
      topVals.pop();
      topIds.pop();
    }
  }

  const maxV = topVals[0];
  let sumE = 0.0;
  const probs = new Float64Array(topVals.length);
  for (let i = 0; i < topVals.length; i++) {
    const e = Math.exp(topVals[i] - maxV);
    probs[i] = e;
    sumE += e;
  }
  const u = nextFloat32(rngState) * sumE;
  let acc = 0.0;
  for (let i = 0; i < probs.length; i++) {
    acc += probs[i];
    if (acc >= u) return topIds[i];
  }
  return topIds[topIds.length - 1];
}

function stateCrc16Hq(v0, v1) {
  const raw = new Uint8Array(128);
  for (let i = 0; i < 64; i++) raw[i] = v0[i] & 0xff;
  for (let i = 0; i < 64; i++) raw[64 + i] = v1[i] & 0xff;
  return crc16Ccitt(raw);
}

// =============================================================================
// HqInfiniteChipSession (Drop-in Replacement for InfiniteChipSession)
// =============================================================================

export class HqInfiniteChipSession {
  constructor(model, vocab, seedU16 = 0x9e4e, tempIdx = DEFAULT_TEMP) {
    this.model = model;
    this.vocab = vocab;
    this.tempIdx = tempIdx;
    this.tf = new TransformerHqState(model);
    this.reset(seedU16);
  }

  reset(seedU16) {
    this.seedU16 = seedU16 & 0xffff;
    this.rngState = { rng: seedRng32(this.seedU16) };
    this.tf.reset();
    this.tokenHistory = [];
    this.hookATokens = [];
    this.curTok = null;
    this.phraseIndex = 0;
    this.globalBarIndex = 0;
    this.totalTokens = 0;
    this.totalSteps = 0;

    this.chordsAToks = null;
    this.chordsBToks = null;
    this.arpStyleA = 0;
    this.arpStyleB = 0;
    this.bassAToks = null;
    this.bassBToks = null;
    this.drumsAToks = null;
    this.drumsBToks = null;
    this.drumsFillToks = null;
  }

  setTemp(tempIdx) {
    this.tempIdx = Math.max(0, Math.min(TEMPERATURES.length - 1, tempIdx | 0));
  }

  _compactIfNeeded() {
    // Compact KV cache strictly inside the trained 0..440 RoPE range:
    // retain Hook A anchor (84 tok) + recent phrase (~80 tok) = ~164 tok.
    if (this.tf.pos < 360) return;
    const keepTail = this.tokenHistory.slice(-80);
    const keepHead = this.hookATokens.slice(0, 84);
    const compacted = keepHead.concat(keepTail);

    this.tf.reset();
    this.tokenHistory = [];
    for (let i = 0; i < compacted.length; i++) {
      this.tf.forwardStep(compacted[i], false);
      this.tokenHistory.push(compacted[i]);
    }
  }

  _feedPrefix(tok) {
    this._compactIfNeeded();
    this.tf.forwardStep(tok, false);
    this.tokenHistory.push(tok);
    this.totalSteps++;
  }

  _stepSample(tok, lo, hi, temp) {
    this._compactIfNeeded();
    const logits = this.tf.forwardStep(tok, true, lo, hi);
    this.tokenHistory.push(tok);
    const chosen = sampleTopKHq(logits, lo, hi, temp, TOP_K_HQ, this.rngState);
    this.totalSteps++;
    this.totalTokens++;
    return chosen;
  }

  _pushCond(condTok) {
    if (this.curTok !== null) this._feedPrefix(this.curTok);
    this.curTok = condTok;
  }

  _emitFixed(roleTok, count, lo, hi, temp) {
    this._pushCond(roleTok);
    const out = [];
    for (let i = 0; i < count; i++) {
      const nxt = this._stepSample(this.curTok, lo, hi, temp);
      out.push(nxt);
      this.curTok = nxt;
    }
    return out;
  }

  _emitMelodyBar(chordTok, maxEvents, temp, roleTok = null) {
    if (roleTok !== null) this._pushCond(roleTok);
    this._pushCond(chordTok);
    const events = [];
    let row = 0;
    let ev = 0;
    while (row < 16 && ev < maxEvents) {
      const pt = this._stepSample(this.curTok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1, temp);
      this.curTok = pt;
      const dHi = pt === MEL_REST_TOK ? MEL_DUR_BASE + 5 : MEL_DUR_BASE + N_MEL_DUR_FX - 1;
      const dt = this._stepSample(this.curTok, MEL_DUR_BASE, dHi, temp);
      this.curTok = dt;
      events.push([pt, dt]);
      const dRows = this.vocab.durFxTable[dt - MEL_DUR_BASE].dur;
      const eff = ev === maxEvents - 1 ? 16 - row : Math.min(dRows, 16 - row);
      row += eff;
      ev++;
    }
    return events;
  }

  generateNextPhrase() {
    const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
    const arcIdx = this.phraseIndex % ARC_PHRASES.length;
    const spec = ARC_PHRASES[arcIdx];
    const startTokens = this.totalTokens;

    const baseTemp = TEMPERATURES[this.tempIdx] || 0.72;
    const temp = arcIdx === 5 ? Math.min(1.15, baseTemp + 0.16) : baseTemp;

    let chordToks;
    let arpStyle;
    let bassToks;
    let drumToks;
    let fillToks;
    let leadBars;
    let counterBars = null;
    let leadCaps = [7, 7, 7, 7];

    const v = this.vocab;

    if (arcIdx === 0) {
      this.chordsAToks = this._emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, temp);
      const arpToks = this._emitFixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, temp);
      this.arpStyleA = arpToks[0] - ARP_STYLE_BASE;
      this.arpStyleB = arpToks[1] - ARP_STYLE_BASE;
      this.bassAToks = this._emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, temp);
      this.drumsAToks = this._emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, temp);
      this.drumsFillToks = this._emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, temp);
      leadBars = [
        this._emitMelodyBar(this.chordsAToks[0], 7, temp, ROLE_LEAD_A),
        this._emitMelodyBar(this.chordsAToks[1], 7, temp),
        this._emitMelodyBar(this.chordsAToks[2], 7, temp),
        this._emitMelodyBar(this.chordsAToks[3], 7, temp),
      ];
      if (this.hookATokens.length === 0) {
        this.hookATokens = this.tokenHistory.slice(0, 84);
      }
      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 1) {
      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadBars = [
        this._emitMelodyBar(chordToks[0], 7, temp, ROLE_LEAD_A),
        this._emitMelodyBar(chordToks[1], 7, temp),
        this._emitMelodyBar(chordToks[2], 7, temp),
        this._emitMelodyBar(chordToks[3], 7, temp),
      ];
      counterBars = [
        null,
        null,
        this._emitMelodyBar(chordToks[2], 3, temp, ROLE_COUNTER),
        this._emitMelodyBar(chordToks[3], 3, temp),
      ];
    } else if (arcIdx === 2) {
      this.chordsBToks = this._emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, temp);
      const arpToks = this._emitFixed(ROLE_ARP, 1, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, temp);
      this.arpStyleB = arpToks[0] - ARP_STYLE_BASE;
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, temp);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, temp);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, temp, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, temp),
        this._emitMelodyBar(this.chordsBToks[2], 6, temp),
        this._emitMelodyBar(this.chordsBToks[3], 6, temp),
      ];
      chordToks = this.chordsBToks;
      arpStyle = this.arpStyleB;
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 3) {
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, temp);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, temp);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, temp, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, temp),
        this._emitMelodyBar(this.chordsBToks[2], 6, temp),
        this._emitMelodyBar(this.chordsBToks[3], 6, temp),
      ];
      chordToks = this.chordsBToks;
      arpStyle = this.arpStyleB;
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 4) {
      chordToks = this.chordsAToks;
      arpStyle = 1;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadCaps = [5, 5, 5, 5];
      leadBars = [
        this._emitMelodyBar(chordToks[0], 5, temp, ROLE_LEAD_A),
        this._emitMelodyBar(chordToks[1], 5, temp),
        this._emitMelodyBar(chordToks[2], 5, temp),
        this._emitMelodyBar(chordToks[3], 5, temp),
      ];
    } else if (arcIdx === 5) {
      // Re-attend directly to Hook A anchor + fresh elevated-temp B variation
      this.chordsBToks = this._emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, temp);
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, temp);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, temp);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, temp, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, temp),
        this._emitMelodyBar(this.chordsBToks[2], 6, temp),
        this._emitMelodyBar(this.chordsBToks[3], 6, temp),
      ];
      chordToks = this.chordsBToks;
      arpStyle = 0;
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 6) {
      this.chordsAToks = this._emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, temp);
      const arpToks = this._emitFixed(ROLE_ARP, 1, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, temp);
      this.arpStyleA = arpToks[0] - ARP_STYLE_BASE;
      this.bassAToks = this._emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, temp);
      this.drumsAToks = this._emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, temp);
      this.drumsFillToks = this._emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, temp);
      leadBars = [
        this._emitMelodyBar(this.chordsAToks[0], 7, temp, ROLE_LEAD_A),
        this._emitMelodyBar(this.chordsAToks[1], 7, temp),
        this._emitMelodyBar(this.chordsAToks[2], 7, temp),
        this._emitMelodyBar(this.chordsAToks[3], 7, temp),
      ];
      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
    } else {
      chordToks = this.chordsAToks;
      arpStyle = 0;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadCaps = [4, 4, 4, 5];
      leadBars = [
        this._emitMelodyBar(chordToks[0], 4, temp, ROLE_OUTRO),
        this._emitMelodyBar(chordToks[1], 4, temp),
        this._emitMelodyBar(chordToks[2], 4, temp),
        this._emitMelodyBar(chordToks[3], 5, temp),
      ];
      counterBars = [
        null,
        null,
        this._emitMelodyBar(chordToks[2], 3, temp, ROLE_COUNTER),
        this._emitMelodyBar(chordToks[3], 3, temp),
      ];
    }

    const bassBuf = decodeBassAram(bassToks, chordToks, v);
    const fillBuf = decodeDrums1Bar(fillToks, v);
    const drumsBuf = decodeDrums4Bar(decodeDrums1Bar(drumToks, v), fillBuf);

    const bars = [];
    for (let i = 0; i < 4; i++) {
      const chTok = chordToks[i];
      const chInfo = v.chordTable[chTok - CHORD_BASE];
      const leadRows = decodeMelodyBar(leadBars[i], leadCaps[i], v);
      const counterRows = counterBars && counterBars[i] ? decodeMelodyBar(counterBars[i], 3, v) : null;

      bars.push({
        globalBarIndex: this.globalBarIndex++,
        nRows: 16,
        chord: {
          arpRoot: chInfo.arpRoot,
          arpXy: chInfo.arpXy,
          name: CHORD_NAMES[chTok - CHORD_BASE],
        },
        chordTok: chTok,
        arpStyle,
        leadRows,
        counterRows,
        bassRows: new Uint8Array(bassBuf.slice(i * 16, (i + 1) * 16)),
        drumRows: new Uint8Array(drumsBuf.slice(i * 16, (i + 1) * 16)),
        leadEn: true,
        echoEn: spec.echo,
        arpEn: true,
        bassEn: true,
        drumsEn: !spec.halfTime,
        octDbl: spec.octDbl,
        halfTime: spec.halfTime,
        dblHats: spec.dblHats,
        crashR0: i === 0 && !spec.halfTime,
        stabR0: spec.stabR0 && i === 0,
        riserEn: spec.riserLast && i === 3,
        restR15: spec.riserLast && i === 3,
        stutterFill: false,
        fissionRoll: false,
        dropB4: false,
        finalStab: false,
        subSine: spec.subSine,
        lowpass: spec.lowpass,
        arpOct: spec.arpOct,
        trans: spec.trans,
      });
    }

    const genMs = (typeof performance !== "undefined" ? performance.now() : Date.now()) - t0;
    const h0Snapshot = new Int8Array(this.tf.vis0);
    const h1Snapshot = new Int8Array(this.tf.vis1);

    const phrase = {
      phraseIndex: this.phraseIndex,
      arcIdx,
      sectionName: spec.name,
      bank: spec.bank,
      accentColor: spec.color,
      trans: spec.trans,
      bars,
      chordNames: chordToks.map((t) => CHORD_NAMES[t - CHORD_BASE]),
      arpStyle,
      tokensEmitted: this.totalTokens - startTokens,
      genMs,
      h0Snapshot,
      h1Snapshot,
      stateCrc: stateCrc16Hq(h0Snapshot, h1Snapshot),
    };

    this.phraseIndex++;
    return phrase;
  }
}

function concatU8(arrays) {
  let len = 0;
  for (const a of arrays) len += a.length;
  const out = new Uint8Array(len);
  let off = 0;
  for (const a of arrays) {
    out.set(a, off);
    off += a.length;
  }
  return out;
}

export function composeFullSongHq(model, vocab, seedU16, tempIdx = DEFAULT_TEMP) {
  const tf = new TransformerHqState(model);
  const rngState = { rng: seedRng32(seedU16) };
  const temp = TEMPERATURES[tempIdx & 3] || 0.72;
  let curTok = null;
  let totalEmitted = 0;
  let totalSteps = 0;

  const feedPrefix = (tok) => {
    tf.forwardStep(tok, false);
    totalSteps++;
  };
  const pushCond = (tok) => {
    if (curTok !== null) feedPrefix(curTok);
    curTok = tok;
  };
  const sample = (lo, hi) => {
    const logits = tf.forwardStep(curTok, true, lo, hi);
    const chosen = sampleTopKHq(logits, lo, hi, temp, TOP_K_HQ, rngState);
    totalSteps++;
    totalEmitted++;
    curTok = chosen;
    return chosen;
  };
  const emitFixed = (roleTok, count, lo, hi) => {
    pushCond(roleTok);
    const out = [];
    for (let i = 0; i < count; i++) out.push(sample(lo, hi));
    return out;
  };
  const emitMelBar = (chTok, maxEvents, roleTok = null) => {
    if (roleTok !== null) pushCond(roleTok);
    pushCond(chTok);
    const events = [];
    let row = 0;
    let ev = 0;
    while (row < 16 && ev < maxEvents) {
      const pt = sample(MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1);
      const dHi = pt === MEL_REST_TOK ? MEL_DUR_BASE + 5 : MEL_DUR_BASE + N_MEL_DUR_FX - 1;
      const dt = sample(MEL_DUR_BASE, dHi);
      events.push([pt, dt]);
      const dRows = vocab.durFxTable[dt - MEL_DUR_BASE].dur;
      const eff = ev === maxEvents - 1 ? 16 - row : Math.min(dRows, 16 - row);
      row += eff;
      ev++;
    }
    return events;
  };

  const chordsAToks = emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1);
  const chordsBToks = emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1);
  const arpToks = emitFixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1);
  const bassAToks = emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1);
  const drumsAToks = emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1);
  const drumsFillToks = emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1);
  const leadABars = [
    emitMelBar(chordsAToks[0], 7, ROLE_LEAD_A),
    emitMelBar(chordsAToks[1], 7),
    emitMelBar(chordsAToks[2], 7),
    emitMelBar(chordsAToks[3], 7),
  ];
  const bassBToks = emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1);
  const drumsBToks = emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1);
  const leadBBars = [
    emitMelBar(chordsBToks[0], 6, ROLE_LEAD_B),
    emitMelBar(chordsBToks[1], 6),
    emitMelBar(chordsBToks[2], 6),
    emitMelBar(chordsBToks[3], 6),
  ];
  const leadApB3 = emitMelBar(chordsAToks[3], 5, ROLE_LEAD_AP);
  const counterBars = [
    emitMelBar(chordsAToks[2], 3, ROLE_COUNTER),
    emitMelBar(chordsAToks[3], 3),
  ];
  const outroBars = [
    emitMelBar(chordsAToks[0], 4, ROLE_OUTRO),
    emitMelBar(chordsAToks[1], 4),
    emitMelBar(chordsAToks[2], 4),
    emitMelBar(chordsAToks[3], 5),
  ];
  feedPrefix(curTok);

  const chordsA = decodeChordsAram(chordsAToks, vocab);
  const chordsB = decodeChordsAram(chordsBToks, vocab);
  const arpCfg = new Uint8Array([arpToks[0] - ARP_STYLE_BASE, arpToks[1] - ARP_STYLE_BASE, 0]);
  const bassA = decodeBassAram(bassAToks, chordsAToks, vocab);
  const bassB = decodeBassAram(bassBToks, chordsBToks, vocab);
  const drumsFill = decodeDrums1Bar(drumsFillToks, vocab);
  const drumsA = decodeDrums4Bar(decodeDrums1Bar(drumsAToks, vocab), drumsFill);
  const drumsB = decodeDrums4Bar(decodeDrums1Bar(drumsBToks, vocab), drumsFill);
  const leadA = concatU8(leadABars.map((b) => decodeMelodyBar(b, 7, vocab)));
  const leadB = concatU8(leadBBars.map((b) => decodeMelodyBar(b, 6, vocab)));
  const leadAp = concatU8([leadA.subarray(0, 96), decodeMelodyBar(leadApB3, 5, vocab)]);
  const counter = concatU8([
    decodeMelodyBar(counterBars[0], 3, vocab),
    decodeMelodyBar(counterBars[1], 3, vocab),
  ]);
  const outroCaps = [4, 4, 4, 5];
  const outro = concatU8(outroBars.map((b, i) => decodeMelodyBar(b, outroCaps[i], vocab)));

  return {
    seedU16,
    tempIdx,
    chordsAToks,
    chordsBToks,
    arpToks,
    totalEmitted,
    totalSteps,
    h0Snapshot: new Int8Array(tf.vis0),
    h1Snapshot: new Int8Array(tf.vis1),
    finalStateCrc16: stateCrc16Hq(tf.vis0, tf.vis1),
    aramUnits: {
      CHORDS_A: chordsA,
      CHORDS_B: chordsB,
      ARP_CFG: arpCfg,
      BASS_A: bassA,
      BASS_B: bassB,
      DRUMS_A: drumsA,
      DRUMS_B: drumsB,
      DRUMS_FILL: drumsFill,
      LEAD_A: leadA,
      LEAD_B: leadB,
      LEAD_AP: leadAp,
      COUNTER: counter,
      OUTRO: outro,
    },
  };
}
