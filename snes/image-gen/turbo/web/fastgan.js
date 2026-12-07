/**
 * Pure-integer SNES SuperFX (GSU-2) Turbo Persian Cat GAN engine (`snes-persian-fast`).
 * Ports `ml/ref_fast.py` and the beveled `rom/src/main.asm` Mode 3 + HDMA HUD
 * to browser JavaScript with zero floating-point math during inference.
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

// Authentic 12-color HDMA HUD palette for Header (rows 0..4) & Footer (rows 23..27)
// Matches `HudHdmaPal` in `rom/src/main.asm` (CGRAM 4..15)
const HUD_HDMA_BGR555 = [
  0x1c83, //  4: Dark Slate Panel Surface
  0x0c21, //  5: Deep Shadow / Recessed Well
  0x2ce6, //  6: Brushed Gunmetal Mid-Dark
  0x6ab2, //  7: Silver-Blue Bevel Highlight
  0x4365, //  8: Emerald Green (A button, LED, AUTO, READY bar)
  0x25c2, //  9: Deep Emerald Shadow
  0x7ee7, // 10: Sky-Blue Cyan ([FAST] badge hi, active pulse)
  0x5563, // 11: Deep Cobalt ([FAST] badge fill)
  0x2d5e, // 12: Coral-Red (cat nose, B accent)
  0x75d2, // 13: SNES Lavender-Purple (L/R, ST pill)
  0x0df6, // 14: Warm Copper / Gold Shadow
  0x7337, // 15: Ice-Silver Secondary Text
];

// ---- Binary Weights Parser ----

function readPWLayer(view, bytes, off) {
  const cIn = view.getUint16(off, true);
  const cOut = view.getUint16(off + 2, true);
  const preShift = view.getInt8(off + 4);
  const outMode = view.getUint8(off + 5);
  const res = view.getUint16(off + 6, true);
  if (res !== 0 || (cOut & 3) !== 0) {
    throw new Error(`Invalid PWLayer header at offset ${off}`);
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

  // Stored as [cOut/4, cIn, 4]; unpack to [cOut, cIn] for tight inner dot products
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
    layer: { cIn, cOut, preShift, outMode, biasFolded, multQ15, wU8 },
    off,
  };
}

function readDWLayer(view, bytes, off) {
  const c = view.getUint16(off, true);
  const k = view.getUint16(off + 2, true);
  const preShift = view.getInt8(off + 4);
  const outMode = view.getUint8(off + 5);
  const res = view.getUint16(off + 6, true);
  if (k !== 9 || res !== 0) {
    throw new Error(`Invalid DWLayer header at offset ${off}`);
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
    layer: { c, preShift, outMode, biasFolded, multQ15, wU8 },
    off,
  };
}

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
    out[4 + i] = bgr555ToRgba32(HUD_HDMA_BGR555[i]);
  }
  return out;
}

export function parseFastGan(input) {
  const bytes =
    input instanceof Uint8Array
      ? input
      : new Uint8Array(input instanceof ArrayBuffer ? input : input.buffer);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);

  if (
    bytes.byteLength < 64 ||
    bytes[0] !== 0x50 ||
    bytes[1] !== 0x43 ||
    bytes[2] !== 0x46 ||
    bytes[3] !== 0x54
  ) {
    throw new Error("Invalid Turbo GAN weights header");
  }

  const version = view.getUint16(4, true);
  const flags = view.getUint16(6, true);
  if (version !== 1) {
    throw new Error(`Unsupported weights version: ${version}`);
  }

  const zDim = bytes[8];
  const wDim = bytes[9];
  const mapLayers = bytes[10];
  const numClasses = bytes[11];
  const nStages = bytes[12];
  const nStrips = bytes[13];
  const truncPsiQ15 = view.getUint16(14, true);

  const ch = [bytes[16], bytes[17], bytes[18], bytes[19]];
  const mid = [bytes[20], bytes[21], bytes[22], bytes[23]];
  const blk = [bytes[24], bytes[25], bytes[26], bytes[27]];

  const lutOffset = view.getUint32(32, true);
  const weightsOffset = view.getUint32(36, true);
  const totalBytes = view.getUint32(40, true);
  if (totalBytes !== bytes.byteLength) {
    throw new Error(`Weights length mismatch: header ${totalBytes} != ${bytes.byteLength}`);
  }
  if (nStages !== 4 || nStrips !== 16) {
    throw new Error(`Unexpected stage/strip config: stages=${nStages}, strips=${nStrips}`);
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

  const bayer4D3 = bytes.slice(o, o + 16);
  o += 32;

  if (o !== weightsOffset) {
    throw new Error(`LUT end ${o} != weightsOffset ${weightsOffset}`);
  }

  // Weights section (38 compact records)
  const classEmbI8 = new Int8Array(numClasses * wDim);
  for (let i = 0; i < classEmbI8.length; i++) {
    classEmbI8[i] = view.getInt8(o + i);
  }
  o += classEmbI8.length;

  const wAvgI8 = new Int8Array(wDim);
  for (let i = 0; i < wDim; i++) {
    wAvgI8[i] = view.getInt8(o + i);
  }
  o += wDim;

  const mapFcs = [];
  for (let l = 0; l < mapLayers; l++) {
    const r = readPWLayer(view, bytes, o);
    mapFcs.push(r.layer);
    o = r.off;
  }

  const const4x4U8 = bytes.slice(o, o + 16 * ch[0]);
  o += 16 * ch[0];

  const upProjs = [null];
  const stages = [];
  for (let s = 0; s < nStages; s++) {
    if (s > 0) {
      const rUp = readPWLayer(view, bytes, o);
      upProjs.push(rUp.layer);
      o = rUp.off;
    }
    const stageBlocks = [];
    for (let b = 0; b < blk[s]; b++) {
      const rDw = readDWLayer(view, bytes, o);
      o = rDw.off;

      const normGammaQ12 = new Int16Array(ch[s]);
      for (let i = 0; i < ch[s]; i++) {
        normGammaQ12[i] = view.getInt16(o + i * 2, true);
      }
      o += ch[s] * 2;

      const rAda = readPWLayer(view, bytes, o);
      o = rAda.off;

      if (mid[s] === 0) {
        const rPwOut = readPWLayer(view, bytes, o);
        o = rPwOut.off;
        stageBlocks.push({
          mid: 0,
          dwConv: rDw.layer,
          normGammaQ12,
          adaProj: rAda.layer,
          pwOut: rPwOut.layer,
          pw1: null,
          pw2: null,
        });
      } else {
        const rPw1 = readPWLayer(view, bytes, o);
        o = rPw1.off;
        const rPw2 = readPWLayer(view, bytes, o);
        o = rPw2.off;
        stageBlocks.push({
          mid: mid[s],
          dwConv: rDw.layer,
          normGammaQ12,
          adaProj: rAda.layer,
          pwOut: null,
          pw1: rPw1.layer,
          pw2: rPw2.layer,
        });
      }
    }
    stages.push(stageBlocks);
  }

  const prevNormGammaQ12 = new Int16Array(ch[2]);
  for (let i = 0; i < ch[2]; i++) {
    prevNormGammaQ12[i] = view.getInt16(o + i * 2, true);
  }
  o += ch[2] * 2;

  const rRgb16 = readPWLayer(view, bytes, o);
  o = rRgb16.off;

  const outNormGammaQ12 = new Int16Array(ch[3]);
  for (let i = 0; i < ch[3]; i++) {
    outNormGammaQ12[i] = view.getInt16(o + i * 2, true);
  }
  o += ch[3] * 2;

  const rRgbPs = readPWLayer(view, bytes, o);
  o = rRgbPs.off;

  if (o !== bytes.byteLength) {
    throw new Error(`Weights end ${o} != EOF ${bytes.byteLength}`);
  }

  return {
    version,
    flags,
    zDim,
    wDim,
    mapLayers,
    numClasses,
    nStages,
    nStrips,
    truncPsiQ15,
    ch,
    mid,
    blk,
    rgb555Lut,
    cgramPal,
    paletteRgba: buildPaletteRgba32(cgramPal),
    hudPaletteRgba: buildHudPaletteRgba32(cgramPal),
    siluLut,
    gaussLut,
    invsqrtLo,
    invsqrtHi,
    bayer4D3,
    classEmbI8,
    wAvgI8,
    mapFcs,
    const4x4U8,
    upProjs,
    stages,
    prevNormGammaQ12,
    toRgb16: rRgb16.layer,
    outNormGammaQ12,
    toRgbPs: rRgbPs.layer,
    byteLength: bytes.byteLength,
  };
}

// ---- Pure-Integer Fixed-Point Primitives ----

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
  let shifted;
  if (preShift >= 0) {
    shifted = Math.floor(acc / (1 << preShift));
  } else {
    shifted = acc * (1 << -preShift);
  }
  const v16 = clampI16(shifted);
  const y = (v16 * mult + 32768) >> 16;
  return outMode === 0 ? clampI8(y) + 128 : clampU8(y);
}

export function prngZ(seedU16, gaussLut, zDim = 32) {
  let state = ((seedU16 & 0xffff) ^ 0xace1) & 0xffff;
  const z = new Uint8Array(zDim);
  for (let i = 0; i < zDim; i++) {
    state = (state * 25173 + 13849) & 0xffff;
    z[i] = gaussLut[state >> 8];
  }
  return z;
}

function pwApply(xU8, nPixels, layer) {
  const { cIn, cOut, preShift, outMode, biasFolded, multQ15, wU8 } = layer;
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

function dwConv3x3Window(xU8, wFull, layer, hFull, yInLo, yOutLo, yOutHi) {
  const { c, preShift, outMode, biasFolded, multQ15, wU8 } = layer;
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
            sumAW +=
              128 * (wU8[wBase + kRow] + wU8[wBase + kRow + 1] + wU8[wBase + kRow + 2]);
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

function rmsnormAda(hU8, nPixels, c, gainQ12, shiftQ5, invsqrtLo, invsqrtHi) {
  const out = new Uint8Array(nPixels * c);

  for (let p = 0; p < nPixels; p++) {
    const base = p * c;
    let sumSq = 0;
    for (let ch = 0; ch < c; ch++) {
      const v = hU8[base + ch] - 128;
      sumSq += v * v;
    }

    let meanSq;
    if (c === 32) {
      meanSq = sumSq >> 5;
    } else if (c === 64) {
      meanSq = sumSq >> 6;
    } else if (c === 16) {
      meanSq = sumSq >> 4;
    } else if (c === 24) {
      meanSq = ((sumSq >> 4) * 21845) >> 15;
    } else if (c === 48) {
      meanSq = ((sumSq >> 5) * 21845) >> 15;
    } else {
      throw new Error(`Unsupported channel count C=${c}`);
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

function bilinear2xWindow(srcU8, wSrc, c, srcY0, hSrcFull, dstYLo, dstYHi) {
  const wDst = wSrc << 1;
  const hDst = dstYHi - dstYLo + 1;
  const out = new Uint8Array(hDst * wDst * c);
  const srcStride = wSrc * c;
  const dstStride = wDst * c;

  const xi0Arr = new Int32Array(wDst);
  const xi1Arr = new Int32Array(wDst);
  for (let xo = 0; xo < wDst; xo++) {
    const xi0 = xo >> 1;
    xi0Arr[xo] = xi0 * c;
    const xi1 =
      (xo & 1) === 0 ? (xi0 > 0 ? xi0 - 1 : 0) : xi0 + 1 < wSrc ? xi0 + 1 : wSrc - 1;
    xi1Arr[xo] = xi1 * c;
  }

  for (let oy = 0; oy < hDst; oy++) {
    const yo = dstYLo + oy;
    const yi0 = yo >> 1;
    const yi1 =
      (yo & 1) === 0 ? (yi0 > 0 ? yi0 - 1 : 0) : yi0 + 1 < hSrcFull ? yi0 + 1 : hSrcFull - 1;
    const r0 = (yi0 - srcY0) * srcStride;
    const r1 = (yi1 - srcY0) * srcStride;
    const dRow = oy * dstStride;

    for (let xo = 0; xo < wDst; xo++) {
      const x0 = xi0Arr[xo];
      const x1 = xi1Arr[xo];
      const dPix = dRow + xo * c;
      const p00Base = r0 + x0;
      const p01Base = r0 + x1;
      const p10Base = r1 + x0;
      const p11Base = r1 + x1;

      for (let ch = 0; ch < c; ch++) {
        out[dPix + ch] =
          (9 * srcU8[p00Base + ch] +
            3 * srcU8[p01Base + ch] +
            3 * srcU8[p10Base + ch] +
            srcU8[p11Base + ch] +
            8) >>
          4;
      }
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

function runBlockWindow(xU8, wFull, blk, gainQ12, shiftQ5, model, hFull, yInLo, yOutLo, yOutHi) {
  const hOut = yOutHi - yOutLo + 1;
  const nPixels = hOut * wFull;
  const c = blk.dwConv.c;

  let h = dwConv3x3Window(xU8, wFull, blk.dwConv, hFull, yInLo, yOutLo, yOutHi);
  h = rmsnormAda(h, nPixels, c, gainQ12, shiftQ5, model.invsqrtLo, model.invsqrtHi);

  if (blk.mid === 0) {
    // DS AdaResBlock (stages 0, 1, 2)
    applySiluInPlace(h, model.siluLut);
    h = pwApply(h, nPixels, blk.pwOut);
  } else {
    // StyleConvNeXtBlock (stage 3 at 32x32)
    h = pwApply(h, nPixels, blk.pw1);
    applySiluInPlace(h, model.siluLut);
    h = pwApply(h, nPixels, blk.pw2);
  }

  const cropStart = (yOutLo - yInLo) * wFull * c;
  const out = new Uint8Array(nPixels * c);
  for (let i = 0; i < out.length; i++) {
    const y = xU8[cropStart + i] - 128 + (h[i] - 128);
    out[i] = clampI8(y) + 128;
  }
  return out;
}

function unpackPs12Strip(ps12U8, h32, w32) {
  // [h32, w32, 12] in [TL_RGB, TR_RGB, BL_RGB, BR_RGB] -> [2*h32, 2*w32, 3]
  const h64 = h32 << 1;
  const w64 = w32 << 1;
  const out = new Uint8Array(h64 * w64 * 3);
  for (let ry = 0; ry < h32; ry++) {
    const rowTop = (ry << 1) * w64 * 3;
    const rowBot = ((ry << 1) + 1) * w64 * 3;
    for (let rx = 0; rx < w32; rx++) {
      const src = (ry * w32 + rx) * 12;
      const xLeft = (rx << 1) * 3;
      const xRight = ((rx << 1) + 1) * 3;
      // Top-Left (0,1,2)
      out[rowTop + xLeft] = ps12U8[src];
      out[rowTop + xLeft + 1] = ps12U8[src + 1];
      out[rowTop + xLeft + 2] = ps12U8[src + 2];
      // Top-Right (3,4,5)
      out[rowTop + xRight] = ps12U8[src + 3];
      out[rowTop + xRight + 1] = ps12U8[src + 4];
      out[rowTop + xRight + 2] = ps12U8[src + 5];
      // Bottom-Left (6,7,8)
      out[rowBot + xLeft] = ps12U8[src + 6];
      out[rowBot + xLeft + 1] = ps12U8[src + 7];
      out[rowBot + xLeft + 2] = ps12U8[src + 8];
      // Bottom-Right (9,10,11)
      out[rowBot + xRight] = ps12U8[src + 9];
      out[rowBot + xRight + 1] = ps12U8[src + 10];
      out[rowBot + xRight + 2] = ps12U8[src + 11];
    }
  }
  return out;
}

function mapAndPrecomputeStyles(model, seedU16, coatId) {
  const zU8 = prngZ(seedU16, model.gaussLut, model.zDim);
  let hU8 = pwApply(zU8, 1, model.mapFcs[0]);

  const embOff = coatId * model.wDim;
  for (let i = 0; i < model.wDim; i++) {
    const v = hU8[i] - 128 + model.classEmbI8[embOff + i];
    hU8[i] = clampI8(v) + 128;
  }

  for (let l = 1; l < model.mapLayers; l++) {
    applySiluInPlace(hU8, model.siluLut);
    hU8 = pwApply(hU8, 1, model.mapFcs[l]);
  }

  const wI8 = new Int8Array(model.wDim);
  const wSiluU8 = new Uint8Array(model.wDim);
  for (let i = 0; i < model.wDim; i++) {
    const diff = hU8[i] - 128 - model.wAvgI8[i];
    const wi = clampI8(model.wAvgI8[i] + ((diff * model.truncPsiQ15) >> 15));
    wI8[i] = wi;
    wSiluU8[i] = model.siluLut[wi + 128];
  }

  const styles = [];
  for (let s = 0; s < model.nStages; s++) {
    const stS = [];
    const c = model.ch[s];
    for (let b = 0; b < model.stages[s].length; b++) {
      const blk = model.stages[s][b];
      const adaU8 = pwApply(wSiluU8, 1, blk.adaProj);
      const shiftQ5 = new Int16Array(c);
      const gainQ12 = new Int16Array(c);
      for (let ch = 0; ch < c; ch++) {
        shiftQ5[ch] = adaU8[ch] - 128;
        const scaleI8 = adaU8[c + ch] - 128;
        gainQ12[ch] = clampI16((blk.normGammaQ12[ch] * (32 + scaleI8)) >> 5);
      }
      stS.push({ gainQ12, shiftQ5 });
    }
    styles.push(stS);
  }

  return { zU8, wI8, styles };
}

export function rgbToMode3Strip(rawRgb, h, w, yLo, model) {
  const mode3Strip = new Uint8Array(h * w);
  const { bayer4D3, rgb555Lut } = model;

  for (let oy = 0; oy < h; oy++) {
    const bRow = ((yLo + oy) & 3) << 2;
    const dstRow = oy * w;
    const srcRow = oy * w * 3;
    for (let x = 0; x < w; x++) {
      const d = bayer4D3[bRow + (x & 3)];
      const p = srcRow + x * 3;
      const r5 = Math.min(31, (rawRgb[p] + d) >> 3);
      const g5 = Math.min(31, (rawRgb[p + 1] + d) >> 3);
      const b5 = Math.min(31, (rawRgb[p + 2] + d) >> 3);
      const bgr555 = (b5 << 10) | (g5 << 5) | r5;
      mode3Strip[dstRow + x] = rgb555Lut[bgr555];
    }
  }
  return mode3Strip;
}

/**
 * Exact 16-slice geometry & 64 KB SRAM usage for strip 0..15 in `gsu_fastgan.asm`.
 */
