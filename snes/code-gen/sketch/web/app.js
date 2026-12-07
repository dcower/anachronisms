/**
 * Interactive SNES AI Sketch Browser Application.
 *
 * Features:
 *   - Direct mouse & touch painting on the 16x16 sketchpad (in SNES HUD or Dual Pads view)
 *   - Live 1.58-bit closed-loop residual synthesis directly from ml/out/sketch_llm.bin
 *   - Primitive Step Scrubber + Live Residual Heat Map + Monotonic IoU Curve
 *   - Clickable/touch SNES gamepad (D-pad cursor, B toggle pixel, A synthesize,
 *     Y replay, X diff overlay, L/R cycle 12 unseen shapes, SELECT clear, START pace)
 */

import {
  CANVAS_CELLS,
  OP_IS_SUB,
  SNES_CANVAS_PAL,
  computeInterUnion,
  describeInstr,
  drawBeveled16x16,
  parseSketchModel,
  synthesizeFullInt,
} from "./sketch_engine.js";
import { createSketchExplainer } from "./explainer.js";
import { createSketchCodeTour } from "./code_tour.js";

const INITIAL_PRESET_ID = 2; // HOUSE (91% IoU: body + roof + carved door & two windows)
const REAL_STEP_MS = 440;    // Authentic ~0.44-0.6s/step 21.47 MHz SuperFX feel
const REPLAY_STEP_MS = 380;

// Geometry for the two screen framings
const HUD_GEOM = {
  w: 256,
  h: 224,
  left: { x: 16, y: 24, cell: 6 },   // 96x96
  right: { x: 144, y: 24, cell: 6 }, // 96x96
};

const PADS_GEOM = {
  w: 256,
  h: 138,
  left: { x: 10, y: 20, cell: 7 },   // 112x112
  right: { x: 134, y: 20, cell: 7 }, // 112x112
};

const state = {
  model: null,
  target: new Uint8Array(CANVAS_CELLS),
  presetId: INITIAL_PRESET_ID, // 0..11 or -1 for custom
  isCustom: false,
  tool: "draw", // "draw" | "erase"
  cursor: { x: 8, y: 8 },
  hoverCell: null,

  // Synthesis state
  result: null,      // output of synthesizeFullInt
  viewStep: 0,       // 0..result.prog.length
  synthPhase: "idle", // "idle" | "coding" | "done" | "replaying"
  animTimer: null,

  // Display controls
  pace: "real",      // "real" | "instant"
  viewMode: "hud",   // "hud" | "pads"
  diffMode: false,
  crtOn: false,

  // Painting drag state
  painting: false,
  paintVal: 1,
};

// DOM elements
const canvas = document.getElementById("sketch-canvas");
const ctx = canvas.getContext("2d");
const viewportFrame = document.getElementById("viewport-frame");
const loadingOverlay = document.getElementById("loading-overlay");

const presetStrip = document.getElementById("preset-strip");
const btnToolDraw = document.getElementById("btn-tool-draw");
const btnToolErase = document.getElementById("btn-tool-erase");
const btnClear = document.getElementById("btn-clear");
const btnInvert = document.getElementById("btn-invert");
const btnSynthesize = document.getElementById("btn-synthesize");

const btnPaceReal = document.getElementById("btn-pace-real");
const btnPaceInstant = document.getElementById("btn-pace-instant");
const btnViewHud = document.getElementById("btn-view-hud");
const btnViewPads = document.getElementById("btn-view-pads");
const btnDiffToggle = document.getElementById("btn-diff-toggle");
const btnCrtToggle = document.getElementById("btn-crt-toggle");

// Scrubber & residual sidebar
const scrubStepBadge = document.getElementById("scrub-step-badge");
const btnScrubPlay = document.getElementById("btn-scrub-play");
const progScrubber = document.getElementById("prog-scrubber");
const progList = document.getElementById("prog-list");
const stepExplain = document.getElementById("step-explain");
const resShapeTag = document.getElementById("res-shape-tag");
const resHeatmapCanvas = document.getElementById("res-heatmap-canvas");
const iouCurveCanvas = document.getElementById("iou-curve-canvas");
const kpiIou = document.getElementById("kpi-iou");
const kpiMatch = document.getElementById("kpi-match");
const kpiMiss = document.getElementById("kpi-miss");
const kpiOver = document.getElementById("kpi-over");
const kpiCands = document.getElementById("kpi-cands");

// SNES Pad controls
const padL = document.getElementById("pad-l");
const padR = document.getElementById("pad-r");
const padUp = document.getElementById("pad-up");
const padDown = document.getElementById("pad-down");
const padLeft = document.getElementById("pad-left");
const padRight = document.getElementById("pad-right");
const padSelect = document.getElementById("pad-select");
const padStart = document.getElementById("pad-start");
const padA = document.getElementById("pad-a");
const padB = document.getElementById("pad-b");
const padX = document.getElementById("pad-x");
const padY = document.getElementById("pad-y");

