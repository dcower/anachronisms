/**
 * Bit-exact pure-integer SNES SuperFX (GSU-2) StyleConvNeXt-R3GAN engine (`PCFX` v1).
 * Ports `snes-persian-gen/ml/ref_infer.py` and `snes-persian-gen/rom/src/main.asm` HUD
 * to browser/Node JS with zero floating-point math during inference.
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

// ---- Binary Parser (`PCFX` v1) ----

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

function buildPaletteRgba32(cgramPal) {
  const out = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    const [r, g, b] = bgr555ToRgb(cgramPal[i]);
    // Little-endian ABGR for ImageData Uint32Array
    out[i] = (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
  }
  return out;
}

export function parsePcfx(input) {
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
    bytes[3] !== 0x58
  ) {
    throw new Error("Invalid PCFX magic header");
  }

  const version = view.getUint16(4, true);
  const flags = view.getUint16(6, true);
  if (version !== 1) {
    throw new Error(`Unsupported PCFX version: ${version}`);
  }

  const zDim = bytes[8];
  const wDim = bytes[9];
  const mapLayers = bytes[10];
  const numClasses = bytes[11];
  const nStages = bytes[12];
  const truncPsiQ15 = view.getUint16(14, true);

  const ch = [bytes[16], bytes[17], bytes[18], bytes[19], bytes[20]];
  const mid = [bytes[21], bytes[22], bytes[23], bytes[24], bytes[25]];
  const blk = [bytes[26], bytes[27], bytes[28], bytes[29], bytes[30]];

  const lutOffset = view.getUint32(32, true);
  const weightsOffset = view.getUint32(36, true);
  const totalBytes = view.getUint32(40, true);
  if (totalBytes !== bytes.byteLength) {
    throw new Error(`PCFX length mismatch: header ${totalBytes} != ${bytes.byteLength}`);
  }

  // LUT section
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

  // Weights section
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
      const rPw1 = readPWLayer(view, bytes, o);
      o = rPw1.off;
      const rPw2 = readPWLayer(view, bytes, o);
      o = rPw2.off;

      stageBlocks.push({
        dwConv: rDw.layer,
        normGammaQ12,
        adaProj: rAda.layer,
        pw1: rPw1.layer,
        pw2: rPw2.layer,
      });
    }
    stages.push(stageBlocks);
  }

  const outNormGammaQ12 = new Int16Array(ch[4]);
  for (let i = 0; i < ch[4]; i++) {
    outNormGammaQ12[i] = view.getInt16(o + i * 2, true);
  }
  o += ch[4] * 2;

  const rRgb = readPWLayer(view, bytes, o);
  o = rRgb.off;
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
    truncPsiQ15,
    ch,
    mid,
    blk,
    rgb555Lut,
    cgramPal,
    paletteRgba: buildPaletteRgba32(cgramPal),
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
    outNormGammaQ12,
    toRgb: rRgb.layer,
    byteLength: bytes.byteLength,
  };
}

// ---- Exact Pure-Integer Primitives ----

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
    // Exact arithmetic right shift matching Python // (1 << preShift) for signed integers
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
            // All 3 horizontal taps are border pad = 128
            sumA += 384;
            sumAW += 128 * (wU8[wBase + kRow] + wU8[wBase + kRow + 1] + wU8[wBase + kRow + 2]);
          } else {
            const iRow = (gy - yInLo) * rowStride;
            // dx = -1
            const vL = ox > 0 ? xU8[iRow + (ox - 1) * c + ch] : 128;
            // dx = 0
            const vC = xU8[iRow + ox * c + ch];
            // dx = +1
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
    if (c === 16) {
      meanSq = sumSq >> 4;
    } else if (c === 32) {
      meanSq = sumSq >> 5;
    } else if (c === 64) {
      meanSq = sumSq >> 6;
    } else if (c === 48) {
      meanSq = ((sumSq >> 5) * 21845) >> 15;
    } else if (c === 96) {
      meanSq = ((sumSq >> 6) * 21845) >> 15;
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
    const xi1 = (xo & 1) === 0 ? (xi0 > 0 ? xi0 - 1 : 0) : xi0 + 1 < wSrc ? xi0 + 1 : wSrc - 1;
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
  h = pwApply(h, nPixels, blk.pw1);
  applySiluInPlace(h, model.siluLut);
  h = pwApply(h, nPixels, blk.pw2);

  const cropStart = (yOutLo - yInLo) * wFull * c;
  const out = new Uint8Array(nPixels * c);
  for (let i = 0; i < out.length; i++) {
    const y = xU8[cropStart + i] - 128 + (h[i] - 128);
    out[i] = clampI8(y) + 128;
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
 * Compute exact overlap strip-tiling bounds & SRAM footprint for strip 0..7.
 * Matches `snes-persian-gen/ml/SPEC.md` Section 3 bit-for-bit.
 */