export function getFastStripGeometry(strip) {
  const y64Lo = strip * 4;
  const y64Hi = y64Lo + 3;
  const y32Lo = strip * 2;
  const y32Hi = y32Lo + 1;
  const y32InLo = Math.max(0, y32Lo - 1);
  const y32InHi = Math.min(31, y32Hi + 1);
  const rows32In = y32InHi - y32InLo + 1;

  // Exact SRAM layout matching gsu_fastgan.asm ($70:0000..$FFFF)
  const fbBytes = 16384; // $0400..$43FF (128x128 8bpp PLOT FB)
  const res16ProjBytes = 8192; // $4400..$63FF (16x16x32 post up_proj[3])
  const res16RawBytes = 8192; // $D000..$EFFF (persistent Stage 2 16x16x32)
  const s32InBytes = rows32In * 32 * 32; // $7000.. (3..4 KB)
  const s32WorkBytes = 2048 + 2048 + 768; // S32_OUT (2KB) + S32_MID (2KB) + S32_RGB12 (768B)
  const styleMiscBytes = 2560; // vars, STYLE_BUF (1KB), OUT_STYLE, PREV16/STRIP_IDX, BAYER

  const stripWorkBytes = s32InBytes + s32WorkBytes;
  const peakBytes = fbBytes + res16ProjBytes + res16RawBytes + stripWorkBytes + styleMiscBytes;

  return {
    strip,
    y64Lo,
    y64Hi,
    y32Lo,
    y32Hi,
    y32InLo,
    y32InHi,
    rows32In,
    mem: {
      fbBytes,
      res16Bytes: res16ProjBytes + res16RawBytes,
      stripWorkBytes,
      miscBytes: styleMiscBytes,
      peakBytes,
      sramTotalBytes: 65536,
    },
  };
}