// Explainer & Code Tour instances
const explainer = createSketchExplainer({
  onLoadPreset: (pid) => {
    loadPreset(pid, true);
  },
});
const codeTour = createSketchCodeTour(document.getElementById("code-tour-root"));

function stopAnim() {
  if (state.animTimer !== null) {
    clearTimeout(state.animTimer);
    state.animTimer = null;
  }
}

function getActiveRendered() {
  if (!state.result || !state.result.snapshots.length) {
    return new Uint8Array(CANVAS_CELLS);
  }
  const idx = Math.max(0, Math.min(state.viewStep, state.result.snapshots.length - 1));
  return state.result.snapshots[idx];
}

function getCurrentLabel() {
  if (state.isCustom || state.presetId < 0 || !state.model) return "CUSTOM";
  return state.model.presets[state.presetId].name;
}

function drawRoundedRect(c, x, y, w, h, r) {
  c.beginPath();
  c.moveTo(x + r, y);
  c.lineTo(x + w - r, y);
  c.quadraticCurveTo(x + w, y, x + w, y + r);
  c.lineTo(x + w, y + h - r);
  c.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  c.lineTo(x + r, y + h);
  c.quadraticCurveTo(x, y + h, x, y + h - r);
  c.lineTo(x, y + r);
  c.quadraticCurveTo(x, y, x + r, y);
  c.closePath();
}

/**
 * Render the interactive SNES screen (either full 256x224 Mode 1 HUD or roomy 256x138 Dual Pads).
 */
