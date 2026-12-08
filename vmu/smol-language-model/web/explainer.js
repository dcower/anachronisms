/**
 * Interactive Visual Explainer for r/VMU ("How does an LLM fit in 512 bytes of RAM?")
 *
 * Four tactile, zero-dependency widgets matching the exact 3-layer d=64 MinGRU ROM:
 *   01. End-to-End Token Pipeline: traces one real word through vmu_ssm.vms -> 48x32 olive LCD
 *   02. Memory Race: Transformer KV cache (384 B/token -> OOM at token 2) vs. MinGRU (192 B fixed)
 *   03. 1.58-Bit Ternary Byte Inspector: 4 weights packed in 1 Flash byte, zero hardware multiplies
 *   04. MinGRU Memory Gate Visualizer: 8-bit integer blend h_t = (1 - z) * h_{t-1} + z * h~
 */

const VMU_RAM_BYTES = 512;
const LAYERS = 3;
const DIM = 64;
const MINGRU_STATE_BYTES = LAYERS * DIM; // 192 B
const MINGRU_OTHER_BYTES = 277;          // 64B x + 48B FFN + 36B Top-12 + 32B stack + 97B UI/ctrl = 469 B total
const KV_BYTES_PER_TOKEN = 2 * LAYERS * DIM; // 384 B/token (K + V per layer, int8)
const MAX_TOKENS = 32;
const CEILING_PCT = 44; // Position of the 512 B red ceiling line on the horizontal track

const SAMPLE_STREAM = [
  'AITA', 'FOR', 'BEING', 'UPSET', 'MY', "FRIEND'S", 'PARTY', '?',
  'REDDIT,', 'WHAT', 'IS', 'YOUR', 'FAVORITE', 'SOUND', '?',
  'HOW', 'DID', 'THE', 'ROMANS', 'BUILD', 'ROADS', '?',
  'WHAT', 'DO', 'YOU', 'CALL', 'A', 'DOG', 'IN', 'A', 'DREAM', '?',
];

// Curated authentic ternary bytes (MSB->LSB trit pairs: 00=0, 01=+1, 10=-1)
const DEFAULT_TERNARY_SAMPLES = [
  { byte: 0x96, label: 'Packed Flash Byte', act: [28, -14, 42, -19] },
  { byte: 0x59, label: 'MinGRU Gate Row',   act: [34, 18, -26, 15] },
  { byte: 0x00, label: 'Zero-Skip Byte',    act: [28, -14, 42, -19] },
  { byte: 0x64, label: 'FFN Up-Proj Row',   act: [-31, 22, 16, -24] },
  { byte: 0xA5, label: 'MinGRU Cand Row',   act: [19, -27, 35, 12] },
  { byte: 0x18, label: 'Sparse Weight',     act: [40, -16, -22, 29] },
];

// 8 representative signed int8 lanes from the 192-byte hidden state
const GATE_OLD_H  = [96, -72, 84, -40, 110, -88, 64, -52];
const GATE_CAND_H = [-60, 94, -36, 104, -74, 52, -92, 86];

// Exact 4x6 monochrome bitmap font from rom/font_4x6.inc (ASCII 0x20..0x5F, 192 bytes)
const FONT_4X6 = new Uint8Array([
  0x00, 0x00, 0x00, 0x44, 0x40, 0x40, 0xAA, 0x00, 0x00, 0xAE, 0xAE, 0xA0,
  0x6C, 0x46, 0xC0, 0xA2, 0x48, 0xA0, 0x4A, 0x4A, 0x60, 0x44, 0x00, 0x00,
  0x24, 0x44, 0x20, 0x84, 0x44, 0x80, 0xA4, 0xE4, 0xA0, 0x04, 0xE4, 0x00,
  0x00, 0x04, 0x80, 0x00, 0xE0, 0x00, 0x00, 0x00, 0x40, 0x22, 0x48, 0x80,
  0xEA, 0xAA, 0xE0, 0x4C, 0x44, 0xE0, 0xE2, 0xE8, 0xE0, 0xE2, 0xE2, 0xE0,
  0xAA, 0xE2, 0x20, 0xE8, 0xE2, 0xE0, 0xE8, 0xEA, 0xE0, 0xE2, 0x24, 0x40,
  0xEA, 0xEA, 0xE0, 0xEA, 0xE2, 0xE0, 0x04, 0x04, 0x00, 0x04, 0x04, 0x80,
  0x24, 0x84, 0x20, 0x0E, 0x0E, 0x00, 0x84, 0x24, 0x80, 0xE2, 0x60, 0x40,
  0x6A, 0xE8, 0x60, 0x4A, 0xEA, 0xA0, 0xCA, 0xCA, 0xC0, 0x68, 0x88, 0x60,
  0xCA, 0xAA, 0xC0, 0xE8, 0xC8, 0xE0, 0xE8, 0xC8, 0x80, 0x68, 0xAA, 0x60,
  0xAA, 0xEA, 0xA0, 0xE4, 0x44, 0xE0, 0x22, 0x2A, 0x40, 0xAA, 0xCA, 0xA0,
  0x88, 0x88, 0xE0, 0xAE, 0xEA, 0xA0, 0xEA, 0xAA, 0xA0, 0x4A, 0xAA, 0x40,
  0xCA, 0xC8, 0x80, 0x4A, 0xA6, 0x20, 0xCA, 0xCA, 0xA0, 0x68, 0x42, 0xC0,
  0xE4, 0x44, 0x40, 0xAA, 0xAA, 0xE0, 0xAA, 0xAA, 0x40, 0xAA, 0xEE, 0xA0,
  0xAA, 0x4A, 0xA0, 0xAA, 0x44, 0x40, 0xE2, 0x48, 0xE0, 0x64, 0x44, 0x60,
  0x88, 0x42, 0x20, 0xC4, 0x44, 0xC0, 0x4E, 0x44, 0x00, 0x00, 0x00, 0xE0,
]);

// Four authentic BPE-tokenized starting phrases matching vmu_ssm.vms
const E2E_PHRASES = [
  {
    id: 'aita',
    label: 'AITA FOR ',
    sub: 'r/AITA',
    primeTokens: [5, 75, 2],       // <AITA>, "AITA FOR", "\n"
    seed: 0xA909,
  },
  {
    id: 'what',
    label: 'WHAT IS YOUR ',
    sub: 'r/ASKRED',
    primeTokens: [4, 167, 122, 2], // <ASKRED>, "WHAT IS ", "YOUR", "\n"
    seed: 0x295C,
  },
  {
    id: 'how',
    label: 'HOW DO ',
    sub: 'r/ELI5',
    primeTokens: [6, 290],         // <ELI5>, "HOW DO "
    seed: 0xA909,
  },
  {
    id: 'why',
    label: 'WHY DID THE ',
    sub: 'r/DADJOK',
    primeTokens: [7, 88, 272, 2],  // <DADJOK>, "WHY ", "DID THE", "\n"
    seed: 0xA909,
  },
];

const E2E_TEMPS = [
  { id: 'calm', label: 'CALM', mul: 4 },
  { id: 'bal',  label: 'BAL',  mul: 2 },
  { id: 'wild', label: 'WILD', mul: 1 },
];

// Palette for the cumulative Top-12 probability bar segments
const DART_SEG_COLORS = [
  '#2B6CB0',
  '#0D9488',
  '#D97706',
  '#7C3AED',
  '#475569',
  '#0284C7',
  '#65A30D',
  '#9333EA',
  '#94A3B8',
];

const TDEC = [0, 1, -1, 0];

function toI8(u) {
  return u >= 128 ? u - 256 : u;
}

function clampI8(v) {
  return v < -127 ? -127 : (v > 127 ? 127 : v);
}

function escHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtSigned(n) {
  return n > 0 ? `+${n}` : `${n}`;
}

function fmtHex2(b) {
  return `0x${(b & 0xFF).toString(16).toUpperCase().padStart(2, '0')}`;
}

function fmtHex4(n) {
  return `0x${(n & 0xFFFF).toString(16).toUpperCase().padStart(4, '0')}`;
}

function fmtBinaryTrits(b) {
  const s = (b & 0xFF).toString(2).padStart(8, '0');
  return `${s.slice(0, 2)} ${s.slice(2, 4)} ${s.slice(4, 6)} ${s.slice(6, 8)}`;
}

function formatTokChip(rawStr, id) {
  if (id === 1) return 'END';
  if (id === 2) return '↵';
  if (id === 3) return '␣';
  if (id === 4) return 'r/ASKRED';
  if (id === 5) return 'r/AITA';
  if (id === 6) return 'r/ELI5';
  if (id === 7) return 'r/DADJOK';
  if (id === 0) return 'r/ALL';
  if (!rawStr) return `#${id}`;
  return rawStr.replace(/ /g, '·').replace(/\n/g, '↵');
}

function formatTokQuoted(rawStr, id) {
  if (id === 1) return 'END';
  if (id === 2) return '↵ (line break)';
  if (id === 3) return '" " (space)';
  return `"${rawStr}"`;
}

/**
 * Pure-integer VSSM v3 inference engine operating directly on the loaded
 * `vmu_ssm.vms` Flash binary (bit-exact with lc8670.js and ref_infer.py).
 */
class VssmPipelineEngine {
  constructor(romBytes) {
    const base = 0x1800;
    if (
      !romBytes ||
      romBytes.length < base + 32 ||
      romBytes[base] !== 0x56 ||
      romBytes[base + 1] !== 0x53 ||
      romBytes[base + 2] !== 0x53 ||
      romBytes[base + 3] !== 0x4D
    ) {
      throw new Error('Invalid VSSM weights header');
    }

    this.rom = romBytes;
    this.base = base;
    const u16 = (off) => romBytes[base + off] | (romBytes[base + off + 1] << 8);

    this.ver = romBytes[base + 4];
    this.L = romBytes[base + 5];
    this.D = romBytes[base + 6];
    this.D_ff = romBytes[base + 7];
    this.V = u16(8);
    this.offVocab = u16(10);
    this.offLuts = u16(12);
    this.offEmb = u16(14);
    this.offLayers = u16(16);
    this.offLmHead = u16(18);
    this.topK = romBytes[base + 0x18] || 12;
    this.tokBytes = romBytes[base + 0x19] || 8;
    this.nFfn = romBytes[base + 0x1A] || 2;
    this.flags = romBytes[base + 0x1B];

    this.vocab = new Array(this.V);
    for (let v = 0; v < this.V; v++) {
      const start = base + this.offVocab + v * this.tokBytes;
      let s = '';
      for (let i = 0; i < this.tokBytes; i++) {
        const c = romBytes[start + i];
        if (c === 0) break;
        s += String.fromCharCode(c);
      }
      this.vocab[v] = s;
    }

    this.sigLut = romBytes.subarray(base + this.offLuts, base + this.offLuts + 256);
    this.tanLut = Int8Array.from(
      romBytes.subarray(base + this.offLuts + 256, base + this.offLuts + 512),
      toI8
    );
    this.expLut = romBytes.subarray(base + this.offLuts + 512, base + this.offLuts + 768);

    this.embLut = Int8Array.from(
      romBytes.subarray(base + this.offEmb, base + this.offEmb + 16),
      toI8
    );
    this.embPackedOff = base + this.offEmb + 16;

    const parseTernary = (off, M, K) => {
      const wLen = M * (K >> 2);
      const bOff = off + wLen;
      return {
        M,
        K,
        wOff: off,
        wLen,
        bOff,
        scale: romBytes[bOff + M],
        shift: romBytes[bOff + M + 1],
        next: bOff + M + 2,
      };
    };

    const parseInt4 = (off, M, K) => {
      const wLen = M * (K >> 1);
      const bOff = off + wLen;
      return {
        M,
        K,
        wOff: off,
        wLen,
        bOff,
        scale: romBytes[bOff + M],
        shift: romBytes[bOff + M + 1],
        next: bOff + M + 2,
      };
    };

    let pos = base + this.offLayers;
    this.layers = [];
    for (let l = 0; l < this.L; l++) {
      const wz = parseTernary(pos, this.D, this.D); pos = wz.next;
      const wh = parseTernary(pos, this.D, this.D); pos = wh.next;
      const wo = parseTernary(pos, this.D, this.D); pos = wo.next;
      const ffn = [];
      for (let f = 0; f < this.nFfn; f++) {
        const up = parseTernary(pos, this.D_ff, this.D); pos = up.next;
        const dn = parseTernary(pos, this.D, this.D_ff); pos = dn.next;
        ffn.push([up, dn]);
      }
      // Compute genuine ternary trit mix (+1 / -1 / 0) for this layer's gates
      let cPos = 0;
      let cNeg = 0;
      let cZero = 0;
      for (const mat of [wz, wh]) {
        for (let i = 0; i < mat.wLen; i++) {
          const b = romBytes[mat.wOff + i];
          for (let sh = 0; sh < 8; sh += 2) {
            const t = TDEC[(b >> sh) & 3];
            if (t === 1) cPos++;
            else if (t === -1) cNeg++;
            else cZero++;
          }
        }
      }
      const tot = cPos + cNeg + cZero || 1;
      this.layers.push({
        wz,
        wh,
        wo,
        ffn,
        tritMix: {
          posPct: Math.round((cPos / tot) * 100),
          negPct: Math.round((cNeg / tot) * 100),
          zeroPct: Math.round((cZero / tot) * 100),
        },
      });
    }
    this.lmHead = parseInt4(base + this.offLmHead, this.V, this.D);
  }