/**
 * Prepare a two-phase Turbo GAN session:
 *  - Phase 0 (`V_CMD=0`): runs Stages 0..2 + instant `16x16` preview head.
 *  - Phase 1 (`V_CMD=1`): call `runStrip(0..15)` to emit 4x64 sharpening slices via 2x2 Pixel-Shuffle.
 */
export function prepareTurboCatSession(model, seedU16, coatId) {
  const { zU8, wI8, styles } = mapAndPrecomputeStyles(model, seedU16, coatId);
  const stageMaps = {
    s0: null, // 4x4x64
    s1: null, // 8x8x32
    s2: null, // 16x16x32
    s3: new Uint8Array(32 * 32 * model.ch[3]),
  };

  // Phase 0: Global Stages 0, 1, 2
  let x = model.const4x4U8.slice();
  for (let s = 0; s < 3; s++) {
    const res = 4 << s;
    if (s > 0) {
      const prevRes = res >> 1;
      x = pwApply(x, prevRes * prevRes, model.upProjs[s]);
      x = bilinear2xWindow(x, prevRes, model.ch[s], 0, prevRes, 0, res - 1);
    }
    for (let b = 0; b < model.stages[s].length; b++) {
      const { gainQ12, shiftQ5 } = styles[s][b];
      x = runBlockWindow(x, res, model.stages[s][b], gainQ12, shiftQ5, model, res, 0, 0, res - 1);
    }
    if (s === 0) stageMaps.s0 = x;
    if (s === 1) stageMaps.s1 = x;
    if (s === 2) stageMaps.s2 = x;
  }

  // Instant 16x16 Preview Head (runs BEFORE up_proj[3])
  const res16Raw = x;
  const zeroShift2 = new Int16Array(model.ch[2]);
  let p = rmsnormAda(
    res16Raw,
    16 * 16,
    model.ch[2],
    model.prevNormGammaQ12,
    zeroShift2,
    model.invsqrtLo,
    model.invsqrtHi
  );
  applySiluInPlace(p, model.siluLut);
  const rgb4 = pwApply(p, 16 * 16, model.toRgb16);
  const prev16Raw = new Uint8Array(16 * 16 * 3);
  for (let i = 0; i < 256; i++) {
    prev16Raw[i * 3] = rgb4[i * 4];
    prev16Raw[i * 3 + 1] = rgb4[i * 4 + 1];
    prev16Raw[i * 3 + 2] = rgb4[i * 4 + 2];
  }
  const prev16Idx = rgbToMode3Strip(prev16Raw, 16, 16, 0, model);

  // Lazy up_proj[3] executed on first strip (matches strip == 0 in gsu_fastgan.asm)
  let res16Proj = null;
  const zeroShift3 = new Int16Array(model.ch[3]);
  const mode3Idx = new Uint8Array(64 * 64);
  const rawRgb = new Uint8Array(64 * 64 * 3);

  function runStrip(strip) {
    if (!res16Proj) {
      res16Proj = pwApply(res16Raw, 16 * 16, model.upProjs[3]);
    }
    const g = getFastStripGeometry(strip);
    const x32In = bilinear2xWindow(res16Proj, 16, model.ch[3], 0, 16, g.y32InLo, g.y32InHi);
    const { gainQ12: g3, shiftQ5: s3 } = styles[3][0];
    const x32Out = runBlockWindow(
      x32In,
      32,
      model.stages[3][0],
      g3,
      s3,
      model,
      32,
      g.y32InLo,
      g.y32Lo,
      g.y32Hi
    );

    stageMaps.s3.set(x32Out, g.y32Lo * 32 * model.ch[3]);

    // Output head: out_norm -> SiLU -> to_rgb_ps (32->12) -> 2x2 Pixel-Shuffle
    let h = rmsnormAda(
      x32Out,
      2 * 32,
      model.ch[3],
      model.outNormGammaQ12,
      zeroShift3,
      model.invsqrtLo,
      model.invsqrtHi
    );
    applySiluInPlace(h, model.siluLut);
    const ps12 = pwApply(h, 2 * 32, model.toRgbPs);
    const rawStrip = unpackPs12Strip(ps12, 2, 32);
    const idxStrip = rgbToMode3Strip(rawStrip, 4, 64, g.y64Lo, model);

    mode3Idx.set(idxStrip, g.y64Lo * 64);
    rawRgb.set(rawStrip, g.y64Lo * 64 * 3);

    return {
      strip,
      y64Lo: g.y64Lo,
      y64Hi: g.y64Hi,
      idxStrip,
      rawStrip,
    };
  }

  return {
    seed: seedU16 & 0xffff,
    coatId,
    zU8,
    wI8,
    stageMaps,
    prev16Idx,
    prev16Raw,
    mode3Idx,
    rawRgb,
    runStrip,
  };
}

