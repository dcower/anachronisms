/**
 * Pure-integer SNES SuperFX (GSU-2) Rectified Flow Pixel Diffusion engine.
 * Ports `snes-persian-diffusion/ml/ref_diff.py` and the 1993 Mode 3 + WRAM HDMA HUD
 * from `snes-persian-diffusion/rom/src/main.asm` to browser JavaScript.
 */

export const COAT_NAMES = [
  "Any",
  "White",
  "Ginger",
  "Silver",
  "Black",
  "Calico",
];

export const COAT_HUD_STRINGS = [
  "ANY PERSIAN ",
  "WHITE/CREAM ",
  "GINGER/GOLD ",
  "SILVER/GRAY ",
  "BLACK/SMOKE ",
  "CALICO/TABBY",
];

export const SCHEDULE_6_SLOTS = [0, 1, 3, 4, 5, 7];
export const SCHEDULE_6_ALPHAS = [5461, 6554, 8192, 10923, 16384, 0];
export const SCHEDULE_6_TIMES = [0, 1 / 6, 2 / 6, 3 / 6, 4 / 6, 5 / 6, 1.0];

export const SCHEDULE_4_SLOTS = [0, 2, 4, 6];
export const SCHEDULE_4_ALPHAS = [8192, 10923, 16384, 0];
export const SCHEDULE_4_TIMES = [0, 0.25, 0.5, 0.75, 1.0];

export const BLOCK_CHANNELS = [16, 32, 48, 48, 96, 96, 48, 48, 32, 16];
export const STYLE_BYTES = 1920; // sum(BLOCK_CHANNELS) * 4

const RECORD_IS_DW = new Set([1, 4, 7, 9, 12, 14, 17, 19, 22, 25]);

// Exact 12-color HDMA HUD palette for CGRAM 4..15 on Header & Footer panels (main.asm L1211)
export const HUD_HDMA_PAL = new Uint16Array([
  0x1c83, //  4: Dark Slate Panel Surface
  0x0c21, //  5: Deep Shadow / Recessed Well
  0x2ce6, //  6: Brushed Gunmetal Mid-Dark
  0x6ab2, //  7: Silver-Blue Bevel Highlight
  0x4365, //  8: Emerald Green (A button, READY LED/bar, AUTO)
  0x25c2, //  9: Deep Emerald Shadow
  0x7ee7, // 10: Sky-Blue Cyan (X button, active pulse, 4STP)
  0x5563, // 11: Deep Cobalt Shadow
  0x2d5e, // 12: Coral-Red (cat nose)
  0x75d2, // 13: SNES Lavender-Purple (L/R, ST pill)
  0x0df6, // 14: Warm Copper / Gold Shadow
  0x7337, // 15: Ice-Silver Secondary Text
]);

// ---- Color Utilities ----

export function bgr555ToRgb(bgr) {
  const r5 = bgr & 31;
  const g5 = (bgr >> 5) & 31;
  const b5 = (bgr >> 10) & 31;
  return [
    (r5 << 3) | (r5 >> 2),
    (g5 << 3) | (g5 >> 2),
    (b5 << 3) | (b5 >> 2),
  ];
}

export function bgr555ToHex(bgr) {
  const [r, g, b] = bgr555ToRgb(bgr);
  return (
    "#" +
    r.toString(16).padStart(2, "0") +
    g.toString(16).padStart(2, "0") +
    b.toString(16).padStart(2, "0")
  );
}

function bgr555ToRgba32(bgr) {
  const [r, g, b] = bgr555ToRgb(bgr);
  return (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
}

function buildPaletteRgba32(cgramPal) {
  const out = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    out[i] = bgr555ToRgba32(cgramPal[i]);
  }
  return out;
}

function buildHudPaletteRgba32(cgramPal) {
  const out = new Uint32Array(16);
  for (let i = 0; i < 4; i++) {
    out[i] = bgr555ToRgba32(cgramPal[i]);
  }
  for (let i = 0; i < 12; i++) {
    out[4 + i] = bgr555ToRgba32(HUD_HDMA_PAL[i]);
  }
  return out;
}

// ---- Binary Model Parser ----

function readPWRecord(view, bytes, off) {
  const cIn = view.getUint16(off, true);
  const cOut = view.getUint16(off + 2, true);
  const preShift = view.getInt8(off + 4);
  const outMode = view.getUint8(off + 5);
  const res = view.getUint16(off + 6, true);
  if (res !== 0 || (cOut & 3) !== 0) {
    throw new Error(`Invalid PW record header at offset ${off}`);
  }
  off += 8;

  const biasFolded = new Int32Array(cOut);
  for (let i = 0; i < cOut; i++) {
    biasFolded[i] = view.getInt32(off + i * 4, true);
  }
  off += cOut * 4;

  const multQ15 = new Int16Array(cOut);
  for (let i = 0; i < cOut; i++) {
    multQ15[i] = view.getInt16(off + i * 2, true);
  }
  off += cOut * 2;

  // Uninterleave [cOut/4, cIn, 4] -> [cOut, cIn] for tight inner loops
  const wU8 = new Uint8Array(cOut * cIn);
  const groups = cOut >> 2;
  let src = off;
  for (let g = 0; g < groups; g++) {
    const baseCo = g << 2;
    const r0 = baseCo * cIn;
    const r1 = (baseCo + 1) * cIn;
    const r2 = (baseCo + 2) * cIn;
    const r3 = (baseCo + 3) * cIn;
    for (let ci = 0; ci < cIn; ci++) {
      wU8[r0 + ci] = bytes[src];
      wU8[r1 + ci] = bytes[src + 1];
      wU8[r2 + ci] = bytes[src + 2];
      wU8[r3 + ci] = bytes[src + 3];
      src += 4;
    }
  }
  off += cOut * cIn;

  return {
    record: { type: "pw", cIn, cOut, preShift, outMode, biasFolded, multQ15, wU8 },
    off,
  };
}

