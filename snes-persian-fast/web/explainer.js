/**
 * Interactive Visual Explainers for SNES SuperFX Turbo Persian Cats (`snes-persian-fast`):
 *  1. Interactive Depthwise-Separable Conv Visualizer & MAC Cost Calculator
 *  2. Two-Stage Live Synthesis Strip (4x4 -> 8x8 -> 16x16 Preview @ 1.28s -> 32x32 -> 64x64 @ 5.24s)
 *  3. Interactive 16-Slice Sharpening & 64 KB Single-Bank SRAM Explorer
 */

import { getFastStripGeometry } from "./fastgan.js";

const RES_OPTIONS = [4, 8, 16, 32, 64];
const CH_OPTIONS = [16, 32, 48, 64];

const STAGE_PRESETS = {
  s0: { resIdx: 0, chIdx: 3 }, // 4x4, 64 ch
  s1: { resIdx: 1, chIdx: 1 }, // 8x8, 32 ch
  s2: { resIdx: 2, chIdx: 1 }, // 16x16, 32 ch
  s3: { resIdx: 3, chIdx: 1 }, // 32x32, 32 ch
};

function fmtMacs(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(2) + "M MACs";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "K MACs";
  return n + " MACs";
}

function downsampleCatGuide(rawRgb, res) {
  const lum = new Float32Array(res * res);
  const warm = new Float32Array(res * res);
  const step = 64 / res;
  const area = step * step;
  for (let y = 0; y < res; y++) {
    for (let x = 0; x < res; x++) {
      let sL = 0;
      let sW = 0;
      const y0 = y * step;
      const x0 = x * step;
      for (let dy = 0; dy < step; dy++) {
        for (let dx = 0; dx < step; dx++) {
          const p = ((y0 + dy) * 64 + (x0 + dx)) * 3;
          const r = rawRgb[p];
          const g = rawRgb[p + 1];
          const b = rawRgb[p + 2];
          sL += 0.299 * r + 0.587 * g + 0.114 * b;
          sW += r - b;
        }
      }
      lum[y * res + x] = sL / area;
      warm[y * res + x] = sW / area;
    }
  }
  return { lum, warm };
}