/** Run full two-phase + 16-slice Turbo GAN inference synchronously. */
export function inferFastStriped(model, seedU16, coatId) {
  const session = prepareTurboCatSession(model, seedU16, coatId);
  for (let strip = 0; strip < 16; strip++) {
    session.runStrip(strip);
  }
  return {
    seed: session.seed,
    coatId: session.coatId,
    zU8: session.zU8,
    wI8: session.wI8,
    stageMaps: session.stageMaps,
    prev16Idx: session.prev16Idx,
    prev16Raw: session.prev16Raw,
    mode3Idx: session.mode3Idx,
    rawRgb: session.rawRgb,
  };
}

// ---- Authentic 1993 SuperFX Beveled Retail HUD & Mode 3 Composer ----

/**
 * Decode SNES 4bpp HUD tiles from `./rom/out/hud_font.bin` (256 tiles x 32 bytes = 8,192 B).
 */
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
 * Compose full 256x224 SNES Mode 3 screen matching `rom/src/main.asm` + HDMA 16-color HUD:
 *   - State 0 (`MAP  `): empty viewport while global stages compute
 *   - State 1 (`PRV16`): full 16x16 coarse preview rendered as crisp 8x8 blocks in 128x128 viewport
 *   - State 2 (`SHARP`): top `stripsVisible` (0..16) slices rendered crisp 64x64 (2x2) over the
 *                        16x16 preview underneath, with a live glowing scanline sharpening cursor!
 *   - State 3 (`READY`): complete 64x64 Mode 3 portrait
 */