function readDWRecord(view, bytes, off) {
  const c = view.getUint16(off, true);
  const k = view.getUint16(off + 2, true);
  const preShift = view.getInt8(off + 4);
  const outMode = view.getUint8(off + 5);
  const res = view.getUint16(off + 6, true);
  if (k !== 9 || res !== 0) {
    throw new Error(`Invalid DW record header at offset ${off}`);
  }
  off += 8;

  const biasFolded = new Int32Array(c);
  for (let i = 0; i < c; i++) {
    biasFolded[i] = view.getInt32(off + i * 4, true);
  }
  off += c * 4;

  const multQ15 = new Int16Array(c);
  for (let i = 0; i < c; i++) {
    multQ15[i] = view.getInt16(off + i * 2, true);
  }
  off += c * 2;

  const wU8 = bytes.slice(off, off + c * 9);
  off += c * 9;

  return {
    record: { type: "dw", c, k, preShift, outMode, biasFolded, multQ15, wU8 },
    off,
  };
}

export function parseDiffModel(input) {
  const bytes =
    input instanceof Uint8Array
      ? input
      : new Uint8Array(input instanceof ArrayBuffer ? input : input.buffer);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);

  if (
    bytes.byteLength < 64 ||
    bytes[0] !== 0x50 ||
    bytes[1] !== 0x46 ||
    bytes[2] !== 0x44 ||
    bytes[3] !== 0x46
  ) {
    throw new Error("Invalid diffusion weights header");
  }

  const version = view.getUint16(4, true);
  const flags = view.getUint16(6, true);
  if (version !== 1) {
    throw new Error(`Unsupported weights version: ${version}`);
  }

  const numCoats = bytes[8];
  const numTSlots = bytes[9];
  const numBlocks = bytes[10];
  const numRecords = bytes[11];
  const ch = [bytes[12], bytes[13], bytes[14], bytes[15]];
  const blkEnc = [bytes[16], bytes[17], bytes[18], bytes[19]];
  const blkDec = [bytes[20], bytes[21], bytes[22], bytes[23]];
  const styleBytes = view.getUint16(24, true);
  const lutOffset = view.getUint32(28, true);
  const weightsOffset = view.getUint32(32, true);
  const adaOffset = view.getUint32(36, true);
  const totalBytes = view.getUint32(40, true);

  if (totalBytes !== bytes.byteLength) {
    throw new Error(`Weights length mismatch: header ${totalBytes} != ${bytes.byteLength}`);
  }
  if (numCoats !== 6 || numTSlots !== 8 || numBlocks !== 10 || numRecords !== 28) {
    throw new Error("Unexpected U-Net topology counts in weights header");
  }
  if (styleBytes !== STYLE_BYTES) {
    throw new Error(`Unexpected Ada table size: ${styleBytes}`);
  }

  // LUT section (34,848 B)
  let o = lutOffset;
  const rgb555Lut = bytes.slice(o, o + 32768);
  o += 32768;

  const cgramPal = new Uint16Array(256);
  for (let i = 0; i < 256; i++) {
    cgramPal[i] = view.getUint16(o + i * 2, true);
  }
  o += 512;

  const siluLut = bytes.slice(o, o + 256);
  o += 256;

  const gaussLut = bytes.slice(o, o + 256);
  o += 256;

  const invsqrtLo = new Int16Array(256);
  for (let i = 0; i < 256; i++) {
    invsqrtLo[i] = view.getInt16(o + i * 2, true);
  }
  o += 512;

  const invsqrtHi = new Int16Array(256);
  for (let i = 0; i < 256; i++) {
    invsqrtHi[i] = view.getInt16(o + i * 2, true);
  }
  o += 512;

  const bayer4 = bytes.slice(o, o + 16);
  o += 32;

  if (o !== weightsOffset) {
    throw new Error(`LUT end ${o} != weightsOffset ${weightsOffset}`);
  }

  // Weights section
  const pos8x8 = bytes.slice(o, o + 8 * 8 * 48);
  o += 8 * 8 * 48;

  const pos4x4 = bytes.slice(o, o + 4 * 4 * 96);
  o += 4 * 4 * 96;

  const outNormGammaQ12 = new Int16Array(16);
  for (let i = 0; i < 16; i++) {
    outNormGammaQ12[i] = view.getInt16(o + i * 2, true);
  }
  o += 32;

  const records = new Array(numRecords);
  for (let recId = 0; recId < numRecords; recId++) {
    if (RECORD_IS_DW.has(recId)) {
      const r = readDWRecord(view, bytes, o);
      records[recId] = r.record;
      o = r.off;
    } else {
      const r = readPWRecord(view, bytes, o);
      records[recId] = r.record;
      o = r.off;
    }
  }

  if (o !== adaOffset) {
    throw new Error(`Weights end ${o} != adaOffset ${adaOffset}`);
  }

  // 48 pre-baked Ada tables (8 t_slots x 6 coats), each split across 10 blocks
  const nAda = numTSlots * numCoats;
  const adaTables = new Array(nAda);
  for (let idx = 0; idx < nAda; idx++) {
    const blocks = new Array(numBlocks);
    for (let b = 0; b < numBlocks; b++) {
      const c = BLOCK_CHANNELS[b];
      const gainQ12 = new Int16Array(c);
      const shiftQ5 = new Int16Array(c);
      for (let ci = 0; ci < c; ci++) {
        gainQ12[ci] = view.getInt16(o, true);
        shiftQ5[ci] = view.getInt16(o + 2, true);
        o += 4;
      }
      blocks[b] = { gainQ12, shiftQ5 };
    }
    adaTables[idx] = blocks;
  }

  if (o !== totalBytes) {
    throw new Error(`Ada section end ${o} != EOF ${totalBytes}`);
  }

  return {
    version,
    flags,
    numCoats,
    numTSlots,
    numBlocks,
    numRecords,
    ch,
    blkEnc,
    blkDec,
    styleBytes,
    rgb555Lut,
    cgramPal,
    paletteRgba: buildPaletteRgba32(cgramPal),
    hudPaletteRgba: buildHudPaletteRgba32(cgramPal),
    siluLut,
    gaussLut,
    invsqrtLo,
    invsqrtHi,
    bayer4,
    pos8x8,
    pos4x4,
    outNormGammaQ12,
    records,
    adaTables,
    byteLength: bytes.byteLength,
  };
}

// ---- Exact Pure-Integer Primitives (matching SPEC.md §2 & ref_diff.py) ----

function clampI8(v) {
  return v < -128 ? -128 : v > 127 ? 127 : v;
}

function clampU8(v) {
  return v < 0 ? 0 : v > 255 ? 255 : v;
}

function clampI16(v) {
  return v < -32768 ? -32768 : v > 32767 ? 32767 : v;
}