function renderScreen() {
  const geom = state.viewMode === "hud" ? HUD_GEOM : PADS_GEOM;
  const scale = 2; // 2x integer backing resolution -> razor-sharp HUD text + exact pixelated 12x12 beveled cells
  if (canvas.width !== geom.w * scale || canvas.height !== geom.h * scale) {
    canvas.width = geom.w * scale;
    canvas.height = geom.h * scale;
  }

  ctx.save();
  ctx.scale(scale, scale);

  const W = geom.w;
  const H = geom.h;
  const rendered = getActiveRendered();
  const metrics = computeInterUnion(rendered, state.target);
  // Flash Diff Overlay during intermediate coding steps (just like main.asm L557)
  const rightMode =
    state.diffMode || (state.synthPhase === "coding" && state.viewStep < (state.result ? state.result.prog.length : 0))
      ? "diff"
      : "ai";

  // Midnight studio indigo backdrop
  ctx.fillStyle = SNES_CANVAS_PAL.backdrop;
  ctx.fillRect(0, 0, W, H);

  if (state.viewMode === "hud") {
    // Row 0: Recessed metallic header bar
    ctx.fillStyle = "#10182c";
    ctx.fillRect(0, 0, W, 12);
    ctx.fillStyle = "#223254";
    ctx.fillRect(0, 11, W, 1);

    ctx.font = "bold 7px ui-monospace, monospace";
    ctx.fillStyle = "#f2c14e";
    ctx.fillText("SUPERFX AI SKETCH", 6, 8.5);

    const shapeLabel = getCurrentLabel();
    ctx.fillStyle = state.isCustom ? "#24d8f8" : "#eef1f6";
    ctx.fillText(shapeLabel, 114, 8.5);

    // Status pill right
    let stText = "READY";
    let stCol = "#24d8f8";
    if (state.synthPhase === "coding") { stText = "CODING"; stCol = "#f2c14e"; }
    else if (state.synthPhase === "replaying") { stText = "REPLAY"; stCol = "#34d399"; }
    else if (state.result && state.result.prog.length) { stText = "DONE"; stCol = "#34d399"; }
    ctx.fillStyle = stCol;
    ctx.textAlign = "right";
    ctx.fillText(stText, W - 6, 8.5);
    ctx.textAlign = "left";

    // Row 1: Canvas labels
    ctx.font = "bold 6.5px ui-monospace, monospace";
    ctx.fillStyle = "#24d8f8";
    const hx = state.cursor.x.toString(16).toUpperCase();
    const hy = state.cursor.y.toString(16).toUpperCase();
    ctx.fillText(`SKETCH ${hx},${hy} (DRAW)`, 16, 20.5);
    ctx.fillStyle = rightMode === "diff" ? "#34d399" : "#ffb828";
    ctx.fillText(rightMode === "diff" ? "AI DIFF [X]" : "AI CODE", 144, 20.5);

    // Steel canvas bezels
    for (const box of [geom.left, geom.right]) {
      const sz = box.cell * 16;
      ctx.fillStyle = "#1a2540";
      ctx.fillRect(box.x - 2, box.y - 2, sz + 4, sz + 4);
      ctx.strokeStyle = "#47608c";
      ctx.lineWidth = 1;
      ctx.strokeRect(box.x - 1.5, box.y - 1.5, sz + 3, sz + 3);
    }

    // Dual 96x96 beveled 16x16 canvases
    drawBeveled16x16(
      ctx,
      geom.left.x,
      geom.left.y,
      geom.left.cell,
      state.target,
      null,
      "sketch",
      state.hoverCell,
      { x: state.cursor.x, y: state.cursor.y, erase: state.tool === "erase" }
    );
    drawBeveled16x16(
      ctx,
      geom.right.x,
      geom.right.y,
      geom.right.cell,
      state.target,
      rendered,
      rightMode
    );

    // Center divider arrow / status LED
    const midX = 128;
    ctx.fillStyle = state.synthPhase === "coding" ? "#f2c14e" : "#344a74";
    ctx.fillRect(midX - 5, 69, 8, 2);
    ctx.beginPath();
    ctx.moveTo(midX + 6, 70);
    ctx.lineTo(midX + 1, 66);
    ctx.lineTo(midX + 1, 74);
    ctx.closePath();
    ctx.fill();

    // Row 16: Live IoU LED Gauge Bar
    const barY = 127;
    ctx.fillStyle = "#0e1528";
    ctx.fillRect(14, barY, 228, 11);
    ctx.strokeStyle = "#28395e";
    ctx.lineWidth = 1;
    ctx.strokeRect(14.5, barY + 0.5, 227, 10);

    const segs = 24;
    const filledSegs = Math.round((metrics.iouPct / 100) * segs);
    const barCol = metrics.iouPct >= 80 ? "#24e068" : metrics.iouPct >= 55 ? "#24d8f8" : "#ffb828";
    for (let s = 0; s < segs; s++) {
      ctx.fillStyle = s < filledSegs ? barCol : "#192440";
      ctx.fillRect(46 + s * 6, barY + 3, 4, 5);
    }
    ctx.font = "bold 6.5px ui-monospace, monospace";
    ctx.fillStyle = "#eef1f6";
    ctx.fillText("IOU", 19, barY + 8);
    ctx.fillStyle = barCol;
    ctx.textAlign = "right";
    const totalOps = state.result ? state.result.prog.length : 0;
    ctx.fillText(`${String(metrics.iouPct).padStart(3, " ")}%  ${state.viewStep}/${totalOps}`, 237, barY + 8);
    ctx.textAlign = "left";

    // Rows 17..22: Framed Cyberdeck Bytecode Terminal (2 cols x 4 rows)
    const termY = 143;
    const termH = 54;
    ctx.fillStyle = "#0b1122";
    ctx.fillRect(14, termY, 228, termH);
    ctx.strokeStyle = "#364b75";
    ctx.strokeRect(14.5, termY + 0.5, 227, termH - 1);

    ctx.fillStyle = "#16213b";
    ctx.fillRect(15, termY + 1, 226, 10);
    ctx.font = "bold 6px ui-monospace, monospace";
    ctx.fillStyle = "#94a8c8";
    ctx.fillText("BYTECODE TERMINAL (32 B MAX)", 20, termY + 8);
    ctx.fillStyle = "#f2c14e";
    ctx.textAlign = "right";
    ctx.fillText(`${totalOps * 4} B`, 236, termY + 8);
    ctx.textAlign = "left";

    const prog = state.result ? state.result.prog : [];
    const asm = state.result ? state.result.asm : [];
    for (let i = 0; i < 8; i++) {
      const col = i < 4 ? 0 : 1;
      const row = i % 4;
      const tx = 19 + col * 112;
      const ty = termY + 20 + row * 9;

      const isActive = i === state.viewStep - 1;
      if (isActive) {
        ctx.fillStyle = "rgba(242, 193, 78, 0.18)";
        ctx.fillRect(tx - 2, ty - 6.5, 108, 8.5);
      }

      ctx.font = "6.5px ui-monospace, monospace";
      if (i < prog.length) {
        const op = prog[i][0];
        const future = i >= state.viewStep;
        ctx.fillStyle = future
          ? "#3b4a69"
          : op === 9
          ? "#6e7d9b"
          : OP_IS_SUB[op]
          ? "#ff6b7d"
          : "#34d399";
        ctx.fillText(`${i + 1}:${asm[i]}`, tx, ty);
      } else {
        ctx.fillStyle = "#263352";
        ctx.fillText(`${i + 1}:---`, tx, ty);
      }
    }

    // Bottom status strip
    ctx.font = "6px ui-monospace, monospace";
    if (rightMode === "diff") {
      ctx.fillStyle = "#48ecff"; ctx.fillText("■ MATCH", 16, 211);
      ctx.fillStyle = "#24e068"; ctx.fillText("■ +MISS", 72, 211);
      ctx.fillStyle = "#ff4058"; ctx.fillText("■ -EXTRA", 128, 211);
      ctx.fillStyle = "#94a8c8"; ctx.fillText("X:CLEAN", 196, 211);
    } else {
      ctx.fillStyle = "#7a8eb2";
      ctx.fillText("PAINT LEFT PAD · PRESS A TO SYNTHESIZE · X FOR DIFF", 16, 211);
    }
  } else {
    // Dual Pads roomy touch-friendly framing (256x138)
    ctx.font = "bold 7.5px ui-monospace, monospace";
    ctx.fillStyle = "#24d8f8";
    ctx.fillText(`SKETCH: ${getCurrentLabel()}`, 10, 13);
    ctx.fillStyle = rightMode === "diff" ? "#34d399" : "#ffb828";
    ctx.fillText(
      rightMode === "diff" ? `DIFF · ${metrics.iouPct}% IOU` : `AI · ${metrics.iouPct}% IOU`,
      134,
      13
    );

    for (const box of [geom.left, geom.right]) {
      const sz = box.cell * 16;
      ctx.strokeStyle = "#47608c";
      ctx.lineWidth = 1;
      ctx.strokeRect(box.x - 1.5, box.y - 1.5, sz + 3, sz + 3);
    }

    drawBeveled16x16(
      ctx,
      geom.left.x,
      geom.left.y,
      geom.left.cell,
      state.target,
      null,
      "sketch",
      state.hoverCell,
      { x: state.cursor.x, y: state.cursor.y, erase: state.tool === "erase" }
    );
    drawBeveled16x16(
      ctx,
      geom.right.x,
      geom.right.y,
      geom.right.cell,
      state.target,
      rendered,
      rightMode
    );
  }
  ctx.restore();
}