  _dotTernaryRow(mat, r, vec) {
    const rom = this.rom;
    let acc = 0;
    let p = mat.wOff + r * (mat.K >> 2);
    for (let c = 0; c < mat.K; c += 4) {
      const b = rom[p++];
      if (b === 0) continue;
      const t0 = TDEC[b & 3];
      const t1 = TDEC[(b >> 2) & 3];
      const t2 = TDEC[(b >> 4) & 3];
      const t3 = TDEC[(b >> 6) & 3];
      if (t0 === 1) acc += vec[c]; else if (t0 === -1) acc -= vec[c];
      if (t1 === 1) acc += vec[c + 1]; else if (t1 === -1) acc -= vec[c + 1];
      if (t2 === 1) acc += vec[c + 2]; else if (t2 === -1) acc -= vec[c + 2];
      if (t3 === 1) acc += vec[c + 3]; else if (t3 === -1) acc -= vec[c + 3];
    }
    const val = acc < 0
      ? -(((-acc) * mat.scale) >> mat.shift)
      : ((acc * mat.scale) >> mat.shift);
    return clampI8(val + toI8(rom[mat.bOff + r]));
  }

  _dotInt4Row(mat, r, vecS7) {
    const rom = this.rom;
    let acc = 0;
    let p = mat.wOff + r * (mat.K >> 1);
    for (let c = 0; c < mat.K; c += 2) {
      const b = rom[p++];
      const n0 = b & 0x0F;
      const n1 = (b >> 4) & 0x0F;
      const w0 = (n0 & 8) ? -(n0 & 7) : (n0 & 7);
      const w1 = (n1 & 8) ? -(n1 & 7) : (n1 & 7);
      if (w0) acc += w0 * vecS7[c];
      if (w1) acc += w1 * vecS7[c + 1];
    }
    const val = acc < 0
      ? -(((-acc) * mat.scale) >> mat.shift)
      : ((acc * mat.scale) >> mat.shift);
    return clampI8(val + toI8(rom[mat.bOff + r]));
  }

  createZeroState() {
    return Array.from({ length: this.L }, () => new Int8Array(this.D));
  }

  /**
   * Run one complete integer forward pass on `tok`, mutating `hState` in-place
   * and returning rich per-stage telemetry for all 5 visual stages.
   */
  forwardTrace(hState, tok) {
    const D = this.D;
    const D_ff = this.D_ff;
    const embAddr = this.embPackedOff + tok * (D >> 1);
    const rawEmbBytes = Uint8Array.from(this.rom.subarray(embAddr, embAddr + (D >> 1)));

    const x = new Int8Array(D);
    for (let i = 0; i < (D >> 1); i++) {
      const b = rawEmbBytes[i];
      x[i * 2] = this.embLut[b & 0x0F];
      x[i * 2 + 1] = this.embLut[(b >> 4) & 0x0F];
    }
    const xEmb = Int8Array.from(x);

    const tmp = new Int8Array(D_ff);
    const layerTraces = [];

    for (let l = 0; l < this.L; l++) {
      const lb = this.layers[l];
      const hl = hState[l];
      let zSum = 0;

      for (let i = 0; i < D; i++) {
        const pz = this._dotTernaryRow(lb.wz, i, x);
        const ph = this._dotTernaryRow(lb.wh, i, x);
        const z = this.sigLut[(pz & 0xFF) ^ 0x80];
        const ht = this.tanLut[(ph & 0xFF) ^ 0x80];
        zSum += z;
        const hu = (hl[i] & 0xFF) ^ 0x80;
        const htu = (ht & 0xFF) ^ 0x80;
        hl[i] = toI8((((255 - z) * hu + z * htu + 128) >> 8) ^ 0x80);
      }

      for (let j = 0; j < D; j++) {
        x[j] = clampI8(x[j] + this._dotTernaryRow(lb.wo, j, hl));
      }

      const ffnTiles = [];
      for (let f = 0; f < lb.ffn.length; f++) {
        const [up, dn] = lb.ffn[f];
        let activeCount = 0;
        let peak = 0;
        for (let k = 0; k < D_ff; k++) {
          const v = this._dotTernaryRow(up, k, x);
          const r = v > 0 ? v : 0;
          tmp[k] = r;
          if (r > 0) {
            activeCount++;
            if (r > peak) peak = r;
          }
        }
        ffnTiles.push({
          tileIdx: f,
          activeCount,
          peak,
          tmp: Int8Array.from(tmp),
        });
        for (let j = 0; j < D; j++) {
          x[j] = clampI8(x[j] + this._dotTernaryRow(dn, j, tmp));
        }
      }

      const zMean = Math.round(zSum / D);
      layerTraces.push({
        layerIdx: l,
        zMean,
        zPct: Math.round((zMean / 255) * 100),
        tritMix: lb.tritMix,
        hState: Int8Array.from(hl),
        ffnTiles,
        xOut: Int8Array.from(x),
      });
    }

    const xFinal = Int8Array.from(x);
    const xS7 = Int8Array.from(x, (v) => v >> 1);
    const logits = new Int8Array(this.V);
    for (let v = 0; v < this.V; v++) {
      logits[v] = this._dotInt4Row(this.lmHead, v, xS7);
    }

    // Exact LC8670 Top-12 insertion sort (lower token ID wins ties)
    const K = this.topK;
    const topTok = new Array(K).fill(0);
    const topVal = new Array(K).fill(-128);
    for (let v = 0; v < this.V; v++) {
      const lv = logits[v];
      if (lv > topVal[K - 1]) {
        for (let k = 0; k < K; k++) {
          if (lv > topVal[k]) {
            for (let s = K - 1; s > k; s--) {
              topTok[s] = topTok[s - 1];
              topVal[s] = topVal[s - 1];
            }
            topTok[k] = v;
            topVal[k] = lv;
            break;
          }
        }
      }
    }

    return {
      tok,
      tokStr: this.vocab[tok] || '',
      embAddr,
      rawEmbBytes,
      xEmb,
      layers: layerTraces,
      xFinal,
      logits,
      topTok,
      topVal,
    };
  }

  stepLfsr(rng) {
    let r = (rng & 0xFFFF) || 0xACE1;
    r = ((r >> 1) ^ ((r & 1) ? 0xB400 : 0)) & 0xFFFF;
    return r || 0xACE1;
  }

  sampleTopK(topTok, topVal, tempMul, rngVal) {
    const K = topTok.length;
    const weights = new Array(K);
    let total = 0;
    for (let k = 0; k < K; k++) {
      const diff = Math.min(255, (topVal[0] - topVal[k]) * tempMul);
      const wk = this.expLut[diff];
      weights[k] = wk;
      total += wk;
    }
    if (total <= 0) total = 1;

    const rollByte = rngVal & 0xFF;
    const thresh = (rollByte * total) >> 8;
    let cum = 0;
    let chosenIdx = 0;
    let segStart = 0;
    let segEnd = weights[0];
    for (let k = 0; k < K; k++) {
      const nextCum = cum + weights[k];
      if (nextCum > thresh) {
        chosenIdx = k;
        segStart = cum;
        segEnd = nextCum;
        break;
      }
      cum = nextCum;
    }

    const rawDart = (thresh + 0.5) / total;
    const minDart = (segStart + Math.min(0.35, weights[chosenIdx] * 0.2)) / total;
    const maxDart = (segEnd - Math.min(0.35, weights[chosenIdx] * 0.2)) / total;
    const dartPct = Math.max(0.5, Math.min(99.5, Math.max(minDart, Math.min(maxDart, rawDart)) * 100));

    return {
      weights,
      total,
      rollByte,
      thresh,
      chosenIdx,
      chosenTok: topTok[chosenIdx],
      chosenStr: this.vocab[topTok[chosenIdx]] || '',
      dartPct,
      rngVal,
    };
  }
}

/**
 * Draw a 4x6 monochrome glyph onto a 48x32 1-bit pixel buffer.
 */
function stampGlyph4x6(buf, charCode, x0, y0) {
  let c = charCode;
  if (c >= 0x61 && c <= 0x7A) c -= 0x20; // uppercase
  if (c < 0x20 || c > 0x5F) c = 0x3F;    // '?'
  const off = (c - 0x20) * 3;
  for (let row = 0; row < 6; row++) {
    const byte = FONT_4X6[off + (row >> 1)];
    const nib = (row & 1) === 0 ? ((byte >> 4) & 0x0F) : (byte & 0x0F);
    const py = y0 + row;
    if (py < 0 || py >= 32) continue;
    for (let col = 0; col < 4; col++) {
      if ((nib >> (3 - col)) & 1) {
        const px = x0 + col;
        if (px >= 0 && px < 48) buf[py * 48 + px] = 1;
      }
    }
  }
}

/**
 * Render the committed headline + highlighted newly-stamped winning word
 * onto an authentic 48x32 olive VMU LCD canvas using FONT_4X6.
 */