function requantScalar(acc, preShift, mult, outMode) {
  const shifted = preShift >= 0 ? Math.floor(acc / (1 << preShift)) : acc * (1 << -preShift);
  const v16 = shifted < -32768 ? -32768 : shifted > 32767 ? 32767 : shifted;
  const y = (v16 * mult + 32768) >> 16;
  if (outMode === 0) {
    return (y < -128 ? -128 : y > 127 ? 127 : y) + 128;
  }
  return y < 0 ? 0 : y > 255 ? 255 : y;
}

export function initNoiseXState(seedU16, gaussLut) {
  let state = ((seedU16 & 0xffff) ^ 0xace1) & 0xffff;
  const out = new Uint8Array(32 * 32 * 12);
  for (let i = 0; i < 12288; i++) {
    state = (state * 25173 + 13849) & 0xffff;
    out[i] = gaussLut[state >> 8];
  }
  return out;
}

export function unpatchifyHwc(pHwc, h32) {
  // (h32, 32, 12) -> (2*h32, 64, 3) from [TL_RGB, TR_RGB, BL_RGB, BR_RGB]
  const out = new Uint8Array(h32 * 2 * 64 * 3);
  for (let py = 0; py < h32; py++) {
    const srcRow = py * 32 * 12;
    const dstRowTop = py * 2 * 64 * 3;
    const dstRowBot = (py * 2 + 1) * 64 * 3;
    for (let px = 0; px < 32; px++) {
      const s = srcRow + px * 12;
      const dTop = dstRowTop + px * 6;
      const dBot = dstRowBot + px * 6;
      // TL
      out[dTop] = pHwc[s];
      out[dTop + 1] = pHwc[s + 1];
      out[dTop + 2] = pHwc[s + 2];
      // TR
      out[dTop + 3] = pHwc[s + 3];
      out[dTop + 4] = pHwc[s + 4];
      out[dTop + 5] = pHwc[s + 5];
      // BL
      out[dBot] = pHwc[s + 6];
      out[dBot + 1] = pHwc[s + 7];
      out[dBot + 2] = pHwc[s + 8];
      // BR
      out[dBot + 3] = pHwc[s + 9];
      out[dBot + 4] = pHwc[s + 10];
      out[dBot + 5] = pHwc[s + 11];
    }
  }
  return out;
}

export function xStateToRgb64Step0(xState) {
  const rgbPatch = new Uint8Array(12288);
  for (let i = 0; i < 12288; i++) {
    const v = ((xState[i] - 128) << 2) + 128;
    rgbPatch[i] = v < 0 ? 0 : v > 255 ? 255 : v;
  }
  return unpatchifyHwc(rgbPatch, 32);
}

export function rgbToMode3(rawRgb, h, w, y64Lo, model) {
  const idxOut = new Uint8Array(h * w);
  const { bayer4, rgb555Lut } = model;
  for (let oy = 0; oy < h; oy++) {
    const bRow = ((y64Lo + oy) & 3) << 2;
    const dstRow = oy * w;
    const srcRow = oy * w * 3;
    for (let x = 0; x < w; x++) {
      const d = bayer4[bRow + (x & 3)];
      const p = srcRow + x * 3;
      const r5 = Math.min(31, (rawRgb[p] + d) >> 3);
      const g5 = Math.min(31, (rawRgb[p + 1] + d) >> 3);
      const b5 = Math.min(31, (rawRgb[p + 2] + d) >> 3);
      idxOut[dstRow + x] = rgb555Lut[(b5 << 10) | (g5 << 5) | r5];
    }
  }
  return idxOut;
}

function runPW(xU8, nPixels, rec) {
  const { cIn, cOut, preShift, outMode, biasFolded, multQ15, wU8 } = rec;
  const out = new Uint8Array(nPixels * cOut);
  const shiftDiv = preShift >= 0 ? 1 << preShift : 0;
  const shiftMul = preShift < 0 ? 1 << -preShift : 0;

  for (let p = 0; p < nPixels; p++) {
    const xBase = p * cIn;
    const oBase = p * cOut;

    let sumA = 0;
    for (let ci = 0; ci < cIn; ci++) {
      sumA += xU8[xBase + ci];
    }
    const subA = sumA << 7;

    for (let co = 0; co < cOut; co++) {
      const wBase = co * cIn;
      let sumAW = 0;
      for (let ci = 0; ci < cIn; ci++) {
        sumAW += xU8[xBase + ci] * wU8[wBase + ci];
      }
      const acc = sumAW - subA + biasFolded[co];
      const shifted = preShift >= 0 ? Math.floor(acc / shiftDiv) : acc * shiftMul;
      const v16 = shifted < -32768 ? -32768 : shifted > 32767 ? 32767 : shifted;
      const y = (v16 * multQ15[co] + 32768) >> 16;
      if (outMode === 0) {
        out[oBase + co] = (y < -128 ? -128 : y > 127 ? 127 : y) + 128;
      } else {
        out[oBase + co] = y < 0 ? 0 : y > 255 ? 255 : y;
      }
    }
  }
  return out;
}

function runDW3x3(xU8, wFull, hFull, rec, yInLo, yOutLo, yOutHi) {
  const { c, preShift, outMode, biasFolded, multQ15, wU8 } = rec;
  const hOut = yOutHi - yOutLo + 1;
  const out = new Uint8Array(hOut * wFull * c);
  const rowStride = wFull * c;

  for (let oy = 0; oy < hOut; oy++) {
    const gyCenter = yOutLo + oy;
    const oRow = oy * rowStride;
    for (let ox = 0; ox < wFull; ox++) {
      const oPix = oRow + ox * c;
      for (let ch = 0; ch < c; ch++) {
        const wBase = ch * 9;
        let sumAW = 0;
        let sumA = 0;
        for (let dy = -1; dy <= 1; dy++) {
          const gy = gyCenter + dy;
          const kRow = (dy + 1) * 3;
          if (gy < 0 || gy >= hFull) {
            sumA += 384;
            sumAW += 128 * (wU8[wBase + kRow] + wU8[wBase + kRow + 1] + wU8[wBase + kRow + 2]);
          } else {
            const iRow = (gy - yInLo) * rowStride;
            const vL = ox > 0 ? xU8[iRow + (ox - 1) * c + ch] : 128;
            const vC = xU8[iRow + ox * c + ch];
            const vR = ox + 1 < wFull ? xU8[iRow + (ox + 1) * c + ch] : 128;
            sumA += vL + vC + vR;
            sumAW +=
              vL * wU8[wBase + kRow] +
              vC * wU8[wBase + kRow + 1] +
              vR * wU8[wBase + kRow + 2];
          }
        }
        const acc = sumAW - (sumA << 7) + biasFolded[ch];
        out[oPix + ch] = requantScalar(acc, preShift, multQ15[ch], outMode);
      }
    }
  }
  return out;
}

