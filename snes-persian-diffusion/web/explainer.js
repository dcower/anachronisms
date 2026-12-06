/**
 * Interactive Visual Pipeline Explainer for SNES SuperFX Persian Cat Diffusion:
 *  1. Rectified Flow + 1-Round Reflow Interactive ODE Trajectory Visualizer
 *  2. Live 8-Strip SRAM Sliding-Window Memory Map (Enc/Bot vs 8-Strip Wave)
 *  3. Interactive GAN vs. Diffusion on 1993 SNES Comparator
 */

import { getDiffStripGeometry } from "./diff_engine.js";

function isLightTheme() {
  return document.documentElement.dataset.theme === "light";
}

function drawRgb64ToCanvas(canvas, rgb64) {
  if (!canvas || !rgb64) return;
  const ctx = canvas.getContext("2d", { alpha: false });
  const off = document.createElement("canvas");
  off.width = 64;
  off.height = 64;
  const oCtx = off.getContext("2d");
  const img = oCtx.createImageData(64, 64);
  const d = img.data;
  for (let i = 0, j = 0; i < 4096; i++, j += 3) {
    const o = i * 4;
    d[o] = rgb64[j];
    d[o + 1] = rgb64[j + 1];
    d[o + 2] = rgb64[j + 2];
    d[o + 3] = 255;
  }
  oCtx.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, canvas.width, canvas.height);
}

function drawIdx64ToCanvas(canvas, idx64, paletteRgba) {
  if (!canvas || !idx64 || !paletteRgba) return;
  const ctx = canvas.getContext("2d", { alpha: false });
  const off = document.createElement("canvas");
  off.width = 64;
  off.height = 64;
  const oCtx = off.getContext("2d");
  const img = oCtx.createImageData(64, 64);
  const u32 = new Uint32Array(img.data.buffer);
  for (let i = 0; i < 4096; i++) u32[i] = paletteRgba[idx64[i]];
  oCtx.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, canvas.width, canvas.height);
}