function renderMiniVmuLcd(canvas, subLabel, tempLabel, committedText, newTokenText) {
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const scale = 4;
  const W = 48 * scale;
  const H = 32 * scale;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  if (canvas.width !== W * dpr || canvas.height !== H * dpr) {
    canvas.width = W * dpr;
    canvas.height = H * dpr;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const px = new Uint8Array(48 * 32);
  const hiMask = new Uint8Array(48 * 32);

  // Header row (y = 0..5): subreddit left, temperature right
  const hdrLeft = subLabel.toUpperCase().slice(0, 7);
  for (let i = 0; i < hdrLeft.length; i++) {
    stampGlyph4x6(px, hdrLeft.charCodeAt(i), i * 4, 0);
  }
  const hdrRight = tempLabel.toUpperCase().slice(0, 4);
  const rxStart = 48 - hdrRight.length * 4;
  for (let i = 0; i < hdrRight.length; i++) {
    stampGlyph4x6(px, hdrRight.charCodeAt(i), rxStart + i * 4, 0);
  }
  // 1-pixel horizontal rule at y = 6
  for (let x = 0; x < 48; x++) px[6 * 48 + x] = 1;

  // Body text (4 rows x 12 cols starting at y = 8)
  let col = 0;
  let row = 0;
  const putStr = (str, isNew) => {
    for (let i = 0; i < str.length; i++) {
      const ch = str[i];
      if (ch === '\n') {
        col = 0;
        row++;
        if (row >= 4) break;
        continue;
      }
      if (col >= 12) {
        col = 0;
        row++;
        if (row >= 4) break;
      }
      const x0 = col * 4;
      const y0 = 8 + row * 6;
      stampGlyph4x6(px, ch.charCodeAt(0), x0, y0);
      if (isNew) {
        for (let dy = 0; dy < 6; dy++) {
          for (let dx = 0; dx < 4; dx++) {
            const yy = y0 + dy;
            const xx = x0 + dx;
            if (yy < 32 && xx < 48) hiMask[yy * 48 + xx] = 1;
          }
        }
      }
      col++;
    }
  };

  putStr(committedText, false);
  if (newTokenText) putStr(newTokenText, true);

  // Draw reflective olive LCD matrix
  ctx.fillStyle = '#9EB393';
  ctx.fillRect(0, 0, W, H);

  const cell = scale - 0.75;
  for (let y = 0; y < 32; y++) {
    const py = y * scale;
    const rowOff = y * 48;
    for (let x = 0; x < 48; x++) {
      const idx = rowOff + x;
      const on = px[idx];
      const hi = hiMask[idx];
      if (hi) {
        ctx.fillStyle = on ? '#18261C' : '#C5D8B6';
      } else {
        ctx.fillStyle = on ? '#18261C' : '#92A788';
      }
      ctx.fillRect(x * scale, py, cell, cell);
    }
  }
}

/**
 * Render a crisp magnified 4x6 monochrome bitmap preview of a single token's glyphs.
 */
function buildGlyphStampSvg(str, tokId) {
  let display = str;
  if (tokId === 1) display = 'END';
  else if (tokId === 2) display = 'NL';
  else if (tokId === 3) display = 'SP';
  display = (display || '?').toUpperCase().slice(0, 8);
  const chars = display.length;
  const cols = Math.max(4, chars * 4);
  const rows = 6;
  const cell = 5;
  const w = cols * cell;
  const h = rows * cell;
  const rects = [];
  for (let ci = 0; ci < chars; ci++) {
    let code = display.charCodeAt(ci);
    if (code < 0x20 || code > 0x5F) code = 0x3F;
    const off = (code - 0x20) * 3;
    for (let r = 0; r < 6; r++) {
      const b = FONT_4X6[off + (r >> 1)];
      const nib = (r & 1) === 0 ? ((b >> 4) & 0x0F) : (b & 0x0F);
      for (let c = 0; c < 4; c++) {
        const on = (nib >> (3 - c)) & 1;
        const x = (ci * 4 + c) * cell;
        const y = r * cell;
        rects.push(
          `<rect x="${x}" y="${y}" width="${cell - 1}" height="${cell - 1}" rx="0.6" fill="${on ? '#18261C' : '#8FA485'}" />`
        );
      }
    }
  }
  return `<svg class="e2e-glyph-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="4 by 6 pixel bitmap of ${escHtml(display)}">${rects.join('')}</svg>`;
}

/**
 * Build a bipolar 64-lane signed int8 bar chart SVG (orange for +, blue for -).
 */
function buildVector64Svg(vec, height = 42) {
  const n = vec.length;
  const step = 4;
  const W = n * step;
  const mid = height / 2;
  const maxBar = mid - 2;
  let bars = `<line x1="0" y1="${mid}" x2="${W}" y2="${mid}" stroke="var(--border-strong)" stroke-width="1" />`;
  for (let i = 0; i < n; i++) {
    const v = vec[i];
    const h = Math.max(1.2, (Math.abs(v) / 127) * maxBar);
    const x = i * step + 0.6;
    const y = v >= 0 ? mid - h : mid;
    const fill = v >= 0 ? 'var(--accent)' : 'var(--svg-blue, #2B6CB0)';
    bars += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="2.8" height="${h.toFixed(1)}" rx="0.6" fill="${fill}" />`;
  }
  return `<svg class="e2e-vec-svg" viewBox="0 0 ${W} ${height}" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
}

/**
 * Build a 48-lane non-negative ReLU FFN scratchpad sparkbar SVG.
 */
function buildFfnTileSvg(tmp) {
  const n = tmp.length;
  const step = 4;
  const W = n * step;
  const H = 20;
  let bars = '';
  for (let i = 0; i < n; i++) {
    const v = tmp[i];
    const x = i * step + 0.5;
    if (v <= 0) {
      bars += `<rect x="${x.toFixed(1)}" y="${H - 2}" width="2.8" height="2" fill="var(--svg-bar-muted)" />`;
    } else {
      const h = Math.max(2.5, (v / 127) * (H - 1));
      bars += `<rect x="${x.toFixed(1)}" y="${(H - h).toFixed(1)}" width="2.8" height="${h.toFixed(1)}" rx="0.5" fill="var(--svg-teal, #0D9488)" />`;
    }
  }
  return `<svg class="e2e-ffn-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
}

/**
 * Build the 448-token vocabulary score skyline SVG, highlighting the Top-12 peaks.
 */
function buildLogitsSkylineSvg(logits, topTok, topVal, chosenTok) {
  const V = logits.length;
  const W = V;
  const H = 68;
  const topSet = new Set(topTok);
  let minL = 127;
  let maxL = -127;
  for (let i = 0; i < V; i++) {
    if (logits[i] < minL) minL = logits[i];
    if (logits[i] > maxL) maxL = logits[i];
  }
  const span = Math.max(16, maxL - minL);
  const yFor = (v) => H - 4 - ((v - minL) / span) * (H - 12);
  const cutY = yFor(topVal[topVal.length - 1]);

  let bgBars = '';
  let topBars = '';
  for (let i = 0; i < V; i++) {
    const y = yFor(logits[i]);
    const h = Math.max(1, H - 3 - y);
    if (topSet.has(i)) {
      const isChosen = i === chosenTok;
      topBars += `<rect x="${i}" y="${y.toFixed(1)}" width="${isChosen ? 3.2 : 2.2}" height="${h.toFixed(1)}" fill="${isChosen ? 'var(--accent)' : '#F59E0B'}" />`;
    } else {
      bgBars += `<rect x="${i}" y="${y.toFixed(1)}" width="1" height="${h.toFixed(1)}" fill="var(--svg-bar-muted)" />`;
    }
  }

  return `
    <svg class="e2e-skyline-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="448 vocabulary token scores with Top-12 candidates highlighted">
      ${bgBars}
      <line x1="0" y1="${cutY.toFixed(1)}" x2="${W}" y2="${cutY.toFixed(1)}" stroke="var(--accent)" stroke-width="1" stroke-dasharray="4 3" opacity="0.7" />
      ${topBars}
    </svg>`;
}

/**
 * Decode a packed ternary byte into 4 trits ordered MSB -> LSB (b7:6, b5:4, b3:2, b1:0)
 * so the visual cards read left-to-right identically to the binary representation.
 * Exact LC8670 encoding: 00 -> 0 (SKIP), 01 -> +1 (ADD), 10 -> -1 (SUB).
 */
function unpackTrits(byte) {
  const shifts = [6, 4, 2, 0];
  return shifts.map((sh) => {
    const code = (byte >> sh) & 0x03;
    if (code === 1) return 1;
    if (code === 2) return -1;
    return 0;
  });
}

function packTrits(trits) {
  const shifts = [6, 4, 2, 0];
  let out = 0;
  for (let i = 0; i < 4; i++) {
    const t = trits[i];
    const code = t === 1 ? 1 : (t === -1 ? 2 : 0);
    out |= (code << shifts[i]);
  }
  return out & 0xFF;
}

function isCleanTernaryByte(b) {
  for (let sh = 0; sh < 8; sh += 2) {
    if (((b >> sh) & 0x03) === 3) return false;
  }
  return true;
}

/**
 * Piece-wise linear (0..512 B) + logarithmic (>512 B..12,288 B) track position.
 */
function bytesToTrackPct(bytes) {
  if (bytes <= VMU_RAM_BYTES) {
    return (bytes / VMU_RAM_BYTES) * CEILING_PCT;
  }
  const maxBytes = KV_BYTES_PER_TOKEN * MAX_TOKENS; // 12,288 B
  const ratio = Math.log2(bytes / VMU_RAM_BYTES) / Math.log2(maxBytes / VMU_RAM_BYTES);
  return CEILING_PCT + Math.min(1, ratio) * (100 - CEILING_PCT);
}

function blendInt8(hPrev, hCand, z) {
  const num = (255 - z) * hPrev + z * hCand;
  return Math.max(-127, Math.min(127, Math.round(num / 255)));
}

export function initVisualExplainer(container, opts = {}) {
  if (!container) return null;
  const getLiveHeadline = typeof opts.getLiveHeadline === 'function' ? opts.getLiveHeadline : null;

  // ── Shared state for E2E Pipeline (01) ──────────────────────────────────
  let engine = null;
  let phraseIdx = 0;
  let tempIdx = 1; // BAL
  let hState = null;
  let rng = E2E_PHRASES[0].seed;
  let historyTokens = []; // tokens committed prior to current input token
  let lastTrace = null;
  let lastSample = null;
  let stepNum = 0;
  let reachedEnd = false;

  // ── Shared state for Deep-Dive Labs (02, 03, 04) ────────────────────────
  let tokenCount = 8;
  let playing = false;
  let playTimer = null;

  let ternarySamples = DEFAULT_TERNARY_SAMPLES.map((s) => ({ ...s, act: [...s.act] }));
  let sampleIdx = 0;
  let curTrits = unpackTrits(ternarySamples[0].byte);
  let curActs = [...ternarySamples[0].act];
  let curByteLabel = ternarySamples[0].label;

  let gateZ = 48;
  let activeLane = 0;

  container.innerHTML = `
    <!-- Lab 01: End-to-End Token Pipeline -->
    <article class="vexp-card e2e-card" id="e2e-pipeline" aria-label="Interactive end-to-end token pipeline">
      <div class="vexp-head">
        <div class="vexp-title-row">
          <span class="explainer-num">01</span>
          <div>
            <h3>One Word, From Input to LCD Pixels</h3>
            <p class="vexp-sub">
              Trace a single real token through the loaded <code>vmu_ssm.vms</code> weights—from a
              4-bit Flash lookup to the next word stamped onto the 48&times;32 screen.
            </p>
          </div>
        </div>
      </div>

      <div class="e2e-toolbar">
        <div class="e2e-ctrl-group">
          <span class="e2e-ctrl-label">Start phrase</span>
          <div class="e2e-phrase-row" role="group" aria-label="Starting phrase">
            ${E2E_PHRASES.map((p, idx) => `
              <button type="button" class="e2e-phrase-btn${idx === 0 ? ' is-active' : ''}" data-phrase-idx="${idx}">
                "${escHtml(p.label.trim())}"
              </button>
            `).join('')}
          </div>
        </div>

        <div class="e2e-ctrl-actions">
          <div class="segmented" role="group" aria-label="Sampling temperature">
            ${E2E_TEMPS.map((t, idx) => `
              <button type="button" class="seg-btn${idx === tempIdx ? ' is-active' : ''}" data-e2e-temp="${idx}">${t.label}</button>
            `).join('')}
          </div>
          <div class="e2e-btn-row">
            <button type="button" class="vexp-play-btn e2e-step-btn" id="e2e-btn-step">Step Next Word &rarr;</button>
            <button type="button" class="vexp-mini-btn e2e-reroll-btn" id="e2e-btn-reroll">Re-roll RNG</button>
            <button type="button" class="vexp-mini-btn e2e-reset-btn" id="e2e-btn-reset">Reset</button>
          </div>
        </div>
      </div>

      <div class="e2e-ribbon" id="e2e-ribbon" aria-live="polite">
        <span class="e2e-ribbon-kicker">LIVE TRACE</span>
        <div class="e2e-ribbon-tokens" id="e2e-ribbon-tokens">Loading ROM weights&hellip;</div>
      </div>

      <div class="e2e-stages" id="e2e-stages">
        <!-- Stage 1 -->
        <section class="e2e-stage" id="e2e-stage-1">
          <div class="e2e-stage-head">
            <span class="e2e-step-tag">Stage 1</span>
            <h4>Input Token &rarr; 4-Bit Embedding</h4>
            <span class="e2e-stage-meta" id="e2e-s1-meta">32 B Flash &rarr; 64-bar x</span>
          </div>
          <div class="e2e-s1-body" id="e2e-s1-body">
            <div class="e2e-loading">Waiting for <code>vmu_ssm.vms</code>&hellip;</div>
          </div>
        </section>

        <div class="e2e-flow-sep" aria-hidden="true"><span>&darr; 64-byte activation x enters the 3-layer stack</span></div>

        <!-- Stage 2 -->
        <section class="e2e-stage" id="e2e-stage-2">
          <div class="e2e-stage-head">
            <span class="e2e-step-tag">Stage 2</span>
            <h4>3-Layer MinGRU + Dual-Tile FFN</h4>
            <span class="e2e-stage-meta">192 B state &middot; 48 B shared scratch</span>
          </div>
          <div class="e2e-s2-body" id="e2e-s2-body"></div>
        </section>

        <div class="e2e-flow-sep" aria-hidden="true"><span>&darr; Updated x scores every word in the 448-token vocabulary</span></div>

        <!-- Stages 3, 4, 5 -->
        <div class="e2e-bottom-grid">
          <section class="e2e-stage" id="e2e-stage-3">
            <div class="e2e-stage-head">
              <span class="e2e-step-tag">Stage 3</span>
              <h4>4-Bit Word Predictor</h4>
              <span class="e2e-stage-meta">448 &rarr; Top-12</span>
            </div>
            <div class="e2e-s3-body" id="e2e-s3-body"></div>
          </section>

          <section class="e2e-stage e2e-stage-dart" id="e2e-stage-4">
            <div class="e2e-stage-head">
              <span class="e2e-step-tag">Stage 4</span>
              <h4>Temperature + RNG Dart</h4>
              <span class="e2e-stage-meta" id="e2e-s4-meta">BAL &middot; LFSR</span>
            </div>
            <div class="e2e-s4-body" id="e2e-s4-body"></div>
          </section>

          <section class="e2e-stage e2e-stage-lcd" id="e2e-stage-5">
            <div class="e2e-stage-head">
              <span class="e2e-step-tag">Stage 5</span>
              <h4>4&times;6 Font &rarr; Olive LCD</h4>
              <span class="e2e-stage-meta">48&times;32</span>
            </div>
            <div class="e2e-s5-body">
              <div class="e2e-win-strip" id="e2e-s5-win"></div>
              <div class="e2e-lcd-bezel">
                <div class="e2e-lcd-glass">
                  <canvas id="e2e-mini-lcd" width="192" height="128" aria-label="Mini 48 by 32 olive VMU LCD preview"></canvas>
                </div>
              </div>
              <div class="e2e-s5-foot" id="e2e-s5-foot"></div>
            </div>
          </section>
        </div>
      </div>
    </article>

    <!-- Lab 02: Interactive Memory Race -->
    <article class="vexp-card vexp-race-card" aria-label="Interactive memory race between Transformer KV cache and MinGRU state">
      <div class="vexp-head">
        <div class="vexp-title-row">
          <span class="explainer-num">02</span>
          <div>
            <h3>Memory Race: Transformer KV Cache vs. MinGRU State</h3>
            <p class="vexp-sub">
              Same 3-layer, <code>d=64</code> model generating a headline. A Transformer appends
              <code>384 B</code> to its KV cache on every word; MinGRU rewrites one fixed <code>192 B</code> state forever.
            </p>
          </div>
        </div>
        <div class="vexp-controls">
          <button type="button" class="vexp-play-btn" id="vexp-race-play" aria-pressed="false">
            <span class="vexp-play-ico" aria-hidden="true">&#9654;</span>
            <span class="vexp-play-txt">Play</span>
          </button>
          <div class="vexp-slider-wrap">
            <label class="sr-only" for="vexp-token-slider">Generated tokens</label>
            <input type="range" id="vexp-token-slider" class="vexp-range" min="1" max="${MAX_TOKENS}" value="${tokenCount}" />
          </div>
          <span class="vexp-readout" id="vexp-token-readout">Token 8 / 32</span>
        </div>
      </div>

      <div class="vexp-lcd-strip" aria-live="polite">
        <span class="vexp-lcd-kicker">STREAM</span>
        <div class="vexp-lcd-tokens" id="vexp-lcd-tokens"></div>
      </div>

      <div class="vexp-race-chart">
        <div class="vexp-ceiling-band" style="left:${CEILING_PCT}%" aria-hidden="true">
          <div class="vexp-ceiling-tag">512 B VMU LIMIT</div>
          <div class="vexp-overflow-label">OVERFLOW (&gt; 512 B)</div>
        </div>

        <!-- Row 1: Transformer -->
        <div class="vexp-race-row">
          <div class="vexp-race-meta">
            <span class="vexp-race-name">Transformer <small>KV cache = 2&times;3&times;64&times;t</small></span>
            <span class="vexp-race-stat" id="vexp-tf-stat"></span>
          </div>
          <div class="vexp-track">
            <div class="vexp-bar-safe" id="vexp-tf-safe"></div>
            <div class="vexp-bar-oom" id="vexp-tf-oom"></div>
            <span class="vexp-oom-flag" id="vexp-tf-flag">OOM!</span>
          </div>
        </div>

        <!-- Row 2: MinGRU SSM -->
        <div class="vexp-race-row">
          <div class="vexp-race-meta">
            <span class="vexp-race-name">MinGRU SSM <small>Fixed state = 3&times;64</small></span>
            <span class="vexp-race-stat" id="vexp-ssm-stat"></span>
          </div>
          <div class="vexp-track">
            <div class="vexp-bar-ssm" style="width:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%">
              <span>192 B</span>
            </div>
            <div class="vexp-bar-sys"
                 style="left:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%;width:${(bytesToTrackPct(MINGRU_STATE_BYTES + MINGRU_OTHER_BYTES) - bytesToTrackPct(MINGRU_STATE_BYTES)).toFixed(2)}%"
                 title="Activations, FFN scratchpad, stack, and LCD UI">
              <span>+277 B app</span>
            </div>
          </div>
        </div>

        <div class="vexp-axis" aria-hidden="true">
          <span style="left:0%">0 B</span>
          <span style="left:${bytesToTrackPct(192).toFixed(1)}%">192 B</span>
          <span class="is-limit" style="left:${CEILING_PCT}%">512 B</span>
          <span style="left:${bytesToTrackPct(2048).toFixed(1)}%">2 KB</span>
          <span class="is-end" style="left:100%">12 KB</span>
        </div>
      </div>

      <div class="vexp-verdict" id="vexp-race-verdict"></div>
    </article>

    <!-- Bottom 2-Column Interactive Labs (03 & 04) -->
    <div class="vexp-labs-grid">
      <!-- Lab 03: 1.58-Bit Ternary Byte Inspector -->
      <article class="vexp-card" aria-label="Interactive 1.58-bit ternary byte inspector">
        <div class="vexp-head-compact">
          <div class="vexp-title-row">
            <span class="explainer-num">03</span>
            <div>
              <h3>4 Weights in 1 Byte, Zero Multiplies</h3>
              <p class="vexp-sub">
                Each Flash byte holds four 2-bit trits (<code>00</code> skip, <code>01</code> +1, <code>10</code> &minus;1).
                Tap any trit to flip it.
              </p>
            </div>
          </div>
        </div>

        <div class="vexp-byte-bar">
          <div class="vexp-byte-id">
            <code class="vexp-hex-pill" id="vexp-hex-val">0x96</code>
            <code class="vexp-bin-val" id="vexp-bin-val">10 01 01 10</code>
            <span class="vexp-byte-src" id="vexp-byte-src">Packed Flash Byte</span>
          </div>
          <button type="button" class="vexp-mini-btn" id="vexp-next-byte">Next Byte &rarr;</button>
        </div>

        <div class="vexp-trit-grid" id="vexp-trit-grid"></div>

        <div class="vexp-sum-box">
          <div class="vexp-sum-head">
            <span>Running 16-bit integer sum</span>
            <span class="vexp-zero-mul">0 HW MUL</span>
          </div>
          <div class="vexp-sum-tape" id="vexp-sum-tape"></div>
          <div class="vexp-sum-foot" id="vexp-sum-foot"></div>
        </div>
      </article>

      <!-- Lab 04: MinGRU Memory Gate Visualizer -->
      <article class="vexp-card" aria-label="Interactive MinGRU update gate visualizer">
        <div class="vexp-head-compact">
          <div class="vexp-title-row">
            <span class="explainer-num">04</span>
            <div>
              <h3>MinGRU Memory Gate</h3>
              <p class="vexp-sub">
                <code>h<sub>t</sub> = (1 &minus; z)&middot;h<sub>t&minus;1</sub> + z&middot;h&#771;</code> —
                one 8-bit gate decides whether to hold context or write a new word.
              </p>
            </div>
          </div>
        </div>

        <div class="vexp-gate-controls">
          <div class="vexp-gate-slider-row">
            <label for="vexp-gate-slider" class="vexp-gate-lbl">Gate <code>z</code></label>
            <input type="range" id="vexp-gate-slider" class="vexp-range" min="0" max="255" value="${gateZ}" />
            <span class="vexp-readout" id="vexp-gate-readout">z = 48</span>
          </div>
          <div class="vexp-preset-row" role="group" aria-label="Gate z presets">
            <button type="button" class="vexp-preset-btn" data-z="24">Hold (24)</button>
            <button type="button" class="vexp-preset-btn" data-z="128">Blend (128)</button>
            <button type="button" class="vexp-preset-btn" data-z="235">Overwrite (235)</button>
            <span class="vexp-gate-mix" id="vexp-gate-mix">81% old &middot; 19% new</span>
          </div>
        </div>

        <div class="vexp-gate-rows" id="vexp-gate-rows"></div>

        <div class="vexp-gate-math" id="vexp-gate-math"></div>
      </article>
    </div>

    <!-- Lab 05: 448-Token ROM BPE Tokenizer Playground -->
    <article class="vexp-card bpe-card" id="bpe-playground" aria-label="Interactive 448-token ROM BPE tokenizer playground">
      <div class="vexp-head-compact">
        <div class="vexp-title-row">
          <span class="explainer-num">05</span>
          <div>
            <h3>448-Token ROM BPE Tokenizer</h3>
            <p class="vexp-sub">
              Every token ID lives in a fixed 8-byte Flash slot at <code>off_vocab</code> (3,584 bytes total):
              8 control/subreddit tags, 44 single ASCII fallbacks, and 396 whole-word &amp; subword BPE merges.
            </p>
          </div>
        </div>
      </div>

      <div class="bpe-controls">
        <div class="bpe-input-wrap">
          <label for="bpe-input" class="bpe-sr-only">Phrase to tokenize</label>
          <input type="text" id="bpe-input" class="bpe-input"
                 value="<AITA> AITA FOR TELLING MY FRIEND'S DAD?"
                 placeholder="Type any phrase to tokenize…"
                 autocomplete="off" spellcheck="false" />
          <button type="button" class="vexp-mini-btn bpe-live-btn" id="bpe-load-live">
            Load Live Headline
          </button>
        </div>
        <div class="bpe-presets" role="group" aria-label="Example phrases">
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<ASKRED> WHAT IS YOUR FAVORITE SOUND?">r/ASKRED</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<AITA> AITA FOR BEING UPSET MY SON?">r/AITA</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<ELI5> HOW DID THE ROMANS GET ICE?">r/ELI5</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<DADJOK> WHAT DO YOU CALL A DOG?">r/DADJOK</button>
        </div>
      </div>

      <div class="bpe-metrics" id="bpe-metrics">
        <div class="bpe-stat"><span>Tokens</span><strong id="bpe-stat-toks">—</strong></div>
        <div class="bpe-stat"><span>Raw Chars</span><strong id="bpe-stat-chars">—</strong></div>
        <div class="bpe-stat"><span>Compression</span><strong id="bpe-stat-ratio">—</strong></div>
        <div class="bpe-stat"><span>BPE / Char / Ctrl</span><strong id="bpe-stat-split">—</strong></div>
      </div>

      <div class="bpe-legend">
        <span class="bpe-leg-item"><i class="bpe-dot is-ctrl"></i>Control / Subreddit (0–7)</span>
        <span class="bpe-leg-item"><i class="bpe-dot is-bpe"></i>Whole-Word / BPE Merge (52–447)</span>
        <span class="bpe-leg-item"><i class="bpe-dot is-char"></i>Single Char Fallback (8–51)</span>
      </div>

      <div class="bpe-chips-box" id="bpe-chips" aria-live="polite">
        <span class="bpe-loading">Waiting for ROM vocab…</span>
      </div>

      <div class="bpe-vocab-section">
        <div class="bpe-vocab-bar">
          <div class="bpe-filter-group" role="group" aria-label="Filter ROM vocabulary">
            <button type="button" class="bpe-filter-btn is-active" data-bpe-filter="all">All (448)</button>
            <button type="button" class="bpe-filter-btn" data-bpe-filter="ctrl">Control 0–7</button>
            <button type="button" class="bpe-filter-btn" data-bpe-filter="char">Chars 8–51</button>
            <button type="button" class="bpe-filter-btn" data-bpe-filter="bpe">BPE Words 52–447</button>
          </div>
          <input type="search" id="bpe-vocab-search" class="bpe-search"
                 placeholder="Search vocab or #id…" aria-label="Search 448-token ROM vocabulary" />
        </div>
        <div class="bpe-vocab-grid" id="bpe-vocab-grid"></div>
      </div>
    </article>
  `;

  // ── E2E Element References ──────────────────────────────────────────────
  const phraseBtns = container.querySelectorAll('[data-phrase-idx]');
  const tempBtns = container.querySelectorAll('[data-e2e-temp]');
  const btnStep = container.querySelector('#e2e-btn-step');
  const btnReroll = container.querySelector('#e2e-btn-reroll');
  const btnReset = container.querySelector('#e2e-btn-reset');
  const ribbonTokensEl = container.querySelector('#e2e-ribbon-tokens');
  const s1MetaEl = container.querySelector('#e2e-s1-meta');
  const s1BodyEl = container.querySelector('#e2e-s1-body');
  const s2BodyEl = container.querySelector('#e2e-s2-body');
  const s3BodyEl = container.querySelector('#e2e-s3-body');
  const s4MetaEl = container.querySelector('#e2e-s4-meta');
  const s4BodyEl = container.querySelector('#e2e-s4-body');
  const s5WinEl = container.querySelector('#e2e-s5-win');
  const s5FootEl = container.querySelector('#e2e-s5-foot');
  const miniLcdCanvas = container.querySelector('#e2e-mini-lcd');

  // ── Deep-Dive Labs Element References ───────────────────────────────────
  const playBtn = container.querySelector('#vexp-race-play');
  const playIco = playBtn.querySelector('.vexp-play-ico');
  const playTxt = playBtn.querySelector('.vexp-play-txt');
  const tokSlider = container.querySelector('#vexp-token-slider');
  const tokReadout = container.querySelector('#vexp-token-readout');
  const lcdTokensEl = container.querySelector('#vexp-lcd-tokens');
  const tfStatEl = container.querySelector('#vexp-tf-stat');
  const tfSafeEl = container.querySelector('#vexp-tf-safe');
  const tfOomEl = container.querySelector('#vexp-tf-oom');
  const tfFlagEl = container.querySelector('#vexp-tf-flag');
  const ssmStatEl = container.querySelector('#vexp-ssm-stat');
  const raceVerdictEl = container.querySelector('#vexp-race-verdict');

  const hexValEl = container.querySelector('#vexp-hex-val');
  const binValEl = container.querySelector('#vexp-bin-val');
  const byteSrcEl = container.querySelector('#vexp-byte-src');
  const nextByteBtn = container.querySelector('#vexp-next-byte');
  const tritGridEl = container.querySelector('#vexp-trit-grid');
  const sumTapeEl = container.querySelector('#vexp-sum-tape');
  const sumFootEl = container.querySelector('#vexp-sum-foot');

  const gateSlider = container.querySelector('#vexp-gate-slider');
  const gateReadout = container.querySelector('#vexp-gate-readout');
  const gateMixEl = container.querySelector('#vexp-gate-mix');
  const gateRowsEl = container.querySelector('#vexp-gate-rows');
  const gateMathEl = container.querySelector('#vexp-gate-math');
  const presetBtns = container.querySelectorAll('[data-z]');

  // ── Lab 01: End-to-End Pipeline Controller ──────────────────────────────
  function committedDisplayText() {
    if (!engine || !lastTrace) return '';
    // Skip index 0 (the subreddit control token 4..7) when rendering LCD text
    const all = [...historyTokens.slice(1), lastTrace.tok];
    return all.map((t) => engine.vocab[t] || '').join('');
  }

  function resetPhrase(idx = phraseIdx) {
    phraseIdx = idx;
    phraseBtns.forEach((b) => {
      b.classList.toggle('is-active', Number(b.getAttribute('data-phrase-idx')) === phraseIdx);
    });
    if (!engine) return;

    const p = E2E_PHRASES[phraseIdx];
    hState = engine.createZeroState();
    historyTokens = [];
    stepNum = 0;
    reachedEnd = false;

    // Prime all prefix tokens except the last; trace the final prefix token through all 5 stages
    for (let i = 0; i < p.primeTokens.length - 1; i++) {
      const t = p.primeTokens[i];
      engine.forwardTrace(hState, t);
      historyTokens.push(t);
    }
    const activeTok = p.primeTokens[p.primeTokens.length - 1];
    lastTrace = engine.forwardTrace(hState, activeTok);

    // Advance LFSR once from phrase seed to pick the initial dart landing
    rng = engine.stepLfsr(p.seed);
    lastSample = engine.sampleTopK(lastTrace.topTok, lastTrace.topVal, E2E_TEMPS[tempIdx].mul, rng);
    renderE2E();
  }

  function stepNextWord() {
    if (!engine || !lastTrace || !lastSample) return;
    if (reachedEnd || lastSample.chosenTok === 1 || committedDisplayText().length >= 44) {
      resetPhrase(phraseIdx);
      return;
    }

    historyTokens.push(lastTrace.tok);
    const nextInTok = lastSample.chosenTok;
    lastTrace = engine.forwardTrace(hState, nextInTok);
    rng = engine.stepLfsr(rng);
    lastSample = engine.sampleTopK(lastTrace.topTok, lastTrace.topVal, E2E_TEMPS[tempIdx].mul, rng);
    stepNum += 1;
    if (lastSample.chosenTok === 1 || (committedDisplayText() + lastSample.chosenStr).length >= 48) {
      reachedEnd = true;
    }
    renderE2E();
  }

  function rerollRng() {
    if (!engine || !lastTrace) return;
    rng = engine.stepLfsr(rng);
    lastSample = engine.sampleTopK(lastTrace.topTok, lastTrace.topVal, E2E_TEMPS[tempIdx].mul, rng);
    reachedEnd = lastSample.chosenTok === 1;
    renderE2E();
  }

  function setE2ETemp(nextIdx) {
    tempIdx = nextIdx;
    tempBtns.forEach((b) => {
      b.classList.toggle('is-active', Number(b.getAttribute('data-e2e-temp')) === tempIdx);
    });
    if (!engine || !lastTrace) return;
    // Re-evaluate the exact same Top-12 logits and RNG roll at the new temperature
    lastSample = engine.sampleTopK(lastTrace.topTok, lastTrace.topVal, E2E_TEMPS[tempIdx].mul, rng);
    reachedEnd = lastSample.chosenTok === 1;
    renderE2E();
  }

  function renderE2E() {
    if (!engine || !lastTrace || !lastSample) return;
    const p = E2E_PHRASES[phraseIdx];
    const tObj = E2E_TEMPS[tempIdx];
    const tr = lastTrace;
    const sm = lastSample;

    btnStep.textContent = reachedEnd ? 'Restart Phrase ↺' : 'Step Next Word →';

    // Ribbon: prompt history -> active input token -> chosen next token
    const histChips = historyTokens.slice(-6).map((tid, i) => {
      const isSub = i === 0 && historyTokens.length <= 6 && tid >= 4 && tid <= 7;
      return `<span class="e2e-chip${isSub ? ' is-sub' : ' is-ctx'}">${escHtml(formatTokChip(engine.vocab[tid], tid))}</span>`;
    }).join('');
    const inChip = `<span class="e2e-chip is-input" title="Active input token #${tr.tok}">${escHtml(formatTokChip(tr.tokStr, tr.tok))} <em>#${tr.tok}</em></span>`;
    const outChip = `<span class="e2e-chip is-chosen" title="Chosen next token #${sm.chosenTok}">${escHtml(formatTokChip(sm.chosenStr, sm.chosenTok))} <em>#${sm.chosenTok}</em></span>`;
    ribbonTokensEl.innerHTML = `${histChips}${inChip}<span class="e2e-rib-arr">&rarr;</span>${outChip}<span class="e2e-rib-step">Step ${stepNum + 1}</span>`;

    // ── Stage 1: Input Token -> 4-Bit Embedding ───────────────────────────
    const previewHex = Array.from(tr.rawEmbBytes.slice(0, 8))
      .map((b) => b.toString(16).toUpperCase().padStart(2, '0'))
      .join(' ');
    let xMin = 127;
    let xMax = -127;
    for (let i = 0; i < tr.xEmb.length; i++) {
      if (tr.xEmb[i] < xMin) xMin = tr.xEmb[i];
      if (tr.xEmb[i] > xMax) xMax = tr.xEmb[i];
    }
    const inNote = tr.tok === 2
      ? `Line wrap after ${escHtml(formatTokQuoted(engine.vocab[historyTokens[historyTokens.length - 1]] || '', historyTokens[historyTokens.length - 1]))}`
      : `Token ID #${tr.tok} of ${engine.V}`;

    s1MetaEl.textContent = `ROM $${tr.embAddr.toString(16).toUpperCase().padStart(4, '0')} · 32 B → 64 B`;
    s1BodyEl.innerHTML = `
      <div class="e2e-s1-grid">
        <div class="e2e-s1-left">
          <div class="e2e-tok-hero">
            <span class="e2e-tok-big">${escHtml(formatTokChip(tr.tokStr, tr.tok))}</span>
            <div class="e2e-tok-meta">
              <strong>${inNote}</strong>
              <span>Unpacks 32 packed nibble bytes via 16-entry LUT</span>
            </div>
          </div>
          <div class="e2e-flash-strip">
            <span class="e2e-flash-lbl">Flash bytes</span>
            <code>${previewHex} &hellip;</code>
          </div>
        </div>
        <div class="e2e-s1-right">
          <div class="e2e-vec-head">
            <span>Activation vector <code>x</code> (64 signed bytes)</span>
            <span class="e2e-vec-range">
              <i class="e2e-dot-pos"></i>${fmtSigned(xMax)}
              <i class="e2e-dot-neg"></i>${fmtSigned(xMin)}
            </span>
          </div>
          <div class="e2e-vec-frame">${buildVector64Svg(tr.xEmb, 46)}</div>
        </div>
      </div>
    `;

    // ── Stage 2: 3-Layer MinGRU + Dual-Tile FFN ───────────────────────────
    const layersHtml = tr.layers.map((ly, idx) => {
      const t1 = ly.ffnTiles[0];
      const t2 = ly.ffnTiles[1];
      const arrow = idx > 0 ? '<div class="e2e-layer-arr" aria-hidden="true">&rarr;</div>' : '';
      return `
        ${arrow}
        <div class="e2e-layer-box">
          <div class="e2e-layer-head">
            <strong>Layer ${idx + 1}</strong>
            <span class="e2e-gate-pill">avg z = ${ly.zMean} (${ly.zPct}% new)</span>
          </div>
          <div class="e2e-trit-bar" title="Ternary gate weights: ${ly.tritMix.posPct}% +1, ${ly.tritMix.negPct}% -1, ${ly.tritMix.zeroPct}% 0">
            <span class="e2e-tm-pos" style="width:${ly.tritMix.posPct}%">+1</span>
            <span class="e2e-tm-neg" style="width:${ly.tritMix.negPct}%">&minus;1</span>
            <span class="e2e-tm-zero" style="width:${ly.tritMix.zeroPct}%">0</span>
          </div>
          <div class="e2e-layer-sub">
            <span>Hidden state <code>h[${idx}]</code> (64 B)</span>
          </div>
          <div class="e2e-mini-vec">${buildVector64Svg(ly.hState, 28)}</div>
          <div class="e2e-ffn-pair">
            <div class="e2e-ffn-tile">
              <div class="e2e-ffn-lbl"><span>FFN Tile 1</span><em>${t1.activeCount}/48 active</em></div>
              ${buildFfnTileSvg(t1.tmp)}
            </div>
            <div class="e2e-ffn-tile">
              <div class="e2e-ffn-lbl"><span>FFN Tile 2</span><em>${t2.activeCount}/48 active</em></div>
              ${buildFfnTileSvg(t2.tmp)}
            </div>
          </div>
          <div class="e2e-ffn-reuse">Same 48 B scratchpad reused back-to-back</div>
        </div>
      `;
    }).join('');

    s2BodyEl.innerHTML = `
      <div class="e2e-layers-row">${layersHtml}</div>
      <div class="e2e-s2-out">
        <div class="e2e-vec-head">
          <span>Output vector <code>x</code> after Layer 3</span>
          <span class="e2e-vec-note">3&times;64 B state updated in-place</span>
        </div>
        <div class="e2e-vec-frame">${buildVector64Svg(tr.xFinal, 34)}</div>
      </div>
    `;

    // ── Stage 3: 4-Bit Word Predictor (448 Tokens) ────────────────────────
    const top1Tok = tr.topTok[0];
    const top1Val = tr.topVal[0];
    const cutVal = tr.topVal[tr.topVal.length - 1];

    s3BodyEl.innerHTML = `
      <div class="e2e-skyline-wrap">
        ${buildLogitsSkylineSvg(tr.logits, tr.topTok, tr.topVal, sm.chosenTok)}
        <div class="e2e-skyline-axis">
          <span>#0</span>
          <span>Top score: <strong>${escHtml(formatTokChip(engine.vocab[top1Tok], top1Tok))}</strong> (${fmtSigned(top1Val)})</span>
          <span>#${engine.V - 1}</span>
        </div>
        <div class="e2e-skyline-leg">
          <span><i class="e2e-sleg-win"></i>Chosen</span>
          <span><i class="e2e-sleg-top"></i>Top-12 kept</span>
          <span><i class="e2e-sleg-rest"></i>436 pruned</span>
        </div>
      </div>
      <div class="e2e-s3-stats">
        <div class="e2e-stat-pill"><span>Scored</span><strong>${engine.V} words</strong></div>
        <div class="e2e-stat-pill"><span>Top-12 cut</span><strong>&ge; ${fmtSigned(cutVal)}</strong></div>
        <div class="e2e-stat-pill"><span>Kept in RAM</span><strong>36 B</strong></div>
      </div>
      <p class="e2e-stage-cap">
        Each word gets an int8 score from a 4-bit row dot product. Only the 12 highest scores stay in Bank 0.
      </p>
    `;

    // ── Stage 4: Temperature + RNG Dart ───────────────────────────────────
    s4MetaEl.textContent = `${tObj.label} · LFSR ${fmtHex4(sm.rngVal)}`;

    // Cumulative segmented probability strip with live orange RNG dart
    let segsHtml = '';
    for (let k = 0; k < tr.topTok.length; k++) {
      const pct = (sm.weights[k] / sm.total) * 100;
      if (pct < 0.4) continue;
      const isWin = k === sm.chosenIdx;
      const col = isWin ? '#E85D22' : DART_SEG_COLORS[Math.min(k, DART_SEG_COLORS.length - 1)];
      segsHtml += `<span class="e2e-dart-seg${isWin ? ' is-win' : ''}" style="width:${pct.toFixed(2)}%;background:${col}" title="${escHtml(formatTokChip(engine.vocab[tr.topTok[k]], tr.topTok[k]))}: ${Math.round(pct)}%"></span>`;
    }

    // Show Top-7 individually + collapsed "5 others" bucket so the card stays crisp & scannable
    const VISIBLE_N = 7;
    const rowsHtml = [];
    for (let k = 0; k < VISIBLE_N; k++) {
      const tid = tr.topTok[k];
      const logit = tr.topVal[k];
      const pct = Math.round((sm.weights[k] / sm.total) * 100);
      const barW = Math.max(pct > 0 ? 2 : 0, (sm.weights[k] / sm.total) * 100);
      const isWin = k === sm.chosenIdx;
      rowsHtml.push(`
        <div class="e2e-cand-row${isWin ? ' is-win' : ''}">
          <span class="e2e-cand-tok">${escHtml(formatTokChip(engine.vocab[tid], tid))}</span>
          <div class="e2e-cand-track">
            <div class="e2e-cand-fill" style="width:${barW.toFixed(1)}%"></div>
          </div>
          <span class="e2e-cand-pct">${pct}%</span>
          <span class="e2e-cand-logit">${fmtSigned(logit)}</span>
          ${isWin ? '<span class="e2e-dart-badge">DART</span>' : '<span class="e2e-dart-slot"></span>'}
        </div>
      `);
    }
    let otherW = 0;
    let winInOther = false;
    for (let k = VISIBLE_N; k < tr.topTok.length; k++) {
      otherW += sm.weights[k];
      if (k === sm.chosenIdx) winInOther = true;
    }
    const otherPct = Math.round((otherW / sm.total) * 100);
    const otherTokLabel = winInOther
      ? `${formatTokChip(sm.chosenStr, sm.chosenTok)} (#${sm.chosenIdx + 1})`
      : `${tr.topTok.length - VISIBLE_N} others`;
    rowsHtml.push(`
      <div class="e2e-cand-row is-others${winInOther ? ' is-win' : ''}">
        <span class="e2e-cand-tok">${escHtml(otherTokLabel)}</span>
        <div class="e2e-cand-track">
          <div class="e2e-cand-fill" style="width:${((otherW / sm.total) * 100).toFixed(1)}%"></div>
        </div>
        <span class="e2e-cand-pct">${otherPct}%</span>
        <span class="e2e-cand-logit">&hellip;</span>
        ${winInOther ? '<span class="e2e-dart-badge">DART</span>' : '<span class="e2e-dart-slot"></span>'}
      </div>
    `);

    s4BodyEl.innerHTML = `
      <div class="e2e-dart-stage">
        <div class="e2e-dart-pointer" style="left:${sm.dartPct.toFixed(2)}%" title="RNG dart: ${sm.thresh} / ${sm.total}">
          <span class="e2e-dart-pin">RNG</span>
          <span class="e2e-dart-tri">&#9660;</span>
        </div>
        <div class="e2e-dart-track">${segsHtml}</div>
        <div class="e2e-dart-caption">
          <span>Dart lands at <code>${sm.thresh} / ${sm.total}</code></span>
          <strong>&rarr; ${escHtml(formatTokQuoted(sm.chosenStr, sm.chosenTok))}</strong>
        </div>
      </div>
      <div class="e2e-cand-list">${rowsHtml.join('')}</div>
    `;

    // ── Stage 5: 4x6 Font -> Olive LCD ────────────────────────────────────
    const committed = committedDisplayText();
    const stamped = sm.chosenTok === 1 ? '' : sm.chosenStr;

    s5WinEl.innerHTML = `
      <div class="e2e-win-word">
        <span class="e2e-win-lbl">Stamped word</span>
        <strong>${escHtml(formatTokQuoted(sm.chosenStr, sm.chosenTok))}</strong>
      </div>
      <div class="e2e-glyph-box" title="4×6 monochrome bitmap">
        ${buildGlyphStampSvg(sm.chosenStr, sm.chosenTok)}
      </div>
    `;

    renderMiniVmuLcd(miniLcdCanvas, p.sub, tObj.label, committed, stamped);

    s5FootEl.innerHTML = reachedEnd
      ? `<span>Headline complete. Tap <strong>Restart Phrase</strong> or <strong>Re-roll RNG</strong>.</span>`
      : `<span>Tap <strong>Step Next Word &rarr;</strong> to feed <code>${escHtml(formatTokChip(sm.chosenStr, sm.chosenTok))}</code> back into Stage 1.</span>`;
  }

  phraseBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      resetPhrase(Number(btn.getAttribute('data-phrase-idx')));
    });
  });

  tempBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      setE2ETemp(Number(btn.getAttribute('data-e2e-temp')));
    });
  });

  btnStep.addEventListener('click', stepNextWord);
  btnReroll.addEventListener('click', rerollRng);
  btnReset.addEventListener('click', () => resetPhrase(phraseIdx));

  // ── Lab 02 Renderer: Memory Race ────────────────────────────────────────
  function renderRace() {
    const kvBytes = KV_BYTES_PER_TOKEN * tokenCount;
    const isOom = kvBytes > VMU_RAM_BYTES;
    const totalPct = bytesToTrackPct(kvBytes);

    tokSlider.value = String(tokenCount);
    tokReadout.textContent = `Token ${tokenCount} / ${MAX_TOKENS}`;

    const startIdx = Math.max(0, tokenCount - 10);
    const visible = SAMPLE_STREAM.slice(startIdx, tokenCount);
    const prefixEllipsis = startIdx > 0 ? '<span class="vexp-tok-ell">&hellip;</span>' : '';
    lcdTokensEl.innerHTML = prefixEllipsis + visible.map((tok, i) => {
      const isLast = i === visible.length - 1;
      return `<span class="vexp-tok${isLast ? ' is-cur' : ''}">${tok}</span>`;
    }).join('');

    if (!isOom) {
      tfSafeEl.style.width = `${totalPct.toFixed(2)}%`;
      tfSafeEl.classList.remove('is-breached');
      tfOomEl.style.left = `${CEILING_PCT}%`;
      tfOomEl.style.width = '0%';
      tfFlagEl.classList.remove('is-visible');
      tfStatEl.innerHTML =
        `<strong>${kvBytes} B</strong> <span class="vexp-pill is-warn">${VMU_RAM_BYTES - kvBytes} B left</span>`;
    } else {
      const overflowW = Math.max(2, totalPct - CEILING_PCT);
      const mult = (kvBytes / VMU_RAM_BYTES).toFixed(1).replace(/\.0$/, '');
      tfSafeEl.style.width = `${CEILING_PCT}%`;
      tfSafeEl.classList.add('is-breached');
      tfOomEl.style.left = `${CEILING_PCT}%`;
      tfOomEl.style.width = `${overflowW.toFixed(2)}%`;
      tfFlagEl.classList.add('is-visible');
      tfFlagEl.textContent = `OOM! ${mult}× RAM`;
      tfFlagEl.style.left = `${Math.min(88, Math.max(CEILING_PCT + 2, totalPct - 14)).toFixed(1)}%`;
      tfStatEl.innerHTML =
        `<strong class="is-danger">${kvBytes.toLocaleString()} B</strong> <span class="vexp-pill is-danger">OOM! +${(kvBytes - VMU_RAM_BYTES).toLocaleString()} B</span>`;
    }

    ssmStatEl.innerHTML =
      `<strong>${MINGRU_STATE_BYTES} B state</strong> <span class="vexp-pill is-ok">${VMU_RAM_BYTES - MINGRU_STATE_BYTES} B free</span>`;

    if (tokenCount === 1) {
      raceVerdictEl.innerHTML =
        `<strong>Token 1:</strong> Transformer KV cache already takes <code>384 B</code> (75% of RAM). Slide to token 2 to watch it crash.`;
    } else if (tokenCount === 2) {
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token 2 — OOM!</strong> Transformer KV cache hits <code>768 B</code> and slams straight past the 512 B wall. MinGRU stays locked at <code>192 B</code>.`;
    } else {
      const mult = (kvBytes / VMU_RAM_BYTES).toFixed(1).replace(/\.0$/, '');
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token ${tokenCount}:</strong> Transformer needs <code>${kvBytes.toLocaleString()} B</code> (${mult}&times; the entire VMU). MinGRU still uses <code>192 B</code>, leaving <code>320 B</code> for activations, stack, and UI.`;
    }
  }

  function setPlaying(next) {
    playing = next;
    playBtn.setAttribute('aria-pressed', String(playing));
    playBtn.classList.toggle('is-playing', playing);
    playIco.innerHTML = playing ? '&#10074;&#10074;' : '&#9654;';
    playTxt.textContent = playing ? 'Pause' : 'Play';

    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    if (playing) {
      if (tokenCount >= MAX_TOKENS) {
        tokenCount = 1;
        renderRace();
      }
      playTimer = setInterval(() => {
        if (tokenCount >= MAX_TOKENS) {
          tokenCount = 1;
        } else {
          tokenCount += 1;
        }
        renderRace();
      }, 340);
    }
  }

  playBtn.addEventListener('click', () => setPlaying(!playing));
  tokSlider.addEventListener('input', () => {
    if (playing) setPlaying(false);
    tokenCount = Number(tokSlider.value);
    renderRace();
  });

  // ── Lab 03 Renderer: 1.58-Bit Ternary Byte Inspector ────────────────────
  const BIT_LABELS = ['b7:6', 'b5:4', 'b3:2', 'b1:0'];

  function renderTernary() {
    const byteVal = packTrits(curTrits);
    hexValEl.textContent = fmtHex2(byteVal);
    binValEl.textContent = fmtBinaryTrits(byteVal);
    byteSrcEl.textContent = curByteLabel;

    let acc = 0;
    let addCnt = 0;
    let subCnt = 0;
    let skipCnt = 0;
    const steps = [{ label: 'Start', val: 0, kind: 'start' }];

    tritGridEl.innerHTML = curTrits.map((t, idx) => {
      const act = curActs[idx];
      const bits = t === 1 ? '01' : (t === -1 ? '10' : '00');
      const op = t === 1 ? 'ADD' : (t === -1 ? 'SUB' : 'SKIP');
      const weightTxt = t === 1 ? '+1' : (t === -1 ? '−1' : '0');
      const kind = t === 1 ? 'add' : (t === -1 ? 'sub' : 'skip');

      let deltaTxt = 'skip';
      if (t === 1) {
        acc += act;
        addCnt += 1;
        deltaTxt = fmtSigned(act);
        steps.push({ label: `ADD ${fmtSigned(act)}`, val: acc, kind: 'add' });
      } else if (t === -1) {
        acc -= act;
        subCnt += 1;
        deltaTxt = fmtSigned(-act);
        steps.push({ label: `SUB ${fmtSigned(act)}`, val: acc, kind: 'sub' });
      } else {
        skipCnt += 1;
        steps.push({ label: 'SKIP', val: acc, kind: 'skip' });
      }

      return `
        <button type="button" class="vexp-trit-card is-${kind}" data-trit-idx="${idx}"
                aria-label="Bits ${BIT_LABELS[idx]}, value ${weightTxt} ${op}, activation ${fmtSigned(act)}. Click to cycle.">
          <span class="vexp-trit-pos">${BIT_LABELS[idx]}</span>
          <strong class="vexp-trit-bits">${bits}</strong>
          <span class="vexp-trit-op">${weightTxt} &middot; ${op}</span>
          <span class="vexp-trit-act">x[${idx}] = ${fmtSigned(act)}</span>
          <span class="vexp-trit-delta">${deltaTxt}</span>
        </button>
      `;
    }).join('');

    tritGridEl.querySelectorAll('[data-trit-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.getAttribute('data-trit-idx'));
        curTrits[i] = curTrits[i] === 0 ? 1 : (curTrits[i] === 1 ? -1 : 0);
        curByteLabel = 'Edited Byte';
        renderTernary();
      });
    });

    if (byteVal === 0x00) {
      sumTapeEl.innerHTML = `
        <div class="vexp-fast-skip">
          <strong>0x00 Fast-Skip!</strong> The LC8670 tests <code>bnz</code> once and skips all 4 weights in a single branch.
        </div>`;
    } else {
      sumTapeEl.innerHTML = steps.map((st, idx) => {
        const arrow = idx > 0 ? '<span class="vexp-tape-arr" aria-hidden="true">&rarr;</span>' : '';
        const isLast = idx === steps.length - 1;
        return `${arrow}<span class="vexp-tape-step is-${st.kind}${isLast ? ' is-final' : ''}">
          <em>${st.label}</em>
          <strong>${fmtSigned(st.val)}</strong>
        </span>`;
      }).join('');
    }

    sumFootEl.innerHTML = `
      <span>${addCnt} ADD &middot; ${subCnt} SUB &middot; ${skipCnt} SKIP</span>
      <strong>Dot sum = ${fmtSigned(acc)}</strong>
    `;
  }

  nextByteBtn.addEventListener('click', () => {
    sampleIdx = (sampleIdx + 1) % ternarySamples.length;
    const s = ternarySamples[sampleIdx];
    curTrits = unpackTrits(s.byte);
    curActs = [...s.act];
    curByteLabel = s.label;
    renderTernary();
  });

  // ── Lab 04 Renderer: MinGRU Memory Gate Visualizer ──────────────────────
  function renderGate() {
    const z = gateZ;
    const newPct = Math.round((z / 255) * 100);
    const oldPct = 100 - newPct;

    gateSlider.value = String(z);
    gateReadout.textContent = `z = ${z}`;
    gateMixEl.textContent = `${oldPct}% old · ${newPct}% new`;

    presetBtns.forEach((b) => {
      const bz = Number(b.getAttribute('data-z'));
      b.classList.toggle('is-active', Math.abs(bz - z) <= 4);
    });

    const blended = GATE_OLD_H.map((hv, i) => blendInt8(hv, GATE_CAND_H[i], z));

    let stateTag = 'Holding "AITA FOR"';
    let stateTone = 'is-hold';
    if (z >= 175) {
      stateTag = 'Overwriting with "PARTY?"';
      stateTone = 'is-write';
    } else if (z >= 80) {
      stateTag = 'Blending old + new';
      stateTone = 'is-blend';
    }

    const rows = [
      {
        title: 'Old memory h<sub>t&minus;1</sub>',
        tag: '"AITA FOR"',
        tagCls: 'is-old',
        vals: GATE_OLD_H,
      },
      {
        title: 'New candidate h&#771;',
        tag: '"PARTY?"',
        tagCls: 'is-new',
        vals: GATE_CAND_H,
      },
      {
        title: 'Updated state h<sub>t</sub>',
        tag: stateTag,
        tagCls: stateTone,
        vals: blended,
        isResult: true,
      },
    ];

    gateRowsEl.innerHTML = rows.map((row) => `
      <div class="vexp-gate-row${row.isResult ? ' is-result' : ''}">
        <div class="vexp-gate-row-head">
          <span class="vexp-gate-row-title">${row.title}</span>
          <span class="vexp-gate-tag ${row.tagCls}">${row.tag}</span>
        </div>
        <div class="vexp-cells">
          ${row.vals.map((v, i) => {
            const mag = Math.round((Math.abs(v) / 127) * 100);
            const signCls = v >= 0 ? 'is-pos' : 'is-neg';
            const selCls = i === activeLane ? ' is-lane-active' : '';
            return `
              <button type="button" class="vexp-cell ${signCls}${selCls}" data-lane="${i}"
                      aria-label="Lane ${i}, value ${fmtSigned(v)}">
                <span class="vexp-cell-bar-wrap" aria-hidden="true">
                  <span class="vexp-cell-bar" style="height:${Math.max(10, mag)}%"></span>
                </span>
                <span class="vexp-cell-val">${fmtSigned(v)}</span>
              </button>`;
          }).join('')}
        </div>
      </div>
    `).join('');

    gateRowsEl.querySelectorAll('[data-lane]').forEach((btn) => {
      btn.addEventListener('click', () => {
        activeLane = Number(btn.getAttribute('data-lane'));
        renderGate();
      });
    });

    const hOld = GATE_OLD_H[activeLane];
    const hNew = GATE_CAND_H[activeLane];
    const hOut = blended[activeLane];
    gateMathEl.innerHTML = `
      <span class="vexp-math-lbl">Lane ${activeLane}</span>
      <code>((255&minus;${z})&middot;(${fmtSigned(hOld)}) + ${z}&middot;(${fmtSigned(hNew)})) / 255 = <strong>${fmtSigned(hOut)}</strong></code>
    `;
  }

  gateSlider.addEventListener('input', () => {
    gateZ = Number(gateSlider.value);
    renderGate();
  });

  presetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      gateZ = Number(btn.getAttribute('data-z'));
      renderGate();
    });
  });

  // Initial render for labs 02-04
  renderRace();
  renderTernary();
  renderGate();

  // ── Lab 05: 448-Token ROM BPE Tokenizer Playground ──────────────────────
  const BPE_SPECIALS = [
    { id: 0, label: '<ANY>',    raw: '<ANY>' },
    { id: 1, label: '<EOS>',    raw: '<EOS>' },
    { id: 2, label: '\\n',      raw: '\n' },
    { id: 3, label: '␣',        raw: ' ' },
    { id: 4, label: '<ASKRED>', raw: '<ASKRED>' },
    { id: 5, label: '<AITA>',   raw: '<AITA>' },
    { id: 6, label: '<ELI5>',   raw: '<ELI5>' },
    { id: 7, label: '<DADJOK>', raw: '<DADJOK>' },
  ];
  const BPE_SUB_TAG_MAP = {
    'r/ASKRED': '<ASKRED>',
    'r/AITA': '<AITA>',
    'r/ELI5': '<ELI5>',
    'r/DADJOK': '<DADJOK>',
    'r/ALL': '<ANY>',
  };

  const bpeInputEl = container.querySelector('#bpe-input');
  const bpeLiveBtn = container.querySelector('#bpe-load-live');
  const bpePresetBtns = container.querySelectorAll('[data-bpe-preset]');
  const bpeStatToks = container.querySelector('#bpe-stat-toks');
  const bpeStatChars = container.querySelector('#bpe-stat-chars');
  const bpeStatRatio = container.querySelector('#bpe-stat-ratio');
  const bpeStatSplit = container.querySelector('#bpe-stat-split');
  const bpeChipsEl = container.querySelector('#bpe-chips');
  const bpeFilterBtns = container.querySelectorAll('[data-bpe-filter]');
  const bpeSearchEl = container.querySelector('#bpe-vocab-search');
  const bpeVocabGrid = container.querySelector('#bpe-vocab-grid');

  let bpeVocab = [];          // [{ id, raw, display, kind }]
  let bpeMergeSorted = [];    // BPE merges (52..447) sorted longest-first
  let bpeCharMap = new Map(); // single ASCII char -> id (8..51, plus ' ' -> 3, '\n' -> 2)
  let bpeFilter = 'all';
  let bpeSearch = '';
  let bpeSelectedId = -1;

  function formatTokDisplay(raw, id) {
    if (id <= 7) return BPE_SPECIALS[id].label;
    return raw.replace(/ /g, '␣').replace(/\n/g, '\\n');
  }

  function loadBpeVocabFromRom(romBytes, weightsMeta) {
    const base = weightsMeta.base || 0x1800;
    const u16 = (off) => romBytes[base + off] | (romBytes[base + off + 1] << 8);
    const V = weightsMeta.V || u16(8);
    const offVocab = weightsMeta.offVocab || u16(10);
    const tokBytes = weightsMeta.tokBytes || romBytes[base + 0x19] || 8;

    bpeVocab = [];
    bpeCharMap = new Map([[' ', 3], ['\n', 2]]);
    const merges = [];

    for (let v = 0; v < V; v++) {
      let raw = '';
      let kind = 'bpe';
      if (v <= 7) {
        raw = BPE_SPECIALS[v].raw;
        kind = 'ctrl';
      } else {
        const start = base + offVocab + v * tokBytes;
        for (let i = 0; i < tokBytes; i++) {
          const c = romBytes[start + i];
          if (c === 0) break;
          raw += String.fromCharCode(c);
        }
        kind = v <= 51 ? 'char' : 'bpe';
        if (v <= 51 && raw.length === 1) {
          bpeCharMap.set(raw, v);
        } else if (v >= 52 && raw.length > 0) {
          merges.push({ id: v, raw });
        }
      }
      bpeVocab.push({
        id: v,
        raw,
        display: formatTokDisplay(raw, v),
        kind,
      });
    }

    merges.sort((a, b) => b.raw.length - a.raw.length || a.id - b.id);
    bpeMergeSorted = merges;
    renderBpePlayground();
    renderBpeVocabTable();
  }

  function tokenizeBpe(inputText) {
    if (!bpeVocab.length) return [];
    const upper = (inputText || '').toUpperCase();
    const out = [];
    let i = 0;
    while (i < upper.length) {
      // 1. Check explicit control tags like <ASKRED>, <AITA>, <ELI5>, <DADJOK>, <ANY>, <EOS>
      let matchedCtrl = null;
      if (upper[i] === '<') {
        for (const sp of BPE_SPECIALS) {
          if (sp.raw.startsWith('<') && upper.startsWith(sp.raw, i)) {
            matchedCtrl = sp;
            break;
          }
        }
      }
      if (matchedCtrl) {
        out.push({ id: matchedCtrl.id, display: matchedCtrl.label, raw: matchedCtrl.raw, kind: 'ctrl' });
        i += matchedCtrl.raw.length;
        // Skip single separator space immediately after a subreddit control tag
        if (upper[i] === ' ') i += 1;
        continue;
      }

      // 2. Longest-match against ROM BPE merges (52..447)
      let matchedMerge = null;
      for (let m = 0; m < bpeMergeSorted.length; m++) {
        const entry = bpeMergeSorted[m];
        if (upper.startsWith(entry.raw, i)) {
          matchedMerge = entry;
          break;
        }
      }
      if (matchedMerge) {
        out.push({
          id: matchedMerge.id,
          display: formatTokDisplay(matchedMerge.raw, matchedMerge.id),
          raw: matchedMerge.raw,
          kind: 'bpe',
        });
        i += matchedMerge.raw.length;
        continue;
      }

      // 3. Single ASCII char fallback (8..51, plus space=3 and newline=2)
      const ch = upper[i];
      if (bpeCharMap.has(ch)) {
        const cid = bpeCharMap.get(ch);
        out.push({
          id: cid,
          display: formatTokDisplay(ch, cid),
          raw: ch,
          kind: cid <= 7 ? 'ctrl' : 'char',
        });
        i += 1;
        continue;
      }

      // 4. Character outside the 448-token ASCII alphabet
      out.push({ id: -1, display: ch, raw: ch, kind: 'oov' });
      i += 1;
    }
    return out;
  }

  function renderBpePlayground() {
    if (!bpeChipsEl || !bpeVocab.length) return;
    const rawText = bpeInputEl ? bpeInputEl.value : '';
    const tokens = tokenizeBpe(rawText);
    const nonCtrlChars = rawText.replace(/<(ASKRED|AITA|ELI5|DADJOK|ANY|EOS)>\s*/gi, '').length;
    const nonCtrlToks = tokens.filter((t) => t.kind !== 'ctrl' && t.kind !== 'oov').length;
    const bpeHits = tokens.filter((t) => t.kind === 'bpe').length;
    const charHits = tokens.filter((t) => t.kind === 'char').length;
    const ctrlHits = tokens.filter((t) => t.kind === 'ctrl').length;
    const ratio = nonCtrlToks > 0 ? (nonCtrlChars / nonCtrlToks).toFixed(2) : '0.00';

    if (bpeStatToks) bpeStatToks.textContent = String(tokens.length);
    if (bpeStatChars) bpeStatChars.textContent = String(nonCtrlChars);
    if (bpeStatRatio) bpeStatRatio.textContent = `${ratio}×`;
    if (bpeStatSplit) bpeStatSplit.textContent = `${bpeHits} / ${charHits} / ${ctrlHits}`;

    if (!tokens.length) {
      bpeChipsEl.innerHTML = '<span class="bpe-loading">Type a phrase above to see how the VMU encodes it.</span>';
      return;
    }

    bpeChipsEl.innerHTML = tokens.map((t) => {
      const idStr = t.id >= 0 ? `#${t.id}` : 'OOV';
      const activeCls = t.id >= 0 && t.id === bpeSelectedId ? ' is-selected' : '';
      return `
        <button type="button" class="bpe-tok-chip is-${t.kind}${activeCls}" data-tok-id="${t.id}"
                title="${t.id >= 0 ? `Token #${t.id} (${t.kind.toUpperCase()})` : 'Not in 448-token ROM alphabet'}">
          <span class="bpe-tok-str">${escHtml(t.display)}</span>
          <span class="bpe-tok-id">${idStr}</span>
        </button>
      `;
    }).join('');

    bpeChipsEl.querySelectorAll('[data-tok-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = Number(btn.getAttribute('data-tok-id'));
        if (id < 0) return;
        bpeSelectedId = id;
        bpeFilter = 'all';
        bpeSearch = '';
        if (bpeSearchEl) bpeSearchEl.value = '';
        bpeFilterBtns.forEach((fb) => fb.classList.toggle('is-active', fb.dataset.bpeFilter === 'all'));
        renderBpePlayground();
        renderBpeVocabTable();
        const target = bpeVocabGrid?.querySelector(`[data-vocab-id="${id}"]`);
        if (target) target.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      });
    });
  }

  function renderBpeVocabTable() {
    if (!bpeVocabGrid || !bpeVocab.length) return;
    const q = bpeSearch.trim().toUpperCase();
    const filtered = bpeVocab.filter((item) => {
      if (bpeFilter !== 'all' && item.kind !== bpeFilter) return false;
      if (!q) return true;
      return (
        String(item.id).includes(q.replace(/^#/, '')) ||
        item.raw.toUpperCase().includes(q) ||
        item.display.toUpperCase().includes(q)
      );
    });

    if (!filtered.length) {
      bpeVocabGrid.innerHTML = '<div class="bpe-empty">No ROM tokens match that filter.</div>';
      return;
    }

    bpeVocabGrid.innerHTML = filtered.map((item) => `
      <button type="button" class="bpe-vocab-cell is-${item.kind}${item.id === bpeSelectedId ? ' is-selected' : ''}"
              data-vocab-id="${item.id}" title="Click to append token #${item.id} to input">
        <span class="bpe-vid">${item.id}</span>
        <span class="bpe-vstr">${escHtml(item.display)}</span>
      </button>
    `).join('');

    bpeVocabGrid.querySelectorAll('[data-vocab-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = Number(btn.getAttribute('data-vocab-id'));
        const entry = bpeVocab[id];
        if (!entry || !bpeInputEl) return;
        bpeSelectedId = id;
        bpeInputEl.value = (bpeInputEl.value || '') + (id <= 7 && id !== 3 ? `${entry.raw} ` : entry.raw);
        renderBpePlayground();
        renderBpeVocabTable();
      });
    });
  }

  bpeInputEl?.addEventListener('input', () => {
    bpeSelectedId = -1;
    renderBpePlayground();
  });

  bpeLiveBtn?.addEventListener('click', () => {
    if (!bpeInputEl) return;
    const live = getLiveHeadline ? getLiveHeadline() : null;
    if (live && live.text) {
      const prefix = BPE_SUB_TAG_MAP[live.sub] || '<ASKRED>';
      bpeInputEl.value = `${prefix} ${live.text}`;
      bpeSelectedId = -1;
      renderBpePlayground();
    }
  });

  bpePresetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!bpeInputEl) return;
      bpeInputEl.value = btn.getAttribute('data-bpe-preset') || '';
      bpeSelectedId = -1;
      renderBpePlayground();
    });
  });

  bpeFilterBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      bpeFilter = btn.dataset.bpeFilter || 'all';
      bpeFilterBtns.forEach((fb) => fb.classList.toggle('is-active', fb === btn));
      renderBpeVocabTable();
    });
  });

  bpeSearchEl?.addEventListener('input', () => {
    bpeSearch = bpeSearchEl.value || '';
    renderBpeVocabTable();
  });

  return {
    /**
     * Once `vmu_ssm.vms` finishes loading, boot the real integer E2E pipeline
     * engine directly from Flash ROM bytes and enrich the Ternary Byte Inspector deck.
     */
    attachRom(romBytes, weightsMeta) {
      if (!romBytes || !weightsMeta) return;

      // 0. Populate 448-Token ROM BPE Tokenizer Playground from real ROM bytes
      try {
        loadBpeVocabFromRom(romBytes, weightsMeta);
      } catch (err) {
        if (bpeChipsEl) {
          bpeChipsEl.innerHTML = `<span class="bpe-loading">Could not parse vocab (${escHtml(err.message)}).</span>`;
        }
      }

      // 1. Initialize live End-to-End Token Pipeline on real ROM weights
      try {
        engine = new VssmPipelineEngine(romBytes);
        resetPhrase(phraseIdx);
      } catch (err) {
        if (s1BodyEl) {
          s1BodyEl.innerHTML = `<div class="e2e-loading">Could not parse ROM weights (${escHtml(err.message)}).</div>`;
        }
      }

      // 2. Enrich Ternary Byte Inspector with genuine Flash ROM bytes
      const start = 0x1800 + (weightsMeta.offLayers || 0) + 16;
      const end = Math.min(romBytes.length, 0x1800 + (weightsMeta.offLmHead || 0));
      if (end <= start + 64) return;

      const actsBank = [
        [28, -14, 42, -19],
        [34, 18, -26, 15],
        [-31, 22, 16, -24],
        [19, -27, 35, 12],
        [40, -16, -22, 29],
        [-18, 33, -25, 21],
      ];

      let addr96 = -1;
      let addr00 = -1;
      const picked = [];
      const seenBytes = new Set([0x96, 0x00]);

      for (let a = start; a < end; a++) {
        const b = romBytes[a];
        if (addr96 < 0 && b === 0x96) addr96 = a;
        if (addr00 < 0 && b === 0x00) addr00 = a;
        if (addr96 >= 0 && addr00 >= 0) break;
      }

      const stride = Math.max(17, Math.floor((end - start) / 24));
      for (let a = start + 64; a < end && picked.length < 4; a += stride) {
        const b = romBytes[a];
        if (isCleanTernaryByte(b) && !seenBytes.has(b)) {
          seenBytes.add(b);
          picked.push({
            byte: b,
            label: `ROM $${a.toString(16).toUpperCase().padStart(4, '0')}`,
            act: actsBank[(picked.length + 1) % actsBank.length],
          });
        }
      }

      const nextDeck = [
        {
          byte: 0x96,
          label: addr96 >= 0 ? `ROM $${addr96.toString(16).toUpperCase().padStart(4, '0')}` : 'Packed Flash Byte',
          act: actsBank[0],
        },
        ...picked.slice(0, 2),
        {
          byte: 0x00,
          label: addr00 >= 0 ? `ROM $${addr00.toString(16).toUpperCase().padStart(4, '0')} · Zero-Skip` : 'Zero-Skip Byte',
          act: actsBank[0],
        },
        ...picked.slice(2),
      ];

      if (nextDeck.length >= 3) {
        ternarySamples = nextDeck;
        if (sampleIdx === 0 && packTrits(curTrits) === 0x96) {
          curByteLabel = ternarySamples[0].label;
          byteSrcEl.textContent = curByteLabel;
        }
      }
    },
  };
}