function runRmsNormAda(hU8, nPixels, c, gainQ12, shiftQ5, invsqrtLo, invsqrtHi) {
  const out = new Uint8Array(nPixels * c);
  for (let p = 0; p < nPixels; p++) {
    const base = p * c;
    let sumSq = 0;
    for (let ch = 0; ch < c; ch++) {
      const v = hU8[base + ch] - 128;
      sumSq += v * v;
    }

    let meanSq;
    if (c === 16) {
      meanSq = sumSq >> 4;
    } else if (c === 32) {
      meanSq = sumSq >> 5;
    } else if (c === 48) {
      meanSq = ((sumSq >> 5) * 21845) >> 15;
    } else if (c === 96) {
      meanSq = ((sumSq >> 6) * 21845) >> 15;
    } else {
      throw new Error(`Unsupported RMSNorm channels: ${c}`);
    }

    let invRms;
    if (meanSq < 256) {
      invRms = invsqrtLo[meanSq < 0 ? 0 : meanSq];
    } else {
      const hi = meanSq >> 6;
      invRms = invsqrtHi[hi > 255 ? 255 : hi];
    }

    for (let ch = 0; ch < c; ch++) {
      const hI8 = hU8[base + ch] - 128;
      const hNormQ8 = ((hI8 << 8) * invRms) >> 16;
      const y = ((hNormQ8 * gainQ12[ch]) >> 15) + shiftQ5[ch];
      out[base + ch] = clampI8(y) + 128;
    }
  }
  return out;
}

function applySiluInPlace(buf, siluLut) {
  for (let i = 0; i < buf.length; i++) {
    buf[i] = siluLut[buf[i]];
  }
  return buf;
}

function runResAdd(aU8, bU8) {
  const out = new Uint8Array(aU8.length);
  for (let i = 0; i < aU8.length; i++) {
    const s = aU8[i] - 128 + (bU8[i] - 128);
    out[i] = clampI8(s) + 128;
  }
  return out;
}

function runAvgPool2x2(xU8, h, w, c) {
  const oh = h >> 1;
  const ow = w >> 1;
  const out = new Uint8Array(oh * ow * c);
  const srcStride = w * c;
  for (let oy = 0; oy < oh; oy++) {
    const r0 = (oy << 1) * srcStride;
    const r1 = ((oy << 1) + 1) * srcStride;
    const dRow = oy * ow * c;
    for (let ox = 0; ox < ow; ox++) {
      const p00 = r0 + (ox << 1) * c;
      const p01 = p00 + c;
      const p10 = r1 + (ox << 1) * c;
      const p11 = p10 + c;
      const dst = dRow + ox * c;
      for (let ch = 0; ch < c; ch++) {
        out[dst + ch] = (xU8[p00 + ch] + xU8[p01 + ch] + xU8[p10 + ch] + xU8[p11 + ch] + 2) >> 2;
      }
    }
  }
  return out;
}

function runBilinear2x(srcU8, hSrc, wSrc, c, yOutLo, yOutHi) {
  const wDst = wSrc << 1;
  const hDst = yOutHi - yOutLo + 1;
  const out = new Uint8Array(hDst * wDst * c);
  const srcStride = wSrc * c;
  const dstStride = wDst * c;

  const xi0Arr = new Int32Array(wDst);
  const xi1Arr = new Int32Array(wDst);
  for (let xo = 0; xo < wDst; xo++) {
    const xi0 = xo >> 1;
    xi0Arr[xo] = xi0 * c;
    const xi1 = (xo & 1) === 0 ? (xi0 > 0 ? xi0 - 1 : 0) : xi0 + 1 < wSrc ? xi0 + 1 : wSrc - 1;
    xi1Arr[xo] = xi1 * c;
  }

  for (let oy = 0; oy < hDst; oy++) {
    const yo = yOutLo + oy;
    const yi0 = yo >> 1;
    const yi1 = (yo & 1) === 0 ? (yi0 > 0 ? yi0 - 1 : 0) : yi0 + 1 < hSrc ? yi0 + 1 : hSrc - 1;
    const r0 = yi0 * srcStride;
    const r1 = yi1 * srcStride;
    const dRow = oy * dstStride;

    for (let xo = 0; xo < wDst; xo++) {
      const x0 = xi0Arr[xo];
      const x1 = xi1Arr[xo];
      const dPix = dRow + xo * c;
      const p00 = r0 + x0;
      const p01 = r0 + x1;
      const p10 = r1 + x0;
      const p11 = r1 + x1;
      for (let ch = 0; ch < c; ch++) {
        out[dPix + ch] =
          (9 * srcU8[p00 + ch] +
            3 * srcU8[p01 + ch] +
            3 * srcU8[p10 + ch] +
            srcU8[p11 + ch] +
            8) >>
          4;
      }
    }
  }
  return out;
}

function runDSBlock(xU8, wFull, hFull, dwRec, pwRec, adaBlk, model, yInLo, yOutLo, yOutHi) {
  const hOut = yOutHi - yOutLo + 1;
  const nPixels = hOut * wFull;
  const c = dwRec.c;

  let h = runDW3x3(xU8, wFull, hFull, dwRec, yInLo, yOutLo, yOutHi);
  h = runRmsNormAda(h, nPixels, c, adaBlk.gainQ12, adaBlk.shiftQ5, model.invsqrtLo, model.invsqrtHi);
  applySiluInPlace(h, model.siluLut);
  h = runPW(h, nPixels, pwRec);

  const cropStart = (yOutLo - yInLo) * wFull * c;
  const out = new Uint8Array(nPixels * c);
  for (let i = 0; i < out.length; i++) {
    const s = xU8[cropStart + i] - 128 + (h[i] - 128);
    out[i] = clampI8(s) + 128;
  }
  return out;
}