function renderFeatureMapCanvas(canvas, tensorU8, res, ch, rawRgb) {
  if (!canvas || !tensorU8) return;
  const ctx = canvas.getContext("2d", { alpha: false });
  const n = res * res;

  const mean = new Float32Array(ch);
  for (let p = 0; p < n; p++) {
    const base = p * ch;
    for (let c = 0; c < ch; c++) mean[c] += tensorU8[base + c] - 128;
  }
  for (let c = 0; c < ch; c++) mean[c] /= n;

  const X = new Float32Array(n * ch);
  const energy = new Float32Array(n);
  let eMin = Infinity;
  let eMax = -Infinity;
  for (let p = 0; p < n; p++) {
    const base = p * ch;
    let sq = 0;
    for (let c = 0; c < ch; c++) {
      const v = tensorU8[base + c] - 128 - mean[c];
      X[base + c] = v;
      sq += v * v;
    }
    const rms = Math.sqrt(sq / ch);
    energy[p] = rms;
    if (rms < eMin) eMin = rms;
    if (rms > eMax) eMax = rms;
  }

  const comps = [];
  const Xwork = X.slice();
  const vec = new Float32Array(ch);
  const proj = new Float32Array(n);

  for (let comp = 0; comp < 3; comp++) {
    for (let c = 0; c < ch; c++) vec[c] = Math.sin((c + 1) * (comp + 1.7) * 1.31);
    for (let iter = 0; iter < 8; iter++) {
      let pNorm = 0;
      for (let p = 0; p < n; p++) {
        const base = p * ch;
        let s = 0;
        for (let c = 0; c < ch; c++) s += Xwork[base + c] * vec[c];
        proj[p] = s;
        pNorm += s * s;
      }
      if (pNorm < 1e-8) break;
      vec.fill(0);
      for (let p = 0; p < n; p++) {
        const base = p * ch;
        const pv = proj[p];
        for (let c = 0; c < ch; c++) vec[c] += Xwork[base + c] * pv;
      }
      let vNorm = 0;
      for (let c = 0; c < ch; c++) vNorm += vec[c] * vec[c];
      vNorm = Math.sqrt(vNorm) || 1;
      for (let c = 0; c < ch; c++) vec[c] /= vNorm;
    }
    const scores = new Float32Array(n);
    for (let p = 0; p < n; p++) {
      const base = p * ch;
      let s = 0;
      for (let c = 0; c < ch; c++) s += Xwork[base + c] * vec[c];
      scores[p] = s;
      for (let c = 0; c < ch; c++) Xwork[base + c] -= s * vec[c];
    }
    comps.push(scores);
  }

  const { lum, warm } = downsampleCatGuide(rawRgb, res);
  let meanLum = 0;
  let meanWarm = 0;
  for (let p = 0; p < n; p++) {
    meanLum += lum[p];
    meanWarm += warm[p];
  }
  meanLum /= n;
  meanWarm /= n;

  let dot0 = 0;
  let dot1 = 0;
  for (let p = 0; p < n; p++) {
    dot0 += comps[0][p] * (lum[p] - meanLum);
    dot1 += comps[1][p] * (warm[p] - meanWarm);
  }
  if (dot0 < 0) for (let p = 0; p < n; p++) comps[0][p] = -comps[0][p];
  if (dot1 < 0) for (let p = 0; p < n; p++) comps[1][p] = -comps[1][p];

  const normComp = comps.map((arr) => {
    let sq = 0;
    for (let p = 0; p < n; p++) sq += arr[p] * arr[p];
    const sd = Math.sqrt(sq / n) || 1;
    const out = new Float32Array(n);
    for (let p = 0; p < n; p++) out[p] = Math.max(-1, Math.min(1, arr[p] / (2.1 * sd)));
    return out;
  });

  const img = ctx.createImageData(res, res);
  const data = img.data;
  const eSpan = eMax - eMin || 1;

  for (let p = 0; p < n; p++) {
    const a0 = normComp[0][p];
    const a1 = normComp[1][p];
    const a2 = normComp[2][p];
    const en = (energy[p] - eMin) / eSpan;
    const baseL = 0.44 + 0.34 * a0 + 0.14 * (en - 0.5);
    const r = Math.max(0, Math.min(255, Math.round((baseL + 0.17 * a1 + 0.06 * a2 + 0.06) * 255)));
    const g = Math.max(0, Math.min(255, Math.round((baseL + 0.05 * a1 - 0.03 * a2 + 0.01) * 255)));
    const b = Math.max(0, Math.min(255, Math.round((baseL - 0.15 * a1 + 0.1 * a2 - 0.03) * 255)));
    const i4 = p * 4;
    data[i4] = r;
    data[i4 + 1] = g;
    data[i4 + 2] = b;
    data[i4 + 3] = 255;
  }

  const off = document.createElement("canvas");
  off.width = res;
  off.height = res;
  off.getContext("2d").putImageData(img, 0, 0);

  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, canvas.width, canvas.height);
}