export function createDiffExplainer() {
  const el = {
    rfCanvas: document.getElementById("exp-rf-canvas"),
    rfRange: document.getElementById("exp-rf-range"),
    rfPlay: document.getElementById("exp-rf-play"),
    rfTag: document.getElementById("exp-rf-tag"),
    rfXt: document.getElementById("exp-rf-xt"),
    rfVel: document.getElementById("exp-rf-vel"),
    rfX1: document.getElementById("exp-rf-x1"),
    rfReadout: document.getElementById("exp-rf-readout"),
    rfModeBtns: document.querySelectorAll("[data-rf-mode]"),

    stripCanvas: document.getElementById("exp-strip-canvas"),
    stripPills: document.getElementById("exp-strip-pills"),
    stripPlay: document.getElementById("exp-strip-play"),
    stripRange: document.getElementById("exp-strip-range"),
    sramBar: document.getElementById("exp-sram-bar"),
    sramRows: document.getElementById("exp-sram-rows"),
    sramReadout: document.getElementById("exp-sram-readout"),
    sramPhaseTag: document.getElementById("exp-sram-phase-tag"),
    sramPhaseBtns: document.querySelectorAll("[data-sram-phase]"),
    stripDetail: document.getElementById("exp-strip-detail"),

    cmpGanCanvas: document.getElementById("exp-cmp-gan"),
    cmpDiffCanvas: document.getElementById("exp-cmp-diff"),
    cmpDescGan: document.getElementById("cmp-desc-gan"),
    cmpDescDiff: document.getElementById("cmp-desc-diff"),
    cmpFocusBtns: document.querySelectorAll("[data-cmp-focus]"),
    cmpRows: document.querySelectorAll("[data-cmp-row]"),
  };

  const state = {
    model: null,
    traj: null,

    rfMode: "reflow", // "reflow" | "curved"
    rfStep: 3,
    rfPlaying: false,
    rfTimer: null,

    sramPhase: "strip", // "enc" | "strip"
    activeStrip: 2,
    stripPlaying: false,
    stripTimer: null,

    cmpFocus: "reveal", // "reveal" | "memory" | "compute"
  };

  // ---- 1. Rectified Flow + 1-Round Reflow Interactive Lab ----

  function renderRfChart() {
    if (!el.rfCanvas) return;
    const ctx = el.rfCanvas.getContext("2d");
    const w = el.rfCanvas.width;
    const h = el.rfCanvas.height;
    const light = isLightTheme();

    const nSteps = state.traj ? state.traj.nSteps : 6;
    const step = Math.max(0, Math.min(nSteps, state.rfStep));

    // Palette
    const bg = light ? "#f8f9fc" : "#0b0f17";
    const grid = light ? "rgba(15,23,42,0.08)" : "rgba(255,255,255,0.07)";
    const textDim = light ? "#64748b" : "#7c8aa3";
    const textMain = light ? "#0f172a" : "#eef1f6";
    const gold = light ? "#a16207" : "#f2c14e";
    const indigo = light ? "#4f46e5" : "#8b80f9";
    const emerald = light ? "#0f766e" : "#34d399";
    const coral = light ? "#dc2626" : "#f87171";

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    const padL = 58;
    const padR = 58;
    const padT = 30;
    const padB = 34;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    // Subtle vertical timestep grid
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    for (let i = 0; i <= nSteps; i++) {
      const x = padL + (i / nSteps) * plotW;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, h - padB);
      ctx.stroke();
    }

    // Left & Right distribution bands (Noise x0 -> Data x1)
    ctx.fillStyle = light ? "rgba(79,70,229,0.12)" : "rgba(139,128,249,0.16)";
    ctx.fillRect(padL - 8, padT, 16, plotH);
    ctx.fillStyle = light ? "rgba(15,118,110,0.12)" : "rgba(52,211,153,0.16)";
    ctx.fillRect(w - padR - 8, padT, 16, plotH);

    // Axis captions
    ctx.font = '600 10.5px ui-monospace, Menlo, monospace';
    ctx.fillStyle = indigo;
    ctx.textAlign = "center";
    ctx.fillText("Noise x₀", padL, 18);
    ctx.fillText("t = 0", padL, h - 12);

    ctx.fillStyle = emerald;
    ctx.fillText("Cats x₁", w - padR, 18);
    ctx.fillText("t = 1", w - padR, h - 12);

    ctx.fillStyle = textDim;
    ctx.fillText(
      state.rfMode === "reflow"
        ? "1-Round Reflow: Nearly Straight Velocity Paths"
        : "Standard Diffusion: Curved Paths (Coarse Jumps Overshoot)",
      w / 2,
      18
    );

    const isReflow = state.rfMode === "reflow";

    // Draw background sample trajectories (5 particles from noise -> cat)
    const lanes = [
      { y0: 0.14, y1: 0.22, bend: -0.22 },
      { y0: 0.34, y1: 0.38, bend: 0.26 },
      { y0: 0.54, y1: 0.50, bend: -0.28 },
      { y0: 0.72, y1: 0.66, bend: 0.24 },
      { y0: 0.88, y1: 0.84, bend: -0.20 },
    ];

    const evalPathY = (lane, t, straight) => {
      const lin = lane.y0 + (lane.y1 - lane.y0) * t;
      if (straight) {
        return lin + lane.bend * 0.06 * Math.sin(Math.PI * t);
      }
      return lin + lane.bend * Math.sin(Math.PI * t) + 0.09 * Math.sin(2 * Math.PI * t);
    };

    lanes.forEach((lane, idx) => {
      ctx.beginPath();
      for (let s = 0; s <= 40; s++) {
        const t = s / 40;
        const px = padL + t * plotW;
        const py = padT + evalPathY(lane, t, isReflow) * plotH;
        if (s === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.strokeStyle =
        idx === 2
          ? light
            ? "rgba(161,98,7,0.35)"
            : "rgba(242,193,78,0.34)"
          : light
            ? "rgba(15,23,42,0.14)"
            : "rgba(255,255,255,0.13)";
      ctx.lineWidth = idx === 2 ? 2 : 1.2;
      ctx.stroke();
    });

    // Active highlighted Euler trajectory on center lane (idx 2)
    const activeLane = lanes[2];
    const pts = [];
    if (isReflow) {
      for (let k = 0; k <= nSteps; k++) {
        const t = k / nSteps;
        pts.push([padL + t * plotW, padT + evalPathY(activeLane, t, true) * plotH]);
      }
    } else {
      // Simulate coarse Euler steps taking local tangents on the curved field -> visibly drifts off target!
      let curY = activeLane.y0;
      const dt = 1 / nSteps;
      pts.push([padL, padT + curY * plotH]);
      for (let k = 0; k < nSteps; k++) {
        const t = k * dt;
        const dyTrue =
          activeLane.y1 -
          activeLane.y0 +
          activeLane.bend * Math.PI * Math.cos(Math.PI * t) +
          0.09 * 2 * Math.PI * Math.cos(2 * Math.PI * t);
        curY += dyTrue * dt * 0.85;
        curY = Math.max(0.06, Math.min(0.94, curY));
        pts.push([padL + (k + 1) * dt * plotW, padT + curY * plotH]);
      }
    }

    // Draw Euler segments up to current step
    for (let k = 0; k < nSteps; k++) {
      const [x0, y0] = pts[k];
      const [x1, y1] = pts[k + 1];
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      const reached = k < step;
      ctx.strokeStyle = reached
        ? isReflow
          ? gold
          : coral
        : light
          ? "rgba(15,23,42,0.22)"
          : "rgba(255,255,255,0.2)";
      ctx.lineWidth = reached ? 2.8 : 1.5;
      ctx.setLineDash(reached ? [] : [4, 4]);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // Draw tangent velocity arrow from current step pointing toward target
    if (step < nSteps) {
      const [cx, cy] = pts[step];
      const [nx, ny] = pts[step + 1];
      const vx = nx - cx;
      const vy = ny - cy;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(nx, ny);
      ctx.strokeStyle = indigo;
      ctx.lineWidth = 3;
      ctx.stroke();
      const ang = Math.atan2(vy, vx);
      ctx.fillStyle = indigo;
      ctx.beginPath();
      ctx.moveTo(nx, ny);
      ctx.lineTo(nx - 9 * Math.cos(ang - 0.42), ny - 9 * Math.sin(ang - 0.42));
      ctx.lineTo(nx - 9 * Math.cos(ang + 0.42), ny - 9 * Math.sin(ang + 0.42));
      ctx.closePath();
      ctx.fill();
    }

    // Draw step nodes
    for (let k = 0; k <= nSteps; k++) {
      const [px, py] = pts[k];
      const active = k === step;
      ctx.beginPath();
      ctx.arc(px, py, active ? 6 : 3.8, 0, Math.PI * 2);
      ctx.fillStyle = active ? (isReflow ? gold : coral) : k < step ? emerald : bg;
      ctx.fill();
      ctx.strokeStyle = active ? textMain : k <= step ? emerald : textDim;
      ctx.lineWidth = active ? 2 : 1.5;
      ctx.stroke();
    }

    // Callout badge for curved overshoot vs straight hit
    const [endX, endY] = pts[nSteps];
    const targetY = padT + activeLane.y1 * plotH;
    ctx.font = '600 10px ui-monospace, Menlo, monospace';
    ctx.textAlign = "right";
    if (!isReflow) {
      ctx.fillStyle = coral;
      ctx.fillText("Euler drift at 6 steps!", endX - 10, Math.max(padT + 14, endY - 10));
      // Mark true target
      ctx.beginPath();
      ctx.arc(endX, targetY, 4, 0, Math.PI * 2);
      ctx.fillStyle = emerald;
      ctx.fill();
    } else {
      ctx.fillStyle = emerald;
      ctx.fillText(`Hits manifold in ${nSteps} steps`, endX - 10, Math.max(padT + 14, endY - 12));
    }

    // Bottom step ticks
    ctx.fillStyle = textDim;
    ctx.textAlign = "center";
    for (let k = 1; k < nSteps; k++) {
      const x = padL + (k / nSteps) * plotW;
      ctx.fillText(`S${k}`, x, h - 12);
    }
  }

  function renderRfTriplet() {
    if (!state.traj || !state.model) return;
    const nSteps = state.traj.nSteps;
    const step = Math.max(0, Math.min(nSteps, state.rfStep));
    const sObj = state.traj.steps[step];

    if (el.rfRange) {
      el.rfRange.max = String(nSteps);
      el.rfRange.value = String(step);
    }
    if (el.rfTag) {
      el.rfTag.textContent = step === 0 ? `Noise (0/${nSteps})` : `Step ${step}/${nSteps}`;
    }

    drawIdx64ToCanvas(el.rfXt, sObj.idx64, state.model.paletteRgba);
    drawRgb64ToCanvas(el.rfVel, sObj.velRgb64 || sObj.rgb64);
    drawRgb64ToCanvas(el.rfX1, sObj.predRgb64 || sObj.rgb64);

    if (el.rfReadout) {
      if (step === 0) {
        el.rfReadout.innerHTML = `
          <span><strong>t = 0.00</strong> · Pure RGB Gaussian static in <code>X_STATE</code></span>
          <span>First U-Net guess <strong class="emerald">x̂₁</strong> already outlines the Persian face</span>
        `;
      } else if (sObj.alphaQ15 === 0) {
        el.rfReadout.innerHTML = `
          <span><strong>Step ${step}/${nSteps} (Final)</strong> · <code>alpha_q15 = 0</code> → output <strong class="emerald">x̂₁</strong> directly</span>
          <span>3.51M MACs/step · 4×4 Bayer → Mode 3</span>
        `;
      } else {
        const aFrac = (sObj.alphaQ15 / 32768).toFixed(3);
        el.rfReadout.innerHTML = `
          <span><strong>Step ${step}/${nSteps}</strong> · <code>alpha_q15 = ${sObj.alphaQ15}</code> (<code>${aFrac}</code>)</span>
          <span>Velocity magnitude: <strong class="indigo">${sObj.meanVelMag.toFixed(2)}</strong></span>
        `;
      }
    }
  }

  function stopRfPlay() {
    state.rfPlaying = false;
    if (state.rfTimer) {
      clearInterval(state.rfTimer);
      state.rfTimer = null;
    }
    if (el.rfPlay) {
      el.rfPlay.classList.remove("active");
      el.rfPlay.setAttribute("aria-pressed", "false");
      el.rfPlay.innerHTML = `<span class="play-icon" aria-hidden="true">▶</span><span>Step</span>`;
    }
  }

  function toggleRfPlay() {
    if (state.rfPlaying) {
      stopRfPlay();
      return;
    }
    state.rfPlaying = true;
    if (el.rfPlay) {
      el.rfPlay.classList.add("active");
      el.rfPlay.setAttribute("aria-pressed", "true");
      el.rfPlay.innerHTML = `<span class="play-icon" aria-hidden="true">❚❚</span><span>Pause</span>`;
    }
    state.rfTimer = setInterval(() => {
      const maxS = state.traj ? state.traj.nSteps : 6;
      state.rfStep = (state.rfStep + 1) % (maxS + 1);
      renderRfChart();
      renderRfTriplet();
    }, 780);
  }

  // ---- 2. Live 8-Strip SRAM Sliding-Window Memory Map ----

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
        stopStripPlay();
        state.activeStrip = s;
        renderStripSramLab();
      });
      el.stripPills.appendChild(btn);
    }
  }

  function renderStripSramLab() {
    if (!state.traj || !state.model || !el.stripCanvas) return;
    const g = getDiffStripGeometry(state.activeStrip);
    const ctx = el.stripCanvas.getContext("2d", { alpha: false });
    const cw = el.stripCanvas.width;
    const ch = el.stripCanvas.height;
    const scale = cw / 64;

    // Show active wave transitioning from noisy mid-step to final denoised Persian cat
    const finalIdx = state.traj.steps[state.traj.nSteps].idx64;
    const prevStep = Math.max(0, Math.min(state.traj.nSteps - 1, Math.floor(state.traj.nSteps / 2) - 1));
    const prevIdx = state.traj.steps[prevStep].idx64;
    const pal = state.model.paletteRgba;

    const off = document.createElement("canvas");
    off.width = 64;
    off.height = 64;
    const oCtx = off.getContext("2d");
    const img = oCtx.createImageData(64, 64);
    const u32 = new Uint32Array(img.data.buffer);

    for (let y = 0; y < 64; y++) {
      const src = state.sramPhase === "enc" ? prevIdx : y <= g.y64Hi ? finalIdx : prevIdx;
      const rowOff = y * 64;
      for (let x = 0; x < 64; x++) {
        u32[rowOff + x] = pal[src[rowOff + x]];
      }
    }
    oCtx.putImageData(img, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(off, 0, 0, cw, ch);

    // Strip divider grid lines
    ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
    ctx.lineWidth = 1;
    for (let s = 1; s < 8; s++) {
      const yLine = s * 8 * scale + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, yLine);
      ctx.lineTo(cw, yLine);
      ctx.stroke();
    }

    if (state.sramPhase === "strip") {
      // Highlight +/-1-row 32x32 overlap halo (= 2 rows at 64x64) in indigo
      if (g.y64InLo < g.y64Lo) {
        ctx.fillStyle = "rgba(139, 128, 249, 0.42)";
        ctx.fillRect(0, g.y64InLo * scale, cw, (g.y64Lo - g.y64InLo) * scale);
      }
      if (g.y64InHi > g.y64Hi) {
        ctx.fillStyle = "rgba(139, 128, 249, 0.42)";
        ctx.fillRect(0, (g.y64Hi + 1) * scale, cw, (g.y64InHi - g.y64Hi) * scale);
      }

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

      ctx.strokeStyle = "#f2c14e";
      ctx.lineWidth = 2.2;
      ctx.strokeRect(1, g.y64Lo * scale + 1, cw - 2, 8 * scale - 2);
    } else {
      // Encoder/Bottleneck phase overlay: full 32x32x12 canvas encoded into skips
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.strokeRect(2, 2, cw - 4, ch - 4);
    }

    // Update strip pills & slider
    if (el.stripPills) {
      el.stripPills.querySelectorAll(".strip-pill").forEach((p, idx) => {
        p.classList.toggle("active", idx === state.activeStrip);
      });
    }
    if (el.stripRange) el.stripRange.value = String(state.activeStrip);
    el.sramPhaseBtns.forEach((b) => b.classList.toggle("active", b.dataset.sramPhase === state.sramPhase));

    // Exact 64 KB single-bank SRAM layout for selected phase
    const total = 65536;
    const pct = (b) => ((b / total) * 100).toFixed(2) + "%";

    if (state.sramPhase === "enc") {
      if (el.sramPhaseTag) el.sramPhaseTag.textContent = "V_CMD = 1 & 2";
      const segs = [
        { cls: "seg-misc", dot: "#64748b", addr: "$0000", name: "Vars + Bayer4 + OutStyle", bytes: 1024 },
        { cls: "seg-fb", dot: "#f2c14e", addr: "$0400", name: "FB Reused as Enc/Bot Scratch", bytes: 16384 },
        { cls: "seg-misc", dot: "#64748b", addr: "$4400", name: "enc32 Chunk / RES16_DEC", bytes: 4096 },
        { cls: "seg-skip", dot: "#8b80f9", addr: "$5400", name: "SKIP32 + SKIP16 + SKIP8", bytes: 27648 },
        { cls: "seg-strip", dot: "#34d399", addr: "$C800", name: "STYLE_BUF (Active Step Ada)", bytes: 1920 },
        { cls: "seg-state", dot: "#38bdf8", addr: "$D000", name: "Persistent X_STATE (32×32×12)", bytes: 12288 },
      ];
      const used = segs.reduce((a, b) => a + b.bytes, 0);
      if (el.sramBar) {
        el.sramBar.innerHTML = segs
          .map((s) => `<div class="sram-seg ${s.cls}" style="width:${pct(s.bytes)}" title="${s.name}: ${(s.bytes / 1024).toFixed(1)} KB"></div>`)
          .join("");
      }
      if (el.sramRows) {
        el.sramRows.innerHTML = segs
          .map(
            (s) => `
            <div class="sram-bank-row">
              <span class="sram-bank-dot" style="background:${s.dot}"></span>
              <span class="sram-bank-addr">${s.addr}</span>
              <span class="sram-bank-name">${s.name}</span>
              <span class="sram-bank-sz">${(s.bytes / 1024).toFixed(1)} KB</span>
            </div>`
          )
          .join("");
      }
      if (el.sramReadout) {
        el.sramReadout.innerHTML = `
          <span>Active SRAM: <strong class="gold">${(used / 1024).toFixed(1)} / 64.0 KB</strong></span>
          <span>Free: <strong class="emerald">${((total - used) / 1024).toFixed(1)} KB</strong></span>
        `;
      }
      if (el.stripDetail) {
        el.stripDetail.innerHTML = `
          <span><strong>Encoder &amp; Bottleneck</strong> · Full 32→16→8→4→8→16 U-Net pass</span>
          <span>Mode 3 FB at <code>$0400</code> safely doubles as scratch while PPU scans VRAM</span>
        `;
      }
    } else {
      if (el.sramPhaseTag) el.sramPhaseTag.textContent = "V_CMD = 3";
      const segs = [
        { cls: "seg-fb", dot: "#f2c14e", addr: "$0400", name: "128×128 Mode 3 PLOT FB", bytes: g.mem.fbBytes },
        { cls: "seg-misc", dot: "#64748b", addr: "$4400", name: "RES16_DEC (16×16×16)", bytes: g.mem.res16Bytes },
        { cls: "seg-skip", dot: "#8b80f9", addr: "$5400", name: "SKIP32 (32×32×16 Skip)", bytes: g.mem.skip32Bytes },
        { cls: "seg-strip", dot: "#34d399", addr: "$9400", name: `Strip ${g.strip + 1} Arena (${g.rows32In}r halo)`, bytes: g.mem.stripArenaBytes },
        { cls: "seg-misc", dot: "#64748b", addr: "$C800", name: "Vars + STYLE_BUF (Ada)", bytes: g.mem.varsBytes + g.mem.styleBytes },
        { cls: "seg-state", dot: "#38bdf8", addr: "$D000", name: "Persistent X_STATE (In-Place)", bytes: g.mem.xStateBytes },
      ];
      const used = g.mem.peakBytes;
      if (el.sramBar) {
        el.sramBar.innerHTML = segs
          .map((s) => `<div class="sram-seg ${s.cls}" style="width:${pct(s.bytes)}" title="${s.name}: ${(s.bytes / 1024).toFixed(1)} KB"></div>`)
          .join("");
      }
      if (el.sramRows) {
        el.sramRows.innerHTML = segs
          .map(
            (s) => `
            <div class="sram-bank-row">
              <span class="sram-bank-dot" style="background:${s.dot}"></span>
              <span class="sram-bank-addr">${s.addr}</span>
              <span class="sram-bank-name">${s.name}</span>
              <span class="sram-bank-sz">${(s.bytes / 1024).toFixed(1)} KB</span>
            </div>`
          )
          .join("");
      }
      if (el.sramReadout) {
        el.sramReadout.innerHTML = `
          <span>Peak SRAM: <strong class="gold">${(used / 1024).toFixed(1)} / 64.0 KB</strong></span>
          <span>Headroom: <strong class="emerald">${((total - used) / 1024).toFixed(1)} KB</strong></span>
        `;
      }
      if (el.stripDetail) {
        const haloNote =
          g.y32InLo === g.y32Lo
            ? "bottom +1 row"
            : g.y32InHi === g.y32Hi
              ? "top −1 row"
              : "±1 row halo";
        el.stripDetail.innerHTML = `
          <span><strong>Strip ${g.strip + 1}/8</strong> · 32×32 rows <strong>${g.y32Lo}–${g.y32Hi}</strong> → 64×64 rows <strong>${g.y64Lo}–${g.y64Hi}</strong></span>
          <span>Input window <strong>${g.y32InLo}–${g.y32InHi}</strong> (${haloNote}) · 2 KB VBlank DMA</span>
        `;
      }
    }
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
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">▶</span><span>Sweep</span>`;
    }
  }

  function toggleStripPlay() {
    if (state.stripPlaying) {
      stopStripPlay();
      return;
    }
    state.sramPhase = "strip";
    state.stripPlaying = true;
    if (el.stripPlay) {
      el.stripPlay.classList.add("active");
      el.stripPlay.setAttribute("aria-pressed", "true");
      el.stripPlay.innerHTML = `<span class="play-icon" aria-hidden="true">❚❚</span><span>Pause</span>`;
    }
    state.stripTimer = setInterval(() => {
      state.activeStrip = (state.activeStrip + 1) % 8;
      renderStripSramLab();
    }, 560);
  }

  // ---- 3. Interactive GAN vs. Diffusion Comparator ----

  function renderComparisonLab() {
    const light = isLightTheme();
    const bg = light ? "#f1f4f9" : "#0b0f17";
    const gold = light ? "#a16207" : "#f2c14e";
    const indigo = light ? "#4f46e5" : "#8b80f9";
    const emerald = light ? "#0f766e" : "#34d399";
    const textDim = light ? "#475569" : "#8b98b1";

    const COPY = {
      reveal: {
        gan: "Starts from a tiny 4×4 learned constant modulated by 32 random ints and paints the finished cat top-to-bottom in one pass.",
        diff: "Starts with the full 64×64 viewport filled with random RGB static, then sweeps 4 or 6 global denoising waves across every pixel.",
      },
      memory: {
        gan: "No persistent pixel buffer needed—streams 32×32 and 64×64 strips straight out of the resident 16×16 feature map.",
        diff: "Keeps a persistent 12 KB 32×32×12 canvas (X_STATE) plus 16 KB SKIP32 in SRAM while reusing the 16 KB framebuffer as encoder scratch.",
      },
      compute: {
        gan: "One heavier decoder pass (~14.5M MACs total) completes in ~16.3 s on 21.47 MHz GSU-2 hardware.",
        diff: "Lighter ~3.51M MACs U-Net (~5.6 s/step) trades speed for genuine iterative denoising (~22.3 s Fast / ~33.4 s HQ).",
      },
    };

    const c = COPY[state.cmpFocus] || COPY.reveal;
    if (el.cmpDescGan) el.cmpDescGan.textContent = c.gan;
    if (el.cmpDescDiff) el.cmpDescDiff.textContent = c.diff;

    el.cmpFocusBtns.forEach((b) => b.classList.toggle("active", b.dataset.cmpFocus === state.cmpFocus));
    el.cmpRows.forEach((tr) => tr.classList.toggle("is-highlighted", tr.dataset.cmpRow === state.cmpFocus));

    // Draw GAN schematic mini-canvas (4 -> 8 -> 16 -> 32 -> 64 single pass)
    if (el.cmpGanCanvas) {
      const ctx = el.cmpGanCanvas.getContext("2d");
      const w = el.cmpGanCanvas.width;
      const h = el.cmpGanCanvas.height;
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);

      const sizes = [12, 18, 26, 36, 48];
      const xs = [10, 30, 56, 89, 106];
      sizes.forEach((sz, i) => {
        const y = (h - sz) / 2;
        const x = i === 4 ? w - sz - 8 : xs[i];
        ctx.fillStyle = i === 4 ? emerald : indigo;
        ctx.globalAlpha = 0.22 + i * 0.16;
        ctx.fillRect(x, y, sz, sz);
        ctx.globalAlpha = 1;
        ctx.strokeStyle = i === 4 ? emerald : indigo;
        ctx.lineWidth = 1.2;
        ctx.strokeRect(x + 0.5, y + 0.5, sz - 1, sz - 1);
      });
      ctx.fillStyle = textDim;
      ctx.font = "600 9px ui-monospace, Menlo, monospace";
      ctx.fillText("4×4 → 64×64 (1×)", 8, h - 7);
    }

    // Draw Diffusion schematic mini-canvas (live thumbnails from Steps 0, 2, 4, final!)
    if (el.cmpDiffCanvas && state.traj && state.model) {
      const ctx = el.cmpDiffCanvas.getContext("2d");
      const w = el.cmpDiffCanvas.width;
      const h = el.cmpDiffCanvas.height;
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);

      const n = state.traj.nSteps;
      const pick = n === 6 ? [0, 2, 4, 6] : [0, 1, 2, 4];
      const pal = state.model.paletteRgba;
      const box = 32;
      const gap = 6;
      const startX = Math.floor((w - (pick.length * box + (pick.length - 1) * gap)) / 2);
      const y0 = 16;

      pick.forEach((sIdx, i) => {
        const off = document.createElement("canvas");
        off.width = 64;
        off.height = 64;
        const oCtx = off.getContext("2d");
        const img = oCtx.createImageData(64, 64);
        const u32 = new Uint32Array(img.data.buffer);
        const idx = state.traj.steps[sIdx].idx64;
        for (let p = 0; p < 4096; p++) u32[p] = pal[idx[p]];
        oCtx.putImageData(img, 0, 0);

        const x = startX + i * (box + gap);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(off, x, y0, box, box);
        ctx.strokeStyle = i === pick.length - 1 ? gold : "rgba(255,255,255,0.22)";
        ctx.lineWidth = 1.2;
        ctx.strokeRect(x + 0.5, y0 + 0.5, box - 1, box - 1);

        ctx.fillStyle = i === pick.length - 1 ? gold : textDim;
        ctx.font = "600 8.5px ui-monospace, Menlo, monospace";
        ctx.textAlign = "center";
        ctx.fillText(sIdx === 0 ? "S0" : `S${sIdx}`, x + box / 2, y0 + box + 12);
      });
      ctx.textAlign = "left";
      ctx.fillStyle = textDim;
      ctx.font = "600 9px ui-monospace, Menlo, monospace";
      ctx.fillText(`64×64 static → ${n}× waves`, 8, h - 7);
    }
  }

  // ---- Wire Controls ----

  if (el.rfPlay) el.rfPlay.addEventListener("click", toggleRfPlay);
  if (el.rfRange) {
    el.rfRange.addEventListener("input", () => {
      stopRfPlay();
      state.rfStep = Number(el.rfRange.value);
      renderRfChart();
      renderRfTriplet();
    });
  }
  el.rfModeBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rfMode = btn.dataset.rfMode;
      el.rfModeBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderRfChart();
    });
  });

  if (el.stripPlay) el.stripPlay.addEventListener("click", toggleStripPlay);
  if (el.stripRange) {
    el.stripRange.addEventListener("input", () => {
      stopStripPlay();
      state.activeStrip = Number(el.stripRange.value);
      renderStripSramLab();
    });
  }
  el.sramPhaseBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sramPhase = btn.dataset.sramPhase;
      renderStripSramLab();
    });
  });

  el.cmpFocusBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.cmpFocus = btn.dataset.cmpFocus;
      renderComparisonLab();
    });
  });

  window.addEventListener("anach-theme-change", () => {
    renderRfChart();
    renderComparisonLab();
  });

  buildStripPills();

  return {
    init(model) {
      state.model = model;
    },
    updateTrajectory(traj) {
      state.traj = traj;
      state.rfStep = Math.min(state.rfStep, traj.nSteps);
      renderRfChart();
      renderRfTriplet();
      renderStripSramLab();
      renderComparisonLab();
    },
    syncStep(stepIdx) {
      if (!state.traj || state.rfPlaying) return;
      state.rfStep = Math.max(0, Math.min(state.traj.nSteps, stepIdx));
      renderRfChart();
      renderRfTriplet();
    },
  };
}
