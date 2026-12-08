/**
 * Interactive visual explainers for SNES SuperFX Persian Cat Generator:
 *  1. Live Neural Feature-Map Growth Strip (4x4 -> 8x8 -> 16x16 -> 32x32 -> 64x64 Mode 3)
 *  2. Interactive 8-Strip Overlap Tiling Explorer + Live 64 KB SRAM Bar
 *  3. Zoomed Fur & 4x4 Bayer Palette Inspector (Raw INT8 RGB vs SNES Mode 3)
 */

import { bgr555ToHex, bgr555ToRgb, getStripGeometry } from "./pcfx.js";

/**
 * Downsample 64x64 raw RGB to res x res luminance + warmth so our PCA feature-map
 * projection always orients with consistent, legible sign (bright face, dark eyes).
 */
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

/**
 * Render an intermediate HWC biased uint8 feature tensor [res, res, ch] into a
 * legible, warm-tinted RGB preview using its top 3 principal spatial axes + energy.
 */
function renderFeatureMapCanvas(canvas, tensorU8, res, ch, rawRgb) {
  if (!canvas || !tensorU8) return;
  const ctx = canvas.getContext("2d", { alpha: false });
  const n = res * res;

  // Center signed activations per channel
  const mean = new Float32Array(ch);
  for (let p = 0; p < n; p++) {
    const base = p * ch;
    for (let c = 0; c < ch; c++) {
      mean[c] += tensorU8[base + c] - 128;
    }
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

  // Extract top 3 orthogonal spatial components via power iteration (fast: <0.4ms)
  const comps = [];
  const Xwork = X.slice();
  const vec = new Float32Array(ch);
  const proj = new Float32Array(n);

  for (let comp = 0; comp < 3; comp++) {
    for (let c = 0; c < ch; c++) {
      vec[c] = Math.sin((c + 1) * (comp + 1.7) * 1.31);
    }
    for (let iter = 0; iter < 8; iter++) {
      // proj = Xwork * vec
      let pNorm = 0;
      for (let p = 0; p < n; p++) {
        const base = p * ch;
        let s = 0;
        for (let c = 0; c < ch; c++) s += Xwork[base + c] * vec[c];
        proj[p] = s;
        pNorm += s * s;
      }
      if (pNorm < 1e-8) break;
      // vec = Xwork^T * proj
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

    // Final projection and deflate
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

  // Align PC1 with cat luminance and PC2 with warmth for intuitive visual progression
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
  if (dot0 < 0) {
    for (let p = 0; p < n; p++) comps[0][p] = -comps[0][p];
  }
  if (dot1 < 0) {
    for (let p = 0; p < n; p++) comps[1][p] = -comps[1][p];
  }

  // Normalize each component robustly (mean +- 2.1 std)
  const normComp = comps.map((arr) => {
    let sq = 0;
    for (let p = 0; p < n; p++) sq += arr[p] * arr[p];
    const sd = Math.sqrt(sq / n) || 1;
    const out = new Float32Array(n);
    for (let p = 0; p < n; p++) {
      out[p] = Math.max(-1, Math.min(1, arr[p] / (2.1 * sd)));
    }
    return out;
  });

  // Render pixelated into canvas
  const img = ctx.createImageData(res, res);
  const data = img.data;
  const eSpan = eMax - eMin || 1;

  for (let p = 0; p < n; p++) {
    const a0 = normComp[0][p]; // primary structure / luminance axis
    const a1 = normComp[1][p]; // warm/cool fur axis
    const a2 = normComp[2][p]; // secondary texture axis
    const en = (energy[p] - eMin) / eSpan;

    // Warm studio palette: deep slate-indigo shadows -> amber/cream fur -> ivory highlights
    const baseL = 0.44 + 0.34 * a0 + 0.14 * (en - 0.5);
    const r = Math.max(0, Math.min(255, Math.round((baseL + 0.17 * a1 + 0.06 * a2 + 0.06) * 255)));
    const g = Math.max(0, Math.min(255, Math.round((baseL + 0.05 * a1 - 0.03 * a2 + 0.01) * 255)));
    const b = Math.max(0, Math.min(255, Math.round((baseL - 0.15 * a1 + 0.10 * a2 - 0.03) * 255)));

    const i4 = p * 4;
    data[i4] = r;
    data[i4 + 1] = g;
    data[i4 + 2] = b;
    data[i4 + 3] = 255;
  }

  // Paint onto crisp offscreen at native resolution, then scale pixelated onto display canvas
  const off = document.createElement("canvas");
  off.width = res;
  off.height = res;
  off.getContext("2d").putImageData(img, 0, 0);

  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, canvas.width, canvas.height);
}

export function createExplainer(opts = {}) {
  const notifyInteract = () => {
    opts.onInteract?.();
  };
  const el = {
    zBars: document.getElementById("exp-z-bars"),
    stage0: document.getElementById("exp-stage-0"),
    stage1: document.getElementById("exp-stage-1"),
    stage2: document.getElementById("exp-stage-2"),
    stage3: document.getElementById("exp-stage-3"),
    stage4: document.getElementById("exp-stage-4"),

    stripCanvas: document.getElementById("exp-strip-canvas"),
    stripPills: document.getElementById("exp-strip-pills"),
    stripPlay: document.getElementById("exp-strip-play"),
    stripRange: document.getElementById("exp-strip-range"),
    sramBar: document.getElementById("exp-sram-bar"),
    sramReadout: document.getElementById("exp-sram-readout"),
    stripDetail: document.getElementById("exp-strip-detail"),

    cropRaw: document.getElementById("exp-crop-raw"),
    cropSnes: document.getElementById("exp-crop-snes"),
    cropBtns: document.querySelectorAll("[data-crop-region]"),
    bayerMini: document.getElementById("exp-bayer-mini"),
    pixelReadout: document.getElementById("exp-pixel-readout"),
  };

  const state = {
    model: null,
    cat: null, // { seed, coatId, mode3Idx, rawRgb, stageMaps, zU8 }
    activeStrip: 2, // Start on strip 3 (shows both top & bottom +/-1 halos clearly!)
    stripPlaying: false,
    stripTimer: null,

    // Zoomed fur inspector: 24x24 crop
    cropSize: 24,
    cropX0: 20, // centered on eyes & nose
    cropY0: 20,
    hoverLx: 10,
    hoverLy: 10,
  };

  const CROP_PRESETS = {
    face: { x0: 20, y0: 20 },
    ears: { x0: 8, y0: 4 },
    fur: { x0: 36, y0: 34 },
  };

  function buildStripPills() {
    if (!el.stripPills) return;
    el.stripPills.innerHTML = "";
    for (let s = 0; s < 8; s++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "strip-pill" + (s === state.activeStrip ? " active" : "");
      btn.textContent = String(s + 1);
      btn.setAttribute("aria-label", `Inspect strip ${s + 1} of 8`);
      btn.addEventListener("click", () => {
        notifyInteract();
        stopStripPlay();
        setActiveStrip(s);
      });
      el.stripPills.appendChild(btn);
    }
  }

  function buildBayerMini() {
    if (!el.bayerMini || !state.model) return;
    el.bayerMini.innerHTML = "";
    for (let i = 0; i < 16; i++) {
      const cell = document.createElement("div");
      cell.className = "bayer-mini-cell";
      cell.textContent = `+${state.model.bayer4D3[i]}`;
      el.bayerMini.appendChild(cell);
    }
  }

  function renderZVector() {
    if (!el.zBars || !state.cat) return;
    const z = state.cat.zU8;
    el.zBars.innerHTML = "";
    for (let i = 0; i < z.length; i++) {
      const signed = z[i] - 128; // -128..127
      const norm = Math.max(-1, Math.min(1, signed / 96));
      const bar = document.createElement("span");
      bar.className = "z-bar" + (norm >= 0 ? " pos" : " neg");
      const hPct = Math.max(12, Math.round(Math.abs(norm) * 100));
      bar.style.height = `${hPct}%`;
      bar.title = `z[${i}] = ${signed >= 0 ? "+" : ""}${signed}`;
      el.zBars.appendChild(bar);
    }
  }

  function renderGrowthStrip() {
    if (!state.cat || !state.model) return;
    const { stageMaps, mode3Idx, rawRgb } = state.cat;
    const ch = state.model.ch;

    renderFeatureMapCanvas(el.stage0, stageMaps.s0, 4, ch[0], rawRgb);
    renderFeatureMapCanvas(el.stage1, stageMaps.s1, 8, ch[1], rawRgb);
    renderFeatureMapCanvas(el.stage2, stageMaps.s2, 16, ch[2], rawRgb);
    renderFeatureMapCanvas(el.stage3, stageMaps.s3, 32, ch[3], rawRgb);

    // Stage 4: Final 64x64 SNES Mode 3 output
    if (el.stage4) {
      const ctx = el.stage4.getContext("2d", { alpha: false });
      const off = document.createElement("canvas");
      off.width = 64;
      off.height = 64;
      const oCtx = off.getContext("2d");
      const img = oCtx.createImageData(64, 64);
      const u32 = new Uint32Array(img.data.buffer);
      const pal = state.model.paletteRgba;
      for (let i = 0; i < 4096; i++) {
        u32[i] = pal[mode3Idx[i]];
      }
      oCtx.putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, el.stage4.width, el.stage4.height);
    }
  }

  function renderStripExplorer() {
    if (!state.cat || !state.model || !el.stripCanvas) return;
    const g = getStripGeometry(state.activeStrip);
    const ctx = el.stripCanvas.getContext("2d", { alpha: false });
    const cw = el.stripCanvas.width; // 256
    const ch = el.stripCanvas.height; // 256
    const scale = cw / 64; // 4 px per cat pixel

    // Draw full 64x64 cat into offscreen first
    const off = document.createElement("canvas");
    off.width = 64;
    off.height = 64;
    const oCtx = off.getContext("2d");
    const img = oCtx.createImageData(64, 64);
    const u32 = new Uint32Array(img.data.buffer);
    const pal = state.model.paletteRgba;
    for (let i = 0; i < 4096; i++) {
      u32[i] = pal[state.cat.mode3Idx[i]];
    }
    oCtx.putImageData(img, 0, 0);

    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(off, 0, 0, cw, ch);

    // Dim rows below the active strip to show top-down scanline streaming
    const belowY = (g.y64Hi + 1) * scale;
    if (belowY < ch) {
      ctx.fillStyle = "rgba(8, 10, 16, 0.72)";
      ctx.fillRect(0, belowY, cw, ch - belowY);
    }

    // Subtle subtle strip grid lines every 8 rows
    ctx.strokeStyle = "rgba(255, 255, 255, 0.1)";
    ctx.lineWidth = 1;
    for (let s = 1; s < 8; s++) {
      const yLine = s * 8 * scale + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, yLine);
      ctx.lineTo(cw, yLine);
      ctx.stroke();
    }

    // Highlight +/-1-row overlap halo (indigo band)
    if (g.y64InLo < g.y64Lo) {
      ctx.fillStyle = "rgba(139, 128, 249, 0.42)";
      ctx.fillRect(0, g.y64InLo * scale, cw, scale);
    }
    if (g.y64InHi > g.y64Hi) {
      ctx.fillStyle = "rgba(139, 128, 249, 0.42)";
      ctx.fillRect(0, (g.y64Hi + 1) * scale, cw, scale);
    }

    // Dashed halo bounding lines
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#8b80f9";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(
      1,
      g.y64InLo * scale + 0.5,
      cw - 2,
      (g.y64InHi - g.y64InLo + 1) * scale - 1
    );
    ctx.restore();

    // Crisp bright gold highlight around the 8 active output rows
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 2;
    ctx.strokeRect(1, g.y64Lo * scale + 1, cw - 2, 8 * scale - 2);

    // Update pills + slider
    if (el.stripPills) {
      const pills = el.stripPills.querySelectorAll(".strip-pill");
      pills.forEach((p, idx) => p.classList.toggle("active", idx === state.activeStrip));
    }
    if (el.stripRange) {
      el.stripRange.value = String(state.activeStrip);
    }

    // Update live 64 KB SRAM breakdown bar
    if (el.sramBar) {
      const { fbBytes, res16Bytes, st4InBytes, st4OutBytes, miscBytes, peakBytes, sramTotalBytes } =
        g.mem;
      const pct = (b) => ((b / sramTotalBytes) * 100).toFixed(2) + "%";
      const stripWorkBytes = st4InBytes + st4OutBytes;
      el.sramBar.innerHTML = `
        <div class="sram-seg seg-fb" style="width:${pct(fbBytes)}" title="Mode 3 Framebuffer: ${(fbBytes / 1024).toFixed(1)} KB"></div>
        <div class="sram-seg seg-res" style="width:${pct(res16Bytes)}" title="Resident 16x16 Map: ${(res16Bytes / 1024).toFixed(1)} KB"></div>
        <div class="sram-seg seg-strip" style="width:${pct(stripWorkBytes)}" title="Active Strip + Halo Buffers: ${(stripWorkBytes / 1024).toFixed(1)} KB"></div>
        <div class="sram-seg seg-misc" style="width:${pct(miscBytes)}" title="Style Params & Scratch: ${(miscBytes / 1024).toFixed(1)} KB"></div>
      `;

      if (el.sramReadout) {
        const peakKb = (peakBytes / 1024).toFixed(1);
        const freeKb = ((sramTotalBytes - peakBytes) / 1024).toFixed(1);
        el.sramReadout.innerHTML = `
          <span>Peak working RAM: <strong class="gold">${peakKb} KB / 64 KB</strong></span>
          <span>Free headroom: <strong class="emerald">${freeKb} KB</strong></span>
        `;
      }
    }

    if (el.stripDetail) {
      const haloLabel =
        g.y64InLo === g.y64Lo
          ? `bottom +1 row`
          : g.y64InHi === g.y64Hi
            ? `top −1 row`
            : `±1 row halo`;
      el.stripDetail.innerHTML = `
        <span><strong>Strip ${g.strip + 1}/8</strong> · Output rows <strong>${g.y64Lo}–${g.y64Hi}</strong></span>
        <span>64×64 input window <strong>${g.y64InLo}–${g.y64InHi}</strong> (${haloLabel})</span>
        <span>32×32 source rows <strong>${g.y32InLo}–${g.y32InHi}</strong></span>
      `;
    }
  }

  function setActiveStrip(idx) {
    state.activeStrip = Math.max(0, Math.min(7, idx));
    renderStripExplorer();
  }

  function stopStripPlay() {
    state.stripPlaying = false;
    if (state.stripTimer) {
      clearInterval(state.stripTimer);
      state.stripTimer = null;
    }
    if (el.stripPlay) {
      el.stripPlay.classList.remove("active");
      el.stripPlay.setAttribute("aria-pressed", "false");
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">▶</span><span>Play</span>`;
    }
  }

  function toggleStripPlay() {
    if (state.stripPlaying) {
      stopStripPlay();
      return;
    }
    state.stripPlaying = true;
    if (el.stripPlay) {
      el.stripPlay.classList.add("active");
      el.stripPlay.setAttribute("aria-pressed", "true");
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">❚❚</span><span>Pause</span>`;
    }
    state.stripTimer = setInterval(() => {
      setActiveStrip((state.activeStrip + 1) % 8);
    }, 620);
  }

  // ---- Zoomed Fur & Bayer Palette Inspector ----

  function renderFurInspector() {
    if (!state.cat || !state.model || !el.cropRaw || !el.cropSnes) return;
    const { rawRgb, mode3Idx } = state.cat;
    const { cropSize, cropX0, cropY0, hoverLx, hoverLy } = state;
    const pal = state.model.paletteRgba;

    const drawCrop = (canvas, isSnes) => {
      const ctx = canvas.getContext("2d", { alpha: false });
      const off = document.createElement("canvas");
      off.width = cropSize;
      off.height = cropSize;
      const oCtx = off.getContext("2d");
      const img = oCtx.createImageData(cropSize, cropSize);
      const data = img.data;
      const u32 = new Uint32Array(data.buffer);

      for (let ly = 0; ly < cropSize; ly++) {
        const y = cropY0 + ly;
        for (let lx = 0; lx < cropSize; lx++) {
          const x = cropX0 + lx;
          const idx = y * 64 + x;
          if (isSnes) {
            u32[ly * cropSize + lx] = pal[mode3Idx[idx]];
          } else {
            const p = idx * 3;
            const d4 = (ly * cropSize + lx) * 4;
            data[d4] = rawRgb[p];
            data[d4 + 1] = rawRgb[p + 1];
            data[d4 + 2] = rawRgb[p + 2];
            data[d4 + 3] = 255;
          }
        }
      }
      oCtx.putImageData(img, 0, 0);

      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, canvas.width, canvas.height);

      // Subtle pixel grid
      const cell = canvas.width / cropSize;
      ctx.strokeStyle = "rgba(0, 0, 0, 0.22)";
      ctx.lineWidth = 1;
      for (let i = 1; i < cropSize; i++) {
        const pos = Math.round(i * cell) + 0.5;
        ctx.beginPath();
        ctx.moveTo(pos, 0);
        ctx.lineTo(pos, canvas.height);
        ctx.moveTo(0, pos);
        ctx.lineTo(canvas.width, pos);
        ctx.stroke();
      }

      // Synced crosshair around hovered pixel
      const hx = Math.round(hoverLx * cell);
      const hy = Math.round(hoverLy * cell);
      ctx.strokeStyle = "#f2c14e";
      ctx.lineWidth = 2;
      ctx.strokeRect(hx + 1, hy + 1, Math.round(cell) - 2, Math.round(cell) - 2);
    };

    drawCrop(el.cropRaw, false);
    drawCrop(el.cropSnes, true);

    // Compute exact hardware Bayer + LUT conversion for hovered pixel
    const gx = cropX0 + hoverLx;
    const gy = cropY0 + hoverLy;
    const p3 = (gy * 64 + gx) * 3;
    const r8 = rawRgb[p3];
    const g8 = rawRgb[p3 + 1];
    const b8 = rawRgb[p3 + 2];
    const bx = gx & 3;
    const by = gy & 3;
    const bayerIdx = (by << 2) | bx;
    const d = state.model.bayer4D3[bayerIdx];

    const r5 = Math.min(31, (r8 + d) >> 3);
    const g5 = Math.min(31, (g8 + d) >> 3);
    const b5 = Math.min(31, (b8 + d) >> 3);
    const bgr555 = (b5 << 10) | (g5 << 5) | r5;
    const cgramIdx = state.model.rgb555Lut[bgr555];
    const palBgr = state.model.cgramPal[cgramIdx];
    const palHex = bgr555ToHex(palBgr);
    const [pr, pg, pb] = bgr555ToRgb(palBgr);
    const rawHex =
      "#" +
      r8.toString(16).padStart(2, "0") +
      g8.toString(16).padStart(2, "0") +
      b8.toString(16).padStart(2, "0");

    if (el.bayerMini) {
      const cells = el.bayerMini.querySelectorAll(".bayer-mini-cell");
      cells.forEach((cell, i) => cell.classList.toggle("active", i === bayerIdx));
    }

    if (el.pixelReadout) {
      el.pixelReadout.innerHTML = `
        <span class="px-step"><span class="swatch-dot" style="background:${rawHex}"></span>(${gx},${gy}) Raw <strong>rgb(${r8},${g8},${b8})</strong></span>
        <span class="px-arrow">→</span>
        <span class="px-step">Bayer[${by},${bx}] <strong class="indigo">+${d}</strong> → <strong>0x${bgr555.toString(16).toUpperCase().padStart(4, "0")}</strong></span>
        <span class="px-arrow">→</span>
        <span class="px-step">32 KB LUT → <span class="swatch-dot" style="background:${palHex}"></span><strong class="gold">CGRAM #${cgramIdx}</strong> (${pr},${pg},${pb})</span>
      `;
    }
  }

  function bindCropPointer(canvas) {
    if (!canvas) return;
    const updateFromEvent = (e) => {
      const rect = canvas.getBoundingClientRect();
      const nx = Math.max(0, Math.min(0.9999, (e.clientX - rect.left) / rect.width));
      const ny = Math.max(0, Math.min(0.9999, (e.clientY - rect.top) / rect.height));
      const lx = Math.floor(nx * state.cropSize);
      const ly = Math.floor(ny * state.cropSize);
      if (lx !== state.hoverLx || ly !== state.hoverLy) {
        state.hoverLx = lx;
        state.hoverLy = ly;
        renderFurInspector();
      }
    };
    canvas.addEventListener("pointermove", updateFromEvent);
    canvas.addEventListener("pointerdown", (e) => {
      notifyInteract();
      canvas.setPointerCapture?.(e.pointerId);
      updateFromEvent(e);
    });
  }

  // Bind controls once
  if (el.stripPlay) {
    el.stripPlay.addEventListener("click", () => {
      notifyInteract();
      toggleStripPlay();
    });
  }
  if (el.stripRange) {
    el.stripRange.addEventListener("input", () => {
      notifyInteract();
      stopStripPlay();
      setActiveStrip(Number(el.stripRange.value));
    });
  }
  el.cropBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      notifyInteract();
      const preset = CROP_PRESETS[btn.dataset.cropRegion];
      if (!preset) return;
      state.cropX0 = preset.x0;
      state.cropY0 = preset.y0;
      el.cropBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderFurInspector();
    });
  });

  bindCropPointer(el.cropRaw);
  bindCropPointer(el.cropSnes);
  buildStripPills();

  return {
    init(model) {
      state.model = model;
      buildBayerMini();
    },
    updateCat(catResult) {
      state.cat = catResult;
      renderZVector();
      renderGrowthStrip();
      renderStripExplorer();
      renderFurInspector();
    },
  };
}