export function composeTurboMode3Screen(catSession, model, hudState, hudTiles, rgba32) {
  const catPal = model.paletteRgba;
  const hudPal = model.hudPaletteRgba;
  const bg = catPal[0];
  rgba32.fill(bg);

  const stCode = hudState.stateCode ?? 3; // 0=MAP, 1=PRV16, 2=SHARP, 3=READY
  const stripsVisible = Math.max(0, Math.min(16, hudState.stripsVisible ?? 16));
  const showPreview = Boolean(catSession && catSession.prev16Idx && stCode >= 1);
  const sharpRows64 = stCode >= 2 ? Math.min(64, stripsVisible * 4) : 0;

  // 1. Draw 16x16 coarse preview (8x8 blocks) across viewport when PRV16 or SHARP
  if (showPreview && sharpRows64 < 64) {
    const prev = catSession.prev16Idx;
    for (let py = 0; py < 16; py++) {
      const yScreenStart = 48 + py * 8;
      // Skip preview block rows already completely overwritten by sharpened slices
      if ((py + 1) * 4 <= sharpRows64) continue;
      for (let px = 0; px < 16; px++) {
        const col = catPal[prev[py * 16 + px]];
        const xScreenStart = 64 + px * 8;
        for (let dy = 0; dy < 8; dy++) {
          const dstOff = (yScreenStart + dy) * 256 + xScreenStart;
          rgba32[dstOff] = col;
          rgba32[dstOff + 1] = col;
          rgba32[dstOff + 2] = col;
          rgba32[dstOff + 3] = col;
          rgba32[dstOff + 4] = col;
          rgba32[dstOff + 5] = col;
          rgba32[dstOff + 6] = col;
          rgba32[dstOff + 7] = col;
        }
      }
    }
  }

  // 2. Overlay sharpened 64x64 slices (2x2 pixels) from top down
  if (catSession && catSession.mode3Idx && sharpRows64 > 0) {
    const fb = catSession.mode3Idx;
    for (let y = 0; y < sharpRows64; y++) {
      const srcRow = y * 64;
      const dstRow0 = (48 + y * 2) * 256 + 64;
      const dstRow1 = dstRow0 + 256;
      for (let x = 0; x < 64; x++) {
        const col = catPal[fb[srcRow + x]];
        const dx = x * 2;
        rgba32[dstRow0 + dx] = col;
        rgba32[dstRow0 + dx + 1] = col;
        rgba32[dstRow1 + dx] = col;
        rgba32[dstRow1 + dx + 1] = col;
      }
    }
  }

  // 3. Glowing sky-cyan / gold scanline sharpening cursor while sweeping slices
  if (stCode === 2 && stripsVisible < 16) {
    const scanY = 48 + stripsVisible * 8;
    const cyan = hudPal[10]; // #7EE7 sky-blue cyan
    const white = hudPal[1];
    const rowOff = scanY * 256 + 64;
    for (let x = 0; x < 128; x++) {
      rgba32[rowOff + x] = (x & 3) === 0 ? white : cyan;
    }
    if (scanY + 1 < 176) {
      const rowBelow = (scanY + 1) * 256 + 64;
      for (let x = 0; x < 128; x += 2) {
        rgba32[rowBelow + x] = hudPal[11]; // subtle cobalt glow underneath
      }
    }
  }

  if (!hudTiles || hudTiles.length < 252) return;

  // Helper: draw 4bpp tile using HDMA HUD palette on Header (rows 0..4) & Footer (rows 23..27),
  // and safe Cat CGRAM 0..3 inside Viewport zone (rows 5..22), matching main.asm HDMA!
  const drawTile = (tileIdx, col, row) => {
    const tile = hudTiles[tileIdx];
    if (!tile) return;
    const pal = row <= 4 || row >= 23 ? hudPal : catPal;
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

  // bank: 0 = white on slate (spaces -> tile 64), 1 = gold on slate (+64), 2 = silver on slate (+128)
  const drawStr = (str, col, row, bank = 0) => {
    const base = bank === 1 ? 64 : bank === 2 ? 128 : 0;
    for (let i = 0; i < str.length; i++) {
      const ch = str.charCodeAt(i);
      if (ch === 32) {
        drawTile(64, col + i, row); // solid slate panel fill
      } else {
        const code = (ch - 32) & 0x3f;
        drawTile(base + code, col + i, row);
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

  // ---- Header Panel (Rows 1..4) ----
  drawPanelTopBevel(1);

  // Row 2: [CAT] SUPER FX2 <> TURBO CAT GAN [FAST]
  drawTile(0xd6, 0, 2);
  drawTile(0xe7, 1, 2);
  drawTile(0x40, 2, 2);
  drawStr("SUPER FX2", 3, 2, 1);
  drawTile(0xdc, 12, 2);
  drawStr("TURBO CAT GAN", 13, 2, 1);
  drawTile(0x40, 26, 2);
  drawTile(0xf8, 27, 2);
  drawTile(0xf9, 28, 2);
  drawTile(0xfa, 29, 2);
  drawTile(0xfb, 30, 2);
  drawTile(0xd7, 31, 2);

  // Row 3: COAT:<name> | SEED:<00088>
  drawTile(0xd6, 0, 3);
  for (let c = 1; c <= 30; c++) drawTile(0x40, c, 3);
  drawTile(0xd7, 31, 3);
  drawStr("COAT:", 1, 3, 2);
  const coatStr = COAT_HUD_STRINGS[hudState.coatId] || COAT_HUD_STRINGS[0];
  drawStr(coatStr, 6, 3, 0);
  drawTile(0xdb, 18, 3);
  drawStr("SEED:", 20, 3, 2);
  const seedStr = String((hudState.seed ?? 88) & 0xffff).padStart(5, "0");
  drawStr(seedStr, 25, 3, 0);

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

  // Left Hardware Trim Rail (col 3, rows 9..18)
  drawTile(0xcc, 3, 9);
  for (let r = 10; r <= 17; r++) drawTile(0xcd, 3, r);
  drawTile(0xcf, 3, 18);

  // Right Live 8-LED Vertical Sharpening Meter (col 28, rows 9..18)
  drawTile(0xcc, 28, 9);
  const prog8 = stripsVisible >> 1; // 0..16 -> 0..8
  for (let i = 0; i < 8; i++) {
    let ledTile = 0xd0; // dim
    if (i < prog8) {
      ledTile = 0xd1; // gold lit
    } else if (i === prog8 && stCode !== 3) {
      ledTile = 0xd2; // active white pulse
    }
    drawTile(ledTile, 28, 10 + i);
  }
  drawTile(0xcf, 28, 18);

  // ---- Footer Command Dock (Rows 23..26) ----
  drawPanelTopBevel(23);

  // Row 24: [LED] STATE [########] XX.XS | [HOLD]/[AUTO]
  drawTile(0xd6, 0, 24);
  for (let c = 1; c <= 30; c++) drawTile(0x40, c, 24);
  drawTile(0xd7, 31, 24);

  drawTile(stCode === 3 ? 0xe8 : 0xe9, 1, 24);
  const stTag =
    stCode === 0 ? "MAP  " : stCode === 1 ? "PRV16" : stCode === 2 ? "SHARP" : "READY";
  drawStr(stTag, 2, 24, 1);

  // 8-segment beveled progress bar (cols 7..16)
  drawTile(0xea, 7, 24);
  for (let i = 0; i < 8; i++) {
    let segTile = 0xec; // empty
    if (i < prog8) {
      segTile = stCode === 3 ? 0xef : 0xed; // emerald READY vs warm gold streaming
    } else if (i === prog8 && stCode !== 3) {
      segTile = 0xee; // sky-blue active pulse
    }
    drawTile(segTile, 8 + i, 24);
  }
  drawTile(0xeb, 16, 24);

  const sec = Math.max(0, Math.min(99.9, hudState.elapsedSec ?? 5.2));
  const secInt = Math.round(sec * 10);
  const d10 = Math.floor(secInt / 100) % 10;
  const d1 = Math.floor(secInt / 10) % 10;
  const d0 = secInt % 10;
  drawStr(`${d10}${d1}.${d0}`, 18, 24, 0);
  drawStr("S", 22, 24, 2);

  drawTile(0xdb, 24, 24);

  if (hudState.autoMode) {
    drawTile(0xf0, 26, 24);
    drawTile(0xf1, 27, 24);
    drawTile(0xf2, 28, 24);
    drawTile(0xf3, 29, 24);
  } else {
    drawTile(0xf4, 26, 24);
    drawTile(0xf5, 27, 24);
    drawTile(0xf6, 28, 24);
    drawTile(0xf7, 29, 24);
  }

  // Row 25: Iconified Colored SNES Button Controls
  drawTile(0xd6, 0, 25);
  drawTile(0x40, 1, 25);
  drawTile(0xde, 2, 25); // [A]
  drawStr("NEW CAT ", 3, 25, 2);
  drawTile(0xe1, 11, 25); // [L]
  drawTile(0xe2, 12, 25); // [R]
  drawStr("COAT ", 13, 25, 2);
  drawTile(0xdd, 18, 25); // [D-PAD]
  drawStr("SEED ", 19, 25, 2);
  drawTile(0xe5, 24, 25); // [ST left]
  drawTile(0xe6, 25, 25); // [ST right]
  drawStr("AUTO", 26, 25, 2);
  drawTile(0x40, 30, 25);
  drawTile(0xd7, 31, 25);

  drawPanelBotBevel(26);
}