export function getStripGeometry(strip) {
  const y64Lo = strip * 8;
  const y64Hi = y64Lo + 7;
  const y64InLo = Math.max(0, y64Lo - 1);
  const y64InHi = Math.min(63, y64Hi + 1);

  const y32OutLo = Math.max(0, (y64InLo - 1) >> 1);
  const y32OutHi = Math.min(31, (y64InHi + 1) >> 1);
  const y32InLo = Math.max(0, y32OutLo - 1);
  const y32InHi = Math.min(31, y32OutHi + 1);

  const rows64In = y64InHi - y64InLo + 1;
  const rows32Out = y32OutHi - y32OutLo + 1;
  const rows32In = y32InHi - y32InLo + 1;

  // Exact SRAM regions (bytes)
  const fbBytes = 16384; // 128x128 8bpp framebuffer
  const res16Bytes = 16 * 16 * 32; // 8,192 B resident 16x16x32
  const st3InBytes = rows32In * 32 * 32; // 7-8 KB
  const st3OutBytes = rows32Out * 32 * 32; // 5-6 KB
  const st4InBytes = rows64In * 64 * 16; // 9-10 KB
  const st4OutBytes = 8 * 64 * 16; // 8,192 B (reused with st3 in GSU-2; live working set <= 46 KB)
  const miscBytes = 3584; // vars, precomputed style gains/shifts, 192 B PW scratch

  // Working peak during Stage 4 dw3x3 + output: FB + res16 + st4In + st4Out + misc
  // Working peak during Stage 3 dw3x3: FB + res16 + st3In + st3Out + misc
  const peakStage3Bytes = fbBytes + res16Bytes + st3InBytes + st3OutBytes + miscBytes;
  const peakStage4Bytes = fbBytes + res16Bytes + st4InBytes + st4OutBytes + miscBytes;
  const peakBytes = Math.max(peakStage3Bytes, peakStage4Bytes);

  return {
    strip,
    y64Lo,
    y64Hi,
    y64InLo,
    y64InHi,
    rows64In,
    y32OutLo,
    y32OutHi,
    rows32Out,
    y32InLo,
    y32InHi,
    rows32In,
    mem: {
      fbBytes,
      res16Bytes,
      st3Bytes: st3InBytes + st3OutBytes,
      st4InBytes,
      st4OutBytes,
      miscBytes,
      peakBytes,
      sramTotalBytes: 65536,
    },
  };
}

/**
 * Prepare a streaming cat generation session:
 *  - Runs global stages 0 (4x4), 1 (8x8), 2 (16x16) and up_proj[3] (16x16x32) once.
 *  - Call `runStrip(0..7)` incrementally to stream 8-row strips bit-identically to SuperFX.
 */