/**
 * Render the sidebar Residual Heat Map & Monotonic IoU Curve.
 */
function renderSidebarMetrics() {
  const rendered = getActiveRendered();
  const m = computeInterUnion(rendered, state.target);

  // Live 16x16 residual heatmap
  if (resHeatmapCanvas) {
    const rctx = resHeatmapCanvas.getContext("2d");
    drawBeveled16x16(rctx, 0, 0, 6, state.target, rendered, "diff");
  }

  if (kpiIou) kpiIou.textContent = `${m.iouPct}%`;
  if (kpiMatch) kpiMatch.textContent = String(m.inter);
  if (kpiMiss) kpiMiss.textContent = String(m.missing);
  if (kpiOver) kpiOver.textContent = String(m.overdrawn);

  if (resShapeTag) {
    resShapeTag.textContent = state.isCustom ? "CUSTOM SKETCH" : `${getCurrentLabel()} · Unseen`;
  }

  const totalSteps = state.result ? state.result.prog.length : 0;
  if (scrubStepBadge) {
    scrubStepBadge.textContent = `Step ${state.viewStep} / ${totalSteps} · ${m.iouPct}% IoU`;
  }
  if (progScrubber) {
    progScrubber.max = String(totalSteps);
    progScrubber.value = String(state.viewStep);
  }

  const totalCands = state.result
    ? state.result.trace.reduce((acc, t) => acc + (t.nCands || 0), 0)
    : 0;
  if (kpiCands) {
    kpiCands.textContent = `${totalCands} cands`;
  }

  // IoU Sparkline Curve
  if (iouCurveCanvas) {
    const ic = iouCurveCanvas.getContext("2d");
    const W = iouCurveCanvas.width;
    const H = iouCurveCanvas.height;
    const isLight = document.documentElement.dataset.theme === "light";
    ic.clearRect(0, 0, W, H);
    ic.fillStyle = isLight ? "#eef1f7" : "#0b0f18";
    ic.fillRect(0, 0, W, H);

    // Subtle 50% & 100% guides
    ic.strokeStyle = isLight ? "rgba(15,23,42,0.12)" : "rgba(255,255,255,0.08)";
    ic.lineWidth = 1;
    ic.beginPath();
    ic.moveTo(0, H - 10); ic.lineTo(W, H - 10);
    ic.moveTo(0, H * 0.5); ic.lineTo(W, H * 0.5);
    ic.stroke();

    const trace = state.result ? state.result.trace : [];
    const pts = [0, ...trace.map((t) => t.iouPct)];
    if (pts.length > 1) {
      const padX = 10;
      const padY = 8;
      const plotW = W - padX * 2;
      const plotH = H - padY * 2;

      const xAt = (i) => padX + (i / Math.max(1, pts.length - 1)) * plotW;
      const yAt = (v) => padY + plotH * (1 - v / 100);

      // Area fill up to viewStep
      const activeEnd = Math.min(state.viewStep, pts.length - 1);
      if (activeEnd > 0) {
        ic.beginPath();
        ic.moveTo(xAt(0), yAt(0));
        for (let i = 1; i <= activeEnd; i++) ic.lineTo(xAt(i), yAt(pts[i]));
        ic.lineTo(xAt(activeEnd), H - padY);
        ic.lineTo(xAt(0), H - padY);
        ic.closePath();
        ic.fillStyle = isLight ? "rgba(161, 98, 7, 0.14)" : "rgba(242, 193, 78, 0.16)";
        ic.fill();
      }

      // Full dashed reference curve
      ic.beginPath();
      for (let i = 0; i < pts.length; i++) {
        if (i === 0) ic.moveTo(xAt(i), yAt(pts[i]));
        else ic.lineTo(xAt(i), yAt(pts[i]));
      }
      ic.strokeStyle = isLight ? "rgba(15,23,42,0.22)" : "rgba(255,255,255,0.22)";
      ic.lineWidth = 1.5;
      ic.stroke();

      // Active solid curve up to viewStep
      ic.beginPath();
      for (let i = 0; i <= activeEnd; i++) {
        if (i === 0) ic.moveTo(xAt(i), yAt(pts[i]));
        else ic.lineTo(xAt(i), yAt(pts[i]));
      }
      ic.strokeStyle = isLight ? "#a16207" : "#f2c14e";
      ic.lineWidth = 2;
      ic.stroke();

      // Step dots
      for (let i = 1; i < pts.length; i++) {
        const isSub = trace[i - 1] && OP_IS_SUB[trace[i - 1].cmd[0]];
        const reached = i <= activeEnd;
        ic.beginPath();
        ic.arc(xAt(i), yAt(pts[i]), i === activeEnd ? 3.5 : 2.3, 0, Math.PI * 2);
        ic.fillStyle = !reached
          ? (isLight ? "#cbd5e1" : "#334155")
          : isSub
          ? "#ff5c70"
          : (isLight ? "#0f766e" : "#34d399");
        ic.fill();
      }
    }
  }

  renderProgList();
}