function applyRfUpdateStrip(xSlice, predU8, alphaQ15) {
  const n = predU8.length;
  const xNext = new Uint8Array(n);
  const rgbPatch = new Uint8Array(n);
  const velPatch = new Int16Array(n);

  if (alphaQ15 === 0) {
    for (let i = 0; i < n; i++) {
      const xtQ7 = (xSlice[i] - 128) << 2;
      const p = predU8[i];
      const x1Q7 = p - 128;
      velPatch[i] = x1Q7 - xtQ7;
      xNext[i] = clampI8((x1Q7 + 2) >> 2) + 128;
      rgbPatch[i] = p;
    }
    return { xNext, rgbPatch, velPatch };
  }

  for (let i = 0; i < n; i++) {
    const xtQ7 = (xSlice[i] - 128) << 2;
    const x1Q7 = predU8[i] - 128;
    const diffQ7 = x1Q7 - xtQ7;
    velPatch[i] = diffQ7;
    const deltaQ7 = (diffQ7 * alphaQ15) >> 15;
    const xnQ7 = xtQ7 + deltaQ7;
    xNext[i] = clampI8((xnQ7 + 2) >> 2) + 128;
    rgbPatch[i] = clampU8(xnQ7 + 128);
  }
  return { xNext, rgbPatch, velPatch };
}

function unpatchifyVelocity(velPatchHwc, h32) {
  const out = new Int16Array(h32 * 2 * 64 * 3);
  for (let py = 0; py < h32; py++) {
    const srcRow = py * 32 * 12;
    const dstRowTop = py * 2 * 64 * 3;
    const dstRowBot = (py * 2 + 1) * 64 * 3;
    for (let px = 0; px < 32; px++) {
      const s = srcRow + px * 12;
      const dTop = dstRowTop + px * 6;
      const dBot = dstRowBot + px * 6;
      out[dTop] = velPatchHwc[s];
      out[dTop + 1] = velPatchHwc[s + 1];
      out[dTop + 2] = velPatchHwc[s + 2];
      out[dTop + 3] = velPatchHwc[s + 3];
      out[dTop + 4] = velPatchHwc[s + 4];
      out[dTop + 5] = velPatchHwc[s + 5];
      out[dBot] = velPatchHwc[s + 6];
      out[dBot + 1] = velPatchHwc[s + 7];
      out[dBot + 2] = velPatchHwc[s + 8];
      out[dBot + 3] = velPatchHwc[s + 9];
      out[dBot + 4] = velPatchHwc[s + 10];
      out[dBot + 5] = velPatchHwc[s + 11];
    }
  }
  return out;
}

/**
 * Convert signed integer velocity field diff_q7 = (x1_hat - x_t) into a vivid
 * 64x64x3 RGB visualization centered at neutral charcoal-slate (128), showing
 * which direction the U-Net pushes each pixel's R/G/B channels at this step.
 */
export function buildVelocityPreviewRgb(velDiff) {
  const out = new Uint8Array(velDiff.length);
  // Robustly scale around 98th percentile so both noisy early steps and subtle final polish are readable
  let maxAbs = 64;
  for (let i = 0; i < velDiff.length; i++) {
    const a = Math.abs(velDiff[i]);
    if (a > maxAbs) maxAbs = a;
  }
  const scale = 118 / Math.max(80, maxAbs * 0.78);
  for (let i = 0; i < velDiff.length; i++) {
    const v = Math.round(128 + velDiff[i] * scale);
    out[i] = v < 0 ? 0 : v > 255 ? 255 : v;
  }
  return out;
}

/**
 * Run ONE complete denoising step (`V_CMD = 1, 2, 3`) with exact 8-strip scan-wave.
 */
export function runDiffusionStep(model, xState, tSlot, coatId, alphaQ15) {
  const recs = model.records;
  const ada = model.adaTables[tSlot * 6 + coatId];

  // V_CMD = 1: Encoder 32 -> 16 -> 8 -> 4
  let h = runPW(xState, 1024, recs[0]); // stem32
  const skip32 = runDSBlock(h, 32, 32, recs[1], recs[2], ada[0], model, 0, 0, 31);

  h = runAvgPool2x2(skip32, 32, 32, 16);
  h = runPW(h, 256, recs[3]); // down16
  const skip16 = runDSBlock(h, 16, 16, recs[4], recs[5], ada[1], model, 0, 0, 15);

  h = runAvgPool2x2(skip16, 16, 16, 32);
  h = runPW(h, 64, recs[6]); // down8
  h = runResAdd(h, model.pos8x8);
  h = runDSBlock(h, 8, 8, recs[7], recs[8], ada[2], model, 0, 0, 7);
  const skip8 = runDSBlock(h, 8, 8, recs[9], recs[10], ada[3], model, 0, 0, 7);

  h = runAvgPool2x2(skip8, 8, 8, 48);
  h = runPW(h, 16, recs[11]); // down4
  h = runResAdd(h, model.pos4x4);

  // V_CMD = 2: Bottleneck 4x4 + Decoder 8 -> 16
  h = runDSBlock(h, 4, 4, recs[12], recs[13], ada[4], model, 0, 0, 3);
  h = runDSBlock(h, 4, 4, recs[14], recs[15], ada[5], model, 0, 0, 3);

  h = runPW(h, 16, recs[16]); // up8
  h = runBilinear2x(h, 4, 4, 48, 0, 7);
  h = runResAdd(h, skip8);
  h = runDSBlock(h, 8, 8, recs[17], recs[18], ada[6], model, 0, 0, 7);
  h = runDSBlock(h, 8, 8, recs[19], recs[20], ada[7], model, 0, 0, 7);

  h = runPW(h, 64, recs[21]); // up16
  h = runBilinear2x(h, 8, 8, 32, 0, 15);
  h = runResAdd(h, skip16);
  h = runDSBlock(h, 16, 16, recs[22], recs[23], ada[8], model, 0, 0, 15);

  const res16Dec = runPW(h, 256, recs[24]); // up32 -> 16x16x16

  // V_CMD = 3: Live 8-Strip Decoder Scan-Wave (strip = 0..7)
  const zeroShift = new Int16Array(16);
  const xNext = xState.slice();
  const rgb64 = new Uint8Array(64 * 64 * 3);
  const predRgb64 = new Uint8Array(64 * 64 * 3);
  const velDiff64 = new Int16Array(64 * 64 * 3);
  const idx64 = new Uint8Array(64 * 64);

  for (let strip = 0; strip < 8; strip++) {
    const y32Lo = strip * 4;
    const y32Hi = y32Lo + 3;
    const y32InLo = Math.max(0, y32Lo - 1);
    const y32InHi = Math.min(31, y32Hi + 1);

    let sIn = runBilinear2x(res16Dec, 16, 16, 16, y32InLo, y32InHi);
    const skipSlice = skip32.subarray(y32InLo * 32 * 16, (y32InHi + 1) * 32 * 16);
    sIn = runResAdd(sIn, skipSlice);

    let sOut = runDSBlock(sIn, 32, 32, recs[25], recs[26], ada[9], model, y32InLo, y32Lo, y32Hi);
    sOut = runRmsNormAda(
      sOut,
      128,
      16,
      model.outNormGammaQ12,
      zeroShift,
      model.invsqrtLo,
      model.invsqrtHi
    );
    applySiluInPlace(sOut, model.siluLut);
    const predU8 = runPW(sOut, 128, recs[27]); // [4, 32, 12]

    const xOff = y32Lo * 32 * 12;
    const xSlice = xNext.subarray(xOff, xOff + 1536);
    const { xNext: xnStrip, rgbPatch, velPatch } = applyRfUpdateStrip(xSlice, predU8, alphaQ15);
    xNext.set(xnStrip, xOff);

    const y64Lo = strip * 8;
    const rgbStrip = unpatchifyHwc(rgbPatch, 4);
    const predStrip = unpatchifyHwc(predU8, 4);
    const velStrip = unpatchifyVelocity(velPatch, 4);
    const idxStrip = rgbToMode3(rgbStrip, 8, 64, y64Lo, model);

    rgb64.set(rgbStrip, y64Lo * 64 * 3);
    predRgb64.set(predStrip, y64Lo * 64 * 3);
    velDiff64.set(velStrip, y64Lo * 64 * 3);
    idx64.set(idxStrip, y64Lo * 64);
  }

  return {
    xNext,
    rgb64,
    predRgb64,
    velDiff64,
    velRgb64: buildVelocityPreviewRgb(velDiff64),
    idx64,
  };
}