export function prepareCatSession(model, seedU16, coatId) {
  const { zU8, wI8, styles } = mapAndPrecomputeStyles(model, seedU16, coatId);
  const stageMaps = {
    s0: null, // 4x4x96
    s1: null, // 8x8x64
    s2: null, // 16x16x48
    s3: new Uint8Array(32 * 32 * model.ch[3]), // filled progressively by strips
    s4: new Uint8Array(64 * 64 * model.ch[4]),
  };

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

  // Resident 16x16x32 buffer (8 KB in SRAM)
  const res16U8 = pwApply(x, 16 * 16, model.upProjs[3]);
  const zeroShift = new Int16Array(model.ch[4]);

  const mode3Idx = new Uint8Array(64 * 64);
  const rawRgb = new Uint8Array(64 * 64 * 3);

  function runStrip(strip) {
    const g = getStripGeometry(strip);

    // Stage 3 (32x32)
    const x32In = bilinear2xWindow(res16U8, 16, model.ch[3], 0, 16, g.y32InLo, g.y32InHi);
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
      g.y32OutLo,
      g.y32OutHi
    );

    // Save non-overlapping Stage 3 rows for live feature-map visualization
    const y32VisLo = strip * 4;
    const y32VisHi = y32VisLo + 3;
    const ch3 = model.ch[3];
    for (let y = y32VisLo; y <= y32VisHi; y++) {
      const srcOff = (y - g.y32OutLo) * 32 * ch3;
      const dstOff = y * 32 * ch3;
      stageMaps.s3.set(x32Out.subarray(srcOff, srcOff + 32 * ch3), dstOff);
    }

    const x32Proj = pwApply(x32Out, g.rows32Out * 32, model.upProjs[4]);

    // Stage 4 (64x64)
    const x64In = bilinear2xWindow(x32Proj, 32, model.ch[4], g.y32OutLo, 32, g.y64InLo, g.y64InHi);
    const { gainQ12: g4, shiftQ5: s4 } = styles[4][0];
    const x64Out = runBlockWindow(
      x64In,
      64,
      model.stages[4][0],
      g4,
      s4,
      model,
      64,
      g.y64InLo,
      g.y64Lo,
      g.y64Hi
    );
    stageMaps.s4.set(x64Out, g.y64Lo * 64 * model.ch[4]);

    // Output head -> 4x4 Bayer -> RGB555_LUT
    const nOutPx = 8 * 64;
    let h = rmsnormAda(
      x64Out,
      nOutPx,
      model.ch[4],
      model.outNormGammaQ12,
      zeroShift,
      model.invsqrtLo,
      model.invsqrtHi
    );
    applySiluInPlace(h, model.siluLut);
    const rgb4 = pwApply(h, nOutPx, model.toRgb);

    const rawStrip = new Uint8Array(nOutPx * 3);
    for (let i = 0; i < nOutPx; i++) {
      rawStrip[i * 3] = rgb4[i * 4];
      rawStrip[i * 3 + 1] = rgb4[i * 4 + 1];
      rawStrip[i * 3 + 2] = rgb4[i * 4 + 2];
    }

    const idxStrip = rgbToMode3Strip(rawStrip, 8, 64, g.y64Lo, model);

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
    mode3Idx,
    rawRgb,
    runStrip,
  };
}

/** Run full 8-strip inference synchronously (bit-exact with `ref_infer.py`). */
export function inferStriped(model, seedU16, coatId) {
  const session = prepareCatSession(model, seedU16, coatId);
  for (let strip = 0; strip < 8; strip++) {
    session.runStrip(strip);
  }
  return {
    seed: session.seed,
    coatId: session.coatId,
    mode3Idx: session.mode3Idx,
    rawRgb: session.rawRgb,
    stageMaps: session.stageMaps,
    zU8: session.zU8,
    wI8: session.wI8,
  };
}

// ---- Authentic SNES Mode 3 HUD Font & Screen Composer ----

/**
 * Decode SNES 4bpp HUD tiles from `./rom/out/hud_font.bin` (140 tiles x 32 bytes = 4,480 B).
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
 * Compose full authentic 256x224 SNES Mode 3 screen matching `rom/src/main.asm`
 * (centered 2x 128x128 cat viewport at cols 8..23, rows 6..21 + BG2 4bpp HUD).
 */