function renderProgList() {
  if (!progList) return;
  progList.innerHTML = "";
  const trace = state.result ? state.result.trace : [];

  if (!trace.length) {
    const hasInk = state.target.some((v) => v === 1);
    progList.innerHTML = `<div class="prog-empty">${
      hasInk ? "Sketch modified — press Synthesize (A) to generate bytecode." : "Canvas is blank — paint on the left pad or pick an unseen shape."
    }</div>`;
    if (stepExplain) {
      stepExplain.innerHTML = hasInk
        ? `Ready to run the 1.58-bit SuperFX synthesizer on your 16&times;16 drawing. Press <strong>Synthesize (A)</strong>.`
        : `Click or drag on the left 16&times;16 grid to paint pixels, or pick one of the 12 unseen shapes above.`;
    }
    return;
  }

  trace.forEach((tr, idx) => {
    const stepNum = idx + 1;
    const op = tr.cmd[0];
    const isSub = OP_IS_SUB[op];
    const isHalt = op === 9;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `prog-item${stepNum === state.viewStep ? " is-active" : ""}${
      stepNum > state.viewStep ? " is-future" : ""
    }`;

    const cls = isHalt ? "op-halt" : isSub ? "op-sub" : "op-add";
    btn.innerHTML = `
      <span class="prog-left">
        <span class="prog-idx">${stepNum}.</span>
        <span class="prog-asm ${cls}">${tr.asm}</span>
      </span>
      <span class="prog-iou">${tr.iouPct}%</span>
    `;
    btn.addEventListener("click", () => {
      stopAnim();
      state.synthPhase = "done";
      state.viewStep = stepNum;
      syncButtons();
      renderScreen();
      renderSidebarMetrics();
    });
    progList.appendChild(btn);
  });

  if (stepExplain) {
    if (state.viewStep === 0) {
      stepExplain.innerHTML = `<strong>Step 0 (Blank Canvas)</strong> — Every target pixel begins as <span class="tag-add">+missing</span> error before the first stroke.`;
    } else {
      const tr = trace[Math.min(state.viewStep - 1, trace.length - 1)];
      const op = tr.cmd[0];
      const tag = op === 9 ? "" : OP_IS_SUB[op] ? `<span class="tag-sub">[SUB]</span> ` : `<span class="tag-add">[ADD]</span> `;
      const delta = tr.iouPct - tr.prevIouPct;
      const deltaStr = delta > 0 ? ` (+${delta}% IoU)` : "";
      stepExplain.innerHTML = `<strong>Step ${state.viewStep}:</strong> ${tag}${describeInstr(tr.cmd)} — <strong>${tr.iouPct}% IoU</strong>${deltaStr}.`;
    }
  }
}