/**
 * Run complete SNES diffusion trajectory from pure RGB static (Step 0) through Step nSteps (6 or 4).
 */
export function generateTrajectory(model, seedU16, coatId, nSteps = 6) {
  const slots = nSteps === 4 ? SCHEDULE_4_SLOTS : SCHEDULE_6_SLOTS;
  const alphas = nSteps === 4 ? SCHEDULE_4_ALPHAS : SCHEDULE_6_ALPHAS;
  const times = nSteps === 4 ? SCHEDULE_4_TIMES : SCHEDULE_6_TIMES;

  let xState = initNoiseXState(seedU16, model.gaussLut);
  const rgb0 = xStateToRgb64Step0(xState);
  const idx0 = rgbToMode3(rgb0, 64, 64, 0, model);

  const steps = [
    {
      step: 0,
      tSlot: -1,
      tVal: 0,
      alphaQ15: -1,
      xState: xState.slice(),
      rgb64: rgb0,
      idx64: idx0,
      predRgb64: null,
      velDiff64: null,
      velRgb64: null,
      meanVelMag: 0,
    },
  ];

  for (let k = 0; k < nSteps; k++) {
    const res = runDiffusionStep(model, xState, slots[k], coatId, alphas[k]);
    xState = res.xNext;

    let magSum = 0;
    for (let i = 0; i < res.velDiff64.length; i++) {
      magSum += Math.abs(res.velDiff64[i]);
    }
    const meanVelMag = magSum / (res.velDiff64.length * 128);

    // Attach step k's predicted x1_hat & velocity to step k as well as to Step 0 if k===0
    if (k === 0) {
      steps[0].predRgb64 = res.predRgb64;
      steps[0].velDiff64 = res.velDiff64;
      steps[0].velRgb64 = res.velRgb64;
      steps[0].meanVelMag = meanVelMag;
    }

    steps.push({
      step: k + 1,
      tSlot: slots[k],
      tVal: times[k + 1],
      alphaQ15: alphas[k],
      xState: xState.slice(),
      rgb64: res.rgb64,
      idx64: res.idx64,
      predRgb64: res.predRgb64,
      velDiff64: res.velDiff64,
      velRgb64: res.velRgb64,
      meanVelMag,
    });
  }

  return {
    seed: seedU16 & 0xffff,
    coatId,
    coatName: COAT_NAMES[coatId],
    nSteps,
    steps,
  };
}

/**
 * Compute exact 8-strip SRAM sliding-window geometry for V_CMD=3 (`gsu_diff.asm` Block 16).
 */
export function getDiffStripGeometry(strip) {
  const y32Lo = strip * 4;
  const y32Hi = y32Lo + 3;
  const y32InLo = Math.max(0, y32Lo - 1);
  const y32InHi = Math.min(31, y32Hi + 1);
  const rows32In = y32InHi - y32InLo + 1;

  const y64Lo = strip * 8;
  const y64Hi = y64Lo + 7;
  const y64InLo = y32InLo * 2;
  const y64InHi = y32InHi * 2 + 1;

  // Exact single-bank 64 KB Cart SRAM map ($70:0000..$FFFF) during V_CMD=3
  const varsBytes = 1024;          // $0000..$03FF: direct vars, Bayer4, out_style
  const fbBytes = 16384;           // $0400..$43FF: 128x128 Mode 3 FB (doubles as enc/bot scratch!)
  const res16Bytes = 4096;         // $4400..$53FF: 16x16x16 RES16_DEC
  const skip32Bytes = 16384;       // $5400..$93FF: 32x32x16 persistent SKIP32
  const stripArenaBytes = rows32In * 512 + 2048 + 2048 + 1536 + 512; // S32_IN + OUT + MID + PRED + IDX
  const styleBytes = 1920;         // $C800..$CF7F: active-step Ada tables
  const xStateBytes = 12288;       // $D000..$FFFF: persistent 32x32x12 diffusion state!
  const peakBytes =
    varsBytes + fbBytes + res16Bytes + skip32Bytes + stripArenaBytes + styleBytes + xStateBytes;

  return {
    strip,
    y32Lo,
    y32Hi,
    y32InLo,
    y32InHi,
    rows32In,
    y64Lo,
    y64Hi,
    y64InLo,
    y64InHi,
    mem: {
      varsBytes,
      fbBytes,
      res16Bytes,
      skip32Bytes,
      stripArenaBytes,
      styleBytes,
      xStateBytes,
      peakBytes,
      sramTotalBytes: 65536,
    },
  };
}