export function composeMode3Screen(mode3Idx, model, hudState, hudTiles, rgba32) {
  const pal = model.paletteRgba;
  const bg = pal[0];
  rgba32.fill(bg);

  const stripsVisible = hudState.stripsVisible ?? 8;
  const visRows = Math.min(64, Math.max(0, stripsVisible * 8));

  // Blit BG1 2x-scaled 64x64 cat centered at (64, 48) -> 128x128
  if (mode3Idx && visRows > 0) {
    for (let y = 0; y < visRows; y++) {
      const srcRow = y * 64;
      const dstRow0 = (48 + y * 2) * 256 + 64;
      const dstRow1 = dstRow0 + 256;
      for (let x = 0; x < 64; x++) {
        const col = pal[mode3Idx[srcRow + x]];
        const dx = x * 2;
        rgba32[dstRow0 + dx] = col;
        rgba32[dstRow0 + dx + 1] = col;
        rgba32[dstRow1 + dx] = col;
        rgba32[dstRow1 + dx + 1] = col;
      }
    }
  }

  // Subtle active scanline cursor while streaming on SuperFX pace
  if (hudState.stateCode === 1 && stripsVisible < 8) {
    const scanY = 48 + stripsVisible * 16;
    const gold = pal[2];
    const rowOff = scanY * 256 + 64;
    for (let x = 0; x < 128; x += 2) {
      rgba32[rowOff + x] = gold;
    }
  }

  if (!hudTiles || hudTiles.length < 140) return;

  const drawTile = (tileIdx, col, row) => {
    const tile = hudTiles[tileIdx];
    if (!tile) return;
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

  const drawStr = (str, col, row, gold = false) => {
    const base = gold ? 64 : 0;
    for (let i = 0; i < str.length; i++) {
      const code = (str.charCodeAt(i) - 0x20) & 0x3f;
      drawTile(base + code, col + i, row);
    }
  };

  // Row 2: Cat emblem + gold banner + cat emblem
  drawTile(139, 1, 2);
  drawStr("SUPER FX2  PERSIAN CAT GEN", 3, 2, true);
  drawTile(139, 30, 2);

  // Row 3: COAT:<name> SEED:<00000>
  drawStr("COAT:", 2, 3, true);
  const coatStr = COAT_HUD_STRINGS[hudState.coatId] || COAT_HUD_STRINGS[0];
  drawStr(coatStr, 7, 3, false);
  drawStr("SEED:", 20, 3, true);
  const seedStr = String((hudState.seed ?? 1) & 0xffff).padStart(5, "0");
  drawStr(seedStr, 25, 3, false);

  // Viewport frame (rows 5..22, cols 7..24)
  drawTile(132, 7, 5); // top-left corner
  for (let c = 8; c <= 23; c++) drawTile(128, c, 5);
  drawTile(133, 24, 5); // top-right corner

  drawTile(134, 7, 22); // bottom-left corner
  for (let c = 8; c <= 23; c++) drawTile(129, c, 22);
  drawTile(135, 24, 22); // bottom-right corner

  for (let r = 6; r <= 21; r++) {
    drawTile(130, 7, r);
    drawTile(131, 24, r);
  }

  // Left side hardware specs (cols 2..5)
  drawStr("GSU2", 2, 9, true);
  drawStr("21MH", 2, 11, false);
  drawStr(" M3 ", 2, 13, true);
  drawStr("256C", 2, 15, false);

  // Right side architecture specs (cols 26..29)
  drawStr("RGAN", 26, 9, true);
  drawStr("INT8", 26, 11, false);
  drawStr("64PX", 26, 13, true);
  drawStr("1993", 26, 15, false);

  // Row 24: Status tag, 8-segment strip progress bar, elapsed seconds, HOLD/AUTO
  const stCode = hudState.stateCode ?? 2; // 0=MAP, 1=GEN, 2=READY
  const stTag = stCode === 0 ? "MAP  " : stCode === 1 ? "GEN  " : "READY";
  drawStr(stTag, 2, 24, true);

  for (let i = 0; i < 8; i++) {
    let tile = 136; // empty
    if (i < stripsVisible) {
      tile = 137; // gold filled
    } else if (i === stripsVisible && stCode !== 2) {
      tile = 138; // active white
    }
    drawTile(tile, 8 + i, 24);
  }

  const sec = Math.max(0, Math.min(99.9, hudState.elapsedSec ?? 17.4));
  const secStr = sec.toFixed(1).padStart(4, " ");
  drawStr(secStr, 18, 24, false);
  drawStr("S", 22, 24, true);

  if (hudState.autoMode) {
    drawStr("AUTO", 26, 24, true);
  } else {
    drawStr("HOLD", 26, 24, false);
  }

  // Row 25: Controls legend
  drawStr("A:NEW L/R:COAT </>:SD ST:AUTO", 1, 25, true);
}