function syncButtons() {
  btnToolDraw.classList.toggle("active", state.tool === "draw");
  btnToolErase.classList.toggle("active", state.tool === "erase");
  btnPaceReal.classList.toggle("active", state.pace === "real");
  btnPaceInstant.classList.toggle("active", state.pace === "instant");
  btnViewHud.classList.toggle("active", state.viewMode === "hud");
  btnViewPads.classList.toggle("active", state.viewMode === "pads");
  viewportFrame.classList.toggle("pads-mode", state.viewMode === "pads");
  viewportFrame.classList.toggle("crt-on", state.crtOn);

  btnDiffToggle.setAttribute("aria-pressed", state.diffMode ? "true" : "false");
  btnCrtToggle.setAttribute("aria-pressed", state.crtOn ? "true" : "false");
  padX.classList.toggle("active", state.diffMode);
  padStart.classList.toggle("active", state.pace === "real");
  padA.classList.toggle("active", state.synthPhase === "coding" || !state.result);
  padY.classList.toggle("active", state.synthPhase === "replaying");
  btnSynthesize.classList.toggle("is-running", state.synthPhase === "coding");

  const isPlaying = state.synthPhase === "replaying" || state.synthPhase === "coding";
  if (btnScrubPlay) {
    btnScrubPlay.classList.toggle("active", state.synthPhase === "replaying");
    btnScrubPlay.setAttribute("aria-pressed", isPlaying ? "true" : "false");
    btnScrubPlay.innerHTML = state.synthPhase === "replaying"
      ? `<span aria-hidden="true">❚❚</span><span>Pause</span>`
      : `<span aria-hidden="true">▶</span><span>Replay</span>`;
  }

  if (presetStrip) {
    presetStrip.querySelectorAll(".preset-btn").forEach((b) => {
      const pid = Number(b.dataset.pid);
      b.classList.toggle("active", !state.isCustom && pid === state.presetId);
    });
  }
}

/**
 * Run the 1.58-bit closed-loop residual synthesizer on the current 16x16 sketch!
 */
function runSynthesis(forceInstant = false) {
  if (!state.model) return;
  stopAnim();

  const res = synthesizeFullInt(state.model, state.target, false);
  state.result = res;

  if (!res.prog.length) {
    state.viewStep = 0;
    state.synthPhase = "idle";
    syncButtons();
    renderScreen();
    renderSidebarMetrics();
    return;
  }

  if (forceInstant || state.pace === "instant") {
    state.viewStep = res.prog.length;
    state.synthPhase = "done";
    syncButtons();
    renderScreen();
    renderSidebarMetrics();
    return;
  }

  state.viewStep = 0;
  state.synthPhase = "coding";
  syncButtons();
  renderScreen();
  renderSidebarMetrics();

  function tick() {
    if (state.synthPhase !== "coding" || !state.result) return;
    if (state.viewStep < state.result.prog.length) {
      state.viewStep++;
      renderScreen();
      renderSidebarMetrics();
      if (state.viewStep < state.result.prog.length) {
        state.animTimer = setTimeout(tick, REAL_STEP_MS);
      } else {
        state.synthPhase = "done";
        syncButtons();
        renderScreen();
      }
    }
  }
  state.animTimer = setTimeout(tick, 180);
}

function startReplay() {
  if (!state.result || !state.result.prog.length) {
    runSynthesis();
    return;
  }
  if (state.synthPhase === "replaying") {
    stopAnim();
    state.synthPhase = "done";
    syncButtons();
    renderScreen();
    return;
  }
  stopAnim();
  state.viewStep = 0;
  state.synthPhase = "replaying";
  syncButtons();
  renderScreen();
  renderSidebarMetrics();

  function tick() {
    if (state.synthPhase !== "replaying" || !state.result) return;
    state.viewStep++;
    renderScreen();
    renderSidebarMetrics();
    if (state.viewStep < state.result.prog.length) {
      state.animTimer = setTimeout(tick, REPLAY_STEP_MS);
    } else {
      state.synthPhase = "done";
      syncButtons();
      renderScreen();
    }
  }
  state.animTimer = setTimeout(tick, 160);
}

function loadPreset(pid, autoSynth = true) {
  if (!state.model) return;
  stopAnim();
  state.presetId = ((pid % state.model.presets.length) + state.model.presets.length) % state.model.presets.length;
  state.isCustom = false;
  state.target.set(state.model.presets[state.presetId].grid);
  state.result = null;
  state.viewStep = 0;
  state.synthPhase = "idle";
  syncButtons();
  if (autoSynth) {
    runSynthesis();
  } else {
    renderScreen();
    renderSidebarMetrics();
  }
}

function clearCanvas() {
  stopAnim();
  state.isCustom = true;
  state.presetId = -1;
  state.target.fill(0);
  state.result = null;
  state.viewStep = 0;
  state.synthPhase = "idle";
  syncButtons();
  renderScreen();
  renderSidebarMetrics();
}

function invertCanvas() {
  stopAnim();
  state.isCustom = true;
  state.presetId = -1;
  for (let i = 0; i < CANVAS_CELLS; i++) {
    state.target[i] = state.target[i] ? 0 : 1;
  }
  state.result = null;
  state.viewStep = 0;
  state.synthPhase = "idle";
  syncButtons();
  renderScreen();
  renderSidebarMetrics();
}