// ---- Authentic SNES 4bpp HUD Font & 256x224 Mode 3 + WRAM HDMA Composer ----

export function parseHudFont(input) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  const numTiles = (bytes.byteLength / 32) | 0;
  const tiles = new Array(numTiles);
  for (let t = 0; t < numTiles; t++) {
    const px = new Uint8Array(64);
    const base = t * 32;
    for (let y = 0; y < 8; y++) {
      const p0 = bytes[base + y * 2];
      const p1 = bytes[base + y * 2 + 1];
      const p2 = bytes[base + 16 + y * 2];
      const p3 = bytes[base + 16 + y * 2 + 1];
      const rowOff = y * 8;
      for (let x = 0; x < 8; x++) {
        const bit = 7 - x;
        px[rowOff + x] =
          ((p0 >> bit) & 1) |
          (((p1 >> bit) & 1) << 1) |
          (((p2 >> bit) & 1) << 2) |
          (((p3 >> bit) & 1) << 3);
      }
    }
    tiles[t] = px;
  }
  return tiles;
}

/**
 * Compose full authentic 256x224 SNES Mode 3 + WRAM HDMA screen matching `rom/src/main.asm`.
 * Supports:
 *   - Live 8-strip denoising scan-wave transitioning `prevIdx` -> `curIdx`
 *   - Optional velocity field overlay (`velRgb64`) inside the 128x128 CRT viewport
 */
