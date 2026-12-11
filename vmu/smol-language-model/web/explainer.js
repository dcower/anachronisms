/**
 * Interactive Visual Explainer for r/VMU (VSSM v4.0)
 *
 * Five zero-dependency widgets backed directly by the loaded `vmu_ssm.vms` ROM:
 *   01. End-to-End Token Pipeline: traces one token through VSSM v4.0 (weight-tied INT4 Emb+LM,
 *       k=3 Flash conv, col/row pos emb, L1 Pre-Norm, ALL-INT4 MinGRU + diag feedback, Dual-Tile
 *       SiLU4 FFN, per-row lm_head, decode_cfg=0x03 guard) -> 48x32 olive LCD
 *   02. Memory Race: Transformer KV cache (384 B/token -> OOM at token 2) vs. MinGRU (192 B fixed)
 *   03. 4-Bit Sign-Magnitude Byte Inspector: 2 INT4 weights/byte + lossless |x|>>1 packing
 *   04. MinGRU Memory Gate Visualizer: 8-bit integer blend h_t = (1 - z) * h_{t-1} + z * h~
 *   05. 448-Token ROM BPE Tokenizer Playground (reads off_vocab directly from vmu_ssm.vms)
 */

const VMU_RAM_BYTES = 512;
const LAYERS = 3;
const DIM = 64;
const MINGRU_STATE_BYTES = LAYERS * DIM; // 192 B
const MINGRU_OTHER_BYTES = 299;          // 64B x + 48B FFN + 36B Top-12 + 13B peak stack + 138B ctrl/hist/SM_LSB = 491 B peak
const KV_BYTES_PER_TOKEN = 2 * LAYERS * DIM; // 384 B/token (K + V per layer, int8)
const MAX_TOKENS = 32;
const CEILING_PCT = 44; // Position of the 512 B red ceiling line on the horizontal track

const SAMPLE_STREAM = [
  'AITA', 'FOR', 'BEING', 'UPSET', 'AT', 'MY', 'MOM', '?',
  'WHAT', 'IS', 'YOUR', 'FAVORITE', 'SONG', 'OF', 'YOUR', 'LIFE', '?',
  'WHY', 'DOES', 'SLEEP', 'BRAIN', 'WORK', '?',
  'WHAT', 'DO', 'YOU', 'CALL', 'A', 'TATTOO', 'TO', 'MICROWAVE', '?',
];