function setPixel(x, y, val) {
  if (x < 0 || x >= 16 || y < 0 || y >= 16) return;
  const idx = (y << 4) + x;
  state.cursor.x = x;
  state.cursor.y = y;
  if (state.target[idx] !== val) {
    stopAnim();
    state.target[idx] = val;
    state.isCustom = true;
    state.presetId = -1;
    state.result = null;
    state.viewStep = 0;
    state.synthPhase = "idle";
    syncButtons();
  }
  renderScreen();
  renderSidebarMetrics();
}

function moveCursor(dx, dy) {
  state.cursor.x = Math.max(0, Math.min(15, state.cursor.x + dx));
  state.cursor.y = Math.max(0, Math.min(15, state.cursor.y + dy));
  renderScreen();
}

function togglePixelAtCursor() {
  const idx = (state.cursor.y << 4) + state.cursor.x;
  setPixel(state.cursor.x, state.cursor.y, state.target[idx] ? 0 : 1);
}

// ---- Pointer-to-Grid Hit Testing for Direct Mouse & Touch Painting ----
function pointerToPadHit(evt) {
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const geom = state.viewMode === "hud" ? HUD_GEOM : PADS_GEOM;
  const sx = ((evt.clientX - rect.left) / rect.width) * geom.w;
  const sy = ((evt.clientY - rect.top) / rect.height) * geom.h;

  const l = geom.left;
  const lSize = l.cell * 16;
  if (sx >= l.x && sx < l.x + lSize && sy >= l.y && sy < l.y + lSize) {
    return {
      pad: "left",
      x: Math.floor((sx - l.x) / l.cell),
      y: Math.floor((sy - l.y) / l.cell),
    };
  }

  const r = geom.right;
  const rSize = r.cell * 16;
  if (sx >= r.x && sx < r.x + rSize && sy >= r.y && sy < r.y + rSize) {
    return {
      pad: "right",
      x: Math.floor((sx - r.x) / r.cell),
      y: Math.floor((sy - r.y) / r.cell),
    };
  }
  return null;
}

canvas.addEventListener("pointerdown", (evt) => {
  const hit = pointerToPadHit(evt);
  if (!hit) return;
  if (hit.pad === "right") {
    state.diffMode = !state.diffMode;
    syncButtons();
    renderScreen();
    return;
  }
  evt.preventDefault();
  canvas.setPointerCapture(evt.pointerId);
  state.painting = true;
  const curVal = state.target[(hit.y << 4) + hit.x];
  state.paintVal = state.tool === "erase" ? 0 : (curVal ? 0 : 1);
  setPixel(hit.x, hit.y, state.paintVal);
});

canvas.addEventListener("pointermove", (evt) => {
  const hit = pointerToPadHit(evt);
  if (state.painting) {
    if (hit && hit.pad === "left") {
      setPixel(hit.x, hit.y, state.paintVal);
    }
    return;
  }
  const nextHover = hit && hit.pad === "left" ? { x: hit.x, y: hit.y } : null;
  const changed =
    (nextHover === null) !== (state.hoverCell === null) ||
    (nextHover && state.hoverCell && (nextHover.x !== state.hoverCell.x || nextHover.y !== state.hoverCell.y));
  if (changed) {
    state.hoverCell = nextHover;
    renderScreen();
  }
});

function endPaint() {
  state.painting = false;
}
canvas.addEventListener("pointerup", endPaint);
canvas.addEventListener("pointercancel", endPaint);
canvas.addEventListener("pointerleave", () => {
  state.painting = false;
  if (state.hoverCell) {
    state.hoverCell = null;
    renderScreen();
  }
});

// ---- Toolbar, Scrubber & Gamepad Wiring ----
btnToolDraw.addEventListener("click", () => { state.tool = "draw"; syncButtons(); renderScreen(); });
btnToolErase.addEventListener("click", () => { state.tool = "erase"; syncButtons(); renderScreen(); });
btnClear.addEventListener("click", clearCanvas);
btnInvert.addEventListener("click", invertCanvas);
btnSynthesize.addEventListener("click", () => runSynthesis());

btnPaceReal.addEventListener("click", () => { state.pace = "real"; syncButtons(); });
btnPaceInstant.addEventListener("click", () => { state.pace = "instant"; syncButtons(); });
btnViewHud.addEventListener("click", () => { state.viewMode = "hud"; syncButtons(); renderScreen(); });
btnViewPads.addEventListener("click", () => { state.viewMode = "pads"; syncButtons(); renderScreen(); });

btnDiffToggle.addEventListener("click", () => {
  state.diffMode = !state.diffMode;
  syncButtons();
  renderScreen();
});

btnCrtToggle.addEventListener("click", () => {
  state.crtOn = !state.crtOn;
  syncButtons();
});