export function composeDiffScreen(viewportData, model, hudState, hudTiles, rgba32) {
  const catPal = model.paletteRgba;
  const hudPal = model.hudPaletteRgba;
  rgba32.fill(catPal[0]);

  const {
    curIdx = null,
    prevIdx = null,
    overrideRgb64 = null,
    stripsDone = 8,
  } = viewportData || {};

  // Blit centered 128x128 (2x scaled 64x64) viewport at (64, 48)
  const splitRow = Math.max(0, Math.min(64, stripsDone * 8));
  if (overrideRgb64) {
    for (let y = 0; y < 64; y++) {
      const srcRow = y * 64 * 3;
      const dstRow0 = (48 + y * 2) * 256 + 64;
      const dstRow1 = dstRow0 + 256;
      for (let x = 0; x < 64; x++) {
        const p = srcRow + x * 3;
        const col =
          (0xff000000 | (overrideRgb64[p + 2] << 16) | (overrideRgb64[p + 1] << 8) | overrideRgb64[p]) >>> 0;
        const dx = x * 2;
        rgba32[dstRow0 + dx] = col;
        rgba32[dstRow0 + dx + 1] = col;
        rgba32[dstRow1 + dx] = col;
        rgba32[dstRow1 + dx + 1] = col;
      }
    }
  } else if (curIdx || prevIdx) {
    for (let y = 0; y < 64; y++) {
      const src = y < splitRow ? (curIdx || prevIdx) : (prevIdx || curIdx);
      if (!src) continue;
      const srcRow = y * 64;
      const dstRow0 = (48 + y * 2) * 256 + 64;
      const dstRow1 = dstRow0 + 256;
      for (let x = 0; x < 64; x++) {
        const col = catPal[src[srcRow + x]];
        const dx = x * 2;
        rgba32[dstRow0 + dx] = col;
        rgba32[dstRow0 + dx + 1] = col;
        rgba32[dstRow1 + dx] = col;
        rgba32[dstRow1 + dx + 1] = col;
      }
    }
  }

  // Active denoising scan-wave beam line on viewport while sweeping strips 0..7
  const stateCode = hudState.stateCode ?? 2; // 0=NOISE, 1=DENOISING, 2=READY
  if (!overrideRgb64 && stateCode === 1 && stripsDone > 0 && stripsDone < 8) {
    const beamY = 48 + stripsDone * 16;
    const beamCol = hudPal[10]; // sky-blue cyan pulse
    const goldCol = catPal[2];
    const rowOff = beamY * 256 + 64;
    for (let x = 0; x < 128; x++) {
      rgba32[rowOff + x] = (x & 2) === 0 ? beamCol : goldCol;
    }
  }

  if (!hudTiles || hudTiles.length < 256) return;

  // Draw a 4bpp BG2 tile with authentic WRAM HDMA palette split:
  //   Rows 0..4 and 23..27 use HUD HDMA palette (4..15 = HUD colors);
  //   Rows 5..22 use Cat palette (only safe colors 0..3 used on chrome & LEDs).
  const drawTile = (tileIdx, col, row) => {
    const tile = hudTiles[tileIdx];
    if (!tile) return;
    const useHudPal = row <= 4 || row >= 23;
    const pal = useHudPal ? hudPal : catPal;
    const x0 = col * 8;
    const y0 = row * 8;
    for (let ty = 0; ty < 8; ty++) {
      const dstRow = (y0 + ty) * 256 + x0;
      const tRow = ty * 8;
      for (let tx = 0; tx < 8; tx++) {
        const c = tile[tRow + tx];
        if (c !== 0) {
          rgba32[dstRow + tx] = pal[c];
        }
      }
    }
  };

  const drawPanelTopBevel = (row) => {
    drawTile(0xd4, 0, row);
    for (let c = 1; c <= 30; c++) drawTile(0xd3, c, row);
    drawTile(0xd5, 31, row);
  };

  const drawPanelBotBevel = (row) => {
    drawTile(0xd9, 0, row);
    for (let c = 1; c <= 30; c++) drawTile(0xd8, c, row);
    drawTile(0xda, 31, row);
  };

  const drawStr = (str, col, row, bankBase) => {
    for (let i = 0; i < str.length; i++) {
      const ch = str.charCodeAt(i);
      if (ch === 0x20 && bankBase === 0) {
        drawTile(0x40, col + i, row); // solid slate panel space
      } else {
        drawTile(bankBase + ((ch - 0x20) & 0x3f), col + i, row);
      }
    }
  };

  // ---- Header Panel (Rows 1..4) ----
  drawPanelTopBevel(1);

  // Row 2: [CAT] SUPER FX2 <> PERSIAN DIFFUSER [CAT]
  drawTile(0xd6, 0, 2);
  drawTile(0xe7, 1, 2);
  drawTile(0x40, 2, 2);
  drawStr("SUPER FX2", 3, 2, 0x40);
  drawTile(0xdc, 12, 2);
  drawStr("PERSIAN DIFFUSER", 13, 2, 0x40);
  drawTile(0x40, 29, 2);
  drawTile(0xe7, 30, 2);
  drawTile(0xd7, 31, 2);

  // Row 3: COAT:<12> | SEED:<00007>
  drawTile(0xd6, 0, 3);
  for (let c = 1; c <= 30; c++) drawTile(0x40, c, 3);
  drawTile(0xd7, 31, 3);
  drawStr("COAT:", 1, 3, 0x80);
  const coatStr = COAT_HUD_STRINGS[hudState.coatId] || COAT_HUD_STRINGS[0];
  drawStr(coatStr, 6, 3, 0x00);
  drawTile(0xdb, 18, 3);
  drawStr("SEED:", 20, 3, 0x80);
  const seedStr = String((hudState.seed ?? 7) & 0xffff).padStart(5, "0");
  drawStr(seedStr, 25, 3, 0x00);

  drawPanelBotBevel(4);

  // ---- CRT Viewport Bevel Frame (Rows 5..22, Cols 7..24) ----
  drawTile(0xc4, 7, 5);
  for (let c = 8; c <= 14; c++) drawTile(0xc0, c, 5);
  drawTile(0xc8, 15, 5);
  drawTile(0xc9, 16, 5);
  for (let c = 17; c <= 23; c++) drawTile(0xc0, c, 5);
  drawTile(0xc5, 24, 5);

  drawTile(0xc6, 7, 22);
  for (let c = 8; c <= 14; c++) drawTile(0xc1, c, 22);
  drawTile(0xca, 15, 22);
  drawTile(0xcb, 16, 22);
  for (let c = 17; c <= 23; c++) drawTile(0xc1, c, 22);
  drawTile(0xc7, 24, 22);

  for (let r = 6; r <= 21; r++) {
    drawTile(0xc2, 7, r);
    drawTile(0xc3, 24, r);
  }

  // ---- Left Rail: Vertical Step LEDs (Col 3, Rows 10..17) ----
  const nSteps = hudState.nSteps ?? 6;
  const completedSteps = hudState.completedSteps ?? nSteps;
  const activeStepIdx = hudState.activeStepIdx ?? Math.max(0, completedSteps - 1);

  drawTile(0xcc, 3, 10);
  for (let i = 0; i < 6; i++) {
    let tile = 0xd0;
    if (i >= nSteps) {
      tile = 0xcd; // steel rib for unused 4-step slots
    } else if (i < completedSteps) {
      tile = 0xd1; // completed gold LED
    } else if (i === completedSteps && stateCode === 1) {
      tile = 0xd2; // active white pulse
    }
    drawTile(tile, 3, 11 + i);
  }
  drawTile(0xcf, 3, 17);

  // ---- Right Rail: Live 8-Strip Scan-Wave Beam LEDs (Col 28, Rows 9..18) ----
  drawTile(0xcc, 28, 9);
  for (let s = 0; s < 8; s++) {
    let tile = 0xd0;
    if (s < stripsDone) {
      tile = 0xd1;
    } else if (s === stripsDone && stateCode === 1) {
      tile = 0xd2;
    }
    drawTile(tile, 28, 10 + s);
  }
  drawTile(0xcf, 28, 18);

  // ---- Footer Command Dock (Rows 23..26) ----
  drawPanelTopBevel(23);

  // Row 24: [LED] STATUS [PROGRESS] XX.XS | [PILL]
  drawTile(0xd6, 0, 24);
  for (let c = 1; c <= 30; c++) drawTile(0x40, c, 24);
  drawTile(0xd7, 31, 24);

  drawTile(stateCode === 2 ? 0xe8 : 0xe9, 1, 24);

  if (stateCode === 0) {
    drawStr("NOISE  ", 2, 24, 0x40);
  } else if (stateCode === 2) {
    drawStr("READY  ", 2, 24, 0x40);
  } else {
    const shownStep = Math.min(nSteps, activeStepIdx + 1);
    drawStr("STP ", 2, 24, 0x40);
    drawStr(String(shownStep), 6, 24, 0x00);
    drawStr("/", 7, 24, 0x80);
    drawStr(String(nSteps), 8, 24, 0x00);
  }

  // Beveled step progress bar
  const pbStartCol = nSteps === 4 ? 11 : 10;
  drawTile(0xea, pbStartCol - 1, 24);
  drawTile(0xeb, pbStartCol + nSteps, 24);
  for (let i = 0; i < nSteps; i++) {
    let tile = 0xec; // empty well
    if (i < completedSteps) {
      tile = stateCode === 2 ? 0xef : 0xed; // emerald done vs warm gold done
    } else if (i === completedSteps && stateCode === 1) {
      tile = 0xee; // active cyan pulse
    }
    drawTile(tile, pbStartCol + i, 24);
  }

  // Elapsed time "XX.XS" at cols 18..22
  const sec = Math.max(0, Math.min(99.9, hudState.elapsedSec ?? 0));
  const secStr = sec.toFixed(1).padStart(4, "0");
  drawStr(secStr, 18, 24, 0x00);
  drawStr("S", 22, 24, 0x80);

  drawTile(0xdb, 24, 24);

  // Illuminated 4-tile mode pill ([AUTO] / [6STP] / [4STP])
  const pillBase = hudState.autoMode ? 0xf0 : nSteps === 4 ? 0xf8 : 0xf4;
  drawTile(pillBase, 26, 24);
  drawTile(pillBase + 1, 27, 24);
  drawTile(pillBase + 2, 28, 24);
  drawTile(pillBase + 3, 29, 24);

  // Row 25: Colored Pixel-Art SNES Button Controls
  drawTile(0xd6, 0, 25);
  drawTile(0xde, 1, 25);
  drawStr("NEW ", 2, 25, 0x80);
  drawTile(0xe1, 6, 25);
  drawTile(0xe2, 7, 25);
  drawStr("COAT ", 8, 25, 0x80);
  drawTile(0xdd, 13, 25);
  drawStr("SEED ", 14, 25, 0x80);
  drawTile(0xe0, 19, 25);
  drawStr("STEP ", 20, 25, 0x80);
  drawTile(0xe5, 25, 25);
  drawTile(0xe6, 26, 25);
  drawStr("AUTO", 27, 25, 0x80);
  drawTile(0xd7, 31, 25);

  drawPanelBotBevel(26);
}