export function createTurboExplainer() {
  const el = {
    // MAC calculator
    convStd: document.getElementById("exp-conv-std"),
    convDs: document.getElementById("exp-conv-ds"),
    resSlider: document.getElementById("mac-res-slider"),
    chSlider: document.getElementById("mac-ch-slider"),
    resVal: document.getElementById("mac-res-val"),
    chVal: document.getElementById("mac-ch-val"),
    stdFormula: document.getElementById("mac-std-formula"),
    dsFormula: document.getElementById("mac-ds-formula"),
    stdCount: document.getElementById("mac-std-count"),
    dsCount: document.getElementById("mac-ds-count"),
    stdBar: document.getElementById("mac-std-bar"),
    dsBar: document.getElementById("mac-ds-bar"),
    ratioVal: document.getElementById("mac-ratio"),
    timeSaveVal: document.getElementById("mac-time-save"),
    presetBtns: Array.from(document.querySelectorAll("[data-mac-preset]")),

    // Live growth strip
    zBars: document.getElementById("exp-z-bars"),
    stage0: document.getElementById("exp-stage-0"),
    stage1: document.getElementById("exp-stage-1"),
    stagePrev16: document.getElementById("exp-stage-prev16"),
    stage3: document.getElementById("exp-stage-3"),
    stage4: document.getElementById("exp-stage-4"),

    // 16-slice SRAM explorer
    stripCanvas: document.getElementById("exp-strip-canvas"),
    stripPills: document.getElementById("exp-strip-pills"),
    stripPlay: document.getElementById("exp-strip-play"),
    stripRange: document.getElementById("exp-strip-range"),
    sramBar: document.getElementById("exp-sram-bar"),
    sramReadout: document.getElementById("exp-sram-readout"),
    stripDetail: document.getElementById("exp-strip-detail"),
  };

  const st = {
    model: null,
    cat: null,
    resIdx: 3, // 32x32
    chIdx: 1, // 32 ch
    activeStrip: 5,
    stripPlaying: false,
    stripTimer: null,
    animPhase: 0,
  };

  // ---- 1. Depthwise-Separable Conv Visualizer & MAC Cost Calculator ----

  function drawConvVisualizers() {
    const res = RES_OPTIONS[st.resIdx];
    const ch = CH_OPTIONS[st.chIdx];
    const layersShown = Math.min(5, Math.max(3, Math.round(ch / 12)));

    // Standard 3x3 Conv Diagram
    if (el.convStd) {
      const ctx = el.convStd.getContext("2d");
      const w = el.convStd.width;
      const h = el.convStd.height;
      ctx.fillStyle = "#080b12";
      ctx.fillRect(0, 0, w, h);

      // Draw stacked 3x3xC dense filter blocks (one dense cube per output channel)
      const colors = ["#94a3b8", "#8b80f9", "#f2c14e", "#38bdf8", "#34d399"];
      for (let out = 0; out < layersShown; out++) {
        const ox = 22 + out * 44;
        const oy = 32;
        // Depth stack (C_in layers coupled into every single output channel)
        for (let d = layersShown - 1; d >= 0; d--) {
          const dx = ox + d * 4;
          const dy = oy + d * 5;
          ctx.fillStyle = "rgba(148, 163, 184, 0.14)";
          ctx.strokeStyle = d === 0 ? colors[out % colors.length] : "rgba(148, 163, 184, 0.35)";
          ctx.lineWidth = d === 0 ? 1.5 : 1;
          ctx.fillRect(dx, dy, 24, 24);
          ctx.strokeRect(dx, dy, 24, 24);
          // 3x3 internal grid on front face
          if (d === 0) {
            ctx.strokeStyle = "rgba(255,255,255,0.22)";
            ctx.lineWidth = 0.7;
            ctx.beginPath();
            ctx.moveTo(dx + 8, dy); ctx.lineTo(dx + 8, dy + 24);
            ctx.moveTo(dx + 16, dy); ctx.lineTo(dx + 16, dy + 24);
            ctx.moveTo(dx, dy + 8); ctx.lineTo(dx + 24, dy + 8);
            ctx.moveTo(dx, dy + 16); ctx.lineTo(dx + 24, dy + 16);
            ctx.stroke();
          }
        }
      }

      ctx.fillStyle = "#98a2b3";
      ctx.font = "10px ui-monospace, monospace";
      ctx.fillText(`${ch} dense 3×3×${ch} cubes`, 14, 108);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillText(`Weights: ${(9 * ch * ch).toLocaleString()} B`, 14, 126);
      ctx.fillStyle = "#f87171";
      ctx.fillText(`Per pixel: ${(9 * ch * ch).toLocaleString()} MACs`, 14, 144);
    }

    // Depthwise 3x3 + Pointwise 1x1 Diagram
    if (el.convDs) {
      const ctx = el.convDs.getContext("2d");
      const w = el.convDs.width;
      const h = el.convDs.height;
      ctx.fillStyle = "#080b12";
      ctx.fillRect(0, 0, w, h);

      const colors = ["#38bdf8", "#34d399", "#f2c14e", "#a78bfa", "#fb923c"];

      // Left half: single-channel 3x3 depthwise slices (no cross-channel coupling)
      for (let c = 0; c < layersShown; c++) {
        const x = 18 + c * 9;
        const y = 26 + c * 7;
        ctx.fillStyle = "rgba(56, 189, 248, 0.14)";
        ctx.strokeStyle = colors[c % colors.length];
        ctx.lineWidth = 1.4;
        ctx.fillRect(x, y, 26, 26);
        ctx.strokeRect(x, y, 26, 26);
        if (c === layersShown - 1) {
          ctx.strokeStyle = "rgba(255,255,255,0.25)";
          ctx.lineWidth = 0.7;
          ctx.beginPath();
          ctx.moveTo(x + 8.6, y); ctx.lineTo(x + 8.6, y + 26);
          ctx.moveTo(x + 17.3, y); ctx.lineTo(x + 17.3, y + 26);
          ctx.moveTo(x, y + 8.6); ctx.lineTo(x + 26, y + 8.6);
          ctx.moveTo(x, y + 17.3); ctx.lineTo(x + 26, y + 17.3);
          ctx.stroke();
        }
      }

      // Arrow ->
      ctx.strokeStyle = "#f2c14e";
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(100, 52);
      ctx.lineTo(126, 52);
      ctx.lineTo(120, 47);
      ctx.moveTo(126, 52);
      ctx.lineTo(120, 57);
      ctx.stroke();

      // Right half: 1x1 pointwise sticks (4-channel unrolled UMULT!)
      for (let out = 0; out < layersShown; out++) {
        const x = 142 + out * 20;
        const y = 28;
        ctx.fillStyle = "rgba(52, 211, 153, 0.16)";
        ctx.strokeStyle = "#34d399";
        ctx.lineWidth = 1.3;
        ctx.fillRect(x, y, 10, 46);
        ctx.strokeRect(x, y, 10, 46);
        for (let k = 1; k < 4; k++) {
          ctx.strokeStyle = "rgba(52, 211, 153, 0.35)";
          ctx.beginPath();
          ctx.moveTo(x, y + k * 11.5);
          ctx.lineTo(x + 10, y + k * 11.5);
          ctx.stroke();
        }
      }

      const dwMacs = 9 * ch;
      const pwMacs = ch * ch;
      ctx.fillStyle = "#7dd3fc";
      ctx.font = "10px ui-monospace, monospace";
      ctx.fillText(`DW 3×3: ${dwMacs} + PW 1×1: ${pwMacs}`, 14, 108);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillText(`Weights: ${(dwMacs + pwMacs).toLocaleString()} B`, 14, 126);
      ctx.fillStyle = "#34d399";
      ctx.fillText(`Per pixel: ${(dwMacs + pwMacs).toLocaleString()} MACs`, 14, 144);
    }

    const nPix = res * res;
    const stdTotal = nPix * 9 * ch * ch;
    const dsTotal = nPix * (9 * ch + ch * ch);
    const ratio = stdTotal / dsTotal;
    // Calibrated GSU-2 effective rate (~0.90M MACs/sec incl. norm + requant + DRAM)
    const stdSec = stdTotal / 900000;
    const dsSec = dsTotal / 900000;

    if (el.resVal) el.resVal.textContent = `${res} × ${res}`;
    if (el.chVal) el.chVal.textContent = `${ch} ch`;
    if (el.stdFormula) el.stdFormula.textContent = `9×${ch}×${ch}`;
    if (el.dsFormula) el.dsFormula.textContent = `9×${ch} + ${ch}×${ch}`;
    if (el.stdCount) el.stdCount.textContent = fmtMacs(stdTotal);
    if (el.dsCount) el.dsCount.textContent = fmtMacs(dsTotal);
    if (el.stdBar) el.stdBar.style.width = "100%";
    if (el.dsBar) el.dsBar.style.width = Math.max(6, Math.round((dsTotal / stdTotal) * 100)) + "%";
    if (el.ratioVal) el.ratioVal.textContent = `${ratio.toFixed(1)}× fewer MACs`;
    if (el.timeSaveVal) {
      el.timeSaveVal.textContent =
        stdSec < 0.05
          ? `${(stdSec * 1000).toFixed(0)}ms → ${(dsSec * 1000).toFixed(0)}ms`
          : `${stdSec.toFixed(2)}s → ${dsSec.toFixed(2)}s`;
    }

    el.presetBtns.forEach((b) => {
      const p = STAGE_PRESETS[b.dataset.macPreset];
      b.classList.toggle("active", Boolean(p && p.resIdx === st.resIdx && p.chIdx === st.chIdx));
    });
  }

  // ---- 2. Live Two-Stage Progressive Growth Strip ----

  function renderZVector() {
    if (!el.zBars || !st.cat) return;
    const z = st.cat.zU8;
    el.zBars.innerHTML = "";
    for (let i = 0; i < z.length; i++) {
      const signed = z[i] - 128;
      const norm = Math.max(-1, Math.min(1, signed / 96));
      const bar = document.createElement("span");
      bar.className = "z-bar" + (norm >= 0 ? " pos" : " neg");
      bar.style.height = `${Math.max(12, Math.round(Math.abs(norm) * 100))}%`;
      bar.title = `z[${i}] = ${signed >= 0 ? "+" : ""}${signed}`;
      el.zBars.appendChild(bar);
    }
  }

  function drawMode3ToCanvas(canvas, idxArr, res) {
    if (!canvas || !idxArr || !st.model) return;
    const ctx = canvas.getContext("2d", { alpha: false });
    const off = document.createElement("canvas");
    off.width = res;
    off.height = res;
    const oCtx = off.getContext("2d");
    const img = oCtx.createImageData(res, res);
    const u32 = new Uint32Array(img.data.buffer);
    const pal = st.model.paletteRgba;
    for (let i = 0; i < res * res; i++) u32[i] = pal[idxArr[i]];
    oCtx.putImageData(img, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(off, 0, 0, canvas.width, canvas.height);
  }

  function renderGrowthStrip() {
    if (!st.cat || !st.model) return;
    const { stageMaps, prev16Idx, mode3Idx, rawRgb } = st.cat;
    const ch = st.model.ch;

    renderFeatureMapCanvas(el.stage0, stageMaps.s0, 4, ch[0], rawRgb);
    renderFeatureMapCanvas(el.stage1, stageMaps.s1, 8, ch[1], rawRgb);
    drawMode3ToCanvas(el.stagePrev16, prev16Idx, 16);
    renderFeatureMapCanvas(el.stage3, stageMaps.s3, 32, ch[3], rawRgb);
    drawMode3ToCanvas(el.stage4, mode3Idx, 64);
  }

  // ---- 3. 16-Slice Sharpening & 64 KB SRAM Explorer ----

  function buildStripPills() {
    if (!el.stripPills) return;
    el.stripPills.innerHTML = "";
    for (let s = 0; s < 16; s++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "strip-pill" + (s === st.activeStrip ? " active" : "");
      btn.textContent = String(s + 1);
      btn.setAttribute("aria-label", `Inspect sharpening slice ${s + 1} of 16`);
      btn.addEventListener("click", () => {
        stopStripPlay();
        setActiveStrip(s);
      });
      el.stripPills.appendChild(btn);
    }
  }

  function renderStripExplorer() {
    if (!st.cat || !st.model || !el.stripCanvas) return;
    const g = getFastStripGeometry(st.activeStrip);
    const ctx = el.stripCanvas.getContext("2d", { alpha: false });
    const cw = el.stripCanvas.width; // 256
    const ch = el.stripCanvas.height; // 256
    const scale64 = cw / 64; // 4 px per 64x64 pixel
    const pal = st.model.paletteRgba;

    // 1. Base: 16x16 coarse preview across entire canvas
    const offPrev = document.createElement("canvas");
    offPrev.width = 16;
    offPrev.height = 16;
    const pCtx = offPrev.getContext("2d");
    const pImg = pCtx.createImageData(16, 16);
    const pU32 = new Uint32Array(pImg.data.buffer);
    for (let i = 0; i < 256; i++) pU32[i] = pal[st.cat.prev16Idx[i]];
    pCtx.putImageData(pImg, 0, 0);

    // 2. Final 64x64 portrait offscreen
    const offFinal = document.createElement("canvas");
    offFinal.width = 64;
    offFinal.height = 64;
    const fCtx = offFinal.getContext("2d");
    const fImg = fCtx.createImageData(64, 64);
    const fU32 = new Uint32Array(fImg.data.buffer);
    for (let i = 0; i < 4096; i++) fU32[i] = pal[st.cat.mode3Idx[i]];
    fCtx.putImageData(fImg, 0, 0);

    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(offPrev, 0, 0, cw, ch);

    // Draw sharpened rows up through the active slice (0..y64Hi)
    const sharpPxH = (g.y64Hi + 1) * scale64;
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, cw, sharpPxH);
    ctx.clip();
    ctx.drawImage(offFinal, 0, 0, cw, ch);
    ctx.restore();

    // Subtle horizontal slice grid lines (16 slices)
    ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
    ctx.lineWidth = 1;
    for (let s = 1; s < 16; s++) {
      const yLine = s * 4 * scale64 + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, yLine);
      ctx.lineTo(cw, yLine);
      ctx.stroke();
    }

    // Highlight +/-1 row at 32x32 resolution (each 32x32 row = 2 rows in 64x64 = 8 canvas px)
    const haloTop64 = g.y32InLo * 2;
    const haloBot64 = g.y32InHi * 2 + 1;
    if (haloTop64 < g.y64Lo) {
      ctx.fillStyle = "rgba(56, 189, 248, 0.32)";
      ctx.fillRect(0, haloTop64 * scale64, cw, (g.y64Lo - haloTop64) * scale64);
    }
    if (haloBot64 > g.y64Hi) {
      ctx.fillStyle = "rgba(56, 189, 248, 0.32)";
      ctx.fillRect(0, (g.y64Hi + 1) * scale64, cw, (haloBot64 - g.y64Hi) * scale64);
    }

    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(
      1,
      haloTop64 * scale64 + 0.5,
      cw - 2,
      (haloBot64 - haloTop64 + 1) * scale64 - 1
    );
    ctx.restore();

    // Crisp gold highlight around the 4 active 64x64 output rows
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 2;
    ctx.strokeRect(1, g.y64Lo * scale64 + 1, cw - 2, 4 * scale64 - 2);

    if (el.stripPills) {
      el.stripPills.querySelectorAll(".strip-pill").forEach((p, idx) => {
        p.classList.toggle("active", idx === st.activeStrip);
      });
    }
    if (el.stripRange) el.stripRange.value = String(st.activeStrip);

    // Live 64 KB SRAM breakdown
    if (el.sramBar) {
      const { fbBytes, res16Bytes, stripWorkBytes, miscBytes, peakBytes, sramTotalBytes } = g.mem;
      const pct = (b) => ((b / sramTotalBytes) * 100).toFixed(2) + "%";
      el.sramBar.innerHTML = `
        <div class="sram-seg seg-fb" style="width:${pct(fbBytes)}" title="Mode 3 FB: 16 KB"></div>
        <div class="sram-seg seg-res" style="width:${pct(res16Bytes)}" title="16x16 Raw + Proj Maps: 16 KB"></div>
        <div class="sram-seg seg-strip" style="width:${pct(stripWorkBytes)}" title="32x32 Slice + Halo: ${(stripWorkBytes / 1024).toFixed(2)} KB"></div>
        <div class="sram-seg seg-misc" style="width:${pct(miscBytes)}" title="Styles & Vars: ${(miscBytes / 1024).toFixed(1)} KB"></div>
      `;
      if (el.sramReadout) {
        const peakKb = (peakBytes / 1024).toFixed(1);
        const freeKb = ((sramTotalBytes - peakBytes) / 1024).toFixed(1);
        el.sramReadout.innerHTML = `
          <span>Peak working SRAM: <strong class="gold">${peakKb} KB / 64 KB</strong></span>
          <span>Free headroom: <strong class="emerald">${freeKb} KB</strong></span>
        `;
      }
    }

    if (el.stripDetail) {
      el.stripDetail.innerHTML = `
        <span><strong>Slice ${g.strip + 1}/16</strong> · 64×64 rows <strong>${g.y64Lo}–${g.y64Hi}</strong></span>
        <span>32×32 compute rows <strong>${g.y32Lo}–${g.y32Hi}</strong></span>
        <span>32×32 bilinear halo <strong>${g.y32InLo}–${g.y32InHi}</strong> (${g.rows32In} rows)</span>
      `;
    }
  }

  function setActiveStrip(idx) {
    st.activeStrip = Math.max(0, Math.min(15, idx));
    renderStripExplorer();
  }

  function stopStripPlay() {
    st.stripPlaying = false;
    if (st.stripTimer) {
      clearInterval(st.stripTimer);
      st.stripTimer = null;
    }
    if (el.stripPlay) {
      el.stripPlay.classList.remove("active");
      el.stripPlay.setAttribute("aria-pressed", "false");
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">▶</span><span>Play</span>`;
    }
  }

  function toggleStripPlay() {
    if (st.stripPlaying) {
      stopStripPlay();
      return;
    }
    st.stripPlaying = true;
    if (el.stripPlay) {
      el.stripPlay.classList.add("active");
      el.stripPlay.setAttribute("aria-pressed", "true");
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">❚❚</span><span>Pause</span>`;
    }
    st.stripTimer = setInterval(() => {
      setActiveStrip((st.activeStrip + 1) % 16);
    }, 340);
  }

  // Bind controls
  el.resSlider?.addEventListener("input", () => {
    st.resIdx = Number(el.resSlider.value);
    drawConvVisualizers();
  });
  el.chSlider?.addEventListener("input", () => {
    st.chIdx = Number(el.chSlider.value);
    drawConvVisualizers();
  });
  el.presetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = STAGE_PRESETS[btn.dataset.macPreset];
      if (!p) return;
      st.resIdx = p.resIdx;
      st.chIdx = p.chIdx;
      if (el.resSlider) el.resSlider.value = String(p.resIdx);
      if (el.chSlider) el.chSlider.value = String(p.chIdx);
      drawConvVisualizers();
    });
  });

  el.stripPlay?.addEventListener("click", toggleStripPlay);
  el.stripRange?.addEventListener("input", () => {
    stopStripPlay();
    setActiveStrip(Number(el.stripRange.value));
  });

  buildStripPills();
  drawConvVisualizers();

  return {
    init(model) {
      st.model = model;
      drawConvVisualizers();
    },
    updateCat(catResult) {
      st.cat = catResult;
      renderZVector();
      renderGrowthStrip();
      renderStripExplorer();
    },
  };
}