btnScrubPlay.addEventListener("click", startReplay);
progScrubber.addEventListener("input", () => {
  stopAnim();
  state.synthPhase = "done";
  state.viewStep = Number(progScrubber.value);
  syncButtons();
  renderScreen();
  renderSidebarMetrics();
});

// SNES Gamepad Buttons
function bindRepeatBtn(el, fn) {
  let t1 = null;
  let t2 = null;
  const stop = () => {
    el.classList.remove("pressed");
    clearTimeout(t1);
    clearInterval(t2);
  };
  el.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    el.classList.add("pressed");
    fn();
    t1 = setTimeout(() => {
      t2 = setInterval(fn, 95);
    }, 260);
  });
  el.addEventListener("pointerup", stop);
  el.addEventListener("pointerleave", stop);
  el.addEventListener("pointercancel", stop);
}

bindRepeatBtn(padUp, () => moveCursor(0, -1));
bindRepeatBtn(padDown, () => moveCursor(0, 1));
bindRepeatBtn(padLeft, () => moveCursor(-1, 0));
bindRepeatBtn(padRight, () => moveCursor(1, 0));

padL.addEventListener("click", () => loadPreset((state.presetId < 0 ? 0 : state.presetId) - 1, true));
padR.addEventListener("click", () => loadPreset((state.presetId < 0 ? -1 : state.presetId) + 1, true));
padA.addEventListener("click", () => runSynthesis());
padB.addEventListener("click", togglePixelAtCursor);
padY.addEventListener("click", startReplay);
padX.addEventListener("click", () => {
  state.diffMode = !state.diffMode;
  syncButtons();
  renderScreen();
});
padSelect.addEventListener("click", clearCanvas);
padStart.addEventListener("click", () => {
  state.pace = state.pace === "real" ? "instant" : "real";
  syncButtons();
});

// Keyboard shortcuts
window.addEventListener("keydown", (e) => {
  if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
  const k = e.key.toLowerCase();
  if (k === "a") { e.preventDefault(); runSynthesis(); }
  else if (k === "b" || k === " ") { e.preventDefault(); togglePixelAtCursor(); }
  else if (k === "y") { e.preventDefault(); startReplay(); }
  else if (k === "x") { e.preventDefault(); state.diffMode = !state.diffMode; syncButtons(); renderScreen(); }
  else if (k === "c") { e.preventDefault(); clearCanvas(); }
  else if (k === "[") { e.preventDefault(); loadPreset((state.presetId < 0 ? 0 : state.presetId) - 1, true); }
  else if (k === "]") { e.preventDefault(); loadPreset((state.presetId < 0 ? -1 : state.presetId) + 1, true); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveCursor(0, -1); }
  else if (e.key === "ArrowDown") { e.preventDefault(); moveCursor(0, 1); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); moveCursor(-1, 0); }
  else if (e.key === "ArrowRight") { e.preventDefault(); moveCursor(1, 0); }
});

// Architecture Tabs [ Visual Pipeline | Inside the Assembly ]
const archTabs = document.querySelectorAll("[data-arch-tab]");
const panelVisual = document.getElementById("arch-panel-visual");
const panelAssembly = document.getElementById("arch-panel-assembly");

archTabs.forEach((tab) => {
  tab.addEventListener("click", () => {
    const mode = tab.dataset.archTab;
    archTabs.forEach((t) => {
      const on = t === tab;
      t.classList.toggle("active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
    });
    const isAsm = mode === "assembly";
    panelVisual.hidden = isAsm;
    panelAssembly.hidden = !isAsm;
    codeTour.setVisible(isAsm);
  });
});

// Theme change redraw for canvas sparkline
window.addEventListener("anach-theme-change", () => {
  renderSidebarMetrics();
});

// Build 12-shape quick-pick buttons
function buildPresetStrip() {
  if (!presetStrip || !state.model) return;
  presetStrip.innerHTML = "";
  state.model.presets.forEach((p, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `preset-btn${idx === state.presetId ? " active" : ""}`;
    btn.dataset.pid = String(idx);
    btn.textContent = p.name;
    btn.title = `Load unseen showcase shape: ${p.name}`;
    btn.addEventListener("click", () => loadPreset(idx, true));
    presetStrip.appendChild(btn);
  });
}

// Bootstrap: Load sketch_llm.bin directly
async function boot() {
  try {
    const resp = await fetch("./ml/out/sketch_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const buf = await resp.arrayBuffer();
    state.model = parseSketchModel(buf);

    buildPresetStrip();
    explainer.setModel(state.model);
    codeTour.setModel(state.model);

    // Boot directly onto HOUSE (instant initial paint so user sees the 91% result immediately)
    loadPreset(INITIAL_PRESET_ID, false);
    runSynthesis(true);
    loadingOverlay.classList.add("hidden");
  } catch (err) {
    loadingOverlay.textContent = `Failed to load sketch_llm.bin (${err.message})`;
    console.error(err);
  }
}

boot();