// Curated authentic sign-magnitude INT4 Flash bytes (hi nib = w[1], lo nib = w[0]; b3=sign, b2:0=mag)
const DEFAULT_INT4_SAMPLES = [
  { byte: 0xD5, label: 'MinGRU W_z Byte',  act: [46, -34] },
  { byte: 0x3A, label: 'FFN W_up Byte',    act: [-52, 28] },
  { byte: 0x06, label: 'Half-Zero Skip',   act: [38, -44] },
  { byte: 0xE7, label: 'Per-Row LM Head',  act: [62, 50]  },
  { byte: 0x00, label: 'Zero-Skip Byte',   act: [46, -34] },
  { byte: 0xB4, label: 'Residual W_o Row', act: [-26, -58] },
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

// Four authentic v4.0 BPE-tokenized starting phrases matching vmu_ssm.vms (V=448 pruned-BPE)
const E2E_PHRASES = [
  {
    id: 'aita',
    label: 'AITA FOR ',
    sub: 'r/AITA',
    primeTokens: [5, 52, 2],       // <AITA>, "AITA FOR", "\n"
    seed: 0x4C3C,
  },
  {
    id: 'what',
    label: 'WHAT IS YOUR ',
    sub: 'r/ASKRED',
    primeTokens: [4, 108, 100, 2], // <ASKRED>, "WHAT IS ", "YOUR", "\n"
    seed: 0x295C,
  },
  {
    id: 'why',
    label: 'WHY DOES ',
    sub: 'r/ELI5',
    primeTokens: [6, 327, 2],      // <ELI5>, "WHY DOES", "\n"
    seed: 0xCAFE,
  },
  {
    id: 'dadjok',
    label: 'WHAT DO YOU ',
    sub: 'r/DADJOK',
    primeTokens: [7, 58, 126, 2],  // <DADJOK>, "WHAT ", "DO YOU", "\n"
    seed: 0x730D,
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

function mulI8Q7(a, b) {
  if (a === 0 || b === 0) return 0;
  const prod = (Math.abs(a) * Math.abs(b)) >> 7;
  return ((a < 0) !== (b < 0)) ? -prod : prod;
}

function symRshift1(v) {
  return v < 0 ? -((-v) >> 1) : (v >> 1);
}

function foldPrenormScale(scaleU8, shiftU8, gU8) {
  let prod = scaleU8 * gU8;
  let sh = shiftU8 + 6;
  while (prod > 255 && sh > 8) {
    prod >>= 1;
    sh -= 1;
  }
  while (sh > 15) {
    prod >>= 1;
    sh -= 1;
  }
  const effSc = prod < 1 ? 1 : (prod > 255 ? 255 : prod);
  return [effSc, sh];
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

function fmtBinaryNibs(b) {
  const s = (b & 0xFF).toString(2).padStart(8, '0');
  return `${s.slice(0, 4)} ${s.slice(4, 8)}`;
}

function decodeSignMagNibble(n) {
  const mag = n & 0x07;
  const neg = (n & 0x08) !== 0;
  if (mag === 0) return 0;
  return neg ? -mag : mag;
}

function encodeSignMagNibble(w) {
  if (w === 0) return 0;
  const mag = Math.min(7, Math.abs(w));
  return w < 0 ? (0x08 | mag) : mag;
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
 * Pure-integer VSSM v4.0 (and v3-compatible) inference engine operating directly
 * on the loaded `vmu_ssm.vms` Flash binary — matching ml/ref_infer.py and lc8670.js.
 */
export class VssmPipelineEngine {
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
    this.flags2 = this.ver >= 4 ? romBytes[base + 0x1C] : 0;
    this.decodeCfg = this.ver >= 4 ? romBytes[base + 0x1D] : 0;
    this.offExtra = this.ver >= 4 ? u16(0x1E) : 0;

    this.tiedEmb = this.ver >= 4 && !!(this.flags & 0x04);
    this.i4Mg = this.ver >= 4 && !!(this.flags & 0x08);
    this.i4Up = this.ver >= 4 && !!(this.flags & 0x10);
    this.i4Dn = this.ver >= 4 && !!(this.flags & 0x20);
    this.usePreNorm = this.ver >= 4 && !!(this.flags & 0x40);
    this.useActLut = this.ver >= 4 && !!(this.flags & 0x80);
    this.useConvL0 = this.ver >= 4 && !!(this.flags2 & 0x02);
    this.useDiagFb = this.ver >= 4 && !!(this.flags2 & 0x04);
    this.useHInit = this.ver >= 4 && !!(this.flags2 & 0x08);
    this.usePosEmb = this.ver >= 4 && !!(this.flags2 & 0x10);
    this.perRowLm = this.ver >= 4 && !!(this.flags2 & 0x20);
    this.perRowLay = this.ver >= 4 && !!(this.flags2 & 0x40);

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

    let lpos = base + this.offLuts;
    this.sigLut = romBytes.subarray(lpos, lpos + 256); lpos += 256;
    this.tanLut = Int8Array.from(romBytes.subarray(lpos, lpos + 256), toI8); lpos += 256;
    this.expLut = romBytes.subarray(lpos, lpos + 256); lpos += 256;
    this.invNormLut = this.usePreNorm ? romBytes.subarray(lpos, lpos + 256) : null;
    if (this.usePreNorm) lpos += 256;
    this.actLut = this.useActLut ? Int8Array.from(romBytes.subarray(lpos, lpos + 256), toI8) : null;
    if (this.useActLut) lpos += 256;

    this.embLut = Int8Array.from(
      romBytes.subarray(base + this.offEmb, base + this.offEmb + 16),
      toI8
    );
    this.embPackedOff = this.tiedEmb ? (base + this.offLmHead) : (base + this.offEmb + 16);

    const parseMat = (off, M, K, isInt4, perRow) => {
      const wLen = M * (isInt4 ? (K >> 1) : (K >> 2));
      const bOff = off + wLen;
      if (perRow) {
        const scOff = bOff + M;
        return {
          M, K, isInt4, perRow: true,
          wOff: off, wLen, bOff, scOff,
          scale: 0,
          shift: romBytes[scOff + M],
          next: scOff + M + 1,
        };
      }
      return {
        M, K, isInt4, perRow: false,
        wOff: off, wLen, bOff, scOff: 0,
        scale: romBytes[bOff + M],
        shift: romBytes[bOff + M + 1],
        next: bOff + M + 2,
      };
    };

    let pos = base + this.offLayers;
    this.layers = [];
    for (let l = 0; l < this.L; l++) {
      const wz = parseMat(pos, this.D, this.D, this.i4Mg, this.perRowLay); pos = wz.next;
      const wh = parseMat(pos, this.D, this.D, this.i4Mg, this.perRowLay); pos = wh.next;
      let uZ = null;
      let uH = null;
      if (this.useDiagFb) {
        uZ = Int8Array.from(romBytes.subarray(pos, pos + this.D), toI8); pos += this.D;
        uH = Int8Array.from(romBytes.subarray(pos, pos + this.D), toI8); pos += this.D;
      }
      const wo = parseMat(pos, this.D, this.D, this.i4Mg, this.perRowLay); pos = wo.next;
      const ffn = [];
      for (let f = 0; f < this.nFfn; f++) {
        const up = parseMat(pos, this.D_ff, this.D, this.i4Up, this.perRowLay); pos = up.next;
        const dn = parseMat(pos, this.D, this.D_ff, this.i4Dn, this.perRowLay); pos = dn.next;
        ffn.push([up, dn]);
      }

      // Weight sign mix (+ / - / 0) for this layer's gate matrices
      let cPos = 0;
      let cNeg = 0;
      let cZero = 0;
      for (const mat of [wz, wh]) {
        if (mat.isInt4) {
          for (let i = 0; i < mat.wLen; i++) {
            const b = romBytes[mat.wOff + i];
            const w0 = decodeSignMagNibble(b & 0x0F);
            const w1 = decodeSignMagNibble((b >> 4) & 0x0F);
            if (w0 > 0) cPos++; else if (w0 < 0) cNeg++; else cZero++;
            if (w1 > 0) cPos++; else if (w1 < 0) cNeg++; else cZero++;
          }
        } else {
          for (let i = 0; i < mat.wLen; i++) {
            const b = romBytes[mat.wOff + i];
            for (let sh = 0; sh < 8; sh += 2) {
              const t = TDEC[(b >> sh) & 3];
              if (t === 1) cPos++; else if (t === -1) cNeg++; else cZero++;
            }
          }
        }
      }
      const tot = cPos + cNeg + cZero || 1;
      this.layers.push({
        wz, wh, uZ, uH, wo, ffn,
        weightMix: {
          posPct: Math.round((cPos / tot) * 100),
          negPct: Math.round((cNeg / tot) * 100),
          zeroPct: Math.max(0, 100 - Math.round((cPos / tot) * 100) - Math.round((cNeg / tot) * 100)),
        },
      });
    }

    this.lmHead = parseMat(base + this.offLmHead, this.V, this.D, !!(this.flags & 0x02), this.perRowLm);

    this.convW1 = null;
    this.convW2 = null;
    this.posLut = null;
    this.colEmb = null;
    this.rowEmb = null;
    if (this.ver >= 4 && this.offExtra) {
      let ep = base + this.offExtra;
      if (this.useConvL0) {
        this.convW1 = Int8Array.from(romBytes.subarray(ep, ep + this.D), toI8); ep += this.D;
        this.convW2 = Int8Array.from(romBytes.subarray(ep, ep + this.D), toI8); ep += this.D;
      }
      if (this.useHInit) {
        ep += 5 * this.L * (this.D >> 1);
      }
      if (this.usePosEmb) {
        this.posLut = Int8Array.from(romBytes.subarray(ep, ep + 16), toI8); ep += 16;
        const unpackSlots = (nSlots) => {
          const out = [];
          for (let s = 0; s < nSlots; s++) {
            const vec = new Int8Array(this.D);
            for (let i = 0; i < (this.D >> 1); i++) {
              const b = romBytes[ep++];
              vec[i * 2] = this.posLut[b & 0x0F];
              vec[i * 2 + 1] = this.posLut[(b >> 4) & 0x0F];
            }
            out.push(vec);
          }
          return out;
        };
        this.colEmb = unpackSlots(12);
        this.rowEmb = unpackSlots(4);
      }
    }
  }

  _unpackEmb(tok) {
    const D = this.D;
    const addr = this.embPackedOff + tok * (D >> 1);
    const out = new Int8Array(D);
    for (let i = 0; i < (D >> 1); i++) {
      const b = this.rom[addr + i];
      out[i * 2] = this.embLut[b & 0x0F];
      out[i * 2 + 1] = this.embLut[(b >> 4) & 0x0F];
    }
    return out;
  }

  _prenormG(vec) {
    if (!this.usePreNorm || !this.invNormLut) return null;
    let s = 0;
    for (let i = 0; i < vec.length; i++) {
      s += vec[i] < 0 ? -vec[i] : vec[i];
    }
    const idx = Math.min(255, s >> 5);
    return this.invNormLut[idx];
  }

  _dotRow(mat, r, vec, vecHalf, gPrenorm) {
    const rom = this.rom;
    let sc = mat.perRow ? rom[mat.scOff + r] : mat.scale;
    let sh = mat.shift;
    if (gPrenorm !== null) {
      [sc, sh] = foldPrenormScale(sc, sh, gPrenorm);
    }
    let acc = 0;
    if (mat.isInt4) {
      let p = mat.wOff + r * (mat.K >> 1);
      for (let c = 0; c < mat.K; c += 2) {
        const b = rom[p++];
        const w0 = decodeSignMagNibble(b & 0x0F);
        const w1 = decodeSignMagNibble((b >> 4) & 0x0F);
        if (w0) acc += w0 * vecHalf[c];
        if (w1) acc += w1 * vecHalf[c + 1];
      }
    } else {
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
    }
    const q = (Math.abs(acc) * sc) >> sh;
    const val = acc < 0 ? -q : q;
    return clampI8(val + toI8(rom[mat.bOff + r]));
  }

  createState() {
    return {
      h: Array.from({ length: this.L }, () => new Int8Array(this.D)),
      hist: [],
      col: 0,
      row: 0,
    };
  }

  _advanceCursor(st, tok) {
    if (tok === 2) {
      st.col = 0;
      if (st.row < 3) st.row += 1;
      return;
    }
    if (tok < 3 || (tok >= 4 && tok <= 7)) return;
    const s = this.vocab[tok] || '';
    for (let i = 0; i < s.length; i++) {
      if (s[i] === '\n') {
        st.col = 0;
        if (st.row < 3) st.row += 1;
      } else {
        if (st.col === 12) {
          st.col = 0;
          if (st.row < 3) st.row += 1;
        }
        st.col += 1;
      }
    }
  }

  /**
   * Run one complete exact-integer VSSM v4.0 forward pass on `tok`, mutating `st`
   * in-place and returning rich per-stage telemetry for all 5 visual stages.
   */
  forwardTrace(st, tok) {
    const D = this.D;
    const D_ff = this.D_ff;
    const embAddr = this.embPackedOff + tok * (D >> 1);
    const rawEmbBytes = Uint8Array.from(this.rom.subarray(embAddr, embAddr + (D >> 1)));

    const x = this._unpackEmb(tok);
    const convTapsUsed = [];
    if (this.useConvL0 && this.convW1 && this.convW2) {
      if (st.hist.length >= 1) {
        const t1 = st.hist[st.hist.length - 1];
        const e1 = this._unpackEmb(t1);
        for (let k = 0; k < D; k++) {
          x[k] = clampI8(x[k] + mulI8Q7(this.convW1[k], e1[k]));
        }
        convTapsUsed.push(t1);
      }
      if (st.hist.length >= 2) {
        const t2 = st.hist[st.hist.length - 2];
        const e2 = this._unpackEmb(t2);
        for (let k = 0; k < D; k++) {
          x[k] = clampI8(x[k] + mulI8Q7(this.convW2[k], e2[k]));
        }
        convTapsUsed.push(t2);
      }
    }

    st.hist.push(tok);
    if (st.hist.length > 4) st.hist.shift();

    this._advanceCursor(st, tok);
    let cIdx = 0;
    let rIdx = 0;
    if (this.usePosEmb && this.colEmb && this.rowEmb) {
      cIdx = st.col >= 12 ? 0 : st.col;
      rIdx = Math.min(3, st.row + (st.col >= 12 ? 1 : 0));
      const ce = this.colEmb[cIdx];
      const re = this.rowEmb[rIdx];
      for (let k = 0; k < D; k++) {
        x[k] = clampI8(clampI8(x[k] + ce[k]) + re[k]);
      }
    }

    const xEmb = Int8Array.from(x);
    const tmp = new Int8Array(D_ff);
    const layerTraces = [];

    for (let l = 0; l < this.L; l++) {
      const lb = this.layers[l];
      const hl = st.h[l];
      const gMg = this._prenormG(x);
      const xHalf = this.i4Mg ? Int8Array.from(x, symRshift1) : null;
      let zSum = 0;

      for (let i = 0; i < D; i++) {
        let pz = this._dotRow(lb.wz, i, x, xHalf, gMg);
        let ph = this._dotRow(lb.wh, i, x, xHalf, gMg);
        if (this.useDiagFb && lb.uZ && lb.uH) {
          pz = clampI8(pz + mulI8Q7(lb.uZ[i], hl[i]));
          ph = clampI8(ph + mulI8Q7(lb.uH[i], hl[i]));
        }
        const z = this.sigLut[(pz & 0xFF) ^ 0x80];
        const ht = this.tanLut[(ph & 0xFF) ^ 0x80];
        zSum += z;
        const hu = (hl[i] & 0xFF) ^ 0x80;
        const htu = (ht & 0xFF) ^ 0x80;
        hl[i] = toI8((((255 - z) * hu + z * htu + 128) >> 8) ^ 0x80);
      }

      const hHalf = this.i4Mg ? Int8Array.from(hl, symRshift1) : null;
      for (let j = 0; j < D; j++) {
        x[j] = clampI8(x[j] + this._dotRow(lb.wo, j, hl, hHalf, null));
      }

      const ffnTiles = [];
      for (let f = 0; f < lb.ffn.length; f++) {
        const [up, dn] = lb.ffn[f];
        const gFf = this._prenormG(x);
        const xFfHalf = this.i4Up ? Int8Array.from(x, symRshift1) : null;
        let activeCount = 0;
        let peak = 0;
        for (let k = 0; k < D_ff; k++) {
          const v = this._dotRow(up, k, x, xFfHalf, gFf);
          const act = (this.useActLut && this.actLut) ? this.actLut[(v & 0xFF) ^ 0x80] : (v > 0 ? v : 0);
          tmp[k] = act;
          if (act !== 0) {
            activeCount++;
            if (Math.abs(act) > peak) peak = Math.abs(act);
          }
        }
        ffnTiles.push({
          tileIdx: f,
          activeCount,
          peak,
          tmp: Int8Array.from(tmp),
        });
        const tmpHalf = this.i4Dn ? Int8Array.from(tmp, symRshift1) : null;
        for (let j = 0; j < D; j++) {
          x[j] = clampI8(x[j] + this._dotRow(dn, j, tmp, tmpHalf, null));
        }
      }

      const zMean = Math.round(zSum / D);
      layerTraces.push({
        layerIdx: l,
        zMean,
        zPct: Math.round((zMean / 255) * 100),
        gMg: gMg !== null ? (gMg / 64).toFixed(2) : null,
        weightMix: lb.weightMix,
        hState: Int8Array.from(hl),
        ffnTiles,
        xOut: Int8Array.from(x),
      });
    }

    const xFinal = Int8Array.from(x);
    const gLm = this._prenormG(x);
    const xLmHalf = this.ver >= 4
      ? Int8Array.from(x, symRshift1)
      : Int8Array.from(x, (v) => v >> 1);
    const logits = new Int8Array(this.V);
    for (let v = 0; v < this.V; v++) {
      logits[v] = this._dotRow(this.lmHead, v, x, xLmHalf, gLm);
    }

    // Exact LC8670 decode_cfg=0x03 filter + Top-12 insertion sort (lower tok wins ties)
    const K = this.topK;
    const topTok = new Array(K).fill(0);
    const topVal = new Array(K).fill(-128);
    const wrapGuard = !!(this.decodeCfg & 0x01);
    const useRepPen = !!(this.decodeCfg & 0x02);
    const repPen = (this.decodeCfg & 0xFC) || 24;
    let guardedCount = 0;
    let penalizedCount = 0;

    for (let v = 0; v < this.V; v++) {
      let lv = logits[v];
      if (wrapGuard) {
        if (v === 1) {
          // <EOS> always allowed
        } else if (v === 0 || (v >= 4 && v <= 7)) {
          guardedCount++;
          continue;
        } else if (v === 2) {
          if (st.col === 0 || st.row >= 3) { guardedCount++; continue; }
        } else if (v === 3) {
          if (st.col === 0 || st.col >= 12) { guardedCount++; continue; }
        } else {
          const p = this.vocab[v] || '';
          if (p.length === 0 || (st.col === 0 && p[0] === ' ') || (st.col + p.length > 12)) {
            guardedCount++;
            continue;
          }
        }
      }
      if (useRepPen && v >= 52 && st.hist.includes(v)) {
        lv = clampI8(lv - repPen);
        penalizedCount++;
      }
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
      convTapsUsed,
      cursorCol: cIdx,
      cursorRow: rIdx,
      xEmb,
      layers: layerTraces,
      xFinal,
      logits,
      topTok,
      topVal,
      guardedCount,
      penalizedCount,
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
      if (topVal[k] <= -128) {
        weights[k] = 0;
        continue;
      }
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
  if (c >= 0x61 && c <= 0x7A) c -= 0x20;
  if (c < 0x20 || c > 0x5F) c = 0x3F;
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

  const hdrLeft = subLabel.toUpperCase().slice(0, 7);
  for (let i = 0; i < hdrLeft.length; i++) {
    stampGlyph4x6(px, hdrLeft.charCodeAt(i), i * 4, 0);
  }
  const hdrRight = tempLabel.toUpperCase().slice(0, 4);
  const rxStart = 48 - hdrRight.length * 4;
  for (let i = 0; i < hdrRight.length; i++) {
    stampGlyph4x6(px, hdrRight.charCodeAt(i), rxStart + i * 4, 0);
  }
  for (let x = 0; x < 48; x++) px[6 * 48 + x] = 1;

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
 * Build a 48-lane signed SiLU4 FFN scratchpad sparkbar SVG (teal positive, slate negative dip).
 */
function buildFfnTileSvg(tmp) {
  const n = tmp.length;
  const step = 4;
  const W = n * step;
  const H = 22;
  const base = 17;
  let bars = `<line x1="0" y1="${base}" x2="${W}" y2="${base}" stroke="var(--svg-bar-muted)" stroke-width="0.8" />`;
  for (let i = 0; i < n; i++) {
    const v = tmp[i];
    const x = i * step + 0.5;
    if (v === 0) {
      bars += `<rect x="${x.toFixed(1)}" y="${base - 1}" width="2.8" height="1.5" fill="var(--svg-bar-muted)" />`;
    } else if (v > 0) {
      const h = Math.max(2, (v / 127) * (base - 1));
      bars += `<rect x="${x.toFixed(1)}" y="${(base - h).toFixed(1)}" width="2.8" height="${h.toFixed(1)}" rx="0.5" fill="var(--svg-teal, #0D9488)" />`;
    } else {
      const h = Math.max(1.5, (Math.abs(v) / 36) * (H - base - 0.5));
      bars += `<rect x="${x.toFixed(1)}" y="${base}" width="2.8" height="${Math.min(H - base, h).toFixed(1)}" rx="0.4" fill="var(--svg-blue, #2B6CB0)" opacity="0.75" />`;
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
  const topSet = new Set(topTok.filter((_, idx) => topVal[idx] > -128));
  let minL = 127;
  let maxL = -127;
  for (let i = 0; i < V; i++) {
    if (logits[i] < minL) minL = logits[i];
    if (logits[i] > maxL) maxL = logits[i];
  }
  const span = Math.max(16, maxL - minL);
  const yFor = (v) => H - 4 - ((v - minL) / span) * (H - 12);
  let lastValid = topVal[0];
  for (let i = topVal.length - 1; i >= 0; i--) {
    if (topVal[i] > -128) { lastValid = topVal[i]; break; }
  }
  const cutY = yFor(lastValid);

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
  const hu = (hPrev & 0xFF) ^ 0x80;
  const htu = (hCand & 0xFF) ^ 0x80;
  return toI8((((255 - z) * hu + z * htu + 128) >> 8) ^ 0x80);
}

export function initVisualExplainer(container, opts = {}) {
  if (!container) return null;
  const getLiveHeadline = typeof opts.getLiveHeadline === 'function' ? opts.getLiveHeadline : null;

  // ── Shared state for E2E Pipeline (01) ──────────────────────────────────
  let engine = null;
  let phraseIdx = 0;
  let tempIdx = 1; // BAL
  let runState = null;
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

  let int4Samples = DEFAULT_INT4_SAMPLES.map((s) => ({ ...s, act: [...s.act] }));
  let sampleIdx = 0;
  let curWeights = [
    decodeSignMagNibble((int4Samples[0].byte >> 4) & 0x0F), // hi nibble (b7:4)
    decodeSignMagNibble(int4Samples[0].byte & 0x0F),        // lo nibble (b3:0)
  ];
  let curActs = [...int4Samples[0].act];
  let curByteLabel = int4Samples[0].label;

  let gateZ = 48;
  let activeLane = 0;

  container.innerHTML = `
    <!-- Lab 01: End-to-End Token Pipeline -->
    <article class="vexp-card e2e-card" id="e2e-pipeline" aria-label="Interactive end-to-end token pipeline">
      <div class="vexp-head">
        <div class="vexp-title-row">
          <span class="explainer-num">01</span>
          <div>
            <h3>VSSM v4.0 Forward Pass: Input to LCD</h3>
            <p class="vexp-sub">
              Trace one token through the loaded <code>vmu_ssm.vms</code> binary: weight-tied INT4
              embeddings, Flash <code>k=3</code> conv, 2D cursor position, L1 Pre-Norm, ALL-INT4
              MinGRU + 2&times; SiLU4 FFN, per-row <code>lm_head</code>, and the 4&times;12 decode guard.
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
            <h4>Tied INT4 Embed + k=3 Conv + 2D Cursor Pos</h4>
            <span class="e2e-stage-meta" id="e2e-s1-meta">32 B Flash &rarr; 64-bar x</span>
          </div>
          <div class="e2e-s1-body" id="e2e-s1-body">
            <div class="e2e-loading">Waiting for <code>vmu_ssm.vms</code>&hellip;</div>
          </div>
        </section>

        <div class="e2e-flow-sep" aria-hidden="true"><span>&darr; Conditioned 64-byte x enters 3 ALL-INT4 layers with scale-folded L1 Pre-Norm</span></div>

        <!-- Stage 2 -->
        <section class="e2e-stage" id="e2e-stage-2">
          <div class="e2e-stage-head">
            <span class="e2e-step-tag">Stage 2</span>
            <h4>3-Layer ALL-INT4 MinGRU + Dual-Tile SiLU4 FFN</h4>
            <span class="e2e-stage-meta">192 B state &middot; 48 B shared scratch &middot; diag feedback</span>
          </div>
          <div class="e2e-s2-body" id="e2e-s2-body"></div>
        </section>

        <div class="e2e-flow-sep" aria-hidden="true"><span>&darr; Pre-normed x scores 448 tied INT4 rows with per-row scales + 4&times;12 guard</span></div>

        <!-- Stages 3, 4, 5 -->
        <div class="e2e-bottom-grid">
          <section class="e2e-stage" id="e2e-stage-3">
            <div class="e2e-stage-head">
              <span class="e2e-step-tag">Stage 3</span>
              <h4>Per-Row INT4 Head + Guard</h4>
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
            <h3>RAM Usage: Transformer KV Cache vs. MinGRU State</h3>
            <p class="vexp-sub">
              Both bars track the same 3-layer, <code>d=64</code> model generating a headline. A Transformer appends
              <code>384 B</code> to its KV cache on each token; MinGRU overwrites a fixed <code>192 B</code> state.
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
            <span class="vexp-race-name">VSSM v4.0 <small>Fixed state = 3&times;64</small></span>
            <span class="vexp-race-stat" id="vexp-ssm-stat"></span>
          </div>
          <div class="vexp-track">
            <div class="vexp-bar-ssm" style="width:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%">
              <span>192 B</span>
            </div>
            <div class="vexp-bar-sys"
                 style="left:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%;width:${(bytesToTrackPct(MINGRU_STATE_BYTES + MINGRU_OTHER_BYTES) - bytesToTrackPct(MINGRU_STATE_BYTES)).toFixed(2)}%"
                 title="Activations, SiLU4 scratchpad, 4-tok history, SM_LSB0..7, stack, and LCD UI (491 B peak)">
              <span>+299 B app</span>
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
      <!-- Lab 03: Sign-Magnitude INT4 Byte Inspector -->
      <article class="vexp-card" aria-label="Interactive sign-magnitude INT4 byte inspector">
        <div class="vexp-head-compact">
          <div class="vexp-title-row">
            <span class="explainer-num">03</span>
            <div>
              <h3>ALL-INT4 Sign-Mag Packing &amp; Lossless <code>|x|&gt;&gt;1</code></h3>
              <p class="vexp-sub">
                Weight-tying freed 14.3 KB so every layer uses 4-bit sign-magnitude weights (<code>&minus;7..+7</code>,
                2 per byte). Vectors pre-pack into <code>(sign&lt;&lt;7)|(|x|&gt;&gt;1)</code> with LSBs saved in
                8 B <code>SM_LSB0..7</code>, preventing 16-bit overflow. Tap a nibble to edit it.
              </p>
            </div>
          </div>
        </div>

        <div class="vexp-byte-bar">
          <div class="vexp-byte-id">
            <code class="vexp-hex-pill" id="vexp-hex-val">0xD5</code>
            <code class="vexp-bin-val" id="vexp-bin-val">1101 0101</code>
            <span class="vexp-byte-src" id="vexp-byte-src">MinGRU W_z Byte</span>
          </div>
          <button type="button" class="vexp-mini-btn" id="vexp-next-byte">Next ROM Byte &rarr;</button>
        </div>

        <div class="vexp-trit-grid" id="vexp-trit-grid" style="grid-template-columns:repeat(2,minmax(0,1fr))"></div>

        <div class="vexp-sum-box">
          <div class="vexp-sum-head">
            <span>16-bit signed accumulator (max 64&times;7&times;63 = 28,224)</span>
            <span class="vexp-zero-mul">8-bit HW MUL</span>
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
              <h3>MinGRU Gate + Diagonal Feedback</h3>
              <p class="vexp-sub">
                <code>h<sub>t</sub> = (1 &minus; z)&middot;h<sub>t&minus;1</sub> + z&middot;h&#771;</code>.
                Diagonal state feedback (<code>u<sub>z</sub>&odot;h</code>, <code>u<sub>h</sub>&odot;h</code>) and
                scale-folded L1 Pre-Norm keep state norms active (<code>|h| &approx; 29&ndash;34</code>) across all 3 layers.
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
            <h3>448-Token ROM Pruned-BPE Tokenizer</h3>
            <p class="vexp-sub">
              Every token ID lives in a fixed 8-byte Flash slot at <code>off_vocab</code> (3,584 bytes total):
              8 control/subreddit tags, 44 single ASCII fallbacks, and 396 pruned-BPE Viterbi merges (2.21 chars/tok).
            </p>
          </div>
        </div>
      </div>

      <div class="bpe-controls">
        <div class="bpe-input-wrap">
          <label for="bpe-input" class="bpe-sr-only">Phrase to tokenize</label>
          <input type="text" id="bpe-input" class="bpe-input"
                 value="<ASKRED> WHAT IS YOUR FAVORITE SONG OF YOUR LIFE?"
                 placeholder="Type any phrase to tokenize…"
                 autocomplete="off" spellcheck="false" />
          <button type="button" class="vexp-mini-btn bpe-live-btn" id="bpe-load-live">
            Load Live Headline
          </button>
        </div>
        <div class="bpe-presets" role="group" aria-label="Example phrases">
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<ASKRED> WHAT IS YOUR FAVORITE SONG OF YOUR LIFE?">r/ASKRED</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<AITA> AITA FOR BEING UPSET AT MY MOM?">r/AITA</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<ELI5> WHY DOES SLEEP BRAIN WORK?">r/ELI5</button>
          <button type="button" class="bpe-preset-chip" data-bpe-preset="<DADJOK> WHAT DO YOU CALL A TATTOO TO MICROWAVE?">r/DADJOK</button>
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
        <span class="bpe-leg-item"><i class="bpe-dot is-bpe"></i>Pruned-BPE Merge (52–447)</span>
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
    runState = engine.createState();
    historyTokens = [];
    stepNum = 0;
    reachedEnd = false;

    for (let i = 0; i < p.primeTokens.length - 1; i++) {
      const t = p.primeTokens[i];
      engine.forwardTrace(runState, t);
      historyTokens.push(t);
    }
    const activeTok = p.primeTokens[p.primeTokens.length - 1];
    lastTrace = engine.forwardTrace(runState, activeTok);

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
    lastTrace = engine.forwardTrace(runState, nextInTok);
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

    const histChips = historyTokens.slice(-6).map((tid, i) => {
      const isSub = i === 0 && historyTokens.length <= 6 && tid >= 4 && tid <= 7;
      return `<span class="e2e-chip${isSub ? ' is-sub' : ' is-ctx'}">${escHtml(formatTokChip(engine.vocab[tid], tid))}</span>`;
    }).join('');
    const inChip = `<span class="e2e-chip is-input" title="Active input token #${tr.tok}">${escHtml(formatTokChip(tr.tokStr, tr.tok))} <em>#${tr.tok}</em></span>`;
    const outChip = `<span class="e2e-chip is-chosen" title="Chosen next token #${sm.chosenTok}">${escHtml(formatTokChip(sm.chosenStr, sm.chosenTok))} <em>#${sm.chosenTok}</em></span>`;
    ribbonTokensEl.innerHTML = `${histChips}${inChip}<span class="e2e-rib-arr">&rarr;</span>${outChip}<span class="e2e-rib-step">Step ${stepNum + 1}</span>`;

    // ── Stage 1: Tied INT4 Embed + k=3 Conv + 2D Cursor Pos ───────────────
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
    const convDesc = tr.convTapsUsed.length > 0
      ? `k=3 conv taps (${tr.convTapsUsed.map((id) => formatTokChip(engine.vocab[id], id)).join(', ')}) + col ${tr.cursorCol}, row ${tr.cursorRow}`
      : `Tied W_lm nibbles via EMB_LUT[16] + col ${tr.cursorCol}, row ${tr.cursorRow}`;

    s1MetaEl.textContent = `Tied W_lm $${tr.embAddr.toString(16).toUpperCase().padStart(4, '0')} · col ${tr.cursorCol}, row ${tr.cursorRow}`;
    s1BodyEl.innerHTML = `
      <div class="e2e-s1-grid">
        <div class="e2e-s1-left">
          <div class="e2e-tok-hero">
            <span class="e2e-tok-big">${escHtml(formatTokChip(tr.tokStr, tr.tok))}</span>
            <div class="e2e-tok-meta">
              <strong>${inNote}</strong>
              <span>${escHtml(convDesc)}</span>
            </div>
          </div>
          <div class="e2e-flash-strip">
            <span class="e2e-flash-lbl">Tied INT4 bytes</span>
            <code>${previewHex} &hellip;</code>
          </div>
        </div>
        <div class="e2e-s1-right">
          <div class="e2e-vec-head">
            <span>Conditioned vector <code>x</code> (64 signed bytes)</span>
            <span class="e2e-vec-range">
              <i class="e2e-dot-pos"></i>${fmtSigned(xMax)}
              <i class="e2e-dot-neg"></i>${fmtSigned(xMin)}
            </span>
          </div>
          <div class="e2e-vec-frame">${buildVector64Svg(tr.xEmb, 46)}</div>
        </div>
      </div>
    `;

    // ── Stage 2: 3-Layer ALL-INT4 MinGRU + Dual-Tile SiLU4 FFN ────────────
    const layersHtml = tr.layers.map((ly, idx) => {
      const t1 = ly.ffnTiles[0];
      const t2 = ly.ffnTiles[1];
      const arrow = idx > 0 ? '<div class="e2e-layer-arr" aria-hidden="true">&rarr;</div>' : '';
      const normBadge = ly.gMg ? ` · g=${ly.gMg}×` : '';
      return `
        ${arrow}
        <div class="e2e-layer-box">
          <div class="e2e-layer-head">
            <strong>Layer ${idx + 1}</strong>
            <span class="e2e-gate-pill">z=${ly.zMean} (${ly.zPct}%)${normBadge}</span>
          </div>
          <div class="e2e-trit-bar" title="INT4 gate weights: ${ly.weightMix.posPct}% positive (+1..+7), ${ly.weightMix.negPct}% negative (-1..-7), ${ly.weightMix.zeroPct}% zero">
            <span class="e2e-tm-pos" style="width:${ly.weightMix.posPct}%">+</span>
            <span class="e2e-tm-neg" style="width:${ly.weightMix.negPct}%">&minus;</span>
            <span class="e2e-tm-zero" style="width:${ly.weightMix.zeroPct}%">0</span>
          </div>
          <div class="e2e-layer-sub">
            <span>Hidden state <code>h[${idx}]</code> (64 B)</span>
          </div>
          <div class="e2e-mini-vec">${buildVector64Svg(ly.hState, 28)}</div>
          <div class="e2e-ffn-pair">
            <div class="e2e-ffn-tile">
              <div class="e2e-ffn-lbl"><span>SiLU4 Tile 1</span><em>${t1.activeCount}/48</em></div>
              ${buildFfnTileSvg(t1.tmp)}
            </div>
            <div class="e2e-ffn-tile">
              <div class="e2e-ffn-lbl"><span>SiLU4 Tile 2</span><em>${t2.activeCount}/48</em></div>
              ${buildFfnTileSvg(t2.tmp)}
            </div>
          </div>
          <div class="e2e-ffn-reuse">Same 48 B tmp reused across both tiles</div>
        </div>
      `;
    }).join('');

    s2BodyEl.innerHTML = `
      <div class="e2e-layers-row">${layersHtml}</div>
      <div class="e2e-s2-out">
        <div class="e2e-vec-head">
          <span>Output vector <code>x</code> after Layer 3</span>
          <span class="e2e-vec-note">ALL-INT4 + diag feedback + 3&times;64 B state</span>
        </div>
        <div class="e2e-vec-frame">${buildVector64Svg(tr.xFinal, 34)}</div>
      </div>
    `;

    // ── Stage 3: Per-Row INT4 LM Head + 4x12 Guard (448 Tokens) ───────────
    const top1Tok = tr.topTok[0];
    const top1Val = tr.topVal[0];
    let validTopK = 0;
    let cutVal = top1Val;
    for (let i = 0; i < tr.topVal.length; i++) {
      if (tr.topVal[i] > -128) {
        validTopK++;
        cutVal = tr.topVal[i];
      }
    }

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
          <span><i class="e2e-sleg-top"></i>Top-${validTopK} kept</span>
          <span><i class="e2e-sleg-rest"></i>${tr.guardedCount} wrapped out</span>
        </div>
      </div>
      <div class="e2e-s3-stats">
        <div class="e2e-stat-pill"><span>Scored</span><strong>${engine.V} rows</strong></div>
        <div class="e2e-stat-pill"><span>Top-12 cut</span><strong>&ge; ${fmtSigned(cutVal)}</strong></div>
        <div class="e2e-stat-pill" title="${tr.guardedCount} wrapped out, ${tr.penalizedCount} repeat-penalized"><span>Guard</span><strong>${tr.guardedCount}m &middot; ${tr.penalizedCount}r</strong></div>
      </div>
      <p class="e2e-stage-cap">
        Tied INT4 <code>W_lm</code> uses a per-row <code>scale_u8</code>. <code>decode_cfg=0x03</code> masks tokens that would overflow 4&times;12 and penalizes 4-token repeats.
      </p>
    `;

    // ── Stage 4: Temperature + RNG Dart ───────────────────────────────────
    s4MetaEl.textContent = `${tObj.label} · LFSR ${fmtHex4(sm.rngVal)}`;

    let segsHtml = '';
    for (let k = 0; k < tr.topTok.length; k++) {
      const pct = (sm.weights[k] / sm.total) * 100;
      if (pct < 0.4) continue;
      const isWin = k === sm.chosenIdx;
      const col = isWin ? '#E85D22' : DART_SEG_COLORS[Math.min(k, DART_SEG_COLORS.length - 1)];
      segsHtml += `<span class="e2e-dart-seg${isWin ? ' is-win' : ''}" style="width:${pct.toFixed(2)}%;background:${col}" title="${escHtml(formatTokChip(engine.vocab[tr.topTok[k]], tr.topTok[k]))}: ${Math.round(pct)}%"></span>`;
    }

    const VISIBLE_N = Math.min(7, validTopK);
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
    if (validTopK > VISIBLE_N) {
      let otherW = 0;
      let winInOther = false;
      for (let k = VISIBLE_N; k < validTopK; k++) {
        otherW += sm.weights[k];
        if (k === sm.chosenIdx) winInOther = true;
      }
      const otherPct = Math.round((otherW / sm.total) * 100);
      const otherTokLabel = winInOther
        ? `${formatTokChip(sm.chosenStr, sm.chosenTok)} (#${sm.chosenIdx + 1})`
        : `${validTopK - VISIBLE_N} others`;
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
    }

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
      `<strong>${MINGRU_STATE_BYTES} B state</strong> <span class="vexp-pill is-ok">${MINGRU_STATE_BYTES + MINGRU_OTHER_BYTES} / 512 B peak</span>`;

    if (tokenCount === 1) {
      raceVerdictEl.innerHTML =
        `<strong>Token 1:</strong> Transformer KV cache already takes <code>384 B</code> (75% of RAM). Slide to token 2 to watch it crash.`;
    } else if (tokenCount === 2) {
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token 2: OOM.</strong> Transformer KV cache reaches <code>768 B</code>, exceeding the 512 B RAM limit. VSSM v4.0 stays at <code>192 B</code> state (<code>491 B</code> peak WRAM, <code>0 B</code> VTRBF).`;
    } else {
      const mult = (kvBytes / VMU_RAM_BYTES).toFixed(1).replace(/\.0$/, '');
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token ${tokenCount}:</strong> Transformer needs <code>${kvBytes.toLocaleString()} B</code> (${mult}&times; the entire VMU). VSSM v4.0 still uses <code>192 B</code> state + <code>299 B</code> runtime = <code>491 / 512 B</code>.`;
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

  // ── Lab 03 Renderer: Sign-Magnitude INT4 Byte Inspector ─────────────────
  const NIB_CYCLE = [-7, -5, -3, -1, 0, 1, 3, 5, 7];

  function renderInt4Byte() {
    const hiNib = encodeSignMagNibble(curWeights[0]);
    const loNib = encodeSignMagNibble(curWeights[1]);
    const byteVal = ((hiNib & 0x0F) << 4) | (loNib & 0x0F);

    hexValEl.textContent = fmtHex2(byteVal);
    binValEl.textContent = fmtBinaryNibs(byteVal);
    byteSrcEl.textContent = curByteLabel;

    // Order left-to-right: High nibble (b7:4 -> k+1) then Low nibble (b3:0 -> k+0) matching binary readout
    const slots = [
      { idx: 0, pos: 'hi nib · b7:4 (k+1)', nib: hiNib, w: curWeights[0], x: curActs[1] },
      { idx: 1, pos: 'lo nib · b3:0 (k+0)', nib: loNib, w: curWeights[1], x: curActs[0] },
    ];

    let acc = 0;
    let mulCnt = 0;
    let skipCnt = 0;
    const steps = [{ label: 'Start', val: 0, kind: 'start' }];

    tritGridEl.innerHTML = slots.map((s) => {
      const bits = s.nib.toString(2).padStart(4, '0');
      const xHalf = symRshift1(s.x);
      const xLsb = Math.abs(s.x) & 1;
      const prod = s.w * xHalf;
      const kind = s.w === 0 ? 'skip' : (prod >= 0 ? 'add' : 'sub');
      const op = s.w === 0 ? 'SKIP (0 MUL)' : `${fmtSigned(s.w)} × ${fmtSigned(xHalf)}`;

      if (s.w === 0) {
        skipCnt++;
        steps.push({ label: 'SKIP', val: acc, kind: 'skip' });
      } else {
        mulCnt++;
        acc += prod;
        steps.push({
          label: `${prod >= 0 ? 'ADD' : 'SUB'} ${Math.abs(prod)}`,
          val: acc,
          kind: prod >= 0 ? 'add' : 'sub',
        });
      }

      return `
        <button type="button" class="vexp-trit-card is-${kind}" data-nib-idx="${s.idx}"
                aria-label="${s.pos}, weight ${fmtSigned(s.w)}, activation ${fmtSigned(s.x)}. Click to cycle weight.">
          <span class="vexp-trit-pos">${s.pos}</span>
          <strong class="vexp-trit-bits">${bits}</strong>
          <span class="vexp-trit-op">w = ${fmtSigned(s.w)} &middot; ${s.w === 0 ? 'SKIP' : 'MUL'}</span>
          <span class="vexp-trit-act">x=${fmtSigned(s.x)} &rarr; |x|&gt;&gt;1=${Math.abs(xHalf)} (lsb=${xLsb})</span>
          <span class="vexp-trit-delta">${s.w === 0 ? 'skip' : `${op} = ${fmtSigned(prod)}`}</span>
        </button>
      `;
    }).join('');

    tritGridEl.querySelectorAll('[data-nib-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.getAttribute('data-nib-idx'));
        const cur = curWeights[i];
        const pos = NIB_CYCLE.findIndex((v) => v > cur);
        curWeights[i] = pos >= 0 ? NIB_CYCLE[pos] : NIB_CYCLE[0];
        curByteLabel = 'Edited INT4 Byte';
        renderInt4Byte();
      });
    });

    if (byteVal === 0x00) {
      sumTapeEl.innerHTML = `
        <div class="vexp-fast-skip">
          <strong>0x00 Zero-Weight Skip:</strong> Both nibbles have <code>wmag == 0</code>, skipping hardware <code>MUL</code> via <code>bz</code>.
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
      <span>${mulCnt} HW MUL &middot; ${skipCnt} SKIP &middot; LSBs saved in SM_LSB0..7</span>
      <strong>Acc += ${fmtSigned(acc)}</strong>
    `;
  }

  nextByteBtn.addEventListener('click', () => {
    sampleIdx = (sampleIdx + 1) % int4Samples.length;
    const s = int4Samples[sampleIdx];
    curWeights = [
      decodeSignMagNibble((s.byte >> 4) & 0x0F),
      decodeSignMagNibble(s.byte & 0x0F),
    ];
    curActs = [...s.act];
    curByteLabel = s.label;
    renderInt4Byte();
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
      stateTag = 'Overwriting with "MOM?"';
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
        tag: '"MOM?"',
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
      <code>(((255&minus;${z})&middot;(${fmtSigned(hOld)}^$80) + ${z}&middot;(${fmtSigned(hNew)}^$80) + 128) &gt;&gt; 8) ^ $80 = <strong>${fmtSigned(hOut)}</strong></code>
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
  renderInt4Byte();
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

  let bpeVocab = [];
  let bpeMergeSorted = [];
  let bpeCharMap = new Map();
  let bpePieceToId = new Map();
  let bpeViterbiScores = null;
  let bpeTokBytes = 8;
  let bpeFilter = 'all';
  let bpeSearch = '';
  let bpeSelectedId = -1;

  function formatTokDisplay(raw, id) {
    if (id <= 7) return BPE_SPECIALS[id].label;
    return raw.replace(/ /g, '␣').replace(/\n/g, '\\n');
  }

  async function loadViterbiScores() {
    try {
      const res = await fetch('./ml/out/tokenizer.json');
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.mode === 'unigram' && Array.isArray(data.scores) && data.scores.length === bpeVocab.length) {
        bpeViterbiScores = data.scores;
        renderBpePlayground();
      }
    } catch (_) {
      // Greedy longest-match fallback remains active when tokenizer.json is unavailable
    }
  }

  function loadBpeVocabFromRom(romBytes, weightsMeta) {
    const base = weightsMeta.base || 0x1800;
    const u16 = (off) => romBytes[base + off] | (romBytes[base + off + 1] << 8);
    const V = weightsMeta.V || u16(8);
    const offVocab = weightsMeta.offVocab || u16(10);
    const tokBytes = weightsMeta.tokBytes || romBytes[base + 0x19] || 8;
    bpeTokBytes = tokBytes;

    bpeVocab = [];
    bpeCharMap = new Map([[' ', 3], ['\n', 2]]);
    bpePieceToId = new Map([[' ', 3], ['\n', 2]]);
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
          bpePieceToId.set(raw, v);
        } else if (v >= 52 && raw.length > 0) {
          merges.push({ id: v, raw });
          bpePieceToId.set(raw, v);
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
    loadViterbiScores();
  }

  function tokenizeChunkViterbi(chunk) {
    const n = chunk.length;
    if (!n) return [];
    const dp = new Array(n + 1).fill(-1e18);
    const bp = new Array(n + 1).fill(0);
    const bi = new Array(n + 1).fill(-1);
    dp[0] = 0;
    for (let i = 0; i < n; i++) {
      const baseSc = dp[i];
      if (baseSc <= -1e17) continue;
      let matchedAny = false;
      const lim = Math.min(n, i + bpeTokBytes);
      for (let j = i + 1; j <= lim; j++) {
        const sub = chunk.slice(i, j);
        const tid = bpePieceToId.get(sub);
        if (tid !== undefined) {
          const sc = bpeViterbiScores[tid];
          if (sc > -1e8 && baseSc + sc > dp[j]) {
            dp[j] = baseSc + sc;
            bp[j] = i;
            bi[j] = tid;
            matchedAny = true;
          }
        }
      }
      if (!matchedAny && baseSc - 1e6 > dp[i + 1]) {
        dp[i + 1] = baseSc - 1e6;
        bp[i + 1] = i;
        bi[i + 1] = -1;
      }
    }
    const out = [];
    let cur = n;
    while (cur > 0) {
      const prev = bp[cur];
      const tid = bi[cur];
      const raw = chunk.slice(prev, cur);
      if (tid >= 0) {
        const kind = tid <= 7 ? 'ctrl' : (tid <= 51 ? 'char' : 'bpe');
        out.push({ id: tid, display: formatTokDisplay(raw, tid), raw, kind });
      } else {
        out.push({ id: -1, display: raw, raw, kind: 'oov' });
      }
      cur = prev;
    }
    out.reverse();
    return out;
  }

  function tokenizeBpe(inputText) {
    if (!bpeVocab.length) return [];
    const upper = (inputText || '').toUpperCase();
    const out = [];
    let i = 0;
    let bufStart = 0;

    const flushBuf = (endIdx) => {
      if (endIdx <= bufStart) return;
      const chunk = upper.slice(bufStart, endIdx);
      if (bpeViterbiScores) {
        out.push(...tokenizeChunkViterbi(chunk));
        return;
      }
      let p = 0;
      while (p < chunk.length) {
        let matchedMerge = null;
        for (let m = 0; m < bpeMergeSorted.length; m++) {
          const entry = bpeMergeSorted[m];
          if (chunk.startsWith(entry.raw, p)) {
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
          p += matchedMerge.raw.length;
          continue;
        }
        const ch = chunk[p];
        if (bpeCharMap.has(ch)) {
          const cid = bpeCharMap.get(ch);
          out.push({
            id: cid,
            display: formatTokDisplay(ch, cid),
            raw: ch,
            kind: cid <= 7 ? 'ctrl' : 'char',
          });
        } else {
          out.push({ id: -1, display: ch, raw: ch, kind: 'oov' });
        }
        p += 1;
      }
    };

    while (i < upper.length) {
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
        flushBuf(i);
        out.push({ id: matchedCtrl.id, display: matchedCtrl.label, raw: matchedCtrl.raw, kind: 'ctrl' });
        i += matchedCtrl.raw.length;
        if (upper[i] === ' ') i += 1;
        bufStart = i;
        continue;
      }
      i += 1;
    }
    flushBuf(upper.length);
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
     * engine directly from Flash ROM bytes and enrich the INT4 Byte Inspector deck.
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

      // 2. Enrich INT4 Byte Inspector with genuine Flash ROM bytes from Layer 0..2
      const start = 0x1800 + (weightsMeta.offLayers || 0);
      const end = Math.min(romBytes.length, 0x1800 + (weightsMeta.offLmHead || 0));
      if (end <= start + 64) return;

      const actsBank = [
        [46, -34],
        [-52, 28],
        [38, -44],
        [62, 50],
        [-26, -58],
        [40, 32],
      ];

      let addr00 = -1;
      const picked = [];
      const seenBytes = new Set([0x00]);

      const stride = Math.max(41, Math.floor((end - start) / 30));
      for (let a = start + 16; a < end && picked.length < 5; a += stride) {
        const b = romBytes[a];
        const w0 = decodeSignMagNibble(b & 0x0F);
        const w1 = decodeSignMagNibble((b >> 4) & 0x0F);
        if ((w0 !== 0 || w1 !== 0) && !seenBytes.has(b)) {
          seenBytes.add(b);
          picked.push({
            byte: b,
            label: `ROM $${a.toString(16).toUpperCase().padStart(4, '0')}`,
            act: actsBank[picked.length % actsBank.length],
          });
        }
      }
      for (let a = start; a < end; a++) {
        if (romBytes[a] === 0x00) { addr00 = a; break; }
      }

      const nextDeck = [
        ...picked.slice(0, 3),
        {
          byte: 0x00,
          label: addr00 >= 0 ? `ROM $${addr00.toString(16).toUpperCase().padStart(4, '0')} · Zero-Skip` : 'Zero-Skip Byte',
          act: actsBank[0],
        },
        ...picked.slice(3),
      ];

      if (nextDeck.length >= 3) {
        int4Samples = nextDeck;
        sampleIdx = 0;
        const first = int4Samples[0];
        curWeights = [
          decodeSignMagNibble((first.byte >> 4) & 0x0F),
          decodeSignMagNibble(first.byte & 0x0F),
        ];
        curActs = [...first.act];
        curByteLabel = first.label;
        renderInt4Byte();
      }
    },
  };
}
